import { zipSync, strToU8 } from "fflate";
import { openExport, loadExport, ArchiveError, MAX_FILE_BYTES, TXT_FILES, NL_MARKERS, EN_MARKERS } from "./archive";

function zip(entries: { [path: string]: string }): Uint8Array {
  const input: { [path: string]: Uint8Array } = {};
  for (const k in entries) input[k] = strToU8(entries[k]);
  return zipSync(input);
}

test("detects a JSON export under either filename", () => {
  const a = openExport(zip({ "user_data_tiktok.json": '{"Your Activity": {}}' }));
  expect(a).toEqual({ kind: "json", data: { "Your Activity": {} } });
  const b = openExport(zip({ "user_data.json": '{"Activity": {}}' }));
  expect(b.kind).toBe("json");
});

test("a renamed user_data*.json is read; macOS resource forks are not", () => {
  const e = openExport(zip({ "__MACOSX/._user_data_tiktok-Dutch.json": "x", "user_data_tiktok-Dutch.json": '{"a":1}' }));
  expect(e).toEqual({ kind: "json", data: { a: 1 } });
});

test("two renamed user_data*.json files are ambiguous: not a TikTok export", () => {
  expect(kindOf(() => openExport(zip({ "user_data_a.json": "{}", "user_data_b.json": "{}" })))).toBe("not_tiktok");
});

test("prefers user_data_tiktok.json when both exist", () => {
  const e = openExport(zip({ "user_data_tiktok.json": '{"a":1}', "user_data.json": '{"b":2}' }));
  expect(e).toEqual({ kind: "json", data: { a: 1 } });
});

test("JSON wins when TXT marker files are also present", () => {
  const e = openExport(zip({
    "user_data_tiktok.json": '{"a":1}',
    "TikTok/Your Activity/Watch History.txt": "Date: x\nLink: y\n",
  }));
  expect(e).toEqual({ kind: "json", data: { a: 1 } });
});

test("detects a Dutch TXT export by its filenames and reads only wanted members", () => {
  const e = openExport(zip({
    "TikTok/Je activiteit/Samenvatting van activiteit.txt": "Video's gedeeld sinds accountregistratie: 1\n",
    "TikTok/Je activiteit/Kijkgeschiedenis.txt": "Date: 2024-01-01 00:00:00 UTC\nLink: x\n",
    "TikTok/Berichten/Directe berichten.txt": "secret",
    "TikTok/Profiel/Profielinformatie.txt": "Gebruikersnaam: someone\n",
  }));
  expect(e.kind).toBe("txt");
  if (e.kind !== "txt") return;
  expect(e.language).toBe("nl");
  expect(Object.keys(e.files).sort()).toEqual(["Kijkgeschiedenis.txt", "Profielinformatie.txt", "Samenvatting van activiteit.txt"]);
});

test("a name both languages share does not decide the language", () => {
  const e = openExport(zip({
    "TikTok/Your Activity/Hashtag.txt": "Hashtag Name: a\nHashtag Link: l\n",
    "TikTok/Your Activity/Searches.txt": "Date: 2024-01-01 00:00:00 UTC\nSearch Term: q\n",
  }));
  expect(e.kind === "txt" && e.language).toBe("en");
  if (e.kind === "txt") expect(Object.keys(e.files).sort()).toEqual(["Hashtag.txt", "Searches.txt"]);
});

test("detects an English TXT export", () => {
  const e = openExport(zip({ "TikTok/Your Activity/Activity Summary.txt": "Videos shared since account registration: 1\n" }));
  expect(e.kind === "txt" && e.language).toBe("en");
});

test("ambiguous basename counts as missing", () => {
  const e = openExport(zip({
    "TikTok/A/Activity Summary.txt": "Videos shared since account registration: 1\n",
    "TikTok/B/Activity Summary.txt": "Videos shared since account registration: 2\n",
    "TikTok/Profile and Settings/Settings.txt": "Private Account: Off\n",
  }));
  expect(e.kind === "txt" && Object.keys(e.files)).toEqual(["Settings.txt"]);
});

test("rejects a zip with none of the known files", () => {
  expect(() => openExport(zip({ "readme.txt": "hi" }))).toThrow(ArchiveError);
  expect(kindOf(() => openExport(zip({ "readme.txt": "hi" })))).toBe("not_tiktok");
});

function kindOf(fn: () => unknown): string {
  try { fn(); return "none"; } catch (err) { return (err as ArchiveError).kind; }
}

test("rejects bytes that are not a zip", () => {
  expect(kindOf(() => openExport(strToU8("not a zip")))).toBe("unreadable");
});

test("rejects a JSON member that does not parse", () => {
  expect(kindOf(() => openExport(zip({ "user_data_tiktok.json": "{oops" })))).toBe("unreadable");
});

test("openExport refuses a JSON member whose uncompressed size exceeds the cap", () => {
  const content = '{"a":1}';
  const bytes = zip({ "user_data_tiktok.json": content });
  const cap = strToU8(content).length - 1;
  expect(kindOf(() => openExport(bytes, cap))).toBe("too_large");
});

test("openExport refuses a TXT member whose uncompressed size exceeds the cap", () => {
  const content = "Videos shared since account registration: 1\n";
  const bytes = zip({ "TikTok/Your Activity/Activity Summary.txt": content });
  const cap = strToU8(content).length - 1;
  expect(kindOf(() => openExport(bytes, cap))).toBe("too_large");
});

test("openExport accepts a member whose uncompressed size exactly equals the cap", () => {
  const content = '{"ok":true}';
  const bytes = zip({ "user_data_tiktok.json": content });
  const cap = strToU8(content).length;
  const e = openExport(bytes, cap);
  expect(e).toEqual({ kind: "json", data: { ok: true } });
});

test("loadExport refuses by File.size before reading", async () => {
  const big = { size: MAX_FILE_BYTES + 1, name: "x.zip" } as unknown as File;
  await expect(loadExport(big)).rejects.toMatchObject({ kind: "too_large" });
});

test("loadExport reads a real File through FileReader", async () => {
  const bytes = zip({ "user_data_tiktok.json": '{"ok":true}' });
  const file = new File([bytes as BlobPart], "TikTok_Data_1.zip");
  const e = await loadExport(file);
  expect(e).toEqual({ kind: "json", data: { ok: true } });
});

// Mirrors DDP_CATEGORIES in packages/python/port/platforms/tiktok.py and the sets in
// packages/python/tests/test_tiktok_validation.py, kept in sync by hand.
test("TXT_FILES lists every file the extractors read, in both languages", () => {
  expect(TXT_FILES.en).toEqual([
    "Activity Summary.txt", "Profile Information.txt", "Settings.txt",
    "Posts.txt", "Recently Deleted Posts.txt", "Reposts.txt",
    "Favourite Hashtags.txt", "Favorite Hashtags.txt", "Block List.txt", "Login History.txt",
    "Watch History.txt", "Favourite Videos.txt", "Favorite Videos.txt", "Following.txt", "Hashtag.txt",
    "Like List.txt", "Searches.txt", "Share History.txt", "Comments.txt",
  ]);
  expect(TXT_FILES.nl).toEqual([
    "Samenvatting van activiteit.txt", "Profielinformatie.txt", "Instellingen.txt",
    "Berichten.txt", "Onlangs verwijderde berichten.txt", "Herplaatsingen.txt",
    "Favoriete hashtags.txt", "Blokkeringslijst.txt", "Inloggeschiedenis.txt",
    "Kijkgeschiedenis.txt", "Favoriete video's.txt", "Volgend.txt", "Hashtag.txt",
    "Likelijst.txt", "Zoekopdrachten.txt", "Geschiedenis delen.txt", "Reacties.txt",
  ]);
});

test("a TXT export holding only dropped sections is not recognized", () => {
  const bytes = zip({ "TikTok/Direct Messages/Direct Messages.txt": "secret\n", "TikTok/Your Activity/Ad Interests.txt": "You have no data in this section\n" });
  expect(() => openExport(bytes)).toThrow(/not_tiktok/);
});

test("a settings-only English export is recognized as en", () => {
  const exp = openExport(zip({ "TikTok/Profile and Settings/Settings.txt": "Private Account: Off\n" }));
  expect(exp.kind).toBe("txt");
  if (exp.kind === "txt") { expect(exp.language).toBe("en"); expect(Object.keys(exp.files)).toEqual(["Settings.txt"]); }
});

test("language markers are exactly the wanted files", () => {
  expect(NL_MARKERS).toEqual(TXT_FILES.nl);
  expect(EN_MARKERS).toEqual(TXT_FILES.en);
});
