// Pyodide smoke for the npm package's Node side (js/src/node.ts, node-worker.ts and
// handler.ts): the real pydiggs in a Node worker thread, from the npm `pyodide` package,
// and served over pyDIGGS's HTTP API by the Fetch handler. It checks that
//   - PydiggsNode loads the pinned Pyodide in a worker thread, installs the wheel from
//     a path on disk, keeps the downloaded packages in packageCacheDir, and reports its
//     load stages in order;
//   - every validate and read equals CPython's document (goldens from cases.py);
//   - PydiggsHttpClient, talking to createPydiggsHandler(PydiggsNode), gets the same
//     documents, so a JavaScript server can stand in for `pydiggs serve --http`: SARIF,
//     a subset of checks, one node's tables, versions, the rules and one rule included;
//   - a limit above the browser's 25 MiB is honoured on a server;
//   - a read past timeoutMs is interrupted and the worker thread kept; a validation past
//     it fails with code "timeout" too, and the next document gets the same answers;
//   - with startupSnapshotDir, the first start saves a snapshot of the runtime and the
//     next one restores it, and both give CPython's answers.
//
//   cd tests/pyodide && npm ci --ignore-scripts
//   uv build --wheel && uv run --no-sync python tests/pyodide/cases.py goldens.json
//   node tests/pyodide/node-smoke.mjs --wheel dist/pydiggs-X.Y.Z-py3-none-any.whl --goldens goldens.json
//
// Node runs the TypeScript sources directly (type stripping, Node 24 or later), in the
// worker thread too. Pyodide fetches lxml and micropip from its CDN on first start.

import assert from "node:assert/strict";
import { mkdtempSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import { PydiggsHttpClient } from "../../js/src/http.ts";
import { conversionOutput, createPydiggsHandler, PydiggsNode } from "../../js/src/node.ts";

const here = dirname(fileURLToPath(import.meta.url));
const { values: args } = parseArgs({
  options: { wheel: { type: "string" }, goldens: { type: "string" } },
});
assert.ok(args.wheel && args.goldens, "usage: node-smoke.mjs --wheel PATH --goldens PATH");

const facts = JSON.parse(readFileSync(join(here, "pyodide-facts.json"), "utf8"));
const goldens = JSON.parse(readFileSync(args.goldens, "utf8"));
const FIXTURES = ["casing_units.xml", "markup_in_value.xml"];
const MiB = 1024 * 1024;

const started = performance.now();
const elapsed = () => `${((performance.now() - started) / 1000).toFixed(1)} s`;

const cache = mkdtempSync(join(tmpdir(), "pyodide-packages-"));
const stages = [];
const node = new PydiggsNode({
  workerUrl: new URL("../../js/src/node-worker.ts", import.meta.url),
  pyodideModule: join(here, "node_modules", "pyodide", "pyodide.mjs"),
  pydiggsWheelPath: resolve(args.wheel),
  packageCacheDir: cache,
  maxBytes: 64 * MiB,
  onProgress: (stage) => stages.push(stage),
});

try {
  // 1. Loading.
  const versions = await node.ready;
  const wheelVersion = /pydiggs-([^-]+)-py3-none-any\.whl$/.exec(args.wheel)[1];
  assert.deepEqual(versions, { pyodide: facts.pyodide, pydiggs: wheelVersion, lxml: facts.lxml });
  assert.deepEqual(stages, ["runtime", "packages", "pydiggs", "warm-up"]);
  assert.ok(readdirSync(cache).length > 0, `packageCacheDir ${cache} stayed empty`);
  console.log(`ok  PydiggsNode ready in a worker thread: pyodide ${versions.pyodide}, pydiggs ${versions.pydiggs} (${elapsed()})`);
  console.log(`ok  packages cached in packageCacheDir: ${readdirSync(cache).join(", ")}`);

  // 2. The engine directly, against CPython.
  for (const name of FIXTURES) {
    const data = readFileSync(join(here, "fixtures", name));
    assert.deepEqual(await node.validate(data, { name }), JSON.parse(goldens[name]));
    assert.deepEqual(await node.read(data, { name }), JSON.parse(goldens[`read:${name}`]));
    console.log(`ok  PydiggsNode ${name}: validate and read equal CPython's`);
  }

  // 3. Over HTTP: the Fetch handler, called by the package's own HTTP client.
  const handle = createPydiggsHandler(node, { basePath: "/api/pydiggs", maxBodyBytes: 64 * MiB });
  const fetch = async (input, init) => handle(new Request(new URL(String(input), "http://app.test"), init));
  const client = new PydiggsHttpClient({ baseUrl: "/api/pydiggs", fetch });
  assert.equal(await client.ready(), true);
  for (const name of FIXTURES) {
    const data = readFileSync(join(here, "fixtures", name));
    assert.deepEqual(await client.validate(data, { name }), JSON.parse(goldens[name]));
    assert.deepEqual(await client.read(data, { name }), JSON.parse(goldens[`read:${name}`]));
    assert.deepEqual(await client.validateSarif(data, { name }), JSON.parse(goldens[`sarif:${name}`]));
    assert.deepEqual(await client.validate(data, { name, checks: ["structure", "schema"] }), JSON.parse(goldens[`checks:${name}`]));
    assert.deepEqual(
      await client.read(data, { name, results: ["ATTERBERG_B-01_4.0"] }),
      JSON.parse(goldens[`select:${name}`]),
    );
    console.log(`ok  handler + PydiggsHttpClient ${name}: findings, model, SARIF, checks and select equal CPython's`);
  }
  assert.deepEqual(await client.versions(), JSON.parse(goldens.versions));
  assert.deepEqual(await client.listRules({ step: "schema" }), JSON.parse(goldens["rules:schema"]));
  const explained = JSON.parse(goldens.explain);
  assert.deepEqual(await client.explainRule(explained.id), explained);
  console.log("ok  handler + PydiggsHttpClient: versions, rules and one rule equal CPython's");

  // AGS4 over HTTP: conversion, and a check with a dictionary (a multipart upload).
  const ags = readFileSync(join(here, "fixtures", "site_tier_a.ags"));
  const conversion = await client.convert(ags, { name: "site_tier_a.ags" });
  assert.deepEqual(conversion, JSON.parse(goldens["service-convert:site_tier_a.ags"]));
  assert.equal(new TextDecoder().decode(await conversionOutput(conversion)), goldens["convert:site_tier_a.ags"]);
  // And back to AGS4 (pyDIGGS 1.11): raw DIGGS XML with to=ags4 and the AGS4 version.
  for (const agsVersion of ["4.2", "4.1.1"]) {
    const back = await client.convert(goldens["convert:site_tier_a.ags"], { name: "site_tier_a.xml", to: "ags4", agsVersion });
    assert.deepEqual(back, JSON.parse(goldens[`service-to-ags4:${agsVersion}:site_tier_a.ags`]));
    assert.equal(new TextDecoder().decode(await conversionOutput(back)), goldens[`to-ags4:${agsVersion}:site_tier_a.ags`]);
  }
  const checked = readFileSync(join(here, "fixtures", "c2_user_group.ags"));
  const dictionary = readFileSync(join(here, "fixtures", "c2_dictionary.ags"));
  assert.deepEqual(
    await client.checkAgs4(checked, { name: "c2_user_group.ags", dictionary }),
    JSON.parse(goldens["ags4:c2_user_group.ags"]),
  );
  assert.deepEqual(
    await client.checkAgs4Sarif(checked, { name: "c2_user_group.ags", dictionary }),
    JSON.parse(goldens["ags4-sarif:c2_user_group.ags"]),
  );
  const capabilities = await client.capabilities();
  assert.equal(capabilities.pydiggs_version, JSON.parse(goldens.capabilities).pydiggs_version);
  console.log("ok  handler + PydiggsHttpClient: convert both ways, AGS4 check with a dictionary (multipart), SARIF and capabilities equal CPython's");
  await assert.rejects(client.read("<Diggs><unclosed></Diggs>"), (error) => error.code === "invalid-document" && error.problem.kind === "malformed");
  await assert.rejects(client.validate("<Diggs/>", { checks: ["nope"] }), (error) => error.code === "invalid-parameter" && error.problem.errors[0].parameter === "checks");
  console.log("ok  handler: pydiggs's own problems for a malformed document and an unknown check");

  // 4. A server may take more than the browser's 25 MiB.
  const big = Buffer.concat([
    Buffer.from('<?xml version="1.0"?>\n<Diggs xmlns="http://diggsml.org/schemas/2.6"><!--'),
    Buffer.alloc(30 * MiB, 0x20),
    Buffer.from("--></Diggs>"),
  ]);
  const findings = await node.validate(big, { name: "big.xml" });
  assert.equal(findings.files[0].path, "big.xml");
  console.log(`ok  a ${(big.byteLength / MiB).toFixed(0)} MiB document is validated on a server (${elapsed()})`);
} finally {
  node.terminate();
}

// 5. The timeout: a document with many features takes seconds, so a 1 s limit stops it.
// Reading is Python, so the interrupt stops it and the worker thread is kept; validation
// spends most of its time in lxml's C code (schematron), which finishes its step first,
// so past the grace period its thread may be replaced instead.
const slowDoc = (() => {
  const parts = ['<?xml version="1.0"?>\n<Diggs xmlns="http://diggsml.org/schemas/2.6" xmlns:gml="http://www.opengis.net/gml/3.2">\n'];
  for (let i = 1; i <= 40000; i++) {
    parts.push(`<samplingFeature><Borehole gml:id="BH-${i}"><totalMeasuredDepth uom="ft">-1</totalMeasuredDepth></Borehole></samplingFeature>\n`);
  }
  parts.push("</Diggs>\n");
  return Buffer.from(parts.join(""));
})();
const timedOptions = {
  workerUrl: new URL("../../js/src/node-worker.ts", import.meta.url),
  pyodideModule: join(here, "node_modules", "pyodide", "pyodide.mjs"),
  pydiggsWheelPath: resolve(args.wheel),
  packageCacheDir: cache,
  timeoutMs: 1000,
};
const sample = () => readFileSync(join(here, "fixtures", FIXTURES[0]));
// The read stops some 30 ms after it is asked to, but a CI machine that stalled once took
// longer than the default grace period of 2 s, and the thread was replaced. A long grace
// period takes the machine's speed out of it and hides nothing: a read that is not
// interrupted runs to its end and answers, and then there is no "timeout" to catch.
const patient = new PydiggsNode({ ...timedOptions, interruptGraceMs: 120_000 });
try {
  await patient.ready;
  assert.equal(patient.interruptible, true);
  const slowRead = patient.read(slowDoc, { name: "slow.xml" });
  const afterRead = patient.validate(sample(), { name: FIXTURES[0] });
  await assert.rejects(slowRead, (error) => error.code === "timeout", "the read was not interrupted");
  assert.equal(patient.restarts, 0, "an interrupted read keeps its worker thread");
  assert.deepEqual(await afterRead, JSON.parse(goldens[FIXTURES[0]]));
  console.log(`ok  a read past timeoutMs was interrupted; the same thread answered the next document (${elapsed()})`);
} finally {
  patient.terminate();
}
const timed = new PydiggsNode(timedOptions); // the default grace period
try {
  await timed.ready;
  const slow = timed.validate(slowDoc, { name: "slow.xml" });
  const after = timed.validate(sample(), { name: FIXTURES[0] });
  await assert.rejects(slow, (error) => error.code === "timeout");
  console.log(`ok  a ${(slowDoc.byteLength / MiB).toFixed(1)} MiB validation past timeoutMs fails with code "timeout" (${elapsed()})`);
  assert.deepEqual(await after, JSON.parse(goldens[FIXTURES[0]]));
  assert.equal(timed.status, "ready");
  console.log(`ok  the next document equals CPython's (${timed.restarts === 0 ? "same thread" : "fresh thread"}, ${elapsed()})`);
} finally {
  timed.terminate();
}
// 6. The start-up snapshot (experimental): saved by the first start, restored by the next.
const snapshots = mkdtempSync(join(tmpdir(), "pyodide-snapshot-"));
for (const round of ["saves the snapshot", "restores it", "replaces a corrupt one"]) {
  if (round === "replaces a corrupt one") {
    // A damaged file must cost only the time it saves: a normal start, and a new snapshot.
    const file = readdirSync(snapshots).find((f) => f.endsWith(".snapshot"));
    writeFileSync(join(snapshots, file), Buffer.from("not a snapshot"));
  }
  const began = performance.now();
  const snap = new PydiggsNode({
    workerUrl: new URL("../../js/src/node-worker.ts", import.meta.url),
    pyodideModule: join(here, "node_modules", "pyodide", "pyodide.mjs"),
    pydiggsWheelPath: resolve(args.wheel),
    packageCacheDir: cache,
    startupSnapshotDir: snapshots,
  });
  try {
    await snap.ready;
    const readyMs = performance.now() - began;
    const name = FIXTURES[1];
    const data = readFileSync(join(here, "fixtures", name));
    assert.deepEqual(await snap.validate(data, { name }), JSON.parse(goldens[name]));
    assert.deepEqual(await snap.read(data, { name }), JSON.parse(goldens[`read:${name}`]));
    const saved = readdirSync(snapshots).filter((f) => f.endsWith(".snapshot"));
    assert.equal(saved.length, 1);
    assert.ok(statSync(join(snapshots, saved[0])).size > 1024 * 1024, "a real snapshot is on disk");
    console.log(`ok  startupSnapshotDir: the start that ${round} was ready in ${(readyMs / 1000).toFixed(1)} s, answers equal CPython's`);
  } finally {
    snap.terminate();
  }
}
console.log(`node smoke passed (${elapsed()})`);
