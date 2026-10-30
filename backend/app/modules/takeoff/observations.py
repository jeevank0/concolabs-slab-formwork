"""Observations: the facts read from drawings for one element.

Observations belong to the frame version they were made on. Only observations of the
current frame can be added, changed or removed.
"""

import json
import sqlite3
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import ValidationError

from ...db import new_id, now
from ..pre.frame import Frame, ScaleMissing, current_frame
from . import registry
from .contracts import ElementSpec, Geometry, ObservationIn, ObservationRecord

Source = Literal["agent", "manual"]


def _provenance(
    geometry: Geometry | None, agent_scope: Geometry | None, storey: str | None
) -> tuple[str, str]:
    """Return only evidence that is directly stored with the observation.

    Storey labels are valid only when they are in the frozen frame; source evidence
    must still identify the drawing page. Never infer either fact from names, notes,
    page order, or similar heuristics.
    """
    if storey is None:
        return "unresolved", "Storey is not assigned."
    if geometry is not None:
        return "verified", f"Observation geometry on page {geometry.page_id}; storey {storey}."
    if agent_scope is not None:
        return "verified", f"Agent target scope on page {agent_scope.page_id}; storey {storey}."
    return "unresolved", "No source-page geometry or agent target scope is recorded."


class ObservationErrors(Exception):
    """Raised by create_many. Each error has the index of the item it belongs to."""

    def __init__(self, errors: list[dict[str, Any]]):
        super().__init__(f"{len(errors)} invalid observation(s)")
        self.errors = errors


def _validation_detail(error: ValidationError) -> list[dict[str, Any]]:
    return error.errors(include_url=False, include_context=False, include_input=False)


def _prepare(spec: ElementSpec, frame: Frame, item: ObservationIn, source: Source) -> dict[str, Any]:
    """Validate one observation against the frame and the element. Returns the values to store.

    For manual entry the drawn box is the source of truth, so measured values replace typed
    ones. For the agent, values it read from the drawing win and the box only fills gaps.
    """
    if item.storey is not None and item.storey not in frame.storey_names():
        raise HTTPException(status_code=422, detail=f"Unknown storey: {item.storey}")
    values = dict(item.values)
    if item.geometry is not None:
        if item.geometry.page_id not in frame.pages:
            raise HTTPException(status_code=422, detail="Unknown page")
        if spec.measure is not None:
            try:
                measured = spec.measure(item.geometry, frame)
            except ScaleMissing:
                if source == "manual":
                    raise HTTPException(status_code=409, detail="Set the scale for this page first") from None
                measured = {}
            values = {**measured, **values} if source == "agent" else {**values, **measured}
    try:
        return spec.observation_model.model_validate(values).model_dump(mode="json")
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=_validation_detail(error)) from None


def _record(row: sqlite3.Row) -> ObservationRecord:
    geom_dict = json.loads(row["geometry_json"]) if row["geometry_json"] else None
    scope_dict = (
        json.loads(row["agent_scope_json"])
        if "agent_scope_json" in row.keys() and row["agent_scope_json"]
        else None
    )
    source_page_id = row["source_page_id"] if "source_page_id" in row.keys() else None
    if source_page_id is None and geom_dict:
        source_page_id = geom_dict.get("page_id")
    provenance_status, provenance_evidence = _provenance(
        Geometry.model_validate(geom_dict) if geom_dict else None,
        Geometry.model_validate(scope_dict) if scope_dict else None,
        row["storey"],
    )
    if "provenance_status" in row.keys() and row["provenance_status"]:
        provenance_status = row["provenance_status"]
    if "provenance_evidence" in row.keys() and row["provenance_evidence"]:
        provenance_evidence = row["provenance_evidence"]
    return ObservationRecord(
        id=row["id"],
        project_id=row["project_id"],
        element=row["element"],
        frame_version=row["frame_version"],
        storey=row["storey"],
        source=row["source"],
        geometry=geom_dict,
        values=json.loads(row["values_json"]),
        created_at=row["created_at"],
        source_page_id=source_page_id,
        provenance_status=provenance_status,
        provenance_evidence=provenance_evidence,
        lifecycle_status=row["lifecycle_status"] if "lifecycle_status" in row.keys() else "active",
        retirement_reason=row["retirement_reason"] if "retirement_reason" in row.keys() else None,
        retired_at=row["retired_at"] if "retired_at" in row.keys() else None,
        agent_scope=scope_dict,
    )


def _insert(
    conn: sqlite3.Connection,
    project_id: str,
    element: str,
    frame_version: int,
    storey: str | None,
    source: str,
    geometry: Geometry | None,
    values: dict[str, Any],
    source_page_id: str | None = None,
    agent_scope: Geometry | None = None,
) -> str:
    observation_id = new_id()
    effective_page_id = source_page_id or (geometry.page_id if geometry else None)
    provenance_status, provenance_evidence = _provenance(geometry, agent_scope, storey)
    conn.execute(
        "INSERT INTO observations"
        " (id, project_id, element, frame_version, storey, source, geometry_json, "
        "values_json, created_at, source_page_id, provenance_status, provenance_evidence, agent_scope_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            observation_id,
            project_id,
            element,
            frame_version,
            storey,
            source,
            geometry.model_dump_json() if geometry else None,
            json.dumps(values),
            now(),
            effective_page_id,
            provenance_status,
            provenance_evidence,
            agent_scope.model_dump_json() if agent_scope else None,
        ),
    )
    return observation_id


def _scope_contains(outer: Geometry, inner: Geometry) -> bool:
    """True only when two scopes are on one page and outer fully covers inner."""
    return (
        outer.page_id == inner.page_id
        and outer.bbox[0] <= inner.bbox[0]
        and outer.bbox[1] <= inner.bbox[1]
        and outer.bbox[2] >= inner.bbox[2]
        and outer.bbox[3] >= inner.bbox[3]
    )


def get_record(conn: sqlite3.Connection, project_id: str, element: str, observation_id: str) -> ObservationRecord:
    row = conn.execute(
        "SELECT * FROM observations WHERE id = ? AND project_id = ? AND element = ?",
        (observation_id, project_id, element),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Observation not found")
    return _record(row)


def list_for(
    conn: sqlite3.Connection, project_id: str, element: str, frame_version: int, *, include_retired: bool = False
) -> list[ObservationRecord]:
    status_clause = "" if include_retired else " AND lifecycle_status = 'active'"
    rows = conn.execute(
        "SELECT * FROM observations WHERE project_id = ? AND element = ? AND frame_version = ?"
        + status_clause + " ORDER BY created_at, rowid",
        (project_id, element, frame_version),
    ).fetchall()
    return [_record(row) for row in rows]


def create(
    conn: sqlite3.Connection, project_id: str, element: str, item: ObservationIn, source: Source
) -> ObservationRecord:
    spec = registry.get(element)
    frame = current_frame(conn, project_id)
    values = _prepare(spec, frame, item, source)
    observation_id = _insert(conn, project_id, element, frame.version, item.storey, source, item.geometry, values)
    return get_record(conn, project_id, element, observation_id)


def create_many(
    conn: sqlite3.Connection,
    project_id: str,
    element: str,
    items: list[dict[str, Any]],
    source: Source,
    replace_scope: Geometry | None = None,
    allow_empty_replacement: bool = False,
    replace_storeys: set[str] | None = None,
) -> list[ObservationRecord]:
    """Add several observations at once. If any is invalid, none are saved.

    When source is 'agent':
    - If replace_scope is provided, only observations created by a prior agent run on
      the exact same target box are replaced. The target box is recorded separately
      from measurement geometry, so broad boxes never erase adjacent work.
    - Otherwise, a narrow idempotency guard replaces exact duplicate agent observations
      (matching storey, mark, and key dimensions).
    - Empty scoped replacement additionally requires an explicit storey scope.
    Manual observations are never deleted or modified.
    """
    if not items and (not allow_empty_replacement or replace_scope is None or not replace_storeys):
        return []

    spec = registry.get(element)
    frame = current_frame(conn, project_id)
    prepared, errors = [], []
    for index, raw in enumerate(items):
        try:
            item = ObservationIn.model_validate(raw)
            prepared.append((item, _prepare(spec, frame, item, source)))
        except ValidationError as error:
            errors.append({"index": index, "detail": _validation_detail(error)})
        except HTTPException as error:
            errors.append({"index": index, "detail": error.detail})
    if errors:
        raise ObservationErrors(errors)

    if source == "agent":
        existing_rows = conn.execute(
            "SELECT * FROM observations "
            "WHERE project_id = ? AND element = ? AND frame_version = ? AND source = 'agent' "
            "AND lifecycle_status = 'active'",
            (project_id, element, frame.version),
        ).fetchall()
        existing_records = [_record(row) for row in existing_rows]
        ids_to_retire: set[str] = set()

        if replace_scope is not None:
            target_storeys = replace_storeys
            if target_storeys is None:
                target_storeys = {item.storey for item, _ in prepared if item.storey is not None}
            scope_page = frame.pages.get(replace_scope.page_id)
            is_provably_full_page = bool(
                scope_page
                and replace_scope.bbox[0] <= 0
                and replace_scope.bbox[1] <= 0
                and replace_scope.bbox[2] >= scope_page.width_px
                and replace_scope.bbox[3] >= scope_page.height_px
            )
            for rec in existing_records:
                same_recorded_scope = rec.agent_scope == replace_scope
                contained_prior_scope = rec.agent_scope is not None and _scope_contains(replace_scope, rec.agent_scope)
                # Legacy rows have no target-box provenance. A target that provably
                # covers its entire source page is the only safe compatibility case.
                legacy_full_page_scope = (
                    rec.agent_scope is None
                    and is_provably_full_page
                    and rec.source_page_id == replace_scope.page_id
                )
                if not same_recorded_scope and not contained_prior_scope and not legacy_full_page_scope:
                    continue
                if target_storeys and rec.storey not in target_storeys:
                    continue
                ids_to_retire.add(rec.id)
        else:
            for p_item, p_val in prepared:
                p_mark = str(p_val.get("mark", "")).strip().lower() if "mark" in p_val else None
                for rec in existing_records:
                    if rec.storey != p_item.storey:
                        continue
                    if p_mark is not None:
                        rec_mark = str(rec.values.get("mark", "")).strip().lower()
                        if rec_mark != p_mark:
                            continue
                    same_dims = all(
                        rec.values.get(k) == p_val.get(k)
                        for k in ["length_m", "width_m", "thickness_m", "depth_m", "n", "side_m"]
                        if k in rec.values and k in p_val
                    )
                    if same_dims:
                        ids_to_retire.add(rec.id)

        # Use a savepoint for atomicity: if insertion fails, deletion is rolled back
        conn.execute("SAVEPOINT replace_obs")
        try:
            if ids_to_retire:
                conn.execute(
                    f"UPDATE observations SET lifecycle_status = 'retired', retirement_reason = ?, retired_at = ? "
                    f"WHERE id IN ({','.join('?' for _ in ids_to_retire)})",
                    (
                        "Superseded by a later agent extraction of the same or containing verified target scope.",
                        now(),
                        *ids_to_retire,
                    ),
                )

            ids = [
                _insert(
                    conn,
                    project_id,
                    element,
                    frame.version,
                    item.storey,
                    source,
                    item.geometry,
                    values,
                    source_page_id=(
                        item.geometry.page_id if item.geometry else (replace_scope.page_id if replace_scope else None)
                    ),
                    agent_scope=replace_scope,
                )
                for item, values in prepared
            ]
            conn.execute("RELEASE replace_obs")
        except Exception:
            conn.execute("ROLLBACK TO replace_obs")
            conn.execute("RELEASE replace_obs")
            raise

        return [get_record(conn, project_id, element, observation_id) for observation_id in ids]

    ids = [
        _insert(
            conn,
            project_id,
            element,
            frame.version,
            item.storey,
            source,
            item.geometry,
            values,
            source_page_id=(
                item.geometry.page_id if item.geometry else (replace_scope.page_id if replace_scope else None)
            ),
            agent_scope=replace_scope if source == "agent" else None,
        )
        for item, values in prepared
    ]
    return [get_record(conn, project_id, element, observation_id) for observation_id in ids]


def update(
    conn: sqlite3.Connection, project_id: str, element: str, observation_id: str, item: ObservationIn
) -> ObservationRecord:
    spec = registry.get(element)
    frame = current_frame(conn, project_id)
    existing = get_record(conn, project_id, element, observation_id)
    if existing.frame_version != frame.version:
        raise HTTPException(status_code=409, detail="This observation belongs to an older frame")
    values = _prepare(spec, frame, item, existing.source)
    source_page_id = item.geometry.page_id if item.geometry else existing.source_page_id
    provenance_status, provenance_evidence = _provenance(item.geometry, existing.agent_scope, item.storey)
    conn.execute(
        "UPDATE observations SET storey = ?, geometry_json = ?, values_json = ?, source_page_id = ?, "
        "provenance_status = ?, provenance_evidence = ? WHERE id = ?",
        (
            item.storey,
            item.geometry.model_dump_json() if item.geometry else None,
            json.dumps(values),
            source_page_id,
            provenance_status,
            provenance_evidence,
            observation_id,
        ),
    )
    return get_record(conn, project_id, element, observation_id)


def delete(conn: sqlite3.Connection, project_id: str, element: str, observation_id: str) -> None:
    registry.get(element)
    frame = current_frame(conn, project_id)
    existing = get_record(conn, project_id, element, observation_id)
    if existing.frame_version != frame.version:
        raise HTTPException(status_code=409, detail="This observation belongs to an older frame")
    conn.execute("DELETE FROM observations WHERE id = ?", (observation_id,))


def retire(
    conn: sqlite3.Connection, project_id: str, element: str, observation_id: str, reason: str
) -> ObservationRecord:
    """Remove unsupported data from quantities while retaining its audit record."""
    registry.get(element)
    frame = current_frame(conn, project_id)
    existing = get_record(conn, project_id, element, observation_id)
    if existing.frame_version != frame.version:
        raise HTTPException(status_code=409, detail="This observation belongs to an older frame")
    if not reason.strip():
        raise HTTPException(status_code=422, detail="A retirement reason is required")
    conn.execute(
        "UPDATE observations SET lifecycle_status = 'retired', retirement_reason = ?, retired_at = ? WHERE id = ?",
        (reason.strip(), now(), observation_id),
    )
    return get_record(conn, project_id, element, observation_id)


def on_frame_frozen(conn: sqlite3.Connection, project_id: str, old_version: int | None, new_frame: Frame) -> None:
    """Carry every observation forward to a newly frozen frame.

    Manual observations made from a drawn box are measured again with the new scale. If that
    fails (the scale was removed, or the element's measure raises), the old values are kept.
    """
    if old_version is None:
        return
    rows = conn.execute(
        "SELECT * FROM observations WHERE project_id = ? AND frame_version = ? ORDER BY created_at, rowid",
        (project_id, old_version),
    ).fetchall()
    for row in rows:
        record = _record(row)
        values = dict(record.values)
        source_page_id = record.source_page_id
        if source_page_id is None and record.geometry:
            source_page_id = record.geometry.page_id
        spec = registry.all_specs_by_key().get(record.element)
        if spec is not None and spec.measure is not None and record.geometry is not None and record.source == "manual":
            try:
                values.update(spec.measure(record.geometry, new_frame))
            except Exception:  # keep the old values; a measure bug must not block freezing
                pass
        new_id = _insert(
            conn,
            project_id,
            record.element,
            new_frame.version,
            record.storey,
            record.source,
            record.geometry,
            values,
            source_page_id=source_page_id,
            agent_scope=record.agent_scope,
        )
        if record.lifecycle_status == "retired":
            conn.execute(
                "UPDATE observations SET lifecycle_status = 'retired', retirement_reason = ?, "
                "retired_at = ? WHERE id = ?",
                (record.retirement_reason, record.retired_at, new_id),
            )
