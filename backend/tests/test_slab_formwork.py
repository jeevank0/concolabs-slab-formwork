import itertools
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
