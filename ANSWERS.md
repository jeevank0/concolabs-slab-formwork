# Answers

## Element

- **Element Key:** `slab_formwork`
- **Display Name:** `Slab formwork`
- **Section:** `In-situ concrete formwork` (NRM 2 Work section 11)
- **Source Code Locations:**
  - Element implementation: `backend/app/modules/takeoff/elements/slab_formwork.py`
  - Element registration: `backend/app/modules/takeoff/elements/__init__.py`
  - Agent prompt: `agent-runtime/prompts/slab_formwork.md`
  - Unit and integration tests: `backend/tests/test_slab_formwork.py`

### Scope Supported
The element implements full quantity takeoff for suspended and ground slabs in accordance with NRM 2 (2nd edition, Work section 11) and the project's `Formwork_Measurement_Brief.pdf`:
1. **Slab Soffit Formwork (NRM 2 Item 16 / 18):**
   - Contact area measured net in square metres (`m2`).
   - Categorised by slab thickness: `up to 300 mm thick`, `300 to 450 mm thick`, or `over 450 mm thick`.
   - Categorised by propping height: `propping up to 3 m`, `propping over 3 m to 4.5 m`, and in 1.5 m stages thereafter.
   - Sloping soffits (ramps/slopes) classified under Item 18. True surface area is geometrically converted from plan dimensions via $\text{Plan Area} / \cos(\theta)$, or entered directly as an actual surface area override via `gross_area_m2` (avoiding double-correction).
2. **Outer Slab Edges (NRM 2 Item 15):**
   - Formed vertical edges of horizontal work:
     - Up to 500 mm high: measured in linear metres (`m`), stating height in mm.
     - Over 500 mm high: measured in contact area (`m2`).
   - Replaced by edge beams or concrete walls where present (no duplicate formwork).
   - Sloping perimeters and irregular slabs (`gross_area_m2`) are handled safely without false-positive blocking errors.
3. **Opening Edges (NRM 2 Item 15):**
   - Perimeter of all openings and service voids measured as edge formwork (in `m` for height <= 500 mm, or `m2` for height > 500 mm).
4. **Steps and Drops (NRM 2 Items 29/30 & 16):**
   - Step classification distinguishes surface location:
     - **Item 29:** Steps in plain **top surfaces** (in `m` for height <= 500 mm, or `m2` for height > 500 mm).
     - **Item 30:** Steps in plain **soffits** (in `m` for height <= 500 mm, or `m2` for height > 500 mm).
     - Controlled via `step_location` (`"soffit"` [default] or `"top"`).
   - Thickened/dropped slab zones measured as separate soffit items with appropriate thickness and propping bands.
   - Drop panel area is deducted from base slab soffit by default (`deduct_drop_from_base_soffit = True`) to prevent double-counting across different thickness bands.
   - Validation ensures drops provide vertical step formwork.
5. **Sloping Top Surfaces (NRM 2 Item 28):**
   - Open top surface for flat/shallow slabs <= 15° (no formwork).
   - Sloping top formwork measured in `m2` only for slopes steeper than 15°, calculated on the true top contact area.
   - Sub-slab downstand beams, sub-slab walls, and drop soffits are **not** deducted from top formwork (the top surface is continuous over them). Only qualifying large voids (> 5 m²) and penetrating columns are deducted.

---

## Assumptions

1. **Small-Opening Deduction Threshold (NRM 2 Item 13 note 6):**
   - In accordance with NRM 2 item 13 note 6 and Part 7 of the brief, voids of 5 m² or less are **not** deducted from the slab soffit area.
   - However, formwork to opening perimeters is always measured under Item 15 as an edge.
   - Voids exceeding 5 m² are deducted from the soffit **only** when individual qualifying openings exceed 5 m².
   - When multiple openings total > 5 m² but the breakdown does not fully account for the total area (`voids_over_5m2 + voids_under_5m2 < total_openings - 0.05`), the software leaves the soffit undeducted and emits an `opening_deduction_ambiguity` warning requesting QS clarification.
   - If component areas exceed total opening area (`voids_over_5m2 + voids_under_5m2 > total_openings + 0.05`), the software flags `opening_breakdown_mismatch` as a **blocking error** (`severity="error"`), preventing invalid quantities from being confirmed into the BOQ.
   - *Ambiguity flagged for QS confirmation:* NRM 2 general rules require openings or wants at the boundary of a measured area to be deducted irrespective of size. If an opening sits along the slab boundary rather than internally, QS confirmation is required on whether it should be deducted as a boundary want.
2. **Edge Beams and Wall Interfaces:**
   - Where an edge beam is cast monolithically with the slab at the perimeter, the slab edge is replaced by the edge-beam outer face (measured under beam formwork at full depth). No separate slab edge formwork is measured.
   - Where a slab edge meets an existing or monolithic concrete core wall or column, the interface is concrete-to-concrete (no formwork).
   - Perimeter consistency validation accounts for slope expansion $1 / \cos(\theta)$. For irregular slabs (`gross_area_m2 is not None`), bounding box formulas are treated as advisory warnings rather than blocking errors.
3. **Beam and Column Soffit Intersections:**
   - Beams carry their own formwork (sides and soffits under NRM 2 items 19/20). Slab soffits are measured net of beam footprints (width × clear span).
   - Column footprints passing through or supporting the slab soffit are deducted from the slab soffit.
4. **Propping Height & Column Deductions for Drops:**
   - Propping height defaults to clear floor height below soffit (floor-to-floor height less slab thickness, typically <= 3.0 m).
   - *QS Clarification Note on Drops:* When a drop panel hangs lower than the slab, its propping height to the drop soffit is $H_{prop} - (t_{drop} - t_{slab})$. In this implementation, propping height is classified by `slab.propping_height_m`. When propping height is near a 3.0 m or 4.5 m band boundary, QS review is recommended.
   - *QS Clarification Note on Columns under Drops:* Column footprints supporting drop panels are deducted from the base slab soffit, preserving total contact area.
5. **Sloping Slab Convention:**
   - When `gross_area_m2` is provided, it is treated as the true actual surface area (no cosine adjustment).
   - When `length_m` and `width_m` are provided with `slope_degrees > 0`, they are treated as orthogonal plan dimensions, and the surface area is derived as $(\text{length\_m} \times \text{width\_m}) / \cos(\theta)$.
6. **Drops and Thickenings:**
   - `drop_area_m2` is deducted from the base slab soffit by default (`deduct_drop_from_base_soffit = True`) and quantified as its own drop soffit item. The vertical drop perimeter is quantified as a step (Item 30).
   - If `drop_area_m2 > 0` but `step_length_m == 0`, a warning (`drop_step_missing`) is emitted to ensure vertical step formwork is not omitted.

---

## How I Measured

### Measurement Rules & Pipeline Mapping
The quantity calculations follow a strict deterministic sequence in `quantify()`:
1. **Gross Slab Surface Area:**
   - If `gross_area_m2` is provided:
     $$\text{Gross Area} = \text{gross\_area\_m2} \times \text{count}$$
   - If plan dimensions are provided:
     $$\text{Plan Area} = \text{length\_m} \times \text{width\_m}$$
     $$\text{Gross Area} = \begin{cases}
       \frac{\text{Plan Area}}{\cos(\text{slope\_degrees})} \times \text{count} & \text{if } \text{slope\_degrees} > 0 \\
       \text{Plan Area} \times \text{count} & \text{if } \text{slope\_degrees} = 0
     \end{cases}$$
2. **Deductions from Soffit (Item 16 / 18):**
   - Beam footprints: $\text{beam\_deduction\_m2} \times \text{count}$
   - Column footprints: $\text{column\_deduction\_m2} \times \text{count}$
   - Wall footprints: $\text{wall\_deduction\_m2} \times \text{count}$
   - Qualifying large voids (> 5 m²): $\text{voids\_over\_5m2\_area\_m2} \times \text{count}$ (or single opening > 5 m²)
   - Drop panels: $\text{drop\_area\_m2} \times \text{count}$ (if `deduct_drop_from_base_soffit = True`)
   $$\text{Total Soffit Deductions} = \text{Beams} + \text{Columns} + \text{Walls} + \text{Large Voids} + \text{Drop Area}$$
   - **Excessive Deductions Guard:** If $\text{Total Soffit Deductions} \ge \text{Gross Area}$, the observation is flagged with an error (`excessive_deductions`), and `quantify()` emits no BOQ items for that observation, preventing invalid zero-area or partial quantities from reaching the BOQ.
   $$\text{Net Soffit Area} = \text{Gross Area} - \text{Total Soffit Deductions}$$
3. **Sloping Top Surface Formwork (Item 28):**
   - Measured when $\text{slope\_degrees} > 15.0$.
   - Contact area is calculated separately from soffit area:
     $$\text{Net Top Area} = \text{Gross Area} - (\text{Large Voids} > 5\text{ m}^2 + \text{Columns Passing Through}) \times \text{count}$$
   - Sub-slab downstand beams, sub-slab walls, and drop soffits are **not** deducted from the top surface.
4. **Outer Slab Edge Length (Item 15):**
   $$\text{Exposed Edge} = \text{exposed\_edge\_length\_m} \text{ if specified else } \max(0, \text{Nominal Perimeter} - \text{edge\_beam\_perimeter\_m} - \text{wall\_perimeter\_m})$$
   where $\text{Nominal Perimeter} = 2 \times (\text{length\_m}/\cos(\theta) + \text{width\_m})$ if sloping else $2 \times (\text{length\_m} + \text{width\_m})$.
   - If edge height $\le 0.500\text{ m}$: unit is `m` (height stated in mm).
   - If edge height $> 0.500\text{ m}$: unit is `m2` ($\text{length} \times \text{height}$).
5. **Opening Edges (Item 15):**
   - Measured along total opening perimeter $\text{opening\_perimeter\_m} \times \text{count}$ in `m` ($\le 500\text{ mm}$) or `m2` ($> 500\text{ mm}$).
6. **Steps in Top Surfaces or Soffits (Items 29 & 30):**
   - Controlled by `step_location`:
     - If `"top"`: Item 29 (`m` for $\le 500\text{ mm}$, `m2` for $> 500\text{ mm}$).
     - If `"soffit"`: Item 30 (`m` for $\le 500\text{ mm}$, `m2` for $> 500\text{ mm}$).

### Numeric Worked Example (Brief Part 7)
From `Formwork_Measurement_Brief.pdf` Part 7:
- **Given:**
  - Slab thickness: 200 mm (0.20 m).
  - Bay size between columns: 5.00 m × 4.00 m grid. Columns C1: 300 × 300 mm.
  - Overall outline flush with edge beams: 5.30 m × 4.30 m.
  - Edge beams B1 (2 nr along 5 m sides): 300 × 600 mm, clear span 4.70 m.
  - Edge beams B2 (2 nr along 4 m sides): 300 × 600 mm, clear span 3.70 m.
  - Interior secondary beam B3: 250 × 500 mm, clear span 3.70 m.
  - Propping height: 3.20 m - 0.20 m = 3.00 m.
  - Opening: 1.00 m × 1.00 m (1 m²), perimeter 4.00 m.
- **Quantification Result:**
  - **Soffit (Item 16):**
    - Clear area between edge beams = $4.70 \times 3.70 = 17.39\text{ m}^2$.
    - Less secondary beam B3 footprint = $0.25 \times 3.70 = 0.925\text{ m}^2$.
    - Opening of 1.00 m² is $\le 5.0\text{ m}^2$, so it is **not** deducted.
    - Net Soffit Area = $17.39 - 0.925 = 16.465\text{ m}^2$ (rounds to $16.47\text{ m}^2$).
    - Item: `Slab soffit, up to 300 thick, propping up to 3 m`, Quantity: `16.465 m2`.
  - **Opening Edge (Item 15):**
    - Perimeter = $4 \times 1.00 = 4.00\text{ m}$, formed height = 200 mm ($\le 500\text{ mm}$).
    - Item: `Edge of opening, 200 high`, Quantity: `4.00 m`.
  - **Outer Slab Edge:**
    - Replaced by edge-beam outer faces (measured in beam formwork). Separate slab edge = `0 m`.
  - **Validation & Checks:**
    - Zero blocking errors.
    - Information notice issued confirming that 1.0 m² void was not deducted per NRM 2 note 6.

---

## What I Changed in the Base

1. **Added `backend/app/modules/takeoff/elements/slab_formwork.py`:**
   - Implemented the full element specification (`KEY`, `SECTION`, `SlabFormwork` model, `measure`, `quantify`, `check`).
   - Supports `step_location` (`"soffit"` [Item 30] vs `"top"` [Item 29]).
   - Independent top surface formwork calculation (Item 28).
   - Safe perimeter consistency checks for sloping and irregular slabs.
   - Comprehensive opening breakdown validation (blocking error on impossible breakdowns, warning on incomplete breakdowns).
   - Drop panel validation warning when step perimeter is missing.
2. **Updated `backend/app/modules/takeoff/elements/__init__.py`:**
   - Imported `slab_formwork` to register the element in the runtime registry.
3. **Added `agent-runtime/prompts/slab_formwork.md`:**
   - Complete instructions for AI extraction covering marks, dimensions, thicknesses, beam/column deductions, opening breakdowns, step locations, and edge heights.
4. **Added `backend/tests/test_slab_formwork.py`:**
   - 31 test cases covering rectangular slabs, edge height thresholds (m vs m²), opening edges, beam/column footprint deductions, small opening rules (<= 5 m² vs > 5 m²), edge beam replacements, wall interfaces, steps/drops with soffit deduplication, sloping slab surface conversions, propping bands, validation issues, drawing scale conversion, API observation creation, the exact worked example regression test, `count > 1` multipliers, sloping top surface deductions with beams and drops, irregular slab perimeter handling, step top vs soffit item classification (Item 29 vs 30), incomplete opening breakdown warnings, impossible breakdown Review blocking (409), and drop panel missing step warnings.
5. **Adjusted `backend/tests/test_example_pad_footing.py`:**
   - In `test_listed_in_elements_api`, updated assertion to verify `example_pad_footing` is present in the list returned by `/api/elements`.
6. **Frontend Integration:**
   - Automatic discovery by frontend components (`useElements()`, `SchemaForm`, `TakeoffPage`, `ReviewPage`, `ItemsTable`) without requiring custom frontend patches.

---

## How I Used the Agent

1. **Role Separation:**
   - The agent is responsible for **observation**, not quantity calculation. It inspects drawing sheets, schedules, and sections to read marks, dimensions, thickness callouts, and beam footprints.
   - Deterministic backend Python code performs all arithmetic, deduction logic, unit selection (m vs m²), and NRM 2 band classification.
2. **Deterministic Extraction Guidance:**
   - The prompt instructs the agent to use `read_vectors` to extract exact CAD layer text and dimensions directly from vector streams rather than estimating numbers visually.
   - For missing or non-graphical information, the agent uses `crop` to read other drawing areas.
3. **Limitations & Testing Note:**
   - **No real-drawing agent run was performed** during this assessment because the only sample drawing bundled with the repository is [`samples/example-foundation-plan.pdf`](file:///Users/jeevankumar/concolabs-slab-formwork/samples/example-foundation-plan.pdf), which is a foundation plan containing pad footings (F1 and F2), not suspended floor slabs.
   - The prompt and tool schemas have been verified against the Node agent-runtime contracts and test suites (`npm test` passes 43/43 tests). Once real architectural/structural floor slab drawings are uploaded, the agent can be tested end-to-end against live vector layers.

---

## What I Would Do Next

1. **Automated Vector Polygon Tracing:**
   - Integrate vector path tracing from `read_vectors` to automatically extract closed polygonal slab boundaries and inner opening polygons on CAD layers (e.g. `S-SLAB`, `S-OPENINGS`), eliminating manual rectangle approximations for complex floor plans.
2. **Automatic Beam-Slab Intersect Detection:**
   - When beam elements and slab elements are both measured on the same frame, automatically calculate geometric intersections between beam vector lines and slab outlines to deduct beam footprints without manual entry.
3. **Interactive Step and Drop Visualizer:**
   - Extend the frontend viewer to display colored overlays for slab thickenings, steps, and opening edges directly on the drawing canvas.
4. **Multi-Storey Repetition Schedules:**
   - Support typical floor storey multipliers where identical slab geometries span across multiple levels (e.g. Levels 2 to 10).
