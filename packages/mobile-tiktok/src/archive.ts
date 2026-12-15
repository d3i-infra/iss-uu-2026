import { unzipSync, strFromU8 } from "fflate";

export type ArchiveErrorKind = "too_large" | "not_tiktok" | "unreadable";
export class ArchiveError extends Error {
  kind: ArchiveErrorKind;
  constructor(kind: ArchiveErrorKind) {
    super(kind);
    this.kind = kind;
    Object.setPrototypeOf(this, ArchiveError.prototype);
  }
}

export type Language = "nl" | "en";
export type Export =
  | { kind: "json"; data: unknown }
  | { kind: "txt"; language: Language; files: { [basename: string]: string } };

export const MAX_FILE_BYTES = 50 * 1024 * 1024;
export const MAX_MEMBER_BYTES = 100 * 1024 * 1024;

const JSON_FILES = ["user_data_tiktok.json", "user_data.json"];

// Basenames the extractors read, per language. Order does not matter.
// Profile files carry the username for redaction.
export const TXT_FILES: { nl: string[]; en: string[] } = {
  nl: [
    "Samenvatting van activiteit.txt", "Profielinformatie.txt", "Instellingen.txt",
    "Berichten.txt", "Onlangs verwijderde berichten.txt", "Herplaatsingen.txt",
    "Favoriete hashtags.txt", "Blokkeringslijst.txt", "Inloggeschiedenis.txt",
    "Kijkgeschiedenis.txt", "Favoriete video's.txt", "Volgend.txt", "Hashtag.txt",
    "Likelijst.txt", "Zoekopdrachten.txt", "Geschiedenis delen.txt", "Reacties.txt",
    "Favoriete sounds.txt", "Volger.txt",
  ],
  en: [
    "Activity Summary.txt", "Profile Information.txt", "Settings.txt",
    "Posts.txt", "Recently Deleted Posts.txt", "Reposts.txt",
    "Favourite Hashtags.txt", "Favorite Hashtags.txt", "Block List.txt", "Login History.txt",
    "Watch History.txt", "Favourite Videos.txt", "Favorite Videos.txt", "Following.txt", "Hashtag.txt",
    "Like List.txt", "Searches.txt", "Share History.txt", "Comments.txt",
    "Favorite Sounds.txt", "Follower.txt",
  ],
};

// Language is detected only from files the app reads: a TXT export that holds
// none of them is not a usable export and is rejected as not_tiktok, the same
// outcome the desktop validator gives it (ADR-0041 parity). Some names occur in
// both languages (Hashtag.txt), so the language whose list the archive matches
// best wins, ties going to Dutch, as the desktop validator scores categories.
export const NL_MARKERS: string[] = TXT_FILES.nl;
export const EN_MARKERS: string[] = TXT_FILES.en;

function basename(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? path : path.slice(i + 1);
}

// Python resolve_member: exact match, else exactly one "/<name>" suffix match.
function resolve(names: string[], wanted: string): string | null {
  if (names.indexOf(wanted) >= 0) return wanted;
  const suffix = "/" + wanted;
  const matches = names.filter((n) => n.length > suffix.length && n.slice(-suffix.length) === suffix);
  return matches.length === 1 ? matches[0] : null;
}

// Python _user_data_member: the one user_data*.json of a renamed JSON export
// (user_data_tiktok-Dutch.json), never a macOS resource fork.
function userDataMember(names: string[]): string | null {
  const matches = names.filter((n) => n.indexOf("__MACOSX/") !== 0 &&
    basename(n).indexOf("user_data") === 0 && n.slice(-5) === ".json");
  return matches.length === 1 ? matches[0] : null;
}

export function readFile(file: Blob): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.onerror = () => reject(new ArchiveError("unreadable"));
    reader.readAsArrayBuffer(file);
  });
}

export function openExport(bytes: Uint8Array, maxMemberBytes: number = MAX_MEMBER_BYTES): Export {
  // First pass: names only. fflate's filter sees every entry; returning false
  // skips inflation. We record the names and inflate nothing.
  const names: string[] = [];
  const sizes: { [name: string]: number } = {};
  try {
    unzipSync(bytes, {
      filter: (f) => { names.push(f.name); sizes[f.name] = f.originalSize; return false; },
    });
  } catch (_) {
    throw new ArchiveError("unreadable");
  }
  if (names.length === 0) throw new ArchiveError("not_tiktok");

  // JSON export?
  const renamed = userDataMember(names);
  for (const jsonName of renamed ? JSON_FILES.concat([renamed]) : JSON_FILES) {
    const member = resolve(names, jsonName);
    if (member) {
      if (sizes[member] > maxMemberBytes) throw new ArchiveError("too_large");
      const one = inflate(bytes, [member]);
      let data: unknown;
      try { data = JSON.parse(strFromU8(one[member])); } catch (_) { throw new ArchiveError("unreadable"); }
      return { kind: "json", data };
    }
  }

  // TXT export? Language from marker files.
  const bases = names.map(basename);
  const score = (list: string[]) => bases.filter((b) => list.indexOf(b) >= 0).length / list.length;
  const nl = score(NL_MARKERS);
  const en = score(EN_MARKERS);
  if (nl === 0 && en === 0) throw new ArchiveError("not_tiktok");
  const language: Language = nl >= en ? "nl" : "en";

  const wantedMembers: string[] = [];
  const byBase: { [base: string]: string } = {};
  for (const base of TXT_FILES[language]) {
    const member = resolve(names, base);
    if (!member) continue;
    if (sizes[member] > maxMemberBytes) throw new ArchiveError("too_large");
    wantedMembers.push(member);
    byBase[base] = member;
  }
  const inflated = inflate(bytes, wantedMembers);
  const files: { [basename: string]: string } = {};
  for (const base in byBase) files[base] = strFromU8(inflated[byBase[base]]);
  return { kind: "txt", language, files };
}

function inflate(bytes: Uint8Array, members: string[]): { [name: string]: Uint8Array } {
  try {
    return unzipSync(bytes, { filter: (f) => members.indexOf(f.name) >= 0 });
  } catch (_) {
    throw new ArchiveError("unreadable");
  }
}

export function loadExport(file: File): Promise<Export> {
  if (file.size > MAX_FILE_BYTES) return Promise.reject(new ArchiveError("too_large"));
  return readFile(file).then((buf) => openExport(new Uint8Array(buf)));
}
