// Runs before every build: each language must have the pages, texts and {values} that English has.
import { existsSync, readdirSync, readFileSync } from "node:fs";
let bad = 0;
const say = (m) => { console.error(m); bad++; };
const values = (s) => (s.match(/\{\w+\}/g) ?? []).sort().join();
for (const base of ["src/langs", "../server/app/langs"]) {
  if (!existsSync(base)) continue;
  for (const lang of readdirSync(base)) for (const file of readdirSync(`${base}/en`)) {
    const path = `${base}/${lang}/${file}`;
    if (!existsSync(path)) { say(`${path}: missing`); continue; }
    const en = JSON.parse(readFileSync(`${base}/en/${file}`, "utf8")), own = JSON.parse(readFileSync(path, "utf8"));
    for (const k in en) if (!own[k]) say(`${path}: "${k}" is missing`); else if (values(en[k]) !== values(own[k])) say(`${path}: "${k}" must keep ${values(en[k]) || "no {values}"}`);
    for (const k in own) if (!(k in en)) say(`${path}: "${k}" is not in English`);
  }
}
if (bad) process.exit(1);
console.log("languages: complete");
