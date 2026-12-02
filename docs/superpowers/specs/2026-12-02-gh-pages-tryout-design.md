# GitHub Pages try-out site — design

Date: 2026-12-02. Status: approved.

## Intent

Researchers get one GitHub Pages link where they pick X or TikTok and click through the
donation flow. Researchers misread such links easily, so every page must say plainly that
this is a **test / try-out** site: the real study runs on Next, and nothing uploaded here
is sent or stored. They should also learn how to see the phone layout in their browser.

## Goals

- Landing page with a prominent TEST notice, one card per study platform (X, TikTok) with
  a line on what each extracts, and a "see it on a phone" section with the device-mode
  hotkeys per browser (Chrome/Edge, Firefox, Safari) plus "open the link on your phone".
- A thin banner on every screen of the task in preview builds: test version, nothing is
  sent, the real study runs on Next.
- The donate step succeeds in the preview without any network request.
- Short README section: create the GitHub repo, push, point Pages at `gh-pages-preview`.

## Non-goals

- The phone-only `packages/mobile-tiktok` app is not published (researcher chose
  instructions-only for mobile).
- No change to production (Next) builds or local dev behaviour.

## Anti-goals

- Anything that could make a researcher think this is the live study or that data is
  collected.
- Any POST of participant data off the machine from the preview.

## Constraints

- ADR-0002: no study-specific edits in `packages/feldspar` — `FakeBridge` stays as is.
- ADR-0006/0036: the donate still resolves through `FakeBridge` with a real
  `ResponseSystemDonate`; no change to the router path.
- Preview builds are already marked by `VITE_STANDALONE=true` (`App.tsx`, `isPreviewBuild`).
- Preview locale stays Dutch (existing behaviour; researcher did not ask to change it).

## Approaches (donation step)

1. **Stub `fetch` for `POST /data-submission` in data-collector, preview builds only**
   — chosen. Contained in the study UI package; `FakeBridge` gets a 200 and returns a
   success `ResponseSystemDonate`, so the flow is exercised exactly as in dev.
2. Make the `FakeBridge` endpoint configurable — touches feldspar (ADR-0002), rejected.
3. Service worker answering the POST — first load isn't controlled, more moving parts;
   rejected.

## Design

- `scripts/preview/index.html`: the landing page as a real file with a
  `<!-- PLATFORM_CARDS -->` placeholder; the workflow fills cards for each discovered
  platform (descriptions for `x` and `tiktok`, generic fallback otherwise).
- `preview-all-platforms.yml`: use the template instead of the heredoc HTML.
- Remove `gh-pages.yml` (unplatformed build to a second branch; would fail/confuse).
- data-collector: a `PreviewBanner` component rendered above `ScriptHostComponent` when
  `isPreviewBuild`, and a preview-only `fetch` shim for `/data-submission` installed in
  `index.tsx`/`App.tsx` before the app mounts. Tested with vitest.

## Left to the builder

Exact copy, styling (match feldspar's look: plain, readable), file/test names.
