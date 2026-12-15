// The page side of the pydiggs worker protocol, shared by PydiggsBrowser (a Web Worker)
// and PydiggsNode (a worker thread). It sends the configuration, tracks loading, queues
// requests by id, and turns replies into resolved or rejected promises.

import type {
  ConformanceCatalogue,
  ConformanceChallenge,
  ConformanceFile,
  ConformanceGradeResult,
  ConformanceVerification,
} from "./conformance.ts";
import { PydiggsError } from "./errors.ts";
import type { DiggsDiffDocument } from "./generated/diff.ts";
import type { DiggsFindingsDocument } from "./generated/findings.ts";
import type {
  Capabilities,
  ConversionResult,
  ConvertAgsVersion,
  ConvertDiggsVersion,
  ConvertTarget,
  DiffMatch,
  DiggsVersion,
  RuleInfo,
  RuleStep,
  SarifLog,
  TablesFromDiggsResult,
  TablesRoundTripResult,
  TablesToDiggsResult,
  ValidateCheck,
  Versions,
} from "./generated/http.ts";
import type { DiggsModelDocument } from "./generated/model.ts";
import type {
  InitMessage,
  LoadStage,
  ReplyMessage,
  RequestKind,
  RequestMessage,
  RequestParameters,
  RuntimeVersions,
  ServiceProblem,
} from "./protocol.ts";
import { INTERRUPT_BYTES } from "./protocol.ts";

export type {
  Capabilities,
  ConversionResult,
  ConvertAgsVersion,
  ConvertDiggsVersion,
  ConvertTarget,
  DiffMatch,
  DiggsVersion,
  RuleInfo,
  RuleStep,
  SarifLog,
  TablesFromDiggsResult,
  TablesRoundTripResult,
  TablesToDiggsResult,
  ValidateCheck,
  Versions,
} from "./generated/http.ts";

/** The part of a worker this package uses: a Web `Worker`, or an adapted worker thread. */
export interface WorkerLike {
  postMessage(message: unknown, transfer?: Transferable[]): void;
  terminate(): unknown;
  onmessage: ((event: MessageEvent) => unknown) | null;
  onerror: ((event: ErrorEvent) => unknown) | null;
}

/**
 * Where the worker is: still loading, ready for documents, stopped after `idleTimeoutMs`
 * with nothing to do (the next request starts it again), or out of service.
 */
export type WorkerStatus = "loading" | "ready" | "idle" | "failed";

/** A DIGGS document held in memory. */
export type DocumentBytes = Blob | ArrayBuffer | ArrayBufferView;

export interface WorkerCallOptions {
  /**
   * Stops waiting for the answer. Where the worker can be interrupted (Node, and pages
   * that are cross-origin isolated) the work itself stops too; elsewhere the worker
   * finishes it before taking the next request.
   */
  signal?: AbortSignal;
}

export interface WorkerRequestOptions extends WorkerCallOptions {
  /** File name to report. Default: the `File`'s own name, else `input.xml`. */
  name?: string;
}

export interface WorkerValidateOptions extends WorkerRequestOptions {
  /** Steps to run. Default: all. */
  checks?: readonly ValidateCheck[];
  /** DIGGS version to check against. Default: detected. */
  diggsVersion?: DiggsVersion;
  /**
   * Most findings reported: a positive whole number. When it is reached the list
   * stops, with one `structure.findings-truncated` finding to say so. Default:
   * pyDIGGS's, 10 000. Anything else (`0`, a fraction, `Infinity`) is refused as
   * `invalid-parameter`.
   */
  maxFindings?: number;
  /**
   * Seconds pyDIGGS may spend on the document: more than 0, at most 86 400 (anything
   * else is refused as `invalid-parameter`). pyDIGGS checks the clock between steps,
   * so a step that has started finishes first; running out still gives a findings
   * document, with a `structure.timeout` error. Default: no budget. The engine's
   * `timeoutMs` is separate: it stops the request with an error.
   */
  timeBudgetSeconds?: number;
}

/** The largest `timeBudgetSeconds`: one day, pyDIGGS's own ceiling. */
export const MAX_TIME_BUDGET_SECONDS: number = 86_400;

export interface WorkerReadOptions extends WorkerRequestOptions {
  /** DIGGS version to read as. Default: detected. */
  diggsVersion?: DiggsVersion;
  /**
   * Which result tables keep their values: `"all"` (the default), `"none"`, or the
   * keys of the nodes whose tables you want (at most 1,000). A table that is left out
   * keeps its columns and `row_count`. `true` and `false` mean "all" and "none".
   * Reading the same file again for other tables is fast: pydiggs keeps the last few
   * files it read.
   */
  results?: boolean | "all" | "none" | readonly string[];
}

export interface WorkerConvertOptions extends WorkerRequestOptions {
  /**
   * What to write: `"diggs"` (the default: the input is AGS4) or `"ags4"` (the input is
   * DIGGS XML; pyDIGGS 1.11 or later).
   */
  to?: ConvertTarget;
  /** For `to: "diggs"`: DIGGS version of the output. Default: the converter's, 3.0.0. */
  diggsVersion?: ConvertDiggsVersion;
  /** For `to: "ags4"`: AGS4 version of the output. Default: 4.2. */
  agsVersion?: ConvertAgsVersion;
}

export interface WorkerAgs4CheckOptions extends WorkerRequestOptions {
  /**
   * An AGS4 data dictionary to check against (pyDIGGS bundles none). Without one, the
   * rules that need it check only what the file itself declares.
   */
  dictionary?: DocumentBytes;
}

/** The comparison options of `diff`, as `pydiggs.diff.compare` takes them. */
export interface DiffCompareOptions {
  /**
   * How records are paired: `"auto"` (the default; by gml:id, then by natural key),
   * `"gml-id"` (ids only; also written `"gml_id"`) or `"natural"` (natural keys only).
   */
  match?: DiffMatch;
  /** Two numbers are equal within this fraction of the larger one: 0 to less than 1. Default: 1e-9. */
  relTol?: number;
  /** Or within this much, in the value's own unit. Default: 0. */
  absTol?: number;
  /** Most changes listed; the counts stay exact, and a cut list is `complete: false`. Default: 10000. */
  maxChanges?: number;
  /** Also list values only written differently (1.50 and 1.5). Default: false. */
  showReformatted?: boolean;
  /** Also list records whose gml:id changed (never a difference). Default: false. */
  showRenamed?: boolean;
}

export interface WorkerDiffOptions extends WorkerCallOptions, DiffCompareOptions {
  /** Name to report the old file as. Default: the `File`'s own name, else `input.xml`. */
  oldName?: string;
  /** Name to report the new file as. Default: the `File`'s own name, else `input.xml`. */
  newName?: string;
  /**
   * The largest answer pyDIGGS may build, in bytes; a larger one is refused as
   * `result-too-large` before it is built. Default: pyDIGGS's, 256 MiB.
   */
  maxResultBytes?: number;
}

/** The parameters of a comparison, in the HTTP API's own names; only those given. */
export function diffParameters(options: DiffCompareOptions): RequestParameters {
  const parameters: RequestParameters = {};
  if (options.match !== undefined) parameters.match = options.match;
  if (options.relTol !== undefined) parameters.rel_tol = options.relTol;
  if (options.absTol !== undefined) parameters.abs_tol = options.absTol;
  if (options.maxChanges !== undefined) parameters.max_changes = options.maxChanges;
  if (options.showReformatted !== undefined) parameters.show_reformatted = options.showReformatted;
  if (options.showRenamed !== undefined) parameters.show_renamed = options.showRenamed;
  return parameters;
}

export interface WorkerTablesOptions extends WorkerCallOptions {
  /**
   * Name to report the package (or, for `tablesFromDiggs`, the DIGGS file) as; the
   * output is named after it. Default: the `File`'s own name, else pyDIGGS's own
   * (`tables.zip` for a package, `input.xml` for a DIGGS file).
   */
  name?: string;
  /**
   * The largest answer pyDIGGS may build, in bytes; a larger one is refused as
   * `result-too-large`. A positive whole number; anything else (`0`, `Infinity`, a
   * fraction) is refused as `invalid-parameter`. Default: pyDIGGS's, 256 MiB.
   * `checkTables` answers with findings, which pyDIGGS does not hold to it.
   */
  maxResultBytes?: number;
}

export interface ConformanceOptions extends WorkerCallOptions {
  /**
   * Seconds for reading, and again for validating, each file graded: more than 0, at
   * most 86 400 (anything else is refused as `invalid-parameter`). A pairwise challenge
   * spends it twice, since the other product's export is graded again when it is
   * loaded. Default: the suite's, 120. The engine's `timeoutMs` is separate.
   */
  timeBudgetSeconds?: number;
}

export interface ConformanceSubmissionOptions extends ConformanceOptions {
  /**
   * The submission's file name, which the evidence records. Default: the `File`'s own
   * name, else pyDIGGS's, `submission`.
   */
  name?: string;
}

/** What `conformanceNew` makes a challenge of (preview). */
export interface ConformanceNewRequest {
  /** The class, as `conformanceClasses()` lists it: `spt-export`, say. */
  classId: string;
  /** Your product's name, which the challenge and its evidence record. */
  product: string;
  /** Your product's version. */
  version: string;
  /** 1 to 64 letters, digits, `.`, `_` or `-`. Default: a random one. */
  seed?: string;
  /**
   * For a pairwise import challenge: another product's passing evidence of an export
   * class, and the DIGGS file that evidence graded. The challenge's ZIP then holds that
   * file as `challenge.xml`.
   */
  fromExport?: { evidence: DocumentBytes; export: DocumentBytes };
}

export interface WorkerRulesOptions extends WorkerCallOptions {
  /** Only the rules of this step. */
  step?: RuleStep;
}

/**
 * Why a request failed when the document itself was not the reason: "timeout" (it ran
 * past the time limit), "crashed" (the worker died on it, out of memory say). Either
 * way the next request runs.
 */
export type WorkerErrorCode = "timeout" | "crashed";

/**
 * The worker failed to load, refused the request, or was stopped. `code` is "timeout"
 * or "crashed" when the document was not the reason. `problem` is pydiggs's own answer
 * when it refused the request, with the codes and fixed texts of its HTTP API:
 * `invalid-document` with a `kind` for bytes that are not DIGGS, `invalid-parameter`
 * with `errors`, `input-too-large`, and so on.
 */
export class PydiggsWorkerError extends PydiggsError {
  override name: string = "PydiggsWorkerError";
  readonly code: WorkerErrorCode | undefined;
  readonly problem: ServiceProblem | undefined;

  constructor(message: string, code?: WorkerErrorCode, problem?: ServiceProblem) {
    super(message);
    this.code = code;
    this.problem = problem;
  }
}

export type { ServiceProblem } from "./protocol.ts";
export type {
  ConformanceCatalogue,
  ConformanceChallenge,
  ConformanceClass,
  ConformanceDirection,
  ConformanceEvidence,
  ConformanceFile,
  ConformanceGradeResult,
  ConformanceVerification,
} from "./conformance.ts";

interface Pending {
  resolve: (document: unknown) => void;
  reject: (reason: unknown) => void;
}

// The worker receives its own copy, so the caller's buffer is never detached.
async function copyBytes(input: DocumentBytes): Promise<ArrayBuffer> {
  if (input instanceof Blob) return input.arrayBuffer();
  const copy = new ArrayBuffer(input.byteLength);
  new Uint8Array(copy).set(
    input instanceof ArrayBuffer
      ? new Uint8Array(input)
      : new Uint8Array(input.buffer, input.byteOffset, input.byteLength),
  );
  return copy;
}

export function documentName(input: DocumentBytes, name: string | undefined): string {
  return givenName(input, name) ?? "input.xml";
}

// The name given, else a `File`'s own name; undefined lets pyDIGGS choose (for AGS4).
function givenName(input: DocumentBytes, name: string | undefined): string | undefined {
  if (name !== undefined) return name;
  return "name" in input && typeof input.name === "string" && input.name !== "" ? input.name : undefined;
}

/** The `select` pydiggs's service layer takes, from a `results` option. */
export function selectResults(results: WorkerReadOptions["results"]): RequestParameters["select"] | undefined {
  if (results === undefined || results === true || results === "all") return undefined;
  if (results === false || results === "none") return { results: "none" };
  return { results: [...results] };
}

/**
 * Whether this platform can share memory with a worker, which interrupting Python
 * needs: always in Node, and in a page only when it is cross-origin isolated (served
 * with `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy:
 * require-corp` or `credentialless`).
 */
export function canInterrupt(): boolean {
  if (typeof SharedArrayBuffer === "undefined") return false;
  const isolated = (globalThis as { crossOriginIsolated?: boolean }).crossOriginIsolated;
  return isolated !== false;
}

export interface WorkerClientSetup {
  worker: WorkerLike;
  init: InitMessage;
  onProgress?: ((stage: LoadStage) => void) | undefined;
  makeError: (message: string, problem?: ServiceProblem) => PydiggsWorkerError;
  /** Give the worker an interrupt buffer when the platform allows it. Default: true. */
  interruptible?: boolean;
}

export class WorkerClient {
  /** Settles once the worker has loaded Pyodide and pydiggs, or failed to. */
  readonly ready: Promise<RuntimeVersions>;
  /** True when `interrupt()` can stop the Python that is running. */
  readonly interruptible: boolean;

  #status: "loading" | "ready" | "failed" = "loading";
  readonly #worker: WorkerLike;
  readonly #maxBytes: number;
  readonly #makeError: (message: string, problem?: ServiceProblem) => PydiggsWorkerError;
  readonly #pending: Map<number, Pending> = new Map();
  readonly #interrupt: Uint8Array | undefined;
  readonly #stopped: Int32Array | undefined;
  #nextId: number = 1;
  #failure: PydiggsWorkerError | undefined;

  constructor(setup: WorkerClientSetup) {
    this.#worker = setup.worker;
    this.#maxBytes = setup.init.maxBytes;
    this.#makeError = setup.makeError;
    const init: InitMessage = { ...setup.init };
    if ((setup.interruptible ?? true) && canInterrupt()) {
      init.interruptBuffer = new SharedArrayBuffer(INTERRUPT_BYTES);
      this.#interrupt = new Uint8Array(init.interruptBuffer, 0, 1);
      this.#stopped = new Int32Array(init.interruptBuffer, 4, 1);
    }
    this.interruptible = this.#interrupt !== undefined;

    let resolveReady!: (versions: RuntimeVersions) => void;
    let rejectReady!: (reason: unknown) => void;
    this.ready = new Promise<RuntimeVersions>((resolve, reject) => {
      resolveReady = resolve;
      rejectReady = reject;
    });
    // A caller who never awaits `ready` still learns of a failure from each request.
    this.ready.catch(() => {});

    const onProgress = setup.onProgress;
    this.#worker.onmessage = (event: MessageEvent): void => {
      const reply = event.data as ReplyMessage;
      switch (reply.type) {
        case "progress":
          if (this.#status === "loading") onProgress?.(reply.stage);
          break;
        case "ready":
          if (this.#status === "loading") this.#status = "ready";
          resolveReady(reply.versions);
          break;
        case "failed":
          rejectReady(this.#fail(`pydiggs could not be loaded: ${reply.message}`));
          break;
        case "result":
          this.#settle(reply.id)?.resolve(reply.document);
          break;
        case "error":
          this.#settle(reply.id)?.reject(this.#makeError(reply.message, reply.problem));
          break;
      }
    };
    this.#worker.onerror = (event: ErrorEvent): void => {
      rejectReady(this.#fail(`the pydiggs worker failed: ${event.message || "unknown error"}`));
    };
    this.#worker.postMessage(init);
  }

  /**
   * "loading" until the worker has Pyodide and pydiggs, then "ready"; "failed" once
   * loading failed or the worker was terminated, after which every request is refused.
   */
  get status(): "loading" | "ready" | "failed" {
    return this.#status;
  }

  /** How many requests are waiting for an answer. */
  get pending(): number {
    return this.#pending.size;
  }

  /**
   * Validates a document. A malformed or invalid document is not an error: it comes
   * back as findings, with the verdict in `files[0].verdict`.
   */
  validate(input: DocumentBytes, options: WorkerValidateOptions = {}): Promise<DiggsFindingsDocument> {
    return this.#validate(input, options, {}) as Promise<DiggsFindingsDocument>;
  }

  /** Validates a document and returns the findings as a SARIF 2.1.0 log. */
  validateSarif(input: DocumentBytes, options: WorkerValidateOptions = {}): Promise<SarifLog> {
    return this.#validate(input, options, { format: "sarif" }) as Promise<SarifLog>;
  }

  async #validate(input: DocumentBytes, options: WorkerValidateOptions, extra: RequestParameters): Promise<unknown> {
    const parameters: RequestParameters = { ...validateParameters(options), ...this.#validateLimits(options), ...extra };
    return this.#document("validate", input, options, parameters);
  }

  // Checked here, in pyDIGGS's words: pyDIGGS takes these limits from its adapter and
  // raises on a bad one, and JSON has no Infinity (it would arrive as null: no limit).
  #validateLimits(options: WorkerValidateOptions): RequestParameters {
    const parameters: RequestParameters = {};
    const errors: { parameter: string; problem: string }[] = [];
    const { maxFindings, timeBudgetSeconds } = options;
    if (maxFindings !== undefined) {
      if (Number.isSafeInteger(maxFindings) && maxFindings >= 1) parameters.max_findings = maxFindings;
      else errors.push({ parameter: "max_findings", problem: "must be a positive integer" });
    }
    if (timeBudgetSeconds !== undefined) {
      const valid =
        typeof timeBudgetSeconds === "number" && timeBudgetSeconds > 0 && timeBudgetSeconds <= MAX_TIME_BUDGET_SECONDS;
      if (valid) parameters.time_budget = timeBudgetSeconds;
      else {
        errors.push({
          parameter: "time_budget",
          problem: `must be a positive number of seconds, at most ${MAX_TIME_BUDGET_SECONDS}`,
        });
      }
    }
    if (errors.length > 0) {
      throw this.#makeError("invalid parameters", { code: "invalid-parameter", detail: "invalid parameters", errors });
    }
    return parameters;
  }

  /**
   * Reads a document into a diggs-model document: boreholes, samples, tests and their
   * result tables. Reading is not validating; call `validate` for a verdict.
   */
  read(input: DocumentBytes, options: WorkerReadOptions = {}): Promise<DiggsModelDocument> {
    const parameters: RequestParameters = {};
    if (options.diggsVersion !== undefined) parameters.diggs_version = options.diggsVersion;
    const select = selectResults(options.results);
    if (select) parameters.select = select;
    return this.#document("read", input, options, parameters) as Promise<DiggsModelDocument>;
  }

  /**
   * Converts an AGS4 file to DIGGS, or with `to: "ags4"` a DIGGS document to AGS4, as
   * `/v1/convert` does. `conversionOutput(result)` gives the output, checked against its
   * sha256. Bytes that are not of the input's format are an error with `problem.code`
   * "invalid-document".
   */
  convert(input: DocumentBytes, options: WorkerConvertOptions = {}): Promise<ConversionResult> {
    const parameters: RequestParameters = { to: options.to ?? "diggs" };
    if (options.diggsVersion !== undefined) parameters.diggs_version = options.diggsVersion;
    if (options.agsVersion !== undefined) parameters.ags_version = options.agsVersion;
    return this.#document("convert", input, options, parameters) as Promise<ConversionResult>;
  }

  /** Checks an AGS4 file against the AGS4 rules; the answer is a findings document. */
  checkAgs4(input: DocumentBytes, options: WorkerAgs4CheckOptions = {}): Promise<DiggsFindingsDocument> {
    return this.#document("ags4-check", input, options, {}, options.dictionary) as Promise<DiggsFindingsDocument>;
  }

  /** Checks an AGS4 file and returns the findings as a SARIF 2.1.0 log. */
  checkAgs4Sarif(input: DocumentBytes, options: WorkerAgs4CheckOptions = {}): Promise<SarifLog> {
    return this.#document("ags4-check", input, options, { format: "sarif" }, options.dictionary) as Promise<SarifLog>;
  }

  /**
   * Compares two DIGGS files, as `/v1/diff` does: what was added, removed or changed,
   * as a diggs-diff 1.0 document. Each file is held to the size limit on its own.
   * Bytes that are not a DIGGS document are an error with `problem.code`
   * "invalid-document" and `problem.errors` naming the file ("old" or "new"). Needs
   * pyDIGGS 1.13 or later.
   */
  async diff(oldInput: DocumentBytes, newInput: DocumentBytes, options: WorkerDiffOptions = {}): Promise<DiggsDiffDocument> {
    options.signal?.throwIfAborted();
    if (this.#failure) throw this.#failure;
    for (const input of [oldInput, newInput]) this.#checkSize(input);
    const [oldData, newData] = await Promise.all([copyBytes(oldInput), copyBytes(newInput)]);
    const parameters = diffParameters(options);
    if (options.maxResultBytes !== undefined) parameters.max_result_bytes = options.maxResultBytes;
    return this.#send("diff", documentName(oldInput, options.oldName), oldData, parameters, options.signal, undefined, {
      name: documentName(newInput, options.newName),
      data: newData,
    }) as Promise<DiggsDiffDocument>;
  }

  /**
   * Writes a package of DIGGS tables profile tables as DIGGS 3.0.0, as
   * `/v1/tables/to-diggs` does (preview). The package is a ZIP of one CSV file per table
   * and, optionally, `datapackage.json`. `conversionOutput(result)` gives the DIGGS file,
   * checked against its sha256; `report` names every row or value not carried. A ZIP
   * that is not a package of the profile is an error with `problem.code`
   * "invalid-document". Needs pyDIGGS 1.17 or later.
   */
  tablesToDiggs(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<TablesToDiggsResult> {
    return this.#tables("to-diggs", input, options) as Promise<TablesToDiggsResult>;
  }

  /**
   * Checks a package of profile tables against the DIGGS dictionaries, as
   * `/v1/tables/check` does (preview): a diggs-findings document of step `tables`.
   * Problems in rows are findings, not errors. Needs pyDIGGS 1.17 or later.
   */
  checkTables(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<DiggsFindingsDocument> {
    return this.#tables("check", input, options) as Promise<DiggsFindingsDocument>;
  }

  /**
   * Writes a package as DIGGS, validates it, reads it back and compares it, value by
   * value, with what was sent, as `/v1/tables/round-trip` does (preview). A failed round
   * trip is a result with `ok: false`, not an error. Needs pyDIGGS 1.17 or later.
   */
  tablesRoundTrip(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<TablesRoundTripResult> {
    return this.#tables("round-trip", input, options) as Promise<TablesRoundTripResult>;
  }

  /**
   * Turns one DIGGS file into tables of the profile, as `/v1/tables/from-diggs` does
   * (preview): `conversionOutput(result)` gives the package ZIP (a CSV file per table,
   * `datapackage.json` and `plan.json`), and `plan` the tables in load order. Bytes that
   * are not a DIGGS document are an error with `problem.code` "invalid-document". Needs
   * pyDIGGS 1.17 or later.
   */
  async tablesFromDiggs(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<TablesFromDiggsResult> {
    return (await this.#document("tables-from-diggs", input, options, this.#resultLimit(options))) as TablesFromDiggsResult;
  }

  /**
   * The classes a conformance challenge can be made for, the suite's version and its
   * statement of what a result shows, and what is not testable yet (preview). Needs
   * pyDIGGS 1.19 or later.
   */
  conformanceClasses(options: WorkerCallOptions = {}): Promise<ConformanceCatalogue> {
    return this.#send("conformance-classes", undefined, undefined, {}, options.signal) as Promise<ConformanceCatalogue>;
  }

  /**
   * Makes a conformance challenge, as `pydiggs conformance new` does (preview):
   * `conversionOutput(result)` gives its folder as a ZIP. With `fromExport` it is a
   * pairwise import challenge, made from another product's graded export. A class,
   * product, version or seed pyDIGGS cannot use is an error with `problem.code`
   * "invalid-parameter". Needs pyDIGGS 1.19 or later.
   */
  async conformanceNew(request: ConformanceNewRequest, options: ConformanceOptions = {}): Promise<ConformanceChallenge> {
    options.signal?.throwIfAborted();
    if (this.#failure) throw this.#failure;
    const parameters: RequestParameters = { ...this.#conformanceBudget(options) };
    if (request.classId !== undefined) parameters.class_id = request.classId;
    if (request.product !== undefined) parameters.product = request.product;
    if (request.version !== undefined) parameters.version = request.version;
    if (request.seed !== undefined) parameters.seed = request.seed;
    let data: ArrayBuffer | undefined;
    let evidence: ArrayBuffer | undefined;
    if (request.fromExport !== undefined) {
      this.#checkSize(request.fromExport.export);
      [evidence, data] = await Promise.all([copyBytes(request.fromExport.evidence), copyBytes(request.fromExport.export)]);
    }
    return this.#send("conformance-new", undefined, data, parameters, options.signal, undefined, undefined, evidence) as Promise<ConformanceChallenge>;
  }

  /**
   * pyDIGGS's own known-good DIGGS file for a challenge, a way to try the flow
   * (preview). `challenge` is its `challenge.json` or its ZIP; a pairwise challenge is
   * taken as the ZIP only. `conversionOutput(result)` gives the file. Needs pyDIGGS 1.19
   * or later.
   */
  async conformanceReference(challenge: DocumentBytes, options: ConformanceOptions = {}): Promise<ConformanceFile> {
    return (await this.#conformance("conformance-reference", challenge, undefined, undefined, options)) as ConformanceFile;
  }

  /**
   * Grades a submission against a challenge, as `pydiggs conformance grade` does
   * (preview). The class decides what the submission is: the DIGGS file your product
   * exported, or the filled `answers.csv` of an import class. A file that fails, or is
   * not DIGGS at all, is a result with `passed: false`, not an error. `challenge` is its
   * `challenge.json` or its ZIP; a pairwise challenge is taken as the ZIP only. Needs
   * pyDIGGS 1.19 or later.
   */
  async conformanceGrade(
    challenge: DocumentBytes,
    submission: DocumentBytes,
    options: ConformanceSubmissionOptions = {},
  ): Promise<ConformanceGradeResult> {
    return (await this.#conformance("conformance-grade", challenge, submission, undefined, options)) as ConformanceGradeResult;
  }

  /**
   * Grades a submission again and compares the result with its evidence, as
   * `pydiggs conformance verify` does (preview): `reproduced` says whether grading again
   * gives the evidence. Needs pyDIGGS 1.19 or later.
   */
  async conformanceVerify(
    evidence: DocumentBytes,
    challenge: DocumentBytes,
    submission: DocumentBytes,
    options: ConformanceSubmissionOptions = {},
  ): Promise<ConformanceVerification> {
    return (await this.#conformance("conformance-verify", challenge, submission, evidence, options)) as ConformanceVerification;
  }

  /** What this pydiggs can do, as `/v1/capabilities` gives it. */
  capabilities(options: WorkerCallOptions = {}): Promise<Capabilities> {
    return this.#send("capabilities", undefined, undefined, {}, options.signal) as Promise<Capabilities>;
  }

  /** pydiggs's version, its findings schema and reference-data commits, as `/v1/versions` gives them. */
  versions(options: WorkerCallOptions = {}): Promise<Versions> {
    return this.#send("versions", undefined, undefined, {}, options.signal) as Promise<Versions>;
  }

  /** Every rule id pydiggs can emit; open families come as patterns. */
  listRules(options: WorkerRulesOptions = {}): Promise<RuleInfo[]> {
    const parameters: RequestParameters = options.step === undefined ? {} : { step: options.step };
    return this.#send("rules", undefined, undefined, parameters, options.signal) as Promise<RuleInfo[]>;
  }

  /** One rule. A well-formed id pydiggs does not emit comes back with `known: false`. */
  explainRule(ruleId: string, options: WorkerCallOptions = {}): Promise<RuleInfo> {
    return this.#send("explain", undefined, undefined, { rule_id: ruleId }, options.signal) as Promise<RuleInfo>;
  }

  /**
   * Asks the worker to stop the Python that is running: it answers that request with
   * code "cancelled" as soon as Python next checks (lxml's own C code does not check,
   * so a long schema validation finishes its step first). A request that was sent and
   * has not started is answered the same way without running. Does nothing where the
   * worker cannot be interrupted.
   */
  interrupt(): void {
    if (!this.#interrupt || !this.#stopped) return;
    // The oldest request without an answer is the one the worker is at. An aborted one is
    // no longer waiting here, so then it is the last one sent. The id goes first: a worker
    // that is about to start the request sees one or the other.
    const [oldest] = this.#pending.keys();
    Atomics.store(this.#stopped, 0, oldest ?? this.#nextId - 1);
    Atomics.store(this.#interrupt, 0, 2); // 2 is SIGINT
  }

  /** Stops the worker at once. Requests in flight are rejected; make a new instance to go on. */
  terminate(): void {
    this.#fail("the pydiggs worker was terminated");
    void this.#worker.terminate();
  }

  // The challenge and the submission are held to the size limit each, as the two files
  // of a comparison are; pyDIGGS holds the evidence to its own, smaller limit.
  async #conformance(
    type: RequestKind,
    challenge: DocumentBytes,
    submission: DocumentBytes | undefined,
    evidence: DocumentBytes | undefined,
    options: ConformanceSubmissionOptions,
  ): Promise<unknown> {
    options.signal?.throwIfAborted();
    if (this.#failure) throw this.#failure;
    const parameters = this.#conformanceBudget(options);
    for (const input of [challenge, submission]) if (input !== undefined) this.#checkSize(input);
    const [data, other, proof] = await Promise.all([
      copyBytes(challenge),
      submission === undefined ? undefined : copyBytes(submission),
      evidence === undefined ? undefined : copyBytes(evidence),
    ]);
    const name = submission === undefined ? undefined : givenName(submission, options.name);
    const second = other === undefined ? undefined : { name: "", data: other };
    return this.#send(type, name, data, parameters, options.signal, undefined, second, proof);
  }

  // Checked here, in pyDIGGS's words, as validate's time budget is.
  #conformanceBudget(options: ConformanceOptions): RequestParameters {
    const budget = options.timeBudgetSeconds;
    if (budget === undefined) return {};
    if (typeof budget === "number" && budget > 0 && budget <= MAX_TIME_BUDGET_SECONDS) return { time_budget: budget };
    throw this.#makeError("invalid parameters", {
      code: "invalid-parameter",
      detail: "invalid parameters",
      errors: [{ parameter: "time_budget", problem: `must be a positive number of seconds, at most ${MAX_TIME_BUDGET_SECONDS}` }],
    });
  }

  async #tables(operation: "to-diggs" | "check" | "round-trip", input: DocumentBytes, options: WorkerTablesOptions): Promise<unknown> {
    return this.#document("tables", input, options, { operation, ...this.#resultLimit(options) });
  }

  // Checked here, in pyDIGGS's words: JSON has no Infinity, so one sent on would reach
  // pyDIGGS as null, which there means no limit at all.
  #resultLimit(options: WorkerTablesOptions): RequestParameters {
    const limit = options.maxResultBytes;
    if (limit === undefined) return {};
    if (!Number.isSafeInteger(limit) || limit < 1) {
      throw this.#makeError("invalid parameters", {
        code: "invalid-parameter",
        detail: "invalid parameters",
        errors: [{ parameter: "max_result_bytes", problem: "must be a positive integer" }],
      });
    }
    return { max_result_bytes: limit };
  }

  async #document(
    type: RequestKind,
    input: DocumentBytes,
    options: WorkerRequestOptions,
    parameters: RequestParameters,
    dictionary?: DocumentBytes,
  ): Promise<unknown> {
    options.signal?.throwIfAborted();
    if (this.#failure) throw this.#failure;
    this.#checkSize(input);
    const data = await copyBytes(input);
    const extra = dictionary === undefined ? undefined : await copyBytes(dictionary);
    // AGS4 files and tables leave the default name to pyDIGGS.
    const ownDefault = type === "convert" || type === "ags4-check" || type === "tables" || type === "tables-from-diggs";
    const name = ownDefault ? givenName(input, options.name) : documentName(input, options.name);
    return this.#send(type, name, data, parameters, options.signal, extra);
  }

  #checkSize(input: DocumentBytes): void {
    const size = input instanceof Blob ? input.size : input.byteLength;
    if (size > this.#maxBytes) {
      throw this.#makeError(`the document is larger than ${this.#maxBytes} bytes`, {
        code: "input-too-large",
        detail: `larger than ${this.#maxBytes} bytes`,
      });
    }
  }

  #send(
    type: RequestKind,
    name: string | undefined,
    data: ArrayBuffer | undefined,
    parameters: RequestParameters,
    signal: AbortSignal | undefined,
    dictionary?: ArrayBuffer,
    other?: { name: string; data: ArrayBuffer },
    evidence?: ArrayBuffer,
  ): Promise<unknown> {
    try {
      signal?.throwIfAborted();
    } catch (error) {
      return Promise.reject(error);
    }
    if (this.#failure) return Promise.reject(this.#failure);
    const id = this.#nextId++;
    const message: RequestMessage = { id, type };
    if (name !== undefined) message.name = name;
    if (data !== undefined) message.data = data;
    if (dictionary !== undefined) message.dictionary = dictionary;
    if (other !== undefined) {
      if (other.name !== "") message.newName = other.name;
      message.newData = other.data;
    }
    if (evidence !== undefined) message.evidence = evidence;
    if (Object.keys(parameters).length > 0) message.parameters = parameters;
    return new Promise<unknown>((resolve, reject) => {
      const onAbort = (): void => {
        this.#pending.delete(id);
        reject(signal?.reason);
      };
      this.#pending.set(id, {
        resolve: (document) => {
          signal?.removeEventListener("abort", onAbort);
          resolve(document);
        },
        reject: (reason) => {
          signal?.removeEventListener("abort", onAbort);
          reject(reason);
        },
      });
      signal?.addEventListener("abort", onAbort, { once: true });
      this.#worker.postMessage(message, [data, dictionary, other?.data, evidence].filter((buffer) => buffer !== undefined));
    });
  }

  #settle(id: number): Pending | undefined {
    const pending = this.#pending.get(id);
    this.#pending.delete(id);
    return pending;
  }

  // Records the first failure, rejects everything in flight, and returns the failure.
  #fail(message: string): PydiggsWorkerError {
    this.#status = "failed";
    this.#failure ??= this.#makeError(message);
    const pending = [...this.#pending.values()];
    this.#pending.clear();
    for (const request of pending) request.reject(this.#failure);
    return this.#failure;
  }
}

function validateParameters(options: WorkerValidateOptions): RequestParameters {
  const parameters: RequestParameters = {};
  if (options.checks !== undefined) parameters.checks = [...options.checks];
  if (options.diggsVersion !== undefined) parameters.diggs_version = options.diggsVersion;
  return parameters;
}

export interface SupervisedWorkerSetup {
  /** Starts a fresh worker: on construction, after a timeout or a crash, and after idling. */
  start: () => WorkerClient;
  /** Longest a request may run once the worker is loaded; `Infinity` for no limit. */
  timeoutMs: number;
  /**
   * After a timeout, how long to wait for an interrupted worker to answer before
   * replacing it. Default: 2 000.
   */
  interruptGraceMs?: number;
  /**
   * Stop the worker after this long with nothing to do, to give its memory back; the
   * next request starts it again (from the cache: a few seconds). `Infinity` (the
   * default) keeps it running.
   */
  idleTimeoutMs?: number;
  makeError: (message: string, code?: WorkerErrorCode) => PydiggsWorkerError;
  /** Name used in the error a terminated instance gives, e.g. "PydiggsBrowser". */
  label: string;
}

/** How long an interrupted worker has to answer before it is replaced. */
export const DEFAULT_INTERRUPT_GRACE_MS: number = 2_000;

const positive = (value: number | undefined, fallback: number): number =>
  value !== undefined && Number.isFinite(value) && value > 0 ? value : fallback;

/**
 * A worker with a supervisor around it, shared by PydiggsBrowser and PydiggsNode.
 * Requests run one at a time, in arrival order (Pyodide is single-threaded anyway).
 *
 * A request that runs past `timeoutMs` fails with code "timeout". Where the worker can
 * be interrupted, the supervisor first asks it to stop and keeps the worker if it does
 * within `interruptGraceMs`; otherwise, or where it cannot be interrupted, the worker
 * is replaced and a fresh one takes the requests still waiting. A worker that dies on a
 * request is replaced the same way (code "crashed"). A worker that fails to load is not
 * retried: that is a setup problem, reported by `ready` and by every request. Loading
 * never counts against the limit.
 */
export class SupervisedWorker {
  readonly #setup: SupervisedWorkerSetup;
  readonly #loaded: WeakSet<WorkerClient> = new WeakSet();
  #client: WorkerClient;
  #queue: Promise<void> = Promise.resolve();
  #pending: number = 0;
  #restarts: number = 0;
  #idle: boolean = false;
  #idleTimer: ReturnType<typeof setTimeout> | undefined;
  #closed: PydiggsWorkerError | undefined;

  constructor(setup: SupervisedWorkerSetup) {
    this.#setup = setup;
    this.#client = this.#start();
  }

  /** Settles once the current worker has loaded Pyodide and pydiggs, or failed to. */
  get ready(): Promise<RuntimeVersions> {
    return this.#client.ready;
  }

  /** "loading" (also while a replacement worker starts), "ready", "idle", or "failed". */
  get status(): WorkerStatus {
    if (this.#closed) return "failed";
    return this.#idle ? "idle" : this.#client.status;
  }

  /** Requests waiting or running. */
  get pending(): number {
    return this.#pending;
  }

  /** How many times a worker was replaced after a timeout or a crash. */
  get restarts(): number {
    return this.#restarts;
  }

  /** True when a request that runs too long can be stopped without replacing the worker. */
  get interruptible(): boolean {
    return this.#client.interruptible;
  }

  /**
   * Validates a document. A malformed or invalid document is not an error: it comes
   * back as findings, with the verdict in `files[0].verdict`.
   */
  validate(input: DocumentBytes, options: WorkerValidateOptions = {}): Promise<DiggsFindingsDocument> {
    return this.#run(options.signal, (client) => client.validate(input, options));
  }

  /** Validates a document and returns the findings as a SARIF 2.1.0 log. */
  validateSarif(input: DocumentBytes, options: WorkerValidateOptions = {}): Promise<SarifLog> {
    return this.#run(options.signal, (client) => client.validateSarif(input, options));
  }

  /**
   * Reads a document into a diggs-model document: boreholes, samples, tests and their
   * result tables. Reading is not validating; call `validate` for a verdict. Bytes that
   * are not a DIGGS document are an error with `problem.code` "invalid-document".
   */
  read(input: DocumentBytes, options: WorkerReadOptions = {}): Promise<DiggsModelDocument> {
    return this.#run(options.signal, (client) => client.read(input, options));
  }

  /**
   * Converts an AGS4 file to DIGGS, or with `to: "ags4"` a DIGGS document to AGS4, as
   * `/v1/convert` does. `conversionOutput(result)` gives the output, checked against its
   * sha256.
   */
  convert(input: DocumentBytes, options: WorkerConvertOptions = {}): Promise<ConversionResult> {
    return this.#run(options.signal, (client) => client.convert(input, options));
  }

  /** Checks an AGS4 file against the AGS4 rules; the answer is a findings document. */
  checkAgs4(input: DocumentBytes, options: WorkerAgs4CheckOptions = {}): Promise<DiggsFindingsDocument> {
    return this.#run(options.signal, (client) => client.checkAgs4(input, options));
  }

  /** Checks an AGS4 file and returns the findings as a SARIF 2.1.0 log. */
  checkAgs4Sarif(input: DocumentBytes, options: WorkerAgs4CheckOptions = {}): Promise<SarifLog> {
    return this.#run(options.signal, (client) => client.checkAgs4Sarif(input, options));
  }

  /**
   * Compares two DIGGS files: what was added, removed or changed, as a diggs-diff 1.0
   * document (`/v1/diff`). Both files run as one request, under one time limit.
   */
  diff(oldInput: DocumentBytes, newInput: DocumentBytes, options: WorkerDiffOptions = {}): Promise<DiggsDiffDocument> {
    return this.#run(options.signal, (client) => client.diff(oldInput, newInput, options));
  }

  /**
   * Writes a package of DIGGS tables profile tables (a ZIP of CSV files) as DIGGS 3.0.0
   * (`/v1/tables/to-diggs`, preview). `conversionOutput(result)` gives the DIGGS file.
   */
  tablesToDiggs(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<TablesToDiggsResult> {
    return this.#run(options.signal, (client) => client.tablesToDiggs(input, options));
  }

  /** Checks a package of profile tables (`/v1/tables/check`, preview): a findings document. */
  checkTables(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<DiggsFindingsDocument> {
    return this.#run(options.signal, (client) => client.checkTables(input, options));
  }

  /**
   * Writes a package as DIGGS, reads it back and compares (`/v1/tables/round-trip`,
   * preview). A failed round trip is `ok: false`, not an error.
   */
  tablesRoundTrip(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<TablesRoundTripResult> {
    return this.#run(options.signal, (client) => client.tablesRoundTrip(input, options));
  }

  /**
   * Turns one DIGGS file into tables of the profile (`/v1/tables/from-diggs`, preview).
   * `conversionOutput(result)` gives the package ZIP.
   */
  tablesFromDiggs(input: DocumentBytes, options: WorkerTablesOptions = {}): Promise<TablesFromDiggsResult> {
    return this.#run(options.signal, (client) => client.tablesFromDiggs(input, options));
  }

  /**
   * The classes a conformance challenge can be made for, and the suite's statement of
   * what a result shows (preview).
   */
  conformanceClasses(options: WorkerCallOptions = {}): Promise<ConformanceCatalogue> {
    return this.#run(options.signal, (client) => client.conformanceClasses(options));
  }

  /**
   * Makes a conformance challenge (preview): `conversionOutput(result)` gives its folder
   * as a ZIP. With `fromExport`, a pairwise import challenge.
   */
  conformanceNew(request: ConformanceNewRequest, options: ConformanceOptions = {}): Promise<ConformanceChallenge> {
    return this.#run(options.signal, (client) => client.conformanceNew(request, options));
  }

  /** pyDIGGS's own known-good DIGGS file for a challenge (preview). */
  conformanceReference(challenge: DocumentBytes, options: ConformanceOptions = {}): Promise<ConformanceFile> {
    return this.#run(options.signal, (client) => client.conformanceReference(challenge, options));
  }

  /**
   * Grades a submission against a challenge (preview). A file that fails is a result
   * with `passed: false`, not an error. The challenge and the submission run as one
   * request, under one time limit.
   */
  conformanceGrade(
    challenge: DocumentBytes,
    submission: DocumentBytes,
    options: ConformanceSubmissionOptions = {},
  ): Promise<ConformanceGradeResult> {
    return this.#run(options.signal, (client) => client.conformanceGrade(challenge, submission, options));
  }

  /** Grades a submission again and compares the result with its evidence (preview). */
  conformanceVerify(
    evidence: DocumentBytes,
    challenge: DocumentBytes,
    submission: DocumentBytes,
    options: ConformanceSubmissionOptions = {},
  ): Promise<ConformanceVerification> {
    return this.#run(options.signal, (client) => client.conformanceVerify(evidence, challenge, submission, options));
  }

  /** What this pydiggs can do: its operations, their options and extras. */
  capabilities(options: WorkerCallOptions = {}): Promise<Capabilities> {
    return this.#run(options.signal, (client) => client.capabilities(options));
  }

  /** pydiggs's version, its findings schema and reference-data commits. */
  versions(options: WorkerCallOptions = {}): Promise<Versions> {
    return this.#run(options.signal, (client) => client.versions(options));
  }

  /** Every rule id pydiggs can emit; open families come as patterns. */
  listRules(options: WorkerRulesOptions = {}): Promise<RuleInfo[]> {
    return this.#run(options.signal, (client) => client.listRules(options));
  }

  /** One rule. A well-formed id pydiggs does not emit comes back with `known: false`. */
  explainRule(ruleId: string, options: WorkerCallOptions = {}): Promise<RuleInfo> {
    return this.#run(options.signal, (client) => client.explainRule(ruleId, options));
  }

  /** Stops the worker. Requests waiting or running are rejected; nothing runs after it. */
  terminate(): void {
    this.#closed ??= this.#setup.makeError(`${this.#setup.label} was terminated`);
    clearTimeout(this.#idleTimer);
    this.#client.terminate();
  }

  #start(): WorkerClient {
    const client = this.#setup.start();
    client.ready.then(
      () => this.#loaded.add(client),
      () => {},
    );
    return client;
  }

  // Replaces a worker that timed out or died. One that never loaded stays failed.
  #restart(client: WorkerClient): void {
    if (this.#closed || client !== this.#client || !this.#loaded.has(client)) return;
    client.terminate();
    this.#restarts++;
    this.#client = this.#start();
  }

  #run<T>(signal: AbortSignal | undefined, work: (client: WorkerClient) => Promise<T>): Promise<T> {
    this.#pending++;
    clearTimeout(this.#idleTimer);
    const turn = this.#queue.then(() => this.#attempt(signal, work));
    this.#queue = turn.then(
      () => {},
      () => {},
    );
    return turn.finally(() => {
      this.#pending--;
      if (this.#pending === 0) this.#armIdle();
    });
  }

  #armIdle(): void {
    const limit = this.#setup.idleTimeoutMs;
    if (limit === undefined || !Number.isFinite(limit) || limit <= 0 || this.#closed) return;
    clearTimeout(this.#idleTimer);
    this.#idleTimer = setTimeout(() => {
      if (this.#pending > 0 || this.#closed || this.#client.status !== "ready") return;
      this.#idle = true;
      this.#client.terminate();
    }, limit);
    // An idle timer alone must not keep a Node process alive.
    (this.#idleTimer as { unref?: () => void }).unref?.();
  }

  async #attempt<T>(signal: AbortSignal | undefined, work: (client: WorkerClient) => Promise<T>): Promise<T> {
    if (this.#closed) throw this.#closed;
    signal?.throwIfAborted();
    if (this.#idle) {
      this.#idle = false;
      this.#client = this.#start();
    }
    const client = this.#client;
    const limit = this.#setup.timeoutMs;
    const grace = positive(this.#setup.interruptGraceMs, DEFAULT_INTERRUPT_GRACE_MS);
    const running = work(client);
    // Stopping waiting is not enough when the work can be stopped too.
    const onAbort = (): void => client.interrupt();
    signal?.addEventListener("abort", onAbort, { once: true });
    let timer: ReturnType<typeof setTimeout> | undefined;
    let settled = false;
    let late = false;
    const timeoutError = (): PydiggsWorkerError =>
      this.#setup.makeError(`the request took longer than ${limit} ms`, "timeout");
    const timedOut = new Promise<never>((_, reject) => {
      if (!Number.isFinite(limit)) return;
      const arm = (): void => {
        if (settled) return;
        timer = setTimeout(() => {
          late = true;
          if (!client.interruptible) {
            this.#restart(client);
            reject(timeoutError());
            return;
          }
          // Ask Python to stop, and keep the worker if it answers within the grace
          // period. The next request waits for this, so it never lands on a worker
          // that is about to be replaced.
          client.interrupt();
          const replace = setTimeout(() => {
            this.#restart(client);
            reject(timeoutError());
          }, grace);
          running.then(
            () => clearTimeout(replace),
            () => clearTimeout(replace),
          );
        }, limit);
      };
      // The clock starts when the worker is loaded: loading is not the request's time.
      if (client.status === "ready") arm();
      else client.ready.then(arm, () => {});
    });
    try {
      return await Promise.race([running, timedOut]);
    } catch (error) {
      if (error instanceof PydiggsWorkerError && error.code === "timeout") throw error;
      // The worker stopped the request because the supervisor asked it to.
      if (late && error instanceof PydiggsWorkerError && error.problem?.code === "cancelled") throw timeoutError();
      if (this.#closed) throw this.#closed;
      if (client.status === "failed" && client === this.#client && this.#loaded.has(client)) {
        this.#restart(client);
        throw this.#setup.makeError(error instanceof Error ? error.message : String(error), "crashed");
      }
      throw error;
    } finally {
      settled = true;
      clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
    }
  }
}
