"""Transparent screening index. Weights are unvalidated assumptions; see docs/methodology.md."""

WEIGHTS = {"depression": 0.40, "low_lying": 0.35, "flow": 0.25}


def percentile_ranks(values):
    """Share of values strictly below each value (ties get the same rank, the minimum gets 0)."""
    ordered = sorted(values)
    first = {}
    for i, v in enumerate(ordered):
        first.setdefault(v, i)
    n = max(1, len(values) - 1)
    return [first[v] / n for v in values]


def score(facilities):
    """Add score (0-100), band and per-factor points. Ranks are relative WITHIN one study area."""
    ranks = {
        "depression": percentile_ranks([f["depression_m"] for f in facilities]),
        "low_lying": percentile_ranks([-f["relief_m"] for f in facilities]),
        "flow": percentile_ranks([f["flow_cells"] for f in facilities]),
    }
    for i, f in enumerate(facilities):
        f["points"] = {k: round(100 * WEIGHTS[k] * ranks[k][i], 1) for k in WEIGHTS}
        f["score"] = round(sum(f["points"].values()), 1)
        f["band"] = "higher" if f["score"] >= 66 else "medium" if f["score"] >= 33 else "lower"
    return facilities


def actions(f):
    """Inspection suggestions, each tied to the evidence that triggered it."""
    out = []
    if f["depression_m"] > 0:
        out.append(("Check for ponding around the building and at entrances",
                    f"DEM shows a closed depression up to {f['depression_m']:.1f} m within about 30 m"))
        out.append(("Verify pump readiness and where pumped water can discharge",
                    "A closed depression may not drain by gravity"))
    if f["relief_m"] < -0.5:
        out.append(("Inspect ground-floor electrical equipment and floor-level stock",
                    f"Site is {-f['relief_m']:.1f} m below its ~300 m surroundings in the DEM"))
    if f["flow_cells"] >= 100:
        out.append(("Walk the uphill boundary and clear inlets before heavy rain",
                    f"Modelled surface flow path nearby ({int(f['flow_cells'])} upslope cells)"))
    if f["drain_m"] is None or f["drain_m"] > 200:
        out.append(("Confirm the drainage outlet on site and record it",
                    "No drain or waterway is mapped in OpenStreetMap within 200 m; this may be a mapping gap"))
    return [{"action": a, "evidence": e} for a, e in out]
