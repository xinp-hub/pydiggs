// Only for disposable browser-test checkouts. Keep the application's locked
// registry graph intact and let npm ci check the producer's digest at install.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync, realpathSync, writeFileSync } from "node:fs";
import { relative } from "node:path";

const archive = process.argv[2];
const digest = createHash("sha256").update(readFileSync(archive)).digest();
assert.equal(digest.toString("hex"), process.env.EXPECTED_SHA256, "unexpected client digest");
const client = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
const app = JSON.parse(readFileSync("package.json", "utf8"));
const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));
assert.equal(lock.lockfileVersion, 3);
assert.ok(app.private && ["pydiggs-client-e2e", "pydiggs-client-e2e-next"].includes(app.name));
assert.equal(lock.packages[""].name, app.name);
assert.equal(client.name, "@pydiggs/client");
// A runtime dependency would require resolving a new graph. Stop for review.
for (const field of ["dependencies", "optionalDependencies", "bundledDependencies"]) {
  assert.equal(Object.keys(client[field] ?? {}).length, 0, field);
}
const key = "node_modules/" + client.name;
assert.ok(!lock.packages[key] && !app.devDependencies[client.name]);
const resolved = "file:" + relative(process.cwd(), realpathSync(archive)).replaceAll("\\", "/");
app.devDependencies[client.name] = resolved;
lock.packages[""].devDependencies[client.name] = resolved;
const { version, bin, peerDependencies, peerDependenciesMeta } = client;
lock.packages[key] = {
  version, bin, peerDependencies, peerDependenciesMeta, resolved,
  integrity: "sha256-" + digest.toString("base64"), dev: true,
};
writeFileSync("package.json", JSON.stringify(app, null, 2) + "\n");
writeFileSync("package-lock.json", JSON.stringify(lock, null, 2) + "\n");
