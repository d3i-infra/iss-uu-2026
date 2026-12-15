# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Architecture decisions (adg)

Working agreements live as lean ADRs in `docs/decisions/`, compiled into a brief.
**Consult them while planning a change, not just at write time** — a PreToolUse hook
injects the brief on edits, but pull it yourself *before* you design the change:

    adg lean brief --model docs/decisions <paths you expect to touch>

Treat the brief as constraints:
- **Invariant** → a hard rule; read the full ADR before planning.
- **Forbidden scope matched** → stop and surface the conflict; don't build it.
- **Companions** → check whether the related files also need edits.
- **No brief appeared** → never assume no rule applies.

After editing, run `adg lean index --model docs/decisions --root .` and the tests. If the
change establishes a reusable pattern, record it with `adg lean new`.

> The brief hook and the `adg lean` calls above need `adg` on your PATH — install the
> prebuilt binary (no Go toolchain):
> `curl -fsSL https://raw.githubusercontent.com/daniellemccool/ad-guidance-tool/main/install.sh | sh`
> The copy bundled in the `write-adr` plugin serves only that plugin's authoring skills;
> it is not on PATH. No brief is no excuse.

## No data in version control

Never commit or push real data: no DDPs, participant or researcher test exports, or
anything derived from them (tables, screenshots, spreadsheets, quoted values). Tests use
synthetic fixtures only; real exports stay in the git-ignored `fixtures/ddp/` and
`tests/ddp/` folders (ADR-0014). Check before every push.

## Project basics

This is iss-jisu-2026, a copy of check-je-feed (itself a fork of algosoc-2026) with two
study platforms, `tiktok` and `x`. X runs on the desktop (Pyodide) flow; TikTok runs only
on the standalone `packages/mobile-tiktok` app (no Pyodide), on every device: no desktop
TikTok bundle is released (ADR-0041). **TikTok has no Python platform: `platforms/tiktok.py`
and `tiktok_config.json` were deleted on 2026-12-15; every TikTok change goes in
`packages/mobile-tiktok` only, its tables in `src/tables.json` (ADR-0042).**
Researchers try both on the GitHub Pages try-out
site (`pnpm preview:pages`, `scripts/preview/`). What each
platform extracts follows `additional_data_info.docx` (see the platform module docstrings).

pnpm monorepo (the Feldspar data-donation workflow). TypeScript/React packages under
`packages/` (`@eyra/feldspar`, `@eyra/data-collector`, `packages/mobile-tiktok`, built
with Vite); Python Pyodide runtime in `packages/python` (Poetry).

- Build: `pnpm build`
- All tests (JS + Python): `pnpm test`
- JS unit tests: `pnpm test:js` (both packages — `@eyra/feldspar` *and* `@eyra/data-collector`;
  a single package is `pnpm --filter @eyra/feldspar test`)
- Python tests: `pnpm test:py` — extra args pass through, e.g.
  `pnpm test:py -- tests/test_ui_locale.py -q`
- Typecheck: `pnpm typecheck:py` (Pyright); tests + typecheck together: `pnpm verify:py`
- E2E (Playwright): `VITE_PLATFORM=<platform> pnpm test:e2e` — boots the dev server on
  port 3000 itself; `VITE_PLATFORM` is required (`check-deps.sh` enforces it). The
  platform selects the spec set (`playwright.config.ts`):
  `VITE_PLATFORM=example` runs the default donation + localization suite,
  `VITE_PLATFORM=e2etest` runs the error-flow suite (the example platform plus a
  fault-injection trigger), and `VITE_PLATFORM=e2etest_multifile` runs the multi-file
  upload suite (`tests/multifile.spec.ts`). Neither test platform is releasable —
  `release.sh` rejects both explicitly and excludes their modules/configs from the
  production wheel (ADR-0004).
- Memory benchmarks: `scripts/benchmarks/` (see its README)
