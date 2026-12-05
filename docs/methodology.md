# Screening methodology (prototype, unvalidated)

## Terrain
Copernicus DEM GLO-30 (about 30 m). Priority-flood depression filling, D8 flow accumulation, and height relative to a roughly 300 m square window. Analysis covers the study box plus about 2 km, so larger catchments are truncated and flow accumulation is an underestimate there.

GLO-30 is a **surface** model: roofs, trees, embankments and flyovers distort it. Depressions may be noise, excavations or ponds. Vertical error can exceed the differences being ranked.

## Building index
Percentile rank within one area of: depression depth near the building (40%), low relative height (35%), upslope flow cells (25%). Bands: 66+ higher, 33-66 medium. Weights and cut-offs are assumptions. The index is relative: "higher" does not mean it floods, and scores cannot be compared between areas. Distance to mapped water is shown but not scored, because OSM drainage is incomplete.

Buildings are included only if OSM tags them industrial/warehouse/factory or their centre lies in an OSM industrial land-use polygon.

## Rainfall watch
Open-Meteo forecast at the box centre. "prepare": calendar-day total of 64.5 mm or more (IMD heavy category, applied here to calendar days; confirm against IMD guidance) or an hour of 20 mm or more. "monitor": 15 mm or more. The last two thresholds are uncalibrated assumptions.

## Not included
Drain capacity, soil, infiltration, sewer overflow, riverine flooding, optical imagery, access-road analysis. Sentinel-1 is a separate experiment ([results](radar-results.md)) and does not feed the index.

The whole-city view uses a 1 m depression threshold on the map and loads major roads and industrial buildings only. Rainfall for it is a single point at the box centre.

## To validate
Compare ranks and depressions with dated, located observations (the incident log, including "no water observed") and, later, Sentinel-1 water detection.

## Sectors
Outlines are OpenStreetMap boundaries, not checked against official records. Point-only sectors get the unclaimed ground within 700 m, nearest first, marked approximate. Sectors north of 28.537 N are treated as Delhi and dropped; numbers 1-24 south of 28.41 N and west of 76.97 E are labelled IMT Manesar. Both rules are assumptions. Sectors are ranked by the share of their area (clipped to the study box) in DEM depressions of 0.5 m or more. This is not a flood risk ranking.
