// Package the exact approved standalone assets without changing the offline source.
import {copyFile, mkdir} from "node:fs/promises";
import {dirname} from "node:path";
import {fileURLToPath} from "node:url";

const files = [
  ["../decision-lab/index.html", "index.html"],
  ["../decision-lab/landing.html", "landing.html"],
  ["../decision-lab/fonts/geist-latin.woff2", "fonts/geist-latin.woff2"],
  ["../decision-lab/fonts/newsreader-latin.woff2", "fonts/newsreader-latin.woff2"],
  ["./public/assets/geist-OFL.txt", "fonts/geist-OFL.txt"],
  ["./public/assets/newsreader-OFL.txt", "fonts/newsreader-OFL.txt"],
  ["../decision-lab/media/desk-wide.webp", "media/desk-wide.webp"],
  ["../decision-lab/media/desk-phone.webp", "media/desk-phone.webp"],
  ["../decision-lab/media/sample-decision-brief.md", "media/sample-decision-brief.md"],
];
const destination = new URL("../productbrain/static/decision_lab/", import.meta.url);
for (const [from, to] of files) {
  const output = new URL(to, destination);
  await mkdir(dirname(fileURLToPath(output)), {recursive: true});
  await copyFile(new URL(from, import.meta.url), output);
}
