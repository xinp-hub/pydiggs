// The Web Worker behind "@pydiggs/client/browser". It loads Pyodide once, installs
// pydiggs without its optional dependencies, warms it up, then answers requests one at
// a time (Pyodide is single-threaded). The document stays in this worker: nothing here
// sends it anywhere.
//
// This file only fetches Pyodide and connects the worker's messages; the rest is
// worker-core.ts. It follows examples/browser-worker/worker.mjs in the pydiggs
// repository. The differences: the page sends the configuration in an "init" message,
// and `read` takes `results`.

import { PYODIDE_LOCK_SRI, PYODIDE_VERSION } from "./generated/pins.ts";
import type { InitMessage, ReplyMessage } from "./protocol.ts";
import { createWorkerCore, pyodideIntegrity, type PyodideLike } from "./worker-core.ts";

interface PyodideModule {
  loadPyodide(options: { indexURL: string; lockFileContents?: string; packageBaseUrl?: string }): Promise<PyodideLike>;
}

// import() takes no integrity option and module workers have no import maps, so the
// loader is fetched with Subresource Integrity and imported from a blob: URL.
async function importPyodide(base: string, integrity: string): Promise<PyodideModule> {
  const response = await fetch(`${base}pyodide.mjs`, {
    integrity,
    credentials: "omit",
    referrerPolicy: "no-referrer",
  });
  if (!response.ok) throw new Error(`pyodide.mjs: HTTP ${response.status}`);
  const blob = new Blob([await response.arrayBuffer()], { type: "text/javascript" });
  const url = URL.createObjectURL(blob);
  try {
    return (await import(/* @vite-ignore */ /* webpackIgnore: true */ url)) as PyodideModule;
  } finally {
    URL.revokeObjectURL(url);
  }
}

const handle = createWorkerCore({
  post: (message: ReplyMessage): void => self.postMessage(message),
  loadPyodide: async (init: InitMessage): Promise<PyodideLike> => {
    const integrity = pyodideIntegrity(init); // a malformed one is refused before any fetch
    const base = init.pyodideBaseUrl ?? `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
    const { loadPyodide } = await importPyodide(base, integrity);
    // A caller-supplied loader for a different release owns its lock format.
    if (init.pyodideSri !== undefined) return loadPyodide({ indexURL: base });

    // The lock is the source of package hashes. Supply the verified bytes to
    // Pyodide directly so it cannot fetch a second, different copy.
    let lockFileContents: string;
    try {
      const lock = await fetch(`${base}pyodide-lock.json`, {
        integrity: PYODIDE_LOCK_SRI,
        credentials: "omit",
        referrerPolicy: "no-referrer",
      });
      if (!lock.ok) throw new Error(`HTTP ${lock.status}`);
      lockFileContents = await lock.text();
    } catch (cause) {
      throw new Error("Could not load and verify pyodide-lock.json for the pinned Pyodide release", { cause });
    }
    return loadPyodide({ indexURL: base, packageBaseUrl: base, lockFileContents });
  },
});

self.addEventListener("message", (event: MessageEvent): void => handle(event.data));
