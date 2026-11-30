// pydiggs in Node, with nothing Python to install: the real pydiggs on Pyodide, in a
// worker thread, from the npm `pyodide` package. Use it where a JavaScript server
// (Next.js route handlers on the Node runtime, Express, Fastify, Hono, NestJS, a
// serverless function) needs to validate or read DIGGS files, or behind
// `createPydiggsHandler` as the server side of `PydiggsHybrid`.
//
//     npm install @pydiggs/client pyodide@<PYODIDE_VERSION>
//
// Every string in a findings or model document comes from the validated file. Escape
// it before it reaches HTML, a terminal or a prompt.

import { isAbsolute } from "node:path";
import { pathToFileURL } from "node:url";
import { Worker } from "node:worker_threads";

import { DEFAULT_MAX_BYTES } from "./generated/pins.ts";
import type { InitMessage, LoadStage, ServiceProblem } from "./protocol.ts";
import { ABSOLUTE_MAX_BYTES } from "./worker-core.ts";
import {
  PydiggsWorkerError,
  SupervisedWorker,
  WorkerClient,
  type WorkerErrorCode,
  type WorkerLike,
} from "./worker-client.ts";

export type {
  DiggsVersion,
  DocumentBytes,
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
  WorkerReadOptions,
  WorkerRequestOptions,
  WorkerAgs4CheckOptions,
  WorkerConvertOptions,
  WorkerDiffOptions,
  WorkerRulesOptions,
  WorkerTablesOptions,
  WorkerStatus,
  WorkerValidateOptions,
} from "./worker-client.ts";
export type { LoadStage, RuntimeVersions } from "./protocol.ts";
export type { DiggsDiffDocument } from "./generated/diff.ts";
export { DEFAULT_INTERRUPT_GRACE_MS, PydiggsWorkerError } from "./worker-client.ts";
export { PydiggsError } from "./errors.ts";
export { conversionOutput, conversionResidual, type ResultWithOutput } from "./convert.ts";
export { defaultPoolSize, type PoolEngine, PydiggsPool, type PydiggsPoolOptions } from "./pool.ts";
export { DEFAULT_MAX_BYTES, PYDIGGS_VERSION, PYODIDE_VERSION } from "./generated/pins.ts";
export { ABSOLUTE_MAX_BYTES } from "./worker-core.ts";
export { createPydiggsHandler, type PydiggsHandlerOptions } from "./handler.ts";
export { vendor, type VendoredFile, type VendorOptions, type VendorResult } from "./vendor.ts";

export interface PydiggsNodeOptions {
  /**
   * Largest document accepted, in bytes. Default: 25 MiB, as in the browser. A server
   * may go higher, up to `ABSOLUTE_MAX_BYTES` (256 MiB). Reading needs about 14 times
   * the document in memory (1.4 GiB at 100 MiB) and takes minutes at that size, so size
   * the server, and its timeouts, for the largest document you accept.
   */
  maxBytes?: number;
  /**
   * Directory where Pyodide keeps the packages it downloads on first start (lxml and
   * its dependencies). Set it to a persistent directory so a restart downloads nothing.
   */
  packageCacheDir?: string;
  /**
   * Path of a pure pydiggs wheel on disk (`pydiggs-X.Y.Z-py3-none-any.whl`), installed
   * with no download. Default: release `PYDIGGS_VERSION` from PyPI. With this and a
   * warm `packageCacheDir`, starting needs no network at all.
   */
  pydiggsWheelPath?: string;
  /**
   * The sha256 of the wheel at `pydiggsWheelPath`, as 64 hex digits. The wheel is
   * checked against it before it is unpacked; one that does not match is never
   * installed, and loading fails. Default: no check of a wheel from disk (the default
   * release from PyPI is always checked against its own pinned sha256). Without
   * `pydiggsWheelPath` the default release must match it too, and a build of this
   * package with no pinned wheel fails to load, since it has no wheel to check.
   */
  pydiggsWheelSha256?: string;
  /**
   * Where `pyodide` is, when it cannot be found from this package (some monorepos): a
   * path or file URL of its `pyodide.mjs`. Default: the `pyodide` package.
   */
  pyodideModule?: string | URL;
  /**
   * Experimental. A directory where the first start saves a snapshot of the freshly
   * started Pyodide runtime (about 30 MiB), so later starts, and restarts after a
   * timeout, restore it instead of starting the runtime again: about a second faster.
   * It uses Pyodide options that are not public yet, so it is tied to the pinned Pyodide
   * and falls back to a normal start whenever the snapshot cannot be used. Use a
   * directory only this server writes: a snapshot is the runtime's memory.
   */
  startupSnapshotDir?: string;
  /** Called as loading moves on: "runtime", "packages", "pydiggs", "warm-up". */
  onProgress?: (stage: LoadStage) => void;
  /**
   * Longest a document may run, in milliseconds. Default: 60 000, as in pyDIGGS's own
   * server. Past it the document fails with code "timeout": the worker is interrupted,
   * and replaced if it has not stopped within `interruptGraceMs`. `0` or `Infinity`
   * turns the limit off.
   */
  timeoutMs?: number;
  /**
   * After a request runs past `timeoutMs`, how long to wait for the interrupted worker
   * to stop before replacing it, in milliseconds. Default: 2 000. Only used where the
   * worker can be interrupted.
   */
  interruptGraceMs?: number;
  /**
   * Stop the worker after this long with nothing to do, in milliseconds, to give its
   * memory back (about 90 MiB, more after a large document); the next request starts
   * it again in about two seconds. Default: `Infinity`, never.
   */
  idleTimeoutMs?: number;
  /** Advanced: the worker file. Default: this package's `node-worker.js`. */
  workerUrl?: URL;
}

/** Why a request failed when the document itself was not the reason. */
export type PydiggsNodeErrorCode = WorkerErrorCode;

/**
 * The worker failed to load, refused the document, or was stopped. `code` is
 * "timeout" when the document ran past `timeoutMs`, "crashed" when the worker thread
 * died on it (out of memory, say); either way a fresh worker takes the next document.
 */
export class PydiggsNodeError extends PydiggsWorkerError {
  override name: string = "PydiggsNodeError";
}

function fileUrl(location: string | URL): string {
  if (location instanceof URL) return location.href;
  return isAbsolute(location) ? pathToFileURL(location).href : location;
}

// A worker thread speaks `on("message")`; the shared client expects a Web Worker's shape.
function adapt(thread: Worker): WorkerLike {
  const like: WorkerLike = {
    onmessage: null,
    onerror: null,
    postMessage: (message: unknown, transfer?: Transferable[]) =>
      thread.postMessage(message, transfer as unknown as Parameters<Worker["postMessage"]>[1]),
    terminate: () => thread.terminate(),
  };
  thread.on("message", (data: unknown) => like.onmessage?.({ data } as MessageEvent));
  thread.on("error", (error: Error) => like.onerror?.({ message: error.message } as ErrorEvent));
  thread.on("exit", (code: number) => {
    if (code !== 0) like.onerror?.({ message: `the worker thread exited with code ${code}` } as ErrorEvent);
  });
  return like;
}

/** pyDIGGS's own server stops a document after 60 s; so does this, by default. */
export const DEFAULT_TIMEOUT_MS: number = 60_000;

/**
 * pydiggs in a Node worker thread, with a supervisor around it. Loading starts when it
 * is constructed; documents made meanwhile wait. Documents run one at a time, in
 * arrival order, so for more throughput use a `PydiggsPool`.
 *
 * A document that runs past `timeoutMs` fails with code "timeout". The worker is
 * interrupted first (Pyodide's `setInterruptBuffer`): reading, which is Python, stops at
 * once and the worker is kept; validation finishes the lxml step it is in, and if that
 * takes longer than `interruptGraceMs` the thread is replaced and a fresh one takes the
 * documents still waiting. A worker that dies on a document is replaced the same way.
 * A worker that fails to load is not retried: that is a setup problem, reported by
 * `ready` and by every request.
 *
 * Call `terminate()` when done, or the thread keeps the process alive.
 */
export class PydiggsNode extends SupervisedWorker {
  constructor(options: PydiggsNodeOptions = {}) {
    const init: InitMessage = {
      type: "init",
      maxBytes: Math.min(options.maxBytes ?? DEFAULT_MAX_BYTES, ABSOLUTE_MAX_BYTES),
    };
    if (options.pyodideModule !== undefined) init.pyodideModuleUrl = fileUrl(options.pyodideModule);
    if (options.packageCacheDir !== undefined) init.packageCacheDir = options.packageCacheDir;
    if (options.pydiggsWheelPath !== undefined) init.pydiggsWheelPath = options.pydiggsWheelPath;
    if (options.pydiggsWheelSha256 !== undefined) init.pydiggsWheelSha256 = options.pydiggsWheelSha256;
    if (options.startupSnapshotDir !== undefined) init.startupSnapshotDir = options.startupSnapshotDir;
    const timeout = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    const workerUrl = options.workerUrl ?? new URL("./node-worker.js", import.meta.url);
    const makeError = (message: string, code?: WorkerErrorCode, problem?: ServiceProblem): PydiggsNodeError =>
      new PydiggsNodeError(message, code, problem);
    super({
      label: "PydiggsNode",
      timeoutMs: Number.isFinite(timeout) && timeout > 0 ? timeout : Number.POSITIVE_INFINITY,
      makeError,
      ...(options.interruptGraceMs !== undefined ? { interruptGraceMs: options.interruptGraceMs } : {}),
      ...(options.idleTimeoutMs !== undefined ? { idleTimeoutMs: options.idleTimeoutMs } : {}),
      start: () =>
        new WorkerClient({
          worker: adapt(new Worker(workerUrl)),
          init: { ...init },
          onProgress: options.onProgress,
          makeError: (message, problem) => makeError(message, undefined, problem),
        }),
    });
  }
}
