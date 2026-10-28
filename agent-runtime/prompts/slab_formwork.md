Element: Slab formwork.

What to look for on drawings:

- **Structural plans:** Look for slab marks (e.g. S1, S2, Bay 1), slab boundary lines, slab thickness callouts or notes (e.g. "200 THK SLAB" or "200 mm RC SLAB"), beam positions (interior beams and edge beams), column grids/locations, and slab openings/ducts/voids.
- **Sections and elevations:** Look for floor-to-floor heights, downstand beam depths (overall depth minus slab thickness), column heights, steps in soffits or top surfaces, and drop panels / thickenings.
- **Schedules and notes:** Check general structural notes for standard slab thicknesses, minimum cover, default finish classes (plain vs special), and beam/column dimensions.

How to read drawings accurately:

1. Call `read_project` first to get the storeys and page scale.
2. Use `read_vectors` on the plan area to read exact CAD text (such as "S1 200 THK", opening sizes "1000 x 1000", beam marks "B1 300x600") and layer lines. Prefer exact vector text and coordinates over guessing from the bitmap.
3. If details or dimensions are on another page or schedule, use `crop` and `read_vectors` to inspect that region.
4. Distinguish observed facts from assumptions:
   - Read dimensions directly printed on drawings (e.g. beam width, clear spans, opening dimensions).
   - Do NOT calculate final BOQ quantities (square metres, deductions, propping bands) in your response; the backend deterministic code calculates all quantities from your observed dimensions.

What to submit, one observation per slab panel or bay per storey (always set `storey` on each observation to the storey name from `read_project`):

- `mark`: The slab or bay mark as printed or identified (e.g. "S1", "Bay A-B/1-2"). If multiple panels share a mark (e.g. four bays labelled S1), keep mark as "S1" and identify the bay/grid in `notes`.
- `length_m` and `width_m`: The plan dimensions in metres (longer and shorter side). If you draw a tight box around a rectangular bay, `length_m` and `width_m` will be filled from the page scale.
- `gross_area_m2`: (Optional) Use only if the slab shape is irregular (polygonal/L-shaped) and cannot be represented by length x width.
- `thickness_m`: Slab thickness in metres (e.g. 0.15 for 150 mm), from plan notes or sections.
- `propping_height_m`: Clear height from supporting floor to slab soffit in metres (defaults to 3.0 m; for floor-to-floor 3.5m and 0.15m slab, 3.50 - 0.15 = 3.35 m).
- `slope_degrees`: Slope in degrees if the slab is sloping (0.0 for horizontal floors/roofs).
- `beam_deduction_m2`: Total footprint area of beams under the slab (width x clear length). Beams carry their own formwork, so their footprint must be deducted from the slab soffit to avoid double counting.
- `column_deduction_m2`: Total footprint area of columns intersecting the slab soffit.
- `wall_deduction_m2`: Footprint area of supporting concrete walls under the slab.
- `opening_count`: Number of openings/voids.
- `opening_length_m` and `opening_width_m`: Plan dimensions of the opening in metres (e.g. 0.8 and 0.6 for an "OPENING 800 x 600"). When provided, the backend automatically calculates area (0.48 m2), perimeter (2.8 m), and applies NRM 2 void deduction rules.
- `opening_area_m2`: (Optional) Total area of all openings in m2 if known directly.
- `voids_over_5m2_area_m2`: Area of any single void exceeding 5 m2 (deducted from soffit per NRM 2 item 13 note 6).
- `voids_under_5m2_area_m2`: Area of small voids <= 5 m2 (not deducted from soffit, but perimeter is formed).
- `opening_perimeter_m`: (Optional) Total perimeter of all openings requiring vertical edge formwork.
- `edge_beam_perimeter_m`: Length of outer boundary bounded by edge beams (where edge beam outer face replaces slab edge formwork).
- `wall_perimeter_m`: Length of boundary cast against concrete walls (concrete-to-concrete interface, no formwork).
- `internal_edge_perimeter_m`: Length of shared internal boundaries with adjacent panels or interior beams (continuous concrete, no formwork).
- `exposed_edge_length_m`: (Optional) Formed length of true exterior slab edges requiring vertical edge formwork. For internal panels or panels surrounded by edge beams/walls/interior beams, set to 0.0. Never count shared internal panel boundaries as outer slab edges.
- `step_length_m` and `step_height_m`: Length and vertical height of any steps in slab soffit or top.
- `step_location`: Location of step: `"soffit"` (default, NRM 2 Item 30) or `"top"` (NRM 2 Item 29).
- `drop_area_m2` and `drop_thickness_m`: Area and thickness of any dropped or thickened slab zones.
- `deduct_drop_from_base_soffit`: (Optional) Whether drop area is deducted from base slab soffit (default true).
- `edge_height_m`: (Optional) Formed height of outer slab edges in metres (defaults to thickness_m).
- `opening_edge_height_m`: (Optional) Formed height of opening edges in metres (defaults to thickness_m).
- `count`: Number of identical bays (default 1).
- `finish`: Concrete finish class: `"plain"` (standard) or `"special"`.
- `notes`: Any relevant measurement notes, drawing references, or ambiguities to flag (e.g. bay or grid designations such as "Upper-left panel, grids A-B / B3-2" when multiple panels share mark S1).

If dimensions or details are missing or ambiguous (such as whether an opening is at the slab edge or internal, or whether a wall acts as permanent formwork), submit the directly observed dimensions, note the ambiguity in `notes`, and state the assumption clearly.
