// Serves the in-browser conformance page (docs/conformance/try/) on
// http://127.0.0.1:4176/ for playwright.conformance.config.ts, as the docs site serves it:
// the page's own files, and under client/ the @pydiggs/client built from this checkout's
// js/ (run `npm run build` in js/ first), as scripts/mkdocs_hooks.py copies it. The page
// carries its own policy in a <meta> tag (what GitHub Pages serves); a worker takes its
// policy only from its own response headers, so this sends one for the client's worker,
// the policy docs/browser.md gives. Any CSP violation is a console error, which the test
// fails on.
//
// Node standard library only; binds to localhost; serves the page's three files and the
// built client's modules only.

import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { fileURLToPath } from "node:url";

const PAGE = new URL("../../../docs/conformance/try/", import.meta.url);
const CLIENT = new URL("../../dist/", import.meta.url);
const PORT = Number(process.env.PORT ?? 4176);
const TYPES = {
  "index.html": "text/html; charset=utf-8",
  "app.mjs": "text/javascript; charset=utf-8",
  "style.css": "text/css; charset=utf-8",
};
const CLIENT_MODULE = /^client\/([A-Za-z0-9_-][A-Za-z0-9_.-]*\.js)$/;
const WORKER = "client/browser-worker.js";
const WORKER_CSP = [
  "default-src 'none'",
  "script-src 'self' blob: https://cdn.jsdelivr.net 'wasm-unsafe-eval'",
  "connect-src 'self' https://cdn.jsdelivr.net https://files.pythonhosted.org",
].join("; ");

function source(name) {
  if (Object.hasOwn(TYPES, name)) return { url: new URL(name, PAGE), type: TYPES[name] };
  const module = CLIENT_MODULE.exec(name);
  if (module) return { url: new URL(module[1], CLIENT), type: "text/javascript; charset=utf-8" };
  return null;
}

createServer(async (request, response) => {
  const path = new URL(request.url ?? "/", "http://localhost").pathname;
  const name = path === "/" ? "index.html" : path.slice(1);
  const headers = { "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store" };
  const file = request.method === "GET" ? source(name) : null;
  let body;
  try {
    body = file && (await readFile(fileURLToPath(file.url)));
  } catch {
    body = null;
  }
  if (!body) {
    response.writeHead(path === "/favicon.ico" ? 204 : 404, headers).end();
    return;
  }
  if (name === WORKER) headers["Content-Security-Policy"] = WORKER_CSP;
  response.writeHead(200, { ...headers, "Content-Type": file.type }).end(body);
}).listen(PORT, "127.0.0.1", () => console.log(`conformance page on http://127.0.0.1:${PORT}/`));
