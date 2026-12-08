/* Classic Web Worker running FoldingPuzzle via Pyodide WebAssembly. */

let pyodide = null;
let wasmBridge = null;
let bridgeGenerateJson = null;
let bridgeExportPdf = null;
let bridgeExportPng = null;
let loadedPyodideUrl = null;
let initPromise = null;
let workerBaseUrl = "";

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

const PINNED_PYODIDE_ORIGIN_PATH = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";

function normalizePyodideUrl(url) {
  const s = String(url || "").trim();
  if (!s) return "";
  return s.endsWith("/") ? s : s + "/";
}

function originAndDirPath(urlObj) {
  const path = urlObj.pathname.endsWith("/") ? urlObj.pathname : urlObj.pathname + "/";
  return urlObj.origin + path;
}

function validateWorkerPyodideUrl(rawOverrideUrl, manifestPyodideUrl, baseUrl) {
  const hasOverride = Boolean(String(rawOverrideUrl || "").trim());
  const rawCandidate = hasOverride ? rawOverrideUrl : manifestPyodideUrl;
  const normalized = normalizePyodideUrl(rawCandidate);
  if (!normalized) {
    const err = new Error("Missing Pyodide runtime URL in manifest.");
    err.fallbackEligible = false;
    throw err;
  }
  if (/^\/\//.test(normalized) || /^(?:about|blob|data|javascript|file|ftp|ws|wss):/i.test(normalized)) {
    const err = new Error(`Blocked unsafe Pyodide URL: ${rawCandidate}`);
    err.fallbackEligible = false;
    throw err;
  }

  const resolved = normalizePyodideUrl(resolveWorkerUrl(normalized, baseUrl));
  let parsed;
  try {
    parsed = new URL(resolved);
  } catch (_) {
    const err = new Error(`Invalid Pyodide URL: ${rawCandidate}`);
    err.fallbackEligible = false;
    throw err;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    const err = new Error(`Unsupported Pyodide URL scheme '${parsed.protocol}'`);
    err.fallbackEligible = false;
    throw err;
  }
  if (!hasOverride) {
    return resolved;
  }

  const candidateKey = originAndDirPath(parsed);
  let baseOrigin = "null";
  try {
    const baseRef = isResolvableBaseUrl(baseUrl)
      ? baseUrl
      : (typeof self !== "undefined" && self.location ? self.location.href : "");
    if (isResolvableBaseUrl(baseRef)) {
      baseOrigin = new URL(baseRef).origin;
    }
  } catch (_) {
    baseOrigin = "null";
  }

  let manifestKey = "";
  const resolvedManifestIdx = normalizePyodideUrl(resolveWorkerUrl(manifestPyodideUrl, baseUrl));
  if (resolvedManifestIdx) {
    try {
      manifestKey = originAndDirPath(new URL(resolvedManifestIdx));
    } catch (_) {
      manifestKey = "";
    }
  }

  const sameOrigin = baseOrigin !== "null" && parsed.origin === baseOrigin;
  const matchesPinned = candidateKey === PINNED_PYODIDE_ORIGIN_PATH;
  const matchesManifest = Boolean(manifestKey) && candidateKey === manifestKey;
  if (!sameOrigin && !matchesPinned && !matchesManifest) {
    const err = new Error(`Blocked untrusted ?pyodide= override URL: ${rawOverrideUrl}`);
    err.fallbackEligible = false;
    throw err;
  }
  return resolved;
}

function formatWorkerError(err) {
  const raw = err && err.message ? String(err.message) : String(err || "Unknown WASM error");
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length > 1) {
    // Pyodide PythonError tracebacks end with "<ErrorClass>: <detail>"
    const last = lines[lines.length - 1];
    const match = last.match(/^(?:[A-Za-z_][A-Za-z0-9_]*Error|RuntimeError):\s*(.+)$/);
    if (match && match[1]) {
      return match[1];
    }
    return last;
  }
  return raw;
}

function emitProgress(phase, message) {
  self.postMessage({ type: "progress", phase, message });
}

function mkdirParents(fs, filePath) {
  const parts = filePath.split("/").filter(Boolean);
  let cur = "";
  for (let i = 0; i < parts.length - 1; i++) {
    cur += "/" + parts[i];
    if (!fs.analyzePath(cur).exists) {
      fs.mkdir(cur);
    }
  }
}

async function ensureInitialized({
  manifestUrl,
  baseUrl,
  pyodideUrl,
  manifest: providedManifest,
  preloadedFiles,
} = {}) {
  if (isResolvableBaseUrl(baseUrl)) {
    workerBaseUrl = baseUrl;
  }
  const requestedPyodideUrl = normalizePyodideUrl(pyodideUrl);
  if (wasmBridge && (!requestedPyodideUrl || requestedPyodideUrl === loadedPyodideUrl)) {
    return { manifestUrl, pyodideUrl: loadedPyodideUrl };
  }
  if (initPromise) {
    return initPromise;
  }

  initPromise = (async () => {
    let manifest = providedManifest;
    if (!manifest) {
      emitProgress("manifest", "Fetching WebAssembly bundle manifest...");
      const resolvedManifestUrl = resolveWorkerUrl(manifestUrl || "wasm/manifest.json", baseUrl);
      const manifestResp = await fetch(resolvedManifestUrl, { cache: "no-cache" });
      if (!manifestResp.ok) {
        throw new Error(`Failed to fetch WASM manifest (${manifestResp.status})`);
      }
      manifest = await manifestResp.json();
    }

    const indexURL = validateWorkerPyodideUrl(requestedPyodideUrl, manifest.pyodide_index_url, baseUrl);

    if (!pyodide || loadedPyodideUrl !== indexURL) {
      emitProgress("runtime", "Loading Pyodide Python WebAssembly runtime...");
      try {
        importScripts(indexURL + "pyodide.js");
      } catch (impErr) {
        const wErr = new Error(impErr && impErr.message ? impErr.message : String(impErr));
        wErr.fallbackEligible = true;
        throw wErr;
      }
      if (typeof self.loadPyodide !== "function") {
        throw new Error("Pyodide loader failed to register loadPyodide.");
      }
      pyodide = await self.loadPyodide({ indexURL });
      loadedPyodideUrl = indexURL;

      emitProgress("packages", "Installing Pillow imaging runtime in browser...");
      const pkgs = Array.isArray(manifest.packages) && manifest.packages.length > 0
        ? manifest.packages
        : ["pillow"];
      await pyodide.loadPackage(pkgs);
    }

    emitProgress("bundle", "Mounting folding_puzzle modules & DejaVu fonts...");
    const assetBase = String(manifest.asset_base || "wasm/pkg").replace(/\/+$/, "");
    const pkgName = String(manifest.package_name || "folding_puzzle");
    const pkgRoot = `/home/pyodide/pkg/${pkgName}`;
    const files = Array.isArray(manifest.files) ? manifest.files : [];

    let mountedFiles;
    if (Array.isArray(preloadedFiles) && preloadedFiles.length > 0) {
      mountedFiles = preloadedFiles.map(({ relPath, buffer }) => ({
        relPath,
        bytes: buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer),
      }));
    } else {
      mountedFiles = await Promise.all(
        files.map(async (relPath) => {
          const assetUrl = resolveWorkerUrl(`${assetBase}/${relPath}`, baseUrl);
          const resp = await fetch(assetUrl, { cache: "default" });
          if (!resp.ok) {
            throw new Error(`Failed to fetch ${relPath} (${resp.status})`);
          }
          const buf = await resp.arrayBuffer();
          return { relPath, bytes: new Uint8Array(buf) };
        })
      );
    }

    const fs = pyodide.FS;
    for (const { relPath, bytes } of mountedFiles) {
      const targetPath = `${pkgRoot}/${relPath}`;
      mkdirParents(fs, targetPath);
      fs.writeFile(targetPath, bytes);
    }

    await pyodide.runPythonAsync(`
import os, sys
if "/home/pyodide/pkg" not in sys.path:
    sys.path.insert(0, "/home/pyodide/pkg")
os.environ["FOLDING_PUZZLE_FONT_DIR"] = "/home/pyodide/pkg/${pkgName}/fonts"
`);

    if (bridgeGenerateJson && typeof bridgeGenerateJson.destroy === "function") bridgeGenerateJson.destroy();
    if (bridgeExportPdf && typeof bridgeExportPdf.destroy === "function") bridgeExportPdf.destroy();
    if (bridgeExportPng && typeof bridgeExportPng.destroy === "function") bridgeExportPng.destroy();
    if (wasmBridge && typeof wasmBridge.destroy === "function") wasmBridge.destroy();

    wasmBridge = pyodide.pyimport(`${pkgName}.wasm_bridge`);
    bridgeGenerateJson = wasmBridge.generate_studio_json;
    bridgeExportPdf = wasmBridge.export_studio_pdf;
    bridgeExportPng = wasmBridge.export_studio_png;

    emitProgress("ready", "Browser WASM engine ready.");
    return manifest;
  })();

  try {
    return await initPromise;
  } catch (err) {
    initPromise = null;
    wasmBridge = null;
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
        pyodideUrl: msg.pyodideUrl,
        manifest: msg.manifest,
        preloadedFiles: msg.preloadedFiles,
      });
      self.postMessage({ id, type: "ready", manifest });
      return;
    }

    if (type === "generate") {
      await ensureInitialized({
        manifestUrl: msg.manifestUrl,
        baseUrl: msg.baseUrl,
        pyodideUrl: msg.pyodideUrl,
      });
      emitProgress("generating", "Solving crease constraints & rendering sheets in browser...");
      const u8 = msg.imageBytes instanceof Uint8Array
        ? msg.imageBytes
        : new Uint8Array(msg.imageBytes);
      let pyBytes = null;
      let jsonStr = null;
      try {
        pyBytes = pyodide.toPy(u8);
        jsonStr = bridgeGenerateJson(pyBytes, JSON.stringify(msg.params || {}));
      } finally {
        if (pyBytes && typeof pyBytes.destroy === "function") {
          pyBytes.destroy();
        }
      }
      const payload = JSON.parse(jsonStr);
      self.postMessage({ id, type: "result", payload });
      return;
    }

    if (type === "export_pdf") {
      await ensureInitialized();
      emitProgress("exporting", "Rendering 300 DPI print PDF bundle in browser...");
      let resProxy = null;
      try {
        resProxy = bridgeExportPdf(msg.jobId);
        const raw = resProxy && typeof resProxy.toJs === "function"
          ? resProxy.toJs({ create_pyproxies: false })
          : resProxy;
        const u8 = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
        const buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
        self.postMessage(
          { id, type: "export_result", buffer: buf, mimeType: "application/pdf" },
          [buf]
        );
      } finally {
        if (resProxy && typeof resProxy.destroy === "function") {
          resProxy.destroy();
        }
      }
      return;
    }

    if (type === "export_png") {
      await ensureInitialized();
      emitProgress("exporting", `Rendering 300 DPI ${msg.assetName} PNG in browser...`);
      let resProxy = null;
      try {
        resProxy = bridgeExportPng(msg.jobId, msg.assetName);
        const raw = resProxy && typeof resProxy.toJs === "function"
          ? resProxy.toJs({ create_pyproxies: false })
          : resProxy;
        const u8 = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
        const buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
        self.postMessage(
          { id, type: "export_result", buffer: buf, mimeType: "image/png" },
          [buf]
        );
      } finally {
        if (resProxy && typeof resProxy.destroy === "function") {
          resProxy.destroy();
        }
      }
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
