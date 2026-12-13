#!/usr/bin/env node
// Smoke test for a page written by build.py: it boots, every row has a checkbox,
// ticking persists across a reload, and the filters respond.
// usage: node check.mjs path/to/index.html
import fs from "fs";

const file = process.argv[2];
if (!file) { console.error("usage: node check.mjs index.html"); process.exit(2); }
const html = fs.readFileSync(file, "utf8");
const js = html.split("<script>")[1].split("</script>")[0];
const mem = {};
globalThis.localStorage = { getItem: k => mem[k] ?? null, setItem: (k, v) => { mem[k] = String(v); } };
globalThis.confirm = () => true;

function boot() {
  const els = {};
  const mk = id => els[id] ||= {
    id, innerHTML: "", textContent: "", value: "", h: {},
    addEventListener(t, f) { this.h[t] = f; }, insertAdjacentHTML(_, h) { this.innerHTML += h; },
    set onclick(f) { this.h.click = f; },
  };
  const ths = ["path", "priority", "date"].map(k => ({ dataset: { k }, textContent: k, innerHTML: "", addEventListener() {} }));
  globalThis.document = { getElementById: mk, querySelectorAll: () => ths };
  new Function(js)();
  return els;
}
const fail = msg => { console.error("FAIL: " + msg); process.exit(1); };
const progress = els => els.progress.innerHTML.replace(/<[^>]+>/g, "").replace("Clear all ticks", "").trim();
const rowsOf = els => [...els.tb.innerHTML.matchAll(/<tr class="main[^"]*" data-p="([^"]+)"/g)].map(m => m[1]);

let els = boot();
const rows = rowsOf(els);
const boxes = (els.tb.innerHTML.match(/data-row="/g) || []).length;
if (!rows.length) fail("no rows rendered");
if (boxes !== rows.length) fail(`${rows.length} rows but ${boxes} row checkboxes`);
els.expand.h.click({});
const details = (els.tb.innerHTML.match(/<tr class="detail"/g) || []).length;
if (details !== rows.length) fail(`expand all opened ${details} of ${rows.length} rows`);
els.expand.h.click({});
const target = rows[0];
els.tb.h.change({ target: { dataset: { row: target.replace(/&quot;/g, '"').replace(/&amp;/g, "&") }, checked: true } });
const key = Object.keys(mem).find(k => k.endsWith("-audit-ticks-v1"));
if (!key) fail("ticks were not stored");
const after = progress(els);
els = boot();
if (progress(els) !== after) fail(`ticks did not survive a reload (${after} vs ${progress(els)})`);
els.show.h.click({ target: { closest: () => ({ dataset: { s: "done" } }) } });
if (rowsOf(els).length !== 1) fail(`Done view shows ${rowsOf(els).length} rows, expected 1`);
console.log(`ok: ${rows.length} rows, all tickable and expandable; ${after}; storage key ${key}`);
