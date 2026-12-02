import { readFileSync } from "fs";
import { join } from "path";
import { runExtraction, runExtractionAsync, extractTable, extractUsername } from "./extract";
import { openExport } from "./archive";
import { TABLES, label } from "./config";
import type { Export } from "./archive";

function jsonExport(data: unknown): Export { return { kind: "json", data }; }
function txtExport(language: "en" | "nl", files: { [k: string]: string }): Export { return { kind: "txt", language, files }; }
function counter() { const errors: { [k: string]: number } = {}; return { errors, add: (k: string) => { errors[k] = (errors[k] || 0) + 1; } }; }

test("posts from JSON combine posts, deleted posts and reposts in export order, Amsterdam time", () => {
  const exp = jsonExport({
    Post: {
      Posts: { VideoList: [{ Date: "2024-11-27 07:28:28", Link: "https://a", Title: "t", Likes: 3, WhoCanView: "Everyone", Location: "x" }] },
      "Recently Deleted Posts": { PostList: [{ Date: "2024-11-28 07:28:28", Link: "https://b" }] },
    },
    "Your Activity": { Reposts: { RepostList: [{ Date: "2024-11-29 07:28:28", Link: "https://c" }] } },
  });
  const t = extractTable("tiktok_posts", exp, counter());
  expect(t.columns).toEqual(["Date", "Type", "Title", "Link", "Likes", "WhoCanView"]);
  expect(t.rows).toEqual([
    ["2024-11-27 08:28:28", "Post", "t", "https://a", "3", "Everyone"],
    ["2024-11-28 08:28:28", "Recently deleted post", "", "https://b", "", ""],
    ["2024-11-29 08:28:28", "Repost", "", "https://c", "", ""],
  ]);
});

test("posts are JSON-only: a TXT export yields none", () => {
  const exp = txtExport("en", { "Settings.txt": "Private Account: Off\n" });
  expect(extractTable("tiktok_posts", exp, counter()).rows).toEqual([]);
});

test("missing section is an empty table without error", () => {
  const c = counter();
  expect(extractTable("tiktok_login_history", jsonExport({}), c).rows).toEqual([]);
  expect(c.errors).toEqual({});
});

test("a non-record item is an error and an empty table", () => {
  const c = counter();
  const exp = jsonExport({ "Your Activity": { "Login History": { LoginHistoryList: ["oops"] } } });
  expect(extractTable("tiktok_login_history", exp, c).rows).toEqual([]);
  expect(Object.keys(c.errors).length).toBe(1);
});

test("login history never carries the IP address", () => {
  const exp = jsonExport({ "Your Activity": { "Login History": { LoginHistoryList: [
    { Date: "2024-01-01 00:00:00", IP: "203.0.113.7", DeviceModel: "iPhone", DeviceSystem: "iOS", NetworkType: "Wi-Fi", Carrier: "KPN" },
  ] } } });
  const t = extractTable("tiktok_login_history", exp, counter());
  expect(t.columns).toEqual(["Date", "DeviceModel", "DeviceSystem", "NetworkType", "Carrier"]);
  expect(JSON.stringify(t.rows)).not.toContain("203.0.113.7");
});

test("content preferences, interests and screen time come from SettingsMap wherever it sits", () => {
  const exp = jsonExport({ "App Settings": { Settings: { SettingsMap: {
    "Content Preferences": { "Keyword filters for videos in For You feed": ["cats", "dogs"] },
    Interests: ["Sports"],
    ScreenTime: { "Daily Screen Time": "Off" },
  } } } });
  expect(extractTable("tiktok_content_preferences", exp, counter()).rows).toEqual([
    ["Content preferences", "Keyword filters for videos in For You feed", "cats, dogs"],
    ["Interests", "", "Sports"],
  ]);
  expect(extractTable("tiktok_screen_time", exp, counter()).rows).toEqual([["Daily Screen Time", "Off"]]);
});

test("content preferences from an English Settings.txt", () => {
  const exp = txtExport("en", { "Settings.txt": "Private Account: Off\n\nContent Preferences:\nKeyword filters for videos in For You feed: [cats, dogs]\n" });
  expect(extractTable("tiktok_content_preferences", exp, counter()).rows).toEqual([
    ["Content preferences", "Keyword filters for videos in For You feed", "cats, dogs"],
  ]);
});

test("username table from JSON and from a Dutch TXT profile", () => {
  expect(extractTable("tiktok_username", jsonExport({ Profile: { "Profile Info": { ProfileMap: { userName: " alice " } } } }), counter()).rows).toEqual([["alice"]]);
  expect(extractTable("tiktok_username", txtExport("nl", { "Profielinformatie.txt": "Gebruikersnaam: dave\n" }), counter()).rows).toEqual([["dave"]]);
});

test("activity summary uses Dutch labels and priority keys", () => {
  const exp = jsonExport({ "Your Activity": { "Activity Summary": { ActivitySummaryMap: {
    videosWatchedToTheEndSinceAccountRegistration: 12, videosCommentedOnSinceAccountRegistration: "3",
  } } } });
  expect(extractTable("tiktok_activity_summary", exp, counter()).rows).toEqual([
    ["Video's die je helemaal hebt bekeken sinds je je account hebt gemaakt", "12"],
    ["Video's waarop je hebt gereageerd sinds je je account hebt gemaakt", "3"],
  ]);
});

test("activity summary labels are informal (je/jouw): the participants are sixteen", () => {
  const exp = jsonExport({ "Your Activity": { "Activity Summary": { ActivitySummaryMap: {
    videosWatchedToTheEndSinceAccountRegistration: 12,
    videosCommentedOnSinceAccountRegistration: 3,
    videosSharedSinceAccountRegistration: 4,
  } } } });
  const rows = extractTable("tiktok_activity_summary", exp, counter()).rows;
  expect(rows.length).toBe(3);
  const formal: string[] = [];
  for (const [metric] of rows) {
    if (/\b(u|uw|alstublieft)\b/i.test(metric)) formal.push(metric);
  }
  expect(formal).toEqual([]);
});

test("post captions redact emails and the username", () => {
  const exp = jsonExport({
    "Profile And Settings": { "Profile Info": { ProfileMap: { userName: "alice" } } },
    Post: { Posts: { VideoList: [{ Date: "2024-01-01 00:00:00", Title: "hi alice, mail a@b.io", Link: "https://x" }] } },
  });
  const r = runExtraction(exp);
  const posts = r.tables.filter((t) => t.id === "tiktok_posts")[0];
  expect(posts.rows).toEqual([["2024-01-01 01:00:00", "Post", "hi [user], mail [email]", "https://x", "", ""]]);
});

test("runExtraction drops empty tables and keeps config order", () => {
  const exp = jsonExport({
    "Likes and Favorites": { "Favorite Hashtags": { FavoriteHashtagList: [{ Date: "2024-01-01 00:00:00", Link: "l" }] } },
    "Profile And Settings": { "Block List": { BlockList: [{ Date: "2024-01-01 00:00:00", UserName: "u" }] } },
  });
  expect(runExtraction(exp).tables.map((t) => t.id)).toEqual(["tiktok_favorite_hashtags", "tiktok_block_list"]);
});

test("a dropped section is ignored, not extracted", () => {
  const exp = jsonExport({ "Your Activity": { Searches: { SearchList: [{ Date: "2024-01-01 00:00:00", SearchTerm: "q" }] } } });
  expect(runExtraction(exp).tables).toEqual([]);
});

test("username from JSON and from TXT profile", () => {
  expect(extractUsername(jsonExport({ "Profile And Settings": { "Profile Info": { ProfileMap: { userName: "alice" } } } }))).toBe("alice");
  expect(extractUsername(jsonExport({ Profile: { "Profile Information": { ProfileMap: { userName: "bob" } } } }))).toBe("bob");
  expect(extractUsername(txtExport("en", { "Profile Information.txt": "Username: carol\nNickname: C\n" }))).toBe("carol");
  expect(extractUsername(txtExport("nl", { "Profielinformatie.txt": "Gebruikersnaam: dave\n" }))).toBe("dave");
  expect(extractUsername(jsonExport({}))).toBeNull();
});

test("runExtractionAsync yields once between tables and matches the sync result", async () => {
  const exp = openExport(new Uint8Array(readFileSync(join(__dirname, "..", "fixtures", "generated", "json_en.zip"))));
  let yields = 0;
  const got = await runExtractionAsync(exp, () => { yields++; return Promise.resolve(); });
  expect(yields).toBe(TABLES.length - 1);
  const want = runExtraction(exp);
  expect(got.tables).toEqual(want.tables);
  expect(got.errors).toEqual(want.errors);
});

test("the posts config carries one over-time chart", () => {
  const wh = TABLES.filter((c) => c.id === "tiktok_posts")[0];
  const viz = wh.visualizations || [];
  expect(viz.length).toBe(1);
  expect(viz[0].type).toBe("area");
  expect(viz[0].group && viz[0].group.column).toBe("Date");
});

test("label returns the bare-string label as-is and falls back when undefined", () => {
  expect(label("Count", "fallback", "nl")).toBe("Count");
  expect(label(undefined, "fallback", "nl")).toBe("fallback");
});
