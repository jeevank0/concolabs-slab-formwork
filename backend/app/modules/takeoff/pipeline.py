"""Runs one element for a project: parse observations, quantify, check."""

import sqlite3

from pydantic import ValidationError

from ..pre.frame import latest_frame
from . import registry
from .contracts import ElementResult, Issue, Observed
from .observations import list_for


def _scopes_overlap(left, right) -> bool:
    return (
        left.page_id == right.page_id
        and min(left.bbox[2], right.bbox[2]) > max(left.bbox[0], right.bbox[0])
        and min(left.bbox[3], right.bbox[3]) > max(left.bbox[1], right.bbox[1])
    )


def run_element(conn: sqlite3.Connection, project_id: str, element: str) -> ElementResult:
    spec = registry.get(element)
    frame = latest_frame(conn, project_id)
    if frame is None:
        return ElementResult(element=element, frame_version=None, observations=[], items=[], issues=[])

    records = list_for(conn, project_id, element, frame.version)
    observed: list[Observed] = []
    issues: list[Issue] = []
    storeys = frame.storey_names()
    for record in records:
        has_verified_source_page = record.source_page_id in frame.pages
        if record.provenance_status != "verified" or not has_verified_source_page:
            evidence = record.provenance_evidence or "none recorded"
            if record.source_page_id is not None and not has_verified_source_page:
                evidence = f"{evidence} Source page is not in the current frozen frame."
            issues.append(
                Issue(
                    code="provenance_unverified",
                    message=(
                        "Observation lacks verified page/storey provenance. "
                        f"Evidence: {evidence}"
                    ),
                    severity="error",
                    observation_ids=[record.id],
                )
            )
        if element == "slab_formwork" and record.source == "agent" and record.geometry is None:
            issues.append(
                Issue(
                    code="physical_geometry_missing",
                    message=(
                        "Agent slab observation has page/storey provenance but no individual drawing geometry. "
                        "Add a tight panel box or polygon before it can be confirmed or included in the BOQ."
                    ),
                    severity="error",
                    observation_ids=[record.id],
                )
            )
        if record.storey is not None and record.storey not in storeys:
            issues.append(
                Issue(
                    code="unknown_storey",
                    message=f"Storey {record.storey} is no longer in Pre. Edit the observation to pick a storey.",
                    severity="error",
                    observation_ids=[record.id],
                )
            )
        try:
            observed.append(Observed(record=record, data=spec.observation_model.model_validate(record.values)))
        except ValidationError as error:
            issues.append(
                Issue(
                    code="invalid_observation",
                    message=f"Stored values no longer match the element: {error.error_count()} problem(s)",
                    severity="error",
                    observation_ids=[record.id],
                )
            )

    # Agent target scopes are provenance, not panel geometry. Two non-identical,
    # intersecting scopes on the same page/storey can represent the same slab area;
    # require a reviewer to resolve them rather than silently quantifying both.
    for index, left in enumerate(records):
        for right in records[index + 1 :]:
            if (
                left.storey == right.storey
                and left.agent_scope is not None
                and right.agent_scope is not None
                and left.agent_scope != right.agent_scope
                and _scopes_overlap(left.agent_scope, right.agent_scope)
            ):
                issues.append(
                    Issue(
                        code="overlapping_agent_scopes_unresolved",
                        message=(
                            "Observations come from partially overlapping agent target scopes without a single "
                            "replacement lineage. Resolve the physical panel geometry before confirmation."
                        ),
                        severity="error",
                        observation_ids=[left.id, right.id],
                    )
                )

    try:
        items = spec.quantify(observed, frame)
    except Exception as error:  # an element bug should show up in the UI, not as a 500
        issues.append(Issue(code="quantify_failed", message=f"Quantify failed: {error}", severity="error"))
        return ElementResult(
            element=element, frame_version=frame.version, observations=records, items=[], issues=issues
        )

    try:
        issues.extend(spec.check(observed, items, frame))
    except Exception as error:
        issues.append(Issue(code="check_failed", message=f"Check failed: {error}", severity="error"))
    return ElementResult(element=element, frame_version=frame.version, observations=records, items=items, issues=issues)
