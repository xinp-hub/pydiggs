// The documents the conformance methods answer with (preview), as pyDIGGS's service layer
// writes them, in its own names. They are written by hand: the evidence schema is still
// 1.0-beta, so no types are generated from it, and any member may change in a client
// minor release while the suite is 1.0-beta (each change in the changelog).
//
// A result is self-tested: it shows what pyDIGGS found when it graded these files on the
// caller's own machine. The catalogue's `statement` says what a result does and does not
// show; show it with any result, and add no mark or wording of your own.

/** Whether a class tests writing DIGGS (`export`) or reading it (`import`). */
export type ConformanceDirection = "export" | "import";

/** One class a challenge can be made for. */
export interface ConformanceClass {
  /** The class id, such as `spt-export`. */
  id: string;
  title: string;
  direction: ConformanceDirection;
  /** The family of DIGGS data the class belongs to. */
  family: string;
}

/** `conformanceClasses()`: what the suite of this pyDIGGS can test. */
export interface ConformanceCatalogue {
  /** The suite's version, such as `1.0-beta.3`. */
  suite_version: string;
  /** The pyDIGGS release that answered. */
  pydiggs: string;
  /** What a result does and does not show, as the evidence states it. */
  statement: string;
  classes: ConformanceClass[];
  /** The titles of the parts of DIGGS the suite has no class for yet. */
  untestable: string[];
}

/**
 * `conformanceNew()`: a challenge, with its folder as a ZIP. `conversionOutput(result)`
 * gives the ZIP's bytes, checked against `output_sha256`. The same class, product,
 * version and seed give the same bytes.
 */
export interface ConformanceChallenge {
  class_id: string;
  title: string;
  direction: ConformanceDirection;
  seed: string;
  token: string;
  /** The challenge's id, which the evidence records. */
  id: string;
  /** The folder's name, `<class>-<seed>`: the ZIP holds the files under it. */
  folder: string;
  /** The names of the files in the folder. */
  files: string[];
  /** The text of `challenge.json`. */
  manifest: string;
  /** The text of `README.md`: what to do with the challenge. */
  readme: string;
  output_base64: string;
  output_sha256: string;
}

/**
 * The evidence document (`diggs-conformance`), loosely: the members a program usually
 * reads. Save `evidence_json` to keep the exact text, which `conformanceVerify` and
 * `pydiggs conformance verify` read.
 */
export interface ConformanceEvidence {
  format: string;
  schema_version: string;
  suite_version: string;
  verdict: "pass" | "fail";
  /** Always stated: a result graded on the vendor's own machine is `self-tested`. */
  tier: string;
  [member: string]: unknown;
}

/** `conformanceGrade()`: the grading of a submission. */
export interface ConformanceGradeResult {
  passed: boolean;
  evidence: ConformanceEvidence;
  /** The exact text `pydiggs conformance grade` writes as `evidence.json`. */
  evidence_json: string;
  /** Its `report.html`: a page to save and open, not markup to insert into yours. */
  report_html: string;
}

/** `conformanceVerify()`: the submission graded again and compared with the evidence. */
export interface ConformanceVerification {
  /** Grading again gives the evidence. */
  reproduced: boolean;
  /** The parts of the evidence that differ. */
  differences: string[];
  notes: string[];
  /** The verdict of the grading done now. */
  verdict: "pass" | "fail";
  class_id: string;
}

/**
 * `conformanceReference()`: pyDIGGS's own known-good DIGGS file for a challenge, a way to
 * try the flow. `conversionOutput(result)` gives its bytes.
 */
export interface ConformanceFile {
  output_name: string;
  output_base64: string;
  output_sha256: string;
}
