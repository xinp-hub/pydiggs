import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("../scripts/lock-test-client.mjs", import.meta.url));
const content = Buffer.from("synthetic archive");
const hash = createHash("sha256").update(content).digest();

for (const app of ["e2e", "e2e-next"]) {
  test(`${app} only adds the verified local client to the browser lock`, (t) => {
    const cwd = mkdtempSync(join(tmpdir(), "client lock "));
    t.after(() => rmSync(cwd, { recursive: true, force: true }));
    const archive = join(cwd, "client.tgz");
    writeFileSync(archive, content);
    for (const name of ["package.json", "package-lock.json"]) {
      writeFileSync(join(cwd, name), readFileSync(new URL(`../${app}/${name}`, import.meta.url)));
    }
    const read = (name: string) => JSON.parse(readFileSync(join(cwd, name), "utf8"));
    const before = read("package-lock.json");
    const run = (digest: string) => spawnSync(process.execPath, [script, archive], {
      cwd, env: { ...process.env, EXPECTED_SHA256: digest }, encoding: "utf8",
    });
    assert.match(run("0".repeat(64)).stderr, /unexpected client digest/);
    assert.deepEqual(read("package-lock.json"), before);
    const result = run(hash.toString("hex"));
    assert.equal(result.status, 0, result.stderr);
    const lock = read("package-lock.json");
    const entry = lock.packages["node_modules/@pydiggs/client"];
    assert.equal(entry.integrity, "sha256-" + hash.toString("base64"));
    assert.equal(entry.resolved, "file:client.tgz");
    assert.equal(read("package.json").devDependencies["@pydiggs/client"], entry.resolved);
    assert.equal(lock.packages[""].devDependencies["@pydiggs/client"], entry.resolved);
    delete lock.packages[""].devDependencies["@pydiggs/client"];
    delete lock.packages["node_modules/@pydiggs/client"];
    assert.deepEqual(lock, before);
  });
}
