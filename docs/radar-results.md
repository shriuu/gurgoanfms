# Sentinel-1 check, first run (5 Dec 2026)

**Verdict: inconclusive. It neither validates nor refutes the terrain screening.**

## Method
Sentinel-1 RTC, VV, relative orbit 27 (Microsoft Planetary Computer). Per year: median of three May dry passes as baseline, one June pass as a dry control, three Aug/Sep passes. 3x3 smoothing; "new water" = below -17 dB, at least 3 dB darker than baseline, patches of 5+ pixels. Thresholds are uncalibrated. "vs chance" = share of detected pixels in DEM depressions (0.5 m+) divided by the share of valid area in depressions.

## Results
- **IDC Sector 16 and IMT Manesar:** nothing detected on any pass, despite reports of waterlogging in August 2026. Likely causes: water between buildings is hidden or brightened by double bounce, and water drained before the pass. This is not evidence of no flooding.
- **Farukhnagar:** 0 to 2.3 ha on event passes, but 9.6 ha on the 2026 dry control. Signal is below that false-positive level. High "vs chance" values rest on very small patches.
- **City:** 198 to 462 ha on event passes against 25 to 33 ha on dry controls. But the largest value (2025-09-15) followed only 0.2 mm of rain in 3 days, and detections fall in DEM depressions less often than chance (0.28 to 0.62). They may be seasonal water bodies, wetlands or farm fields; not checked.

## Limits
- No ground truth. No optical cross-check.
- Rain figures are modelled daily totals and exclude the pass date.
- The catalogue search showed no pass on this or the other orbit between 26 June and 12 August 2026, so the 7-8 August rain was only seen 4-5 days later.

## Next
Overlay the large city patches on optical imagery (Sentinel-2); collect dated, located ground observations; calibrate the threshold against them.

## Optical cross-check (Sentinel-2, tile 43RFM)
Run: `python -m floodintel.optical`. Water = MNDWI > 0, vegetation = NDVI > 0.35 (uncalibrated). Percentages are of cloud-free pixels.

| Radar pass | Optical date | Radar-detected ha | Water in optical | Same pixels water in May | Cloud-hidden |
|---|---|---|---|---|---|
| 2025-09-15 | same day | 462 | 88% | 0.3% | 24% |
| 2026-09-05 | 5 days later | 198 | 49% | 7% | 0% |

- **Most 2025-09-15 detections are real surface water** that was not there in May. Visual check of image chips agrees for the clearest patches; patch 3 is partly cloud and shadow, so its figure is less reliable.
- **About 95% of detected area is in the far northwest** (north of 28.47 N, west of 76.97 E).
- It is probably a seasonal wetland or low ground near the Najafgarh drain (from general knowledge, **not verified** against a map or local source).
- The 2026 comparison is weaker: the water may have receded in five days, or radar may be flagging other surfaces.
- Outside the northwest, radar found about 22 ha (2025) and 10 ha (2026).

**What this does and does not show:** radar detects large open water here. It does not detect industrial-premises waterlogging in IDC or Manesar, and it does not validate the building index.
