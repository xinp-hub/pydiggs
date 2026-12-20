# @pydiggs/client

TypeScript types and thin clients for [pyDIGGS](https://xinp-hub.github.io/pydiggs/),
which validates and reads [DIGGS](https://diggsml.org/) geotechnical XML files.

**This is not a JavaScript port of pyDIGGS.** Validation and reading are always done by
pyDIGGS itself: on a server you run, or in the user's browser on WebAssembly. This
package gives you the types of what comes back and the code to ask for it.

| Import | What it is | Runs |
|---|---|---|
| `@pydiggs/client` | Types for diggs-findings 1.3, diggs-model 1.0 and diggs-diff 1.0 documents | anywhere (types only) |
| `@pydiggs/client/http` | Client for the pyDIGGS HTTP API | Node 22+, Deno, Bun, browsers |
| `@pydiggs/client/browser` | pyDIGGS in a Web Worker; the file never leaves the tab | browsers |
| `@pydiggs/client/hybrid` | The browser when it can, your server when it cannot | browsers |
| `@pydiggs/client/node` | pyDIGGS in a Node worker thread, and a handler serving its HTTP API | Node 22+, with `pyodide` installed |

It has no runtime dependencies and ships as ES modules only.

```bash
npm install @pydiggs/client
```

> **Every string in a findings or model document is untrusted.** Messages, paths and
> identifiers are copied from the validated file, so a crafted file can put any text
> there, including HTML. Write them to a page with `textContent` or DOM nodes, never
> with `innerHTML`, and escape them before they reach a terminal or a prompt.

## Types

```ts
import type { DiggsFindingsDocument, DiggsModelDocument } from "@pydiggs/client";

function errors(document: DiggsFindingsDocument): number {
  return document.files.reduce((sum, file) => sum + file.counts.error, 0);
}
```

The names are those of the `DiggsFindings*`, `DiggsModel*` and `DiggsDiff*` components
in pyDIGGS's OpenAPI document. The types are generated from the JSON Schemas, which are also in the
package for a validator such as Ajv:

```ts
import schema from "@pydiggs/client/schemas/diggs-findings-1.3.schema.json" with { type: "json" };
```

Both formats grow by adding optional fields within 1.x, so ignore fields you do not
know. The model's string vocabularies (`kind`, `relation`, …) are open.

## HTTP client

Start a server with `pydiggs serve --http`, or run the
[container image](https://xinp-hub.github.io/pydiggs/container/).

```ts
import { readFile } from "node:fs/promises";
import { PydiggsHttpClient, PydiggsHttpError } from "@pydiggs/client/http";

const pydiggs = new PydiggsHttpClient({ baseUrl: "http://127.0.0.1:8000" });

const findings = await pydiggs.validate(await readFile("BH-01.xml"), { name: "BH-01.xml" });
console.log(findings.files[0]?.verdict); // "valid", "valid-with-warnings", "not-valid", …

const model = await pydiggs.read(await readFile("BH-01.xml"), { results: "none" });
console.log(model.features.map((feature) => feature.name));
```

- **An invalid document is not an error.** `validate` resolves with findings; read the
  verdict. Only a request that produced no document throws.
- **Comparing two files** (pyDIGGS 1.13 or later) is `diff`; see
  [Comparing two files](#comparing-two-files).
- **Your database to DIGGS and back** (pyDIGGS 1.17 or later, preview) is
  `tablesToDiggs`, `checkTables`, `tablesRoundTrip` and `tablesFromDiggs`; see
  [The tables profile](#the-tables-profile-preview).
- **Errors** are `PydiggsHttpError` with `status`, the problem's `code` (switch on it),
  the whole `problem` document and `retryAfterSeconds`. A busy server answers 503
  `busy` with a retry time.
- **Time limits and cancelling:** pass `signal`, for example `AbortSignal.timeout(30_000)`.
- **Credentials:** pyDIGGS has no authentication; put it behind your own gateway and
  pass `headers` (an object, or a function called for each request).
- **From a browser,** call it through your own server. pyDIGGS refuses cross-site
  requests unless the origin is listed in its `cors_origins`.

The full contract is in the [HTTP API guide](https://xinp-hub.github.io/pydiggs/http-api/).

## Browser

```ts
import { PydiggsBrowser } from "@pydiggs/client/browser";

const pydiggs = new PydiggsBrowser(); // starts loading at once
await pydiggs.ready;                  // a few seconds; requests made earlier wait

input.addEventListener("change", async () => {
  const file = input.files?.[0];
  if (!file) return;
  const findings = await pydiggs.validate(file);
  status.textContent = findings.files[0]?.verdict ?? "";
});
```

The worker downloads Pyodide (about 12 MB), lxml and pydiggs (about 1.5 MB) on the
first visit; the browser caches them. The pydiggs wheel downloads while Pyodide starts,
is checked against the sha256 PyPI published for it, and is unpacked directly, with no
package installer to fetch or run. Requests run one at a time, and a document
may be at most 25 MiB. `signal` stops the wait for one document, and `terminate()` stops
the worker.

It takes what the HTTP client takes, and answers the same way, because both run
pyDIGGS's own service layer:

```ts
await pydiggs.validate(file, { checks: ["structure", "schema"], diggsVersion: "2.6" });
await pydiggs.validate(file, { maxFindings: 1000, timeBudgetSeconds: 20 }); // limits, below
await pydiggs.validateSarif(file);                       // a SARIF 2.1.0 log
await pydiggs.read(file, { results: "none" });           // tables without their values
await pydiggs.read(file, { results: ["ATTERBERG_B-01_4.0"] }); // one test's values, fast
await pydiggs.listRules({ step: "schematron" });
await pydiggs.explainRule("dictionary.5");
await pydiggs.versions();
await pydiggs.capabilities();                           // what this pyDIGGS can do
```

`validate` and `validateSarif` take two limits of their own, on `PydiggsBrowser`,
`PydiggsNode` and a `PydiggsPool` alike:

- `maxFindings`: the most findings reported, a positive whole number. When it is
  reached the list stops, with one `structure.findings-truncated` finding to say so.
  Default: pyDIGGS's own, 10 000.
- `timeBudgetSeconds`: the seconds pyDIGGS may spend, more than 0 and at most 86 400.
  pyDIGGS checks the clock between steps, so a step that has started finishes first.
  Running out is not an error: the findings document comes back with a
  `structure.timeout` error and the verdict `not-valid`. Default: no budget.

A value outside those ranges is refused as `invalid-parameter`, before the document is
sent to the worker. The engine's `timeoutMs` is a different thing: it stops a request
that runs too long, and that request fails with `code: "timeout"`. pyDIGGS's own HTTP
server takes neither limit from a request (they are its settings, `PYDIGGS_MAX_FINDINGS`
and `PYDIGGS_TIMEOUT_S`), so `PydiggsHttpClient` has no such options; set these to your
server's values and a file reads the same in the tab as on the server.

### AGS4: convert both ways and check, in the tab

pyDIGGS converts AGS4 files to DIGGS 3.0.0 and, from 1.11, DIGGS documents to AGS4
(4.2, or 4.1.1 for tools that read only that), and checks AGS4 files against the AGS4
rules. In the browser the file never leaves the device:

```ts
import { conversionOutput, conversionResidual, PydiggsBrowser } from "@pydiggs/client/browser";

const result = await pydiggs.convert(file);              // an AGS4 File
const xml = await conversionOutput(result);              // the DIGGS XML, sha256-checked
const link = document.createElement("a");               // offer it for download
link.href = URL.createObjectURL(new Blob([xml], { type: result.media_type }));
link.download = result.output_name;
link.click();
note.textContent = result.lossless ? "Converted with nothing lost" : "Converted: see the report";
// result.report: findings about the AGS4 source; result.validation: pyDIGGS on the output
const residual = conversionResidual(result);            // AGS4 of what was not converted, or null

const back = await pydiggs.convert(xmlFile, { to: "ags4", agsVersion: "4.1.1" });
const ags = await conversionOutput(back);                // the AGS4 file; back.validation is ags4.check

await pydiggs.checkAgs4(file, { dictionary });           // against a data dictionary
await pydiggs.checkAgs4Sarif(file);                      // as a SARIF 2.1.0 log
```

The same calls exist on `PydiggsNode`, `PydiggsPool`, `PydiggsHybrid` (browser first,
server as fallback) and `PydiggsHttpClient` (`POST /v1/convert`, `POST /v1/ags4/check`),
and `createPydiggsHandler` serves both endpoints. Bytes that are not of the input's
format (AGS4, or DIGGS XML for `to: "ags4"`) are an error with `problem.code`
`invalid-document`. Check `result.lossless` and `result.report` before relying on the
output: every value that could not be carried over is named there.

A refusal is a `PydiggsBrowserError` whose `problem` is pyDIGGS's own: `code`
(`invalid-document`, `invalid-parameter`, `input-too-large`, ...), its fixed `detail`,
and `errors` or `kind` where they apply.

**Time limit.** A document that runs past `timeoutMs` (default 120 s; the largest
document the tab accepts takes about 40 s on a fast laptop) fails with
`code: "timeout"`. On a page served cross-origin isolated
(`Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy:
require-corp`; Safari does not support `credentialless`), the worker is first interrupted, the way Ctrl-C
stops Python, and kept: reading stops at once, validation after the lxml step it is in.
If it has not stopped within `interruptGraceMs` (2 s), or the page is not isolated, the
worker is replaced by a fresh one, loaded from the browser's cache in seconds. An
aborted `signal` interrupts the same way. A worker that dies on a document (out of
memory) is replaced, with `code: "crashed"`. In `PydiggsHybrid`, a timeout or a crash
sends the document to your server if you configured one. `idleTimeoutMs` stops an idle
worker to give its memory back; the next document starts it again.

CI runs the packed package in Chromium, Firefox and WebKit, built by Vite and served
under the Content Security Policy below, and compares every answer with CPython's
(`js/e2e`).

### Making the first visit feel fast

- **Start early.** Create the `PydiggsBrowser` when the page opens, not when the user
  picks a file, so the download overlaps with the user finding their file.
- **Say what is happening.** `onProgress` reports each stage, and `status` says whether
  the worker is `loading`, `ready` or `failed`:

  ```ts
  const pydiggs = new PydiggsBrowser({
    onProgress: (stage) => {
      label.textContent = {
        runtime: "Downloading the validator (first visit only)…",
        packages: "Loading the XML engine…",
        pydiggs: "Installing pyDIGGS…",
        "warm-up": "Preparing the DIGGS schemas…",
      }[stage];
    },
  });
  ```

- **Answer from your server meanwhile,** if your users accept an upload: see
  [Hybrid](#hybrid).

## Comparing two files

`diff(old, new, options)` compares two DIGGS files with pyDIGGS's stable
[`pydiggs.diff.compare()`](https://xinp-hub.github.io/pydiggs/diff/) and resolves with its
**diggs-diff 1.0** document, typed as `DiggsDiffDocument`: what was added, removed or
changed, record by record. It needs pyDIGGS 1.13 or later, and it is on every client:
`PydiggsHttpClient` (`POST /v1/diff`), `PydiggsBrowser`, `PydiggsNode`, `PydiggsPool`,
`PydiggsHybrid` and the handler `createPydiggsHandler` serves.

```ts
import type { DiggsDiffDocument } from "@pydiggs/client";

const result: DiggsDiffDocument = await pydiggs.diff(before, after, {
  oldName: "BH-01-v1.xml",
  newName: "BH-01-v2.xml",
  maxChanges: 500,          // the counts stay exact; a cut list is complete: false
  // match: "auto" | "gml-id" | "natural", relTol, absTol, showReformatted, showRenamed
});
if (result.identical) {
  note.textContent = "No change";
} else {
  for (const change of result.changes) {
    const row = list.appendChild(document.createElement("li"));
    row.textContent = `${change.op} ${change.collection} ${change.name ?? change.new_key ?? change.old_key}`;
  }
}
```

- **A difference is not an error.** Identical or not, `diff` resolves with the document;
  read `identical` and `complete`.
- **Both files run as one request**, under one time limit. Each is held to the size limit
  on its own (`maxBytes` in the tab, the server's `max_body_bytes`); `PydiggsHybrid`
  sends the pair where the larger of the two can go.
- **A file that is not DIGGS** is an error with `problem.code` `invalid-document`, and
  `problem.errors` naming the file: `[{ parameter: "new", problem: "is not a DIGGS
  document" }]`.
- **Every string in the document comes from the files** (names, keys, values): write them
  with `textContent`, never `innerHTML`.
- The browser and Node engines run the pinned pyDIGGS; with a release before 1.13 `diff`
  is refused with `code: "internal"` ("too old for diff"). `PoolEngine.diff` is optional,
  so an engine of your own written before it still is one.

## The tables profile (preview)

pyDIGGS's [tables profile](https://xinp-hub.github.io/pydiggs/tables/) turns a database
export, one CSV file per table, into a DIGGS 3.0.0 file, and a DIGGS file back into those
tables. Four methods run it, each as pyDIGGS's HTTP API does (`POST /v1/tables/*`). The
package goes as a ZIP of the CSV files and, optionally, `datapackage.json`, given as
bytes (a `Blob` or `File`, an `ArrayBuffer` or a typed array; never a string):

| Method | Sends | Resolves with |
|---|---|---|
| `tablesToDiggs(zip)` | the package | `TablesToDiggsResult`: the DIGGS file (base64), `counts`, `lossless`, and a `report` naming every row or value not carried |
| `checkTables(zip)` | the package | a diggs-findings document of step `tables`: the rows checked against the DIGGS dictionaries, nothing written |
| `tablesRoundTrip(zip)` | the package | `TablesRoundTripResult`: the DIGGS written, its `validation`, and every value that did not come back the same (`differences`, `ok`) |
| `tablesFromDiggs(xml)` | a DIGGS file | `TablesFromDiggsResult`: the tables as a package ZIP (base64), with the load `plan` and a `report` of what has no place in them |

```ts
import { conversionOutput, PydiggsBrowser } from "@pydiggs/client/browser";

const pydiggs = new PydiggsBrowser();
const result = await pydiggs.tablesToDiggs(zipFile);     // a File from <input type="file">
const xml = await conversionOutput(result);              // the DIGGS file, sha256-checked
for (const finding of result.report.files[0]?.findings ?? []) {
  const row = list.appendChild(document.createElement("li"));
  row.textContent = `${finding.severity}: ${finding.message}`;
}

const back = await pydiggs.tablesFromDiggs(xmlFile);
const zip = await conversionOutput(back);                // the package ZIP, ready to save
```

- **They are on every client:** `PydiggsHttpClient`, `PydiggsBrowser`, `PydiggsNode`,
  `PydiggsPool`, `PydiggsHybrid` and the handler `createPydiggsHandler` serves. In the
  tab the export never leaves the device. They need pyDIGGS 1.17 or later; an engine
  running an older pyDIGGS refuses them with `code: "internal"` ("too old for the tables
  profile"). The `PoolEngine` methods are optional, as `diff` is. `PydiggsHybrid` sends
  a request to the server when its `browser` is an engine of your own without that
  method. A `PydiggsPool` always has the methods, so a pool of such engines is asked
  and rejects with a `PydiggsError` ("this pool's engines have no tablesToDiggs"), in
  `PydiggsHybrid` too; `diff` behaves the same way.
- **Rows left out are not an error.** What could not be carried is in `report` (and
  `lossless` is false); a failed round trip resolves with `ok: false`.
- **A ZIP that is not a usable package** is an error with `problem.code`
  `invalid-document` and a `kind`: `not-zip`, `unsafe-package` (an entry that is not a
  plain CSV or JSON file: a path with `..`, a link, an encrypted entry) or `not-tables`.
  pyDIGGS reads the ZIP in memory and never extracts it; it may hold at most 256 files
  and unpack to at most four times the size limit (`maxBytes` in the tab, the server's
  `max_body_bytes`).
- **`name`** reports the package (default `tables.zip`) or the DIGGS file (default
  `input.xml`), and names the output after it. The engines also take `maxResultBytes`,
  a positive whole number of bytes: an answer that would be larger is refused as
  `result-too-large`, and any other value (`0`, `Infinity`, a fraction) as
  `invalid-parameter` before anything runs. The findings of `checkTables` are not held
  to it, as in pyDIGGS.
- **Every string in a result comes from the files:** write it with `textContent`.
- The profile is a preview: its tables and columns may change in a minor pyDIGGS release.

## Conformance (preview)

pyDIGGS's [conformance suite](https://xinp-hub.github.io/pydiggs/conformance/) tests how
a piece of software reads and writes DIGGS 3: make a challenge, give it to your product,
and grade what comes back. Five methods run it on the engines that run pyDIGGS itself
(`PydiggsBrowser`, `PydiggsNode` and `PydiggsPool`), so a web app or a Node script can
test DIGGS support with no Python installed. Files are given as bytes (a `Blob` or
`File`, an `ArrayBuffer` or a typed array):

| Method | Sends | Resolves with |
|---|---|---|
| `conformanceClasses()` | nothing | `ConformanceCatalogue`: the classes, the suite's version, its `statement` of what a result shows, and what is not testable yet |
| `conformanceNew({ classId, product, version, seed?, fromExport? })` | for a pairwise challenge, another product's evidence and export | `ConformanceChallenge`: the challenge's folder as a ZIP (base64), with its manifest and README |
| `conformanceReference(challenge)` | the challenge | `ConformanceFile`: pyDIGGS's own known-good DIGGS file for it, to try the flow |
| `conformanceGrade(challenge, submission)` | the challenge and your product's DIGGS file, or the filled `answers.csv` of an import class | `ConformanceGradeResult`: `passed`, the `evidence`, the exact `evidence_json` to save, and `report_html` |
| `conformanceVerify(evidence, challenge, submission)` | the evidence, the challenge and the submission | `ConformanceVerification`: whether grading again gives the evidence (`reproduced`), and what differs |

```ts
import { conversionOutput, PydiggsBrowser } from "@pydiggs/client/browser";

const pydiggs = new PydiggsBrowser();
const challenge = await pydiggs.conformanceNew({ classId: "spt-export", product: "MyLog", version: "4.2.1" });
const zip = await conversionOutput(challenge);           // the challenge folder, sha256-checked
// ... your product reads the challenge's tables and writes a DIGGS file ...
const graded = await pydiggs.conformanceGrade(zip, exportFile, { name: exportFile.name });
status.textContent = graded.passed ? "passed" : "failed";
save(new Blob([graded.evidence_json], { type: "application/json" }), "evidence.json");
```

- **Nothing is uploaded.** The files are graded on the caller's own machine, by the
  pyDIGGS the engine runs. pyDIGGS has no HTTP route for the suite, so
  `PydiggsHttpClient` and `PydiggsHybrid` have no conformance methods.
- **A result is self-tested.** The evidence says so (`tier`), and the catalogue's
  `statement` says what a result does and does not show: show it with any result, and
  add no mark or wording of your own.
- **The challenge** is its `challenge.json` or its ZIP, as `conformanceNew` gives it. A
  pairwise challenge (made with `fromExport`) holds the other product's file, so it is
  taken as the ZIP only; its `challenge.json` alone is refused with `problem.kind`
  `source-export`. pyDIGGS reads the ZIP in memory: at most 200 files, a
  `challenge.json` of at most 64 KiB, evidence of at most 8 MiB.
- **A file that fails** is a result with `passed: false`, not an error. A challenge
  pyDIGGS cannot use is an error with `problem.code` `invalid-document` and a `kind`
  (`not-a-challenge`, `suite-version`, `source-export`, `not-evidence` or
  `not-answers`); a class, product, version or seed it cannot use is
  `invalid-parameter`.
- **`timeBudgetSeconds`** (default 120) is for reading, and again for validating, each
  file graded; a pairwise challenge spends it twice. `name` is the submission's file
  name, which the evidence records (default: the `File`'s own name, else `submission`).
  Each file is held to the engine's `maxBytes`.
- **`report_html` is a page to save and open**, not markup to put into yours; every
  other string comes from the files: write it with `textContent`.
- They need pyDIGGS 1.19 or later; an engine running an older pyDIGGS refuses them with
  `code: "internal"` ("too old for conformance"). The `PoolEngine` methods are optional,
  as `diff` is.
- The suite is a preview (`1.0-beta`): the methods' names, options and result members
  may change in any minor release of this package, each change in the changelog. The
  evidence is whatever the pinned pyDIGGS writes.
- **A working page:** pyDIGGS's
  [in-browser conformance page](https://xinp-hub.github.io/pydiggs/latest/conformance/try/)
  is built on these methods and `PydiggsBrowser` alone, pairwise challenges included. The
  docs site serves this package built from the same commit, and its source is
  `docs/conformance/try/app.mjs` in the repository.

## Hybrid

`PydiggsHybrid` puts the browser and the HTTP client behind one `validate` and one
`read`. A document runs in the tab when the tab can take it, and on your server when it
cannot:

| The document goes to the server when | `reason` |
|---|---|
| it is larger than `maxBrowserBytes` | `too-large` |
| the worker failed to load, or died while working on this document | `browser-unavailable` |
| the document ran past the browser's `timeoutMs` | `browser-timeout` |
| the worker is still loading and `whileLoading: "server"` is set | `browser-loading` |

```ts
import { PydiggsBrowser } from "@pydiggs/client/browser";
import { PydiggsHttpClient } from "@pydiggs/client/http";
import { PydiggsHybrid } from "@pydiggs/client/hybrid";

const lowMemory = ((navigator as { deviceMemory?: number }).deviceMemory ?? 8) <= 4;
const pydiggs = new PydiggsHybrid({
  browser: new PydiggsBrowser(),
  server: new PydiggsHttpClient({ baseUrl: "/api/pydiggs" }),
  maxBrowserBytes: lowMemory ? 5 * 1024 * 1024 : 25 * 1024 * 1024,
});

const { document, via, reason } = await pydiggs.validate(file);
note.textContent = via === "browser" ? "Checked on this device" : `Checked on the server (${reason})`;
```

- **Leave out `server` and nothing is ever uploaded.** The cases above then become
  errors that say why.
- **`whileLoading` is `"wait"` by default,** so a document that could stay in the tab is
  never uploaded just because the worker was still loading.
- **An error about the document is not retried** on the server: a file that is not
  DIGGS fails the same way in both places. Both routes run the same pyDIGGS, and CI
  checks that the browser's output is byte-identical to CPython's.
- **`maxFindings` and `timeBudgetSeconds`** on `validate` and `validateSarif` apply when
  the document runs in the tab. A server keeps its own limits, which no request can
  change; give the tab the server's values and both routes report the same.
- **`route(size)`** tells you where a document of that size would go, without sending
  it, so the page can say so before the user commits.

### Frameworks and bundlers

The worker is found with `new URL("./browser-worker.js", import.meta.url)`, which Vite,
webpack and Turbopack all follow. CI runs each set-up below with the packed package
(`js/e2e`, `js/e2e-next`).

| Set-up | Tested | What it needs |
|---|---|---|
| Vite production build (React, Vue, Svelte, plain) | Chromium, Firefox, WebKit | `worker: { format: "es" }` |
| Vite dev server | Chromium | also `optimizeDeps: { exclude: ["@pydiggs/client"] }` |
| Next.js, Turbopack (`next build`, `next dev`) | Chromium | the recipe below |
| Next.js, webpack (`next build --webpack`) | Chromium | the recipe below |
| Vue (Vite) | Chromium, Firefox, WebKit | the Vue recipe below |
| Rspack, Parcel, esbuild | not tested | if the worker is not found, see `createWorker` below |

**Vite** (`vite.config.ts`):

```ts
export default defineConfig({
  worker: { format: "es" },                          // the worker imports shared chunks
  optimizeDeps: { exclude: ["@pydiggs/client"] },    // dev server: keep the worker file
});
```

**Never create the worker during server rendering.** Next.js, Nuxt, SvelteKit and Remix
render components on the server, where there is no `Worker`. Import the package inside
an effect, and share one worker across the app:

```js
"use client";
import { useEffect, useState } from "react";

let shared;
export function getPydiggs() {
  shared ??= import("@pydiggs/client/browser").then(({ PydiggsBrowser }) => new PydiggsBrowser());
  return shared;
}

export function usePydiggs() {
  const [pydiggs, setPydiggs] = useState(null);
  useEffect(() => {
    let alive = true;
    getPydiggs().then((instance) => alive && setPydiggs(instance));
    return () => {
      alive = false;
    };
  }, []);
  return pydiggs; // null until loaded on the client
}
```

The tested version, with load progress, is `js/e2e-next/lib/pydiggs.js`.

**Vue** (and Nuxt): the same shared worker, behind a composable that fills in once
mounted in the browser:

```ts
import { onMounted, ref, shallowRef } from "vue";
import type { PydiggsBrowser } from "@pydiggs/client/browser";

let shared: Promise<PydiggsBrowser> | undefined;
export function getPydiggs() {
  shared ??= import("@pydiggs/client/browser").then(({ PydiggsBrowser }) => new PydiggsBrowser());
  return shared;
}

export function usePydiggs() {
  const pydiggs = shallowRef<PydiggsBrowser | null>(null);
  const status = ref<"loading" | "ready" | "failed">("loading");
  onMounted(async () => {
    const instance = await getPydiggs();
    pydiggs.value = instance;
    instance.ready.then(() => (status.value = "ready"), () => (status.value = "failed"));
  });
  return { pydiggs, status };
}
```

The tested version is `js/e2e/vue.ts`. SvelteKit and Remix follow the same rule: create
the worker in `onMount` or an effect, once for the app.

**Next.js** (`next.config.mjs`) keeps the Node side out of the server bundle, so
`PydiggsNode` finds its worker-thread file and Pyodide finds its WebAssembly:

```js
export default {
  serverExternalPackages: ["@pydiggs/client", "pyodide"],
};
```

A route handler serving pyDIGGS's HTTP API is in [Serving pyDIGGS's HTTP API](#serving-pydiggss-http-api).
With a Content Security Policy, the worker's policy goes on `/_next/static/:path*`,
where Next serves the bundled worker (see `js/e2e-next/next.config.mjs`).

If a bundler does not find the worker, create it from your own code:

```ts
const pydiggs = new PydiggsBrowser({
  createWorker: () =>
    new Worker(new URL("@pydiggs/client/browser/worker", import.meta.url), { type: "module" }),
});
```

### Hosting everything yourself

By default the worker loads Pyodide from the jsDelivr CDN and pydiggs from PyPI. To
keep every request on your own origin, let the package's command assemble the files at
build time and serve the folder:

```bash
npm install -D pyodide@314.0.8
npx pydiggs-client vendor public/pydiggs
```

It copies Pyodide's own files from the npm `pyodide` package, downloads lxml and what it
needs, and the pinned pydiggs wheel from PyPI (or `--pydiggs-wheel PATH`).
Each download must match the sha256 in Pyodide's lock file or on PyPI, and the loader
must match the integrity hash the worker checks, or nothing is written. The folder
lists what is in it, with hashes, in `pydiggs-vendor.json`. Then:

```ts
const pydiggs = new PydiggsBrowser({
  pyodideBaseUrl: "/pydiggs/",
  pydiggsWheelUrl: "/pydiggs/pydiggs-1.24.2-py3-none-any.whl",
});
```

and the worker's CSP needs no third-party origin (`connect-src 'self'`). CI runs this
set-up in Chromium, Firefox and WebKit with exactly that policy.

**Pin the wheel you host.** A wheel named with `pydiggsWheelUrl` is not checked unless
you say what it must be. Pass its sha256 (64 hex digits: `pydiggs-vendor.json` lists it,
and so do PyPI and a lock file) and the worker checks the download before it unpacks
it:

```ts
const pydiggs = new PydiggsBrowser({
  pyodideBaseUrl: "/pydiggs/",
  pydiggsWheelUrl: "/pydiggs/pydiggs-1.24.2-py3-none-any.whl",
  pydiggsWheelSha256: "<the wheel's sha256>",
});
```

A wheel that does not match is never installed: loading fails, `ready` and every
request reject with a `PydiggsBrowserError` that says so. So does a value that is not 64
hex digits, before anything is downloaded.

The check is on whichever wheel gets installed. Given without `pydiggsWheelUrl`, the
default release from PyPI must match your sha256 as well as this package's own pin, so
it loads only if you named that release's sha256. And when there is no wheel whose
bytes the worker can check, loading fails instead of installing unchecked: that is a
build of this package with no pinned wheel (`PYDIGGS_WHEEL` is `null` only in a build
from source without `js/pydiggs-wheel.json`), which installs pyDIGGS by version through
micropip. A build always runs the release it pins, never a newer one that may not be on
PyPI yet.

**Pyodide package integrity.** With the default loader the browser verifies
`pyodide-lock.json` against the pinned release before using its package hashes.
Serve the unmodified lock file when self-hosting, including for offline use.
The service worker also verifies the default CDN lock before precaching. For
custom bases, serve trusted files over HTTPS because precaching reads package
names before the browser worker checks the lock.

**A Pyodide release other than the pinned one.** The worker checks Pyodide's loader
(`pyodide.mjs`) against `PYODIDE_SRI`, the hash of release `PYODIDE_VERSION`, so a copy
of any other release does not start. If you host another release yourself, name its
loader's hash with `pyodideSri`, next to `pyodideBaseUrl`:

```bash
openssl dgst -sha384 -binary public/pyodide/pyodide.mjs | openssl base64 -A   # then prefix "sha384-"
```

```ts
const pydiggs = new PydiggsBrowser({
  pyodideBaseUrl: "/pyodide/",
  pyodideSri: "sha384-<that hash>",
});
```

Setting `pyodideSri` opts into your own loader and lock file. You are responsible
for the integrity of that lock, even if you supply the stock loader's hash.
The loader is still checked, against your hash; a value that is not a well-formed
sha256, sha384 or sha512 integrity value, or one given without `pyodideBaseUrl`, is
refused and nothing loads. **Only the pinned release is tested.** This package's CI
proves that pyDIGGS gives CPython's answers on Pyodide `PYODIDE_VERSION` and its lxml,
and on no other; with `pyodideSri` you take that on yourself (`ready` resolves with the
versions that are running). `npx pydiggs-client vendor` assembles the pinned release
only, and `PydiggsNode` still refuses any other.

### Offline

`@pydiggs/client/sw` keeps Pyodide, lxml and the pydiggs wheel in the Cache
API from your own service worker, so after one visit the page validates with no network:

```ts
// sw.ts, bundled into your service worker
import { cachePydiggs } from "@pydiggs/client/sw";

cachePydiggs(self as unknown as ServiceWorkerGlobalScope, {
  // the same values you pass to PydiggsBrowser, if you self-host:
  // pyodideBaseUrl: "/pydiggs/", pydiggsWheelUrl: "/pydiggs/pydiggs-1.24.2-py3-none-any.whl",
  // precache: true,   // download everything at install, not on first use
});
```

Every file is pinned to a version, so it is served from the cache without asking the
network; a new release of this package uses a new cache and deletes the old one. The
worker still checks the loader's integrity hash and the wheel's sha256. Your page's own
files are yours to cache. Tested in Chromium (`js/e2e`, `offline.html`).

### Standalone offline apps

The same packages run in desktop and installable apps, with nothing fetched at run time:
vendor everything with `npx pydiggs-client vendor` into the app's assets and pass
`pyodideBaseUrl` and `pydiggsWheelUrl`, as in [Hosting everything yourself](#hosting-everything-yourself).

- **Installable web app (PWA)**, on every OS: add `cachePydiggs` to the app's service
  worker ([Offline](#offline)). Tested in Chromium.
- **Tauri 2** (WebView2 on Windows, WebKit on macOS and Linux): serve the vendored folder
  from the app's assets. To be able to interrupt long documents, make the webview
  cross-origin isolated with `app.security.headers` (Tauri 2.1 or later):
  `"Cross-Origin-Opener-Policy": "same-origin"` and
  `"Cross-Origin-Embedder-Policy": "require-corp"`; with everything served by the app,
  require-corp needs nothing else. Add `'wasm-unsafe-eval'` and `blob:` to the CSP's
  `script-src`. Not tested in this repository's CI.
- **Electron:** run `PydiggsNode` in the main process (it works in its own worker
  thread) and reach it from the renderer over IPC; unpack `pyodide` and
  `@pydiggs/client` from the asar archive (`asarUnpack`), since Pyodide reads its files
  from disk, and pass a `pydiggsWheelPath` and a vendored `packageCacheDir`
  (`--packages-only`). To use `PydiggsBrowser` in a renderer instead, serve it from a
  custom protocol with COOP and COEP, on Electron 41.5.1 or later: 41.0 to 41.5.0 lose
  cross-origin isolation on custom-scheme pages. Not tested in this repository's CI.

### Content Security Policy

A worker takes its policy from the HTTP headers of the worker script, not from the
page. It needs `'wasm-unsafe-eval'` and `blob:` in `script-src`, `https://cdn.jsdelivr.net`
in `script-src` and `connect-src`, and `https://files.pythonhosted.org` (the pydiggs
wheel) in `connect-src`; self-hosted, `'self'` alone. The page and worker policies are
in the [browser guide](https://xinp-hub.github.io/pydiggs/browser/#content-security-policy).

## Node: pyDIGGS in a JavaScript server

`PydiggsNode` runs the real pyDIGGS in a worker thread, on Pyodide from npm: nothing
Python to install, and the same answers as the browser and as CPython.

```bash
npm install @pydiggs/client pyodide@314.0.8
```

```ts
import { PydiggsNode } from "@pydiggs/client/node";

const pydiggs = new PydiggsNode({
  packageCacheDir: "/var/cache/pyodide", // keep lxml across restarts
  maxBytes: 100 * 1024 * 1024,           // a server may go above the browser's 25 MiB
});
const findings = await pydiggs.validate(await readFile("BH-01.xml"), { name: "BH-01.xml" });
```

- **The `pyodide` version must be the one exported as `PYODIDE_VERSION`;** the worker
  refuses any other, because CI proves pyDIGGS's answers for that release only.
- **First start downloads** lxml from Pyodide's CDN, and pyDIGGS from PyPI (checked
  against its pinned sha256). With `packageCacheDir` and `pydiggsWheelPath` (a wheel on
  disk), later starts need no network. Add `pydiggsWheelSha256` (64 hex digits) and the
  wheel from disk is checked before it is unpacked; one that does not match is never
  installed.
- **Faster starts (experimental).** `startupSnapshotDir: "/var/cache/pydiggs"` saves a
  snapshot of the freshly started Pyodide runtime on the first start and restores it on
  every later one, including the restart after a timeout: ready in about 1.2 s instead of
  2.5 s on a laptop. It relies on Pyodide options that are not public yet, so it is tied
  to the pinned Pyodide, and any snapshot that cannot be used is replaced by a normal
  start. Use a directory only your server writes.
- **One request at a time per instance,** off the event loop. Run a few instances for
  more throughput, and size the server's memory with the table below.
- **A time limit, as in pyDIGGS's own server.** A document that runs past `timeoutMs`
  (default 60 s) fails with `code: "timeout"`: the worker is interrupted, and replaced
  if it has not stopped within `interruptGraceMs`. A worker that dies on a document is
  replaced the same way (`code: "crashed"`). `timeoutMs: 0` turns the limit off.
- **Node runtime only.** Edge runtimes cannot hold Pyodide.
- **Bun and Deno** run the Node engine too: CI runs the same Node smoke (worker thread,
  HTTP handler, timeout) under each.

### Batches: several documents at once

One engine runs one document at a time. `PydiggsPool` runs several engines behind the
same `validate` and `read`, each document going to the least busy one; a timeout or
crash in one does not stop the others. It works in the browser and in Node, and goes
wherever an engine does (`PydiggsHybrid`'s `browser`, `createPydiggsHandler`):

```ts
import { PydiggsNode, PydiggsPool } from "@pydiggs/client/node";

const pool = new PydiggsPool(() => new PydiggsNode({ packageCacheDir }), { size: 3 });
const results = await Promise.all(files.map((file) => pool.validate(file.data, { name: file.name })));
```

The default size is one less than the processors reported, from 1 to 4. Each engine
holds its own Pyodide (about 90 MiB, plus some 14 times the document while it works),
so keep pools small in a browser tab, and size a server's memory for them.

### Serverless functions

pyDIGGS runs in Node functions (Vercel, AWS Lambda, Netlify, Google Cloud Run
functions), not in edge functions. Four things decide whether it runs well there:

- **Cold starts.** Bundle a complete package cache with the function so a cold start
  loads Pyodide from disk and downloads nothing (about 2 s), and a read-only file system
  is fine:

  ```bash
  npx pydiggs-client vendor pydiggs-runtime --packages-only
  ```

  ```ts
  const engine = new PydiggsNode({
    packageCacheDir: join(process.cwd(), "pydiggs-runtime"),
    pydiggsWheelPath: join(process.cwd(), "pydiggs-runtime", "pydiggs-1.24.2-py3-none-any.whl"),
  });
  ```

  In Next.js, include the folder in the function:
  `outputFileTracingIncludes: { "/api/pydiggs/[...path]": ["./pydiggs-runtime/**"] }`.
- **Reuse.** Create the engine at module scope or on `globalThis`, as in the route
  handler above, so warm invocations reuse the loaded worker.
- **Memory.** Give the function about 14 times the largest document you accept (Sizing,
  below), plus room for Node and the loaded runtime (an estimate of 250 MiB; measure
  your own); set `maxBytes` to match. A `/v1/diff` request holds two documents, so if
  you serve it, plan on about twice that.
- **Time.** Set `timeoutMs` below the platform's maximum duration, so a slow document
  gets pyDIGGS's 504 and not the platform's own cut-off; a fresh worker then serves the
  next request.

### Serving pyDIGGS's HTTP API

`createPydiggsHandler` turns an engine into a standard Fetch handler for pyDIGGS's
`/v1` API: `/v1/validate` (with `checks`, `diggs_version`, and SARIF for
`Accept: application/sarif+json`), `/v1/read` (with `diggs_version` and `select`,
node keys included), `/v1/convert` (AGS4 as text or bytes, or DIGGS XML with `to=ags4` and
`ags_version`) and `/v1/ags4/check` (with an optional `dictionary` part), each also as
multipart, `/v1/diff` (multipart parts `old` and `new`, each up to `maxBodyBytes`),
`/v1/tables/to-diggs`, `/v1/tables/check` and `/v1/tables/round-trip` (a package ZIP as
`application/zip`, or multipart) and `/v1/tables/from-diggs` (DIGGS XML, or multipart;
these answers but a check's are held to four times `maxBodyBytes`, as pyDIGGS holds them),
`/v1/versions`, `/v1/capabilities`,
`/v1/rules`, `/v1/rules/{rule_id}` and `/v1/readyz`, with pyDIGGS's own status codes and problem documents, including 504
`timeout` and 503 `busy` with `Retry-After`. As in pyDIGGS, `busy` comes only after a
request's own checks, and `/v1/versions`, `/v1/capabilities` and `/v1/rules` do not
queue behind documents: their first answers are kept for the handler's life.
`PydiggsHttpClient` and `PydiggsHybrid` work against it unchanged. In a
Next.js route handler (`app/api/pydiggs/[...path]/route.ts`):

```ts
import { createPydiggsHandler, PydiggsNode } from "@pydiggs/client/node";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// One engine per server process, made on the first request (never during `next build`)
// and kept on globalThis, so the dev server's reloads do not start new worker threads.
const KEY = Symbol.for("pydiggs-handler");
const handler = () =>
  (globalThis[KEY] ??= createPydiggsHandler(new PydiggsNode(), { basePath: "/api/pydiggs" }));

export const POST = (request: Request) => handler()(request);
export const GET = (request: Request) => handler()(request);
```

With `serverExternalPackages` set as in [Frameworks and bundlers](#frameworks-and-bundlers).
The tested version is `js/e2e-next/app/api/pydiggs/[...path]/route.js`.

Every answer comes from the same service layer as `pydiggs serve --http`; CI compares
them with CPython's. It adds no authentication: put it behind your own.

## Sizing

Measured with `tests/pyodide/memory-probe.mjs` on 2026-11-12 (Apple silicon Mac,
Pyodide 314.0.7, pyDIGGS 1.8.0). The documents are synthetic: many small boreholes and
casings, so time grows with the number of features more than with bytes. Peak memory
includes the 90 MiB a loaded worker holds, and covers validating and then reading.

| Document | Peak memory | Validate | Read |
|---|---|---|---|
| 10 MiB | 224 MiB | 7 s | 15 s |
| 25 MiB | 387 MiB | 15 s | 39 s |
| 50 MiB | 716 MiB | 29 s | 74 s |
| 100 MiB | 1.4 GiB | 41 s | 130 s |

- **Browser:** 25 MiB stays the limit. Memory would allow more on a desktop, but a
  document above 25 MiB takes most of a minute or longer in the tab, which a server does
  better. On phones and tablets, set `maxBrowserBytes` to 5 or 10 MiB.
- **Node server:** up to `ABSOLUTE_MAX_BYTES` (256 MiB). Plan on about 14 times the
  largest document in memory per instance, and timeouts of minutes at 100 MiB.
- **Cloudflare Workers:** Python Workers run Pyodide too, but an isolate has 128 MB
  including WebAssembly, and a loaded pyDIGGS holds about 90 MiB before the document's
  14 times its size, so only files of a megabyte or two would fit. Use a Node function
  or the container for anything larger.

Where the time goes: reading spends about a third of its time writing the model out as
JSON (`tests/pyodide/profile-read.mjs`; 2 MiB synthetic document: 6.7 s, of which 2.4 s
in the model encoder). That is the next thing to speed up in pyDIGGS itself.

### Watched upstream

- **Start-up snapshots.** Offered in Node as the experimental `startupSnapshotDir`
  (the bare runtime; a snapshot with lxml loaded is refused by Pyodide 314). Made the
  default, and offered in browsers (cached like the other files), once Pyodide makes its
  snapshot options public.
- **Memory.** 32-bit WebAssembly caps a worker at 4 GiB, and browsers often give a tab
  less. 64-bit WebAssembly (memory64) would lift this; Pyodide does not build for it
  yet. Capping one Pyodide instance's memory was taken up upstream
  (pyodide/pyodide#6482); it is adopted here once a pinned Pyodide release has it.

## Versions

| This package | Works with |
|---|---|
| types, `/http` | any pyDIGGS server that speaks HTTP API `/v1` with diggs-findings 1.x; `read` needs pyDIGGS 1.7.0 or later, `diff` 1.13.0 or later, the tables methods 1.17.0 or later |
| `/browser` | the pinned `PYODIDE_VERSION` and `PYDIGGS_VERSION`, both exported; another Pyodide release you host loads with `pyodideSri`, untested by this package |

## Development

The types, the pins and the schemas are generated from the files in the pyDIGGS
repository; nothing under `src/generated/` or `schemas/` is edited by hand.

```bash
npm ci
npm run generate   # after a change to a schema, the OpenAPI document or the browser example
npm run check      # drift check, type check, tests, build, publint, attw
```

## License

Copyright 2021-2026 Xin Peng and the pyDIGGS contributors.

Licensed under [Apache-2.0](LICENSE).
