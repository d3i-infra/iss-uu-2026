---
status: accepted
date: "2026-12-03"
category: Architecture
applies_to:
    - packages/mobile-tiktok/src/extract.ts
    - packages/mobile-tiktok/src/archive.ts
priority: invariant
companions:
    - packages/mobile-tiktok/src/tables.json
    - packages/mobile-tiktok/src/**/*.test.ts
    - packages/mobile-tiktok/fixtures/**
---

# TikTok extraction lives only in packages/mobile-tiktok

## Decision

TikTok has no Python platform. `packages/python/port/platforms/tiktok.py`, `tiktok_config.json` and their tests were frozen on 2026-12-03 and deleted on 2026-12-15: every TikTok extraction change — new tables, new file names, new keys, redaction — is made in `packages/mobile-tiktok` only.

## Guidance

- Do not re-add a TikTok Python platform or config; `VITE_PLATFORM=tiktok pnpm start` starts the mobile-tiktok dev server (`scripts/start.sh`), and `release.sh` rejects it.
- Add a TikTok table by adding its extractor to `packages/mobile-tiktok/src/extract.ts`, the TXT file names it reads to `TXT_FILES` in `archive.ts`, its table config to `packages/mobile-tiktok/src/tables.json`, and its tests to the mobile package's own tests.
- `fixtures/generated/*.expected.json` is a frozen snapshot of the deleted module's output; the parity test covers only the tables it holds, minus the divergences listed in `parity.test.ts`. Other tables are tested directly in `packages/mobile-tiktok`.
- This narrows ADR-0041: its privacy, host-protocol and completion rules still hold, but "`platforms/tiktok.py` stays as the parity reference" no longer means it is kept up to date.
- X is unaffected: `platforms/x.py` remains the X extractor.

## Why

TikTok runs only on the standalone mobile app (ADR-0041), so changes to `tiktok.py` reach no participant; maintaining it alongside `extract.ts` doubled every change for nothing and invited edits to the wrong file.
