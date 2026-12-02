# GitHub Pages Try-out Site Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A GitHub Pages site where researchers pick X or TikTok and try the donation flow, clearly marked as a test that sends nothing, with instructions for viewing it in phone mode.

**Architecture:** The existing `preview-all-platforms.yml` keeps building one `VITE_STANDALONE=true` bundle per platform; its inline HTML is replaced by a template rendered by a small Node script. In data-collector, preview builds stub `POST /data-submission` (so `FakeBridge` gets a 200 without touching feldspar) and show a banner above the task.

**Tech Stack:** GitHub Actions, Node (ESM script), React/TS in data-collector, Jest (node env, `*.test.ts`).

**Spec:** `docs/superpowers/specs/2026-12-02-gh-pages-tryout-design.md`

## Global Constraints

- No edits in `packages/feldspar` (ADR-0002); `FakeBridge` unchanged and still returns a `ResponseSystemDonate` (ADR-0036).
- Preview-only behaviour gated on `import.meta.env.VITE_STANDALONE === "true"`; dev and production unchanged.
- Preview locale stays `nl`.
- Researcher-facing copy (landing page, banner) in English; must say: TEST / try-out version, nothing is sent or stored, the real study runs on Next.
- Study platforms published: every `*_config.json` except `e2etest`, `e2etest_multifile`, `example`.
- No commits unless the user asks.

## Review Focus

- A non-`/data-submission` fetch (e.g. `py_worker.js`, the wheel) in a preview build must pass through untouched → test in Task 1.
- `GET /data-submission` (not POST) must pass through → test in Task 1.
- Request given as a `Request` object or absolute URL (`https://host/data-submission`) must still be stubbed → test in Task 1.
- A platform with no description entry (future platform) still gets a card → check in Task 3.
- Landing page and task readable at 375px width (researchers will try phone mode) → check in Task 4.

---

### Task 1: Preview donation stub

**Files:**
- Create: `packages/data-collector/src/preview/submission_stub.ts`
- Test: `packages/data-collector/src/preview/submission_stub.test.ts`
- Modify: `packages/data-collector/src/index.tsx` (install before render)

**Interfaces:**
- Produces: `isSubmissionRequest(input: RequestInfo | URL, init?: RequestInit): boolean` and `wrapFetchForPreview(fetchFn: typeof fetch): typeof fetch` — returned fetch answers matching requests with `new Response(null, { status: 200 })` and delegates everything else to `fetchFn`.

- [ ] **Step 1: Write failing tests** — `stubs POST /data-submission with 200 without calling the real fetch`; `stubs absolute URL and Request-object forms`; `passes GET /data-submission through`; `passes other URLs (./py_worker.js) through unchanged`.
- [ ] **Step 2: Run** `pnpm --filter @eyra/data-collector test -- submission_stub` → FAIL (module missing).
- [ ] **Step 3: Implement** — match on `new URL(url, "http://x").pathname.endsWith("/data-submission")` and method `POST` (from `init.method` or `Request.method`, case-insensitive).
- [ ] **Step 4: Run** same command → PASS.
- [ ] **Step 5: Wire up** in `index.tsx`: `if (import.meta.env.VITE_STANDALONE === "true") window.fetch = wrapFetchForPreview(window.fetch.bind(window))` before `root.render`.

### Task 2: Preview banner

**Files:**
- Create: `packages/data-collector/src/preview/preview_banner.tsx`
- Modify: `packages/data-collector/src/App.tsx` (render `<PreviewBanner />` above `ScriptHostComponent` when `isPreviewBuild`)

**Interfaces:**
- Produces: `export function PreviewBanner(): JSX.Element` — no props.

- [ ] **Step 1: Implement** a thin full-width amber bar (Tailwind), wraps on narrow screens, copy: "**Test version** — for trying out only. Nothing you upload is sent or stored. The real study runs on Next." plus a "← choose another platform" link to `../`.
- [ ] **Step 2: Verify** `pnpm --filter @eyra/data-collector typecheck` (or `pnpm typecheck:js`) passes and `pnpm test:js` stays green.

### Task 3: Landing page template + renderer

**Files:**
- Create: `scripts/preview/index.html` (template, `<!-- PLATFORM_CARDS -->` placeholder)
- Create: `scripts/preview/render-index.mjs` — `node scripts/preview/render-index.mjs <outFile> <platform...>`

**Interfaces:**
- Produces: CLI writing `<outFile>` from the template with one `<a class="card" href="./<platform>/">` per platform; descriptions for `x` ("X (Twitter): username, account creation date, your posts") and `tiktok` ("TikTok: watch/share/comment activity, posts, interests, settings, login sessions"); unknown platform → name only. Display names `X` and `TikTok`.

- [ ] **Step 1: Write template** — sections in order: big TEST notice (what this is, real study on Next, nothing sent/stored, preview is in Dutch); platform cards; "See how it looks on a phone": Chrome/Edge `Cmd+Option+I` / `F12`, then `Cmd+Shift+M` / `Ctrl+Shift+M`; Firefox `Cmd+Option+M` / `Ctrl+Shift+M`; Safari: Settings → Advanced → "Show features for web developers", then `Cmd+Option+R`; or open this link on your phone. Responsive at 375px, light/dark via `prefers-color-scheme`.
- [ ] **Step 2: Implement renderer.**
- [ ] **Step 3: Verify** `node scripts/preview/render-index.mjs $SCRATCH/index.html tiktok x foo` → file contains `href="./x/"`, `href="./tiktok/"`, `href="./foo/"`, no `PLATFORM_CARDS` left.

### Task 4: Shared build script, workflow, cleanup, docs, end-to-end check

**Files:**
- Create: `scripts/preview/build.sh [outDir=preview]` — the workflow's platform discovery + per-platform `VITE_STANDALONE=true pnpm run build` loop + `render-index.mjs`; builds the wheel first.
- Modify: `package.json` — `"preview:pages": "bash scripts/preview/build.sh && python3 -m http.server 8000 --directory preview"`; add `preview/` to `.gitignore`.
- Modify: `.github/workflows/preview-all-platforms.yml` (replace the build step body with `bash scripts/preview/build.sh preview`)
- Delete: `.github/workflows/gh-pages.yml`
- Modify: `README.md` — new "Try-out site (GitHub Pages)" section: what it is; push to `master` triggers it; one-time setup: create repo, `git remote add origin …`, push, Settings → Pages → Deploy from branch `gh-pages-preview` / root; URL `https://<owner>.github.io/<repo>/`.

- [ ] **Step 1: Edit workflow, delete gh-pages.yml, write README section.**
- [ ] **Step 2: Local end-to-end** — replicate the workflow's build loop for `tiktok` and `x` into `$SCRATCH/preview/<repo>/`, render index, serve `$SCRATCH/preview` with `python3 -m http.server`, and with Playwright (chromium, plus a 375px viewport) check: index shows the TEST notice and both cards; `x/` and `tiktok/` load with the banner visible; in a page, `await fetch('/data-submission', {method:'POST', body:'{}'})` returns status 200 (python's server would answer 501 without the stub).
- [ ] **Step 3: Full suite** `pnpm test` → all green.
