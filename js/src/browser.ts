// pydiggs in the browser: the document is validated or read in a Web Worker in the
// user's own tab, by the real pydiggs running on Pyodide (CPython on WebAssembly). The
// document never leaves the browser.
//
// Every string in a findings or model document comes from the validated file. Write
// it to the page with `textContent` or DOM nodes, never with `innerHTML`.

import { DEFAULT_MAX_BYTES } from "./generated/pins.ts";
import type { InitMessage, LoadStage, ServiceProblem } from "./protocol.ts";
import {
  type DocumentBytes,
  PydiggsWorkerError,
  SupervisedWorker,
  WorkerClient,
  type WorkerErrorCode,
  type WorkerLike,
  type WorkerReadOptions,
  type WorkerRequestOptions,
  type WorkerStatus,
  type WorkerValidateOptions,
} from "./worker-client.ts";

export type { LoadStage, RuntimeVersions } from "./protocol.ts";
export type { DiggsDiffDocument } from "./generated/diff.ts";
export type {
  DiggsVersion,
  Capabilities,
  ConformanceCatalogue,
  ConformanceChallenge,
  ConformanceClass,
  ConformanceDirection,
  ConformanceEvidence,
  ConformanceFile,
  ConformanceGradeResult,
  ConformanceNewRequest,
  ConformanceOptions,
  ConformanceSubmissionOptions,
  ConformanceVerification,
  ConversionResult,
  ConvertAgsVersion,
  ConvertDiggsVersion,
  ConvertTarget,
  DiffCompareOptions,
  DiffMatch,
  RuleInfo,
  RuleStep,
  SarifLog,
  ServiceProblem,
  TablesFromDiggsResult,
  TablesRoundTripResult,
  TablesToDiggsResult,
  ValidateCheck,
  Versions,
  WorkerCallOptions,
  WorkerErrorCode,
  WorkerLike,
  WorkerAgs4CheckOptions,
  WorkerConvertOptions,
  WorkerDiffOptions,
  WorkerRulesOptions,
  WorkerTablesOptions,
  WorkerValidateOptions,
} from "./worker-client.ts";
export { canInterrupt, DEFAULT_INTERRUPT_GRACE_MS, PydiggsWorkerError } from "./worker-client.ts";
export { PydiggsError } from "./errors.ts";
export { conversionOutput, conversionResidual, type ResultWithOutput } from "./convert.ts";
export { defaultPoolSize, type PoolEngine, PydiggsPool, type PydiggsPoolOptions } from "./pool.ts";
export { DEFAULT_MAX_BYTES, PYDIGGS_VERSION, PYODIDE_SRI, PYODIDE_VERSION } from "./generated/pins.ts";

/** Where the worker is: still loading, ready for documents, or out of service. */
export type BrowserStatus = WorkerStatus;
/** A DIGGS document held in the page. */
export type BrowserDocumentInput = DocumentBytes;
export type BrowserRequestOptions = WorkerRequestOptions;
export type BrowserValidateOptions = WorkerValidateOptions;
export type BrowserReadOptions = WorkerReadOptions;

export interface PydiggsBrowserOptions {
  /**
   * Creates the worker. Default: a module worker from this package's own worker file,
   * found next to it with `new URL("./browser-worker.js", import.meta.url)`. Pass your
   * own when your bundler does not follow that pattern inside dependencies:
   *
   *     createWorker: () =>
   *       new Worker(new URL("@pydiggs/client/browser/worker", import.meta.url), { type: "module" })
   */
  createWorker?: () => Worker | WorkerLike;
  /**
   * Directory of a self-hosted Pyodide "full" distribution of the pinned version
   * (`PYODIDE_VERSION`). Default: the jsDelivr CDN. The loader is checked against
   * `PYODIDE_SRI` either way, unless `pyodideSri` names another hash.
   */
  pyodideBaseUrl?: string | URL;
  /**
   * The Subresource Integrity value of the loader (`pyodide.mjs`) in the Pyodide you
   * host under `pyodideBaseUrl`, when it is not the pinned release: `sha384-...` (or
   * sha256, sha512; several separated by spaces). Omit this option to pin both
   * the loader and the lock file. Supplying it, even with `PYODIDE_SRI`, makes
   * you responsible for the lock file. A malformed value or one given without
   * `pyodideBaseUrl` is refused and nothing loads. Only the pinned
   * release (`PYODIDE_VERSION`) is tested by this package, which proves pyDIGGS's
   * answers for that release alone: with any other, compatibility is yours to check.
   */
  pyodideSri?: string;
  /**
   * URL of a pure pydiggs wheel you host (`pydiggs-X.Y.Z-py3-none-any.whl`). Default:
   * release `PYDIGGS_VERSION` from PyPI. Only pass a URL you control: the wheel's
   * code runs next to the user's document. Pass `pydiggsWheelSha256` with it to have
   * the download checked.
   */
  pydiggsWheelUrl?: string | URL;
  /**
   * The sha256 of the pydiggs wheel, as 64 hex digits (PyPI and lock files publish it).
   * The wheel is checked against it before it is unpacked; one that does not match is
   * never installed, and loading fails. Default: no check of a wheel you name with
   * `pydiggsWheelUrl` (the default release from PyPI is always checked against its own
   * pinned sha256). Without `pydiggsWheelUrl` the default release must match it too,
   * and a build of this package with no pinned wheel fails to load, since it has no
   * wheel to check.
   */
  pydiggsWheelSha256?: string;
  /** Largest document accepted, in bytes. Default and upper bound: 25 MiB. */
  maxBytes?: number;
  /**
   * Called as loading moves on, so a page can say what it is waiting for. The first
   * visit spends most of its time in "runtime" (downloading Pyodide); a later visit is
   * served from the browser's cache.
   */
  onProgress?: (stage: LoadStage) => void;
  /**
   * Longest a document may run, in milliseconds, once the worker is loaded. Default:
   * 120 000. Past it the document fails with code "timeout". On a cross-origin isolated
   * page the worker is interrupted first and kept if it stops within
   * `interruptGraceMs`; otherwise it is replaced (the browser keeps Pyodide in its
   * cache, so the replacement loads in seconds). `0` or `Infinity` turns the limit off.
   */
  timeoutMs?: number;
  /**
   * After a request runs past `timeoutMs`, how long to wait for the interrupted worker
   * to stop before replacing it, in milliseconds. Default: 2 000. Only used where the
   * worker can be interrupted (a page that is cross-origin isolated).
   */
  interruptGraceMs?: number;
  /**
   * Stop the worker after this long with nothing to do, in milliseconds, to give its
   * memory back (about 90 MiB, more after a large document); the next request starts
   * it again, from the browser's cache, in a few seconds. Default: `Infinity`, never.
   */
  idleTimeoutMs?: number;
}

/**
 * The longest a document may run in the tab by default. The largest document the tab
 * accepts (25 MiB) took 15 s to validate and 39 s to read on a fast laptop
 * (js/README.md, Sizing); this leaves room for slower machines, and stops a tab that
 * would otherwise never answer.
 */
export const DEFAULT_BROWSER_TIMEOUT_MS: number = 120_000;

/**
 * The worker failed to load, refused the document, or was stopped. `code` is
 * "timeout" or "crashed" when the document was not the reason.
 */
export class PydiggsBrowserError extends PydiggsWorkerError {
  override name: string = "PydiggsBrowserError";
}

function absoluteUrl(url: string | URL): string {
  if (url instanceof URL) return url.href;
  return typeof location === "undefined" ? url : new URL(url, location.href).href;
}

/**
 * One Web Worker running pydiggs, with a supervisor around it. Loading starts when it
 * is constructed and takes a few seconds; documents sent meanwhile wait for it.
 * Documents run one at a time. A document that runs past `timeoutMs`, or kills its
 * worker, fails alone, and the documents still waiting run. Serve the page cross-origin
 * isolated (`Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Embedder-Policy:
 * require-corp` or `credentialless`) and a long document, or an aborted one, is
 * interrupted instead of costing a worker restart.
 */
export class PydiggsBrowser extends SupervisedWorker {
  constructor(options: PydiggsBrowserOptions = {}) {
    const create =
      options.createWorker ??
      ((): Worker => new Worker(new URL("./browser-worker.js", import.meta.url), { type: "module" }));
    const init: InitMessage = {
      type: "init",
      maxBytes: Math.min(options.maxBytes ?? DEFAULT_MAX_BYTES, DEFAULT_MAX_BYTES),
    };
    if (options.pyodideBaseUrl !== undefined) {
      init.pyodideBaseUrl = absoluteUrl(options.pyodideBaseUrl).replace(/\/*$/, "/");
    }
    if (options.pydiggsWheelUrl !== undefined) {
      init.pydiggsWheelUrl = absoluteUrl(options.pydiggsWheelUrl);
    }
    // The worker checks both before it fetches anything, and fails to load on a bad one.
    if (options.pyodideSri !== undefined) init.pyodideSri = options.pyodideSri;
    if (options.pydiggsWheelSha256 !== undefined) init.pydiggsWheelSha256 = options.pydiggsWheelSha256;
    const timeout = options.timeoutMs ?? DEFAULT_BROWSER_TIMEOUT_MS;
    const makeError = (message: string, code?: WorkerErrorCode, problem?: ServiceProblem): PydiggsBrowserError =>
      new PydiggsBrowserError(message, code, problem);
    super({
      label: "PydiggsBrowser",
      timeoutMs: Number.isFinite(timeout) && timeout > 0 ? timeout : Number.POSITIVE_INFINITY,
      makeError,
      ...(options.interruptGraceMs !== undefined ? { interruptGraceMs: options.interruptGraceMs } : {}),
      ...(options.idleTimeoutMs !== undefined ? { idleTimeoutMs: options.idleTimeoutMs } : {}),
      start: () =>
        new WorkerClient({
          worker: create() as WorkerLike,
          init: { ...init },
          onProgress: options.onProgress,
          makeError: (message, problem) => makeError(message, undefined, problem),
        }),
    });
  }
}
