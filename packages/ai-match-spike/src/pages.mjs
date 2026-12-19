// Real pages for the test set: other people's text, so only the address and a hash are
// committed. The text is read once through the brief builder's fetch (src/page_text.py) and
// pinned under the git-ignored .cache/, so labels keep pointing at the same sentences.
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../../..");
const cacheDir = process.env.OPENOPTIMIZE_CACHE_DIR ?? path.join(root, ".cache");
const pinDir = path.join(cacheDir, "ai-match-spike", "pages");

export const sha256 = (text) => crypto.createHash("sha256").update(text, "utf8").digest("hex");
const pinPath = (url) => path.join(pinDir, `${sha256(url).slice(0, 32)}.json`);

/** Each address's pinned text, reading the ones not pinned yet. Returns url -> pin or error. */
export function pageTexts(urls) {
  const out = {};
  const missing = [];
  for (const url of urls) {
    const p = pinPath(url);
    if (fs.existsSync(p)) out[url] = JSON.parse(fs.readFileSync(p, "utf8"));
    else missing.push(url);
  }
  if (missing.length) {
    const raw = execFileSync(
      "uv",
      ["run", "--quiet", "--project", path.join(root, "backend"), "python", path.join(here, "page_text.py"), ...missing],
      { encoding: "utf8", maxBuffer: 64 * 1024 * 1024, stdio: ["ignore", "pipe", "inherit"] },
    );
    const read = JSON.parse(raw);
    fs.mkdirSync(pinDir, { recursive: true });
    for (const url of missing) {
      const got = read[url];
      if (!got?.text) {
        out[url] = { url, error: got?.error ?? "not read" };
        continue;
      }
      const pin = { url, fetched: new Date().toISOString().slice(0, 10), via: got.via, sha256: sha256(got.text), text: got.text };
      fs.writeFileSync(pinPath(url), JSON.stringify(pin));
      out[url] = pin;
    }
  }
  return out;
}
