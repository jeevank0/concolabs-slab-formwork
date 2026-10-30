import itertools
import json
import math

import pytest
from pydantic import ValidationError

from app.modules.pre.frame import Frame, PageFrame, Storey
from app.modules.takeoff.contracts import Geometry, ObservationRecord, Observed
from app.modules.takeoff.elements.slab_formwork import (
    KEY,
    SECTION,
    SlabFormwork,
    check,
    check_ambiguous_opening_notes,
    extract_opening_dims_from_notes,
    measure,
    propping_band,
    quantify,
    thickness_band,
)

FRAME = Frame("p", 1, {"pg": PageFrame("pg", "d", 0, 1000, 800, 0.01)}, [Storey("Level 1", 3.2), Storey("Roof", 6.4)])
_ids = itertools.count(1)


def obs(storey="Level 1", **values) -> Observed:
    defaults = {
        "mark": "S1",
        "length_m": 5.0,
        "width_m": 4.0,
        "thickness_m": 0.20,
        "propping_height_m": 3.0,
    }
    data = SlabFormwork(**{**defaults, **values})
    record = ObservationRecord(
        id=f"o{next(_ids)}",
        project_id="p",
        element=KEY,
        frame_version=1,
        storey=storey,
        source="manual",
        geometry=None,
        values=data.model_dump(),
        created_at="2026-01-01T00:00:00+00:00",
    )
    return Observed(record=record, data=data)


# 1. Rectangular slab soffit area
def test_rectangular_slab_soffit_area():
    slab = obs(mark="S1", length_m=6.0, width_m=4.0, thickness_m=0.20, propping_height_m=2.8)
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    assert soffit_item.quantity == 24.0
    assert soffit_item.unit == "m2"
    assert soffit_item.description == "Slab soffit, up to 300 thick, propping up to 3 m"
    assert soffit_item.section == SECTION
    assert soffit_item.storey == "Level 1"
    assert soffit_item.basis == "6.000 x 4.000"


# 2. Slab-edge face area using applicable height (<= 500 mm in m, > 500 mm in m2)
def test_slab_edge_under_500mm():
    # 6.0 x 4.0 m slab, 200 mm thick -> perimeter = 20.0 m <= 500 mm -> unit 'm'
    slab = obs(length_m=6.0, width_m=4.0, thickness_m=0.20)
    items = quantify([slab], FRAME)
    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.unit == "m"
    assert edge_item.quantity == 20.0
    assert edge_item.description == "Edge of slab, 200 high"
    assert edge_item.item_code == "15"


def test_slab_edge_over_500mm():
    # Deep transfer slab 600 mm thick -> perimeter = 20.0 m > 500 mm -> unit 'm2'
    slab = obs(length_m=6.0, width_m=4.0, thickness_m=0.60)
    items = quantify([slab], FRAME)
    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.unit == "m2"
    assert edge_item.quantity == 12.0  # 20.0 m x 0.60 m
    assert edge_item.description == "Edge of slab, 600 high (over 500 high)"
    assert edge_item.item_code == "15"


# 3. Opening-edge face area
def test_opening_edge_face_area():
    # Opening 1.5 x 1.2 m, perimeter = 5.4 m, thickness = 200 mm
    slab = obs(opening_count=1, opening_perimeter_m=5.4, thickness_m=0.20)
    items = quantify([slab], FRAME)
    opening_item = next(it for it in items if it.id.endswith(":opening_edge"))
    assert opening_item.unit == "m"
    assert opening_item.quantity == 5.4
    assert opening_item.description == "Edge of opening, 200 high"

    # Deep opening edge > 500 mm (e.g. 700 mm drop or slab)
    slab_deep = obs(opening_count=1, opening_perimeter_m=4.0, opening_edge_height_m=0.70)
    items_deep = quantify([slab_deep], FRAME)
    deep_opening_item = next(it for it in items_deep if it.id.endswith(":opening_edge"))
    assert deep_opening_item.unit == "m2"
    assert deep_opening_item.quantity == 2.8  # 4.0 x 0.70
    assert deep_opening_item.description == "Edge of opening, 700 high (over 500 high)"


# 4. Beam footprint deductions
def test_beam_footprint_deductions():
    # 8.0 x 5.0 m = 40.0 m2, interior beam deduction = 2.82 m2
    slab = obs(length_m=8.0, width_m=5.0, beam_deduction_m2=2.82)
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    assert soffit_item.quantity == 37.18
    assert "beams 2.820" in soffit_item.basis


# 5. Column footprint deductions
def test_column_footprint_deductions():
    # 8.0 x 5.0 m = 40.0 m2, 4 columns 0.4 x 0.4 = 0.64 m2
    slab = obs(length_m=8.0, width_m=5.0, column_deduction_m2=0.64)
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    assert soffit_item.quantity == 39.36
    assert "columns 0.640" in soffit_item.basis


# 6. Specific opening deduction test cases
def test_opening_exactly_5m2():
    # One opening of exactly 5.0 m2: NOT deducted per NRM 2 note 6 ("voids of 5 m2 or less")
    slab = obs(
        length_m=10.0,
        width_m=6.0,  # gross 60.0 m2
        opening_count=1,
        opening_area_m2=5.0,
        opening_perimeter_m=9.0,
    )
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    # Gross area is not reduced because 5.0 m2 <= 5.0 m2
    assert soffit_item.quantity == 60.0
    opening_item = next(it for it in items if it.id.endswith(":opening_edge"))
    assert opening_item.quantity == 9.0

    issues = check([slab], items, FRAME)
    assert any(i.code == "small_void_not_deducted" for i in issues)


def test_opening_greater_than_5m2():
    # One opening of 6.5 m2 (> 5.0 m2): IS deducted from soffit
    slab = obs(
        length_m=10.0,
        width_m=6.0,  # gross 60.0 m2
        opening_count=1,
        opening_area_m2=6.5,
        opening_perimeter_m=10.5,
    )
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    assert soffit_item.quantity == 53.5  # 60.0 - 6.5


def test_several_small_openings_combined_over_5m2():
    # 3 openings of 2.0 m2 each = 6.0 m2 combined. Each is individually <= 5 m2.
    # Therefore, none qualify for deduction under NRM 2 item 13 note 6.
    slab = obs(
        length_m=10.0,
        width_m=6.0,  # gross 60.0 m2
        opening_count=3,
        opening_area_m2=6.0,
        voids_under_5m2_area_m2=6.0,
        voids_over_5m2_area_m2=0.0,
        opening_perimeter_m=18.0,
    )
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    # Soffit is NOT deducted because no individual void > 5 m2
    assert soffit_item.quantity == 60.0
    opening_item = next(it for it in items if it.id.endswith(":opening_edge"))
    assert opening_item.quantity == 18.0

    issues = check([slab], items, FRAME)
    assert any(i.code == "small_void_not_deducted" for i in issues)


def test_mixture_small_and_large_openings():
    # Mixture: one 7.0 m2 opening (> 5 m2) and two 1.5 m2 openings (total 3.0 m2 <= 5 m2)
    # Total opening area = 10.0 m2. Only the 7.0 m2 opening qualifies for deduction.
    slab = obs(
        length_m=10.0,
        width_m=8.0,  # gross 80.0 m2
        opening_count=3,
        opening_area_m2=10.0,
        voids_over_5m2_area_m2=7.0,
        voids_under_5m2_area_m2=3.0,
        opening_perimeter_m=20.0,
    )
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    # Only 7.0 m2 is deducted
    assert soffit_item.quantity == 73.0  # 80.0 - 7.0


def test_missing_or_inconsistent_qualifying_opening_data():
    # Multiple openings total 7.5 m2 (> 5 m2), but voids_over_5m2_area_m2 is unspecified (0.0).
    # Cannot establish which openings qualify -> deduction is NOT applied; warning issued.
    slab_unspecified = obs(
        length_m=10.0,
        width_m=6.0,
        opening_count=3,
        opening_area_m2=7.5,
        opening_perimeter_m=12.0,
    )
    items = quantify([slab_unspecified], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    assert soffit_item.quantity == 60.0  # not deducted

    issues = check([slab_unspecified], items, FRAME)
    assert any(i.code == "opening_deduction_ambiguity" and i.severity == "warning" for i in issues)

    # Inconsistent data: voids_over_5m2_area_m2 specified as 4.0 m2 (cannot be <= 5 m2)
    slab_invalid_threshold = obs(
        length_m=10.0,
        width_m=6.0,
        opening_count=1,
        voids_over_5m2_area_m2=4.0,
    )
    issues_invalid = check([slab_invalid_threshold], quantify([slab_invalid_threshold], FRAME), FRAME)
    assert any(i.code == "invalid_void_threshold" and i.severity == "error" for i in issues_invalid)

    # Inconsistent data: sum of breakdowns exceeds total opening area (blocking error)
    slab_mismatch = obs(
        length_m=10.0,
        width_m=6.0,
        opening_count=2,
        opening_area_m2=8.0,
        voids_over_5m2_area_m2=6.0,
        voids_under_5m2_area_m2=4.0,  # 6.0 + 4.0 = 10.0 > 8.0
    )
    issues_mismatch = check([slab_mismatch], quantify([slab_mismatch], FRAME), FRAME)
    assert any(i.code == "opening_breakdown_mismatch" and i.severity == "error" for i in issues_mismatch)


# 7. Edge beams replacing separately measured slab edges
def test_edge_beams_replacing_slab_edges():
    slab = obs(
        length_m=5.30,
        width_m=4.30,
        edge_beam_perimeter_m=19.20,
    )
    items = quantify([slab], FRAME)
    assert not any(it.id.endswith(":edge") for it in items)


# 8. Slab-to-wall and other relevant interfaces
def test_slab_to_wall_interface():
    slab = obs(
        length_m=10.0,
        width_m=6.0,
        wall_perimeter_m=10.0,
        wall_deduction_m2=2.50,
    )
    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    assert soffit_item.quantity == 57.50

    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.quantity == 22.0
    assert edge_item.unit == "m"


# 9. Drops, steps, and deduplication
def test_steps_and_drops_with_deduplication():
    # 10.0 x 10.0 m slab (100 m2). Drop panel 3.0 x 3.0 m (9.0 m2), 350 mm thick (step down 150 mm).
    # Base slab soffit must deduct 9.0 m2 so it is not double-counted across thickness bands!
    slab = obs(
        length_m=10.0,
        width_m=10.0,  # gross 100.0 m2
        thickness_m=0.200,
        drop_area_m2=9.0,
        drop_thickness_m=0.350,
        step_length_m=12.0,  # perimeter of drop panel
        step_height_m=0.150,  # 350 - 200 = 150 mm step
    )
    items = quantify([slab], FRAME)

    # Base soffit: 100 - 9 = 91 m2 in "up to 300 thick" band
    base_soffit = next(it for it in items if it.id.endswith(":soffit"))
    assert base_soffit.quantity == 91.0
    assert "up to 300 thick" in base_soffit.description

    # Drop soffit: 9 m2 in "300 to 450 thick" band
    drop_soffit = next(it for it in items if it.id.endswith(":drop_soffit"))
    assert drop_soffit.quantity == 9.0
    assert "300 to 450 thick" in drop_soffit.description

    # Total horizontal soffit contact area = 91 + 9 = 100 m2 (exact gross footprint, no double counting!)
    assert base_soffit.quantity + drop_soffit.quantity == 100.0

    # Vertical step in soffit: 12.0 m, 150 mm high (NRM 2 Item 30 for soffit steps)
    step_item = next(it for it in items if it.id.endswith(":step"))
    assert step_item.unit == "m"
    assert step_item.quantity == 12.0
    assert step_item.item_code == "30"


# 10. Sloping slab true surface area conversion
def test_sloping_slab_surface_area_conversion():
    # Plan dimensions 6.0 m x 4.0 m = 24.0 m2 plan area.
    # Uniform planar slope = 30 degrees -> cos(30°) = sqrt(3)/2 ~= 0.866025
    # True surface area = 24.0 / cos(30°) = 27.713 m2
    slab_slope = obs(
        length_m=6.0,
        width_m=4.0,
        slope_degrees=30.0,
        thickness_m=0.20,
    )
    items = quantify([slab_slope], FRAME)
    soffit_item = next(it for it in items if it.item_code == "18")
    expected_true_area = 24.0 / math.cos(math.radians(30.0))
    assert soffit_item.quantity == pytest.approx(round(expected_true_area, 3), abs=0.001)
    assert soffit_item.description.startswith("Sloping slab soffit")

    # Top surface formwork (Item 28) for slope 30° > 15° uses the true sloping surface area
    top_item = next(it for it in items if it.item_code == "28")
    assert top_item.quantity == soffit_item.quantity
    assert top_item.unit == "m2"

    # Explicit gross_area_m2 override: supplied directly as actual surface area (not double-corrected)
    slab_override = obs(
        length_m=6.0,
        width_m=4.0,
        gross_area_m2=28.5,  # pre-calculated actual surface area
        slope_degrees=30.0,
    )
    items_override = quantify([slab_override], FRAME)
    soffit_override = next(it for it in items_override if it.item_code == "18")
    assert soffit_override.quantity == 28.5  # uses 28.5 directly without dividing by cos(30°) again


# 11. Excessive deductions regression test
def test_excessive_deductions_blocks_boq_and_emits_no_items(client, project_with_pages):
    # Regression test: deductions equal or exceeding gross area must generate an error
    # and must NOT emit partial or zero-area items that could be mistaken for valid quantities.
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Level 1", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # Gross area 4.0 x 3.0 = 12.0 m2. Beam deduction = 15.0 m2 (exceeds gross area)
    obs_record = obs(length_m=4.0, width_m=3.0, beam_deduction_m2=15.0)

    # 1. quantify() emits no items for this invalid observation
    items = quantify([obs_record], FRAME)
    assert len(items) == 0

    # 2. check() reports excessive_deductions with severity='error'
    issues = check([obs_record], items, FRAME)
    assert any(i.code == "excessive_deductions" and i.severity == "error" for i in issues)

    # 3. Post observation to API
    resp = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Level 1",
            "values": {
                "mark": "S_ERR",
                "length_m": 4.0,
                "width_m": 3.0,
                "thickness_m": 0.20,
                "beam_deduction_m2": 15.0,
            },
        },
    )
    assert resp.status_code == 200

    # Element result shows 0 items and the error issue
    result = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert len(result["items"]) == 0
    assert any(i["code"] == "excessive_deductions" and i["severity"] == "error" for i in result["issues"])

    # 4. Attempt to confirm in Review: MUST be blocked with 409
    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["detail"] == "Fix errors before confirming"

    # 5. BOQ endpoint returns empty list: invalid deductions cannot reach BOQ
    boq = client.get(f"/api/projects/{project_id}/boq").json()
    assert boq == []


# 12. Perimeter validation tests
def test_perimeter_validation():
    # 5.0 x 4.0 m slab -> nominal perimeter = 18.0 m
    # Deductions: edge beam (12 m) + wall (8 m) = 20 m > 18 m -> error
    slab_exceeded = obs(length_m=5.0, width_m=4.0, edge_beam_perimeter_m=12.0, wall_perimeter_m=8.0)
    issues = check([slab_exceeded], quantify([slab_exceeded], FRAME), FRAME)
    assert any(i.code == "perimeter_deduction_exceeded" and i.severity == "error" for i in issues)

    # Explicit exposed edge (10 m) + edge beam (5 m) + wall (5 m) = 20 m > 18 m -> error
    slab_breakdown_exceeded = obs(
        length_m=5.0,
        width_m=4.0,
        exposed_edge_length_m=10.0,
        edge_beam_perimeter_m=5.0,
        wall_perimeter_m=5.0,
    )
    issues_breakdown = check([slab_breakdown_exceeded], quantify([slab_breakdown_exceeded], FRAME), FRAME)
    assert any(i.code == "perimeter_breakdown_exceeded" and i.severity == "error" for i in issues_breakdown)


# 13. Thickness and propping height banding helpers
def test_thickness_and_propping_bands():
    assert thickness_band(0.150) == "up to 300 thick"
    assert thickness_band(0.300) == "up to 300 thick"
    assert thickness_band(0.350) == "300 to 450 thick"
    assert thickness_band(0.450) == "300 to 450 thick"
    assert thickness_band(0.500) == "over 450 thick (500 mm)"

    assert propping_band(2.8) == "propping up to 3 m"
    assert propping_band(3.0) == "propping up to 3 m"
    assert propping_band(3.5) == "propping over 3 m to 4.5 m"
    assert propping_band(4.5) == "propping over 3 m to 4.5 m"
    assert propping_band(5.0) == "propping over 4.5 m to 6 m"
    assert propping_band(6.5) == "propping over 6 m to 7.5 m"


# 14. Validation checks: missing storey, duplicate marks, unusual values
def test_checks():
    no_storey = obs(storey=None, mark="S1")
    high_ded = obs(mark="S3", length_m=4.0, width_m=3.0, beam_deduction_m2=7.0)  # > 50%
    unusual_thick = obs(mark="S6", thickness_m=0.600)
    twin_a, twin_b = obs(mark="S7"), obs(mark="S7")

    observed = [no_storey, high_ded, unusual_thick, twin_a, twin_b]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    by_code = {issue.code: issue for issue in issues}
    assert by_code["storey_missing"].severity == "error"
    assert by_code["storey_missing"].observation_ids == [no_storey.record.id]
    assert by_code["high_deduction_ratio"].severity == "warning"
    assert by_code["thickness_unusual"].severity == "warning"
    assert by_code["duplicate_mark"].severity == "warning"
    assert set(by_code["duplicate_mark"].observation_ids) == {twin_a.record.id, twin_b.record.id}


# 15. Pydantic validation rejects negative or zero dimensions
def test_model_validation():
    with pytest.raises(ValidationError):
        SlabFormwork(mark="S1", length_m=0, width_m=4, thickness_m=0.2)
    with pytest.raises(ValidationError):
        SlabFormwork(mark="S1", length_m=5, width_m=-1, thickness_m=0.2)
    with pytest.raises(ValidationError):
        SlabFormwork(mark="S1", length_m=5, width_m=4, thickness_m=0)


# 16. Drawing-scale conversion in measure()
def test_measure_converts_box_to_metres():
    values = measure(Geometry(page_id="pg", bbox=(50, 50, 250, 350)), FRAME)
    assert values["length_m"] == pytest.approx(3.0)
    assert values["width_m"] == pytest.approx(2.0)


# 17. Element registration through /api/elements
def test_listed_in_elements_api(client):
    elements = client.get("/api/elements").json()
    keys = [e["key"] for e in elements]
    assert KEY in keys
    spec = next(e for e in elements if e["key"] == KEY)
    assert spec["display_name"] == "Slab formwork"
    assert spec["section"] == SECTION
    assert spec["has_prompt"] is True
    assert "mark" in spec["schema"]["required"]
    assert "length_m" in spec["schema"]["required"]
    assert "width_m" in spec["schema"]["required"]
    assert "thickness_m" in spec["schema"]["required"]


# 18. End-to-end observation submission and quantity generation through API
def test_api_observation_and_result(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(
        f"/api/pages/{page_id}/scale",
        json={"method": "points", "p1": [0, 0], "p2": [100, 0], "distance_m": 1.0},
    )
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Level 1", "level_m": 3.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    response = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Level 1",
            "geometry": {"page_id": page_id, "bbox": [100, 100, 500, 400]},
            "values": {
                "mark": "S101",
                "thickness_m": 0.20,
                "beam_deduction_m2": 1.5,
                "opening_perimeter_m": 4.0,
            },
        },
    )
    assert response.status_code == 200, response.text

    result = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert len(result["observations"]) == 1
    soffit_item = next(it for it in result["items"] if it["item_code"] == "16")
    assert soffit_item["quantity"] == 10.5
    assert soffit_item["unit"] == "m2"

    opening_item = next(it for it in result["items"] if it["id"].endswith(":opening_edge"))
    assert opening_item["quantity"] == 4.0
    assert opening_item["unit"] == "m"


# 19. REGRESSION TEST: Exact worked example from Part 7 of Formwork Measurement Brief
def test_worked_example_brief_part_7():
    """Regression test against the exact worked example in Part 7 of Formwork_Measurement_Brief.pdf.

    Input specifications:
    - Overall slab outline flush with edge beams and columns: 5.30 m x 4.30 m.
    - 4 corner columns C1: 300 x 300 mm.
    - Edge beams B1 (2 nr along 5 m sides): 300 x 600, clear span 4.70 m.
    - Edge beams B2 (2 nr along 4 m sides): 300 x 600, clear span 3.70 m.
    - Secondary beam B3: 250 x 500, mid-span between B1 beams, clear span 3.70 m.
    - Slab thickness: 200 mm.
    - Floor-to-floor height: 3.20 m -> Propping height = 3.20 - 0.20 = 3.00 m.
    - Slab opening: 1.00 m x 1.00 m (1 m2 <= 5 m2 threshold, not deducted from soffit).
    - Perimeter of opening: 4 x 1.00 = 4.00 m.
    - Outer slab edge: replaced by outer face of edge beams already measured; no separate slab edge.

    Brief expected quantities (Part 7.4 & 7.6):
    - Slab soffit:
      Clear area between inner faces of edge beams = 4.70 x 3.70 = 17.39 m2.
      Less secondary beam B3 footprint = 0.25 x 3.70 = 0.925 m2.
      Void of 1.0 m2 is not deducted.
      Exact slab soffit = 17.39 - 0.925 = 16.465 m2 (rounds to 16.47 m2).
      Item: "Slab soffit, up to 300 thick, propping up to 3 m", Unit: "m2".
    - Opening edge:
      4.00 m, 200 mm high.
      Item: "Edge of opening, 200 high", Unit: "m".
    - Outer slab edge: 0 m.
    """
    # Method A: Measured bay between inner faces of edge beams (4.70 x 3.70)
    bay_clear = obs(
        mark="Bay 1 (clear)",
        length_m=4.70,
        width_m=3.70,
        thickness_m=0.20,
        propping_height_m=3.00,
        beam_deduction_m2=0.925,  # B3: 0.25 x 3.70
        opening_count=1,
        opening_area_m2=1.00,
        opening_perimeter_m=4.00,
        voids_under_5m2_area_m2=1.00,
        edge_beam_perimeter_m=2 * (4.70 + 3.70),  # all 4 inner boundary edges bounded by edge beams
    )
    items_a = quantify([bay_clear], FRAME)
    soffit_a = next(it for it in items_a if it.item_code == "16")
    opening_edge_a = next(it for it in items_a if it.id.endswith(":opening_edge"))

    assert soffit_a.quantity == pytest.approx(16.465, abs=0.001)
    assert soffit_a.description == "Slab soffit, up to 300 thick, propping up to 3 m"
    assert soffit_a.unit == "m2"
    assert opening_edge_a.quantity == 4.00
    assert opening_edge_a.description == "Edge of opening, 200 high"
    assert opening_edge_a.unit == "m"
    assert not any(it.id.endswith(":edge") for it in items_a)

    # Method B: Measured from gross slab outline (5.30 x 4.30)
    # Gross area = 5.30 x 4.30 = 22.79 m2
    # Beams footprint: 2 x (0.30 x 4.70) + 2 x (0.30 x 3.70) + (0.25 x 3.70) = 2.82 + 2.22 + 0.925 = 5.965 m2
    # Columns footprint: 4 x (0.30 x 0.30) = 0.36 m2
    # Total deductions = 5.965 + 0.36 = 6.325 m2
    # Net soffit = 22.79 - 6.325 = 16.465 m2
    bay_gross = obs(
        mark="Bay 1 (gross)",
        length_m=5.30,
        width_m=4.30,
        thickness_m=0.20,
        propping_height_m=3.00,
        beam_deduction_m2=5.965,
        column_deduction_m2=0.36,
        opening_count=1,
        opening_area_m2=1.00,
        opening_perimeter_m=4.00,
        voids_under_5m2_area_m2=1.00,
        edge_beam_perimeter_m=2 * (5.30 + 4.30),
    )
    items_b = quantify([bay_gross], FRAME)
    soffit_b = next(it for it in items_b if it.item_code == "16")
    opening_edge_b = next(it for it in items_b if it.id.endswith(":opening_edge"))

    assert soffit_b.quantity == pytest.approx(16.465, abs=0.001)
    assert opening_edge_b.quantity == 4.00
    assert not any(it.id.endswith(":edge") for it in items_b)


# 20. REGRESSION TEST: Count multiplier (count > 1) across all items
def test_count_multiplier_across_all_items():
    slab = obs(
        mark="S_MULT",
        length_m=6.0,
        width_m=4.0,
        thickness_m=0.20,
        count=3,
        beam_deduction_m2=2.0,
        opening_count=1,
        opening_perimeter_m=4.0,
        drop_area_m2=3.0,
        drop_thickness_m=0.35,
        step_length_m=6.0,
        step_height_m=0.15,
    )
    items = quantify([slab], FRAME)

    # Base soffit: 3 bays x (24 - 2 beam - 3 drop) = 3 x 19 = 57.0 m2
    base_soffit = next(it for it in items if it.id.endswith(":soffit"))
    assert base_soffit.quantity == 57.0
    assert base_soffit.basis == "3 x (24.000 - 5.000)"

    # Drop soffit: 3 bays x 3.0 = 9.0 m2
    drop_soffit = next(it for it in items if it.id.endswith(":drop_soffit"))
    assert drop_soffit.quantity == 9.0

    # Step: 3 bays x 6.0 = 18.0 m
    step_item = next(it for it in items if it.id.endswith(":step"))
    assert step_item.quantity == 18.0
    assert step_item.unit == "m"
    assert step_item.item_code == "30"

    # Outer edge: 3 bays x 20.0 = 60.0 m
    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.quantity == 60.0

    # Opening edge: 3 bays x 4.0 = 12.0 m
    opening_edge = next(it for it in items if it.id.endswith(":opening_edge"))
    assert opening_edge.quantity == 12.0


# 21. REGRESSION TEST: Sloping top formwork does not deduct sub-slab downstands or drops
def test_sloping_top_formwork_with_beam_deductions_and_drops():
    # 6.0 x 4.0 m plan = 24.0 m2 plan. Slope 30° -> true surface area = 24 / cos(30°) = 27.713 m2
    # Downstand beam: 4.0 m2 below slab
    # Drop panel: 3.0 m2 below slab
    # Column: 0.5 m2 passing through slab
    # Large void: 6.0 m2 opening
    slab = obs(
        mark="S_SLOPE_COMPLEX",
        length_m=6.0,
        width_m=4.0,
        slope_degrees=30.0,
        thickness_m=0.20,
        beam_deduction_m2=4.0,
        drop_area_m2=3.0,
        column_deduction_m2=0.5,
        opening_count=1,
        opening_area_m2=6.0,
        voids_over_5m2_area_m2=6.0,
        opening_perimeter_m=10.0,
    )
    items = quantify([slab], FRAME)
    true_gross = 24.0 / math.cos(math.radians(30.0))

    # Soffit (Item 18): deducts beams, drop, column, and large void
    # Net soffit = 27.713 - (4.0 + 3.0 + 0.5 + 6.0) = 27.713 - 13.5 = 14.213 m2
    soffit_item = next(it for it in items if it.item_code == "18")
    assert soffit_item.quantity == pytest.approx(round(true_gross - 13.5, 3), abs=0.001)

    # Sloping top surface (Item 28):
    # Only deducts large void (6.0) and penetrating column (0.5).
    # MUST NOT deduct downstand beam (4.0) or drop soffit (3.0)!
    # Net top = 27.713 - (6.0 + 0.5) = 27.713 - 6.5 = 21.213 m2
    top_item = next(it for it in items if it.item_code == "28")
    expected_top = round(true_gross - 6.5, 3)
    assert top_item.quantity == pytest.approx(expected_top, abs=0.001)
    assert top_item.quantity > soffit_item.quantity  # top formwork covers the continuous top over downstands!


# 22. REGRESSION TEST: Irregular slab perimeter does not raise blocking error
def test_irregular_slab_perimeter_warning_not_blocking_error(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Level 1", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # L-shaped slab: gross_area_m2 = 120.0 m2. Bounding box length=12.0, width=10.0 (nominal 2*(12+10)=44m)
    # Actual perimeter of L-shape with edge beams and walls = 56.0 m > 44.0 m
    obs_data = obs(
        mark="S_IRREG",
        length_m=12.0,
        width_m=10.0,
        gross_area_m2=120.0,
        edge_beam_perimeter_m=36.0,
        wall_perimeter_m=20.0,  # 36 + 20 = 56 m > 44 m
    )
    items = quantify([obs_data], FRAME)
    issues = check([obs_data], items, FRAME)

    # Must NOT have blocking errors
    assert not any(i.severity == "error" for i in issues)
    # Emits warning that exposed edge was unspecified for irregular slab
    assert any(i.code == "irregular_perimeter_unspecified" and i.severity == "warning" for i in issues)

    # Post observation to API and verify confirm succeeds (not blocked with 409!)
    resp = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Level 1",
            "geometry": {"page_id": page_id, "bbox": [0, 0, 709, 591]},
            "values": {
                "mark": "S_IRREG",
                "length_m": 12.0,
                "width_m": 10.0,
                "gross_area_m2": 120.0,
                "thickness_m": 0.20,
                "edge_beam_perimeter_m": 36.0,
                "wall_perimeter_m": 20.0,
            },
        },
    )
    assert resp.status_code == 200
    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 200  # Confirmed successfully!


# 23. REGRESSION TEST: Step classification for top vs soffit (Item 29 vs Item 30)
def test_step_item_classification_top_vs_soffit():
    # 1. Soffit step <= 500 mm: Item 30, unit "m"
    slab_soffit_low = obs(step_length_m=8.0, step_height_m=0.15, step_location="soffit")
    items_s_low = quantify([slab_soffit_low], FRAME)
    step_s_low = next(it for it in items_s_low if it.id.endswith(":step"))
    assert step_s_low.item_code == "30"
    assert step_s_low.unit == "m"
    assert step_s_low.description == "Step in slab soffit, 150 high"

    # 2. Soffit step > 500 mm: Item 30, unit "m2"
    slab_soffit_high = obs(step_length_m=8.0, step_height_m=0.60, step_location="soffit")
    items_s_high = quantify([slab_soffit_high], FRAME)
    step_s_high = next(it for it in items_s_high if it.id.endswith(":step"))
    assert step_s_high.item_code == "30"
    assert step_s_high.unit == "m2"
    assert step_s_high.quantity == 4.8
    assert "Step in slab soffit, 600 high (over 500 high)" in step_s_high.description

    # 3. Top surface step <= 500 mm: Item 29, unit "m"
    slab_top_low = obs(step_length_m=5.0, step_height_m=0.10, step_location="top")
    items_t_low = quantify([slab_top_low], FRAME)
    step_t_low = next(it for it in items_t_low if it.id.endswith(":step"))
    assert step_t_low.item_code == "29"
    assert step_t_low.unit == "m"
    assert step_t_low.description == "Step in slab top surface, 100 high"

    # 4. Top surface step > 500 mm: Item 29, unit "m2"
    slab_top_high = obs(step_length_m=5.0, step_height_m=0.75, step_location="top")
    items_t_high = quantify([slab_top_high], FRAME)
    step_t_high = next(it for it in items_t_high if it.id.endswith(":step"))
    assert step_t_high.item_code == "29"
    assert step_t_high.unit == "m2"
    assert step_t_high.quantity == 3.75
    assert "Step in slab top surface, 750 high (over 500 high)" in step_t_high.description


# 24. REGRESSION TEST: Incomplete opening breakdown warning
def test_incomplete_opening_breakdown_warning():
    # Total opening area 12.0 m2 across 3 openings.
    # User specifies voids_under_5m2_area_m2 = 3.0 m2, but leaves voids_over_5m2_area_m2 = 0.0.
    # The remaining 9.0 m2 is unallocated. Must emit opening_deduction_ambiguity warning!
    slab = obs(
        length_m=10.0,
        width_m=8.0,
        opening_count=3,
        opening_area_m2=12.0,
        voids_under_5m2_area_m2=3.0,
        voids_over_5m2_area_m2=0.0,
    )
    issues = check([slab], quantify([slab], FRAME), FRAME)
    assert any(i.code == "opening_deduction_ambiguity" and i.severity == "warning" for i in issues)


# 25. REGRESSION TEST: Impossible opening breakdown blocks Review confirmation
def test_impossible_opening_breakdown_blocks_review(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Level 1", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # Total openings = 6.0 m2, but components sum to 8.0 + 3.0 = 11.0 m2 > 6.0 m2
    resp = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Level 1",
            "values": {
                "mark": "S_ERR_OPEN",
                "length_m": 8.0,
                "width_m": 6.0,
                "thickness_m": 0.20,
                "opening_count": 2,
                "opening_area_m2": 6.0,
                "voids_over_5m2_area_m2": 8.0,
                "voids_under_5m2_area_m2": 3.0,
            },
        },
    )
    assert resp.status_code == 200

    # Must be a blocking error
    result = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert any(i["code"] == "opening_breakdown_mismatch" and i["severity"] == "error" for i in result["issues"])

    # Review confirmation MUST be blocked with 409
    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["detail"] == "Fix errors before confirming"


# 26. REGRESSION TEST: Drop panel missing step warning
def test_drop_panel_missing_step_warning():
    # Drop panel 10.0 m2 recorded, but step_length_m is 0
    slab = obs(
        length_m=8.0,
        width_m=6.0,
        drop_area_m2=10.0,
        drop_thickness_m=0.35,
        step_length_m=0.0,
    )
    issues = check([slab], quantify([slab], FRAME), FRAME)
    assert any(i.code == "drop_step_missing" and i.severity == "warning" for i in issues)


# 27. REGRESSION TEST: Opening geometry derived from length and width (800 x 600 mm)
def test_opening_geometry_derived_from_dimensions():
    # 800 x 600 mm opening: area = 0.8 * 0.6 = 0.48 m2, perim = 2 * (0.8 + 0.6) = 2.8 m
    slab = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        opening_count=1,
        opening_length_m=0.8,
        opening_width_m=0.6,
    )
    assert slab.data.opening_area_m2 == pytest.approx(0.48, abs=0.001)
    assert slab.data.opening_perimeter_m == pytest.approx(2.8, abs=0.001)
    assert slab.data.voids_under_5m2_area_m2 == pytest.approx(0.48, abs=0.001)
    assert slab.data.voids_over_5m2_area_m2 == 0.0

    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    opening_edge_item = next(it for it in items if it.id.endswith(":opening_edge"))

    # Small void <= 5 m2 is NOT deducted from soffit
    assert soffit_item.quantity == 18.0
    assert opening_edge_item.quantity == 2.8
    assert opening_edge_item.unit == "m"
    assert opening_edge_item.description == "Edge of opening, 150 high"


# 28. REGRESSION TEST: Opening geometry safely extracted from notes
def test_opening_geometry_derived_from_notes():
    # As observed in real drawing test where model stored dimension in notes
    slab = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        opening_count=1,
        opening_area_m2=0.0,
        opening_perimeter_m=0.0,
        notes=(
            "Upper-right panel, grids B-C / B3-2. "
            "One opening labelled OPENING 800 x 600 (dimensions retained in note)"
        ),
    )
    assert slab.data.opening_length_m == 0.8
    assert slab.data.opening_width_m == 0.6
    assert slab.data.opening_area_m2 == pytest.approx(0.48, abs=0.001)
    assert slab.data.opening_perimeter_m == pytest.approx(2.8, abs=0.001)

    items = quantify([slab], FRAME)
    opening_edge_item = next(it for it in items if it.id.endswith(":opening_edge"))
    assert opening_edge_item.quantity == 2.8
    assert opening_edge_item.unit == "m"


# 29. REGRESSION TEST: Opening count > 0 with missing dimensions flagged appropriately
def test_opening_count_with_missing_dimensions_flagged():
    slab = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        opening_count=1,
        opening_length_m=None,
        opening_width_m=None,
        opening_area_m2=0.0,
        opening_perimeter_m=0.0,
        notes="Opening present near column, size not given",
    )
    issues = check([slab], quantify([slab], FRAME), FRAME)
    assert any(i.code == "opening_dimensions_missing" and i.severity == "warning" for i in issues)


# 30. REGRESSION TEST: Large opening > 5 m2 deducted from soffit without double counting
def test_large_opening_deduction_and_edge():
    # 3.0 m x 2.0 m void = 6.0 m2 (> 5.0 m2), perimeter = 10.0 m
    slab = obs(
        mark="S1",
        length_m=10.0,
        width_m=6.0,
        thickness_m=0.20,
        opening_count=1,
        opening_length_m=3.0,
        opening_width_m=2.0,
    )
    assert slab.data.opening_area_m2 == 6.0
    assert slab.data.opening_perimeter_m == 10.0
    assert slab.data.voids_over_5m2_area_m2 == 6.0

    items = quantify([slab], FRAME)
    soffit_item = next(it for it in items if it.item_code == "16")
    opening_edge_item = next(it for it in items if it.id.endswith(":opening_edge"))

    # Net soffit = 60.0 - 6.0 = 54.0 m2
    assert soffit_item.quantity == 54.0
    assert opening_edge_item.quantity == 10.0
    assert opening_edge_item.unit == "m"


# 31. REGRESSION TEST: Multiple distinct slab panels sharing mark S1 not flagged as duplicates
def test_distinct_panels_sharing_mark_not_flagged_as_duplicates():
    p1 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Upper-left panel, grids A-B / B3-2")
    p2 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Upper-right panel, grids B-C / B3-2")
    p3 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Lower-left panel, grids A-B / 1-B3")
    p4 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Lower-right panel, grids B-C / 1-B3")

    observed = [p1, p2, p3, p4]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    # NONE of these 4 panels should be flagged as duplicate_mark
    assert not any(i.code == "duplicate_mark" for i in issues)


# 32. REGRESSION TEST: Genuine duplicate observations detected
def test_genuine_duplicates_detected():
    # Exactly identical observations without distinguishing notes or geometry
    dup1 = obs(mark="S1", length_m=6.0, width_m=3.0, thickness_m=0.15, notes="")
    dup2 = obs(mark="S1", length_m=6.0, width_m=3.0, thickness_m=0.15, notes="")

    observed = [dup1, dup2]
    issues = check(observed, quantify(observed, FRAME), FRAME)
    dup_issue = next((i for i in issues if i.code == "duplicate_mark"), None)
    assert dup_issue is not None
    assert dup_issue.severity == "warning"
    assert set(dup_issue.observation_ids) == {dup1.record.id, dup2.record.id}


# 33. REGRESSION TEST: Overlapping bounding boxes detected as genuine duplicates
def test_overlapping_bboxes_detected_as_duplicates():
    box_a = Geometry(page_id="p1", bbox=(100.0, 100.0, 300.0, 200.0))
    box_b = Geometry(page_id="p1", bbox=(105.0, 102.0, 305.0, 202.0))  # High overlap > 0.8 IoU

    obs_a = obs(mark="S1", length_m=6.0, width_m=3.0)
    obs_b = obs(mark="S1", length_m=6.0, width_m=3.0)
    object.__setattr__(obs_a.record, "geometry", box_a)
    object.__setattr__(obs_b.record, "geometry", box_b)

    issues = check([obs_a, obs_b], quantify([obs_a, obs_b], FRAME), FRAME)
    assert any(i.code == "duplicate_mark" for i in issues)


def test_partial_geometry_overlap_is_a_blocking_error():
    left = obs(mark="Bay B-F/2-3", length_m=6.0, width_m=3.0, notes="Grid B-F / 2-3")
    right = obs(mark="Alternate B-F/2-3", length_m=6.0, width_m=3.0, notes="Grid B-F / 2-3")
    object.__setattr__(left.record, "source_page_id", "p1")
    object.__setattr__(right.record, "source_page_id", "p1")
    object.__setattr__(left.record, "geometry", Geometry(page_id="p1", bbox=(0, 0, 100, 100)))
    object.__setattr__(right.record, "geometry", Geometry(page_id="p1", bbox=(50, 0, 150, 100)))
    issues = check([left, right], quantify([left, right], FRAME), FRAME)
    assert any(issue.code == "overlapping_slab_geometry" and issue.severity == "error" for issue in issues)


def test_contained_geometry_overlap_is_a_blocking_error():
    whole = obs(mark="Zone B-F/2-3", length_m=8.0, width_m=4.0, notes="Grid B-F / 2-3")
    bay = obs(mark="Bay B-F/2-3", length_m=4.0, width_m=2.0, notes="Grid B-F / 2-3")
    object.__setattr__(whole.record, "source_page_id", "p1")
    object.__setattr__(bay.record, "source_page_id", "p1")
    object.__setattr__(whole.record, "geometry", Geometry(page_id="p1", bbox=(0, 0, 200, 200)))
    object.__setattr__(bay.record, "geometry", Geometry(page_id="p1", bbox=(50, 50, 150, 150)))
    issues = check([whole, bay], quantify([whole, bay], FRAME), FRAME)
    assert any(issue.code == "overlapping_slab_geometry" and issue.severity == "error" for issue in issues)


def test_same_claim_without_geometry_is_blocked_as_unresolved():
    first = obs(mark="Bay B-F/2-3", length_m=9.0, width_m=4.0, notes="Grid B-F / 2-3")
    second = obs(mark="Central B-F/2-3", length_m=8.0, width_m=4.0, notes="Grid B-F / 2-3")
    object.__setattr__(first.record, "source_page_id", "p1")
    object.__setattr__(second.record, "source_page_id", "p1")
    issues = check([first, second], quantify([first, second], FRAME), FRAME)
    assert any(issue.code == "unresolved_slab_overlap" and issue.severity == "error" for issue in issues)


# 34. REGRESSION TEST: Disjoint bounding boxes sharing a mark are not duplicates
def test_disjoint_bboxes_not_flagged_as_duplicates():
    box_1 = Geometry(page_id="p1", bbox=(100.0, 100.0, 300.0, 200.0))
    box_2 = Geometry(page_id="p1", bbox=(400.0, 100.0, 600.0, 200.0))  # Disjoint bay

    obs_1 = obs(mark="S1", length_m=6.0, width_m=3.0)
    obs_2 = obs(mark="S1", length_m=6.0, width_m=3.0)
    object.__setattr__(obs_1.record, "geometry", box_1)
    object.__setattr__(obs_2.record, "geometry", box_2)

    issues = check([obs_1, obs_2], quantify([obs_1, obs_2], FRAME), FRAME)
    assert not any(i.code == "duplicate_mark" for i in issues)


# 35. REGRESSION TEST: Internal shared boundaries not counted as outer slab edges
def test_internal_shared_boundaries_not_counted_as_outer_edges():
    # A panel bounded by 9m of edge beams and 9m of shared internal panel boundaries
    panel = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        edge_beam_perimeter_m=9.0,      # 6m along Grid 2, 3m along Grid A
        internal_edge_perimeter_m=9.0,  # 6m along B3, 3m along B1
    )
    items = quantify([panel], FRAME)
    # Nominal perim = 18.0 m. Deductions = 9.0 + 9.0 = 18.0 m. Exposed edge = 0.0 m.
    assert not any(it.id.endswith(":edge") for it in items)

    # If exposed_edge_length_m is explicitly set to 0.0:
    panel_internal = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        exposed_edge_length_m=0.0,
    )
    items_internal = quantify([panel_internal], FRAME)
    assert not any(it.id.endswith(":edge") for it in items_internal)


# 36. REGRESSION TEST: Real drawing test case full workflow
def test_real_drawing_four_panel_takeoff():
    # 4 panels S1 of 6.0 x 3.0 m, 150 mm thick, propping 3.35 m
    # Upper-right panel has opening 800 x 600 mm in notes
    p_ul = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.35,
        edge_beam_perimeter_m=9.0,
        internal_edge_perimeter_m=9.0,
        notes="Upper-left panel, grids A-B / B3-2. TOS +3.500",
    )
    p_ur = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.35,
        edge_beam_perimeter_m=9.0,
        internal_edge_perimeter_m=9.0,
        opening_count=1,
        notes="Upper-right panel, grids B-C / B3-2. TOS +3.500. One opening labelled OPENING 800 x 600",
    )
    p_ll = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.35,
        edge_beam_perimeter_m=9.0,
        internal_edge_perimeter_m=9.0,
        notes="Lower-left panel, grids A-B / 1-B3. TOS +3.500",
    )
    p_lr = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.35,
        edge_beam_perimeter_m=9.0,
        internal_edge_perimeter_m=9.0,
        notes="Lower-right panel, grids B-C / 1-B3. TOS +3.500",
    )

    observed = [p_ul, p_ur, p_ll, p_lr]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    # 1. Zero duplicate mark warnings
    assert not any(i.code == "duplicate_mark" for i in issues)
    # 2. Zero missing perimeter warnings
    assert not any(i.code == "opening_perimeter_missing" for i in issues)
    # 3. Opening edge item generated for 2.8 m
    opening_item = next(it for it in items if it.id.endswith(":opening_edge"))
    assert opening_item.quantity == 2.8
    assert opening_item.unit == "m"
    assert opening_item.description == "Edge of opening, 150 high"
    # 4. Zero slab edge items (because all edges are edge beams or internal shared boundaries)
    assert not any(it.id.endswith(":edge") for it in items)
    # 5. Soffit total: 4 x 18.0 = 72.0 m2 (test encodes zero beam deductions)
    soffit_total = sum(it.quantity for it in items if it.item_code == "16")
    assert soffit_total == 72.0


# 37. REGRESSION TEST: Opening notes explicit units (mm, m, mixed)
def test_opening_notes_explicit_units():
    # Explicit mm
    assert extract_opening_dims_from_notes("Opening 800 x 600 mm") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Opening 800mm x 600mm") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Opening 800 mm x 600 mm") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Void 1000 x 1000 mm") == (1.0, 1.0)

    # Explicit m
    assert extract_opening_dims_from_notes("Opening 1.2 x 0.9 m") == (1.2, 0.9)
    assert extract_opening_dims_from_notes("Opening 0.8m x 0.6m") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Opening 0.8 m x 0.6 m") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Opening 1m x 1m") == (1.0, 1.0)

    # Mixed explicit units
    assert extract_opening_dims_from_notes("Opening 800mm x 0.6m") == (0.8, 0.6)


# 38. REGRESSION TEST: Opening notes unitless structural drawing conventions
def test_opening_notes_unitless_conventions():
    # Large dimensions >= 50 inferred as mm
    assert extract_opening_dims_from_notes("OPENING 800 x 600") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Void 1000 x 1000") == (1.0, 1.0)
    assert extract_opening_dims_from_notes("penetration 1200 x 900") == (1.2, 0.9)
    assert extract_opening_dims_from_notes("opening 150 x 150") == (0.15, 0.15)

    # Decimal metres < 10.0
    assert extract_opening_dims_from_notes("Opening 0.8 x 0.6") == (0.8, 0.6)
    assert extract_opening_dims_from_notes("Void 1.5 x 2.0") == (2.0, 1.5)
    assert extract_opening_dims_from_notes("Opening 2.5 x 1.0") == (2.5, 1.0)


# 39. REGRESSION TEST: Ambiguous opening notes return None and raise validation warning
def test_opening_notes_ambiguous_returns_none_and_warns():
    # Small integers without units or decimals are ambiguous
    assert extract_opening_dims_from_notes("Opening 1 x 1") is None
    assert extract_opening_dims_from_notes("Opening 2 x 3") is None
    assert extract_opening_dims_from_notes("Void 4 x 2") is None

    # Intermediate numbers 10-50 without units
    assert extract_opening_dims_from_notes("Opening 15 x 20") is None

    # Mixed magnitude without units
    assert extract_opening_dims_from_notes("Opening 800 x 2") is None

    # check_ambiguous_opening_notes detects ambiguous callouts
    assert check_ambiguous_opening_notes("Opening 2 x 3 near grid line B") is not None
    assert check_ambiguous_opening_notes("Opening 800 x 600 mm") is None
    assert check_ambiguous_opening_notes("Beam 400 x 600 near opening") is None

    # check() raises opening_dimensions_ambiguous warning
    slab = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        notes="Opening 2 x 3 near grid line B",
    )
    issues = check([slab], quantify([slab], FRAME), FRAME)
    assert any(i.code == "opening_dimensions_ambiguous" and i.severity == "warning" for i in issues)


# 40. REGRESSION TEST: Unrelated notes and negative contexts rejected
def test_opening_notes_unrelated_and_negated_rejected():
    # Beam dimension near opening must NOT be parsed as opening
    assert extract_opening_dims_from_notes("Beam 400 x 600 near opening") is None
    assert extract_opening_dims_from_notes("Opening on Level 2. Beam 300 x 600") is None
    assert extract_opening_dims_from_notes("Column 400 x 400 near void") is None
    assert extract_opening_dims_from_notes("Slab panel 6.0 x 3.0 m with opening at center") is None
    assert extract_opening_dims_from_notes("Rebar spacing 200 x 200 around opening") is None

    # Negated contexts
    assert extract_opening_dims_from_notes("No opening in this bay") is None
    assert extract_opening_dims_from_notes("Bay A-B: without opening; adjacent bay has opening 800 x 600") is None
    assert extract_opening_dims_from_notes("Opening 800 x 600 deleted in Rev B") is None

    # Zero or negative dimensions
    assert extract_opening_dims_from_notes("Opening 0 x 0") is None
    assert extract_opening_dims_from_notes("Opening -500 x 600 mm") is None


# 41. REGRESSION TEST: Parser cannot overwrite trustworthy explicit fields
def test_opening_parser_preserves_explicit_fields():
    # Explicit dimensions must NOT be overwritten by notes
    slab = obs(
        mark="S1",
        opening_length_m=1.5,
        opening_width_m=1.0,
        notes="Opening 800 x 600 mm",
    )
    assert slab.data.opening_length_m == 1.5
    assert slab.data.opening_width_m == 1.0
    assert slab.data.opening_area_m2 == 1.5
    assert slab.data.opening_perimeter_m == 5.0

    # Explicit opening area must NOT be overwritten by notes
    slab_area = obs(
        mark="S1",
        opening_area_m2=2.5,
        opening_perimeter_m=6.5,
        notes="Opening 800 x 600 mm",
    )
    assert slab_area.data.opening_area_m2 == 2.5
    assert slab_area.data.opening_perimeter_m == 6.5
    assert slab_area.data.opening_length_m is None


# 42. REGRESSION TEST: Truly exposed exterior edge calculation
def test_truly_exposed_exterior_edge():
    # Standalone slab with no beams or walls: full perimeter is exposed edge
    slab = obs(length_m=6.0, width_m=4.0, thickness_m=0.20)
    items = quantify([slab], FRAME)
    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.quantity == 20.0
    assert edge_item.unit == "m"
    assert edge_item.description == "Edge of slab, 200 high"

    # With explicit exposed_edge_length_m
    slab_explicit = obs(length_m=6.0, width_m=4.0, thickness_m=0.20, exposed_edge_length_m=12.0)
    items_exp = quantify([slab_explicit], FRAME)
    edge_item_exp = next(it for it in items_exp if it.id.endswith(":edge"))
    assert edge_item_exp.quantity == 12.0


# 43. REGRESSION TEST: Beam-bounded and wall-bounded edges replace slab edge
def test_beam_and_wall_bounded_edges():
    # All edges bounded by edge beams (nominal 20.0 m): 0 m slab edge
    slab_beam = obs(length_m=6.0, width_m=4.0, edge_beam_perimeter_m=20.0)
    items_beam = quantify([slab_beam], FRAME)
    assert not any(it.id.endswith(":edge") for it in items_beam)

    # All edges bounded by core concrete walls (nominal 20.0 m): 0 m slab edge
    slab_wall = obs(length_m=6.0, width_m=4.0, wall_perimeter_m=20.0)
    items_wall = quantify([slab_wall], FRAME)
    assert not any(it.id.endswith(":edge") for it in items_wall)


# 44. REGRESSION TEST: Mixed boundaries correctly quantified without double subtraction
def test_mixed_boundaries_edge_quantification():
    # 8.0 x 6.0 m slab (perimeter 28.0 m):
    # 8m edge beam, 6m concrete wall, 8m internal shared edge, 6m truly exposed exterior edge
    slab = obs(
        length_m=8.0,
        width_m=6.0,
        thickness_m=0.20,
        edge_beam_perimeter_m=8.0,
        wall_perimeter_m=6.0,
        internal_edge_perimeter_m=8.0,
    )
    items = quantify([slab], FRAME)
    # Remaining perimeter = 28.0 - (8.0 + 6.0 + 8.0) = 6.0 m
    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.quantity == 6.0
    assert edge_item.unit == "m"

    # If exposed_edge_length_m is explicitly specified, it takes precedence without double subtraction
    slab_explicit = obs(
        length_m=8.0,
        width_m=6.0,
        thickness_m=0.20,
        exposed_edge_length_m=6.0,
        edge_beam_perimeter_m=8.0,
        wall_perimeter_m=6.0,
        internal_edge_perimeter_m=8.0,
    )
    items_exp = quantify([slab_explicit], FRAME)
    edge_item_exp = next(it for it in items_exp if it.id.endswith(":edge"))
    assert edge_item_exp.quantity == 6.0


# 45. REGRESSION TEST: Adjacent panels with incomplete boundary classification warn without inventing zero geometry
def test_adjacent_panels_incomplete_boundary_warning():
    # Multi-panel floor: panel has 9m edge beams, but internal edges are omitted (unclassified 9m)
    p1 = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        edge_beam_perimeter_m=9.0,
        internal_edge_perimeter_m=0.0,
        notes="Bay 1",
    )
    p2 = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        edge_beam_perimeter_m=9.0,
        internal_edge_perimeter_m=0.0,
        notes="Bay 2",
    )
    observed = [p1, p2]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    # Edge formwork is measured (not zeroed out)
    edge_items = [it for it in items if it.id.endswith(":edge")]
    assert len(edge_items) == 2
    assert edge_items[0].quantity == 9.0

    # Actionable warning raised to notify QS of incomplete boundary classification
    assert any(i.code == "panel_edge_unverified" and i.severity == "warning" for i in issues)


# 46. REGRESSION TEST: Partial-overlap bounding boxes (IoU < 0.5) detected as duplicates
def test_partial_overlap_bboxes_detected_as_duplicates():
    # Two boxes on same page with IoU ~ 0.43 (shifted bounding boxes around the same bay)
    box_a = Geometry(page_id="p1", bbox=(100.0, 100.0, 300.0, 200.0))  # area 20000
    box_c = Geometry(page_id="p1", bbox=(180.0, 100.0, 380.0, 200.0))  # inter=12000, union=28000 -> IoU=0.428 < 0.5

    obs_a = obs(mark="S1", length_m=6.0, width_m=3.0)
    obs_c = obs(mark="S1", length_m=6.0, width_m=3.0)
    object.__setattr__(obs_a.record, "geometry", box_a)
    object.__setattr__(obs_c.record, "geometry", box_c)

    issues = check([obs_a, obs_c], quantify([obs_a, obs_c], FRAME), FRAME)
    assert any(i.code == "duplicate_mark" and i.severity == "warning" for i in issues)


# 47. REGRESSION TEST: Separate bays sharing a mark with distinguishing notes not flagged
def test_separate_bays_sharing_mark_not_flagged():
    bay1 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Bay A-B")
    bay2 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Bay B-C")

    observed = [bay1, bay2]
    issues = check(observed, quantify(observed, FRAME), FRAME)
    assert not any(i.code == "duplicate_mark" for i in issues)


# 48. REGRESSION TEST: Same-size distinct panels with missing notes produce conservative warning
def test_same_size_panels_missing_notes_conservative_warning():
    # Same mark, same storey, identical dimensions, no geometry, empty notes
    p1 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="")
    p2 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="")

    observed = [p1, p2]
    issues = check(observed, quantify(observed, FRAME), FRAME)
    # Conservative warning alerts QS to check for double counting
    assert any(i.code == "duplicate_mark" and i.severity == "warning" for i in issues)


# 49. REGRESSION TEST: Internal boundary arithmetic in 2x2 grid of four 6m x 3m panels
def test_four_panel_grid_internal_boundary_arithmetic():
    # 4 panels arranged in a 2x2 grid:
    # Overall floor is (6 + 6) x (3 + 3) = 12.0 m x 6.0 m.
    # Overall exterior floor perimeter = 2 * (12.0 + 6.0) = 36.0 m.
    # Individual panel nominal perimeter = 2 * (6.0 + 3.0) = 18.0 m each.
    # Sum of individual panel perimeters = 4 * 18.0 = 72.0 m.
    # Physical shared boundary lines on drawing:
    # - 1 horizontal seam of length 12.0 m
    # - 1 vertical seam of length 6.0 m
    # Total unique physical seam length = 18.0 m.
    # Each panel borders 1 horizontal seam (6.0 m) and 1 vertical seam (3.0 m) = 9.0 m internal boundary.
    # Total internal boundary deductions across 4 panels = 4 * 9.0 = 36.0 m (2x the 18.0 m physical seam length).
    # Combined perimeter (72.0 m) - total internal deductions (36.0 m) = 36.0 m exterior perimeter.
    p1 = obs(mark="S1", length_m=6.0, width_m=3.0, internal_edge_perimeter_m=9.0, notes="Bay A-B / 1-2 (upper-left)")
    p2 = obs(mark="S1", length_m=6.0, width_m=3.0, internal_edge_perimeter_m=9.0, notes="Bay B-C / 1-2 (upper-right)")
    p3 = obs(mark="S1", length_m=6.0, width_m=3.0, internal_edge_perimeter_m=9.0, notes="Bay A-B / 2-3 (lower-left)")
    p4 = obs(mark="S1", length_m=6.0, width_m=3.0, internal_edge_perimeter_m=9.0, notes="Bay B-C / 2-3 (lower-right)")

    panels = [p1, p2, p3, p4]
    items = quantify(panels, FRAME)
    edge_items = [it for it in items if it.id.endswith(":edge")]

    # Combined individual panel perimeters: 4 x 18.0 m = 72.0 m
    nominal_total_perim = sum(2.0 * (p.data.length_m + p.data.width_m) for p in panels)
    assert nominal_total_perim == 72.0

    # Total internal deductions across 4 panels = 36.0 m (2x physical seam of 18.0 m)
    total_internal_ded = sum(p.data.internal_edge_perimeter_m for p in panels)
    assert total_internal_ded == 36.0

    # Derived exterior edge perimeter across 4 panels: exactly 36.0 m (matching 12x6m floor outline)
    derived_exterior_perim = sum(it.quantity for it in edge_items)
    assert derived_exterior_perim == 36.0
    for it in edge_items:
        assert it.quantity == 9.0  # 18.0 m nominal - 9.0 m internal = 9.0 m exterior per panel


# 50. REGRESSION TEST: Boundary deductions cannot overlap or be subtracted twice
def test_boundary_deductions_no_overlap_or_double_subtraction():
    # 6.0 x 3.0 m panel: 18.0 m nominal perimeter.
    # 9.0 m internal edge + 9.0 m edge beam = 18.0 m total deductions.
    # Derived exposed edge = 18.0 - (9.0 + 9.0) = 0.0 m (no edge item).
    panel_full = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        internal_edge_perimeter_m=9.0,
        edge_beam_perimeter_m=9.0,
    )
    items_full = quantify([panel_full], FRAME)
    assert not any(it.id.endswith(":edge") for it in items_full)
    issues_full = check([panel_full], items_full, FRAME)
    assert not any(i.severity == "error" for i in issues_full)

    # If deductions exceed nominal perimeter (e.g. overlapping definitions 9.0 + 9.0 + 1.0 = 19.0 > 18.0):
    # check() flags perimeter_deduction_exceeded as an error
    panel_over = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        internal_edge_perimeter_m=9.0,
        edge_beam_perimeter_m=9.0,
        wall_perimeter_m=1.0,
    )
    issues_over = check([panel_over], quantify([panel_over], FRAME), FRAME)
    assert any(i.code == "perimeter_deduction_exceeded" and i.severity == "error" for i in issues_over)

    # If explicit exposed_edge_length_m is specified, it is used directly and not subtracted twice:
    panel_explicit = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        exposed_edge_length_m=9.0,
        internal_edge_perimeter_m=9.0,
    )
    items_exp = quantify([panel_explicit], FRAME)
    edge_exp = next(it for it in items_exp if it.id.endswith(":edge"))
    assert edge_exp.quantity == 9.0
    assert "Exposed perimeter 9.000 m" in edge_exp.basis

    # If explicit exposed edge + deductions exceed nominal perimeter (9.0 + 9.0 + 1.0 = 19.0 > 18.0):
    # check() flags perimeter_breakdown_exceeded as an error
    panel_breakdown_over = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        exposed_edge_length_m=9.0,
        internal_edge_perimeter_m=9.0,
        edge_beam_perimeter_m=1.0,
    )
    issues_breakdown = check([panel_breakdown_over], quantify([panel_breakdown_over], FRAME), FRAME)
    assert any(i.code == "perimeter_breakdown_exceeded" and i.severity == "error" for i in issues_breakdown)


# 51. REGRESSION TEST: Unverified edge quantities explicitly marked; warnings allow confirm while errors block confirm
def test_unverified_edge_basis_and_confirm_blocking(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # 1. Panel with unclassified boundaries: description and basis clearly preserve unverified status
    p_unverified = obs(
        mark="S1",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        notes="Bay 1",
    )
    items = quantify([p_unverified], FRAME)
    edge_item = next(it for it in items if it.id.endswith(":edge"))
    assert edge_item.description == "Edge of slab, 150 high (unverified boundaries)"
    assert "Unverified edge: nominal perimeter 18.000 m (subject to boundary classification)" in edge_item.basis

    issues = check([p_unverified], items, FRAME)
    assert any(i.code == "panel_edge_unverified" and i.severity == "warning" for i in issues)

    # Verified behavior: panel_edge_unverified is a warning and allows confirmation (200),
    # while the BOQ line clearly preserves "(unverified boundaries)"
    resp_warn = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Ground",
            "geometry": {"page_id": page_id, "bbox": [0, 0, 354, 177]},
            "values": {
                "mark": "S1",
                "length_m": 6.0,
                "width_m": 3.0,
                "thickness_m": 0.15,
                "notes": "Bay 1",
            },
        },
    )
    assert resp_warn.status_code == 200
    confirm_warn = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_warn.status_code == 200
    assert confirm_warn.json()["status"] == "confirmed"

    # BOQ preserves unverified status on the BOQ line description:
    boq_resp = client.get(f"/api/projects/{project_id}/boq")
    assert boq_resp.status_code == 200
    boq_lines = boq_resp.json()
    edge_boq_line = next(line for line in boq_lines if line["item_code"] == "15")
    assert edge_boq_line["description"] == "Edge of slab, 150 high (unverified boundaries)"

    # 2. Conflicting/unsupported edge breakdown (exceeding perimeter) is an ERROR and blocks confirmation with HTTP 409
    resp_over = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Ground",
            "values": {
                "mark": "S_BAD",
                "length_m": 6.0,
                "width_m": 3.0,
                "thickness_m": 0.20,
                "exposed_edge_length_m": 12.0,
                "internal_edge_perimeter_m": 9.0,  # 12.0 + 9.0 = 21.0 > 18.0 nominal perimeter!
            },
        },
    )
    assert resp_over.status_code == 200

    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["detail"] == "Fix errors before confirming"


# 52. REGRESSION TEST: Gross versus net soffit behavior with and without beam deductions
def test_gross_versus_net_soffit_beam_deductions():
    # Four 6.0 x 3.0 m bays without beam deductions:
    # Gross area is 72.0 m2, representing grid bay area (not verified net contact soffit)
    four_bays_gross = obs(mark="S1", length_m=6.0, width_m=3.0, count=4, beam_deduction_m2=0.0)
    items_gross = quantify([four_bays_gross], FRAME)
    soffit_gross = next(it for it in items_gross if it.item_code == "16")
    assert soffit_gross.quantity == 72.0
    # Basis documents count x single gross without pretending beam deductions were verified
    assert soffit_gross.basis == "4 x (18.000 - 0.000)"

    # With provisional beam deductions (e.g. 2.775 m2 beam footprint per bay, totaling 11.10 m2):
    four_bays_net = obs(mark="S1", length_m=6.0, width_m=3.0, count=4, beam_deduction_m2=2.775)
    items_net = quantify([four_bays_net], FRAME)
    soffit_net = next(it for it in items_net if it.item_code == "16")
    assert soffit_net.quantity == 60.9  # 72.0 - 11.1 = 60.9 m2 provisional net contact soffit
    assert soffit_net.basis == "4 x (18.000 - 2.775)"


# 53. REGRESSION TEST: Duplicate detection for adjacent panels vs genuinely duplicated boxes
def test_adjacent_panels_with_slight_box_overlap_not_duplicates():
    # Two adjacent bays side-by-side along grid line X=300
    # Bay 1: X from 100 to 300, Y from 100 to 200 (width 200, height 100, center 200, 150)
    # Bay 2: X from 280 to 480, Y from 100 to 200 (width 200, height 100, center 380, 150)
    # Overlap width = 20 px along shared border (10% overlap, inter_ratio_min = 2000/20000 = 0.10 < 0.25)
    box_bay1 = Geometry(page_id="p1", bbox=(100.0, 100.0, 300.0, 200.0))
    box_bay2 = Geometry(page_id="p1", bbox=(280.0, 100.0, 480.0, 200.0))

    obs_bay1 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Bay 1")
    obs_bay2 = obs(mark="S1", length_m=6.0, width_m=3.0, notes="Bay 2")
    object.__setattr__(obs_bay1.record, "geometry", box_bay1)
    object.__setattr__(obs_bay2.record, "geometry", box_bay2)

    observed = [obs_bay1, obs_bay2]
    issues = check(observed, quantify(observed, FRAME), FRAME)
    # Must NOT be flagged as duplicate_mark!
    assert not any(i.code == "duplicate_mark" for i in issues)


def test_genuinely_duplicated_detection_boxes_flagged():
    # Two detection boxes for the SAME bay, slightly shifted/jittered
    # Box 1: (100, 100, 300, 200) -> center (200, 150), area 20000
    # Box 2: (130, 105, 330, 205) -> center (230, 155), area 20000
    # dx = 30 < 100 (0.5*w), dy = 5 < 50 (0.5*h) -> same bay center
    # Overlap: (130, 105, 300, 200) -> w=170, h=95 -> area 16150
    # IoU = 16150 / (40000 - 16150) = 0.677 >= 0.20
    box1 = Geometry(page_id="p1", bbox=(100.0, 100.0, 300.0, 200.0))
    box2 = Geometry(page_id="p1", bbox=(130.0, 105.0, 330.0, 205.0))

    obs1 = obs(mark="S1", length_m=6.0, width_m=3.0)
    obs2 = obs(mark="S1", length_m=6.0, width_m=3.0)
    object.__setattr__(obs1.record, "geometry", box1)
    object.__setattr__(obs2.record, "geometry", box2)

    observed = [obs1, obs2]
    issues = check(observed, quantify(observed, FRAME), FRAME)
    assert any(i.code == "duplicate_mark" and i.severity == "warning" for i in issues)


# 54. REGRESSION TEST: Priority 1 - Whole-slab 8x6m alongside four 4x3m bays produces actionable warning
def test_overlapping_whole_slab_and_bay_observations_produce_warning():
    # Whole-slab manual observation: 8x6m = 48 m2
    whole = obs(
        storey="Ground",
        mark="S1",
        length_m=8.0,
        width_m=6.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        notes="Grid-bounded slab 8m x 6m from General Notes",
    )
    object.__setattr__(whole.record, "source", "manual")

    # Four 4x3m bay observations: 4 x 12m2 = 48 m2
    b1 = obs(
        storey="Ground",
        mark="Bay A-B/2-3",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        notes="Grid-bounded bay; dimensions from General Notes",
    )
    b2 = obs(
        storey="Ground",
        mark="Bay B-C/2-3",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        opening_length_m=0.8,
        opening_width_m=0.6,
        opening_count=1,
        notes="Upper-right grid-bounded bay; opening 800 x 600 mm",
    )
    b3 = obs(
        storey="Ground",
        mark="Bay A-B/1-2",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        notes="Grid-bounded bay; dimensions from General Notes",
    )
    b4 = obs(
        storey="Ground",
        mark="Bay B-C/1-2",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        notes="Grid-bounded bay; dimensions from General Notes",
    )
    for b in [b1, b2, b3, b4]:
        object.__setattr__(b.record, "source", "agent")

    observed = [whole, b1, b2, b3, b4]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    # Overlapping representation warning must be present
    overlap_issue = next((i for i in issues if i.code == "overlapping_slab_representation"), None)
    assert overlap_issue is not None
    assert overlap_issue.severity == "warning"
    assert set(overlap_issue.observation_ids) == {
        whole.record.id,
        b1.record.id,
        b2.record.id,
        b3.record.id,
        b4.record.id,
    }
    assert "96.0 m²" in overlap_issue.message
    assert "48.0 m²" in overlap_issue.message
    assert "Remove either the whole-slab observation or the individual bay observations" in overlap_issue.message

    # Ensure observations were not silently deleted or modified
    assert len(observed) == 5
    assert whole.data.length_m == 8.0 and whole.data.width_m == 6.0


# 55. REGRESSION TEST: Priority 1 - Legitimate multi-region takeoffs preserved without false warnings
def test_legitimate_multi_region_takeoffs_preserved():
    # Scenario A: Two distinct slabs on the same storey with distinct marks and notes
    s1 = obs(storey="Ground", mark="Slab A", length_m=8.0, width_m=6.0, notes="North building wing")
    s2 = obs(storey="Ground", mark="Slab B", length_m=10.0, width_m=12.0, notes="South building wing")
    issues_a = check([s1, s2], quantify([s1, s2], FRAME), FRAME)
    assert not any(i.code == "overlapping_slab_representation" for i in issues_a)

    # Scenario B: Slabs on different storeys
    s_ground = obs(storey="Level 1", mark="S1", length_m=8.0, width_m=6.0)
    b_roof = [
        obs(storey="Roof", mark=f"Bay {i}", length_m=4.0, width_m=3.0) for i in range(4)
    ]
    issues_b = check([s_ground] + b_roof, quantify([s_ground] + b_roof, FRAME), FRAME)
    assert not any(i.code == "overlapping_slab_representation" for i in issues_b)

    # Scenario C: Eight 4x3m bays in two separate 2x2 grids without a macro whole slab
    bays_8 = [
        obs(storey="Ground", mark=f"Bay {i}", length_m=4.0, width_m=3.0) for i in range(8)
    ]
    issues_c = check(bays_8, quantify(bays_8, FRAME), FRAME)
    assert not any(i.code == "overlapping_slab_representation" for i in issues_c)


# 56. REGRESSION TEST: Priority 3 - Four 4x3m bays with 7m internal boundary per bay
def test_four_4x3_bays_with_7m_internal_boundary_and_opening():
    # Four 4.0 x 3.0 m bays with internal_edge_perimeter_m = 7.0 (4m + 3m shared edges)
    # Bay B-C/2-3 has 800 x 600 opening (0.48 m2, 2.8 m perimeter)
    b1 = obs(
        storey="Ground",
        mark="Bay A-B/2-3",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        internal_edge_perimeter_m=7.0,
    )
    b2 = obs(
        storey="Ground",
        mark="Bay B-C/2-3",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        internal_edge_perimeter_m=7.0,
        opening_length_m=0.8,
        opening_width_m=0.6,
        opening_count=1,
    )
    b3 = obs(
        storey="Ground",
        mark="Bay A-B/1-2",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        internal_edge_perimeter_m=7.0,
    )
    b4 = obs(
        storey="Ground",
        mark="Bay B-C/1-2",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        propping_height_m=3.2,
        internal_edge_perimeter_m=7.0,
    )

    observed = [b1, b2, b3, b4]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    # 1. Soffit contact area: 4 x (4.0 x 3.0) = 48.0 m2
    soffit_items = [it for it in items if it.item_code == "16"]
    total_soffit = sum(it.quantity for it in soffit_items)
    assert total_soffit == pytest.approx(48.0)
    assert soffit_items[0].description == "Slab soffit, up to 300 thick, propping over 3 m to 4.5 m"

    # 2. Total exterior edge formwork: each bay has 14m - 7m = 7m exterior edge
    # Across 4 bays: 4 x 7m = 28m total
    edge_items = [it for it in items if it.id.endswith(":edge")]
    total_edge = sum(it.quantity for it in edge_items)
    assert total_edge == pytest.approx(28.0)
    for edge in edge_items:
        assert edge.unit == "m"
        assert "(unverified boundaries)" not in edge.description
        assert edge.description == "Edge of slab, 150 high"

    # 3. Opening edge formwork: 2 x (0.8 + 0.6) = 2.8 m
    opening_items = [it for it in items if it.id.endswith(":opening_edge")]
    assert len(opening_items) == 1
    assert opening_items[0].quantity == pytest.approx(2.8)
    assert opening_items[0].unit == "m"
    assert opening_items[0].description == "Edge of opening, 150 high"

    # 4. Small void <= 5 m2 is NOT deducted from soffit
    assert any(i.code == "small_void_not_deducted" for i in issues)

    # 5. Zero unverified edge warnings!
    assert not any(i.code == "panel_edge_unverified" for i in issues)

    # 6. Zero overlapping representation warnings
    assert not any(i.code == "overlapping_slab_representation" for i in issues)


# 57. REGRESSION TEST: Exact real-PDF investigation failure case (03 Bedroom GA run)
def test_real_pdf_investigation_unsupported_assumptions_caught():
    # The exact observation submitted by the agent during the 03 Bedroom GA run:
    # 35'-3" x 17'-2" grid spacing, +12'-8" derived from +13'-6" elevation, 31.953m internal edges, 0m exposed edge
    obs_investigated = obs(
        storey="Ground",
        mark="Slab zone B-F / 1-2",
        length_m=10.7442,
        width_m=5.2324,
        thickness_m=0.254,
        propping_height_m=3.8608,
        internal_edge_perimeter_m=31.9532,
        exposed_edge_length_m=0.0,
        notes=(
            "Related first-floor arrangement: slab callout '+13'-6\" EL., 10\" Tk.'; "
            "grid dimensions B-F = 35'-3\" and 1-2 = 17'-2\". "
            "Clear soffit elevation derived directly from stated top elevation less stated thickness: +12'-8\". "
            "Boundaries are shown as beams."
        ),
    )

    items = quantify([obs_investigated], FRAME)
    issues = check([obs_investigated], items, FRAME)
    issue_codes = {i.code for i in issues}

    # Verify BOQ produces soffit item
    soffit_items = [it for it in items if it.item_code == "16"]
    assert len(soffit_items) == 1
    assert soffit_items[0].quantity == pytest.approx(56.218, abs=0.001)

    # All 5 unsupported assumptions confirmed during investigation must be caught:
    # 1. 100% internal boundaries on an isolated panel without adjacent panels
    assert "isolated_panel_all_internal_edges" in issue_codes
    # 2. Explicit zero exposed edge without edge beams or walls enclosing perimeter
    assert "zero_exposed_edge_unsupported" in issue_codes
    # 3. Notes state boundaries are beams, but edge_beam_perimeter_m is 0
    assert "boundary_beam_misclassified" in issue_codes
    # 4. Plan dimensions derived from grid spacing rather than physical slab outline
    assert "grid_boundary_unverified" in issue_codes
    # 5. Propping height derived from datum elevation without established base floor elevation
    assert "propping_elevation_unverified" in issue_codes


# 58. REGRESSION TEST: Unset propping height when supporting floor elevation is unknown
def test_propping_height_unset_when_supporting_floor_unknown():
    # When floor-to-floor supporting base is unknown, propping_height_m is left None
    obs_unset_prop = obs(
        storey="Ground",
        mark="Slab 1",
        length_m=6.0,
        width_m=4.0,
        thickness_m=0.20,
        propping_height_m=None,
    )

    items = quantify([obs_unset_prop], FRAME)
    issues = check([obs_unset_prop], items, FRAME)

    soffit_items = [it for it in items if it.item_code == "16"]
    assert len(soffit_items) == 1
    assert soffit_items[0].description == "Slab soffit, up to 300 thick, propping height unverified"

    # Must raise a clear review issue alerting QS that supporting floor elevation is not established
    assert any(i.code == "propping_height_missing" for i in issues)
    missing_prop_issue = next(i for i in issues if i.code == "propping_height_missing")
    assert missing_prop_issue.severity == "warning"
    assert "supporting floor/base elevation is not established" in missing_prop_issue.message.lower()


# 59. REGRESSION TEST: Grid spacing note flags grid_boundary_unverified
def test_grid_spacing_note_flags_unverified_boundary():
    obs_grid = obs(
        storey="Ground",
        mark="Zone 1",
        length_m=12.0,
        width_m=6.0,
        thickness_m=0.15,
        propping_height_m=3.0,
        notes="Bay size taken from grid dimensions A-C and 1-2",
    )
    issues = check([obs_grid], quantify([obs_grid], FRAME), FRAME)
    assert any(i.code == "grid_boundary_unverified" for i in issues)


# 60. REGRESSION TEST: Explicit zero exposed edge without edge beams or walls flags review issue
def test_explicit_zero_exposed_edge_without_beams_or_walls_flags_review():
    # Isolated panel with exposed_edge_length_m = 0.0 without edge beams or walls
    obs_zero_edge = obs(
        storey="Ground",
        mark="Panel Isolated",
        length_m=5.0,
        width_m=3.0,
        thickness_m=0.20,
        propping_height_m=3.0,
        exposed_edge_length_m=0.0,
    )
    issues = check([obs_zero_edge], quantify([obs_zero_edge], FRAME), FRAME)
    assert any(i.code == "zero_exposed_edge_unsupported" for i in issues)


# 61. REGRESSION TEST: Grid boundary unverified blocks review confirmation but allows draft saving and editing
def test_grid_boundary_unverified_blocks_review_confirmation(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # 1. Draft observation with grid spacing notes can be saved (HTTP 200)
    resp = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Ground",
            "geometry": {"page_id": page_id, "bbox": [0, 0, 635, 309]},
            "values": {
                "mark": "Bay B-F/1-2",
                "length_m": 10.744,
                "width_m": 5.232,
                "thickness_m": 0.254,
                "propping_height_m": 3.5,
                "exposed_edge_length_m": 10.0,
                "notes": "Bay size from grid dimensions B-F and 1-2",
            },
        },
    )
    assert resp.status_code == 200
    obs_id = resp.json()["id"]

    # 2. Check flags grid_boundary_unverified as an ERROR
    elem = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert any(i["code"] == "grid_boundary_unverified" and i["severity"] == "error" for i in elem["issues"])

    # 3. Review confirmation is BLOCKED with HTTP 409
    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["detail"] == "Fix errors before confirming"

    # 4. Draft can be edited to verify physical boundaries and beam deductions
    put_resp = client.put(
        f"/api/projects/{project_id}/elements/{KEY}/observations/{obs_id}",
        json={
            "storey": "Ground",
            "geometry": {"page_id": page_id, "bbox": [0, 0, 635, 309]},
            "values": {
                "mark": "Bay B-F/1-2",
                "length_m": 10.744,
                "width_m": 5.232,
                "thickness_m": 0.254,
                "propping_height_m": 3.5,
                "beam_deduction_m2": 3.5,
                "exposed_edge_length_m": 10.0,
                "notes": "Physical slab outline verified clear of edge beams; downstand beam deductions applied.",
            },
        },
    )
    assert put_resp.status_code == 200

    # 5. Confirmation now SUCCEEDS
    confirm_ok = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_ok.status_code == 200
    assert confirm_ok.json()["status"] == "confirmed"


# 62. REGRESSION TEST: Unsupported 100% internal perimeter across multiple panels blocks confirmation
def test_unsupported_100_percent_internal_edges_on_multiple_panels(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # 4 bay observations without geometry, each claiming 100% of perimeter is internal edges
    bays = [
        ("Bay B-F/1-2", 10.744, 5.232, 31.952),
        ("Bay B-F/2-3", 10.744, 5.207, 31.902),
        ("Bay B-F/4-5", 10.744, 5.232, 31.952),
        ("Bay B-F/5-6", 10.744, 5.207, 31.902),
    ]
    for mark, length_m, width_m, internal_perim in bays:
        resp = client.post(
            f"/api/projects/{project_id}/elements/{KEY}/observations",
            json={
                "storey": "Ground",
                "values": {
                    "mark": mark,
                    "length_m": length_m,
                    "width_m": width_m,
                    "thickness_m": 0.254,
                    "propping_height_m": 3.5,
                    "internal_edge_perimeter_m": internal_perim,
                    "exposed_edge_length_m": 0.0,
                    "notes": "Transfer floor slab bay",
                },
            },
        )
        assert resp.status_code == 200

    # Must flag unsupported_internal_edges with severity error on each bay
    elem = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    err_codes = {i["code"] for i in elem["issues"] if i["severity"] == "error"}
    assert "unsupported_internal_edges" in err_codes

    # Confirmation MUST be blocked
    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["detail"] == "Fix errors before confirming"


# 63. REGRESSION TEST: Genuinely adjacent panels with partial internal seams are not falsely flagged
def test_genuinely_adjacent_panels_in_grid_not_falsely_flagged():
    # 4 bays in a 2x2 grid (6.0 x 3.0 m, perimeter 18m). Each corner bay has 9.0m internal seams (50%)
    p1 = obs(mark="Bay 1", length_m=6.0, width_m=3.0, thickness_m=0.15, internal_edge_perimeter_m=9.0)
    p2 = obs(mark="Bay 2", length_m=6.0, width_m=3.0, thickness_m=0.15, internal_edge_perimeter_m=9.0)
    p3 = obs(mark="Bay 3", length_m=6.0, width_m=3.0, thickness_m=0.15, internal_edge_perimeter_m=9.0)
    p4 = obs(mark="Bay 4", length_m=6.0, width_m=3.0, thickness_m=0.15, internal_edge_perimeter_m=9.0)
    panels = [p1, p2, p3, p4]

    items = quantify(panels, FRAME)
    issues = check(panels, items, FRAME)

    # Must NOT flag unsupported_internal_edges or isolated_panel_all_internal_edges
    assert not any(i.code in ("unsupported_internal_edges", "isolated_panel_all_internal_edges") for i in issues)


# 64. REGRESSION TEST: Beam boundary note inconsistent with structured fields blocks confirmation
def test_beam_boundary_note_inconsistent_with_structured_fields_blocks_confirm(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # Notes state bay bounded by beams, but edge_beam_perimeter_m is 0.0
    resp = client.post(
        f"/api/projects/{project_id}/elements/{KEY}/observations",
        json={
            "storey": "Ground",
            "values": {
                "mark": "Bay B-F/1-2",
                "length_m": 10.744,
                "width_m": 5.232,
                "thickness_m": 0.254,
                "edge_beam_perimeter_m": 0.0,
                "exposed_edge_length_m": 10.0,
                "notes": "Transfer-floor slab bay bounded by beams at grids B/F and 1/2.",
            },
        },
    )
    assert resp.status_code == 200

    elem = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert any(i["code"] == "boundary_beam_misclassified" and i["severity"] == "error" for i in elem["issues"])

    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["detail"] == "Fix errors before confirming"


# 65. REGRESSION TEST: Real-PDF Page 2 Transfer Floor full 5-bay case including central core bay
def test_transfer_floor_page2_real_pdf_mock_case(client, project_with_pages):
    project_id, pages = project_with_pages
    page_id = pages[0]["id"]
    client.put(f"/api/pages/{page_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # Page 2 has 5 bays: 4 outer living bays (10" slab) and 1 central core bay (8'-9" width with 6" and 8" slabs)
    # Verified bay outlines clear of downstand transfer beams:
    # Outer bays: clear 10.744 x 4.6 m, 10" (0.254 m), edge beam perimeter along outer faces
    # Central bay: clear 10.744 x 2.4 m, distinct 6" (0.152 m) and 8" (0.203 m) slabs with stair opening
    transfer_floor_bays = [
        {
            "mark": "Bay B-F/1-2 (Living East)",
            "length_m": 10.744,
            "width_m": 4.600,
            "thickness_m": 0.254,
            "propping_height_m": None,  # unverified propping height
            "edge_beam_perimeter_m": 26.088,  # Grids B, F, 1 (10.744 + 10.744 + 4.600)
            "internal_edge_perimeter_m": 4.600,  # Grid 2 seam with Bay 2-3
            "exposed_edge_length_m": 0.0,
            "notes": "Verified clear bay outline; supporting floor elevation pending architectural review.",
        },
        {
            "mark": "Bay B-F/2-3 (Living Central-East)",
            "length_m": 10.744,
            "width_m": 4.600,
            "thickness_m": 0.254,
            "propping_height_m": None,
            "edge_beam_perimeter_m": 21.488,  # Grids B, F (10.744 + 10.744)
            "internal_edge_perimeter_m": 9.200,  # Grids 2, 3 seams (4.600 + 4.600)
            "exposed_edge_length_m": 0.0,
            "notes": "Verified clear bay outline; shared internal seams with bays 1-2 and 3-4.",
        },
        {
            "mark": "Bay B-F/3-4 (Central Core Stair/Lift Bay)",
            "length_m": 10.744,
            "width_m": 2.400,  # 8'-9" grid clear span
            "thickness_m": 0.152,  # 6" slab zone
            "propping_height_m": None,
            "opening_count": 1,
            "opening_length_m": 2.0,
            "opening_width_m": 1.5,
            "opening_perimeter_m": 7.0,
            "edge_beam_perimeter_m": 21.488,  # Grids B, F (10.744 + 10.744)
            "internal_edge_perimeter_m": 4.800,  # Grids 3, 4 seams (2.400 + 2.400)
            "exposed_edge_length_m": 0.0,
            "notes": "Central bay between grids 3 and 4; 6-inch slab zone with stair opening; propping unverified.",
        },
        {
            "mark": "Bay B-F/4-5 (Living Central-West)",
            "length_m": 10.744,
            "width_m": 4.600,
            "thickness_m": 0.254,
            "propping_height_m": None,
            "edge_beam_perimeter_m": 21.488,  # Grids B, F (10.744 + 10.744)
            "internal_edge_perimeter_m": 9.200,  # Grids 4, 5 seams (4.600 + 4.600)
            "exposed_edge_length_m": 0.0,
            "notes": "Verified clear bay outline; shared internal seams with bays 3-4 and 5-6.",
        },
        {
            "mark": "Bay B-F/5-6 (Living West)",
            "length_m": 10.744,
            "width_m": 4.600,
            "thickness_m": 0.254,
            "propping_height_m": None,
            "edge_beam_perimeter_m": 26.088,  # Grids B, F, 6 (10.744 + 10.744 + 4.600)
            "internal_edge_perimeter_m": 4.600,  # Grid 5 seam with Bay 4-5
            "exposed_edge_length_m": 0.0,
            "notes": "Verified clear bay outline; supporting floor elevation pending architectural review.",
        },
    ]

    for b in transfer_floor_bays:
        resp = client.post(
            f"/api/projects/{project_id}/elements/{KEY}/observations",
            json={"storey": "Ground", "values": b},
        )
        assert resp.status_code == 200

    elem = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    # Mock constants without page evidence must not be confirmed or included in the BOQ.
    blocking_errors = [i for i in elem["issues"] if i["severity"] == "error"]
    assert len(blocking_errors) == 5
    assert {issue["code"] for issue in blocking_errors} == {"provenance_unverified"}

    # Warnings for propping height missing alert the QS to verify supporting base floor
    prop_warnings = [i for i in elem["issues"] if i["code"] == "propping_height_missing"]
    assert len(prop_warnings) == 5

    # Provenance errors block confirmation despite otherwise non-blocking warnings.
    confirm_resp = client.post(f"/api/projects/{project_id}/elements/{KEY}/confirm")
    assert confirm_resp.status_code == 409

    # BOQ excludes unproven observations.
    boq = client.get(f"/api/projects/{project_id}/boq").json()
    assert boq == []


# 66. REGRESSION TEST: Reproduce exact 4-to-11 duplicate issue and verify clean replacement
def test_reproduce_exact_4_to_11_duplicate_issue_and_prevent_accumulation(client, project_with_pages, conn):
    project_id, pages = project_with_pages
    page0_id = pages[0]["id"]
    page1_id = pages[1]["id"]  # Page index 1 = Transfer Floor
    client.put(f"/api/pages/{page0_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/pages/{page1_id}/scale", json={"method": "ratio", "denominator": 100})
    client.put(f"/api/projects/{project_id}/storeys", json=[{"name": "Ground", "level_m": 0.0}])
    client.post(f"/api/projects/{project_id}/frame/freeze")

    # Step 1: Simulate the first agent run on Page 1 before source_page_id tracking
    # (legacy records: source_page_id = NULL)
    run1_bays = [
        ("Bay B-F/1-2", 10.744, 5.232, 0.254, 31.952, "Transfer-floor slab bay bounded by beams at grids B/F and 1/2."),
        ("Bay B-F/2-3", 10.744, 5.207, 0.254, 31.902, "Transfer-floor slab bay bounded by beams at grids B/F and 2/3."),
        ("Bay B-F/4-5", 10.744, 5.232, 0.254, 31.952, "Transfer-floor slab bay bounded by beams at grids B/F and 4/5."),
        ("Bay B-F/5-6", 10.744, 5.207, 0.254, 31.902, "Transfer-floor slab bay bounded by beams at grids B/F and 5/6."),
    ]
    for idx, (mark, l_val, w_val, th_val, perim, notes) in enumerate(run1_bays):
        conn.execute(
            "INSERT INTO observations "
            "(id, project_id, element, frame_version, storey, source, geometry_json, "
            "values_json, created_at, source_page_id) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, '2026-10-29T04:30:30Z', NULL)",
            (
                f"run1_obs_{idx}",
                project_id,
                KEY,
                1,
                "Ground",
                "agent",
                json.dumps(
                    {
                        "mark": mark,
                        "length_m": l_val,
                        "width_m": w_val,
                        "thickness_m": th_val,
                        "internal_edge_perimeter_m": perim,
                        "exposed_edge_length_m": 0.0,
                        "notes": notes,
                    }
                ),
            ),
        )
    conn.commit()

    # Verify 4 initial observations exist (56.218 + 55.945 + 56.218 + 55.945 = 224.327 m2)
    elem_before = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert len(elem_before["observations"]) == 4

    # Step 2: Trigger database migration on startup (init_db)
    from app.db import init_db

    init_db(conn)

    # Step 3: Run the second agent run on Page 1 (Transfer Floor) with 7 new observations and changed marks
    scope = {"page_id": page1_id, "bbox": [0.0, 0.0, 3509.0, 2482.0]}
    run2_observations = [
        {
            "values": {
                "mark": "Central slab zone B-F / 1-2",
                "length_m": 10.744,
                "width_m": 5.232,
                "thickness_m": 0.2032,
            }
        },
        {"values": {"mark": "Central slab zone B-F / 2-3", "length_m": 10.744, "width_m": 5.207, "thickness_m": 0.254}},
        {"values": {"mark": "West slab zone A-B / 2-3", "length_m": 6.706, "width_m": 5.207, "thickness_m": 0.254}},
        {"values": {"mark": "East slab zone F-G / 2-3", "length_m": 6.706, "width_m": 5.207, "thickness_m": 0.254}},
        {"values": {"mark": "West slab zone A-B / 4-5", "length_m": 6.706, "width_m": 5.232, "thickness_m": 0.254}},
        {"values": {"mark": "Central slab zone B-F / 4-5", "length_m": 10.744, "width_m": 5.232, "thickness_m": 0.254}},
        {"values": {"mark": "East slab zone F-G / 4-5", "length_m": 6.706, "width_m": 5.232, "thickness_m": 0.254}},
    ]
    resp = client.post(
        f"/internal/projects/{project_id}/elements/{KEY}/observations",
        headers={"Authorization": "Bearer test-token"},
        json={
            "frame_version": 1,
            "observations": run2_observations,
            "replace_scope": scope,
        },
    )
    assert resp.status_code == 200
    assert len(resp.json()["ids"]) == 7

    # Step 4: Legacy records without page evidence are preserved, not guessed/deleted.
    elem_after = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert len(elem_after["observations"]) == 11
    marks_after = {o["values"]["mark"] for o in elem_after["observations"]}
    assert "Bay B-F/1-2" in marks_after
    assert "Bay B-F/2-3" in marks_after
    assert "Central slab zone B-F / 1-2" in marks_after
    assert "Central slab zone B-F / 2-3" in marks_after
    assert any(issue["code"] == "provenance_unverified" for issue in elem_after["issues"])

    # Quantities remain visible for correction, but Review blocks them pending source evidence.
    soffit_total = sum(item["quantity"] for item in elem_after["items"] if item["item_code"] == "16")
    assert soffit_total == pytest.approx(532.713, abs=0.5)

    # Step 5: A third agent run replaces its 7 scoped observations, preserving 4 unresolved legacy records.
    run3_observations = [
        {"values": {"mark": "Bay 1-2 Final", "length_m": 10.744, "width_m": 4.6, "thickness_m": 0.254}},
        {"values": {"mark": "Bay 2-3 Final", "length_m": 10.744, "width_m": 4.6, "thickness_m": 0.254}},
        {"values": {"mark": "Bay 3-4 Final", "length_m": 10.744, "width_m": 2.4, "thickness_m": 0.152}},
        {"values": {"mark": "Bay 4-5 Final", "length_m": 10.744, "width_m": 4.6, "thickness_m": 0.254}},
        {"values": {"mark": "Bay 5-6 Final", "length_m": 10.744, "width_m": 4.6, "thickness_m": 0.254}},
    ]
    resp3 = client.post(
        f"/internal/projects/{project_id}/elements/{KEY}/observations",
        headers={"Authorization": "Bearer test-token"},
        json={
            "frame_version": 1,
            "observations": run3_observations,
            "replace_scope": scope,
        },
    )
    assert resp3.status_code == 200
    assert len(resp3.json()["ids"]) == 5

    elem_final = client.get(f"/api/projects/{project_id}/elements/{KEY}").json()
    assert len(elem_final["observations"]) == 9
    marks_final = {o["values"]["mark"] for o in elem_final["observations"]}
    assert {
        "Bay 1-2 Final",
        "Bay 2-3 Final",
        "Bay 3-4 Final",
        "Bay 4-5 Final",
        "Bay 5-6 Final",
    }.issubset(marks_final)


# 73. REGRESSION TEST: Exact live marks 'Bay B-F/1-2' and 'Bay B-F/5-6' are not duplicate bays
def test_exact_live_marks_bay_bf_1_2_and_5_6_not_duplicate():
    """Bay B-F/1-2 and Bay B-F/5-6 span different Y grids (1-2 vs 5-6).

    Must NOT be classified as the same physical bay or raise overlapping_bay_reference.
    """
    obs1 = obs(
        storey="Ground",
        mark="Bay B-F/1-2",
        length_m=9.9314,
        width_m=4.445,
        thickness_m=0.254,
        propping_height_m=None,
        notes=(
            "Central rectangular 10 in slab zone, +13 ft 6 in EL. "
            "Dimensions calculated to faces of the explicitly labelled perimeter beams: "
            "B-F grid 35 ft 3 in less two 32 in beams; 1-2 grid 17 ft 2 in less "
            "B-30 in x 32 in and B-32 in x 32 in beams."
        ),
    )
    obs4 = obs(
        storey="Ground",
        mark="Bay B-F/5-6",
        length_m=9.9314,
        width_m=4.4196,
        thickness_m=0.254,
        propping_height_m=None,
        notes=(
            "Central rectangular 10 in slab zone, +13 ft 6 in EL. "
            "Dimensions calculated to faces of the explicitly labelled perimeter beams: "
            "B-F grid 35 ft 3 in less two 32 in beams; 5-6 grid 17 ft 1 in less "
            "B-32 in x 32 in and B-30 in x 32 in beams."
        ),
    )

    observed = [obs1, obs4]
    items = quantify(observed, FRAME)
    issues = check(observed, items, FRAME)

    # Must NOT report overlapping_bay_reference
    overlap_issues = [i for i in issues if i.code == "overlapping_bay_reference"]
    assert len(overlap_issues) == 0

    # Both bays quantified into BOQ
    soffit_items = [it for it in items if it.item_code == "16"]
    assert len(soffit_items) == 2
    assert soffit_items[0].quantity == pytest.approx(44.145, abs=0.01)
    assert soffit_items[1].quantity == pytest.approx(43.893, abs=0.01)


# 74. REGRESSION TEST: Adjacent bays sharing grid lines are not duplicate bays
def test_adjacent_bays_sharing_grid_lines_not_duplicates():
    """Adjacent bays sharing a grid line (Grid 2 or Grid B) are distinct panels and do not double count."""
    # Bay B-F/1-2 and Bay B-F/2-3 share Grid line 2
    o_1_2 = obs(
        storey="Ground",
        mark="Bay B-F/1-2",
        length_m=9.9314,
        width_m=4.445,
        thickness_m=0.254,
        notes="Grid B-F / 1-2",
    )
    o_2_3 = obs(
        storey="Ground",
        mark="Bay B-F/2-3",
        length_m=9.9314,
        width_m=4.3942,
        thickness_m=0.254,
        notes="Grid B-F / 2-3",
    )

    issues1 = check([o_1_2, o_2_3], quantify([o_1_2, o_2_3], FRAME), FRAME)
    assert not any(i.code == "overlapping_bay_reference" for i in issues1)

    # Bay A-B/1-2 and Bay B-C/1-2 share Grid line B
    o_ab = obs(
        storey="Ground",
        mark="Bay A-B/1-2",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        notes="Grids A-B / 1-2",
    )
    o_bc = obs(
        storey="Ground",
        mark="Bay B-C/1-2",
        length_m=6.0,
        width_m=3.0,
        thickness_m=0.15,
        notes="Grids B-C / 1-2",
    )

    issues2 = check([o_ab, o_bc], quantify([o_ab, o_bc], FRAME), FRAME)
    assert not any(i.code == "overlapping_bay_reference" for i in issues2)


# 75. REGRESSION TEST: Genuine duplicate bays and contained bay spans are caught
def test_genuine_duplicate_and_contained_bays_detected():
    """Genuine duplicates sharing 2D grid spans or contained within larger bay envelopes emit warnings."""
    # 1. Identical 2D grid span under different mark names
    o1 = obs(
        storey="Ground",
        mark="Bay B-F/1-2",
        length_m=10.7,
        width_m=5.2,
        thickness_m=0.254,
        notes="Grid B-F / 1-2",
    )
    o2 = obs(
        storey="Ground",
        mark="Central slab zone B-F / 1-2",
        length_m=10.7,
        width_m=5.2,
        thickness_m=0.254,
        notes="Grid B-F / 1-2",
    )
    issues1 = check([o1, o2], quantify([o1, o2], FRAME), FRAME)
    assert any(i.code == "overlapping_bay_reference" for i in issues1)

    # 2. Contained 2D grid span (B-F / 1-2 inside multi-bay envelope B-F / 1-6)
    o_multi = obs(
        storey="Ground",
        mark="Zone B-F / 1-6",
        length_m=10.7,
        width_m=30.0,
        thickness_m=0.254,
        notes="Grids B-F / 1-6",
    )
    issues2 = check([o1, o_multi], quantify([o1, o_multi], FRAME), FRAME)
    assert any(i.code == "overlapping_bay_reference" for i in issues2)

    # 3. Numbered bays: Bay 1 vs Bay 1 (duplicate) vs Bay 2 (distinct)
    ob1 = obs(storey="Ground", mark="Bay 1", length_m=4.0, width_m=3.0, thickness_m=0.15)
    ob1_dup = obs(
        storey="Ground",
        mark="Bay 1 (re-observed)",
        length_m=4.0,
        width_m=3.0,
        thickness_m=0.15,
        notes="Bay 1",
    )
    ob2 = obs(storey="Ground", mark="Bay 2", length_m=4.0, width_m=3.0, thickness_m=0.15)

    issues_dup = check([ob1, ob1_dup], quantify([ob1, ob1_dup], FRAME), FRAME)
    assert any(i.code == "overlapping_bay_reference" for i in issues_dup)

    issues_distinct = check([ob1, ob2], quantify([ob1, ob2], FRAME), FRAME)
    assert not any(i.code == "overlapping_bay_reference" for i in issues_distinct)


# 76. REGRESSION TEST: Perimeter classification for internal bays, external bays, edge beams, and unknown boundaries
def test_perimeter_classification_comprehensive():
    """Validates internal bays, external bays, edge beams, walls, and unverified boundary reporting."""
    # A) External bay (Grid 1 exterior) with 100% internal edges -> unsupported_internal_edges error
    ext_obs = obs(
        storey="Ground",
        mark="Bay B-F/1-2",
        length_m=9.9314,
        width_m=4.445,
        thickness_m=0.254,
        internal_edge_perimeter_m=28.7528,  # 100% nominal perimeter
        exposed_edge_length_m=0.0,
        notes="Grid B-F / 1-2",
    )
    issues_ext = check([ext_obs], quantify([ext_obs], FRAME), FRAME)
    err_codes = {i.code for i in issues_ext if i.severity == "error"}
    assert "isolated_panel_all_internal_edges" in err_codes or "unsupported_internal_edges" in err_codes

    # B) External bay with verified edge beam on Grid 1 (9.931m) and internal edges on 3 sides (18.822m)
    # 9.931 + 18.822 = 28.753m (100% perimeter accounted for) -> exposed_edge_length_m: 0.0 is valid!
    ext_verified = obs(
        storey="Ground",
        mark="Bay B-F/1-2 Verified",
        length_m=9.9314,
        width_m=4.445,
        thickness_m=0.254,
        edge_beam_perimeter_m=9.9314,
        internal_edge_perimeter_m=18.8214,
        exposed_edge_length_m=0.0,
        notes="Grid B-F / 1-2 with edge beam on Grid 1",
    )
    issues_ext_v = check([ext_verified], quantify([ext_verified], FRAME), FRAME)
    assert not any(i.code == "unsupported_internal_edges" for i in issues_ext_v)
    assert not any(i.code == "zero_exposed_edge_unsupported" for i in issues_ext_v)

    # C) Unknown boundaries (exposed_edge_length_m is None):
    # Unclassified remainder is derived as unverified edge formwork with (unverified boundaries)
    obs_unknown = obs(
        storey="Ground",
        mark="Bay B-F/1-2 Unknown Edges",
        length_m=9.9314,
        width_m=4.445,
        thickness_m=0.254,
        exposed_edge_length_m=None,
        notes="Boundaries unverified from structural plan",
    )
    items_unknown = quantify([obs_unknown], FRAME)
    issues_unknown = check([obs_unknown], items_unknown, FRAME)

    edge_items = [it for it in items_unknown if it.id.endswith(":edge")]
    assert len(edge_items) == 1
    assert "(unverified boundaries)" in edge_items[0].description
    assert edge_items[0].quantity == pytest.approx(28.753, abs=0.01)
    assert any(i.code == "panel_edge_unverified" for i in issues_unknown)
    # Crucial: panel_edge_unverified is a warning, NOT a blocking error!
    assert not any(i.severity == "error" for i in issues_unknown)

    # D) Internal bay verified to be enclosed on all 4 sides in a 3x3 multi-bay grid
    # Grid: X: A-B, B-C, C-D; Y: 1-2, 2-3, 3-4. Bay B-C / 2-3 is an interior bay.
    all_grid_obs = [
        obs(storey="Ground", mark=f"Bay {x}/{y}", length_m=4.0, width_m=3.0, thickness_m=0.15,
            notes=f"Grids {x} / {y}",
            internal_edge_perimeter_m=14.0 if (x == "B-C" and y == "2-3") else 7.0)
        for x in ["A-B", "B-C", "C-D"]
        for y in ["1-2", "2-3", "3-4"]
    ]
    int_bay = next(o for o in all_grid_obs if "B-C/2-3" in o.data.mark)
    issues_grid = check(all_grid_obs, quantify(all_grid_obs, FRAME), FRAME)
    int_bay_issues = [i for i in issues_grid if int_bay.record.id in i.observation_ids]
    # Interior bay enclosed on all sides must NOT raise unsupported_internal_edges
    assert not any(i.code == "unsupported_internal_edges" for i in int_bay_issues)
