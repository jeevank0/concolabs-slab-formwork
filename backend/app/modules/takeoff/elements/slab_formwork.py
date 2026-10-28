"""Element: Slab formwork according to NRM 2 and Formwork Measurement Brief.

Measurement rules followed:
- Soffits (NRM 2 Item 16 / 18): Measured in square metres (m2) of contact area.
  Categorised by slab thickness:
    - up to 300 mm
    - 300 mm to 450 mm
    - over 450 mm
  Categorised by propping height:
    - propping up to 3 m
    - propping over 3 m to 4.5 m
    - thereafter in 1.5 m stages
  Deductions from soffit:
    - Beam footprints under the slab (beams carry their own sides and soffits under items 19/20).
    - Column footprints passing through or under the slab.
    - Concrete wall footprints under the slab.
    - Voids / openings: No deduction for voids of 5 m2 or less (NRM 2 item 13 note 6).
      Voids individually exceeding 5 m2 are deducted from the soffit.
    - Dropped / thickened zones: Deducted from the base slab soffit to prevent double counting
      when quantified as a separate drop-soffit item.
- Edges of horizontal work (NRM 2 Item 15):
  - Formed vertical outer edges not bounded by edge beams or concrete walls:
    - Up to 500 mm high: measured in linear metres (m), stating height in mm.
    - Over 500 mm high: measured in square metres (m2) (length x height).
  - Where an edge beam is cast with the slab, the slab edge is replaced by the beam outer face
    measured in beam formwork (no separate slab edge formwork).
  - Concrete-to-concrete interfaces (e.g. monolithic core walls) require no formwork.
- Edges of openings (NRM 2 Item 15):
  - Perimeter of all openings (even small openings <= 5 m2) measured as edge formwork:
    - Up to 500 mm high: measured in linear metres (m), stating height in mm.
    - Over 500 mm high: measured in square metres (m2).
- Steps and drops (NRM 2 Items 29/30 & 16):
  - Vertical formed faces at steps:
    - Item 29: Steps in plain top surfaces (<= 500 mm in m, stating height; over 500 mm in m2).
    - Item 30: Steps in plain soffits (<= 500 mm in m, stating height; over 500 mm in m2).
  - Dropped / thickened zones: extra soffit area with thickness and propping height banding.
- Sloping slabs and top surfaces (NRM 2 Items 18 & 28):
  - Soffit of sloping work: item 18. True surface area calculated from plan dimensions via 1/cos(slope).
    If an explicit gross_area_m2 is provided, it is taken as actual surface area (not double-corrected).
  - Top surfaces: flat slabs are open faces (no formwork). Slopes > 15 degrees: Item 28 top formwork in m2.
    Calculated on top surface contact area (deducting penetrating columns and large voids > 5 m2;
    sub-slab downstand beams, sub-slab walls, and drops are not deducted).
"""

import math
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

from ...pre.frame import Frame
from .. import registry
from ..contracts import BoqItem, ElementSpec, Geometry, Issue, Observed

KEY = "slab_formwork"
SECTION = "In-situ concrete formwork"


def thickness_band(thickness_m: float) -> str:
    """NRM 2 Item 16 thickness categories."""
    thickness_mm = int(round(thickness_m * 1000))
    if thickness_m <= 0.300:
        return "up to 300 thick"
    elif thickness_m <= 0.450:
        return "300 to 450 thick"
    else:
        return f"over 450 thick ({thickness_mm} mm)"


def propping_band(propping_m: float) -> str:
    """NRM 2 Item 16 propping height stages: up to 3m; over 3m to 4.5m; thereafter in 1.5m stages."""
    if propping_m <= 3.0:
        return "propping up to 3 m"
    elif propping_m <= 4.5:
        return "propping over 3 m to 4.5 m"
    else:
        lower = 4.5
        while propping_m > lower + 1.5:
            lower += 1.5
        upper = lower + 1.5
        return f"propping over {lower:g} m to {upper:g} m"


class SlabFormwork(BaseModel):
    """Observation facts for one slab or bay on one storey."""

    mark: str = Field(min_length=1, description="Slab or bay mark, for example S1, Bay 1, or First Floor Slab")
    length_m: float = Field(gt=0, description="Longer plan dimension in metres")
    width_m: float = Field(gt=0, description="Shorter plan dimension in metres")
    thickness_m: float = Field(gt=0, description="Slab thickness in metres (e.g. 0.20 for 200 mm)")
    gross_area_m2: float | None = Field(
        default=None,
        gt=0,
        description="Actual gross slab surface area in m2; overrides plan dimensions (e.g. for irregular shapes)",
    )
    propping_height_m: float = Field(
        default=3.0, gt=0, description="Clear propping height from supporting floor to slab soffit in metres"
    )
    slope_degrees: float = Field(default=0.0, ge=0, lt=90, description="Slab slope in degrees (0 for horizontal)")

    # Intersections & deductions from soffit
    beam_deduction_m2: float = Field(
        default=0.0, ge=0, description="Total footprint of interior and downstand beams under the slab in m2"
    )
    column_deduction_m2: float = Field(
        default=0.0, ge=0, description="Total footprint of columns passing through or under the slab in m2"
    )
    wall_deduction_m2: float = Field(
        default=0.0, ge=0, description="Total footprint of supporting concrete walls under the slab in m2"
    )

    # Voids / Openings
    opening_count: int = Field(default=0, ge=0, description="Number of openings or voids in the slab")
    opening_area_m2: float = Field(default=0.0, ge=0, description="Total area of all openings in m2")
    voids_over_5m2_area_m2: float = Field(
        default=0.0, ge=0, description="Total area of voids individually exceeding 5 m2 to deduct from soffit (m2)"
    )
    voids_under_5m2_area_m2: float = Field(
        default=0.0,
        ge=0,
        description="Total area of small voids <= 5 m2 (tracked for QS review; not deducted from soffit)",
    )
    opening_perimeter_m: float = Field(
        default=0.0, ge=0, description="Total perimeter of all openings requiring vertical edge formwork (m)"
    )
    opening_edge_height_m: float | None = Field(
        default=None, gt=0, description="Formed vertical height of opening edges in metres (defaults to thickness_m)"
    )

    # Outer slab perimeter & interfaces
    edge_beam_perimeter_m: float = Field(
        default=0.0, ge=0, description="Boundary perimeter with edge beams (slab edge replaced by beam outer face)"
    )
    wall_perimeter_m: float = Field(
        default=0.0, ge=0, description="Boundary perimeter with concrete walls/columns (concrete-to-concrete)"
    )
    exposed_edge_length_m: float | None = Field(
        default=None,
        ge=0,
        description="Exposed outer slab edge length in m (if omitted, calculated from perimeter less beams and walls)",
    )
    edge_height_m: float | None = Field(
        default=None, gt=0, description="Formed vertical height of outer slab edges in metres (defaults to thickness_m)"
    )

    # Profile changes: Steps and drops
    step_length_m: float = Field(
        default=0.0, ge=0, description="Total length of vertical steps or drops in soffit or top (m)"
    )
    step_height_m: float = Field(
        default=0.0, ge=0, description="Vertical height of step in metres (e.g. 0.15 for 150 mm)"
    )
    step_location: Literal["soffit", "top"] = Field(
        default="soffit",
        description="Location of step: 'soffit' (NRM 2 Item 30) or 'top' (NRM 2 Item 29)",
    )
    drop_area_m2: float = Field(default=0.0, ge=0, description="Extra soffit area of dropped / thickened zones (m2)")
    drop_thickness_m: float = Field(default=0.0, ge=0, description="Thickness of dropped / thickened zone in metres")
    deduct_drop_from_base_soffit: bool = Field(
        default=True,
        description="Whether drop_area_m2 is deducted from base slab soffit to prevent double counting (default True)",
    )

    count: int = Field(default=1, ge=1, description="Number of identical bays or slabs")
    finish: Literal["plain", "special"] = Field(
        default="plain", description="Concrete finish class: plain (standard) or special"
    )
    notes: str | None = Field(default=None, description="Measurement notes, drawing references, or QS assumptions")


def measure(geometry: Geometry, frame: Frame) -> dict[str, float]:
    """Measure plan length and width from a drawn box on the drawing."""
    x0, y0, x1, y1 = geometry.bbox
    dx_m = frame.to_metres(geometry.page_id, abs(x1 - x0))
    dy_m = frame.to_metres(geometry.page_id, abs(y1 - y0))
    sides = sorted((dx_m, dy_m))
    return {"length_m": sides[1], "width_m": sides[0]}


def quantify(observed: list[Observed], frame: Frame) -> list[BoqItem]:
    """Quantify slab formwork according to NRM 2 rules without double counting."""
    items: list[BoqItem] = []

    for obs in observed:
        slab: SlabFormwork = obs.data
        obs_id = obs.record.id
        storey = obs.record.storey

        # 1. Gross surface area (handling sloping slabs)
        # If gross_area_m2 is explicitly provided, it represents actual surface area (no cosine conversion).
        # Otherwise, length_m x width_m is the plan area, converted to true surface area if sloping.
        if slab.gross_area_m2 is not None:
            single_gross = slab.gross_area_m2
            plan_area = slab.length_m * slab.width_m
            slope_basis_str = ""
        else:
            plan_area = slab.length_m * slab.width_m
            if slab.slope_degrees > 0:
                cos_slope = math.cos(math.radians(slab.slope_degrees))
                single_gross = plan_area / cos_slope
                slope_basis_str = (
                    f"Plan {slab.length_m:.3f} x {slab.width_m:.3f} ({plan_area:.3f}) "
                    f"/ cos({slab.slope_degrees:.1f}°) = {single_gross:.3f}"
                )
            else:
                single_gross = plan_area
                slope_basis_str = f"{slab.length_m:.3f} x {slab.width_m:.3f}"

        total_gross = single_gross * slab.count

        # 2. Voids / Openings deduction from soffit (NRM 2 item 13 note 6)
        # Only openings individually exceeding 5 m2 are deducted from soffit.
        large_void_ded = 0.0
        if slab.voids_over_5m2_area_m2 > 0:
            large_void_ded = slab.voids_over_5m2_area_m2
        elif slab.opening_count == 1:
            if slab.opening_area_m2 > 5.0:
                large_void_ded = slab.opening_area_m2
            else:
                large_void_ded = 0.0
        elif slab.opening_count > 1:
            # Multiple openings: if combined area <= 5 m2, none can exceed 5 m2.
            # If combined area > 5 m2 but voids_over_5m2_area_m2 is 0, the data cannot establish
            # which openings qualify. We do NOT guess an unreliable deduction; check() produces a warning.
            large_void_ded = 0.0

        total_large_void_ded = large_void_ded * slab.count
        total_beam_ded = slab.beam_deduction_m2 * slab.count
        total_column_ded = slab.column_deduction_m2 * slab.count
        total_wall_ded = slab.wall_deduction_m2 * slab.count

        # 3. Drops / Thickened zones deduction from base soffit to prevent double counting
        drop_soffit_ded = (slab.drop_area_m2 if slab.deduct_drop_from_base_soffit else 0.0) * slab.count

        total_deductions = total_beam_ded + total_column_ded + total_wall_ded + total_large_void_ded + drop_soffit_ded

        # If deductions equal or exceed gross area, the observation is invalid.
        # check() will report excessive_deductions with severity='error'.
        # Do not emit any partial or zero-area BOQ items for this observation.
        if total_deductions >= total_gross:
            continue

        net_soffit_area = total_gross - total_deductions

        # 4. Slab soffit BOQ item (Item 16 or 18)
        if net_soffit_area > 0:
            is_sloping = slab.slope_degrees > 0
            item_code = "18" if is_sloping else "16"
            prefix = "Sloping slab soffit" if is_sloping else "Slab soffit"
            t_band = thickness_band(slab.thickness_m)
            p_band = propping_band(slab.propping_height_m)
            finish_str = ", special finish" if slab.finish == "special" else ""
            desc = f"{prefix}, {t_band}, {p_band}{finish_str}"

            if slab.count == 1:
                if total_deductions > 0:
                    ded_parts = []
                    if total_beam_ded > 0:
                        ded_parts.append(f"beams {slab.beam_deduction_m2:.3f}")
                    if total_column_ded > 0:
                        ded_parts.append(f"columns {slab.column_deduction_m2:.3f}")
                    if total_wall_ded > 0:
                        ded_parts.append(f"walls {slab.wall_deduction_m2:.3f}")
                    if total_large_void_ded > 0:
                        ded_parts.append(f"voids >5m2 {large_void_ded:.3f}")
                    if drop_soffit_ded > 0:
                        ded_parts.append(f"drop {slab.drop_area_m2:.3f}")
                    ded_str = " - " + " - ".join(ded_parts)
                    base_str = slope_basis_str or f"{single_gross:.3f}"
                    basis = f"{base_str}{ded_str} = {net_soffit_area:.3f} m2"
                else:
                    basis = slope_basis_str or f"{single_gross:.3f} m2"
            else:
                basis = f"{slab.count} x ({single_gross:.3f} - {total_deductions / slab.count:.3f})"

            items.append(
                BoqItem(
                    id=f"{KEY}:{obs_id}:soffit",
                    element=KEY,
                    section=SECTION,
                    item_code=item_code,
                    description=desc,
                    quantity=round(net_soffit_area, 3),
                    unit="m2",
                    storey=storey,
                    observation_ids=[obs_id],
                    basis=basis,
                )
            )

        # 5. Sloping top surfaces over 15 degrees (NRM 2 Item 28)
        if slab.slope_degrees > 15.0:
            # Top surface contact area is calculated separately from soffit area.
            # Downstand beams under the slab, sub-slab walls, and drop soffits do NOT interrupt
            # the top surface and must NOT be deducted. Only qualifying large voids (> 5 m2)
            # and columns passing through the slab are deducted.
            top_deductions = total_large_void_ded + total_column_ded
            net_top_area = total_gross - top_deductions
            if net_top_area > 0:
                if slab.count == 1:
                    if top_deductions > 0:
                        ded_parts = []
                        if total_large_void_ded > 0:
                            ded_parts.append(f"voids >5m2 {large_void_ded:.3f}")
                        if total_column_ded > 0:
                            ded_parts.append(f"columns {slab.column_deduction_m2:.3f}")
                        ded_str = " - " + " - ".join(ded_parts)
                        base_str = slope_basis_str or f"{single_gross:.3f}"
                        basis = f"Slope {slab.slope_degrees:.1f}° > 15°: {base_str}{ded_str} = {net_top_area:.3f} m2"
                    else:
                        base_str = slope_basis_str or f"{single_gross:.3f} m2"
                        basis = f"Slope {slab.slope_degrees:.1f}° > 15°: {base_str}"
                else:
                    basis = (
                        f"{slab.count} x ({single_gross:.3f} - {top_deductions / slab.count:.3f}) m2 "
                        f"(slope {slab.slope_degrees:.1f}°)"
                    )

                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:sloping_top",
                        element=KEY,
                        section=SECTION,
                        item_code="28",
                        description=f"Sloping top surface of slab, over 15 degrees ({slab.slope_degrees:.1f}°)",
                        quantity=round(net_top_area, 3),
                        unit="m2",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=basis,
                    )
                )

        # 6. Outer slab edges (NRM 2 Item 15)
        if slab.exposed_edge_length_m is not None:
            exposed_edge_single = slab.exposed_edge_length_m
        else:
            if slab.slope_degrees > 0:
                cos_slope = math.cos(math.radians(slab.slope_degrees))
                nominal_perimeter = 2.0 * (slab.length_m / cos_slope + slab.width_m)
            else:
                nominal_perimeter = 2.0 * (slab.length_m + slab.width_m)
            deductions_from_perimeter = slab.edge_beam_perimeter_m + slab.wall_perimeter_m
            exposed_edge_single = max(0.0, nominal_perimeter - deductions_from_perimeter)

        total_exposed_edge = exposed_edge_single * slab.count
        edge_h = slab.edge_height_m if slab.edge_height_m is not None else slab.thickness_m

        if total_exposed_edge > 0 and edge_h > 0:
            edge_h_mm = int(round(edge_h * 1000))
            if edge_h <= 0.500:
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:edge",
                        element=KEY,
                        section=SECTION,
                        item_code="15",
                        description=f"Edge of slab, {edge_h_mm} high",
                        quantity=round(total_exposed_edge, 3),
                        unit="m",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=f"Exposed perimeter {total_exposed_edge:.3f} m, height {edge_h:.3f} m",
                    )
                )
            else:
                edge_area = total_exposed_edge * edge_h
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:edge",
                        element=KEY,
                        section=SECTION,
                        item_code="15",
                        description=f"Edge of slab, {edge_h_mm} high (over 500 high)",
                        quantity=round(edge_area, 3),
                        unit="m2",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=f"{total_exposed_edge:.3f} m x {edge_h:.3f} m",
                    )
                )

        # 7. Opening edges (NRM 2 Item 15)
        if slab.opening_perimeter_m > 0:
            total_opening_perim = slab.opening_perimeter_m * slab.count
            opening_h = slab.opening_edge_height_m if slab.opening_edge_height_m is not None else slab.thickness_m
            opening_h_mm = int(round(opening_h * 1000))

            if opening_h <= 0.500:
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:opening_edge",
                        element=KEY,
                        section=SECTION,
                        item_code="15",
                        description=f"Edge of opening, {opening_h_mm} high",
                        quantity=round(total_opening_perim, 3),
                        unit="m",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=f"Opening perimeter {total_opening_perim:.3f} m, height {opening_h:.3f} m",
                    )
                )
            else:
                opening_edge_area = total_opening_perim * opening_h
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:opening_edge",
                        element=KEY,
                        section=SECTION,
                        item_code="15",
                        description=f"Edge of opening, {opening_h_mm} high (over 500 high)",
                        quantity=round(opening_edge_area, 3),
                        unit="m2",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=f"{total_opening_perim:.3f} m x {opening_h:.3f} m",
                    )
                )

        # 8. Steps in soffits or top surfaces (NRM 2 Item 29 / 30)
        if slab.step_length_m > 0 and slab.step_height_m > 0:
            total_step_len = slab.step_length_m * slab.count
            step_h = slab.step_height_m
            step_h_mm = int(round(step_h * 1000))
            is_top = slab.step_location == "top"
            item_code = "29" if is_top else "30"
            location_str = "top surface" if is_top else "soffit"

            if step_h <= 0.500:
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:step",
                        element=KEY,
                        section=SECTION,
                        item_code=item_code,
                        description=f"Step in slab {location_str}, {step_h_mm} high",
                        quantity=round(total_step_len, 3),
                        unit="m",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=f"Step length {total_step_len:.3f} m, height {step_h:.3f} m",
                    )
                )
            else:
                step_area = total_step_len * step_h
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:step",
                        element=KEY,
                        section=SECTION,
                        item_code=item_code,
                        description=f"Step in slab {location_str}, {step_h_mm} high (over 500 high)",
                        quantity=round(step_area, 3),
                        unit="m2",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=f"{total_step_len:.3f} m x {step_h:.3f} m",
                    )
                )

        # 9. Thickened / dropped slab zones (NRM 2 Item 16)
        if slab.drop_area_m2 > 0:
            total_drop_area = slab.drop_area_m2 * slab.count
            drop_t = slab.drop_thickness_m if slab.drop_thickness_m > 0 else slab.thickness_m
            drop_t_band = thickness_band(drop_t)
            p_band = propping_band(slab.propping_height_m)

            items.append(
                BoqItem(
                    id=f"{KEY}:{obs_id}:drop_soffit",
                    element=KEY,
                    section=SECTION,
                    item_code="16",
                    description=f"Slab drop / thickening soffit, {drop_t_band}, {p_band}",
                    quantity=round(total_drop_area, 3),
                    unit="m2",
                    storey=storey,
                    observation_ids=[obs_id],
                    basis=f"Drop area {total_drop_area:.3f} m2, thickness {drop_t:.3f} m",
                )
            )

    return items


def check(observed: list[Observed], items: list[BoqItem], frame: Frame) -> list[Issue]:
    """Validate observations, reporting errors (blocking) and warnings (non-blocking)."""
    issues: list[Issue] = []

    for obs in observed:
        slab: SlabFormwork = obs.data
        obs_id = obs.record.id

        # 1. Missing storey check
        if obs.record.storey is None:
            issues.append(
                Issue(
                    code="storey_missing",
                    message=f"{slab.mark}: choose a storey",
                    severity="error",
                    observation_ids=[obs_id],
                )
            )

        # 2. Geometry & dimension plausibility
        if slab.gross_area_m2 is not None:
            gross_area = slab.gross_area_m2
        else:
            plan_area = slab.length_m * slab.width_m
            if slab.slope_degrees > 0:
                cos_slope = math.cos(math.radians(slab.slope_degrees))
                gross_area = plan_area / cos_slope
            else:
                gross_area = plan_area

        # Determine qualifying large void deduction
        large_void_ded = 0.0
        if slab.voids_over_5m2_area_m2 > 0:
            large_void_ded = slab.voids_over_5m2_area_m2
        elif slab.opening_count == 1 and slab.opening_area_m2 > 5.0:
            large_void_ded = slab.opening_area_m2

        drop_soffit_ded = slab.drop_area_m2 if slab.deduct_drop_from_base_soffit else 0.0

        total_deductions = (
            slab.beam_deduction_m2
            + slab.column_deduction_m2
            + slab.wall_deduction_m2
            + large_void_ded
            + drop_soffit_ded
        )

        if total_deductions >= gross_area:
            issues.append(
                Issue(
                    code="excessive_deductions",
                    message=(
                        f"{slab.mark}: total deductions ({total_deductions:.2f} m2) equal or exceed "
                        f"gross slab area ({gross_area:.2f} m2)"
                    ),
                    severity="error",
                    observation_ids=[obs_id],
                )
            )
        elif total_deductions > 0.5 * gross_area:
            issues.append(
                Issue(
                    code="high_deduction_ratio",
                    message=(
                        f"{slab.mark}: deductions ({total_deductions:.2f} m2) exceed 50% of gross slab "
                        f"area ({gross_area:.2f} m2). Verify beam and column footprint dimensions."
                    ),
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

        # 3. Perimeter consistency
        boundary_deductions = slab.edge_beam_perimeter_m + slab.wall_perimeter_m
        if slab.gross_area_m2 is not None:
            # Irregular slab: 2 * (length + width) is only a bounding box approximation.
            # Do not raise a blocking error for irregular perimeters.
            if slab.exposed_edge_length_m is None:
                issues.append(
                    Issue(
                        code="irregular_perimeter_unspecified",
                        message=(
                            f"{slab.mark}: gross_area_m2 ({slab.gross_area_m2:.2f} m2) supplied for irregular slab, "
                            f"but exposed_edge_length_m is not explicitly specified. Outer edge formwork derived from "
                            f"bounding box dimensions. Specify 'exposed_edge_length_m' if outer edge is formed."
                        ),
                        severity="warning",
                        observation_ids=[obs_id],
                    )
                )
        else:
            # Rectangular slab: account for slope expansion on perimeter
            if slab.slope_degrees > 0:
                cos_slope = math.cos(math.radians(slab.slope_degrees))
                max_sloping_perimeter = 2.0 * (
                    max(slab.length_m, slab.width_m) / cos_slope + min(slab.length_m, slab.width_m)
                )
            else:
                max_sloping_perimeter = 2.0 * (slab.length_m + slab.width_m)

            if boundary_deductions > max_sloping_perimeter + 0.05:
                issues.append(
                    Issue(
                        code="perimeter_deduction_exceeded",
                        message=(
                            f"{slab.mark}: edge beam ({slab.edge_beam_perimeter_m:.2f} m) and wall perimeter "
                            f"({slab.wall_perimeter_m:.2f} m) exceed slab perimeter ({max_sloping_perimeter:.2f} m)"
                        ),
                        severity="error",
                        observation_ids=[obs_id],
                    )
                )
            elif slab.exposed_edge_length_m is not None:
                if slab.exposed_edge_length_m + boundary_deductions > max_sloping_perimeter + 0.05:
                    issues.append(
                        Issue(
                            code="perimeter_breakdown_exceeded",
                            message=(
                                f"{slab.mark}: sum of exposed edge ({slab.exposed_edge_length_m:.2f} m), edge beam "
                                f"({slab.edge_beam_perimeter_m:.2f} m), and wall "
                                f"({slab.wall_perimeter_m:.2f} m) exceeds perimeter ({max_sloping_perimeter:.2f} m)"
                            ),
                            severity="error",
                            observation_ids=[obs_id],
                        )
                    )

        # 4. Opening deduction rules & inconsistency checks
        if slab.voids_over_5m2_area_m2 > 0 and slab.voids_over_5m2_area_m2 <= 5.0:
            issues.append(
                Issue(
                    code="invalid_void_threshold",
                    message=(
                        f"{slab.mark}: voids_over_5m2_area_m2 ({slab.voids_over_5m2_area_m2:.2f} m2) cannot be "
                        f"<= 5.0 m2 (NRM 2 item 13 note 6 prohibits deducting voids of 5 m2 or less)."
                    ),
                    severity="error",
                    observation_ids=[obs_id],
                )
            )

        accounted_voids = slab.voids_over_5m2_area_m2 + slab.voids_under_5m2_area_m2

        # Geometrically impossible breakdown: component voids exceed total opening area (BLOCKING ERROR)
        if slab.opening_area_m2 > 0 and accounted_voids > slab.opening_area_m2 + 0.05:
            issues.append(
                Issue(
                    code="opening_breakdown_mismatch",
                    message=(
                        f"{slab.mark}: sum of voids over 5 m2 ({slab.voids_over_5m2_area_m2:.2f} m2) and "
                        f"under 5 m2 ({slab.voids_under_5m2_area_m2:.2f} m2) exceeds total opening area "
                        f"({slab.opening_area_m2:.2f} m2)."
                    ),
                    severity="error",
                    observation_ids=[obs_id],
                )
            )

        # Incomplete breakdown: total opening area > 5 m2 across multiple openings, but breakdown is insufficient
        if slab.opening_area_m2 > 5.0 and slab.opening_count > 1 and accounted_voids < slab.opening_area_m2 - 0.05:
            issues.append(
                Issue(
                    code="opening_deduction_ambiguity",
                    message=(
                        f"{slab.mark}: combined opening area ({slab.opening_area_m2:.2f} m2) exceeds 5 m2 across "
                        f"{slab.opening_count} openings, but accounted voids ({accounted_voids:.2f} m2) do not "
                        f"fully account for total area. "
                        f"Specify 'voids_over_5m2_area_m2' for all openings > 5 m2 (NRM 2 item 13 note 6)."
                    ),
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )
        elif slab.voids_under_5m2_area_m2 > 0 or (0 < slab.opening_area_m2 <= 5.0):
            small_area = slab.voids_under_5m2_area_m2 or slab.opening_area_m2
            issues.append(
                Issue(
                    code="small_void_not_deducted",
                    message=(
                        f"{slab.mark}: void area {small_area:.2f} m2 <= 5 m2 is not deducted from soffit "
                        f"per NRM 2 item 13 note 6. Opening perimeter is formed as edge."
                    ),
                    severity="info",
                    observation_ids=[obs_id],
                )
            )

        if slab.opening_count > 0 and slab.opening_perimeter_m == 0:
            issues.append(
                Issue(
                    code="opening_perimeter_missing",
                    message=(
                        f"{slab.mark}: {slab.opening_count} opening(s) recorded but opening_perimeter_m is 0. "
                        f"Opening edges require vertical formwork under NRM 2 item 15."
                    ),
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

        # 5. Drops and steps checks
        if slab.drop_area_m2 >= gross_area:
            issues.append(
                Issue(
                    code="drop_area_exceeds_gross",
                    message=(
                        f"{slab.mark}: drop area ({slab.drop_area_m2:.2f} m2) cannot equal or exceed "
                        f"gross slab area ({gross_area:.2f} m2)"
                    ),
                    severity="error",
                    observation_ids=[obs_id],
                )
            )

        if slab.drop_area_m2 > 0 and (slab.step_length_m == 0 or slab.step_height_m == 0):
            issues.append(
                Issue(
                    code="drop_step_missing",
                    message=(
                        f"{slab.mark}: drop panel area ({slab.drop_area_m2:.2f} m2) recorded, but vertical step "
                        f"dimension (len={slab.step_length_m:.2f} m, h={slab.step_height_m:.3f} m) missing. "
                        f"Vertical drop faces require step formwork under NRM 2 Item 30."
                    ),
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

        if slab.step_length_m > 0 and slab.step_height_m == 0:
            issues.append(
                Issue(
                    code="step_dimension_inconsistent",
                    message=f"{slab.mark}: step_length_m ({slab.step_length_m:.2f} m) > 0 but step_height_m is 0",
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )
        elif slab.step_height_m > 0 and slab.step_length_m == 0:
            issues.append(
                Issue(
                    code="step_dimension_inconsistent",
                    message=f"{slab.mark}: step_height_m ({slab.step_height_m:.3f} m) > 0 but step_length_m is 0",
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

        # 6. Unusual thickness / propping height warnings
        if slab.thickness_m > 0.500:
            issues.append(
                Issue(
                    code="thickness_unusual",
                    message=f"{slab.mark}: thickness {slab.thickness_m * 1000:.0f} mm > 500 mm, check section notes",
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )
        elif slab.thickness_m < 0.075:
            issues.append(
                Issue(
                    code="thickness_unusual",
                    message=f"{slab.mark}: slab thickness {slab.thickness_m * 1000:.0f} mm < 75 mm is unusually thin",
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

        if slab.propping_height_m > 6.0:
            issues.append(
                Issue(
                    code="propping_height_unusual",
                    message=f"{slab.mark}: propping height {slab.propping_height_m:.2f} m > 6 m is unusually high",
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )
        elif slab.propping_height_m < 1.5:
            issues.append(
                Issue(
                    code="propping_height_unusual",
                    message=f"{slab.mark}: propping height {slab.propping_height_m:.2f} m < 1.5 m is unusually low",
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

    # 7. Duplicate marks on same storey
    by_mark: dict[tuple[str, str | None], list[str]] = defaultdict(list)
    for obs in observed:
        by_mark[(obs.data.mark, obs.record.storey)].append(obs.record.id)
    for (mark, storey), ids in by_mark.items():
        if len(ids) > 1:
            issues.append(
                Issue(
                    code="duplicate_mark",
                    message=f"{mark} appears {len(ids)} times on {storey or 'no storey'}; check for double counting",
                    severity="warning",
                    observation_ids=ids,
                )
            )

    return issues


SPEC = registry.register(
    ElementSpec(
        key=KEY,
        display_name="Slab formwork",
        section=SECTION,
        observation_model=SlabFormwork,
        quantify=quantify,
        check=check,
        measure=measure,
        prompt_file=f"{KEY}.md",
    )
)
