import { readFileSync } from "fs";
import { join } from "path";
import { runExtraction, runExtractionAsync, extractTable, extractUsername, windowStart, hasEligibleData } from "./extract";
import { openExport } from "./archive";
import { TABLES, label } from "./config";
import type { Export } from "./archive";

function jsonExport(data: unknown): Export { return { kind: "json", data }; }
function txtExport(language: "en" | "nl", files: { [k: string]: string }): Export { return { kind: "txt", language, files }; }
function counter() { const errors: { [k: string]: number } = {}; return { errors, add: (k: string) => { errors[k] = (errors[k] || 0) + 1; } }; }

test("posts from JSON combine deleted posts and reposts in export order, Amsterdam time; own posts are left out", () => {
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
    ["2024-11-28 08:28:28", "Recently deleted post", "", "https://b", "", ""],
    ["2024-11-29 08:28:28", "Repost", "", "https://c", "", ""],
  ]);
});

// The TXT layouts below follow the English and Dutch exports of 2026-11 (values synthetic).
test("reposts from an English and a Dutch TXT export; own posts are left out", () => {
  const want = [
    ["2026-11-07 10:42:13", "Repost", "", "https://r/1", "", ""],
  ];
  const en = txtExport("en", {
    "Posts.txt": "Date: 2026-10-15 08:37:49 UTC\nLink: https://p/1\nLike(s): 1\nWho can view: Everyone\nTitle: N/A\n\n",
    "Recently Deleted Posts.txt": "You have no data in this section\n",
    "Reposts.txt": "Creation Time: 2026-11-07 09:42:13 UTC\nLink: https://r/1\n\n\n",
  });
  const nl = txtExport("nl", {
    "Berichten.txt": "Datum: 2026-10-15 08:37:49 UTC\nLink: https://p/1\nLike(s): 1\nWie kan dit bekijken: Everyone\nTitel: N/A\n\n",
    "Onlangs verwijderde berichten.txt": "Er staan geen gegevens in dit gedeelte\n",
    "Herplaatsingen.txt": "Aanmaaktijd: 2026-11-07 09:42:13 UTC\nLink: https://r/1\n\n\n",
  });
  expect(extractTable("tiktok_posts", en, counter()).rows).toEqual(want);
  expect(extractTable("tiktok_posts", nl, counter()).rows).toEqual(want);
});

test("login history, block list and favorite hashtags from TXT exports", () => {
  const en = txtExport("en", {
    "Login History.txt": "Date: 2026-05-24 20:03:05 UTC\nIP: 203.0.113.7\nDevice Model: iPhone14,6\nDevice System: iOS 18.0.1\nNetwork Type: 5g\nCarrier: \n\n",
    "Block List.txt": "Date: 2026-01-02 10:00:00 UTC\nUsername: blocked_one\n\n",
    "Favourite Hashtags.txt": "Date: 2026-01-02 10:00:00 UTC\nLink: https://h/fyp\n\n",
  });
  const nl = txtExport("nl", {
    "Inloggeschiedenis.txt": "Datum: 2026-05-24 20:03:05 UTC\nIP: 203.0.113.7\nApparaatmodel: iPhone14,6\nApparaatsysteem: iOS 18.0.1\nNetwerktype: 5g\nProvider: \n\n",
    "Blokkeringslijst.txt": "Datum: 2026-01-02 10:00:00 UTC\nGebruikersnaam: blocked_one\n\n",
    "Favoriete hashtags.txt": "Datum: 2026-01-02 10:00:00 UTC\nLink: https://h/fyp\n\n",
  });
  for (const exp of [en, nl]) {
    const login = extractTable("tiktok_login_history", exp, counter());
    expect(login.rows).toEqual([["2026-05-24 22:03:05"]]);
    expect(JSON.stringify(login.rows)).not.toContain("203.0.113.7");
    expect(extractTable("tiktok_block_list", exp, counter()).rows).toEqual([["2026-01-02 11:00:00", "blocked_one"]]);
    expect(extractTable("tiktok_favorite_hashtags", exp, counter()).rows).toEqual([["2026-01-02 11:00:00", "https://h/fyp"]]);
  }
});

const EN_SETTINGS = "Private Account: Disabled\n\nContent Preferences\nVideo Languages Preferences: []\nInterests: Comedy|Music\n" +
  "Keyword filters for videos in For You feed: [Gore]\n\nFamily Pairing account type: N/A\n\n" +
  "Daily screen time: On\nDaily screen time limit: 120\nSleep hours: N/A\nSleep hours duration: N/A\nWeekly screen time updates: Off\n";
const NL_SETTINGS = "Privéaccount: Disabled\n\nContentvoorkeuren\nVoorkeuren voor videotalen: []\nInteresses: Comedy|Music\n" +
  "Trefwoordfilters voor video's in de 'Voor jou'-feed: [Gore]\n\nAccounttype Gezinskoppeling: N/A\n\n" +
  "Dagelijkse schermtijd: On\nLimiet dagelijkse schermtijd: 120\nSlaapuren: N/A\nDuur slaapuren: N/A\nWekelijkse schermtijdupdates: Off\n";
const SCREEN_TIME_ROWS = [
  ["Daily screen time", "On"], ["Daily screen time limit", "120"], ["Sleep hours", ""],
  ["Sleep hours duration", ""], ["Weekly screen time updates", "Off"],
];

test("settings read the same from English and Dutch TXT, under English names", () => {
  for (const exp of [txtExport("en", { "Settings.txt": EN_SETTINGS }), txtExport("nl", { "Instellingen.txt": NL_SETTINGS })]) {
    expect(extractTable("tiktok_content_preferences", exp, counter()).rows).toEqual([
      ["Content preferences", "Video Languages Preferences", ""],
      ["Content preferences", "Keyword filters for videos in For You feed", "Gore"],
      ["Interests", "", "Comedy"],
      ["Interests", "", "Music"],
    ]);
    expect(extractTable("tiktok_screen_time", exp, counter()).rows).toEqual(SCREEN_TIME_ROWS);
  }
});

test("a JSON ScreenTime record list gives one row per setting under the TXT names", () => {
  const exp = jsonExport({ "Profile And Settings": { Settings: { SettingsMap: {
    Interests: "Comedy|Music",
    ScreenTime: [{ DailyScreenTimeLimit: "120", DailyScreenTimeToggleStatus: "On", SleepHoursDuration: "N/A",
      SleepHoursToggleStatus: "N/A", WeeklyScreenTimeUpdatesToggleStatus: "Off" }],
  } } } });
  expect(extractTable("tiktok_screen_time", exp, counter()).rows).toEqual(SCREEN_TIME_ROWS);
  expect(extractTable("tiktok_content_preferences", exp, counter()).rows).toEqual([["Interests", "", "Comedy"], ["Interests", "", "Music"]]);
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

test("login history carries only the date", () => {
  const exp = jsonExport({ "Your Activity": { "Login History": { LoginHistoryList: [
    { Date: "2024-01-01 00:00:00", IP: "203.0.113.7", DeviceModel: "iPhone", DeviceSystem: "iOS", NetworkType: "Wi-Fi", Carrier: "KPN" },
  ] } } });
  const t = extractTable("tiktok_login_history", exp, counter());
  expect(t.columns).toEqual(["Date"]);
  expect(t.rows).toEqual([["2024-01-01 01:00:00"]]);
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
    Post: { "Recently Deleted Posts": { PostList: [{ Date: "2024-01-01 00:00:00", Title: "hi alice, mail a@b.io", Link: "https://x" }] } },
  });
  const r = runExtraction(exp);
  const posts = r.tables.filter((t) => t.id === "tiktok_posts")[0];
  expect(posts.rows).toEqual([["2024-01-01 01:00:00", "Recently deleted post", "hi [user], mail [email]", "https://x", "", ""]]);
});

test("favorite sounds and followers from JSON", () => {
  const exp = jsonExport({
    "Likes and Favorites": { "Favorite Sounds": { FavoriteSoundList: [{ Date: "2026-10-15 08:36:03", Link: "https://s/1" }] } },
    "Profile And Settings": { Follower: { App: 1, FansList: [{ Date: "2026-10-14 10:28:51", UserName: "fan_one" }] } },
  });
  expect(extractTable("tiktok_favorite_sounds", exp, counter()).rows).toEqual([["2026-10-15 10:36:03", "https://s/1"]]);
  expect(extractTable("tiktok_followers", exp, counter()).rows).toEqual([["2026-10-14 12:28:51", "fan_one"]]);
});

test("windowStart is 60 days back, in Amsterdam time", () => {
  expect(windowStart(new Date("2026-12-15T12:00:00Z"))).toBe("2026-10-16 14:00:00");
  expect(windowStart(new Date("2026-07-01T00:00:00Z"))).toBe("2026-05-02 02:00:00");
});

test("with a window, dated rows before it, empty and unparsed dates go; undated tables stay", () => {
  const exp = jsonExport({
    "Profile And Settings": { "Profile Info": { ProfileMap: { userName: "alice" } } },
    "Your Activity": {
      "Watch History": { VideoList: [
        { Date: "2026-10-01 00:00:00", Link: "old" }, { Date: "2026-11-01 00:00:00", Link: "new" },
        { Date: "", Link: "none" }, { Date: "not a date", Link: "bad" },
      ] },
      Searches: { SearchList: [{ Date: "2026-01-01 00:00:00", SearchTerm: "old" }] },
    },
  });
  const r = runExtraction(exp, "2026-10-15 14:00:00");
  const filled = r.tables.filter((t) => t.rows.length > 0);
  expect(filled.map((t) => t.id)).toEqual(["tiktok_username", "tiktok_watch_history"]);
  expect(filled[1].rows).toEqual([["2026-11-01 01:00:00", "new"]]);
  expect(hasEligibleData(r)).toBe(true);
  // Every table stays; an empty one says why.
  expect(r.tables.map((t) => t.id)).toEqual(TABLES.map((t) => t.id));
  const why = (ex: typeof r, id: string) => ex.tables.filter((t) => t.id === id)[0].empty;
  expect(why(r, "tiktok_searches")).toBe("no_recent");
  expect(why(r, "tiktok_favorite_sounds")).toBe("missing");
  expect(why(r, "tiktok_activity_summary")).toBe("missing");
  expect(why(r, "tiktok_watch_history")).toBeUndefined();
  // Without a window nothing is too old.
  expect(why(runExtraction(exp), "tiktok_searches")).toBeUndefined();
  // Only undated tables left: nothing eligible.
  const old = runExtraction(exp, "2027-01-01 00:00:00");
  expect(old.tables.filter((t) => t.rows.length > 0).map((t) => t.id)).toEqual(["tiktok_username"]);
  expect(hasEligibleData(old)).toBe(false);
});

test("runExtraction keeps empty tables, marked missing, in config order", () => {
  const exp = jsonExport({
    "Likes and Favorites": { "Favorite Hashtags": { FavoriteHashtagList: [{ Date: "2024-01-01 00:00:00", Link: "l" }] } },
    "Profile And Settings": { "Block List": { BlockList: [{ Date: "2024-01-01 00:00:00", UserName: "u" }] } },
  });
  const r = runExtraction(exp);
  expect(r.tables.map((t) => t.id)).toEqual(TABLES.map((t) => t.id));
  expect(r.tables.filter((t) => t.rows.length > 0).map((t) => t.id)).toEqual(["tiktok_favorite_hashtags", "tiktok_block_list"]);
  expect(r.tables.filter((t) => t.id === "tiktok_posts")[0].empty).toBe("missing");
});

test("a dropped section is ignored, not extracted", () => {
  const exp = jsonExport({ "Your Activity": { "Ads Visit History": { AdsVisitHistoryList: [{ CreateTime: "2024-01-01 00:00:00", AdTitle: "q" }] } } });
  expect(runExtraction(exp).tables.every((t) => t.rows.length === 0 && t.empty === "missing")).toBe(true);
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

// The documentation_tiktok.txt tables (ADR-0042), on records shaped like the real exports.
const DOC_JSON = {
  "Profile And Settings": {
    "Profile Info": { ProfileMap: { userName: "synth_user" } },
    Following: { App: 1, IsFastLane: false, Following: [{ Date: "2024-01-01 00:00:00", UserName: "creator_a" }] },
  },
  "Likes and Favorites": {
    "Favorite Videos": { App: 1, FavoriteVideoList: [{ Date: "2024-01-02 00:00:00", Link: "https://f/1" }] },
    "Like List": { App: 1, ItemFavoriteList: [{ date: "2024-01-03 00:00:00", link: "https://l/1" }] },
  },
  "Your Activity": {
    "Watch History": { VideoList: [{ Date: "2024-07-01 12:00:00", Link: "https://w/1", Title: "never read" }] },
    Hashtag: { HashtagList: [{ HashtagName: "fyp", HashtagLink: "https://h/fyp" }] },
    Searches: { SearchList: [{ Date: "2024-01-04 00:00:00", SearchTerm: "SYNTH_USER mail me@example.com" }] },
    "Share History": { ShareHistoryList: [{ Date: "2024-01-05 00:00:00", SharedContent: "share_video", Link: "https://s/1", Method: "chat" }] },
  },
  Comment: { Comments: { App: 1, CommentsList: [
    { date: "2024-01-06 00:00:00", comment: "hi synth_user, a.b@c.de", photo: "N/A", video: "N/A", sticker: "N/A", originalPostUrl: "", "original post link": "https://c/1" },
  ] } },
};

function table(exp: Export, id: string) {
  return runExtraction(exp).tables.filter((t) => t.id === id)[0];
}

test("documentation tables from JSON", () => {
  const exp = jsonExport(DOC_JSON);
  expect(table(exp, "tiktok_watch_history").rows).toEqual([["2024-07-01 14:00:00", "https://w/1"]]);
  expect(table(exp, "tiktok_favorite_videos").rows).toEqual([["2024-01-02 01:00:00", "https://f/1"]]);
  expect(table(exp, "tiktok_following").rows).toEqual([["2024-01-01 01:00:00", "creator_a"]]);
  expect(table(exp, "tiktok_hashtags").rows).toEqual([["fyp", "https://h/fyp"]]);
  expect(table(exp, "tiktok_like_list").rows).toEqual([["2024-01-03 01:00:00", "https://l/1"]]);
  expect(table(exp, "tiktok_share_history").rows).toEqual([["2024-01-05 01:00:00", "share_video", "https://s/1", "chat"]]);
});

test("comments and searches redact email addresses and the participant's own username", () => {
  const exp = jsonExport(DOC_JSON);
  expect(table(exp, "tiktok_searches").rows).toEqual([["2024-01-04 01:00:00", "[user] mail [email]"]]);
  expect(table(exp, "tiktok_comments").rows).toEqual([["2024-01-06 01:00:00", "hi [user], [email]", "", "https://c/1"]]);
});

test("documentation tables from an English TXT export", () => {
  const exp = txtExport("en", {
    "Watch History.txt": "Date: 2024-01-01 00:00:00 UTC\nLink: https://w/1\n\nDate: 2024-01-02 00:00:00 UTC\nLink: https://w/2\n",
    "Favourite Videos.txt": "Date: 2024-01-02 00:00:00 UTC\nLink: https://f/1\n",
    "Following.txt": "Date: 2024-01-01 00:00:00 UTC\nUsername: creator_a\n",
    "Hashtag.txt": "Hashtag Name: fyp\nHashtag Link: https://h/fyp\n",
    "Like List.txt": "Date: 2024-01-03 00:00:00 UTC\nLink: https://l/1\n",
    "Searches.txt": "Date: 2024-01-04 00:00:00 UTC\nSearch Term: cats\n",
    "Share History.txt": "Date: 2024-01-05 00:00:00 UTC\nShared Content: share_profile\nLink: \nMethod: chat\n",
    "Comments.txt": "Date: 2024-01-06 00:00:00 UTC\nComment: nice\nSticker: N/A\nOriginal Post Link: https://c/1\n\nDate: 2024-01-07 00:00:00 UTC\nSticker: https://st/1\nOriginal Post Link: https://c/2\n",
  });
  expect(table(exp, "tiktok_watch_history").rows.length).toBe(2);
  expect(table(exp, "tiktok_favorite_videos").rows).toEqual([["2024-01-02 01:00:00", "https://f/1"]]);
  expect(table(exp, "tiktok_following").rows).toEqual([["2024-01-01 01:00:00", "creator_a"]]);
  expect(table(exp, "tiktok_hashtags").rows).toEqual([["fyp", "https://h/fyp"]]);
  expect(table(exp, "tiktok_like_list").rows).toEqual([["2024-01-03 01:00:00", "https://l/1"]]);
  expect(table(exp, "tiktok_searches").rows).toEqual([["2024-01-04 01:00:00", "cats"]]);
  expect(table(exp, "tiktok_share_history").rows).toEqual([["2024-01-05 01:00:00", "share_profile", "", "chat"]]);
  expect(table(exp, "tiktok_comments").rows).toEqual([
    ["2024-01-06 01:00:00", "nice", "", "https://c/1"],
    ["2024-01-07 01:00:00", "", "", "https://c/2"],
  ]);
});

test("documentation tables from a Dutch TXT export", () => {
  const exp = txtExport("nl", {
    "Kijkgeschiedenis.txt": "Datum: 2024-01-01 00:00:00 UTC\nLink: https://w/1\n",
    "Favoriete video's.txt": "Datum: 2024-01-02 00:00:00 UTC\nLink: https://f/1\n",
    "Volgend.txt": "Datum: 2024-01-01 00:00:00 UTC\nGebruikersnaam: creator_a\n",
    "Hashtag.txt": "Naam hashtag: fyp\nLink hashtag: https://h/fyp\n",
    "Likelijst.txt": "Datum: 2024-01-03 00:00:00 UTC\nLink: https://l/1\n",
    "Zoekopdrachten.txt": "Datum: 2024-01-04 00:00:00 UTC\nZoekterm: katten\n",
    "Geschiedenis delen.txt": "Datum: 2024-01-05 00:00:00 UTC\nGedeelde content: share_video\nLink: https://s/1\nMethode: more\n",
    "Reacties.txt": "Datum: 2024-01-06 00:00:00 UTC\nReactie: mooi\nSticker: N/A\nLink naar origineel bericht: https://c/1\n",
  });
  expect(table(exp, "tiktok_watch_history").rows).toEqual([["2024-01-01 01:00:00", "https://w/1"]]);
  expect(table(exp, "tiktok_favorite_videos").rows).toEqual([["2024-01-02 01:00:00", "https://f/1"]]);
  expect(table(exp, "tiktok_following").rows).toEqual([["2024-01-01 01:00:00", "creator_a"]]);
  expect(table(exp, "tiktok_hashtags").rows).toEqual([["fyp", "https://h/fyp"]]);
  expect(table(exp, "tiktok_like_list").rows).toEqual([["2024-01-03 01:00:00", "https://l/1"]]);
  expect(table(exp, "tiktok_searches").rows).toEqual([["2024-01-04 01:00:00", "katten"]]);
  expect(table(exp, "tiktok_share_history").rows).toEqual([["2024-01-05 01:00:00", "share_video", "https://s/1", "more"]]);
  expect(table(exp, "tiktok_comments").rows).toEqual([["2024-01-06 01:00:00", "mooi", "", "https://c/1"]]);
});

test("empty documentation sections give an empty table marked missing", () => {
  const exp = txtExport("nl", { "Hashtag.txt": "Dit gedeelte bevat geen gegevens\n", "Reacties.txt": "" });
  expect(runExtraction(exp).tables.every((t) => t.rows.length === 0 && t.empty === "missing")).toBe(true);
});
