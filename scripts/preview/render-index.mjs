#!/usr/bin/env node
// Render the try-out site's landing page: one card per platform into the
// <!-- PLATFORM_CARDS --> slot of scripts/preview/index.html.
// Usage: node scripts/preview/render-index.mjs <outFile> <platform...>
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const PLATFORMS = {
  x: {
    name: "X (Twitter)",
    desc: "Username, account creation date and your posts.",
  },
  tiktok: {
    name: "TikTok",
    desc: "Watch, share and comment activity, posts, interests, settings and login sessions. Same lightweight task on phones and computers.",
  },
};

const [outFile, ...platforms] = process.argv.slice(2);
if (!outFile || platforms.length === 0) {
  console.error("Usage: node scripts/preview/render-index.mjs <outFile> <platform...>");
  process.exit(1);
}

const escape = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const cards = platforms
  .map((id) => {
    const { name, desc } = PLATFORMS[id] ?? { name: id, desc: "" };
    const descHtml = desc ? `\n      <div class="desc">${escape(desc)}</div>` : "";
    return `    <a class="card" href="./${encodeURIComponent(id)}/">\n      <div class="name">${escape(name)}</div>${descHtml}\n    </a>`;
  })
  .join("\n");

const template = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "index.html"), "utf8");
writeFileSync(outFile, template.replace("<!-- PLATFORM_CARDS -->", cards));
console.log(`Wrote ${outFile} (${platforms.join(", ")})`);
