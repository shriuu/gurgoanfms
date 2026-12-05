# Industrial Flood Risk & Operational Intelligence Platform

Pilot geography: Gurugram, Haryana. Current phase: **0 (market research and problem validation)**.
Gate status: **overridden by owner** (2026-12-05): interviews deferred, prototype being built. Demand remains unvalidated.

- [Market research report](docs/phase0/01-market-research.md)
- [Competitor landscape](docs/phase0/02-competitors.md)
- [Customer personas](docs/phase0/03-personas.md)
- [Interview questionnaire](docs/phase0/04-interview-guide.md)
- [Problem severity assessment](docs/phase0/05-problem-severity.md)
- [Business model hypotheses](docs/phase0/06-business-model.md)
- [Phase 0 gate: limitations, criteria, decision](docs/phase0/07-gate.md)
- [Decision log](docs/decision-log.md) · [Unresolved questions](docs/open-questions.md)

Evidence labels: **[V]** reported by a cited source (not independently confirmed by us), **[A]** assumption, **[H]** hypothesis to test.

## Run the prototype
Elevation tiles go in `data/raw/dem_E076.tif` and `dem_E077.tif` (Copernicus GLO-30, N28).

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m floodintel.fetch
.venv/bin/python -m floodintel.build
.venv/bin/python -m floodintel.buildings
.venv/bin/python -m floodintel.sar
.venv/bin/python -m uvicorn floodintel.api:app --host 127.0.0.1 --port 8765
```

Tests: `.venv/bin/python -m pytest`. Method and limits: [docs/methodology.md](docs/methodology.md). Radar: [docs/radar-results.md](docs/radar-results.md).
Local use only: there is no authentication.
