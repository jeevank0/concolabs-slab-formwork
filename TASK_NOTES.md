# Slab Formwork Task Notes

## Implemented measurement decisions

- Slab soffit is deterministic `m2` contact area, grouped by thickness and verified propping band.
- Flat slab top surface is excluded from formwork; only supported sloping-top handling creates a top-formwork item.
- Exposed vertical slab edges are `m` up to 500 mm high and `m2` above 500 mm.
- Opening perimeters remain formed edge work. Openings at or below 5 m2 are not deducted from soffit in the implemented rule set.
- Beam/wall-bounded edges are not duplicated as exposed slab edges. Deductions require drawing-backed values.
- Drops, steps and slopes are separate deterministic calculations to avoid duplicate soffit quantities.

## Safety decisions

- Source page, storey and individual panel geometry are required for active agent slab observations.
- Exact, partial, contained and unresolved same-bay overlaps block Review confirmation.
- Same or containing agent reruns retire earlier agent records with a reason; they do not delete history.
- Different storeys and pages remain isolated during replacement.
- Unknown clear propping height remains a warning.

## Assumptions / questions

- Confirm the exact Concolabs brief wording for the 5 m2 opening threshold, top-surface treatment and beam-footprint deduction convention.
- The brief PDF is not present locally, so page 9, pages 14-15 and page 20 could not be independently cited.
- Add polygon capture if irregular panels must be persisted rather than represented by a tight rectangle plus gross-area override.

## Remaining work

- No blocking automated-test or build work remains.
- Before contractual use, a QS should review any drawing with irregular panel boundaries or unverified propping heights.
