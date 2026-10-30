import pytest
from pydantic import BaseModel, Field

from app.modules.takeoff import registry
from app.modules.takeoff.contracts import BoqItem, ElementSpec, Geometry, Issue
from app.modules.takeoff.observations import ObservationErrors, create_many, list_for

KEY = "box_count"


class BoxCount(BaseModel):
    n: int = Field(ge=1)
    side_m: float = Field(gt=0)


def measure(geometry, frame):
    x0, _, x1, _ = geometry.bbox
    return {"side_m": frame.to_metres(geometry.page_id, x1 - x0)}


def quantify(observed, frame):
    if any(o.data.n == 13 for o in observed):
        raise RuntimeError("unlucky")
    total = sum(o.data.n for o in observed)
    return [
        BoqItem(
            id="boxes",
            element=KEY,
            section="Test",
            description="Boxes",
            quantity=total,
            unit="nr",
            storey=None,
            observation_ids=[o.record.id for o in observed],
            basis=" + ".join(str(o.data.n) for o in observed),
        )
    ]


def check(observed, items, frame):
    return [
        Issue(code="too_many", message="More than 100", severity="error", observation_ids=[o.record.id])
        for o in observed
        if o.data.n > 100
    ]


@pytest.fixture(autouse=True)
def box_element():
    spec = registry.register(
        ElementSpec(
            key=KEY,
            display_name="Boxes",
            section="Test",
            observation_model=BoxCount,
            quantify=quantify,
            check=check,
            measure=measure,
        )
    )
    yield spec
    registry.unregister(KEY)


def scale_page(client, page_id, metres_per_pixel_100=1.0):
    """Points 100 px apart with a real distance, so metres per pixel is distance / 100."""
    client.put(
        f"/api/pages/{page_id}/scale",
        json={"method": "points", "p1": [0, 0], "p2": [100, 0], "distance_m": metres_per_pixel_100},
    )


@pytest.fixture
def frozen_project(client, project_with_pages):
    project_id, pages = project_with_pages
    scale_page(client, pages[0]["id"], 1.0)  # 0.01 m per pixel
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")
    return project_id, pages[0]["id"]


@pytest.fixture
def frozen_project_no_scale(client, project_with_pages):
    project_id, pages = project_with_pages
    client.post(f"/api/projects/{project_id}/frame/freeze")
    return project_id, pages[0]["id"]


def obs_url(project_id, obs_id=None):
    base = f"/api/projects/{project_id}/elements/{KEY}/observations"
    return base if obs_id is None else f"{base}/{obs_id}"


def element(client, project_id):
    return client.get(f"/api/projects/{project_id}/elements/{KEY}").json()


def test_elements_api_lists_schema(client):
    listed = {e["key"]: e for e in client.get("/api/elements").json()}
    assert listed[KEY]["display_name"] == "Boxes"
    assert set(listed[KEY]["schema"]["properties"]) == {"n", "side_m"}


def test_unknown_element_404(client, frozen_project):
    project_id, _ = frozen_project
    assert client.get(f"/api/projects/{project_id}/elements/nope").status_code == 404


def test_manual_observation_flows_to_items(client, frozen_project):
    project_id, _ = frozen_project
    response = client.post(obs_url(project_id), json={"storey": "Ground", "values": {"n": 3, "side_m": 1.0}})
    assert response.status_code == 200
    record = response.json()
    assert record["source"] == "manual" and record["frame_version"] == 1

    result = element(client, project_id)
    assert result["frame_version"] == 1
    assert [o["id"] for o in result["observations"]] == [record["id"]]
    assert result["items"][0]["quantity"] == 3
    assert result["items"][0]["observation_ids"] == [record["id"]]
    assert [issue["code"] for issue in result["issues"]] == ["provenance_unverified"]


def test_box_without_scale_is_409(client, frozen_project_no_scale):
    project_id, page_id = frozen_project_no_scale
    response = client.post(
        obs_url(project_id),
        json={"geometry": {"page_id": page_id, "bbox": [0, 0, 100, 50]}, "values": {"n": 1}},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Set the scale for this page first"
    assert element(client, project_id)["observations"] == []


def test_measure_fills_values_from_box(client, frozen_project):
    project_id, page_id = frozen_project
    response = client.post(
        obs_url(project_id),
        json={"geometry": {"page_id": page_id, "bbox": [10, 10, 310, 60]}, "values": {"n": 1, "side_m": 99}},
    )
    assert response.json()["values"]["side_m"] == pytest.approx(3.0)


def test_bad_bbox_422(client, frozen_project):
    project_id, page_id = frozen_project
    response = client.post(
        obs_url(project_id),
        json={"geometry": {"page_id": page_id, "bbox": [50, 0, 10, 20]}, "values": {"n": 1}},
    )
    assert response.status_code == 422


def test_box_on_unknown_page_422(client, frozen_project):
    project_id, _ = frozen_project
    response = client.post(
        obs_url(project_id),
        json={"geometry": {"page_id": "nope", "bbox": [0, 0, 10, 20]}, "values": {"n": 1}},
    )
    assert response.status_code == 422


def test_invalid_values_422(client, frozen_project):
    project_id, _ = frozen_project
    assert client.post(obs_url(project_id), json={"values": {"n": 0, "side_m": 1}}).status_code == 422


def test_unknown_storey_422(client, frozen_project):
    project_id, _ = frozen_project
    response = client.post(obs_url(project_id), json={"storey": "Basement", "values": {"n": 1, "side_m": 1}})
    assert response.status_code == 422


def test_requires_current_frame_409(client, frozen_project):
    project_id, page_id = frozen_project
    scale_page(client, page_id, 2.0)
    response = client.post(obs_url(project_id), json={"values": {"n": 1, "side_m": 1}})
    assert response.status_code == 409
    assert response.json()["detail"] == "Freeze the frame first"


def test_update_and_delete(client, frozen_project):
    project_id, _ = frozen_project
    record = client.post(obs_url(project_id), json={"values": {"n": 1, "side_m": 1}}).json()
    updated = client.put(obs_url(project_id, record["id"]), json={"values": {"n": 5, "side_m": 1}})
    assert updated.status_code == 200 and updated.json()["values"]["n"] == 5
    assert element(client, project_id)["items"][0]["quantity"] == 5
    assert client.delete(obs_url(project_id, record["id"])).status_code == 204
    assert element(client, project_id)["observations"] == []
    assert client.delete(obs_url(project_id, record["id"])).status_code == 404


def test_check_issues_reported(client, frozen_project):
    project_id, _ = frozen_project
    client.post(obs_url(project_id), json={"values": {"n": 101, "side_m": 1}})
    assert [i["code"] for i in element(client, project_id)["issues"]] == ["provenance_unverified", "too_many"]


def test_create_many_is_all_or_nothing(client, frozen_project, conn):
    project_id, _ = frozen_project
    with pytest.raises(ObservationErrors) as error:
        create_many(
            conn,
            project_id,
            KEY,
            [{"values": {"n": 1, "side_m": 1}}, {"values": {"n": 0}}],
            "agent",
        )
    assert error.value.errors[0]["index"] == 1
    assert list_for(conn, project_id, KEY, 1) == []


def test_create_many_saves_agent_source(client, frozen_project, conn):
    project_id, _ = frozen_project
    records = create_many(conn, project_id, KEY, [{"storey": "Ground", "values": {"n": 2, "side_m": 1}}], "agent")
    conn.commit()
    assert records[0].source == "agent"
    assert element(client, project_id)["items"][0]["quantity"] == 2


def test_refreeze_carries_and_remeasures(client, frozen_project):
    project_id, page_id = frozen_project
    box = {"page_id": page_id, "bbox": [0, 0, 300, 50]}
    first = client.post(obs_url(project_id), json={"geometry": box, "values": {"n": 1}}).json()
    client.post(obs_url(project_id), json={"values": {"n": 4, "side_m": 0.5}})
    assert first["values"]["side_m"] == pytest.approx(3.0)

    scale_page(client, page_id, 2.0)  # 0.02 m per pixel
    client.post(f"/api/projects/{project_id}/frame/freeze")

    result = element(client, project_id)
    assert result["frame_version"] == 2
    by_n = {o["values"]["n"]: o for o in result["observations"]}
    assert by_n[1]["values"]["side_m"] == pytest.approx(6.0)
    assert by_n[1]["frame_version"] == 2 and by_n[1]["id"] != first["id"]
    assert by_n[4]["values"]["side_m"] == pytest.approx(0.5)


def test_quantify_crash_becomes_issue(client, frozen_project):
    project_id, _ = frozen_project
    client.post(obs_url(project_id), json={"values": {"n": 13, "side_m": 1}})
    result = element(client, project_id)
    assert result["items"] == []
    assert [(i["code"], i["severity"]) for i in result["issues"]] == [
        ("provenance_unverified", "error"),
        ("quantify_failed", "error"),
    ]


def test_element_before_freeze_is_empty(client, project_with_pages):
    project_id, _ = project_with_pages
    result = element(client, project_id)
    assert result["frame_version"] is None and result["observations"] == []


def test_agent_values_win_over_the_box(client, frozen_project, conn):
    project_id, page_id = frozen_project
    box = {"page_id": page_id, "bbox": [0, 0, 300, 50]}
    records = create_many(conn, project_id, KEY, [{"geometry": box, "values": {"n": 1, "side_m": 1.5}}], "agent")
    assert records[0].values["side_m"] == 1.5


def test_agent_box_fills_only_missing_values(client, frozen_project, conn):
    project_id, page_id = frozen_project
    box = {"page_id": page_id, "bbox": [0, 0, 300, 50]}
    records = create_many(conn, project_id, KEY, [{"geometry": box, "values": {"n": 1}}], "agent")
    assert records[0].values["side_m"] == pytest.approx(3.0)


def test_agent_on_unscaled_page_with_complete_values_is_saved(client, frozen_project_no_scale, conn):
    project_id, page_id = frozen_project_no_scale
    box = {"page_id": page_id, "bbox": [0, 0, 300, 50]}
    records = create_many(conn, project_id, KEY, [{"geometry": box, "values": {"n": 1, "side_m": 2.0}}], "agent")
    assert records[0].values["side_m"] == 2.0


def test_renamed_storey_after_refreeze_is_an_error(client, frozen_project):
    project_id, _ = frozen_project
    client.post(obs_url(project_id), json={"storey": "Ground", "values": {"n": 1, "side_m": 1}})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "GF", "level_m": 0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")
    issues = element(client, project_id)["issues"]
    assert [(i["code"], i["severity"]) for i in issues] == [
        ("provenance_unverified", "error"),
        ("unknown_storey", "error"),
    ]


def test_broken_measure_does_not_break_freeze(client, frozen_project, box_element):
    project_id, page_id = frozen_project
    client.post(
        obs_url(project_id), json={"geometry": {"page_id": page_id, "bbox": [0, 0, 300, 50]}, "values": {"n": 1}}
    )

    def broken(geometry, frame):
        raise ValueError("bug in measure")

    registry.unregister(KEY)
    registry.register(ElementSpec(**{**box_element.__dict__, "measure": broken}))
    response = client.post(f"/api/projects/{project_id}/frame/freeze")
    assert response.status_code == 200
    assert element(client, project_id)["observations"][0]["values"]["side_m"] == pytest.approx(3.0)


# Priority 2: Safe agent reruns and scoped replacement tests
def test_large_partial_agent_scope_preserves_other_scope_and_replaces_its_own_run(client, frozen_project, conn):
    project_id, page_id = frozen_project
    # Both targets exceed the former 50%-of-page threshold, but they are distinct runs.
    scope_a = Geometry(page_id=page_id, bbox=(0.0, 0.0, 600.0, 600.0))
    scope_b = Geometry(page_id=page_id, bbox=(200.0, 200.0, 800.0, 800.0))
    create_many(conn, project_id, KEY, [{"values": {"n": 2, "side_m": 1.0}}], "agent", replace_scope=scope_a)
    create_many(conn, project_id, KEY, [{"values": {"n": 3, "side_m": 1.0}}], "agent", replace_scope=scope_b)
    conn.commit()

    records = list_for(conn, project_id, KEY, 1)
    assert {record.values["n"] for record in records} == {2, 3}
    assert {tuple(record.agent_scope.bbox) for record in records if record.agent_scope} == {
        tuple(scope_a.bbox),
        tuple(scope_b.bbox),
    }

    create_many(conn, project_id, KEY, [{"values": {"n": 4, "side_m": 1.0}}], "agent", replace_scope=scope_b)
    conn.commit()
    records = list_for(conn, project_id, KEY, 1)
    assert {record.values["n"] for record in records} == {2, 4}


def test_agent_rerun_with_replace_scope_replaces_same_region_and_preserves_other_region(
    client, frozen_project, conn
):
    project_id, page_id = frozen_project
    box_a = Geometry(page_id=page_id, bbox=(0.0, 0.0, 100.0, 100.0))
    box_b = Geometry(page_id=page_id, bbox=(200.0, 200.0, 300.0, 300.0))

    # Run 1 on Region A: inserts 1 observation in Region A (n=2)
    create_many(
        conn,
        project_id,
        KEY,
        [{"geometry": box_a, "values": {"n": 2, "side_m": 1.0}}],
        "agent",
        replace_scope=box_a,
    )
    conn.commit()
    assert element(client, project_id)["items"][0]["quantity"] == 2
    assert len(element(client, project_id)["observations"]) == 1

    # Run 2 on Region B: inserts 1 observation in Region B (n=3)
    create_many(
        conn,
        project_id,
        KEY,
        [{"geometry": box_b, "values": {"n": 3, "side_m": 1.0}}],
        "agent",
        replace_scope=box_b,
    )
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 2
    assert element(client, project_id)["items"][0]["quantity"] == 5

    # Rerun on Region A: replaces Region A observation with n=4; Region B observation must be preserved!
    create_many(
        conn,
        project_id,
        KEY,
        [{"geometry": box_a, "values": {"n": 4, "side_m": 1.0}}],
        "agent",
        replace_scope=box_a,
    )
    conn.commit()
    res = element(client, project_id)
    assert len(res["observations"]) == 2  # Not 3! Region A was replaced, not duplicated.
    by_bbox = {tuple(o["geometry"]["bbox"]): o["values"]["n"] for o in res["observations"]}
    assert by_bbox[tuple(box_a.bbox)] == 4  # Replaced value in Region A
    assert by_bbox[tuple(box_b.bbox)] == 3  # Preserved value in Region B
    assert res["items"][0]["quantity"] == 7  # 4 + 3 = 7


def test_agent_rerun_preserves_manual_observations_in_same_region(client, frozen_project, conn):
    project_id, page_id = frozen_project
    box_a = Geometry(page_id=page_id, bbox=(0.0, 0.0, 100.0, 100.0))

    # Manual observation in Region A
    client.post(
        obs_url(project_id),
        json={"geometry": {"page_id": page_id, "bbox": [0, 0, 100, 100]}, "values": {"n": 10}},
    )
    assert element(client, project_id)["items"][0]["quantity"] == 10

    # Agent runs on Region A with replace_scope
    create_many(
        conn,
        project_id,
        KEY,
        [{"geometry": box_a, "values": {"n": 2, "side_m": 1.0}}],
        "agent",
        replace_scope=box_a,
    )
    conn.commit()

    res = element(client, project_id)
    assert len(res["observations"]) == 2
    sources = {o["source"]: o["values"]["n"] for o in res["observations"]}
    assert sources["manual"] == 10  # Manual observation is NEVER deleted
    assert sources["agent"] == 2
    assert res["items"][0]["quantity"] == 12


def test_agent_idempotency_guard_without_replace_scope(client, frozen_project, conn):
    project_id, _ = frozen_project

    # First agent submit without replace_scope
    create_many(conn, project_id, KEY, [{"values": {"n": 5, "side_m": 1.0}}], "agent")
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 1
    assert element(client, project_id)["items"][0]["quantity"] == 5

    # Re-running the exact same agent observation without replace_scope must not duplicate it
    create_many(conn, project_id, KEY, [{"values": {"n": 5, "side_m": 1.0}}], "agent")
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 1
    assert element(client, project_id)["items"][0]["quantity"] == 5


def test_agent_rerun_with_changed_marks_replaces_same_page_scope(client, frozen_project, conn):
    project_id, page_id = frozen_project
    scope = Geometry(page_id=page_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

    # Initial run: agent submits 2 observations without individual bbox (mark 'Bay 1', 'Bay 2')
    create_many(
        conn,
        project_id,
        KEY,
        [
            {"values": {"n": 2, "side_m": 1.0, "mark": "Bay 1"}},
            {"values": {"n": 3, "side_m": 1.0, "mark": "Bay 2"}},
        ],
        "agent",
        replace_scope=scope,
    )
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 2
    assert element(client, project_id)["items"][0]["quantity"] == 5

    # Rerun on same page/scope: agent submits with altered mark names ('Zone A', 'Zone B')
    create_many(
        conn,
        project_id,
        KEY,
        [
            {"values": {"n": 4, "side_m": 1.0, "mark": "Zone A"}},
            {"values": {"n": 6, "side_m": 1.0, "mark": "Zone B"}},
        ],
        "agent",
        replace_scope=scope,
    )
    conn.commit()
    res = element(client, project_id)
    # Must replace previous run on this page rather than accumulating duplicates (2, not 4!)
    assert len(res["observations"]) == 2
    ns = {o["values"]["n"] for o in res["observations"]}
    assert ns == {4, 6}
    assert res["items"][0]["quantity"] == 10


def test_agent_run_on_page2_does_not_delete_page1(client, project_with_pages, conn):
    project_id, pages = project_with_pages
    page1_id = pages[0]["id"]
    page2_id = pages[1]["id"]
    client.put(f"/api/pages/{page1_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/pages/{page2_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    scope1 = Geometry(page_id=page1_id, bbox=(0.0, 0.0, 1000.0, 1000.0))
    scope2 = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

    # Agent runs on Page 1: saves observation with mark "Slab 1"
    create_many(
        conn,
        project_id,
        KEY,
        [{"values": {"n": 2, "side_m": 1.0, "mark": "Slab 1"}}],
        "agent",
        replace_scope=scope1,
    )
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 1

    # Agent runs on Page 2: saves observation with mark "Slab 1" (identical mark!)
    create_many(
        conn,
        project_id,
        KEY,
        [{"values": {"n": 3, "side_m": 1.0, "mark": "Slab 1"}}],
        "agent",
        replace_scope=scope2,
    )
    conn.commit()

    # Both observations must coexist because they belong to different source pages!
    res = element(client, project_id)
    assert len(res["observations"]) == 2
    assert res["items"][0]["quantity"] == 5


def test_empty_submission_handling_deliberate_vs_accidental(client, frozen_project, conn):
    project_id, page_id = frozen_project
    scope = Geometry(page_id=page_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

    # Initial observation
    create_many(
        conn,
        project_id,
        KEY,
        [{"storey": "Ground", "values": {"n": 7, "side_m": 1.0}}],
        "agent",
        replace_scope=scope,
    )
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 1

    # Accidental/malformed empty submission (allow_empty_replacement=False): MUST NOT delete existing
    res_empty = create_many(
        conn,
        project_id,
        KEY,
        [],
        "agent",
        replace_scope=scope,
        allow_empty_replacement=False,
    )
    conn.commit()
    assert res_empty == []
    assert len(element(client, project_id)["observations"]) == 1

    # Deliberate empty submission (allow_empty_replacement=True): safely clears the scoped observations
    create_many(
        conn,
        project_id,
        KEY,
        [],
        "agent",
        replace_scope=scope,
        allow_empty_replacement=True,
        replace_storeys={"Ground"},
    )
    conn.commit()
    assert len(element(client, project_id)["observations"]) == 0


def test_legacy_observations_without_geometry_remain_readable(client, frozen_project, conn):
    project_id, _ = frozen_project
    legacy_id = "legacy_obs_123"
    conn.execute(
        "INSERT INTO observations "
        "(id, project_id, element, frame_version, storey, source, geometry_json, "
        "values_json, created_at, source_page_id) "
        "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, '2026-01-01T00:00:00Z', NULL)",
        (legacy_id, project_id, KEY, 1, "Ground", "agent", '{"n": 8, "side_m": 2.0}'),
    )
    conn.commit()

    records = list_for(conn, project_id, KEY, 1)
    assert any(r.id == legacy_id for r in records)
    rec = next(r for r in records if r.id == legacy_id)
    assert rec.geometry is None
    assert rec.source_page_id is None
    assert rec.values["n"] == 8


def test_source_page_id_migration_on_pre_existing_sqlite_db():
    import sqlite3

    from app.db import init_db

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    # Create observations table matching pre-migration legacy schema without source_page_id
    conn.execute(
        """
        CREATE TABLE observations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            element TEXT NOT NULL,
            frame_version INTEGER NOT NULL,
            storey TEXT,
            source TEXT NOT NULL,
            geometry_json TEXT,
            values_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO observations VALUES ('old_1', 'p1', 'slab', 1, 'L1', 'agent', NULL, '{}', '2026-01-01')"
    )
    conn.commit()

    # Pre-migration verification
    cols_before = [r["name"] for r in conn.execute("PRAGMA table_info(observations)").fetchall()]
    assert "source_page_id" not in cols_before

    # Run init_db to trigger migration
    init_db(conn)

    # Post-migration verification
    cols_after = [r["name"] for r in conn.execute("PRAGMA table_info(observations)").fetchall()]
    assert "source_page_id" in cols_after
    assert "agent_scope_json" in cols_after

    # Existing record preserved with source_page_id == None
    row = conn.execute("SELECT * FROM observations WHERE id = 'old_1'").fetchone()
    assert row["id"] == "old_1"
    assert row["source_page_id"] is None
    assert row["agent_scope_json"] is None

    # Idempotency check: running init_db again causes no error
    init_db(conn)
