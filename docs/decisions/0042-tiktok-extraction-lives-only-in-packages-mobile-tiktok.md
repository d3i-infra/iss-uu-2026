---
status: accepted
date: "2026-12-03"
category: Architecture
applies_to:
    - packages/python/port/platforms/tiktok.py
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

`packages/python/port/platforms/tiktok.py` is no longer used and is not edited: every TikTok extraction change — new tables, new file names, new keys, redaction — is made in `packages/mobile-tiktok` only.

## Guidance

- Do not touch `platforms/tiktok.py`, `tests/test_tiktok_*.py` or `tests/test_extractor_integration_tiktok.py`, not even to keep them in step with the mobile app; they are frozen as of 2026-12-03.
- Add a TikTok table by adding its extractor to `packages/mobile-tiktok/src/extract.ts`, the TXT file names it reads to `TXT_FILES` in `archive.ts`, its table config to `packages/mobile-tiktok/src/tables.json` (never to `tiktok_config.json`: the frozen module's `load_port_config` raises on an extractor it lacks, and `pnpm generate-config tiktok` would regenerate that file from the frozen module), and its tests to the mobile package's own tests.
- The parity test against `tiktok.py`'s fixture output covers only the tables that module produces; a table it does not produce is tested directly in `packages/mobile-tiktok`.
- This narrows ADR-0041: its privacy, host-protocol and completion rules still hold, but "`platforms/tiktok.py` stays as the parity reference" no longer means it is kept up to date.
- X is unaffected: `platforms/x.py` remains the X extractor.

## Why

TikTok runs only on the standalone mobile app (ADR-0041), so changes to `tiktok.py` reach no participant; maintaining it alongside `extract.ts` doubled every change for nothing and invited edits to the wrong file.
