Element: Slab formwork.

What to look for on drawings:

- **Structural plans:** Look for slab marks (e.g. S1, S2, Bay 1), slab boundary lines, slab thickness callouts or notes (e.g. "200 THK SLAB" or "200 mm RC SLAB"), beam positions (interior beams and edge beams), column grids/locations, and slab openings/ducts/voids.
- **Sections and elevations:** Look for floor-to-floor heights, downstand beam depths (overall depth minus slab thickness), column heights, steps in soffits or top surfaces, and drop panels / thickenings.
- **Schedules and notes:** Check general structural notes for standard slab thicknesses, minimum cover, default finish classes (plain vs special), and beam/column dimensions.

How to read drawings accurately:

1. Call `read_project` first to get the storeys and page scale.
2. Verify the selected sheet contains slab elements:
   - If the selected drawing sheet or boxed region is not a slab drawing (e.g. titled "General Arrangement of Columns & Walls", "Foundation Plan", or "Column Schedule") and genuinely contains no slab outlines or slab formwork, do NOT fabricate or invent slab observations from column grids or other floors.
   - Submit: `submit_observations({ observations: [], no_elements_found: true, replace_storeys: ["<storey from read_project>"], reason: "Target sheet is titled <title> and contains no slab formwork or slab outlines." })`. `replace_storeys` is required to remove prior agent observations; if the target cannot be assigned to a storey, omit it and existing observations will be preserved.
3. Read CAD text and vector paths using `read_vectors`:
   - Inspect the boxed plan area with `read_vectors` for bay-specific callouts (e.g. "S1", "200 THK", opening dimensions "800 x 600", beam marks "B1 300x600").
   - **Crucial:** If required dimensions — such as slab thickness (`thickness_m`), clear propping height (`propping_height_m`), or beam dimensions — are NOT printed inside the boxed plan area, do NOT give up or submit an empty list. Structural drawings standardly place uniform slab thicknesses (e.g. "1. Slab thickness: 150 mm"), TOS levels, and propping heights in a `GENERAL NOTES` block or slab schedule outside the plan box.
   - When required parameters are missing from the boxed plan, call `read_vectors` on the page without bounding box coordinates (`read_vectors({ page_id })`) to read the full page text, General Notes, and drawing annotations across the sheet.
   - Use the governing General Notes / schedule values for any parameters not annotated on the plan.
   - Do NOT invent or guess values. Do NOT override more specific bay annotations (e.g. if a specific bay has a distinct callout like "200 THK", keep that bay-specific thickness rather than a general 150 mm note).
4. Distinguish target page from reference/evidence pages:
   - If details or dimensions reside on another page, section, or schedule, use `crop` and `read_vectors` to inspect that region.
   - State clearly in `notes` which sheet provided the reference evidence (e.g. "Thickness from Page 2 schedule"). Do NOT use another floor's plan to fabricate an observation on the current sheet.
5. Distinguish observed facts from assumptions:
   - Read dimensions directly printed on drawings or in General Notes / schedules (e.g. beam width, clear spans, opening dimensions).
   - **Systematic, complete floor extraction across all grid bays:**
     - Multi-bay floor plans contain multiple distinct bays across all grid lines (e.g. Grids 1-2, 2-3, 3-4, 4-5, 5-6 across West A-B, Central B-F, East F-G strips).
     - Systematically inspect the entire plan and extract ALL visible slab bays across the grid. Do NOT stop after extracting only one or two bays (such as only extracting the core bays). A complete takeoff must include every identifiable bay on the floor.
     - In typical/living zones across Grids 1-2, 2-3, 4-5, 5-6: read the local slab thickness callouts (e.g. 10" [250 mm] Tk. at +13'-6" EL.), calculate clear slab panel dimensions by deducting boundary beam widths from grid intervals (e.g. 17'-2" [5.23 m] grid interval less 18" [0.46 m] beams = 15'-8" [4.77 m] clear panel), and report beam deductions.
     - In central core/service zones across Grids 3-4: extract the solid slab panels with their local thickness (e.g. 8" [200 mm] Tk. at +13'-6" or +13'-4" EL.) alongside any duct/shaft openings.
   - **Never group bays or panels into a single observation with count > 1 based on symmetry or similar grid spans:**
     - Structural symmetry on a plan does NOT mean bays are identical: symmetrical bays on opposite sides of a building (e.g. West bay A-B vs East bay F-G) have opposite boundary conditions (one side has exterior edge on grid A and internal boundary on grid B; the other has internal boundary on grid F and exterior edge on grid G), different adjoining beam sizes, different service openings, and different recesses.
     - Emit ONE distinct observation for each bay or panel (e.g. separate observation for Bay A-B / 1-2, separate observation for Bay F-G / 1-2).
     - Always use `count: 1` for individual bays in a floor. Never use `count > 1` to group symmetrical or opposite-side bays. Grouping bays without confirmed equivalence causes double-counting and triggers a blocking validation error.
   - **Grid dimensions vs slab boundaries:** Structural grid spacings (e.g. column centerlines or multi-bay grid callouts like '35\'-3"' or 'Grids B–F') are NOT slab boundaries. Slabs must be bounded by physical slab outlines, slab edge lines, or step/downstand beam boundary lines. Do NOT silently turn raw grid spacing into verified physical slab geometry without deducting boundary beam widths. Describe the clear panel derivation and beam deductions in `notes` (e.g. 'Clear slab panel bounded by beams: 17\'-2\" grid interval less 18\" beam widths = 15\'-8\" [4.77 m]'). Never submit a multi-bay grid envelope as a single slab observation unless explicit drawing evidence proves a monolithic, uniform slab panel spans continuously across that entire outline without intermediate beams or differing thickness zones.
   - **Multiple slab thickness zones across floor:** A single floor or transfer slab often contains distinct slab thicknesses across different bays or zones (e.g. transfer plate with 10" [250 mm] living/bedroom zones, 8" [200 mm] circulation/core zones, 6" [150 mm] lobby zones, and 7" [175 mm] sunken toilet/balcony slabs). Never assume all bays share a single thickness callout found in one bay (e.g. assuming the whole floor is 10" Tk.). Inspect every bay across the grid for its local thickness and level callouts.
   - **Central core, stair, and service bays:** Central bays (such as service cores, stair/lift shafts, and duct penetrations) contain solid slab zones alongside penetrations. Do NOT omit central bays or core zones simply because their grid spacing differs (e.g. 8'-9" core span vs 17'-2" living spans) or because they contain different thicknesses (e.g. 6" or 8" slabs rather than 10"). Extract the visible slab zones with their local thicknesses and report penetrations/openings.
   - **Propping height vs datum elevations:** Do NOT convert an absolute elevation (e.g. '+13\'-6" EL.') into propping height unless the supporting floor/base elevation below is explicitly established on the drawing. If the supporting floor elevation or clear floor-to-floor height is unknown, leave `propping_height_m` unset (`null`) so the system flags it for QS review. Never assume the supporting floor is at elevation 0.00 without drawing evidence.
   - Do NOT calculate final BOQ quantities (square metres, deductions, propping bands) in your response; the backend deterministic code calculates all quantities from your observed dimensions.
6. Classify panel boundaries and shared internal seams accurately:
   - **Internal shared bay edges (`internal_edge_perimeter_m`):** This field is EXCLUSIVELY for seamless, monolithic continuous concrete joints between adjoining slab panels where NO beam is present.
     - Never put beam-formed boundaries into `internal_edge_perimeter_m`.
     - Never set `internal_edge_perimeter_m` to the entire perimeter unless all four surrounding adjacent panels are also extracted on the same storey.
   - **Beams bounding the slab (`edge_beam_perimeter_m`):** When a slab panel is bounded by beams (downstand beams, boundary beams, or edge beams):
     - Record the total perimeter along those beams in `edge_beam_perimeter_m`.
     - When all sides of a panel are bounded by beams, set `edge_beam_perimeter_m` to that total perimeter and set `exposed_edge_length_m: 0.0`.
   - **Concrete walls (`wall_perimeter_m`):** If a concrete wall supports or bounds a side, record its length in `wall_perimeter_m`.
   - **Exposed outer edges (`exposed_edge_length_m`):**
     - True exterior slab edges requiring vertical edge formwork: record in `exposed_edge_length_m`.
     - Set `exposed_edge_length_m: 0.0` ONLY when all sides are fully accounted for by `edge_beam_perimeter_m`, `wall_perimeter_m`, or verified shared `internal_edge_perimeter_m`.
     - **Crucial:** If boundary conditions are unverified, unknown, or only partially known from the drawing, leave `internal_edge_perimeter_m: 0.0`, `edge_beam_perimeter_m: 0.0`, and leave `exposed_edge_length_m` UNSET (`null`). Leaving `exposed_edge_length_m` unset allows the system to derive unverified edge formwork for QS review without blocking errors.
   - **Openings and service voids:** Always report opening dimensions (`opening_length_m`, `opening_width_m`) or `opening_perimeter_m`. Openings <= 5 m2 are NOT deducted from the slab soffit contact area (NRM 2 item 13 note 6), but their vertical perimeter is measured as edge formwork under Item 15.

What to submit, one observation per slab panel or bay per storey (always set `storey` on each observation to the storey name from `read_project`):

- `geometry`: REQUIRED for every slab panel the agent submits. Provide a tight page-coordinate bounding box around that one physical slab panel, bounded by the drawn beams, walls, core, or slab edge. This is panel geometry, not the broad agent target box. If the drawing does not establish a tight boundary, do not invent one: leave that panel unsubmitted and explain the uncertainty in the final text so QS can draw it in the UI.

- `mark`: The slab or bay mark as printed or identified (e.g. "S1", "Bay A-B/1-2"). If multiple panels share a mark (e.g. four bays labelled S1), keep mark as "S1" and identify the bay/grid in `notes`.
- `length_m` and `width_m`: The plan dimensions in metres (longer and shorter side). If you draw a tight box around a rectangular bay, `length_m` and `width_m` will be filled from the page scale.
- `gross_area_m2`: (Optional) Use only if the slab shape is irregular (polygonal/L-shaped) and cannot be represented by length x width.
- `thickness_m`: Slab thickness in metres (e.g. 0.15 for 150 mm), from bay callouts, General Notes (e.g. "Slab thickness: 150 mm"), schedules, or sections.
- `propping_height_m`: Clear height from supporting floor to slab soffit in metres (from General Notes, section callouts, or floor-to-floor height minus thickness; leave null if supporting floor elevation is unknown or unverified).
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
- `edge_beam_perimeter_m`: Length of boundary bounded by beams (boundary beams or edge beams, where beam sides replace slab edge formwork).
- `wall_perimeter_m`: Length of boundary cast against concrete walls (concrete-to-concrete interface, no formwork). Only specify if a wall is explicitly shown along that boundary.
- `internal_edge_perimeter_m`: Length of shared monolithic internal boundaries with adjacent panels on the same floor (continuous concrete without beams). Do NOT set to the entire perimeter unless enclosed on all four sides by adjacent panels.
- `exposed_edge_length_m`: (Optional) Formed length of true exterior slab edges requiring vertical edge formwork. Set to 0.0 ONLY when all outer edges are verified to be bounded by edge beams or walls, or for verified interior bays enclosed on all sides. If boundary classification is unknown or incomplete, leave unset (`null`) so the system derives unverified edge formwork for QS review. Never set to 0.0 without drawing evidence.
- `step_length_m` and `step_height_m`: Length and vertical height of any steps in slab soffit or top.
- `step_location`: Location of step: `"soffit"` (default, NRM 2 Item 30) or `"top"` (NRM 2 Item 29).
- `drop_area_m2` and `drop_thickness_m`: Area and thickness of any dropped or thickened slab zones.
- `deduct_drop_from_base_soffit`: (Optional) Whether drop area is deducted from base slab soffit (default true).
- `edge_height_m`: (Optional) Formed height of outer slab edges in metres (defaults to thickness_m).
- `opening_edge_height_m`: (Optional) Formed height of opening edges in metres (defaults to thickness_m).
- `count`: Number of confirmed identical bays (default 1; ALWAYS 1 for individual bays in a multi-bay floor; never use count > 1 to group symmetrical or opposite-side bays).
- `finish`: Concrete finish class: `"plain"` (standard) or `"special"`.
- `notes`: Any relevant measurement notes, drawing references, or ambiguities to flag (e.g. bay or grid designations such as "Upper-left panel, grids A-B / B3-2" when multiple panels share mark S1).

Never submit an empty observations list without a reason when the slab geometry is visible in the boxed plan. If thickness or other required parameters are not labelled inside the plan rectangle, read the whole-page vectors to extract the governing General Notes or schedule, submit the directly observed dimensions, note any drawing references in `notes`, and state the source clearly. If the sheet is genuinely not a slab drawing, submit empty observations with `no_elements_found: true` and a clear reason.
