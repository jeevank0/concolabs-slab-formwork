"""Regression test for the exact frame-freeze + scoped-replacement bug.

Scenario: Observations created on frame v2 for a specific page are carried forward
to frame v3 by on_frame_frozen(). The agent then re-runs on the same page with
replace_scope. Without the fix, the carried-forward observations would have
source_page_id=NULL and would survive the replacement, causing duplicate accumulation.
"""

import json

import pytest
from pydantic import BaseModel, Field

from app.db import new_id, now
from app.modules.takeoff import registry
from app.modules.takeoff.contracts import BoqItem, ElementSpec, Geometry
from app.modules.takeoff.observations import create_many, list_for

KEY = "frame_rerun_test"


class SimpleObs(BaseModel):
    mark: str = Field(min_length=1)
    length_m: float = Field(gt=0, default=1.0)
    width_m: float = Field(gt=0, default=1.0)
    thickness_m: float = Field(gt=0, default=0.2)


def quantify(observed, frame):
    return [
        BoqItem(
            id=f"{KEY}:item",
            element=KEY,
            section="Test",
            description="Test",
            quantity=len(observed),
            unit="nr",
            storey=None,
            observation_ids=[o.record.id for o in observed],
            basis=str(len(observed)),
        )
    ]


def check(observed, items, frame):
    return []


@pytest.fixture(autouse=True)
def register_test_element():
    spec = registry.register(
        ElementSpec(
            key=KEY,
            display_name="Frame Rerun Test",
            section="Test",
            observation_model=SimpleObs,
            quantify=quantify,
            check=check,
        )
    )
    yield spec
    registry.unregister(KEY)


def _setup_multipage_project(client, pages=6):
    """Create a project with multiple pages, scaled, with a storey, and frozen."""
    from tests.helpers import make_pdf, new_project, upload

    project_id = new_project(client)
    upload(client, project_id, make_pdf(pages))
    all_pages = client.get(f"/api/projects/{project_id}/pages").json()
    for p in all_pages:
        client.put(f"/api/pages/{p['id']}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")
    return project_id, all_pages


class TestFrameFreezeReplacementBug:
    """Regression test for the exact BEDROOM1 scenario."""

    def test_frame_carry_forward_preserves_source_page_id(self, client, conn):
        """on_frame_frozen must carry source_page_id to the new frame version."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]  # page_index=1 (logical page 2)

        scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Agent submits 7 observations on page 2 under frame v1
        items = [
            {"values": {"mark": f"Zone {i}", "length_m": 10.0, "width_m": 5.0, "thickness_m": 0.2}}
            for i in range(7)
        ]
        records_v1 = create_many(conn, project_id, KEY, items, "agent", replace_scope=scope)
        conn.commit()
        assert len(records_v1) == 7
        # Verify all have source_page_id set
        for r in records_v1:
            assert r.source_page_id == page2_id

        # Re-freeze frame (simulating scale change or storey edit)
        page1_id = pages[0]["id"]
        client.put(f"/api/pages/{page1_id}/scale", json={"method": "ratio", "denominator": 50})
        resp = client.post(f"/api/projects/{project_id}/frame/freeze")
        assert resp.status_code == 200

        # Check that carried-forward observations on frame v2 have source_page_id preserved
        v2_records = list_for(conn, project_id, KEY, 2)
        assert len(v2_records) == 7
        for r in v2_records:
            assert r.source_page_id == page2_id, (
                f"Observation {r.id} (mark={r.values.get('mark')}) lost source_page_id during frame freeze"
            )

    def test_rerun_after_freeze_replaces_carried_forward_observations(self, client, conn):
        """The exact BEDROOM1 bug: agent reruns after frame freeze should replace old observations."""
        project_id, pages = _setup_multipage_project(client)
        page1_id = pages[0]["id"]
        page2_id = pages[1]["id"]

        scope_page2 = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))
        scope_page1 = Geometry(page_id=page1_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Step 1: Agent submits 7 observations on page 2, frame v1
        items_v1 = [
            {"values": {"mark": "Central slab zone B-F / 1-2", "length_m": 10.7, "width_m": 5.2, "thickness_m": 0.2}},
            {"values": {"mark": "Central slab zone B-F / 2-3", "length_m": 10.7, "width_m": 5.2, "thickness_m": 0.254}},
            {"values": {"mark": "West slab zone A-B / 2-3", "length_m": 6.7, "width_m": 5.2, "thickness_m": 0.254}},
            {"values": {"mark": "East slab zone F-G / 2-3", "length_m": 6.7, "width_m": 5.2, "thickness_m": 0.254}},
            {"values": {"mark": "West slab zone A-B / 4-5", "length_m": 6.7, "width_m": 5.2, "thickness_m": 0.254}},
            {"values": {"mark": "Central slab zone B-F / 4-5", "length_m": 10.7, "width_m": 5.2, "thickness_m": 0.254}},
            {"values": {"mark": "East slab zone F-G / 4-5", "length_m": 6.7, "width_m": 5.2, "thickness_m": 0.254}},
        ]
        create_many(conn, project_id, KEY, items_v1, "agent", replace_scope=scope_page2)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 7

        # Step 2: Agent submits 2 observations on page 1, frame v1
        items_page1 = [
            {"values": {"mark": "Ground floor slab A", "length_m": 8.0, "width_m": 4.0, "thickness_m": 0.2}},
        ]
        create_many(conn, project_id, KEY, items_page1, "agent", replace_scope=scope_page1)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 8

        # Step 3: Add a manual observation on page 2
        client.post(
            f"/api/projects/{project_id}/elements/{KEY}/observations",
            json={
                "storey": "Ground",
                "values": {"mark": "Manual check", "length_m": 3.0, "width_m": 2.0, "thickness_m": 0.15},
            },
        )
        assert len(list_for(conn, project_id, KEY, 1)) == 9

        # Step 4: Re-freeze frame (simulates v2->v3 transition)
        client.put(f"/api/pages/{page1_id}/scale", json={"method": "ratio", "denominator": 50})
        resp = client.post(f"/api/projects/{project_id}/frame/freeze")
        assert resp.status_code == 200

        v2_records = list_for(conn, project_id, KEY, 2)
        assert len(v2_records) == 9  # All 9 carried forward

        # Step 5: Agent re-runs on page 2 with DIFFERENT marks, submitting only 2 observations
        items_v2 = [
            {"values": {"mark": "Bay B-F / 2-3", "length_m": 10.7, "width_m": 5.2, "thickness_m": 0.254}},
            {"values": {"mark": "Bay B-F / 4-5", "length_m": 10.7, "width_m": 5.2, "thickness_m": 0.254}},
        ]
        records_new = create_many(conn, project_id, KEY, items_v2, "agent", replace_scope=scope_page2)
        conn.commit()

        # Assert: exactly 2 new agent observations for page 2
        assert len(records_new) == 2

        # Total observations on frame v2:
        # - 2 new agent observations on page 2 (replaced the 7 old ones)
        # - 1 agent observation on page 1 (preserved)
        # - 1 manual observation (preserved)
        # = 4 total
        all_v2 = list_for(conn, project_id, KEY, 2)
        assert len(all_v2) == 4, f"Expected 4 observations, got {len(all_v2)}: {[r.values.get('mark') for r in all_v2]}"

        # Verify the manual observation is preserved
        manual_obs = [r for r in all_v2 if r.source == "manual"]
        assert len(manual_obs) == 1
        assert manual_obs[0].values["mark"] == "Manual check"

        # Verify page 1 observation is preserved
        page1_obs = [r for r in all_v2 if r.source_page_id == page1_id]
        assert len(page1_obs) == 1
        assert page1_obs[0].values["mark"] == "Ground floor slab A"

        # Verify only the 2 new agent observations on page 2
        page2_agent = [r for r in all_v2 if r.source == "agent" and r.source_page_id == page2_id]
        assert len(page2_agent) == 2
        marks = {r.values["mark"] for r in page2_agent}
        assert marks == {"Bay B-F / 2-3", "Bay B-F / 4-5"}

    def test_third_rerun_is_stable(self, client, conn):
        """Running agent a third time should produce stable results (no accumulation)."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]
        scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Run 1: 3 observations
        items_1 = [
            {"values": {"mark": f"Slab {i}", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2}}
            for i in range(3)
        ]
        create_many(conn, project_id, KEY, items_1, "agent", replace_scope=scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 3

        # Run 2: 2 observations (completely different marks)
        items_2 = [
            {"values": {"mark": "Bay A", "length_m": 10.0, "width_m": 5.0, "thickness_m": 0.25}},
            {"values": {"mark": "Bay B", "length_m": 8.0, "width_m": 4.0, "thickness_m": 0.25}},
        ]
        create_many(conn, project_id, KEY, items_2, "agent", replace_scope=scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 2

        # Run 3: same 2 observations again (stability check)
        create_many(conn, project_id, KEY, items_2, "agent", replace_scope=scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 2

        # Run 4: 1 observation (reduction)
        items_4 = [{"values": {"mark": "Combined Bay", "length_m": 18.0, "width_m": 5.0, "thickness_m": 0.25}}]
        create_many(conn, project_id, KEY, items_4, "agent", replace_scope=scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 1

    def test_other_element_observations_preserved(self, client, conn):
        """Replacing slab_formwork observations must not touch other elements."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]
        scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Agent submits for our test element
        items = [{"values": {"mark": "Test 1", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2}}]
        create_many(conn, project_id, KEY, items, "agent", replace_scope=scope)
        conn.commit()

        # Insert an observation for a different element directly
        conn.execute(
            "INSERT INTO observations (id, project_id, element, frame_version, storey, source, geometry_json, "
            "values_json, created_at, source_page_id) VALUES (?, ?, ?, 1, 'Ground', 'agent', NULL, ?, ?, ?)",
            (new_id(), project_id, "other_element", json.dumps({"mark": "Other", "n": 1}), now(), page2_id),
        )
        conn.commit()

        # Re-run agent for our element — must not touch other_element
        items_new = [{"values": {"mark": "Test 2", "length_m": 6.0, "width_m": 4.0, "thickness_m": 0.25}}]
        create_many(conn, project_id, KEY, items_new, "agent", replace_scope=scope)
        conn.commit()

        # Verify other element's observation still exists
        other_obs = conn.execute(
            "SELECT * FROM observations WHERE project_id = ? AND element = 'other_element'", (project_id,)
        ).fetchall()
        assert len(other_obs) == 1

    def test_partial_bbox_rerun_preserves_broader_scope(self, client, conn):
        """A partial rerun preserves observations from a distinct broader run target."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]

        full_scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))
        left_scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 500.0, 1000.0))

        box_left = {"page_id": page2_id, "bbox": [100.0, 100.0, 400.0, 400.0]}
        box_right = {"page_id": page2_id, "bbox": [600.0, 100.0, 900.0, 400.0]}

        # Agent submits 2 observations: one on the left, one on the right (with geometry)
        items = [
            {
                "geometry": box_left,
                "values": {"mark": "Left slab", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2},
            },
            {
                "geometry": box_right,
                "values": {"mark": "Right slab", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2},
            },
        ]
        create_many(conn, project_id, KEY, items, "agent", replace_scope=full_scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 2

        # The partial target is different provenance from the full-sheet target.
        new_left = [
            {
                "geometry": box_left,
                "values": {"mark": "Left slab v2", "length_m": 6.0, "width_m": 3.5, "thickness_m": 0.25},
            },
        ]
        create_many(conn, project_id, KEY, new_left, "agent", replace_scope=left_scope)
        conn.commit()

        all_obs = list_for(conn, project_id, KEY, 1)
        assert len(all_obs) == 3
        marks = {r.values["mark"] for r in all_obs}
        assert marks == {"Left slab", "Left slab v2", "Right slab"}

    def test_transactional_insert_failure_rolls_back_deletion(self, client, conn, monkeypatch):
        """If insertion fails after deletion, the deletion must be rolled back."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]
        scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Initial observation
        items = [{"values": {"mark": "Existing", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2}}]
        create_many(conn, project_id, KEY, items, "agent", replace_scope=scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 1

        # Simulate an unexpected database error during _insert
        import app.modules.takeoff.observations as obs_module

        real_insert = obs_module._insert

        def failing_insert(*args, **kwargs):
            raise RuntimeError("Simulated crash during DB insertion")

        monkeypatch.setattr(obs_module, "_insert", failing_insert)

        items_new = [{"values": {"mark": "Replacement", "length_m": 6.0, "width_m": 4.0, "thickness_m": 0.25}}]
        with pytest.raises(RuntimeError, match="Simulated crash"):
            create_many(conn, project_id, KEY, items_new, "agent", replace_scope=scope)

        # Deletion must be rolled back by savepoint: old observation is preserved intact!
        obs_after = list_for(conn, project_id, KEY, 1)
        assert len(obs_after) == 1
        assert obs_after[0].values["mark"] == "Existing"

        # Restore _insert and verify successful replacement works
        monkeypatch.setattr(obs_module, "_insert", real_insert)
        create_many(conn, project_id, KEY, items_new, "agent", replace_scope=scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 1
        assert list_for(conn, project_id, KEY, 1)[0].values["mark"] == "Replacement"

    def test_legacy_null_page_id_preserved_without_evidence(self, client, conn):
        """Handle legacy NULL page IDs safely: preserve if no defensible evidence associates it with target page."""
        project_id, pages = _setup_multipage_project(client, pages=4)
        page2_id = pages[1]["id"]
        scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Insert a legacy observation with source_page_id=NULL and no page clues
        legacy_id = new_id()
        conn.execute(
            "INSERT INTO observations (id, project_id, element, frame_version, storey, source, geometry_json, "
            "values_json, created_at, source_page_id) VALUES (?, ?, ?, 1, 'Ground', 'agent', NULL, ?, ?, NULL)",
            (legacy_id, project_id, KEY, json.dumps({"mark": "Legacy Obs", "length_m": 4.0, "width_m": 2.0}), now()),
        )
        conn.commit()

        # Agent runs on Page 2 with replace_scope
        items_new = [{"values": {"mark": "Page 2 Slab", "length_m": 8.0, "width_m": 5.0, "thickness_m": 0.25}}]
        create_many(conn, project_id, KEY, items_new, "agent", replace_scope=scope)
        conn.commit()

        # The legacy observation must be preserved, NOT assumed to be Page 2 and deleted!
        all_obs = list_for(conn, project_id, KEY, 1)
        assert len(all_obs) == 2
        legacy = next(r for r in all_obs if r.id == legacy_id)
        assert legacy.values["mark"] == "Legacy Obs"
        assert legacy.source_page_id is None

    def test_repeated_identical_runs_idempotent(self, client, conn):
        """Repeated identical submissions produce identical state (idempotency)."""
        project_id, pages = _setup_multipage_project(client)
        page1_id = pages[0]["id"]
        scope = Geometry(page_id=page1_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        items = [
            {"values": {"mark": "S1", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2}},
            {"values": {"mark": "S2", "length_m": 6.0, "width_m": 4.0, "thickness_m": 0.2}},
        ]

        # First run
        run1 = create_many(conn, project_id, KEY, items, "agent", replace_scope=scope)
        conn.commit()
        assert len(run1) == 2
        marks1 = {r.values["mark"] for r in list_for(conn, project_id, KEY, 1)}

        # Second identical run
        run2 = create_many(conn, project_id, KEY, items, "agent", replace_scope=scope)
        conn.commit()
        assert len(run2) == 2
        marks2 = {r.values["mark"] for r in list_for(conn, project_id, KEY, 1)}

        assert marks1 == marks2 == {"S1", "S2"}
        assert len(list_for(conn, project_id, KEY, 1)) == 2

    def test_empty_replacement_clears_target_scope_only(self, client, conn):
        """Deliberate empty scan (allow_empty_replacement=True) clears only target page, not other pages."""
        project_id, pages = _setup_multipage_project(client)
        page1_id = pages[0]["id"]
        page2_id = pages[1]["id"]
        scope1 = Geometry(page_id=page1_id, bbox=(0.0, 0.0, 1000.0, 1000.0))
        scope2 = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Add observations on Page 1 and Page 2
        item_p1 = [{"storey": "Ground", "values": {"mark": "P1", "length_m": 5.0, "width_m": 3.0}}]
        item_p2 = [{"storey": "Ground", "values": {"mark": "P2", "length_m": 6.0, "width_m": 4.0}}]
        create_many(conn, project_id, KEY, item_p1, "agent", replace_scope=scope1)
        create_many(conn, project_id, KEY, item_p2, "agent", replace_scope=scope2)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 2

        # Deliberate empty scan on Page 2
        create_many(
            conn,
            project_id,
            KEY,
            [],
            "agent",
            replace_scope=scope2,
            allow_empty_replacement=True,
            replace_storeys={"Ground"},
        )
        conn.commit()

        # Page 1 must remain intact, Page 2 cleared
        remaining = list_for(conn, project_id, KEY, 1)
        assert len(remaining) == 1
        assert remaining[0].source_page_id == page1_id
        assert remaining[0].values["mark"] == "P1"

    def test_grouped_bay_unverified_equivalence_validation_error(self):
        """Observations with count > 1 grouping symmetrical bays without equivalence fail check with error."""
        import app.modules.takeoff.elements.slab_formwork as slab_module
        from app.modules.takeoff.contracts import ObservationRecord, Observed

        rec = ObservationRecord(
            id="obs_grouped",
            project_id="p1",
            element=slab_module.KEY,
            frame_version=1,
            storey="Ground",
            source="agent",
            source_page_id="page_1",
            geometry=None,
            created_at=now(),
            values={
                "mark": "Slab panel A-B / 1-2 and F-G / 1-2",
                "length_m": 6.7,
                "width_m": 5.2,
                "thickness_m": 0.2,
                "count": 2,
                "notes": "Symmetrical outer grid panels. Recesses not dimensioned.",
            },
        )
        observed = [Observed(record=rec, data=slab_module.SlabFormwork.model_validate(rec.values))]
        frame = None  # Mock frame
        items = slab_module.quantify(observed, frame)
        issues = slab_module.check(observed, items, frame)

        # Must report grouped_bay_unverified_equivalence error
        errs = [i for i in issues if i.code == "grouped_bay_unverified_equivalence"]
        assert len(errs) == 1
        assert errs[0].severity == "error"

    def test_overlapping_bay_references_emit_warning(self):
        """Two observations with different marks identifying the same grid bay emit overlapping warning."""
        import app.modules.takeoff.elements.slab_formwork as slab_module
        from app.modules.takeoff.contracts import ObservationRecord, Observed

        rec1 = ObservationRecord(
            id="obs1",
            project_id="p1",
            element=slab_module.KEY,
            frame_version=1,
            storey="Ground",
            source="agent",
            source_page_id="page_1",
            geometry=None,
            created_at=now(),
            values={
                "mark": "Bay B-F/1-2",
                "length_m": 10.7,
                "width_m": 5.2,
                "thickness_m": 0.254,
                "notes": "Grid B-F / 1-2",
            },
        )
        rec2 = ObservationRecord(
            id="obs2",
            project_id="p1",
            element=slab_module.KEY,
            frame_version=1,
            storey="Ground",
            source="agent",
            source_page_id="page_1",
            geometry=None,
            created_at=now(),
            values={
                "mark": "Central slab zone B-F / 1-2",
                "length_m": 10.7,
                "width_m": 5.2,
                "thickness_m": 0.203,
                "notes": "Grid B-F / 1-2",
            },
        )
        observed = [
            Observed(record=rec1, data=slab_module.SlabFormwork.model_validate(rec1.values)),
            Observed(record=rec2, data=slab_module.SlabFormwork.model_validate(rec2.values)),
        ]
        items = slab_module.quantify(observed, None)
        issues = slab_module.check(observed, items, None)

        overlap_issues = [i for i in issues if i.code == "overlapping_bay_reference"]
        assert len(overlap_issues) == 1
        assert overlap_issues[0].severity == "warning"

    def test_boq_deterministic_for_identical_observations(self):
        """BOQ calculation produces identical deterministic output for the same observations."""
        import app.modules.takeoff.elements.slab_formwork as slab_module
        from app.modules.takeoff.contracts import ObservationRecord, Observed

        rec = ObservationRecord(
            id="obs_det",
            project_id="p1",
            element=slab_module.KEY,
            frame_version=1,
            storey="Ground",
            source="agent",
            source_page_id="page_1",
            geometry=None,
            created_at=now(),
            values={
                "mark": "Panel 1",
                "length_m": 8.0,
                "width_m": 5.0,
                "thickness_m": 0.25,
                "beam_deduction_m2": 2.0,
                "exposed_edge_length_m": 10.0,
            },
        )
        observed = [Observed(record=rec, data=slab_module.SlabFormwork.model_validate(rec.values))]
        items1 = slab_module.quantify(observed, None)
        items2 = slab_module.quantify(observed, None)

        assert len(items1) == len(items2)
        for it1, it2 in zip(items1, items2, strict=True):
            assert it1.id == it2.id
            assert it1.quantity == it2.quantity
            assert it1.item_code == it2.item_code
            assert it1.basis == it2.basis

    def test_rerun_preserves_other_storeys_on_same_page(self, client, conn):
        """Observations from other storeys on the same page remain untouched during scoped rerun."""
        project_id, pages = _setup_multipage_project(client)
        page1_id = pages[0]["id"]
        scope = Geometry(page_id=page1_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Add First Floor storey to frame
        client.put(
            f"/api/projects/{project_id}/storeys",
            json=[{"name": "Ground", "level_m": 0.0}, {"name": "First Floor", "level_m": 3.5}],
        )
        client.post(f"/api/projects/{project_id}/frame/freeze")

        # Step 1: Agent submits Ground storey observation on page 1
        items_ground = [
            {"storey": "Ground", "values": {"mark": "Ground Bay", "length_m": 5.0, "width_m": 3.0, "thickness_m": 0.2}},
        ]
        create_many(conn, project_id, KEY, items_ground, "agent", replace_scope=scope)
        conn.commit()

        # Step 2: Agent submits First Floor storey observation on page 1
        items_first = [
            {
                "storey": "First Floor",
                "values": {"mark": "First Floor Bay", "length_m": 6.0, "width_m": 4.0, "thickness_m": 0.25},
            },
        ]
        create_many(conn, project_id, KEY, items_first, "agent", replace_scope=scope)
        conn.commit()

        all_obs = list_for(conn, project_id, KEY, 2)
        assert len(all_obs) == 2

        # Step 3: Agent re-runs only for First Floor with a new mark
        items_first_v2 = [
            {
                "storey": "First Floor",
                "values": {"mark": "First Floor Bay v2", "length_m": 7.0, "width_m": 4.5, "thickness_m": 0.25},
            },
        ]
        create_many(conn, project_id, KEY, items_first_v2, "agent", replace_scope=scope)
        conn.commit()

        # Ground storey observation MUST remain untouched!
        all_obs_after = list_for(conn, project_id, KEY, 2)
        assert len(all_obs_after) == 2
        storeys = {r.storey: r.values["mark"] for r in all_obs_after}
        assert storeys["Ground"] == "Ground Bay"
        assert storeys["First Floor"] == "First Floor Bay v2"

    def test_sub_box_rerun_preserves_prior_broad_scope_observations(self, client, conn):
        """A new target box never guesses which observations a broader run produced."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]
        # Full sheet is 1000x1000, sub-box is 200x200 (less than 50% of page)
        sub_scope = Geometry(page_id=page2_id, bbox=(100.0, 100.0, 300.0, 300.0))

        # Initial full sheet has Bay 1-2 and Bay 5-6
        items_initial = [
            {"values": {"mark": "Bay B-F/1-2", "length_m": 10.0, "width_m": 5.0, "thickness_m": 0.25}},
            {"values": {"mark": "Bay B-F/5-6", "length_m": 10.0, "width_m": 5.0, "thickness_m": 0.25}},
        ]
        full_scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))
        create_many(conn, project_id, KEY, items_initial, "agent", replace_scope=full_scope)
        conn.commit()
        assert len(list_for(conn, project_id, KEY, 1)) == 2

        # Re-run targeted to a sub-box, only updating Bay B-F/1-2
        items_sub = [
            {"values": {"mark": "Bay B-F/1-2", "length_m": 10.5, "width_m": 5.2, "thickness_m": 0.25}},
        ]
        create_many(conn, project_id, KEY, items_sub, "agent", replace_scope=sub_scope)
        conn.commit()

        # The full-sheet run is distinct provenance; both its observations remain.
        obs = list_for(conn, project_id, KEY, 1)
        assert len(obs) == 3
        assert {r.values["mark"] for r in obs} == {"Bay B-F/1-2", "Bay B-F/5-6"}
        assert sum(r.values["mark"] == "Bay B-F/1-2" for r in obs) == 2
        assert any(r.values["mark"] == "Bay B-F/1-2" and r.values["length_m"] == 10.5 for r in obs)

    def test_review_counts_and_boq_pipeline_on_replacement(self, client, conn):
        """Review counts, confirmation status, and BOQ reflect observation replacement end-to-end."""
        project_id, pages = _setup_multipage_project(client)
        page2_id = pages[1]["id"]
        scope = Geometry(page_id=page2_id, bbox=(0.0, 0.0, 1000.0, 1000.0))

        # Initial run: 4 observations
        items_4 = [
            {"storey": "Ground", "values": {"mark": f"Bay {i}", "length_m": 5.0, "width_m": 2.0, "thickness_m": 0.2}}
            for i in range(4)
        ]
        create_many(conn, project_id, KEY, items_4, "agent", replace_scope=scope)
        conn.commit()

        # Review endpoint shows 4 observations, status open
        review_data = client.get(f"/api/projects/{project_id}/review").json()
        row = next(r for r in review_data if r["element"] == KEY)
        assert row["observation_count"] == 4
        assert row["status"] == "open"

        # BOQ before confirmation is empty
        boq_data = client.get(f"/api/projects/{project_id}/boq").json()
        assert len(boq_data) == 0

        # Confirm the element
        conf_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
        assert conf_resp.status_code == 200

        # Review endpoint now shows status confirmed
        review_data = client.get(f"/api/projects/{project_id}/review").json()
        row = next(r for r in review_data if r["element"] == KEY)
        assert row["status"] == "confirmed"

        # BOQ now contains 4 items
        boq_data = client.get(f"/api/projects/{project_id}/boq").json()
        assert len(boq_data) == 1
        assert boq_data[0]["quantity"] == 4.0

        # Rerun replacing with 2 observations
        items_2 = [
            {"storey": "Ground", "values": {"mark": "New Bay 1", "length_m": 5.0, "width_m": 2.0, "thickness_m": 0.2}},
            {"storey": "Ground", "values": {"mark": "New Bay 2", "length_m": 5.0, "width_m": 2.0, "thickness_m": 0.2}},
        ]
        create_many(conn, project_id, KEY, items_2, "agent", replace_scope=scope)
        conn.commit()

        # Review status becomes stale because observations hash changed!
        review_data = client.get(f"/api/projects/{project_id}/review").json()
        row = next(r for r in review_data if r["element"] == KEY)
        assert row["observation_count"] == 2
        assert row["status"] == "stale"

        # BOQ excludes stale unconfirmed element
        boq_stale = client.get(f"/api/projects/{project_id}/boq").json()
        assert len(boq_stale) == 0

        # Re-confirm
        client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
        review_data = client.get(f"/api/projects/{project_id}/review").json()
        row = next(r for r in review_data if r["element"] == KEY)
        assert row["status"] == "confirmed"

        # BOQ now has 2 items
        boq_new = client.get(f"/api/projects/{project_id}/boq").json()
        assert len(boq_new) == 1
        assert boq_new[0]["quantity"] == 2.0

