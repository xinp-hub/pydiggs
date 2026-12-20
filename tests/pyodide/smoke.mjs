// Pyodide smoke for pydiggs (brief D10): install the locally built wheel into the pinned
// Pyodide under Node, with deps=False as a browser page would, and check that
//   - the wheel is pure (py3-none-any) and installs from the Emscripten filesystem;
//   - the running Pyodide matches pyodide-facts.json (Pyodide, CPython and lxml versions);
//   - every report is byte-identical to CPython's (goldens from cases.py, same checkout);
//   - HTML in an element value comes back verbatim, as data;
//   - an AGS4 fixture converts to the same DIGGS bytes as on CPython, that DIGGS converts
//     back to the same AGS4 bytes (4.2 and 4.1.1), and the service layer's conversion
//     results carry exactly those bytes (and the same residual file);
//   - an official DIGGS 3.0 example becomes the same tables package as on CPython, and
//     that package the same DIGGS file (the tables profile, through the service layer);
//   - the core path (import, warm_up, validation) executed no import of rich,
//     multiprocessing, fastapi, mcp or subprocess, and started no thread;
//   - the bundled UoM dictionary is on the Emscripten filesystem and in use;
//   - the 25 MiB limit refuses a larger document.
//
//   cd tests/pyodide && npm ci --ignore-scripts
//   uv build --wheel && uv run --no-sync python tests/pyodide/cases.py goldens.json
//   node tests/pyodide/smoke.mjs --wheel dist/pydiggs-X.Y.Z-py3-none-any.whl --goldens goldens.json
//
// Pyodide fetches lxml and micropip from its CDN and checks each against the sha256 in
// its pyodide-lock.json, so this needs network access.

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import { loadPyodide } from "pyodide";

const here = dirname(fileURLToPath(import.meta.url));
const { values: args } = parseArgs({
  options: { wheel: { type: "string" }, goldens: { type: "string" } },
});
assert.ok(args.wheel && args.goldens, "usage: smoke.mjs --wheel PATH --goldens PATH");

const facts = JSON.parse(readFileSync(join(here, "pyodide-facts.json"), "utf8"));
const lockBytes = readFileSync(join(here, "node_modules/pyodide/pyodide-lock.json"));
assert.equal(facts.lockSri, "sha384-" + createHash("sha384").update(lockBytes).digest("base64"), "Pyodide lock pin drift");
const goldens = JSON.parse(readFileSync(args.goldens, "utf8"));
const wheelName = basename(args.wheel);
const wheelMatch = /^pydiggs-([^-]+)-py3-none-any\.whl$/.exec(wheelName);
assert.ok(wheelMatch, `not a pure pydiggs wheel: ${wheelName}`);
const MARKUP = '<img src=x onerror="alert(document.domain)">';

const started = performance.now();
const elapsed = () => `${((performance.now() - started) / 1000).toFixed(1)} s`;

const pyodide = await loadPyodide();
assert.equal(pyodide.version, facts.pyodide, "pyodide-facts.json names another Pyodide");
await pyodide.loadPackage(["lxml", "micropip"], { messageCallback: () => {} });
console.log(`pyodide ${pyodide.version} ready (${elapsed()})`);

// Everything pydiggs reads comes from the Emscripten filesystem: the wheel, the fixtures
// and the shared cases module. Nothing is mounted from the host.
const FS = pyodide.FS;
FS.mkdirTree("/smoke/fixtures");
FS.writeFile(`/smoke/${wheelName}`, readFileSync(args.wheel));
FS.writeFile("/smoke/cases.py", readFileSync(join(here, "cases.py")));
for (const name of readdirSync(join(here, "fixtures"))) {
  FS.writeFile(`/smoke/fixtures/${name}`, readFileSync(join(here, "fixtures", name)));
}
// The official DIGGS 3.0 example of the tables cases (cases.TABLES_FIXTURE).
const TABLES_FIXTURE = "Borehole-CPT_Example_Annotated.xml";
FS.mkdirTree("/smoke/official");
FS.writeFile(`/smoke/official/${TABLES_FIXTURE}`, readFileSync(join(here, "..", "fixtures", "official", "3.0", TABLES_FIXTURE)));

const micropip = pyodide.pyimport("micropip");
await micropip.install.callKwargs(`emfs:/smoke/${wheelName}`, { deps: false });
// The import watcher goes in before pydiggs is first imported.
pyodide.runPython(`
import sys
sys.path.insert(0, "/smoke")
import cases
cases.watch_imports()
import pydiggs
pydiggs.warm_up()
`);
console.log(`pydiggs ${wheelMatch[1]} installed with deps=False and warmed up (${elapsed()})`);

const out = JSON.parse(
  pyodide.runPython(`
import json
results = cases.run("/smoke/fixtures", "/smoke/official")
refused = None
try:
    import pydiggs
    pydiggs.validate_bytes(b" " * (cases.MAX_BYTES + 1), max_bytes=cases.MAX_BYTES)
except pydiggs.InstanceReadError as exc:
    refused = type(exc).__name__
json.dumps({"results": results, "probe": cases.probe(), "refused": refused})
`),
);

// 1. Byte equality with CPython, per document.
assert.deepEqual(Object.keys(out.results).sort(), Object.keys(goldens).sort());
for (const [name, text] of Object.entries(out.results)) {
  const got = Buffer.from(text, "utf8");
  const want = Buffer.from(goldens[name], "utf8");
  assert.ok(got.equals(want), `${name}: Pyodide output differs from CPython's`);
  console.log(`ok  ${name}: ${got.length} bytes identical to CPython`);
}

// 2. Markup in an element value is data: it reaches a message unchanged.
const markupDoc = JSON.parse(out.results["markup_in_value.xml"]);
const hits = markupDoc.files[0].findings.filter((f) => f.message.includes(MARKUP));
assert.equal(hits.length, 1, "the markup must reach exactly one finding message verbatim");
console.log(`ok  markup round-trips verbatim in ${hits[0].rule_id}: ${JSON.stringify(MARKUP)}`);

// 2b. The read API: read_bytes(...).to_json() is one string, a diggs-model 1.0 document.
const readNames = Object.keys(out.results).filter((name) => name.startsWith("read:"));
assert.ok(readNames.length > 0, "no read:<fixture> result");
for (const name of readNames) {
  const model = JSON.parse(out.results[name]);
  assert.equal(model.schema_version, "1.0", `${name}: not a diggs-model 1.0 document`);
  assert.equal(model.complete, true, `${name}: the read did not finish`);
  assert.equal(model.source.name, name.slice("read:".length));
}
console.log(`ok  ${readNames.length} diggs-model documents parse in JavaScript`);

// 2b-diff. Model comparison (pyDIGGS 1.12; stable from 1.13): pydiggs.diff.compare(...).to_json()
// is a diggs-diff 1.0 document. Byte equality is step 1; here, a file equals itself and not the other one.
const diffNames = Object.keys(out.results).filter((name) => name.startsWith("diff:"));
assert.equal(diffNames.length, 2, "expected two diff:<old>:<new> results");
for (const name of diffNames) {
  const [, oldName, newName] = name.split(":");
  const diff = JSON.parse(out.results[name]);
  assert.equal(diff.format, "diggs-diff", `${name}: not a diggs-diff document`);
  assert.equal(diff.schema_version, "1.0");
  assert.equal(diff.complete, true, `${name}: the comparison did not finish`);
  assert.equal(diff.identical, oldName === newName, `${name}: identical is wrong`);
}
console.log(`ok  ${diffNames.length} diggs-diff documents: a file equals itself and differs from the other`);

// 2c. AGS4: the conversion and the check (pyDIGGS 1.10). Byte equality is step 1; here,
// the service result (what the HTTP API and the sidecar send) carries the same XML.
const convertNames = Object.keys(out.results).filter((name) => name.startsWith("convert:"));
assert.ok(convertNames.length > 0, "no convert:<fixture> result");
for (const name of convertNames) {
  const fixture = name.slice("convert:".length);
  const xml = Buffer.from(out.results[name], "utf8");
  assert.ok(xml.subarray(0, 5).equals(Buffer.from("<?xml")), `${name}: not XML`);
  const result = JSON.parse(out.results[`service-convert:${fixture}`]);
  assert.ok(Buffer.from(result.output_base64, "base64").equals(xml), `${fixture}: service bytes differ`);
  assert.equal(result.diggs_version, "3.0.0");
  const residual = Buffer.from(out.results[`residual:${fixture}`], "utf8");
  assert.ok(Buffer.from(result.residual_base64, "base64").equals(residual), `${fixture}: residual differs`);
  const check = JSON.parse(out.results[`ags4-check:${fixture}`]);
  assert.equal(check.files[0].format, "ags4", `${fixture}: not an AGS4 report`);
  console.log(`ok  ${fixture}: ${xml.length} bytes of DIGGS ${result.diggs_version}, as on CPython`);
  // DIGGS to AGS4: the same AGS4 bytes as CPython (step 1), carried by the service result.
  for (const version of ["4.2", "4.1.1"]) {
    const ags = Buffer.from(out.results[`to-ags4:${version}:${fixture}`], "utf8");
    assert.ok(ags.subarray(0, 9).equals(Buffer.from('"GROUP","')), `${fixture}: not AGS4`);
    const back = JSON.parse(out.results[`service-to-ags4:${version}:${fixture}`]);
    assert.equal(back.to, "ags4");
    assert.equal(back.ags_version, version);
    assert.equal(back.residual_base64, null);
    assert.ok(Buffer.from(back.output_base64, "base64").equals(ags), `${fixture} ${version}: service bytes differ`);
    console.log(`ok  ${fixture}: back to ${ags.length} bytes of AGS4 ${version}, as on CPython`);
  }
}

// 3. The interpreter after validation, reading and conversion.
const p = out.probe;
assert.equal(p.python, facts.python, "pyodide-facts.json names another CPython");
assert.equal(p.lxml, facts.lxml, "pyodide-facts.json names another lxml");
assert.equal(p.pydiggs, wheelMatch[1], "the installed pydiggs is not the wheel's version");
assert.deepEqual(p.forbidden_imported, {}, `forbidden imports: ${JSON.stringify(p.forbidden_imported)}`);
assert.deepEqual(p.forbidden_loaded, [], `forbidden modules loaded: ${p.forbidden_loaded}`);
assert.equal(p.threads, 1, "the core path started a thread");
assert.ok(p.uom_present, `UoM dictionary missing at ${p.uom_path}`);
assert.ok(p.uom_units > 100, `UoM dictionary loaded only ${p.uom_units} units`);
assert.ok(Math.abs(p.inch_in_mm - 25.4) < 1e-9, `1 in = ${p.inch_in_mm} mm`);
assert.equal(out.refused, "InstanceReadError", "a document over 25 MiB was not refused");
console.log(`ok  CPython ${p.python}, lxml ${p.lxml}, pydiggs ${p.pydiggs}`);
console.log("ok  no import of rich, multiprocessing, fastapi, mcp, pandas, pyproj, subprocess or networking; 1 thread");
console.log(`ok  UoM dictionary: ${p.uom_units} units from ${p.uom_path}`);
console.log("ok  a document over 25 MiB is refused (InstanceReadError)");
console.log(`pyodide smoke passed (${elapsed()})`);
