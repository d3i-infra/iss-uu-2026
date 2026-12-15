import type { Export, Language } from "./archive";
import { TABLES } from "./config";
import { get, getFirst, itemGet, isRecord, cellText } from "./lookup";
import type { Key } from "./lookup";
import { parseTikTokTxt, parseTxtRecords } from "./txt";
import { utcTimestampToDatetimeString, amsterdamOffsetMinutes } from "./timestamps";
import { redactText } from "./redact";

// empty: why a table has no rows, shown inside the table: "missing", not in
// the export at all; "no_recent", rows only from before the window.
export interface Table { id: string; columns: string[]; rows: string[][]; empty?: "missing" | "no_recent" }
export interface Extraction { tables: Table[]; errors: { [key: string]: number } }
export interface Counter { errors: { [key: string]: number }; add(key: string): void }

// Free text the participant wrote: email addresses and their own username are redacted.
const REDACTED_COLUMNS = ["Title", "Comment", "SearchTerm"];

type Items = unknown[];
type Source =
  | { kind: "json"; data: unknown }
  | { kind: "txt"; language: Language; files: { [basename: string]: string } };

function makeCounter(): Counter {
  const errors: { [key: string]: number } = {};
  return { errors, add: (k) => { errors[k] = (errors[k] || 0) + 1; } };
}

function itemDate(item: unknown, errors: Counter, ...keys: string[]): string {
  const v = itemGet(item, ...(keys.length ? keys : ["Date", "Datum"]));
  return utcTimestampToDatetimeString(v === null || v === undefined ? "" : v, errors);
}


// Python _txt_raw: the first file present among the export language's names.
function txtText(src: Source, nl: string[], en: string[]): string | null {
  if (src.kind !== "txt") return null;
  const names = src.language === "nl" ? nl : en;
  for (const name of names) if (src.files[name] !== undefined) return src.files[name];
  return null;
}

function txtMap(src: Source, nl: string[], en: string[]): unknown {
  const text = txtText(src, nl, en);
  return text === null ? null : parseTikTokTxt(text);
}

function txtRecords(src: Source, nl: string[], en: string[]): Items {
  const text = txtText(src, nl, en);
  return text === null ? [] : parseTxtRecords(text);
}

function listItems(v: unknown): Items | null {
  return Array.isArray(v) ? v : null;
}

// Wraps the per-table row building: any throw becomes a counted error and an
// empty table, as the Python try/except does.
function rowsOf(errors: Counter, build: () => unknown[][]): string[][] {
  try {
    return build().map((row) => row.map(cellText));
  } catch (e) {
    errors.add(e instanceof Error ? e.name : "Error");
    return [];
  }
}

type Extractor = (src: Source, errors: Counter) => { columns: string[]; rows: string[][] };

const ACTIVITY = ["Activity", "Your Activity"];

// Python _find_key: the value under key in the first record holding it, searching
// nested records depth-first and never descending into arrays.
function findKey(node: unknown, key: string): unknown {
  if (!isRecord(node)) return undefined;
  if (Object.prototype.hasOwnProperty.call(node, key)) return node[key];
  for (const k of Object.keys(node)) {
    const found = findKey(node[k], key);
    if (found !== undefined && found !== null) return found;
  }
  return undefined;
}

const NA = ["n/a", "n.v.t."];

function absent(v: unknown): boolean { return v === undefined || v === null; }

// Python truthiness, for the `x or None` / `if not x` guards the desktop uses.
function truthy(v: unknown): boolean {
  if (absent(v) || v === "" || v === 0 || v === false) return false;
  if (Array.isArray(v)) return v.length > 0;
  if (isRecord(v)) return Object.keys(v).length > 0;
  return true;
}

// Python _first_list: the node itself when an array, else a record's first array value.
function firstList(node: unknown): Items | null {
  if (Array.isArray(node)) return node;
  if (isRecord(node)) {
    for (const k of Object.keys(node)) if (Array.isArray(node[k])) return node[k] as Items;
  }
  return null;
}

// Python _cell: lists ", "-joined, records as "k: v" pairs, absence (N/A too) as "".
function pyCell(v: unknown): string {
  if (absent(v)) return "";
  if (typeof v === "string" && NA.indexOf(v.trim().toLowerCase()) >= 0) return "";
  if (Array.isArray(v)) return v.map(pyCell).join(", ");
  if (isRecord(v)) return Object.keys(v).map((k) => k + ": " + pyCell(v[k])).join("; ");
  if (v === true) return "True";
  if (v === false) return "False";
  return String(v);
}

// Python _settings_map: SettingsMap (JSON) or the parsed Settings.txt with the
// section headers' trailing colon dropped.
function settingsMap(src: Source): { [k: string]: unknown } {
  let settings: unknown;
  if (src.kind === "json") settings = findKey(src.data, "SettingsMap");
  else {
    const parsed = txtMap(src, ["Instellingen.txt"], ["Settings.txt"]);
    if (isRecord(parsed)) {
      const out: { [k: string]: unknown } = {};
      for (const k of Object.keys(parsed)) out[k.replace(/:+$/, "").trim()] = parsed[k];
      settings = out;
    }
  }
  return isRecord(settings) ? settings : {};
}

// Python CONTENT_PREFERENCE_NAMES / INTEREST_NAMES / SCREEN_TIME_NAMES: each
// setting's table name and the names it has in JSON, English and Dutch TXT.
// Listing order is the screen time table's row order.
type Names = [string, string[]][];
const CONTENT_PREFERENCE_NAMES: Names = [
  ["Video Languages Preferences", ["Video Languages Preferences", "Voorkeuren voor videotalen"]],
  ["Keyword filters for videos in For You feed", [
    "Keyword filters for videos in For You feed", "Trefwoordfilters voor video's in de 'Voor jou'-feed"]],
  ["Keyword filters for videos in Following feed", [
    "Keyword filters for videos in Following feed", "Trefwoordfilters voor video's in de 'Volgend'-feed"]],
];
const INTEREST_NAMES = ["Interests", "Interesses"];
const SCREEN_TIME_NAMES: Names = [
  ["Daily screen time", ["DailyScreenTimeToggleStatus", "Daily screen time", "Dagelijkse schermtijd"]],
  ["Daily screen time limit", ["DailyScreenTimeLimit", "Daily screen time limit", "Limiet dagelijkse schermtijd"]],
  ["Sleep hours", ["SleepHoursToggleStatus", "Sleep hours", "Slaapuren"]],
  ["Sleep hours duration", ["SleepHoursDuration", "Sleep hours duration", "Duur slaapuren"]],
  ["Weekly screen time updates", [
    "WeeklyScreenTimeUpdatesToggleStatus", "Weekly screen time updates", "Wekelijkse schermtijdupdates"]],
];

function has(o: { [k: string]: unknown }, k: string): boolean { return Object.prototype.hasOwnProperty.call(o, k); }

// Python _setting_name.
function settingName(key: string, names: Names): string {
  for (const [name, aliases] of names) if (aliases.indexOf(key) >= 0) return name;
  return key;
}

// Python _interests: "Comedy|Music", or an older export's list.
function interests(v: unknown): string[] {
  if (Array.isArray(v)) return v.map(pyCell).filter((c) => c !== "");
  if (typeof v === "string") return v.split("|").filter((p) => p.trim() !== "" && pyCell(p) !== "").map((p) => p.trim());
  return [];
}

// Python screen_time_to_df's rows.
function screenTimeRows(settings: { [k: string]: unknown }): string[][] {
  const section = itemGet(settings, "ScreenTime", "Screen Time", "Schermtijd");
  const values: { [k: string]: unknown } = {};
  for (const record of Array.isArray(section) ? section : [section]) {
    if (isRecord(record)) for (const k of Object.keys(record)) values[k] = record[k];
  }
  // TXT writes screen time as an unheaded block, left at the top level among
  // every other setting: take only the names known to be screen time.
  for (const [, aliases] of SCREEN_TIME_NAMES) {
    for (const alias of aliases) if (has(settings, alias) && !has(values, alias)) values[alias] = settings[alias];
  }
  const rows: string[][] = [];
  const known: string[] = [];
  for (const [name, aliases] of SCREEN_TIME_NAMES) {
    const present = aliases.filter((a) => has(values, a));
    if (present.length) rows.push([name, pyCell(values[present[0]])]);
    known.push(...aliases);
  }
  for (const k of Object.keys(values)) if (known.indexOf(k) < 0) rows.push([k, pyCell(values[k])]);
  return rows;
}

// Python _setting_rows.
function settingRows(category: string, value: unknown): string[][] {
  if (isRecord(value)) {
    return Object.keys(value).filter((k) => INTEREST_NAMES.indexOf(k) < 0)
      .map((k) => [category, settingName(k, CONTENT_PREFERENCE_NAMES), pyCell(value[k])]);
  }
  if (Array.isArray(value)) return value.map((v) => [category, "", pyCell(v)]);
  if (absent(value) || value === "") return [];
  return [[category, "", pyCell(value)]];
}

function orNull(v: unknown): unknown { return truthy(v) ? v : null; }

type Rec = { [k: string]: unknown };

// The records of one section: the list under the first of jsonPaths present in a
// JSON export (else under jsonKey, wherever it sits), or the records of the TXT
// file for the export's language. A list TikTok wraps in a map
// ({"App": 1, "Following": [...]}) is unwrapped; non-records are skipped.
function records(src: Source, jsonPaths: Key[][], jsonKey: string | null, nl: string[], en: string[]): Rec[] {
  let items: Items | null;
  if (src.kind === "json") {
    let node = getFirst(src.data, ...jsonPaths);
    if (absent(node) && jsonKey) node = findKey(src.data, jsonKey);
    items = firstList(node);
  } else items = txtRecords(src, nl, en);
  return (items || []).filter(isRecord);
}

// The first of keys holding a non-empty value: the JSON comment record carries
// both "originalPostUrl" and "original post link".
function firstFilled(item: Rec, ...keys: string[]): string {
  for (const key of keys) {
    const v = pyCell(itemGet(item, key));
    if (v !== "") return v;
  }
  return "";
}

// A table of one row per record of a section; build maps a record to its cells.
function sectionTable(
  src: Source, errors: Counter, columns: string[], jsonPaths: Key[][], jsonKey: string | null,
  nl: string[], en: string[], build: (item: Rec) => unknown[],
): { columns: string[]; rows: string[][] } {
  return { columns, rows: rowsOf(errors, () => records(src, jsonPaths, jsonKey, nl, en).map(build)) };
}

const FAVORITES = ["Likes and Favorites", "Activity", "Your Activity"];

const extractors: { [name: string]: Extractor } = {
  username_to_df(src, errors) {
    const columns = ["Username"];
    return { columns, rows: rowsOf(errors, () => {
      let profile: unknown;
      if (src.kind === "json") {
        profile = getFirst(src.data, [["Profile", "Profile And Settings"], ["Profile Info", "Profile Information"], "ProfileMap"]);
        if (!isRecord(profile)) profile = findKey(src.data, "ProfileMap");
      } else profile = txtMap(src, ["Profielinformatie.txt"], ["Profile Information.txt"]);
      if (!isRecord(profile)) return [];
      const u = itemGet(profile, "userName", "UserName", "Username", "Gebruikersnaam");
      return typeof u === "string" && u.trim() !== "" ? [[u.trim()]] : [];
    }) };
  },

  activity_summary_to_df(src, errors) {
    const columns = ["Metric", "Count"];
    let summary: unknown;
    if (src.kind === "json") summary = get(src.data, ACTIVITY, "Activity Summary", "ActivitySummaryMap");
    else summary = txtMap(src, ["Samenvatting van activiteit.txt"], ["Activity Summary.txt"]);
    if (!isRecord(summary) || Object.keys(summary).length === 0) return { columns, rows: [] };
    const s = summary;
    const priority: [string, string[]][] = [
      ["Video's die je helemaal hebt bekeken sinds je je account hebt gemaakt", ["videosWatchedToTheEndSinceAccountRegistration", "Videos watched to the end since account registration", "Video's tot het einde bekeken sinds accountregistratie"]],
      ["Video's waarop je hebt gereageerd sinds je je account hebt gemaakt", ["videosCommentedOnSinceAccountRegistration", "commentVideoCount", "Videos commented on since account registration", "Video's waarop is gereageerd sinds accountregistratie"]],
      ["Video's die je hebt gedeeld sinds je je account hebt gemaakt", ["videosSharedSinceAccountRegistration", "sharedVideoCount", "Videos shared since account registration", "Video's gedeeld sinds accountregistratie"]],
    ];
    return { columns, rows: rowsOf(errors, () => {
      const rows: unknown[][] = [];
      for (const [label, keys] of priority) {
        for (const key of keys) {
          if (Object.prototype.hasOwnProperty.call(s, key)) { rows.push([label, s[key]]); break; }
        }
      }
      return rows;
    }) };
  },

  // The participant's own posts (Post > Posts) are left out of the study
  // (DDP_extraction_overview); deleted posts, stories and reposts stay.
  posts_to_df(src, errors) {
    const columns = ["Date", "Type", "Title", "Link", "Likes", "WhoCanView"];
    return { columns, rows: rowsOf(errors, () => {
      const sections: [string, unknown][] = [];
      if (src.kind === "json") {
        const data = src.data;
        const postRoot = get(data, ["Post", "Posts"]);
        if (isRecord(postRoot)) {
          sections.push(["Recently deleted post", postRoot["Recently Deleted Posts"]]);
          sections.push(["Story", getFirst(postRoot, ["Story"], ["Stories"])]);
        }
        let reposts = getFirst(data, [ACTIVITY, "Reposts", "RepostList"]);
        if (absent(reposts)) reposts = findKey(data, "RepostList");
        sections.push(["Repost", reposts]);
      } else {
        sections.push(["Recently deleted post", txtRecords(src, ["Onlangs verwijderde berichten.txt"], ["Recently Deleted Posts.txt"])]);
        sections.push(["Repost", txtRecords(src, ["Herplaatsingen.txt"], ["Reposts.txt"])]);
      }
      const rows: unknown[][] = [];
      for (const [kind, node] of sections) {
        const items = firstList(node);
        if (!items || items.length === 0) continue;
        for (const item of items) {
          if (!isRecord(item)) continue;
          rows.push([
            itemDate(item, errors, "Date", "Datum", "Creation Time", "Aanmaaktijd"), kind,
            pyCell(itemGet(item, "Title", "Description", "Titel")), itemGet(item, "Link", "VideoLink", "Url"),
            pyCell(itemGet(item, "Likes", "LikesCount", "Like(s)")),
            pyCell(itemGet(item, "WhoCanView", "Who can view", "Wie kan dit bekijken")),
          ]);
        }
      }
      return rows;
    }) };
  },

  content_preferences_to_df(src, errors) {
    const columns = ["Category", "Setting", "Value"];
    const settings = settingsMap(src);
    if (Object.keys(settings).length === 0) return { columns, rows: [] };
    return { columns, rows: rowsOf(errors, () => {
      const preferences = orNull(itemGet(settings, "Content Preferences", "Contentvoorkeuren"));
      let picked = itemGet(settings, ...INTEREST_NAMES);
      if (!truthy(picked) && isRecord(preferences)) picked = itemGet(preferences, ...INTEREST_NAMES);
      return settingRows("Content preferences", preferences)
        .concat(interests(picked).map((i) => ["Interests", "", i]));
    }) };
  },

  favorite_hashtags_to_df(src, errors) {
    const columns = ["Date", "Link"];
    let items: unknown;
    if (src.kind === "json") {
      items = getFirst(src.data, ["Likes and Favorites", "Favorite Hashtags", "FavoriteHashtagList"], [ACTIVITY, "Favorite Hashtags", "FavoriteHashtagList"]);
      if (absent(items)) items = findKey(src.data, "FavoriteHashtagList");
    } else items = txtRecords(src, ["Favoriete hashtags.txt"], ["Favourite Hashtags.txt", "Favorite Hashtags.txt"]);
    const list = listItems(items);
    if (!list || list.length === 0) return { columns, rows: [] };
    return { columns, rows: rowsOf(errors, () => list.map((item) => [itemDate(item, errors), itemGet(item, "Link", "HashtagLink", "Hashtag Link", "Name", "Hashtag Name")])) };
  },

  screen_time_to_df(src, errors) {
    const columns = ["Setting", "Value"];
    const settings = settingsMap(src);
    if (Object.keys(settings).length === 0) return { columns, rows: [] };
    return { columns, rows: rowsOf(errors, () => screenTimeRows(settings)) };
  },

  block_list_to_df(src, errors) {
    const columns = ["Date", "UserName"];
    let items: unknown;
    if (src.kind === "json") {
      items = getFirst(src.data, [["Profile And Settings", "App Settings", "Profile"], ["Block List", "Blocklist"], "BlockList"]);
      if (absent(items)) items = findKey(src.data, "BlockList");
    } else items = txtRecords(src, ["Blokkeringslijst.txt"], ["Block List.txt"]);
    const list = listItems(items);
    if (!list || list.length === 0) return { columns, rows: [] };
    return { columns, rows: rowsOf(errors, () => list.map((item) => [itemDate(item, errors), pyCell(itemGet(item, "UserName", "User Name", "Username", "Gebruikersnaam"))])) };
  },

  // Only the date is read (DDP_extraction_overview); never the IP or the device.
  login_history_to_df(src, errors) {
    const columns = ["Date"];
    let items: unknown;
    if (src.kind === "json") {
      items = getFirst(src.data, [ACTIVITY, "Login History", "LoginHistoryList"]);
      if (absent(items)) items = findKey(src.data, "LoginHistoryList");
    } else items = txtRecords(src, ["Inloggeschiedenis.txt"], ["Login History.txt"]);
    const list = listItems(items);
    if (!list || list.length === 0) return { columns, rows: [] };
    return { columns, rows: rowsOf(errors, () => list.map((item) => [itemDate(item, errors)])) };
  },

  // The tables below come from documentation_tiktok.txt and exist only in this
  // app (ADR-0042). Field names verified on English and Dutch JSON and TXT exports.
  watch_history_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "Link"],
      [[ACTIVITY, ["Watch History", "Video Browsing History"], "VideoList"]], null,
      ["Kijkgeschiedenis.txt"], ["Watch History.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "Link"))]);
  },

  favorite_videos_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "Link"],
      [[FAVORITES, "Favorite Videos", "FavoriteVideoList"]], "FavoriteVideoList",
      ["Favoriete video's.txt"], ["Favourite Videos.txt", "Favorite Videos.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "Link"))]);
  },

  following_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "UserName"],
      [[["Profile And Settings", "Profile"], "Following"]], null,
      ["Volgend.txt"], ["Following.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "UserName", "Username", "Gebruikersnaam"))]);
  },

  // TXT file names unverified: no TXT export with these sections yet.
  favorite_sounds_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "Link"],
      [[FAVORITES, "Favorite Sounds", "FavoriteSoundList"]], "FavoriteSoundList",
      ["Favoriete sounds.txt"], ["Favorite Sounds.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "Link"))]);
  },

  follower_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "UserName"],
      [[["Profile And Settings", "Profile"], "Follower", "FansList"]], "FansList",
      ["Volger.txt"], ["Follower.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "UserName", "Username", "Gebruikersnaam"))]);
  },

  hashtags_to_df(src, errors) {
    return sectionTable(src, errors, ["HashtagName", "HashtagLink"],
      [[ACTIVITY, "Hashtag", "HashtagList"]], "HashtagList",
      ["Hashtag.txt"], ["Hashtag.txt"],
      (item) => [
        pyCell(itemGet(item, "HashtagName", "Hashtag Name", "Naam hashtag")),
        pyCell(itemGet(item, "HashtagLink", "Hashtag Link", "Link hashtag")),
      ]);
  },

  like_list_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "Link"],
      [[FAVORITES, "Like List", "ItemFavoriteList"]], "ItemFavoriteList",
      ["Likelijst.txt"], ["Like List.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "Link"))]);
  },

  searches_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "SearchTerm"],
      [[ACTIVITY, "Searches", "SearchList"]], "SearchList",
      ["Zoekopdrachten.txt"], ["Searches.txt"],
      (item) => [itemDate(item, errors), pyCell(itemGet(item, "SearchTerm", "Search Term", "Zoekterm"))]);
  },

  share_history_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "SharedContent", "Link", "Method"],
      [[ACTIVITY, "Share History", "ShareHistoryList"]], "ShareHistoryList",
      ["Geschiedenis delen.txt"], ["Share History.txt"],
      (item) => [
        itemDate(item, errors),
        pyCell(itemGet(item, "SharedContent", "Shared Content", "Gedeelde content", "Gedeelde inhoud")),
        pyCell(itemGet(item, "Link")),
        pyCell(itemGet(item, "Method", "Methode")),
      ]);
  },

  // A TXT comment carries a separate Sticker field, which is not read.
  comments_to_df(src, errors) {
    return sectionTable(src, errors, ["Date", "Comment", "Photo", "Url"],
      [["Comment", "Comments", "CommentsList"]], "CommentsList",
      ["Reacties.txt"], ["Comments.txt"],
      (item) => [
        itemDate(item, errors),
        pyCell(itemGet(item, "Comment", "Reactie")),
        pyCell(itemGet(item, "Photo", "Foto")),
        firstFilled(item, "Url", "originalPostUrl", "original post link", "Original Post Link", "Link naar origineel bericht"),
      ]);
  },
};

export function extractUsername(exp: Export): string | null {
  let v: unknown;
  if (exp.kind === "json") {
    v = getFirst(exp.data,
      ["Profile And Settings", "Profile Info", "ProfileMap", "userName"],
      ["Profile", "Profile Information", "ProfileMap", "userName"],
      ["Profile", "Profile Info", "ProfileMap", "userName"],
      ["Profile And Settings", "Profile Information", "ProfileMap", "userName"]);
  } else {
    const parsed = txtMap(exp, ["Profielinformatie.txt"], ["Profile Information.txt"]);
    if (isRecord(parsed)) v = getFirst(parsed, ["Username"], ["Gebruikersnaam"], ["username"]);
  }
  return typeof v === "string" && v.trim() !== "" ? v.trim() : null;
}

export function extractTable(id: string, exp: Export, errors: Counter): Table {
  const cfg = TABLES.filter((t) => t.id === id)[0];
  if (!cfg) throw new Error("unknown table " + id);
  const fn = extractors[cfg.extractor];
  if (!fn) throw new Error("unknown extractor " + cfg.extractor);
  const out = fn(exp, errors);
  return { id, columns: out.columns, rows: out.rows };
}

// Only TikTok data from the last 60 days is eligible (DDP_extraction_overview).
export const WINDOW_DAYS = 60;
const DATETIME = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/;

function pad(n: number): string { return n < 10 ? "0" + n : String(n); }

// The start of the window, in the Amsterdam "YYYY-MM-DD HH:MM:SS" form the
// Date cells use, so a cell is in the window when it sorts at or after it.
export function windowStart(now: Date, days: number = WINDOW_DAYS): string {
  const d = new Date(now.getTime() - days * 86400000);
  const local = new Date(d.getTime() + amsterdamOffsetMinutes(d.getTime()) * 60000);
  return local.getUTCFullYear() + "-" + pad(local.getUTCMonth() + 1) + "-" + pad(local.getUTCDate()) + " " +
    pad(local.getUTCHours()) + ":" + pad(local.getUTCMinutes()) + ":" + pad(local.getUTCSeconds());
}

// A package is worth showing only when some dated table kept a row: undated
// tables (username, settings) alone say nothing about recent use.
export function hasEligibleData(ex: Extraction): boolean {
  return ex.tables.some((t) => t.columns.indexOf("Date") >= 0 && t.rows.length > 0);
}

// since null: no window (the parity fixtures predate it).
interface Run { errors: Counter; username: string | null; tables: Table[]; since: string | null }

function beginRun(exp: Export, since: string | null): Run {
  return { errors: makeCounter(), username: extractUsername(exp), tables: [], since };
}

// One table's work. The synchronous and the yielding driver below share it so
// the two can never extract different things.
function runStep(run: Run, exp: Export, id: string): void {
  const t = extractTable(id, exp, run.errors);
  // Every table is kept, an empty one with the reason it is empty.
  if (t.rows.length === 0) { t.empty = "missing"; run.tables.push(t); return; }
  const dateIdx = t.columns.indexOf("Date");
  const since = run.since;
  // An empty or unparsed date cannot be shown to be recent, so it goes too.
  if (since !== null && dateIdx >= 0) t.rows = t.rows.filter((r) => DATETIME.test(r[dateIdx]) && r[dateIdx] >= since);
  if (t.rows.length === 0) { t.empty = "no_recent"; run.tables.push(t); return; }
  const redactIdx = t.columns.map((c, i) => (REDACTED_COLUMNS.indexOf(c) >= 0 ? i : -1)).filter((i) => i >= 0);
  if (redactIdx.length) {
    for (const row of t.rows) for (const i of redactIdx) row[i] = redactText(row[i], run.username);
  }
  run.tables.push(t);
}

function endRun(run: Run): Extraction {
  return { tables: run.tables, errors: run.errors.errors };
}

export function runExtraction(exp: Export, since: string | null = null): Extraction {
  const run = beginRun(exp, since);
  for (const cfg of TABLES) runStep(run, exp, cfg.id);
  return endRun(run);
}

// The same extraction, handing control back to the browser between tables so a
// large export cannot hold the main thread long enough for iOS to reload the
// page. Yields TABLES.length - 1 times: never after the last table.
export function runExtractionAsync(exp: Export, yieldToUi: () => Promise<void>, since: string | null = null): Promise<Extraction> {
  const run = beginRun(exp, since);
  let i = 0;
  function step(): Promise<Extraction> {
    if (i >= TABLES.length) return Promise.resolve(endRun(run));
    runStep(run, exp, TABLES[i].id);
    i++;
    if (i >= TABLES.length) return Promise.resolve(endRun(run));
    return yieldToUi().then(step);
  }
  return step();
}
