#!/usr/bin/env node
// For the "npm package follows pyDIGGS" workflow, after `follow-pydiggs.mjs --release`:
// writes what the workflow needs to commit the release through GitHub's API and open its
// pull request. It reads the working tree and calls nothing; the workflow makes the calls.
//
//   node js/scripts/follow-commit.mjs <out-dir>
//
// Environment: REPOSITORY (owner/name), BRANCH, HEAD (the commit the branch starts at).
// Writes <out-dir>/request.json (the GraphQL request), title.txt and body.md. Exits 4,
// writing nothing, when the working tree has no change; fails when it has any change
// other than a modification of the files a follow release may touch.

import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { commitRequest, releasePaths } from "./follow-release.mjs";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const out = process.argv[2];
const { REPOSITORY: repository, BRANCH: branch, HEAD: head } = process.env;
if (!out || !repository || !branch || !head) {
  throw new Error("usage: REPOSITORY=owner/name BRANCH=... HEAD=<sha> follow-commit.mjs <out-dir>");
}

const porcelain = execFileSync("git", ["status", "--porcelain=v1", "-z", "--untracked-files=all"], {
  cwd: ROOT,
  encoding: "utf8",
});
const paths = releasePaths(porcelain);
if (paths.length === 0) {
  console.log("the working tree has no change: nothing to commit");
  process.exit(4);
}

const client = JSON.parse(readFileSync(join(ROOT, "js", "package.json"), "utf8")).version;
const pydiggs = JSON.parse(readFileSync(join(ROOT, "js", "pydiggs-wheel.json"), "utf8")).version;
for (const version of [client, pydiggs]) {
  if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error(`unexpected version ${JSON.stringify(version)}`);
}

const title = `release(js): @pydiggs/client ${client}, running pyDIGGS ${pydiggs}`;
const message = [
  `Runs pyDIGGS ${pydiggs}, its wheel pinned by the sha256 PyPI records.`,
  "",
  "Prepared by the \"npm package follows pyDIGGS\" workflow with",
  "`node js/scripts/follow-pydiggs.mjs --release`: the pin, the generated",
  "pins, the client version, a changelog section and the wheel name in the",
  "README. Nothing else is changed.",
].join("\n");
const body = [
  `PyPI has pyDIGGS ${pydiggs}. This pull request prepares \`@pydiggs/client\` ${client} to run it.`,
  "",
  "It was written by a workflow, from the two version numbers and PyPI's record of the wheel. It changes only:",
  "",
  ...paths.map((path) => `- \`${path}\``),
  "",
  "Before merging:",
  "",
  "1. **Close and reopen this pull request.** GitHub does not start checks on a pull request its own token opens; reopening it starts them.",
  `2. Read the [pyDIGGS ${pydiggs} changelog](https://github.com/${repository}/blob/v${pydiggs}/CHANGELOG.md) and add to the new section of \`js/CHANGELOG.md\` what the release changes for users of the client, or that it changes nothing for them. Check that the version is the right size for that.`,
  "3. Compare the sha256 in `js/pydiggs-wheel.json` with the wheel's on PyPI.",
  "",
  `After merging, release the client as usual: the signed \`js-v${client}\` tag.`,
].join("\n");

const files = paths.map((path) => ({ path, contents: readFileSync(join(ROOT, path)) }));
writeFileSync(join(out, "request.json"), JSON.stringify(commitRequest({ repository, branch, head, headline: title, body: message, files })));
writeFileSync(join(out, "title.txt"), `${title}\n`);
writeFileSync(join(out, "body.md"), `${body}\n`);
console.log(title);
