# Instructions for coding agents

Read `SRS.md` in full before changing anything. P0 requirements and the API/data
contracts in it are authoritative. Do not invent competing schemas.

- Run everything from the repository root; use absolute imports (`backend.simulator`).
- Tests: `python -m pytest backend/tests -q` must pass before any commit.
- The controller never reads simulation truth or `ExternalEvents` (test T10).
- Never fabricate simulation outputs, geographic data or achieved metrics.
- All data is synthetic unless `provenance` says otherwise.
