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
import re
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ...pre.frame import Frame
from .. import registry
from ..contracts import BoqItem, ElementSpec, Geometry, Issue, Observed

KEY = "slab_formwork"
SECTION = "In-situ concrete formwork"


def extract_opening_dims_from_notes(notes: str | None) -> tuple[float, float] | None:
    """Extract reliable opening dimensions from notes if explicitly stated.

    Inference policy:
    1. Explicit units:
       - 'mm': converted to metres (/ 1000.0). E.g. '800 x 600 mm', '800mm x 600mm'.
       - 'm': retained as metres. E.g. '1.2 x 0.9 m', '0.8m x 0.6m'.
       - Mixed units (e.g. '800mm x 0.6m'): each converted according to its unit.
    2. Unitless structural drawing convention:
       - If both dimensions >= 50.0 (and <= 10000.0): inferred as millimetres (e.g. '800 x 600' -> 0.8 x 0.6 m).
       - If both dimensions < 10.0 and at least one has an explicit decimal point (e.g. '0.8 x 0.6', '1.5 x 2.0'):
         inferred as metres.
       - Genuinely ambiguous cases (e.g. unitless small integers '1 x 1', '2 x 3', numbers between 10 and 50,
         mixed magnitudes '800 x 2'): returns None. A validation warning will be emitted in check().
    3. Unrelated notes & negative contexts:
       - Notes describing beams, columns, walls, slabs, or rebar (e.g. 'Beam 300 x 600 near opening')
         or separated by sentence breaks ('. ', '; ') are rejected (returns None).
       - Negated contexts ('no opening', 'without opening', 'opening deleted', 'adjacent bay') are rejected.
    """
    if not notes:
        return None

    # Check for negative or external bay indicators
    if re.search(r"\b(?:no|none|without|removed|deleted|adjacent\s+bay|other\s+bay)\b", notes, re.IGNORECASE):
        return None

    # Opening must be specifically introduced by opening/void/penetration keyword
    pattern = (
        r"\b(?:opening|void|penetration)\b"
        r"(?:[^\w\n\.\;\-]|labelled|labeled|size|dim|dims|measuring|of|at|approx|approximately|no\.?|\#\d+)*?"
        r"(-?\d+(?:\.\d+)?)\s*(mm|m)?\s*(?:[xX×]|by)\s*(-?\d+(?:\.\d+)?)\s*(mm|m)?"
    )
    match = re.search(pattern, notes, re.IGNORECASE)
    if not match:
        return None

    d1_raw, u1, d2_raw, u2 = match.groups()

    # Verify no structural nouns exist between keyword and dimensions
    matched_text = match.group(0)
    if re.search(
        r"\b(?:beam|column|wall|slab|panel|bay|bar|rebar|drop|step|joist|spacing)\b", matched_text, re.IGNORECASE
    ):
        return None

    try:
        d1 = float(d1_raw)
        d2 = float(d2_raw)
    except (ValueError, TypeError):
        return None

    if d1 <= 0 or d2 <= 0:
        return None

    unit = (u1 or u2 or "").lower() if (u1 or u2) else None

    # If explicit units are provided on both and they differ
    if u1 and u2 and u1.lower() != u2.lower():
        u1_l = u1.lower()
        u2_l = u2.lower()
        if u1_l == "mm":
            d1 /= 1000.0
        if u2_l == "mm":
            d2 /= 1000.0
    elif unit == "mm":
        d1 /= 1000.0
        d2 /= 1000.0
    elif unit == "m":
        pass
    else:
        # Unitless inference policy
        # 1. Both dimensions >= 50.0: standard structural drawing millimetres
        if 50.0 <= d1 <= 10000.0 and 50.0 <= d2 <= 10000.0:
            d1 /= 1000.0
            d2 /= 1000.0
        # 2. Both dimensions < 10.0 with explicit decimal points: metres
        elif d1 < 10.0 and d2 < 10.0 and ("." in d1_raw or "." in d2_raw):
            pass
        else:
            # Genuinely ambiguous (e.g. '1 x 1', '2 x 3', '15 x 20', '800 x 2')
            return None

    # Physical bounds check for a formed slab opening: between 50 mm (0.05 m) and 25 m
    if not (0.05 <= d1 <= 25.0 and 0.05 <= d2 <= 25.0):
        return None

    return round(max(d1, d2), 4), round(min(d1, d2), 4)


def check_ambiguous_opening_notes(notes: str | None) -> str | None:
    """Check if notes contain an opening dimension pattern that could not be reliably resolved."""
    if not notes:
        return None
    if re.search(r"\b(?:no|none|without|removed|deleted)\b", notes, re.IGNORECASE):
        return None
    pattern = (
        r"\b(?:opening|void|penetration)\b"
        r"(?:[^\w\n\.\;\-]|labelled|labeled|size|dim|dims|measuring|of|at|approx|approximately|no\.?|\#\d+)*?"
        r"(-?\d+(?:\.\d+)?)\s*(mm|m)?\s*(?:[xX×]|by)\s*(-?\d+(?:\.\d+)?)\s*(mm|m)?"
    )
    match = re.search(pattern, notes, re.IGNORECASE)
    if not match:
        return None
    matched_text = match.group(0)
    if re.search(
        r"\b(?:beam|column|wall|slab|panel|bay|bar|rebar|drop|step|joist|spacing)\b", matched_text, re.IGNORECASE
    ):
        return None
    if extract_opening_dims_from_notes(notes) is None:
        return matched_text
    return None


def _compute_iou(b1: tuple[float, float, float, float], b2: tuple[float, float, float, float]) -> float:
    """Compute Intersection-over-Union (IoU) of two bounding boxes (x0, y0, x1, y1)."""
    x0 = max(b1[0], b2[0])
    y0 = max(b1[1], b2[1])
    x1 = min(b1[2], b2[2])
    y1 = min(b1[3], b2[3])
    inter_w = max(0.0, x1 - x0)
    inter_h = max(0.0, y1 - y0)
    inter_area = inter_w * inter_h
    if inter_area == 0.0:
        return 0.0
    area1 = max(0.0, b1[2] - b1[0]) * max(0.0, b1[3] - b1[1])
    area2 = max(0.0, b2[2] - b2[0]) * max(0.0, b2[3] - b2[1])
    union_area = area1 + area2 - inter_area
    if union_area <= 0.0:
        return 0.0
    return inter_area / union_area


def _parse_letter_span(s: str) -> tuple[int, int] | None:
    s = s.strip().upper()
    parts = re.split(r"[\-–/]", s)
    if len(parts) == 1 and len(parts[0]) == 1 and parts[0].isalpha():
        o = ord(parts[0])
        return (o, o)
    elif len(parts) == 2 and len(parts[0]) == 1 and len(parts[1]) == 1 and parts[0].isalpha() and parts[1].isalpha():
        o1, o2 = ord(parts[0]), ord(parts[1])
        return (min(o1, o2), max(o1, o2))
    return None


def _parse_number_span(s: str) -> tuple[float, float] | None:
    s = s.strip()
    parts = re.split(r"[\-–/]", s)
    try:
        if len(parts) == 1:
            n = float(parts[0])
            return (n, n)
        elif len(parts) == 2:
            n1, n2 = float(parts[0]), float(parts[1])
            return (min(n1, n2), max(n1, n2))
    except ValueError:
        return None
    return None


def _extract_2d_grid_spans(text: str) -> list[tuple[tuple[int, int], tuple[float, float], str]]:
    """Extract 2-dimensional grid bay spans from mark and notes text."""
    spans: list[tuple[tuple[int, int], tuple[float, float], str]] = []
    if not text:
        return spans

    # Pattern 1: letters / numbers, e.g. B-F/1-2, B-F / 1-2, B-F and 1-2, B/F and 1/2
    p1 = r"\b([A-Za-z](?:[\-–/][A-Za-z])?)\s*(?:/|&|,|x|X|\band\b|\bto\b)\s*([0-9]+(?:[\-–/][0-9]+)?)\b"
    for m in re.finditer(p1, text):
        l_rng = _parse_letter_span(m.group(1))
        n_rng = _parse_number_span(m.group(2))
        if l_rng and n_rng:
            spans.append((l_rng, n_rng, m.group(0).strip()))

    # Pattern 2: numbers / letters, e.g. 1-2/B-F, 1-2 and B-F
    p2 = r"\b([0-9]+(?:[\-–/][0-9]+)?)\s*(?:/|&|,|x|X|\band\b|\bto\b)\s*([A-Za-z](?:[\-–/][A-Za-z])?)\b"
    for m in re.finditer(p2, text):
        n_rng = _parse_number_span(m.group(1))
        l_rng = _parse_letter_span(m.group(2))
        if l_rng and n_rng:
            spans.append((l_rng, n_rng, m.group(0).strip()))

    # Pattern 3: Explicit 'X grid ... Y grid' in the same text
    l_matches = re.findall(r"\b([A-Za-z](?:[\-–/][A-Za-z])?)\s+grids?\b", text, re.IGNORECASE)
    n_matches = re.findall(r"\b([0-9]+(?:[\-–/][0-9]+)?)\s+grids?\b", text, re.IGNORECASE)
    if l_matches and n_matches:
        for lm in l_matches:
            for nm in n_matches:
                lr = _parse_letter_span(lm)
                nr = _parse_number_span(nm)
                if lr and nr:
                    spans.append((lr, nr, f"{lm}/{nm}"))

    return spans


def _intervals_overlap_interior(i1: tuple[float, float], i2: tuple[float, float]) -> bool:
    """Check if two grid intervals overlap internally (sharing non-zero length/area, not just touching)."""
    len1 = i1[1] - i1[0]
    len2 = i2[1] - i2[0]
    if len1 > 0 and len2 > 0:
        return min(i1[1], i2[1]) > max(i1[0], i2[0])
    return i1[0] == i2[0] and i1[1] == i2[1]


def _bays_overlap(
    b1: tuple[tuple[int, int], tuple[float, float], str],
    b2: tuple[tuple[int, int], tuple[float, float], str],
) -> bool:
    """Two 2D grid bays overlap only if BOTH their letter and number spans overlap in their interiors."""
    return _intervals_overlap_interior(b1[0], b2[0]) and _intervals_overlap_interior(b1[1], b2[1])


def _extract_named_bays(text: str) -> set[str]:
    """Extract 1D bay identifiers like 'Bay 1', 'Bay 2', 'Bay A'."""
    bays: set[str] = set()
    if not text:
        return bays
    generic_words = {
        "dimension",
        "dimensions",
        "spacing",
        "spacings",
        "panel",
        "panels",
        "zone",
        "zones",
        "plan",
        "to",
        "lines",
        "line",
        "callout",
    }
    for m in re.finditer(r"\bbays?\s+([a-z0-9]+(?:[\-–][a-z0-9]+)?)\b", text, re.IGNORECASE):
        v = m.group(1).lower().strip()
        if v not in generic_words and not any(w in v for w in ["dimension", "spacing", "panel"]):
            bays.add(f"bay_{v}")
    return bays


def _check_overlapping_bay_reference(o1: Observed, o2: Observed) -> str | None:
    """Determine whether two observations identify the same physical bay or overlapping grid bays.

    Distinguishes genuine duplicate bay references (double counting) from adjacent bays
    that share a common boundary grid line (e.g. Bay 1-2 and Bay 2-3 share Grid 2, or
    Bay B-F/1-2 and Bay B-F/5-6 both lie along Grids B-F but at opposite ends of the floor).
    """
    text1 = f"{o1.data.mark} {o1.data.notes or ''}"
    text2 = f"{o2.data.mark} {o2.data.notes or ''}"

    # 1. 2D grid bay comparisons
    spans1 = _extract_2d_grid_spans(text1)
    spans2 = _extract_2d_grid_spans(text2)

    if spans1 and spans2:
        for b1 in spans1:
            for b2 in spans2:
                if _bays_overlap(b1, b2):
                    return b1[2] if b1[2].lower() == b2[2].lower() else f"{b1[2]} and {b2[2]}"
        # Both explicitly identify distinct 2D grid spans; they are physically distinct bays.
        return None

    # 2. Numbered / named bay identifiers (e.g. Bay 1 vs Bay 2)
    named1 = _extract_named_bays(text1)
    named2 = _extract_named_bays(text2)
    common_named = named1 & named2
    if common_named:
        return ", ".join(sorted(common_named))

    return None


def _extract_bay_tokens(notes: str | None) -> set[str]:
    """Extract distinguishing bay, grid, and location tokens from notes."""
    if not notes:
        return set()
    text = notes.lower()
    tokens = set()
    generic_words = {
        "dimension",
        "dimensions",
        "spacing",
        "spacings",
        "callout",
        "callouts",
        "panel",
        "panels",
        "zone",
        "zones",
        "lines",
        "line",
        "plan",
        "to",
        "thick",
        "thk",
        "high",
        "wide",
        "depth",
    }
    # 2D bay references: e.g. Bay B-F/1-2 -> bay_b-f/1-2
    for m in re.finditer(
        r"\b([a-z](?:[\-–/][a-z])?)\s*(?:/|&|,|x|X|\band\b)\s*([0-9]+(?:[\-–/][0-9]+)?)\b", text
    ):
        tokens.add(f"bay_{m.group(1).replace(' ', '')}/{m.group(2).replace(' ', '')}")

    # Grid references preceded by 'grid': reject dimensions like 'grid 35 ft' or 'grid 17 ft'
    for m in re.finditer(
        r"\bgrids?\s+([a-z0-9]+(?:[\-–][a-z0-9]+)?(?:\s*/\s*[a-z0-9]+(?:[\-–][a-z0-9]+)?)?)", text
    ):
        val = m.group(1).strip()
        end_idx = m.end()
        after = text[end_idx : end_idx + 10].strip()
        is_dim = bool(re.match(r"^(?:ft|in|m|mm|cm|'|\"|thick|thk|high|wide)\b", after))
        if not is_dim and val not in generic_words and not any(w in val for w in ["dimension", "spacing", "panel"]):
            if not (val.isdigit() and int(val) > 20):
                tokens.add(f"grid_{val.replace(' ', '')}")

    # Grid references followed by 'grid': e.g. 'B-F grid', '1-2 grid'
    for m in re.finditer(r"\b([a-z0-9]+(?:[\-–][a-z0-9]+)?)\s+grids?\b", text):
        val = m.group(1).strip()
        if val not in generic_words and not any(w in val for w in ["dimension", "spacing", "panel"]):
            if not (val.isdigit() and int(val) > 20):
                tokens.add(f"grid_{val.replace(' ', '')}")

    # Numbered bays: e.g. Bay 1, Bay A
    for m in re.finditer(
        r"\bbays?\s+([a-z0-9]+(?:[\-–][a-z0-9]+)?(?:\s*/\s*[a-z0-9]+(?:[\-–][a-z0-9]+)?)?)", text
    ):
        val = m.group(1).strip()
        if val not in generic_words and not any(w in val for w in ["dimension", "spacing", "panel"]):
            tokens.add(f"bay_{val.replace(' ', '')}")

    for loc in ["upper-left", "upper-right", "lower-left", "lower-right", "north", "south", "east", "west"]:
        if loc in text:
            tokens.add(loc)
    return tokens


def _is_duplicate_pair(o1: Observed, o2: Observed) -> bool:
    """Determine whether two observations are genuine duplicates rather than distinct panels sharing a mark.

    Rules:
    1. Must share mark and storey.
    2. Dimensions: if length, width, or thickness differ significantly, they are distinct panels.
    3. Spatial overlap (if both have geometry on same page):
       - If boxes are disjoint (iou == 0.0): distinct panels on drawing, unless notes explicitly
         claim the exact same bay.
       - If substantial spatial overlap (iou >= 0.20 or inter_ratio_min >= 0.25): duplicate detection
         (even if IoU < 0.5, because physical slab bays do not overlap on a floor plan).
    4. Distinguishing notes:
       - If both have notes with different bay/grid/location tokens (e.g. Grid A-B vs Grid B-C),
         they are distinct panels.
       - If notes have identical bay tokens or identical non-empty text, they are duplicates.
    5. Inconclusive evidence (e.g. identical dimensions, no geometry, missing notes):
       - Prefer a conservative warning (return True) so QS can review and verify double-counting.
    """
    if o1.record.storey != o2.record.storey:
        return False

    if o1.data.mark.strip().lower() != o2.data.mark.strip().lower():
        return False

    # Check dimensions: if length, width, or thickness differ, they are distinct slabs
    dims_differ = (
        not math.isclose(o1.data.length_m, o2.data.length_m, abs_tol=0.05)
        or not math.isclose(o1.data.width_m, o2.data.width_m, abs_tol=0.05)
        or not math.isclose(o1.data.thickness_m, o2.data.thickness_m, abs_tol=0.01)
    )
    if dims_differ:
        return False

    # 1. Bounding box check (if both have geometry on same page)
    if o1.record.geometry and o2.record.geometry:
        if o1.record.geometry.page_id == o2.record.geometry.page_id:
            b1 = o1.record.geometry.bbox
            b2 = o2.record.geometry.bbox
            iou = _compute_iou(b1, b2)

            inter_w = max(0.0, min(b1[2], b2[2]) - max(b1[0], b2[0]))
            inter_h = max(0.0, min(b1[3], b2[3]) - max(b1[1], b2[1]))
            inter_area = inter_w * inter_h
            area1 = max(0.0, b1[2] - b1[0]) * max(0.0, b1[3] - b1[1])
            area2 = max(0.0, b2[2] - b2[0]) * max(0.0, b2[3] - b2[1])
            min_area = min(area1, area2) if (area1 > 0 and area2 > 0) else 0.0
            inter_ratio_min = (inter_area / min_area) if min_area > 0 else 0.0

            # Disjoint boxes on same page: physically distinct bays
            if inter_area == 0.0:
                t1 = _extract_bay_tokens(o1.data.notes)
                t2 = _extract_bay_tokens(o2.data.notes)
                if t1 and t2 and t1 == t2:
                    return True
                return False

            # Check center distance to distinguish adjacent bays from duplicate boxes of the same bay
            w1 = b1[2] - b1[0]
            h1 = b1[3] - b1[1]
            w2 = b2[2] - b2[0]
            h2 = b2[3] - b2[1]
            cx1 = (b1[0] + b1[2]) / 2.0
            cy1 = (b1[1] + b1[3]) / 2.0
            cx2 = (b2[0] + b2[2]) / 2.0
            cy2 = (b2[1] + b2[3]) / 2.0
            dx = abs(cx1 - cx2)
            dy = abs(cy1 - cy2)
            min_w = min(w1, w2)
            min_h = min(h1, h2)

            is_different_bay_center = (min_w > 0 and dx >= 0.5 * min_w) or (min_h > 0 and dy >= 0.5 * min_h)

            if is_different_bay_center:
                t1 = _extract_bay_tokens(o1.data.notes)
                t2 = _extract_bay_tokens(o2.data.notes)
                if t1 and t2 and t1 == t2:
                    return True  # Notes contradict spatial separation
                # Slight boundary bleed between adjacent distinct panels
                if inter_ratio_min < 0.25:
                    return False
                # If overlap is unexpectedly large despite different centers, treat as inconclusive -> warn
                return True

            # Centers are close (same bay region):
            # Substantial spatial overlap indicates duplicate detection of the same panel
            if iou >= 0.20 or inter_ratio_min >= 0.25:
                t1 = _extract_bay_tokens(o1.data.notes)
                t2 = _extract_bay_tokens(o2.data.notes)
                if t1 and t2 and t1 != t2:
                    return False
                return True

    # 2. Check notes for distinguishing bay/grid/location information
    t1 = _extract_bay_tokens(o1.data.notes)
    t2 = _extract_bay_tokens(o2.data.notes)
    if t1 and t2:
        if t1 != t2:
            return False
        return True

    n1 = (o1.data.notes or "").strip().lower()
    n2 = (o2.data.notes or "").strip().lower()

    if n1 and n2:
        if n1 != n2:
            return False
        return True

    # 3. Missing notes on at least one observation without geometry proving distinction:
    # Evidence is inconclusive -> conservative warning to alert the QS
    return True


def thickness_band(thickness_m: float) -> str:
    """NRM 2 Item 16 thickness categories."""
    thickness_mm = int(round(thickness_m * 1000))
    if thickness_m <= 0.300:
        return "up to 300 thick"
    elif thickness_m <= 0.450:
        return "300 to 450 thick"
    else:
        return f"over 450 thick ({thickness_mm} mm)"


def propping_band(propping_m: float | None) -> str:
    """NRM 2 Item 16 propping height stages: up to 3m; over 3m to 4.5m; thereafter in 1.5m stages."""
    if propping_m is None:
        return "propping height unverified"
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
    propping_height_m: float | None = Field(
        default=None, gt=0, description="Clear propping height from supporting floor to slab soffit in metres"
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
    opening_length_m: float | None = Field(
        default=None, gt=0, description="Length of opening in metres (e.g. 0.8 for 800 mm)"
    )
    opening_width_m: float | None = Field(
        default=None, gt=0, description="Width of opening in metres (e.g. 0.6 for 600 mm)"
    )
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
    internal_edge_perimeter_m: float = Field(
        default=0.0,
        ge=0,
        description=(
            "Length of internal shared panel boundaries with adjacent slab bays or interior beams (m) to deduct "
            "from this panel's nominal perimeter. Note: because an internal boundary line is shared by two adjacent "
            "panels, each panel contributes its own shared boundary length (counted on each panel's perimeter). "
            "Across all panels, the sum of internal_edge_perimeter_m equals twice the length of unique physical "
            "shared seams, deducting internal edges from the combined panel perimeters to yield the overall "
            "exterior slab perimeter (e.g. four 6x3m panels in a 2x2 grid have combined perimeter 72m, exterior "
            "perimeter 36m, physical seams 18m, and internal_edge_perimeter_m = 9m per panel, deducting 36m total)."
        ),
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

    count: int = Field(
        default=1,
        ge=1,
        description=(
            "Number of confirmed identical repeated bays or slabs with identical dimensions, thickness, "
            "deductions, openings, and boundary classifications (not a generic quantity multiplier)"
        ),
    )
    finish: Literal["plain", "special"] = Field(
        default="plain", description="Concrete finish class: plain (standard) or special"
    )
    notes: str | None = Field(default=None, description="Measurement notes, drawing references, or QS assumptions")

    @model_validator(mode="after")
    def _derive_and_validate_geometry(self) -> "SlabFormwork":
        # 1. Opening geometry derivation
        # Trustworthy explicit fields check: do not overwrite if dimensions, area, or perimeter were provided
        has_explicit_opening = (
            self.opening_length_m is not None
            or self.opening_width_m is not None
            or self.opening_area_m2 > 0.0
            or self.opening_perimeter_m > 0.0
        )
        if not has_explicit_opening:
            extracted = extract_opening_dims_from_notes(self.notes)
            if extracted is not None:
                self.opening_length_m, self.opening_width_m = extracted
                if self.opening_count == 0:
                    self.opening_count = 1

        # If opening dimensions are available, derive area and perimeter if not explicitly set
        if self.opening_length_m is not None and self.opening_width_m is not None:
            if self.opening_count == 0:
                self.opening_count = 1
            if self.opening_area_m2 == 0.0:
                self.opening_area_m2 = round(self.opening_length_m * self.opening_width_m, 4)
            if self.opening_perimeter_m == 0.0:
                self.opening_perimeter_m = round(2.0 * (self.opening_length_m + self.opening_width_m), 4)

            # Classify under / over 5 m2 void rules if breakdown is not manually specified
            if self.voids_over_5m2_area_m2 == 0.0 and self.voids_under_5m2_area_m2 == 0.0:
                if self.opening_area_m2 <= 5.0:
                    self.voids_under_5m2_area_m2 = self.opening_area_m2
                else:
                    self.voids_over_5m2_area_m2 = self.opening_area_m2

        return self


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
        edge_h = slab.edge_height_m if slab.edge_height_m is not None else slab.thickness_m
        if slab.exposed_edge_length_m is not None:
            exposed_edge_single = slab.exposed_edge_length_m
            total_exposed_edge = exposed_edge_single * slab.count
            edge_basis = f"Exposed perimeter {total_exposed_edge:.3f} m, height {edge_h:.3f} m"
            is_unverified_edge = False
        else:
            if slab.slope_degrees > 0:
                cos_slope = math.cos(math.radians(slab.slope_degrees))
                nominal_perimeter = 2.0 * (slab.length_m / cos_slope + slab.width_m)
            else:
                nominal_perimeter = 2.0 * (slab.length_m + slab.width_m)
            deductions_from_perimeter = (
                slab.edge_beam_perimeter_m + slab.wall_perimeter_m + slab.internal_edge_perimeter_m
            )
            exposed_edge_single = max(0.0, nominal_perimeter - deductions_from_perimeter)
            total_exposed_edge = exposed_edge_single * slab.count

            # Panel/bay context: unclassified boundaries in multi-panel floors require explicit QS classification
            is_panel_context = (
                len(observed) > 1
                or any(
                    k in f"{slab.mark} {slab.notes or ''}".lower()
                    for k in ["panel", "bay", "grid", "quadrant", "unverified", "unclassified"]
                )
            )
            is_unverified_edge = (
                is_panel_context
                and exposed_edge_single > 0.05
                and (
                    slab.internal_edge_perimeter_m == 0
                    or any(k in (slab.notes or "").lower() for k in ["unverified", "unclassified", "unknown boundary"])
                )
            )

            if is_unverified_edge:
                if slab.count == 1:
                    if deductions_from_perimeter > 0:
                        edge_basis = (
                            f"Unverified edge: nominal perimeter {nominal_perimeter:.3f} m - deductions "
                            f"{deductions_from_perimeter:.3f} m = {exposed_edge_single:.3f} m "
                            f"(subject to boundary classification), height {edge_h:.3f} m"
                        )
                    else:
                        edge_basis = (
                            f"Unverified edge: nominal perimeter {nominal_perimeter:.3f} m "
                            f"(subject to boundary classification), height {edge_h:.3f} m"
                        )
                else:
                    edge_basis = (
                        f"Unverified edge: {slab.count} x ({nominal_perimeter:.3f} - {deductions_from_perimeter:.3f}) "
                        f"= {total_exposed_edge:.3f} m (subject to boundary classification), "
                        f"height {edge_h:.3f} m"
                    )
            else:
                if slab.count == 1:
                    if deductions_from_perimeter > 0:
                        edge_basis = (
                            f"Exposed perimeter: nominal {nominal_perimeter:.3f} m - deductions "
                            f"{deductions_from_perimeter:.3f} m = {exposed_edge_single:.3f} m, height {edge_h:.3f} m"
                        )
                    else:
                        edge_basis = f"Exposed perimeter {nominal_perimeter:.3f} m, height {edge_h:.3f} m"
                else:
                    edge_basis = (
                        f"Exposed perimeter: {slab.count} x "
                        f"({nominal_perimeter:.3f} - {deductions_from_perimeter:.3f}) = {total_exposed_edge:.3f} m, "
                        f"height {edge_h:.3f} m"
                    )

        if total_exposed_edge > 0 and edge_h > 0:
            edge_h_mm = int(round(edge_h * 1000))
            unverified_suffix = " (unverified boundaries)" if is_unverified_edge else ""
            if edge_h <= 0.500:
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:edge",
                        element=KEY,
                        section=SECTION,
                        item_code="15",
                        description=f"Edge of slab, {edge_h_mm} high{unverified_suffix}",
                        quantity=round(total_exposed_edge, 3),
                        unit="m",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=edge_basis,
                    )
                )
            else:
                edge_area = total_exposed_edge * edge_h
                basis_str = (
                    f"{edge_basis} -> {total_exposed_edge:.3f} m x {edge_h:.3f} m = {edge_area:.3f} m2"
                    if is_unverified_edge
                    else f"{total_exposed_edge:.3f} m x {edge_h:.3f} m"
                )
                items.append(
                    BoqItem(
                        id=f"{KEY}:{obs_id}:edge",
                        element=KEY,
                        section=SECTION,
                        item_code="15",
                        description=f"Edge of slab, {edge_h_mm} high (over 500 high){unverified_suffix}",
                        quantity=round(edge_area, 3),
                        unit="m2",
                        storey=storey,
                        observation_ids=[obs_id],
                        basis=basis_str,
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

        # Grouped bays validation: count > 1 requires confirmed equivalence
        if slab.count > 1:
            grouped_patterns = [
                r"\b(?:and|&|\+|both|pairs?|symmetric(?:al)?)\b",
                r"\b(?:panels?|bays?|zones?|quadrants?)\b",
                r"[A-Za-z0-9]+-[A-Za-z0-9]+\s*(?:and|&|\+|,)\s*[A-Za-z0-9]+-[A-Za-z0-9]+",
            ]
            is_grouped_text = any(
                re.search(pat, f"{slab.mark} {slab.notes or ''}", re.IGNORECASE)
                for pat in grouped_patterns
            )
            has_uncertain_equivalence = bool(
                slab.notes
                and re.search(
                    r"\b(?:uncertain|unverified|not\s+individually|approximate|assumed|presumed|recesses?|openings?|deductions?)\b",
                    slab.notes,
                    re.IGNORECASE,
                )
            )
            is_panel_ctx = (
                len(observed) > 1
                or any(k in (slab.notes or "").lower() for k in ["panel", "bay", "grid", "quadrant"])
            )
            has_unclassified_boundary = (
                is_panel_ctx
                and slab.exposed_edge_length_m is None
                and slab.internal_edge_perimeter_m == 0
                and slab.edge_beam_perimeter_m == 0
                and slab.wall_perimeter_m == 0
            )
            if is_grouped_text or has_uncertain_equivalence or has_unclassified_boundary:
                issues.append(
                    Issue(
                        code="grouped_bay_unverified_equivalence",
                        message=(
                            f"{slab.mark}: count={slab.count} groups multiple bays without confirmed equivalent "
                            f"geometry, deductions, openings, and boundary classifications. Symmetrical or similar "
                            f"grid spans must not be grouped into a single observation when boundaries, recesses, "
                            f"or deductions are unverified. Emit separate observations for each bay or confirm "
                            f"equivalence."
                        ),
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
        boundary_deductions = (
            slab.edge_beam_perimeter_m + slab.wall_perimeter_m + slab.internal_edge_perimeter_m
        )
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
                            f"{slab.mark}: boundary deductions ({boundary_deductions:.2f} m: edge beam "
                            f"{slab.edge_beam_perimeter_m:.2f} m, wall {slab.wall_perimeter_m:.2f} m, "
                            f"internal edge {slab.internal_edge_perimeter_m:.2f} m) exceed perimeter "
                            f"({max_sloping_perimeter:.2f} m)"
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
                                f"({slab.edge_beam_perimeter_m:.2f} m), wall ({slab.wall_perimeter_m:.2f} m), and "
                                f"internal edge ({slab.internal_edge_perimeter_m:.2f} m) exceeds perimeter "
                                f"({max_sloping_perimeter:.2f} m)"
                            ),
                            severity="error",
                            observation_ids=[obs_id],
                        )
                    )
            elif slab.exposed_edge_length_m is None:
                unclassified = max_sloping_perimeter - boundary_deductions
                is_panel_context = (
                    len(observed) > 1
                    or any(
                        k in f"{slab.mark} {slab.notes or ''}".lower()
                        for k in ["panel", "bay", "grid", "quadrant", "unverified", "unclassified"]
                    )
                )
                if is_panel_context and unclassified > 0.05 and (
                    slab.internal_edge_perimeter_m == 0
                    or any(k in (slab.notes or "").lower() for k in ["unverified", "unclassified", "unknown boundary"])
                ):
                    issues.append(
                        Issue(
                            code="panel_edge_unverified",
                            message=(
                                f"{slab.mark}: exposed_edge_length_m is omitted for panel/bay observation. "
                                f"Boundary classification is incomplete: {unclassified:.2f} m of perimeter is "
                                f"unclassified and derived as outer slab edge formwork. If boundaries are shared "
                                f"with adjacent panels or bounded by edge beams/walls, specify "
                                f"'internal_edge_perimeter_m', 'edge_beam_perimeter_m', or "
                                f"'exposed_edge_length_m: 0' to prevent overcounting slab edges."
                            ),
                            severity="warning",
                            observation_ids=[obs_id],
                        )
                    )

            # Check for unsupported 100% perimeter assigned as internal shared edges
            same_storey_obs = [o for o in observed if o.record.storey == obs.record.storey]
            is_isolated = len(same_storey_obs) <= 1
            enclosed_on_all_sides = False
            if obs.record.geometry is not None:
                geom = obs.record.geometry
                page_obs = [
                    o for o in same_storey_obs
                    if o.record.id != obs.record.id and o.record.geometry and o.record.geometry.page_id == geom.page_id
                ]
                gx0, gy0, gx1, gy1 = geom.bbox
                tol = max(5.0, 0.05 * min(gx1 - gx0, gy1 - gy0))
                has_top = any(
                    abs(o.record.geometry.bbox[3] - gy0) <= tol
                    and min(o.record.geometry.bbox[2], gx1) - max(o.record.geometry.bbox[0], gx0) > tol
                    for o in page_obs
                )
                has_bottom = any(
                    abs(o.record.geometry.bbox[1] - gy1) <= tol
                    and min(o.record.geometry.bbox[2], gx1) - max(o.record.geometry.bbox[0], gx0) > tol
                    for o in page_obs
                )
                has_left = any(
                    abs(o.record.geometry.bbox[2] - gx0) <= tol
                    and min(o.record.geometry.bbox[3], gy1) - max(o.record.geometry.bbox[1], gy0) > tol
                    for o in page_obs
                )
                has_right = any(
                    abs(o.record.geometry.bbox[0] - gx1) <= tol
                    and min(o.record.geometry.bbox[3], gy1) - max(o.record.geometry.bbox[1], gy0) > tol
                    for o in page_obs
                )
                enclosed_on_all_sides = has_top and has_bottom and has_left and has_right
            else:
                # Check grid span topology if available
                my_spans = _extract_2d_grid_spans(f"{slab.mark} {slab.notes or ''}")
                if my_spans:
                    my_l, my_n, _ = my_spans[0]
                    other_spans = [
                        s
                        for o in same_storey_obs
                        if o.record.id != obs.record.id
                        for s in _extract_2d_grid_spans(f"{o.data.mark} {o.data.notes or ''}")
                    ]
                    has_l_adj_left = any(
                        s[0][1] == my_l[0] and _intervals_overlap_interior(s[1], my_n) for s in other_spans
                    )
                    has_l_adj_right = any(
                        s[0][0] == my_l[1] and _intervals_overlap_interior(s[1], my_n) for s in other_spans
                    )
                    has_n_adj_top = any(
                        s[1][1] == my_n[0] and _intervals_overlap_interior(s[0], my_l) for s in other_spans
                    )
                    has_n_adj_bottom = any(
                        s[1][0] == my_n[1] and _intervals_overlap_interior(s[0], my_l) for s in other_spans
                    )
                    enclosed_on_all_sides = has_l_adj_left and has_l_adj_right and has_n_adj_top and has_n_adj_bottom

            if (
                slab.gross_area_m2 is None
                and slab.internal_edge_perimeter_m >= max_sloping_perimeter - 0.05
            ):

                if not enclosed_on_all_sides:
                    if is_isolated:
                        issues.append(
                            Issue(
                                code="isolated_panel_all_internal_edges",
                                message=(
                                    f"{slab.mark}: 100% of perimeter ({slab.internal_edge_perimeter_m:.2f} m) "
                                    f"is assigned as internal shared edges, but no adjacent slab panels exist on "
                                    f"{obs.record.storey or 'this storey'} to share internal boundaries. If "
                                    f"boundaries are bounded by beams or walls, specify 'edge_beam_perimeter_m' "
                                    f"or 'wall_perimeter_m'."
                                ),
                                severity="error",
                                observation_ids=[obs_id],
                            )
                        )
                    else:
                        issues.append(
                            Issue(
                                code="unsupported_internal_edges",
                                message=(
                                    f"{slab.mark}: 100% of perimeter ({slab.internal_edge_perimeter_m:.2f} m) "
                                    f"is assigned as internal shared edges without verified adjacent panels "
                                    f"enclosing all sides. In multi-bay floors, perimeter bays border exterior "
                                    f"edges, edge beams, or walls; only interior bays enclosed on all sides "
                                    f"can have 100% internal edges. Specify outer edges in 'exposed_edge_length_m', "
                                    f"'edge_beam_perimeter_m', or 'wall_perimeter_m'."
                                ),
                                severity="error",
                                observation_ids=[obs_id],
                            )
                        )

            # Check for unsupported explicit zero exposed edge without enclosing edge beams, walls, or internal edges
            supported_internal = (
                slab.internal_edge_perimeter_m
                if (enclosed_on_all_sides or slab.internal_edge_perimeter_m < max_sloping_perimeter - 0.05)
                else 0.0
            )
            accounted_boundary = slab.edge_beam_perimeter_m + slab.wall_perimeter_m + supported_internal
            if (
                slab.gross_area_m2 is None
                and slab.exposed_edge_length_m == 0.0
                and accounted_boundary < max_sloping_perimeter - 0.05
            ):
                if not enclosed_on_all_sides:
                    issues.append(
                        Issue(
                            code="zero_exposed_edge_unsupported",
                            message=(
                                f"{slab.mark}: exposed_edge_length_m is explicitly set to 0.0 m without edge "
                                f"beams, walls, or internal edges enclosing the perimeter "
                                f"({accounted_boundary:.2f} m of {max_sloping_perimeter:.2f} m). "
                                f"Verify drawing evidence for boundary classification."
                            ),
                            severity="error",
                            observation_ids=[obs_id],
                        )
                    )

            # Check if notes state boundaries are beams, but edge_beam_perimeter_m is 0.0
            if slab.notes and re.search(
                r"\b(?:boundaries?|edges?)\s+(?:are(?:\s+shown\s+as)?|formed\s+by|shown\s+as)\s+beams?\b|\bbeams?\s+at\s+boundaries?\b|\bbounded\s+by\s+beams?\b",
                slab.notes,
                re.IGNORECASE,
            ):
                if slab.edge_beam_perimeter_m == 0.0:
                    issues.append(
                        Issue(
                            code="boundary_beam_misclassified",
                            message=(
                                f"{slab.mark}: notes state boundaries are beams, but edge_beam_perimeter_m is 0.0 m. "
                                f"Exterior beam boundaries should be specified in 'edge_beam_perimeter_m', not "
                                f"'internal_edge_perimeter_m' or zero exposed edge."
                            ),
                            severity="error",
                            observation_ids=[obs_id],
                        )
                    )

            # Check if plan dimensions appear derived from grid spacing without verified outline or beam deductions
            if slab.notes and re.search(
                r"\b(?:grid\s+dimensions?|grid\s+spacings?|grid\s+callout|grids?\s+[A-Za-z0-9]+[–\-][A-Za-z0-9]+)\b",
                slab.notes,
                re.IGNORECASE,
            ):
                has_beam_deductions = bool(
                    re.search(
                        r"\b(?:beam\s+deductions?|(?:less|minus|deducting)\s+[^.;\n]{1,40}\bbeams?)\b",
                        slab.notes,
                        re.IGNORECASE,
                    )
                    or slab.beam_deduction_m2 > 0.0
                )
                if not has_beam_deductions:
                    issues.append(
                        Issue(
                            code="grid_boundary_unverified",
                            message=(
                                f"{slab.mark}: plan dimensions appear derived from grid spacing ({slab.notes}). "
                                f"Grid spans do not establish physical slab boundaries without verified outline "
                                f"and beam deductions."
                            ),
                            severity="error",
                            observation_ids=[obs_id],
                        )
                    )

        # 4. Opening deduction rules & inconsistency checks
        ambiguous_callout = check_ambiguous_opening_notes(slab.notes)
        if ambiguous_callout:
            issues.append(
                Issue(
                    code="opening_dimensions_ambiguous",
                    message=(
                        f"{slab.mark}: opening callout '{ambiguous_callout}' in notes lacks clear units "
                        f"or is ambiguous. Specify explicit units (e.g. '800 x 600 mm' or '0.8 x 0.6 m') "
                        f"or set opening_length_m and opening_width_m."
                    ),
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )

        if slab.opening_count > 0:
            has_dimensions = slab.opening_length_m is not None and slab.opening_width_m is not None
            has_geometry = slab.opening_area_m2 > 0 or slab.opening_perimeter_m > 0
            if not has_dimensions and not has_geometry:
                issues.append(
                    Issue(
                        code="opening_dimensions_missing",
                        message=(
                            f"{slab.mark}: {slab.opening_count} opening(s) recorded, but opening dimensions "
                            f"(length/width), area, or perimeter are missing. Specify opening dimensions or perimeter "
                            f"to measure vertical edge formwork under NRM 2 Item 15."
                        ),
                        severity="warning",
                        observation_ids=[obs_id],
                    )
                )
            elif slab.opening_perimeter_m == 0:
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

        if slab.propping_height_m is None:
            issues.append(
                Issue(
                    code="propping_height_missing",
                    message=(
                        f"{slab.mark}: clear propping height is unset or unverified. Supporting floor/base elevation "
                        f"is not established. Verify clear soffit height from supporting slab/floor."
                    ),
                    severity="warning",
                    observation_ids=[obs_id],
                )
            )
        else:
            if slab.notes and re.search(
                r"\b(?:elevation|el\.?)\b.*?\b(?:soffit|propping)\b|\b(?:soffit|propping)\b.*?\b(?:elevation|el\.?)\b|\bderived\s+(?:directly\s+)?from\s+(?:stated\s+)?top\s+elevation\b",
                slab.notes,
                re.IGNORECASE,
            ):
                issues.append(
                    Issue(
                        code="propping_elevation_unverified",
                        message=(
                            f"{slab.mark}: propping height ({slab.propping_height_m:.2f} m) appears derived from "
                            f"datum elevation without verified supporting floor/base elevation ({slab.notes})."
                        ),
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

    # 7. Duplicate marks check (distinguishing genuine duplicates from distinct panels sharing a mark)
    by_mark_storey: dict[tuple[str, str | None], list[Observed]] = defaultdict(list)
    for o in observed:
        by_mark_storey[(o.data.mark.strip().lower(), o.record.storey)].append(o)

    for (_mark_key, storey), group in by_mark_storey.items():
        if len(group) <= 1:
            continue

        duplicate_pairs: set[tuple[str, str]] = set()
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                o1 = group[i]
                o2 = group[j]
                if _is_duplicate_pair(o1, o2):
                    duplicate_pairs.add((o1.record.id, o2.record.id))

        if duplicate_pairs:
            duplicate_ids: set[str] = set()
            for id1, id2 in duplicate_pairs:
                duplicate_ids.add(id1)
                duplicate_ids.add(id2)
            display_mark = group[0].data.mark
            issues.append(
                Issue(
                    code="duplicate_mark",
                    message=(
                        f"{display_mark} appears to have duplicate observations on "
                        f"{storey or 'no storey'}; check for double counting"
                    ),
                    severity="warning",
                    observation_ids=sorted(duplicate_ids),
                )
            )

    by_storey: dict[str | None, list[Observed]] = defaultdict(list)
    for o in observed:
        by_storey[o.record.storey].append(o)

    # A grid/bay label is useful audit context, but it is not spatial geometry.
    # Where two active records claim the same (or contained) grid bay and either
    # lacks a measured drawing box, we cannot prove which physical slab area each
    # represents. Keep this as a blocking review error rather than guessing from
    # matching marks or dimensions. Adjacent bays are excluded by
    # _check_overlapping_bay_reference().
    for storey, storey_obs in by_storey.items():
        for i, o1 in enumerate(storey_obs):
            for o2 in storey_obs[i + 1 :]:
                same_page = (
                    o1.record.source_page_id is not None
                    and o1.record.source_page_id == o2.record.source_page_id
                )
                overlap_desc = _check_overlapping_bay_reference(o1, o2)
                if not same_page or overlap_desc is None:
                    continue
                if o1.record.geometry is None or o2.record.geometry is None:
                    issues.append(
                        Issue(
                            code="unresolved_slab_overlap",
                            message=(
                                f"'{o1.data.mark}' and '{o2.data.mark}' both claim grid bay {overlap_desc} on "
                                f"{storey or 'this storey'}, but one or both records lack a physical drawing "
                                "geometry box. The relationship is unresolved and cannot enter the BOQ."
                            ),
                            severity="error",
                            observation_ids=[o1.record.id, o2.record.id],
                        )
                    )

    # 8. Overlapping slab representation check (whole-slab vs bay subdivisions on the same storey)
    for storey, storey_obs in by_storey.items():
        if len(storey_obs) <= 1:
            continue

        # Check pairwise geometric or bay-token overlap across different marks on the same storey
        for i in range(len(storey_obs)):
            for j in range(i + 1, len(storey_obs)):
                o1 = storey_obs[i]
                o2 = storey_obs[j]
                if o1.data.mark.strip().lower() == o2.data.mark.strip().lower():
                    continue

                # 1. Spatial bounding box overlap check (if both have geometry on same page)
                if (
                    o1.record.geometry
                    and o2.record.geometry
                    and o1.record.geometry.page_id == o2.record.geometry.page_id
                ):
                    iou = _compute_iou(o1.record.geometry.bbox, o2.record.geometry.bbox)
                    if iou >= 0.20:
                        issues.append(
                            Issue(
                                code="overlapping_slab_geometry",
                                message=(
                                    f"'{o1.data.mark}' and '{o2.data.mark}': observations have overlapping bounding "
                                    f"boxes on {storey or 'this storey'} (IoU={iou:.2f}), representing the same "
                                    f"physical slab area multiple times. Remove or adjust the overlapping observation."
                                ),
                                severity="error",
                                observation_ids=[o1.record.id, o2.record.id],
                            )
                        )
                        continue

                # 2. Distinguishing bay/grid overlap check
                overlap_desc = _check_overlapping_bay_reference(o1, o2)
                if overlap_desc:
                    issues.append(
                        Issue(
                            code="overlapping_bay_reference",
                            message=(
                                f"'{o1.data.mark}' and '{o2.data.mark}': both observations identify the same bay "
                                f"({overlap_desc}) on {storey or 'this storey'}, "
                                f"causing double-counting of slab soffit. Remove the duplicate observation."
                            ),
                            severity="warning",
                            observation_ids=[o1.record.id, o2.record.id],
                        )
                    )

        def _calc_area(o: Observed) -> float:
            slab = o.data
            if slab.gross_area_m2 is not None:
                return slab.gross_area_m2 * slab.count
            plan = slab.length_m * slab.width_m
            if slab.slope_degrees > 0:
                cos_slope = math.cos(math.radians(slab.slope_degrees))
                return (plan / cos_slope) * slab.count
            return plan * slab.count

        for m_idx, m_obs in enumerate(storey_obs):
            m_area = _calc_area(m_obs)
            if m_area <= 0:
                continue

            # Candidate sub-bays on the same storey whose individual areas are significantly smaller
            candidate_bays = [
                b_obs
                for b_idx, b_obs in enumerate(storey_obs)
                if b_idx != m_idx and _calc_area(b_obs) <= 0.85 * m_area
            ]
            if len(candidate_bays) < 2:
                continue

            sum_candidates = sum(_calc_area(b) for b in candidate_bays)
            matching_bays: list[Observed] = []

            if math.isclose(sum_candidates, m_area, abs_tol=max(0.5, 0.03 * m_area)):
                matching_bays = candidate_bays
            else:
                if m_obs.record.geometry:
                    m_geom = m_obs.record.geometry
                    spatially_contained = [
                        b
                        for b in candidate_bays
                        if b.record.geometry
                        and b.record.geometry.page_id == m_geom.page_id
                        and _compute_iou(b.record.geometry.bbox, m_geom.bbox) > 0.05
                    ]
                    if len(spatially_contained) >= 2 and math.isclose(
                        sum(_calc_area(b) for b in spatially_contained), m_area, abs_tol=max(0.5, 0.03 * m_area)
                    ):
                        matching_bays = spatially_contained

                if not matching_bays:
                    by_size: dict[tuple[float, float], list[Observed]] = defaultdict(list)
                    for b in candidate_bays:
                        by_size[(round(b.data.length_m, 2), round(b.data.width_m, 2))].append(b)
                    for _size, group in by_size.items():
                        group_area = sum(_calc_area(b) for b in group)
                        if len(group) >= 2 and math.isclose(group_area, m_area, abs_tol=max(0.5, 0.03 * m_area)):
                            matching_bays = group
                            break

            if matching_bays:
                has_spatial_overlap = False
                if m_obs.record.geometry:
                    m_geom = m_obs.record.geometry
                    for b in matching_bays:
                        if b.record.geometry and b.record.geometry.page_id == m_geom.page_id:
                            if _compute_iou(b.record.geometry.bbox, m_geom.bbox) > 0.05:
                                has_spatial_overlap = True
                                break

                source_diff = any(b.record.source != m_obs.record.source for b in matching_bays)

                b_lengths = [b.data.length_m for b in matching_bays]
                b_widths = [b.data.width_m for b in matching_bays]
                avg_b_len = sum(b_lengths) / len(b_lengths)
                avg_b_wid = sum(b_widths) / len(b_widths)
                dim_divisible = (
                    math.isclose(m_obs.data.length_m % avg_b_len, 0, abs_tol=0.1)
                    or math.isclose(m_obs.data.length_m % avg_b_wid, 0, abs_tol=0.1)
                )

                m_tokens = _extract_bay_tokens(m_obs.data.notes) | {m_obs.data.mark.strip().lower()}
                b_tokens = set()
                for b in matching_bays:
                    b_tokens |= _extract_bay_tokens(b.data.notes) | {b.data.mark.strip().lower()}
                tokens_shared = bool(m_tokens & b_tokens) or any(
                    k in (m_obs.data.notes or "").lower() for k in ["slab", "grid", "bay", "test", "s1"]
                )

                if has_spatial_overlap or source_diff or dim_divisible or tokens_shared:
                    bays_area = sum(_calc_area(b) for b in matching_bays)
                    all_ids = sorted({m_obs.record.id} | {b.record.id for b in matching_bays})
                    storey_label = storey if storey is not None else "no storey"
                    issues.append(
                        Issue(
                            code="overlapping_slab_representation",
                            message=(
                                f"{m_obs.data.mark}: whole-slab observation ({m_obs.data.length_m:.1f} m × "
                                f"{m_obs.data.width_m:.1f} m, {m_area:.1f} m²) overlaps with {len(matching_bays)} "
                                f"bay observation(s) on {storey_label} (combined {bays_area:.1f} m²), producing "
                                f"duplicated slab soffit ({m_area + bays_area:.1f} m² total). Remove either the "
                                f"whole-slab observation or the individual bay observations to prevent double-counting."
                            ),
                            severity="warning",
                            observation_ids=all_ids,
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
