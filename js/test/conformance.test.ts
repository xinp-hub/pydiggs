// The conformance suite (preview) on the surfaces that run pyDIGGS itself: the worker
// engines (PydiggsBrowser, and the worker core that runs pyDIGGS) and the pool, each
// against a fake of the layer below it. pyDIGGS has no HTTP route for the suite, so the
// HTTP client and the hybrid have no conformance methods (js/test/coverage.test.ts).
// The real glue runs in tests/pyodide/worker-smoke.mjs: a challenge made, graded and
// verified on the pinned Pyodide, a pairwise one from its ZIP, compared with CPython's.

import assert from "node:assert/strict";
import { test } from "node:test";

import { PydiggsBrowser, type WorkerLike } from "../src/browser.ts";
import type { ConformanceChallenge, ConformanceGradeResult } from "../src/conformance.ts";
import { conversionOutput } from "../src/convert.ts";
import { PydiggsHttpClient } from "../src/http.ts";
import { PydiggsHybrid } from "../src/hybrid.ts";
import { PydiggsPool, type PoolEngine } from "../src/pool.ts";
import type { ReplyMessage } from "../src/protocol.ts";
import { createWorkerCore, type PyCallable, type PyodideLike } from "../src/worker-core.ts";

const tick = () => new Promise((resolve) => setImmediate(resolve));
const ZIP = new Uint8Array([0x50, 0x4b, 0x03, 0x04]);
const XML = new TextEncoder().encode("<Diggs/>");
const EVIDENCE = new TextEncoder().encode('{"format": "diggs-conformance"}');

const sha256 = async (bytes: Uint8Array): Promise<string> =>
  [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes as Uint8Array<ArrayBuffer>))]
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");

const CHALLENGE = {
  class_id: "spt-export",
  title: "SPT export",
  direction: "export",
  seed: "demo",
  token: "t",
  id: "i",
  folder: "spt-export-demo",
  files: ["README.md", "challenge.json"],
  manifest: "{}",
  readme: "# r",
  output_base64: btoa("PK"),
  output_sha256: "",
} as ConformanceChallenge;

const GRADED = {
  passed: true,
  evidence: { format: "diggs-conformance", schema_version: "1.0-beta.3", suite_version: "1.0-beta.3", verdict: "pass", tier: "self-tested" },
  evidence_json: "{}\n",
  report_html: "<!doctype html>",
} as ConformanceGradeResult;

class FakeWorker implements WorkerLike {
  onmessage: ((event: MessageEvent) => unknown) | null = null;
  onerror: ((event: ErrorEvent) => unknown) | null = null;
  posted: { message: any; transfer: Transferable[] | undefined }[] = [];
  postMessage(message: unknown, transfer?: Transferable[]): void {
    this.posted.push({ message, transfer });
  }
  terminate(): void {}
  reply(data: unknown): void {
    this.onmessage?.({ data } as MessageEvent);
  }
}

// --- the worker: page side --------------------------------------------------------------

test("PydiggsBrowser sends each conformance request with its files, and leaves an unnamed submission to pyDIGGS", async () => {
  const worker = new FakeWorker();
  const client = new PydiggsBrowser({ createWorker: () => worker, maxBytes: 100 });
  const answers: Promise<unknown>[] = [
    client.conformanceClasses(),
    client.conformanceNew({ classId: "spt-export", product: "MyLog", version: "4.2", seed: "demo" }, { timeBudgetSeconds: 30 }),
    client.conformanceNew({ classId: "spt-import", product: "P", version: "1", fromExport: { evidence: EVIDENCE, export: XML } }),
    client.conformanceReference(ZIP),
    client.conformanceGrade(ZIP, new File([XML], "mine.xml")),
    client.conformanceGrade(ZIP, XML, { name: "named.xml" }),
    client.conformanceVerify(EVIDENCE, ZIP, XML),
  ];
  const seen: any[] = [];
  for (let i = 0; i < answers.length; i++) {
    await tick();
    await tick();
    const { message, transfer } = worker.posted.at(-1)!;
    seen.push(message);
    // Every file goes as a buffer of its own, transferred.
    assert.deepEqual(
      transfer,
      [message.data, message.newData, message.evidence].filter((buffer) => buffer !== undefined),
    );
    worker.reply({ id: message.id, type: "result", document: { i } });
    await answers[i];
  }
  const size = (buffer?: ArrayBuffer) => buffer?.byteLength;
  assert.deepEqual(
    seen.map((m) => [m.type, m.name, m.parameters, size(m.data), size(m.newData), size(m.evidence)]),
    [
      ["conformance-classes", undefined, undefined, undefined, undefined, undefined],
      [
        "conformance-new",
        undefined,
        { time_budget: 30, class_id: "spt-export", product: "MyLog", version: "4.2", seed: "demo" },
        undefined,
        undefined,
        undefined,
      ],
      ["conformance-new", undefined, { class_id: "spt-import", product: "P", version: "1" }, 8, undefined, 31],
      ["conformance-reference", undefined, undefined, 4, undefined, undefined],
      ["conformance-grade", "mine.xml", undefined, 4, 8, undefined],
      ["conformance-grade", "named.xml", undefined, 4, 8, undefined],
      ["conformance-verify", undefined, undefined, 4, 8, 31],
    ],
  );
  assert.ok(seen.every((message) => message.newName === undefined), "a submission's name goes in name");
  assert.deepEqual(await Promise.all(answers), seen.map((_, i) => ({ i })));
});

test("timeBudgetSeconds is checked before anything is sent", async () => {
  const worker = new FakeWorker();
  const client = new PydiggsBrowser({ createWorker: () => worker, maxBytes: 100 });
  for (const timeBudgetSeconds of [0, -1, Number.NaN, Number.POSITIVE_INFINITY, 86_401]) {
    for (const call of [
      client.conformanceNew({ classId: "spt-export", product: "P", version: "1" }, { timeBudgetSeconds }),
      client.conformanceReference(ZIP, { timeBudgetSeconds }),
      client.conformanceGrade(ZIP, XML, { timeBudgetSeconds }),
      client.conformanceVerify(EVIDENCE, ZIP, XML, { timeBudgetSeconds }),
    ]) {
      const error = (await call.catch((caught: unknown) => caught)) as { problem?: { code: string; errors?: unknown } };
      assert.equal(error.problem?.code, "invalid-parameter", String(timeBudgetSeconds));
      assert.deepEqual(error.problem?.errors, [
        { parameter: "time_budget", problem: "must be a positive number of seconds, at most 86400" },
      ]);
    }
  }
  await tick();
  assert.equal(worker.posted.length, 1, "nothing was sent but the configuration");
});

test("PydiggsBrowser holds the challenge, the submission and an export to maxBytes", async () => {
  const worker = new FakeWorker();
  const client = new PydiggsBrowser({ createWorker: () => worker, maxBytes: 10 });
  const big = new Uint8Array(11);
  for (const call of [
    client.conformanceReference(big),
    client.conformanceGrade(ZIP, big),
    client.conformanceGrade(big, XML),
    client.conformanceVerify(EVIDENCE, ZIP, big),
    client.conformanceNew({ classId: "spt-import", product: "P", version: "1", fromExport: { evidence: EVIDENCE, export: big } }),
  ]) {
    const error = await call.catch((caught: unknown) => caught);
    assert.equal((error as { problem?: { code: string } }).problem?.code, "input-too-large");
  }
  await tick();
  assert.equal(worker.posted.length, 1, "nothing was sent");
});

test("conversionOutput reads a challenge's ZIP and a reference file, checked against their sha256", async () => {
  const zip = { ...CHALLENGE, output_sha256: await sha256(new TextEncoder().encode("PK")) };
  assert.deepEqual([...(await conversionOutput(zip))], [0x50, 0x4b]);
  await assert.rejects(conversionOutput({ ...CHALLENGE, output_sha256: "0".repeat(64) }), /sha256/);
});

// --- the worker: pyDIGGS side -------------------------------------------------------------

test("the worker core passes conformance requests to the glue, with the evidence, held to the limit", async () => {
  const log: string[] = [];
  const replies: ReplyMessage[] = [];
  const callable = (fn: (...args: any[]) => unknown): PyCallable =>
    Object.assign(fn, { callKwargs: async (...args: unknown[]) => fn(...args) });
  const run = (
    kind: string,
    data: Uint8Array | undefined,
    name: string,
    max: number,
    parameters: string,
    _dictionary: unknown,
    second: Uint8Array | undefined,
    _secondName: string,
    evidence: Uint8Array | undefined,
  ) => {
    log.push(`${kind} [${name}] ${data?.byteLength ?? "-"} ${second?.byteLength ?? "-"} ${evidence?.byteLength ?? "-"} ${max} ${parameters}`);
    return `D${JSON.stringify(GRADED)}`;
  };
  const pyodide: PyodideLike = {
    version: "314.0.7",
    loadPackage: async () => {},
    pyimport: () => ({}),
    runPython: () => {},
    globals: {
      get: (name: string) => (name === "versions" ? JSON.stringify({ pydiggs: "1.19.0", lxml: "6.1.3" }) : callable(run)),
    },
    unpackArchive: () => {},
    FS: { mkdirTree: () => {}, writeFile: () => {}, readFile: () => new Uint8Array() },
  };
  const handle = createWorkerCore({
    post: (message) => void (message.type !== "progress" && replies.push(message)),
    loadPyodide: async () => pyodide,
    pin: null,
    fetch: (async () => new Response("")) as unknown as typeof globalThis.fetch,
  });
  handle({ type: "init", maxBytes: 100, pydiggsWheelUrl: "emfs:/pydiggs-1.19.0-py3-none-any.whl" });
  handle({ id: 1, type: "conformance-classes" });
  handle({ id: 2, type: "conformance-new", parameters: { class_id: "spt-export" } });
  handle({ id: 3, type: "conformance-new", data: new ArrayBuffer(8), evidence: new ArrayBuffer(3) });
  handle({ id: 4, type: "conformance-grade", name: "mine.xml", data: new ArrayBuffer(4), newData: new ArrayBuffer(8) });
  handle({ id: 5, type: "conformance-verify", data: new ArrayBuffer(4), newData: new ArrayBuffer(8), evidence: new ArrayBuffer(3) });
  handle({ id: 6, type: "conformance-grade", data: new ArrayBuffer(4), newData: new ArrayBuffer(101) });
  handle({ id: 7, type: "conformance-new", data: new ArrayBuffer(101), evidence: new ArrayBuffer(3) });
  // Malformed messages are dropped, as the client never sends them.
  handle({ id: 8, type: "conformance-reference" });
  handle({ id: 9, type: "conformance-grade", data: new ArrayBuffer(4) });
  handle({ id: 10, type: "conformance-verify", data: new ArrayBuffer(4), newData: new ArrayBuffer(8) });
  await new Promise((resolve) => setTimeout(resolve, 60));
  assert.deepEqual(log, [
    // A kind with no file is given the default name, as capabilities is; it is not used.
    "conformance-classes [input.xml] - - - 100 ",
    'conformance-new [] - - - 100 {"class_id":"spt-export"}',
    "conformance-new [] 8 - 3 100 ",
    "conformance-grade [mine.xml] 4 8 - 100 ",
    "conformance-verify [] 4 8 3 100 ",
  ]);
  assert.deepEqual(
    replies.slice(1).map((reply) => [reply.type, "id" in reply ? reply.id : 0]),
    [
      ["result", 1],
      ["result", 2],
      ["result", 3],
      ["result", 4],
      ["result", 5],
      ["error", 6],
      ["error", 7],
    ],
  );
  for (const reply of replies.slice(6)) {
    assert.equal((reply as { problem?: { code: string } }).problem?.code, "input-too-large");
  }
});

// --- the pool, and the engines that do not run pyDIGGS -------------------------------------

function poolEngine(log: string[], withConformance = true): PoolEngine {
  const engine = {
    status: "ready",
    pending: 0,
    ready: Promise.resolve({ pyodide: "p", pydiggs: "d", lxml: "l" }),
    terminate() {},
  } as unknown as PoolEngine;
  if (withConformance) {
    engine.conformanceClasses = async () => (log.push("classes"), { classes: [] }) as never;
    engine.conformanceNew = async (request) => (log.push(`new ${request.classId}`), CHALLENGE);
    engine.conformanceReference = async () => (log.push("reference"), { output_name: "r.xml" }) as never;
    engine.conformanceGrade = async (_c, _s, options) => (log.push(`grade ${options?.name}`), GRADED);
    engine.conformanceVerify = async (_e, _c, _s, options) => (log.push(`verify ${options?.name}`), { reproduced: true }) as never;
  }
  return engine;
}

test("a pool runs the conformance methods on an engine, and says so when its engines cannot", async () => {
  const log: string[] = [];
  const pool = new PydiggsPool(() => poolEngine(log), { size: 2 });
  await pool.conformanceClasses();
  assert.equal((await pool.conformanceNew({ classId: "spt-export", product: "P", version: "1" })).folder, "spt-export-demo");
  await pool.conformanceReference(ZIP);
  assert.equal((await pool.conformanceGrade(ZIP, XML, { name: "a.xml" })).passed, true);
  await pool.conformanceVerify(EVIDENCE, ZIP, XML);
  assert.deepEqual(log, ["classes", "new spt-export", "reference", "grade a.xml", "verify undefined"]);
  const old = new PydiggsPool(() => poolEngine(log, false), { size: 1 });
  await assert.rejects(old.conformanceClasses(), /no conformanceClasses/);
  await assert.rejects(old.conformanceGrade(ZIP, XML), /no conformanceGrade/);
});

test("the HTTP client and the hybrid have no conformance methods: pyDIGGS has no route for them", () => {
  for (const prototype of [PydiggsHttpClient.prototype, PydiggsHybrid.prototype]) {
    for (const method of ["conformanceClasses", "conformanceNew", "conformanceReference", "conformanceGrade", "conformanceVerify"]) {
      assert.equal((prototype as unknown as Record<string, unknown>)[method], undefined, method);
    }
  }
});
