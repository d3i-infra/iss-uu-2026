import { test, expect, Page, FrameLocator } from "@playwright/test";
import { existsSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const FIX = join(__dirname, "..", "fixtures", "generated");
// Real-export-shaped, git-ignored (ADR-0041/ADR-0014): present only on a
// machine someone dropped it on, never in a fresh clone or CI.
const LARGE_TXT = join(__dirname, "..", "fixtures", "ddp", "large_json_en.zip");

interface HostState { donations: { key: string; json_string: string }[]; logs: string[]; exits: { code: number; info: string }[]; initialized: boolean; inits: number }

async function hostState(page: Page): Promise<HostState> {
  return page.evaluate(() => (window as unknown as { __host: HostState }).__host);
}

// The app renders its last screen and only then posts the exit, which reaches
// the top page as a port message a turn later. Waiting on the heading alone can
// therefore read __host before the exit has landed.
async function waitForExit(page: Page): Promise<void> {
  await page.waitForFunction(() => (window as unknown as { __host: HostState }).__host.exits.length > 0);
}

// The app keeps only the last 60 days of TikTok data, counted from today.
// Pinning today keeps the synthetic fixtures' fixed dates in or out of that
// window for good: from 2026-05-01 it starts 2026-03-02, which keeps the 2026
// rows and drops the 2025 and 2024 ones.
const TODAY = new Date("2026-05-01T00:00:00Z");

// The app defaults to Dutch; these flows read English unless a test asks for
// a locale itself.
async function open(page: Page, query = ""): Promise<FrameLocator> {
  await page.clock.setFixedTime(TODAY);
  const q = query.indexOf("locale=") >= 0 ? query : (query ? query + "&" : "?") + "locale=en";
  await page.goto("/fake-host.html" + q);
  const app = page.frameLocator("#app");
  await expect(page.locator("#state")).toHaveText("initialized");
  // The fake host (like mono) keeps the iframe hidden for a beat after
  // "initialized", so every flow below has to wait for it to show before it
  // can interact with anything inside.
  await expect(page.locator("#app")).toBeVisible();
  return app;
}

async function pick(_page: Page, app: FrameLocator, zip: string): Promise<void> {
  const input = app.locator("input[type=file]");
  await input.setInputFiles(join(FIX, zip));
}

// fake-host.html (like the real host) sets the iframe's height directly from
// the "resize" message, so it is readable straight off the element.
async function iframeHeightPx(page: Page): Promise<number> {
  return page.evaluate(() => {
    const el = document.getElementById("app") as HTMLIFrameElement;
    return parseInt(el.style.height || "0", 10);
  });
}

test("donate after removing one row", async ({ page }) => {
  const app = await open(page, "?locale=nl");
  await pick(page, app, "json_en.zip");
  await expect(app.locator("h1")).toHaveText("Je TikTok-gegevens");
  // The first table is the one-row username; work on the activity summary.
  await expect(app.locator("[data-role=table-select] option").nth(1)).toContainText("rijen)");
  await app.locator("[data-role=table-select]").selectOption("1");
  // Tick one row and remove the selection: no confirm dialog on this path.
  // The input itself is visually hidden (iOS 12's own checkbox rendering is
  // too faint to notice); a participant taps the drawn .mt-box, which the
  // wrapping label forwards to the input exactly as a real device does.
  await app.locator(".mt-row").first().locator(".mt-box").click();
  await app.locator("[data-action=remove-selected]").click();
  // Undo now lives on the summary line, beside the deleted count.
  await expect(app.locator("[data-role=deleted]")).toContainText("verwijderd");
  await expect(app.locator("[data-action=undo]")).toBeVisible();
  await expect(app.locator("[data-action=remove-selected]")).toHaveCount(0);
  await app.locator("[data-action=proceed]").click();
  await expect(app.locator("h1")).toHaveText("Klaar om te delen?");
  await app.locator("[data-action=donate]").click();
  await expect(app.locator("h1")).toHaveText("Bedankt");
  await waitForExit(page);
  const h = await hostState(page);
  expect(h.exits).toEqual([{ code: 0, info: "completed" }]);
  expect(h.donations).toHaveLength(1);
  expect(h.donations[0].key).toMatch(/^\d+-tiktok$/);
  const payload = JSON.parse(h.donations[0].json_string) as { [k: string]: unknown }[];
  const summary = payload.filter((t) => "tiktok_activity_summary" in t)[0];
  expect(summary["deleted row count"]).toBe("1");
  expect(h.logs.slice(0, 4)).toEqual(["file_selected", "archive_read", "extracted", "review_shown"]);
});

test("the step buttons and the dropdown walk the tables together", async ({ page }) => {
  const app = await open(page);
  await pick(page, app, "json_en.zip");
  await expect(app.locator("[data-role=table-select]")).toHaveValue("0");
  const total = await app.locator("[data-role=table-select] option").count();
  await expect(app.locator("[data-role=table-position]")).toHaveText("1 of " + total);
  await expect(app.locator("[data-action=prev-table]")).toBeDisabled();
  await app.locator("[data-action=next-table]").click();
  await expect(app.locator("[data-role=table-select]")).toHaveValue("1");
  await expect(app.locator("[data-role=table-position]")).toHaveText("2 of " + total);
  await app.locator("[data-role=table-select]").selectOption({ index: total - 1 });
  await expect(app.locator("[data-role=table-position]")).toHaveText(total + " of " + total);
  await expect(app.locator("[data-action=next-table]")).toBeDisabled();
  await app.locator("[data-action=prev-table]").click();
  await expect(app.locator("[data-role=table-select]")).toHaveValue(String(total - 2));
});

test("search, select all, Delete and Undo", async ({ page }) => {
  const app = await open(page);
  await pick(page, app, "json_en.zip");
  const select = app.locator("[data-role=table-select]");
  const watchValue = await select.locator("option", { hasText: "Activity sessions" }).first().getAttribute("value");
  await select.selectOption(watchValue as string);
  await expect(app.locator("[data-role=page-label]")).toHaveText("1/1");
  const before = await app.locator(".mt-row").count();
  // A search that narrows, so the summary line's "2 / 6 rows" is the signal
  // that the debounced query has landed. Ticking select-all before it does
  // would be thrown away by it: a new search clears the selection on purpose.
  await app.locator("input[type=search]").fill("2026-10-25");
  await expect(app.locator("[data-role=summary]")).toContainText("2 / 4 rows");
  // The header tick box covers exactly the search result, and nothing else.
  await app.locator("thead .mt-box").click();
  await expect(app.locator("[data-action=remove-selected]")).toHaveText("Delete 2");
  await app.locator("[data-action=remove-selected]").click();
  await expect(app.locator("[data-role=rows] tbody td")).toHaveText("no data");
  await expect(app.locator("[data-role=deleted]")).toContainText("2 deleted");
  // Undo belongs to this table: a table with nothing deleted offers none.
  // Activity sessions is the last table, so step back and forward again.
  await app.locator("[data-action=prev-table]").click();
  await expect(app.locator("[data-action=undo]")).toHaveCount(0);
  await app.locator("[data-action=next-table]").click();
  await app.locator("[data-action=undo]").click();
  await expect(app.locator("[data-role=summary]")).toContainText("2 / 4 rows");
  // Clearing the search brings every row back on screen.
  await app.locator("input[type=search]").fill("");
  await expect(app.locator(".mt-row")).toHaveCount(before);
});

test("the activity-sessions figure is shown and follows a deletion", async ({ page }) => {
  const app = await open(page);
  await pick(page, app, "json_en.zip");
  const select = app.locator("[data-role=table-select]");
  const watchValue = await select.locator("option", { hasText: "Activity sessions" }).first().getAttribute("value");
  await select.selectOption(watchValue as string);
  const figure = app.locator("[data-role=figure]");
  await expect(figure).toBeVisible();
  await expect(figure.locator("h3")).toHaveText("Sessions over time");
  const barsBefore = await figure.locator("rect.mt-bar").count();
  expect(barsBefore).toBeGreaterThan(0);
  await app.locator("input[type=search]").fill("2026-10-25");
  await expect(app.locator("[data-role=summary]")).toContainText("2 / 4 rows");
  await app.locator("thead .mt-box").click();
  await app.locator("[data-action=remove-selected]").click();
  await app.locator("input[type=search]").fill("");
  // No search active after the deletion: activity sessions has one column (the
  // date), and updateSummary (screens.ts) prints "{kept} rows" plain, not
  // "x / y", once ts.matches is null again.
  await expect(app.locator("[data-role=summary]")).toContainText("1 columns, 2 rows");
  await expect(figure).toBeVisible();
});

test("decline records the literal", async ({ page }) => {
  const app = await open(page);
  await pick(page, app, "txt_en.zip");
  await app.locator("[data-action=proceed]").click();
  await app.locator("[data-action=decline]").click();
  await expect(app.locator("h1")).toHaveText("Thank you");
  await waitForExit(page);
  const h = await hostState(page);
  expect(h.donations[0].json_string).toBe('{"status": "data_submission declined"}');
  expect(h.exits[0].code).toBe(0);
});

test("not a TikTok zip offers retry, stop exits 4", async ({ page }) => {
  const app = await open(page);
  await app.locator("input[type=file]").setInputFiles({ name: "x.zip", mimeType: "application/zip", buffer: Buffer.from("PK not really") });
  await expect(app.locator("h1")).toHaveText("Something went wrong");
  await app.locator("[data-action=stop]").click();
  await expect(app.locator("h1")).toHaveText("Task not completed");
  await waitForExit(page);
  const h = await hostState(page);
  expect(h.exits).toEqual([{ code: 4, info: "upload_rejected" }]);
  expect(h.donations).toHaveLength(0);
});

test("a valid export with no eligible data explains why; continue donates the no-eligible record, exit 0", async ({ page }) => {
  const app = await open(page);
  await pick(page, app, "json_sparse.zip");
  await expect(app.locator("h1")).toHaveText("No recent TikTok data");
  await expect(app.locator("p").first()).toContainText("last 60 days");
  // Continue is the only way on: no report, no other file, no stop.
  await expect(app.locator("button")).toHaveCount(1);
  await expect(app.locator("input[type=file]")).toHaveCount(0);
  await app.locator("[data-action=continue-no-eligible]").click();
  await expect(app.locator("h1")).toHaveText("Thank you");
  await waitForExit(page);
  const h = await hostState(page);
  expect(h.donations).toEqual([{ key: expect.stringMatching(/-tiktok$/), json_string: '{"status": "no eligible data"}' }]);
  expect(h.exits).toEqual([{ code: 0, info: "completed" }]);
});

test("donation failure: retry then stop exits 3", async ({ page }) => {
  const app = await open(page, "?fail=1");
  await pick(page, app, "json_en.zip");
  await app.locator("[data-action=proceed]").click();
  await app.locator("[data-action=donate]").click();
  await expect(app.locator("h1")).toHaveText("Sending failed");
  await app.locator("[data-action=retry-donate]").click();
  await expect(app.locator("h1")).toHaveText("Sending failed");
  await app.locator("[data-action=stop]").click();
  await waitForExit(page);
  const h = await hostState(page);
  expect(h.donations).toHaveLength(2);
  expect(h.exits).toEqual([{ code: 3, info: "donation_failed" }]);
});

test("donation completes after a second live-init", async ({ page }) => {
  const app = await open(page);
  // The host builds a fresh MessageChannel on every `app-loaded`; a message
  // from the top page drives the fake host down exactly that path, so the app
  // has to follow the newest port or the donation reply never arrives.
  // The fake host, like the real one, may already have initialized twice by the
  // time the app is up (the iframe load event and `app-loaded` both build a
  // channel), so count from wherever startup left off.
  const before = await page.evaluate(() => (window as unknown as { __host: HostState }).__host.inits);
  await page.evaluate(() => window.postMessage({ action: "app-loaded" }, "*"));
  await page.waitForFunction((n) => (window as unknown as { __host: HostState }).__host.inits === n + 1, before);
  await pick(page, app, "json_en.zip");
  await app.locator("[data-action=proceed]").click();
  await app.locator("[data-action=donate]").click();
  await expect(app.locator("h1")).toHaveText("Thank you");
  await waitForExit(page);
  const h = await hostState(page);
  expect(h.inits).toBe(before + 1);
  expect(h.donations).toHaveLength(1);
  expect(h.exits).toEqual([{ code: 0, info: "completed" }]);
});

test("frame gets its real height once the host shows it", async ({ page }) => {
  const app = await open(page);
  // The intro screen has already rendered inside the (still-hiding-until-a-
  // beat-ago) frame; its content height is what the posted resize should
  // reflect once the host applies it.
  const introHeight = await app.locator("#app").evaluate((el) => el.getBoundingClientRect().height);
  await expect.poll(() => iframeHeightPx(page), { timeout: 2000 }).toBeGreaterThan(48);
  const h = await iframeHeightPx(page);
  expect(h).toBeGreaterThanOrEqual(Math.ceil(introHeight));
});

test("the iframe shrinks back after switching from a large table to a small one", async ({ page }) => {
  test.skip(!existsSync(LARGE_TXT), "needs a real export with 50+ rows locally at fixtures/ddp/large_json_en.zip (git-ignored, not present in a fresh clone or CI)");
  const app = await open(page);
  await app.locator("input[type=file]").setInputFiles(LARGE_TXT);
  await expect(app.locator("h1")).toHaveText("Your TikTok data");
  const select = app.locator("[data-role=table-select]");

  const watchValue = await select.locator("option", { hasText: "Activity sessions" }).first().getAttribute("value");
  await select.selectOption(watchValue as string);
  // The tables screen measures itself again on the next tick after paint
  // (screens.ts's follow-up afterRender), so wait for that resize to land
  // rather than a fixed sleep.
  await page.waitForFunction(() => {
    const el = document.getElementById("app") as HTMLIFrameElement;
    return parseInt(el.style.height || "0", 10) > 500;
  });
  const tall = await iframeHeightPx(page);

  const summaryValue = await select.locator("option", { hasText: "activity summary" }).first().getAttribute("value");
  await select.selectOption(summaryValue as string);
  await page.waitForFunction((was) => {
    const el = document.getElementById("app") as HTMLIFrameElement;
    const h = parseInt(el.style.height || "0", 10);
    return h > 0 && h < was;
  }, tall);
  const short = await iframeHeightPx(page);
  expect(short).toBeLessThan(tall);
});
