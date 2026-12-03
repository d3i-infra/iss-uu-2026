# iss-jisu-2026

Data donation task for a 2026 study at Utrecht University (UU), covering TikTok and X.
Participants run it on [Next](https://eyra.co/).

> **No data in this repository, ever.** Real DDPs, participant exports, the researchers'
> test exports, and anything derived from them (tables, screenshots, spreadsheets) are
> never committed or pushed. Tests use synthetic fixtures only. Real exports for local
> checks go in the git-ignored `packages/mobile-tiktok/fixtures/ddp/` or
> `packages/python/tests/ddp/` and never leave your machine (ADR-0014).

- **X**: the desktop donation flow (Python extraction in the browser via Pyodide).
- **TikTok**: a lightweight flow with **no Pyodide** (`packages/mobile-tiktok`), used on
  phones and computers alike.

**Try-out site for researchers:** `pnpm preview:pages`, then open http://localhost:8000/.
Every push to `master` publishes it to the `gh-pages-preview` branch (GitHub Pages).

**Develop:** `pnpm install`, `cd packages/python && poetry install`, then
`VITE_PLATFORM=x pnpm start` or `pnpm --filter @eyra/mobile-tiktok dev`.
Test with `pnpm test`; build release zips with `pnpm release`.

Forked from [algosoc-2026](https://github.com/d3i-infra/algosoc-2026)
([Feldspar](https://github.com/eyra/feldspar)).
