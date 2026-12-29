/* Classic Web Worker running FoldingPuzzle via native Rust WebAssembly (fp-wasm). */

let wasmReady = false;
let initPromise = null;
let workerBaseUrl = "";
let loadedManifest = null;

function isResolvableBaseUrl(url) {
  const s = String(url || "").trim();
  if (!s) return false;
  if (/^(?:about|blob|data|javascript):/i.test(s)) return false;
  try {
    new URL("wasm/manifest.json", s);
    return true;
  } catch (_) {
    return false;
  }
}

function resolveWorkerUrl(relOrAbs, overrideBase) {
  const raw = String(relOrAbs || "");
  if (!raw) return raw;
  if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(raw)) {
    return raw;
  }
  const candidates = [
    overrideBase,
    workerBaseUrl,
    typeof self !== "undefined" && self.location ? self.location.href : "",
  ];
  for (const base of candidates) {
    if (isResolvableBaseUrl(base)) {
      try {
        return new URL(raw, base).href;
      } catch (_) {
        // Try next candidate
      }
    }
  }
  return raw;
}

function formatWorkerError(err) {
  if (typeof err === "string") return err;
  const raw = err && err.message ? String(err.message) : String(err || "Unknown WASM error");
  return raw.trim() || "Unknown WASM error";
}

function emitProgress(phase, message) {
  self.postMessage({ type: "progress", phase, message });
}

function getWasmBindgen() {
  if (typeof wasm_bindgen === "function") return wasm_bindgen;
  if (typeof self !== "undefined" && typeof self.wasm_bindgen === "function") {
    return self.wasm_bindgen;
  }
  return null;
}

async function ensureInitialized({
  manifestUrl,
  baseUrl,
  manifest: providedManifest,
} = {}) {
  if (isResolvableBaseUrl(baseUrl)) {
    workerBaseUrl = baseUrl;
  }
  if (wasmReady && getWasmBindgen()) {
    return loadedManifest;
  }
  if (initPromise) {
    return initPromise;
  }

  initPromise = (async () => {
    let manifest = providedManifest;
    if (!manifest) {
      emitProgress("manifest", "Fetching Rust WebAssembly manifest...");
      const resolvedManifestUrl = resolveWorkerUrl(manifestUrl || "wasm/manifest.json", baseUrl);
      const manifestResp = await fetch(resolvedManifestUrl, { cache: "no-cache" });
      if (!manifestResp.ok) {
        throw new Error(`Failed to fetch WASM manifest (${manifestResp.status})`);
      }
      manifest = await manifestResp.json();
    }

    const rustCfg = (manifest && manifest.rust_wasm) || {};
    const jsRel = rustCfg.js || "wasm/rust/fp_wasm.js";
    const wasmRel = rustCfg.wasm || "wasm/rust/fp_wasm_bg.wasm";
    const jsUrl = resolveWorkerUrl(jsRel, baseUrl);
    const wasmUrl = resolveWorkerUrl(wasmRel, baseUrl);

    emitProgress("runtime", "Loading native Rust WebAssembly engine...");
    if (!getWasmBindgen()) {
      try {
        importScripts(jsUrl);
      } catch (impErr) {
        const wErr = new Error(impErr && impErr.message ? impErr.message : String(impErr));
        wErr.fallbackEligible = true;
        throw wErr;
      }
    }
    const api = getWasmBindgen();
    if (!api) {
      const wErr = new Error("Rust WASM loader failed to register wasm_bindgen.");
      wErr.fallbackEligible = true;
      throw wErr;
    }

    await api({ module_or_path: wasmUrl });
    wasmReady = true;
    loadedManifest = manifest;
    emitProgress("ready", "Rust WASM engine ready.");
    return manifest;
  })();

  try {
    return await initPromise;
  } catch (err) {
    initPromise = null;
    wasmReady = false;
    throw err;
  }
}

self.onmessage = async (event) => {
  const msg = event.data || {};
  const { id, type } = msg;

  try {
    if (type === "init") {
      const manifest = await ensureInitialized({
        manifestUrl: msg.manifestUrl,
        baseUrl: msg.baseUrl,
        manifest: msg.manifest,
      });
      self.postMessage({ id, type: "ready", manifest });
      return;
    }

    if (type === "generate") {
      await ensureInitialized({
        manifestUrl: msg.manifestUrl,
        baseUrl: msg.baseUrl,
        manifest: msg.manifest,
      });
      emitProgress("generating", "Solving crease constraints & rendering sheets in Rust WASM...");
      const u8 = msg.imageBytes instanceof Uint8Array
        ? msg.imageBytes
        : new Uint8Array(msg.imageBytes);
      const api = getWasmBindgen();
      const jsonStr = api.generate_studio_json(
        u8,
        JSON.stringify(msg.params || {})
      );
      const payload = JSON.parse(jsonStr);
      self.postMessage({ id, type: "result", payload });
      return;
    }

    if (type === "export_pdf") {
      await ensureInitialized();
      emitProgress("exporting", "Rendering 300 DPI print PDF bundle in Rust WASM...");
      const api = getWasmBindgen();
      const raw = api.export_studio_pdf(msg.jobId);
      const u8 = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
      const buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
      self.postMessage(
        { id, type: "export_result", buffer: buf, mimeType: "application/pdf" },
        [buf]
      );
      return;
    }

    if (type === "export_png") {
      await ensureInitialized();
      emitProgress("exporting", `Rendering 300 DPI ${msg.assetName} PNG in Rust WASM...`);
      const api = getWasmBindgen();
      const raw = api.export_studio_png(msg.jobId, msg.assetName);
      const u8 = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
      const buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
      self.postMessage(
        { id, type: "export_result", buffer: buf, mimeType: "image/png" },
        [buf]
      );
      return;
    }

    throw new Error(`Unknown worker message type: ${type}`);
  } catch (err) {
    self.postMessage({
      id,
      type: "error",
      error: formatWorkerError(err),
      fallbackEligible: Boolean(err && err.fallbackEligible),
    });
  }
};
