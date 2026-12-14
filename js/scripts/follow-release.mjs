// What `follow-pydiggs.mjs --release` writes besides the pin: the client's next version,
// its changelog section and the wheel name in the README. Text in, text out, so that
// test/follow-release.test.ts can hold every rule without touching a file.

const VERSION = /^(\d+)\.(\d+)\.(\d+)$/;

function parts(version, what) {
  const match = VERSION.exec(version);
  if (!match) throw new Error(`${what} ${JSON.stringify(version)} is not MAJOR.MINOR.PATCH`);
  return match.slice(1).map(Number);
}

/**
 * The client version that follows pyDIGGS from `previous` to `next`: a patch when only
 * pyDIGGS's patch number moved, a minor otherwise (a pyDIGGS minor can change what the
 * client's methods answer, and before 1.0 that is the client's minor).
 */
export function nextClientVersion(client, previous, next) {
  const [major, minor, patch] = parts(client, "client version");
  const [oldMajor, oldMinor] = parts(previous, "pinned pyDIGGS version");
  const [newMajor, newMinor] = parts(next, "pyDIGGS version");
  return oldMajor === newMajor && oldMinor === newMinor
    ? `${major}.${minor}.${patch + 1}`
    : `${major}.${minor + 1}.0`;
}

/** package.json with its one top-level version replaced. */
export function withPackageVersion(text, from, to) {
  const line = `  "version": "${from}",`;
  if (text.split(line).length !== 2) throw new Error(`package.json: expected one line ${line}`);
  return text.replace(line, () => `  "version": "${to}",`);
}

/** package-lock.json with the root package's two version fields replaced. */
export function withLockVersion(text, from, to) {
  const lock = JSON.parse(text);
  if (lock.version !== from || lock.packages?.[""]?.version !== from) {
    throw new Error(`package-lock.json: the root package is not at ${from}`);
  }
  lock.version = to;
  lock.packages[""].version = to;
  return `${JSON.stringify(lock, null, 2)}\n`;
}

/**
 * CHANGELOG.md with a dated section for `client` opened under Unreleased. Entries already
 * under Unreleased stay where they are, so they belong to the new section.
 */
export function withChangelogSection(text, { client, previousClient, pydiggs, previousPydiggs, date }) {
  const heading = "## [Unreleased]\n";
  if (text.split(heading).length !== 2) throw new Error("CHANGELOG.md: expected one ## [Unreleased] heading");
  if (text.includes(`## [${client}]`)) throw new Error(`CHANGELOG.md already has a section for ${client}`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error(`date ${JSON.stringify(date)} is not YYYY-MM-DD`);
  const section = [
    `## [${client}] - ${date}`,
    "",
    "### Changed",
    "",
    `- Runs pyDIGGS ${pydiggs} (\`PYDIGGS_VERSION\`), its wheel pinned by sha256 from PyPI's`,
    `  record. ${previousClient} ran ${previousPydiggs}.`,
    "",
  ].join("\n");
  return text.replace(heading, () => `${heading}\n${section}`);
}

/** README.md naming the new wheel wherever it named the previous one. */
export function withWheelName(text, previousPydiggs, pydiggs) {
  return text.replaceAll(`pydiggs-${previousPydiggs}-py3-none-any.whl`, `pydiggs-${pydiggs}-py3-none-any.whl`);
}

/** The only files a client release that follows pyDIGGS may change, from the repository root. */
export const RELEASE_FILES = Object.freeze([
  "js/CHANGELOG.md",
  "js/README.md",
  "js/package-lock.json",
  "js/package.json",
  "js/pydiggs-wheel.json",
  "js/src/generated/pins.ts",
]);

/**
 * The paths of `git status --porcelain=v1 -z` output, when every entry is a plain
 * modification of one of RELEASE_FILES. Anything else (a new, deleted or renamed file, a
 * file outside the list) is refused: the pull request must not carry it.
 */
export function releasePaths(porcelain) {
  const entries = porcelain.split("\0").filter(Boolean);
  const paths = [];
  for (const entry of entries) {
    const status = entry.slice(0, 2);
    const path = entry.slice(3);
    if (status !== " M" || !RELEASE_FILES.includes(path)) {
      throw new Error(`unexpected change ${JSON.stringify(entry)}: a follow release changes only ${RELEASE_FILES.join(", ")}`);
    }
    paths.push(path);
  }
  return paths.sort();
}

/** The GraphQL request that commits `files` to `branch` in one commit, which GitHub signs. */
export function commitRequest({ repository, branch, head, headline, body, files }) {
  if (!/^[0-9a-f]{40}$/.test(head)) throw new Error(`head ${JSON.stringify(head)} is not a commit id`);
  if (files.length === 0) throw new Error("no file to commit");
  return {
    query:
      "mutation ($input: CreateCommitOnBranchInput!) { createCommitOnBranch(input: $input) { commit { oid url } } }",
    variables: {
      input: {
        branch: { repositoryNameWithOwner: repository, branchName: branch },
        expectedHeadOid: head,
        message: { headline, body },
        fileChanges: {
          additions: files.map(({ path, contents }) => ({ path, contents: Buffer.from(contents).toString("base64") })),
        },
      },
    },
  };
}
