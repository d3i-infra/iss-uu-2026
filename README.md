# iss-jisu-2026

Data donation task for a 2026 study at Utrecht University (UU), covering TikTok and X.
Participants run it on [Next](https://eyra.co/).

- **X**: the desktop donation flow (Python extraction in the browser via Pyodide).
- **TikTok**: a lightweight flow with **no Pyodide** (`packages/mobile-tiktok`), used on
  phones and computers alike.

**Try it out:** https://d3i-infra.github.io/iss-uu-2026/

**Develop:** `pnpm install`, `cd packages/python && poetry install`, then
`VITE_PLATFORM=x pnpm start` or `VITE_PLATFORM=tiktok pnpm start` (starts the mobile-tiktok app).
Test with `pnpm test`; build release zips with `pnpm release`.

Forked from [algosoc-2026](https://github.com/d3i-infra/algosoc-2026)
([Feldspar](https://github.com/eyra/feldspar)).
