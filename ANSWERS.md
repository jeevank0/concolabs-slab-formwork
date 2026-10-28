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

## Assumptions & Drawing Reconciliation

To maintain QS rigor, we strictly distinguish three categories: **Measured Facts** (directly extracted from drawing `samples/real-slab-test.pdf`), **Implemented Behavior** (deterministic backend logic in Python), and **Assumptions Requiring QS Confirmation** (methodological and contractual interpretations).

### 1. Measured Facts from Drawing (`samples/real-slab-test.pdf`)
- **Drawing Views:** `PLAN / PLAN DE COFFRAGE / SLAB FORMWORK PLAN (1:75)`, `SECTION A-A (1:75)`, and `FALSEWORK TYPICAL BAY A-B (1:100)`.
- **Grid Layout & Panel Spans:**
  - Grids A to B: 6000 mm (6.00 m); Grids B to C: 6000 mm (6.00 m). Total grid width = 12.00 m.
  - Grids 1 to intermediate: 3000 mm (3.00 m); Intermediate to Grid 2: 3000 mm (3.00 m). Total grid height = 6.00 m.
- **Slab Specification:** Four bays labelled `S1`, `150 slab`, `TOS +3.500`. Slab thickness is 150 mm (0.15 m).
- **Opening Callout:** One opening explicitly labelled `OPENING 800 x 600` located in the upper-right bay (grids B-C / intermediate-2). Plan dimensions: 800 mm × 600 mm (0.80 m × 0.60 m); plan area = $0.48\text{ m}^2$; perimeter = $2 \times (0.80 + 0.60) = 2.80\text{ m}$.
- **Supporting Structure & Locations (Direct Drawing Observations):**
  - **Beams:**
    - `B1 300 x 600, soffit +2.900`: Labelled vertically along **Grid B** (the interior grid line spanning between Grids 1 and 2). Downstand depth below slab = $600 - 150 = 450\text{ mm}$.
    - `B2 300 x 500, soffit +3.000`: Labelled horizontally along **Grid 1** (between Grids A and B). Downstand depth below slab = $500 - 150 = 350\text{ mm}$.
    - `B3 250 x 500, soffit +3.000`: Labelled horizontally along the **intermediate horizontal grid line** (between Grids B and C). Downstand depth below slab = $500 - 150 = 350\text{ mm}$.
    - *Note on outer perimeter:* Grids 2, A, and C are not labelled with explicit beam callouts on the plan.
  - **Columns:** Labelled `C1 columns 300 x 300 6 no., below`, located at the 6 grid intersections: (A,1), (B,1), (C,1), (A,2), (B,2), (C,2). Column footprints are 300 mm × 300 mm ($0.09\text{ m}^2$).
- **Levels & Propping:** Finished floor $\pm 0.000$, slab top of structure $+3.500$ (3.50 m floor-to-floor). Slab soffit is $+3.500 - 0.150 = +3.350\text{ m}$. Clear propping height to slab soffit is 3.35 m (categorised under NRM 2 as `propping over 3 m to 4.5 m`).
- **Section A-A Details:** Shows an explicit note for `Edge stop-end and side form` along the outer slab perimeter. Falsework notes show 21 mm form-ply decking supported on H20 secondary beams at 475 mm centres on H20 primary beams at 1825 mm centres.

---

### Drawing Reconciliation: 12.30 m × 6.30 m Overall Outline (77.49 m²) vs Four 6.0 m × 3.0 m Grid Bays (72.00 m²)

The drawing presents two distinct geometric measurements that must not be treated as interchangeable:

| Measurement Metric | Overall Physical Outline | Four Grid Bays | Difference ($\Delta$) | Physical Meaning of Difference |
| :--- | :--- | :--- | :--- | :--- |
| **Length (X)** | $12.30\text{ m}$ ($150 + 6000 + 6000 + 150\text{ mm}$) | $12.00\text{ m}$ ($6.00 + 6.00\text{ m}$) | $+0.30\text{ m}$ | 150 mm edge overhang on Grids A & C |
| **Width (Y)** | $6.30\text{ m}$ ($150 + 3000 + 3000 + 150\text{ mm}$) | $6.00\text{ m}$ ($3.00 + 3.00\text{ m}$) | $+0.30\text{ m}$ | 150 mm edge overhang on Grids 1 & 2 |
| **Gross Area** | $12.30 \times 6.30 = \mathbf{77.49\text{ m}^2}$ | $4 \times (6.00 \times 3.00) = \mathbf{72.00\text{ m}^2}$ | $+\mathbf{5.49\text{ m}^2}$ | External perimeter cantilever / overhang strip |
| **Outer Perimeter** | $2 \times (12.30 + 6.30) = \mathbf{37.20\text{ m}}$ | $2 \times (12.00 + 6.00) = \mathbf{36.00\text{ m}}$ | $+\mathbf{1.20\text{ m}}$ | Perimeter around external overhang envelope |

#### Exact Geometric Reconciliation
The difference of **$5.49\text{ m}^2$** is neither an error nor a discrepancy. It represents the continuous 150 mm slab overhang extending outward past the column/beam grid centerlines on all four sides:
1. Two longitudinal overhang strips along Grids 1 and 2: $2 \times (12.00\text{ m} \times 0.15\text{ m}) = 3.60\text{ m}^2$.
2. Two transverse overhang strips along Grids A and C: $2 \times (6.00\text{ m} \times 0.15\text{ m}) = 1.80\text{ m}^2$.
3. Four external corner squares: $4 \times (0.15\text{ m} \times 0.15\text{ m}) = 0.09\text{ m}^2$.
$$\text{Total Perimeter Overhang Area} = 3.60 + 1.80 + 0.09 = 5.49\text{ m}^2$$
$$\text{Overall Out-to-Out Area} = 72.00\text{ m}^2 + 5.49\text{ m}^2 = 77.49\text{ m}^2$$

#### Takeoff Implications
- **77.49 m²** is the true gross physical floor plate out-to-out. If measuring the floor as 4 equal quadrants out-to-out, each quadrant is $6.15\text{ m} \times 3.15\text{ m} = 19.3725\text{ m}^2$ ($4 \times 19.3725 = 77.49\text{ m}^2$).
- **72.00 m²** represents only the interior grid-line bounded plate ($4 \times (6.00 \times 3.00\text{ m})$). Measuring four 6.0 m × 3.0 m panels omits the $5.49\text{ m}^2$ perimeter strip unless the 150 mm overhang is captured separately.
- Estimators must never treat 72.00 m² and 77.49 m² as interchangeable.

---

### 2. Implemented Behavior (Deterministic Backend Logic)
- **Geometry & Explicit Precedence:**
  - Dimensions are entered via `length_m` and `width_m`, with `gross_area_m2` reserved for irregular shapes.
  - Opening dimensions (`opening_length_m`, `opening_width_m`) can be submitted directly or parsed from notes.
  - **Trustworthy Explicit Field Protection:** Explicit opening dimensions, areas, or perimeters cannot be overwritten by notes parsing.
  - **Opening Inference Policy:** Dimensions $\ge 50$ without units are inferred as millimetres (structural drawing convention); decimals $< 10.0$ are inferred as metres. Ambiguous unitless values (e.g. small integers `1 x 1`, `2 x 3`, mixed magnitudes `800 x 2`) return `None` and trigger an actionable `opening_dimensions_ambiguous` warning in `check()`.
  - Unrelated notes (e.g. `Beam 400 x 600 near opening` or sentences separated by periods) and negated phrases (`no opening`, `adjacent bay`) are strictly rejected.
- **Gross vs Net Soffit:**
  - `beam_deduction_m2` strictly reflects verified beam contact footprints under the slab.
  - When beam dimensions are unconfirmed or zero, the system measures gross panel soffit (e.g. 72.0 m² for four 6.0 × 3.0 m bays) and does not invent or assume beam deductions without supported drawing data.
  - The BOQ basis documents deductions explicitly (`count x (gross - deductions)`); 72.0 m² is never presented as verified net contact soffit.
- **NRM 2 Void Threshold (Item 13 note 6):**
  - Voids $\le 5.0\text{ m}^2$ are not deducted from the slab soffit contact area. Formwork to their perimeter is measured as vertical edge under Item 15.
  - Qualifying voids $> 5.0\text{ m}^2$ are deducted from the soffit contact area.
- **Internal Boundary Arithmetic & Outer Slab Edges:**
  - **Convention:** `internal_edge_perimeter_m` represents the length of shared boundaries bordering adjacent panels or interior elements for that specific panel (per-panel deduction).
  - Because an internal boundary line is shared between two adjacent panels, deducting it on each bordering panel accounts for the boundary twice across both panels ($2 \times \text{physical seam length}$), exactly reconciling the sum of individual panel perimeters with the combined exterior perimeter.
  - E.g., for four 6 m × 3 m panels in a 2 × 2 grid, combined panel perimeter is $4 \times 18 = 72\text{ m}$, unique physical shared seams total 18 m (12 m horizontal + 6 m vertical), and deducting 9 m per panel ($4 \times 9 = 36\text{ m}$ total) yields exactly 36 m exterior perimeter ($2 \times (12 + 6)\text{ m}$).
  - Explicit `exposed_edge_length_m` continues to take precedence without double-subtraction.
  - When `exposed_edge_length_m` is omitted, exposed edge is derived as $\max(0, \text{Nominal Perimeter} - \text{edge\_beam\_perimeter} - \text{wall\_perimeter} - \text{internal\_edge\_perimeter})$.
  - Deductions are additive and cannot overlap or be subtracted twice; if boundary deductions or explicit breakdowns exceed nominal perimeter, `check()` flags blocking errors (`perimeter_deduction_exceeded`, `perimeter_breakdown_exceeded`), preventing confirmation in Review with HTTP 409.
- **Review Confirmation Path & Issue Severities (Real Implemented Behavior):**
  - In `backend/app/modules/review/service.py`:
    $$\text{Review confirmation is blocked (HTTP 409)} \iff \text{any issue has } \mathbf{severity == "error"}$$
  - `panel_edge_unverified` is generated with **$\mathbf{severity = "warning"}$**.
  - **Real Behavior:** `panel_edge_unverified` is an actionable reviewer advisory; **it does NOT prevent confirmation in Review**. An observation with `panel_edge_unverified` can be confirmed directly by the reviewer (HTTP 200), allowing quantities into the BOQ.
  - **Preservation of Unverified Status in the BOQ:** If a reviewer confirms an observation with unclassified boundaries, the BOQ deterministically preserves its unverified status directly on the BOQ line description (`Edge of slab, 150 high (unverified boundaries)`) and in its basis line (`Unverified edge: nominal perimeter ... (subject to boundary classification)`). This prevents unverified provisional perimeters from merging with verified edge formwork lines or hiding unclassified assumptions in CSV exports.
  - Only genuine validation errors (such as `perimeter_breakdown_exceeded`, `perimeter_deduction_exceeded`, `excessive_deductions`, or `impossible_opening_breakdown`) raise `severity="error"` and block confirmation with HTTP 409 (`"Fix errors before confirming"`).
- **Duplicate Detection:**
  - Evaluates spatial overlap, storeys, marks, and distinguishing bay/grid tokens in notes.
  - Distinguishes adjacent panels with slight detection border overlap ($\text{inter\_ratio\_min} < 0.25$ with center separation $\ge 0.5 \cdot \text{span}$) from genuine duplicates.
  - Partially overlapping boxes around the same bay with $\text{IoU} \ge 0.20$ or intersection ratio $\ge 0.25$ are detected as duplicates even when $\text{IoU} < 0.5$.
  - Inconclusive observations (identical mark, storey, dimensions, no geometry, missing notes) trigger a conservative `duplicate_mark` warning for QS review rather than automatic merge or dismissal.

---

### 3. Assumptions Requiring QS Confirmation

1. **Net Soffit Contact Area & The Provisional 60.9–62.5 m² Range:**
   - *Status: Strictly PROVISIONAL / Requires QS Sign-Off.*
   - Four bays measured at $6.0 \times 3.0\text{ m}$ sum to $72.0\text{ m}^2$ (grid bay area). Under NRM 2 Work Section 11, when downstand beams carry their own formwork (sides and soffits under Items 19/20), their contact footprints must be deducted from the slab soffit to avoid double-counting.
   - **Arithmetic of Clear Contact Area:**
     - Assuming symmetrical structural framing where outer edge beams (300 mm wide) and interior beam B1 (300 mm wide) are centered on grid lines, and intermediate beam B3 (250 mm wide) is centered on the intermediate grid line:
       - Clear Bay X span between beam faces: $6.000\text{ m} - 0.150\text{ m} - 0.150\text{ m} = 5.700\text{ m}$.
       - Clear Bay Y span between beam faces: $3.000\text{ m} - 0.150\text{ m} - 0.125\text{ m} = 2.725\text{ m}$.
       - Clear contact soffit per bay: $5.700\text{ m} \times 2.725\text{ m} = 15.5325\text{ m}^2$.
       - Total clear contact soffit for 4 bays: $4 \times 15.5325\text{ m}^2 = \mathbf{62.13\text{ m}^2}$ (approx. $62.1 - 62.5\text{ m}^2$).
     - Reconciled from out-to-out outline ($77.49\text{ m}^2$):
       - Perimeter beams (300 mm): $2 \times (12.30 \times 0.30) + 2 \times ((6.30 - 0.60) \times 0.30) = 7.38 + 3.42 = 10.80\text{ m}^2$.
       - Interior beam B1 (300 mm): $(6.30 - 0.60) \times 0.30 = 1.71\text{ m}^2$.
       - Interior beam B3 (250 mm): $(12.30 - 0.60 - 0.30) \times 0.25 = 2.85\text{ m}^2$.
       - Total beam contact footprint = $10.80 + 1.71 + 2.85 = 15.36\text{ m}^2$.
       - Net soffit = $77.49\text{ m}^2 - 15.36\text{ m}^2 = \mathbf{62.13\text{ m}^2}$.
     - Lower-bound estimate ($\mathbf{60.90\text{ m}^2}$):
       - If an estimator computes beam deductions as unreduced nominal strips ($10.20\text{ m}^2$) plus separate column footprints ($6 \times 0.09 = 0.54\text{ m}^2$) without deducting intersections, or deducts a nominal $2.775\text{ m}^2$ per bay ($4 \times 2.775 = 11.10\text{ m}^2$), the resulting soffit is $72.00 - 11.10 = \mathbf{60.90\text{ m}^2}$.
     - **Why This Range is Provisional:** Drawing `samples/real-slab-test.pdf` explicitly calls out B2 only once on Grid 1, B1 on Grid B, and B3 on the intermediate grid between Grids B and C. It does NOT provide a complete beam schedule for Grids 2, A, and C. Therefore, any net soffit in the 60.9–62.5 m² range is an unconfirmed estimator projection.
     - **Software Behavior:** The backend deterministic code does not invent beam deductions; if beam deductions are not entered or confirmed as zero, it reports $72.0\text{ m}^2$ with explicit basis `4 x (18.000 - 0.000)`, never misrepresenting it as verified net contact soffit.
2. **The Zero Outer Slab Edge Assumption vs Section A-A Stop-End:**
   - *Status: Requires QS Confirmation.*
   - Measuring 0 m of outer slab edge under Item 15 assumes that the outer vertical faces of edge beams B1 and B2 are measured in their entirety under beam formwork (Item 19/20 at 600 mm and 500 mm depth).
   - However, Section A-A on the drawing explicitly details an `Edge stop-end and side form` along the slab perimeter.
   - If the project QS measures beam sides only up to the slab soffit and measures the top 150 mm edge stop-end separately under Item 15, the outer perimeter ($2 \times (12.30 + 6.30) = 37.2\text{ m}$) would be measured under Item 15 (`Edge of slab, 150 high: 37.2 m`).
   - *Design Decision:* Both methods are fully supported: setting `edge_beam_perimeter_m: 37.2` produces 0 m slab edge; setting `exposed_edge_length_m: 37.2` produces 37.2 m of Item 15 edge.
3. **Internal Shared Boundaries in Multi-Panel Observations:**
   - For each 6.0 x 3.0 m bay, 9.0 m of its perimeter is an internal shared boundary with adjacent bays.
   - For four panels in a 2x2 grid, combined panel perimeter is 72 m, unique physical seams are 18 m, and per-panel internal deductions total 36 m ($4 \times 9\text{ m}$), yielding 36 m exterior perimeter.
   - If `internal_edge_perimeter_m: 9.0` or `exposed_edge_length_m: 0` is omitted, the software derives the unclassified perimeter as exposed edge with an explicit `Unverified edge:` basis and issues a `panel_edge_unverified` warning, alerting the QS rather than silently assuming zero. As confirmed in code, this warning does NOT block Review confirmation.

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
   $$\text{Exposed Edge} = \text{exposed\_edge\_length\_m} \text{ if specified else } \max(0, \text{Nominal Perimeter} - \text{edge\_beam\_perimeter\_m} - \text{wall\_perimeter\_m} - \text{internal\_edge\_perimeter\_m})$$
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
   - **Post-Real-Drawing & Correctness Review Fixes:**
     - Added `opening_length_m` and `opening_width_m` fields and deterministic derivation of opening area (0.48 m²) and opening perimeter (2.8 m) directly from dimensions or safely parsed from notes.
     - Implemented strict opening dimension parsing with explicit `mm` and `m` unit support, unitless structural drawing convention inference (dimensions $\ge 50$ inferred as mm, decimals $< 10.0$ inferred as m), strict protection of explicit fields, and rejection of unrelated notes (beams, columns, walls) and sentence breaks.
     - Added `opening_dimensions_ambiguous` warning when unitless opening callouts cannot be resolved unambiguously.
     - Added `internal_edge_perimeter_m` to deduct shared internal panel boundaries from outer slab edge formwork.
     - Upgraded duplicate detection to handle partial-overlap bounding boxes ($\text{IoU} \ge 0.20$ or intersection ratio $\ge 0.25$), bay token analysis, and conservative warnings when evidence is inconclusive.
     - Refined `panel_edge_unverified` and `opening_dimensions_missing` validation issues.
2. **Updated `backend/app/modules/takeoff/elements/__init__.py`:**
   - Imported `slab_formwork` to register the element in the runtime registry.
3. **Updated `agent-runtime/prompts/slab_formwork.md`:**
   - Complete instructions for AI extraction covering marks, dimensions, thicknesses, beam/column deductions, opening dimensions (`opening_length_m`, `opening_width_m`), internal edges (`internal_edge_perimeter_m`), edge beams, step locations, and edge heights.
   - Guidance on multi-panel floor takeoff and explicitly passing `storey` from `read_project`.
4. **Updated `backend/tests/test_slab_formwork.py`:**
   - 59 test cases (28 regression tests) covering opening geometry derivation (0.48 m² area, 2.8 m perimeter), explicit mm/m units, unitless structural drawing conventions, ambiguous notes validation warnings, unrelated notes rejection, explicit fields protection, large void deductions without double counting, truly exposed exterior edges, beam-bounded and wall-bounded edges, mixed boundaries, distinct panels sharing mark S1, genuine duplicate detection (partial-overlap $\text{IoU} < 0.5$ bboxes, adjacent boxes with slight border bleed, missing notes conservative warnings), disjoint bboxes, internal shared boundaries vs outer slab edges in a 2x2 grid (72m combined perimeter, 36m exterior perimeter, 36m total internal deductions), boundary deduction non-overlap, unverified edge basis transparent labeling with verified Review confirmation behavior (`panel_edge_unverified` warning confirms with HTTP 200; conflicting edge breakdowns block with HTTP 409), gross vs net soffit with provisional beam deductions, and the complete real drawing test case.
5. **Adjusted `backend/tests/test_example_pad_footing.py`:**
   - In `test_listed_in_elements_api`, updated assertion to verify `example_pad_footing` is present in the list returned by `/api/elements`.
6. **Frontend Integration:**
   - Automatic discovery by frontend components (`useElements()`, `SchemaForm`, `TakeoffPage`, `ReviewPage`, `ItemsTable`) without requiring custom frontend patches.

---

## How I Used the Agent

### Project Timeline: Initial Assessment vs Subsequent Live Real-Drawing Run

To maintain strict auditability, the implementation timeline is divided into two distinct phases:

1. **Phase 1: Initial Assessment & Implementation (Synthetic / Brief-Based Baseline):**
   - The element specification, Python calculation pipeline, validation checks, and initial unit tests were constructed directly from the assessment specification and the `Formwork_Measurement_Brief.pdf` (specifically the Part 7 worked example).
   - **Crucially: No real-drawing agent run was performed during this initial assessment phase.** The element schema and prompt discovery were verified using synthetic test fixtures and known numeric test cases, prior to live model evaluation on real CAD sheets.

2. **Phase 2: Subsequent Live Real-Drawing Run (`samples/real-slab-test.pdf`) & Audit Hardening:**
   - Subsequently, `samples/real-slab-test.pdf` was introduced as a real CAD test drawing.
   - An end-to-end live agent run was executed using the backend API and `agent-runtime`:
     - Uploaded `samples/real-slab-test.pdf` into a fresh project via the backend API.
     - Calibrated page 0 scale to 1:75 and configured the `Ground` storey.
     - Ran the live agent against the element prompt and tool interfaces.
   - **Empirical Findings & Hardening Triggered by the Live Run:**
     - The live agent observed the callout `OPENING 800 x 600` as a raw note string. This prompted adding explicit `opening_length_m` and `opening_width_m` fields, alongside deterministic unitless millimeter/meter fallback parsing.
     - The floor plan consisted of four distinct panels sharing interior boundary lines in a 2x2 grid. This revealed the necessity of `internal_edge_perimeter_m` to prevent overcounting slab edge formwork.
     - Visual bounding boxes for adjacent bays exhibited slight boundary bleed along grid lines. This led to upgrading duplicate detection from naive IoU to centroid distance separation ($\ge 0.5 \cdot \text{span}$).
   - **Live Execution Result:**
     - The agent successfully extracted four S1 panels (6.0 x 3.0 m, 0.15 m thickness, 3.35 m propping) and explicitly extracted the opening dimensions (`0.8 m` x `0.6 m`).
     - The backend deterministically quantified `Edge of opening, 150 high: 2.8 m` and classified the void as <= 5 m² (undeducted from soffit), with zero false-duplicate warnings and zero missing opening perimeter warnings.

### Role Separation & Extraction Strategy
- **Role Separation:** The AI agent is responsible for **observation** (reading marks, dimensions, thicknesses, and text annotations via `read_vectors`), not quantity arithmetic. Deterministic backend Python code performs all geometry calculations, deductions, unit conversions, and NRM 2 band classifications.
- **Deterministic Extraction Guidance:** The prompt directs the agent to query CAD vector streams directly rather than estimating visual pixels, ensuring millimeter-precise inputs reach the backend.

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
