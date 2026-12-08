(() => {
  const DIFFICULTY_NOTES = {
    easy: "4–5 orthogonal horizontal & vertical folds. Clean rectangular picture islands.",
    medium: "5–8 folds mixing orthogonal pleats with 45° diagonal corner folds and rotated islands.",
    hard: "5–8 folds introducing partial-flap lifts, open-pocket tucks, or inside-reverse folds.",
    expert: "4–10 folds combining pocket tucks, inside-reverse, squash/swivel/waterbomb/sink collapses, and interlocked CSP crease patterns.",
    master: "4–10 folds with half-grid (0.5×) creases between grid lines, compound collapses, and cyclic pinwheel CP solves.",
  };

  function getGuideSteps(d) {
    return d && d.guide_steps && d.guide_steps.length > 0 ? d.guide_steps : d ? d.steps : [];
  }

  function getGuideStates(d) {
    return d && d.guide_states && d.guide_states.length > 0 ? d.guide_states : d ? d.states_by_step : [];
  }

  function stepVisuals(st) {
    if (st.fold_type === "precrease") {
      return {
        cls: "precrease",
        tag: "PRE-CREASE",
        stroke: "#0F766E",
        tint: "rgba(20, 184, 166, 0.0)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "weave_tuck") {
      return {
        cls: "weave_tuck",
        tag: "WEAVE TUCK",
        stroke: "#059669",
        tint: "rgba(16, 185, 129, 0.16)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "miter_squash") {
      return {
        cls: "miter_squash",
        tag: "MITER SQUASH",
        stroke: "#B45309",
        tint: "rgba(245, 158, 11, 0.18)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "turn_over") {
      return {
        cls: "turn_over",
        tag: "TURN OVER",
        stroke: "#334155",
        tint: "rgba(51, 65, 85, 0.0)",
        dash: [],
      };
    }
    if (st.fold_type === "cp_collapse") {
      const isCyc = Boolean(st.compound_params && st.compound_params.is_cyclic);
      return {
        cls: "cp_collapse",
        tag: isCyc ? "CYCLIC CP" : "CP COLLAPSE",
        stroke: "#0369A1",
        tint: "rgba(14, 165, 233, 0.09)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "squash" || st.fold_type === "swivel") {
      return {
        cls: st.fold_type,
        tag: st.fold_type === "squash" ? "SQUASH FOLD" : "SWIVEL FOLD",
        stroke: "#B45309",
        tint: "rgba(245, 158, 11, 0.18)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "waterbomb") {
      return {
        cls: "waterbomb",
        tag: "WATERBOMB",
        stroke: "#0F766E",
        tint: "rgba(20, 184, 166, 0.17)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "sink") {
      return {
        cls: "sink",
        tag: "CLOSED SINK",
        stroke: "#4338CA",
        tint: "rgba(99, 102, 241, 0.18)",
        dash: [14, 6, 3, 6],
      };
    }
    if (st.fold_type === "twist") {
      return {
        cls: "twist",
        tag: "SQUARE TWIST",
        stroke: "#BE185D",
        tint: "rgba(236, 72, 153, 0.16)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "pocket_tuck") {
      return {
        cls: "tuck",
        tag: st.is_subset ? "FLAP TUCK" : "POCKET TUCK",
        stroke: "#059669",
        tint: "rgba(16, 185, 129, 0.16)",
        dash: [12, 7],
      };
    }
    if (st.fold_type === "inside_reverse") {
      return {
        cls: "reverse",
        tag: "INSIDE-REVERSE",
        stroke: "#7E22CE",
        tint: "rgba(147, 51, 234, 0.16)",
        dash: [14, 6, 3, 6],
      };
    }
    if (st.is_subset || st.fold_type === "flap") {
      return st.valley
        ? { cls: "valley", tag: "FLAP VALLEY", stroke: "#1D4ED8", tint: "rgba(29, 78, 216, 0.18)", dash: [12, 7] }
        : { cls: "mountain", tag: "FLAP MOUNTAIN", stroke: "#BE123C", tint: "rgba(190, 18, 60, 0.18)", dash: [14, 6, 3, 6] };
    }
    return st.valley
      ? { cls: "valley", tag: "VALLEY", stroke: "#1D4ED8", tint: "rgba(29, 78, 216, 0.14)", dash: [12, 7] }
      : { cls: "mountain", tag: "MOUNTAIN", stroke: "#BE123C", tint: "rgba(190, 18, 60, 0.14)", dash: [14, 6, 3, 6] };
  }

  const APP_SCRIPT_URL =
    (typeof document !== "undefined" && document.currentScript && document.currentScript.src) || "";
  const ENGINE_STORAGE_KEY = "folding_puzzle_engine_mode";
  const FALLBACK_SAMPLES = [
    {
      id: "red_panda",
      title: "Autumn Red Panda",
      url: "samples/red_panda.jpg",
      description: "Gouache woodland red panda with lantern, birdhouse & autumn leaves",
    },
    {
      id: "koi_pond",
      title: "Yin-Yang Koi Pond",
      url: "samples/koi_pond.jpg",
      description: "Vermilion & indigo koi circling lotus blossoms and emerald lily pads",
    },
  ];

  function normalizeRelUrl(url) {
    return String(url || "").replace(/^\/+/, "");
  }

  function isResolvableBaseUrl(url) {
    const s = String(url || "").trim();
    if (!s) return false;
    if (/^(?:about|blob|data|javascript):/i.test(s)) return false;
    try {
      new URL("wasm_worker.js", s);
      return true;
    } catch (_) {
      return false;
    }
  }

  function getStylesheetHref() {
    try {
      const links = document.querySelectorAll('link[rel="stylesheet"][href]');
      for (const link of links) {
        const href = link.href || link.getAttribute("href") || "";
        if (/styles\.css(?:[?#]|$)/i.test(href)) {
          return href;
        }
      }
    } catch (_) {
      // Ignore DOM lookup errors
    }
    return "";
  }

  function resolvePageUrl(relOrAbs) {
    const raw = String(relOrAbs || "");
    if (!raw || raw === "#") return raw;
    if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(raw)) {
      return raw;
    }
    const candidates = [
      APP_SCRIPT_URL,
      typeof document !== "undefined" ? document.baseURI : "",
      typeof window !== "undefined" && window.location ? window.location.href : "",
      getStylesheetHref(),
    ];
    for (const base of candidates) {
      if (isResolvableBaseUrl(base)) {
        try {
          return new URL(raw, base).href;
        } catch (_) {
          // Try next candidate base
        }
      }
    }
    return raw;
  }

  function getUrlQueryParam(name) {
    try {
      return new URLSearchParams(window.location.search).get(name);
    } catch (_) {
      return null;
    }
  }

  function readStoredEngine() {
    try {
      return window.localStorage.getItem(ENGINE_STORAGE_KEY);
    } catch (_) {
      return null;
    }
  }

  function writeStoredEngine(mode) {
    try {
      window.localStorage.setItem(ENGINE_STORAGE_KEY, mode);
    } catch (_) {
      // Ignore storage failures in restricted contexts
    }
  }

  const state = {
    selectedSample: "red_panda",
    uploadedFile: null,
    difficulty: "medium",
    backColor: "#1E293B",
    design: null,
    unfoldedCleanImg: null,
    simStep: 0,
    flipBack: false,
    view3d: false,
    progress3d: 0.38,
    camAz: -28,
    camEl: 36,
    dragging3d: false,
    dragStartX: 0,
    dragStartY: 0,
    playTimer: null,
    busy: false,
    engineMode: "server",
    serverAvailable: false,
    wasmReady: false,
    wasmLoading: false,
    wasmExecMode: "worker",
    wasmWorker: null,
    workerBlobUrl: null,
    wasmWorkerIsBlob: false,
    mainPyodide: null,
    mainPyodideUrl: null,
    mainWasmBridge: null,
    mainGenerateJson: null,
    mainExportPdf: null,
    mainExportPng: null,
    wasmReqId: 0,
    wasmPending: new Map(),
    wasmJobId: null,
    wasmExports: null,
    activeJobMode: "server",
    sampleBytesCache: new Map(),
    activeBlobUrls: [],
    samplesList: FALLBACK_SAMPLES,
    activeGenToken: 0,
  };

  // Elements
  const sampleStrip = document.getElementById("sample-strip");
  const dropzone = document.getElementById("upload-dropzone");
  const fileInput = document.getElementById("file-input");
  const sourceThumb = document.getElementById("source-thumb");
  const sourceName = document.getElementById("source-name");
  const diffNote = document.getElementById("difficulty-note");
  const selectGrid = document.getElementById("select-grid");
  const inputSeed = document.getElementById("input-seed");
  const btnShuffle = document.getElementById("btn-shuffle-seed");
  const chkDiagonal = document.getElementById("chk-diagonal");
  const chkAdvanced = document.getElementById("chk-advanced");
  const chkHalfGrid = document.getElementById("chk-half-grid");
  const inputTitle = document.getElementById("input-title");
  const selectPaper = document.getElementById("select-paper");
  const rangeInches = document.getElementById("range-inches");
  const lblInches = document.getElementById("lbl-inches");
  const inputBackColor = document.getElementById("input-back-color");
  const chkDuplex = document.getElementById("chk-duplex");
  const chkSolution = document.getElementById("chk-solution");
  const btnGenerate = document.getElementById("btn-generate");
  const btnCancelGen = document.getElementById("btn-cancel-gen");
  const btnPrint = document.getElementById("btn-print-browser");
  const btnDownloadPdf = document.getElementById("btn-download-pdf");
  const btnModeServer = document.getElementById("btn-mode-server");
  const btnModeWasm = document.getElementById("btn-mode-wasm");
  const wasmStatusPill = document.getElementById("wasm-status-pill");
  const errorToast = document.getElementById("error-toast");
  const statusBanner = document.getElementById("status-banner");
  const metricsBar = document.getElementById("metrics-bar");

  // Unfolded view elements
  const imgUnfoldedMain = document.getElementById("img-unfolded-main");
  const svgHints = document.getElementById("svg-crease-hints");
  const chkHintClues = document.getElementById("chk-hint-clues");
  const chkHintAll = document.getElementById("chk-hint-all");
  const imgGoalFront = document.getElementById("img-goal-front");
  const divGoalBack = document.getElementById("div-goal-back");
  const swatchLegendBack = document.getElementById("swatch-legend-back");
  const btnDlSquarePng = document.getElementById("btn-dl-square-png");

  // Simulator elements
  const simCanvas = document.getElementById("sim-canvas");
  const btnStepPrev = document.getElementById("btn-step-prev");
  const btnStepPlay = document.getElementById("btn-step-play");
  const btnStepNext = document.getElementById("btn-step-next");
  const rangeSimStep = document.getElementById("range-sim-step");
  const btnView3d = document.getElementById("btn-view-3d");
  const sim3dBar = document.getElementById("sim-3d-bar");
  const range3dProgress = document.getElementById("range-3d-progress");
  const lbl3dProgress = document.getElementById("lbl-3d-progress");
  const btnReset3dCam = document.getElementById("btn-reset-3d-cam");
  const btnFlipSide = document.getElementById("btn-flip-side");
  const stepListEl = document.getElementById("step-list");

  // Print sheets elements
  const imgSheetPage = document.getElementById("img-sheet-page");
  const imgBackPage = document.getElementById("img-back-page");
  const imgSolutionPage = document.getElementById("img-solution-page");
  const cardBackPage = document.getElementById("card-back-page");
  const cardSolutionPage = document.getElementById("card-solution-page");
  const btnDlSheetPng = document.getElementById("btn-dl-sheet-png");
  const btnDlBackPng = document.getElementById("btn-dl-back-png");
  const btnDlSolPng = document.getElementById("btn-dl-sol-png");

  function showError(msg) {
    if (!msg) {
      errorToast.textContent = "";
      errorToast.classList.remove("visible");
      return;
    }
    showStatus("");
    errorToast.textContent = msg;
    errorToast.classList.add("visible");
  }

  let statusTimer = null;
  let statusBaseMsg = "";
  let statusStartMs = 0;

  function renderStatusBannerText() {
    if (!statusBanner || !statusBaseMsg) return;
    const sec = Math.max(0, Math.floor((Date.now() - statusStartMs) / 1000));
    statusBanner.textContent = `${statusBaseMsg} (${sec}s)`;
  }

  function showStatus(msg, { active = false } = {}) {
    if (!statusBanner) return;
    if (!msg) {
      if (statusTimer) {
        clearInterval(statusTimer);
        statusTimer = null;
      }
      statusBaseMsg = "";
      statusStartMs = 0;
      statusBanner.textContent = "";
      statusBanner.classList.remove("visible", "busy");
      return;
    }
    statusBaseMsg = String(msg);
    if (active) {
      if (!statusStartMs) {
        statusStartMs = Date.now();
      }
      statusBanner.classList.add("visible", "busy");
      renderStatusBannerText();
      if (!statusTimer) {
        statusTimer = setInterval(renderStatusBannerText, 1000);
      }
    } else {
      if (statusTimer) {
        clearInterval(statusTimer);
        statusTimer = null;
      }
      statusStartMs = 0;
      statusBanner.classList.add("visible");
      statusBanner.classList.remove("busy");
      statusBanner.textContent = statusBaseMsg;
    }
  }

  function revokeActiveBlobUrls() {
    while (state.activeBlobUrls.length > 0) {
      const url = state.activeBlobUrls.pop();
      try {
        URL.revokeObjectURL(url);
      } catch (_) {
        // Ignore already revoked URLs
      }
    }
  }

  function updateRuntimeUi() {
    if (btnModeServer) {
      btnModeServer.classList.toggle("active", state.engineMode === "server");
      btnModeServer.disabled = !state.serverAvailable;
      btnModeServer.title = state.serverAvailable
        ? "Generate puzzle on local Python backend"
        : "Python server unavailable (static WASM mode)";
    }
    if (btnModeWasm) {
      btnModeWasm.classList.toggle("active", state.engineMode === "wasm");
    }
    if (wasmStatusPill) {
      if (state.engineMode === "server") {
        wasmStatusPill.dataset.state = "idle";
        wasmStatusPill.textContent = "Server Engine";
        wasmStatusPill.title = "";
      } else if (state.wasmLoading) {
        wasmStatusPill.dataset.state = "loading";
        wasmStatusPill.textContent = "Loading WASM…";
        wasmStatusPill.title = "";
      } else if (state.wasmReady) {
        wasmStatusPill.dataset.state = "ready";
        wasmStatusPill.textContent = "WASM Ready (Local)";
        wasmStatusPill.title =
          state.wasmExecMode === "main-thread"
            ? "Running Pyodide WebAssembly on main thread (Web Worker unavailable in this preview)"
            : "Running Pyodide WebAssembly in a background Web Worker";
      } else {
        wasmStatusPill.dataset.state = "idle";
        wasmStatusPill.textContent = "Browser WASM";
        wasmStatusPill.title = "";
      }
    }
  }

  function rejectAllWasmPending(reason) {
    state.wasmPending.forEach(({ reject }) => {
      reject(new Error(reason));
    });
    state.wasmPending.clear();
  }

  function terminateWasmWorker(reason) {
    if (state.wasmWorker) {
      try {
        state.wasmWorker.terminate();
      } catch (_) {
        // Ignore worker termination error
      }
      state.wasmWorker = null;
    }
    if (state.workerBlobUrl) {
      try {
        URL.revokeObjectURL(state.workerBlobUrl);
      } catch (_) {
        // Ignore already revoked URL
      }
      state.workerBlobUrl = null;
    }
    state.wasmWorkerIsBlob = false;
    state.wasmReady = false;
    state.wasmLoading = false;
    rejectAllWasmPending(reason || "Browser engine reset.");
    updateRuntimeUi();
  }

  function attachWorkerHandlers(worker) {
    worker.onmessage = (event) => {
      const msg = event.data || {};
      if (msg.type === "progress") {
        if (msg.phase === "manifest" || msg.phase === "runtime" || msg.phase === "packages" || msg.phase === "bundle") {
          state.wasmLoading = true;
          state.wasmReady = false;
          updateRuntimeUi();
        } else if (msg.phase === "ready") {
          state.wasmLoading = false;
          state.wasmReady = true;
          updateRuntimeUi();
        }
        if (msg.message) {
          showStatus(msg.message, { active: msg.phase !== "ready" });
        }
        return;
      }

      const pending = state.wasmPending.get(msg.id);
      if (!pending) return;
      state.wasmPending.delete(msg.id);
      if (msg.type === "error") {
        if (!state.wasmReady) {
          state.wasmLoading = false;
          if (wasmStatusPill) {
            wasmStatusPill.dataset.state = "error";
            wasmStatusPill.textContent = "WASM Error";
          }
        }
        pending.reject(new Error(msg.error || "WASM worker failed."));
      } else {
        pending.resolve(msg);
      }
    };
    worker.onerror = (err) => {
      if (err && typeof err.preventDefault === "function") err.preventDefault();
      const loc = err && err.filename ? ` (${err.filename}:${err.lineno || 0})` : "";
      const message =
        err && err.message
          ? `${err.message}${loc}`
          : `Failed to start Browser WASM worker${loc} (click Regenerate Puzzle to retry).`;
      terminateWasmWorker(message);
      if (wasmStatusPill) {
        wasmStatusPill.dataset.state = "error";
        wasmStatusPill.textContent = "WASM Error";
      }
    };
  }

  async function ensureWasmWorker({ forceBlob = false } = {}) {
    if (state.wasmWorker) return state.wasmWorker;
    if (typeof Worker === "undefined") {
      throw new Error("Web Workers are not supported in this browser.");
    }

    const workerUrl = resolvePageUrl("wasm_worker.js");
    const pageHref = typeof window !== "undefined" && window.location ? window.location.href : "";
    const pageOrigin = typeof window !== "undefined" && window.location ? window.location.origin : "null";
    const canDirectWorker =
      !forceBlob &&
      isResolvableBaseUrl(pageHref) &&
      pageOrigin !== "null" &&
      isResolvableBaseUrl(workerUrl) &&
      (() => {
        try {
          return new URL(workerUrl).origin === pageOrigin;
        } catch (_) {
          return false;
        }
      })();

    if (canDirectWorker) {
      try {
        const directWorker = new Worker(workerUrl);
        attachWorkerHandlers(directWorker);
        state.wasmWorker = directWorker;
        state.wasmWorkerIsBlob = false;
        return directWorker;
      } catch (_) {
        // Fall back to Blob worker if direct construction fails in embedded previews
      }
    }

    let scriptResp;
    try {
      scriptResp = await fetch(workerUrl, { cache: "no-cache" });
    } catch (_) {
      scriptResp = await fetch("wasm_worker.js", { cache: "no-cache" });
    }
    if (!scriptResp.ok) {
      throw new Error(`Failed to fetch Browser WASM worker (${scriptResp.status}).`);
    }
    const scriptText = await scriptResp.text();
    const blobUrl = URL.createObjectURL(new Blob([scriptText], { type: "application/javascript" }));
    try {
      const blobWorker = new Worker(blobUrl);
      attachWorkerHandlers(blobWorker);
      state.workerBlobUrl = blobUrl;
      state.wasmWorker = blobWorker;
      state.wasmWorkerIsBlob = true;
      return blobWorker;
    } catch (err) {
      try {
        URL.revokeObjectURL(blobUrl);
      } catch (_) {
        // Ignore revoke failure
      }
      throw err;
    }
  }

  async function callWasmWorker(type, data = {}, transfer = []) {
    const worker = await ensureWasmWorker();
    const id = ++state.wasmReqId;
    return new Promise((resolve, reject) => {
      state.wasmPending.set(id, { resolve, reject });
      worker.postMessage({ id, type, ...data }, transfer);
    });
  }

  function cloneBundleForTransfer(bundle) {
    const preloadedFiles = bundle.files.map(({ relPath, bytes }) => ({
      relPath,
      buffer: bytes.slice().buffer,
    }));
    const transfer = preloadedFiles.map((f) => f.buffer);
    return { preloadedFiles, transfer };
  }

  async function preloadWasmBundle() {
    showStatus("Fetching WebAssembly bundle manifest...", { active: true });
    const manifestUrl = resolvePageUrl("wasm/manifest.json");
    const manifestResp = await fetch(manifestUrl, { cache: "no-cache" });
    if (!manifestResp.ok) {
      throw new Error(`Failed to fetch WASM manifest (${manifestResp.status}).`);
    }
    const manifest = await manifestResp.json();
    if (!manifest || !Array.isArray(manifest.files)) {
      throw new Error("Invalid WASM bundle manifest.");
    }

    showStatus("Downloading folding_puzzle modules & DejaVu fonts...", { active: true });
    const assetBase = String(manifest.asset_base || "wasm/pkg").replace(/^\/+|\/+$/g, "");
    const files = await Promise.all(
      manifest.files.map(async (relPath) => {
        const assetUrl = resolvePageUrl(`${assetBase}/${relPath}`);
        const resp = await fetch(assetUrl, { cache: "default" });
        if (!resp.ok) {
          throw new Error(`Failed to fetch ${relPath} (${resp.status}).`);
        }
        const buf = await resp.arrayBuffer();
        return { relPath, bytes: new Uint8Array(buf) };
      })
    );
    return { manifestUrl, manifest, files };
  }

  function nextPaint() {
    return new Promise((resolve) => setTimeout(resolve, 25));
  }

  function withTimeout(promise, timeoutMs, timeoutMsg) {
    let timer = null;
    const timeoutPromise = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(timeoutMsg)), timeoutMs);
    });
    return Promise.race([promise, timeoutPromise]).finally(() => {
      if (timer) clearTimeout(timer);
    });
  }

  async function checkWebAssemblySupport() {
    if (typeof WebAssembly === "undefined" || typeof WebAssembly.compile !== "function") {
      throw new Error(
        "WebAssembly is blocked by this preview sandbox. Use Server mode in this panel or open the static app in a regular browser tab."
      );
    }
    try {
      await WebAssembly.compile(new Uint8Array([0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00]));
    } catch (err) {
      const detail = err && err.message ? err.message : "compile failed";
      throw new Error(
        `WebAssembly is blocked by this preview sandbox (${detail}). Use Server mode in this panel or open the static app in a regular browser tab.`
      );
    }
  }

  function normalizePyodideUrl(url) {
    const s = String(url || "").trim();
    if (!s) return "";
    return s.endsWith("/") ? s : s + "/";
  }

  function formatMainPythonError(err) {
    const raw = err && err.message ? String(err.message) : String(err || "Unknown WASM error");
    const lines = raw
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    if (lines.length > 1) {
      const last = lines[lines.length - 1];
      const match = last.match(/^(?:[A-Za-z_][A-Za-z0-9_]*Error|RuntimeError):\s*(.+)$/);
      if (match && match[1]) {
        return match[1];
      }
      return last;
    }
    return raw;
  }

  function mkdirParentsFs(fs, filePath) {
    const parts = filePath.split("/").filter(Boolean);
    let cur = "";
    for (let i = 0; i < parts.length - 1; i++) {
      cur += "/" + parts[i];
      if (!fs.analyzePath(cur).exists) {
        fs.mkdir(cur);
      }
    }
  }

  const VIRTUAL_PYODIDE_BASE = "https://pyodide-local.invalid/";
  let origWindowFetch = null;
  let virtualPyodidePrefix = "";

  function installRelativePyodideFetchAdapter(relativePrefix) {
    virtualPyodidePrefix = normalizePyodideUrl(relativePrefix);
    if (origWindowFetch || typeof window === "undefined" || typeof window.fetch !== "function") {
      return;
    }
    origWindowFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const urlStr =
        typeof input === "string"
          ? input
          : typeof URL !== "undefined" && input instanceof URL
            ? input.href
            : input && input.url
              ? input.url
              : "";
      if (urlStr.startsWith(VIRTUAL_PYODIDE_BASE)) {
        const relTarget = virtualPyodidePrefix + urlStr.slice(VIRTUAL_PYODIDE_BASE.length);
        const fname = relTarget.split("/").pop().split("?")[0] || "asset";
        showStatus(`Downloading ${fname}…`, { active: true });
        const resp = await origWindowFetch(relTarget, init);
        if (relTarget.split("?")[0].toLowerCase().endsWith(".wasm") && resp.ok) {
          const buf = await resp.arrayBuffer();
          showStatus(
            `Compiling ${fname} (${(buf.byteLength / (1024 * 1024)).toFixed(1)} MB)…`,
            { active: true }
          );
          return new Response(buf, {
            status: resp.status,
            statusText: resp.statusText,
            headers: { "Content-Type": "application/wasm" },
          });
        }
        return resp;
      }
      return origWindowFetch(input, init);
    };
  }

  function loadScriptTag(url) {
    return new Promise((resolve, reject) => {
      if (typeof document === "undefined") {
        reject(new Error("Document unavailable for loading Pyodide."));
        return;
      }
      const script = document.createElement("script");
      script.src = url;
      script.async = true;
      script.onload = () => resolve();
      script.onerror = () => reject(new Error(`Failed to load Pyodide script: ${url}`));
      (document.head || document.documentElement).appendChild(script);
    });
  }

  async function loadScriptViaFetch(url) {
    const fetchFn = origWindowFetch || window.fetch.bind(window);
    const resp = await fetchFn(url, { cache: "default" });
    if (!resp.ok) {
      throw new Error(`Failed to fetch script ${url} (${resp.status}).`);
    }
    const code = await resp.text();
    const blobUrl = URL.createObjectURL(new Blob([code], { type: "application/javascript" }));
    try {
      await loadScriptTag(blobUrl);
      return;
    } catch (_) {
      // Fallback to inline script if blob: URLs are disallowed by preview CSP
    } finally {
      try {
        URL.revokeObjectURL(blobUrl);
      } catch (_) {
        // Ignore already revoked Blob URL
      }
    }
    const inline = document.createElement("script");
    inline.textContent = code;
    (document.head || document.documentElement).appendChild(inline);
  }

  async function initMainThreadWasm(bundle, requestedPyodideUrl) {
    await checkWebAssemblySupport();
    const manifest = bundle.manifest;
    const rawIndexUrl = requestedPyodideUrl || manifest.pyodide_index_url;
    const resolvedIndexUrl = normalizePyodideUrl(resolvePageUrl(rawIndexUrl));
    if (!resolvedIndexUrl) {
      throw new Error("Missing Pyodide runtime URL in manifest.");
    }

    const useFetchBridge =
      getUrlQueryParam("wasm_fetch_bridge") === "1" || !isResolvableBaseUrl(resolvedIndexUrl);
    let effectiveIndexURL = resolvedIndexUrl;

    if (!state.mainPyodide || state.mainPyodideUrl !== (useFetchBridge ? VIRTUAL_PYODIDE_BASE : effectiveIndexURL)) {
      showStatus("Loading Pyodide Python WebAssembly runtime (main thread)…", { active: true });
      await nextPaint();
      if (useFetchBridge) {
        const relPrefix = normalizePyodideUrl(rawIndexUrl);
        installRelativePyodideFetchAdapter(relPrefix);
        effectiveIndexURL = VIRTUAL_PYODIDE_BASE;
        if (typeof window.loadPyodide !== "function") {
          showStatus("Downloading pyodide.js…", { active: true });
          await nextPaint();
          await loadScriptViaFetch(relPrefix + "pyodide.js");
        }
        if (typeof window._createPyodideModule !== "function") {
          showStatus("Downloading pyodide.asm.js…", { active: true });
          await nextPaint();
          await loadScriptViaFetch(relPrefix + "pyodide.asm.js");
        }
      } else if (typeof window.loadPyodide !== "function") {
        await loadScriptTag(effectiveIndexURL + "pyodide.js");
      }
      if (typeof window.loadPyodide !== "function") {
        throw new Error("Pyodide loader failed to register loadPyodide.");
      }
      state.mainPyodide = await withTimeout(
        window.loadPyodide({ indexURL: effectiveIndexURL }),
        60000,
        "Timed out initializing Pyodide WebAssembly after 60s (check browser console or switch to Server mode)."
      );
      state.mainPyodideUrl = effectiveIndexURL;

      showStatus("Installing Pillow imaging runtime in browser…", { active: true });
      await nextPaint();
      const pkgs = Array.isArray(manifest.packages) && manifest.packages.length > 0
        ? manifest.packages
        : ["pillow"];
      await state.mainPyodide.loadPackage(pkgs);
    }

    showStatus("Mounting folding_puzzle modules & DejaVu fonts…", { active: true });
    await nextPaint();
    const pkgName = String(manifest.package_name || "folding_puzzle");
    const pkgRoot = `/home/pyodide/pkg/${pkgName}`;
    const fs = state.mainPyodide.FS;
    for (const { relPath, bytes } of bundle.files) {
      const targetPath = `${pkgRoot}/${relPath}`;
      mkdirParentsFs(fs, targetPath);
      fs.writeFile(targetPath, bytes);
    }

    await state.mainPyodide.runPythonAsync(`
import os, sys
if "/home/pyodide/pkg" not in sys.path:
    sys.path.insert(0, "/home/pyodide/pkg")
os.environ["FOLDING_PUZZLE_FONT_DIR"] = "/home/pyodide/pkg/${pkgName}/fonts"
`);

    if (state.mainGenerateJson && typeof state.mainGenerateJson.destroy === "function") state.mainGenerateJson.destroy();
    if (state.mainExportPdf && typeof state.mainExportPdf.destroy === "function") state.mainExportPdf.destroy();
    if (state.mainExportPng && typeof state.mainExportPng.destroy === "function") state.mainExportPng.destroy();
    if (state.mainWasmBridge && typeof state.mainWasmBridge.destroy === "function") state.mainWasmBridge.destroy();

    state.mainWasmBridge = state.mainPyodide.pyimport(`${pkgName}.wasm_bridge`);
    state.mainGenerateJson = state.mainWasmBridge.generate_studio_json;
    state.mainExportPdf = state.mainWasmBridge.export_studio_pdf;
    state.mainExportPng = state.mainWasmBridge.export_studio_png;
    state.wasmExecMode = "main-thread";
  }

  async function runMainThreadWasm(type, data = {}) {
    try {
      if (type === "generate") {
        showStatus("Solving crease constraints & rendering sheets in browser…", { active: true });
        await nextPaint();
        const u8 = data.imageBytes instanceof Uint8Array
          ? data.imageBytes
          : new Uint8Array(data.imageBytes);
        let pyBytes = null;
        let jsonStr = null;
        try {
          pyBytes = state.mainPyodide.toPy(u8);
          jsonStr = state.mainGenerateJson(pyBytes, JSON.stringify(data.params || {}));
        } finally {
          if (pyBytes && typeof pyBytes.destroy === "function") {
            pyBytes.destroy();
          }
        }
        return { type: "result", payload: JSON.parse(jsonStr) };
      }

      if (type === "export_pdf" || type === "export_png") {
        const label = type === "export_pdf" ? "PDF bundle" : `${data.assetName} PNG`;
        showStatus(`Rendering 300 DPI ${label} in browser…`, { active: true });
        await nextPaint();
        let resProxy = null;
        try {
          resProxy =
            type === "export_pdf"
              ? state.mainExportPdf(data.jobId)
              : state.mainExportPng(data.jobId, data.assetName);
          const raw = resProxy && typeof resProxy.toJs === "function"
            ? resProxy.toJs({ create_pyproxies: false })
            : resProxy;
          const u8 = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
          const buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
          return {
            type: "export_result",
            buffer: buf,
            mimeType: type === "export_pdf" ? "application/pdf" : "image/png",
          };
        } finally {
          if (resProxy && typeof resProxy.destroy === "function") {
            resProxy.destroy();
          }
        }
      }

      throw new Error(`Unknown main-thread WASM request: ${type}`);
    } catch (err) {
      throw new Error(formatMainPythonError(err));
    }
  }

  async function ensureWasmReady() {
    if (state.wasmReady && (state.wasmExecMode === "main-thread" || state.wasmWorker)) return;
    state.wasmLoading = true;
    updateRuntimeUi();
    try {
      const pyodideUrl = getUrlQueryParam("pyodide") || "";
      const baseUrl = resolvePageUrl("./");
      const forceMainThread =
        getUrlQueryParam("wasm_main_thread") === "1" || typeof Worker === "undefined";
      const bundle = await preloadWasmBundle();

      if (forceMainThread) {
        await initMainThreadWasm(bundle, pyodideUrl);
      } else {
        try {
          let xfer = cloneBundleForTransfer(bundle);
          try {
            await callWasmWorker(
              "init",
              {
                manifestUrl: bundle.manifestUrl,
                baseUrl,
                pyodideUrl,
                manifest: bundle.manifest,
                preloadedFiles: xfer.preloadedFiles,
              },
              xfer.transfer
            );
          } catch (err) {
            if (!state.wasmWorkerIsBlob) {
              terminateWasmWorker("Retrying WASM worker in Blob mode...");
              state.wasmLoading = true;
              updateRuntimeUi();
              xfer = cloneBundleForTransfer(bundle);
              await ensureWasmWorker({ forceBlob: true });
              await callWasmWorker(
                "init",
                {
                  manifestUrl: bundle.manifestUrl,
                  baseUrl,
                  pyodideUrl,
                  manifest: bundle.manifest,
                  preloadedFiles: xfer.preloadedFiles,
                },
                xfer.transfer
              );
            } else {
              throw err;
            }
          }
          state.wasmExecMode = "worker";
        } catch (_workerErr) {
          terminateWasmWorker("Switching to main-thread WASM...");
          state.wasmLoading = true;
          updateRuntimeUi();
          showStatus("Web Worker unavailable; loading Pyodide on main thread…", { active: true });
          await initMainThreadWasm(bundle, pyodideUrl);
        }
      }

      state.wasmLoading = false;
      state.wasmReady = true;
      updateRuntimeUi();
    } catch (err) {
      state.wasmLoading = false;
      state.wasmReady = false;
      if (wasmStatusPill) {
        wasmStatusPill.dataset.state = "error";
        wasmStatusPill.textContent = "WASM Error";
      }
      throw err;
    }
  }

  async function callWasm(type, data = {}, transfer = []) {
    if (state.wasmExecMode === "main-thread") {
      return runMainThreadWasm(type, data);
    }
    return callWasmWorker(type, data, transfer);
  }

  function renderSampleButtons() {
    sampleStrip.innerHTML = "";
    (state.samplesList || []).forEach((s) => {
      const url = resolvePageUrl(normalizeRelUrl(s.url || `samples/${s.filename || `${s.id}.jpg`}`));
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sample-btn" + (s.id === state.selectedSample ? " active" : "");
      btn.id = `sample-${s.id}`;
      btn.innerHTML = `<img src="${url}" alt="${s.title}" /><span>${s.title}</span>`;
      btn.addEventListener("click", () => {
        state.selectedSample = s.id;
        state.uploadedFile = null;
        sourceThumb.src = url;
        sourceName.textContent = "Upload your own image";
        document.querySelectorAll(".sample-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        generatePuzzle();
      });
      sampleStrip.appendChild(btn);
    });
  }

  async function initSamplesAndEngine() {
    const requestedEngine = (getUrlQueryParam("engine") || "").trim().toLowerCase();
    const storedEngine = readStoredEngine();
    let samples = FALLBACK_SAMPLES;
    let serverOk = false;

    try {
      const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      const timer = controller ? setTimeout(() => controller.abort(), 2500) : null;
      const res = await fetch(resolvePageUrl("api/samples"), {
        cache: "no-store",
        signal: controller ? controller.signal : undefined,
      });
      if (timer) clearTimeout(timer);
      if (res.ok) {
        const data = await res.json();
        if (data && Array.isArray(data.samples)) {
          serverOk = true;
          samples = data.samples.map((s) => ({
            ...s,
            url: normalizeRelUrl(s.url),
          }));
        }
      }
    } catch (_) {
      serverOk = false;
    }

    state.serverAvailable = serverOk;
    state.samplesList = samples;
    if (!serverOk) {
      state.engineMode = "wasm";
    } else if (requestedEngine === "wasm") {
      state.engineMode = "wasm";
    } else if (requestedEngine === "server") {
      state.engineMode = "server";
    } else if (storedEngine === "wasm") {
      state.engineMode = "wasm";
    } else {
      state.engineMode = "server";
    }

    renderSampleButtons();
    updateRuntimeUi();
  }

  function handleUploadedFile(file) {
    if (!file || !file.type.startsWith("image/")) {
      showError("Please select a valid image file (PNG, JPG, WebP).");
      return;
    }
    state.uploadedFile = file;
    state.selectedSample = null;
    document.querySelectorAll(".sample-btn").forEach((b) => b.classList.remove("active"));
    sourceName.textContent = file.name;
    const reader = new FileReader();
    reader.onload = (e) => {
      sourceThumb.src = e.target.result;
    };
    reader.readAsDataURL(file);
    generatePuzzle();
  }

  async function getActiveImageBytes() {
    if (state.uploadedFile) {
      const buf = await state.uploadedFile.arrayBuffer();
      return new Uint8Array(buf);
    }
    const sampleId = state.selectedSample || "red_panda";
    const match = (state.samplesList || []).find((s) => s.id === sampleId) || FALLBACK_SAMPLES[0];
    const url = normalizeRelUrl(match.url || `samples/${sampleId}.jpg`);
    if (state.sampleBytesCache.has(url)) {
      return state.sampleBytesCache.get(url).slice();
    }
    const resp = await fetch(resolvePageUrl(url));
    if (!resp.ok) {
      throw new Error(`Failed loading sample image (${resp.status}).`);
    }
    const u8 = new Uint8Array(await resp.arrayBuffer());
    state.sampleBytesCache.set(url, u8);
    return u8.slice();
  }

  function configureDownloadButtons(payload, mode) {
    revokeActiveBlobUrls();
    const pairs = [
      { el: btnDownloadPdf, dlKey: "pdf_bundle", type: "pdf", asset: "bundle", fnKey: "pdf_filename", fallbackName: "folding_puzzle.pdf" },
      { el: btnDlSquarePng, dlKey: "square_png", type: "png", asset: "puzzle_square", fnKey: "square_png_filename", fallbackName: "puzzle_square.png" },
      { el: btnDlSheetPng, dlKey: "puzzle_png", type: "png", asset: "puzzle_sheet", fnKey: "puzzle_sheet_filename", fallbackName: "puzzle_sheet.png" },
      { el: btnDlBackPng, dlKey: "back_png", type: "png", asset: "back_grid", fnKey: "back_grid_filename", fallbackName: "back_grid.png" },
      { el: btnDlSolPng, dlKey: "solution_png", type: "png", asset: "solution_guide", fnKey: "solution_guide_filename", fallbackName: "solution_guide.png" },
    ];

    state.activeJobMode = mode;
    if (mode === "wasm") {
      state.wasmJobId = payload.job_id;
      state.wasmExports = payload.exports || {};
      const ex = state.wasmExports;
      const mapFn = {
        pdf_filename: ex.pdf_filename,
        square_png_filename: ex.square_png_filename,
        puzzle_sheet_filename: ex.puzzle_png_filename,
        back_grid_filename: ex.back_png_filename,
        solution_guide_filename: ex.solution_png_filename,
      };
      pairs.forEach(({ el, type, asset, fnKey, fallbackName }) => {
        if (!el) return;
        el.href = "#";
        el.dataset.wasmExportType = type;
        el.dataset.wasmAsset = asset;
        el.dataset.wasmFilename = mapFn[fnKey] || fallbackName;
        el.setAttribute("download", el.dataset.wasmFilename);
      });
    } else {
      state.wasmJobId = null;
      state.wasmExports = null;
      const downloads = payload.downloads || {};
      pairs.forEach(({ el, dlKey }) => {
        if (!el) return;
        delete el.dataset.wasmExportType;
        delete el.dataset.wasmAsset;
        delete el.dataset.wasmFilename;
        const rawDl = downloads[dlKey] ? normalizeRelUrl(downloads[dlKey]) : "#";
        el.href = rawDl === "#" ? "#" : resolvePageUrl(rawDl);
        el.setAttribute("download", "");
      });
    }
  }

  function applyGenerationPayload(payload, mode) {
    state.design = payload.design;
    inputSeed.value = String(payload.design.seed);

    // Update unfolded + goal + print previews
    imgUnfoldedMain.src = payload.previews.unfolded_grid;
    imgGoalFront.src = payload.previews.base_square;
    divGoalBack.style.background = state.backColor;
    swatchLegendBack.style.background = state.backColor;

    imgSheetPage.src = payload.previews.sheet_page;
    imgBackPage.src = payload.previews.back_page;
    imgSolutionPage.src = payload.previews.solution_page;
    cardBackPage.style.display = chkDuplex.checked ? "flex" : "none";
    cardSolutionPage.style.display = chkSolution.checked ? "flex" : "none";

    configureDownloadButtons(payload, mode);

    // Metrics bar
    const m = payload.design.metrics;
    const advCount =
      (m.subset_folds || 0) +
      (m.pocket_tucks || 0) +
      (m.inside_reverses || 0) +
      (m.compound_folds || 0) +
      (m.cp_collapses || 0);
    const advItem = advCount > 0 ? `<span class="metric-item">Advanced <strong>${advCount}</strong></span>` : "";
    const cmpItem =
      (m.compound_folds || 0) > 0
        ? `<span class="metric-item">Compound <strong>${m.compound_folds}</strong></span>`
        : "";
    const cpItem =
      (m.cp_collapses || 0) > 0
        ? `<span class="metric-item">Interlocked CP <strong>${m.cp_collapses}</strong></span>`
        : "";
    const hgItem =
      (m.half_grid_folds || 0) > 0
        ? `<span class="metric-item">Half-Grid <strong>${m.half_grid_folds}</strong></span>`
        : "";
    const ratingItem = m.difficulty_grade
      ? `<span class="metric-item">Rating <strong>${Math.round(m.deductive_score || 0)}/100 (${m.difficulty_grade})</strong></span>`
      : "";
    const solverItem = m.difficulty_grade
      ? `<span class="metric-item">Solver <strong>${m.greedy_solved === false ? "Defeated" : `${m.solver_backtracks || 0} bt`}</strong></span>`
      : "";
    const stealthItem = m.difficulty_grade
      ? `<span class="metric-item">Stealth <strong>${m.stealth_creases || 0}</strong></span>`
      : "";
    const rotStr = m.rotations_used.map((r) => `${r}°`).join(", ");
    metricsBar.innerHTML = `
      <span class="metric-item">Seed <strong>#${payload.design.seed}</strong></span>
      ${ratingItem}
      ${solverItem}
      ${stealthItem}
      <span class="metric-item">Folds <strong>${m.total_steps}</strong></span>
      <span class="metric-item">45° Folds <strong>${m.diagonal_folds}</strong></span>
      ${advItem}
      ${cmpItem}
      ${cpItem}
      ${hgItem}
      <span class="metric-item">Picture Islands <strong>${m.front_islands}</strong></span>
      <span class="metric-item">Orientations <strong>${rotStr}</strong></span>
    `;

    // Load clean unfolded image for interactive HTML5 canvas folding simulator
    const cleanImg = new Image();
    cleanImg.onload = () => {
      state.unfoldedCleanImg = cleanImg;
      state.simStep = 0;
      state.flipBack = false;
      updateFlipButtonLabel();
      buildStepList();
      renderHintOverlay();
      renderSimulatorCanvas();
    };
    cleanImg.src = payload.previews.unfolded_clean;
  }

  async function generatePuzzle() {
    if (state.busy) return;
    const token = ++state.activeGenToken;
    const mode = state.engineMode;
    state.busy = true;
    stopPlayback();
    showError("");
    btnGenerate.disabled = true;
    btnGenerate.textContent = mode === "wasm" ? "Generating in Browser…" : "Generating Fold Layout…";
    if (btnCancelGen) {
      btnCancelGen.hidden = mode !== "wasm" || state.wasmExecMode === "main-thread";
    }

    try {
      const [gridN, targetM] = selectGrid.value.split(",").map(Number);

      if (mode === "wasm") {
        await ensureWasmReady();
        if (token !== state.activeGenToken) return;
        if (btnCancelGen) {
          btnCancelGen.hidden = state.wasmExecMode === "main-thread";
        }
        const imgBytes = await getActiveImageBytes();
        if (token !== state.activeGenToken) return;

        const params = {
          title: inputTitle.value || "FoldingPuzzle",
          difficulty: state.difficulty,
          grid_size: gridN,
          target_size: targetM,
          seed: inputSeed.value.trim(),
          allow_diagonal: chkDiagonal.checked ? "true" : "false",
          allow_advanced: chkAdvanced.checked ? "true" : "false",
          allow_half_grid: chkHalfGrid.checked ? "true" : "false",
          paper_size: selectPaper.value,
          puzzle_inches: Number(rangeInches.value),
          back_color: state.backColor,
          include_duplex_back: Boolean(chkDuplex.checked),
          include_solution: Boolean(chkSolution.checked),
        };
        const msg = await callWasm(
          "generate",
          {
            imageBytes: imgBytes.buffer,
            params,
            baseUrl: resolvePageUrl("./"),
            manifestUrl: resolvePageUrl("wasm/manifest.json"),
          },
          [imgBytes.buffer]
        );
        if (token !== state.activeGenToken) return;
        applyGenerationPayload(msg.payload, "wasm");
        showStatus("");
      } else {
        const fd = new FormData();
        if (state.uploadedFile) {
          fd.append("image", state.uploadedFile);
        } else if (state.selectedSample) {
          fd.append("sample_id", state.selectedSample);
        }
        fd.append("title", inputTitle.value || "FoldingPuzzle");
        fd.append("difficulty", state.difficulty);
        fd.append("grid_size", String(gridN));
        fd.append("target_size", String(targetM));
        fd.append("seed", inputSeed.value.trim());
        fd.append("allow_diagonal", chkDiagonal.checked ? "true" : "false");
        fd.append("allow_advanced", chkAdvanced.checked ? "true" : "false");
        fd.append("allow_half_grid", chkHalfGrid.checked ? "true" : "false");
        fd.append("paper_size", selectPaper.value);
        fd.append("puzzle_inches", rangeInches.value);
        fd.append("back_color", state.backColor);
        fd.append("include_duplex_back", String(chkDuplex.checked));
        fd.append("include_solution", String(chkSolution.checked));

        const res = await fetch(resolvePageUrl("api/generate"), { method: "POST", body: fd });
        const rawText = await res.text();
        let payload = null;
        try {
          payload = rawText ? JSON.parse(rawText) : null;
        } catch (_) {
          payload = null;
        }
        if (token !== state.activeGenToken) return;
        if (!res.ok || !payload) {
          const snippet = rawText ? rawText.slice(0, 140).trim() : "";
          const errMsg = (payload && payload.detail) || (snippet ? `Server error (${res.status}): ${snippet}` : `Failed to generate puzzle (${res.status})`);
          throw new Error(errMsg);
        }
        applyGenerationPayload(payload, "server");
        showStatus("");
      }
    } catch (err) {
      if (token === state.activeGenToken) {
        showError(err.message || "Unexpected error generating puzzle.");
      }
    } finally {
      if (token === state.activeGenToken) {
        state.busy = false;
        btnGenerate.disabled = false;
        btnGenerate.textContent = "Regenerate Puzzle";
        if (btnCancelGen) {
          btnCancelGen.hidden = true;
        }
      }
    }
  }

  async function handleWasmDownloadClick(event) {
    const link = event.currentTarget;
    if (state.activeJobMode !== "wasm" || !link.dataset.wasmExportType) {
      return;
    }
    event.preventDefault();
    if (!state.wasmJobId) {
      showError("Generate a puzzle first before downloading.");
      return;
    }
    if (state.busy) {
      showStatus("Wait for the current WASM task to finish before exporting.");
      return;
    }

    const exportType = link.dataset.wasmExportType;
    const assetName = link.dataset.wasmAsset;
    const filename = link.dataset.wasmFilename || "folding_puzzle_export";

    try {
      link.setAttribute("aria-busy", "true");
      showStatus(`Rendering high-res 300 DPI ${exportType.toUpperCase()} in browser…`, { active: true });
      await ensureWasmReady();
      const res =
        exportType === "pdf"
          ? await callWasm("export_pdf", { jobId: state.wasmJobId })
          : await callWasm("export_png", { jobId: state.wasmJobId, assetName });
      const blob = new Blob([res.buffer], { type: res.mimeType });
      const blobUrl = URL.createObjectURL(blob);
      state.activeBlobUrls.push(blobUrl);

      const tmp = document.createElement("a");
      tmp.href = blobUrl;
      tmp.download = filename;
      tmp.rel = "noopener";
      document.body.appendChild(tmp);
      tmp.click();
      tmp.remove();
      showStatus("");
    } catch (err) {
      showError(err.message || "Failed rendering 300 DPI export in browser.");
    } finally {
      link.removeAttribute("aria-busy");
    }
  }

  function renderHintOverlay() {
    svgHints.innerHTML = "";
    const d = state.design;
    if (!d) return;
    const scale = 800 / (2 * d.grid_size * (d.subgrid || 1)); // 2x coords -> 0..800 viewBox

    if (chkHintClues.checked) {
      // Every shared edge between a front-picture triangle and a back-solid triangle MUST be a crease!
      const frontSet = new Set(Object.keys(d.front_tri_to_target).map(Number));
      const backSet = new Set(d.back_tri_ids);
      const step0 = d.states_by_step[0];
      const edgeMap = new Map();

      step0.forEach((ts) => {
        const vs = ts.verts_2x;
        const pairs = [
          [vs[0], vs[1]],
          [vs[1], vs[2]],
          [vs[2], vs[0]],
        ];
        pairs.forEach(([a, b]) => {
          const k1 = `${a[0]},${a[1]}-${b[0]},${b[1]}`;
          const k2 = `${b[0]},${b[1]}-${a[0]},${a[1]}`;
          const key = k1 < k2 ? k1 : k2;
          if (!edgeMap.has(key)) edgeMap.set(key, { a, b, tris: [] });
          edgeMap.get(key).tris.push(ts.tri_id);
        });
      });

      edgeMap.forEach(({ a, b, tris }) => {
        if (tris.length === 2) {
          const [t1, t2] = tris;
          if ((frontSet.has(t1) && backSet.has(t2)) || (frontSet.has(t2) && backSet.has(t1))) {
            const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
            line.setAttribute("x1", String(a[0] * scale));
            line.setAttribute("y1", String(a[1] * scale));
            line.setAttribute("x2", String(b[0] * scale));
            line.setAttribute("y2", String(b[1] * scale));
            line.setAttribute("stroke", "#F59E0B");
            line.setAttribute("stroke-width", "7");
            line.setAttribute("stroke-linecap", "round");
            svgHints.appendChild(line);
          }
        }
      });
    }

    if (chkHintAll.checked && d.steps.length > 0) {
      const gScale = 800 / d.grid_size;
      // Show initial sheet creases to get started
      d.steps.slice(0, 3).forEach((st, idx) => {
        const sv = stepVisuals(st);
        const segs =
          st.crease_segments && st.crease_segments.length > 0
            ? st.crease_segments.map((s) => ({ p0: s[0], p1: s[1], pol: s[2] }))
            : [{ p0: st.crease_line[0], p1: st.crease_line[1], pol: st.valley ? "V" : "M" }];
        segs.forEach((seg) => {
          const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
          line.setAttribute("x1", String(seg.p0[0] * gScale));
          line.setAttribute("y1", String(seg.p0[1] * gScale));
          line.setAttribute("x2", String(seg.p1[0] * gScale));
          line.setAttribute("y2", String(seg.p1[1] * gScale));
          const segStroke =
            st.fold_type === "cp_collapse" && st.crease_segments && st.crease_segments.length > 0
              ? seg.pol === "V"
                ? "#1D4ED8"
                : "#BE123C"
              : sv.stroke;
          line.setAttribute("stroke", segStroke);
          line.setAttribute("stroke-width", idx === 0 ? "5" : "3.5");
          const dash =
            st.crease_segments && st.crease_segments.length > 0
              ? seg.pol === "V"
                ? [12, 7]
                : [14, 6, 3, 6]
              : sv.dash;
          line.setAttribute("stroke-dasharray", dash.join(" "));
          line.setAttribute("opacity", idx === 0 ? "0.95" : "0.65");
          svgHints.appendChild(line);
        });
      });
    }
  }

  function solveAffine(srcPts, dstPts) {
    // Returns [a, b, c, d, e, f] such that:
    // dstX = a * srcX + c * srcY + e
    // dstY = b * srcX + d * srcY + f   (Canvas 2D setTransform convention!)
    const [[x0, y0], [x1, y1], [x2, y2]] = srcPts;
    const [[u0, v0], [u1, v1], [u2, v2]] = dstPts;
    const det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    if (Math.abs(det) < 1e-8) return [1, 0, 0, 1, 0, 0];
    const a = ((u1 - u0) * (y2 - y0) - (u2 - u0) * (y1 - y0)) / det;
    const c = ((x1 - x0) * (u2 - u0) - (x2 - x0) * (u1 - u0)) / det;
    const e = u0 - a * x0 - c * y0;
    const b = ((v1 - v0) * (y2 - y0) - (v2 - v0) * (y1 - y0)) / det;
    const d = ((x1 - x0) * (v2 - v0) - (x2 - x0) * (v1 - v0)) / det;
    const f = v0 - b * x0 - d * y0;
    return [a, b, c, d, e, f];
  }

  function projectPtToLine2D(px, py, a, b) {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len = Math.hypot(dx, dy);
    if (len < 1e-9) return [a[0], a[1], 0, 0, 1];
    const ux = dx / len;
    const uy = dy / len;
    const nx = -uy;
    const ny = ux;
    const rx = px - a[0];
    const ry = py - a[1];
    const along = rx * ux + ry * uy;
    const sdist = rx * nx + ry * ny;
    return [a[0] + along * ux, a[1] + along * uy, sdist, nx, ny];
  }

  function renderSimulatorCanvas3D(ctx, W, H, d, img) {
    const gSteps = getGuideSteps(d);
    const gStates = getGuideStates(d);
    const n = d.grid_size;
    const subgrid = d.subgrid || 1;
    const simN = n * subgrid;
    const scale2x = 2 * simN / n;
    const imgUnit2x = img.width / (2 * simN);

    const preState = gStates[state.simStep];
    const hasNext = state.simStep < gSteps.length && state.simStep + 1 < gStates.length;
    const step = hasNext ? gSteps[state.simStep] : null;
    const postState = hasNext ? gStates[state.simStep + 1] : preState;
    const stepVis = step ? stepVisuals(step) : null;
    const step0 = gStates[0];

    const isAction = step && !["precrease", "turn_over"].includes(step.fold_type);
    const t = isAction ? state.progress3d : 0.0;
    const s = 0.5 * (1 - Math.cos(Math.PI * t));
    const sinT = Math.sin(Math.PI * t);

    const movingSet = new Set(isAction && step.moved_tri_ids ? step.moved_tri_ids : []);
    // Classify stationary layers sitting above vs below moving flap in postState
    const triPosKey = (ts) =>
      ts && Array.isArray(ts.pos_4x)
        ? `${ts.pos_4x[0]},${ts.pos_4x[1]}`
        : `${ts.verts_2x[0][0] + ts.verts_2x[1][0] + ts.verts_2x[2][0]},${ts.verts_2x[0][1] + ts.verts_2x[1][1] + ts.verts_2x[2][1]}`;
    const postByPos = new Map();
    postState.forEach((ts) => {
      const k = triPosKey(ts);
      if (!postByPos.has(k)) postByPos.set(k, []);
      postByPos.get(k).push(ts);
    });
    const aboveDirect = new Set();
    movingSet.forEach((tid) => {
      const mts = postState[tid];
      const list = postByPos.get(triPosKey(mts)) || [];
      list.forEach((o) => {
        if (!movingSet.has(o.tri_id) && o.z > mts.z) aboveDirect.add(o.tri_id);
      });
    });
    const aboveLayers = new Set();
    aboveDirect.forEach((tid) => aboveLayers.add(`${preState[tid].z},${postState[tid].z}`));
    const aboveStat = new Set();
    preState.forEach((ts) => {
      if (!movingSet.has(ts.tri_id) && aboveLayers.has(`${ts.z},${postState[ts.tri_id].z}`)) {
        aboveStat.add(ts.tri_id);
      }
    });

    let maxZ = 1;
    preState.forEach((ts) => { if (ts.z > maxZ) maxZ = ts.z; });
    postState.forEach((ts) => { if (ts.z > maxZ) maxZ = ts.z; });
    const explodeScale = step && ["weave_tuck", "pocket_tuck", "inside_reverse"].includes(step.fold_type) ? 0.24 : 0.14;
    const layerStep = 0.032 + (explodeScale * sinT) / Math.max(1, Math.min(maxZ, 4));

    // Primary hinge line for hinged folds
    let hinge = null;
    if (isAction && step.crease_line && ["weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"].includes(step.fold_type)) {
      const cl = step.crease_line;
      if (Math.hypot(cl[1][0] - cl[0][0], cl[1][1] - cl[0][1]) > 1e-4) {
        hinge = [cl[0], cl[1]];
      }
    }
    const isHinged = hinge !== null;
    const foldsUnder = isHinged && !step.valley && step.fold_type !== "inside_reverse";

    let maxReach = 0;
    if (isHinged) {
      movingSet.forEach((tid) => {
        preState[tid].verts_2x.forEach(([vx, vy]) => {
          const [, , sd] = projectPtToLine2D(vx / scale2x, vy / scale2x, hinge[0], hinge[1]);
          if (Math.abs(sd) > maxReach) maxReach = Math.abs(sd);
        });
      });
    }
    const archZScale = maxReach > 1.8 ? 0.62 : 0.78;
    const baseHover = foldsUnder ? 0.28 + maxReach * archZScale * sinT * 0.68 : 0.08;

    // Identify stationary layers sharing a vertex on the hinge with movingSet (must stay attached!)
    const hingeAttachedZ = new Set();
    if (isHinged) {
      const movHingeKeys = new Set();
      movingSet.forEach((tid) => {
        preState[tid].verts_2x.forEach(([vx, vy]) => {
          const [, , sd] = projectPtToLine2D(vx / scale2x, vy / scale2x, hinge[0], hinge[1]);
          if (Math.abs(sd) < 0.05) movHingeKeys.add(`${vx},${vy},${preState[tid].z}`);
        });
      });
      preState.forEach((ts) => {
        if (movingSet.has(ts.tri_id)) return;
        for (const [vx, vy] of ts.verts_2x) {
          if (movHingeKeys.has(`${vx},${vy},${ts.z}`)) {
            hingeAttachedZ.add(ts.z);
            break;
          }
        }
      });
    }

    const nonAttachedBelow = new Set();
    const nonAttachedAbove = new Set();
    if (isHinged && step && ["weave_tuck", "pocket_tuck", "inside_reverse"].includes(step.fold_type)) {
      preState.forEach((ts) => {
        if (movingSet.has(ts.tri_id) || hingeAttachedZ.has(ts.z)) return;
        if (foldsUnder) nonAttachedBelow.add(ts.tri_id);
        else if (aboveStat.has(ts.tri_id)) nonAttachedAbove.add(ts.tri_id);
      });
    }

    const peelTargets = foldsUnder ? nonAttachedBelow : nonAttachedAbove;
    let peelMaxDist = 1.0;
    if (peelTargets.size > 0 && isHinged) {
      peelTargets.forEach((tid) => {
        preState[tid].verts_2x.forEach(([vx, vy]) => {
          const [, , sd] = projectPtToLine2D(vx / scale2x, vy / scale2x, hinge[0], hinge[1]);
          if (Math.abs(sd) > peelMaxDist) peelMaxDist = Math.abs(sd);
        });
      });
    }
    const peelAmp =
      peelTargets.size > 0
        ? (step.fold_type === "weave_tuck" ? 0.58 : 0.62) * sinT
        : 0.0;

    // Build 3D triangles
    const tris3d = [];
    const allPts = [];
    preState.forEach((tsPre) => {
      const tid = tsPre.tri_id;
      const tsPost = postState[tid];
      const isMov = movingSet.has(tid);
      const vPre = tsPre.verts_2x.map(([vx, vy]) => [vx / scale2x, vy / scale2x]);
      const vPost = tsPost.verts_2x.map(([vx, vy]) => [vx / scale2x, vy / scale2x]);
      const preWindingZ =
        (vPre[1][0] - vPre[0][0]) * (vPre[2][1] - vPre[0][1]) -
        (vPre[2][0] - vPre[0][0]) * (vPre[1][1] - vPre[0][1]);

      const pts3 = [];
      let zSort = tsPre.z;
      if (isHinged) {
        if (isMov) {
          const zHinge = baseHover + tsPre.z * layerStep;
          const theta = Math.PI * t;
          const cosTh = Math.cos(theta);
          const sinTh = Math.sin(theta);
          const zDir = foldsUnder ? -1 : 1;
          const layerNOffBase = (tsPre.z - maxZ * 0.5) * 0.014 * sinTh;
          vPre.forEach(([px, py]) => {
            const [fx, fy, sd, nx, ny] = projectPtToLine2D(px, py, hinge[0], hinge[1]);
            const signD = sd >= 0 ? 1 : -1;
            const loff = layerNOffBase * Math.min(1.0, Math.abs(sd) * 2.0);
            const x3 = fx + sd * cosTh * nx + loff * (-zDir * signD * sinTh) * nx;
            const y3 = fy + sd * cosTh * ny + loff * (-zDir * signD * sinTh) * ny;
            const z3 = Math.max(0.03, zHinge + zDir * Math.abs(sd) * sinTh * archZScale + loff * cosTh);
            pts3.push([x3, y3, z3]);
          });
          zSort = tsPre.z;
        } else {
          const zBase = baseHover + tsPre.z * layerStep;
          vPre.forEach(([px, py]) => {
            let z3 = zBase;
            if (nonAttachedAbove.has(tid) && peelAmp > 0) {
              const [, , sd] = projectPtToLine2D(px, py, hinge[0], hinge[1]);
              const mf = Math.max(0.18, 1 - 0.72 * (Math.abs(sd) / peelMaxDist));
              z3 += peelAmp * mf;
            } else if (nonAttachedBelow.has(tid) && peelAmp > 0) {
              const [, , sd] = projectPtToLine2D(px, py, hinge[0], hinge[1]);
              const mf = Math.max(0.25, 1 - 0.65 * (Math.abs(sd) / peelMaxDist));
              const rankDrop = 1.0 + 0.35 * Math.max(0, maxZ - tsPost.z) / Math.max(1, maxZ);
              z3 = Math.max(0.04, z3 - peelAmp * mf * rankDrop);
            }
            pts3.push([px, py, z3]);
          });
          zSort = tsPre.z + (nonAttachedAbove.has(tid) ? 1.2 : nonAttachedBelow.has(tid) ? -1.2 : 0);
        }
      } else {
        const zEff = (1 - s) * tsPre.z + s * tsPost.z;
        const zBase = baseHover + zEff * layerStep;
        const archDir = step && step.fold_type === "sink" ? -1 : 1;
        for (let k = 0; k < 3; k++) {
          const [px0, py0] = vPre[k];
          const [px1, py1] = vPost[k];
          let x3 = (1 - s) * px0 + s * px1;
          let y3 = (1 - s) * py0 + s * py1;
          const disp = Math.hypot(px1 - px0, py1 - py0);
          let ridgeH = archDir * 0.36 * disp * sinT;
          if (step && step.fold_type === "twist" && disp > 0.05) ridgeH += 0.14 * sinT;
          if (disp > 0.15 && maxZ > 1) {
            const off = (tsPre.z - maxZ * 0.5) * 0.016 * sinT;
            x3 += ((px1 - px0) / disp) * off;
            y3 += ((py1 - py0) / disp) * off;
          }
          pts3.push([x3, y3, Math.max(0.03, zBase + ridgeH)]);
        }
        zSort = zEff;
      }

      if (state.flipBack) {
        // Flip view horizontally & vertically across Z for reverse inspection
        pts3.forEach((p) => { p[0] = n - p[0]; });
      }
      pts3.forEach((p) => allPts.push(p));
      tris3d.push({
        tri_id: tid,
        pts3,
        pre_nz: state.flipBack ? -tsPre.nz : tsPre.nz,
        pre_winding_z: state.flipBack ? -preWindingZ : preWindingZ,
        isMov,
        zSort,
      });
    });

    // Fit perspective camera around occupied mesh
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, maxZPt = 0.2;
    allPts.forEach(([x, y, z]) => {
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      if (z > maxZPt) maxZPt = z;
    });
    const target = [0.5 * (minX + maxX), 0.5 * (minY + maxY), 0.35 * maxZPt];
    const span = Math.max(maxX - minX, maxY - minY, 3.6);
    const dist = span * 2.25;
    const az = (state.camAz * Math.PI) / 180;
    const el = (state.camEl * Math.PI) / 180;
    const camPos = [
      target[0] + dist * Math.cos(el) * Math.sin(az),
      target[1] + dist * Math.cos(el) * Math.cos(az),
      target[2] + dist * Math.sin(el),
    ];
    const norm3 = (v) => {
      const m = Math.hypot(v[0], v[1], v[2]) || 1;
      return [v[0] / m, v[1] / m, v[2] / m];
    };
    const cross3 = (a, b) => [
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0],
    ];
    const dot3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const sub3 = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];

    const fwd = norm3(sub3(target, camPos));
    const right = norm3(cross3([0, 0, 1], fwd));
    const up = norm3(cross3(fwd, right));
    const focal = W * 1.18;
    const cx = W * 0.5;
    const cy = H * 0.54;
    const proj = (p) => {
      const rel = sub3(p, camPos);
      const dep = Math.max(0.15, dot3(rel, fwd));
      const u = dot3(rel, right);
      const v = dot3(rel, up);
      return [cx + (u / dep) * focal, cy - (v / dep) * focal, dep];
    };

    // Background + perspective tabletop grid
    ctx.fillStyle = "#F8FAFC";
    ctx.fillRect(0, 0, W, H);
    const tQuad = [proj([0, 0, 0]), proj([n, 0, 0]), proj([n, n, 0]), proj([0, n, 0])];
    ctx.beginPath();
    ctx.moveTo(tQuad[0][0], tQuad[0][1]);
    for (let k = 1; k < 4; k++) ctx.lineTo(tQuad[k][0], tQuad[k][1]);
    ctx.closePath();
    ctx.fillStyle = "#F1F5F9";
    ctx.fill();
    for (let k = 0; k <= n; k++) {
      const isB = k === 0 || k === n;
      ctx.strokeStyle = isB ? "#BAC6D6" : "#DCE4EE";
      ctx.lineWidth = isB ? 1.8 : 1;
      const a = proj([k, 0, 0]), b = proj([k, n, 0]);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
      const c = proj([0, k, 0]), dd = proj([n, k, 0]);
      ctx.beginPath(); ctx.moveTo(c[0], c[1]); ctx.lineTo(dd[0], dd[1]); ctx.stroke();
    }

    // Cast drop shadows on tabletop Z=0
    ctx.fillStyle = "rgba(15, 23, 42, 0.08)";
    tris3d.forEach((tri) => {
      const sp = tri.pts3.map((p) => proj([p[0] + 0.16 * p[2], p[1] + 0.22 * p[2], 0]));
      ctx.beginPath();
      ctx.moveTo(sp[0][0], sp[0][1]);
      ctx.lineTo(sp[1][0], sp[1][1]);
      ctx.lineTo(sp[2][0], sp[2][1]);
      ctx.closePath();
      ctx.fill();
    });

    // Painter's sort back-to-front
    const lightDir = norm3([-0.42, -0.48, 0.77]);
    const sorted = tris3d.map((tri) => {
      const s0 = proj(tri.pts3[0]);
      const s1 = proj(tri.pts3[1]);
      const s2 = proj(tri.pts3[2]);
      const cent = [
        (tri.pts3[0][0] + tri.pts3[1][0] + tri.pts3[2][0]) / 3,
        (tri.pts3[0][1] + tri.pts3[1][1] + tri.pts3[2][1]) / 3,
        (tri.pts3[0][2] + tri.pts3[1][2] + tri.pts3[2][2]) / 3,
      ];
      return { tri, s0, s1, s2, cent, dep: dot3(sub3(cent, camPos), fwd) };
    });
    sorted.sort((a, b) => (b.dep !== a.dep ? b.dep - a.dep : a.tri.zSort - b.tri.zSort));

    sorted.forEach(({ tri, s0, s1, s2, cent }) => {
      const area2 = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1]);
      if (Math.abs(area2) < 0.4) return;
      const normal = norm3(cross3(sub3(tri.pts3[1], tri.pts3[0]), sub3(tri.pts3[2], tri.pts3[0])));
      const viewV = norm3(sub3(camPos, cent));
      const ndotv = dot3(normal, viewV);
      const sideAAlongN = tri.pre_winding_z * tri.pre_nz > 0;
      const sideAVis = sideAAlongN ? ndotv > 0 : ndotv < 0;
      const orientN = ndotv >= 0 ? normal : [-normal[0], -normal[1], -normal[2]];
      const diff = Math.max(0, dot3(orientN, lightDir));
      const shade = 0.72 + 0.30 * diff;

      const dstTri = [[s0[0], s0[1]], [s1[0], s1[1]], [s2[0], s2[1]]];
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(dstTri[0][0], dstTri[0][1]);
      ctx.lineTo(dstTri[1][0], dstTri[1][1]);
      ctx.lineTo(dstTri[2][0], dstTri[2][1]);
      ctx.closePath();
      ctx.clip();

      if (sideAVis) {
        const srcTri = step0[tri.tri_id].verts_2x.map(([ux, uy]) => [ux * imgUnit2x, uy * imgUnit2x]);
        const [ta, tb, tc, td, te, tf] = solveAffine(srcTri, dstTri);
        ctx.setTransform(ta, tb, tc, td, te, tf);
        ctx.drawImage(img, 0, 0);
        if (shade < 0.98) {
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.fillStyle = `rgba(15, 23, 42, ${((1 - shade) * 0.75).toFixed(3)})`;
          ctx.fill();
        }
      } else {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        const r = Math.min(255, Math.round(242 * shade));
        const g = Math.min(255, Math.round(246 * shade));
        const b = Math.min(255, Math.round(251 * shade));
        ctx.fillStyle = `rgb(${r},${g},${b})`;
        ctx.fill();
      }
      if (tri.isMov && stepVis && !state.flipBack) {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.fillStyle = stepVis.tint;
        ctx.fill();
      }
      ctx.restore();
    });

    // Header badge
    ctx.save();
    ctx.font = "600 13px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#0F172A";
    const stepTag = step ? `STEP ${step.step_index} (${stepVis.tag})` : `SOLVED (${d.target_size}×${d.target_size})`;
    ctx.fillText(`3D PERSPECTIVE • ${stepTag} • ${Math.round(t * 100)}%`, 20, 26);
    ctx.restore();
  }

  function renderSimulatorCanvas() {
    const ctx = simCanvas.getContext("2d");
    const W = simCanvas.width;
    const H = simCanvas.height;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const d = state.design;
    const img = state.unfoldedCleanImg;
    if (!d || !img) return;

    if (state.view3d) {
      renderSimulatorCanvas3D(ctx, W, H, d, img);
      return;
    }

    const pad = 44;
    const boardPx = W - 2 * pad;
    const n = d.grid_size;
    const simN = n * (d.subgrid || 1);
    const unit2x = boardPx / (2 * simN);
    const imgUnit2x = img.width / (2 * simN);

    // Background reference grid
    ctx.fillStyle = "#F8FAFC";
    ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = "#E2E8F0";
    ctx.lineWidth = 1;
    for (let k = 0; k <= n; k++) {
      const p = pad + (k * boardPx) / n;
      ctx.beginPath();
      ctx.moveTo(p, pad);
      ctx.lineTo(p, pad + boardPx);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(pad, p);
      ctx.lineTo(pad + boardPx, p);
      ctx.stroke();
    }

    const gSteps = getGuideSteps(d);
    const gStates = getGuideStates(d);
    const stepStates = gStates[state.simStep];
    const step0 = gStates[0];

    // Sort triangles from back-to-front relative to viewer
    // Normal view (Front): draw z ascending (0 -> max), top is highest z, Side A visible when nz == +1
    // Flipped view (Reverse): mirror X across sheet center (2*n - x) and draw z descending (max -> 0), Side A visible when nz == -1!
    const ordered = [...stepStates].sort((a, b) => (state.flipBack ? b.z - a.z : a.z - b.z));

    const mapVertCanvas = ([vx, vy]) => {
      const mx = state.flipBack ? 2 * simN - vx : vx;
      return [pad + mx * unit2x, pad + vy * unit2x];
    };

    const nextStep = state.simStep < gSteps.length ? gSteps[state.simStep] : null;
    const nextVis = nextStep ? stepVisuals(nextStep) : null;
    const hideMovingTint = nextStep && (nextStep.fold_type === "precrease" || nextStep.fold_type === "turn_over");
    const movingSet = new Set(nextStep && !hideMovingTint ? nextStep.moved_tri_ids : []);

    ordered.forEach((ts) => {
      const dstTri = ts.verts_2x.map(mapVertCanvas);
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(dstTri[0][0], dstTri[0][1]);
      ctx.lineTo(dstTri[1][0], dstTri[1][1]);
      ctx.lineTo(dstTri[2][0], dstTri[2][1]);
      ctx.closePath();
      ctx.clip();

      const sideAUp = state.flipBack ? ts.nz === -1 : ts.nz === 1;
      if (sideAUp) {
        const srcTri = step0[ts.tri_id].verts_2x.map(([ux, uy]) => [ux * imgUnit2x, uy * imgUnit2x]);
        const [ta, tb, tc, td, te, tf] = solveAffine(srcTri, dstTri);
        ctx.setTransform(ta, tb, tc, td, te, tf);
        ctx.drawImage(img, 0, 0);
      } else {
        // Reverse unprinted alignment-grid side of the paper
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.fillStyle = "#F1F5F9";
        ctx.fill();
      }
      ctx.restore();

      // Subtle paper facet outline & grid feel
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(dstTri[0][0], dstTri[0][1]);
      ctx.lineTo(dstTri[1][0], dstTri[1][1]);
      ctx.strokeStyle = "rgba(71, 85, 105, 0.28)";
      ctx.lineWidth = 1;
      ctx.stroke();

      if (movingSet.has(ts.tri_id) && !state.flipBack && nextVis) {
        ctx.beginPath();
        ctx.moveTo(dstTri[0][0], dstTri[0][1]);
        ctx.lineTo(dstTri[1][0], dstTri[1][1]);
        ctx.lineTo(dstTri[2][0], dstTri[2][1]);
        ctx.closePath();
        ctx.fillStyle = nextVis.tint;
        ctx.fill();
      }
      ctx.restore();
    });

    // Draw active crease line(s) or turn-over flip icon when viewing Front before a fold
    if (nextStep && nextVis && !state.flipBack) {
      if (nextStep.fold_type === "turn_over") {
        let minX = Infinity;
        let minY = Infinity;
        let maxX = -Infinity;
        let maxY = -Infinity;
        stepStates.forEach((ts) => {
          ts.verts_2x.forEach((pt) => {
            const [cxPt, cyPt] = mapVertCanvas(pt);
            if (cxPt < minX) minX = cxPt;
            if (cyPt < minY) minY = cyPt;
            if (cxPt > maxX) maxX = cxPt;
            if (cyPt > maxY) maxY = cyPt;
          });
        });
        const fCx = (minX + maxX) / 2;
        const fCy = (minY + maxY) / 2;
        const rad = Math.max(24, Math.min(maxX - minX, maxY - minY) * 0.28);
        const axY = fCy + rad * 0.25;
        ctx.save();
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        // Horizontal axis tick
        ctx.beginPath();
        ctx.moveTo(fCx - rad * 0.72, axY);
        ctx.lineTo(fCx + rad * 0.72, axY);
        ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
        ctx.lineWidth = 6;
        ctx.stroke();
        ctx.strokeStyle = "#FFFFFF";
        ctx.lineWidth = 2.5;
        ctx.stroke();
        // Semicircular flip arc
        const startAng = (-162 * Math.PI) / 180;
        const endAng = (-18 * Math.PI) / 180;
        ctx.beginPath();
        ctx.arc(fCx, fCy, rad, startAng, endAng, false);
        ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
        ctx.lineWidth = 8.5;
        ctx.stroke();
        ctx.strokeStyle = "#FFFFFF";
        ctx.lineWidth = 4;
        ctx.stroke();
        // Arrowhead
        const ex = fCx + rad * Math.cos(endAng);
        const ey = fCy + rad * Math.sin(endAng);
        const tanA = endAng + Math.PI / 2;
        const hl = 15;
        const tipX = ex + hl * 0.4 * Math.cos(tanA);
        const tipY = ey + hl * 0.4 * Math.sin(tanA);
        ctx.beginPath();
        ctx.moveTo(tipX, tipY);
        ctx.lineTo(tipX - hl * Math.cos(tanA - 0.56), tipY - hl * Math.sin(tanA - 0.56));
        ctx.lineTo(tipX - hl * Math.cos(tanA + 0.56), tipY - hl * Math.sin(tanA + 0.56));
        ctx.closePath();
        ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
        ctx.lineWidth = 4;
        ctx.stroke();
        ctx.fillStyle = "#FFFFFF";
        ctx.fill();
        ctx.restore();
      } else {
        const segs =
          nextStep.crease_segments && nextStep.crease_segments.length > 0
            ? nextStep.crease_segments.map((s) => ({ p0: s[0], p1: s[1], pol: s[2] }))
            : [{ p0: nextStep.crease_line[0], p1: nextStep.crease_line[1], pol: nextStep.valley ? "V" : "M" }];
        const isMvColored = ["cp_collapse", "precrease", "weave_tuck", "miter_squash"].includes(nextStep.fold_type);

        segs.forEach((seg, sIdx) => {
          const x0 = pad + (seg.p0[0] * boardPx) / n;
          const y0 = pad + (seg.p0[1] * boardPx) / n;
          const x1 = pad + (seg.p1[0] * boardPx) / n;
          const y1 = pad + (seg.p1[1] * boardPx) / n;
          const dash =
            nextStep.crease_segments && nextStep.crease_segments.length > 0
              ? seg.pol === "V"
                ? [12, 7]
                : [14, 6, 3, 6]
              : nextVis.dash;

          ctx.save();
          ctx.strokeStyle =
            isMvColored && nextStep.crease_segments && nextStep.crease_segments.length > 0
              ? seg.pol === "V"
                ? "#1D4ED8"
                : "#BE123C"
              : nextVis.stroke;
          ctx.lineWidth = sIdx === 0 ? 3.5 : 2.8;
          ctx.setLineDash(dash);
          ctx.beginPath();
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.stroke();
          ctx.restore();
        });
      }
    }

    // Badge in top-left of canvas
    ctx.save();
    ctx.font = "600 13px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#334155";
    const viewLabel = state.flipBack ? "REVERSE VIEW (FLIPPED)" : "FRONT VIEW";
    const stepLabel =
      state.simStep === gSteps.length
        ? `SOLVED (${d.target_size}×${d.target_size}) • ${viewLabel}`
        : `STEP ${state.simStep} OF ${gSteps.length} • ${viewLabel}`;
    ctx.fillText(stepLabel, pad, 26);
    ctx.restore();
  }

  function buildStepList() {
    const d = state.design;
    if (!d) return;
    const gSteps = getGuideSteps(d);
    rangeSimStep.max = String(gSteps.length);
    rangeSimStep.value = String(state.simStep);
    stepListEl.innerHTML = "";

    gSteps.forEach((st, idx) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "step-item" + (state.simStep === idx ? " active" : "");
      const sv = stepVisuals(st);
      item.innerHTML = `
        <span class="step-badge ${sv.cls}">STEP ${st.step_index} • ${sv.tag}</span>
        <span class="step-desc">${st.description}</span>
      `;
      item.addEventListener("click", () => {
        stopPlayback();
        state.simStep = idx;
        syncStepSelection();
      });
      stepListEl.appendChild(item);
    });

    // Final solved item
    const doneBtn = document.createElement("button");
    doneBtn.type = "button";
    doneBtn.className = "step-item" + (state.simStep === gSteps.length ? " active" : "");
    doneBtn.innerHTML = `
      <span class="step-badge done">COMPLETED ${d.target_size}×${d.target_size} SQUARE</span>
      <span class="step-desc">Picture reassembled on Front; solid dark squares on Reverse!</span>
    `;
    doneBtn.addEventListener("click", () => {
      stopPlayback();
      state.simStep = gSteps.length;
      syncStepSelection();
    });
    stepListEl.appendChild(doneBtn);
  }

  function syncStepSelection() {
    rangeSimStep.value = String(state.simStep);
    const items = stepListEl.querySelectorAll(".step-item");
    items.forEach((el, idx) => {
      el.classList.toggle("active", idx === state.simStep);
    });
    renderSimulatorCanvas();
  }

  function updateFlipButtonLabel() {
    btnFlipSide.textContent = state.flipBack ? "View: Reverse Side ↺" : "View: Front Side ↻";
  }

  function stopPlayback() {
    if (state.playTimer) {
      clearInterval(state.playTimer);
      state.playTimer = null;
    }
    btnStepPlay.textContent = "Play Folds";
  }

  function togglePlayback() {
    if (!state.design) return;
    const gLen = getGuideSteps(state.design).length;
    if (state.playTimer) {
      stopPlayback();
      return;
    }
    if (state.simStep >= gLen) {
      state.simStep = 0;
      syncStepSelection();
    }
    btnStepPlay.textContent = "Pause";
    state.playTimer = setInterval(() => {
      if (!state.design) {
        stopPlayback();
        return;
      }
      const total = getGuideSteps(state.design).length;
      if (state.simStep >= total) {
        stopPlayback();
        return;
      }
      state.simStep += 1;
      syncStepSelection();
      if (state.simStep >= total) {
        stopPlayback();
      }
    }, 950);
  }

  // Event Listeners
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.difficulty = btn.dataset.difficulty;
      diffNote.textContent = DIFFICULTY_NOTES[state.difficulty] || "";
      if (state.difficulty === "easy") {
        chkDiagonal.checked = false;
      } else {
        chkDiagonal.checked = true;
      }
      chkAdvanced.checked = ["hard", "expert", "master"].includes(state.difficulty);
      chkHalfGrid.checked = state.difficulty === "master";
      generatePuzzle();
    });
  });

  document.querySelectorAll(".tab-btn").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".view-panel").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      document.getElementById(tab.dataset.panel).classList.add("active");
      if (tab.dataset.panel === "panel-simulator") {
        renderSimulatorCanvas();
      }
    });
  });

  document.querySelectorAll(".swatch-btn").forEach((sw) => {
    sw.addEventListener("click", () => {
      document.querySelectorAll(".swatch-btn").forEach((b) => b.classList.remove("active"));
      sw.classList.add("active");
      state.backColor = sw.dataset.color;
      inputBackColor.value = state.backColor;
      generatePuzzle();
    });
  });

  inputBackColor.addEventListener("change", () => {
    document.querySelectorAll(".swatch-btn").forEach((b) => b.classList.remove("active"));
    state.backColor = inputBackColor.value;
    generatePuzzle();
  });

  rangeInches.addEventListener("input", () => {
    lblInches.textContent = `${Number(rangeInches.value).toFixed(1)}"`;
  });
  rangeInches.addEventListener("change", () => generatePuzzle());

  selectGrid.addEventListener("change", () => generatePuzzle());
  selectPaper.addEventListener("change", () => generatePuzzle());
  chkDiagonal.addEventListener("change", () => generatePuzzle());
  chkAdvanced.addEventListener("change", () => generatePuzzle());
  chkHalfGrid.addEventListener("change", () => generatePuzzle());
  chkDuplex.addEventListener("change", () => generatePuzzle());
  chkSolution.addEventListener("change", () => generatePuzzle());

  btnShuffle.addEventListener("click", () => {
    inputSeed.value = String(Math.floor(1000 + Math.random() * 99000));
    generatePuzzle();
  });

  btnGenerate.addEventListener("click", () => generatePuzzle());
  btnPrint.addEventListener("click", () => window.print());

  chkHintClues.addEventListener("change", renderHintOverlay);
  chkHintAll.addEventListener("change", renderHintOverlay);

  fileInput.addEventListener("change", (e) => {
    if (e.target.files && e.target.files[0]) {
      handleUploadedFile(e.target.files[0]);
    }
  });

  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleUploadedFile(e.dataTransfer.files[0]);
    }
  });

  btnStepPrev.addEventListener("click", () => {
    stopPlayback();
    if (state.simStep > 0) {
      state.simStep -= 1;
      syncStepSelection();
    }
  });
  btnStepNext.addEventListener("click", () => {
    stopPlayback();
    if (state.design && state.simStep < getGuideSteps(state.design).length) {
      state.simStep += 1;
      syncStepSelection();
    }
  });
  btnStepPlay.addEventListener("click", togglePlayback);
  rangeSimStep.addEventListener("input", () => {
    stopPlayback();
    state.simStep = Number(rangeSimStep.value);
    syncStepSelection();
  });
  btnFlipSide.addEventListener("click", () => {
    state.flipBack = !state.flipBack;
    updateFlipButtonLabel();
    renderSimulatorCanvas();
  });

  if (btnView3d) {
    btnView3d.addEventListener("click", () => {
      state.view3d = !state.view3d;
      btnView3d.classList.toggle("btn-active-3d", state.view3d);
      btnView3d.textContent = state.view3d ? "3D View: On" : "3D View";
      simCanvas.classList.toggle("mode-3d", state.view3d);
      if (sim3dBar) sim3dBar.hidden = !state.view3d;
      renderSimulatorCanvas();
    });
  }
  if (range3dProgress) {
    range3dProgress.addEventListener("input", () => {
      const pct = Number(range3dProgress.value);
      state.progress3d = pct / 100;
      if (lbl3dProgress) lbl3dProgress.textContent = `${pct}%`;
      renderSimulatorCanvas();
    });
  }
  if (btnReset3dCam) {
    btnReset3dCam.addEventListener("click", () => {
      state.camAz = -28;
      state.camEl = 36;
      state.progress3d = 0.38;
      if (range3dProgress) range3dProgress.value = "38";
      if (lbl3dProgress) lbl3dProgress.textContent = "38%";
      renderSimulatorCanvas();
    });
  }
  simCanvas.addEventListener("pointerdown", (e) => {
    if (!state.view3d) return;
    state.dragging3d = true;
    state.dragStartX = e.clientX;
    state.dragStartY = e.clientY;
    if (simCanvas.setPointerCapture) simCanvas.setPointerCapture(e.pointerId);
  });
  simCanvas.addEventListener("pointermove", (e) => {
    if (!state.view3d || !state.dragging3d) return;
    const dx = e.clientX - state.dragStartX;
    const dy = e.clientY - state.dragStartY;
    state.dragStartX = e.clientX;
    state.dragStartY = e.clientY;
    state.camAz = Math.max(-175, Math.min(175, state.camAz - dx * 0.45));
    state.camEl = Math.max(12, Math.min(82, state.camEl + dy * 0.35));
    renderSimulatorCanvas();
  });
  const endDrag3d = () => {
    state.dragging3d = false;
  };
  simCanvas.addEventListener("pointerup", endDrag3d);
  simCanvas.addEventListener("pointercancel", endDrag3d);

  function switchEngineMode(nextMode) {
    if (nextMode === "server" && !state.serverAvailable) return;
    if (state.engineMode === nextMode) return;
    if (state.busy && state.engineMode === "wasm") {
      state.activeGenToken += 1;
      terminateWasmWorker("Switched generation engine.");
      state.busy = false;
      btnGenerate.disabled = false;
      btnGenerate.textContent = "Regenerate Puzzle";
      if (btnCancelGen) btnCancelGen.hidden = true;
    } else if (state.busy) {
      return;
    }
    state.engineMode = nextMode;
    writeStoredEngine(nextMode);
    updateRuntimeUi();
    showError("");
    showStatus("");
    generatePuzzle();
  }

  if (btnModeServer) {
    btnModeServer.addEventListener("click", () => switchEngineMode("server"));
  }
  if (btnModeWasm) {
    btnModeWasm.addEventListener("click", () => switchEngineMode("wasm"));
  }
  if (btnCancelGen) {
    btnCancelGen.addEventListener("click", () => {
      if (!state.busy) return;
      state.activeGenToken += 1;
      terminateWasmWorker("Cancelled by user.");
      state.busy = false;
      btnGenerate.disabled = false;
      btnGenerate.textContent = "Regenerate Puzzle";
      btnCancelGen.hidden = true;
      showStatus("Generation cancelled. Browser WASM engine reset.");
    });
  }

  [btnDownloadPdf, btnDlSquarePng, btnDlSheetPng, btnDlBackPng, btnDlSolPng].forEach((btn) => {
    if (btn) btn.addEventListener("click", handleWasmDownloadClick);
  });

  window.addEventListener("beforeunload", () => {
    revokeActiveBlobUrls();
  });

  // Boot
  initSamplesAndEngine().then(() => generatePuzzle());
})();
