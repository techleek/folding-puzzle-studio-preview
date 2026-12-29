(() => {
  const DIFFICULTY_NOTES = {
    easy: "4–5 orthogonal horizontal & vertical folds. Clean rectangular picture islands.",
    medium: "5–8 folds mixing orthogonal pleats with 45° diagonal corner folds and rotated islands.",
    hard: "5–8 folds introducing partial-flap lifts, open-pocket tucks, or inside-reverse folds.",
    expert: "4–10 folds or 1-step interlocked CP collapses combining pocket tucks, inside-reverse, squash/swivel/waterbomb/sink collapses, and interlocked CSP crease patterns.",
    master: "4–10 folds or 1-step interlocked CP collapses with half-grid (0.5×) creases between grid lines, compound collapses, and cyclic pinwheel CP solves.",
  };

  function getGuideSteps(d) {
    return d && d.guide_steps && d.guide_steps.length > 0 ? d.guide_steps : d ? d.steps : [];
  }

  function getGuideStates(d) {
    return d && d.guide_states && d.guide_states.length > 0 ? d.guide_states : d ? d.states_by_step : [];
  }

  // Unstaged and staged coupled pleats both use the continuous pose-chain
  // solver (bridged when start and end poses are disconnected), so Studio 3D
  // always exposes the full fold slider.
  function compareCollapsePoses(_step) {
    return false;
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
        dash: st.valley ? [12, 7] : [14, 6, 3, 6],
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
    if (st.fold_type === "rotate") {
      const cp = st.compound_params || {};
      const rotDeg = Number(cp.rot_deg || 0);
      let tag = "ROTATE";
      if (rotDeg === 180) tag = "ROTATE 180°";
      else if (rotDeg === 90) tag = "ROTATE 90° CW";
      else if (rotDeg === -90) tag = "ROTATE 90° CCW";
      return {
        cls: "rotate",
        tag,
        stroke: "#334155",
        tint: "rgba(51, 65, 85, 0.0)",
        dash: [],
      };
    }
    if (st.fold_type === "cp_collapse") {
      const isCyc = Boolean(st.compound_params && st.compound_params.is_cyclic);
      return {
        cls: "cp_collapse",
        tag: st.compound_params?.swivel_sides ? "SWIVEL & CLOSE" :
          isCyc ? "CYCLIC CP" : "CP COLLAPSE",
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
        dash: st.valley ? [12, 7] : [14, 6, 3, 6],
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

  const HEAVY_MESH_TRI_LIMIT = 384;
  const _IMG_DOWNSAMPLE_CACHE = new WeakMap();

  function parseGridSelectionValue(rawValue) {
    const parts = String(rawValue || "8,4").split(",").map(Number);
    if (parts.length === 4) {
      return { gridW: parts[0], gridH: parts[1], targetW: parts[2], targetH: parts[3] };
    }
    return { gridW: parts[0], gridH: parts[0], targetW: parts[1], targetH: parts[1] };
  }

  function syncHalfGridControl(gridValue, chkEl) {
    const { gridW, gridH } = parseGridSelectionValue(gridValue);
    const supported = Math.max(gridW, gridH) <= 8;
    if (chkEl) {
      chkEl.disabled = !supported;
      if (!supported) {
        chkEl.checked = false;
      }
    }
    return supported;
  }

  function resolveTheme(stored, prefersDark) {
    if (stored === "dark" || stored === "light") return stored;
    return prefersDark ? "dark" : "light";
  }

  function getSimCanvasPalette(isDark) {
    if (isDark) {
      return {
        canvasBg: "#111622",
        tableFill: "#1A2233",
        tableBorder: "#475569",
        tableGrid: "#2A3548",
        shadowFill: "rgba(0, 0, 0, 0.34)",
        grid2dStroke: "#2A3548",
        headerBadge: "#E2E8F0",
        badge2d: "#CBD5E1",
      };
    }
    return {
      canvasBg: "#F8FAFC",
      tableFill: "#F1F5F9",
      tableBorder: "#BAC6D6",
      tableGrid: "#DCE4EE",
      shadowFill: "rgba(15, 23, 42, 0.08)",
      grid2dStroke: "#E2E8F0",
      headerBadge: "#0F172A",
      badge2d: "#334155",
    };
  }

  if (typeof globalThis !== "undefined" && globalThis.__FP_EXPORT_3D__) {
    let _nodeWasmApi = null;
    let _nodeDesignRef = null;
    function _ensureNodeRustWasm() {
      if (_nodeWasmApi) return _nodeWasmApi;
      if (typeof require !== "function") {
        throw new Error("Rust WASM test bridge requires Node.js runtime.");
      }
      const fs = require("fs");
      const path = require("path");
      const vm = require("vm");
      const candidates = [
        path.resolve(process.cwd(), "src/folding_puzzle/web/wasm/rust"),
        path.resolve(process.cwd(), "wasm/rust"),
      ];
      let rustDir = candidates.find(
        (d) => fs.existsSync(path.join(d, "fp_wasm.js")) && fs.existsSync(path.join(d, "fp_wasm_bg.wasm"))
      );
      if (!rustDir) {
        throw new Error("Could not locate prebuilt wasm/rust/{fp_wasm.js,fp_wasm_bg.wasm}");
      }
      const jsCode = fs.readFileSync(path.join(rustDir, "fp_wasm.js"), "utf8");
      const api = vm.runInThisContext("(function() {\n" + jsCode + "\nreturn wasm_bindgen;\n})()", {
        filename: "fp_wasm.js",
      });
      api.initSync({ module: fs.readFileSync(path.join(rustDir, "fp_wasm_bg.wasm")) });
      _nodeWasmApi = api;
      return api;
    }

    function _syncNodeDesign(d) {
      const api = _ensureNodeRustWasm();
      if (_nodeDesignRef !== d) {
        api.set_active_3d_design(JSON.stringify(d));
        _nodeDesignRef = d;
      }
      return api;
    }

    function _makeNodeCam(c) {
      return {
        ...c,
        project(p) {
          const rx = p[0] - this.pos[0], ry = p[1] - this.pos[1], rz = p[2] - this.pos[2];
          const depth = Math.max(0.15, rx * this.fwd[0] + ry * this.fwd[1] + rz * this.fwd[2]);
          return [
            this.cx + ((rx * this.right[0] + ry * this.right[1] + rz * this.right[2]) / depth) * this.focal,
            this.cy - ((rx * this.up[0] + ry * this.up[1] + rz * this.up[2]) / depth) * this.focal,
            depth,
          ];
        },
      };
    }

    globalThis.__FP_EXPORT_3D__ = {
      buildStep3DSceneJS(d, simStep, progress3d, flipBack = false) {
        const api = _syncNodeDesign(d);
        const prog = progress3d === null || progress3d === undefined ? NaN : Number(progress3d);
        const sc = JSON.parse(api.build_step_3d_scene_js_json(simStep, prog, Boolean(flipBack)));
        const gSteps = getGuideSteps(d);
        sc.step = simStep >= 0 && simStep < gSteps.length ? gSteps[simStep] : null;
        sc.stepVis = sc.step ? stepVisuals(sc.step) : null;
        sc.isAction = Boolean(sc.step && !["precrease", "turn_over", "rotate"].includes(sc.step.fold_type));
        return sc;
      },
      fitCamera3DJS(scene, W, H, azDeg, elDeg) {
        const api = _ensureNodeRustWasm();
        const az = azDeg === undefined || azDeg === null ? NaN : Number(azDeg);
        const el = elDeg === undefined || elDeg === null ? NaN : Number(elDeg);
        const res = JSON.parse(api.fit_and_sort_active_3d_scene_js_json(W, H, az, el));
        return _makeNodeCam(res.cam);
      },
      sortSceneTrisJS(scene, cam) {
        const api = _ensureNodeRustWasm();
        let res;
        if (cam && cam.pos && typeof api.sort_active_3d_scene_with_cam_js_json === "function") {
          res = JSON.parse(api.sort_active_3d_scene_with_cam_js_json(JSON.stringify({
            pos: cam.pos,
            target: cam.target,
            right: cam.right,
            up: cam.up,
            fwd: cam.fwd,
            focal: cam.focal,
            cx: cam.cx,
            cy: cam.cy,
          })));
        } else {
          const W = Math.max(16, Math.round((cam && cam.cx ? cam.cx * 2 : 520)));
          const H = Math.max(16, Math.round((cam && cam.cy ? cam.cy * 2 : 420)));
          res = JSON.parse(api.fit_and_sort_active_3d_scene_js_json(W, H, NaN, NaN));
        }
        const byId = new Map((scene.tris || []).map((t) => [t.tri_id, t]));
        return res.sortedTriIds
          .map((tid) => byId.get(tid))
          .filter(Boolean)
          .map((tri) => {
            const [p0, p1, p2] = tri.verts3d;
            const s0 = cam.project(p0), s1 = cam.project(p1), s2 = cam.project(p2);
            return {
              tri,
              s0,
              s1,
              s2,
              screenPts: [s0, s1, s2],
              centroid: [(p0[0] + p1[0] + p2[0]) / 3, (p0[1] + p1[1] + p2[1]) / 3, (p0[2] + p1[2] + p2[2]) / 3],
            };
          });
      },
      compareCollapsePoses,
      getGuideSteps,
      getGuideStates,
      parseGridSelectionValue,
      syncHalfGridControl,
      resolveTheme,
      getSimCanvasPalette,
    };
    if (typeof document === "undefined") return;
  }

  const APP_SCRIPT_URL =
    (typeof document !== "undefined" && document.currentScript && document.currentScript.src) || "";
  const ENGINE_STORAGE_KEY = "folding_puzzle_engine_mode";
  const THEME_STORAGE_KEY = "folding_puzzle_theme";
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

  function readStoredTheme() {
    try {
      const val = window.localStorage.getItem(THEME_STORAGE_KEY);
      return val === "dark" || val === "light" ? val : null;
    } catch (_) {
      return null;
    }
  }

  function writeStoredTheme(theme) {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch (_) {
      // Ignore storage failures in restricted contexts
    }
  }

  function systemPrefersDark() {
    try {
      return Boolean(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    } catch (_) {
      return false;
    }
  }

  function isDarkTheme() {
    return (
      typeof document !== "undefined" &&
      document.documentElement &&
      document.documentElement.dataset.theme === "dark"
    );
  }

  class WasmCancelledError extends Error {
    constructor(message) {
      super(message || "Cancelled by user.");
      this.name = "WasmCancelledError";
      this.isCancellation = true;
      this.fallbackEligible = false;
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
    userOrbited3d: false,
    lastAutoAz: -28,
    lastAutoEl: 36,
    last3dTriCount: 0,
    dragging3d: false,
    scrubbing3d: false,
    dragStartX: 0,
    dragStartY: 0,
    playTimer: null,
    busy: false,
    engineMode: "server",
    serverAvailable: false,
    serverDefinitiveStatic: false,
    wasmReady: false,
    wasmLoading: false,
    wasmExecMode: "worker",
    wasmWorker: null,
    workerBlobUrl: null,
    wasmWorkerIsBlob: false,
    wasmEpoch: 0,
    wasmCancelSeq: 0,
    wasmManifest: null,
    mainRustWasmReady: false,
    mainRustWasmPromise: null,
    active3dDesignRef: null,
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
  const chkAdversarial = document.getElementById("chk-adversarial");
  const chkImageOrient = document.getElementById("chk-image-orient");
  const inputTitle = document.getElementById("input-title");
  const selectPaper = document.getElementById("select-paper");
  const rangeInches = document.getElementById("range-inches");
  const lblInches = document.getElementById("lbl-inches");
  const inputBackColor = document.getElementById("input-back-color");
  const chkDuplex = document.getElementById("chk-duplex");
  const chkSolution = document.getElementById("chk-solution");
  const chkTileMarks = document.getElementById("chk-tile-marks");
  const btnGenerate = document.getElementById("btn-generate");
  const btnCancelGen = document.getElementById("btn-cancel-gen");
  const btnThemeToggle = document.getElementById("btn-theme-toggle");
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
  const lblLegendFrontTarget = document.getElementById("lbl-legend-front-target");
  const lblLegendBackTarget = document.getElementById("lbl-legend-back-target");
  const btnDlSquarePng = document.getElementById("btn-dl-square-png");

  // Simulator elements
  const simCanvas = document.getElementById("sim-canvas");
  const btnStepPrev = document.getElementById("btn-step-prev");
  const btnStepPlay = document.getElementById("btn-step-play");
  const btnStepNext = document.getElementById("btn-step-next");
  const rangeSimStep = document.getElementById("range-sim-step");
  const btnView3d = document.getElementById("btn-view-3d");
  const collapsePoses = document.getElementById("collapse-poses");
  const collapseBefore = document.getElementById("collapse-before");
  const collapseAfter = document.getElementById("collapse-after");
  let afterCollapse = false;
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
      btnModeServer.disabled = Boolean(state.serverDefinitiveStatic);
      btnModeServer.title = state.serverAvailable
        ? "Generate puzzle on local Python backend"
        : state.serverDefinitiveStatic
          ? "Python server unavailable (static WASM mode)"
          : "Retry connecting to Python server backend";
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
        wasmStatusPill.textContent = "Rust WASM Ready";
        wasmStatusPill.title =
          state.wasmExecMode === "main-thread"
            ? "Running native Rust WebAssembly on main thread (Web Worker unavailable in this preview)"
            : "Running native Rust WebAssembly in a background Web Worker";
      } else {
        wasmStatusPill.dataset.state = "idle";
        wasmStatusPill.textContent = "Rust WASM";
        wasmStatusPill.title = "";
      }
    }
  }

  function invalidateWasmDownloads() {
    revokeActiveBlobUrls();
    state.wasmJobId = null;
    state.wasmExports = null;
    [btnDownloadPdf, btnDlSquarePng, btnDlSheetPng, btnDlBackPng, btnDlSolPng].forEach((el) => {
      if (!el) return;
      delete el.dataset.wasmExportType;
      delete el.dataset.wasmAsset;
      delete el.dataset.wasmFilename;
      el.dataset.wasmExpired = "1";
      el.href = "#";
      el.removeAttribute("download");
      el.setAttribute("aria-disabled", "true");
    });
  }

  function rejectAllWasmPending(reason, { cancelled = false, fallbackEligible = false } = {}) {
    state.wasmPending.forEach(({ reject }) => {
      if (cancelled) {
        reject(new WasmCancelledError(reason));
      } else {
        const err = new Error(reason);
        err.fallbackEligible = Boolean(fallbackEligible);
        reject(err);
      }
    });
    state.wasmPending.clear();
  }

  function terminateWasmWorker(reason, { cancelled = false, fallbackEligible = false } = {}) {
    state.wasmEpoch += 1;
    if (cancelled) {
      state.wasmCancelSeq += 1;
    }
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
    if (state.activeJobMode === "wasm") {
      invalidateWasmDownloads();
    }
    rejectAllWasmPending(reason || "Browser engine reset.", { cancelled, fallbackEligible });
    updateRuntimeUi();
  }

  function attachWorkerHandlers(worker, workerEpoch) {
    worker.onmessage = (event) => {
      if (worker !== state.wasmWorker || workerEpoch !== state.wasmEpoch) return;
      const msg = event.data || {};
      if (msg.type === "progress") {
        if (state.engineMode !== "wasm") return;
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
        if (!state.wasmReady && state.engineMode === "wasm") {
          state.wasmLoading = false;
          if (wasmStatusPill && !msg.fallbackEligible) {
            wasmStatusPill.dataset.state = "error";
            wasmStatusPill.textContent = "WASM Error";
          }
        }
        const err = new Error(msg.error || "WASM worker failed.");
        err.fallbackEligible = Boolean(msg.fallbackEligible);
        pending.reject(err);
      } else {
        pending.resolve(msg);
      }
    };
    worker.onerror = (err) => {
      if (worker !== state.wasmWorker || workerEpoch !== state.wasmEpoch) return;
      if (err && typeof err.preventDefault === "function") err.preventDefault();
      const loc = err && err.filename ? ` (${err.filename}:${err.lineno || 0})` : "";
      const message =
        err && err.message
          ? `${err.message}${loc}`
          : `Failed to start Browser WASM worker${loc} (click Regenerate Puzzle to retry).`;
      terminateWasmWorker(message, { fallbackEligible: true });
      if (wasmStatusPill && state.engineMode === "wasm") {
        wasmStatusPill.dataset.state = "error";
        wasmStatusPill.textContent = "WASM Error";
      }
    };
  }

  async function ensureWasmWorker({ forceBlob = false } = {}) {
    if (state.wasmWorker) return state.wasmWorker;
    if (typeof Worker === "undefined") {
      const err = new Error("Web Workers are not supported in this browser.");
      err.fallbackEligible = true;
      throw err;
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
        const epoch = state.wasmEpoch;
        const directWorker = new Worker(workerUrl);
        attachWorkerHandlers(directWorker, epoch);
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
      const err = new Error(`Failed to fetch Browser WASM worker (${scriptResp.status}).`);
      err.fallbackEligible = true;
      throw err;
    }
    const scriptText = await scriptResp.text();
    const blobUrl = URL.createObjectURL(new Blob([scriptText], { type: "application/javascript" }));
    try {
      const epoch = state.wasmEpoch;
      const blobWorker = new Worker(blobUrl);
      attachWorkerHandlers(blobWorker, epoch);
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
      if (err && typeof err === "object") {
        err.fallbackEligible = true;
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

  async function fetchWasmManifest() {
    if (state.wasmManifest) {
      return state.wasmManifest;
    }
    const manifestUrl = resolvePageUrl("wasm/manifest.json");
    try {
      const resp = await fetch(manifestUrl, { cache: "no-cache" });
      if (resp.ok) {
        const manifest = await resp.json();
        state.wasmManifest = { manifestUrl, manifest };
        return state.wasmManifest;
      }
    } catch (_) {
      // Fall back to default wasm/rust paths
    }
    const fallback = {
      manifestUrl,
      manifest: {
        runtime: "rust",
        rust_wasm: {
          base: "wasm/rust",
          js: "wasm/rust/fp_wasm.js",
          wasm: "wasm/rust/fp_wasm_bg.wasm",
        },
      },
    };
    state.wasmManifest = fallback;
    return fallback;
  }

  function nextPaint() {
    return new Promise((resolve) => setTimeout(resolve, 25));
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

  function formatMainWasmError(err) {
    if (typeof err === "string") return err.trim() || "Unknown WASM error";
    const raw = err && err.message ? String(err.message) : String(err || "Unknown WASM error");
    return raw.trim() || "Unknown WASM error";
  }

  function loadScriptTag(url) {
    return new Promise((resolve, reject) => {
      if (typeof document === "undefined") {
        reject(new Error("Document unavailable for loading Rust WASM script."));
        return;
      }
      const script = document.createElement("script");
      script.src = url;
      script.async = true;
      script.onload = () => resolve();
      script.onerror = () => reject(new Error(`Failed to load Rust WASM script: ${url}`));
      (document.head || document.documentElement).appendChild(script);
    });
  }

  async function loadScriptViaFetch(url) {
    const resp = await window.fetch(url, { cache: "default" });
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

  function getRustWasmApi() {
    if (typeof wasm_bindgen === "function") return wasm_bindgen;
    if (typeof window !== "undefined" && typeof window.wasm_bindgen === "function") {
      return window.wasm_bindgen;
    }
    return null;
  }

  async function ensureMainRustWasm() {
    const existing = getRustWasmApi();
    if (state.mainRustWasmReady && existing) {
      return existing;
    }
    if (state.mainRustWasmPromise) {
      return state.mainRustWasmPromise;
    }
    state.mainRustWasmPromise = (async () => {
      await checkWebAssemblySupport();
      const { manifest } = await fetchWasmManifest();
      const rustCfg = (manifest && manifest.rust_wasm) || {};
      const jsUrl = resolvePageUrl(rustCfg.js || "wasm/rust/fp_wasm.js");
      const wasmUrl = resolvePageUrl(rustCfg.wasm || "wasm/rust/fp_wasm_bg.wasm");

      if (!getRustWasmApi()) {
        try {
          await loadScriptTag(jsUrl);
        } catch (_) {
          await loadScriptViaFetch(jsUrl);
        }
      }
      const api = getRustWasmApi();
      if (!api) {
        throw new Error("Rust WASM loader failed to register wasm_bindgen.");
      }
      await api({ module_or_path: wasmUrl });
      state.mainRustWasmReady = true;
      return api;
    })();
    try {
      return await state.mainRustWasmPromise;
    } catch (err) {
      state.mainRustWasmPromise = null;
      state.mainRustWasmReady = false;
      throw err;
    }
  }

  function syncActive3DDesign(d) {
    const api = getRustWasmApi();
    if (!d || !state.mainRustWasmReady || !api) {
      return false;
    }
    if (state.active3dDesignRef === d) {
      return true;
    }
    api.set_active_3d_design(JSON.stringify(d));
    state.active3dDesignRef = d;
    return true;
  }

  async function runMainThreadWasm(type, data = {}) {
    try {
      const api = await ensureMainRustWasm();
      if (type === "generate") {
        showStatus("Solving crease constraints & rendering sheets in Rust WASM…", { active: true });
        await nextPaint();
        const u8 = data.imageBytes instanceof Uint8Array
          ? data.imageBytes
          : new Uint8Array(data.imageBytes);
        const jsonStr = api.generate_studio_json(u8, JSON.stringify(data.params || {}));
        return { type: "result", payload: JSON.parse(jsonStr) };
      }

      if (type === "export_pdf" || type === "export_png") {
        const label = type === "export_pdf" ? "PDF bundle" : `${data.assetName} PNG`;
        showStatus(`Rendering 300 DPI ${label} in Rust WASM…`, { active: true });
        await nextPaint();
        const raw =
          type === "export_pdf"
            ? api.export_studio_pdf(data.jobId)
            : api.export_studio_png(data.jobId, data.assetName);
        const u8 = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
        const buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
        return {
          type: "export_result",
          buffer: buf,
          mimeType: type === "export_pdf" ? "application/pdf" : "image/png",
        };
      }

      throw new Error(`Unknown main-thread WASM request: ${type}`);
    } catch (err) {
      throw new Error(formatMainWasmError(err));
    }
  }

  async function ensureWasmReady() {
    if (state.wasmReady && (state.wasmExecMode === "main-thread" || state.wasmWorker)) return;
    const myCancelSeq = state.wasmCancelSeq;
    state.wasmLoading = true;
    updateRuntimeUi();
    const isCancelledNow = (err) =>
      Boolean((err && err.isCancellation) || myCancelSeq !== state.wasmCancelSeq || state.engineMode !== "wasm");
    try {
      const baseUrl = resolvePageUrl("./");
      const forceMainThread =
        getUrlQueryParam("wasm_main_thread") === "1" || typeof Worker === "undefined";
      const { manifestUrl, manifest } = await fetchWasmManifest();
      if (isCancelledNow(null)) {
        throw new WasmCancelledError();
      }

      if (forceMainThread) {
        showStatus("Loading native Rust WebAssembly engine…", { active: true });
        await ensureMainRustWasm();
        state.wasmExecMode = "main-thread";
      } else {
        try {
          try {
            await callWasmWorker("init", { manifestUrl, baseUrl, manifest });
          } catch (err) {
            if (isCancelledNow(err)) {
              throw err && err.isCancellation ? err : new WasmCancelledError();
            }
            if (err && err.fallbackEligible && !state.wasmWorkerIsBlob) {
              terminateWasmWorker("Retrying Rust WASM worker in Blob mode...", { fallbackEligible: true });
              if (isCancelledNow(null)) {
                throw new WasmCancelledError();
              }
              state.wasmLoading = true;
              updateRuntimeUi();
              await ensureWasmWorker({ forceBlob: true });
              await callWasmWorker("init", { manifestUrl, baseUrl, manifest });
            } else {
              throw err;
            }
          }
          state.wasmExecMode = "worker";
        } catch (workerErr) {
          if (isCancelledNow(workerErr)) {
            throw workerErr && workerErr.isCancellation ? workerErr : new WasmCancelledError();
          }
          if (!workerErr || !workerErr.fallbackEligible) {
            throw workerErr;
          }
          terminateWasmWorker("Switching to main-thread Rust WASM...", { fallbackEligible: true });
          if (isCancelledNow(null)) {
            throw new WasmCancelledError();
          }
          state.wasmLoading = true;
          updateRuntimeUi();
          showStatus("Web Worker unavailable; loading Rust WASM on main thread…", { active: true });
          await ensureMainRustWasm();
          state.wasmExecMode = "main-thread";
        }
      }

      if (isCancelledNow(null)) {
        throw new WasmCancelledError();
      }
      state.wasmLoading = false;
      state.wasmReady = true;
      updateRuntimeUi();
    } catch (err) {
      state.wasmLoading = false;
      state.wasmReady = false;
      if (isCancelledNow(err)) {
        updateRuntimeUi();
        throw err && err.isCancellation ? err : new WasmCancelledError();
      }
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

  async function probeServerSamples(timeoutMs = 5000) {
    let samples = FALLBACK_SAMPLES;
    let serverOk = false;
    let definitiveStatic = false;
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    try {
      const res = await fetch(resolvePageUrl("api/samples"), {
        cache: "no-store",
        signal: controller ? controller.signal : undefined,
      });
      if (res.status === 404 || res.status === 405) {
        definitiveStatic = true;
      } else if (res.ok) {
        const ctype = (res.headers.get("content-type") || "").toLowerCase();
        try {
          const data = await res.json();
          if (data && Array.isArray(data.samples)) {
            serverOk = true;
            samples = data.samples.map((s) => ({
              ...s,
              url: normalizeRelUrl(s.url),
            }));
          } else {
            definitiveStatic = true;
          }
        } catch (_) {
          // Non-JSON response on a static file host
          definitiveStatic = !ctype.includes("json");
        }
      }
    } catch (_) {
      serverOk = false;
      definitiveStatic = false;
    } finally {
      if (timer) clearTimeout(timer);
    }
    return { serverOk, samples, definitiveStatic };
  }

  async function initSamplesAndEngine() {
    const requestedEngine = (getUrlQueryParam("engine") || "").trim().toLowerCase();
    const storedEngine = readStoredEngine();
    const probe = await probeServerSamples(5000);

    state.serverAvailable = probe.serverOk;
    state.serverDefinitiveStatic = probe.definitiveStatic;
    state.samplesList = probe.samples;
    if (!probe.serverOk) {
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
        delete el.dataset.wasmExpired;
        el.removeAttribute("aria-disabled");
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
        delete el.dataset.wasmExpired;
        el.removeAttribute("aria-disabled");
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
    const d = payload.design;
    state.design = d;
    state.active3dDesignRef = null;
    if (state.mainRustWasmReady) {
      try {
        syncActive3DDesign(d);
      } catch (_) {
        // Retry lazily when 3D view renders
      }
    }
    inputSeed.value = String(d.seed);

    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const tw = d.target_w || d.target_size;
    const th = d.target_h || d.target_size;
    const canvasWrap = imgUnfoldedMain ? imgUnfoldedMain.closest(".puzzle-canvas-wrap") : null;
    if (canvasWrap) {
      canvasWrap.style.aspectRatio = `${gw} / ${gh}`;
      canvasWrap.style.maxWidth = gh > gw ? `${Math.round(600 * (gw / gh))}px` : "600px";
    }
    if (imgGoalFront) {
      imgGoalFront.style.aspectRatio = `${tw} / ${th}`;
      imgGoalFront.alt = `Target ${tw}×${th} front side`;
    }
    if (divGoalBack) divGoalBack.style.aspectRatio = `${tw} / ${th}`;
    const targetDesc = tw === th ? `${tw}×${th} square` : `${tw}×${th} rectangle`;
    if (lblLegendFrontTarget) lblLegendFrontTarget.textContent = targetDesc;
    if (lblLegendBackTarget) lblLegendBackTarget.textContent = targetDesc;
    if (btnDlSquarePng) {
      btnDlSquarePng.textContent =
        gw === gh ? "Download High-Res Square PNG" : "Download High-Res Unfolded PNG";
    }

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
    const hasAdvMetrics = m.deductive_score != null && Boolean(m.difficulty_grade);
    const ratingItem = hasAdvMetrics
      ? `<span class="metric-item">Rating <strong>${Math.round(m.deductive_score)}/100 (${m.difficulty_grade})</strong></span>`
      : `<span class="metric-item">Rating <strong>Off</strong></span>`;
    const solverItem = hasAdvMetrics
      ? `<span class="metric-item">Solver <strong>${
          m.greedy_solved === false ? "Defeated" : `Solved (${m.solver_backtracks || 0} backtracks)`
        }</strong></span>`
      : "";
    const stealthItem = hasAdvMetrics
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
      afterCollapse = false;
      state.userOrbited3d = false;
      updateFlipButtonLabel();
      buildStepList();
      renderHintOverlay();
      renderSimulatorCanvas();
    };
    cleanImg.src = payload.previews.unfolded_clean;
  }

  function parseGridSelection() {
    return parseGridSelectionValue(selectGrid.value);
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
      const { gridW, gridH, targetW, targetH } = parseGridSelection();

      if (mode === "wasm") {
        await ensureWasmReady();
        if (token !== state.activeGenToken) return;
        if (btnCancelGen) {
          btnCancelGen.hidden = state.wasmExecMode === "main-thread" || state.engineMode !== "wasm";
        }
        const imgBytes = await getActiveImageBytes();
        if (token !== state.activeGenToken) return;

        const halfGridVal = !chkHalfGrid.disabled && chkHalfGrid.checked
          ? (state.difficulty === "master" ? "auto" : "true")
          : "false";
        const optOrientVal = chkImageOrient && !chkImageOrient.checked ? "false" : "true";
        const tileMarksBool = chkTileMarks ? Boolean(chkTileMarks.checked) : true;
        const rawSeed = inputSeed.value.trim();
        const effectiveSeed = rawSeed || String(Math.floor(Math.random() * 99999) + 1);
        const params = {
          title: inputTitle.value || "FoldingPuzzle",
          difficulty: state.difficulty,
          grid_size: gridW,
          grid_h: gridH,
          target_size: targetW,
          target_h: targetH,
          seed: effectiveSeed,
          allow_diagonal: chkDiagonal.checked ? "true" : "false",
          allow_advanced: chkAdvanced.checked ? "true" : "false",
          allow_half_grid: halfGridVal,
          enable_adversarial: chkAdversarial && !chkAdversarial.checked ? "false" : "true",
          optimize_orientation: optOrientVal,
          paper_size: selectPaper.value,
          puzzle_inches: Number(rangeInches.value),
          back_color: state.backColor,
          include_duplex_back: Boolean(chkDuplex.checked),
          include_solution: Boolean(chkSolution.checked),
          foldology_tile_marks: tileMarksBool,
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
        const halfGridVal = !chkHalfGrid.disabled && chkHalfGrid.checked
          ? (state.difficulty === "master" ? "auto" : "true")
          : "false";
        const optOrientVal = chkImageOrient && !chkImageOrient.checked ? "false" : "true";
        const tileMarksBool = chkTileMarks ? Boolean(chkTileMarks.checked) : true;
        fd.append("title", inputTitle.value || "FoldingPuzzle");
        fd.append("difficulty", state.difficulty);
        fd.append("grid_size", String(gridW));
        fd.append("grid_h", String(gridH));
        fd.append("target_size", String(targetW));
        fd.append("target_h", String(targetH));
        fd.append("seed", inputSeed.value.trim());
        fd.append("allow_diagonal", chkDiagonal.checked ? "true" : "false");
        fd.append("allow_advanced", chkAdvanced.checked ? "true" : "false");
        fd.append("allow_half_grid", halfGridVal);
        fd.append("enable_adversarial", chkAdversarial && !chkAdversarial.checked ? "false" : "true");
        fd.append("optimize_orientation", optOrientVal);
        fd.append("paper_size", selectPaper.value);
        fd.append("puzzle_inches", rangeInches.value);
        fd.append("back_color", state.backColor);
        fd.append("include_duplex_back", String(chkDuplex.checked));
        fd.append("include_solution", String(chkSolution.checked));
        fd.append("foldology_tile_marks", String(tileMarksBool));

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
      if (token === state.activeGenToken && !(err && err.isCancellation)) {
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
    if (link.dataset.wasmExpired === "1") {
      event.preventDefault();
      showError("Export session expired after Browser WASM worker reset. Click Regenerate Puzzle first.");
      return;
    }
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
    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const sub = d.subgrid || 1;
    const unit = 800 / Math.max(gw, gh);
    const vw = Math.round(gw * unit);
    const vh = Math.round(gh * unit);
    svgHints.setAttribute("viewBox", `0 0 ${vw} ${vh}`);
    const scaleX = vw / (2 * gw * sub);
    const scaleY = vh / (2 * gh * sub);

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
            line.setAttribute("x1", String(a[0] * scaleX));
            line.setAttribute("y1", String(a[1] * scaleY));
            line.setAttribute("x2", String(b[0] * scaleX));
            line.setAttribute("y2", String(b[1] * scaleY));
            line.setAttribute("stroke", "#F59E0B");
            line.setAttribute("stroke-width", "7");
            line.setAttribute("stroke-linecap", "round");
            svgHints.appendChild(line);
          }
        }
      });
    }

    if (chkHintAll.checked && d.steps.length > 0) {
      const gScaleX = vw / gw;
      const gScaleY = vh / gh;
      // Show initial sheet creases to get started
      d.steps.slice(0, 3).forEach((st, idx) => {
        const sv = stepVisuals(st);
        const segs =
          st.crease_segments && st.crease_segments.length > 0
            ? st.crease_segments.map((s) => ({ p0: s[0], p1: s[1], pol: s[2] }))
            : [{ p0: st.crease_line[0], p1: st.crease_line[1], pol: st.valley ? "V" : "M" }];
        segs.forEach((seg) => {
          const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
          line.setAttribute("x1", String(seg.p0[0] * gScaleX));
          line.setAttribute("y1", String(seg.p0[1] * gScaleY));
          line.setAttribute("x2", String(seg.p1[0] * gScaleX));
          line.setAttribute("y2", String(seg.p1[1] * gScaleY));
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

  function draw3DDashedLineJS(ctx, p0, p1, color, width, valley) {
    const dist = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
    if (dist < 2.0) return;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = "round";
    ctx.setLineDash(valley ? [10, 6] : [11, 5, 2.5, 5]);
    ctx.beginPath();
    ctx.moveTo(p0[0], p0[1]);
    ctx.lineTo(p1[0], p1[1]);
    ctx.stroke();
    ctx.restore();
  }

  function drawCurved3DArrowJS(ctx, pts2d, color, width) {
    if (!pts2d || pts2d.length < 3) return;
    const halo = "rgba(255, 255, 255, 0.92)";
    ctx.save();
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.setLineDash([]);

    ctx.beginPath();
    ctx.moveTo(pts2d[0][0], pts2d[0][1]);
    for (let i = 1; i < pts2d.length; i++) ctx.lineTo(pts2d[i][0], pts2d[i][1]);
    ctx.strokeStyle = halo;
    ctx.lineWidth = width + 4;
    ctx.stroke();
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();

    const [sx, sy] = pts2d[0];
    const r0 = Math.max(3.5, width * 1.05);
    ctx.beginPath();
    ctx.arc(sx, sy, r0 + 1.5, 0, 2 * Math.PI);
    ctx.fillStyle = halo;
    ctx.fill();
    ctx.beginPath();
    ctx.arc(sx, sy, r0, 0, 2 * Math.PI);
    ctx.fillStyle = color;
    ctx.fill();

    const [ex, ey] = pts2d[pts2d.length - 1];
    const [px, py] = pts2d[pts2d.length - 2];
    const ang = Math.atan2(ey - py, ex - px);
    const hl = Math.max(11.0, width * 3.1);
    const hlO = hl + 3.0;
    const tipO = [ex + hlO * 0.42 * Math.cos(ang), ey + hlO * 0.42 * Math.sin(ang)];
    const leftO = [tipO[0] - hlO * Math.cos(ang - 0.58), tipO[1] - hlO * Math.sin(ang - 0.58)];
    const rightO = [tipO[0] - hlO * Math.cos(ang + 0.58), tipO[1] - hlO * Math.sin(ang + 0.58)];
    ctx.beginPath();
    ctx.moveTo(tipO[0], tipO[1]);
    ctx.lineTo(leftO[0], leftO[1]);
    ctx.lineTo(rightO[0], rightO[1]);
    ctx.closePath();
    ctx.fillStyle = halo;
    ctx.fill();

    const tip = [ex + hl * 0.35 * Math.cos(ang), ey + hl * 0.35 * Math.sin(ang)];
    const left = [tip[0] - hl * Math.cos(ang - 0.52), tip[1] - hl * Math.sin(ang - 0.52)];
    const right = [tip[0] - hl * Math.cos(ang + 0.52), tip[1] - hl * Math.sin(ang + 0.52)];
    ctx.beginPath();
    ctx.moveTo(tip[0], tip[1]);
    ctx.lineTo(left[0], left[1]);
    ctx.lineTo(right[0], right[1]);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    ctx.restore();
  }

  let _rafSimRenderId = 0;
  let _simTrailingTimer = 0;
  let _lastSimRenderTs = 0;

  function scheduleRenderSimulatorCanvas(throttled = false) {
    if (typeof requestAnimationFrame !== "function") {
      renderSimulatorCanvas();
      return;
    }
    if (throttled) {
      const now = (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
      const elapsed = now - _lastSimRenderTs;
      if (elapsed < 50) {
        if (!_simTrailingTimer) {
          _simTrailingTimer = setTimeout(() => {
            _simTrailingTimer = 0;
            scheduleRenderSimulatorCanvas(false);
          }, Math.max(8, Math.ceil(50 - elapsed)));
        }
        return;
      }
    }
    if (_simTrailingTimer) {
      clearTimeout(_simTrailingTimer);
      _simTrailingTimer = 0;
    }
    if (_rafSimRenderId) return;
    _rafSimRenderId = requestAnimationFrame(() => {
      _rafSimRenderId = 0;
      _lastSimRenderTs = (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
      renderSimulatorCanvas();
    });
  }

  function getDownsampledImgJS(img, maxDim) {
    if (!img || typeof document === "undefined") return img;
    const w = img.naturalWidth || img.width || 0;
    const h = img.naturalHeight || img.height || 0;
    const targetPx = Math.min(Math.max(w, h), Math.max(512, Math.ceil(maxDim * 1.5)));
    if (w <= 0 || h <= 0 || Math.max(w, h) <= targetPx) return img;
    let sizeMap = _IMG_DOWNSAMPLE_CACHE.get(img);
    if (!sizeMap) {
      sizeMap = new Map();
      _IMG_DOWNSAMPLE_CACHE.set(img, sizeMap);
    }
    if (sizeMap.has(targetPx)) return sizeMap.get(targetPx);
    const scale = targetPx / Math.max(w, h);
    const dw = Math.max(1, Math.round(w * scale));
    const dh = Math.max(1, Math.round(h * scale));
    const c = document.createElement("canvas");
    c.width = dw;
    c.height = dh;
    const cctx = c.getContext("2d");
    if (cctx) {
      cctx.imageSmoothingEnabled = true;
      cctx.imageSmoothingQuality = "high";
      cctx.drawImage(img, 0, 0, dw, dh);
    }
    sizeMap.set(targetPx, c);
    return c;
  }

  function renderSimulatorCanvas3D(ctx, W, H, d, img) {
    const simPalette = getSimCanvasPalette(isDarkTheme());
    const wasmApi = getRustWasmApi();
    if (!state.mainRustWasmReady || !wasmApi) {
      ctx.fillStyle = simPalette.canvasBg;
      ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = simPalette.headerBadge;
      ctx.font = "600 14px 'JetBrains Mono', monospace";
      ctx.textAlign = "center";
      ctx.fillText("Loading Rust 3D engine…", W / 2, H / 2);
      ctx.textAlign = "start";
      ensureMainRustWasm()
        .then(() => {
          if (state.design) syncActive3DDesign(state.design);
          if (state.view3d) renderSimulatorCanvas();
        })
        .catch((err) => {
          showError(`Failed to load Rust 3D engine: ${formatMainWasmError(err)}`);
        });
      return;
    }

    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const tw = d.target_w || d.target_size;
    const th = d.target_h || d.target_size;
    const subgrid = Math.max(1, d.subgrid || 1);
    const simW = gw * subgrid;
    const simH = gh * subgrid;
    const srcImg = getDownsampledImgJS(img, Math.max(W, H));
    const srcW = srcImg.naturalWidth || srcImg.width;
    const srcH = srcImg.naturalHeight || srcImg.height;
    const imgUnit2xX = srcW / (2 * simW);
    const imgUnit2xY = srcH / (2 * simH);

    const gSteps = getGuideSteps(d);
    const step = state.simStep >= 0 && state.simStep < gSteps.length ? gSteps[state.simStep] : null;
    const stepVis = step ? stepVisuals(step) : null;
    const compare = compareCollapsePoses(step);
    collapsePoses.hidden = !compare;
    range3dProgress.hidden = compare;
    lbl3dProgress.parentElement.hidden = compare;
    if (compare) {
      collapseBefore.setAttribute("aria-pressed", String(!afterCollapse));
      collapseAfter.setAttribute("aria-pressed", String(afterCollapse));
    }
    const progress = compare ? Number(afterCollapse) : state.progress3d;

    syncActive3DDesign(d);
    const skipHeavyShadow =
      (state.dragging3d || state.scrubbing3d) && state.last3dTriCount > HEAVY_MESH_TRI_LIMIT;
    const frame = JSON.parse(
      wasmApi.build_step_3d_frame_json(
        state.simStep,
        progress,
        Boolean(state.flipBack),
        W,
        H,
        state.userOrbited3d ? state.camAz : NaN,
        state.userOrbited3d ? state.camEl : NaN,
        skipHeavyShadow
      )
    );
    state.lastAutoAz = frame.azimuthDeg;
    state.lastAutoEl = frame.elevationDeg;
    state.last3dTriCount = frame.triCount || 0;

    // Background + perspective tabletop grid
    ctx.fillStyle = simPalette.canvasBg;
    ctx.fillRect(0, 0, W, H);
    const tQuad = frame.tableQuad;
    ctx.beginPath();
    ctx.moveTo(tQuad[0][0], tQuad[0][1]);
    for (let k = 1; k < 4; k++) ctx.lineTo(tQuad[k][0], tQuad[k][1]);
    ctx.closePath();
    ctx.fillStyle = simPalette.tableFill;
    ctx.fill();
    for (let k = 0; k < frame.tableVLines.length; k++) {
      const isB = k === 0 || k === frame.tableVLines.length - 1;
      ctx.strokeStyle = isB ? simPalette.tableBorder : simPalette.tableGrid;
      ctx.lineWidth = isB ? 1.8 : 1;
      const [a, b] = frame.tableVLines[k];
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    for (let k = 0; k < frame.tableHLines.length; k++) {
      const isB = k === 0 || k === frame.tableHLines.length - 1;
      ctx.strokeStyle = isB ? simPalette.tableBorder : simPalette.tableGrid;
      ctx.lineWidth = isB ? 1.8 : 1;
      const [c, dd] = frame.tableHLines[k];
      ctx.beginPath(); ctx.moveTo(c[0], c[1]); ctx.lineTo(dd[0], dd[1]); ctx.stroke();
    }

    // Cast drop shadows on tabletop Z=0
    if (frame.shadowTris && frame.shadowTris.length > 0) {
      ctx.fillStyle = simPalette.shadowFill;
      ctx.beginPath();
      for (let i = 0; i < frame.shadowTris.length; i++) {
        const [sp0, sp1, sp2] = frame.shadowTris[i];
        ctx.moveTo(sp0[0], sp0[1]);
        ctx.lineTo(sp1[0], sp1[1]);
        ctx.lineTo(sp2[0], sp2[1]);
        ctx.closePath();
      }
      ctx.fill();
    }

    // Subtle vertical fold-spine strips at t > 0.5 for hinged folds
    if (frame.spineQuads && frame.spineQuads.length > 0) {
      ctx.save();
      ctx.fillStyle = "rgba(216, 223, 232, 0.92)";
      for (let i = 0; i < frame.spineQuads.length; i++) {
        const qPts = frame.spineQuads[i];
        ctx.beginPath();
        ctx.moveTo(qPts[0][0], qPts[0][1]);
        for (let k = 1; k < 4; k++) ctx.lineTo(qPts[k][0], qPts[k][1]);
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
    }

    const lw = Math.max(2.2, W / 180);
    const tuckUnderLifted = Boolean(frame.tuckUnderLifted && frame.motionArc2d);
    const arc2dTuck = tuckUnderLifted ? frame.motionArc2d : null;
    const arcInsertIdx = frame.arcInsertIdx;
    const sorted = frame.tris || [];

    for (let idxP = 0; idxP < sorted.length; idxP++) {
      if (arc2dTuck && idxP === arcInsertIdx) {
        drawCurved3DArrowJS(ctx, arc2dTuck, stepVis ? stepVis.stroke : "#059669", lw + 1.2);
      }
      const it = sorted[idxP];
      const [s0, s1, s2] = it.s;
      const area2 = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1]);
      if (Math.abs(area2) < 0.35) continue;

      const shade = it.sh;
      const dstTri = [s0, s1, s2];
      const tintColor =
        (it.m && stepVis && !state.flipBack)
          ? stepVis.tint
          : (
              it.lp &&
              step &&
              (step.fold_type === "weave_tuck" || step.fold_type === "pocket_tuck") &&
              !state.flipBack
            )
            ? "rgba(255, 255, 255, 0.086)"
            : null;

      if (it.a) {
        ctx.save();
        let clipTri = dstTri;
        if (Math.abs(area2) > 2.0) {
          const cx2 = (s0[0] + s1[0] + s2[0]) / 3.0;
          const cy2 = (s0[1] + s1[1] + s2[1]) / 3.0;
          clipTri = dstTri.map(([sx, sy]) => {
            const dx = sx - cx2, dy = sy - cy2;
            const m = Math.hypot(dx, dy) || 1.0;
            return [sx + (dx / m) * 0.35, sy + (dy / m) * 0.35];
          });
        }
        ctx.beginPath();
        ctx.moveTo(clipTri[0][0], clipTri[0][1]);
        ctx.lineTo(clipTri[1][0], clipTri[1][1]);
        ctx.lineTo(clipTri[2][0], clipTri[2][1]);
        ctx.closePath();
        ctx.clip();

        const u0x = it.uv[0][0] * imgUnit2xX, u0y = it.uv[0][1] * imgUnit2xY;
        const u1x = it.uv[1][0] * imgUnit2xX, u1y = it.uv[1][1] * imgUnit2xY;
        const u2x = it.uv[2][0] * imgUnit2xX, u2y = it.uv[2][1] * imgUnit2xY;
        const srcTri = [[u0x, u0y], [u1x, u1y], [u2x, u2y]];
        const [ta, tb, tc, td, te, tf] = solveAffine(srcTri, dstTri);
        ctx.setTransform(ta, tb, tc, td, te, tf);
        const sx0 = Math.max(0, Math.floor(Math.min(u0x, u1x, u2x)) - 2);
        const sy0 = Math.max(0, Math.floor(Math.min(u0y, u1y, u2y)) - 2);
        const sx1 = Math.min(srcW, Math.ceil(Math.max(u0x, u1x, u2x)) + 2);
        const sy1 = Math.min(srcH, Math.ceil(Math.max(u0y, u1y, u2y)) + 2);
        if (sx1 > sx0 && sy1 > sy0) {
          ctx.drawImage(srcImg, sx0, sy0, sx1 - sx0, sy1 - sy0, sx0, sy0, sx1 - sx0, sy1 - sy0);
        } else {
          ctx.drawImage(srcImg, 0, 0);
        }
        if (shade < 0.98) {
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.fillStyle = `rgba(15, 23, 42, ${((1 - shade) * 0.75).toFixed(3)})`;
          ctx.fill();
        }
        if (tintColor) {
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.fillStyle = tintColor;
          ctx.fill();
        }
        ctx.restore();
      } else {
        ctx.beginPath();
        ctx.moveTo(dstTri[0][0], dstTri[0][1]);
        ctx.lineTo(dstTri[1][0], dstTri[1][1]);
        ctx.lineTo(dstTri[2][0], dstTri[2][1]);
        ctx.closePath();
        const r = Math.min(255, Math.round(242 * shade));
        const g = Math.min(255, Math.round(246 * shade));
        const b = Math.min(255, Math.round(251 * shade));
        const backCol = `rgb(${r},${g},${b})`;
        ctx.fillStyle = backCol;
        ctx.fill();
        ctx.lineWidth = 0.7;
        ctx.lineJoin = "round";
        ctx.strokeStyle = backCol;
        ctx.stroke();
        if (tintColor) {
          ctx.fillStyle = tintColor;
          ctx.fill();
        }
      }

      // Draw only structural outer/crease/grid borders
      const be = it.be;
      if (be[0] || be[1] || be[2]) {
        ctx.strokeStyle = (it.m || it.ps !== 0) ? "rgba(51, 65, 85, 0.65)" : "rgba(71, 85, 105, 0.45)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (let k = 0; k < 3; k++) {
          if (be[k]) {
            const aPt = dstTri[k];
            const bPt = dstTri[(k + 1) % 3];
            ctx.moveTo(aPt[0], aPt[1]);
            ctx.lineTo(bPt[0], bPt[1]);
          }
        }
        ctx.stroke();
      }
    }
    if (arc2dTuck && arcInsertIdx >= sorted.length) {
      drawCurved3DArrowJS(ctx, arc2dTuck, stepVis ? stepVis.stroke : "#059669", lw + 1.2);
    }

    // 3D creases mapped onto folded surface
    const isMvColored = step && ["cp_collapse", "weave_tuck", "miter_squash", "twist"].includes(step.fold_type);
    const creases2d = frame.creases2d || [];
    for (let i = 0; i < creases2d.length; i++) {
      const [q0, q1, pol] = creases2d[i];
      const segCol = isMvColored
        ? (pol === "V" ? "rgba(29, 78, 216, 0.94)" : "rgba(190, 18, 60, 0.94)")
        : (stepVis ? stepVis.stroke : "#1D4ED8");
      draw3DDashedLineJS(ctx, q0, q1, segCol, lw, pol === "V");
    }

    // 3D curved motion/tuck arrow + upward LIFT arrow
    if (frame.motionArc2d && !tuckUnderLifted) {
      drawCurved3DArrowJS(ctx, frame.motionArc2d, stepVis ? stepVis.stroke : "#1D4ED8", lw + 1.2);
    }
    if (frame.liftArrow2d) {
      const [la0, la1] = frame.liftArrow2d;
      const mid = [0.5 * (la0[0] + la1[0]), 0.5 * (la0[1] + la1[1])];
      drawCurved3DArrowJS(ctx, [la0, mid, la1], "rgba(15, 118, 110, 0.94)", Math.max(2.2, lw));
    }

    // Header badge
    ctx.save();
    ctx.font = "600 13px 'JetBrains Mono', monospace";
    ctx.fillStyle = simPalette.headerBadge;
    const viewMode = frame.foldsUnder ? "3D UNDERSIDE" : "3D VIEW";
    const stepTag = step
      ? `STEP ${step.step_index} (${stepVis.tag})`
      : `SOLVED (${tw}×${th})`;
    const pose = compare ? (afterCollapse ? "AFTER" : "BEFORE") : `${Math.round(frame.t * 100)}%`;
    ctx.fillText(`${viewMode} • ${stepTag} • ${pose}`, 20, 26);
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
    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const tw = d.target_w || d.target_size;
    const th = d.target_h || d.target_size;
    const sub = d.subgrid || 1;
    const simW = gw * sub;
    const simH = gh * sub;
    const cellPx = Math.min((W - 2 * pad) / gw, (H - 2 * pad) / gh);
    const boardW = cellPx * gw;
    const boardH = cellPx * gh;
    const offX = (W - boardW) / 2;
    const offY = (H - boardH) / 2;
    const unit2x = cellPx / (2 * sub);
    const imgUnit2xX = (img.naturalWidth || img.width) / (2 * simW);
    const imgUnit2xY = (img.naturalHeight || img.height) / (2 * simH);

    // Background reference grid
    const simPalette2d = getSimCanvasPalette(isDarkTheme());
    ctx.fillStyle = simPalette2d.canvasBg;
    ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = simPalette2d.grid2dStroke;
    ctx.lineWidth = 1;
    for (let k = 0; k <= gw; k++) {
      const x = offX + k * cellPx;
      ctx.beginPath();
      ctx.moveTo(x, offY);
      ctx.lineTo(x, offY + boardH);
      ctx.stroke();
    }
    for (let k = 0; k <= gh; k++) {
      const y = offY + k * cellPx;
      ctx.beginPath();
      ctx.moveTo(offX, y);
      ctx.lineTo(offX + boardW, y);
      ctx.stroke();
    }

    const gSteps = getGuideSteps(d);
    const gStates = getGuideStates(d);
    const stepStates = gStates[state.simStep];
    const step0 = gStates[0];

    // Sort triangles from back-to-front relative to viewer
    // Normal view (Front): draw z ascending (0 -> max), top is highest z, Side A visible when nz == +1
    // Flipped view (Reverse): mirror X across sheet center (2*W - x) and draw z descending (max -> 0), Side A visible when nz == -1!
    const ordered = [...stepStates].sort((a, b) => (state.flipBack ? b.z - a.z : a.z - b.z));

    const mapVertCanvas = ([vx, vy]) => {
      const mx = state.flipBack ? 2 * simW - vx : vx;
      return [offX + mx * unit2x, offY + vy * unit2x];
    };

    const nextStep = state.simStep < gSteps.length ? gSteps[state.simStep] : null;
    const nextVis = nextStep ? stepVisuals(nextStep) : null;
    const hideMovingTint = nextStep && (nextStep.fold_type === "precrease" || nextStep.fold_type === "turn_over" || nextStep.fold_type === "rotate");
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
        const srcTri = step0[ts.tri_id].verts_2x.map(([ux, uy]) => [ux * imgUnit2xX, uy * imgUnit2xY]);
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
      ctx.strokeStyle = sub > 1 ? "rgba(71, 85, 105, 0.12)" : "rgba(71, 85, 105, 0.28)";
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

    // Draw active crease line(s) or turn-over / rotate icon when viewing Front before a fold
    if (nextStep && nextVis && !state.flipBack) {
      if (nextStep.fold_type === "turn_over" || nextStep.fold_type === "rotate") {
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
        const cp = nextStep.compound_params || {};
        ctx.save();
        ctx.lineCap = "round";
        ctx.lineJoin = "round";

        if (nextStep.fold_type === "turn_over") {
          const kMod = ((Number(cp.rot_k || 0) % 4) + 4) % 4;
          const axLen = rad * 0.72;
          let ax0, ax1;
          if (kMod === 0) {
            ax0 = [fCx, fCy - axLen];
            ax1 = [fCx, fCy + axLen];
          } else if (kMod === 2) {
            ax0 = [fCx - axLen, fCy + rad * 0.25];
            ax1 = [fCx + axLen, fCy + rad * 0.25];
          } else if (kMod === 1) {
            const d = axLen * 0.72;
            ax0 = [fCx - d, fCy + d];
            ax1 = [fCx + d, fCy - d];
          } else {
            const d = axLen * 0.72;
            ax0 = [fCx - d, fCy - d];
            ax1 = [fCx + d, fCy + d];
          }
          ctx.beginPath();
          ctx.moveTo(ax0[0], ax0[1]);
          ctx.lineTo(ax1[0], ax1[1]);
          ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
          ctx.lineWidth = 6;
          ctx.stroke();
          ctx.strokeStyle = "#FFFFFF";
          ctx.lineWidth = 2.5;
          ctx.stroke();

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
        } else {
          const rotDeg = Number(cp.rot_deg || 180);
          const ccw = rotDeg < 0;
          const startAng = ((ccw ? -50 : -130) * Math.PI) / 180;
          const sweepDeg = ccw ? -235 : (Math.abs(rotDeg) === 180 ? 245 : 235);
          const endAng = startAng + (sweepDeg * Math.PI) / 180;
          ctx.beginPath();
          ctx.arc(fCx, fCy, rad * 0.94, startAng, endAng, ccw);
          ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
          ctx.lineWidth = 8.5;
          ctx.stroke();
          ctx.strokeStyle = "#FFFFFF";
          ctx.lineWidth = 4;
          ctx.stroke();

          const rRot = rad * 0.94;
          const ex = fCx + rRot * Math.cos(endAng);
          const ey = fCy + rRot * Math.sin(endAng);
          const tanA = endAng + (ccw ? -Math.PI / 2 : Math.PI / 2);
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

          if (rotDeg !== 0) {
            ctx.font = `800 ${Math.max(14, Math.round(rad * 0.55))}px 'JetBrains Mono', monospace`;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            const lbl = `${Math.abs(rotDeg)}°`;
            ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
            ctx.lineWidth = 4.5;
            ctx.strokeText(lbl, fCx, fCy);
            ctx.fillStyle = "#FFFFFF";
            ctx.fillText(lbl, fCx, fCy);
          }
        }
        ctx.restore();
      } else {
        if (nextStep.hidden_edges && nextStep.hidden_edges.length > 0) {
          ctx.save();
          ctx.lineCap = "round";
          nextStep.hidden_edges.forEach(([p0, p1]) => {
            const hx0 = offX + p0[0] * cellPx;
            const hy0 = offY + p0[1] * cellPx;
            const hx1 = offX + p1[0] * cellPx;
            const hy1 = offY + p1[1] * cellPx;
            ctx.beginPath();
            ctx.moveTo(hx0, hy0);
            ctx.lineTo(hx1, hy1);
            ctx.setLineDash([2, 6]);
            ctx.strokeStyle = "rgba(255, 255, 255, 0.45)";
            ctx.lineWidth = 3.2;
            ctx.stroke();
            ctx.strokeStyle = "rgba(51, 65, 85, 0.52)";
            ctx.lineWidth = 1.8;
            ctx.stroke();
          });
          ctx.restore();
        }

        const pkt = nextStep.pocket_outline;
        if (pkt) {
          if (pkt.slots && pkt.slots.length > 0) {
            ctx.save();
            ctx.fillStyle = nextVis.tint;
            pkt.slots.forEach((triPts) => {
              if (!triPts || triPts.length < 3) return;
              ctx.beginPath();
              ctx.moveTo(offX + triPts[0][0] * cellPx, offY + triPts[0][1] * cellPx);
              ctx.lineTo(offX + triPts[1][0] * cellPx, offY + triPts[1][1] * cellPx);
              ctx.lineTo(offX + triPts[2][0] * cellPx, offY + triPts[2][1] * cellPx);
              ctx.closePath();
              ctx.fill();
            });
            ctx.restore();
          }

          const pktLines = [...(pkt.boundary_edges || []), ...(pkt.buried_creases || [])];
          if (pktLines.length > 0) {
            ctx.save();
            ctx.lineCap = "round";
            ctx.setLineDash([3, 7]);
            pktLines.forEach(([p0, p1]) => {
              const px0 = offX + p0[0] * cellPx;
              const py0 = offY + p0[1] * cellPx;
              const px1 = offX + p1[0] * cellPx;
              const py1 = offY + p1[1] * cellPx;
              ctx.beginPath();
              ctx.moveTo(px0, py0);
              ctx.lineTo(px1, py1);
              ctx.strokeStyle = "rgba(255, 255, 255, 0.80)";
              ctx.lineWidth = 4.6;
              ctx.stroke();
              ctx.strokeStyle = nextVis.stroke;
              ctx.lineWidth = 2.6;
              ctx.stroke();
            });
            ctx.restore();
          }
        }

        const segs =
          nextStep.crease_segments && nextStep.crease_segments.length > 0
            ? nextStep.crease_segments.map((s) => ({ p0: s[0], p1: s[1], pol: s[2] }))
            : [{ p0: nextStep.crease_line[0], p1: nextStep.crease_line[1], pol: nextStep.valley ? "V" : "M" }];
        const isMvColored = ["cp_collapse", "precrease", "weave_tuck", "miter_squash"].includes(nextStep.fold_type);

        segs.forEach((seg, sIdx) => {
          const x0 = offX + seg.p0[0] * cellPx;
          const y0 = offY + seg.p0[1] * cellPx;
          const x1 = offX + seg.p1[0] * cellPx;
          const y1 = offY + seg.p1[1] * cellPx;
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
    ctx.fillStyle = simPalette2d.badge2d;
    const viewLabel = state.flipBack ? "REVERSE VIEW (FLIPPED)" : "FRONT VIEW";
    const stepLabel =
      state.simStep === gSteps.length
        ? `SOLVED (${tw}×${th}) • ${viewLabel}`
        : `STEP ${state.simStep} OF ${gSteps.length} • ${viewLabel}`;
    ctx.fillText(stepLabel, pad, 26);
    ctx.restore();
  }

  function buildStepList() {
    const d = state.design;
    if (!d) return;
    const tw = d.target_w || d.target_size;
    const th = d.target_h || d.target_size;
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
      <span class="step-badge done">COMPLETED ${tw}×${th} ${tw === th ? "SQUARE" : "RECTANGLE"}</span>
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
    afterCollapse = false;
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
      if (state.simStep >= total) {
        stopPlayback();
      }
      syncStepSelection();
    }, 950);
  }

  function syncHalfGridAvailability() {
    syncHalfGridControl(selectGrid.value, chkHalfGrid);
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
      syncHalfGridAvailability();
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

  selectGrid.addEventListener("change", () => {
    syncHalfGridAvailability();
    generatePuzzle();
  });
  selectPaper.addEventListener("change", () => generatePuzzle());
  chkDiagonal.addEventListener("change", () => generatePuzzle());
  chkAdvanced.addEventListener("change", () => generatePuzzle());
  chkHalfGrid.addEventListener("change", () => generatePuzzle());
  if (chkAdversarial) {
    chkAdversarial.addEventListener("change", () => generatePuzzle());
  }
  chkDuplex.addEventListener("change", () => generatePuzzle());
  chkSolution.addEventListener("change", () => generatePuzzle());
  if (chkImageOrient) {
    chkImageOrient.addEventListener("change", () => generatePuzzle());
  }
  if (chkTileMarks) {
    chkTileMarks.addEventListener("change", () => generatePuzzle());
  }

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
  for (const button of [collapseBefore, collapseAfter]) {
    button.addEventListener("click", () => {
      stopPlayback();
      afterCollapse = button === collapseAfter;
      renderSimulatorCanvas();
    });
  }
  if (range3dProgress) {
    range3dProgress.addEventListener("pointerdown", () => {
      state.scrubbing3d = true;
    });
    range3dProgress.addEventListener("input", () => {
      state.scrubbing3d = true;
      const pct = Number(range3dProgress.value);
      state.progress3d = pct / 100;
      if (lbl3dProgress) lbl3dProgress.textContent = `${pct}%`;
      const isHeavy = state.last3dTriCount > HEAVY_MESH_TRI_LIMIT;
      scheduleRenderSimulatorCanvas(isHeavy);
    });
    const endScrub3d = () => {
      if (!state.scrubbing3d) return;
      state.scrubbing3d = false;
      scheduleRenderSimulatorCanvas(false);
    };
    range3dProgress.addEventListener("change", endScrub3d);
    range3dProgress.addEventListener("pointerup", endScrub3d);
    range3dProgress.addEventListener("pointercancel", endScrub3d);
  }
  if (btnReset3dCam) {
    btnReset3dCam.addEventListener("click", () => {
      state.userOrbited3d = false;
      state.scrubbing3d = false;
      state.camAz = state.lastAutoAz;
      state.camEl = state.lastAutoEl;
      state.progress3d = 0.38;
      if (range3dProgress) range3dProgress.value = "38";
      if (lbl3dProgress) lbl3dProgress.textContent = "38%";
      renderSimulatorCanvas();
    });
  }
  simCanvas.addEventListener("pointerdown", (e) => {
    if (!state.view3d) return;
    e.preventDefault();
    if (!state.userOrbited3d) {
      state.camAz = state.lastAutoAz;
      state.camEl = state.lastAutoEl;
    }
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
    state.userOrbited3d = true;
    state.camAz = Math.max(-175, Math.min(175, state.camAz - dx * 0.45));
    state.camEl = Math.max(12, Math.min(82, state.camEl + dy * 0.35));
    const isHeavy = state.last3dTriCount > HEAVY_MESH_TRI_LIMIT;
    scheduleRenderSimulatorCanvas(isHeavy);
  });
  const endDrag3d = () => {
    if (!state.dragging3d) return;
    state.dragging3d = false;
    scheduleRenderSimulatorCanvas(false);
  };
  simCanvas.addEventListener("pointerup", endDrag3d);
  simCanvas.addEventListener("pointercancel", endDrag3d);

  async function switchEngineMode(nextMode) {
    if (nextMode === "server" && state.serverDefinitiveStatic) return;
    if (state.engineMode === nextMode) return;
    if (state.busy && state.engineMode === "wasm") {
      state.activeGenToken += 1;
      terminateWasmWorker("Switched generation engine.", { cancelled: true });
      state.busy = false;
      btnGenerate.disabled = false;
      btnGenerate.textContent = "Regenerate Puzzle";
      if (btnCancelGen) btnCancelGen.hidden = true;
    } else if (state.busy) {
      return;
    }
    if (nextMode === "server" && !state.serverAvailable) {
      showError("");
      showStatus("Checking Python server availability...", { active: true });
      const probe = await probeServerSamples(5000);
      state.serverAvailable = probe.serverOk;
      state.serverDefinitiveStatic = probe.definitiveStatic;
      state.samplesList = probe.samples;
      renderSampleButtons();
      updateRuntimeUi();
      if (!probe.serverOk) {
        showStatus("");
        showError(
          probe.definitiveStatic
            ? "Static bundle mode: Python server backend is unavailable."
            : "Python server is currently busy or unreachable; please retry."
        );
        return;
      }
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
      if (!state.busy || state.engineMode !== "wasm" || state.wasmExecMode === "main-thread") return;
      state.activeGenToken += 1;
      terminateWasmWorker("Cancelled by user.", { cancelled: true });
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

  function applyTheme(theme, { persist = false } = {}) {
    const resolved = theme === "dark" ? "dark" : "light";
    if (document.documentElement) {
      document.documentElement.dataset.theme = resolved;
    }
    if (persist) {
      writeStoredTheme(resolved);
    }
    if (btnThemeToggle) {
      const dark = resolved === "dark";
      btnThemeToggle.setAttribute("aria-pressed", dark ? "true" : "false");
      btnThemeToggle.setAttribute(
        "aria-label",
        dark ? "Switch to light mode" : "Switch to dark mode"
      );
      btnThemeToggle.title = dark ? "Switch to light mode" : "Switch to dark mode";
      const lbl = btnThemeToggle.querySelector(".theme-toggle-label");
      if (lbl) lbl.textContent = dark ? "Light" : "Dark";
    }
    if (state.design && state.unfoldedCleanImg) {
      renderSimulatorCanvas();
    }
  }

  function initTheme() {
    applyTheme(resolveTheme(readStoredTheme(), systemPrefersDark()), { persist: false });
    if (btnThemeToggle) {
      btnThemeToggle.addEventListener("click", () => {
        applyTheme(isDarkTheme() ? "light" : "dark", { persist: true });
      });
    }
    if (window.matchMedia) {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      const onSystemThemeChange = (e) => {
        if (readStoredTheme() === null) {
          applyTheme(e.matches ? "dark" : "light", { persist: false });
        }
      };
      if (typeof mq.addEventListener === "function") {
        mq.addEventListener("change", onSystemThemeChange);
      } else if (typeof mq.addListener === "function") {
        mq.addListener(onSystemThemeChange);
      }
    }
  }

  // Boot
  initTheme();
  syncHalfGridAvailability();
  ensureMainRustWasm().catch(() => {});
  initSamplesAndEngine().then(() => generatePuzzle());
})();
