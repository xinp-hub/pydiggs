import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  commitRequest,
  nextClientVersion,
  RELEASE_FILES,
  releasePaths,
  withChangelogSection,
  withLockVersion,
  withPackageVersion,
  withWheelName,
  // @ts-expect-error a plain .mjs script, with no types of its own
} from "../scripts/follow-release.mjs";

const read = (name: string) => readFileSync(new URL(`../${name}`, import.meta.url), "utf8");
const CLIENT: string = JSON.parse(read("package.json")).version;

test("a pyDIGGS patch is a client patch; a pyDIGGS minor or major is a client minor", () => {
  assert.equal(nextClientVersion("0.18.0", "1.23.0", "1.23.2"), "0.18.1");
  assert.equal(nextClientVersion("0.18.3", "1.23.2", "1.24.0"), "0.19.0");
  assert.equal(nextClientVersion("0.18.3", "1.23.2", "2.0.0"), "0.19.0");
  assert.equal(nextClientVersion("1.4.9", "1.23.0", "1.23.1"), "1.4.10");
});

test("a version that is not MAJOR.MINOR.PATCH is refused, not guessed at", () => {
  assert.throws(() => nextClientVersion("0.18.0", "1.23.0", "1.24.0rc1"), /not MAJOR\.MINOR\.PATCH/);
  assert.throws(() => nextClientVersion("0.18", "1.23.0", "1.24.0"), /not MAJOR\.MINOR\.PATCH/);
  assert.throws(() => nextClientVersion("0.18.0", "", "1.24.0"), /not MAJOR\.MINOR\.PATCH/);
});

test("package.json and package-lock.json change in their version fields only", () => {
  const pkg = read("package.json");
  const bumped = withPackageVersion(pkg, CLIENT, "99.0.0");
  assert.equal(JSON.parse(bumped).version, "99.0.0");
  assert.equal(withPackageVersion(bumped, "99.0.0", CLIENT), pkg);
  assert.throws(() => withPackageVersion(pkg, "0.0.1", "99.0.0"), /expected one line/);

  const lock = read("package-lock.json");
  const locked = withLockVersion(lock, CLIENT, "99.0.0");
  assert.equal(JSON.parse(locked).version, "99.0.0");
  assert.equal(JSON.parse(locked).packages[""].version, "99.0.0");
  // Written the way npm writes it: going back gives the file byte for byte.
  assert.equal(withLockVersion(locked, "99.0.0", CLIENT), lock);
  assert.throws(() => withLockVersion(lock, "0.0.1", "99.0.0"), /not at 0\.0\.1/);
});

const release = { client: "99.0.0", previousClient: CLIENT, pydiggs: "9.1.0", previousPydiggs: "9.0.0", date: "2026-12-14" };

test("the changelog gains one dated section under Unreleased", () => {
  const changelog = read("CHANGELOG.md");
  const next = withChangelogSection(changelog, release);
  assert.equal(next.length > changelog.length, true);
  const [before, after] = next.split("## [99.0.0] - 2026-12-14\n");
  assert.equal(before.endsWith("## [Unreleased]\n\n"), true);
  assert.match(after, /^\n### Changed\n\n- Runs pyDIGGS 9\.1\.0 \(`PYDIGGS_VERSION`\)/);
  assert.match(after, new RegExp(`record\\. ${CLIENT.replaceAll(".", "\\.")} ran 9\\.0\\.0\\.\n`));
  // Everything that was there is still there, in order.
  assert.equal(next.replace(/## \[99\.0\.0\][^]*?ran 9\.0\.0\.\n\n/, ""), changelog);
});

test("entries already under Unreleased end up in the new section", () => {
  const text = "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- A method.\n\n## [0.1.0] - 2026-01-01\n";
  const next = withChangelogSection(text, release);
  assert.equal(next.indexOf("## [99.0.0]") < next.indexOf("- A method."), true);
  assert.equal(next.indexOf("- A method.") < next.indexOf("## [0.1.0]"), true);
});

test("a changelog it cannot place a section in is refused", () => {
  assert.throws(() => withChangelogSection("# Changelog\n", release), /Unreleased/);
  const twice = withChangelogSection(read("CHANGELOG.md"), release);
  assert.throws(() => withChangelogSection(twice, release), /already has a section/);
  assert.throws(() => withChangelogSection(read("CHANGELOG.md"), { ...release, date: "14 Dec" }), /YYYY-MM-DD/);
});

test("the README names the new wheel wherever it named the previous one, and nothing else", () => {
  const text = 'a "/x/pydiggs-9.0.0-py3-none-any.whl" b pydiggs-9.0.0-py3-none-any.whl c pydiggs-8.0.0-py3-none-any.whl 9.0.0';
  assert.equal(
    withWheelName(text, "9.0.0", "9.1.0"),
    'a "/x/pydiggs-9.1.0-py3-none-any.whl" b pydiggs-9.1.0-py3-none-any.whl c pydiggs-8.0.0-py3-none-any.whl 9.0.0',
  );
});

test("only modifications of the release files may go into the pull request", () => {
  assert.deepEqual(releasePaths(""), []);
  assert.deepEqual(releasePaths(" M js/package.json\0 M js/CHANGELOG.md\0"), ["js/CHANGELOG.md", "js/package.json"]);
  assert.deepEqual(releasePaths(RELEASE_FILES.map((path: string) => ` M ${path}\0`).join("")), [...RELEASE_FILES].sort());
  for (const entry of [
    " M .github/workflows/js-publish.yml", // a file outside the list
    " M js/src/index.ts",
    "?? js/package.json.orig", // a new file
    " D js/README.md", // a deletion
    "M  js/package.json", // staged: not what the script leaves
    " M js/package.json/../../pyproject.toml",
  ]) {
    assert.throws(() => releasePaths(`${entry}\0`), /unexpected change/, entry);
  }
});

test("the commit request names the branch, its expected head and each file once", () => {
  const head = "a".repeat(40);
  const request = commitRequest({
    repository: "owner/name",
    branch: "follow/pydiggs-9.1.0",
    head,
    headline: "release(js): x",
    body: "why",
    files: [{ path: "js/package.json", contents: Buffer.from("{}\n") }],
  });
  assert.match(request.query, /createCommitOnBranch/);
  assert.deepEqual(request.variables.input, {
    branch: { repositoryNameWithOwner: "owner/name", branchName: "follow/pydiggs-9.1.0" },
    expectedHeadOid: head,
    message: { headline: "release(js): x", body: "why" },
    fileChanges: { additions: [{ path: "js/package.json", contents: Buffer.from("{}\n").toString("base64") }] },
  });
  assert.throws(() => commitRequest({ repository: "o/n", branch: "b", head: "main", headline: "h", body: "", files: [] }), /not a commit id/);
  assert.throws(() => commitRequest({ repository: "o/n", branch: "b", head, headline: "h", body: "", files: [] }), /no file/);
});
