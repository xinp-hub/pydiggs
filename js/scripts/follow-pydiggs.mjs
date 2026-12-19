#!/usr/bin/env node
// Keeps @pydiggs/client on the latest pyDIGGS release. A pyDIGGS release PR bumps
// PYDIGGS_VERSION in examples/browser-worker/worker.mjs (a test holds it to
// pydiggs.__version__); once that release is on PyPI, this script pins its wheel:
//
//   node scripts/follow-pydiggs.mjs           write pydiggs-wheel.json from PyPI's record
//                                             of PYDIGGS_VERSION, and regenerate the pins
//   node scripts/follow-pydiggs.mjs --check   report whether the client lags PyPI; exit 0
//                                             when current, 3 when it lags (for CI). The
//                                             report also lists the pyDIGGS operations
//                                             capabilities-coverage.json plans for the
//                                             client but it does not offer yet.
//   node scripts/follow-pydiggs.mjs --release also prepare the client release that
//                                             follows the new pin: the next version in
//                                             package.json and package-lock.json, a dated
//                                             CHANGELOG.md section, and the wheel name in
//                                             README.md. Nothing more when the pin did
//                                             not move. --date YYYY-MM-DD sets the date
//                                             of the section (default: today, UTC).
//
// The sha256 comes from PyPI's JSON API for that exact release. The wheel URL must be on
// files.pythonhosted.org and name a pure wheel, or nothing is written. --release writes
// only what follows from the two version numbers; what the pyDIGGS release changes for
// users of the client is for a person to add to the changelog section, and merging the
// release and the signed tag stay human steps, as for every release.

import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import {
  nextClientVersion,
  withChangelogSection,
  withLockVersion,
  withPackageVersion,
  withWheelName,
} from "./follow-release.mjs";

const JS_ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const WORKER = join(JS_ROOT, "..", "examples", "browser-worker", "worker.mjs");
const PIN = join(JS_ROOT, "pydiggs-wheel.json");
const COVERAGE = join(JS_ROOT, "capabilities-coverage.json");

const { values: args } = parseArgs({
  options: {
    check: { type: "boolean", default: false },
    release: { type: "boolean", default: false },
    date: { type: "string" },
  },
});
if (args.check && args.release) throw new Error("--check and --release do not go together");

const workerVersion = /^const PYDIGGS_VERSION = "([0-9A-Za-z.+-]+)";/m.exec(readFileSync(WORKER, "utf8"))?.[1];
if (!workerVersion) throw new Error(`${WORKER}: cannot find const PYDIGGS_VERSION`);

async function json(url) {
  const response = await fetch(url, { redirect: "error", headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

// PyPI's record of one release: its pure wheel and that wheel's sha256.
async function wheelOf(version) {
  const release = await json(`https://pypi.org/pypi/pydiggs/${encodeURIComponent(version)}/json`);
  const filename = `pydiggs-${version}-py3-none-any.whl`;
  const file = release.urls.find((u) => u.packagetype === "bdist_wheel" && u.filename === filename);
  if (!file) throw new Error(`pydiggs ${version} has no ${filename} on PyPI`);
  let url;
  try {
    url = new URL(file.url);
  } catch {
    throw new Error(`unexpected wheel URL for pydiggs ${version}`);
  }
  // Require the canonical PyPI origin and path only, including no empty query or fragment.
  if (
    url.protocol !== "https:" || url.host !== "files.pythonhosted.org" ||
    file.url !== url.origin + url.pathname || !url.pathname.endsWith(`/${filename}`)
  ) {
    throw new Error(`unexpected wheel URL for pydiggs ${version}`);
  }
  const sha256 = file.digests?.sha256;
  if (typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256)) throw new Error(`malformed sha256 for ${filename}`);
  if (file.yanked) throw new Error(`pydiggs ${version} is yanked on PyPI`);
  return { version, filename, url: file.url, sha256 };
}

let pinned;
try {
  pinned = JSON.parse(readFileSync(PIN, "utf8"));
} catch {
  pinned = undefined;
}

if (args.check) {
  const latest = (await json("https://pypi.org/pypi/pydiggs/json")).info.version;
  const status = {
    pypi_latest: latest,
    client_targets: workerVersion,
    wheel_pinned: pinned?.version ?? null,
    lags: latest !== workerVersion || pinned?.version !== workerVersion,
    not_in_client_yet: Object.fromEntries(
      Object.entries(JSON.parse(readFileSync(COVERAGE, "utf8")).planned).map(([op, plan]) => [op, plan.why]),
    ),
  };
  console.log(JSON.stringify(status));
  process.exit(status.lags ? 3 : 0);
}

const wheel = await wheelOf(workerVersion);
if (pinned && pinned.version === wheel.version && pinned.sha256 === wheel.sha256 && pinned.url === wheel.url) {
  console.log(`pydiggs-wheel.json already pins pydiggs ${wheel.version}`);
} else {
  writeFileSync(PIN, `${JSON.stringify(wheel, null, 2)}\n`);
  console.log(`pinned pydiggs ${wheel.version}: ${wheel.sha256}`);
}
execFileSync(process.execPath, [join(JS_ROOT, "scripts", "generate.mjs")], { stdio: "inherit" });

if (args.release) {
  const previous = pinned?.version;
  if (!previous || previous === wheel.version) {
    console.log(`the pin did not move (pydiggs ${wheel.version}): no client release to prepare`);
  } else {
    const edit = (name, change) => {
      const path = join(JS_ROOT, name);
      writeFileSync(path, change(readFileSync(path, "utf8")));
    };
    const client = JSON.parse(readFileSync(join(JS_ROOT, "package.json"), "utf8")).version;
    const next = nextClientVersion(client, previous, wheel.version);
    const date = args.date ?? new Date().toISOString().slice(0, 10);
    edit("package.json", (text) => withPackageVersion(text, client, next));
    edit("package-lock.json", (text) => withLockVersion(text, client, next));
    edit("CHANGELOG.md", (text) =>
      withChangelogSection(text, {
        client: next,
        previousClient: client,
        pydiggs: wheel.version,
        previousPydiggs: previous,
        date,
      }),
    );
    edit("README.md", (text) => withWheelName(text, previous, wheel.version));
    console.log(`prepared @pydiggs/client ${next}, running pydiggs ${wheel.version} (${client} ran ${previous})`);
  }
}
