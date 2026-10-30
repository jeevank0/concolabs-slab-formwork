# Concolabs BOQ Task 2 - Submission Answers

## A. What did I implement?

I implemented the `slab_formwork` takeoff element for deterministic slab formwork measurement. It supports slab soffit, formed exposed slab edges, opening edges, steps, drops, slopes, beam/column/wall deductions, source-page/storey provenance, Review confirmation and grouped BOQ/CSV output. I also added safe lifecycle handling for agent reruns and blocking validation for unresolved panel overlap or missing panel geometry.

## B. Which repository files did I change?

- `backend/app/modules/takeoff/elements/slab_formwork.py` - slab observation schema, calculation and validation rules.
- `backend/app/modules/takeoff/observations.py` - observation persistence, geometry/provenance handling, scoped rerun replacement and retirement history.
- `backend/app/modules/takeoff/pipeline.py` - Review-blocking provenance, panel-geometry and scope-overlap checks.
- `backend/app/modules/review/service.py`, `backend/app/modules/boq/service.py` and API routes - Review/BOQ integration and lifecycle endpoints.
- `agent-runtime/prompts/slab_formwork.md` and runtime submission tools - panel-level agent extraction guidance.
- `frontend/src/app/projects/[id]/review/page.tsx` and `frontend/src/lib/types.ts` - provenance and retired-record visibility.
- `backend/tests/`, `agent-runtime/tests/`, and `frontend/tests/` - regression coverage.
- `README.md` and `TASK_NOTES.md` - submission documentation.

## C. How does the implementation work?

1. A user uploads a drawing, establishes scale and storeys, then freezes a frame.
2. A manual entry or agent submission creates a slab observation with page/storey provenance and a tight panel geometry box.
3. Pydantic validates dimensions and the slab observation model.
4. Deterministic Python code calculates soffit, edge, opening-edge, step/drop and slope items.
5. Validation checks provenance, panel geometry, boundary allocations, opening data and overlaps.
6. Review confirmation is refused while any error remains. Confirmed elements are grouped into BOQ lines and can be exported as CSV.

## D. How are slab formwork elements measured?

- **Soffit:** contact area in `m2`, net of supported deductions. Flat slab top surface is not counted as formwork.
- **Exposed edges:** vertical formed faces are measured in `m` up to 500 mm high and `m2` above 500 mm.
- **Opening edges:** all formed opening perimeters are measured. The tested 800 x 600 mm opening has 0.48 m2 area and 2.8 m perimeter; it is not deducted from soffit because it is at or below the implemented 5 m2 threshold.
- **Slab tops:** excluded for ordinary flat slabs. The implementation only produces a top-formwork item for supported sloping-top cases above the configured threshold.

## E. How are intersections handled?

- **Beams:** documented beam footprints can be deducted from slab soffit; beam-bounded slab edges are not duplicated as slab-edge formwork.
- **Columns and walls:** documented footprints can be deducted; concrete-wall boundaries are not duplicated as exposed slab edges.
- **Openings:** qualifying large voids reduce soffit, while opening perimeter remains separately measured as formed edge.
- **Shared boundaries:** adjacent panel boundaries must be explicitly classified. Overlapping panel geometry blocks confirmation instead of being summed.

## F. What tests did I perform?

- `cd backend && poetry run pytest && poetry run ruff check .` - 202 passed; Ruff clean.
- `cd agent-runtime && npm test` - 52 passed, including HTTP/SSE server tests.
- `cd frontend && npm test && npm run lint && npm run typecheck && npm run build` - 7 frontend tests passed; lint, typecheck and production build passed.
- `git diff --check` - passed.

The backend regression suite covers soffit/edge calculations, 5 m2 opening treatment, opening perimeter, drops, slopes, distinct bays, exact duplicates, partial overlap, contained overlap, missing provenance, same-scope reruns, storey isolation and Review/BOQ blocking.

## G. What assumptions did I make?

- The implemented 5 m2 void threshold follows the existing project rule and tests; I would validate it against the supplied Concolabs brief before contractual use.
- A beam/column/wall deduction is applied only when the observation supplies drawing-backed evidence; it is not inferred from a grid label alone.
- A page bounding box is sufficient panel geometry for the current UI. Irregular polygons are not yet persisted as first-class geometry.
- An unverified clear propping height is kept as a warning rather than calculated from a datum elevation alone.

## H. What questions or clarifications remain?

1. Please confirm the intended brief treatment for any slab top-surface formwork cases and the slope threshold used by the assessment.
2. Please confirm whether beam footprints are always to be deducted from slab soffit in the target measurement convention or only when their formwork is separately measured.
3. Please confirm whether a first-class polygon tool is required for irregular/L-shaped slab panels rather than gross-area override plus bounding box.

## I. Known limitations

- The referenced Concolabs measurement brief PDF is not present in this repository, so its page-specific wording could not be quoted or independently verified here.
- The current geometry type is an axis-aligned bounding box; complex panel outlines need QS review or a future polygon editor.
- Agent-generated values are not automatically trusted: they require page/storey provenance, panel geometry and Review confirmation.
