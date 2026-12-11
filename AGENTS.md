# Instructions for coding agents

Read README.md first. The API and data contracts used by the code (schemas.py,
data/*.json, results/*.csv columns) are authoritative; do not invent competing schemas.

- Run everything from the repository root; use absolute imports (`backend.simulator`).
- Tests: `python -m pytest backend/tests -q` must pass before any commit.
- The controller never reads simulation truth or `ExternalEvents` (test T10).
- Never fabricate simulation outputs, geographic data or achieved metrics.
- All data is synthetic unless `provenance` says otherwise.
