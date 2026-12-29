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

  const LAYER_STEP_3D = 0.038;
  const BASE_HOVER_3D = 0.05;
  const HEAVY_MESH_TRI_LIMIT = 384;
  const MC_PANEL_REPAIR_STRAIN = 0.04;  // Post-GS repair band, independent of final smoothing
  const MC_PANEL_MIN_STRAIN = 0.04;  // Finish floor protects already relaxed panels
  const MC_PANEL_MAX_STRAIN = 0.25;
  const MC_PANEL_STRAIN_FACTOR = 0.95;
  const MC_PANEL_FINISH_STIFFNESS = 0.5;
  const MC_PANEL_FINISH_PASSES = 8;  // Reconcile rendered panel normals and edge lengths
  const MC_STRIP_EDGE_STIFFNESS = 0.8;
  const MC_STRIP_EDGE_MIN = 0.91;
  const MC_STRIP_EDGE_MAX = 1.18;
  const MC_STRIP_COMPRESSION_LIMIT = 0.75;
  const MC_STRIP_RECOVERY_SPAN = 0.02;
  const MC_STRIP_RECOVERY_MIN = 0.95;
  const MC_FIT_EDGE_STIFFNESS = 0.3;
  const MC_FIT_WEIGHT = 0.5;
  const MC_ANCHORED_FIT_WEIGHT = 0.6;
  const MC_FIT_STRIP_WEIGHT = 0.2;
  const MC_FIT_PERIOD = 3;
  const MC_FIT_SETTLE = 6;
  const MC_FIT_MIN_AREA = 1e-6;
  const MC_FIT_PIN_STRAIN = 0.05;
  const MC_PANEL_PASSES = 3;  // Spread midpoint corrections across adjacent cells
  const MC_PANEL_STIFFNESS = 0.9;  // Leave some freedom at shared hinges
  const MC_CP_PANEL_STIFFNESS = 0.575;  // Balance the single collapse pass against edge lengths
  const MC_POCKET_PANEL_STIFFNESS = 0.02;  // Preserve overlap at stationary pockets
  const MC_CORRIDOR_PANEL_STIFFNESS = 0.2;  // Allow stacked layers to exchange order
  const MC_PANEL_BEND_STIFFNESS = 0.14;  // Correct normal error separately from strain
  const MC_PANEL_EDGE_STIFFNESS = 0.10;  // Limit strain between midpoint sweeps
  const MC_PANEL_FINAL_STIFFNESS = 0.8;  // Restore lengths without undoing the panel solve
  const MC_PANEL_STRAIN_LIMIT = 0.10;  // Avoid disturbing edges within ten percent of rest length
  const MC_PANEL_RELEASE_START = 0.90;  // Release shared midpoints before ranks settle
  const MC_PANEL_ITERATIONS = 44;  // Give competing length and midpoint constraints time to converge
  const MC_POCKET_STRAIN_MIN = 0.85;  // Allow compression at pinned pocket corners
  const MC_POCKET_STRAIN_MAX = 1.30;  // Leave room for pocket clearance
  const MC_PBD_ITERATIONS = 22;
  const MC_EDGE_STIFFNESS = 0.68;
  const MC_CP_POST_GS_MAX_STAT_PASSES = 10;
  const MC_CP_POST_GS_STAT_PEN_TOL = 0.005;
  const MC_CP_POST_GS_STAT_DELTA_TOL = 1e-4;
  const MC_CP_STAT_PKT_SKIRT = 0.18;
  const MC_CP_STAT_PKT_SLOPE = 1.5;
  const MC_FOLD_PAIR_STIFFNESS = 0.50;
  const MC_ARCH_SCALE = 0.96;
  const MC_ROT_Z_SCALE = 0.42;
  const MC_TRANSLATE_LIFT = 0.12;
  const UNDERSIDE_MC_FOLD_TYPES_3D = new Set(["miter_squash", "squash", "swivel", "waterbomb"]);
  const MC_POCKET_PBD_ITERATIONS = 60;
  const MC_POCKET_FP_STIFFNESS = 0.85;
  const MC_POCKET_PEEL_SLOPE = 0.65;
  const MC_CP_POCKET_PEEL_SLOPE = 0.80;
  const MC_CP_POCKET_HINGE_RAD = (40.0 * Math.PI) / 180.0;
  const MC_POCKET_MAX_PEEL = 0.18;
  const MC_POCKET_FALLBACK_LIFT = 0.35;
  const MC_POCKET_Z_SEP_FRAC = 0.30;
  const MC_MOV_MOV_Z_SEP_FRAC = 0.85;
  const MC_CORRIDOR_BOUND_PASSES = 24;  // Final pair and bound projections after landing
  const MC_CORRIDOR_OPEN_END = 0.05;  // Progress by which rank adjustment and pocket opening finish
  const MC_CORRIDOR_ENTRY_END = 0.45;  // Progress where pre-fold spacing finishes shrinking
  const MC_CORRIDOR_PRE_SCALE = 1 / Math.sqrt(3);  // Pre-fold rank scale to avoid a midpoint tie
  const MC_CORRIDOR_SEAM_ACCEL = 4;  // Close the seam before free paths finish converging
  const MC_CORRIDOR_MIN_LENGTH_SQ = 1e-10;  // Skip degenerate edges
  const MC_CORRIDOR_ALIGN_START = 0.72;  // Standard grid landing
  const MC_CORRIDOR_FINE_ALIGN_START = 0.61;
  const MC_CORRIDOR_FINE_SEED_START = 0.545;
  const MC_CORRIDOR_FINE_SEED_END = 0.605;
  const MC_CORRIDOR_FINE_SEED_FRAC = 0.4;  // Leave edge relaxation room to correct short edges
  const MC_CORRIDOR_ALIGN_END = 0.75;  // Standard rim aligned, hinged centers begin their ramp
  const MC_CORRIDOR_NORMAL_FRAC = 0.025;  // Horizontal offset per layer in units of layer thickness
  const MC_CORRIDOR_GAP_FRAC = 0.06;  // Nominal Z gap in layer units below which offsets engage
  const MC_CORRIDOR_CLAMP_FRAC = 0.01;  // Measured gap in layer units detecting co-clamped nodes
  const MC_MOV_MOV_XY_T_START = 0.75;
  const MC_MOV_MOV_XY_STIFFNESS = 0.65;
  const MC_MOV_MOV_Z_GS_ITERS = 12;
  const MC_GS_EDGE_STIFFNESS = 0.95;
  const MC_GS_EDGE_STRAIN_MIN = 0.92;
  const MC_GS_EDGE_STRAIN_MAX = 1.15;
  const MC_BELOW_LIFT_MAX_FRAC = 0.22;
  const MC_FP_XY_MAX = 0.08;
  const MC_SINK_OPEN_START = 0.35;
  const MC_SINK_ORDER_START = 0.48;
  const MC_SINK_LANDING = 0.60;
  const MC_POCKET_CAP_T_START = 0.55;
  const MC_POCKET_CAP_T_END = 0.75;
  const MC_PEEL_REFRESH_STRIDE = 10;
  const SQUASH_T_OPEN_3D = 0.12;
  const SQUASH_OPEN_RAD_3D = (108.0 * Math.PI) / 180.0;
  const SQUASH_ARC_RAD_3D = (48.0 * Math.PI) / 180.0;
  const SCC_MAX_PEEL_EDGES = 128;
  const SCC_TIER_TIE = 0;
  const SCC_TIER_RAY = 1;
  const SCC_TIER_PLANE = 2;
  const SCC_TIE_STACK_RANK = 0.0;
  const SCC_TIE_DRAW_PASS = 1.0;
  const OVERLAP_DEPTH_EPS = 1e-4;
  const COPLANAR_NORMAL_DOT = 0.999;
  const BBOX_OVERLAP_PAD = 1e-4;
  const MIN_OVERLAP_AREA2 = 1e-4;
  const MIN_TRI_AREA2_OVERLAP = 1e-6;
  const HINGED_FOLD_TYPES_3D = new Set(["weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"]);
  const DEFAULT_PROGRESS_3D = {
    weave_tuck: 0.28,
    pocket_tuck: 0.36,
    inside_reverse: 0.64,
    miter_squash: 0.35,
    squash: 0.38,
    swivel: 0.38,
    waterbomb: 0.40,
    sink: 0.42,
    twist: 0.42,
    cp_collapse: 0.38,
  };
  const _TOPO_ADJ_CACHE = new WeakMap();
  const _MC_CACHE = new WeakMap();
  const _STRUCT_EDGE_CACHE = new WeakMap();
  const _IMG_DOWNSAMPLE_CACHE = new WeakMap();

  function getTopoAdjCachedJS(step0) {
    let cached = _TOPO_ADJ_CACHE.get(step0);
    if (!cached) {
      cached = buildTopoAdjJS(step0);
      _TOPO_ADJ_CACHE.set(step0, cached);
    }
    return cached;
  }

  function triPosKey(ts) {
    return ts && Array.isArray(ts.pos_4x) && ts.pos_4x.length >= 2
      ? `${ts.pos_4x[0]},${ts.pos_4x[1]}`
      : `${Math.round(((ts.verts_2x[0][0] + ts.verts_2x[1][0] + ts.verts_2x[2][0]) * 2) / 3)},${Math.round(((ts.verts_2x[0][1] + ts.verts_2x[1][1] + ts.verts_2x[2][1]) * 2) / 3)}`;
  }

  function vSub3(a, b) {
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  }

  function vDot3(a, b) {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  }

  function vCross3(a, b) {
    return [
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0],
    ];
  }

  function vNorm3(a) {
    const m = Math.hypot(a[0], a[1], a[2]);
    if (m < 1e-12) return [0.0, 0.0, 1.0];
    return [a[0] / m, a[1] / m, a[2] / m];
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

  function buildTopoAdjJS(step0) {
    const numTris = step0.length;
    const adj = Array.from({ length: numTris }, () => []);
    const edges = [];
    const edgeTris = new Map();
    for (let i = 0; i < numTris; i++) {
      const ts = step0[i];
      const v = ts.verts_2x;
      for (let k = 0; k < 3; k++) {
        const a = v[k];
        const b = v[(k + 1) % 3];
        const le = a[0] < b[0] || (a[0] === b[0] && a[1] <= b[1]);
        const p0 = le ? a : b;
        const p1 = le ? b : a;
        const ek = `${p0[0]},${p0[1]}-${p1[0]},${p1[1]}`;
        let lst = edgeTris.get(ek);
        if (!lst) {
          lst = [];
          edgeTris.set(ek, lst);
        }
        lst.push(ts.tri_id);
      }
    }
    edgeTris.forEach((lst) => {
      if (lst.length === 2) {
        const t1 = Math.min(lst[0], lst[1]);
        const t2 = Math.max(lst[0], lst[1]);
        edges.push([t1, t2]);
        adj[t1].push(t2);
        adj[t2].push(t1);
      }
    });
    edges.sort((e1, e2) => (e1[0] - e2[0]) || (e1[1] - e2[1]));
    return { adj, edges };
  }

  function computeStructuralEdgesJS(stateArr, subgrid) {
    let subMap = _STRUCT_EDGE_CACHE.get(stateArr);
    if (!subMap) {
      subMap = new Map();
      _STRUCT_EDGE_CACHE.set(stateArr, subMap);
    }
    if (subMap.has(subgrid)) return subMap.get(subgrid);
    const numTris = stateArr.length;
    const edgeCounts = new Map();
    const triEdgeKeys = new Array(numTris);
    for (let i = 0; i < numTris; i++) {
      const ts = stateArr[i];
      const v = ts.verts_2x;
      const keys = [];
      for (let k = 0; k < 3; k++) {
        const a = v[k];
        const b = v[(k + 1) % 3];
        const le = a[0] < b[0] || (a[0] === b[0] && a[1] <= b[1]);
        const p0 = le ? a : b;
        const p1 = le ? b : a;
        const ek = `${ts.z}:${p0[0]},${p0[1]}-${p1[0]},${p1[1]}`;
        edgeCounts.set(ek, (edgeCounts.get(ek) || 0) + 1);
        keys.push(ek);
      }
      triEdgeKeys[ts.tri_id] = keys;
    }
    const unit2x = 2 * subgrid;
    const result = new Array(numTris);
    for (let i = 0; i < numTris; i++) {
      const ts = stateArr[i];
      const v = ts.verts_2x;
      const flags = [false, false, false];
      const keys = triEdgeKeys[ts.tri_id];
      for (let k = 0; k < 3; k++) {
        const p0 = v[k];
        const p1 = v[(k + 1) % 3];
        const isBoundary = edgeCounts.get(keys[k]) === 1;
        const isVisGrid =
          (p0[0] === p1[0] && p0[0] % unit2x === 0) ||
          (p0[1] === p1[1] && p0[1] % unit2x === 0);
        flags[k] = isBoundary || isVisGrid;
      }
      result[ts.tri_id] = flags;
    }
    subMap.set(subgrid, result);
    return result;
  }

  function localRanksJS(stateArr, zFn) {
    const stacks = new Map();
    for (let i = 0; i < stateArr.length; i++) {
      const ts = stateArr[i];
      const pk = triPosKey(ts);
      let stk = stacks.get(pk);
      if (!stk) {
        stk = [];
        stacks.set(pk, stk);
      }
      stk.push(ts);
    }
    const ranks = new Float64Array(stateArr.length);
    stacks.forEach((stk) => {
      stk.sort((a, b) => zFn(a) - zFn(b));
      for (let k = 0; k < stk.length; k++) {
        ranks[stk[k].tri_id] = k;
      }
    });
    return ranks;
  }

  function getHingeLineGridJS(step) {
    if (!step) return null;
    if (["H", "V", "D1", "D2"].includes(step.kind) && Array.isArray(step.crease_line)) {
      const cl = step.crease_line;
      if (Math.hypot(cl[1][0] - cl[0][0], cl[1][1] - cl[0][1]) > 1e-4) {
        return [[Number(cl[0][0]), Number(cl[0][1])], [Number(cl[1][0]), Number(cl[1][1])]];
      }
    }
    if (Array.isArray(step.crease_segments) && step.crease_segments.length > 0) {
      let best = null;
      let bestLen = -1;
      for (let i = 0; i < step.crease_segments.length; i++) {
        const seg = step.crease_segments[i];
        const len = Math.hypot(seg[1][0] - seg[0][0], seg[1][1] - seg[0][1]);
        if (len > bestLen) {
          bestLen = len;
          best = seg;
        }
      }
      if (best && bestLen > 1e-4) {
        return [[Number(best[0][0]), Number(best[0][1])], [Number(best[1][0]), Number(best[1][1])]];
      }
    }
    return null;
  }

  function earClipTriangulate2DJS(poly, vList) {
    const pts = poly.slice();
    if (pts.length < 3) return [];
    let area2 = 0.0;
    const m0 = pts.length;
    for (let i = 0; i < m0; i++) {
      const [x0, y0] = vList[pts[i]];
      const [x1, y1] = vList[pts[(i + 1) % m0]];
      area2 += x0 * y1 - x1 * y0;
    }
    if (area2 < 0.0) pts.reverse();

    const cross2 = (a, b, c) => {
      const [ax, ay] = vList[a];
      const [bx, by] = vList[b];
      const [cx, cy] = vList[c];
      return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
    };

    const ptInTri = (p, a, b, c) => {
      const [px, py] = vList[p];
      const [ax, ay] = vList[a];
      const [bx, by] = vList[b];
      const [cx, cy] = vList[c];
      return (
        (bx - ax) * (py - ay) - (by - ay) * (px - ax) >= -1e-9 &&
        (cx - bx) * (py - by) - (cy - by) * (px - bx) >= -1e-9 &&
        (ax - cx) * (py - cy) - (ay - cy) * (px - cx) >= -1e-9
      );
    };

    const tris = [];
    let guard = 0;
    while (pts.length > 3 && guard < 256) {
      guard += 1;
      let found = false;
      const m = pts.length;
      for (let i = 0; i < m; i++) {
        const iPrev = (i - 1 + m) % m;
        const iNext = (i + 1) % m;
        const a = pts[iPrev];
        const b = pts[i];
        const c = pts[iNext];
        if (cross2(a, b, c) <= 1e-9) continue;
        let inside = false;
        for (let j = 0; j < m; j++) {
          if (j === iPrev || j === i || j === iNext) continue;
          if (ptInTri(pts[j], a, b, c)) {
            inside = true;
            break;
          }
        }
        if (inside) continue;
        tris.push([a, b, c]);
        pts.splice(i, 1);
        found = true;
        break;
      }
      if (!found) break;
    }
    if (pts.length !== 3) return [];
    tris.push([pts[0], pts[1], pts[2]]);
    return tris;
  }

  function buildCoarseCpSolutionJS(preState, postState, topo, gxFn, gyFn, zPostFn) {
    const numTris = preState.length;
    if (numTris === 0) return null;
    let maxZPre = 0;
    for (let i = 0; i < numTris; i++) {
      if (preState[i].z > maxZPre) maxZPre = preState[i].z;
    }
    if (maxZPre !== 0) return null;

    const r5 = (v) => {
      const r = Math.round(v * 1e5) / 1e5;
      return r === 0 ? 0 : r;
    };

    const vPre = new Array(numTris);
    const vPost = new Array(numTris);
    const mot = new Array(numTris);
    for (let tid = 0; tid < numTris; tid++) {
      const v0 = preState[tid].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      const v1 = postState[tid].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      vPre[tid] = v0;
      vPost[tid] = v1;

      const dx0 = v0[1][0] - v0[0][0], dy0 = v0[1][1] - v0[0][1];
      const ex0 = v0[2][0] - v0[0][0], ey0 = v0[2][1] - v0[0][1];
      const det = dx0 * ey0 - dy0 * ex0;
      if (Math.abs(det) < 1e-9) return null;

      const dx1 = v1[1][0] - v1[0][0], dy1 = v1[1][1] - v1[0][1];
      const ex1 = v1[2][0] - v1[0][0], ey1 = v1[2][1] - v1[0][1];
      const a = Math.round((dx1 * ey0 - ex1 * dy0) / det) || 0;
      const b = Math.round((-dx1 * ex0 + ex1 * dx0) / det) || 0;
      const c = Math.round((dy1 * ey0 - ey1 * dy0) / det) || 0;
      const dd = Math.round((-dy1 * ex0 + ey1 * dx0) / det) || 0;
      const tx = r5(v1[0][0] - (a * v0[0][0] + b * v0[0][1]));
      const ty = r5(v1[0][1] - (c * v0[0][0] + dd * v0[0][1]));
      mot[tid] = { a, b, c, dd, tx, ty, key: `${a},${b},${c},${dd},${tx},${ty}` };
    }

    const fid = new Int32Array(numTris).fill(-1);
    const faces = [];
    for (let tid = 0; tid < numTris; tid++) {
      if (fid[tid] !== -1) continue;
      const cid = faces.length;
      const comp = [];
      const queue = [tid];
      fid[tid] = cid;
      const m0Key = mot[tid].key;
      const zp0 = preState[tid].z;
      const zq0 = postState[tid].z;
      while (queue.length > 0) {
        const u = queue.pop();
        comp.push(u);
        const nbs = topo.adj[u];
        for (let ni = 0; ni < nbs.length; ni++) {
          const nb = nbs[ni];
          if (
            fid[nb] === -1 &&
            mot[nb].key === m0Key &&
            preState[nb].z === zp0 &&
            postState[nb].z === zq0
          ) {
            fid[nb] = cid;
            queue.push(nb);
          }
        }
      }
      faces.push(comp);
    }

    if (faces.length < 2) return null;

    const idFaces = [];
    for (let fi = 0; fi < faces.length; fi++) {
      const m = mot[faces[fi][0]];
      if (m.a === 1 && m.b === 0 && m.c === 0 && m.dd === 1 && Math.abs(m.tx) < 1e-4 && Math.abs(m.ty) < 1e-4) {
        idFaces.push(fi);
      }
    }
    if (idFaces.length === 0) return null;
    let baseF = idFaces[0];
    for (let i = 1; i < idFaces.length; i++) {
      if (faces[idFaces[i]].length > faces[baseF].length) baseF = idFaces[i];
    }

    const fMot = faces.map((comp) => mot[comp[0]]);
    const fDet = fMot.map((m) => m.a * m.dd - m.b * m.c);
    const fZPost = faces.map((comp) => zPostFn(postState[comp[0]]));
    const zBasePost = fZPost[baseF];

    const fPolys = [];
    for (let fi = 0; fi < faces.length; fi++) {
      const comp = faces[fi];
      const dirEdges = new Map();
      for (let j = 0; j < comp.length; j++) {
        let pts = vPre[comp[j]];
        const ax = pts[0][0], ay = pts[0][1], bx = pts[1][0], by = pts[1][1], cx = pts[2][0], cy = pts[2][1];
        if ((bx - ax) * (cy - ay) - (by - ay) * (cx - ax) < 0.0) {
          pts = [pts[0], pts[2], pts[1]];
        }
        for (let k = 0; k < 3; k++) {
          const p0 = [r5(pts[k][0]), r5(pts[k][1])];
          const p1 = [r5(pts[(k + 1) % 3][0]), r5(pts[(k + 1) % 3][1])];
          const k0 = `${p0[0]},${p0[1]}`;
          const k1 = `${p1[0]},${p1[1]}`;
          const revKey = `${k1}->${k0}`;
          const revEntry = dirEdges.get(revKey);
          if (revEntry && revEntry.cnt > 0) {
            revEntry.cnt -= 1;
          } else {
            const fwdKey = `${k0}->${k1}`;
            let fwdEntry = dirEdges.get(fwdKey);
            if (!fwdEntry) {
              fwdEntry = { k0, k1, p0, cnt: 0 };
              dirEdges.set(fwdKey, fwdEntry);
            }
            fwdEntry.cnt += 1;
          }
        }
      }
      const nxt = new Map();
      const ptsMap = new Map();
      for (const entry of dirEdges.values()) {
        if (entry.cnt > 1) return null;
        if (entry.cnt === 1) {
          if (nxt.has(entry.k0)) return null;
          nxt.set(entry.k0, entry.k1);
          ptsMap.set(entry.k0, entry.p0);
        }
      }
      if (nxt.size < 3) return null;
      let start = null;
      let startPt = null;
      nxt.forEach((_, k0) => {
        const p = ptsMap.get(k0);
        if (start === null || p[0] < startPt[0] || (p[0] === startPt[0] && p[1] < startPt[1])) {
          start = k0;
          startPt = p;
        }
      });
      const loopKeys = [start];
      let cur = nxt.get(start);
      while (cur !== undefined && cur !== start && loopKeys.length <= nxt.size + 1) {
        loopKeys.push(cur);
        cur = nxt.get(cur);
      }
      if (cur !== start || loopKeys.length !== nxt.size) return null;
      fPolys.push(loopKeys.map((k) => ({ key: k, pt: ptsMap.get(k) })));
    }

    const ptFaces = new Map();
    for (let fi = 0; fi < fPolys.length; fi++) {
      const loop = fPolys[fi];
      for (let i = 0; i < loop.length; i++) {
        let s = ptFaces.get(loop[i].key);
        if (!s) {
          s = new Set();
          ptFaces.set(loop[i].key, s);
        }
        s.add(fi);
      }
    }

    const corners = new Map();
    for (let fi = 0; fi < fPolys.length; fi++) {
      const loop = fPolys[fi];
      const m = loop.length;
      for (let i = 0; i < m; i++) {
        const pPrev = loop[(i - 1 + m) % m].pt;
        const pCur = loop[i];
        const pNext = loop[(i + 1) % m].pt;
        const v1x = pCur.pt[0] - pPrev[0], v1y = pCur.pt[1] - pPrev[1];
        const v2x = pNext[0] - pCur.pt[0], v2y = pNext[1] - pCur.pt[1];
        if (Math.abs(v1x * v2y - v1y * v2x) > 1e-6 || ptFaces.get(pCur.key).size >= 3) {
          corners.set(pCur.key, pCur.pt);
        }
      }
    }

    const vEntries = Array.from(corners.entries()).sort((a, b) =>
      a[1][0] !== b[1][0] ? a[1][0] - b[1][0] : a[1][1] - b[1][1]
    );
    const vList = vEntries.map((e) => e[1]);
    const vIdx = new Map(vEntries.map((e, idx) => [e[0], idx]));
    const polysIdx = fPolys.map((loop) =>
      loop.filter((item) => vIdx.has(item.key)).map((item) => vIdx.get(item.key))
    );
    if (polysIdx.some((poly) => poly.length < 3)) return null;

    const edgeToFaces = new Map();
    for (let fi = 0; fi < polysIdx.length; fi++) {
      const pidx = polysIdx[fi];
      const m = pidx.length;
      for (let i = 0; i < m; i++) {
        const aI = pidx[i];
        const bI = pidx[(i + 1) % m];
        const va = Math.min(aI, bI);
        const vb = Math.max(aI, bI);
        const ek = `${va},${vb}`;
        let lst = edgeToFaces.get(ek);
        if (!lst) {
          lst = [];
          edgeToFaces.set(ek, lst);
        }
        lst.push(fi);
      }
    }

    const creases = new Map();
    const vCreases = Array.from({ length: vList.length }, () => []);
    for (const [ek, flist] of edgeToFaces.entries()) {
      if (flist.length > 2) return null;
      if (flist.length === 2) {
        const [f1, f2] = flist;
        const z1 = fZPost[f1];
        const z2 = fZPost[f2];
        const pol = fDet[f1] === 1 ? (z2 > z1 ? 1 : -1) : (z1 > z2 ? 1 : -1);
        const parts = ek.split(",");
        const va = Number(parts[0]);
        const vb = Number(parts[1]);
        creases.set(ek, { va, vb, f1, f2, pol });
        vCreases[va].push(ek);
        vCreases[vb].push(ek);
      }
    }

    // 90-degree orthogonal degree-4 vertex scheduling: same-polarity opposite pair leads
    const creasePhase = new Map();
    for (let vi = 0; vi < vList.length; vi++) {
      const elist = vCreases[vi];
      if (elist.length !== 4) continue;
      const pv = vList[vi];
      const dirs = [];
      for (let j = 0; j < elist.length; j++) {
        const ek = elist[j];
        const crObj = creases.get(ek);
        const other = crObj.va === vi ? crObj.vb : crObj.va;
        const po = vList[other];
        const dx = po[0] - pv[0];
        const dy = po[1] - pv[1];
        const dm = Math.hypot(dx, dy) || 1.0;
        dirs.push([Math.atan2(dy, dx), dx / dm, dy / dm, ek, crObj.pol]);
      }
      dirs.sort((a, b) => a[0] - b[0]);
      const d01 = Math.abs(dirs[0][1] * dirs[1][1] + dirs[0][2] * dirs[1][2]);
      const d02 = dirs[0][1] * dirs[2][1] + dirs[0][2] * dirs[2][2];
      const d13 = dirs[1][1] * dirs[3][1] + dirs[1][2] * dirs[3][2];
      if (d01 < 1e-4 && d02 < -0.999 && d13 < -0.999) {
        const p02Same = dirs[0][4] === dirs[2][4];
        const p13Same = dirs[1][4] === dirs[3][4];
        if (p02Same && !p13Same) {
          creasePhase.set(dirs[0][3], 0.0);
          creasePhase.set(dirs[2][3], 0.0);
          creasePhase.set(dirs[1][3], 1.0);
          creasePhase.set(dirs[3][3], 1.0);
        } else if (p13Same && !p02Same) {
          creasePhase.set(dirs[1][3], 0.0);
          creasePhase.set(dirs[3][3], 0.0);
          creasePhase.set(dirs[0][3], 1.0);
          creasePhase.set(dirs[2][3], 1.0);
        }
      }
    }
    for (let vi = 0; vi < vList.length; vi++) {
      const elist = vCreases[vi];
      if (elist.length < 4) continue;
      const pv = vList[vi];
      const vdirs = [];
      for (let j = 0; j < elist.length; j++) {
        const ek = elist[j];
        const crObj = creases.get(ek);
        const other = crObj.va === vi ? crObj.vb : crObj.va;
        const po = vList[other];
        const dx = po[0] - pv[0];
        const dy = po[1] - pv[1];
        const dm = Math.hypot(dx, dy) || 1.0;
        vdirs.push([dx / dm, dy / dm, ek, crObj.pol]);
      }
      for (let i = 0; i < vdirs.length; i++) {
        for (let j = i + 1; j < vdirs.length; j++) {
          if (vdirs[i][0] * vdirs[j][0] + vdirs[i][1] * vdirs[j][1] < -0.999 && vdirs[i][3] !== vdirs[j][3]) {
            if (!creasePhase.has(vdirs[i][2])) creasePhase.set(vdirs[i][2], 0.25);
            if (!creasePhase.has(vdirs[j][2])) creasePhase.set(vdirs[j][2], 0.25);
          }
        }
      }
    }
    creases.forEach((_, ek) => {
      if (!creasePhase.has(ek)) creasePhase.set(ek, -1.0);
    });
    let hasDeg5 = false;
    vCreases.forEach((elist) => { if (elist.length >= 5) hasDeg5 = true; });
    let hasCrossBase = false;
    creases.forEach((crObj) => {
      if ((fZPost[crObj.f1] - zBasePost) * (fZPost[crObj.f2] - zBasePost) < 0) hasCrossBase = true;
    });
    let wrapPhase = null;
    if (hasDeg5 && hasCrossBase) {
      // Close above-base and below-base sub-packets before wrap-around creases
      // that bridge opposite sides of baseF, preventing cross-base piercing.
      wrapPhase = new Map();
      creases.forEach((crObj, ek) => {
        wrapPhase.set(
          ek,
          (fZPost[crObj.f1] - zBasePost) * (fZPost[crObj.f2] - zBasePost) < 0 ? 1.5 : 0.0,
        );
      });
    }

    const coarseTris = [];
    const faceCtris = Array.from({ length: faces.length }, () => []);
    for (let fi = 0; fi < polysIdx.length; fi++) {
      const ect = earClipTriangulate2DJS(polysIdx[fi], vList);
      if (ect.length !== polysIdx[fi].length - 2) return null;
      for (let j = 0; j < ect.length; j++) {
        const [aI, bI, cI] = ect[j];
        const ti = coarseTris.length;
        coarseTris.push([aI, bI, cI, fi]);
        faceCtris[fi].push(ti);
      }
    }

    const cEdges = new Map();
    const triByEdge = new Map();
    for (let ti = 0; ti < coarseTris.length; ti++) {
      const [aI, bI, cI, fi] = coarseTris[ti];
      const verts = [aI, bI, cI];
      for (let k = 0; k < 3; k++) {
        const uI = verts[k];
        const vI = verts[(k + 1) % 3];
        const wI = verts[(k + 2) % 3];
        const ek = `${Math.min(uI, vI)},${Math.max(uI, vI)}`;
        if (!cEdges.has(ek)) {
          const pu = vList[uI];
          const pv = vList[vI];
          cEdges.set(ek, { aI: Math.min(uI, vI), bI: Math.max(uI, vI), l0: Math.hypot(pv[0] - pu[0], pv[1] - pu[1]) });
        }
        let inc = triByEdge.get(ek);
        if (!inc) {
          inc = [];
          triByEdge.set(ek, inc);
        }
        inc.push([ti, uI, vI, wI, fi]);
      }
    }

    const hingeSpecs = [];
    for (const [ek, inc] of triByEdge.entries()) {
      if (inc.length > 2) return null;
      if (inc.length !== 2) continue;
      const [, u1, v1, w1, f1] = inc[0];
      const [, u2, v2, w2, f2] = inc[1];
      if (!(u2 === v1 && v2 === u1)) return null;
      const isCr = f1 !== f2;
      let pol = 0;
      let hingeEk = null;
      if (isCr) {
        const crObj = creases.get(ek);
        if (!crObj) return null;
        pol = crObj.pol;
        hingeEk = ek;
      } else {
        const wa = Math.min(w1, w2);
        const wb = Math.max(w1, w2);
        const ck = `${wa},${wb}`;
        if (!cEdges.has(ck)) {
          const pw1 = vList[w1];
          const pw2 = vList[w2];
          cEdges.set(ck, { aI: wa, bI: wb, l0: Math.hypot(pw2[0] - pw1[0], pw2[1] - pw1[1]) });
        }
      }
      hingeSpecs.push([u1, v1, w1, w2, pol, isCr, hingeEk]);
    }

    const fineBary = new Array(numTris);
    for (let tid = 0; tid < numTris; tid++) {
      const fi = fid[tid];
      const ctrisF = faceCtris[fi];
      const bTri = new Array(3);
      for (let k = 0; k < 3; k++) {
        const [px, py] = vPre[tid][k];
        let best = null;
        let bestMin = -1e9;
        for (let j = 0; j < ctrisF.length; j++) {
          const [aI, bI, cI] = coarseTris[ctrisF[j]];
          const [ax, ay] = vList[aI];
          const [bx, by] = vList[bI];
          const [cx, cy] = vList[cI];
          const den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy);
          if (Math.abs(den) < 1e-12) continue;
          const wa = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / den;
          const wb = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / den;
          const wc = 1.0 - wa - wb;
          const mv = Math.min(wa, wb, wc);
          if (mv > bestMin) {
            bestMin = mv;
            best = [aI, bI, cI, wa, wb, wc];
          }
        }
        if (best === null) return null;
        bTri[k] = best;
      }
      fineBary[tid] = bTri;
    }

    const baseVerts = new Set(polysIdx[baseF]);
    const edgeItems = Array.from(cEdges.values());
    const nSteps = 72;

    function runContinuation(phaseMap, fineLo, fineHi) {
      const hinges = hingeSpecs.map(([u1, v1, w1, w2, pol, isCr, hingeEk]) => [
        u1, v1, w1, w2, pol, isCr, hingeEk !== null ? phaseMap.get(hingeEk) : 0.0,
      ]);
      const pos = vList.map((v) => [v[0], v[1], 0.0]);
      const prevAng = new Float64Array(hinges.length);
      const keyframes = [pos.map((p) => [p[0], p[1], p[2]])];

      for (let stepI = 1; stepI <= nSteps; stepI++) {
        const tv = stepI / nSteps;
        const nIters = stepI >= nSteps - 4 ? 35 : 22;
        for (let it = 0; it < nIters; it++) {
          for (let hi = 0; hi < hinges.length; hi++) {
            const [uI, vI, w1, w2, pol, isCr, ph] = hinges[hi];
            const pu = pos[uI], pv = pos[vI], pw1 = pos[w1], pw2 = pos[w2];
            const ex = pv[0] - pu[0], ey = pv[1] - pu[1], ez = pv[2] - pu[2];
            const elen = Math.sqrt(ex * ex + ey * ey + ez * ez);
            if (elen < 1e-8) continue;
            const ehx = ex / elen, ehy = ey / elen, ehz = ez / elen;
            const p1x = pw1[0] - pu[0], p1y = pw1[1] - pu[1], p1z = pw1[2] - pu[2];
            const p2x = pw2[0] - pu[0], p2y = pw2[1] - pu[1], p2z = pw2[2] - pu[2];
            const n1x = ey * p1z - ez * p1y;
            const n1y = ez * p1x - ex * p1z;
            const n1z = ex * p1y - ey * p1x;
            const n2x = p2y * ez - p2z * ey;
            const n2y = p2z * ex - p2x * ez;
            const n2z = p2x * ey - p2y * ex;
            const l1 = Math.sqrt(n1x * n1x + n1y * n1y + n1z * n1z);
            const l2 = Math.sqrt(n2x * n2x + n2y * n2y + n2z * n2z);
            if (l1 < 1e-8 || l2 < 1e-8) continue;
            const u1x = n1x / l1, u1y = n1y / l1, u1z = n1z / l1;
            const u2x = n2x / l2, u2y = n2y / l2, u2z = n2z / l2;
            const crx = u1y * u2z - u1z * u2y;
            const cry = u1z * u2x - u1x * u2z;
            const crz = u1x * u2y - u1y * u2x;
            const sinA = -(crx * ehx + cry * ehy + crz * ehz);
            const cosA = Math.max(-1.0, Math.min(1.0, u1x * u2x + u1y * u2y + u1z * u2z));
            let raw = Math.atan2(sinA, cosA);
            while (raw - prevAng[hi] > Math.PI) raw -= 2.0 * Math.PI;
            while (raw - prevAng[hi] < -Math.PI) raw += 2.0 * Math.PI;
            prevAng[hi] = raw;

            let tgt = 0.0;
            if (pol !== 0) {
              let t0, t1;
              if (ph < -0.5) { t0 = 0.0; t1 = 0.45; }
              else if (ph <= 0.1) { t0 = 0.05; t1 = 0.60; }
              else if (ph >= 1.4) { t0 = 0.50; t1 = 0.82; }
              else if (ph >= 0.9) { t0 = 0.40; t1 = 0.88; }
              else { t0 = 0.05; t1 = 0.88; }
              const uu = Math.max(0.0, Math.min(1.0, (tv - t0) / (t1 - t0)));
              tgt = pol * (0.996 * Math.PI) * uu * uu * (3.0 - 2.0 * uu);
            }
            const err = tgt - raw;
            if (Math.abs(err) < 1e-6) continue;
            const stiff = isCr ? 0.30 : 0.72;
            const c1 = elen / l1;
            const c2 = elen / l2;
            const gw1x = c1 * u1x, gw1y = c1 * u1y, gw1z = c1 * u1z;
            const gw2x = c2 * u2x, gw2y = c2 * u2y, gw2z = c2 * u2z;
            const proj1 = (p1x * ehx + p1y * ehy + p1z * ehz) / elen;
            const proj2 = (p2x * ehx + p2y * ehy + p2z * ehz) / elen;
            const gvx = -proj1 * gw1x - proj2 * gw2x;
            const gvy = -proj1 * gw1y - proj2 * gw2y;
            const gvz = -proj1 * gw1z - proj2 * gw2z;
            const gux = -(1.0 - proj1) * gw1x - (1.0 - proj2) * gw2x;
            const guy = -(1.0 - proj1) * gw1y - (1.0 - proj2) * gw2y;
            const guz = -(1.0 - proj1) * gw1z - (1.0 - proj2) * gw2z;
            const wu = baseVerts.has(uI) ? 0.0 : 1.0;
            const wv = baseVerts.has(vI) ? 0.0 : 1.0;
            const ww1 = baseVerts.has(w1) ? 0.0 : 1.0;
            const ww2 = baseVerts.has(w2) ? 0.0 : 1.0;
            const denom =
              wu * (gux * gux + guy * guy + guz * guz) +
              wv * (gvx * gvx + gvy * gvy + gvz * gvz) +
              ww1 * (gw1x * gw1x + gw1y * gw1y + gw1z * gw1z) +
              ww2 * (gw2x * gw2x + gw2y * gw2y + gw2z * gw2z);
            if (denom < 1e-10) continue;
            const dAng = Math.max(-0.15, Math.min(0.15, err)) * stiff;
            const lam = dAng / denom;
            if (wu) { pu[0] += lam * gux; pu[1] += lam * guy; pu[2] += lam * guz; }
            if (wv) { pv[0] += lam * gvx; pv[1] += lam * gvy; pv[2] += lam * gvz; }
            if (ww1) { pw1[0] += lam * gw1x; pw1[1] += lam * gw1y; pw1[2] += lam * gw1z; }
            if (ww2) { pw2[0] += lam * gw2x; pw2[1] += lam * gw2y; pw2[2] += lam * gw2z; }
          }
          for (let ep = 0; ep < 5; ep++) {
            for (let ei = 0; ei < edgeItems.length; ei++) {
              const { aI, bI, l0 } = edgeItems[ei];
              const pa = pos[aI], pb = pos[bI];
              const dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
              const dl = Math.sqrt(dx * dx + dy * dy + dz * dz);
              if (dl < 1e-9) continue;
              const wa = baseVerts.has(aI) ? 0.0 : 1.0;
              const wb = baseVerts.has(bI) ? 0.0 : 1.0;
              if (wa + wb === 0.0) continue;
              const corr = (0.92 * ((dl - l0) / dl)) / (wa + wb);
              if (wa) { pa[0] += dx * corr; pa[1] += dy * corr; pa[2] += dz * corr; }
              if (wb) { pb[0] -= dx * corr; pb[1] -= dy * corr; pb[2] -= dz * corr; }
            }
          }
        }
        keyframes.push(pos.map((p) => [p[0], p[1], p[2]]));
      }

      const endKf = keyframes[keyframes.length - 1];
      for (const kfConv of [keyframes[65], endKf]) {
        let maxEndXy = 0.0;
        for (let fi = 0; fi < polysIdx.length; fi++) {
          const { a: aM, b: bM, c: cM, dd: dM, tx, ty } = fMot[fi];
          const poly = polysIdx[fi];
          for (let j = 0; j < poly.length; j++) {
            const vi = poly[j];
            const [x0, y0] = vList[vi];
            const ex = aM * x0 + bM * y0 + tx;
            const ey = cM * x0 + dM * y0 + ty;
            const pEnd = kfConv[vi];
            const errXy = Math.hypot(pEnd[0] - ex, pEnd[1] - ey);
            if (errXy > maxEndXy) maxEndXy = errXy;
          }
        }
        if (maxEndXy > 0.25) return null;
      }
      for (let ki = 1; ki < keyframes.length; ki++) {
        const kf = keyframes[ki];
        for (let ei = 0; ei < edgeItems.length; ei++) {
          const { aI, bI, l0 } = edgeItems[ei];
          if (l0 <= 1e-6) continue;
          const pa = kf[aI];
          const pb = kf[bI];
          const dl = Math.hypot(pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]);
          if (dl < 0.87 * l0 || dl > 1.13 * l0) return null;
        }
      }
      const kfMid = keyframes[Math.floor(nSteps / 2)];
      let baseZMid = 0.0;
      for (let j = 0; j < polysIdx[baseF].length; j++) baseZMid += kfMid[polysIdx[baseF][j]][2];
      baseZMid /= polysIdx[baseF].length;
      for (const { f1, f2 } of creases.values()) {
        if (f1 === baseF || f2 === baseF) {
          const otherF = f1 === baseF ? f2 : f1;
          const polyO = polysIdx[otherF];
          let czMid = 0.0;
          for (let j = 0; j < polyO.length; j++) czMid += kfMid[polyO[j]][2];
          czMid /= polyO.length;
          if (fZPost[otherF] < zBasePost && czMid >= baseZMid - 0.002) return null;
          if (fZPost[otherF] > zBasePost && czMid <= baseZMid + 0.002) return null;
        }
      }
      const basePoly = polysIdx[baseF];
      for (const kiS of [65, nSteps]) {
        const kfS = keyframes[kiS];
        let bzS = 0.0;
        let bx0 = Infinity, bx1 = -Infinity, by0 = Infinity, by1 = -Infinity;
        for (let j = 0; j < basePoly.length; j++) {
          const p = kfS[basePoly[j]];
          bzS += p[2];
          if (p[0] < bx0) bx0 = p[0];
          if (p[0] > bx1) bx1 = p[0];
          if (p[1] < by0) by0 = p[1];
          if (p[1] > by1) by1 = p[1];
        }
        bzS /= basePoly.length;
        for (let fiS = 0; fiS < polysIdx.length; fiS++) {
          if (fiS === baseF || fZPost[fiS] === zBasePost) continue;
          const polyS = polysIdx[fiS];
          let fx0 = Infinity, fx1 = -Infinity, fy0 = Infinity, fy1 = -Infinity, czS = 0.0;
          for (let j = 0; j < polyS.length; j++) {
            const p = kfS[polyS[j]];
            czS += p[2];
            if (p[0] < fx0) fx0 = p[0];
            if (p[0] > fx1) fx1 = p[0];
            if (p[1] < fy0) fy0 = p[1];
            if (p[1] > fy1) fy1 = p[1];
          }
          czS /= polyS.length;
          if (fx1 <= bx0 + 1e-4 || fx0 >= bx1 - 1e-4 || fy1 <= by0 + 1e-4 || fy0 >= by1 - 1e-4) continue;
          if (fZPost[fiS] < zBasePost && czS > bzS + 0.045) return null;
          if (fZPost[fiS] > zBasePost && czS < bzS - 0.045) return null;
        }
      }

      const sampleKfs = [];
      for (let ki = 6; ki < nSteps; ki += 6) sampleKfs.push(ki);
      sampleKfs.push(68, 70, nSteps);
      for (let sIdx = 0; sIdx < sampleKfs.length; sIdx++) {
        const kf = keyframes[sampleKfs[sIdx]];
        for (let tid = 0; tid < numTris; tid++) {
          const bt = fineBary[tid];
          const fpts = new Array(3);
          for (let k = 0; k < 3; k++) {
            const [aI, bI, cI, wa, wb, wc] = bt[k];
            const pa = kf[aI], pb = kf[bI], pc = kf[cI];
            fpts[k] = [
              wa * pa[0] + wb * pb[0] + wc * pc[0],
              wa * pa[1] + wb * pb[1] + wc * pc[1],
              wa * pa[2] + wb * pb[2] + wc * pc[2],
            ];
          }
          const vpTri = vPre[tid];
          for (let k = 0; k < 3; k++) {
            const kn = (k + 1) % 3;
            const l0 = Math.hypot(vpTri[kn][0] - vpTri[k][0], vpTri[kn][1] - vpTri[k][1]);
            if (l0 <= 1e-6) continue;
            const dx = fpts[kn][0] - fpts[k][0];
            const dy = fpts[kn][1] - fpts[k][1];
            const dz = fpts[kn][2] - fpts[k][2];
            const dl = Math.sqrt(dx * dx + dy * dy + dz * dz);
            if (dl < fineLo * l0 || dl > fineHi * l0) return null;
          }
        }
      }
      for (const tSample of [0.92, 0.94, 0.96, 0.98]) {
        const ft = tSample * nSteps;
        const k0 = Math.min(nSteps, Math.max(0, Math.floor(ft)));
        const k1 = Math.min(nSteps, k0 + 1);
        const al = ft - k0;
        const kf0 = keyframes[k0], kf1 = keyframes[k1];
        const pBlend = new Array(kf0.length);
        for (let i = 0; i < kf0.length; i++) {
          pBlend[i] = [
            kf0[i][0] * (1.0 - al) + kf1[i][0] * al,
            kf0[i][1] * (1.0 - al) + kf1[i][1] * al,
            kf0[i][2] * (1.0 - al) + kf1[i][2] * al,
          ];
        }
        const uEndS = (tSample - 0.90) / 0.10;
        const sEndS = uEndS * uEndS * (3.0 - 2.0 * uEndS);
        for (let tid = 0; tid < numTris; tid++) {
          const fiT = fid[tid];
          const zTgt = (fZPost[fiT] - zBasePost) * 0.012;
          const bt = fineBary[tid];
          const vpTri = vPre[tid];
          const vqTri = vPost[tid];
          const fpts = new Array(3);
          for (let k = 0; k < 3; k++) {
            const [aI, bI, cI, wa, wb, wc] = bt[k];
            const pa = pBlend[aI], pb = pBlend[bI], pc = pBlend[cI];
            const bx = wa * pa[0] + wb * pb[0] + wc * pc[0];
            const by = wa * pa[1] + wb * pb[1] + wc * pc[1];
            const bz = wa * pa[2] + wb * pb[2] + wc * pc[2];
            fpts[k] = [
              bx * (1.0 - sEndS) + vqTri[k][0] * sEndS,
              by * (1.0 - sEndS) + vqTri[k][1] * sEndS,
              bz * (1.0 - sEndS) + zTgt * sEndS,
            ];
          }
          for (let k = 0; k < 3; k++) {
            const kn = (k + 1) % 3;
            const l0 = Math.hypot(vpTri[kn][0] - vpTri[k][0], vpTri[kn][1] - vpTri[k][1]);
            if (l0 <= 1e-6) continue;
            const dx = fpts[kn][0] - fpts[k][0];
            const dy = fpts[kn][1] - fpts[k][1];
            const dz = fpts[kn][2] - fpts[k][2];
            const dl = Math.sqrt(dx * dx + dy * dy + dz * dz);
            if (dl < fineLo * l0 || dl > fineHi * l0) return null;
          }
        }
      }
      return keyframes;
    }

    let keyframes = null;
    let wrapLast = false;
    if (wrapPhase !== null) {
      keyframes = runContinuation(wrapPhase, 0.968, 1.032);
      if (keyframes !== null) wrapLast = true;
    }
    if (keyframes === null) {
      keyframes = runContinuation(creasePhase, 0.855, 1.149);
    }
    if (keyframes === null) return null;

    const coarseCreases = Array.from(creases.values())
      .sort((A, B) => (A.va !== B.va ? A.va - B.va : A.vb - B.vb))
      .map(({ va, vb, f1, f2, pol }) => [va, vb, f1, f2, pol > 0 ? "V" : "M"]);

    return {
      keyframes,
      nSteps,
      fineBary,
      faces,
      fid,
      baseF,
      fDet,
      fMot,
      fZPost,
      zBasePost,
      coarseTris,
      faceCtris,
      vList,
      vPre,
      vPost,
      coarseCreases,
      wrapLast,
    };
  }

  function evalCoarseCp3DJS(sol, preState, postState, movingSet, hPre, hPost, t, sinT, layerStep, baseHover) {
    const numTris = preState.length;
    const { fid, baseF, fDet, fMot, fZPost, zBasePost, vList, vPre, vPost, coarseCreases } = sol;

    if (sinT < 1e-6) {
      const usePost = t >= 0.5;
      const outVerts = new Array(numTris);
      const outPasses = new Int32Array(numTris).fill(1);
      const outRanks = new Float64Array(numTris);
      const outNormals = new Array(numTris);
      const outPlaneOffsets = new Array(numTris);
      const outRigidFids = new Array(numTris).fill(null);
      const movPts = [];
      const xyMaxZ = new Map();

      for (let tid = 0; tid < numTris; tid++) {
        const r = usePost ? hPost[tid] : hPre[tid];
        const z = baseHover + r * layerStep;
        const xySrc = usePost ? vPost[tid] : vPre[tid];
        const pts = xySrc.map(([px, py]) => [px, py, z]);
        for (let k = 0; k < 3; k++) {
          const [px, py, pz] = pts[k];
          const kxy = `${Math.round(px * 8)},${Math.round(py * 8)}`;
          const prevZ = xyMaxZ.get(kxy);
          if (prevZ === undefined || pz > prevZ) xyMaxZ.set(kxy, pz);
        }
        outVerts[tid] = pts;
        outRanks[tid] = r;
        outNormals[tid] = [0.0, 0.0, 1.0];
        outPlaneOffsets[tid] = z;
        if (movingSet.has(tid) && fid[tid] !== baseF) {
          movPts.push(pts[0], pts[1], pts[2]);
        }
      }

      const coarseCreases3d = [];
      for (let i = 0; i < coarseCreases.length; i++) {
        const [va, vb, f1, , pol] = coarseCreases[i];
        const { a: ma, b: mb, c: mc, dd: md, tx, ty } = fMot[f1];
        const pa0 = vList[va];
        const pb0 = vList[vb];
        let ax, ay, bx, by;
        if (usePost) {
          ax = ma * pa0[0] + mb * pa0[1] + tx;
          ay = mc * pa0[0] + md * pa0[1] + ty;
          bx = ma * pb0[0] + mb * pb0[1] + tx;
          by = mc * pb0[0] + md * pb0[1] + ty;
        } else {
          ax = pa0[0];
          ay = pa0[1];
          bx = pb0[0];
          by = pb0[1];
        }
        const ka = `${Math.round(ax * 8)},${Math.round(ay * 8)}`;
        const kb = `${Math.round(bx * 8)},${Math.round(by * 8)}`;
        const za = (xyMaxZ.has(ka) ? xyMaxZ.get(ka) : baseHover) + 0.03;
        const zb = (xyMaxZ.has(kb) ? xyMaxZ.get(kb) : baseHover) + 0.03;
        coarseCreases3d.push([[ax, ay, za], [bx, by, zb], pol]);
      }

      return {
        outVerts,
        outPasses,
        outRanks,
        outNormals,
        outPlaneOffsets,
        outRigidFids,
        coarseFaceTris: null,
        coarseCreases3d,
        movPts,
        hoverLift: 0.0,
      };
    }

    const { keyframes, nSteps, fineBary, faces, faceCtris, coarseTris } = sol;
    const ft = t * nSteps;
    const k0 = Math.min(nSteps, Math.max(0, Math.floor(ft)));
    const k1 = Math.min(nSteps, k0 + 1);
    const al = ft - k0;
    const kf0 = keyframes[k0];
    const kf1 = keyframes[k1];
    const pCoarse = new Array(kf0.length);
    for (let i = 0; i < kf0.length; i++) {
      pCoarse[i] = [
        kf0[i][0] * (1.0 - al) + kf1[i][0] * al,
        kf0[i][1] * (1.0 - al) + kf1[i][1] * al,
        kf0[i][2] * (1.0 - al) + kf1[i][2] * al,
      ];
    }

    const fU = new Array(faces.length);
    for (let fi = 0; fi < faces.length; fi++) {
      let nx = 0.0, ny = 0.0, nz = 0.0;
      const ctrisF = faceCtris[fi];
      for (let j = 0; j < ctrisF.length; j++) {
        const [aI, bI, cI] = coarseTris[ctrisF[j]];
        const pa = pCoarse[aI], pb = pCoarse[bI], pc = pCoarse[cI];
        const cr = vCross3(vSub3(pb, pa), vSub3(pc, pa));
        nx += cr[0];
        ny += cr[1];
        nz += cr[2];
      }
      const un = vNorm3([nx, ny, nz]);
      const detS = fDet[fi];
      fU[fi] = [detS * un[0], detS * un[1], detS * un[2]];
    }

    const uEnd = Math.max(0.0, Math.min(1.0, (t - 0.90) / 0.10));
    const sEnd = uEnd * uEnd * (3.0 - 2.0 * uEnd);
    const uSep = Math.max(0.0, Math.min(1.0, (t - 0.45) / 0.35));
    const sepRamp = uSep * uSep * (3.0 - 2.0 * uSep);
    const dSepMax = sol.wrapLast ? layerStep : 0.012;
    const dSep = dSepMax * sepRamp;

    const fOff = new Array(faces.length);
    for (let fi = 0; fi < faces.length; fi++) {
      const [ux, uy, uz] = fU[fi];
      const align = Math.max(0.0, uz);
      const dzF = (fZPost[fi] - zBasePost) * dSep * align;
      fOff[fi] = [ux * dzF, uy * dzF, uz * dzF];
    }

    const rawVerts = new Array(numTris);
    let minZ = 0.0;
    for (let tid = 0; tid < numTris; tid++) {
      const fi = fid[tid];
      const [ox, oy, oz] = fOff[fi];
      const zFinal = hPost[tid] * layerStep;
      const pts = new Array(3);
      for (let k = 0; k < 3; k++) {
        const [aI, bI, cI, wa, wb, wc] = fineBary[tid][k];
        const pa = pCoarse[aI], pb = pCoarse[bI], pc = pCoarse[cI];
        let x = wa * pa[0] + wb * pb[0] + wc * pc[0] + ox;
        let y = wa * pa[1] + wb * pb[1] + wc * pc[1] + oy;
        let z = wa * pa[2] + wb * pb[2] + wc * pc[2] + oz;
        if (sEnd > 0.0) {
          const [px1, py1] = vPost[tid][k];
          x = x * (1.0 - sEnd) + px1 * sEnd;
          y = y * (1.0 - sEnd) + py1 * sEnd;
          z = z * (1.0 - sEnd) + zFinal * sEnd;
        }
        if (z < minZ) minZ = z;
        pts[k] = [x, y, z];
      }
      rawVerts[tid] = pts;
    }

    const hoverLift = Math.max(baseHover, 0.05 - minZ);

    const coarseFaceTris = new Array(coarseTris.length);
    for (let ci = 0; ci < coarseTris.length; ci++) {
      const [aI, bI, cI, fi] = coarseTris[ci];
      const [ox, oy, oz] = fOff[fi];
      const { a: ma, b: mb, c: mc, dd: md, tx, ty } = fMot[fi];
      const vis = [aI, bI, cI];
      const cpts = new Array(3);
      for (let k = 0; k < 3; k++) {
        const vi = vis[k];
        const pc0 = pCoarse[vi];
        let x = pc0[0] + ox;
        let y = pc0[1] + oy;
        let z = pc0[2] + oz;
        if (sEnd > 0.0) {
          const [vx0, vy0] = vList[vi];
          x = x * (1.0 - sEnd) + (ma * vx0 + mb * vy0 + tx) * sEnd;
          y = y * (1.0 - sEnd) + (mc * vx0 + md * vy0 + ty) * sEnd;
          z = z * (1.0 - sEnd) + ((fZPost[fi] - zBasePost) * dSepMax) * sEnd;
        }
        cpts[k] = [x, y, z + hoverLift];
      }
      coarseFaceTris[ci] = [fi, cpts[0], cpts[1], cpts[2]];
    }

    const outVerts = new Array(numTris);
    const outPasses = new Int32Array(numTris).fill(1);
    const outRanks = new Float64Array(numTris);
    const outNormals = new Array(numTris).fill(null);
    const outPlaneOffsets = new Array(numTris).fill(null);
    const outRigidFids = new Array(numTris);
    const movPts = [];
    for (let tid = 0; tid < numTris; tid++) {
      const fi = fid[tid];
      const pts = rawVerts[tid].map((p) => [p[0], p[1], p[2] + hoverLift]);
      outVerts[tid] = pts;
      outRanks[tid] = fZPost[fi];
      outRigidFids[tid] = fi;
      if (movingSet.has(tid) && fi !== baseF) {
        movPts.push(pts[0], pts[1], pts[2]);
      }
    }

    const coarseCreases3d = [];
    for (let i = 0; i < coarseCreases.length; i++) {
      const [va, vb, f1, f2, pol] = coarseCreases[i];
      const ox = 0.5 * (fOff[f1][0] + fOff[f2][0]);
      const oy = 0.5 * (fOff[f1][1] + fOff[f2][1]);
      const oz = 0.5 * (fOff[f1][2] + fOff[f2][2]);
      const { a: ma, b: mb, c: mc, dd: md, tx, ty } = fMot[f1];
      const vis = [va, vb];
      const ends = new Array(2);
      for (let k = 0; k < 2; k++) {
        const vi = vis[k];
        const pc0 = pCoarse[vi];
        let x = pc0[0] + ox;
        let y = pc0[1] + oy;
        let z = pc0[2] + oz;
        if (sEnd > 0.0) {
          const [vx0, vy0] = vList[vi];
          x = x * (1.0 - sEnd) + (ma * vx0 + mb * vy0 + tx) * sEnd;
          y = y * (1.0 - sEnd) + (mc * vx0 + md * vy0 + ty) * sEnd;
          z = z * (1.0 - sEnd) + (0.5 * (fZPost[f1] + fZPost[f2]) - zBasePost) * 0.012 * sEnd;
        }
        ends[k] = [x, y, z + hoverLift + 0.025];
      }
      coarseCreases3d.push([ends[0], ends[1], pol]);
    }

    return {
      outVerts,
      outPasses,
      outRanks,
      outNormals,
      outPlaneOffsets,
      outRigidFids,
      coarseFaceTris,
      coarseCreases3d,
      movPts,
      hoverLift: 0.0,
      outPocketSide: null,
    };
  }

  const _cpPoseChainCacheJS = new WeakMap();

  function cpPoseClipTri2DJS(ta, tb) {
    const bx0 = tb[0][0], by0 = tb[0][1];
    const bx1 = tb[1][0], by1 = tb[1][1];
    const bx2 = tb[2][0], by2 = tb[2][1];
    const area2 = (bx1 - bx0) * (by2 - by0) - (by1 - by0) * (bx2 - bx0);
    if (Math.abs(area2) < 1e-12) return [];
    const clip = area2 > 0.0 ? tb : [tb[0], tb[2], tb[1]];
    let poly = [ta[0], ta[1], ta[2]];
    for (let k = 0; k < 3; k++) {
      const ax = clip[k][0], ay = clip[k][1];
      const kn = k === 2 ? 0 : k + 1;
      const bx = clip[kn][0], by = clip[kn][1];
      const ex = bx - ax, ey = by - ay;
      if (poly.length === 0) return [];
      const out = [];
      let prev = poly[poly.length - 1];
      let prevIn = ex * (prev[1] - ay) - ey * (prev[0] - ax) >= -1e-9;
      for (let i = 0; i < poly.length; i++) {
        const cur = poly[i];
        const curIn = ex * (cur[1] - ay) - ey * (cur[0] - ax) >= -1e-9;
        if (curIn !== prevIn) {
          const dPrev = ex * (prev[1] - ay) - ey * (prev[0] - ax);
          const dCur = ex * (cur[1] - ay) - ey * (cur[0] - ax);
          const denom = dPrev - dCur;
          if (Math.abs(denom) > 1e-15) {
            const s = dPrev / denom;
            out.push([prev[0] + s * (cur[0] - prev[0]), prev[1] + s * (cur[1] - prev[1])]);
          }
        }
        if (curIn) out.push(cur);
        prev = cur;
        prevIn = curIn;
      }
      poly = out;
    }
    return poly;
  }

  function cpPoseTriZAtXYJS(t3, px, py) {
    const x0 = t3[0][0], y0 = t3[0][1], z0 = t3[0][2];
    const x1 = t3[1][0], y1 = t3[1][1], z1 = t3[1][2];
    const x2 = t3[2][0], y2 = t3[2][1], z2 = t3[2][2];
    const d = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0);
    if (Math.abs(d) < 1e-12) return null;
    const u = ((px - x0) * (y2 - y0) - (py - y0) * (x2 - x0)) / d;
    const v = ((x1 - x0) * (py - y0) - (y1 - y0) * (px - x0)) / d;
    return z0 + u * (z1 - z0) + v * (z2 - z0);
  }

  function cpPoseFitTri2DJS(v0, v1) {
    let same = true;
    for (let k = 0; k < 3; k++) {
      if (Math.abs(v0[k][0] - v1[k][0]) >= 1e-9 || Math.abs(v0[k][1] - v1[k][1]) >= 1e-9) {
        same = false;
        break;
      }
    }
    if (same) return { kind: "STAT", v0 };
    const x0 = v0[0][0], y0 = v0[0][1];
    const e1x = v0[1][0] - x0, e1y = v0[1][1] - y0;
    const e2x = v0[2][0] - x0, e2y = v0[2][1] - y0;
    const det0 = e1x * e2y - e1y * e2x;
    if (Math.abs(det0) < 1e-12) return { kind: "LIN", v0, v1 };
    const u0 = v1[0][0], w0 = v1[0][1];
    const f1x = v1[1][0] - u0, f1y = v1[1][1] - w0;
    const f2x = v1[2][0] - u0, f2y = v1[2][1] - w0;
    const inv = 1.0 / det0;
    const a00 = (f1x * e2y - f2x * e1y) * inv;
    const a01 = (-f1x * e2x + f2x * e1x) * inv;
    const a10 = (f1y * e2y - f2y * e1y) * inv;
    const a11 = (-f1y * e2x + f2y * e1x) * inv;
    const bx = u0 - (a00 * x0 + a01 * y0);
    const by = w0 - (a10 * x0 + a11 * y0);
    if (Math.abs(a00 - 1.0) < 1e-5 && Math.abs(a11 - 1.0) < 1e-5 && Math.abs(a01) < 1e-5 && Math.abs(a10) < 1e-5) {
      return { kind: "TRANS", v0, bx, by };
    }
    const detA = a00 * a11 - a01 * a10;
    if (detA > 0.0) {
      let phi = Math.atan2(Math.abs(a10) < 1e-12 ? 0.0 : a10, a00);
      if (Math.abs(phi + Math.PI) < 1e-6) phi = Math.PI;
      const m00 = 1.0 - a00, m01 = -a01;
      const m10 = -a10, m11 = 1.0 - a11;
      const dm = m00 * m11 - m01 * m10;
      if (Math.abs(dm) < 1e-12) return { kind: "LIN", v0, v1 };
      const cx = (m11 * bx - m01 * by) / dm;
      const cy = (-m10 * bx + m00 * by) / dm;
      const rel = [
        [v0[0][0] - cx, v0[0][1] - cy],
        [v0[1][0] - cx, v0[1][1] - cy],
        [v0[2][0] - cx, v0[2][1] - cy],
      ];
      return { kind: "ROT", cx, cy, phi, rel };
    }
    const c0x = 1.0 - a00, c0y = -a10;
    const c1x = -a01, c1y = 1.0 - a11;
    let nx, ny;
    if (c0x * c0x + c0y * c0y >= c1x * c1x + c1y * c1y) {
      nx = c0x; ny = c0y;
    } else {
      nx = c1x; ny = c1y;
    }
    const nm = Math.hypot(nx, ny);
    if (nm < 1e-12) return { kind: "LIN", v0, v1 };
    nx /= nm; ny /= nm;
    if (nx < -1e-9 || (Math.abs(nx) <= 1e-9 && ny < 0.0)) {
      nx = -nx; ny = -ny;
    }
    const tx = -ny, ty = nx;
    const d0 = 0.5 * ((x0 + u0) * nx + (y0 + w0) * ny);
    const bPar = (u0 - x0) * tx + (w0 - y0) * ty;
    const sds = [
      v0[0][0] * nx + v0[0][1] * ny - d0,
      v0[1][0] * nx + v0[1][1] * ny - d0,
      v0[2][0] * nx + v0[2][1] * ny - d0,
    ];
    const pars = [
      [v0[0][0] - sds[0] * nx, v0[0][1] - sds[0] * ny],
      [v0[1][0] - sds[1] * nx, v0[1][1] - sds[1] * ny],
      [v0[2][0] - sds[2] * nx, v0[2][1] - sds[2] * ny],
    ];
    const sdSign = (sds[0] + sds[1] + sds[2]) >= -1e-12 ? 1.0 : -1.0;
    return { kind: "REFL", nx, ny, tx, ty, bPar, pars, sds, sdSign };
  }

  function cpPoseEvalTriXYDposJS(m, ang, al, zScale) {
    const kind = m.kind;
    if (kind === "STAT") {
      return [m.v0, [0.0, 0.0, 0.0]];
    }
    if (kind === "ARC") {
      const v0 = m.v0, dv = m.dv;
      return [
        [
          [v0[0][0] + al * dv[0][0], v0[0][1] + al * dv[0][1]],
          [v0[1][0] + al * dv[1][0], v0[1][1] + al * dv[1][1]],
          [v0[2][0] + al * dv[2][0], v0[2][1] + al * dv[2][1]],
        ],
        m.hl,
      ];
    }
    if (kind === "TRANS") {
      const v0 = m.v0, bx = m.bx, by = m.by;
      return [
        [
          [v0[0][0] + al * bx, v0[0][1] + al * by],
          [v0[1][0] + al * bx, v0[1][1] + al * by],
          [v0[2][0] + al * bx, v0[2][1] + al * by],
        ],
        [0.0, 0.0, 0.0],
      ];
    }
    if (kind === "ROT") {
      const a = m.phi * (ang / Math.PI);
      const ca = Math.cos(a), sa = Math.sin(a);
      const cx = m.cx, cy = m.cy, rel = m.rel;
      return [
        [
          [cx + ca * rel[0][0] - sa * rel[0][1], cy + sa * rel[0][0] + ca * rel[0][1]],
          [cx + ca * rel[1][0] - sa * rel[1][1], cy + sa * rel[1][0] + ca * rel[1][1]],
          [cx + ca * rel[2][0] - sa * rel[2][1], cy + sa * rel[2][0] + ca * rel[2][1]],
        ],
        [0.0, 0.0, 0.0],
      ];
    }
    if (kind === "REFL") {
      const ca = Math.cos(ang);
      const g = al * m.bPar;
      const nx = m.nx, ny = m.ny, tx = m.tx, ty = m.ty, pars = m.pars, sds = m.sds;
      const c = zScale * m.sdSign;
      return [
        [
          [pars[0][0] + g * tx + sds[0] * ca * nx, pars[0][1] + g * ty + sds[0] * ca * ny],
          [pars[1][0] + g * tx + sds[1] * ca * nx, pars[1][1] + g * ty + sds[1] * ca * ny],
          [pars[2][0] + g * tx + sds[2] * ca * nx, pars[2][1] + g * ty + sds[2] * ca * ny],
        ],
        [c * sds[0], c * sds[1], c * sds[2]],
      ];
    }
    const v0 = m.v0, v1 = m.v1;
    return [
      [
        [v0[0][0] + al * (v1[0][0] - v0[0][0]), v0[0][1] + al * (v1[0][1] - v0[0][1])],
        [v0[1][0] + al * (v1[1][0] - v0[1][0]), v0[1][1] + al * (v1[1][1] - v0[1][1])],
        [v0[2][0] + al * (v1[2][0] - v0[2][0]), v0[2][1] + al * (v1[2][1] - v0[2][1])],
      ],
      [0.0, 0.0, 0.0],
    ];
  }

  function cpBridgeShZlJS(u) {
    const v = 2.0 * (u <= 0.5 ? u : 1.0 - u);
    const c = 800.0 / 709.0;
    if (v <= 0.145) {
      const v2 = v * v;
      return c * (v2 * v2) / 0.0121945;
    }
    if (v <= 0.99) return (c * 0.03625) + c * (v - 0.145);
    const w = 1.0 - v;
    return 1.0 - c * (w * w) / 0.02;
  }

  function solveConnectedSheetXpbdJS(initVerts2x, topoEdges, vA, vB, zA, zB, nSteps = 44) {
    const numTris = vA.length;
    if (numTris === 0 || vB.length !== numTris || !initVerts2x || initVerts2x.length !== numTris) {
      return null;
    }

    const svMap = new Map();
    const svList = [];
    for (let t = 0; t < numTris; t++) {
      const iv = initVerts2x[t];
      for (let k = 0; k < 3; k++) {
        const vx = iv[k][0], vy = iv[k][1];
        const key = `${vx},${vy}`;
        if (!svMap.has(key)) {
          svMap.set(key, true);
          svList.push([vx, vy]);
        }
      }
    }
    svList.sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
    const nV = svList.length;
    const svToI = new Map();
    for (let i = 0; i < nV; i++) {
      svToI.set(`${svList[i][0]},${svList[i][1]}`, i);
    }
    const triSvs = new Array(numTris);
    for (let t = 0; t < numTris; t++) {
      const iv = initVerts2x[t];
      triSvs[t] = [
        svToI.get(`${iv[0][0]},${iv[0][1]}`),
        svToI.get(`${iv[1][0]},${iv[1][1]}`),
        svToI.get(`${iv[2][0]},${iv[2][1]}`),
      ];
    }

    const mots = new Array(numTris);
    const dets = new Int32Array(numTris);
    const saA = new Float64Array(numTris);
    const saB = new Float64Array(numTris);
    const isStat = new Array(numTris);
    const statTris = [];
    const movTris = [];
    for (let t = 0; t < numTris; t++) {
      const v0 = vA[t], v1 = vB[t];
      const dx0 = v0[1][0] - v0[0][0], dy0 = v0[1][1] - v0[0][1];
      const ex0 = v0[2][0] - v0[0][0], ey0 = v0[2][1] - v0[0][1];
      const det0 = dx0 * ey0 - dy0 * ex0;
      const dx1 = v1[1][0] - v1[0][0], dy1 = v1[1][1] - v1[0][1];
      const ex1 = v1[2][0] - v1[0][0], ey1 = v1[2][1] - v1[0][1];
      const det1 = dx1 * ey1 - dy1 * ex1;
      if (Math.abs(det0) < 1e-12 || Math.abs(det1) < 1e-12) return null;
      saA[t] = det0;
      saB[t] = det1;
      const ma = Math.floor((dx1 * ey0 - ex1 * dy0) / det0 + 0.5);
      const mb = Math.floor((-dx1 * ex0 + ex1 * dx0) / det0 + 0.5);
      const mc = Math.floor((dy1 * ey0 - ey1 * dy0) / det0 + 0.5);
      const md = Math.floor((-dy1 * ex0 + ey1 * dx0) / det0 + 0.5);
      const detM = ma * md - mb * mc;
      if (detM !== -1 && detM !== 1) return null;
      const tx = v1[0][0] - (ma * v0[0][0] + mb * v0[0][1]);
      const ty = v1[0][1] - (mc * v0[0][0] + md * v0[0][1]);
      const tx4 = Math.floor(tx * 4.0 + 0.5);
      const ty4 = Math.floor(ty * 4.0 + 0.5);
      mots[t] = `${ma},${mb},${mc},${md},${tx4},${ty4}`;
      dets[t] = detM;
      const stFlag = (ma === 1 && mb === 0 && mc === 0 && md === 1 && tx4 === 0 && ty4 === 0);
      isStat[t] = stFlag;
      if (stFlag) statTris.push(t);
      else movTris.push(t);
    }
    if (statTris.length === 0 || movTris.length === 0) return null;

    const pinnedArr = new Uint8Array(nV);
    let sx0 = 1e9, sx1 = -1e9, sy0 = 1e9, sy1 = -1e9;
    for (let si = 0; si < statTris.length; si++) {
      const stT = statTris[si];
      const svt = triSvs[stT];
      pinnedArr[svt[0]] = 1;
      pinnedArr[svt[1]] = 1;
      pinnedArr[svt[2]] = 1;
      const vat = vA[stT];
      for (let k = 0; k < 3; k++) {
        const px = vat[k][0], py = vat[k][1];
        if (px < sx0) sx0 = px;
        if (px > sx1) sx1 = px;
        if (py < sy0) sy0 = py;
        if (py > sy1) sy1 = py;
      }
    }

    const vpList = new Array(nV).fill(null);
    const vqList = new Array(nV).fill(null);
    const vZSum = new Float64Array(nV);
    const vZCnt = new Int32Array(nV);
    const vMovZs = new Array(nV);
    for (let i = 0; i < nV; i++) vMovZs[i] = [];
    for (let t = 0; t < numTris; t++) {
      const svt = triSvs[t], vat = vA[t], vbt = vB[t], zbt = zB[t];
      for (let k = 0; k < 3; k++) {
        const vi = svt[k];
        vpList[vi] = vat[k];
        vqList[vi] = vbt[k];
        vZSum[vi] += zbt;
        vZCnt[vi] += 1;
        if (!isStat[t]) vMovZs[vi].push(zbt);
      }
    }
    for (let i = 0; i < nV; i++) {
      if (vpList[i] === null || vqList[i] === null) return null;
    }

    const edgesLen = new Map();
    for (let t = 0; t < numTris; t++) {
      const svt = triSvs[t];
      for (let k = 0; k < 3; k++) {
        const aI = svt[k], bI = svt[(k + 1) % 3];
        const lo = aI < bI ? aI : bI;
        const hi = aI < bI ? bI : aI;
        const ek = lo * nV + hi;
        if (!edgesLen.has(ek)) {
          const dx = vpList[bI][0] - vpList[aI][0];
          const dy = vpList[bI][1] - vpList[aI][1];
          edgesLen.set(ek, [lo, hi, Math.sqrt(dx * dx + dy * dy)]);
        }
      }
    }

    let zRefSum = 0.0;
    let zBaseMin = Infinity, zBaseMax = -Infinity;
    for (let si = 0; si < statTris.length; si++) {
      const zv = zB[statTris[si]];
      zRefSum += zv;
      if (zv < zBaseMin) zBaseMin = zv;
      if (zv > zBaseMax) zBaseMax = zv;
    }
    const zRef = zRefSum / statTris.length;
    let maxZDist = 0.0;
    let allBelowTop = true, allAboveBot = true;
    for (let mi = 0; mi < movTris.length; mi++) {
      const zv = zB[movTris[mi]];
      const dz = Math.abs(zv - zRef);
      if (dz > maxZDist) maxZDist = dz;
      if (!(zv < zBaseMax - 1e-9)) allBelowTop = false;
      if (!(zv > zBaseMin + 1e-9)) allAboveBot = false;
    }
    if (maxZDist < 1e-9) maxZDist = 1.0;
    const oneSidedCap = allBelowTop !== allAboveBot;
    const clampPos = [];
    const clampNeg = [];
    for (let vi = 0; vi < nV; vi++) {
      if (pinnedArr[vi]) continue;
      const mzs = vMovZs[vi];
      if (oneSidedCap) {
        if (allBelowTop) clampNeg.push(vi);
        else clampPos.push(vi);
      } else if (mzs.length > 0 && mzs.every((z) => z > zBaseMax + 1e-9)) {
        clampPos.push(vi);
      } else if (mzs.length > 0 && mzs.every((z) => z < zBaseMin - 1e-9)) {
        clampNeg.push(vi);
      }
    }

    const hingeSpecs = [];
    for (let ei = 0; ei < topoEdges.length; ei++) {
      const t1 = topoEdges[ei][0], t2 = topoEdges[ei][1];
      const inFeA = saA[t1] * saA[t2] < 0.0;
      const inFeB = saB[t1] * saB[t2] < 0.0;
      if (inFeA && !inFeB) return null;
      if (isStat[t1] && isStat[t2]) continue;
      const vs1 = triSvs[t1], vs2 = triSvs[t2];
      const sh = [];
      let w1I = -1;
      for (let k = 0; k < 3; k++) {
        const vi = vs1[k];
        if (vi === vs2[0] || vi === vs2[1] || vi === vs2[2]) sh.push(vi);
        else w1I = vi;
      }
      let w2I = -1;
      for (let k = 0; k < 3; k++) {
        const vi = vs2[k];
        if (vi !== vs1[0] && vi !== vs1[1] && vi !== vs1[2]) w2I = vi;
      }
      if (sh.length !== 2 || w1I < 0 || w2I < 0) continue;
      let uI = sh[0], vI = sh[1];
      if (inFeA) {
        if (mots[t1] === mots[t2] && (zA[t2] - zA[t1]) * (zB[t2] - zB[t1]) * dets[t1] > 0.0) {
          const lo = w1I < w2I ? w1I : w2I;
          const hi = w1I < w2I ? w2I : w1I;
          const dx = vpList[w2I][0] - vpList[w1I][0];
          const dy = vpList[w2I][1] - vpList[w1I][1];
          edgesLen.set(lo * nV + hi, [lo, hi, Math.sqrt(dx * dx + dy * dy)]);
        }
        continue;
      }
      const eax = vpList[vI][0] - vpList[uI][0];
      const eay = vpList[vI][1] - vpList[uI][1];
      if (eax * (vpList[w1I][1] - vpList[uI][1]) - eay * (vpList[w1I][0] - vpList[uI][0]) < 0.0) {
        const tmp = uI; uI = vI; vI = tmp;
      }
      let pol = 0;
      if (inFeB) {
        pol = dets[t1] === 1 ? (zB[t2] > zB[t1] ? 1 : -1) : (zB[t1] > zB[t2] ? 1 : -1);
      }
      const distN = Math.abs(0.5 * (zB[t1] + zB[t2]) - zRef) / maxZDist;
      const wu = pinnedArr[uI] ? 0.0 : 1.0;
      const wv = pinnedArr[vI] ? 0.0 : 1.0;
      const ww1 = pinnedArr[w1I] ? 0.0 : 1.0;
      const ww2 = pinnedArr[w2I] ? 0.0 : 1.0;
      if (wu + wv + ww1 + ww2 === 0.0) continue;
      hingeSpecs.push([uI, vI, w1I, w2I, pol, pol !== 0 ? 0.30 : 0.72, distN, wu, wv, ww1, ww2]);
    }

    const edgeArr = Array.from(edgesLen.values());
    edgeArr.sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
    const activeEdges = [];
    for (let i = 0; i < edgeArr.length; i++) {
      const aI = edgeArr[i][0], bI = edgeArr[i][1], l0 = edgeArr[i][2];
      const wa = pinnedArr[aI] ? 0.0 : 1.0;
      const wb = pinnedArr[bI] ? 0.0 : 1.0;
      if (wa + wb === 0.0) continue;
      activeEdges.push([aI, bI, l0, wa, wb, 0.94 / (wa + wb)]);
    }
    const freeVs = [];
    for (let i = 0; i < nV; i++) {
      if (!pinnedArr[i]) freeVs.push(i);
    }
    const zNormScale = 0.30 / Math.max(1e-6, maxZDist);
    const pi = Math.PI;
    const twoPi = 2.0 * pi;
    const maxAng = 0.992 * pi;

    const runReverse = (stagger, nsRun, cMode) => {
      const nH = hingeSpecs.length;
      const hinges = new Array(nH);
      const prevAng = new Float64Array(nH);
      for (let hi = 0; hi < nH; hi++) {
        const hs = hingeSpecs[hi];
        const t0H = stagger > 0.0 ? stagger * hs[6] : 0.04;
        const t1H = stagger > 0.0 ? ((0.95 - stagger) + stagger * hs[6]) : 0.94;
        hinges[hi] = [hs[0], hs[1], hs[2], hs[3], hs[4], hs[5], t0H, 1.0 / (t1H - t0H), hs[7], hs[8], hs[9], hs[10]];
        prevAng[hi] = hs[4] !== 0 ? hs[4] * maxAng : 0.0;
      }

      const pos = new Array(nV);
      for (let i = 0; i < nV; i++) {
        pos[i] = [
          vqList[i][0],
          vqList[i][1],
          pinnedArr[i] ? 0.0 : ((vZSum[i] / vZCnt[i]) - zRef) * zNormScale,
        ];
      }
      if (cMode === "global") {
        for (let ci = 0; ci < clampPos.length; ci++) {
          const idx = clampPos[ci];
          if (pos[idx][2] < 0.0) pos[idx][2] = 0.0;
        }
        for (let ci = 0; ci < clampNeg.length; ci++) {
          const idx = clampNeg[ci];
          if (pos[idx][2] > 0.0) pos[idx][2] = 0.0;
        }
      }
      const useCpos = (cMode === "global" || cMode === "xy" || (cMode === "xy_maj" && clampPos.length >= clampNeg.length)) ? clampPos : [];
      const useCneg = (cMode === "global" || cMode === "xy" || (cMode === "xy_maj" && clampNeg.length > clampPos.length)) ? clampNeg : [];
      const clonePos = () => {
        const out = new Array(nV);
        for (let i = 0; i < nV; i++) out[i] = [pos[i][0], pos[i][1], pos[i][2]];
        return out;
      };
      const kfsRev = [clonePos()];
      const nAE = activeEdges.length;
      const nFree = freeVs.length;

      for (let stepI = 1; stepI <= nsRun; stepI++) {
        const tv = 1.0 - stepI / nsRun;
        const uuG = tv <= 0.0 ? 0.0 : (tv >= 0.94 ? 1.0 : tv / 0.94);
        const sG = uuG * uuG * (3.0 - 2.0 * uuG);
        const omSg = 1.0 - sG;
        const wg = 0.025 * (omSg * Math.sqrt(omSg));
        const wz = tv < 0.15 ? 0.08 * ((0.15 - tv) / 0.15) : 0.0;
        const nIt = (stepI <= 5 || stepI >= nsRun - 5) ? 24 : 15;
        for (let it = 0; it < nIt; it++) {
          for (let hi = 0; hi < nH; hi++) {
            const h = hinges[hi];
            const pu = pos[h[0]], pv = pos[h[1]], pw1 = pos[h[2]], pw2 = pos[h[3]];
            const ex = pv[0] - pu[0], ey = pv[1] - pu[1], ez = pv[2] - pu[2];
            const elen = Math.sqrt(ex * ex + ey * ey + ez * ez);
            if (elen < 1e-8) continue;
            const invE = 1.0 / elen;
            const ehx = ex * invE, ehy = ey * invE, ehz = ez * invE;
            const p1x = pw1[0] - pu[0], p1y = pw1[1] - pu[1], p1z = pw1[2] - pu[2];
            const p2x = pw2[0] - pu[0], p2y = pw2[1] - pu[1], p2z = pw2[2] - pu[2];
            const n1x = ey * p1z - ez * p1y, n1y = ez * p1x - ex * p1z, n1z = ex * p1y - ey * p1x;
            const n2x = p2y * ez - p2z * ey, n2y = p2z * ex - p2x * ez, n2z = p2x * ey - p2y * ex;
            const l1 = Math.sqrt(n1x * n1x + n1y * n1y + n1z * n1z);
            const l2 = Math.sqrt(n2x * n2x + n2y * n2y + n2z * n2z);
            if (l1 < 1e-8 || l2 < 1e-8) continue;
            const il1 = 1.0 / l1, il2 = 1.0 / l2;
            const u1x = n1x * il1, u1y = n1y * il1, u1z = n1z * il1;
            const u2x = n2x * il2, u2y = n2y * il2, u2z = n2z * il2;
            const sinA = -(
              (u1y * u2z - u1z * u2y) * ehx
              + (u1z * u2x - u1x * u2z) * ehy
              + (u1x * u2y - u1y * u2x) * ehz
            );
            let cosA = u1x * u2x + u1y * u2y + u1z * u2z;
            if (cosA > 1.0) cosA = 1.0;
            else if (cosA < -1.0) cosA = -1.0;
            let raw = Math.atan2(sinA, cosA);
            const paH = prevAng[hi];
            while (raw - paH > pi) raw -= twoPi;
            while (raw - paH < -pi) raw += twoPi;
            const pol = h[4];
            if (pol !== 0 && raw * pol > pi) raw = pol * pi;
            prevAng[hi] = raw;
            let tgt;
            if (pol === 0) {
              tgt = 0.0;
            } else {
              const uh = (tv - h[6]) * h[7];
              if (uh <= 0.0) tgt = 0.0;
              else if (uh >= 1.0) tgt = pol * maxAng;
              else tgt = pol * maxAng * uh * uh * (3.0 - 2.0 * uh);
            }
            let err = tgt - raw;
            if (err > -1e-6 && err < 1e-6) continue;
            const c1 = elen * il1, c2 = elen * il2;
            const gw1x = c1 * u1x, gw1y = c1 * u1y, gw1z = c1 * u1z;
            const gw2x = c2 * u2x, gw2y = c2 * u2y, gw2z = c2 * u2z;
            const proj1 = (p1x * ehx + p1y * ehy + p1z * ehz) * invE;
            const proj2 = (p2x * ehx + p2y * ehy + p2z * ehz) * invE;
            const gvx = -proj1 * gw1x - proj2 * gw2x;
            const gvy = -proj1 * gw1y - proj2 * gw2y;
            const gvz = -proj1 * gw1z - proj2 * gw2z;
            const om1 = 1.0 - proj1, om2 = 1.0 - proj2;
            const gux = -om1 * gw1x - om2 * gw2x;
            const guy = -om1 * gw1y - om2 * gw2y;
            const guz = -om1 * gw1z - om2 * gw2z;
            const wu = h[8], wv = h[9], ww1 = h[10], ww2 = h[11];
            const denom = (
              wu * (gux * gux + guy * guy + guz * guz)
              + wv * (gvx * gvx + gvy * gvy + gvz * gvz)
              + ww1 * (gw1x * gw1x + gw1y * gw1y + gw1z * gw1z)
              + ww2 * (gw2x * gw2x + gw2y * gw2y + gw2z * gw2z)
            );
            if (denom < 1e-10) continue;
            if (err > 0.15) err = 0.15;
            else if (err < -0.15) err = -0.15;
            const lam = (err * h[5]) / denom;
            if (wu) { pu[0] += lam * gux; pu[1] += lam * guy; pu[2] += lam * guz; }
            if (wv) { pv[0] += lam * gvx; pv[1] += lam * gvy; pv[2] += lam * gvz; }
            if (ww1) { pw1[0] += lam * gw1x; pw1[1] += lam * gw1y; pw1[2] += lam * gw1z; }
            if (ww2) { pw2[0] += lam * gw2x; pw2[1] += lam * gw2y; pw2[2] += lam * gw2z; }
          }
          if (wg > 0.0) {
            for (let fi = 0; fi < nFree; fi++) {
              const i = freeVs[fi];
              const piV = pos[i];
              piV[0] += wg * (omSg * vpList[i][0] + sG * vqList[i][0] - piV[0]);
              piV[1] += wg * (omSg * vpList[i][1] + sG * vqList[i][1] - piV[1]);
            }
          }
          if (wz > 0.0) {
            const omWz = 1.0 - wz;
            for (let fi = 0; fi < nFree; fi++) pos[freeVs[fi]][2] *= omWz;
          }
          if (cMode === "global") {
            for (let ci = 0; ci < useCpos.length; ci++) {
              const i = useCpos[ci];
              if (pos[i][2] < 0.0) pos[i][2] = 0.0;
            }
            for (let ci = 0; ci < useCneg.length; ci++) {
              const i = useCneg[ci];
              if (pos[i][2] > 0.0) pos[i][2] = 0.0;
            }
          } else if (cMode === "xy" || cMode === "xy_maj") {
            for (let ci = 0; ci < useCpos.length; ci++) {
              const pV = pos[useCpos[ci]];
              if (pV[2] < 0.0 && sx0 - 1e-6 <= pV[0] && pV[0] <= sx1 + 1e-6 && sy0 - 1e-6 <= pV[1] && pV[1] <= sy1 + 1e-6) {
                pV[2] = 0.0;
              }
            }
            for (let ci = 0; ci < useCneg.length; ci++) {
              const pV = pos[useCneg[ci]];
              if (pV[2] > 0.0 && sx0 - 1e-6 <= pV[0] && pV[0] <= sx1 + 1e-6 && sy0 - 1e-6 <= pV[1] && pV[1] <= sy1 + 1e-6) {
                pV[2] = 0.0;
              }
            }
          }
          for (let ep = 0; ep < 5; ep++) {
            for (let ei = 0; ei < nAE; ei++) {
              const ae = activeEdges[ei];
              const pa = pos[ae[0]], pb = pos[ae[1]];
              const dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
              const l0 = ae[2], wa = ae[3], wb = ae[4], scaleC = ae[5];
              if (l0 < 1e-9) {
                if (wa) { pa[0] += dx * scaleC; pa[1] += dy * scaleC; pa[2] += dz * scaleC; }
                if (wb) { pb[0] -= dx * scaleC; pb[1] -= dy * scaleC; pb[2] -= dz * scaleC; }
              } else {
                const dl = Math.sqrt(dx * dx + dy * dy + dz * dz);
                if (dl > 1e-9) {
                  const corr = scaleC * ((dl - l0) / dl);
                  if (wa) { pa[0] += dx * corr; pa[1] += dy * corr; pa[2] += dz * corr; }
                  if (wb) { pb[0] -= dx * corr; pb[1] -= dy * corr; pb[2] -= dz * corr; }
                }
              }
            }
          }
        }
        const prevKf = kfsRev[kfsRev.length - 1];
        for (let ei = 0; ei < nAE; ei++) {
          const ae = activeEdges[ei];
          const l0 = ae[2];
          if (l0 <= 1e-6) continue;
          const pa1 = pos[ae[0]], pb1 = pos[ae[1]];
          const d1x = pb1[0] - pa1[0], d1y = pb1[1] - pa1[1], d1z = pb1[2] - pa1[2];
          const dl2 = d1x * d1x + d1y * d1y + d1z * d1z;
          const minL = 0.86 * l0;
          const maxL = 1.14 * l0;
          if (dl2 < minL * minL || dl2 > maxL * maxL) return [null, "strain"];
          const pa0 = prevKf[ae[0]], pb0 = prevKf[ae[1]];
          const d0x = pb0[0] - pa0[0], d0y = pb0[1] - pa0[1], d0z = pb0[2] - pa0[2];
          const ddx = d1x - d0x, ddy = d1y - d0y, ddz = d1z - d0z;
          const dd2 = ddx * ddx + ddy * ddy + ddz * ddz;
          if (dd2 > 1e-12) {
            const num = -(d0x * ddx + d0y * ddy + d0z * ddz);
            if (num > 0.0 && num < dd2) {
              const uM = num / dd2;
              const mx = d0x + uM * ddx;
              const my = d0y + uM * ddy;
              const mz = d0z + uM * ddz;
              if (mx * mx + my * my + mz * mz < minL * minL) return [null, "strain"];
            }
          }
        }
        kfsRev.push(clonePos());
      }

      const kfs = kfsRev.reverse();
      for (let i = 0; i < nV; i++) {
        const dx = kfs[0][i][0] - vpList[i][0];
        const dy = kfs[0][i][1] - vpList[i][1];
        if (Math.sqrt(dx * dx + dy * dy) > 0.05) return [null, "pose"];
      }
      return [kfs, "ok"];
    };

    let attempts;
    if (oneSidedCap) {
      attempts = [
        [0.0, nSteps, "global"],
        [0.0, nSteps, "xy"],
        [0.0, 64, "xy"],
        [0.20, nSteps, "xy"],
        [0.0, nSteps, "none"],
      ];
    } else if (clampPos.length > 0 || clampNeg.length > 0) {
      attempts = [
        [0.0, nSteps, "xy_maj"],
        [0.0, nSteps, "none"],
        [0.20, nSteps, "none"],
        [0.0, nSteps, "xy"],
      ];
    } else {
      attempts = [
        [0.0, nSteps, "none"],
        [0.20, nSteps, "none"],
      ];
    }
    let kfs = null;
    let usedNs = nSteps;
    const tried = new Set();
    for (let ai = 0; ai < attempts.length; ai++) {
      const stgV = attempts[ai][0], nsV = attempts[ai][1], cmV = attempts[ai][2];
      const keyA = `${stgV}|${nsV}|${cmV}`;
      if (tried.has(keyA)) continue;
      tried.add(keyA);
      const resA = runReverse(stgV, nsV, cmV);
      kfs = resA[0];
      if (kfs !== null) {
        usedNs = nsV;
        break;
      }
      const key64 = `${stgV}|64|${cmV}`;
      if (resA[1] === "strain" && nsV < 64 && !tried.has(key64)) {
        tried.add(key64);
        const res64 = runReverse(stgV, 64, cmV);
        kfs = res64[0];
        if (kfs !== null) {
          usedNs = 64;
          break;
        }
      }
    }
    if (kfs === null) return null;
    return {
      kfs,
      triSvs,
      vA,
      vB,
      isStat,
      nSteps: usedNs,
    };
  }

  function buildCpPoseChainSolutionJS(d, preState, postState, movingIds, step, topo) {
    const cp = (step && step.compound_params) || {};
    const cpTmpl = cp.cp_template;
    if (
      !step ||
      step.fold_type !== "cp_collapse" ||
      cp.use_cp_pockets ||
      cp.strip_waypoints ||
      cp.swivel_sides ||
      cp.is_cyclic ||
      !movingIds ||
      movingIds.length === 0 ||
      movingIds.length > 256
    ) {
      return null;
    }
    // Keep CP-solver single-sheet collapses (which carry cp_template,
    // cp_name, or folded_edges) on the coarse/signed-arch solvers, while
    // allowing guide-synthesized template-less single-sheet collapses
    // (e.g. Master seed 13 Step 3) to route through the pose-chain solver
    // instead of the legacy multi-crease fallback.
    const hasCpMeta = (
      cpTmpl != null
      || Boolean(cp.folded_edges && cp.folded_edges.length)
      || Boolean(cp.cp_name)
    );
    if (hasCpMeta) {
      let allPreZero = true;
      for (let i = 0; i < preState.length; i++) {
        if (preState[i].z !== 0) {
          allPreZero = false;
          break;
        }
      }
      if (allPreZero) return null;
    }

    const useConnectedXpbd = typeof cpTmpl === "string" && cpTmpl.startsWith("asym_coupled_");
    const creaseKey = (Array.isArray(step.crease_segments) && step.crease_segments.length > 0
      ? JSON.stringify(step.crease_segments)
      : "") + (useConnectedXpbd ? "|xpbd" : "");
    let byPost = _cpPoseChainCacheJS.get(preState);
    let byCrease = byPost ? byPost.get(postState) : null;
    if (byCrease && byCrease.has(creaseKey)) {
      return byCrease.get(creaseKey);
    }

    const compute = () => {
      const gw = d.grid_w || d.grid_size;
      const sub = Math.max(1, d.subgrid || 1);
      const index = new Map();
      const startPts = [];
      const endPts = [];
      const edgeSet = new Set();
      const opposite = new Map();

      for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
        const i = movingIds[mIdx];
        const vp = preState[i].verts_2x;
        const vq = postState[i].verts_2x;
        const tri = [0, 0, 0];
        for (let k = 0; k < 3; k++) {
          const pKey = `${vp[k][0]},${vp[k][1]}:${vq[k][0]},${vq[k][1]}`;
          let vid = index.get(pKey);
          if (vid === undefined) {
            vid = startPts.length;
            index.set(pKey, vid);
            startPts.push([vp[k][0], vp[k][1]]);
            endPts.push([vq[k][0], vq[k][1]]);
          }
          tri[k] = vid;
        }
        const nzProd = preState[i].nz * postState[i].nz;
        for (let k = 0; k < 3; k++) {
          const v = tri[k];
          const aE = tri[(k + 2) % 3];
          const bE = tri[(k + 1) % 3];
          const lo = aE < bE ? aE : bE;
          const hi = aE < bE ? bE : aE;
          const eKey = `${lo},${hi}`;
          edgeSet.add(eKey);
          let grp = opposite.get(eKey);
          if (!grp) {
            grp = [];
            opposite.set(eKey, grp);
          }
          grp.push([v, nzProd]);
        }
      }
      for (const grp of opposite.values()) {
        for (let ia = 0; ia < grp.length; ia++) {
          const [aV, sign] = grp[ia];
          for (let ib = 0; ib < grp.length; ib++) {
            const [bV, other] = grp[ib];
            if (aV < bV && sign === other) {
              edgeSet.add(`${aV},${bV}`);
            }
          }
        }
      }
      const nV = startPts.length;
      if (nV === 0) return null;
      const edgesList = Array.from(edgeSet, (s) => {
        const sp = s.split(",");
        return [Number(sp[0]), Number(sp[1])];
      }).sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
      const links = Array.from({ length: nV }, () => []);
      for (let eIdx = 0; eIdx < edgesList.length; eIdx++) {
        const [aV, bV] = edgesList[eIdx];
        links[aV].push(bV);
        links[bV].push(aV);
      }

      const sq = (aP, bP) => {
        const dx = aP[0] - bP[0];
        const dy = aP[1] - bP[1];
        return dx * dx + dy * dy;
      };

      const known = new Set();
      const todo = [];
      for (let v = 0; v < nV; v++) {
        if (startPts[v][0] === endPts[v][0] && startPts[v][1] === endPts[v][1]) {
          known.add(v);
        } else {
          todo.push(v);
        }
      }
      if (known.size === 0) return null;

      let poses = [startPts.map((p) => [p[0], p[1]])];
      while (todo.length > 0) {
        let bestIdx = 0;
        let bestV = todo[0];
        let bestCnt = -1;
        for (let tIdx = 0; tIdx < todo.length; tIdx++) {
          const candV = todo[tIdx];
          let cnt = 0;
          const nbs = links[candV];
          for (let j = 0; j < nbs.length; j++) {
            if (known.has(nbs[j])) cnt++;
          }
          if (cnt > bestCnt) {
            bestCnt = cnt;
            bestV = candV;
            bestIdx = tIdx;
          }
        }
        const refs = [];
        const nbsBest = links[bestV];
        for (let j = 0; j < nbsBest.length; j++) {
          if (known.has(nbsBest[j])) refs.push(nbsBest[j]);
        }
        if (refs.length < 2) return null;
        const uRef = refs[0];
        const dxR = startPts[bestV][0] - startPts[uRef][0];
        const dyR = startPts[bestV][1] - startPts[uRef][1];
        const offSet = new Set();
        const offsets = [];
        const pairs = [[dxR, dyR], [dyR, dxR]];
        for (let pi = 0; pi < 2; pi++) {
          const [ox0, oy0] = pairs[pi];
          for (const sx of [-1, 1]) {
            for (const sy of [-1, 1]) {
              const ox = sx * ox0, oy = sy * oy0;
              const oKey = `${ox},${oy}`;
              if (!offSet.has(oKey)) {
                offSet.add(oKey);
                offsets.push([ox, oy]);
              }
            }
          }
        }
        offsets.sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
        const refD2 = refs.map((j) => sq(startPts[bestV], startPts[j]));
        const frontier = [];
        for (let pIdx = 0; pIdx < poses.length; pIdx++) {
          const pose = poses[pIdx];
          const ux = pose[uRef][0], uy = pose[uRef][1];
          for (let oi = 0; oi < offsets.length; oi++) {
            const pt = [ux + offsets[oi][0], uy + offsets[oi][1]];
            let ok = true;
            for (let ri = 0; ri < refs.length; ri++) {
              if (sq(pt, pose[refs[ri]]) !== refD2[ri]) {
                ok = false;
                break;
              }
            }
            if (ok) {
              const cand = pose.slice();
              cand[bestV] = pt;
              frontier.push(cand);
              if (frontier.length > 512) return null;
            }
          }
        }
        poses = frontier;
        known.add(bestV);
        todo.splice(bestIdx, 1);
      }

      if (poses.length > 256) return null;
      const poseEq = (a, b) => {
        for (let k = 0; k < nV; k++) {
          if (a[k][0] !== b[k][0] || a[k][1] !== b[k][1]) return false;
        }
        return true;
      };
      let si = -1, ei = -1;
      for (let pIdx = 0; pIdx < poses.length; pIdx++) {
        if (si < 0 && poseEq(poses[pIdx], startPts)) si = pIdx;
        if (ei < 0 && poseEq(poses[pIdx], endPts)) ei = pIdx;
      }
      if (si < 0 || ei < 0) return null;

      const compatViolations = (pa, pb) => {
        const dxD = new Array(nV);
        const dyD = new Array(nV);
        for (let k = 0; k < nV; k++) {
          dxD[k] = pa[k][0] - pb[k][0];
          dyD[k] = pa[k][1] - pb[k][1];
        }
        let bad = 0;
        for (let eIdx = 0; eIdx < edgesList.length; eIdx++) {
          const iE = edgesList[eIdx][0], jE = edgesList[eIdx][1];
          const xE = dxD[iE], yE = dyD[iE];
          const uE = dxD[jE], vE = dyD[jE];
          if (xE * vE !== yE * uE || xE * uE + yE * vE < 0) bad++;
        }
        return bad;
      };

      const nPoses = poses.length;
      const adj = Array.from({ length: nPoses }, () => []);
      for (let ip = 0; ip < nPoses; ip++) {
        for (let jp = ip + 1; jp < nPoses; jp++) {
          if (compatViolations(poses[ip], poses[jp]) === 0) {
            adj[ip].push(jp);
            adj[jp].push(ip);
          }
        }
      }

      const bfs = (root) => {
        const parent = new Map([[root, -1]]);
        const dist = new Map([[root, 0]]);
        const q = [root];
        let head = 0;
        while (head < q.length) {
          const cur = q[head++];
          const nbs = adj[cur];
          for (let j = 0; j < nbs.length; j++) {
            const nb = nbs[j];
            if (!parent.has(nb)) {
              parent.set(nb, cur);
              dist.set(nb, dist.get(cur) + 1);
              q.push(nb);
            }
          }
        }
        return [parent, dist];
      };

      const [p0, d0] = bfs(si);
      let chain;
      let isCompat;
      if (p0.has(ei)) {
        // Leave single half-turn collapses to the existing solver; multi-stage
        // compatible chains (e.g. asym_chevron_band) animate stage-by-stage here.
        if (d0.get(ei) < 2) return null;
        chain = [];
        let cur = ei;
        while (cur !== -1) {
          chain.push(cur);
          cur = p0.get(cur);
        }
        chain.reverse();
        isCompat = [];
        for (let i = 0; i < chain.length - 1; i++) isCompat.push(true);
      } else {
        const [p1, d1] = bfs(ei);
        const p0Keys = Array.from(p0.keys()).sort((a, b) => a - b);
        const p1Keys = Array.from(p1.keys()).sort((a, b) => a - b);
        let bestKey = null;
        let aBr = -1, bBr = -1;
        for (let ia = 0; ia < p0Keys.length; ia++) {
          const aP = p0Keys[ia];
          for (let ib = 0; ib < p1Keys.length; ib++) {
            const bP = p1Keys[ib];
            const vbad = compatViolations(poses[aP], poses[bP]);
            let chordD2 = 0;
            for (let k = 0; k < nV; k++) chordD2 += sq(poses[aP][k], poses[bP][k]);
            const keyB = [vbad, d0.get(aP) + d1.get(bP), chordD2, aP, bP];
            let better = bestKey === null;
            if (!better) {
              for (let t = 0; t < 5; t++) {
                if (keyB[t] !== bestKey[t]) {
                  better = keyB[t] < bestKey[t];
                  break;
                }
              }
            }
            if (better) {
              bestKey = keyB;
              aBr = aP;
              bBr = bP;
            }
          }
        }
        if (bestKey === null) return null;
        const path0 = [];
        let cur = aBr;
        while (cur !== -1) {
          path0.push(cur);
          cur = p0.get(cur);
        }
        path0.reverse();
        const path1 = [];
        cur = bBr;
        while (cur !== -1) {
          path1.push(cur);
          cur = p1.get(cur);
        }
        chain = path0.concat(path1);
        isCompat = [];
        for (let i = 0; i < path0.length - 1; i++) isCompat.push(true);
        isCompat.push(false);
        for (let i = 0; i < path1.length - 1; i++) isCompat.push(true);
      }

      const scale = 1.0 / (2.0 * sub);
      const nTris = preState.length;
      const movingSet = new Set(movingIds);
      const zPre = new Array(nTris);
      const zPost = new Array(nTris);
      let maxZPre = -Infinity;
      let maxZ = -Infinity;
      let minZPost = Infinity;
      const statZSet = new Set();
      for (let i = 0; i < nTris; i++) {
        const z0 = preState[i].z;
        const zp = postState[i].z;
        zPre[i] = z0;
        zPost[i] = zp;
        if (z0 > maxZPre) maxZPre = z0;
        if (zp > maxZ) maxZ = zp;
        if (zp < minZPost) minZPost = zp;
        if (!movingSet.has(i)) statZSet.add(zp);
      }
      const lsMono = Math.min(0.012, 0.12 / Math.max(1, maxZ));
      const zScale = useConnectedXpbd ? 1.0 : 0.80;
      const statZs = Array.from(statZSet).sort((a, b) => a - b);
      const statRef = statZs.length > 0 ? statZs[0] : minZPost;
      const topoEdges = (topo && Array.isArray(topo.edges)) ? topo.edges : getTopologyJS(gw * sub, gh * sub).edges;
      const topoEdgesSorted = topoEdges
        .map((e) => (e[0] < e[1] ? [e[0], e[1]] : [e[1], e[0]]))
        .sort((e1, e2) => (e1[0] - e2[0]) || (e1[1] - e2[1]));
      const initVerts2x = (d && Array.isArray(d.states_by_step) && d.states_by_step[0] && d.states_by_step[0].length === nTris)
        ? d.states_by_step[0].map((ts) => ts.verts_2x)
        : null;

      let poseTriV = [];
      for (let ci = 0; ci < chain.length; ci++) {
        const pose = poses[chain[ci]];
        const tv = new Array(nTris);
        for (let i = 0; i < nTris; i++) {
          if (movingSet.has(i)) {
            const vp = preState[i].verts_2x;
            const vq = postState[i].verts_2x;
            const pA = pose[index.get(`${vp[0][0]},${vp[0][1]}:${vq[0][0]},${vq[0][1]}`)];
            const pB = pose[index.get(`${vp[1][0]},${vp[1][1]}:${vq[1][0]},${vq[1][1]}`)];
            const pC = pose[index.get(`${vp[2][0]},${vp[2][1]}:${vq[2][0]},${vq[2][1]}`)];
            tv[i] = [
              [pA[0] * scale, pA[1] * scale],
              [pB[0] * scale, pB[1] * scale],
              [pC[0] * scale, pC[1] * scale],
            ];
          } else {
            const vp = preState[i].verts_2x;
            tv[i] = [
              [vp[0][0] * scale, vp[0][1] * scale],
              [vp[1][0] * scale, vp[1][1] * scale],
              [vp[2][0] * scale, vp[2][1] * scale],
            ];
          }
        }
        poseTriV.push(tv);
      }

      const preCellsSplit = new Map();
      for (let i = 0; i < nTris; i++) {
        const ck = triPosKey(preState[i]);
        let list = preCellsSplit.get(ck);
        if (!list) {
          list = [];
          preCellsSplit.set(ck, list);
        }
        list.push(i);
      }

      // When a pose-chain requires a non-compatible BRIDGE transition, first try
      // solving a 100%-connected (0.000 seam tear) reverse-unfolding 3D XPBD
      // origami trajectory — whole-step first, then per-bridge stage — before
      // falling back to exploded split-BRIDGE stages.
      const expPoses = [poseTriV[0]];
      const expCompat = [];
      const expWeights = [];
      const expXpbd = [];
      const origNStages = isCompat.length;
      const allCompatOrig = isCompat.every((c) => c);
      let xpbdWhole = null;
      if (useConnectedXpbd && !allCompatOrig && initVerts2x !== null) {
        xpbdWhole = solveConnectedSheetXpbdJS(
          initVerts2x,
          topoEdgesSorted,
          poseTriV[0],
          poseTriV[poseTriV.length - 1],
          zPre,
          zPost
        );
      }
      if (xpbdWhole !== null) {
        expPoses.push(poseTriV[poseTriV.length - 1]);
        expCompat.push(false);
        expWeights.push(1.0);
        expXpbd.push(xpbdWhole);
      } else {
        const firstMovOrig = new Int32Array(nTris).fill(origNStages);
        if (useConnectedXpbd && !allCompatOrig) {
          for (let i = 0; i < nTris; i++) {
            for (let stK = 0; stK < origNStages; stK++) {
              let movedK = false;
              for (let k = 0; k < 3; k++) {
                if (
                  Math.abs(poseTriV[stK][i][k][0] - poseTriV[stK + 1][i][k][0]) > 1e-9
                  || Math.abs(poseTriV[stK][i][k][1] - poseTriV[stK + 1][i][k][1]) > 1e-9
                ) {
                  movedK = true;
                  break;
                }
              }
              if (movedK) {
                firstMovOrig[i] = stK;
                break;
              }
            }
          }
        }
        for (let st = 0; st < origNStages; st++) {
          const compat = isCompat[st];
          const vA = poseTriV[st];
          const vB = poseTriV[st + 1];
          if (useConnectedXpbd && !allCompatOrig && initVerts2x !== null) {
            const zASt = new Array(nTris);
            const zBSt = new Array(nTris);
            for (let i = 0; i < nTris; i++) {
              zASt[i] = firstMovOrig[i] >= st ? zPre[i] : zPost[i];
              zBSt[i] = zPost[i];
            }
            const xpbdStSol = solveConnectedSheetXpbdJS(
              initVerts2x,
              topoEdgesSorted,
              vA,
              vB,
              zASt,
              zBSt
            );
            if (xpbdStSol !== null) {
              expPoses.push(vB);
              expCompat.push(false);
              expWeights.push(compat ? 1.0 : 2.0);
              expXpbd.push(xpbdStSol);
              continue;
            }
          }
          if (compat) {
            expPoses.push(vB);
            expCompat.push(true);
            expWeights.push(1.0);
            expXpbd.push(null);
            continue;
          }
          const movZSet = new Set();
          const reflZSet = new Set();
          let movTriCnt = 0;
          for (let i = 0; i < nTris; i++) {
            if (!movingSet.has(i)) continue;
            let same = true;
            for (let k = 0; k < 3; k++) {
              if (Math.abs(vA[i][k][0] - vB[i][k][0]) >= 1e-9 || Math.abs(vA[i][k][1] - vB[i][k][1]) >= 1e-9) {
                same = false;
                break;
              }
            }
            if (same) continue;
            movTriCnt++;
            const zp = zPost[i];
            movZSet.add(zp);
            const vaI = vA[i], vbI = vB[i];
            const saA = (vaI[1][0] - vaI[0][0]) * (vaI[2][1] - vaI[0][1]) - (vaI[1][1] - vaI[0][1]) * (vaI[2][0] - vaI[0][0]);
            const saB = (vbI[1][0] - vbI[0][0]) * (vbI[2][1] - vbI[0][1]) - (vbI[1][1] - vbI[0][1]) * (vbI[2][0] - vbI[0][0]);
            if (saA * saB < -1e-12) reflZSet.add(zp);
          }
          const shouldSplitBridge = (
            (origNStages === 1 && reflZSet.size >= 7 && movTriCnt >= 80)
            || (reflZSet.size >= 14 && movTriCnt >= 120)
          );
          if (!shouldSplitBridge) {
            expPoses.push(vB);
            expCompat.push(false);
            expWeights.push(1.5);
            expXpbd.push(null);
            continue;
          }
          const ufP = new Map();
          for (const z of movZSet) ufP.set(z, z);
          const ufFind = (x) => {
            while (ufP.get(x) !== x) {
              ufP.set(x, ufP.get(ufP.get(x)));
              x = ufP.get(x);
            }
            return x;
          };
          if (st === 0) {
            for (const tids of preCellsSplit.values()) {
              const mTids = [];
              for (let ti = 0; ti < tids.length; ti++) {
                if (movZSet.has(zPost[tids[ti]])) mTids.push(tids[ti]);
              }
              if (mTids.length < 2) continue;
              mTids.sort((a, b) => (zPre[a] - zPre[b]) || (a - b));
              for (let ka = 0; ka < mTids.length; ka++) {
                for (let kb = ka + 1; kb < mTids.length; kb++) {
                  if (zPost[mTids[ka]] > zPost[mTids[kb]]) {
                    const ra = ufFind(zPost[mTids[ka]]);
                    const rb = ufFind(zPost[mTids[kb]]);
                    if (ra !== rb) {
                      if (ra < rb) ufP.set(rb, ra);
                      else ufP.set(ra, rb);
                    }
                  }
                }
              }
            }
          }
          const movZSorted = Array.from(movZSet).sort((a, b) => a - b);
          const grpMap = new Map();
          for (let zi = 0; zi < movZSorted.length; zi++) {
            const z = movZSorted[zi];
            const r = ufFind(z);
            let gs = grpMap.get(r);
            if (!gs) {
              gs = new Set();
              grpMap.set(r, gs);
            }
            gs.add(z);
          }
          const grpRoots = Array.from(grpMap.keys()).sort((a, b) => a - b);
          const groups = grpRoots.map((r) => grpMap.get(r));
          const maxSub = origNStages === 1 ? 4 : 3;
          const nSub = Math.min(maxSub, groups.length, Math.max(2, Math.floor((reflZSet.size + 3) / 3)));
          if (nSub <= 1) {
            expPoses.push(vB);
            expCompat.push(false);
            expWeights.push(1.5);
            expXpbd.push(null);
            continue;
          }
          const gWeights = groups.map((g) => {
            for (const z of g) {
              if (reflZSet.has(z)) return 3;
            }
            return 1;
          });
          let totGw = 0;
          for (let gi = 0; gi < gWeights.length; gi++) totGw += gWeights[gi];
          const bands = [];
          let curBand = new Set();
          let accGw = 0;
          for (let gIdx = 0; gIdx < groups.length; gIdx++) {
            for (const z of groups[gIdx]) curBand.add(z);
            accGw += gWeights[gIdx];
            const remB = nSub - bands.length - 1;
            const remG = groups.length - gIdx - 1;
            if (remB > 0 && (accGw * nSub >= totGw || remG === remB)) {
              bands.push(curBand);
              curBand = new Set();
              accGw = 0;
            }
          }
          if (curBand.size > 0) bands.push(curBand);
          const doneZ = new Set();
          const subW = 1.5 / bands.length;
          for (let bIdx = 0; bIdx < bands.length; bIdx++) {
            for (const z of bands[bIdx]) doneZ.add(z);
            if (bIdx === bands.length - 1) {
              expPoses.push(vB);
            } else {
              const vMid = new Array(nTris);
              for (let i = 0; i < nTris; i++) vMid[i] = doneZ.has(zPost[i]) ? vB[i] : vA[i];
              expPoses.push(vMid);
            }
            expCompat.push(false);
            expWeights.push(subW);
            expXpbd.push(null);
          }
        }
      }

      poseTriV = expPoses;
      isCompat = expCompat;
      const nStages = isCompat.length;
      const weights = expWeights;
      const totW = weights.reduce((a, b) => a + b, 0.0);
      let tLand = 0.82;
      const intervals = [];
      let acc = 0.0;
      for (let i = 0; i < weights.length; i++) {
        const t0S = tLand * (acc / totW);
        acc += weights[i];
        const t1S = tLand * (acc / totW);
        intervals.push([t0S, t1S]);
      }
      if (useConnectedXpbd && intervals.length > 0 && !isCompat[isCompat.length - 1]) {
        let tailStart = isCompat.length - 1;
        while (tailStart > 0 && !isCompat[tailStart - 1]) tailStart--;
        const tBase = intervals[tailStart][0];
        const oldSpan = 0.82 - tBase;
        tLand = 0.98;
        if (oldSpan > 1e-9) {
          const scale = (tLand - tBase) / oldSpan;
          for (let idxT = tailStart; idxT < intervals.length; idxT++) {
            const aI = intervals[idxT][0], bI = intervals[idxT][1];
            intervals[idxT] = [
              tBase + (aI - tBase) * scale,
              idxT === intervals.length - 1 ? tLand : tBase + (bI - tBase) * scale,
            ];
          }
        }
      }

      const allMotions = new Array(nStages);
      for (let st = 0; st < nStages; st++) {
        const compat = isCompat[st];
        const vA = poseTriV[st];
        const vB = poseTriV[st + 1];
        const motions = new Array(nTris);
        for (let i = 0; i < nTris; i++) {
          if (!movingSet.has(i)) {
            motions[i] = { kind: "STAT", v0: vA[i] };
          } else if (compat) {
            let same = true;
            for (let k = 0; k < 3; k++) {
              if (Math.abs(vA[i][k][0] - vB[i][k][0]) >= 1e-9 || Math.abs(vA[i][k][1] - vB[i][k][1]) >= 1e-9) {
                same = false;
                break;
              }
            }
            if (same) {
              motions[i] = { kind: "STAT", v0: vA[i] };
            } else {
              const dv = [
                [vB[i][0][0] - vA[i][0][0], vB[i][0][1] - vA[i][0][1]],
                [vB[i][1][0] - vA[i][1][0], vB[i][1][1] - vA[i][1][1]],
                [vB[i][2][0] - vA[i][2][0], vB[i][2][1] - vA[i][2][1]],
              ];
              const hl = [
                0.5 * Math.hypot(dv[0][0], dv[0][1]),
                0.5 * Math.hypot(dv[1][0], dv[1][1]),
                0.5 * Math.hypot(dv[2][0], dv[2][1]),
              ];
              motions[i] = { kind: "ARC", v0: vA[i], dv, hl };
            }
          } else {
            motions[i] = cpPoseFitTri2DJS(vA[i], vB[i]);
          }
        }
        allMotions[st] = motions;
      }

      const firstMov = new Int32Array(nTris);
      firstMov.fill(nStages);
      for (let i = 0; i < nTris; i++) {
        for (let st = 0; st < nStages; st++) {
          if (allMotions[st][i].kind !== "STAT") {
            firstMov[i] = st;
            break;
          }
        }
      }

      const preCells = new Map();
      for (let i = 0; i < nTris; i++) {
        const ck = triPosKey(preState[i]);
        let list = preCells.get(ck);
        if (!list) {
          list = [];
          preCells.set(ck, list);
        }
        list.push(i);
      }

      const zPose = new Array(nStages + 1);
      for (let s = 0; s <= nStages; s++) zPose[s] = new Float64Array(nTris);
      const zPreShift = 0.5 * (maxZ - maxZPre);
      for (let i = 0; i < nTris; i++) {
        zPose[0][i] = (zPreShift + zPre[i]) * lsMono;
        zPose[nStages][i] = zPost[i] * lsMono;
      }

      const postCells = new Map();
      for (let i = 0; i < nTris; i++) {
        const pk = `${postState[i].pos_4x[0]},${postState[i].pos_4x[1]}`;
        let list = postCells.get(pk);
        if (!list) {
          list = [];
          postCells.set(pk, list);
        }
        list.push(i);
      }

      // Detect multi-ply rigid ARC flaps that flip together on their first move
      // and land packed on `anc` in post_state order at pose[stF + 1],
      // including right before a bridge stage (bridge lead-in clears layers).
      // On the final stage (where zPose[nStages] is unpacked), if a flipped
      // pack straddles intervening co-traveling ARC plies in the same
      // (start, end) cell, unify all co-traveling ARC plies into one
      // reversed-zPost flipped pack so every ply flips together cleanly
      // without landing pass-throughs.
      const flippedPacks = [];
      const coTransPacks = [];
      const finalRevPacks = [];
      for (const tids of preCells.values()) {
        if (tids.length < 2) continue;
        const stF = firstMov[tids[0]];
        if (stF >= nStages) continue;
        let allArcFirst = true;
        for (let ti = 0; ti < tids.length; ti++) {
          const id = tids[ti];
          if (firstMov[id] !== stF || allMotions[stF][id].kind !== "ARC") {
            allArcFirst = false;
            break;
          }
        }
        if (!allArcFirst) continue;
        const uFlip = tids.slice().sort((a, b) => (zPre[a] - zPre[b]) || (a - b));
        let inv = false;
        for (let k = 0; k < uFlip.length - 1; k++) {
          if (zPost[uFlip[k]] > zPost[uFlip[k + 1]]) {
            inv = true;
            break;
          }
        }
        if (!inv) continue;
        const vaStage = poseTriV[stF];
        const vbStage = poseTriV[stF + 1];
        const va0 = vaStage[uFlip[0]];
        const vb0 = vbStage[uFlip[0]];
        const c0x = vb0[0][0] + vb0[1][0] + vb0[2][0];
        const c0y = vb0[0][1] + vb0[1][1] + vb0[2][1];
        let sameEnd = true;
        for (let k = 1; k < uFlip.length; k++) {
          const vbi = vbStage[uFlip[k]];
          if (
            Math.abs((vbi[0][0] + vbi[1][0] + vbi[2][0]) - c0x) >= 1e-5 ||
            Math.abs((vbi[0][1] + vbi[1][1] + vbi[2][1]) - c0y) >= 1e-5
          ) {
            sameEnd = false;
            break;
          }
        }
        if (!sameEnd) continue;
        const dv0 = allMotions[stF][uFlip[0]].dv;
        let bestMag = 0.0, ux = 0.0, uy = 0.0;
        for (let dk = 0; dk < 3; dk++) {
          const mag = Math.hypot(dv0[dk][0], dv0[dk][1]);
          if (mag > bestMag) {
            bestMag = mag;
            ux = dv0[dk][0] / mag;
            uy = dv0[dk][1] / mag;
          }
        }
        if (bestMag <= 1e-9) continue;
        let anc = Infinity;
        let maxZp = -Infinity;
        const uFlipSet = new Set();
        for (let k = 0; k < uFlip.length; k++) {
          const id = uFlip[k];
          uFlipSet.add(id);
          if (zPost[id] < anc) anc = zPost[id];
          if (zPost[id] > maxZp) maxZp = zPost[id];
        }
        // Only apply arcPly when stage stF actually flips 2D triangle
        // orientation; flat-translating stacks keep constant zPre ply
        // separation through stF until a later stage flips/separates them.
        const saA = (va0[1][0] - va0[0][0]) * (va0[2][1] - va0[0][1]) - (va0[1][1] - va0[0][1]) * (va0[2][0] - va0[0][0]);
        const saB = (vb0[1][0] - vb0[0][0]) * (vb0[2][1] - vb0[0][1]) - (vb0[1][1] - vb0[0][1]) * (vb0[2][0] - vb0[0][0]);
        if (saA * saB >= -1e-12) {
          coTransPacks.push({ stF, uTrans: uFlip, anc });
          continue;
        }
        let expandedPack = null;
        if (stF === nStages - 1 && stF >= 1) {
          const pk = `${postState[uFlip[0]].pos_4x[0]},${postState[uFlip[0]].pos_4x[1]}`;
          const pCell = postCells.get(pk) || [];
          let hasInter = false;
          for (let k = 0; k < pCell.length; k++) {
            const o = pCell[k];
            if (!uFlipSet.has(o) && zPost[o] > anc && zPost[o] < maxZp) {
              hasInter = true;
              break;
            }
          }
          if (hasInter) {
            const a0x = va0[0][0] + va0[1][0] + va0[2][0];
            const a0y = va0[0][1] + va0[1][1] + va0[2][1];
            const gTids = [];
            for (let k = 0; k < pCell.length; k++) {
              const o = pCell[k];
              if (allMotions[stF][o].kind !== "ARC") continue;
              const vao = vaStage[o];
              if (
                Math.abs((vao[0][0] + vao[1][0] + vao[2][0]) - a0x) < 1e-5
                && Math.abs((vao[0][1] + vao[1][1] + vao[2][1]) - a0y) < 1e-5
              ) {
                gTids.push(o);
              }
            }
            const gRev = gTids.slice().sort((a, b) => (zPost[b] - zPost[a]) || (a - b));
            let okOrd = true;
            let prevPos = -1;
            for (let k = 0; k < uFlip.length; k++) {
              const pos = gRev.indexOf(uFlip[k]);
              if (pos <= prevPos) {
                okOrd = false;
                break;
              }
              prevPos = pos;
            }
            if (okOrd) expandedPack = gRev;
          }
        }
        if (expandedPack !== null) {
          let ancG = Infinity;
          for (let k = 0; k < expandedPack.length; k++) {
            if (zPost[expandedPack[k]] < ancG) ancG = zPost[expandedPack[k]];
          }
          flippedPacks.push({ stF, uFlip: expandedPack, anc: ancG, ux, uy });
          finalRevPacks.push({ stF, gRev: expandedPack, ancG });
        } else {
          flippedPacks.push({ stF, uFlip, anc, ux, uy });
        }
      }

      const fpEffAnc = flippedPacks.map((fp) => fp.anc);
      for (let s = 1; s < nStages; s++) {
        for (let i = 0; i < nTris; i++) zPose[s][i] = zPost[i] * lsMono;
        for (const tids of preCells.values()) {
          // Keep unmoved stacked plies in pre-fold order right up to the
          // stage where they first move so stationary faces never swap early.
          const uS = [];
          for (let ti = 0; ti < tids.length; ti++) {
            const id = tids[ti];
            if (firstMov[id] >= s) uS.push(id);
          }
          if (uS.length < 2) continue;
          uS.sort((a, b) => (zPre[a] - zPre[b]) || (a - b));
          let inv = false;
          for (let k = 0; k < uS.length - 1; k++) {
            if (zPost[uS[k]] > zPost[uS[k + 1]]) {
              inv = true;
              break;
            }
          }
          if (!inv) continue;
          let minZp = Infinity;
          for (let k = 0; k < uS.length; k++) {
            const zp = zPost[uS[k]];
            if (zp < minZp) minZp = zp;
          }
          const kU = uS.length;
          for (let rU = 0; rU < kU; rU++) {
            zPose[s][uS[rU]] = (minZp + (rU / kU) * 0.5) * lsMono;
          }
        }
        for (let pi = 0; pi < flippedPacks.length; pi++) {
          const fp = flippedPacks[pi];
          if (s === fp.stF + 1) {
            let effAnc = fp.anc;
            const kU = fp.uFlip.length;
            let sumPrev = 0.0;
            let maxZpFp = -Infinity;
            const uFlipSetS = new Set();
            for (let k = 0; k < kU; k++) {
              const id = fp.uFlip[k];
              uFlipSetS.add(id);
              sumPrev += zPose[fp.stF][id];
              if (zPost[id] > maxZpFp) maxZpFp = zPost[id];
            }
            const zMidPrev = sumPrev / kU;
            const vaFp = poseTriV[fp.stF];
            const vaFp0 = vaFp[fp.uFlip[0]];
            const cFpX = vaFp0[0][0] + vaFp0[1][0] + vaFp0[2][0];
            const cFpY = vaFp0[0][1] + vaFp0[1][1] + vaFp0[2][1];
            for (let o = 0; o < nTris; o++) {
              if (uFlipSetS.has(o) || zPose[fp.stF][o] >= zMidPrev - 1e-9) continue;
              const vo = vaFp[o];
              if (
                Math.abs((vo[0][0] + vo[1][0] + vo[2][0]) - cFpX) < 1e-5
                && Math.abs((vo[0][1] + vo[1][1] + vo[2][1]) - cFpY) < 1e-5
              ) {
                if (zPost[o] > effAnc && zPost[o] <= maxZpFp) effAnc = zPost[o];
              }
            }
            fpEffAnc[pi] = effAnc;
            const baseOff = effAnc > fp.anc ? 0.5 : 0.0;
            const spanOff = effAnc > fp.anc ? 0.4 : 0.5;
            for (let rU = 0; rU < kU; rU++) {
              const id = fp.uFlip[kU - 1 - rU];
              zPose[s][id] = (effAnc + baseOff + (rU / kU) * spanOff) * lsMono;
            }
          }
        }
        for (let ci = 0; ci < coTransPacks.length; ci++) {
          const cpPack = coTransPacks[ci];
          if (s === cpPack.stF + 1) {
            const kU = cpPack.uTrans.length;
            for (let rU = 0; rU < kU; rU++) {
              zPose[s][cpPack.uTrans[rU]] = (cpPack.anc + (rU / kU) * 0.5) * lsMono;
            }
          }
        }
        for (let ri = 0; ri < finalRevPacks.length; ri++) {
          const fr = finalRevPacks[ri];
          if (s === fr.stF) {
            const kG = fr.gRev.length;
            for (let rG = 0; rG < kG; rG++) {
              zPose[s][fr.gRev[rG]] = (fr.ancG + (rG / kG) * 0.5) * lsMono;
            }
          }
        }
      }

      let revTotal = 0;
      for (let ri = 0; ri < finalRevPacks.length; ri++) revTotal += finalRevPacks[ri].gRev.length;
      const layerStride = 1 + flippedPacks.length + coTransPacks.length + revTotal;
      const statZsScaled = statZs.map((z) => z * layerStride);
      const statRefScaled = statRef * layerStride;

      const stages = [];
      const compatUs = [
        0.06, 0.12, 0.18, 0.24, 0.30, 0.36, 0.42, 0.46, 0.49,
        0.51, 0.54, 0.58, 0.64, 0.70, 0.76, 0.82, 0.88, 0.94,
      ];
      // In non-compatible bridge stages, smooth vertical layer separation
      // (shZl) leads on u in [0, 0.10] and settles on [0.90, 1.0] around
      // rigid-body tilt on [0.10, 0.90] so packed stacks clear cleanly and
      // dpRatio = shDp / shZl stays <= 1.0 without end-of-stage inflation.
      const bridgeUs = [
        0.06, 0.12, 0.16, 0.20, 0.24, 0.28, 0.32, 0.36, 0.38, 0.40,
        0.42, 0.44, 0.47, 0.485, 0.493, 0.507, 0.515, 0.53, 0.56,
        0.58, 0.60, 0.62, 0.64, 0.68, 0.72, 0.76, 0.80, 0.84, 0.88,
        0.94,
      ];

      for (let st = 0; st < nStages; st++) {
        const compat = isCompat[st];
        const motions = allMotions[st];
        const stageLayer = zPost.map((z) => z * layerStride);
        if (expXpbd[st] !== null) {
          stages.push({ compat: false, motions, thr: 0, zl: new Map(), stageLayer, arcPly: new Array(nTris).fill(null) });
          continue;
        }
        const zpA = zPose[st];
        const zpB = zPose[st + 1];
        if (st + 1 < nStages) {
          for (const tids of preCells.values()) {
            const uNext = [];
            for (let ti = 0; ti < tids.length; ti++) {
              const id = tids[ti];
              if (firstMov[id] >= st + 1) uNext.push(id);
            }
            if (uNext.length < 2) continue;
            uNext.sort((a, b) => (zPre[a] - zPre[b]) || (a - b));
            let inv = false;
            for (let k = 0; k < uNext.length - 1; k++) {
              if (zPost[uNext[k]] > zPost[uNext[k + 1]]) {
                inv = true;
                break;
              }
            }
            if (!inv) continue;
            let anc = Infinity;
            for (let k = 0; k < uNext.length; k++) {
              if (zPost[uNext[k]] < anc) anc = zPost[uNext[k]];
            }
            for (let k = 0; k < uNext.length; k++) stageLayer[uNext[k]] = anc * layerStride;
          }
        }

        const arcPly = new Array(nTris).fill(null);
        for (let ci = 0; ci < coTransPacks.length; ci++) {
          const cpPack = coTransPacks[ci];
          if (st === cpPack.stF) {
            const transLayer = cpPack.anc * layerStride + 1 + flippedPacks.length + ci;
            for (let k = 0; k < cpPack.uTrans.length; k++) {
              stageLayer[cpPack.uTrans[k]] = transLayer;
            }
          }
        }

        let revSubOff = 0;
        for (let ri = 0; ri < finalRevPacks.length; ri++) {
          const fr = finalRevPacks[ri];
          if (st === fr.stF - 1) {
            const baseSub = fr.ancG * layerStride + 1 + flippedPacks.length + coTransPacks.length + revSubOff;
            const reflByStart = new Map();
            const vaSt = poseTriV[st];
            for (let rG = 0; rG < fr.gRev.length; rG++) {
              const id = fr.gRev[rG];
              stageLayer[id] = baseSub + rG;
              if (motions[id].kind === "REFL") {
                const vaI = vaSt[id];
                const ck = `${Math.round((vaI[0][0] + vaI[1][0] + vaI[2][0]) * 1000.0)},${Math.round((vaI[0][1] + vaI[1][1] + vaI[2][1]) * 1000.0)}`;
                let grp = reflByStart.get(ck);
                if (!grp) {
                  grp = [];
                  reflByStart.set(ck, grp);
                }
                grp.push([rG, id]);
              }
            }
            for (const grp of reflByStart.values()) {
              if (grp.length < 2) continue;
              let invR = false;
              for (let k = 0; k < grp.length - 1; k++) {
                if (zpA[grp[k][1]] > zpA[grp[k + 1][1]]) {
                  invR = true;
                  break;
                }
              }
              if (invR) {
                const m0 = motions[grp[0][1]];
                const uxR = -m0.sdSign * m0.nx;
                const uyR = -m0.sdSign * m0.ny;
                let sumIn = 0.0, sumOut = 0.0;
                for (let k = 0; k < grp.length; k++) {
                  const id = grp[k][1];
                  sumIn += zpA[id];
                  sumOut += zpB[id];
                }
                const zMidIn = sumIn / grp.length;
                const zMidOut = sumOut / grp.length;
                const packSub = baseSub + grp[0][0];
                for (let k = 0; k < grp.length; k++) {
                  const id = grp[k][1];
                  stageLayer[id] = packSub;
                  arcPly[id] = [zMidIn, zMidOut, zpA[id] - zMidIn, zpB[id] - zMidOut, uxR, uyR];
                }
              }
            }
          }
          revSubOff += fr.gRev.length;
        }

        for (let pi = 0; pi < flippedPacks.length; pi++) {
          const fp = flippedPacks[pi];
          if (st === fp.stF) {
            let sumIn = 0.0, sumOut = 0.0;
            for (let k = 0; k < fp.uFlip.length; k++) {
              const id = fp.uFlip[k];
              sumIn += zpA[id];
              sumOut += zpB[id];
            }
            const zMidIn = sumIn / fp.uFlip.length;
            const zMidOut = sumOut / fp.uFlip.length;
            // Give each flippedPack its own sub-layer strictly between
            // effAnc and effAnc + 1 so unrelated cells sharing effAnc are still
            // separated by the DAG rather than colliding unchecked.
            const packLayer = fpEffAnc[pi] * layerStride + 1 + (useConnectedXpbd ? pi : 0);
            for (let k = 0; k < fp.uFlip.length; k++) {
              const id = fp.uFlip[k];
              stageLayer[id] = packLayer;
              arcPly[id] = [zMidIn, zMidOut, zpA[id] - zMidIn, zpB[id] - zMidOut, fp.ux, fp.uy];
            }
          }
        }

        const layerTris = new Map();
        for (let i = 0; i < nTris; i++) {
          const zk = stageLayer[i];
          let lt = layerTris.get(zk);
          if (!lt) {
            lt = [];
            layerTris.set(zk, lt);
          }
          lt.push(i);
        }
        const layersSorted = Array.from(layerTris.keys()).sort((a, b) => a - b);
        if (useConnectedXpbd && !compat) {
          for (let li = 0; li < layersSorted.length; li++) {
            const zk = layersSorted[li];
            const tids = layerTris.get(zk);
            const axisGroups = new Map();
            for (let ii = 0; ii < tids.length; ii++) {
              const i = tids[ii];
              const mi = motions[i];
              if (mi.kind !== "REFL") continue;
              const d0K = mi.pars[0][0] * mi.nx + mi.pars[0][1] * mi.ny;
              const ak = `${Math.floor(mi.nx * 1e4 + 0.5)},${Math.floor(mi.ny * 1e4 + 0.5)},${Math.floor(d0K * 1e3 + 0.5)}`;
              let grp = axisGroups.get(ak);
              if (!grp) {
                grp = [];
                axisGroups.set(ak, grp);
              }
              grp.push(i);
            }
            for (const gIds of axisGroups.values()) {
              let hasPos = false;
              let hasNeg = false;
              for (let gi = 0; gi < gIds.length; gi++) {
                const sgn = motions[gIds[gi]].sdSign;
                if (sgn > 0.0) hasPos = true;
                else if (sgn < 0.0) hasNeg = true;
              }
              if (hasPos && hasNeg) {
                for (let gi = 0; gi < gIds.length; gi++) {
                  const id = gIds[gi];
                  const mi = motions[id];
                  if (mi.sdSign !== 1.0) {
                    motions[id] = { ...mi, sdSign: 1.0 };
                  }
                }
              }
            }
          }
        }
        const thresholds = [-1, layersSorted[layersSorted.length - 1] + 1].concat(
          (compat || !useConnectedXpbd) ? statZsScaled : layersSorted
        );
        const legacyBridgeUs = [
          0.12, 0.16, 0.20, 0.24, 0.28, 0.32, 0.36, 0.40, 0.44, 0.48,
          0.51, 0.54, 0.55, 0.56, 0.57, 0.59, 0.62, 0.66, 0.70, 0.74,
          0.78, 0.82, 0.86, 0.90, 0.94, 0.97,
        ];
        const sampleUs = compat ? compatUs : (useConnectedXpbd ? bridgeUs : legacyBridgeUs);
        const margin = compat ? 0.035 : 0.055;
        const req4 = new Map();

        for (let ui = 0; ui < sampleUs.length; ui++) {
          const uS = sampleUs[ui];
          let ang, shZl, shDp;
          if (compat) {
            ang = Math.PI * uS;
            shZl = Math.sin(ang);
            shDp = shZl;
          } else {
            let um;
            if (useConnectedXpbd) {
              shZl = cpBridgeShZlJS(uS);
              um = Math.max(0.0, Math.min(1.0, (uS - 0.10) / 0.80));
            } else {
              const euZ = uS * uS * (3.0 - 2.0 * uS);
              shZl = Math.sin(Math.PI * euZ);
              um = Math.max(0.0, Math.min(1.0, (uS - 0.12) / 0.88));
            }
            const eum = um * um * (3.0 - 2.0 * um);
            ang = Math.PI * eum;
            shDp = Math.sin(ang);
          }
          const cosA = Math.cos(ang);
          const al = 0.5 * (1.0 - cosA);
          const sh2 = shDp * shDp;
          const shDn = sh2 * sh2;
          const dpRatio = shZl > 1e-9 ? shDp / shZl : 0.0;
          const shDenom = shZl > 0.10 ? shZl : 0.10;
          const triXY = new Array(nTris);
          const triXYP = new Array(nTris);
          const triXYM = new Array(nTris);
          const triDp = new Array(nTris);
          const triBb = new Array(nTris);
          const triDabs = new Float64Array(nTris);
          const triZb = new Float64Array(nTris);
          for (let i = 0; i < nTris; i++) {
            let [xy, dp] = cpPoseEvalTriXYDposJS(motions[i], ang, al, zScale);
            if (!compat) {
              dp = [dp[0] * dpRatio, dp[1] * dpRatio, dp[2] * dpRatio];
            }
            triXY[i] = xy;
            triDp[i] = dp;
            const ap = arcPly[i];
            let padX = 0.0;
            let padY = 0.0;
            if (ap !== null) {
              triZb[i] = (1.0 - al) * ap[0] + al * ap[1] + (cosA >= 0.0 ? ap[2] * cosA : -ap[3] * cosA);
              const dnP = (0.5 * (ap[2] - ap[3])) * shDn;
              const dxP = dnP * ap[4];
              const dyP = dnP * ap[5];
              triXYP[i] = [
                [xy[0][0] + dxP, xy[0][1] + dyP],
                [xy[1][0] + dxP, xy[1][1] + dyP],
                [xy[2][0] + dxP, xy[2][1] + dyP],
              ];
              triXYM[i] = [
                [xy[0][0] - dxP, xy[0][1] - dyP],
                [xy[1][0] - dxP, xy[1][1] - dyP],
                [xy[2][0] - dxP, xy[2][1] - dyP],
              ];
              padX = Math.abs(dxP);
              padY = Math.abs(dyP);
            } else {
              let zbI = (1.0 - al) * zpA[i] + al * zpB[i];
              if (useConnectedXpbd && !compat) zbI = (1.0 - shZl) * zbI + shZl * zpB[i];
              triZb[i] = zbI;
              triXYP[i] = xy;
              triXYM[i] = xy;
            }
            const x0 = xy[0][0], y0 = xy[0][1];
            const x1 = xy[1][0], y1 = xy[1][1];
            const x2 = xy[2][0], y2 = xy[2][1];
            triBb[i] = [
              (x0 < x1 && x0 < x2 ? x0 : (x1 < x2 ? x1 : x2)) - padX,
              (x0 > x1 && x0 > x2 ? x0 : (x1 > x2 ? x1 : x2)) + padX,
              (y0 < y1 && y0 < y2 ? y0 : (y1 < y2 ? y1 : y2)) - padY,
              (y0 > y1 && y0 > y2 ? y0 : (y1 > y2 ? y1 : y2)) + padY,
            ];
            const d0a = Math.abs(dp[0]), d1a = Math.abs(dp[1]), d2a = Math.abs(dp[2]);
            triDabs[i] = d0a > d1a && d0a > d2a ? d0a : (d1a > d2a ? d1a : d2a);
          }

          const lBb = new Map();
          const lDabs = new Map();
          const lZbMin = new Map();
          const lZbMax = new Map();
          for (let li = 0; li < layersSorted.length; li++) {
            const zk = layersSorted[li];
            const tids = layerTris.get(zk);
            let [lx0, lx1, ly0, ly1] = triBb[tids[0]];
            let ld = triDabs[tids[0]];
            let zbMn = triZb[tids[0]];
            let zbMx = zbMn;
            for (let ti = 1; ti < tids.length; ti++) {
              const id = tids[ti];
              const b = triBb[id];
              if (b[0] < lx0) lx0 = b[0];
              if (b[1] > lx1) lx1 = b[1];
              if (b[2] < ly0) ly0 = b[2];
              if (b[3] > ly1) ly1 = b[3];
              if (triDabs[id] > ld) ld = triDabs[id];
              const zbi = triZb[id];
              if (zbi < zbMn) zbMn = zbi;
              if (zbi > zbMx) zbMx = zbi;
            }
            lBb.set(zk, [lx0, lx1, ly0, ly1]);
            lDabs.set(zk, ld);
            lZbMin.set(zk, zbMn);
            lZbMax.set(zk, zbMx);
          }

          for (let idxA = 0; idxA < layersSorted.length; idxA++) {
            const za = layersSorted[idxA];
            const [ax0, ax1, ay0, ay1] = lBb.get(za);
            const lda = lDabs.get(za);
            const zbaMx = lZbMax.get(za);
            const tidsA = layerTris.get(za);
            for (let idxB = idxA + 1; idxB < layersSorted.length; idxB++) {
              const zb = layersSorted[idxB];
              const [bx0, bx1, by0, by1] = lBb.get(zb);
              if (ax1 <= bx0 + 1e-6 || bx1 <= ax0 + 1e-6 || ay1 <= by0 + 1e-6 || by1 <= ay0 + 1e-6) continue;
              const keyL = `${za},${zb}`;
              let r = req4.get(keyL);
              if (!r) r = [0.0, 0.0, 0.0, 0.0];
              const ubL = (
                lda
                + lDabs.get(zb)
                + margin
                + Math.max(0.0, zbaMx - lZbMin.get(zb)) / shDenom
                + ((st === 0 && uS <= 0.06) ? maxZPre * 0.65 : 0.0)
              );
              if (ubL <= r[0] && ubL <= r[1] && ubL <= r[2] && ubL <= r[3]) continue;
              const tidsB = layerTris.get(zb);
              for (let ai = 0; ai < tidsA.length; ai++) {
                const ia = tidsA[ai];
                const [tax0, tax1, tay0, tay1] = triBb[ia];
                if (tax1 <= bx0 + 1e-6 || bx1 <= tax0 + 1e-6 || tay1 <= by0 + 1e-6 || by1 <= tay0 + 1e-6) continue;
                const ta = triXY[ia];
                const da = triDp[ia];
                const apA = arcPly[ia];
                const ta3 = [
                  [ta[0][0], ta[0][1], da[0]],
                  [ta[1][0], ta[1][1], da[1]],
                  [ta[2][0], ta[2][1], da[2]],
                ];
                for (let bi = 0; bi < tidsB.length; bi++) {
                  const ib = tidsB[bi];
                  const [tbx0, tbx1, tby0, tby1] = triBb[ib];
                  if (tax1 <= tbx0 + 1e-6 || tbx1 <= tax0 + 1e-6 || tay1 <= tby0 + 1e-6 || tby1 <= tay0 + 1e-6) continue;
                  let dzBaseTerm = margin + Math.max(0.0, triZb[ia] - triZb[ib]) / shDenom;
                  if (st === 0 && uS <= 0.06 && zPre[ia] > zPre[ib]) {
                    dzBaseTerm += (zPre[ia] - zPre[ib]) * 0.65;
                  }
                  const ub = triDabs[ia] + triDabs[ib] + dzBaseTerm;
                  if (ub <= r[0] && ub <= r[1] && ub <= r[2] && ub <= r[3]) continue;
                  const db = triDp[ib];
                  if (apA === null && arcPly[ib] === null) {
                    const tb = triXY[ib];
                    const poly = cpPoseClipTri2DJS(ta, tb);
                    if (poly.length < 3) continue;
                    let area2 = 0.0;
                    for (let pi = 0; pi < poly.length; pi++) {
                      const p0 = poly[pi];
                      const p1 = poly[(pi + 1) % poly.length];
                      area2 += p0[0] * p1[1] - p1[0] * p0[1];
                    }
                    if (Math.abs(area2) < 2e-6) continue;
                    if (r[0] < margin) r[0] = margin;
                    if (r[1] < margin) r[1] = margin;
                    if (r[2] < margin) r[2] = margin;
                    if (r[3] < margin) r[3] = margin;
                    const tb3 = [
                      [tb[0][0], tb[0][1], db[0]],
                      [tb[1][0], tb[1][1], db[1]],
                      [tb[2][0], tb[2][1], db[2]],
                    ];
                    for (let pi = 0; pi < poly.length; pi++) {
                      const px = poly[pi][0], py = poly[pi][1];
                      const av = cpPoseTriZAtXYJS(ta3, px, py);
                      const bv = cpPoseTriZAtXYJS(tb3, px, py);
                      if (av !== null && bv !== null) {
                        const v00 = av - bv + dzBaseTerm;
                        const v01 = av + bv + dzBaseTerm;
                        const v10 = -av - bv + dzBaseTerm;
                        const v11 = -av + bv + dzBaseTerm;
                        if (v00 > r[0]) r[0] = v00;
                        if (v01 > r[1]) r[1] = v01;
                        if (v10 > r[2]) r[2] = v10;
                        if (v11 > r[3]) r[3] = v11;
                      }
                    }
                  } else {
                    const slotCfg = [
                      [0, 1.0, 1.0, triXYP[ia], triXYP[ib]],
                      [1, 1.0, -1.0, triXYP[ia], triXYM[ib]],
                      [2, -1.0, 1.0, triXYM[ia], triXYP[ib]],
                      [3, -1.0, -1.0, triXYM[ia], triXYM[ib]],
                    ];
                    for (let si = 0; si < 4; si++) {
                      const [slot, sa, sb, taS, tbS] = slotCfg[si];
                      if (ub <= r[slot]) continue;
                      const poly = cpPoseClipTri2DJS(taS, tbS);
                      if (poly.length < 3) continue;
                      let area2 = 0.0;
                      for (let pi = 0; pi < poly.length; pi++) {
                        const p0 = poly[pi];
                        const p1 = poly[(pi + 1) % poly.length];
                        area2 += p0[0] * p1[1] - p1[0] * p0[1];
                      }
                      if (Math.abs(area2) < 2e-6) continue;
                      if (r[slot] < margin) r[slot] = margin;
                      const ta3S = [
                        [taS[0][0], taS[0][1], da[0]],
                        [taS[1][0], taS[1][1], da[1]],
                        [taS[2][0], taS[2][1], da[2]],
                      ];
                      const tb3S = [
                        [tbS[0][0], tbS[0][1], db[0]],
                        [tbS[1][0], tbS[1][1], db[1]],
                        [tbS[2][0], tbS[2][1], db[2]],
                      ];
                      for (let pi = 0; pi < poly.length; pi++) {
                        const px = poly[pi][0], py = poly[pi][1];
                        const av = cpPoseTriZAtXYJS(ta3S, px, py);
                        const bv = cpPoseTriZAtXYJS(tb3S, px, py);
                        if (av !== null && bv !== null) {
                          const vS = sa * av - sb * bv + dzBaseTerm;
                          if (vS > r[slot]) r[slot] = vS;
                        }
                      }
                    }
                  }
                }
              }
              if (r[0] > 0.0 || r[1] > 0.0 || r[2] > 0.0 || r[3] > 0.0) {
                req4.set(keyL, r);
              }
            }
          }
        }

        if (useConnectedXpbd && !compat) {
          const triDpRangeAtTau = (taus, dps, tVal) => {
            let zLo = Infinity;
            let zHi = -Infinity;
            const edges = [[0, 1], [1, 2], [2, 0]];
            for (let ei = 0; ei < 3; ei++) {
              const k0 = edges[ei][0], k1 = edges[ei][1];
              const t0k = taus[k0], t1k = taus[k1];
              const dt = t1k - t0k;
              if (Math.abs(dt) <= 1e-12) {
                if (Math.abs(tVal - t0k) <= 1e-7) {
                  if (dps[k0] < zLo) zLo = dps[k0];
                  if (dps[k0] > zHi) zHi = dps[k0];
                  if (dps[k1] < zLo) zLo = dps[k1];
                  if (dps[k1] > zHi) zHi = dps[k1];
                }
              } else if (
                (t0k - 1e-7 <= tVal && tVal <= t1k + 1e-7) ||
                (t1k - 1e-7 <= tVal && tVal <= t0k + 1e-7)
              ) {
                const frac = Math.max(0.0, Math.min(1.0, (tVal - t0k) / dt));
                const zv = dps[k0] + frac * (dps[k1] - dps[k0]);
                if (zv < zLo) zLo = zv;
                if (zv > zHi) zHi = zv;
              }
            }
            return [zLo, zHi];
          };

          const reflMid = new Map();
          for (let li = 0; li < layersSorted.length; li++) {
            const zk = layersSorted[li];
            const tids = layerTris.get(zk);
            const items = [];
            for (let ii = 0; ii < tids.length; ii++) {
              const i = tids[ii];
              const mi = motions[i];
              if (mi.kind !== "REFL") continue;
              const nxM = mi.nx, nyM = mi.ny, txM = mi.tx, tyM = mi.ty;
              const bParM = mi.bPar, parsM = mi.pars, sdsM = mi.sds, sdSignM = mi.sdSign;
              const d0M = parsM[0][0] * nxM + parsM[0][1] * nyM;
              const cM = zScale * sdSignM;
              const dpM = [cM * sdsM[0], cM * sdsM[1], cM * sdsM[2]];
              const tauM = [
                (parsM[0][0] + 0.5 * bParM * txM) * txM + (parsM[0][1] + 0.5 * bParM * tyM) * tyM,
                (parsM[1][0] + 0.5 * bParM * txM) * txM + (parsM[1][1] + 0.5 * bParM * tyM) * tyM,
                (parsM[2][0] + 0.5 * bParM * txM) * txM + (parsM[2][1] + 0.5 * bParM * tyM) * tyM,
              ];
              const apM = arcPly[i];
              let zbM, d0Sh, tauSh;
              if (apM !== null) {
                zbM = 0.5 * (apM[0] + apM[1]);
                const dnM = 0.5 * (apM[2] - apM[3]);
                d0Sh = dnM * (apM[4] * nxM + apM[5] * nyM);
                tauSh = dnM * (apM[4] * txM + apM[5] * tyM);
              } else {
                zbM = zpB[i];
                d0Sh = 0.0;
                tauSh = 0.0;
              }
              items.push({ i, nxM, nyM, d0M, d0Sh, tauSh, tauM, dpM, zbM });
            }
            if (items.length > 0) reflMid.set(zk, items);
          }

          const reflLayers = layersSorted.filter((zk) => reflMid.has(zk));
          const slotMidCfg = [
            [0, 1.0, 1.0],
            [1, 1.0, -1.0],
            [2, -1.0, 1.0],
            [3, -1.0, -1.0],
          ];
          for (let idxA = 0; idxA < reflLayers.length; idxA++) {
            const za = reflLayers[idxA];
            const itemsA = reflMid.get(za);
            for (let idxB = idxA + 1; idxB < reflLayers.length; idxB++) {
              const zb = reflLayers[idxB];
              const itemsB = reflMid.get(zb);
              const keyL = `${za},${zb}`;
              let r = req4.get(keyL);
              if (r === undefined) r = [0.0, 0.0, 0.0, 0.0];
              let changed = false;
              for (let ai = 0; ai < itemsA.length; ai++) {
                const itA = itemsA[ai];
                for (let bi = 0; bi < itemsB.length; bi++) {
                  const itB = itemsB[bi];
                  if (Math.abs(itA.nxM - itB.nxM) > 1e-5 || Math.abs(itA.nyM - itB.nyM) > 1e-5) continue;
                  const dzBaseMid = margin + Math.max(0.0, itA.zbM - itB.zbM);
                  for (let si = 0; si < 4; si++) {
                    const [slot, sa, sb] = slotMidCfg[si];
                    if (Math.abs((itA.d0M + sa * itA.d0Sh) - (itB.d0M + sb * itB.d0Sh)) > 1e-4) continue;
                    const taS = [itA.tauM[0] + sa * itA.tauSh, itA.tauM[1] + sa * itA.tauSh, itA.tauM[2] + sa * itA.tauSh];
                    const tbS = [itB.tauM[0] + sb * itB.tauSh, itB.tauM[1] + sb * itB.tauSh, itB.tauM[2] + sb * itB.tauSh];
                    const tLo = Math.max(Math.min(taS[0], taS[1], taS[2]), Math.min(tbS[0], tbS[1], tbS[2]));
                    const tHi = Math.min(Math.max(taS[0], taS[1], taS[2]), Math.max(tbS[0], tbS[1], tbS[2]));
                    if (tHi - tLo <= 1e-5) continue;
                    if (r[slot] < margin) {
                      r[slot] = margin;
                      changed = true;
                    }
                    const daS = [sa * itA.dpM[0], sa * itA.dpM[1], sa * itA.dpM[2]];
                    const dbS = [sb * itB.dpM[0], sb * itB.dpM[1], sb * itB.dpM[2]];
                    const tCands = [tLo, tHi, taS[0], taS[1], taS[2], tbS[0], tbS[1], tbS[2]];
                    for (let ci = 0; ci < tCands.length; ci++) {
                      const tv = tCands[ci];
                      if (tv < tLo - 1e-7 || tv > tHi + 1e-7) continue;
                      const [, hiA] = triDpRangeAtTau(taS, daS, tv);
                      const [loB] = triDpRangeAtTau(tbS, dbS, tv);
                      if (hiA > -Infinity && loB < Infinity) {
                        const reqV = hiA - loB + dzBaseMid;
                        if (reqV > r[slot]) {
                          r[slot] = reqV;
                          changed = true;
                        }
                      }
                    }
                  }
                }
              }
              if (changed && (r[0] > 0.0 || r[1] > 0.0 || r[2] > 0.0 || r[3] > 0.0)) {
                req4.set(keyL, r);
              }
            }
          }
        }

        const adjLayerCounts = new Map();
        for (let ei = 0; ei < topoEdges.length; ei++) {
          const ea = topoEdges[ei][0], eb = topoEdges[ei][1];
          const la = stageLayer[ea], lb = stageLayer[eb];
          if (la !== lb) {
            let ma = adjLayerCounts.get(la);
            if (!ma) {
              ma = new Map();
              adjLayerCounts.set(la, ma);
            }
            ma.set(lb, (ma.get(lb) || 0) + 1);
            let mb = adjLayerCounts.get(lb);
            if (!mb) {
              mb = new Map();
              adjLayerCounts.set(lb, mb);
            }
            mb.set(la, (mb.get(la) || 0) + 1);
          }
        }
        const adjLayers = new Map();
        for (const [lk, nbrs] of adjLayerCounts.entries()) {
          const pairs = Array.from(nbrs.entries()).sort((a, b) => a[0] - b[0]);
          adjLayers.set(lk, pairs);
        }
        const statSetScaled = new Set(statZsScaled);
        const layersRev = layersSorted.slice().reverse();

        let bestScore = null;
        let bestThr = thresholds[0];
        let bestZl = null;
        for (let ti = 0; ti < thresholds.length; ti++) {
          const thr = thresholds[ti];
          const zl = new Map();
          const inEdges = new Map();
          const outEdges = new Map();
          for (let li = 0; li < layersSorted.length; li++) {
            inEdges.set(layersSorted[li], []);
            outEdges.set(layersSorted[li], []);
          }
          for (let idxB = 0; idxB < layersSorted.length; idxB++) {
            const zb = layersSorted[idxB];
            const sbI = zb < thr ? 1 : 0;
            let bestZ = (useConnectedXpbd || idxB === 0) ? 0.0 : zl.get(layersSorted[idxB - 1]);
            for (let idxA = 0; idxA < idxB; idxA++) {
              const za = layersSorted[idxA];
              const r = req4.get(`${za},${zb}`);
              if (r !== undefined) {
                const saI = za < thr ? 2 : 0;
                const g = r[saI + sbI];
                if (g > 0.0) {
                  inEdges.get(zb).push([za, g]);
                  outEdges.get(za).push([zb, g]);
                  if (zl.get(za) + g > bestZ) {
                    bestZ = zl.get(za) + g;
                  }
                }
              }
            }
            zl.set(zb, bestZ);
          }
          const relaxIters = useConnectedXpbd ? 6 : 0;
          for (let iter = 0; iter < relaxIters; iter++) {
            for (let passIdx = 0; passIdx < 2; passIdx++) {
              const passOrder = passIdx === 0 ? layersRev : layersSorted;
              for (let pi2 = 0; pi2 < passOrder.length; pi2++) {
                const zCur = passOrder[pi2];
                let lo = -1e9;
                const ine = inEdges.get(zCur);
                for (let k = 0; k < ine.length; k++) {
                  const candLo = zl.get(ine[k][0]) + ine[k][1];
                  if (candLo > lo) lo = candLo;
                }
                let hi = 1e9;
                const oute = outEdges.get(zCur);
                for (let k = 0; k < oute.length; k++) {
                  const candHi = zl.get(oute[k][0]) - oute[k][1];
                  if (candHi < hi) hi = candHi;
                }
                if (lo > hi) continue;
                let wsum = 0.0, vsum = 0.0;
                const nbrs = adjLayers.get(zCur);
                if (nbrs) {
                  for (let k = 0; k < nbrs.length; k++) {
                    const nbL = nbrs[k][0], wt = nbrs[k][1];
                    wsum += wt;
                    vsum += wt * zl.get(nbL);
                  }
                }
                if (statSetScaled.has(zCur) && zl.has(statRefScaled)) {
                  wsum += 20.0;
                  vsum += 20.0 * zl.get(statRefScaled);
                }
                let tgt;
                if (wsum > 0.0) tgt = vsum / wsum;
                else if (lo > -1e8 && hi < 1e8) tgt = 0.5 * (lo + hi);
                else if (lo > -1e8) tgt = lo;
                else if (hi < 1e8) tgt = hi;
                else tgt = zl.has(statRefScaled) ? zl.get(statRefScaled) : 0.0;
                if (tgt < lo) tgt = lo;
                if (tgt > hi) tgt = hi;
                zl.set(zCur, tgt);
              }
            }
          }
          const shift = zl.has(statRefScaled) ? zl.get(statRefScaled) : 0.0;
          let mnAll = Infinity, mxAll = -Infinity;
          for (const [k, v] of zl.entries()) {
            const nv = v - shift;
            zl.set(k, nv);
            if (nv < mnAll) mnAll = nv;
            if (nv > mxAll) mxAll = nv;
          }
          let statGap = 0.0;
          let mnS = Infinity, mxS = -Infinity, statCnt = 0;
          for (let si2 = 0; si2 < statZsScaled.length; si2++) {
            const sk = statZsScaled[si2];
            if (!zl.has(sk)) continue;
            const sv = zl.get(sk);
            if (sv < mnS) mnS = sv;
            if (sv > mxS) mxS = sv;
            statCnt++;
          }
          if (statCnt > 1) statGap = mxS - mnS;
          const span = mxAll - mnAll;
          let seam = 0.0;
          for (const [la, nbrs] of adjLayers.entries()) {
            const zla = zl.get(la);
            for (let k = 0; k < nbrs.length; k++) {
              const lb = nbrs[k][0];
              if (lb > la) {
                const dSe = Math.abs(zla - zl.get(lb));
                if (dSe > seam) seam = dSe;
              }
            }
          }
          const score = [
            Math.floor(statGap * 1e4 + 0.5),
            Math.floor(span * 1e4 + 0.5),
            Math.floor(seam * 1e4 + 0.5),
            thr,
          ];
          let better = bestScore === null;
          if (!better) {
            for (let k = 0; k < 4; k++) {
              if (score[k] !== bestScore[k]) {
                better = score[k] < bestScore[k];
                break;
              }
            }
          }
          if (better) {
            bestScore = score;
            bestThr = thr;
            bestZl = zl;
          }
        }
        stages.push({ compat, motions, thr: bestThr, zl: bestZl, stageLayer, arcPly });
      }

      let minZPre = Infinity;
      for (let i = 0; i < nTris; i++) {
        if (zPre[i] < minZPre) minZPre = zPre[i];
      }
      const buildCreaseEdges = (underside) => {
        if (!Array.isArray(step.crease_segments) || step.crease_segments.length === 0) {
          return [];
        }
        const topTris = [];
        for (const tids of preCells.values()) {
          let bestT = tids[0];
          for (let ti = 1; ti < tids.length; ti++) {
            const id = tids[ti];
            if (underside) {
              if (zPre[id] < zPre[bestT] || (zPre[id] === zPre[bestT] && id < bestT)) bestT = id;
            } else {
              if (zPre[id] > zPre[bestT] || (zPre[id] === zPre[bestT] && id > bestT)) bestT = id;
            }
          }
          topTris.push(bestT);
        }
        const preXY = poseTriV[0];
        const edgeBest = new Map();
        const edgePairs = [[0, 1], [1, 2], [2, 0]];
        for (let sIdx = 0; sIdx < step.crease_segments.length; sIdx++) {
          const seg = step.crease_segments[sIdx];
          const ax = seg[0][0], ay = seg[0][1];
          const bx = seg[1][0], by = seg[1][1];
          const pol = seg[2];
          const dx = bx - ax, dy = by - ay;
          const segLen2 = dx * dx + dy * dy;
          if (segLen2 < 1e-12) continue;
          const segLen = Math.sqrt(segLen2);
          for (let ti = 0; ti < topTris.length; ti++) {
            const tid = topTris[ti];
            const v = preXY[tid];
            for (let ei = 0; ei < 3; ei++) {
              const k0 = edgePairs[ei][0], k1 = edgePairs[ei][1];
              const x0 = v[k0][0], y0 = v[k0][1];
              const x1 = v[k1][0], y1 = v[k1][1];
              if (
                Math.abs((x0 - ax) * dy - (y0 - ay) * dx) > 1e-4 * segLen
                || Math.abs((x1 - ax) * dy - (y1 - ay) * dx) > 1e-4 * segLen
              ) {
                continue;
              }
              const ex = x1 - x0, ey = y1 - y0;
              const elen2 = ex * ex + ey * ey;
              if (elen2 < 1e-12) continue;
              const sa = ((ax - x0) * ex + (ay - y0) * ey) / elen2;
              const sb = ((bx - x0) * ex + (by - y0) * ey) / elen2;
              let sLo = Math.max(0.0, Math.min(sa, sb));
              let sHi = Math.min(1.0, Math.max(sa, sb));
              if (sHi - sLo <= 1e-4) continue;
              if (sLo < 1e-6) sLo = 0.0;
              if (sHi > 1.0 - 1e-6) sHi = 1.0;
              const cx0 = x0 + sLo * ex, cy0 = y0 + sLo * ey;
              const cx1 = x0 + sHi * ex, cy1 = y0 + sHi * ey;
              const rx0 = Math.round(cx0 * 1000.0), ry0 = Math.round(cy0 * 1000.0);
              const rx1 = Math.round(cx1 * 1000.0), ry1 = Math.round(cy1 * 1000.0);
              const swap = rx0 > rx1 || (rx0 === rx1 && ry0 > ry1);
              const ek = swap ? [rx1, ry1, rx0, ry0] : [rx0, ry0, rx1, ry1];
              const ekStr = `${ek[0]},${ek[1]},${ek[2]},${ek[3]}`;
              const pri0 = underside ? -zPost[tid] : zPost[tid];
              const cur = edgeBest.get(ekStr);
              if (
                !cur
                || pri0 > cur.pri0
                || (pri0 === cur.pri0 && tid > cur.tid)
              ) {
                edgeBest.set(ekStr, { ek, pri0, tid, k0, k1, sLo, sHi, pol });
              }
            }
          }
        }
        const entries = Array.from(edgeBest.values());
        entries.sort((a, b) => (
          (a.ek[0] - b.ek[0])
          || (a.ek[1] - b.ek[1])
          || (a.ek[2] - b.ek[2])
          || (a.ek[3] - b.ek[3])
        ));
        return entries.map((e) => [e.tid, e.k0, e.k1, e.sLo, e.sHi, e.pol]);
      };

      return {
        stages,
        xpbdStages: expXpbd,
        intervals,
        tLand,
        zPre,
        zPost,
        zPose,
        maxZPre,
        minZPre,
        maxZ,
        minZPost,
        lsMono,
        zScale,
        postXY: poseTriV[poseTriV.length - 1],
        gw,
        creaseEdgesFront: buildCreaseEdges(false),
        creaseEdgesBack: buildCreaseEdges(true),
      };
    };

    const sol = compute();
    if (!byPost) {
      byPost = new Map();
      _cpPoseChainCacheJS.set(preState, byPost);
    }
    if (!byCrease) {
      byCrease = new Map();
      byPost.set(postState, byCrease);
    }
    byCrease.set(creaseKey, sol);
    return sol;
  }

  function evalCpPoseChain3DJS(sol, preState, postState, movingSet, hPre, hPost, gxFn, gyFn, undersideView, t, sinT, layerStep, baseHover) {
    const numTris = preState.length;
    const outVerts = new Array(numTris);
    const outPasses = new Int32Array(numTris);
    const outRanks = new Float64Array(numTris);
    const outNormals = new Array(numTris);
    const outPlaneOffsets = new Array(numTris);
    const movPts = [];

    const evalCreases = () => {
      // Map every crease directly onto its owning triangle's 3D edge so
      // separated layers never bridge across empty air with floating chords.
      const edges = undersideView ? sol.creaseEdgesBack : sol.creaseEdgesFront;
      if (!edges || edges.length === 0) return null;
      const creases = [];
      for (let i = 0; i < edges.length; i++) {
        const [tid, k0, k1, sLo, sHi, pol] = edges[i];
        const pts = outVerts[tid];
        const a3 = pts[k0], b3 = pts[k1];
        const dx3 = b3[0] - a3[0], dy3 = b3[1] - a3[1], dz3 = b3[2] - a3[2];
        const polV = undersideView ? (pol === "M" ? "V" : (pol === "V" ? "M" : pol)) : pol;
        creases.push([
          [a3[0] + sLo * dx3, a3[1] + sLo * dy3, a3[2] + sLo * dz3 + 0.025],
          [a3[0] + sHi * dx3, a3[1] + sHi * dy3, a3[2] + sHi * dz3 + 0.025],
          polV,
        ]);
      }
      return creases;
    };

    if (sinT < 1e-6) {
      const usePost = t >= 0.5;
      for (let tid = 0; tid < numTris; tid++) {
        const ts = usePost ? postState[tid] : preState[tid];
        const r = usePost ? hPost[tid] : hPre[tid];
        const z = baseHover + r * layerStep;
        const pts = ts.verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy), z]);
        outVerts[tid] = pts;
        outPasses[tid] = 1;
        outRanks[tid] = r;
        outNormals[tid] = [0.0, 0.0, 1.0];
        outPlaneOffsets[tid] = z;
        if (movingSet.has(tid)) movPts.push(pts[0], pts[1], pts[2]);
      }
      return {
        outVerts,
        outPasses,
        outRanks,
        outNormals,
        outPlaneOffsets,
        outRigidFids: null,
        coarseFaceTris: null,
        coarseCreases3d: evalCreases(),
        movPts,
        hoverLift: 0.0,
        outPocketSide: null,
      };
    }

    const { gw, zPre, zPost, maxZPre, minZPre, maxZ, minZPost, lsMono, zScale, tLand } = sol;
    if (t >= tLand) {
      const w = smoothRamp(t, tLand, Math.min(1.0, tLand + 0.05));
      const postXY = sol.postXY;
      for (let tid = 0; tid < numTris; tid++) {
        const zvMono = undersideView ? (maxZ - zPost[tid]) * lsMono : (zPost[tid] - minZPost) * lsMono;
        const zvEnd = hPost[tid] * layerStep;
        const z = baseHover + (1.0 - w) * zvMono + w * zvEnd;
        const xy = postXY[tid];
        const pts = [
          [undersideView ? gw - xy[0][0] : xy[0][0], xy[0][1], z],
          [undersideView ? gw - xy[1][0] : xy[1][0], xy[1][1], z],
          [undersideView ? gw - xy[2][0] : xy[2][0], xy[2][1], z],
        ];
        outVerts[tid] = pts;
        outPasses[tid] = 1;
        outRanks[tid] = hPost[tid];
        outNormals[tid] = [0.0, 0.0, 1.0];
        outPlaneOffsets[tid] = z;
        if (movingSet.has(tid)) movPts.push(pts[0], pts[1], pts[2]);
      }
      return {
        outVerts,
        outPasses,
        outRanks,
        outNormals,
        outPlaneOffsets,
        outRigidFids: null,
        coarseFaceTris: null,
        coarseCreases3d: evalCreases(),
        movPts,
        hoverLift: 0.0,
        outPocketSide: null,
      };
    }

    const intervals = sol.intervals;
    let st = intervals.length - 1;
    for (let idx = 0; idx < intervals.length; idx++) {
      if (t <= intervals[idx][1]) {
        st = idx;
        break;
      }
    }
    const [t0S, t1S] = intervals[st];
    const u = Math.max(0.0, Math.min(1.0, (t - t0S) / (t1S - t0S)));
    const { compat, motions, thr, zl, stageLayer, arcPly } = sol.stages[st];
    const xpbdSt = sol.xpbdStages ? sol.xpbdStages[st] : null;
    const zpA = sol.zPose[st];
    const zpB = sol.zPose[st + 1];

    const rawVerts = new Array(numTris);
    const zBaseViews = new Float64Array(numTris);
    let minZ = Infinity;
    const maxZMono = maxZ * lsMono;
    let shDp = 1.0;
    let xpbdIsStat = null;
    let xpbdFlatEnds = false;
    if (xpbdSt !== null && xpbdSt !== undefined) {
      const kfsX = xpbdSt.kfs;
      const triSvsX = xpbdSt.triSvs;
      const vaX = xpbdSt.vA;
      const vbX = xpbdSt.vB;
      xpbdIsStat = xpbdSt.isStat;
      const nsX = xpbdSt.nSteps;
      const ft = u * nsX;
      const k0 = Math.min(nsX, Math.max(0, Math.floor(ft)));
      const k1 = Math.min(nsX, k0 + 1);
      const frac = ft - k0;
      const kf0 = kfsX[k0];
      const kf1 = kfsX[k1];
      const omF = 1.0 - frac;
      const pV = new Array(kf0.length);
      for (let i = 0; i < kf0.length; i++) {
        pV[i] = [
          kf0[i][0] * omF + kf1[i][0] * frac,
          kf0[i][1] * omF + kf1[i][1] * frac,
          kf0[i][2] * omF + kf1[i][2] * frac,
        ];
      }
      const wA = 1.0 - smoothRamp(u, 0.0, 0.06);
      const wB = smoothRamp(u, 0.92, 1.0);
      xpbdFlatEnds = wA >= 0.999999 || wB >= 0.999999;
      const uZ = u * u * (3.0 - 2.0 * u);
      const shZ = Math.sin(Math.PI * u);
      for (let tid = 0; tid < numTris; tid++) {
        let zbLin = (1.0 - uZ) * zpA[tid] + uZ * zpB[tid];
        if (!xpbdIsStat[tid] && shZ > 1e-6) {
          zbLin += ((zPost[tid] & 1) ? 0.35 : -0.35) * lsMono * shZ;
        }
        const svt = triSvsX[tid];
        const vat = vaX[tid];
        const vbt = vbX[tid];
        const cPts = new Array(3);
        for (let k = 0; k < 3; k++) {
          const pv = pV[svt[k]];
          let x = pv[0], y = pv[1], z = pv[2] + zbLin;
          if (wA > 0.0) {
            x = x * (1.0 - wA) + vat[k][0] * wA;
            y = y * (1.0 - wA) + vat[k][1] * wA;
            z = z * (1.0 - wA) + zpA[tid] * wA;
          }
          if (wB > 0.0) {
            x = x * (1.0 - wB) + vbt[k][0] * wB;
            y = y * (1.0 - wB) + vbt[k][1] * wB;
            z = z * (1.0 - wB) + zpB[tid] * wB;
          }
          if (undersideView) {
            x = gw - x;
            z = maxZMono - z;
          }
          if (z < minZ) minZ = z;
          cPts[k] = [x, y, z];
        }
        zBaseViews[tid] = undersideView ? (maxZMono - zbLin) : zbLin;
        rawVerts[tid] = cPts;
      }
    } else {
      let eu, ang, shZl;
      if (compat) {
        eu = u * u * (3.0 - 2.0 * u);
        ang = Math.PI * eu;
        shZl = Math.sin(ang);
        shDp = shZl;
      } else {
        let um;
        if (zScale > 0.9) {
          shZl = cpBridgeShZlJS(u);
          um = Math.max(0.0, Math.min(1.0, (u - 0.10) / 0.80));
        } else {
          const euZ = u * u * (3.0 - 2.0 * u);
          shZl = Math.sin(Math.PI * euZ);
          um = Math.max(0.0, Math.min(1.0, (u - 0.12) / 0.88));
        }
        eu = um * um * (3.0 - 2.0 * um);
        ang = Math.PI * eu;
        shDp = Math.sin(ang);
      }
      const cosA = Math.cos(ang);
      const al = 0.5 * (1.0 - cosA);
      const sh2 = shDp * shDp;
      const shDn = sh2 * sh2;

      for (let tid = 0; tid < numTris; tid++) {
        const zp = stageLayer[tid];
        const sT = zp < thr ? -1.0 : 1.0;
        let [xy, dp] = cpPoseEvalTriXYDposJS(motions[tid], ang, al, zScale);
        const ap = arcPly[tid];
        let zBaseC;
        if (ap !== null) {
          const dzPly = cosA >= 0.0 ? ap[2] * cosA : -ap[3] * cosA;
          zBaseC = (1.0 - al) * ap[0] + al * ap[1] + dzPly + shZl * zl.get(zp);
          const dn = sT * (0.5 * (ap[2] - ap[3])) * shDn;
          const ux = ap[4], uy = ap[5];
          xy = [
            [xy[0][0] + dn * ux, xy[0][1] + dn * uy],
            [xy[1][0] + dn * ux, xy[1][1] + dn * uy],
            [xy[2][0] + dn * ux, xy[2][1] + dn * uy],
          ];
        } else {
          let zbLin = (1.0 - al) * zpA[tid] + al * zpB[tid];
          if (zScale > 0.9 && !compat) zbLin = (1.0 - shZl) * zbLin + shZl * zpB[tid];
          zBaseC = zbLin + shZl * zl.get(zp);
        }
        const c0 = zBaseC + shDp * sT * dp[0];
        const c1 = zBaseC + shDp * sT * dp[1];
        const c2 = zBaseC + shDp * sT * dp[2];
        let zBaseV, z0, z1, z2, pts;
        if (undersideView) {
          zBaseV = maxZMono - zBaseC;
          z0 = maxZMono - c0; z1 = maxZMono - c1; z2 = maxZMono - c2;
          pts = [
            [gw - xy[0][0], xy[0][1], z0],
            [gw - xy[1][0], xy[1][1], z1],
            [gw - xy[2][0], xy[2][1], z2],
          ];
        } else {
          zBaseV = zBaseC;
          z0 = c0; z1 = c1; z2 = c2;
          pts = [
            [xy[0][0], xy[0][1], z0],
            [xy[1][0], xy[1][1], z1],
            [xy[2][0], xy[2][1], z2],
          ];
        }
        if (z0 < minZ) minZ = z0;
        if (z1 < minZ) minZ = z1;
        if (z2 < minZ) minZ = z2;
        zBaseViews[tid] = zBaseV;
        rawVerts[tid] = pts;
      }
    }

    if (!Number.isFinite(minZ)) minZ = 0.0;
    const wStart = smoothRamp(t, 0.0, Math.min(0.05, intervals[0][1]));
    const invLs = 1.0 / Math.max(lsMono, 1e-6);
    const deltas = new Float64Array(numTris);
    let minAdj = 0.0;
    for (let tid = 0; tid < numTris; tid++) {
      const z0Canon = (undersideView ? (maxZPre - zPre[tid]) : (zPre[tid] - minZPre)) * lsMono;
      const delta = (1.0 - wStart) * (hPre[tid] * layerStep - z0Canon);
      deltas[tid] = delta;
      const rv = rawVerts[tid];
      for (let k = 0; k < 3; k++) {
        const zv = (rv[k][2] - minZ) + delta;
        if (zv < minAdj) minAdj = zv;
      }
    }
    const zLift = baseHover - minAdj;
    for (let tid = 0; tid < numTris; tid++) {
      const rv = rawVerts[tid];
      const delta = deltas[tid];
      const pts = [
        [rv[0][0], rv[0][1], zLift + (rv[0][2] - minZ) + delta],
        [rv[1][0], rv[1][1], zLift + (rv[1][2] - minZ) + delta],
        [rv[2][0], rv[2][1], zLift + (rv[2][2] - minZ) + delta],
      ];
      const kd = motions[tid].kind;
      const isFlatTri = xpbdIsStat !== null
        ? (xpbdFlatEnds || xpbdIsStat[tid])
        : (shDp < 1e-6 || kd === "STAT" || kd === "TRANS" || kd === "ROT");
      const zRank = (zBaseViews[tid] - minZ) + delta - minAdj;
      outVerts[tid] = pts;
      outPasses[tid] = 1;
      outRanks[tid] = zRank * invLs;
      outNormals[tid] = isFlatTri ? [0.0, 0.0, 1.0] : null;
      outPlaneOffsets[tid] = isFlatTri ? pts[0][2] : null;
      if (movingSet.has(tid)) movPts.push(pts[0], pts[1], pts[2]);
    }
    return {
      outVerts,
      outPasses,
      outRanks,
      outNormals,
      outPlaneOffsets,
      outRigidFids: null,
      coarseFaceTris: null,
      coarseCreases3d: evalCreases(),
      movPts,
      hoverLift: 0.0,
      outPocketSide: null,
    };
  }

  function distPtToSegsJS(px, py, segs) {
    let best = Infinity;
    for (let i = 0; i < segs.length; i++) {
      const [ax, ay, bx, by] = segs[i];
      const dx = bx - ax;
      const dy = by - ay;
      const l2 = dx * dx + dy * dy;
      let d;
      if (l2 < 1e-12) {
        d = Math.hypot(px - ax, py - ay);
      } else {
        let u = ((px - ax) * dx + (py - ay) * dy) / l2;
        if (u < 0.0) u = 0.0;
        else if (u > 1.0) u = 1.0;
        d = Math.hypot(px - (ax + u * dx), py - (ay + u * dy));
      }
      if (d < best) best = d;
    }
    return best;
  }

  function ptInTriBary2dJS(px, py, t2, eps = 1e-6) {
    const x0 = t2[0][0], y0 = t2[0][1];
    const x1 = t2[1][0], y1 = t2[1][1];
    const x2 = t2[2][0], y2 = t2[2][1];
    const den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
    if (Math.abs(den) < 1e-12) return null;
    const l0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / den;
    const l1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / den;
    const l2 = 1.0 - l0 - l1;
    if (l0 >= -eps && l1 >= -eps && l2 >= -eps) return [l0, l1, l2];
    return null;
  }

  function closestPtTri2dJS(px, py, t2) {
    const b = ptInTriBary2dJS(px, py, t2, 0.0);
    if (b !== null) return [0.0, b];
    let bestD2 = Infinity;
    let bestX = px;
    let bestY = py;
    for (let k = 0; k < 3; k++) {
      const k1 = (k + 1) % 3;
      const ax = t2[k][0], ay = t2[k][1];
      const bx = t2[k1][0], by = t2[k1][1];
      const dx = bx - ax, dy = by - ay;
      const l2 = dx * dx + dy * dy;
      let qx, qy;
      if (l2 < 1e-12) {
        qx = ax;
        qy = ay;
      } else {
        let u = ((px - ax) * dx + (py - ay) * dy) / l2;
        if (u < 0.0) u = 0.0;
        else if (u > 1.0) u = 1.0;
        qx = ax + u * dx;
        qy = ay + u * dy;
      }
      const d2 = (px - qx) * (px - qx) + (py - qy) * (py - qy);
      if (d2 < bestD2) {
        bestD2 = d2;
        bestX = qx;
        bestY = qy;
      }
    }
    const x0 = t2[0][0], y0 = t2[0][1];
    const x1 = t2[1][0], y1 = t2[1][1];
    const x2 = t2[2][0], y2 = t2[2][1];
    const den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
    if (Math.abs(den) < 1e-12) return [bestD2, [1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0]];
    const l0 = ((y1 - y2) * (bestX - x2) + (x2 - x1) * (bestY - y2)) / den;
    const l1 = ((y2 - y0) * (bestX - x2) + (x0 - x2) * (bestY - y2)) / den;
    return [bestD2, [l0, l1, 1.0 - l0 - l1]];
  }

  function segSegIntersect2dJS(a0, a1, b0, b1) {
    const dx1 = a1[0] - a0[0], dy1 = a1[1] - a0[1];
    const dx2 = b1[0] - b0[0], dy2 = b1[1] - b0[1];
    const den = dx1 * dy2 - dy1 * dx2;
    if (Math.abs(den) < 1e-9) return null;
    const rx = b0[0] - a0[0], ry = b0[1] - a0[1];
    const u = (rx * dy2 - ry * dx2) / den;
    const v = (rx * dy1 - ry * dx1) / den;
    if (u > 1e-4 && u < 1.0 - 1e-4 && v > 1e-4 && v < 1.0 - 1e-4) {
      return [u, v];
    }
    return null;
  }

  function computeCpMonotoneRanksJS(preState, postState, zPreFn, zPostFn, hPre, hPost, topo) {
    const numTris = preState.length;
    const zsPreSet = new Set();
    const zsPostSet = new Set();
    for (let i = 0; i < numTris; i++) {
      zsPreSet.add(zPreFn(preState[i]));
      zsPostSet.add(zPostFn(postState[i]));
    }
    const zsPre = Array.from(zsPreSet).sort((a, b) => a - b);
    const zsPost = Array.from(zsPostSet).sort((a, b) => a - b);
    const ziPre = new Map();
    const ziPost = new Map();
    for (let i = 0; i < zsPre.length; i++) ziPre.set(zsPre[i], i);
    for (let i = 0; i < zsPost.length; i++) ziPost.set(zsPost[i], i);

    let maxHp = 0;
    let maxHq = 0;
    for (let i = 0; i < numTris; i++) {
      if (hPre[i] > maxHp) maxHp = hPre[i];
      if (hPost[i] > maxHq) maxHq = hPost[i];
    }
    if (numTris === 0) { maxHp = 1; maxHq = 1; }
    const sPreNaive = zsPre.length > 1 ? maxHp / Math.max(1, zsPre.length - 1) : 0.0;
    const sPostNaive = zsPost.length > 1 ? maxHq / Math.max(1, zsPost.length - 1) : 0.0;

    const ziPreOf = new Int32Array(numTris);
    const ziPostOf = new Int32Array(numTris);
    for (let i = 0; i < numTris; i++) {
      ziPreOf[i] = ziPre.get(zPreFn(preState[i]));
      ziPostOf[i] = ziPost.get(zPostFn(postState[i]));
    }

    let c = 1.0;
    for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
      const [t1, t2] = topo.edges[eIdx];
      if (preState[t1].z !== preState[t2].z) continue;
      const allow = Math.max(Math.abs(hPre[t1] - hPre[t2]), Math.abs(hPost[t1] - hPost[t2]));
      const dzQ = Math.abs(ziPostOf[t1] - ziPostOf[t2]);
      if (dzQ > 0 && sPostNaive > 0.0 && allow > 0) {
        const cand = allow / (dzQ * sPostNaive);
        if (cand < c) c = cand;
      }
    }

    const sPost = sPostNaive * c;
    const sPre = sPost > 0.0 ? Math.min(sPreNaive * c, sPost) : (sPreNaive * c);
    const hpEff = new Float64Array(numTris);
    const hqEff = new Float64Array(numTris);
    for (let i = 0; i < numTris; i++) {
      hpEff[i] = ziPreOf[i] * sPre;
      hqEff[i] = ziPostOf[i] * sPost;
    }
    const cpStepScale = sPost > 0.0 ? Math.min(sPost, 1.0) : 1.0;
    return { hpEff, hqEff, ziPreOf, ziPostOf, cpStepScale };
  }

  function floodMcPocketLayerJS(seedTids, statIds, statSet, baseStatSet, blockedStatSet, zPreFn, preState, topo, preByPos, up) {
    const numTris = preState.length;
    const compOf = new Int32Array(numTris).fill(-1);
    const compTris = [];
    for (let sIdx = 0; sIdx < statIds.length; sIdx++) {
      const tid = statIds[sIdx];
      if (compOf[tid] >= 0) continue;
      const cid = compTris.length;
      const z0 = zPreFn(preState[tid]);
      const comp = [];
      const stk = [tid];
      compOf[tid] = cid;
      while (stk.length > 0) {
        const u = stk.pop();
        comp.push(u);
        const nbs = topo.adj[u];
        for (let ni = 0; ni < nbs.length; ni++) {
          const nb = nbs[ni];
          if (statSet.has(nb) && compOf[nb] < 0 && zPreFn(preState[nb]) === z0) {
            compOf[nb] = cid;
            stk.push(nb);
          }
        }
      }
      compTris.push(comp);
    }
    const blockedBase = new Uint8Array(compTris.length);
    for (let cid = 0; cid < compTris.length; cid++) {
      const tris = compTris[cid];
      for (let i = 0; i < tris.length; i++) {
        if (baseStatSet.has(tris[i])) {
          blockedBase[cid] = 1;
          break;
        }
      }
    }
    const sel = new Set();
    const queue = [];
    const sortedSeeds = Array.from(seedTids).sort((a, b) => a - b);
    for (let sIdx = 0; sIdx < sortedSeeds.length; sIdx++) {
      const tid = sortedSeeds[sIdx];
      const cid = compOf[tid];
      if (cid >= 0 && !blockedBase[cid] && !blockedStatSet.has(tid) && !sel.has(tid)) {
        sel.add(tid);
        queue.push(tid);
      }
    }
    while (queue.length > 0) {
      const u = queue.pop();
      const zt = zPreFn(preState[u]);
      const nbs = topo.adj[u];
      for (let ni = 0; ni < nbs.length; ni++) {
        const nb = nbs[ni];
        const nc = compOf[nb];
        if (
          nc >= 0 &&
          !blockedBase[nc] &&
          !blockedStatSet.has(nb) &&
          !sel.has(nb) &&
          zPreFn(preState[nb]) === zt
        ) {
          sel.add(nb);
          queue.push(nb);
        }
      }
      const list = preByPos.get(triPosKey(preState[u])) || [];
      for (let oi = 0; oi < list.length; oi++) {
        const o = list[oi];
        const ot = o.tri_id;
        const oc = compOf[ot];
        if (oc >= 0 && !blockedBase[oc] && !blockedStatSet.has(ot) && !sel.has(ot)) {
          const zo = zPreFn(o);
          if ((up && zo > zt) || (!up && zo < zt)) {
            sel.add(ot);
            queue.push(ot);
          }
        }
      }
    }
    return sel;
  }

  function getMultiCreaseCacheJS(d, simStep, preState, postState, step, movingSet, movingIds, hPre, hPost, undersideView) {
    let stepCache = _MC_CACHE.get(preState);
    if (!stepCache) {
      stepCache = new WeakMap();
      _MC_CACHE.set(preState, stepCache);
    }
    const stepObj = step || preState;
    let viewCache = stepCache.get(stepObj);
    if (!viewCache) {
      viewCache = new Map();
      stepCache.set(stepObj, viewCache);
    }
    const isCpCollapse = Boolean(step && (
      step.fold_type === "cp_collapse" || step.compound_params?.use_cp_pockets
    ));
    const cacheKey = `${simStep}:${undersideView ? 1 : 0}:${isCpCollapse ? 1 : 0}:${movingIds.length}`;
    if (viewCache.has(cacheKey)) return viewCache.get(cacheKey);

    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const sub = Math.max(1, d.subgrid || 1);
    const scale2x = 2.0 * sub;
    const numTris = preState.length;
    const gStates = getGuideStates(d);
    const step0 = gStates[0];
    const topo = getTopoAdjCachedJS(step0);

    const gxFn = (vx2x) => {
      const g = vx2x / scale2x;
      return undersideView ? gw - g : g;
    };
    const gyFn = (vy2x) => vy2x / scale2x;

    const vPreAll = new Array(numTris);
    const mot = new Array(numTris);
    for (let tid = 0; tid < numTris; tid++) {
      const v0 = preState[tid].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      const v1 = postState[tid].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      vPreAll[tid] = v0;

      const dx0 = v0[1][0] - v0[0][0], dy0 = v0[1][1] - v0[0][1];
      const ex0 = v0[2][0] - v0[0][0], ey0 = v0[2][1] - v0[0][1];
      const det = dx0 * ey0 - dy0 * ex0;
      if (Math.abs(det) < 1e-9) {
        mot[tid] = { a: 1, b: 0, c: 0, dd: 1, tx: 0, ty: 0, key: "1,0,0,1,0,0" };
      } else {
        const dx1 = v1[1][0] - v1[0][0], dy1 = v1[1][1] - v1[0][1];
        const ex1 = v1[2][0] - v1[0][0], ey1 = v1[2][1] - v1[0][1];
        const a = Math.round((dx1 * ey0 - ex1 * dy0) / det) || 0;
        const b = Math.round((-dx1 * ex0 + ex1 * dx0) / det) || 0;
        const c = Math.round((dy1 * ey0 - ey1 * dy0) / det) || 0;
        const dd = Math.round((-dy1 * ex0 + ey1 * dx0) / det) || 0;
        const tx = (Math.round((v1[0][0] - (a * v0[0][0] + b * v0[0][1])) * 1e6) / 1e6) || 0;
        const ty = (Math.round((v1[0][1] - (c * v0[0][0] + dd * v0[0][1])) * 1e6) / 1e6) || 0;
        mot[tid] = { a, b, c, dd, tx, ty, key: `${a},${b},${c},${dd},${tx},${ty}` };
      }
    }

    // Canonical Union-Find merging physical vertices on the same preState layer (smaller root wins)
    const totalCorners = numTris * 3;
    const parent = new Int32Array(totalCorners);
    for (let i = 0; i < totalCorners; i++) parent[i] = i;
    const findRoot = (x) => {
      while (parent[x] !== x) {
        parent[x] = parent[parent[x]];
        x = parent[x];
      }
      return x;
    };
    const unionRoot = (aPt, bPt) => {
      const ra = findRoot(aPt);
      const rb = findRoot(bPt);
      if (ra !== rb) {
        if (ra < rb) parent[rb] = ra;
        else parent[ra] = rb;
      }
    };

    for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
      const [t1, t2] = topo.edges[eIdx];
      if (preState[t1].z === preState[t2].z) {
        const u1 = step0[t1].verts_2x;
        const u2 = step0[t2].verts_2x;
        for (let k1 = 0; k1 < 3; k1++) {
          for (let k2 = 0; k2 < 3; k2++) {
            if (u1[k1][0] === u2[k2][0] && u1[k1][1] === u2[k2][1]) {
              unionRoot(t1 * 3 + k1, t2 * 3 + k2);
            }
          }
        }
      }
    }
    const rootOf = new Int32Array(totalCorners);
    for (let i = 0; i < totalCorners; i++) rootOf[i] = findRoot(i);

    const maxZPre = preState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);
    const maxZPost = postState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);
    const zPreFn = (ts) => (undersideView ? maxZPre - ts.z : ts.z);
    const zPostFn = (ts) => (undersideView ? maxZPost - ts.z : ts.z);

    const statIds = [];
    const statSet = new Set();
    const preByPos = new Map();
    const postByPos = new Map();
    for (let tid = 0; tid < numTris; tid++) {
      if (!movingSet.has(tid)) {
        statIds.push(tid);
        statSet.add(tid);
      }
      const pkP = triPosKey(preState[tid]);
      let arrP = preByPos.get(pkP);
      if (!arrP) { arrP = []; preByPos.set(pkP, arrP); }
      arrP.push(preState[tid]);
      const pkQ = triPosKey(postState[tid]);
      let arrQ = postByPos.get(pkQ);
      if (!arrQ) { arrQ = []; postByPos.set(pkQ, arrQ); }
      arrQ.push(postState[tid]);
    }
    postByPos.forEach((arrQ) => {
      arrQ.sort((a, b) => a.tri_id - b.tri_id);
    });

    let baseZPost = null;
    const baseStatIds = [];
    const isBelowBase = new Uint8Array(numTris);
    let hasBelowBase = false;
    const passSide = new Int8Array(numTris).fill(1);
    const statZCounts = new Map();
    for (let i = 0; i < statIds.length; i++) {
      const zv = zPostFn(postState[statIds[i]]);
      statZCounts.set(zv, (statZCounts.get(zv) || 0) + 1);
    }
    let bestCnt = -1;
    statZCounts.forEach((cnt, zv) => {
      if (cnt > bestCnt || (cnt === bestCnt && zv < baseZPost)) {
        bestCnt = cnt;
        baseZPost = zv;
      }
    });
    if (baseZPost !== null) {
      for (let i = 0; i < statIds.length; i++) {
        const tid = statIds[i];
        if (zPostFn(postState[tid]) === baseZPost) baseStatIds.push(tid);
      }
      for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
        const tid = movingIds[mIdx];
        const zv = zPostFn(postState[tid]);
        if (zv < baseZPost) {
          isBelowBase[tid] = 1;
          hasBelowBase = true;
          passSide[tid] = -1;
        }
      }
    }
    const baseStatSet = new Set(baseStatIds);

    // Track Union-Find root vertices anchored on stationary triangles
    const statRoots = new Set();
    for (let i = 0; i < statIds.length; i++) {
      const tid = statIds[i];
      for (let k = 0; k < 3; k++) statRoots.add(rootOf[tid * 3 + k]);
    }

    const { hpEff, hqEff, ziPreOf, ziPostOf, cpStepScale } = isCpCollapse
      ? computeCpMonotoneRanksJS(preState, postState, zPreFn, zPostFn, hPre, hPost, topo)
      : { hpEff: hPre, hqEff: hPost, ziPreOf: null, ziPostOf: null, cpStepScale: 1.0 };

    // Split pinned crease vertices by integer pre/post rank key and assign dense IDs sorted by (vr, kp, kq)
    const vTrisByTuple = new Map();
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const tid = movingIds[mIdx];
      const hpKey = isCpCollapse ? ziPreOf[tid] : hPre[tid];
      const hqKey = isCpCollapse ? ziPostOf[tid] : hPost[tid];
      for (let k = 0; k < 3; k++) {
        const vr = rootOf[tid * 3 + k];
        const hp = statRoots.has(vr) ? hpKey : -1;
        const hq = statRoots.has(vr) ? hqKey : -1;
        const pk = `${vr},${hp},${hq}`;
        let entry = vTrisByTuple.get(pk);
        if (!entry) {
          entry = { vkey: [vr, hp, hq], isPinned: hp >= 0, entries: [] };
          vTrisByTuple.set(pk, entry);
        }
        entry.entries.push({ tid, k });
      }
    }

    const nodesList = Array.from(vTrisByTuple.values()).sort(
      (A, B) => (A.vkey[0] - B.vkey[0]) || (A.vkey[1] - B.vkey[1]) || (A.vkey[2] - B.vkey[2])
    );
    const numNodes = nodesList.length;
    const nodePinned = new Uint8Array(numNodes);
    const nodeIdByTuple = new Map();
    for (let nid = 0; nid < numNodes; nid++) {
      const vk = nodesList[nid].vkey;
      nodePinned[nid] = nodesList[nid].isPinned ? 1 : 0;
      nodeIdByTuple.set(`${vk[0]},${vk[1]},${vk[2]}`, nid);
    }

    const nodeIdOf = new Int32Array(totalCorners).fill(-1);
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const tid = movingIds[mIdx];
      const hpKey = isCpCollapse ? ziPreOf[tid] : hPre[tid];
      const hqKey = isCpCollapse ? ziPostOf[tid] : hPost[tid];
      for (let k = 0; k < 3; k++) {
        const vr = rootOf[tid * 3 + k];
        const hp = statRoots.has(vr) ? hpKey : -1;
        const hq = statRoots.has(vr) ? hqKey : -1;
        nodeIdOf[tid * 3 + k] = nodeIdByTuple.get(`${vr},${hp},${hq}`);
      }
    }

    if (isCpCollapse && hasBelowBase) {
      const cpBucketsInit = new Map();
      for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
        const tid = movingIds[mIdx];
        const mcKey = `0|${triPosKey(preState[tid])}|${mot[tid].key}`;
        let mb = cpBucketsInit.get(mcKey);
        if (!mb) {
          mb = [];
          cpBucketsInit.set(mcKey, mb);
        }
        mb.push(tid);
      }
      cpBucketsInit.forEach((grp) => {
        if (grp.length < 2) return;
        let mzp = 0, mzq = 0;
        for (let j = 0; j < grp.length; j++) {
          mzp += hpEff[grp[j]];
          mzq += hqEff[grp[j]];
        }
        mzp /= grp.length;
        mzq /= grp.length;
        if (grp.every((i) => (hpEff[i] - mzp) * (mzq - hqEff[i]) >= -1e-9)) {
          if (grp.some((tid) => !isBelowBase[tid])) {
            for (let j = 0; j < grp.length; j++) passSide[grp[j]] = 1;
          }
        }
      });
    }

    let mcLiftedSet = new Set();
    let mcLoweredSet = new Set();
    let liftSegs = [];
    let lowSegs = [];
    const liftedRoots = new Set();
    const loweredRoots = new Set();
    let hasPinFpLift = false;
    let hasPinFpLow = false;
    let cpLiftComp = new Map();
    let cpLowComp = new Map();
    let cpLiftSegs = [];
    let cpLowSegs = [];
    let cpLiftHinges = [];
    let cpLowHinges = [];
    let cpLiftRootCid = new Map();
    let cpLowRootCid = new Map();
    const coveredAboveStat = new Set();
    const coveredBelowStat = new Set();
    const movStatAboveFixed = Array.from({ length: numTris }, () => []);
    const movStatBelowFixed = Array.from({ length: numTris }, () => []);
    const movStatAboveLifted = Array.from({ length: numTris }, () => []);
    const movStatBelowLifted = Array.from({ length: numTris }, () => []);
    const movStatAboveLowered = Array.from({ length: numTris }, () => []);
    const movStatBelowLowered = Array.from({ length: numTris }, () => []);
    const mmCornerRaw = [];

    const overUpSeeds = new Set();
    const underDnSeeds = new Set();
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const m = movingIds[mIdx];
      const isBelowM = isCpCollapse ? (passSide[m] < 0) : Boolean(isBelowBase[m]);
      const zm = zPostFn(postState[m]);
      const list = postByPos.get(triPosKey(postState[m])) || [];
      for (let oi = 0; oi < list.length; oi++) {
        const o = list[oi];
        if (statSet.has(o.tri_id)) {
          const zo = zPostFn(o);
          if (zo < zm) {
            coveredAboveStat.add(o.tri_id);
            if (baseZPost !== null && isBelowM) underDnSeeds.add(o.tri_id);
          } else if (zo > zm) {
            coveredBelowStat.add(o.tri_id);
            if (baseZPost !== null && !isBelowM) overUpSeeds.add(o.tri_id);
          }
        }
      }
    }

    if (baseZPost !== null) {
      coveredAboveStat.forEach((tid) => overUpSeeds.delete(tid));
      coveredBelowStat.forEach((tid) => underDnSeeds.delete(tid));
      if (overUpSeeds.size > 0) {
        mcLiftedSet = floodMcPocketLayerJS(
          overUpSeeds, statIds, statSet, baseStatSet, coveredAboveStat, zPreFn, preState, topo, preByPos, true
        );
      }
      if (underDnSeeds.size > 0) {
        mcLoweredSet = floodMcPocketLayerJS(
          underDnSeeds, statIds, statSet, baseStatSet, coveredBelowStat, zPreFn, preState, topo, preByPos, false
        );
      }
      mcLiftedSet.forEach((u) => {
        for (let k = 0; k < 3; k++) liftedRoots.add(rootOf[u * 3 + k]);
      });
      mcLoweredSet.forEach((u) => {
        for (let k = 0; k < 3; k++) loweredRoots.add(rootOf[u * 3 + k]);
      });

      if (!isCpCollapse) {
        const pocketAnchorSegs = (pset, proots, isLift) => {
          const seenS = new Set();
          const outS = [];
          const sortedU = Array.from(pset).sort((a, b) => a - b);
          for (let ui = 0; ui < sortedU.length; ui++) {
            const u = sortedU[ui];
            const nbs = topo.adj[u];
            for (let ni = 0; ni < nbs.length; ni++) {
              const nb = nbs[ni];
              if (statSet.has(nb) && !pset.has(nb)) {
                const uv = step0[u].verts_2x;
                const nv = step0[nb].verts_2x;
                const sh = [];
                for (let k = 0; k < 3; k++) {
                  if (nv.some((q) => q[0] === uv[k][0] && q[1] === uv[k][1])) sh.push(k);
                }
                if (sh.length === 2) {
                  const p0 = vPreAll[u][sh[0]];
                  const p1 = vPreAll[u][sh[1]];
                  const le = p0[0] < p1[0] || (p0[0] === p1[0] && p0[1] <= p1[1]);
                  const qa = le ? p0 : p1;
                  const qb = le ? p1 : p0;
                  const sk = `${qa[0]},${qa[1]}-${qb[0]},${qb[1]}`;
                  if (!seenS.has(sk)) {
                    seenS.add(sk);
                    outS.push([p0[0], p0[1], p1[0], p1[1]]);
                  }
                }
              }
            }
          }
          const otherStatRoots = new Set();
          for (let si = 0; si < statIds.length; si++) {
            const u = statIds[si];
            if (!pset.has(u)) {
              for (let k = 0; k < 3; k++) otherStatRoots.add(rootOf[u * 3 + k]);
            }
          }
          for (let ui = 0; ui < sortedU.length; ui++) {
            const u = sortedU[ui];
            for (let k = 0; k < 3; k++) {
              if (otherStatRoots.has(rootOf[u * 3 + k])) {
                const p0 = vPreAll[u][k];
                const sk = `${p0[0]},${p0[1]}-${p0[0]},${p0[1]}`;
                if (!seenS.has(sk)) {
                  seenS.add(sk);
                  outS.push([p0[0], p0[1], p0[0], p0[1]]);
                }
              }
            }
          }
          for (let nid = 0; nid < numNodes; nid++) {
            const node = nodesList[nid];
            if (node.isPinned && proots.has(node.vkey[0])) {
              const staysUnshifted = isLift
                ? !node.entries.every((ent) => passSide[ent.tid] > 0)
                : !node.entries.every((ent) => passSide[ent.tid] < 0);
              if (staysUnshifted) {
                const ent0 = node.entries[0];
                const p0 = vPreAll[ent0.tid][ent0.k];
                const sk = `${p0[0]},${p0[1]}-${p0[0]},${p0[1]}`;
                if (!seenS.has(sk)) {
                  seenS.add(sk);
                  outS.push([p0[0], p0[1], p0[0], p0[1]]);
                }
              }
            }
          }
          return outS;
        };
        if (mcLiftedSet.size > 0) liftSegs = pocketAnchorSegs(mcLiftedSet, liftedRoots, true);
        if (mcLoweredSet.size > 0) lowSegs = pocketAnchorSegs(mcLoweredSet, loweredRoots, false);

        if (liftedRoots.size > 0 || loweredRoots.size > 0) {
          for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
            const [t1, t2] = topo.edges[eIdx];
            if (preState[t1].z !== preState[t2].z && movingSet.has(t1) && movingSet.has(t2)) {
              const u1 = step0[t1].verts_2x;
              const u2 = step0[t2].verts_2x;
              for (let k1 = 0; k1 < 3; k1++) {
                for (let k2 = 0; k2 < 3; k2++) {
                  if (u1[k1][0] === u2[k2][0] && u1[k1][1] === u2[k2][1]) {
                    const r1 = rootOf[t1 * 3 + k1];
                    const r2 = rootOf[t2 * 3 + k2];
                    if (statRoots.has(r1) && statRoots.has(r2)) {
                      if (liftedRoots.has(r1) !== liftedRoots.has(r2)) hasPinFpLift = true;
                      if (loweredRoots.has(r1) !== loweredRoots.has(r2)) hasPinFpLow = true;
                    }
                  }
                }
              }
            }
          }
        }
      } else {
        const fpCornerPairsCp = [];
        if (liftedRoots.size > 0 || loweredRoots.size > 0) {
          for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
            const [t1, t2] = topo.edges[eIdx];
            if (preState[t1].z !== preState[t2].z && movingSet.has(t1) && movingSet.has(t2)) {
              const u1 = step0[t1].verts_2x;
              const u2 = step0[t2].verts_2x;
              for (let k1 = 0; k1 < 3; k1++) {
                for (let k2 = 0; k2 < 3; k2++) {
                  if (u1[k1][0] === u2[k2][0] && u1[k1][1] === u2[k2][1]) {
                    const r1 = rootOf[t1 * 3 + k1];
                    const r2 = rootOf[t2 * 3 + k2];
                    if (statRoots.has(r1) && statRoots.has(r2)) {
                      fpCornerPairsCp.push([r1, r2, vPreAll[t1][k1], vPreAll[t2][k2]]);
                    }
                  }
                }
              }
            }
          }
        }

        const buildCpPocketComponents = (pset, isLift) => {
          if (pset.size === 0) return [new Map(), [], [], new Map()];
          const otherStatRoots = new Set();
          for (let si = 0; si < statIds.length; si++) {
            const u = statIds[si];
            if (!pset.has(u)) {
              for (let k = 0; k < 3; k++) otherStatRoots.add(rootOf[u * 3 + k]);
            }
          }
          const sortedP = Array.from(pset).sort((a, b) => a - b);
          const compOfTri = new Map();
          const comps = [];
          for (let si = 0; si < sortedP.length; si++) {
            const seedU = sortedP[si];
            if (compOfTri.has(seedU)) continue;
            const cid = comps.length;
            const cset = new Set([seedU]);
            compOfTri.set(seedU, cid);
            const q = [seedU];
            let qi = 0;
            while (qi < q.length) {
              const u = q[qi++];
              const zu = zPreFn(preState[u]);
              const nbs = topo.adj[u];
              for (let ni = 0; ni < nbs.length; ni++) {
                const nb = nbs[ni];
                if (pset.has(nb) && !cset.has(nb) && Math.abs(zPreFn(preState[nb]) - zu) <= 1e-9) {
                  cset.add(nb);
                  compOfTri.set(nb, cid);
                  q.push(nb);
                }
              }
              const vList = preByPos.get(triPosKey(preState[u])) || [];
              for (let vi = 0; vi < vList.length; vi++) {
                const nb = vList[vi].tri_id;
                if (pset.has(nb) && !cset.has(nb)) {
                  cset.add(nb);
                  compOfTri.set(nb, cid);
                  q.push(nb);
                }
              }
            }
            comps.push(cset);
          }

          const rootComps = new Map();
          for (let cid = 0; cid < comps.length; cid++) {
            comps[cid].forEach((u) => {
              for (let k = 0; k < 3; k++) {
                const r = rootOf[u * 3 + k];
                let sIds = rootComps.get(r);
                if (!sIds) {
                  sIds = new Set();
                  rootComps.set(r, sIds);
                }
                sIds.add(cid);
              }
            });
          }
          const pinRootsAll = new Set(otherStatRoots);
          rootComps.forEach((cids, r) => {
            if (cids.size >= 2) pinRootsAll.add(r);
          });

          const compSegs = [];
          const compHinges = [];
          for (let cid = 0; cid < comps.length; cid++) {
            const cset = comps[cid];
            const cSorted = Array.from(cset).sort((a, b) => a - b);
            const croots = new Set();
            for (let ui = 0; ui < cSorted.length; ui++) {
              const u = cSorted[ui];
              for (let k = 0; k < 3; k++) croots.add(rootOf[u * 3 + k]);
            }
            const seenS = new Set();
            const outS = [];
            const realPtsMap = new Map();
            const addPt = (p) => {
              const pk = `${p[0]},${p[1]}`;
              if (!realPtsMap.has(pk)) realPtsMap.set(pk, [p[0], p[1]]);
            };
            for (let ui = 0; ui < cSorted.length; ui++) {
              const u = cSorted[ui];
              const nbs = topo.adj[u];
              for (let ni = 0; ni < nbs.length; ni++) {
                const nb = nbs[ni];
                if (statSet.has(nb) && !cset.has(nb)) {
                  const uv = step0[u].verts_2x;
                  const nv = step0[nb].verts_2x;
                  const sh = [];
                  for (let k = 0; k < 3; k++) {
                    if (nv.some((q) => q[0] === uv[k][0] && q[1] === uv[k][1])) sh.push(k);
                  }
                  if (sh.length === 2) {
                    const p0 = vPreAll[u][sh[0]];
                    const p1 = vPreAll[u][sh[1]];
                    const le = p0[0] < p1[0] || (p0[0] === p1[0] && p0[1] <= p1[1]);
                    const qa = le ? p0 : p1;
                    const qb = le ? p1 : p0;
                    const sk = `${qa[0]},${qa[1]}-${qb[0]},${qb[1]}`;
                    if (!seenS.has(sk)) {
                      seenS.add(sk);
                      outS.push([p0[0], p0[1], p1[0], p1[1]]);
                      addPt(p0);
                      addPt(p1);
                    }
                  }
                }
              }
            }
            for (let ui = 0; ui < cSorted.length; ui++) {
              const u = cSorted[ui];
              for (let k = 0; k < 3; k++) {
                if (pinRootsAll.has(rootOf[u * 3 + k])) {
                  const p0 = vPreAll[u][k];
                  const sk = `${p0[0]},${p0[1]}-${p0[0]},${p0[1]}`;
                  if (!seenS.has(sk)) {
                    seenS.add(sk);
                    outS.push([p0[0], p0[1], p0[0], p0[1]]);
                    addPt(p0);
                  }
                }
              }
            }
            for (let nid = 0; nid < numNodes; nid++) {
              const node = nodesList[nid];
              if (node.isPinned && croots.has(node.vkey[0])) {
                const staysUnshifted = isLift
                  ? !node.entries.every((ent) => passSide[ent.tid] > 0)
                  : !node.entries.every((ent) => passSide[ent.tid] < 0);
                if (staysUnshifted) {
                  const ent0 = node.entries[0];
                  const p0 = vPreAll[ent0.tid][ent0.k];
                  const sk = `${p0[0]},${p0[1]}-${p0[0]},${p0[1]}`;
                  if (!seenS.has(sk)) {
                    seenS.add(sk);
                    outS.push([p0[0], p0[1], p0[0], p0[1]]);
                    addPt(p0);
                  }
                }
              }
            }
            for (let fi = 0; fi < fpCornerPairsCp.length; fi++) {
              const [r1, r2, pr1, pr2] = fpCornerPairsCp[fi];
              const in1 = croots.has(r1);
              const in2 = croots.has(r2);
              if (in1 !== in2) {
                const p0 = in1 ? pr1 : pr2;
                const sk = `${p0[0]},${p0[1]}-${p0[0]},${p0[1]}`;
                if (!seenS.has(sk)) {
                  seenS.add(sk);
                  outS.push([p0[0], p0[1], p0[0], p0[1]]);
                  addPt(p0);
                }
              }
            }
            for (let ui = 0; ui < cSorted.length; ui++) {
              const vsU = vPreAll[cSorted[ui]];
              for (let k = 0; k < 3; k++) {
                const p0 = vsU[k];
                const p1 = vsU[(k + 1) % 3];
                if (realPtsMap.has(`${p0[0]},${p0[1]}`) && realPtsMap.has(`${p1[0]},${p1[1]}`)) {
                  const le = p0[0] < p1[0] || (p0[0] === p1[0] && p0[1] <= p1[1]);
                  const qa = le ? p0 : p1;
                  const qb = le ? p1 : p0;
                  const sk = `${qa[0]},${qa[1]}-${qb[0]},${qb[1]}`;
                  if (!seenS.has(sk)) {
                    seenS.add(sk);
                    outS.push([p0[0], p0[1], p1[0], p1[1]]);
                  }
                }
              }
            }

            let hl = null;
            if (realPtsMap.size >= 2) {
              const ptsL = Array.from(realPtsMap.values()).sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));
              const p0 = ptsL[0];
              const p1 = ptsL[ptsL.length - 1];
              const L = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
              if (L > 1e-6) {
                const nx = -(p1[1] - p0[1]) / L;
                const ny = (p1[0] - p0[0]) / L;
                if (ptsL.every((p) => Math.abs((p[0] - p0[0]) * nx + (p[1] - p0[1]) * ny) < 1e-6)) {
                  let mn = Infinity;
                  let mx = -Infinity;
                  for (let ui = 0; ui < cSorted.length; ui++) {
                    const u = cSorted[ui];
                    for (let k = 0; k < 3; k++) {
                      const [vx, vy] = vPreAll[u][k];
                      const sd = (vx - p0[0]) * nx + (vy - p0[1]) * ny;
                      if (sd < mn) mn = sd;
                      if (sd > mx) mx = sd;
                    }
                  }
                  if (mn >= -1e-6 && mx > 1e-6) hl = [p0[0], p0[1], nx, ny];
                  else if (mx <= 1e-6 && mn < -1e-6) hl = [p0[0], p0[1], -nx, -ny];
                }
              }
            }
            compSegs.push(outS);
            compHinges.push(hl);
          }

          const rootToCid = new Map();
          rootComps.forEach((cids, r) => {
            if (cids.size === 1) rootToCid.set(r, cids.values().next().value);
          });
          return [compOfTri, compSegs, compHinges, rootToCid];
        };

        if (mcLiftedSet.size > 0) {
          [cpLiftComp, cpLiftSegs, cpLiftHinges, cpLiftRootCid] = buildCpPocketComponents(mcLiftedSet, true);
        }
        if (mcLoweredSet.size > 0) {
          [cpLowComp, cpLowSegs, cpLowHinges, cpLowRootCid] = buildCpPocketComponents(mcLoweredSet, false);
        }
      }
    }

    const seenMm = new Set();
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const m = movingIds[mIdx];
      const zm = zPostFn(postState[m]);
      const list = postByPos.get(triPosKey(postState[m])) || [];
      for (let oi = 0; oi < list.length; oi++) {
        const o = list[oi];
        const ot = o.tri_id;
        if (statSet.has(ot)) {
          const zo = zPostFn(o);
          if (zo > zm) {
            if (mcLiftedSet.has(ot)) movStatAboveLifted[m].push(ot);
            else if (mcLoweredSet.has(ot)) movStatAboveLowered[m].push(ot);
            else movStatAboveFixed[m].push(ot);
          } else if (zo < zm) {
            if (mcLoweredSet.has(ot)) movStatBelowLowered[m].push(ot);
            else if (mcLiftedSet.has(ot)) movStatBelowLifted[m].push(ot);
            else movStatBelowFixed[m].push(ot);
          }
        } else if (ot !== m) {
          const zm2 = zPostFn(o);
          const mmKey = m * numTris + ot;
          if (zm < zm2 && !seenMm.has(mmKey)) {
            seenMm.add(mmKey);
            const dh = isCpCollapse ? Math.max(cpStepScale, hqEff[ot] - hqEff[m]) : Math.max(1, hPost[ot] - hPost[m]);
            const v1p = postState[m].verts_2x;
            const v2p = postState[ot].verts_2x;
            for (let k1 = 0; k1 < 3; k1++) {
              const pv = v1p[k1];
              let k2 = -1;
              for (let j = 0; j < 3; j++) {
                if (v2p[j][0] === pv[0] && v2p[j][1] === pv[1]) {
                  k2 = j;
                  break;
                }
              }
              if (k2 < 0) continue;
              const n1 = nodeIdOf[m * 3 + k1];
              const n2 = nodeIdOf[ot * 3 + k2];
              if (n1 === n2 || (nodePinned[n1] && nodePinned[n2])) continue;
              mmCornerRaw.push([n1, n2, m, ot, dh]);
            }
          }
        }
      }
    }

    // Co-moving stacked reflection/rotation groups
    const mcStackBuckets = new Map();
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const tid = movingIds[mIdx];
      const sidePrefix = (isCpCollapse || !hasBelowBase) ? 0 : passSide[tid];
      const mcKey = `${sidePrefix}|${triPosKey(preState[tid])}|${mot[tid].key}`;
      let mb = mcStackBuckets.get(mcKey);
      if (!mb) {
        mb = [];
        mcStackBuckets.set(mcKey, mb);
      }
      mb.push(tid);
    }

    const mcStackGroups = [];
    mcStackBuckets.forEach((grp) => {
      if (grp.length < 2) return;
      let mzp = 0, mzq = 0;
      for (let j = 0; j < grp.length; j++) {
        mzp += hpEff[grp[j]];
        mzq += hqEff[grp[j]];
      }
      mzp /= grp.length;
      mzq /= grp.length;
      if (grp.every((i) => (hpEff[i] - mzp) * (mzq - hqEff[i]) >= -1e-9)) {
        mcStackGroups.push({ tids: grp, mzp, mzq });
      }
    });

    // Active PBD edges & already-folded crease pairs in sorted canonical node ID order
    const stride = Math.max(1, numNodes);
    const edgesMap = new Map();
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const tid = movingIds[mIdx];
      const v0 = vPreAll[tid];
      const vrs = [nodeIdOf[tid * 3], nodeIdOf[tid * 3 + 1], nodeIdOf[tid * 3 + 2]];
      for (let k = 0; k < 3; k++) {
        const av = vrs[k];
        const bv = vrs[(k + 1) % 3];
        if (av === bv || (nodePinned[av] && nodePinned[bv])) continue;
        const lo = av < bv ? av : bv;
        const hi = av < bv ? bv : av;
        const ek = lo * stride + hi;
        if (!edgesMap.has(ek)) {
          const k1 = (k + 1) % 3;
          const l0 = Math.hypot(v0[k1][0] - v0[k][0], v0[k1][1] - v0[k][1]);
          edgesMap.set(ek, { a: lo, b: hi, l0 });
        }
      }
    }
    const edgeList = Array.from(edgesMap.values()).sort((e1, e2) => (e1.a - e2.a) || (e1.b - e2.b));

    // Uncreased neighbors preserve a common midpoint. Within a cell this
    // is the center, across cells it is the midpoint of the shared edge.
    const panels = [];
    const faceNeighbors = new Map();
    let stiffness = isCpCollapse ? MC_CP_PANEL_STIFFNESS : MC_PANEL_STIFFNESS;
    if (step?.compound_params?.use_cp_pockets) {
      stiffness = MC_CORRIDOR_PANEL_STIFFNESS;
    } else if (isCpCollapse && (mcLiftedSet.size || mcLoweredSet.size)) {
      stiffness = MC_POCKET_PANEL_STIFFNESS;
    }
    const samePoint = (p, q) => p[0] === q[0] && p[1] === q[1];
    for (const [i, j] of topo.edges) {
      if (!movingSet.has(i) || !movingSet.has(j)) continue;
      if (preState[i].z !== preState[j].z || mot[i].key !== mot[j].key) continue;
      if (!faceNeighbors.has(i)) faceNeighbors.set(i, []);
      if (!faceNeighbors.has(j)) faceNeighbors.set(j, []);
      faceNeighbors.get(i).push(j);
      faceNeighbors.get(j).push(i);
      const u = step0[i].verts_2x, v = step0[j].verts_2x;
      const a = nodeIdOf[3 * i + u.findIndex(p => !v.some(q => samePoint(p, q)))];
      const b = nodeIdOf[3 * j + v.findIndex(p => !u.some(q => samePoint(p, q)))];
      const radial = samePoint(u[2], v[2]);
      const c = nodeIdOf[3 * i + (radial ? 2 : 0)];
      const d = radial ? c : nodeIdOf[3 * i + 1];
      const terms = radial ? [[a, 1], [b, 1], [c, -2]] : [[a, 1], [b, 1], [c, -1], [d, -1]];
      const free = terms.filter(([node]) => !nodePinned[node]);
      const denom = free.reduce((sum, [, w]) => sum + w * w, 0);
      if (denom) {
        const h = radial ? nodeIdOf[3 * i + (v.some(q => samePoint(u[0], q)) ? 0 : 1)] : d;
        panels.push({ a, b, c, d, h, free: free.map(([node, w]) => [node, w / denom * stiffness]) });
      }
    }

    const fpMap = new Map();
    for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
      const [t1, t2] = topo.edges[eIdx];
      if (preState[t1].z !== preState[t2].z && movingSet.has(t1) && movingSet.has(t2)) {
        const u1 = step0[t1].verts_2x;
        const u2 = step0[t2].verts_2x;
        for (let k1 = 0; k1 < 3; k1++) {
          for (let k2 = 0; k2 < 3; k2++) {
            if (u1[k1][0] === u2[k2][0] && u1[k1][1] === u2[k2][1]) {
              const va = nodeIdOf[t1 * 3 + k1];
              const vb = nodeIdOf[t2 * 3 + k2];
              if (va !== vb && !(nodePinned[va] && nodePinned[vb])) {
                const lo = va < vb ? va : vb;
                const hi = va < vb ? vb : va;
                const ek = lo * stride + hi;
                let item = fpMap.get(ek);
                if (!item) {
                  item = { a: lo, b: hi, pairs: [] };
                  fpMap.set(ek, item);
                }
                item.pairs.push([hpEff[t1], hqEff[t1], hpEff[t2], hqEff[t2]]);
              }
            }
          }
        }
      }
    }
    const fpList = Array.from(fpMap.values()).sort((p1, p2) => (p1.a - p2.a) || (p1.b - p2.b));

    const coarseCp = isCpCollapse
      ? buildCoarseCpSolutionJS(preState, postState, topo, gxFn, gyFn, zPostFn)
      : null;
    const cpPoseChain = (isCpCollapse && coarseCp === null)
      ? buildCpPoseChainSolutionJS(d, preState, postState, movingIds, step, topo)
      : null;
    const mcLoweredIds = Array.from(mcLoweredSet).sort((a, b) => a - b);
    // Index fixed rim triangles by shared root and incoming rank.
    const hingeRefs = new Map();
    if (!isCpCollapse && !hasBelowBase && !mcLiftedSet.size && !mcLoweredSet.size) {
      for (const i of statIds) {
        for (let k = 0; k < 3; k++) {
          const key = rootOf[3 * i + k] + "," + hPre[i];
          if (!hingeRefs.has(key)) hingeRefs.set(key, []);
          hingeRefs.get(key).push(i);
        }
      }
    }

    const rigidFaces = buildRigidFaces(faceNeighbors, nodeIdOf, vPreAll, nodePinned, rootOf);
    const strip = Boolean(step?.compound_params?.staged_strip);
    const mechanism = !step?.compound_params?.use_cp_pockets &&
      (strip || ["swivel", "waterbomb", "twist", "miter_squash"].includes(step?.fold_type))
      ? panelMotion(panels, rigidFaces, nodePinned, nodesList, vPreAll, postState) : null;
    let miterStages = null;
    if (mechanism && step?.fold_type === "miter_squash" && !strip) {
      const pathM = i => triPosKey(preState[i]) + ":" + triPosKey(postState[i]);
      const upperM = new Set(movingIds.filter(i => passSide[i] > 0).map(pathM));
      const joinedM = movingIds.some(i => passSide[i] < 0 && upperM.has(pathM(i)));
      const deepM = movingIds.some(i => preState[i].verts_2x.some(([x, y], k) => {
        const [a, b] = postState[i].verts_2x[k];
        return Math.hypot(a - x, b - y) > sub * Math.min(gw, gh);
      }));
      const maxChordM = 4 * sub * MC_BELOW_LIFT_MAX_FRAC * Math.max(gw, gh);
      const sumPassM = movingIds.reduce((sum, i) => sum + passSide[i], 0);
      let movUnderStatM = false;
      if (joinedM) {
        const statMaxM = new Map();
        const movMaxM = new Map();
        for (let i = 0; i < numTris; i++) {
          const p4 = triPosKey(postState[i]);
          const zv = zPostFn(postState[i]);
          if (!movingSet.has(i)) {
            const prevMax = statMaxM.get(p4);
            if (prevMax === undefined || zv > prevMax) statMaxM.set(p4, zv);
          } else {
            const prevMax = movMaxM.get(p4);
            if (prevMax === undefined || zv > prevMax) movMaxM.set(p4, zv);
          }
        }
        let topStatM = 0;
        let topMovM = 0;
        for (const [p4, mMax] of movMaxM) {
          const sMax = statMaxM.get(p4);
          if (sMax !== undefined) {
            if (sMax > mMax) topStatM++;
            else topMovM++;
          }
        }
        if (topStatM > topMovM) movUnderStatM = true;
      }
      const belowM = joinedM && (sumPassM < 0 || movUnderStatM) && (deepM || movingIds.every(i =>
        preState[i].verts_2x.every(([x, y], k) => {
          const [a, b] = postState[i].verts_2x[k];
          return Math.hypot(a - x, b - y) <= maxChordM;
        })
      ));
      const stageDirM = (belowM || (!joinedM && sumPassM < 0)) ? -1 : 1;
      miterStages = buildMiterStagesJS(topo, preState, postState, movingIds, movingSet, passSide, zPostFn, stageDirM);
    }
    const cache = {
      mechanism,
      miterStages,
      numTris,
      isCpCollapse,
      vPreAll,
      hpEff,
      hqEff,
      cpStepScale,
      mot,
      nodeIdOf,
      mcStackGroups,
      nodePinned,
      nodesList,
      edgeList,
      panels,
      hingeRefs,
      rigidFaces,
      fpList,
      coarseCp,
      cpPoseChain,
      zPreFn,
      zPostFn,
      isBelowBase,
      hasBelowBase,
      passSide,
      mcLiftedSet,
      mcLoweredSet,
      mcLoweredIds,
      liftSegs,
      lowSegs,
      liftedRoots,
      loweredRoots,
      hasPinFpLift,
      hasPinFpLow,
      cpLiftComp,
      cpLowComp,
      cpLiftSegs,
      cpLowSegs,
      cpLiftHinges,
      cpLowHinges,
      cpLiftRootCid,
      cpLowRootCid,
      movStatAboveFixed,
      movStatBelowFixed,
      movStatAboveLifted,
      movStatBelowLifted,
      movStatAboveLowered,
      movStatBelowLowered,
      mmCornerRaw,
    };
    viewCache.set(cacheKey, cache);
    return cache;
  }

  function squashKinematicsScheduleJS(t, isFlat, usePost) {
    // Compute rigid-origami fold angles [theta, alpha] and unit ridge vectors [eCd, eBe, eDe]
    // for the 5-face (A/B stationary, C/D/E moving) coordinate frame around vertex (vx, vy).
    // During [0, SQUASH_T_OPEN_3D], B swings clear to SQUASH_OPEN_RAD_3D; afterwards SQUASH_ARC_RAD_3D
    // maintains tan(alpha) > sin(theta) so B stays clear while eDe solves spherical intersection.
    const invS2 = 1.0 / Math.sqrt(2.0);
    let theta, alpha;
    if (isFlat) {
      theta = usePost ? Math.PI : 0.0;
      alpha = 0.0;
    } else if (t <= SQUASH_T_OPEN_3D) {
      const u = t / SQUASH_T_OPEN_3D;
      const su = u * u * (3.0 - 2.0 * u);
      theta = 0.0;
      alpha = SQUASH_OPEN_RAD_3D * su;
    } else {
      const u = (t - SQUASH_T_OPEN_3D) / (1.0 - SQUASH_T_OPEN_3D);
      const su = 0.5 * (1.0 - Math.cos(Math.PI * u));
      theta = Math.PI * su;
      alpha = SQUASH_OPEN_RAD_3D * (1.0 - su) + SQUASH_ARC_RAD_3D * Math.sin(Math.PI * su);
    }
    const eCd = [invS2, -Math.cos(theta) * invS2, Math.sin(theta) * invS2];
    const eBe = [Math.cos(alpha) * invS2, -invS2, Math.sin(alpha) * invS2];
    let eDe;
    if (isFlat) {
      eDe = usePost ? [1.0, 0.0, 0.0] : [0.0, -1.0, 0.0];
    } else if (t <= SQUASH_T_OPEN_3D) {
      eDe = [0.0, -1.0, 0.0];
    } else {
      const dotCb = eCd[0] * eBe[0] + eCd[1] * eBe[1] + eCd[2] * eBe[2];
      const crossCb = [
        eCd[1] * eBe[2] - eCd[2] * eBe[1],
        eCd[2] * eBe[0] - eCd[0] * eBe[2],
        eCd[0] * eBe[1] - eCd[1] * eBe[0],
      ];
      const crossSq = crossCb[0] * crossCb[0] + crossCb[1] * crossCb[1] + crossCb[2] * crossCb[2];
      const symCoeff = invS2 / Math.max(1e-9, 1.0 + dotCb);
      const perpSq = Math.max(0.0, 1.0 - symCoeff * symCoeff * (2.0 + 2.0 * dotCb));
      const perpCoeff = crossSq > 1e-12 ? Math.sqrt(perpSq / crossSq) : 0.0;
      eDe = [
        symCoeff * (eCd[0] + eBe[0]) + perpCoeff * crossCb[0],
        symCoeff * (eCd[1] + eBe[1]) + perpCoeff * crossCb[1],
        symCoeff * (eCd[2] + eBe[2]) + perpCoeff * crossCb[2],
      ];
    }
    return [theta, alpha, eCd, eBe, eDe];
  }

  function solveSquash3DJS(d, preState, postState, step, movingSet, hPre, hPost, gxFn, gyFn, undersideView, tRaw, easeS, sinProgress, layerStep, baseHover) {
    if (!step || step.fold_type !== "squash") return null;
    const cp = step.compound_params;
    if (!cp || cp.vx === undefined || cp.vy === undefined) return null;

    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const sub = Math.max(1, d.subgrid || 1);
    const numTris = preState.length;
    if (numTris === 0) return null;

    const maxZPre = preState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);
    const maxZPost = postState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);
    const zPreFn = (ts) => (undersideView ? maxZPre - ts.z : ts.z);
    const zPostFn = (ts) => (undersideView ? maxZPost - ts.z : ts.z);

    const statZSet = new Set();
    for (let tid = 0; tid < numTris; tid++) {
      if (!movingSet.has(tid)) statZSet.add(zPreFn(preState[tid]));
    }
    if (statZSet.size !== 2) return null;
    const [z0, z1] = Array.from(statZSet);
    const movZpostByPre = new Map([[z0, new Set()], [z1, new Set()]]);
    for (const tid of movingSet) {
      const zp = zPreFn(preState[tid]);
      const bucket = movZpostByPre.get(zp);
      if (!bucket) return null;
      bucket.add(zPostFn(postState[tid]));
    }
    // Face E moves as a single flat sheet from B's zPre -> 1 distinct zPost;
    // Faces C and D originate on A's zPre and land at 2 distinct zPost heights.
    let zAPre, zBPre;
    if (movZpostByPre.get(z0).size === 1 && movZpostByPre.get(z1).size === 2) {
      zBPre = z0;
      zAPre = z1;
    } else if (movZpostByPre.get(z1).size === 1 && movZpostByPre.get(z0).size === 2) {
      zBPre = z1;
      zAPre = z0;
    } else {
      return null;
    }

    const eTids = [];
    for (let tid = 0; tid < numTris; tid++) {
      if (movingSet.has(tid) && zPreFn(preState[tid]) === zBPre) eTids.push(tid);
    }
    const zEPost = zPostFn(postState[eTids[0]]);
    const aTids = [];
    const bTids = [];
    const dTids = [];
    const cTids = [];
    for (let tid = 0; tid < numTris; tid++) {
      const zp = zPreFn(preState[tid]);
      if (!movingSet.has(tid)) {
        if (zp === zAPre) aTids.push(tid);
        else if (zp === zBPre) bTids.push(tid);
      } else if (zp === zAPre) {
        if (zPostFn(postState[tid]) === zEPost) dTids.push(tid);
        else cTids.push(tid);
      }
    }
    if (aTids.length === 0 || bTids.length === 0 || cTids.length === 0 || dTids.length === 0) return null;
    if (aTids.length + bTids.length + cTids.length + dTids.length + eTids.length !== numTris) return null;

    const zAPost = zPostFn(postState[aTids[0]]);
    const zBPost = zPostFn(postState[bTids[0]]);
    if (zBPost === zAPost) return null;
    const zDir = zBPost > zAPost ? 1.0 : -1.0;

    const tr = Boolean(cp.transpose);
    const fx = Boolean(cp.flip_x);
    const fy = Boolean(cp.flip_y);
    const vx = Number(cp.vx);
    const vy = Number(cp.vy);
    const simW = gw * sub;
    const simH = gh * sub;
    const cw = tr ? simH : simW;
    const ch = tr ? simW : simH;

    const mapCanon = (cxS, cyS) => {
      let x = 2 * cxS;
      let y = 2 * cyS;
      let outMx = 2 * cw;
      let outMy = 2 * ch;
      if (tr) {
        const tmp = x;
        x = y;
        y = tmp;
        outMx = 2 * ch;
        outMy = 2 * cw;
      }
      if (fx) x = outMx - x;
      if (fy) y = outMy - y;
      return [gxFn(x), gyFn(y)];
    };

    const [vxW, vyW] = mapCanon(vx, vy);
    const [puX, puY] = mapCanon(vx + 1, vy);
    const [pvX, pvY] = mapCanon(vx, vy + 1);
    const euRawX = puX - vxW, euRawY = puY - vyW;
    const evRawX = pvX - vxW, evRawY = pvY - vyW;
    const euM = Math.hypot(euRawX, euRawY);
    const evM = Math.hypot(evRawX, evRawY);
    if (euM < 1e-6 || evM < 1e-6) return null;
    const euX = euRawX / euM, euY = euRawY / euM;
    const evX = evRawX / evM, evY = evRawY / evM;

    const faceOf = new Array(numTris);
    for (let i = 0; i < aTids.length; i++) faceOf[aTids[i]] = "A";
    for (let i = 0; i < bTids.length; i++) faceOf[bTids[i]] = "B";
    for (let i = 0; i < cTids.length; i++) faceOf[cTids[i]] = "C";
    for (let i = 0; i < dTids.length; i++) faceOf[dTids[i]] = "D";
    for (let i = 0; i < eTids.length; i++) faceOf[eTids[i]] = "E";

    const duAll = new Array(numTris);
    const dvAll = new Array(numTris);
    let cUMax = 0.0;
    let dUMax = 0.0;
    let eUMax = 0.0;
    for (let tid = 0; tid < numTris; tid++) {
      const dus = [0.0, 0.0, 0.0];
      const dvs = [0.0, 0.0, 0.0];
      const face = faceOf[tid];
      const v2s = preState[tid].verts_2x;
      for (let k = 0; k < 3; k++) {
        const px = gxFn(v2s[k][0]);
        const py = gyFn(v2s[k][1]);
        const du = (px - vxW) * euX + (py - vyW) * euY;
        const dv = (px - vxW) * evX + (py - vyW) * evY;
        if (face !== "A" && du < -1e-6) return null;
        if ((face === "C" || face === "D" || face === "E") && dv > 1e-6) return null;
        if ((face === "D" || face === "E") && (du + dv) > 1e-6) return null;
        if (face === "C" && du > cUMax) cUMax = du;
        if (face === "D" && du > dUMax) dUMax = du;
        if (face === "E" && du > eUMax) eUMax = du;
        dus[k] = du;
        dvs[k] = dv;
      }
      duAll[tid] = dus;
      dvAll[tid] = dvs;
    }

    const t = Math.max(0.0, Math.min(1.0, tRaw));
    const isFlat = sinProgress < 1e-6;
    const usePost = t >= 0.5;
    const s2 = Math.sqrt(2.0);
    const [theta, alpha, eCd, eBe, eDe] = squashKinematicsScheduleJS(t, isFlat, usePost);
    const cTh = Math.cos(theta), sTh = Math.sin(theta);
    const cAl = Math.cos(alpha), sAl = Math.sin(alpha);

    const rankOf = new Float64Array(numTris);
    for (let tid = 0; tid < numTris; tid++) {
      rankOf[tid] = isFlat ? (usePost ? hPost[tid] : hPre[tid]) : ((1.0 - easeS) * hPre[tid] + easeS * hPost[tid]);
    }
    if (!isFlat) {
      // Hold the entire lifted flap B above/below D's active rest rank while open
      // so D cannot pierce B or invert painter order in late fold steps, while
      // relaxing smoothly to hPre/hPost as alpha closes to 0 at endpoints.
      const uB = Math.min(1.0, Math.max(0.0, alpha / Math.max(1e-6, 0.012 * SQUASH_OPEN_RAD_3D)));
      const bOpenW = uB * uB * (3.0 - 2.0 * uB);
      if (bOpenW > 0.0) {
        if (zDir > 0.0) {
          let bRankFloor = -Infinity;
          for (let i = 0; i < dTids.length; i++) {
            if (rankOf[dTids[i]] > bRankFloor) bRankFloor = rankOf[dTids[i]];
          }
          bRankFloor += 1.0;
          for (let i = 0; i < bTids.length; i++) {
            const tidB = bTids[i];
            if (rankOf[tidB] < bRankFloor) rankOf[tidB] += bOpenW * (bRankFloor - rankOf[tidB]);
          }
        } else {
          let bRankCap = Infinity;
          for (let i = 0; i < dTids.length; i++) {
            if (rankOf[dTids[i]] < bRankCap) bRankCap = rankOf[dTids[i]];
          }
          bRankCap -= 1.0;
          for (let i = 0; i < bTids.length; i++) {
            const tidB = bTids[i];
            if (rankOf[tidB] > bRankCap) rankOf[tidB] += bOpenW * (bRankCap - rankOf[tidB]);
          }
        }
      }
    }

    const rawVerts = new Array(numTris);
    let minZ = baseHover;
    for (let tid = 0; tid < numTris; tid++) {
      const face = faceOf[tid];
      const zRest = baseHover + rankOf[tid] * layerStep;
      const pts = new Array(3);
      const dus = duAll[tid], dvs = dvAll[tid];
      for (let k = 0; k < 3; k++) {
        const du = dus[k], dv = dvs[k];
        let lu, lv, lw;
        if (face === "A") {
          lu = du; lv = dv; lw = 0.0;
        } else if (face === "B") {
          lu = du * cAl; lv = dv; lw = du * sAl;
        } else if (face === "C") {
          lu = du; lv = dv * cTh; lw = -dv * sTh;
        } else if (face === "D") {
          const lenDiag = s2 * du, lenHinge = -(du + dv);
          lu = lenDiag * eCd[0] + lenHinge * eDe[0];
          lv = lenDiag * eCd[1] + lenHinge * eDe[1];
          lw = lenDiag * eCd[2] + lenHinge * eDe[2];
        } else {
          const lenDiag = s2 * du, lenHinge = -(du + dv);
          lu = lenDiag * eBe[0] + lenHinge * eDe[0];
          lv = lenDiag * eBe[1] + lenHinge * eDe[1];
          lw = lenDiag * eBe[2] + lenHinge * eDe[2];
        }
        const pz = zRest + lw * zDir;
        if (!isFlat && zDir < 0.0 && pz < minZ) minZ = pz;
        pts[k] = [vxW + lu * euX + lv * evX, vyW + lu * euY + lv * evY, pz];
      }
      rawVerts[tid] = pts;
    }

    const zLift = (!isFlat && zDir < 0.0 && minZ < baseHover) ? (baseHover - minZ) : 0.0;
    const outVerts = new Array(numTris);
    const outPasses = new Int32Array(numTris);
    const outRanks = new Float64Array(numTris);
    const outNormals = new Array(numTris);
    const outPlaneOffsets = new Array(numTris);
    const outLifted = new Uint8Array(numTris);
    const outPocketSide = new Int32Array(numTris);
    const movPts = [];
    for (let tid = 0; tid < numTris; tid++) {
      const face = faceOf[tid];
      const rank = rankOf[tid];
      const raw = rawVerts[tid];
      const pts = [
        [raw[0][0], raw[0][1], raw[0][2] + zLift],
        [raw[1][0], raw[1][1], raw[1][2] + zLift],
        [raw[2][0], raw[2][1], raw[2][2] + zLift],
      ];
      let drawPass, pocketSide, isLifted, normal, planeOffset;
      if (isFlat) {
        drawPass = 1;
        pocketSide = 0;
        isLifted = 0;
        normal = [0.0, 0.0, 1.0];
        planeOffset = pts[0][2];
      } else {
        if (face === "A") {
          drawPass = 1; pocketSide = 0; isLifted = 0;
        } else if (face === "B") {
          drawPass = zDir > 0.0 ? 4 : -1;
          pocketSide = zDir > 0.0 ? 1 : -1;
          isLifted = zDir > 0.0 ? 1 : 0;
        } else {
          drawPass = zDir > 0.0 ? 2 : 0;
          pocketSide = 0; isLifted = 0;
        }
        normal = vNorm3(vCross3(vSub3(pts[1], pts[0]), vSub3(pts[2], pts[0])));
        if (normal[2] < 0.0) normal = [-normal[0], -normal[1], -normal[2]];
        const cent = [
          (pts[0][0] + pts[1][0] + pts[2][0]) / 3.0,
          (pts[0][1] + pts[1][1] + pts[2][1]) / 3.0,
          (pts[0][2] + pts[1][2] + pts[2][2]) / 3.0,
        ];
        planeOffset = vDot3(cent, normal);
      }
      outVerts[tid] = pts;
      outPasses[tid] = drawPass;
      outRanks[tid] = rank;
      outNormals[tid] = normal;
      outPlaneOffsets[tid] = planeOffset;
      outLifted[tid] = isLifted;
      outPocketSide[tid] = pocketSide;
      if (movingSet.has(tid)) {
        movPts.push(pts[0], pts[1], pts[2]);
      }
    }

    const cdLen = s2 * dUMax;
    const beLen = s2 * eUMax;
    let maxRC = -Infinity, maxRD = -Infinity, maxRB = -Infinity;
    for (let i = 0; i < cTids.length; i++) if (rankOf[cTids[i]] > maxRC) maxRC = rankOf[cTids[i]];
    for (let i = 0; i < dTids.length; i++) if (rankOf[dTids[i]] > maxRD) maxRD = rankOf[dTids[i]];
    for (let i = 0; i < bTids.length; i++) if (rankOf[bTids[i]] > maxRB) maxRB = rankOf[bTids[i]];
    const zAc = baseHover + maxRC * layerStep + zLift + 0.03;
    const zCd = baseHover + maxRD * layerStep + zLift + 0.03;
    const zBe = baseHover + maxRB * layerStep + zLift + 0.03;
    const polV = zDir > 0.0 ? "V" : "M";
    const polM = zDir > 0.0 ? "M" : "V";
    const toW = (lu, lv, lw, zb) => [vxW + lu * euX + lv * evX, vyW + lu * euY + lv * evY, zb + lw * zDir];
    const coarseCreases3d = [
      [toW(0.0, 0.0, 0.0, zAc), toW(cUMax, 0.0, 0.0, zAc), polV],
      [toW(0.0, 0.0, 0.0, zCd), toW(cdLen * eCd[0], cdLen * eCd[1], cdLen * eCd[2], zCd), polM],
      [toW(0.0, 0.0, 0.0, zBe), toW(beLen * eBe[0], beLen * eBe[1], beLen * eBe[2], zBe), polM],
    ];
    return {
      outVerts,
      outPasses,
      outRanks,
      outNormals,
      outPlaneOffsets,
      outRigidFids: null,
      coarseFaceTris: null,
      coarseCreases3d,
      movPts,
      hoverLift: 0.0,
      outLifted,
      outPocketSide,
    };
  }

  // Cache a separate rest shape for each connected, co-moving uncreased region within one layer.
  // Express shared hinge motion in a basis satisfying every panel midpoint.
  function panelMotion(panels, faces, pinned, nodesList, vPreAll, postState) {
    const nodes = nodesList.map((_, i) => i).filter(i => !pinned[i]);
    if (!nodes.length || !faces.length) return null;
    const pivots = new Map();
    const equations = panels.map(({a,b,c,d}) => [[a, 1], [b, 1], [c, -1], [d, -1]]);
    const shared = new Map();
    nodesList.forEach(({entries}, v) => {
      const {tid, k} = entries[0];
      const path = [...vPreAll[tid][k], ...postState[tid].verts_2x[k]].join(",");
      if (shared.has(path)) equations.push([[shared.get(path), 1], [v, -1]]);
      else shared.set(path, v);
    });
    for (const equation of equations) {
      const row = new Map();
      for (const [v, w] of equation) {
        if (!pinned[v]) row.set(v, (row.get(v) || 0) + w);
      }
      while (row.size) {
        const v = Math.min(...row.keys()), scale = row.get(v);
        row.delete(v);
        if (Math.abs(scale) < 1e-10) continue;
        if (!pivots.has(v)) {
          pivots.set(v, Array.from(row, ([k, w]) => [k, -w / scale]));
          break;
        }
        for (const [k, w] of pivots.get(v)) row.set(k, (row.get(k) || 0) + scale * w);
      }
    }
    const free = nodes.filter(v => !pivots.has(v));
    if (!free.length || free.length > 12) return null;
    const order = [...pivots.keys()].sort((a, b) => b - a);
    const modes = [];
    for (const f of free) {
      const values = new Float64Array(nodesList.length);
      values[f] = 1;
      for (const v of order) for (const [k, w] of pivots.get(v)) values[v] += w * values[k];
      for (const other of modes) {
        let dot = 0;
        for (const v of nodes) dot += values[v] * other[v];
        for (const v of nodes) values[v] -= dot * other[v];
      }
      const length = Math.sqrt(nodes.reduce((sum, v) => sum + values[v] * values[v], 0));
      for (const v of nodes) values[v] /= length;
      modes.push(values);
    }
    const frames = [];
    for (const face of faces) {
      let xx = 0, xy = 0, yy = 0;
      for (const [, x, y] of face) { xx += x*x; xy += x*y; yy += y*y; }
      const det = xx*yy - xy*xy;
      if (det < 1e-12) return null;
      const a = new Float64Array(free.length), b = new Float64Array(free.length);
      for (const [[v], x, y] of face) {
        modes.forEach((mode, k) => {
          a[k] += mode[v] * (yy*x - xy*y) / det;
          b[k] += mode[v] * (xx*y - xy*x) / det;
        });
      }
      frames.push([a, b]);
    }
    const rest = nodes.map(v => {
      const {tid, k} = nodesList[v].entries[0];
      return vPreAll[tid][k];
    });
    return { nodes, modes, frames, rest };
  }

  function fitPanelMotion({nodes, modes, frames}, delta, side, refine) {
    const n = 3 * modes.length;
    const q = new Float64Array(n);
    modes.forEach((mode, k) => nodes.forEach((v, i) => {
      for (let c = 0; c < 3; c++) q[3*k+c] += mode[v] * delta[i][c];
    }));
    // Damped Gauss-Newton, matching _fit_panel_motion in Python.
    const seed = q.slice();
    let best = seed, bestError = Infinity;
    for (let iter = 0; iter < (side < 0 ? 35 : refine ? 24 : 10); iter++) {
      const damping = refine && iter >= 10 ? 1e-8 : iter <= 10 ? 0.0001 : Math.max(1e-7, 0.01 * 0.4 ** (iter - 11));
      let residual = 0;
      const system = Array.from({length: n}, () => new Float64Array(n+1));
      for (let i = 0; i < n; i++) system[i][i] = damping;
      for (const frame of frames) {
        const axes = frame.map((row, j) => [0, 1, 2].map(c =>
          Number(c === j) + row.reduce((sum, w, k) => sum + w*q[3*k+c], 0)));
        for (const [a, b] of [[0, 0], [1, 1], [0, 1]]) {
          const err = Number(a === b) - axes[a].reduce((sum, x, c) => sum + x*axes[b][c], 0);
          residual = Math.max(residual, Math.abs(err));
          const grad = new Float64Array(n);
          for (let i = 0; i < n; i++) {
            const k = Math.floor(i/3), c = i%3;
            grad[i] = frame[a][k]*axes[b][c] + frame[b][k]*axes[a][c];
          }
          for (let i = 0; i < n; i++) {
            const row = system[i];
            row[n] += grad[i] * err;
            for (let j = i; j < n; j++) row[j] += grad[i]*grad[j];
          }
        }
      }
      if (side < 0) {
        if (residual < bestError) { best = q.slice(); bestError = residual; }
        if (residual < 1e-9) break;
        if (iter === 10) {
          if (bestError < 1e-5) break;
          q.set(seed.map((x, k) => k % 3 === 2 ? x : 0.9 * x));
          continue;
        }
      }
      for (let i = 0; i < n; i++) {
        const row = system[i];
        for (let j = i+1; j < n; j++) {
          const ratio = row[j] / row[i];
          for (let k = j; k <= n; k++) system[j][k] -= ratio * row[k];
        }
      }
      const step = new Float64Array(n);
      for (let i = n-1; i >= 0; i--) {
        const row = system[i];
        let sum = 0;
        for (let j = i+1; j < n; j++) sum += row[j]*step[j];
        step[i] = (row[n] - sum) / row[i];
        q[i] += step[i];
      }
      if (side) for (const v of nodes) {
        const depth = modes.reduce((sum, m, k) => sum + m[v]*q[3*k+2], 0);
        if (depth * side < -1e-9) {
          const scale = depth / modes.reduce((sum, m) => sum + m[v]*m[v], 0);
          modes.forEach((m, k) => { q[3*k+2] -= m[v]*scale; });
        }
      }
      if (step.every(x => Math.abs(x) < 1e-9)) break;
    }
    if (side < 0) q.set(best);
    return nodes.map(v => [0, 1, 2].map(c => modes.reduce((sum, mode, k) => sum + mode[v]*q[3*k+c], 0)));
  }

  function buildMiterStagesJS(topo, preState, postState, movingIds, movingSet, passSide, zPostFn, stageDir) {
    if (!movingIds.length) return null;
    const pathKey = i => triPosKey(preState[i]) + ":" + triPosKey(postState[i]);
    const upperPaths = new Set();
    for (const i of movingIds) if (passSide[i] > 0) upperPaths.add(pathKey(i));
    let joined = false;
    for (const i of movingIds) {
      if (passSide[i] < 0 && upperPaths.has(pathKey(i))) { joined = true; break; }
    }
    if (!joined && movingIds.some(i => passSide[i] !== passSide[movingIds[0]])) return null;

    const aff2x = (v0, v1) => {
      const [x0, y0] = v0[0], [x1, y1] = v0[1], [x2, y2] = v0[2];
      const [u0, w0] = v1[0], [u1, w1] = v1[1], [u2, w2] = v1[2];
      const dx1 = x1 - x0, dy1 = y1 - y0, dx2 = x2 - x0, dy2 = y2 - y0;
      const det = dx1 * dy2 - dy1 * dx2;
      if (det === 0) return null;
      const du1 = u1 - u0, dw1 = w1 - w0, du2 = u2 - u0, dw2 = w2 - w0;
      const a = Math.round((du1 * dy2 - du2 * dy1) / det) || 0;
      const b = Math.round((dx1 * du2 - dx2 * du1) / det) || 0;
      const c = Math.round((dw1 * dy2 - dw2 * dy1) / det) || 0;
      const d = Math.round((dx1 * dw2 - dx2 * dw1) / det) || 0;
      const tx = u0 - (a * x0 + b * y0);
      const ty = w0 - (c * x0 + d * y0);
      for (let k = 0; k < 3; k++) {
        const [x, y] = v0[k], [u, w] = v1[k];
        if (a * x + b * y + tx !== u || c * x + d * y + ty !== w) return null;
      }
      return [a, b, c, d, tx, ty];
    };
    const mKey = m => m.join(",");
    const isRefl = ([a, b, c, d, tx, ty]) => (
      a * d - b * c === -1 &&
      a * a + b * c === 1 && b * (a + d) === 0 && c * (a + d) === 0 && c * b + d * d === 1 &&
      (a + 1) * tx + b * ty === 0 && c * tx + (d + 1) * ty === 0
    );
    const compose = ([a2, b2, c2, d2, tx2, ty2], [a1, b1, c1, d1, tx1, ty1]) => [
      a2 * a1 + b2 * c1, a2 * b1 + b2 * d1,
      c2 * a1 + d2 * c1, c2 * b1 + d2 * d1,
      a2 * tx1 + b2 * ty1 + tx2, c2 * tx1 + d2 * ty1 + ty2,
    ];
    const apply = ([a, b, c, d, tx, ty], pts) => pts.map(([x, y]) => [a * x + b * y + tx, c * x + d * y + ty]);

    const mots = new Map();
    for (const i of movingIds) {
      const m = aff2x(preState[i].verts_2x, postState[i].verts_2x);
      if (!m) return null;
      mots.set(i, m);
    }

    const byPost = new Map();
    for (let i = 0; i < postState.length; i++) {
      const pk = triPosKey(postState[i]);
      let arr = byPost.get(pk);
      if (!arr) { arr = []; byPost.set(pk, arr); }
      arr.push(i);
    }
    let hasFoldSideInv = false;
    for (const tids of byPost.values()) {
      let visI = tids[0];
      let bestVal = stageDir * zPostFn(postState[visI]);
      for (let j = 1; j < tids.length; j++) {
        const val = stageDir * zPostFn(postState[tids[j]]);
        if (val > bestVal) { bestVal = val; visI = tids[j]; }
      }
      if (!movingSet.has(visI)) continue;
      const mv = mots.get(visI);
      if (mv[0] * mv[3] - mv[1] * mv[2] !== -1) continue;
      if (tids.some(o => o !== visI && movingSet.has(o) && (mots.get(o)[0] * mots.get(o)[3] - mots.get(o)[1] * mots.get(o)[2] === 1))) {
        hasFoldSideInv = true;
        break;
      }
    }
    if (!hasFoldSideInv) return null;

    const baseMap = new Map();
    for (const i of movingIds) {
      if (topo.adj[i].some(nb => !movingSet.has(nb))) {
        const m = mots.get(i);
        baseMap.set(mKey(m), m);
      }
    }
    if (baseMap.size !== 1) return null;
    const base = [...baseMap.values()][0];
    if (!isRefl(base)) return null;

    const identKey = "1,0,0,1,0,0";
    const p2m = new Map();
    const diagMap = new Map();
    for (const i of movingIds) {
      const pm = compose(base, mots.get(i));
      p2m.set(i, pm);
      if (isRefl(pm)) diagMap.set(mKey(pm), pm);
    }
    const diags = [...diagMap.values()].sort((p, q) =>
      p[0] - q[0] || p[1] - q[1] || p[2] - q[2] || p[3] - q[3] || p[4] - q[4] || p[5] - q[5]
    );
    if (diags.length < 1 || diags.length > 2) return null;
    let c01 = null, c01Key = null;
    const allowedKeys = new Set([identKey, ...diags.map(mKey)]);
    if (diags.length === 2) {
      c01 = compose(diags[1], diags[0]);
      const c10 = compose(diags[0], diags[1]);
      c01Key = mKey(c01);
      if (c01Key !== mKey(c10)) return null;
      allowedKeys.add(c01Key);
    }
    for (const i of movingIds) {
      if (!allowedKeys.has(mKey(p2m.get(i)))) return null;
    }

    const halfplaneOk = (dm, curV, actIds) => {
      let nx = 0, ny = 0;
      for (const i of actIds) {
        const nxtV = apply(dm, curV.get(i));
        for (let k = 0; k < 3; k++) {
          const [x, y] = curV.get(i)[k], [u, w] = nxtV[k];
          if (u !== x || w !== y) { nx = u - x; ny = w - y; break; }
        }
        if (nx || ny) break;
      }
      if (nx === 0 && ny === 0) return false;
      for (const i of actIds) {
        const nxtV = apply(dm, curV.get(i));
        for (let k = 0; k < 3; k++) {
          const [x, y] = curV.get(i)[k], [u, w] = nxtV[k];
          if ((u - x) * nx + (w - y) * ny < 0) return false;
        }
      }
      return true;
    };

    const watertight = (nxtV) => {
      for (const i of movingIds) {
        const pi = preState[i].verts_2x;
        for (const nb of topo.adj[i]) {
          if (nb <= i || !movingSet.has(nb)) continue;
          const pnb = preState[nb].verts_2x;
          for (let k = 0; k < 3; k++) {
            for (let k2 = 0; k2 < 3; k2++) {
              if (pi[k][0] === pnb[k2][0] && pi[k][1] === pnb[k2][1]) {
                if (nxtV.get(i)[k][0] !== nxtV.get(nb)[k2][0] || nxtV.get(i)[k][1] !== nxtV.get(nb)[k2][1]) {
                  return false;
                }
              }
            }
          }
        }
      }
      return true;
    };

    const stages = [];
    let cur = new Map();
    for (const i of movingIds) cur.set(i, preState[i].verts_2x.map(p => [p[0], p[1]]));
    const hasC01 = c01 !== null && movingIds.some(i => mKey(p2m.get(i)) === c01Key);
    if (diags.length === 2 && !hasC01) {
      const d0Key = mKey(diags[0]), d1Key = mKey(diags[1]);
      const act0 = movingIds.filter(i => mKey(p2m.get(i)) === d0Key);
      const act1 = movingIds.filter(i => mKey(p2m.get(i)) === d1Key);
      if (!halfplaneOk(diags[0], cur, act0) || !halfplaneOk(diags[1], cur, act1)) return null;
      const nxt = new Map();
      for (const i of movingIds) {
        const pm = p2m.get(i);
        nxt.set(i, mKey(pm) !== identKey ? apply(pm, cur.get(i)) : cur.get(i));
      }
      if (!watertight(nxt)) return null;
      stages.push([cur, nxt, new Set([...act0, ...act1])]);
      cur = nxt;
    } else {
      for (const dm of diags) {
        const dmKey = mKey(dm);
        const act = movingIds.filter(i => {
          const k = mKey(p2m.get(i));
          return k === dmKey || (c01Key !== null && k === c01Key);
        });
        if (!halfplaneOk(dm, cur, act)) return null;
        const actSet = new Set(act);
        const nxt = new Map();
        for (const i of movingIds) nxt.set(i, actSet.has(i) ? apply(dm, cur.get(i)) : cur.get(i));
        if (!watertight(nxt)) return null;
        stages.push([cur, nxt, actSet]);
        cur = nxt;
      }
    }

    if (!halfplaneOk(base, cur, movingIds)) return null;
    const finalV = new Map();
    for (const i of movingIds) {
      const fv = apply(base, cur.get(i));
      const pv = postState[i].verts_2x;
      for (let k = 0; k < 3; k++) {
        if (fv[k][0] !== pv[k][0] || fv[k][1] !== pv[k][1]) return null;
      }
      finalV.set(i, fv);
    }
    stages.push([cur, finalV, new Set(movingIds)]);

    const intervals = stages.length === 2 ? [[0.04, 0.26], [0.26, 0.58]] : [[0.04, 0.16], [0.16, 0.28], [0.28, 0.58]];
    return { stages, intervals, stageDir };
  }

  function buildRigidFaces(neighbors, nodeIdOf, vPreAll, pinned, rootOf) {
    const faces = [], seen = new Set();
    for (const seed of [...neighbors.keys()].sort((a, b) => a - b)) {
      if (seen.has(seed)) continue;
      const stack = [seed], component = [];
      seen.add(seed);
      while (stack.length) {
        const i = stack.pop();
        component.push(i);
        for (const j of neighbors.get(i)) {
          if (seen.has(j)) continue;
          seen.add(j);
          stack.push(j);
        }
      }
      const rest = new Map(), roots = new Map();
      for (const i of component.sort((a, b) => a - b)) {
        vPreAll[i].forEach((xy, k) => {
          const corner = 3 * i + k, node = nodeIdOf[corner], root = rootOf[corner];
          if (!roots.has(root)) roots.set(root, new Set());
          roots.get(root).add(node);
          rest.set(node, xy);
        });
      }
      const groups = [...roots.values()].map(nodes => [...nodes].sort((a, b) => a - b));
      const fixed = groups.filter(([v]) => pinned[v]);
      const anchors = fixed.length ? fixed : groups;
      const cx = anchors.reduce((sum, [v]) => sum + rest.get(v)[0], 0) / anchors.length;
      const cy = anchors.reduce((sum, [v]) => sum + rest.get(v)[1], 0) / anchors.length;
      faces.push(groups.map(group => [group, rest.get(group[0])[0] - cx, rest.get(group[0])[1] - cy]));
    }
    return faces;
  }

  function matchRigidFaces(points, faces, pinned, weight) {
    const targets = new Map();
    for (const face of faces) {
      // Count each physical root once, averaging its current rank variants.
      const current = new Map();
      for (const [group] of face) {
        current.set(group[0], group.length === 1 ? points[group[0]] :
          [0, 1, 2].map(k => group.reduce((sum, v) => sum + points[v][k], 0) / group.length));
      }
      const fixed = face.filter(([[v]]) => pinned[v]);
      // A pocket peel can shear the pins beyond a rigid pose.
      if (fixed.some(([[a], x, y], i) => fixed.slice(0, i).some(([[b], xx, yy]) => {
        const length = Math.hypot(x - xx, y - yy);
        const distance = Math.hypot(...current.get(a).map((c, k) => c - current.get(b)[k]));
        return Math.abs(distance - length) > MC_FIT_PIN_STRAIN * length;
      }))) continue;
      const anchors = fixed.length ? fixed : face;
      const center = [0, 1, 2].map(k =>
        anchors.reduce((sum, [[v]]) => sum + current.get(v)[k], 0) / anchors.length);
      const u = [0, 0, 0], v = [0, 0, 0];
      for (const [[node], x, y] of face) {
        for (let k = 0; k < 3; k++) {
          const delta = current.get(node)[k] - center[k];
          u[k] += x * delta;
          v[k] += y * delta;
        }
      }
      // Orthonormal least-squares frame, mirrored in _match_rigid_faces.
      const cross = vCross3(u, v);
      const area = Math.sqrt(vDot3(cross, cross));
      if (area <= MC_FIT_MIN_AREA * (vDot3(u, u) + vDot3(v, v))) continue;
      const normal = cross.map(c => c / area);
      const tangent = vCross3(v, normal);
      const direction = u.map((value, k) => value + tangent[k]);
      const length = Math.sqrt(vDot3(direction, direction));
      const axis = direction.map(c => c / length);
      const other = vCross3(normal, axis);
      for (const [[node], x, y] of face) {
        if (pinned[node]) continue;
        if (!targets.has(node)) targets.set(node, [0, 0, 0, 0]);
        const target = targets.get(node);
        for (let k = 0; k < 3; k++) target[k] += center[k] + x * axis[k] + y * other[k];
        target[3]++;
      }
    }
    for (const [node, target] of targets) {
      const point = points[node];
      for (let k = 0; k < 3; k++) point[k] += weight * (target[k] / target[3] - point[k]);
    }
  }

  function relaxMcVerticesPbdJS(pos, nodePinned, edgeList, fpList, fpDMax, {
    panels = [],
    rigidFaces = [],
    panelOffsets = null,
    sheetOffsets = null,
    sheetWeight = 1,
    landingRays = [],
    seamWeight = 0,
    panelPasses = 1,
    panelWeight = 1,
    pocketContact = false,
    panelRepairWeight = 0,
    iterations = MC_PBD_ITERATIONS,
    fpStiffness = MC_FOLD_PAIR_STIFFNESS,
    enforceFpXy = false,
    vAlwaysFloor = null,
    vAlwaysCap = null,
    vLateFloor = null,
    vLateCap = null,
    vLiftedLateCapBase = null,
    vLiftedAlwaysFloorBase = null,
    vLoweredLateFloorBase = null,
    vLoweredAlwaysCapBase = null,
    liftDzFn = null,
    lowDzFn = null,
    mmCornerPairs = null,
    lateWeight = 1.0,
    lateSlack = 0.0,
    xyAlignW = 0.0,
    zGsIters = MC_MOV_MOV_Z_GS_ITERS,
    vLiftedCapCids = null,
    vLiftedFlrCids = null,
    vLoweredFlrCids = null,
    vLoweredCapCids = null,
    liftDzCompFn = null,
    lowDzCompFn = null,
    pocketLateWeight = null,
    packetFn = null,
    stagedStrip = false,
    statProjFn = null,
  } = {}) {
    const liftedCapDz = new Float64Array(vLiftedLateCapBase ? vLiftedLateCapBase.length : 0);
    const liftedFlrDz = new Float64Array(vLiftedAlwaysFloorBase ? vLiftedAlwaysFloorBase.length : 0);
    const loweredFlrDz = new Float64Array(vLoweredLateFloorBase ? vLoweredLateFloorBase.length : 0);
    const loweredCapDz = new Float64Array(vLoweredAlwaysCapBase ? vLoweredAlwaysCapBase.length : 0);

    let lwClamped = 0.0;
    let wLate = 0.0;
    if (lateWeight >= 1.0) {
      lwClamped = 1.0;
      wLate = 1.0;
    } else if (lateWeight > 0.0) {
      lwClamped = lateWeight;
      const lw2 = lwClamped * lwClamped;
      wLate = lw2 * lw2;
    }

    const projectMmZ = (applyXy, wZ, foldLimits = null) => {
      if (!mmCornerPairs || mmCornerPairs.length === 0) return;
      const doXy = applyXy && xyAlignW > 0.0;
      if (wZ <= 0.0 && !doXy) return;
      for (let mi = 0; mi < mmCornerPairs.length; mi++) {
        const [vk1, vk2, reqSep] = mmCornerPairs[mi];
        const p1 = pos[vk1];
        const p2 = pos[vk2];
        const pin1 = Boolean(nodePinned[vk1]);
        const pin2 = Boolean(nodePinned[vk2]);
        if (pin1 && pin2) continue;
        if (wZ > 0.0) {
          let reqDz = reqSep * lateWeight;
          const limit = foldLimits?.get(vk1 * pos.length + vk2);
          if (limit !== undefined && limit < reqSep) {
            const dx = p2[0] - p1[0], dy = p2[1] - p1[1];
            reqDz = Math.min(reqDz, Math.sqrt(Math.max(0, limit * limit - dx * dx - dy * dy)));
          }
          const dz = p2[2] - p1[2];
          if (dz < reqDz) {
            const corrZ = (reqDz - dz) * wZ;
            if (!pin1 && !pin2) {
              p1[2] -= 0.5 * corrZ;
              p2[2] += 0.5 * corrZ;
            } else if (!pin2) {
              p2[2] += corrZ;
            } else {
              p1[2] -= corrZ;
            }
          }
        }
        if (doXy) {
          const ddx = p2[0] - p1[0];
          const ddy = p2[1] - p1[1];
          if (!pin1 && !pin2) {
            p1[0] += 0.5 * xyAlignW * ddx;
            p1[1] += 0.5 * xyAlignW * ddy;
            p2[0] -= 0.5 * xyAlignW * ddx;
            p2[1] -= 0.5 * xyAlignW * ddy;
          } else if (!pin2) {
            p2[0] -= xyAlignW * ddx;
            p2[1] -= xyAlignW * ddy;
          } else {
            p1[0] += xyAlignW * ddx;
            p1[1] += xyAlignW * ddy;
          }
        }
      }
    };

    const hasLiftCap = Boolean(
      vLiftedLateCapBase && (liftDzFn !== null || (liftDzCompFn !== null && vLiftedCapCids !== null))
    );
    const hasLowFlr = Boolean(
      vLoweredLateFloorBase && (lowDzFn !== null || (lowDzCompFn !== null && vLoweredFlrCids !== null))
    );

    const applyZClamps = (refreshPeel, wLate, guide = false, hardOnly = false) => {
      if (refreshPeel) {
        if (liftDzCompFn !== null && vLiftedCapCids !== null && vLiftedLateCapBase) {
          for (let li = 0; li < vLiftedLateCapBase.length; li++) {
            const nid = vLiftedLateCapBase[li][0];
            liftedCapDz[li] = liftDzCompFn(vLiftedCapCids[li], pos[nid][0], pos[nid][1]);
          }
        } else if (liftDzFn !== null && vLiftedLateCapBase) {
          for (let li = 0; li < vLiftedLateCapBase.length; li++) {
            const nid = vLiftedLateCapBase[li][0];
            liftedCapDz[li] = liftDzFn(pos[nid][0], pos[nid][1]);
          }
        }
        if (liftDzCompFn !== null && vLiftedFlrCids !== null && vLiftedAlwaysFloorBase) {
          for (let li = 0; li < vLiftedAlwaysFloorBase.length; li++) {
            const nid = vLiftedAlwaysFloorBase[li][0];
            liftedFlrDz[li] = liftDzCompFn(vLiftedFlrCids[li], pos[nid][0], pos[nid][1]);
          }
        } else if (liftDzFn !== null && vLiftedAlwaysFloorBase) {
          for (let li = 0; li < vLiftedAlwaysFloorBase.length; li++) {
            const nid = vLiftedAlwaysFloorBase[li][0];
            liftedFlrDz[li] = liftDzFn(pos[nid][0], pos[nid][1]);
          }
        }
        if (lowDzCompFn !== null && vLoweredFlrCids !== null && vLoweredLateFloorBase) {
          for (let li = 0; li < vLoweredLateFloorBase.length; li++) {
            const nid = vLoweredLateFloorBase[li][0];
            loweredFlrDz[li] = lowDzCompFn(vLoweredFlrCids[li], pos[nid][0], pos[nid][1]);
          }
        } else if (lowDzFn !== null && vLoweredLateFloorBase) {
          for (let li = 0; li < vLoweredLateFloorBase.length; li++) {
            const nid = vLoweredLateFloorBase[li][0];
            loweredFlrDz[li] = lowDzFn(pos[nid][0], pos[nid][1]);
          }
        }
        if (lowDzCompFn !== null && vLoweredCapCids !== null && vLoweredAlwaysCapBase) {
          for (let li = 0; li < vLoweredAlwaysCapBase.length; li++) {
            const nid = vLoweredAlwaysCapBase[li][0];
            loweredCapDz[li] = lowDzCompFn(vLoweredCapCids[li], pos[nid][0], pos[nid][1]);
          }
        } else if (lowDzFn !== null && vLoweredAlwaysCapBase) {
          for (let li = 0; li < vLoweredAlwaysCapBase.length; li++) {
            const nid = vLoweredAlwaysCapBase[li][0];
            loweredCapDz[li] = lowDzFn(pos[nid][0], pos[nid][1]);
          }
        }
      }

      if (vAlwaysFloor) {
        for (let fi = 0; fi < vAlwaysFloor.length; fi++) {
          const [nid, zf] = vAlwaysFloor[fi];
          if (pos[nid][2] < zf) pos[nid][2] = zf;
        }
      }
      if (vAlwaysCap) {
        for (let ci = 0; ci < vAlwaysCap.length; ci++) {
          const [nid, zc] = vAlwaysCap[ci];
          if (pos[nid][2] > zc) pos[nid][2] = zc;
        }
      }
      if (vLiftedAlwaysFloorBase && (liftDzFn !== null || (liftDzCompFn !== null && vLiftedFlrCids !== null))) {
        for (let li = 0; li < vLiftedAlwaysFloorBase.length; li++) {
          const [nid, zb] = vLiftedAlwaysFloorBase[li];
          const zf = zb + liftedFlrDz[li];
          if (pos[nid][2] < zf) pos[nid][2] = zf;
        }
      }
      if (vLoweredAlwaysCapBase && (lowDzFn !== null || (lowDzCompFn !== null && vLoweredCapCids !== null))) {
        for (let li = 0; li < vLoweredAlwaysCapBase.length; li++) {
          const [nid, zb] = vLoweredAlwaysCapBase[li];
          const zc = zb - loweredCapDz[li];
          if (pos[nid][2] > zc) pos[nid][2] = zc;
        }
      }

      let wPkt = guide && packetFn ? 1 : (pocketLateWeight ?? wLate);
      if (hardOnly) {
        wLate = Number(wLate === 1);
        wPkt = Number(wPkt === 1);
      }
      if (wLate <= 0.0 && wPkt > 0.0) {
        if (hasLiftCap) {
          for (let li = 0; li < vLiftedLateCapBase.length; li++) {
            const [nid, zb] = vLiftedLateCapBase[li];
            const zcEff = zb + liftedCapDz[li] + lateSlack;
            if (pos[nid][2] > zcEff) pos[nid][2] += wPkt * (zcEff - pos[nid][2]);
          }
        }
        if (hasLowFlr) {
          for (let li = 0; li < vLoweredLateFloorBase.length; li++) {
            const [nid, zb] = vLoweredLateFloorBase[li];
            const zfEff = zb - loweredFlrDz[li] - lateSlack;
            if (pos[nid][2] < zfEff) pos[nid][2] += wPkt * (zfEff - pos[nid][2]);
          }
        }
      }

      if (wLate > 0.0) {
        if (vLateFloor) {
          for (let fi = 0; fi < vLateFloor.length; fi++) {
            const [nid, zf] = vLateFloor[fi];
            const zfEff = zf - lateSlack;
            if (pos[nid][2] < zfEff) pos[nid][2] += wLate * (zfEff - pos[nid][2]);
          }
        }
        if (vLateCap) {
          for (let ci = 0; ci < vLateCap.length; ci++) {
            const [nid, zc] = vLateCap[ci];
            const zcEff = zc + lateSlack;
            if (pos[nid][2] > zcEff) pos[nid][2] += wLate * (zcEff - pos[nid][2]);
          }
        }
        if (wPkt > 0.0 && hasLiftCap) {
          for (let li = 0; li < vLiftedLateCapBase.length; li++) {
            const [nid, zb] = vLiftedLateCapBase[li];
            const zcEff = zb + liftedCapDz[li] + lateSlack;
            if (pos[nid][2] > zcEff) pos[nid][2] += wPkt * (zcEff - pos[nid][2]);
          }
        }
        if (wPkt > 0.0 && hasLowFlr) {
          for (let li = 0; li < vLoweredLateFloorBase.length; li++) {
            const [nid, zb] = vLoweredLateFloorBase[li];
            const zfEff = zb - loweredFlrDz[li] - lateSlack;
            if (pos[nid][2] < zfEff) pos[nid][2] += wPkt * (zfEff - pos[nid][2]);
          }
        }
      }
    };

    const projectEdges = (eStiff, loR = 1.0, hiR = 1.0, rev = false, points = pos) => {
      const hasDeadband = loR < hiR;
      const nEdges = edgeList.length;
      for (let idx = 0; idx < nEdges; idx++) {
        const { a, b, l0 } = edgeList[rev ? (nEdges - 1 - idx) : idx];
        const pa = points[a], pb = points[b];
        const dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
        const distL = Math.sqrt(dx * dx + dy * dy + dz * dz);
        if (distL < 1e-9) continue;
        let err;
        if (hasDeadband) {
          const lo = loR * l0;
          const hi = hiR * l0;
          if (distL < lo) {
            err = (distL - lo) / distL;
          } else if (distL > hi) {
            err = (distL - hi) / distL;
          } else {
            continue;
          }
        } else {
          err = (distL - l0) / distL;
        }
        const wa = nodePinned[a] ? 0.0 : 1.0;
        const wb = nodePinned[b] ? 0.0 : 1.0;
        const corr = (eStiff * err) / (wa + wb);
        if (wa) { pa[0] += dx * corr; pa[1] += dy * corr; pa[2] += dz * corr; }
        if (wb) { pb[0] -= dx * corr; pb[1] -= dy * corr; pb[2] -= dz * corr; }
      }
    };

    const projectBend = (points, strength) => {
      // Project only the normal component of the midpoint error
      // before reconciling in-plane strain, as in the Python solver.
      for (const { a, b, c, d, h, free } of panels) {
        const pa = points[a], pb = points[b], pc = points[c], pd = points[d];
        const normal = vCross3(vSub3(pa, pb), vSub3(points[h], pc));
        const norm2 = vDot3(normal, normal);
        if (norm2 < 1e-20) continue;
        let error = 0;
        for (let k = 0; k < 3; k++) error += (pa[k] + pb[k] - pc[k] - pd[k]) * normal[k];
        const scale = strength * error / norm2;
        for (const [v, weight] of free) {
          for (let k = 0; k < 3; k++) points[v][k] -= normal[k] * weight * scale;
        }
      }
    };

    const peakStrain = points => {
      let strain = 0;
      for (const { a, b, l0 } of edgeList) {
        if (l0 <= 0) continue;
        const p = points[a], q = points[b];
        const length = Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
        strain = Math.max(strain, Math.abs(length / l0 - 1));
      }
      return strain;
    };

    const projectFp = (stiffness = fpStiffness) => {
      for (let fi = 0; fi < fpList.length; fi++) {
        const { a, b } = fpList[fi];
        const dMax = fpDMax[fi];
        const pa = pos[a], pb = pos[b];
        const dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
        const distL = Math.sqrt(dx * dx + dy * dy + dz * dz);
        const wa = nodePinned[a] ? 0.0 : 1.0;
        const wb = nodePinned[b] ? 0.0 : 1.0;
        const wsum = wa + wb;
        if (distL > dMax && distL >= 1e-9) {
          const err = (distL - dMax) / distL;
          const corr = (stiffness * err) / wsum;
          if (wa) { pa[0] += dx * corr; pa[1] += dy * corr; pa[2] += dz * corr; }
          if (wb) { pb[0] -= dx * corr; pb[1] -= dy * corr; pb[2] -= dz * corr; }
        }
        if (enforceFpXy) {
          const ddx = pb[0] - pa[0], ddy = pb[1] - pa[1];
          const dxy = Math.sqrt(ddx * ddx + ddy * ddy);
          if (dxy > MC_FP_XY_MAX) {
            const cxy = (stiffness * ((dxy - MC_FP_XY_MAX) / dxy)) / wsum;
            if (wa) { pa[0] += ddx * cxy; pa[1] += ddy * cxy; }
            if (wb) { pb[0] -= ddx * cxy; pb[1] -= ddy * cxy; }
          }
        }
      }
    };

    const projectPanels = scale => {
      for (const { a, b, c, d, free } of panels) {
        const pa = pos[a], pb = pos[b], pc = pos[c], pd = pos[d];
        const dx = pa[0] + pb[0] - pc[0] - pd[0];
        const dy = pa[1] + pb[1] - pc[1] - pd[1];
        const dz = pa[2] + pb[2] - pc[2] - pd[2];
        for (const [node, w] of free) {
          const weight = w * scale;
          const p = pos[node];
          p[0] -= dx * weight;
          p[1] -= dy * weight;
          p[2] -= dz * weight;
        }
      }
    };

    // Single-pass collapses need a packet projection to restore pocket overlap.
    const fitWeight = panelPasses <= 1 ? MC_FIT_STRIP_WEIGHT : MC_FIT_WEIGHT;
    let fitOffsets = sheetOffsets ?? panelOffsets;
    if (sheetOffsets && panelOffsets && sheetWeight < 1) {
      fitOffsets = sheetOffsets.map((z, v) => sheetWeight * z + (1 - sheetWeight) * panelOffsets[v]);
    }
    const fitStrength = fitWeight * panelWeight
      + (sheetOffsets ? (MC_ANCHORED_FIT_WEIGHT - fitWeight) * sheetWeight * panelRepairWeight : 0);
    const fitFaces = rigidFaces.length && (panelPasses > 1 || (panelPasses === 1 && stagedStrip && packetFn));
    const cpMmDirect = statProjFn !== null && !stagedStrip && !packetFn && !pocketContact;
    const mmZW = cpMmDirect ? lwClamped : wLate;

    for (let iter = 0; iter < iterations; iter++) {
      if (statProjFn !== null) {
        projectEdges(0.5 * MC_EDGE_STIFFNESS, 1.0, 1.0, false);
        projectEdges(0.5 * MC_EDGE_STIFFNESS, 1.0, 1.0, true);
      } else {
        projectEdges(MC_EDGE_STIFFNESS, 1.0, 1.0, false);
      }
      // Leave the last six iterations to reconcile hinges and pocket bounds.
      if (fitFaces && panels.length && panelWeight > 0 && iter < iterations - MC_FIT_SETTLE && iter % MC_FIT_PERIOD === 0) {
        const surface = fitOffsets ? pos.map(([x, y, z], v) => [x, y, z - fitOffsets[v]]) : pos;
        matchRigidFaces(surface, rigidFaces, nodePinned, fitStrength);
        if (fitOffsets) surface.forEach(([x, y, z], v) => {
          if (nodePinned[v]) return;
          pos[v][0] = x;
          pos[v][1] = y;
          pos[v][2] = z + fitOffsets[v];
        });
        if (panelPasses > 1 && fpList.length && !pocketContact) {
          projectEdges(MC_FIT_EDGE_STIFFNESS * panelWeight,
            1 - MC_PANEL_STRAIN_LIMIT, 1 + MC_PANEL_STRAIN_LIMIT);
          projectFp();
        }
      }
      for (let pass = 0; panelWeight > 0 && pass < panelPasses; pass++) {
        if (pass && !pocketContact && panels.length) {
          projectEdges(MC_PANEL_EDGE_STIFFNESS * panelWeight, 1, 1, Boolean(pass % 2));
        }
        projectPanels(panelWeight);
      }
      if (iter === iterations - 1 && panelPasses > 1 && panels.length && panelWeight > 0) {
        // Stationary pockets need room to satisfy their hard Z bounds.
        if (pocketContact) {
          projectEdges(panelWeight, MC_POCKET_STRAIN_MIN, MC_POCKET_STRAIN_MAX, false);
        } else {
          projectEdges(MC_PANEL_FINAL_STIFFNESS * panelWeight,
            1 - MC_PANEL_STRAIN_LIMIT, 1 + MC_PANEL_STRAIN_LIMIT, false);
        }
      }
      projectFp();
      if (packetFn) packetFn();
      projectMmZ(true, mmZW);
      const refreshPeel = (iter % MC_PEEL_REFRESH_STRIDE === 0) || (iter === iterations - 1);
      applyZClamps(refreshPeel, wLate, true);
      if (statProjFn !== null && (((iter + 1) % 10 === 0) || (iter === iterations - 1))) {
        statProjFn(0.5);
      }
    }

    let gsEdgeStiff = 0.0;
    if (iterations > 0) {
      if (statProjFn !== null) gsEdgeStiff = Math.max(0.45, MC_GS_EDGE_STIFFNESS * lwClamped);
      else if (wLate > 0.0) gsEdgeStiff = MC_GS_EDGE_STIFFNESS * lwClamped;
    }
    // Only corridor miters defer full gaps and blend bounds. Strips
    // preserve prior order and clamp within the actual displacement.
    const corridorBounds = Boolean(packetFn) && !stagedStrip;
    const directions = new Set();
    if (statProjFn) for (const [lo, hi, req] of mmCornerPairs || []) {
      if (req > 0) directions.add(lo + "," + hi);
    }
    const initialZ = statProjFn && mmCornerPairs?.length ? pos.map(p => p[2]) : null;
    // Fade out near collapsed edges to avoid rotating incident faces sharply.
    let repair = stagedStrip ? panelRepairWeight : 0;
    if (!stagedStrip && iterations > 0 && panels.length && panelPasses > 1 && !pocketContact && panelRepairWeight > 0) {
      const strain = peakStrain(pos);
      repair = panelRepairWeight * Math.max(0, Math.min(1, (0.20 - strain) / 0.05));
    }
    for (let gIt = 0; gIt < zGsIters; gIt++) {
      if (stagedStrip && gIt === zGsIters - 1) repair = 0;
      if (repair > 0) {
        projectBend(pos, MC_PANEL_BEND_STIFFNESS * repair);
        projectPanels(MC_PANEL_EDGE_STIFFNESS * repair);
        projectEdges(0.30 * repair, 1 - MC_PANEL_REPAIR_STRAIN, 1 + MC_PANEL_REPAIR_STRAIN, Boolean(gIt % 2));
      }
      if (stagedStrip && packetFn) {
        // Hold the recovery floor fixed across the packet sweeps.
        let shortest = 1;
        for (const { a, b, l0 } of edgeList) {
          if (l0 > 0) shortest = Math.min(shortest, Math.hypot(
            pos[a][0] - pos[b][0], pos[a][1] - pos[b][1], pos[a][2] - pos[b][2]) / l0);
        }
        const recovery = Math.min(1, Math.max(0, (MC_STRIP_COMPRESSION_LIMIT - shortest) / MC_STRIP_RECOVERY_SPAN));
        const floor = MC_STRIP_EDGE_MIN + recovery * (MC_STRIP_RECOVERY_MIN - MC_STRIP_EDGE_MIN);
        for (let sweep = 0; sweep < 3; sweep++) {
          projectEdges(MC_STRIP_EDGE_STIFFNESS, floor, MC_STRIP_EDGE_MAX, Boolean(sweep % 2));
          projectPanels(repair);
          packetFn();
        }
      }
      if (gsEdgeStiff > 0.0) {
        projectEdges(gsEdgeStiff, MC_GS_EDGE_STRAIN_MIN, MC_GS_EDGE_STRAIN_MAX);
      }
      if (packetFn) packetFn();
      if (statProjFn !== null) {
        const wS = gIt >= zGsIters - 2 ? 1.0 : 0.8;
        statProjFn(wS);
      }
      projectMmZ(cpMmDirect, mmZW);
      const refreshGs =
        (gIt === 0 && iterations <= 0) ||
        (gsEdgeStiff > 0.0 && ((gIt % MC_PEEL_REFRESH_STRIDE === 0) || (gIt === zGsIters - 1)));
      applyZClamps(refreshGs, wLate, true);
    }

    if (!stagedStrip && panels.length && panelOffsets && panelWeight > 0 && iterations > 0) {
      // Remove the shared node height to measure bends in the rendered
      // panel frame. Keep the remaining per-triangle translation implicit.
      const surface = pos.map(([x, y, z], v) => [x, y, z - panelOffsets[v]]);
      const limit = Math.min(MC_PANEL_MAX_STRAIN, Math.max(MC_PANEL_MIN_STRAIN, MC_PANEL_STRAIN_FACTOR * peakStrain(surface)));
      for (let sweep = 0; sweep < MC_PANEL_FINISH_PASSES; sweep++) {
        projectBend(surface, MC_PANEL_FINISH_STIFFNESS * panelWeight);
        projectEdges(panelWeight, 1 - limit, 1 + limit, Boolean(sweep % 2), surface);
        for (let v = 0; v < pos.length; v++) {
          if (nodePinned[v]) continue;
          pos[v][0] = surface[v][0];
          pos[v][1] = surface[v][1];
          pos[v][2] = surface[v][2] + panelOffsets[v];
        }
        if (fpList.length) projectFp();
        projectMmZ(false, wLate);
        applyZClamps(true, wLate, true);
        // Align projected seams, preserving distances along the ray and layer heights.
        for (const ray of landingRays) {
          const fixed = ray.filter(([b]) => nodePinned[b]);
          let x = 0, y = 0;
          for (const [b, a] of fixed.length ? fixed : ray) {
            x += pos[b][0] - pos[a][0];
            y += pos[b][1] - pos[a][1];
          }
          const r = x * x + y * y;
          if (r < 1e-10) continue;
          for (const [b, a] of ray) {
            if (nodePinned[b]) continue;
            const dx = pos[b][0] - pos[a][0], dy = pos[b][1] - pos[a][1];
            const cosine = (dx * x + dy * y) / Math.max(1e-8, Math.sqrt(r * (dx * dx + dy * dy)));
            const shift = seamWeight * smoothRamp(cosine, 0.7, 0.95) * (x * dy - y * dx) / r;
            pos[b][0] += shift * y;
            pos[b][1] -= shift * x;
          }
        }
        for (let v = 0; v < pos.length; v++) {
          surface[v][0] = pos[v][0];
          surface[v][1] = pos[v][1];
          surface[v][2] = pos[v][2] - panelOffsets[v];
        }
      }
      if (mmCornerPairs?.length && wLate > 0) {
        // Only limit conflicting gaps after the main solve has aligned XY.
        const foldLimits = new Map();
        fpList.forEach(({ a, b }, i) => {
          foldLimits.set(a * pos.length + b, fpDMax[i]);
          foldLimits.set(b * pos.length + a, fpDMax[i]);
        });
        // Large Z corrections can stretch even initially relaxed edges.
        let shortest = Infinity, gap = 0;
        for (const { l0 } of edgeList) {
          if (l0 > 0) shortest = Math.min(shortest, l0);
        }
        for (const [a, b, req] of mmCornerPairs) {
          gap = Math.max(gap, req * lateWeight - (pos[b][2] - pos[a][2]));
        }
        const risk = Math.max(peakStrain(surface), gap / shortest);
        const protection = Math.max(0, Math.min(1, (risk - 0.10) / 0.05));
        const settle = wLate * (1 - protection * (1 - wLate ** 2));
        for (let pass = 0; pass < zGsIters; pass++) {
          if (fpList.length) projectFp(pass === zGsIters - 1 ? settle : fpStiffness * settle);
          projectMmZ(false, settle, foldLimits);
          applyZClamps(fpList.length > 0, settle, true);
        }
      }
    }

    if (statProjFn !== null) {
      if (packetFn) packetFn();
      if (stagedStrip && packetFn) {
        projectEdges(1.0, 0.85, 1.3);
        packetFn();
      }
      // Keep non-corridor corrections inside the actual displacement, so an
      // untouched vertex never snaps back to a distant bound.
      const clampShifts = before => {
        const shifted = corridorBounds ? null : pos.map(p => p[2]);
        applyZClamps(false, wLate, false, true);
        if (!corridorBounds) pos.forEach((p, i) => {
          const lo = Math.min(before[i], shifted[i]), hi = Math.max(before[i], shifted[i]);
          p[2] = Math.max(lo, Math.min(hi, p[2]));
        });
      };
      for (let sp = 0; sp < MC_CP_POST_GS_MAX_STAT_PASSES; sp++) {
        if (corridorBounds) {
          const passes = wLate > 0 ? MC_CORRIDOR_BOUND_PASSES : 1;
          for (let pass = 0; pass < passes; pass++) {
            projectMmZ(false, wLate);
            applyZClamps(pass === 0, wLate);
          }
        }
        // A clearance correction can move a vertex even with zero penetration.
        const previous = pos.map(p => p[2]);
        const residual = statProjFn(1.0);
        const changed = () => pos.some((p, i) => Math.abs(p[2] - previous[i]) > 1e-9);
        const moved = changed();
        if (packetFn || wLate > 0) clampShifts(previous);
        const hard = pos.map(p => p[2]);
        if (corridorBounds) applyZClamps(false, wLate);
        if (!moved) {
          if (residual <= MC_CP_POST_GS_STAT_PEN_TOL) break;
          continue;
        }
        if (!hard.some((z, i) => Math.abs(z - previous[i]) > 1e-9)) break;
        const last = sp + 1 === MC_CP_POST_GS_MAX_STAT_PASSES;
        if (corridorBounds !== last || !mmCornerPairs?.length || wLate <= 0) continue;

        // Propagate a clearance shift through the stack in either direction.
        const gaps = [];
        for (const [lo, hi, req] of mmCornerPairs) {
          let gap = req * lateWeight;
          // Resolve opposing requirements against one snapshot.
          const opposing = req > 0 && directions.has(hi + "," + lo);
          let prior = previous[hi] - previous[lo];
          if (prior === 0 || (prior < 0 && !opposing)) prior = initialZ[hi] - initialZ[lo];
          if (opposing && prior <= 0) continue;
          if (!corridorBounds) {
            gap = Math.min(prior, gap);
            if (gap <= 0) continue;
          }
          gaps.push([lo, hi, gap]);
        }
        const blockedUp = new Set(), blockedDown = new Set();
        const caps = new Map(), floors = new Map();
        // Ignore soft decay when choosing the propagation direction.
        const baseline = previous.map((z, i) => z + (pos[i][2] - hard[i]));
        if (corridorBounds) {
          vLateCap?.forEach(([v, z]) => caps.set(v, Math.max(pos[v][2], z + lateSlack)));
          vLateFloor?.forEach(([v, z]) => floors.set(v, Math.min(pos[v][2], z - lateSlack)));
          // Keep clearance when stationary surfaces leave less than a layer gap.
          for (const [lo, hi, gap] of gaps) {
            if (floors.has(lo) && hard[hi] < previous[hi] && pos[hi][2] - floors.get(lo) < gap) blockedUp.add(hi);
            if (caps.has(hi) && hard[lo] > previous[lo] && caps.get(hi) - pos[lo][2] < gap) blockedDown.add(lo);
          }
          if ((pocketLateWeight ?? wLate) > 0) {
            if (hasLiftCap) vLiftedLateCapBase.forEach(([v, z], j) =>
              caps.set(v, Math.min(caps.get(v) ?? Infinity, Math.max(pos[v][2], z + liftedCapDz[j] + lateSlack))));
            if (hasLowFlr) vLoweredLateFloorBase.forEach(([v, z], j) =>
              floors.set(v, Math.max(floors.get(v) ?? -Infinity, Math.min(pos[v][2], z - loweredFlrDz[j] - lateSlack))));
          }
        }
        for (let pass = 0; pass < MC_CORRIDOR_BOUND_PASSES; pass++) {
          const before = pos.map(p => p[2]);
          const proposed = new Map();
          for (const [lo, hi, gap] of gaps) {
            if (!corridorBounds && pos[lo][2] <= baseline[lo] && pos[hi][2] >= baseline[hi]) continue;
            const loss = gap - (pos[hi][2] - pos[lo][2]);
            if (loss <= 1e-9) continue;
            const downBlocked = nodePinned[lo] || blockedDown.has(lo);
            if (!nodePinned[hi] && !blockedUp.has(hi) && (downBlocked || pos[lo][2] > baseline[lo])) {
              if (downBlocked) blockedDown.add(hi);
              pos[hi][2] += loss;
              proposed.set(hi, pos[hi][2]);
            } else if (!downBlocked) {
              if (nodePinned[hi] || blockedUp.has(hi)) blockedUp.add(lo);
              pos[lo][2] -= loss;
              proposed.set(lo, pos[lo][2]);
            }
          }
          if (!proposed.size) break;
          for (const [v, cap] of caps) pos[v][2] = Math.min(pos[v][2], cap);
          for (const [v, floor] of floors) pos[v][2] = Math.max(pos[v][2], floor);
          clampShifts(before);
          for (const [v, z] of proposed) {
            if (pos[v][2] < z - 1e-9) blockedUp.add(v);
            if (pos[v][2] > z + 1e-9) blockedDown.add(v);
          }
        }
      }
    }
  }

  function corridorPreScale(t) {
    // Irrational spacing keeps inverted integer ranks from tying at midpoint.
    const u = Math.min(1, t / MC_CORRIDOR_ENTRY_END);
    return 1 - (1 - MC_CORRIDOR_PRE_SCALE) * u * u * (3 - 2 * u);
  }

  // Mirror _sink_receiver_map. Integrate unit tangents across the
  // receiving strip and five rows of progressively shallower bend.
  function sinkReceiverMap(movingIds, vPreAll, postState, gxFn, gyFn, angle, side, sub) {
    let length = 0, x, y, nx, ny;
    for (const i of movingIds) {
      postState[i].verts_2x.forEach(([u, v], k) => {
        const [px, py] = vPreAll[i][k];
        const dx = gxFn(u) - px, dy = gyFn(v) - py;
        const span = Math.hypot(dx, dy);
        if (span > length) {
          length = span;
          x = px;
          y = py;
          nx = dx / span;
          ny = dy / span;
        }
      });
    }
    if (!length) {
      const noop = pt => pt;
      noop.stripNormal = null;
      noop.inStrip = () => false;
      return noop;
    }
    const depth = length / 2;
    const pitch = Math.max(Math.abs(nx), Math.abs(ny)) / sub;
    const reach = Math.ceil(depth / pitch - 1e-9) * pitch;
    const bands = [[reach, Math.cos(angle) - 1, side * Math.sin(angle)]];
    for (let j = 5; j > 0; --j) {
      const a = angle * j / 6;
      bands.push([pitch, Math.cos(a) - 1, side * Math.sin(a)]);
    }
    const bend = ([px, py, pz]) => {
      let remaining = (px - x) * nx + (py - y) * ny - depth;
      let shift = 0;
      for (const [width, dx, dz] of bands) {
        if (remaining <= 0) break;
        const run = Math.min(width, remaining);
        shift += run * dx;
        pz += run * dz;
        remaining -= run;
      }
      return [px + shift * nx, py + shift * ny, pz];
    };
    // Rotated +Z stack normal for the rigid Band-0 receiving strip.
    bend.stripNormal = [-side * Math.sin(angle) * nx, -side * Math.sin(angle) * ny, Math.cos(angle)];
    bend.inStrip = (verts) => {
      let remMin = Infinity, remMax = -Infinity;
      for (const [px, py] of verts) {
        const rem = (px - x) * nx + (py - y) * ny - depth;
        if (rem < remMin) remMin = rem;
        if (rem > remMax) remMax = rem;
      }
      return remMin >= -1e-9 && remMax <= reach + 1e-9 && remMax > 1e-9;
    };
    return bend;
  }

  function solveMultiCrease3DJS(d, simStep, preState, postState, step, movingSet, movingIds, hPre, hPost, gxFn, gyFn, undersideView, t, s, sinT, layerStep, baseHover) {
    if (step && step.fold_type === "cp_collapse") {
      const cpCache = getMultiCreaseCacheJS(d, simStep, preState, postState, step, movingSet, movingIds, hPre, hPost, undersideView);
      if (cpCache.coarseCp !== null) {
        return evalCoarseCp3DJS(cpCache.coarseCp, preState, postState, movingSet, hPre, hPost, t, sinT, LAYER_STEP_3D, baseHover);
      }
      if (cpCache.cpPoseChain !== null) {
        return evalCpPoseChain3DJS(cpCache.cpPoseChain, preState, postState, movingSet, hPre, hPost, gxFn, gyFn, undersideView, t, sinT, layerStep, baseHover);
      }
    }
    if (step && step.fold_type === "squash") {
      const sqRes = solveSquash3DJS(
        d, preState, postState, step, movingSet, hPre, hPost, gxFn, gyFn, undersideView, t, s, sinT, layerStep, baseHover
      );
      if (sqRes !== null) return sqRes;
    }
    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const numTris = preState.length;
    const corridorMiter = Boolean(step?.compound_params?.use_cp_pockets);
    const stagedStrip = !corridorMiter && Boolean(step?.compound_params?.staged_strip);
    if (sinT < 1e-6) {
      const usePost = t >= 0.5;
      const outVerts = new Array(numTris);
      const outPasses = new Int32Array(numTris);
      const outRanks = new Float64Array(numTris);
      const outNormals = new Array(numTris);
      const outPlaneOffsets = new Array(numTris);
      const movPts = [];
      for (let tid = 0; tid < numTris; tid++) {
        const ts = usePost ? postState[tid] : preState[tid];
        const r = usePost ? hPost[tid] : hPre[tid];
        const z = baseHover + r * layerStep;
        const pts = ts.verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy), z]);
        outVerts[tid] = pts;
        outPasses[tid] = 1;
        outRanks[tid] = r;
        outNormals[tid] = [0.0, 0.0, 1.0];
        outPlaneOffsets[tid] = z;
        if (movingSet.has(tid)) {
          movPts.push(pts[0], pts[1], pts[2]);
        }
      }
      return {
        outVerts,
        outPasses,
        outRanks,
        outNormals,
        outPlaneOffsets,
        outRigidFids: null,
        coarseFaceTris: null,
        coarseCreases3d: null,
        movPts,
        hoverLift: 0.0,
        outPocketSide: null,
      };
    }

    const cache = getMultiCreaseCacheJS(d, simStep, preState, postState, step, movingSet, movingIds, hPre, hPost, undersideView);
    const {
      isCpCollapse,
      vPreAll,
      hpEff,
      hqEff,
      cpStepScale,
      mot,
      nodeIdOf,
      mcStackGroups,
      nodePinned,
      nodesList,
      edgeList,
      panels,
      fpList,
      zPreFn,
      zPostFn,
      isBelowBase,
      hasBelowBase,
      mcLiftedSet,
      mcLoweredSet,
      mcLoweredIds,
      liftSegs,
      lowSegs,
      liftedRoots,
      loweredRoots,
      hasPinFpLift,
      hasPinFpLow,
      cpLiftComp,
      cpLowComp,
      cpLiftSegs,
      cpLowSegs,
      cpLiftHinges,
      cpLowHinges,
      cpLiftRootCid,
      cpLowRootCid,
      movStatAboveFixed,
      movStatBelowFixed,
      movStatAboveLifted,
      movStatBelowLifted,
      movStatAboveLowered,
      movStatBelowLowered,
      mmCornerRaw,
    } = cache;
    const passSide = new Int8Array(cache.passSide);
    const preScale = corridorMiter ? corridorPreScale(t) : 1;
    const hpFrame = corridorMiter ? hpEff.map(h => h * preScale) : hpEff;

    const pocketContact = mcLiftedSet.size > 0 || mcLoweredSet.size > 0;
    let sinkArc = false, sinkWeight = 0;
    if (step?.fold_type === "sink" && movingIds.length && pocketContact) {
      const first = movingIds[0];
      const { a, b, c, dd, tx, ty, key } = mot[first];
      sinkArc = a * dd - b * c === -1 && (1 + a) * tx + b * ty === 0 && c * tx + (1 + dd) * ty === 0
        && movingIds.every(i => mot[i].key === key && passSide[i] === passSide[first]);
    }
    const sinkOrder = sinkArc ? smoothRamp(t, MC_SINK_ORDER_START, 0.5) : 0;
    const swivelSides = stagedStrip && step.compound_params.swivel_sides;
    const swivelWaypoints = swivelSides && step.compound_params.strip_waypoints;
    // Establish landing order while the panels are still in flight.
    let rankMix = swivelSides ? smoothRamp(t, 0.12, 0.40) : s + (1 - s) * sinkOrder;
    let swivelHEff = null;
    let miterSortH = null;
    let miterHStates = null;
    const swivelS0View = new Map();
    const swivelS1Hinge = new Map();
    const swivelCoverHinge = new Map();
    let swivelStatTid = -1;
    let swivelInnerAx = -1;
    if (swivelWaypoints) {
      const statZCounts = new Map();
      for (let i = 0; i < numTris; i++) {
        if (!movingSet.has(i)) {
          const pz = postState[i].z;
          statZCounts.set(pz, (statZCounts.get(pz) || 0) + 1);
        }
      }
      let domStatZ = 0, domStatCount = -1;
      statZCounts.forEach((cnt, pz) => {
        if (cnt > domStatCount || (cnt === domStatCount && pz < domStatZ)) {
          domStatCount = cnt;
          domStatZ = pz;
        }
      });
      for (let i = 0; i < numTris; i++) {
        if (!movingSet.has(i) && postState[i].z === domStatZ) { swivelStatTid = i; break; }
      }
      const statHq = hqEff[swivelStatTid];
      const swivelView = undersideView ? -1 : 1;
      const m0Tids = [];
      const m0OnlyTids = [];
      const m1Set = new Set();
      const s1Groups = new Map();
      const s1ByPos = new Map();
      for (const i of movingIds) {
        const v0 = preState[i].verts_2x;
        const v1 = swivelWaypoints[i][0];
        const v2 = postState[i].verts_2x;
        const isM0 = v0.some((a, k) => a[0] !== v1[k][0] || a[1] !== v1[k][1]);
        const isM1 = v1.some((a, k) => a[0] !== v2[k][0] || a[1] !== v2[k][1]);
        if (isM0) {
          m0Tids.push(i);
          if (!isM1) m0OnlyTids.push(i);
        }
        if (isM1) {
          m1Set.add(i);
          for (let k = 0; k < 3; k++) {
            const p = v1[k], q = v2[k];
            if (p[0] !== q[0] || p[1] !== q[1]) {
              const ax = p[0] === q[0] ? 1 : 0;
              const h2x = (p[ax] + q[ax]) / 2.0;
              const s1V = swivelView * swivelSides[ax];
              const hKey = `${ax}:${h2x}:${s1V}`;
              swivelS1Hinge.set(i, [ax, h2x, s1V, hKey]);
              const gKey = `${ax}:${h2x}`;
              if (!s1Groups.has(gKey)) s1Groups.set(gKey, []);
              s1Groups.get(gKey).push(i);
              const pk = triPosKey(postState[i]);
              if (!s1ByPos.has(pk)) s1ByPos.set(pk, []);
              s1ByPos.get(pk).push([i, ax, h2x, s1V, hKey]);
              break;
            }
          }
        }
      }
      const m0ByNid = new Map();
      for (const i of m0Tids) {
        const v0 = preState[i].verts_2x;
        const v1 = swivelWaypoints[i][0];
        for (let k = 0; k < 3; k++) {
          if (v0[k][0] !== v1[k][0] || v0[k][1] !== v1[k][1]) {
            const nid = nodeIdOf[i * 3 + k];
            if (!m0ByNid.has(nid)) m0ByNid.set(nid, []);
            m0ByNid.get(nid).push(i);
          }
        }
      }
      const seenM0 = new Set();
      const s0TriView = new Map();
      for (const seedI of m0Tids) {
        if (seenM0.has(seedI)) continue;
        const comp = [];
        const stk = [seedI];
        seenM0.add(seedI);
        while (stk.length) {
          const uI = stk.pop();
          comp.push(uI);
          const v0U = preState[uI].verts_2x;
          const v1U = swivelWaypoints[uI][0];
          for (let k = 0; k < 3; k++) {
            if (v0U[k][0] === v1U[k][0] && v0U[k][1] === v1U[k][1]) continue;
            const list = m0ByNid.get(nodeIdOf[uI * 3 + k]) || [];
            for (const nb of list) {
              if (!seenM0.has(nb)) { seenM0.add(nb); stk.push(nb); }
            }
          }
        }
        let vote = 0;
        for (const i of comp) {
          if (!m1Set.has(i)) vote += hqEff[i] > statHq ? 1 : -1;
        }
        if (vote === 0) {
          for (const i of comp) vote += hqEff[i] > statHq ? 1 : -1;
        }
        const s0V = vote !== 0 ? (vote > 0 ? 1 : -1) : -swivelView;
        for (const i of comp) {
          s0TriView.set(i, s0V);
          const v0I = preState[i].verts_2x;
          const v1I = swivelWaypoints[i][0];
          for (let k = 0; k < 3; k++) {
            if (v0I[k][0] !== v1I[k][0] || v0I[k][1] !== v1I[k][1]) {
              swivelS0View.set(nodeIdOf[i * 3 + k], s0V);
            }
          }
        }
      }
      const wp0M1Only = new Map();
      for (const i of m1Set) {
        if (!s0TriView.has(i)) {
          const v1 = swivelWaypoints[i][0];
          const pk1 = `${v1[0][0] + v1[1][0] + v1[2][0]},${v1[0][1] + v1[1][1] + v1[2][1]}`;
          if (!wp0M1Only.has(pk1)) wp0M1Only.set(pk1, []);
          wp0M1Only.get(pk1).push(i);
        }
      }
      const hMid = new Map();
      for (const i of m1Set) {
        if (!s0TriView.has(i)) continue;
        const s0V = s0TriView.get(i);
        const v1 = swivelWaypoints[i][0];
        const pk1 = `${v1[0][0] + v1[1][0] + v1[2][0]},${v1[0][1] + v1[1][1] + v1[2][1]}`;
        const ov = (wp0M1Only.get(pk1) || []).filter(j => (hqEff[j] - statHq) * (hqEff[i] - statHq) > 0);
        if (!ov.length) continue;
        let refH = hqEff[ov[0]];
        for (const j of ov) refH = s0V < 0 ? Math.min(refH, hqEff[j]) : Math.max(refH, hqEff[j]);
        if ((hqEff[i] - refH) * s0V < 0) {
          let cand = refH + s0V * Math.max(0.05, Math.abs(hqEff[i] - refH));
          if (hqEff[i] > statHq && cand <= statHq) cand = 0.5 * (statHq + refH);
          else if (hqEff[i] < statHq && cand >= statHq) cand = 0.5 * (statHq + refH);
          hMid.set(i, cand);
        }
      }
      if (swivelSides[0] === swivelSides[1]) {
        const axDists = [[], []];
        for (const [i, info] of swivelS1Hinge) axDists[info[0]].push(Math.abs(hqEff[i] - statHq));
        if (axDists[0].length && axDists[1].length) {
          const m0D = axDists[0].reduce((a, b) => a + b, 0) / axDists[0].length;
          const m1D = axDists[1].reduce((a, b) => a + b, 0) / axDists[1].length;
          if (Math.abs(m0D - m1D) > 1e-9) swivelInnerAx = m0D < m1D ? 0 : 1;
        }
      }
      const r0 = smoothRamp(t, 0.06, 0.20);
      const r1 = swivelInnerAx >= 0 ? smoothRamp(t, 0.28, 0.36) : smoothRamp(t, 0.30, 0.40);
      const rCpStart = isCpCollapse ? smoothRamp(t, 0.0, 0.02) : 1.0;
      const rCpEnd = isCpCollapse ? smoothRamp(t, 0.55, 0.90) : 0.0;
      swivelHEff = new Float64Array(numTris);
      for (let tid = 0; tid < numTris; tid++) {
        let hSw;
        if (hMid.has(tid)) {
          const hS0 = (1.0 - r0) * hpFrame[tid] + r0 * hMid.get(tid);
          hSw = (1.0 - r1) * hS0 + r1 * hqEff[tid];
        } else {
          hSw = (1.0 - r0) * hpFrame[tid] + r0 * hqEff[tid];
        }
        if (isCpCollapse) {
          hSw = (1.0 - rCpStart) * hPre[tid] + rCpStart * hSw;
          hSw = (1.0 - rCpEnd) * hSw + rCpEnd * hPost[tid];
        }
        swivelHEff[tid] = hSw;
      }
      rankMix = r0;
      const covByNid = new Map();
      for (const i of m0OnlyTids) {
        for (let k = 0; k < 3; k++) {
          const nid = nodeIdOf[i * 3 + k];
          if (!covByNid.has(nid)) covByNid.set(nid, []);
          covByNid.get(nid).push(i);
        }
      }
      const seenCov = new Set();
      for (const seedI of m0OnlyTids) {
        if (seenCov.has(seedI)) continue;
        const comp = [];
        const stk = [seedI];
        seenCov.add(seedI);
        while (stk.length) {
          const uI = stk.pop();
          comp.push(uI);
          for (let k = 0; k < 3; k++) {
            const list = covByNid.get(nodeIdOf[uI * 3 + k]) || [];
            for (const nb of list) {
              if (!seenCov.has(nb)) { seenCov.add(nb); stk.push(nb); }
            }
          }
        }
        const hingeCounts = new Map();
        let underOuter = false;
        const outerAx = swivelInnerAx >= 0 ? (1 - swivelInnerAx) : -1;
        for (const i of comp) {
          const hi = hqEff[i];
          const cands = s1ByPos.get(triPosKey(postState[i])) || [];
          for (const [mI, ax, h2x, s1V, hKey] of cands) {
            if (ax === outerAx && (hi - hqEff[mI]) * s1V < 0) underOuter = true;
            if ((hi - hqEff[mI]) * s1V > 0 && (hi - statHq) * s1V > 0) {
              const prev = hingeCounts.get(hKey);
              hingeCounts.set(hKey, prev ? [prev[0] + 1, ax, h2x, s1V, hKey] : [1, ax, h2x, s1V, hKey]);
            }
          }
        }
        if (hingeCounts.size) {
          let pool = [...hingeCounts.values()];
          if (swivelInnerAx >= 0) {
            const prefAx = underOuter ? swivelInnerAx : outerAx;
            const filt = pool.filter(cur => cur[1] === prefAx);
            if (filt.length) pool = filt;
          }
          let best = null;
          for (const cur of pool) {
            if (!best) { best = cur; continue; }
            const bAx0 = best[1] === 0 ? 1 : 0, cAx0 = cur[1] === 0 ? 1 : 0;
            if (cAx0 !== bAx0 ? cAx0 > bAx0 : (cur[0] !== best[0] ? cur[0] > best[0] : cur[2] < best[2])) {
              best = cur;
            }
          }
          const bestInfo = [best[1], best[2], best[3], best[4]];
          for (const i of comp) swivelCoverHinge.set(i, bestInfo);
        }
      }
    } else if (cache.miterStages) {
      const { stages: stagesM, intervals: intervalsM, stageDir: stageDirM } = cache.miterStages;
      const hStatesM = [Float64Array.from(hpFrame)];
      for (let sIdx = 0; sIdx < stagesM.length - 1; sIdx++) {
        const actSetM = stagesM[sIdx][2];
        const prevH = hStatesM[hStatesM.length - 1];
        let maxInact = -Infinity, minInact = Infinity, hiAct = -Infinity, loAct = Infinity;
        for (const i of movingIds) {
          if (actSetM.has(i)) {
            if (prevH[i] > hiAct) hiAct = prevH[i];
            if (prevH[i] < loAct) loAct = prevH[i];
          } else {
            if (prevH[i] > maxInact) maxInact = prevH[i];
            if (prevH[i] < minInact) minInact = prevH[i];
          }
        }
        const nxtH = Float64Array.from(prevH);
        if (stageDirM > 0) {
          const baseH = Number.isFinite(maxInact) ? maxInact + 1.0 : 0.0;
          for (const i of actSetM) nxtH[i] = baseH + (hiAct - prevH[i]);
        } else {
          const baseH = Number.isFinite(minInact) ? minInact - 1.0 : 0.0;
          for (const i of actSetM) nxtH[i] = baseH - (prevH[i] - loAct);
        }
        hStatesM.push(nxtH);
      }
      hStatesM.push(Float64Array.from(hqEff));
      miterHStates = hStatesM;
      if (t <= intervalsM[0][0]) {
        miterSortH = hStatesM[0];
      } else if (t >= intervalsM[intervalsM.length - 1][1]) {
        miterSortH = hStatesM[hStatesM.length - 1];
      } else {
        let sIdx = intervalsM.length - 1;
        for (let idxM = 0; idxM < intervalsM.length; idxM++) {
          if (t <= intervalsM[idxM][1]) { sIdx = idxM; break; }
        }
        const [t0M, t1M] = intervalsM[sIdx];
        const uM = Math.max(0.0, Math.min(1.0, (t - t0M) / (t1M - t0M)));
        const wM = smoothRamp(uM, 0.25, 0.75);
        const h0M = hStatesM[sIdx], h1M = hStatesM[sIdx + 1];
        const isLastM = sIdx === intervalsM.length - 1;
        miterSortH = new Float64Array(numTris);
        for (let tid = 0; tid < numTris; tid++) {
          if (movingSet.has(tid)) {
            miterSortH[tid] = (1.0 - wM) * h0M[tid] + wM * h1M[tid];
          } else {
            miterSortH[tid] = isLastM ? ((1.0 - wM) * hpFrame[tid] + wM * hqEff[tid]) : hpFrame[tid];
          }
        }
      }
    } else if (cache.mechanism && step.fold_type === "miter_squash" && !stagedStrip) {
      const rM = smoothRamp(t, 0.15, 0.45);
      miterSortH = new Float64Array(numTris);
      for (let tid = 0; tid < numTris; tid++) {
        miterSortH[tid] = (1.0 - rM) * hpFrame[tid] + rM * hqEff[tid];
      }
    }
    if (sinkArc) sinkWeight = smoothRamp(t, 0.5, MC_SINK_LANDING);
    const mcMeta = new Array(numTris).fill(null);
    for (let gIdx = 0; gIdx < mcStackGroups.length; gIdx++) {
      const { tids, mzq } = mcStackGroups[gIdx];
      const mzp = mcStackGroups[gIdx].mzp * preScale;
      const zMid = baseHover + ((1.0 - rankMix) * mzp + rankMix * mzq) * layerStep;
      for (let j = 0; j < tids.length; j++) {
        const i = tids[j];
        const dt = (1.0 - rankMix) * (hpFrame[i] - mzp) + rankMix * (mzq - hqEff[i]);
        mcMeta[i] = [zMid, dt];
      }
    }

    const th = Math.PI * t;
    const cosTh = Math.cos(th);
    const sinTh = Math.sin(th);

    const evalFacePt = (tid, px0, py0, zRest, archSign = 1.0) => {
      const { a, b, c, dd, tx, ty } = mot[tid];
      const det = a * dd - b * c;
      const px1 = a * px0 + b * py0 + tx;
      const py1 = c * px0 + dd * py0 + ty;
      if (det === 1) {
        if (a === 1 && b === 0 && c === 0 && dd === 1) {
          const disp = Math.hypot(tx, ty);
          const dzArch = archSign * MC_TRANSLATE_LIFT * disp * sinT;
          return [px0 + s * tx, py0 + s * ty, zRest + dzArch];
        }
        const dInv = (1 - a) * (1 - dd) - b * c;
        const cx = ((1 - dd) * tx + b * ty) / dInv;
        const cy = (c * tx + (1 - a) * ty) / dInv;
        const phi = Math.atan2(c, a) * s;
        const rx = px0 - cx, ry = py0 - cy;
        const cp = Math.cos(phi), sp = Math.sin(phi);
        const rxR = rx * cp - ry * sp, ryR = rx * sp + ry * cp;
        const rDist = Math.hypot(rx, ry);
        const dzArch = archSign * MC_ROT_Z_SCALE * rDist * sinT;
        if (mcMeta[tid] !== null && rDist > 1e-6) {
          const [zMid, dt] = mcMeta[tid];
          const urx = rxR / rDist, ury = ryR / rDist;
          return [
            cx + rxR + dt * layerStep * sinTh * urx,
            cy + ryR + dt * layerStep * sinTh * ury,
            zMid + dzArch + dt * layerStep * cosTh,
          ];
        }
        return [cx + rxR, cy + ryR, zRest + dzArch];
      }

      let ux, uy;
      if (a + 1 !== 0 || c !== 0) {
        ux = a + 1;
        uy = c;
      } else {
        ux = b;
        uy = dd + 1;
      }
      const um = Math.hypot(ux, uy) || 1.0;
      ux /= um;
      uy /= um;
      const nx = -uy, ny = ux;
      const cLine = 0.5 * ((px0 + px1) * nx + (py0 + py1) * ny);
      const sd = (px0 * nx + py0 * ny) - cLine;
      const glide = (px1 - px0) * ux + (py1 - py0) * uy;
      const fx = px0 - sd * nx, fy = py0 - sd * ny;
      const dzArch = archSign * Math.abs(sd) * sinTh * MC_ARCH_SCALE;
      if (mcMeta[tid] !== null && Math.abs(sd) > 1e-6) {
        const [zMid, dt] = mcMeta[tid];
        const signD = sd >= 0.0 ? 1.0 : -1.0;
        const nLen = Math.hypot(cosTh, MC_ARCH_SCALE * sinTh);
        const nHoriz = (-archSign * signD * MC_ARCH_SCALE * sinTh) / nLen;
        const nVert = cosTh / nLen;
        const x3 = fx + glide * s * ux + (sd * cosTh + dt * layerStep * nHoriz) * nx;
        const y3 = fy + glide * s * uy + (sd * cosTh + dt * layerStep * nHoriz) * ny;
        const z3 = zMid + dzArch + dt * layerStep * nVert;
        return [x3, y3, z3];
      }
      return [
        fx + glide * s * ux + sd * cosTh * nx,
        fy + glide * s * uy + sd * cosTh * ny,
        zRest + dzArch,
      ];
    };

    const zStatBaseOf = new Float64Array(numTris);
    for (let tid = 0; tid < numTris; tid++) {
      const hCur = swivelHEff ? swivelHEff[tid] : ((1.0 - rankMix) * hpFrame[tid] + rankMix * hqEff[tid]);
      zStatBaseOf[tid] = baseHover + hCur * layerStep;
    }
    const partners = new Map();
    if (stagedStrip) {
      // Preserve a visible gap as the two layers exchange ranks.
      const firstLayer = new Map();
      for (const i of movingIds) {
        const path = triPosKey(preState[i]) + ":" + triPosKey(postState[i]);
        if (!firstLayer.has(path)) {
          firstLayer.set(path, i);
          continue;
        }
        const j = firstLayer.get(path);
        partners.set(i, j);
        const dz = zStatBaseOf[i] - zStatBaseOf[j];
        if (Math.abs(dz) < 0.001) {
          const direction = Math.abs(dz) > 1e-9 ? dz : hpFrame[i] - hpFrame[j];
          const shift = ((direction < 0 ? -0.001 : 0.001) - dz) / 2;
          zStatBaseOf[i] += shift;
          zStatBaseOf[j] -= shift;
        }
      }
    }
    const archSignByTid = new Float64Array(numTris);
    if (isCpCollapse) {
      archSignByTid.fill(1.0);
      if (hasBelowBase) {
        for (let tid = 0; tid < numTris; tid++) {
          if (isBelowBase[tid]) archSignByTid[tid] = -1.0;
        }
        for (let gIdx = 0; gIdx < mcStackGroups.length; gIdx++) {
          const { tids } = mcStackGroups[gIdx];
          if (tids.some((tid) => !isBelowBase[tid])) {
            for (let j = 0; j < tids.length; j++) {
              archSignByTid[tids[j]] = 1.0;
              passSide[tids[j]] = 1;
            }
          }
        }
      }
    } else {
      for (let tid = 0; tid < numTris; tid++) archSignByTid[tid] = passSide[tid];
    }

    if (cache.mechanism && step.fold_type === "miter_squash") sinT *= 1 - smoothRamp(t, 0.48, 0.60);
    if (cache.mechanism && stagedStrip) sinT = 0;
    const peelSlope = MC_POCKET_PEEL_SLOPE * sinT;
    let peelLimit = MC_POCKET_MAX_PEEL * sinT;
    if (sinkArc) peelLimit = Math.min(peelLimit / d.subgrid, layerStep * (1 - MC_POCKET_Z_SEP_FRAC));
    const maxLUp = sinkArc || hasPinFpLift ? peelLimit : Infinity;
    const maxLDn = sinkArc || hasPinFpLow ? peelLimit : Infinity;
    const liftDz = (px, py) => {
      const raw = (liftSegs.length === 0) ? (MC_POCKET_FALLBACK_LIFT * sinT) : (peelSlope * distPtToSegsJS(px, py, liftSegs));
      return raw > maxLUp ? maxLUp : raw;
    };
    const lowDz = (px, py) => {
      const raw = (lowSegs.length === 0) ? (MC_POCKET_FALLBACK_LIFT * sinT) : (peelSlope * distPtToSegsJS(px, py, lowSegs));
      return raw > maxLDn ? maxLDn : raw;
    };

    const cpPeelSlope = MC_CP_POCKET_PEEL_SLOPE * sinT;
    const cpAlpha = MC_CP_POCKET_HINGE_RAD * sinT;
    const sinCpAlpha = Math.sin(cpAlpha);
    const cosCpAlphaM1 = Math.cos(cpAlpha) - 1.0;
    const tanCpAlpha = Math.tan(cpAlpha);
    const cpLiftDzComp = (cid, px, py) => {
      const hl = cpLiftHinges[cid];
      if (hl !== null) {
        const dV = (px - hl[0]) * hl[2] + (py - hl[1]) * hl[3];
        return dV > 0.0 ? dV * tanCpAlpha : 0.0;
      }
      const segs = cpLiftSegs[cid];
      return segs.length === 0 ? (MC_POCKET_FALLBACK_LIFT * sinT) : (cpPeelSlope * distPtToSegsJS(px, py, segs));
    };
    const cpLowDzComp = (cid, px, py) => {
      const hl = cpLowHinges[cid];
      if (hl !== null) {
        const dV = (px - hl[0]) * hl[2] + (py - hl[1]) * hl[3];
        return dV > 0.0 ? dV * tanCpAlpha : 0.0;
      }
      const segs = cpLowSegs[cid];
      return segs.length === 0 ? (MC_POCKET_FALLBACK_LIFT * sinT) : (cpPeelSlope * distPtToSegsJS(px, py, segs));
    };
    const cpRigidPt = (cid, isLift, px, py, pz) => {
      const hl = isLift ? cpLiftHinges[cid] : cpLowHinges[cid];
      if (hl !== null) {
        const dV = (px - hl[0]) * hl[2] + (py - hl[1]) * hl[3];
        if (dV > 0.0) {
          const signZ = isLift ? 1.0 : -1.0;
          return [
            px + dV * cosCpAlphaM1 * hl[2],
            py + dV * cosCpAlphaM1 * hl[3],
            pz + signZ * dV * sinCpAlpha,
          ];
        }
        return [px, py, pz];
      }
      const dz = isLift ? cpLiftDzComp(cid, px, py) : cpLowDzComp(cid, px, py);
      return [px, py, isLift ? (pz + dz) : (pz - dz)];
    };

    let lateWeight = 1.0;
    if (t <= MC_POCKET_CAP_T_START) {
      lateWeight = 0.0;
    } else if (t < MC_POCKET_CAP_T_END) {
      const uT = (t - MC_POCKET_CAP_T_START) / (MC_POCKET_CAP_T_END - MC_POCKET_CAP_T_START);
      lateWeight = uT * uT * (3.0 - 2.0 * uT);
    }
    let layerOffW = stagedStrip || sinkArc ? 1 : lateWeight;

    // During PBD, pos[nid][2] operates in mean-centered Z space rather than world Z so
    // multiple moving layers sharing a crease node can relax coherently before fanning out
    // by cornerZOff(tid, nid) in rawMovVerts; every bound and mm pair must subtract it.
    const numNodes = nodesList.length;
    const zVkMean = new Float64Array(numNodes);
    for (let nid = 0; nid < numNodes; nid++) {
      const { isPinned, entries } = nodesList[nid];
      if (isPinned) {
        zVkMean[nid] = zStatBaseOf[entries[0].tid];
      } else {
        let zSum = 0.0;
        for (let j = 0; j < entries.length; j++) zSum += zStatBaseOf[entries[j].tid];
        zVkMean[nid] = zSum / entries.length;
      }
    }
    const cornerZOff = (tid, nid) => layerOffW * (zStatBaseOf[tid] - zVkMean[nid]);

    const belowTblLimit = baseHover - MC_BELOW_LIFT_MAX_FRAC * Math.max(gw, gh) * sinT;

    const pos = new Array(numNodes);
    const vAlwaysFloor = [];
    const vAlwaysCap = [];
    const vLateFloor = [];
    const vLateCap = [];
    const vLiftedLateCapBase = [];
    const vLiftedAlwaysFloorBase = [];
    const vLoweredLateFloorBase = [];
    const vLoweredAlwaysCapBase = [];
    const vLiftedCapCids = [];
    const vLiftedFlrCids = [];
    const vLoweredFlrCids = [];
    const vLoweredCapCids = [];
    const zSepPocket = MC_POCKET_Z_SEP_FRAC * layerStep;
    const hasZInfo = zPostFn !== null;
    const zSepPair = (mId, sId) => {
      if (!isCpCollapse) return zSepPocket;
      let dh = Math.abs(hqEff[mId] - hqEff[sId]);
      if (dh > 1.0) dh = 1.0;
      else if (dh < cpStepScale) dh = cpStepScale;
      return MC_POCKET_Z_SEP_FRAC * dh * layerStep;
    };

    for (let nid = 0; nid < numNodes; nid++) {
      const { vkey, isPinned, entries } = nodesList[nid];
      if (isPinned) {
        const e = entries[0];
        let [pxPin, pyPin] = vPreAll[e.tid][e.k];
        let zPin = zStatBaseOf[e.tid];
        if (hasZInfo) {
          if (isCpCollapse) {
            if (cpLiftRootCid.has(vkey[0]) && entries.every((ent) => passSide[ent.tid] > 0)) {
              [pxPin, pyPin, zPin] = cpRigidPt(cpLiftRootCid.get(vkey[0]), true, pxPin, pyPin, zPin);
            } else if (cpLowRootCid.has(vkey[0]) && entries.every((ent) => passSide[ent.tid] < 0)) {
              [pxPin, pyPin, zPin] = cpRigidPt(cpLowRootCid.get(vkey[0]), false, pxPin, pyPin, zPin);
            }
          } else {
            if (liftedRoots.has(vkey[0]) && entries.every((ent) => passSide[ent.tid] > 0)) {
              zPin += liftDz(pxPin, pyPin);
            } else if (loweredRoots.has(vkey[0]) && entries.every((ent) => passSide[ent.tid] < 0)) {
              zPin -= lowDz(pxPin, pyPin);
            }
          }
        }
        pos[nid] = [pxPin, pyPin, zPin];
      } else {
        let sx = 0, sy = 0, sz = 0, cnt = 0;
        let hasPassNeg = false, hasPassPos = false;
        let minOffVk = Infinity;
        for (let j = 0; j < entries.length; j++) {
          const e = entries[j];
          const [px0, py0] = vPreAll[e.tid][e.k];
          const aSign = archSignByTid[e.tid];
          if (passSide[e.tid] < 0) hasPassNeg = true;
          else hasPassPos = true;
          const off = cornerZOff(e.tid, nid);
          if (off < minOffVk) minOffVk = off;
          const p3 = evalFacePt(e.tid, px0, py0, zStatBaseOf[e.tid], aSign);
          sx += p3[0]; sy += p3[1]; sz += p3[2]; cnt += 1;
        }
        let pzN = sz / cnt;
        if (hasZInfo) {
          let minCap = Infinity;
          let maxFloor = -Infinity;
          let minLCap = Infinity;
          let maxLFlr = -Infinity;
          let maxLwFloor = -Infinity;
          let minLwCap = Infinity;
          const lcapsC = isCpCollapse ? new Map() : null;
          const lflrsC = isCpCollapse ? new Map() : null;
          const lwflrsC = isCpCollapse ? new Map() : null;
          const lwcapsC = isCpCollapse ? new Map() : null;
          for (let j = 0; j < entries.length; j++) {
            const tid = entries[j].tid;
            const offTid = cornerZOff(tid, nid);
            const af = movStatAboveFixed[tid];
            for (let ai = 0; ai < af.length; ai++) {
              const o = af[ai];
              const v = zStatBaseOf[o] - zSepPair(tid, o) - offTid;
              if (v < minCap) minCap = v;
            }
            const bf = movStatBelowFixed[tid];
            for (let bi = 0; bi < bf.length; bi++) {
              const o = bf[bi];
              const v = zStatBaseOf[o] + zSepPair(tid, o) - offTid;
              if (v > maxFloor) maxFloor = v;
            }
            if (isCpCollapse) {
              const al = movStatAboveLifted[tid];
              for (let ai = 0; ai < al.length; ai++) {
                const o = al[ai];
                const cid = cpLiftComp.get(o);
                const v = zStatBaseOf[o] - zSepPair(tid, o) - offTid;
                const prev = lcapsC.get(cid);
                if (prev === undefined || v < prev) lcapsC.set(cid, v);
              }
              const blf = movStatBelowLifted[tid];
              for (let bi = 0; bi < blf.length; bi++) {
                const o = blf[bi];
                const cid = cpLiftComp.get(o);
                const v = zStatBaseOf[o] + zSepPair(tid, o) - offTid;
                const prev = lflrsC.get(cid);
                if (prev === undefined || v > prev) lflrsC.set(cid, v);
              }
              const blw = movStatBelowLowered[tid];
              for (let bi = 0; bi < blw.length; bi++) {
                const o = blw[bi];
                const cid = cpLowComp.get(o);
                const v = zStatBaseOf[o] + zSepPair(tid, o) - offTid;
                const prev = lwflrsC.get(cid);
                if (prev === undefined || v > prev) lwflrsC.set(cid, v);
              }
              const alw = movStatAboveLowered[tid];
              for (let ai = 0; ai < alw.length; ai++) {
                const o = alw[ai];
                const cid = cpLowComp.get(o);
                const v = zStatBaseOf[o] - zSepPair(tid, o) - offTid;
                const prev = lwcapsC.get(cid);
                if (prev === undefined || v < prev) lwcapsC.set(cid, v);
              }
            } else {
              const al = movStatAboveLifted[tid];
              for (let ai = 0; ai < al.length; ai++) {
                const v = zStatBaseOf[al[ai]] - zSepPocket - offTid;
                if (v < minLCap) minLCap = v;
              }
              const blf = movStatBelowLifted[tid];
              for (let bi = 0; bi < blf.length; bi++) {
                const v = zStatBaseOf[blf[bi]] + zSepPocket - offTid;
                if (v > maxLFlr) maxLFlr = v;
              }
              const blw = movStatBelowLowered[tid];
              for (let bi = 0; bi < blw.length; bi++) {
                const v = zStatBaseOf[blw[bi]] + zSepPocket - offTid;
                if (v > maxLwFloor) maxLwFloor = v;
              }
              const alw = movStatAboveLowered[tid];
              for (let ai = 0; ai < alw.length; ai++) {
                const v = zStatBaseOf[alw[ai]] - zSepPocket - offTid;
                if (v < minLwCap) minLwCap = v;
              }
            }
          }
          if (hasPassNeg && hasPassPos) {
            if (minCap < Infinity && maxFloor > -Infinity) {
              if (maxFloor > minCap) {
                const zMid = 0.5 * (maxFloor + minCap);
                vAlwaysFloor.push([nid, zMid]);
                vAlwaysCap.push([nid, zMid]);
                pzN = zMid;
              } else {
                vAlwaysFloor.push([nid, maxFloor]);
                vAlwaysCap.push([nid, minCap]);
                if (pzN < maxFloor) pzN = maxFloor;
                else if (pzN > minCap) pzN = minCap;
              }
            } else if (minCap < Infinity) {
              vAlwaysCap.push([nid, minCap]);
              if (pzN > minCap) pzN = minCap;
            } else if (maxFloor > -Infinity) {
              vAlwaysFloor.push([nid, maxFloor]);
              if (pzN < maxFloor) pzN = maxFloor;
            }
          } else if (hasPassNeg) {
            // Enforce lower stationary floors immediately on CP collapses, while non-CP
            // below-base pocket sandwiches defer stationary floors to vLateFloor (mirroring
            // vLateCap above base) so enforceFpXy flaps can arch without crushing;
            // belowTblFloor always holds within minCap to bound zLift.
            const belowTblFloor = belowTblLimit - minOffVk;
            if (minCap < Infinity) {
              if (isCpCollapse) {
                if (belowTblFloor <= minCap && belowTblFloor > maxFloor) maxFloor = belowTblFloor;
                if (maxFloor > -Infinity) {
                  if (maxFloor > minCap) {
                    const zMid = 0.5 * (maxFloor + minCap);
                    vAlwaysCap.push([nid, zMid]);
                    vAlwaysFloor.push([nid, zMid]);
                  } else {
                    vAlwaysCap.push([nid, minCap]);
                    vAlwaysFloor.push([nid, maxFloor]);
                  }
                } else {
                  vAlwaysCap.push([nid, minCap]);
                }
              } else if (maxFloor > -Infinity) {
                if (maxFloor > minCap) {
                  const zMid = 0.5 * (maxFloor + minCap);
                  vAlwaysCap.push([nid, zMid]);
                  vLateFloor.push([nid, zMid]);
                  if (belowTblFloor <= zMid) vAlwaysFloor.push([nid, belowTblFloor]);
                } else {
                  vAlwaysCap.push([nid, minCap]);
                  vLateFloor.push([nid, maxFloor]);
                  if (belowTblFloor <= minCap) vAlwaysFloor.push([nid, belowTblFloor]);
                }
              } else {
                vAlwaysCap.push([nid, minCap]);
                if (belowTblFloor <= minCap) vAlwaysFloor.push([nid, belowTblFloor]);
              }
            } else {
              if (belowTblFloor > maxFloor) maxFloor = belowTblFloor;
              vAlwaysFloor.push([nid, maxFloor]);
            }
          } else {
            const tblFloor = baseHover - minOffVk;
            if (tblFloor > maxFloor) maxFloor = tblFloor;
            if (minCap < Infinity) {
              if (maxFloor > minCap) {
                const zMid = Math.max(tblFloor, 0.5 * (maxFloor + minCap));
                vAlwaysFloor.push([nid, zMid]);
                vLateCap.push([nid, zMid]);
              } else {
                vAlwaysFloor.push([nid, maxFloor]);
                vLateCap.push([nid, minCap]);
              }
            } else {
              vAlwaysFloor.push([nid, maxFloor]);
            }
          }
          if (isCpCollapse) {
            Array.from(lcapsC.keys()).sort((a, b) => a - b).forEach((cid) => {
              vLiftedLateCapBase.push([nid, lcapsC.get(cid)]);
              vLiftedCapCids.push(cid);
            });
            Array.from(lflrsC.keys()).sort((a, b) => a - b).forEach((cid) => {
              vLiftedAlwaysFloorBase.push([nid, lflrsC.get(cid)]);
              vLiftedFlrCids.push(cid);
            });
            Array.from(lwflrsC.keys()).sort((a, b) => a - b).forEach((cid) => {
              vLoweredLateFloorBase.push([nid, lwflrsC.get(cid)]);
              vLoweredFlrCids.push(cid);
            });
            Array.from(lwcapsC.keys()).sort((a, b) => a - b).forEach((cid) => {
              vLoweredAlwaysCapBase.push([nid, lwcapsC.get(cid)]);
              vLoweredCapCids.push(cid);
            });
          } else {
            if (minLCap < Infinity) vLiftedLateCapBase.push([nid, minLCap]);
            if (maxLFlr > -Infinity) vLiftedAlwaysFloorBase.push([nid, maxLFlr]);
            if (maxLwFloor > -Infinity) vLoweredLateFloorBase.push([nid, maxLwFloor]);
            if (minLwCap < Infinity) vLoweredAlwaysCapBase.push([nid, minLwCap]);
          }
        } else if (!hasBelowBase) {
          vAlwaysFloor.push([nid, baseHover - minOffVk]);
        } else {
          vAlwaysFloor.push([nid, belowTblLimit - minOffVk]);
        }
        pos[nid] = [sx / cnt, sy / cnt, pzN];
      }
    }

    if (step.fold_type === "miter_squash" && cache.hingeRefs.size) {
      const hold = smoothRamp(t, 0, 0.3) * (1 - smoothRamp(t, 0.5, 0.65));
      nodesList.forEach(({ isPinned, vkey }, v) => {
        if (!isPinned) return;
        const refs = cache.hingeRefs.get(vkey[0] + "," + vkey[1]);
        if (!refs) return;
        let rim = pos[v][2];
        for (const i of refs) rim = Math.max(rim, zStatBaseOf[i]);
        pos[v][2] += hold * (rim - pos[v][2]);
      });
    }
    const fpDMax = new Float64Array(fpList.length);
    const minFpDist = layerStep * 0.8;
    for (let fi = 0; fi < fpList.length; fi++) {
      let best = isCpCollapse ? minFpDist : Infinity;
      const pairs = fpList[fi].pairs;
      for (let pi = 0; pi < pairs.length; pi++) {
        const [hp1, hq1, hp2, hq2] = pairs[pi];
        const targetD = Math.abs(((1.0 - rankMix) * (hp1 * preScale) + rankMix * hq1) - ((1.0 - rankMix) * (hp2 * preScale) + rankMix * hq2)) * layerStep;
        const dReq = minFpDist > targetD ? minFpDist : targetD;
        if (isCpCollapse) {
          if (dReq > best) best = dReq;
        } else {
          if (dReq < best) best = dReq;
        }
      }
      fpDMax[fi] = best;
    }

    const mmStride = Math.max(1, numNodes);
    const mmMap = new Map();
    for (let mi = 0; mi < mmCornerRaw.length; mi++) {
      const [vk1, vk2, m1, m2, dh] = mmCornerRaw[mi];
      const req = dh * MC_MOV_MOV_Z_SEP_FRAC * layerStep - (
        (zStatBaseOf[m2] - zVkMean[vk2]) - (zStatBaseOf[m1] - zVkMean[vk1])
      );
      const pk = vk1 * mmStride + vk2;
      const prev = mmMap.get(pk);
      if (prev === undefined || req > prev[2]) {
        mmMap.set(pk, [vk1, vk2, req]);
      }
    }
    const mmList = Array.from(mmMap.values()).sort((a, b) => (a[0] - b[0]) || (a[1] - b[1]));

    let xyAlignW = 0.0;
    if (stagedStrip) {
      const uXy = Math.min(1.0, Math.max(0.0, (t - 0.5) / (MC_POCKET_CAP_T_END - 0.5)));
      xyAlignW = MC_MOV_MOV_XY_STIFFNESS * uXy * uXy * (3.0 - 2.0 * uXy);
    } else if (isCpCollapse && !corridorMiter && !mcLiftedSet.size && !mcLoweredSet.size) {
      const uXy = Math.min(1.0, Math.max(0.0, (t - 0.52) / (MC_POCKET_CAP_T_END - 0.52)));
      xyAlignW = MC_MOV_MOV_XY_STIFFNESS * uXy * uXy * (3.0 - 2.0 * uXy);
    } else if (corridorMiter) {
      xyAlignW = MC_MOV_MOV_XY_STIFFNESS * lateWeight;
    } else if (t > MC_MOV_MOV_XY_T_START) {
      const uXy = Math.min(1.0, (t - MC_MOV_MOV_XY_T_START) / (1.0 - MC_MOV_MOV_XY_T_START));
      xyAlignW = MC_MOV_MOV_XY_STIFFNESS * uXy * uXy * (3.0 - 2.0 * uXy);
    }

    let cpLiftDzCompFn = null;
    let cpLowDzCompFn = null;
    let cpStatProjFn = null;
    if (isCpCollapse) {
      const statTris = [];
      const statGrid = new Map();
      const compTrisLift = new Map();
      const compTrisLow = new Map();
      for (let tid = 0; tid < numTris; tid++) {
        if (movingSet.has(tid)) continue;
        const zb = zStatBaseOf[tid];
        let ptsS;
        let isPkt = 0;
        if (mcLiftedSet.has(tid)) {
          const cid = cpLiftComp.get(tid);
          ptsS = vPreAll[tid].map(([px0, py0]) => cpRigidPt(cid, true, px0, py0, zb));
          isPkt = 1;
          if (cpLiftHinges[cid] === null) {
            let lst = compTrisLift.get(cid);
            if (!lst) { lst = []; compTrisLift.set(cid, lst); }
            lst.push({
              t2: [[ptsS[0][0], ptsS[0][1]], [ptsS[1][0], ptsS[1][1]], [ptsS[2][0], ptsS[2][1]]],
              dzv: [ptsS[0][2] - zb, ptsS[1][2] - zb, ptsS[2][2] - zb],
            });
          }
        } else if (mcLoweredSet.has(tid)) {
          const cid = cpLowComp.get(tid);
          ptsS = vPreAll[tid].map(([px0, py0]) => cpRigidPt(cid, false, px0, py0, zb));
          isPkt = -1;
          if (cpLowHinges[cid] === null) {
            let lst = compTrisLow.get(cid);
            if (!lst) { lst = []; compTrisLow.set(cid, lst); }
            lst.push({
              t2: [[ptsS[0][0], ptsS[0][1]], [ptsS[1][0], ptsS[1][1]], [ptsS[2][0], ptsS[2][1]]],
              dzv: [zb - ptsS[0][2], zb - ptsS[1][2], zb - ptsS[2][2]],
            });
          }
        } else {
          ptsS = vPreAll[tid].map(([px0, py0]) => [px0, py0, zb]);
          isPkt = 0;
        }
        const bx0 = Math.min(ptsS[0][0], ptsS[1][0], ptsS[2][0]);
        const bx1 = Math.max(ptsS[0][0], ptsS[1][0], ptsS[2][0]);
        const by0 = Math.min(ptsS[0][1], ptsS[1][1], ptsS[2][1]);
        const by1 = Math.max(ptsS[0][1], ptsS[1][1], ptsS[2][1]);
        const idxS = statTris.length;
        statTris.push({
          sid: tid,
          szp: zPostFn(postState[tid]),
          isPkt,
          bx0,
          bx1,
          by0,
          by1,
          s2: [[ptsS[0][0], ptsS[0][1]], [ptsS[1][0], ptsS[1][1]], [ptsS[2][0], ptsS[2][1]]],
          szv: [ptsS[0][2], ptsS[1][2], ptsS[2][2]],
        });
        const gxMin = Math.floor(bx0), gxMax = Math.floor(bx1);
        const gyMin = Math.floor(by0), gyMax = Math.floor(by1);
        for (let gxI = gxMin; gxI <= gxMax; gxI++) {
          for (let gyI = gyMin; gyI <= gyMax; gyI++) {
            const gk = `${gxI},${gyI}`;
            let cell = statGrid.get(gk);
            if (!cell) { cell = []; statGrid.set(gk, cell); }
            cell.push(idxS);
          }
        }
      }

      cpLiftDzCompFn = (cid, px, py) => {
        if (cpLiftHinges[cid] !== null) return cpLiftDzComp(cid, px, py);
        const ctris = compTrisLift.get(cid);
        if (!ctris || ctris.length === 0) return cpLiftDzComp(cid, px, py);
        let bestD2 = Infinity;
        let bestDz = 0.0;
        for (let i = 0; i < ctris.length; i++) {
          const { t2, dzv } = ctris[i];
          const [d2, [l0, l1, l2]] = closestPtTri2dJS(px, py, t2);
          if (d2 < bestD2) {
            bestD2 = d2;
            bestDz = l0 * dzv[0] + l1 * dzv[1] + l2 * dzv[2];
            if (d2 === 0.0) break;
          }
        }
        return bestDz > 0.0 ? bestDz : 0.0;
      };

      cpLowDzCompFn = (cid, px, py) => {
        if (cpLowHinges[cid] !== null) return cpLowDzComp(cid, px, py);
        const ctris = compTrisLow.get(cid);
        if (!ctris || ctris.length === 0) return cpLowDzComp(cid, px, py);
        let bestD2 = Infinity;
        let bestDz = 0.0;
        for (let i = 0; i < ctris.length; i++) {
          const { t2, dzv } = ctris[i];
          const [d2, [l0, l1, l2]] = closestPtTri2dJS(px, py, t2);
          if (d2 < bestD2) {
            bestD2 = d2;
            bestDz = l0 * dzv[0] + l1 * dzv[1] + l2 * dzv[2];
            if (d2 === 0.0) break;
          }
        }
        return bestDz > 0.0 ? bestDz : 0.0;
      };

      const movTriVks = movingIds.map((m) => {
        const vk0 = nodeIdOf[m * 3];
        const vk1 = nodeIdOf[m * 3 + 1];
        const vk2 = nodeIdOf[m * 3 + 2];
        return {
          m,
          mvks: [vk0, vk1, vk2],
          mzp: zPostFn(postState[m]),
          moffs: [cornerZOff(m, vk0), cornerZOff(m, vk1), cornerZOff(m, vk2)],
        };
      });
      const reqFloor = new Float64Array(numNodes);
      const reqCap = new Float64Array(numNodes);
      const hardCapSnap = new Float64Array(numNodes);
      const hardFlrSnap = new Float64Array(numNodes);
      const softFloor = new Float64Array(numNodes);
      const softCap = new Float64Array(numNodes);

      cpStatProjFn = (wProj) => {
        if (statTris.length === 0) return 0.0;
        let maxPen = 0.0;
        reqFloor.fill(-Infinity);
        reqCap.fill(Infinity);
        softFloor.fill(-Infinity);
        softCap.fill(Infinity);
        const padS = wProj > 0.5 ? MC_CP_STAT_PKT_SKIRT : 0.0;
        const padS2 = padS * padS;
        const bbPad = padS > 1e-6 ? padS : 1e-6;
        const ovPairs = [];
        for (let mi = 0; mi < movTriVks.length; mi++) {
          const { m, mvks, mzp, moffs } = movTriVks[mi];
          const vk0 = mvks[0], vk1 = mvks[1], vk2 = mvks[2];
          const p0 = pos[vk0], p1 = pos[vk1], p2 = pos[vk2];
          const mfree0 = !nodePinned[vk0];
          const mfree1 = !nodePinned[vk1];
          const mfree2 = !nodePinned[vk2];
          if (!(mfree0 || mfree1 || mfree2)) continue;
          const mfree = [mfree0, mfree1, mfree2];
          const mx0 = Math.min(p0[0], p1[0], p2[0]);
          const mx1 = Math.max(p0[0], p1[0], p2[0]);
          const my0 = Math.min(p0[1], p1[1], p2[1]);
          const my1 = Math.max(p0[1], p1[1], p2[1]);
          const m2 = [[p0[0], p0[1]], [p1[0], p1[1]], [p2[0], p2[1]]];
          const seenS = new Set();
          const gxMin = Math.floor(mx0 - padS), gxMax = Math.floor(mx1 + padS);
          const gyMin = Math.floor(my0 - padS), gyMax = Math.floor(my1 + padS);
          for (let gxI = gxMin; gxI <= gxMax; gxI++) {
            for (let gyI = gyMin; gyI <= gyMax; gyI++) {
              const cell = statGrid.get(`${gxI},${gyI}`);
              if (!cell) continue;
              for (let cIdx = 0; cIdx < cell.length; cIdx++) {
                const idxS = cell[cIdx];
                if (seenS.has(idxS)) continue;
                seenS.add(idxS);
                const { sid, szp, isPkt, bx0, bx1, by0, by1, s2: s2T, szv } = statTris[idxS];
                if (szp === mzp) continue;
                if (mx1 < bx0 - bbPad || mx0 > bx1 + bbPad || my1 < by0 - bbPad || my0 > by1 + bbPad) continue;
                const needAbove = mzp > szp;
                const zsPair = zSepPair(m, sid);
                const isOv = !(mx1 < bx0 - 1e-6 || mx0 > bx1 + 1e-6 || my1 < by0 - 1e-6 || my0 > by1 + 1e-6);
                if (isOv) {
                  ovPairs.push({ m, mvks, mfree, m2, moffs, needAbove, zsPair, s2T, szv });
                }
                const wantSkirt = padS > 0.0 && ((isPkt < 0 && needAbove) || (isPkt > 0 && !needAbove));
                for (let ci = 0; ci < 3; ci++) {
                  if (!mfree[ci]) continue;
                  const b = isOv ? ptInTriBary2dJS(m2[ci][0], m2[ci][1], s2T, 1e-6) : null;
                  if (b === null) {
                    if (wantSkirt) {
                      const pxC = m2[ci][0], pyC = m2[ci][1];
                      if (pxC >= bx0 - padS && pxC <= bx1 + padS && pyC >= by0 - padS && pyC <= by1 + padS) {
                        const [d2E, [l0E, l1E, l2E]] = closestPtTri2dJS(pxC, pyC, s2T);
                        if (d2E > 0.0 && d2E < padS2) {
                          const dE = Math.sqrt(d2E);
                          const zsE = l0E * szv[0] + l1E * szv[1] + l2E * szv[2];
                          if (needAbove) {
                            const tv = zsE + zsPair - MC_CP_STAT_PKT_SLOPE * dE - moffs[ci];
                            if (tv > softFloor[mvks[ci]]) softFloor[mvks[ci]] = tv;
                          } else {
                            const tv = zsE - zsPair + MC_CP_STAT_PKT_SLOPE * dE - moffs[ci];
                            if (tv < softCap[mvks[ci]]) softCap[mvks[ci]] = tv;
                          }
                        }
                      }
                    }
                    continue;
                  }
                  const zs = b[0] * szv[0] + b[1] * szv[1] + b[2] * szv[2];
                  const zmC = pos[mvks[ci]][2] + moffs[ci];
                  const penC = needAbove ? (zs - zmC) : (zmC - zs);
                  if (penC > maxPen) maxPen = penC;
                  if (needAbove) {
                    const tv = zs + zsPair - moffs[ci];
                    if (tv > reqFloor[mvks[ci]]) reqFloor[mvks[ci]] = tv;
                  } else {
                    const tv = zs - zsPair - moffs[ci];
                    if (tv < reqCap[mvks[ci]]) reqCap[mvks[ci]] = tv;
                  }
                }
              }
            }
          }
        }

        hardCapSnap.set(reqCap);
        hardFlrSnap.set(reqFloor);

        for (let oi = 0; oi < ovPairs.length; oi++) {
          const { mvks, mfree, m2, moffs, needAbove, zsPair, s2T, szv } = ovPairs[oi];
          const vk0 = mvks[0], vk1 = mvks[1], vk2 = mvks[2];
          const p0 = pos[vk0], p1 = pos[vk1], p2 = pos[vk2];
          const o0 = moffs[0], o1 = moffs[1], o2 = moffs[2];
          const cm0 = needAbove
            ? (mfree[0] && (hardCapSnap[vk0] === Infinity || p0[2] < hardCapSnap[vk0] - 1e-4))
            : (mfree[0] && (hardFlrSnap[vk0] === -Infinity || p0[2] > hardFlrSnap[vk0] + 1e-4));
          const cm1 = needAbove
            ? (mfree[1] && (hardCapSnap[vk1] === Infinity || p1[2] < hardCapSnap[vk1] - 1e-4))
            : (mfree[1] && (hardFlrSnap[vk1] === -Infinity || p1[2] > hardFlrSnap[vk1] + 1e-4));
          const cm2 = needAbove
            ? (mfree[2] && (hardCapSnap[vk2] === Infinity || p2[2] < hardCapSnap[vk2] - 1e-4))
            : (mfree[2] && (hardFlrSnap[vk2] === -Infinity || p2[2] > hardFlrSnap[vk2] + 1e-4));
          const cm = [cm0, cm1, cm2];
          for (let sj = 0; sj < 3; sj++) {
            const b = ptInTriBary2dJS(s2T[sj][0], s2T[sj][1], m2, 1e-6);
            if (b === null) continue;
            let w0 = cm0 && b[0] > 0.0 ? b[0] : 0.0;
            let w1 = cm1 && b[1] > 0.0 ? b[1] : 0.0;
            let w2 = cm2 && b[2] > 0.0 ? b[2] : 0.0;
            let freeB = w0 + w1 + w2;
            if (freeB < 0.05) {
              w0 = mfree[0] && b[0] > 0.0 ? b[0] : 0.0;
              w1 = mfree[1] && b[1] > 0.0 ? b[1] : 0.0;
              w2 = mfree[2] && b[2] > 0.0 ? b[2] : 0.0;
              freeB = w0 + w1 + w2;
              if (freeB < 0.05) continue;
            }
            const zs = szv[sj];
            const zm = b[0] * (p0[2] + o0) + b[1] * (p1[2] + o1) + b[2] * (p2[2] + o2);
            const penS = needAbove ? (zs - zm) : (zm - zs);
            if (penS > maxPen) maxPen = penS;
            const reqS = zsPair * freeB;
            const err = needAbove ? ((zs + reqS) - zm) : ((zs - reqS) - zm);
            if ((needAbove && err > 1e-12) || (!needAbove && err < -1e-12)) {
              const wsumEff = Math.max(w0 * w0 + w1 * w1 + w2 * w2, 0.04);
              if (w0 > 0.0) {
                const tval = pos[vk0][2] + err * (w0 / wsumEff);
                if (needAbove) { if (tval > reqFloor[vk0]) reqFloor[vk0] = tval; }
                else if (tval < reqCap[vk0]) reqCap[vk0] = tval;
              }
              if (w1 > 0.0) {
                const tval = pos[vk1][2] + err * (w1 / wsumEff);
                if (needAbove) { if (tval > reqFloor[vk1]) reqFloor[vk1] = tval; }
                else if (tval < reqCap[vk1]) reqCap[vk1] = tval;
              }
              if (w2 > 0.0) {
                const tval = pos[vk2][2] + err * (w2 / wsumEff);
                if (needAbove) { if (tval > reqFloor[vk2]) reqFloor[vk2] = tval; }
                else if (tval < reqCap[vk2]) reqCap[vk2] = tval;
              }
            }
          }
          for (let ei = 0; ei < 3; ei++) {
            const ia = ei, ib = (ei + 1) % 3;
            if (!(mfree[ia] || mfree[ib])) continue;
            for (let ej = 0; ej < 3; ej++) {
              const ja = ej, jb = (ej + 1) % 3;
              const uv = segSegIntersect2dJS(m2[ia], m2[ib], s2T[ja], s2T[jb]);
              if (uv === null) continue;
              const u = uv[0], v = uv[1];
              let wa = cm[ia] ? (1.0 - u) : 0.0;
              let wb = cm[ib] ? u : 0.0;
              let freeW = wa + wb;
              if (freeW < 0.05) {
                wa = mfree[ia] ? (1.0 - u) : 0.0;
                wb = mfree[ib] ? u : 0.0;
                freeW = wa + wb;
                if (freeW < 0.05) continue;
              }
              const zs = (1.0 - v) * szv[ja] + v * szv[jb];
              const zm = (1.0 - u) * (pos[mvks[ia]][2] + moffs[ia]) + u * (pos[mvks[ib]][2] + moffs[ib]);
              const penE = needAbove ? (zs - zm) : (zm - zs);
              if (penE > maxPen) maxPen = penE;
              const reqS = zsPair * freeW;
              const err = needAbove ? ((zs + reqS) - zm) : ((zs - reqS) - zm);
              if ((needAbove && err > 1e-12) || (!needAbove && err < -1e-12)) {
                const wsumEff = Math.max(wa * wa + wb * wb, 0.04);
                if (wa > 0.0) {
                  const tval = pos[mvks[ia]][2] + err * (wa / wsumEff);
                  if (needAbove) { if (tval > reqFloor[mvks[ia]]) reqFloor[mvks[ia]] = tval; }
                  else if (tval < reqCap[mvks[ia]]) reqCap[mvks[ia]] = tval;
                }
                if (wb > 0.0) {
                  const tval = pos[mvks[ib]][2] + err * (wb / wsumEff);
                  if (needAbove) { if (tval > reqFloor[mvks[ib]]) reqFloor[mvks[ib]] = tval; }
                  else if (tval < reqCap[mvks[ib]]) reqCap[mvks[ib]] = tval;
                }
              }
            }
          }
        }
        let maxCorr = 0.0;
        for (let nid = 0; nid < numNodes; nid++) {
          const hardFlr = reqFloor[nid];
          const hardCap = reqCap[nid];
          const hasHardFlr = hardFlr > -Infinity;
          const hasHardCap = hardCap < Infinity;
          let flr = hardFlr;
          let cap = hardCap;
          let sFlr = softFloor[nid];
          let sCap = softCap[nid];
          if (sFlr > -Infinity) {
            if (hasHardCap && sFlr > hardCap) sFlr = hardCap;
            if (sFlr > flr) flr = sFlr;
          }
          if (sCap < Infinity) {
            if (hasHardFlr && sCap < hardFlr) sCap = hardFlr;
            if (sCap < cap) cap = sCap;
          }
          const l1Flr = hardFlrSnap[nid];
          const l1Cap = hardCapSnap[nid];
          if (l1Flr > -Infinity && l1Cap < Infinity && l1Flr > l1Cap) {
            flr = l1Flr;
            cap = l1Cap;
          }
          const hasFlr = flr > -Infinity;
          const hasCap = cap < Infinity;
          if (!hasFlr && !hasCap) continue;
          const cur = pos[nid][2];
          let newZ;
          if (hasFlr && hasCap && flr > cap) {
            newZ = cur + wProj * (0.5 * (flr + cap) - cur);
          } else {
            newZ = cur;
            if (hasFlr && newZ < flr) newZ = newZ + wProj * (flr - newZ);
            if (hasCap && newZ > cap) newZ = newZ + wProj * (cap - newZ);
          }
          const dzC = Math.abs(newZ - cur);
          if (dzC > maxCorr) maxCorr = dzC;
          pos[nid][2] = newZ;
        }
        return maxCorr <= MC_CP_POST_GS_STAT_DELTA_TOL ? 0.0 : maxPen;
      };
    }

    const hasAnyPocket = hasBelowBase || pocketContact;
    // Release early only for lowered pockets that impose a landing floor.
    let panelWeight = 1;
    if (!isCpCollapse) {
      const start = mcLoweredSet.size ? MC_POCKET_CAP_T_START : MC_PANEL_RELEASE_START;
      const u = Math.max(0, (t - start) / (1 - start));
      panelWeight = 1 - u * u * (3 - 2 * u);
    }
    const stripOrder = [];
    let packetFn = null;
    if (stagedStrip) {
      const paths = new Map();
      nodesList.forEach((node, nid) => {
        const { tid, k } = node.entries[0];
        const path = [...preState[tid].verts_2x[k], ...postState[tid].verts_2x[k]].join(",");
        if (!paths.has(path)) paths.set(path, []);
        paths.get(path).push(nid);
      });
      const groups = [];
      for (const nodes of paths.values()) {
        if (nodes.length < 2) continue;
        const anchors = nodes.filter(v => nodePinned[v]);
        const free = nodes.filter(v => !nodePinned[v]);
        const sides = nodes.map(v => new Set(nodesList[v].entries.map(e => passSide[e.tid])));
        const common = [-1, 1].filter(side => sides.every(set => set.has(side)));
        const side = common.length === 1 ? common[0] : 0;
        const refs = anchors.length ? anchors : nodes;
        groups.push({ side, shareZ: common.length > 0, refs, nodes, free });
        if (common.length && free.length) {
          const byTri = new Map();
          for (const v of nodes) for (const { tid } of nodesList[v].entries) byTri.set(tid, v);
          const mixed = nodes.filter((v, i) => sides[i].size > 1);
          const seam = !anchors.length && mixed.length ? mixed : refs;
          for (const [i, v] of byTri) {
            const j = partners.get(i), w = byTri.get(j);
            if (w !== undefined && w !== v) {
              stripOrder.push({ v, w, gap: zStatBaseOf[i] - zStatBaseOf[j], seam, free });
            }
          }
        }
      }
      packetFn = (final = false) => {
        for (const { side, shareZ, refs, nodes, free } of groups) {
          const x = refs.reduce((sum, v) => sum + pos[v][0], 0) / refs.length;
          const y = refs.reduce((sum, v) => sum + pos[v][1], 0) / refs.length;
          let z = refs.reduce((sum, v) => sum + (pos[v][2] - zVkMean[v]), 0) / refs.length;
          if (final && side) {
            const outer = side < 0 ? Math.min : Math.max;
            z = outer(...nodes.map(v => pos[v][2] - zVkMean[v]));
          }
          for (const v of free) {
            pos[v][0] = x;
            pos[v][1] = y;
            if (shareZ) pos[v][2] = z + zVkMean[v];
          }
        }
      };
    }
    if (corridorMiter) {
      // Match the Python solver's shared-node constraints. Pinned nodes
      // supply reference positions and are never moved by this projection.
      const paths = new Map(), landing = new Map();
      function addNode(map, key, nid, side) {
        if (!map.has(key)) map.set(key, { side, anchors: [], free: [] });
        const group = map.get(key);
        (nodePinned[nid] ? group.anchors : group.free).push(nid);
      }
      for (let nid = 0; nid < nodesList.length; nid++) {
        const { tid, k } = nodesList[nid].entries[0];
        const side = passSide[tid];
        const end = [side, ...postState[tid].verts_2x[k]].join(",");
        addNode(paths, [end, ...preState[tid].verts_2x[k]].join(","), nid, side);
        addNode(landing, end, nid, side);
      }
      const active = ({ anchors, free }) => free.length && anchors.length + free.length > 1;
      const packets = Array.from(paths.values()).filter(active);
      // Keep the free layers on the shared edge without pulling them to a pinned endpoint.
      const fine = d.subgrid > 1;
      const targets = [], seams = [];
      for (const { anchors, free } of Array.from(landing.values()).filter(active)) {
        if (!anchors.length) {
          targets.push([free, free]);
        } else if (anchors.length > 1) {
          const count = seams.length;
          const neighbors = new Map();
          for (const v of free) {
            for (const { tid } of nodesList[v].entries) {
              for (const end of postState[tid].verts_2x) {
                const key = end.join(",");
                if (!neighbors.has(key)) neighbors.set(key, new Set());
                neighbors.get(key).add(triPosKey(postState[tid]));
              }
            }
          }
          for (const a of anchors) {
            const edges = new Set();
            for (const { tid } of nodesList[a].entries) {
              postState[tid].verts_2x.forEach((end, k) => {
                const b = nodeIdOf[tid * 3 + k];
                const cells = neighbors.get(end.join(","));
                if (!nodePinned[b] && cells && (cells.size > 1 || !cells.has(triPosKey(postState[tid])))) {
                  edges.add(b);
                }
              });
            }
            if (edges.size === 1) seams.push([a, edges.values().next().value, free]);
          }
          // Fine cells slide along the rim to avoid stretching short edges to a pin.
          if (!fine && seams.length === count) targets.push([anchors, free]);
        } else if (!fine) {
          targets.push([anchors, free]);
        }
      }
      const thickness = Math.hypot(1 - 2 * s, sinT * cpStepScale);
      // Preserve horizontal separation while packet layers exchange Z order.
      const offsets = new Array(nodesList.length);
      for (const { side, anchors, free } of packets) {
        const refs = anchors.length ? anchors : free;
        const { tid, k } = nodesList[free[0]].entries[0];
        const [x, y] = vPreAll[tid][k];
        const [ex, ey] = postState[tid].verts_2x[k];
        const dx = gxFn(ex) - x, dy = gyFn(ey) - y;
        const length = Math.hypot(dx, dy);
        const nodes = anchors.concat(free);
        const average = (v, fn) => {
          const entries = nodesList[v].entries;
          return entries.reduce((sum, e) => sum + fn(e.tid), 0) / entries.length;
        };
        const pre = nodes.map(v => average(v, i => hpFrame[i]));
        const post = nodes.map(v => average(v, i => hqEff[i]));
        const inverts = pre.some((a, i) => pre.some((b, j) =>
          Math.abs(a - b) > 1e-9 && Math.abs(post[i] - post[j]) > 1e-9 &&
          (a - b) * (post[i] - post[j]) < 0));
        const rank = v => average(v, i => cache.zPreFn(preState[i]));
        let gap = Infinity;
        for (const v of free) {
          for (const o of nodes) if (v !== o) gap = Math.min(gap, Math.abs(zVkMean[v] - zVkMean[o]));
        }
        const weight = inverts ? Math.max(0, 1 - gap / (layerStep * MC_CORRIDOR_GAP_FRAC)) : 0;
        const mid = refs.reduce((sum, v) => sum + rank(v), 0) / refs.length;
        for (const v of free) {
          const dist = side * (rank(v) - mid) * layerStep * sinT * MC_CORRIDOR_NORMAL_FRAC;
          offsets[v] = length ? [dx * dist / length, dy * dist / length, weight] : [0, 0, 0];
        }
      }
      // Keep fine-grid face centers on the landing side of their aligned rim.
      const rims = [];
      if (fine) {
        for (const i of [...movingIds].sort((a, b) => a - b)) {
          const [a, b, v] = [0, 1, 2].map(k => nodeIdOf[i * 3 + k]);
          if (!nodePinned[v]) {
            const [[x, y], [xx, yy], [cx, cy]] = postState[i].verts_2x.map(([u, w]) => [gxFn(u), gyFn(w)]);
            const sign = (xx - x) * (cy - y) > (yy - y) * (cx - x) ? 1 : -1;
            rims.push([a, b, v, sign]);
          }
        }
      }
      const duration = MC_CORRIDOR_ALIGN_END - MC_CORRIDOR_ALIGN_START;
      const start = fine ? MC_CORRIDOR_FINE_ALIGN_START : MC_CORRIDOR_ALIGN_START;
      const u = Math.max(0, Math.min(1, (t - start) / duration));
      const align = u * u * (3 - 2 * u);
      const mean = (refs, j) => refs.reduce((sum, v) => sum + pos[v][j], 0) / refs.length;
      // Let face centers clear the pocket before pulling them to a hinge.
      const centers = new Set(movingIds.map(i => nodeIdOf[i * 3 + 2]));
      const centerU = Math.max(0, Math.min(1, (t - MC_CORRIDOR_ALIGN_END) / duration));
      const centerAlign = centerU * centerU * (3 - 2 * centerU);
      // Hand off to packet constraints before the layers invert and land.
      // On fine grids seed free vertices before rim alignment can trap a center.
      const span = MC_CORRIDOR_FINE_SEED_END - MC_CORRIDOR_FINE_SEED_START;
      const seedU = Math.max(0, Math.min(1, (t - MC_CORRIDOR_FINE_SEED_START) / span));
      panelWeight = 1 - seedU * seedU * (3 - 2 * seedU);
      if (fine) {
        const seed = MC_CORRIDOR_FINE_SEED_FRAC * seedU * seedU * (3 - 2 * seedU);
        for (let v = 0; v < nodesList.length; v++) {
          if (nodePinned[v]) continue;
          const { tid, k } = nodesList[v].entries[0];
          const [x, y] = postState[tid].verts_2x[k];
          pos[v][0] += seed * (gxFn(x) - pos[v][0]);
          pos[v][1] += seed * (gyFn(y) - pos[v][1]);
        }
      }
      packetFn = () => {
        const shifts = [];
        for (const { side, anchors, free } of packets) {
          const refs = anchors.length ? anchors : free;
          const x = mean(refs, 0), y = mean(refs, 1);
          const base = refs.reduce((sum, v) => sum + zVkMean[v], 0) / refs.length;
          let z;
          if (anchors.length) {
            z = mean(anchors, 2);
          } else {
            const outer = side < 0 ? Math.min : Math.max;
            z = side < 0 ? Infinity : -Infinity;
            for (const v of free) z = outer(z, pos[v][2] - (zVkMean[v] - base) * thickness);
          }
          // A shared hard floor or cap can erase the nominal Z gap.
          let gap = Infinity;
          const nodes = anchors.concat(free);
          for (const v of free) {
            for (const o of nodes) if (v !== o) gap = Math.min(gap, Math.abs(pos[v][2] - pos[o][2]));
          }
          for (const v of free) {
            const weight = Math.max(offsets[v][2], 1 - gap / (layerStep * MC_CORRIDOR_CLAMP_FRAC));
            if (weight > 0) shifts.push([v, weight * offsets[v][0], weight * offsets[v][1]]);
            pos[v][0] = x;
            pos[v][1] = y;
            pos[v][2] = z + (zVkMean[v] - base) * thickness;
          }
        }
        if (align) {
          for (const [refs, free] of targets) {
            const pull = refs !== free && centers.has(refs[0]) ? centerAlign : align;
            for (let j = 0; j < 2; j++) {
              const dest = mean(refs, j);
              for (const v of free) pos[v][j] += pull * (dest - pos[v][j]);
            }
          }
          const seamWeight = Math.min(1, MC_CORRIDOR_SEAM_ACCEL * align);
          for (const [a, b, free] of seams) {
            const [x, y] = pos[a];
            const dx = pos[b][0] - x, dy = pos[b][1] - y;
            const lengthSq = dx * dx + dy * dy;
            if (lengthSq < MC_CORRIDOR_MIN_LENGTH_SQ) continue;
            for (const v of free) {
              const [px, py] = pos[v];
              const along = ((px - x) * dx + (py - y) * dy) / lengthSq;
              pos[v][0] += seamWeight * (x + along * dx - px);
              pos[v][1] += seamWeight * (y + along * dy - py);
            }
          }
          for (const [a, b, v, sign] of rims) {
            const [x, y] = pos[a];
            const dx = pos[b][0] - x, dy = pos[b][1] - y;
            const lengthSq = dx * dx + dy * dy;
            if (lengthSq < MC_CORRIDOR_MIN_LENGTH_SQ) continue;
            const cross = dx * (pos[v][1] - y) - dy * (pos[v][0] - x);
            if (sign * cross < 0) {
              pos[v][0] += align * cross * dy / lengthSq;
              pos[v][1] -= align * cross * dx / lengthSq;
            }
          }
        }
        for (const [v, dx, dy] of shifts) {
          pos[v][0] += dx;
          pos[v][1] += dy;
        }
      };
    }

    // Hand off to the late strain pass before Z bounds start rotating faces.
    const repairFade = Math.min(1, Math.max(0, (t - 0.5) / (MC_POCKET_CAP_T_START - 0.5)));
    // Align near landing, after the pocket clamps have almost settled.
    const seamWeight = smoothRamp(lateWeight, 0.85, 1);
    const rays = new Map();
    if (seamWeight && (step.fold_type === "swivel" || step.fold_type === "waterbomb")) {
      for (const i of movingIds) {
        const verts = postState[i].verts_2x;
        for (let k = 0; k < 3; k++) {
          const a = nodeIdOf[i * 3 + k];
          if (!nodePinned[a]) continue;
          for (let j = 0; j < 3; j++) {
            if (j === k) continue;
            const key = verts[k].join(",") + ":" + verts[j].join(",");
            if (!rays.has(key)) rays.set(key, new Map());
            rays.get(key).set(nodeIdOf[i * 3 + j], a);
          }
        }
      }
    }
    const activePanels = !isCpCollapse && panels.length > 0 && panelWeight > 0;
    // Remove the full layer height and any pin lift during the rigid fit.
    const sheetWeight = hasBelowBase ? 1 - smoothRamp(t, 0.45, MC_POCKET_CAP_T_START) : 1;
    const sheetOffsets = activePanels && sheetWeight && nodePinned.some(Boolean)
      ? zVkMean.map((z, v) => nodePinned[v] ? pos[v][2] : z) : null;
    const mechanism = cache.mechanism;
    const analytic = stagedStrip || ["swivel", "waterbomb", "miter_squash", "twist"].includes(step.fold_type);
    // Analytic chords replace every free vertex and reset every pin.
    if (!mechanism || !analytic) {
      relaxMcVerticesPbdJS(pos, nodePinned, edgeList, fpList, fpDMax, {
        sheetOffsets,
        sheetWeight,
        panels,
        rigidFaces: cache.rigidFaces,
        seamWeight,
        landingRays: [...rays.values()].filter(ray => ray.size > 1).map(ray => [...ray]),
        panelOffsets: activePanels || stagedStrip ? zVkMean.map(z => layerOffW * z) : null,
        panelWeight,
        pocketContact,
        panelRepairWeight: panelWeight * (1 - repairFade * repairFade * (3 - 2 * repairFade)),
        panelPasses: isCpCollapse ? 1 : MC_PANEL_PASSES,
        iterations: hasAnyPocket ? MC_POCKET_PBD_ITERATIONS : (activePanels ? MC_PANEL_ITERATIONS : MC_PBD_ITERATIONS),
        fpStiffness: (!isCpCollapse && hasAnyPocket) ? MC_POCKET_FP_STIFFNESS : MC_FOLD_PAIR_STIFFNESS,
        enforceFpXy: !isCpCollapse && hasZInfo,
        vAlwaysFloor,
        vAlwaysCap,
        vLateFloor,
        vLateCap,
        vLiftedLateCapBase,
        vLiftedAlwaysFloorBase,
        vLoweredLateFloorBase,
        vLoweredAlwaysCapBase,
        liftDzFn: liftDz,
        lowDzFn: lowDz,
        mmCornerPairs: mmList,
        lateWeight,
        xyAlignW,
        zGsIters: MC_MOV_MOV_Z_GS_ITERS,
        vLiftedCapCids: isCpCollapse ? vLiftedCapCids : null,
        vLiftedFlrCids: isCpCollapse ? vLiftedFlrCids : null,
        vLoweredFlrCids: isCpCollapse ? vLoweredFlrCids : null,
        vLoweredCapCids: isCpCollapse ? vLoweredCapCids : null,
        liftDzCompFn: cpLiftDzCompFn,
        lowDzCompFn: cpLowDzCompFn,
        pocketLateWeight: sinkArc ? sinkWeight : (isCpCollapse && !corridorMiter ? 1.0 : null),
        packetFn,
        stagedStrip,
        statProjFn: cpStatProjFn,
      });

      if (stagedStrip && packetFn) {
        packetFn(true);
        if (cpStatProjFn) {
          for (let i = 0; i < MC_CP_POST_GS_MAX_STAT_PASSES; i++) {
            if (cpStatProjFn(1) <= MC_CP_POST_GS_STAT_PEN_TOL) break;
          }
        }
        // Contact can invert a corner. Restore it relative to the seam,
        // using the full ranked gap because staged strips set layerOffW to 1.
        for (const { v, w, gap, seam, free } of stripOrder) {
          const actual = gap + (pos[v][2] - zVkMean[v]) - (pos[w][2] - zVkMean[w]);
          if (actual * gap <= 0) {
            const z = seam.reduce((sum, u) => sum + (pos[u][2] - zVkMean[u]), 0) / seam.length;
            for (const u of free) pos[u][2] = z + zVkMean[u];
          }
        }
      }
    }
    let bendReceiver = null;
    if (sinkArc) {
      // Mirror the common hinge semicircle and Z handoff in _solve_multi_crease_3d.
      const theta = Math.PI * (t + (1 - t) * sinkWeight);
      const along = (1 - Math.cos(theta)) / 2;
      const height = passSide[movingIds[0]] * Math.sin(theta) / 2;
      if (t > MC_SINK_OPEN_START && t < MC_SINK_LANDING) {
        const opening = smoothRamp(t, MC_SINK_OPEN_START, 0.5);
        const angle = t < 0.5 ? Math.PI / 2 * opening : Math.PI - theta;
        bendReceiver = sinkReceiverMap(movingIds, vPreAll, postState, gxFn, gyFn, angle, passSide[movingIds[0]], d.subgrid);
      }
      nodesList.forEach(({ entries }, nid) => {
        const { tid, k } = entries[0];
        const [x, y] = vPreAll[tid][k];
        const [ex, ey] = postState[tid].verts_2x[k];
        const dx = gxFn(ex) - x, dy = gyFn(ey) - y;
        const pt = pos[nid];
        pt[0] = x + along * dx;
        pt[1] = y + along * dy;
        pt[2] = zVkMean[nid] + height * Math.hypot(dx, dy);
      });
    }
    if (!mechanism && step.fold_type === "miter_squash" && !isCpCollapse && seamWeight) {
      // Remove transverse drift along stationary receiver edges.
      const fixedEdges = new Set();
      for (let i = 0; i < numTris; i++) {
        if (movingSet.has(i)) continue;
        const verts = postState[i].verts_2x;
        for (let k = 0; k < 3; k++) {
          const a = verts[k].join(","), b = verts[(k + 1) % 3].join(",");
          fixedEdges.add(a + ":" + b);
          fixedEdges.add(b + ":" + a);
        }
      }
      for (const i of movingIds) {
        const verts = postState[i].verts_2x;
        for (let k = 0; k < 3; k++) {
          const a = nodeIdOf[i * 3 + k];
          if (!nodePinned[a]) continue;
          for (let j = 0; j < 3; j++) {
            const b = nodeIdOf[i * 3 + j];
            if (nodePinned[b] || !fixedEdges.has(verts[k].join(",") + ":" + verts[j].join(","))) continue;
            const x = gxFn(verts[j][0]) - pos[a][0], y = gyFn(verts[j][1]) - pos[a][1];
            const dx = pos[b][0] - pos[a][0], dy = pos[b][1] - pos[a][1];
            const r = x * x + y * y;
            if (dx * x + dy * y <= 0 || r < 1e-10) continue;
            const error = (x * dy - y * dx) / r;
            const limit = Math.min(0.05, 0.005 + 0.25 * Math.max(0, 1 - (dx * x + dy * y) / r));
            const shift = seamWeight * (1 - smoothRamp(Math.abs(error), limit, limit + 0.015)) * error;
            pos[b][0] += shift * y;
            pos[b][1] -= shift * x;
          }
        }
      }
    }
    let swivelStage = 0, swivelU = 0, swivelAngle = 0, swivelReceiver = 0, swivelRise = 0, swivelSeparate = 1;
    let swivelUAx = [0, 0], swivelAngAx = [0, 0];
    let miterPlaneMeta = null;
    let miterSkin = null;
    if (mechanism) {
      const miter = step.fold_type === "miter_squash";
      const twist = step.fold_type === "twist";
      const planned = stagedStrip && step.compound_params.strip_waypoints;
      const miterStages = cache.miterStages;
      const separate = Math.max(1-smoothRamp(t, 0, swivelSides ? 0.02 : (miterStages ? 0.04 : 0.12)),
        swivelSides ? Math.max(0.008 / Math.max(layerStep * Math.max(...hqEff), 0.008), smoothRamp(t, 0.46, 0.50)) :
        stagedStrip ? smoothRamp(t, 0.46, 0.50) :
        miter ? smoothRamp(t, 0.60, 0.625) :
        twist ? smoothRamp(t, 0.62, 0.68) : smoothRamp(t, 0.84, 0.94));
      swivelSeparate = separate;
      let angle, stage;
      let miterStageIdx = 0;
      if (planned) {
        const count = planned[movingIds[0]].length + 1;
        const phase = Math.min(1, t / 0.46) * count;
        stage = Math.min(Math.floor(phase), count - 1);
        const u = phase - stage;
        swivelStage = stage;
        swivelU = u;
        // Come to rest at the change of hinge and at pocket entry.
        angle = Math.PI * (swivelSides ? u**3 * (10 + u * (-15 + 6*u)) : u);
      } else if (miterStages) {
        const intervalsM = miterStages.intervals;
        let u;
        if (t <= intervalsM[0][0]) {
          miterStageIdx = 0;
          u = 0.0;
        } else if (t >= intervalsM[intervalsM.length - 1][1]) {
          miterStageIdx = intervalsM.length - 1;
          u = 1.0;
        } else {
          miterStageIdx = intervalsM.length - 1;
          for (let idxM = 0; idxM < intervalsM.length; idxM++) {
            if (t <= intervalsM[idxM][1]) { miterStageIdx = idxM; break; }
          }
          const [t0M, t1M] = intervalsM[miterStageIdx];
          u = Math.max(0.0, Math.min(1.0, (t - t0M) / (t1M - t0M)));
        }
        angle = Math.PI * (u**3 * (10 + u * (-15 + 6*u)));
      } else {
        const landing = stagedStrip ? 0.46 : miter || twist ? 0.60 : 0.85;
        angle = Math.PI * smoothRamp(t, 0, landing);
      }
      swivelAngle = angle;
      const along = (1 - Math.cos(angle)) / 2;
      const height = (stagedStrip ? -1 : 1) * Math.sin(angle) / 2;
      swivelUAx = [swivelU, swivelU];
      swivelAngAx = [angle, angle];
      let swivelAlongAx = [along, along];
      let swivelHeightAx = [height, height];
      if (swivelSides && swivelStage === 1 && swivelInnerAx >= 0) {
        const uIn = Math.max(0.0, Math.min(1.0, (swivelU - 0.20) / 0.40));
        const uOut = Math.max(0.0, Math.min(1.0, (swivelU - 0.20) / 0.80));
        const aIn = Math.PI * (uIn**3 * (10 + uIn * (-15 + 6 * uIn)));
        const aOut = Math.PI * (uOut**3 * (10 + uOut * (-15 + 6 * uOut)));
        if (swivelInnerAx === 0) {
          swivelUAx = [uIn, uOut];
          swivelAngAx = [aIn, aOut];
        } else {
          swivelUAx = [uOut, uIn];
          swivelAngAx = [aOut, aIn];
        }
        swivelAlongAx = [(1 - Math.cos(swivelAngAx[0])) / 2, (1 - Math.cos(swivelAngAx[1])) / 2];
        swivelHeightAx = [-Math.sin(swivelAngAx[0]) / 2, -Math.sin(swivelAngAx[1]) / 2];
      }
      const settle = smoothRamp(t, 0.6, 0.85);
      // Break the symmetry at vertical on deep miters before the rigid fit.
      const deepMiter = miter && movingIds.some(i => preState[i].verts_2x.some(([x,y], k) => {
        const [a,b] = postState[i].verts_2x[k];
        return Math.hypot(a-x,b-y) > (d.subgrid || 1) * Math.min(gw,gh);
      }));
      const msCurV = miterStages ? miterStages.stages[miterStageIdx][0] : null;
      const msNxtV = miterStages ? miterStages.stages[miterStageIdx][1] : null;
      const delta = mechanism.nodes.map((v, j) => {
        const [x, y] = mechanism.rest[j];
        const {tid, k} = nodesList[v].entries[0];
        let [a, b] = postState[tid].verts_2x[k];
        if (miterStages) {
          const [su, sw] = msCurV.get(tid)[k];
          const [eu, ew] = msNxtV.get(tid)[k];
          const sx = gxFn(su), sy = gyFn(sw);
          const dx = gxFn(eu) - sx, dy = gyFn(ew) - sy;
          return [sx - x + dx * along, sy - y + dy * along, Math.hypot(dx, dy) * height];
        }
        if (analytic) {
          let sx = x, sy = y;
          if (planned) {
            const points = planned[tid];
            if (stage) {
              const [u, w] = points[stage - 1][k];
              sx = gxFn(u);
              sy = gyFn(w);
            }
            if (stage < points.length) [a, b] = points[stage][k];
          }
          const dx = gxFn(a)-sx, dy = gyFn(b)-sy;
          let curAlong = along, curHeight = height;
          if (swivelSides && stage && swivelInnerAx >= 0) {
            const axV = Number(dx === 0);
            curAlong = swivelAlongAx[axV];
            curHeight = swivelHeightAx[axV];
          }
          let dz = (twist ? dx : Math.hypot(dx, dy)) * curHeight;
          if (deepMiter) dz = Math.abs((undersideView ? -dx : dx) + dy) * curHeight;
          if (swivelSides) {
            if (stage) dz *= (undersideView ? -1 : 1) * -swivelSides[Number(dx === 0)];
            else if (swivelS0View.has(v)) dz *= -swivelS0View.get(v);
            else dz *= (undersideView ? -1 : 1);
          }
          return [sx-x + dx * curAlong, sy-y + dy * curAlong, dz];
        }
        const [px, py, pz] = pos[v];
        return [px + settle*(gxFn(a) - px) - x, py + settle*(gyFn(b) - py) - y,
                (1 - settle)*(pz - zVkMean[v])];
      });
      const side = stagedStrip ? -1 : Number(miter || ["swivel", "waterbomb"].includes(step.fold_type));
      let joined = false;
      if (miter) {
        const path = i => triPosKey(preState[i]) + ":" + triPosKey(postState[i]);
        const upper = new Set(movingIds.filter(i => passSide[i] > 0).map(path));
        joined = movingIds.some(i => passSide[i] < 0 && upper.has(path(i)));
      }
      const shifts = (planned || miterStages) ? delta : fitPanelMotion(mechanism, delta, side, analytic && !stagedStrip);
      let top = baseHover;
      if (miter) zStatBaseOf.forEach((z, i) => { if (!movingSet.has(i)) top = Math.max(top, z); });
      // Keep joined hinges within the adjacent layers as the stack opens.
      if (hasBelowBase) top = Math.min(top, baseHover + (2 + 3*smoothRamp(t, 0.5, 0.56))*layerStep);
      const maxChord = 4 * d.subgrid * MC_BELOW_LIFT_MAX_FRAC * Math.max(gw, gh);
      const sumPs = movingIds.reduce((sum, i) => sum + passSide[i], 0);
      let movUnderStat = false;
      if (miter && joined) {
        const statMaxPostByPos = new Map();
        const movMaxPostByPos = new Map();
        for (let i = 0; i < numTris; i++) {
          const p4 = triPosKey(postState[i]);
          const zv = zPostFn(postState[i]);
          if (!movingSet.has(i)) {
            const prevMax = statMaxPostByPos.get(p4);
            if (prevMax === undefined || zv > prevMax) statMaxPostByPos.set(p4, zv);
          } else {
            const prevMax = movMaxPostByPos.get(p4);
            if (prevMax === undefined || zv > prevMax) movMaxPostByPos.set(p4, zv);
          }
        }
        let topStatCells = 0;
        let topMovCells = 0;
        for (const [p4, mMax] of movMaxPostByPos) {
          const sMax = statMaxPostByPos.get(p4);
          if (sMax !== undefined) {
            if (sMax > mMax) topStatCells++;
            else topMovCells++;
          }
        }
        if (topStatCells > topMovCells) movUnderStat = true;
      }
      const below = joined && (sumPs < 0 || movUnderStat) &&
        (deepMiter || movingIds.every(i => preState[i].verts_2x.every(([x, y], k) => {
          const [a, b] = postState[i].verts_2x[k];
          return Math.hypot(a - x, b - y) <= maxChord;
        })));
      if (joined && t <= 0.5) top = Math.min(top, baseHover + (1 + 2*rankMix)*layerStep);
      if (miter && !corridorMiter && !below) {
        const movPos4x = new Set();
        for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
          const mi = movingIds[mIdx];
          movPos4x.add(triPosKey(preState[mi]));
          movPos4x.add(triPosKey(postState[mi]));
        }
        let ovStatTop = baseHover;
        for (let i = 0; i < numTris; i++) {
          if (!movingSet.has(i) && (movPos4x.has(triPosKey(preState[i])) || movPos4x.has(triPosKey(postState[i])))) {
            if (zStatBaseOf[i] > ovStatTop) ovStatTop = zStatBaseOf[i];
          }
        }
        if (ovStatTop > top) top = ovStatTop;
      }
      const receiver = swivelSides && (
        swivelStatTid >= 0 ? zStatBaseOf[swivelStatTid] : zStatBaseOf.find((z, i) => !movingSet.has(i))
      );
      swivelReceiver = receiver || 0;
      function sheetZ(v) {
        const upper = passSide[nodesList[v].entries[0].tid] > 0;
        let level = upper || joined ? top : baseHover;
        if (below) level = baseHover;
        if (swivelSides) level = receiver;
        return level + separate * (zVkMean[v] - level);
      }
      // A packet closing entirely underneath must swing away from the
      // stationary surface, including in the reverse camera.
      const underPacket = (step.fold_type === "waterbomb" || step.fold_type === "swivel")
        && hasBelowBase && movingIds.every(i => passSide[i] < 0);
      // Fit the entire underside arc into the table clearance as one
      // projection. Clipping vertices individually would bend flat panels.
      const clearance = MC_BELOW_LIFT_MAX_FRAC * Math.max(gw, gh);
      const depthScale = underPacket || (deepMiter && hasBelowBase && (below || !joined))
        ? clearance / Math.max(clearance, ...shifts.map(p => p[2])) : 1;
      const rise = nodePinned.some(Boolean) ? 0 : Math.max(0, ...shifts.map(p => -p[2]));
      swivelRise = rise;
      nodePinned.forEach((fixed, v) => {
        if (!fixed) return;
        const {tid,k} = nodesList[v].entries[0];
        pos[v] = [...vPreAll[tid][k], sheetZ(v)];
      });
      mechanism.nodes.forEach((v, j) => {
        const [x, y] = mechanism.rest[j], [dx, dy, dz] = shifts[j];
        const direction = below || underPacket ? -1 : miter && !joined ? passSide[nodesList[v].entries[0].tid] : 1;
        pos[v] = [x + dx, y + dy, sheetZ(v) + rise + direction*dz*depthScale];
      });
      layerOffW = separate;
      if (miter && !corridorMiter) {
        miterPlaneMeta = { miterStages, miterStageIdx, joined, below, underPacket, separate };
        if (miterSortH && movingIds.length > 0) {
          const gzPre = new Float64Array(numTris);
          const gzPost = new Float64Array(numTris);
          for (let i = 0; i < numTris; i++) {
            gzPre[i] = zPreFn(preState[i]);
            gzPost[i] = zPostFn(postState[i]);
          }
          let gzCur;
          if (miterStages) {
            const stagesG = miterStages.stages;
            const intervalsG = miterStages.intervals;
            const stageDirG = miterStages.stageDir;
            const gStates = [gzPre];
            for (let sIdx = 0; sIdx < stagesG.length - 1; sIdx++) {
              const actSetG = stagesG[sIdx][2];
              const prevG = gStates[gStates.length - 1];
              const nxtG = new Float64Array(prevG);
              let maxInact = -Infinity, minInact = Infinity, hasInact = false;
              let maxAct = -Infinity, minAct = Infinity;
              for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
                const mi = movingIds[mIdx];
                if (actSetG.has(mi)) {
                  if (prevG[mi] > maxAct) maxAct = prevG[mi];
                  if (prevG[mi] < minAct) minAct = prevG[mi];
                } else {
                  hasInact = true;
                  if (prevG[mi] > maxInact) maxInact = prevG[mi];
                  if (prevG[mi] < minInact) minInact = prevG[mi];
                }
              }
              if (stageDirG > 0) {
                const baseG = hasInact ? (maxInact + 1.0) : 0.0;
                for (const mi of actSetG) nxtG[mi] = baseG + (maxAct - prevG[mi]);
              } else {
                const baseG = hasInact ? (minInact - 1.0) : 0.0;
                for (const mi of actSetG) nxtG[mi] = baseG - (prevG[mi] - minAct);
              }
              gStates.push(nxtG);
            }
            gStates.push(gzPost);
            if (t <= intervalsG[0][0]) {
              gzCur = gStates[0];
            } else if (t >= intervalsG[intervalsG.length - 1][1]) {
              gzCur = gStates[gStates.length - 1];
            } else {
              const [t0G, t1G] = intervalsG[miterStageIdx];
              const uG = Math.max(0.0, Math.min(1.0, (t - t0G) / (t1G - t0G)));
              const wG = smoothRamp(uG, 0.47, 0.53);
              const g0 = gStates[miterStageIdx];
              const g1 = gStates[miterStageIdx + 1];
              gzCur = new Float64Array(numTris);
              for (let i = 0; i < numTris; i++) gzCur[i] = (1.0 - wG) * g0[i] + wG * g1[i];
            }
          } else {
            const rG = smoothRamp(t, 0.27, 0.33);
            gzCur = new Float64Array(numTris);
            for (let i = 0; i < numTris; i++) gzCur[i] = (1.0 - rG) * gzPre[i] + rG * gzPost[i];
          }
          let mHLo = Infinity;
          let mHHi = -Infinity;
          for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
            const hv = gzCur[movingIds[mIdx]];
            if (hv < mHLo) mHLo = hv;
            if (hv > mHHi) mHHi = hv;
          }
          const miterSkinStep = Math.min(0.5 * layerStep, 0.001);
          miterSkin = new Float64Array(numTris);
          for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
            const mi = movingIds[mIdx];
            const dirI = (below || underPacket) ? -1 : (!joined ? passSide[mi] : 1);
            miterSkin[mi] = dirI >= 0
              ? (gzCur[mi] - mHLo + 1.0) * miterSkinStep
              : (gzCur[mi] - mHHi - 1.0) * miterSkinStep;
          }
        }
      }
    }
    const skin = new Map();
    if (mechanism && swivelSides) {
      // Keep every moving layer strictly on its own side of the
      // stationary receiver while preserving stack order.
      const stacks = new Map();
      for (const i of movingIds) {
        let key;
        if (swivelWaypoints) {
          if (swivelStage >= 1) {
            key = triPosKey(postState[i]);
          } else {
            const v1I = swivelWaypoints[i][0];
            const wp0Pos = `${v1I[0][0] + v1I[1][0] + v1I[2][0]},${v1I[0][1] + v1I[1][1] + v1I[2][1]}`;
            key = `${triPosKey(preState[i])}|${wp0Pos}`;
          }
        } else {
          key = partners.get(i) ?? i;
        }
        if (!stacks.has(key)) stacks.set(key, []);
        stacks.get(key).push(i);
      }
      const statHCur = (swivelHEff && swivelStatTid >= 0) ? swivelHEff[swivelStatTid] : 0;
      const statHqCur = swivelStatTid >= 0 ? hqEff[swivelStatTid] : 0;
      for (const stack of stacks.values()) {
        if (swivelHEff && swivelStatTid >= 0) {
          const belowS = [];
          const aboveS = [];
          for (const i of stack) {
            if (swivelHEff[i] < statHCur - 1e-9 || (Math.abs(swivelHEff[i] - statHCur) <= 1e-9 && hqEff[i] < statHqCur)) {
              belowS.push(i);
            } else {
              aboveS.push(i);
            }
          }
          const cmp = (a, b) => (zStatBaseOf[a] - zStatBaseOf[b]) || (hqEff[a] - hqEff[b]) || (a - b);
          belowS.sort(cmp);
          aboveS.sort(cmp);
          belowS.forEach((i, rank) => skin.set(i, 0.001 + 0.0005 * (belowS.length - 1 - rank)));
          aboveS.forEach((i, rank) => skin.set(i, -(0.001 + 0.0005 * rank)));
        } else {
          stack.sort((a,b) => zStatBaseOf[a] - zStatBaseOf[b]);
          stack.forEach((i, rank) => skin.set(i, 0.001 * ((stack.length - 1) / 2 - rank)));
        }
      }
    } else if (mechanism && stagedStrip) {
      for (const [i, j] of partners) {
        const lower = zStatBaseOf[i] < zStatBaseOf[j] ? i : j;
        skin.set(lower, (skin.get(lower) ?? 0.001) + 0.001);
      }
    }
    const rawMovVerts = new Array(numTris);
    for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
      const tid = movingIds[mIdx];
      const ptsM = new Array(3);
      for (let k = 0; k < 3; k++) {
        const nid = nodeIdOf[tid * 3 + k];
        const pv = pos[nid];
        let zVal = pv[2] + cornerZOff(tid, nid);
        if (mechanism && stagedStrip) {
          zVal -= (1 - layerOffW) * (skin.get(tid) ?? 0.001);
        } else if (miterSkin) {
          zVal += (1.0 - layerOffW) * miterSkin[tid];
        }
        ptsM[k] = [pv[0], pv[1], zVal];
      }
      rawMovVerts[tid] = ptsM;
    }

    const swivelPlanes = new Map();
    if (mechanism && swivelSides && swivelCoverHinge.size && swivelStage === 1 && swivelU > 0.0 && swivelU < 1.0) {
      const activeHinges = new Set();
      for (const [tid, hingeInfo] of swivelCoverHinge) {
        const [ax, h2x, s1V, hKey] = hingeInfo;
        const uC = swivelUAx[ax];
        let phi;
        if (swivelInnerAx >= 0 && ax === 1 - swivelInnerAx) {
          if (!(swivelU > 0.0 && swivelU < 1.0)) continue;
          if (swivelU < 0.20) {
            const uOp = swivelU / 0.20;
            phi = 0.5 * Math.PI * (uOp**3 * (10 + uOp * (-15 + 6 * uOp)));
          } else if (uC < 0.5) {
            phi = 0.5 * Math.PI;
          } else {
            phi = Math.PI - swivelAngAx[ax];
          }
        } else {
          if (!(uC > 0.0 && uC < 1.0)) continue;
          const angC = swivelAngAx[ax];
          phi = uC < 0.5 ? angC : (Math.PI - angC);
        }
        const cosP = Math.cos(phi);
        const sinP = Math.sin(phi);
        activeHinges.add(hKey);
        const hG = ax === 0 ? gxFn(h2x) : gyFn(h2x);
        const ptsM = rawMovVerts[tid];
        const cAx = (ptsM[0][ax] + ptsM[1][ax] + ptsM[2][ax]) / 3.0;
        const signR = cAx >= hG ? 1.0 : -1.0;
        const zBaseTri = (ptsM[0][2] + ptsM[1][2] + ptsM[2][2]) / 3.0;
        rawMovVerts[tid] = ptsM.map(([px, py, pz]) => {
          if (ax === 0) {
            const r = px - hG;
            return [hG + r * cosP, py, pz + s1V * Math.abs(r) * sinP];
          }
          const r = py - hG;
          return [px, hG + r * cosP, pz + s1V * Math.abs(r) * sinP];
        });
        const nrm = ax === 0 ? [-signR * s1V * sinP, 0.0, cosP] : [0.0, -signR * s1V * sinP, cosP];
        swivelPlanes.set(tid, [nrm, zBaseTri]);
      }
      for (const [tid, hingeInfo] of swivelS1Hinge) {
        const [ax, h2x, s1V, hKey] = hingeInfo;
        if (!activeHinges.has(hKey)) continue;
        const uC = swivelUAx[ax];
        if (!(uC >= 0.5 && uC < 1.0)) continue;
        const phi = Math.PI - swivelAngAx[ax];
        const cosP = Math.cos(phi);
        const sinP = Math.sin(phi);
        const hG = ax === 0 ? gxFn(h2x) : gyFn(h2x);
        const v2 = postState[tid].verts_2x;
        const cAx = (v2.reduce((acc, p) => acc + (ax === 0 ? gxFn(p[0]) : gyFn(p[1])), 0)) / 3.0;
        const signR = cAx >= hG ? 1.0 : -1.0;
        const zBaseTri = swivelReceiver + swivelSeparate * (zStatBaseOf[tid] - swivelReceiver) + swivelRise - (1 - swivelSeparate) * (skin.get(tid) ?? 0.001);
        const nrm = ax === 0 ? [-signR * s1V * sinP, 0.0, cosP] : [0.0, -signR * s1V * sinP, cosP];
        swivelPlanes.set(tid, [nrm, zBaseTri]);
      }
    }

    let hasPreStack = false;
    if (isCpCollapse) {
      for (let tid = 0; tid < numTris; tid++) {
        if (hPre[tid] > 0) {
          hasPreStack = true;
          break;
        }
      }
    }
    const useMcPockets = !miterPlaneMeta;
    let zLift = 0.0;
    if (hasBelowBase || (useMcPockets && mcLoweredIds.length > 0) || hasPreStack) {
      let minZ = baseHover;
      for (let mIdx = 0; mIdx < movingIds.length; mIdx++) {
        const ptsM = rawMovVerts[movingIds[mIdx]];
        for (let k = 0; k < 3; k++) {
          if (ptsM[k][2] < minZ) minZ = ptsM[k][2];
        }
      }
      if (useMcPockets && mcLoweredIds.length > 0) {
        for (let idx = 0; idx < mcLoweredIds.length; idx++) {
          const tid = mcLoweredIds[idx];
          const zb = zStatBaseOf[tid];
          const v0 = vPreAll[tid];
          if (isCpCollapse) {
            const cid = cpLowComp.get(tid);
            for (let k = 0; k < 3; k++) {
              const zv = cpRigidPt(cid, false, v0[k][0], v0[k][1], zb)[2];
              if (zv < minZ) minZ = zv;
            }
          } else {
            for (let k = 0; k < 3; k++) {
              const zv = zb - lowDz(v0[k][0], v0[k][1]);
              if (zv < minZ) minZ = zv;
            }
          }
        }
      }
      if (minZ < baseHover) zLift = baseHover - minZ;
    }

    let miterHArr = null;
    let miterHLo = 0.0;
    let miterHHi = 0.0;
    let miterEpsScale = 0.0;
    if (miterPlaneMeta) {
      const { miterStages: mSt0, miterStageIdx: mIdx0, separate: mSep0 } = miterPlaneMeta;
      miterHArr = (mSt0 && miterHStates) ? miterHStates[mIdx0] : hpFrame;
      miterHLo = Infinity;
      miterHHi = -Infinity;
      for (let j = 0; j < numTris; j++) {
        if (miterHArr[j] < miterHLo) miterHLo = miterHArr[j];
        if (miterHArr[j] > miterHHi) miterHHi = miterHArr[j];
      }
      const hSpan = Math.max(1.0, miterHHi - miterHLo + 2.0);
      miterEpsScale = Math.min(1e-4, (0.25 * layerStep) / (2.0 * hSpan)) * (1.0 - mSep0);
    }

    const outVerts = new Array(numTris);
    const outPasses = new Int32Array(numTris);
    const outRanks = new Float64Array(numTris);
    const outNormals = new Array(numTris);
    const outPlaneOffsets = new Array(numTris);
    const outPocketSide = new Int8Array(numTris);
    const movPts = [];
    for (let tid = 0; tid < numTris; tid++) {
      const zEff = swivelHEff ? swivelHEff[tid] : (miterSortH ? miterSortH[tid] : ((1.0 - rankMix) * hpFrame[tid] + rankMix * hqEff[tid]));
      if (!movingSet.has(tid)) {
        const zStatBase = (mechanism && swivelSides)
          ? (swivelReceiver + swivelSeparate * (zStatBaseOf[tid] - swivelReceiver))
          : zStatBaseOf[tid];
        const zStat = zStatBase + zLift;
        if (hasZInfo && useMcPockets && mcLiftedSet.has(tid)) {
          outVerts[tid] = isCpCollapse
            ? vPreAll[tid].map(([px0, py0]) => cpRigidPt(cpLiftComp.get(tid), true, px0, py0, zStat))
            : vPreAll[tid].map(([px0, py0]) => [px0, py0, zStat + liftDz(px0, py0)]);
          outPasses[tid] = 4;
          outRanks[tid] = zEff;
          outNormals[tid] = null;
          outPlaneOffsets[tid] = null;
          outPocketSide[tid] = 1;
        } else if (hasZInfo && useMcPockets && mcLoweredSet.has(tid)) {
          outVerts[tid] = isCpCollapse
            ? vPreAll[tid].map(([px0, py0]) => cpRigidPt(cpLowComp.get(tid), false, px0, py0, zStat))
            : vPreAll[tid].map(([px0, py0]) => [px0, py0, zStat - lowDz(px0, py0)]);
          outPasses[tid] = -1;
          outRanks[tid] = zEff;
          outNormals[tid] = null;
          outPlaneOffsets[tid] = null;
          outPocketSide[tid] = -1;
        } else {
          outVerts[tid] = vPreAll[tid].map(([px0, py0]) => [px0, py0, zStat]);
          outPasses[tid] = 1;
          outRanks[tid] = zEff;
          outNormals[tid] = [0.0, 0.0, 1.0];
          outPlaneOffsets[tid] = zStat;
          outPocketSide[tid] = 0;
        }
      } else {
        const ptsM = rawMovVerts[tid];
        const pts = [
          [ptsM[0][0], ptsM[0][1], ptsM[0][2] + zLift],
          [ptsM[1][0], ptsM[1][1], ptsM[1][2] + zLift],
          [ptsM[2][0], ptsM[2][1], ptsM[2][2] + zLift],
        ];
        outVerts[tid] = pts;
        outPasses[tid] = (hasBelowBase && archSignByTid[tid] < 0.0) ? 0 : 2;
        outRanks[tid] = zEff;
        const swPl = swivelPlanes.get(tid);
        let pNrmM = swPl ? swPl[0] : null;
        let pOffM = swPl ? (swPl[1] + zLift) : null;
        if (!swPl && miterPlaneMeta && miterHArr) {
          const [p0, p1, p2] = pts;
          const e1x = p1[0] - p0[0], e1y = p1[1] - p0[1], e1z = p1[2] - p0[2];
          const e2x = p2[0] - p0[0], e2y = p2[1] - p0[1], e2z = p2[2] - p0[2];
          let nx = e1y * e2z - e1z * e2y;
          let ny = e1z * e2x - e1x * e2z;
          let nz = e1x * e2y - e1y * e2x;
          const nLen = Math.sqrt(nx * nx + ny * ny + nz * nz);
          if (nLen > 1e-12) {
            const { miterStages: mSt, miterStageIdx: mIdx, joined: mJoined, below: mBelow, underPacket: mUnder } = miterPlaneMeta;
            let s0, s1, s2;
            if (mSt) {
              const mv = mSt.stages[mIdx][0].get(tid);
              s0 = [gxFn(mv[0][0]), gyFn(mv[0][1])];
              s1 = [gxFn(mv[1][0]), gyFn(mv[1][1])];
              s2 = [gxFn(mv[2][0]), gyFn(mv[2][1])];
            } else {
              [s0, s1, s2] = vPreAll[tid];
            }
            const area0 = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1]);
            const ws = area0 >= 0.0 ? 1.0 : -1.0;
            nx = (ws * nx) / nLen;
            ny = (ws * ny) / nLen;
            nz = (ws * nz) / nLen;
            const cx = (p0[0] + p1[0] + p2[0]) / 3.0;
            const cy = (p0[1] + p1[1] + p2[1]) / 3.0;
            const cz = (p0[2] + p1[2] + p2[2]) / 3.0;
            const dirM = (mBelow || mUnder) ? -1 : (!mJoined ? passSide[tid] : 1);
            const hRef = dirM >= 0 ? (miterHHi + 1.0) : (miterHLo - 1.0);
            pNrmM = [nx, ny, nz];
            const epsW = miterSkin ? Math.max(0.0, 1.0 - 8.0 * Math.abs(nz)) : 1.0;
            pOffM = cx * nx + cy * ny + cz * nz + (miterHArr[tid] - hRef) * miterEpsScale * epsW;
          }
        }
        outNormals[tid] = pNrmM;
        outPlaneOffsets[tid] = pOffM;
      }
      if (corridorMiter && t < MC_CORRIDOR_OPEN_END) {
        // Establish monotone ranks with flat faces before opening the pockets.
        const r = Math.min(1, 2 * t / MC_CORRIDOR_OPEN_END);
        const rankW = r * r * (3 - 2 * r);
        const u = Math.max(0, 2 * t / MC_CORRIDOR_OPEN_END - 1);
        const w = u * u * (3 - 2 * u);
        outRanks[tid] = hPre[tid] + rankW * (zEff - hPre[tid]);
        const z0 = baseHover + outRanks[tid] * layerStep;
        outVerts[tid] = outVerts[tid].map(([x, y, z], k) => {
          const [x0, y0] = vPreAll[tid][k];
          return [x0 + w * (x - x0), y0 + w * (y - y0), z0 + w * (z - z0)];
        });
        if (outPlaneOffsets[tid] !== null) outPlaneOffsets[tid] = outVerts[tid][0][2];
      }
      if (movingSet.has(tid)) movPts.push(...outVerts[tid]);
    }
    if (bendReceiver) {
      const stripNormal = bendReceiver.stripNormal || null;
      const inStrip = bendReceiver.inStrip || null;
      let minZ = baseHover;
      for (let i = 0; i < numTris; ++i) {
        if (!movingSet.has(i)) {
          const verts = outVerts[i];
          if (stripNormal && inStrip && inStrip(verts)) {
            outNormals[i] = stripNormal;
            outPlaneOffsets[i] = (verts[0][2] + verts[1][2] + verts[2][2]) / 3.0;
          } else {
            outNormals[i] = null;
            outPlaneOffsets[i] = null;
          }
          outVerts[i] = verts.map(bendReceiver);
        } else if (stripNormal) {
          outNormals[i] = stripNormal;
          outPlaneOffsets[i] = zStatBaseOf[i] + zLift;
        }
        for (const pt of outVerts[i]) minZ = Math.min(minZ, pt[2]);
      }
      // movPts shares the moving corners with outVerts.
      if (minZ < baseHover) {
        for (const tri of outVerts) for (const pt of tri) pt[2] += baseHover - minZ;
      }
    }
    return {
      outVerts,
      outPasses,
      outRanks,
      outNormals,
      outPlaneOffsets,
      outRigidFids: null,
      coarseFaceTris: null,
      coarseCreases3d: null,
      movPts,
      hoverLift: 0.0,
      outPocketSide,
    };
  }

  const LOCKING_SWING_END = 0.90; // Match perspective3d.py.

  function smoothRamp(t, start, end) {
    const u = Math.min(1, Math.max(0, (t - start) / (end - start)));
    return u * u * (3 - 2 * u);
  }

  function buildStep3DSceneJS(d, simStep, progress3d, flipBack = false) {
    const gSteps = getGuideSteps(d);
    const gStates = getGuideStates(d);
    const gw = d.grid_w || d.grid_size;
    const gh = d.grid_h || d.grid_size;
    const subgrid = Math.max(1, d.subgrid || 1);
    const scale2x = 2.0 * subgrid;

    const preState = gStates[simStep];
    const hasNext = simStep >= 0 && simStep < gSteps.length && simStep + 1 < gStates.length;
    const step = hasNext ? gSteps[simStep] : null;
    const postState = hasNext ? gStates[simStep + 1] : preState;
    const stepVis = step ? stepVisuals(step) : null;
    const step0 = gStates[0];
    const topo = getTopoAdjCachedJS(step0);

    const isAction = Boolean(step && !["precrease", "turn_over", "rotate"].includes(step.fold_type));
    let t = 0.0;
    if (step) {
      t = (progress3d === null || progress3d === undefined)
        ? (DEFAULT_PROGRESS_3D[step.fold_type] !== undefined ? DEFAULT_PROGRESS_3D[step.fold_type] : 0.50)
        : Math.max(0.0, Math.min(1.0, Number(progress3d)));
    }
    const s = 0.5 * (1.0 - Math.cos(Math.PI * t));
    let movingSet = new Set(isAction && step.moved_tri_ids ? step.moved_tri_ids : []);
    const hingeRaw = isAction ? getHingeLineGridJS(step) : null;
    const isHingedFold = Boolean(isAction && hingeRaw !== null && HINGED_FOLD_TYPES_3D.has(step.fold_type));
    if (isAction && !isHingedFold && movingSet.size > 0) {
      const geomMoving = new Set();
      movingSet.forEach((tid) => {
        const vp = preState[tid].verts_2x;
        const vq = postState[tid].verts_2x;
        let sameVerts = preState[tid].nz === postState[tid].nz;
        if (sameVerts) {
          for (let k = 0; k < 3; k++) {
            if (vp[k][0] !== vq[k][0] || vp[k][1] !== vq[k][1]) {
              sameVerts = false;
              break;
            }
          }
        }
        if (!sameVerts) geomMoving.add(tid);
      });
      if (geomMoving.size > 0) movingSet = geomMoving;
    }
    const movingIds = Array.from(movingSet).sort((a, b) => a - b);
    const isUndersideFold = Boolean(
      step && (isHingedFold || UNDERSIDE_MC_FOLD_TYPES_3D.has(step.fold_type))
    );
    const foldsUnder = Boolean(step && isUndersideFold && !step.valley && step.fold_type !== "inside_reverse");
    const undersideView = isAction
      ? (isUndersideFold ? (flipBack ? !foldsUnder : foldsUnder) : Boolean(flipBack))
      : Boolean(flipBack);
    const swingsUp = isAction && isHingedFold
      ? (step.fold_type === "inside_reverse" ? !flipBack : (step.valley ? !undersideView : undersideView))
      : true;
    const zDir = swingsUp ? 1 : -1;

    const maxZPre = preState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);
    const maxZPost = postState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);

    const gxFn = (vx2x) => {
      const g = vx2x / scale2x;
      return undersideView ? gw - g : g;
    };
    const gyFn = (vy2x) => vy2x / scale2x;
    const zPreFn = (ts) => (undersideView ? maxZPre - ts.z : ts.z);
    const zPostFn = (ts) => (undersideView ? maxZPost - ts.z : ts.z);
    const nzPreFn = (ts) => (undersideView ? -ts.nz : ts.nz);

    const hPre = localRanksJS(preState, zPreFn);
    const hPost = localRanksJS(postState, zPostFn);
    let maxZAll = 1;
    for (let i = 0; i < preState.length; i++) {
      if (hPre[i] > maxZAll) maxZAll = hPre[i];
      if (hPost[i] > maxZAll) maxZAll = hPost[i];
    }
    const hingedLayerStep = Math.min(LAYER_STEP_3D, Math.max(0.020, 0.36 / maxZAll));

    let hinge = null;
    if (hingeRaw !== null) {
      if (undersideView) {
        hinge = [[gw - hingeRaw[0][0], hingeRaw[0][1]], [gw - hingeRaw[1][0], hingeRaw[1][1]]];
      } else {
        hinge = hingeRaw;
      }
    }

    const lockingPacket = isHingedFold && hinge !== null && movingSet.size > 0 &&
      step.fold_type === "pocket_tuck" && step.compound_params?.locking_packet;
    const splitTip = isHingedFold && step.fold_type === "weave_tuck" && step.compound_params?.split_tip;
    let swing = lockingPacket ? Math.min(1, t / LOCKING_SWING_END) : t;
    let sinT = Math.sin(Math.PI * swing);
    let sLate = lockingPacket ? smoothRamp(t, 0, LOCKING_SWING_END / 2) : smoothRamp(t, 0.5, 0.88);
    let sLateMov = sLate;

    const preByPos = new Map();
    const postByPos = new Map();
    for (let i = 0; i < preState.length; i++) {
      const tsP = preState[i];
      const pkP = triPosKey(tsP);
      let arrP = preByPos.get(pkP);
      if (!arrP) { arrP = []; preByPos.set(pkP, arrP); }
      arrP.push(tsP);

      const tsQ = postState[i];
      const pkQ = triPosKey(tsQ);
      let arrQ = postByPos.get(pkQ);
      if (!arrQ) { arrQ = []; postByPos.set(pkQ, arrQ); }
      arrQ.push(tsQ);
    }

    let hingeStackClear = false;

    const aboveDirect = new Set();
    const belowDirect = new Set();
    if (isAction) {
      movingSet.forEach((tid) => {
        const mts = postState[tid];
        const mZp = zPostFn(mts);
        const list = postByPos.get(triPosKey(mts)) || [];
        for (let j = 0; j < list.length; j++) {
          const other = list[j];
          if (!movingSet.has(other.tri_id)) {
            const oz = zPostFn(other);
            if (oz > mZp) aboveDirect.add(other.tri_id);
            else if (oz < mZp) belowDirect.add(other.tri_id);
          }
        }
      });
    }

    let baseZFloor = Infinity;
    for (let i = 0; i < preState.length; i++) {
      const zv = zPreFn(preState[i]);
      if (zv < baseZFloor) baseZFloor = zv;
    }
    if (!Number.isFinite(baseZFloor)) baseZFloor = 0;

    const liftedPocketSet = new Set();
    if (!lockingPacket && !splitTip && swingsUp && aboveDirect.size > 0 && step && ["weave_tuck", "pocket_tuck", "inside_reverse"].includes(step.fold_type)) {
      let seedTris = [];
      aboveDirect.forEach((tid) => {
        if (zPreFn(preState[tid]) > baseZFloor) seedTris.push(tid);
      });
      if (seedTris.length === 0) seedTris = Array.from(aboveDirect);
      const stack = seedTris.slice();
      seedTris.forEach((tid) => liftedPocketSet.add(tid));
      while (stack.length > 0) {
        const cur = stack.pop();
        const curZp = zPreFn(preState[cur]);
        const nbs = topo.adj[cur];
        for (let j = 0; j < nbs.length; j++) {
          const nb = nbs[j];
          if (movingSet.has(nb) || liftedPocketSet.has(nb)) continue;
          if (zPreFn(preState[nb]) === curZp) {
            liftedPocketSet.add(nb);
            stack.push(nb);
          }
        }
      }
    }

    const edgeFlags = computeStructuralEdgesJS(preState, subgrid);
    if (!isAction) {
      let rotInfo = null;
      if (step && step.fold_type === "rotate") {
        for (let i = 0; i < preState.length; i++) {
          const v0 = preState[i].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
          const v1 = postState[i].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
          const dx0 = v0[1][0] - v0[0][0], dy0 = v0[1][1] - v0[0][1];
          const ex0 = v0[2][0] - v0[0][0], ey0 = v0[2][1] - v0[0][1];
          const det0 = dx0 * ey0 - dy0 * ex0;
          if (Math.abs(det0) < 1e-9) continue;
          const dx1 = v1[1][0] - v1[0][0], dy1 = v1[1][1] - v1[0][1];
          const ex1 = v1[2][0] - v1[0][0], ey1 = v1[2][1] - v1[0][1];
          const aR = Math.round((dx1 * ey0 - ex1 * dy0) / det0) || 0;
          const bR = Math.round((-dx1 * ex0 + ex1 * dx0) / det0) || 0;
          const cR = Math.round((dy1 * ey0 - ey1 * dy0) / det0) || 0;
          const dR = Math.round((-dy1 * ex0 + ey1 * dx0) / det0) || 0;
          if (aR * dR - bR * cR === 1) {
            const phiTotal = Math.atan2(cR, aR);
            let sx0 = 0, sy0 = 0, cnt0 = 0, sx1 = 0, sy1 = 0, cnt1 = 0;
            for (let j = 0; j < preState.length; j++) {
              for (let k = 0; k < 3; k++) {
                sx0 += gxFn(preState[j].verts_2x[k][0]);
                sy0 += gyFn(preState[j].verts_2x[k][1]);
                cnt0 += 1;
              }
            }
            for (let j = 0; j < postState.length; j++) {
              for (let k = 0; k < 3; k++) {
                sx1 += gxFn(postState[j].verts_2x[k][0]);
                sy1 += gyFn(postState[j].verts_2x[k][1]);
                cnt1 += 1;
              }
            }
            rotInfo = [
              phiTotal,
              [sx0 / Math.max(1, cnt0), sy0 / Math.max(1, cnt0)],
              [sx1 / Math.max(1, cnt1), sy1 / Math.max(1, cnt1)],
            ];
          }
          break;
        }
      }

      const flatTris = [];
      const flatVTo3d = new Map();
      const turning = step && step.fold_type === "turn_over";
      let nx, ny, rim, lift, travel;
      if (turning) {
        // The change of a reflected edge gives the normal to the flip axis.
        const chords = preState[0].verts_2x.map(([x,y], k) => {
          const [u,v] = postState[0].verts_2x[k];
          return [gxFn(x)-gxFn(u), gyFn(y)-gyFn(v)];
        });
        nx = 1; ny = 0; rim = Infinity;
        let length = 0;
        for (const [x,y] of chords) {
          const dx = x-chords[0][0], dy = y-chords[0][1];
          if (Math.hypot(dx,dy) > length) {
            length = Math.hypot(dx,dy);
            nx = dx/length; ny = dy/length;
          }
        }
        for (const ts of preState) for (const [x,y] of ts.verts_2x)
          rim = Math.min(rim, nx*gxFn(x) + ny*gyFn(y));
        lift = Math.sin(Math.PI*s);
        travel = (1-Math.cos(Math.PI*s))/2;
      }
      for (let i = 0; i < preState.length; i++) {
        const tsPre = preState[i];
        const tid = tsPre.tri_id;
        const vPreG = tsPre.verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
        const e1x = vPreG[1][0] - vPreG[0][0], e1y = vPreG[1][1] - vPreG[0][1];
        const e2x = vPreG[2][0] - vPreG[0][0], e2y = vPreG[2][1] - vPreG[0][1];
        const pwz = e1x * e2y - e1y * e2x;
        let rFl, zFl, v3;
        if (turning) {
          rFl = (1-travel)*hPre[tid] + travel*hPost[tid];
          const offset = (hPost[tid]-hPre[tid])*hingedLayerStep*lift/2;
          zFl = BASE_HOVER_3D + rFl*hingedLayerStep;
          v3 = vPreG.map(([x,y],k) => {
            const [u,v] = postState[tid].verts_2x[k];
            return [x+(gxFn(u)-x)*travel+nx*offset, y+(gyFn(v)-y)*travel+ny*offset,
                    zFl+(nx*x+ny*y-rim)*lift];
          });
        } else if (step && step.fold_type === "rotate" && rotInfo !== null) {
          const [phiTotal, cPre, cPost] = rotInfo;
          rFl = (1.0 - s) * hPre[tid] + s * hPost[tid];
          zFl = BASE_HOVER_3D + rFl * hingedLayerStep;
          const phiS = phiTotal * s;
          const cpR = Math.cos(phiS), spR = Math.sin(phiS);
          const cxS = (1.0 - s) * cPre[0] + s * cPost[0];
          const cyS = (1.0 - s) * cPre[1] + s * cPost[1];
          v3 = vPreG.map(([px0, py0]) => [
            cxS + (px0 - cPre[0]) * cpR - (py0 - cPre[1]) * spR,
            cyS + (px0 - cPre[0]) * spR + (py0 - cPre[1]) * cpR,
            zFl,
          ]);
        } else {
          const usePost = Boolean(step && step.fold_type === "rotate" && t >= 0.5);
          const tsSrc = usePost ? postState[tid] : tsPre;
          rFl = usePost ? hPost[tid] : hPre[tid];
          zFl = BASE_HOVER_3D + rFl * hingedLayerStep;
          v3 = tsSrc.verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy), zFl]);
        }
        for (let k = 0; k < 3; k++) {
          const p3 = v3[k];
          const vk = `${Math.round(p3[0] * 4)},${Math.round(p3[1] * 4)}`;
          const prev = flatVTo3d.get(vk);
          if (!prev || p3[2] > prev[2]) flatVTo3d.set(vk, p3);
        }
        flatTris.push({
          tri_id: tid,
          verts3d: v3,
          uv2x: step0[tid].verts_2x,
          preNz: nzPreFn(tsPre),
          preWindingZ: pwz,
          isMoving: false,
          isLiftedPocket: false,
          pocketSide: 0,
          borderEdges: edgeFlags[tid],
          drawPass: 1,
          stackRank: rFl,
          planeNormal: turning ? null : [0.0, 0.0, 1.0],
          planeOffset: turning ? null : zFl,
          rigidFaceId: null,
        });
      }
      const flatCreases = [];
      if (step && step.fold_type === "precrease" && Array.isArray(step.crease_segments)) {
        for (let i = 0; i < step.crease_segments.length; i++) {
          const [[ax0, ay0], [bx0, by0], pol0] = step.crease_segments[i];
          const ax = undersideView ? (gw - Number(ax0)) : Number(ax0);
          const bx = undersideView ? (gw - Number(bx0)) : Number(bx0);
          const ay = Number(ay0);
          const by = Number(by0);
          const pol = undersideView ? (pol0 === "M" ? "V" : "M") : pol0;
          const za = (flatVTo3d.get(`${Math.round(ax * 4)},${Math.round(ay * 4)}`)?.[2] ?? BASE_HOVER_3D) + 0.03;
          const zb = (flatVTo3d.get(`${Math.round(bx * 4)},${Math.round(by * 4)}`)?.[2] ?? BASE_HOVER_3D) + 0.03;
          flatCreases.push([[ax, ay, za], [bx, by, zb], pol]);
        }
      }
      let fMinX = Infinity, fMaxX = -Infinity, fMinY = Infinity, fMaxY = -Infinity;
      for (let i = 0; i < preState.length; i++) {
        for (const stItem of [preState[i], postState[i]]) {
          const vs = stItem.verts_2x;
          for (let k = 0; k < 3; k++) {
            const x = gxFn(vs[k][0]), y = gyFn(vs[k][1]);
            if (x < fMinX) fMinX = x;
            if (x > fMaxX) fMaxX = x;
            if (y < fMinY) fMinY = y;
            if (y > fMaxY) fMaxY = y;
          }
        }
      }
      if (!Number.isFinite(fMinX)) {
        fMinX = 0; fMaxX = gw; fMinY = 0; fMaxY = gh;
      }
      const padMinX = Math.max(0.0, fMinX - 0.55);
      const padMaxX = Math.min(gw, fMaxX + 0.55);
      const padMinY = Math.max(0.0, fMinY - 0.55);
      const padMaxY = Math.min(gh, fMaxY + 0.55);
      return {
        tris: flatTris,
        creases3d: flatCreases,
        motionArc3d: null,
        liftArrow3d: null,
        azimuthDeg: -26.0,
        elevationDeg: 38.0,
        gridSize: gw,
        gridH: gh,
        subgrid,
        foldsUnder: undersideView,
        step,
        stepVis,
        t,
        isAction: false,
        fitBounds: [padMinX, padMaxX, padMinY, padMaxY, 1.2],
        coarseFaceTris: null,
      };
    }
    const layerStep = (!isAction || isHingedFold)
      ? hingedLayerStep
      : (0.032 + (0.14 * sinT) / Math.max(1.0, Math.min(maxZAll, 4.0)));

    let maxReach = 0.0;
    if (isHingedFold && hinge !== null && movingSet.size > 0) {
      const [ha, hb] = hinge;
      movingSet.forEach((tid) => {
        const vs = preState[tid].verts_2x;
        for (let k = 0; k < 3; k++) {
          const sd = projectPtToLine2D(gxFn(vs[k][0]), gyFn(vs[k][1]), ha, hb)[2];
          if (Math.abs(sd) > maxReach) maxReach = Math.abs(sd);
        }
      });
    }
    const archZScale = maxReach > 1.8 ? 0.65 : 0.78;
    let baseHover = (isHingedFold && !swingsUp) ? (0.12 + maxReach * archZScale * sinT) : BASE_HOVER_3D;

    let preCx = gw * 0.5, preCy = gh * 0.5, postCx = gw * 0.5, postCy = gh * 0.5, mdx = 0.0, mdy = 0.0;
    if (movingSet.size > 0) {
      let spx = 0, spy = 0, sqx = 0, sqy = 0, cnt = 0;
      movingSet.forEach((tid) => {
        const vp = preState[tid].verts_2x;
        const vq = postState[tid].verts_2x;
        for (let k = 0; k < 3; k++) {
          spx += gxFn(vp[k][0]); spy += gyFn(vp[k][1]);
          sqx += gxFn(vq[k][0]); sqy += gyFn(vq[k][1]);
          cnt += 1;
        }
      });
      preCx = spx / cnt; preCy = spy / cnt;
      postCx = sqx / cnt; postCy = sqy / cnt;
      mdx = postCx - preCx; mdy = postCy - preCy;
    }

    let azimuthDeg, elevationDeg;
    if (!isAction) {
      azimuthDeg = -26.0;
      elevationDeg = 38.0;
    } else if (HINGED_FOLD_TYPES_3D.has(step.fold_type)) {
      if (mdx > 0.25) azimuthDeg = -30.0;
      else if (mdx < -0.25) azimuthDeg = 32.0;
      else if (mdy < -0.25) azimuthDeg = 105.0;
      else if (mdy > 0.25) azimuthDeg = 75.0;
      else azimuthDeg = 26.0;
      elevationDeg = (Math.abs(mdy) > 0.25 && Math.abs(mdx) <= 0.25) ? 38.0 : 34.0;
    } else if (step.fold_type === "swivel") {
      azimuthDeg = 155;
      elevationDeg = 38;
    } else if (step.fold_type === "twist" || step.fold_type === "cp_collapse") {
      azimuthDeg = -24.0;
      elevationDeg = 42.0;
    } else {
      azimuthDeg = -26.0;
      elevationDeg = 38.0;
    }

    let peelMaxDist = 1.0;
    if (liftedPocketSet.size > 0 && hinge !== null) {
      const [ha, hb] = hinge;
      let mxD = 0.5;
      liftedPocketSet.forEach((tid) => {
        const vs = preState[tid].verts_2x;
        for (let k = 0; k < 3; k++) {
          const dAbs = Math.abs(projectPtToLine2D(gxFn(vs[k][0]), gyFn(vs[k][1]), ha, hb)[2]);
          if (dAbs > mxD) mxD = dAbs;
        }
      });
      peelMaxDist = mxD;
    }

    let liftedAnchorEdge = null;
    let liftedAnchorLine = null;
    if (liftedPocketSet.size > 0) {
      const anchorXs = [];
      const anchorYs = [];
      liftedPocketSet.forEach((tid) => {
        const tz = zPreFn(preState[tid]);
        const vTid = preState[tid].verts_2x;
        const nbs = topo.adj[tid];
        for (let j = 0; j < nbs.length; j++) {
          const nb = nbs[j];
          if (!liftedPocketSet.has(nb) && !movingSet.has(nb) && zPreFn(preState[nb]) !== tz) {
            const vNb = preState[nb].verts_2x;
            for (let k1 = 0; k1 < 3; k1++) {
              const p = vTid[k1];
              for (let k2 = 0; k2 < 3; k2++) {
                if (p[0] === vNb[k2][0] && p[1] === vNb[k2][1]) {
                  anchorXs.push(gxFn(p[0]));
                  anchorYs.push(gyFn(p[1]));
                  break;
                }
              }
            }
          }
        }
      });
      if (anchorXs.length > 0 && anchorYs.length > 0) {
        const rXs = anchorXs.map((qx) => Math.round(qx * 1000) / 1000);
        const rYs = anchorYs.map((qy) => Math.round(qy * 1000) / 1000);
        const countsY = new Map();
        for (let j = 0; j < rYs.length; j++) {
          countsY.set(rYs[j], (countsY.get(rYs[j]) || 0) + 1);
        }
        const sortedYs = Array.from(countsY.keys()).sort((a, b) => a - b);
        let bestY = sortedYs[0], cntY = -1;
        for (let j = 0; j < sortedYs.length; j++) {
          const c = countsY.get(sortedYs[j]);
          if (c > cntY) { cntY = c; bestY = sortedYs[j]; }
        }
        const countsX = new Map();
        for (let j = 0; j < rXs.length; j++) {
          countsX.set(rXs[j], (countsX.get(rXs[j]) || 0) + 1);
        }
        const sortedXs = Array.from(countsX.keys()).sort((a, b) => a - b);
        let bestX = sortedXs[0], cntX = -1;
        for (let j = 0; j < sortedXs.length; j++) {
          const c = countsX.get(sortedXs[j]);
          if (c > cntX) { cntX = c; bestX = sortedXs[j]; }
        }
        let bestDiag = null;
        for (const sgn of [1, -1]) {
          const counts = new Map();
          for (let j = 0; j < rXs.length; j++) {
            const cv = Math.round((rXs[j] + sgn * rYs[j]) * 1000) / 1000;
            counts.set(cv, (counts.get(cv) || 0) + 1);
          }
          const sortedCs = Array.from(counts.keys()).sort((a, b) => a - b);
          let cMode = sortedCs[0], cntMode = -1;
          for (let j = 0; j < sortedCs.length; j++) {
            const c = counts.get(sortedCs[j]);
            if (c > cntMode) { cntMode = c; cMode = sortedCs[j]; }
          }
          if (!bestDiag || cntMode > bestDiag.cnt) bestDiag = { cnt: cntMode, cVal: cMode, sgn };
        }
        if (bestDiag && bestDiag.cnt > Math.max(cntY, cntX) && bestDiag.cnt >= 3) {
          liftedAnchorLine = [[bestDiag.cVal, 0.0], [bestDiag.cVal - bestDiag.sgn * 1.0, 1.0]];
        } else if (cntY >= cntX && cntY >= 3) {
          liftedAnchorEdge = ["H", bestY];
        } else if (cntX >= 3) {
          liftedAnchorEdge = ["V", bestX];
        } else {
          const spanX = Math.max(...anchorXs) - Math.min(...anchorXs);
          const spanY = Math.max(...anchorYs) - Math.min(...anchorYs);
          if (spanY <= spanX * 0.35) {
            liftedAnchorEdge = ["H", bestY];
          } else if (spanX <= spanY * 0.35) {
            liftedAnchorEdge = ["V", bestX];
          } else if (bestDiag && bestDiag.cnt >= 2) {
            liftedAnchorLine = [[bestDiag.cVal, 0.0], [bestDiag.cVal - bestDiag.sgn * 1.0, 1.0]];
          }
        }
      }
    }

    const localLiftPts = [];
    if (isAction && step.fold_type === "inside_reverse" && swingsUp) {
      liftedAnchorEdge = null;
      liftedAnchorLine = null;
      movingSet.forEach((tid) => {
        for (const stItem of [preState[tid], postState[tid]]) {
          const vs = stItem.verts_2x;
          localLiftPts.push([
            (gxFn(vs[0][0]) + gxFn(vs[1][0]) + gxFn(vs[2][0])) / 3.0,
            (gyFn(vs[0][1]) + gyFn(vs[1][1]) + gyFn(vs[2][1])) / 3.0,
          ]);
        }
      });
    }
    const localLiftRadius = 1.0;

    let pinDist = null;
    if (liftedPocketSet.size > 0 && swingsUp) {
      const compOf = new Int32Array(preState.length).fill(-1);
      const compTris = [];
      for (let i = 0; i < preState.length; i++) {
        const tid0 = preState[i].tri_id;
        if (movingSet.has(tid0) || compOf[tid0] !== -1) continue;
        const cid = compTris.length;
        const z0 = zPreFn(preState[i]);
        const cSet = new Set([tid0]);
        compOf[tid0] = cid;
        const stkC = [tid0];
        while (stkC.length > 0) {
          const u = stkC.pop();
          const nbs = topo.adj[u];
          for (let j = 0; j < nbs.length; j++) {
            const nb = nbs[j];
            if (!movingSet.has(nb) && compOf[nb] === -1 && zPreFn(preState[nb]) === z0) {
              compOf[nb] = cid;
              cSet.add(nb);
              stkC.push(nb);
            }
          }
        }
        compTris.push(cSet);
      }

      const blockedComps = new Set();
      for (let cid = 0; cid < compTris.length; cid++) {
        const cSet = compTris[cid];
        let touchesBelow = false;
        let hasLifted = false;
        cSet.forEach((u) => {
          if (belowDirect.has(u)) touchesBelow = true;
          if (liftedPocketSet.has(u)) hasLifted = true;
        });
        if (touchesBelow) {
          blockedComps.add(cid);
        } else if (!hasLifted) {
          let attachesMov = false;
          cSet.forEach((u) => {
            if (attachesMov) return;
            const uz = zPreFn(preState[u]);
            const nbs = topo.adj[u];
            for (let j = 0; j < nbs.length; j++) {
              const nb = nbs[j];
              if (movingSet.has(nb) && zPreFn(preState[nb]) === uz) {
                attachesMov = true;
                break;
              }
            }
          });
          if (attachesMov) blockedComps.add(cid);
        }
      }

      let blkChanged = true;
      while (blkChanged) {
        blkChanged = false;
        blockedComps.forEach((cid) => {
          compTris[cid].forEach((u) => {
            const uz = zPreFn(preState[u]);
            const list = preByPos.get(triPosKey(preState[u])) || [];
            for (let j = 0; j < list.length; j++) {
              const other = list[j];
              const ocid = compOf[other.tri_id];
              if (ocid !== -1 && !blockedComps.has(ocid) && zPreFn(other) < uz) {
                let ocidHasLifted = false;
                compTris[ocid].forEach((cand) => {
                  if (liftedPocketSet.has(cand)) ocidHasLifted = true;
                });
                if (!ocidHasLifted) {
                  blockedComps.add(ocid);
                  blkChanged = true;
                }
              }
            }
          });
        });
      }

      let changed = true;
      while (changed) {
        changed = false;
        const curLifted = Array.from(liftedPocketSet);
        for (let j = 0; j < curLifted.length; j++) {
          const tid = curLifted[j];
          const tz = zPreFn(preState[tid]);
          const list = preByPos.get(triPosKey(preState[tid])) || [];
          for (let k = 0; k < list.length; k++) {
            const other = list[k];
            const ocid = compOf[other.tri_id];
            if (ocid !== -1 && !blockedComps.has(ocid) && !liftedPocketSet.has(other.tri_id) && zPreFn(other) > tz) {
              compTris[ocid].forEach((cand) => liftedPocketSet.add(cand));
              changed = true;
            }
          }
        }
      }

      if (hinge !== null) {
        const [haP, hbP] = hinge;
        liftedPocketSet.forEach((tid) => {
          const tz = zPreFn(preState[tid]);
          const list = preByPos.get(triPosKey(preState[tid])) || [];
          const hasPinnedAbove = list.some(
            (other) => !movingSet.has(other.tri_id) && !liftedPocketSet.has(other.tri_id) && zPreFn(other) > tz
          );
          if (hasPinnedAbove) {
            const vs = preState[tid].verts_2x;
            for (let k = 0; k < 3; k++) {
              const dP = Math.abs(projectPtToLine2D(gxFn(vs[k][0]), gyFn(vs[k][1]), haP, hbP)[2]);
              if (pinDist === null || dP < pinDist) pinDist = dP;
            }
          }
        });
      }
    }

    const irPocketTuck = Boolean(
      isAction
      && step
      && step.fold_type === "inside_reverse"
      && swingsUp
      && liftedPocketSet.size > 0
      && isHingedFold
      && hinge !== null
      && !lockingPacket
      && !splitTip
    );

    const irPocketTris = new Set();
    const irPinnedPts = [];
    let irMaxDPin = 0.0;
    if (irPocketTuck && aboveDirect.size > 0) {
      const adPos = new Set();
      aboveDirect.forEach((tid) => {
        if (liftedPocketSet.has(tid)) {
          const p4 = preState[tid].pos_4x;
          adPos.add(`${p4[0]},${p4[1]}`);
        }
      });
      if (adPos.size > 0) {
        liftedPocketSet.forEach((tid) => {
          const p4 = preState[tid].pos_4x;
          if (adPos.has(`${p4[0]},${p4[1]}`)) irPocketTris.add(tid);
        });
        const pocketVertsByZ = new Map();
        irPocketTris.forEach((tid) => {
          const z = zPreFn(preState[tid]);
          let vset = pocketVertsByZ.get(z);
          if (!vset) {
            vset = new Set();
            pocketVertsByZ.set(z, vset);
          }
          const vs = preState[tid].verts_2x;
          for (let k = 0; k < 3; k++) vset.add(`${vs[k][0]},${vs[k][1]}`);
        });
        const pinnedV2x = new Map();
        for (let i = 0; i < preState.length; i++) {
          const ts = preState[i];
          const tid = ts.tri_id;
          if (movingSet.has(tid) || irPocketTris.has(tid)) continue;
          const pv = pocketVertsByZ.get(zPreFn(ts));
          if (!pv) continue;
          const vs = ts.verts_2x;
          for (let k = 0; k < 3; k++) {
            const vk = `${vs[k][0]},${vs[k][1]}`;
            if (pv.has(vk) && !pinnedV2x.has(vk)) pinnedV2x.set(vk, vs[k]);
          }
        }
        if (pinnedV2x.size > 0) {
          pinnedV2x.forEach((v) => irPinnedPts.push([gxFn(v[0]), gyFn(v[1])]));
          irPocketTris.forEach((tid) => {
            const vs = preState[tid].verts_2x;
            for (let k = 0; k < 3; k++) {
              const px = gxFn(vs[k][0]), py = gyFn(vs[k][1]);
              let dp = Infinity;
              for (let j = 0; j < irPinnedPts.length; j++) {
                const d = Math.hypot(px - irPinnedPts[j][0], py - irPinnedPts[j][1]);
                if (d < dp) dp = d;
              }
              if (dp > irMaxDPin) irMaxDPin = dp;
            }
          });
        }
      }
    }

    const innerPocketMov = new Set();
    if (!lockingPacket && !splitTip && swingsUp && liftedPocketSet.size > 0 && liftedAnchorEdge !== null && hinge !== null) {
      const liftedPreZs = new Set();
      liftedPocketSet.forEach((tid) => liftedPreZs.add(zPreFn(preState[tid])));
      const seeds = [];
      movingSet.forEach((tid) => {
        if (!liftedPreZs.has(zPreFn(preState[tid]))) return;
        const nbs = topo.adj[tid];
        for (let j = 0; j < nbs.length; j++) {
          if (liftedPocketSet.has(nbs[j])) {
            seeds.push(tid);
            break;
          }
        }
      });
      const stack = seeds.slice();
      seeds.forEach((tid) => innerPocketMov.add(tid));
      while (stack.length > 0) {
        const cur = stack.pop();
        const cz = zPreFn(preState[cur]);
        const nbs = topo.adj[cur];
        for (let j = 0; j < nbs.length; j++) {
          const nb = nbs[j];
          if (movingSet.has(nb) && !innerPocketMov.has(nb) && zPreFn(preState[nb]) === cz) {
            innerPocketMov.add(nb);
            stack.push(nb);
          }
        }
      }
    }

    if (
      isHingedFold &&
      hinge !== null &&
      !lockingPacket &&
      !splitTip &&
      !irPocketTuck &&
      (step.fold_type === "simple" || step.fold_type === "flap" || step.fold_type === "subset" || step.fold_type === "pocket_tuck")
    ) {
      const movPreMean = new Map();
      preByPos.forEach((grpTs) => {
        const grpIds = [];
        for (let j = 0; j < grpTs.length; j++) {
          const tid = grpTs[j].tri_id;
          if (movingSet.has(tid) && !innerPocketMov.has(tid)) grpIds.push(tid);
        }
        if (grpIds.length >= 2) {
          let mzp = 0, mzq = 0;
          for (let j = 0; j < grpIds.length; j++) {
            mzp += hPre[grpIds[j]];
            mzq += hPost[grpIds[j]];
          }
          mzp /= grpIds.length;
          mzq /= grpIds.length;
          if (grpIds.every((id) => (hPre[id] - mzp) * (mzq - hPost[id]) >= -1e-9)) {
            for (let j = 0; j < grpIds.length; j++) movPreMean.set(grpIds[j], mzp);
          }
        }
      });
      for (const mTid of movingSet) {
        if (innerPocketMov.has(mTid)) continue;
        const isStk = movPreMean.has(mTid);
        const mBaseH = isStk ? movPreMean.get(mTid) : hPre[mTid];
        const mPost = postState[mTid];
        const list = postByPos.get(triPosKey(mPost)) || [];
        for (let j = 0; j < list.length; j++) {
          const other = list[j];
          const oTid = other.tri_id;
          if (!movingSet.has(oTid) && !liftedPocketSet.has(oTid) && zDir * zPostFn(mPost) > zDir * zPostFn(other)) {
            const sTop = Math.max(zDir * hPre[oTid], zDir * hPost[oTid]);
            if (sTop > zDir * mBaseH + (isStk ? -1e-6 : 1e-6)) {
              hingeStackClear = true;
              break;
            }
          }
        }
        if (hingeStackClear) break;
      }
      if (hingeStackClear) {
        sLateMov = smoothRamp(t, 0.5, 0.58);
        if (!swingsUp) sLate = sLateMov;
        swing = t <= 0.5 ? t : (t <= 0.58 ? 0.5 : 0.5 + 0.5 * (t - 0.58) / 0.42);
        sinT = Math.sin(Math.PI * swing);
        if (!swingsUp) baseHover = 0.12 + maxReach * archZScale * sinT;
      }
    } else if (irPocketTuck) {
      // Hold the corner at the crease while opening the pocket mouth and
      // lowering the tip below the lifted roof over [0.50, 0.58], then tuck
      // smoothly underneath the outer pocket wall without poking through.
      swing = t <= 0.5 ? t : (t <= 0.58 ? 0.5 : 0.5 + 0.5 * (t - 0.58) / 0.42);
      sinT = Math.sin(Math.PI * swing);
    }

    let peelAmp = 0.0;
    if (splitTip) {
      // Only the triangular cover over the tucked half opens, in either view.
      const cover = swingsUp ? aboveDirect : belowDirect;
      cover.forEach(tid => liftedPocketSet.add(tid));
      peelAmp = archZScale * sinT;
    } else if (lockingPacket) {
      // Measure depth in the direction of the swing. Flipping the view
      // must open the same physical layers on the opposite side.
      const roof = movingIds.reduce((z, tid) => Math.max(z, zDir * zPostFn(postState[tid])), -Infinity);
      const settle = smoothRamp(t, LOCKING_SWING_END, 1);
      postState.forEach((ts, tid) => {
        if (zDir * zPostFn(ts) > roof) liftedPocketSet.add(tid);
        const rank = zPostFn(ts) * maxZAll / Math.max(1, maxZPost);
        hPost[tid] = (1 - settle) * rank + settle * hPost[tid];
      });
      peelAmp = maxReach * archZScale * sinT;
    } else if (swingsUp && liftedPocketSet.size > 0 && isAction) {
      if (irPocketTuck) {
        const peelCurve = t <= 0.5
          ? 0.0
          : (t <= 0.58 ? smoothRamp(t, 0.50, 0.58) : (1.0 - smoothRamp(t, 0.74, 0.94)));
        peelAmp = 0.24 * peelCurve;
      } else if (hingeStackClear) {
        const peelCurve = t <= 0.5 ? Math.pow(sinT, 0.7) : (1.0 - smoothRamp(t, 0.78, 0.96));
        peelAmp = (step.fold_type === "weave_tuck" ? 1.15 : 0.95) * peelCurve;
      } else {
        const peelCurve = t <= 0.5 ? Math.pow(sinT, 0.7) : (1.0 - sLate);
        peelAmp = (step.fold_type === "weave_tuck" ? 1.15 : 0.95) * peelCurve;
      }
    }

    const layerZ = (activeRank) => baseHover + activeRank * layerStep;
    const restZ = (zpVal, zqVal) => layerZ((1.0 - sLate) * zpVal + sLate * zqVal);
    const restZMov = (zpVal, zqVal) => layerZ((1.0 - sLateMov) * zpVal + sLateMov * zqVal);

    const pocketHingeClear = Boolean(hingeStackClear && swingsUp && liftedPocketSet.size > 0);

    const evalLiftedPt = (px, py, zpVal, zqVal, tid = -1) => {
      const [ha, hb] = hinge;
      let z3 = restZ(zpVal, zqVal);
      if (splitTip) {
        const along = step.kind === "H" ? Math.abs(px - gw / 2) : Math.abs(py - gh / 2);
        const inward = Math.abs(projectPtToLine2D(px, py, ha, hb)[2]);
        const free = Math.max(0, maxReach - along - inward);
        return [px, py, z3 + zDir * free * peelAmp];
      }
      if (lockingPacket) return [px, py, z3 + zDir * peelAmp];
      if (peelAmp > 0.0) {
        if (liftedAnchorEdge !== null) {
          const [akind, aval] = liftedAnchorEdge;
          const dAnchor = akind === "H" ? Math.abs(py - aval) : Math.abs(px - aval);
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          let mouthBias;
          if (pinDist !== null) {
            if (pinDist > 1e-6) {
              const uPin = Math.max(0.0, 1.0 - Math.abs(sdistH) / pinDist);
              mouthBias = uPin * uPin * (3.0 - 2.0 * uPin);
            } else {
              mouthBias = 0.0;
            }
          } else {
            mouthBias = Math.max(0.35, 1.0 - 0.55 * (Math.abs(sdistH) / peelMaxDist));
          }
          z3 += peelAmp * Math.min(1.2, dAnchor / 1.4) * mouthBias;
        } else if (liftedAnchorLine !== null) {
          const dAnchor = Math.abs(projectPtToLine2D(px, py, liftedAnchorLine[0], liftedAnchorLine[1])[2]);
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          let mouthBias;
          if (pinDist !== null) {
            if (pinDist > 1e-6) {
              const uPin = Math.max(0.0, 1.0 - Math.abs(sdistH) / pinDist);
              mouthBias = uPin * uPin * (3.0 - 2.0 * uPin);
            } else {
              mouthBias = 0.0;
            }
          } else {
            mouthBias = Math.max(0.35, 1.0 - 0.55 * (Math.abs(sdistH) / peelMaxDist));
          }
          z3 += peelAmp * Math.min(1.2, dAnchor / 1.4) * mouthBias;
        } else if (irPocketTuck && irPocketTris.size > 0 && irPinnedPts.length > 0 && irMaxDPin > 1e-6) {
          if (irPocketTris.has(tid)) {
            let dPin = Infinity;
            for (let j = 0; j < irPinnedPts.length; j++) {
              const dp = Math.hypot(px - irPinnedPts[j][0], py - irPinnedPts[j][1]);
              if (dp < dPin) dPin = dp;
            }
            const uPin = Math.min(1.0, dPin / irMaxDPin);
            z3 += peelAmp * uPin;
          }
        } else if (localLiftPts.length > 0) {
          let dMin = Infinity;
          for (let j = 0; j < localLiftPts.length; j++) {
            const dm = Math.hypot(px - localLiftPts[j][0], py - localLiftPts[j][1]);
            if (dm < dMin) dMin = dm;
          }
          const u = Math.max(0.0, 1.0 - dMin / localLiftRadius);
          let hingeW;
          if (irPocketTuck) {
            hingeW = 1.0;
          } else {
            const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
            hingeW = Math.min(1.0, Math.abs(sdistH) / 1.0);
          }
          z3 += peelAmp * u * u * (3.0 - 2.0 * u) * hingeW;
        } else {
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          const mouthFactor = Math.max(0.18, 1.0 - 0.72 * (Math.abs(sdistH) / peelMaxDist));
          z3 += peelAmp * mouthFactor;
        }
      }
      return [px, py, z3];
    };

    const thetaH = Math.PI * swing;
    const cosThH = Math.cos(thetaH);
    const sinThH = Math.sin(thetaH);

    let archAlpha = 1.0;
    if (splitTip) {
      // The diagonal cover loses one unit of clearance per unit of inward travel.
      archAlpha = Math.min(1, 1 + cosThH);
    } else if ((irPocketTuck || pocketHingeClear) && t > 0.5 && sinThH > 1e-6) {
      const [haL, hbL] = hinge;
      const roofTris3d = [];
      for (let i = 0; i < preState.length; i++) {
        const tsS = preState[i];
        const sTid = tsS.tri_id;
        if (movingSet.has(sTid)) continue;
        const szp = hPre[sTid], szq = hPost[sTid];
        const vs = tsS.verts_2x;
        let p0, p1, p2;
        if (liftedPocketSet.has(sTid) && peelAmp > 0.0) {
          p0 = evalLiftedPt(gxFn(vs[0][0]), gyFn(vs[0][1]), szp, szq, sTid);
          p1 = evalLiftedPt(gxFn(vs[1][0]), gyFn(vs[1][1]), szp, szq, sTid);
          p2 = evalLiftedPt(gxFn(vs[2][0]), gyFn(vs[2][1]), szp, szq, sTid);
        } else {
          const zbS = restZ(szp, szq);
          p0 = [gxFn(vs[0][0]), gyFn(vs[0][1]), zbS];
          p1 = [gxFn(vs[1][0]), gyFn(vs[1][1]), zbS];
          p2 = [gxFn(vs[2][0]), gyFn(vs[2][1]), zbS];
        }
        roofTris3d.push([
          zPostFn(postState[sTid]),
          p0, p1, p2,
          Math.min(p0[0], p1[0], p2[0]),
          Math.max(p0[0], p1[0], p2[0]),
          Math.min(p0[1], p1[1], p2[1]),
          Math.max(p0[1], p1[1], p2[1]),
        ]);
      }
      let rawAlpha = 1.0;
      const probeCos = Math.min(cosThH, -1e-3);
      movingSet.forEach((mTid) => {
        if (innerPocketMov.has(mTid) && peelAmp > 1e-6) return;
        const mZpost = zPostFn(postState[mTid]);
        const baseMovZ = restZMov(hPre[mTid], hPost[mTid]);
        const vs = preState[mTid].verts_2x;
        const vPts = [
          [gxFn(vs[0][0]), gyFn(vs[0][1])],
          [gxFn(vs[1][0]), gyFn(vs[1][1])],
          [gxFn(vs[2][0]), gyFn(vs[2][1])],
        ];
        if (irPocketTuck) {
          vPts.push(
            [0.5 * (vPts[0][0] + vPts[1][0]), 0.5 * (vPts[0][1] + vPts[1][1])],
            [0.5 * (vPts[1][0] + vPts[2][0]), 0.5 * (vPts[1][1] + vPts[2][1])],
            [0.5 * (vPts[2][0] + vPts[0][0]), 0.5 * (vPts[2][1] + vPts[0][1])],
          );
        }
        for (let k = 0; k < vPts.length; k++) {
          const px = vPts[k][0], py = vPts[k][1];
          const [fx, fy, sd, nx, ny] = projectPtToLine2D(px, py, haL, hbL);
          const vArch = Math.abs(sd) * sinThH * archZScale;
          if (vArch <= 1e-6) continue;
          let minRoofZ = null;
          if (pocketHingeClear && !irPocketTuck) {
            const axP = fx, ayP = fy;
            const bxP = fx - sd * nx, byP = fy - sd * ny;
            const sx0 = Math.min(axP, bxP), sx1 = Math.max(axP, bxP);
            const sy0 = Math.min(ayP, byP), sy1 = Math.max(ayP, byP);
            for (let j = 0; j < roofTris3d.length; j++) {
              const rt = roofTris3d[j];
              if (rt[0] <= mZpost) continue;
              if (sx1 < rt[4] - 1e-6 || sx0 > rt[5] + 1e-6 || sy1 < rt[6] - 1e-6 || sy0 > rt[7] + 1e-6) {
                continue;
              }
              const p0 = rt[1], p1 = rt[2], p2 = rt[3];
              const den = (p1[1] - p2[1]) * (p0[0] - p2[0]) + (p2[0] - p1[0]) * (p0[1] - p2[1]);
              if (Math.abs(den) < 1e-12) continue;
              const ba0 = ((p1[1] - p2[1]) * (axP - p2[0]) + (p2[0] - p1[0]) * (ayP - p2[1])) / den;
              const bb0 = ((p2[1] - p0[1]) * (axP - p2[0]) + (p0[0] - p2[0]) * (ayP - p2[1])) / den;
              const bc0 = 1.0 - ba0 - bb0;
              const ba1 = ((p1[1] - p2[1]) * (bxP - p2[0]) + (p2[0] - p1[0]) * (byP - p2[1])) / den;
              const bb1 = ((p2[1] - p0[1]) * (bxP - p2[0]) + (p0[0] - p2[0]) * (byP - p2[1])) / den;
              const bc1 = 1.0 - ba1 - bb1;
              let uLo = 1e-3, uHi = 1.0, hit = true;
              const pairs = [[ba0, ba1], [bb0, bb1], [bc0, bc1]];
              for (let c = 0; c < 3; c++) {
                const b0 = pairs[c][0], b1 = pairs[c][1];
                const db = b1 - b0;
                if (Math.abs(db) < 1e-12) {
                  if (b0 < -1e-5) { hit = false; break; }
                } else if (db > 0.0) {
                  uLo = Math.max(uLo, (-1e-5 - b0) / db);
                } else {
                  uHi = Math.min(uHi, (-1e-5 - b0) / db);
                }
              }
              if (hit && uLo <= uHi) {
                const za = ba0 * p0[2] + bb0 * p1[2] + bc0 * p2[2];
                const zb = ba1 * p0[2] + bb1 * p1[2] + bc1 * p2[2];
                const rz = Math.min(za + uLo * (zb - za), za + uHi * (zb - za));
                if (minRoofZ === null || rz < minRoofZ) minRoofZ = rz;
              }
            }
          } else {
            const probeX = fx + (sd * probeCos) * nx;
            const probeY = fy + (sd * probeCos) * ny;
            for (let j = 0; j < roofTris3d.length; j++) {
              const rt = roofTris3d[j];
              if (rt[0] <= mZpost) continue;
              if (probeX < rt[4] - 1e-6 || probeX > rt[5] + 1e-6 || probeY < rt[6] - 1e-6 || probeY > rt[7] + 1e-6) {
                continue;
              }
              const p0 = rt[1], p1 = rt[2], p2 = rt[3];
              const den = (p1[1] - p2[1]) * (p0[0] - p2[0]) + (p2[0] - p1[0]) * (p0[1] - p2[1]);
              if (Math.abs(den) < 1e-12) continue;
              const ba = ((p1[1] - p2[1]) * (probeX - p2[0]) + (p2[0] - p1[0]) * (probeY - p2[1])) / den;
              const bb = ((p2[1] - p0[1]) * (probeX - p2[0]) + (p0[0] - p2[0]) * (probeY - p2[1])) / den;
              const bc = 1.0 - ba - bb;
              if (ba >= -1e-5 && bb >= -1e-5 && bc >= -1e-5) {
                const rz = ba * p0[2] + bb * p1[2] + bc * p2[2];
                if (minRoofZ === null || rz < minRoofZ) minRoofZ = rz;
              }
            }
          }
          if (minRoofZ !== null) {
            const allowed = Math.max(0.0, (minRoofZ - 0.35 * layerStep - baseMovZ) / vArch);
            if (allowed < rawAlpha) rawAlpha = allowed;
          }
        }
      });
      const roofClampW = smoothRamp(t, 0.5, 0.58);
      archAlpha = (1.0 - roofClampW) + roofClampW * rawAlpha;
    } else if (!lockingPacket && isHingedFold && hinge !== null && swingsUp && liftedPocketSet.size > 0 && t > 0.68 && sinThH > 1e-6) {
      const [haL, hbL] = hinge;
      const statCZ = new Float64Array(preState.length).fill(-1.0);
      for (let i = 0; i < preState.length; i++) {
        const sTid = preState[i].tri_id;
        if (movingSet.has(sTid)) continue;
        const szp = hPre[sTid], szq = hPost[sTid];
        if (liftedPocketSet.has(sTid) && peelAmp > 0.0) {
          const vs = preState[i].verts_2x;
          statCZ[sTid] = (
            evalLiftedPt(gxFn(vs[0][0]), gyFn(vs[0][1]), szp, szq, sTid)[2] +
            evalLiftedPt(gxFn(vs[1][0]), gyFn(vs[1][1]), szp, szq, sTid)[2] +
            evalLiftedPt(gxFn(vs[2][0]), gyFn(vs[2][1]), szp, szq, sTid)[2]
          ) / 3.0;
        } else {
          statCZ[sTid] = restZ(szp, szq);
        }
      }
      let rawAlpha = 1.0;
      movingSet.forEach((mTid) => {
        if (innerPocketMov.has(mTid) && peelAmp > 1e-6) return;
        const mPost = postState[mTid];
        const baseMovZ = restZMov(hPre[mTid], hPost[mTid]);
        const vs = preState[mTid].verts_2x;
        let maxSd = 0;
        for (let k = 0; k < 3; k++) {
          const dAbs = Math.abs(projectPtToLine2D(gxFn(vs[k][0]), gyFn(vs[k][1]), haL, hbL)[2]);
          if (dAbs > maxSd) maxSd = dAbs;
        }
        const maxArch = maxSd * sinThH * archZScale;
        if (maxArch <= 1e-6) return;
        const list = postByPos.get(triPosKey(mPost)) || [];
        for (let j = 0; j < list.length; j++) {
          const other = list[j];
          const oTid = other.tri_id;
          if (statCZ[oTid] >= 0.0 && zPostFn(other) > zPostFn(mPost)) {
            const allowed = Math.max(0.0, (statCZ[oTid] - 0.25 * layerStep - baseMovZ) / maxArch);
            if (allowed < rawAlpha) rawAlpha = allowed;
          }
        }
      });
      const uClamp = Math.min(1.0, Math.max(0.0, (t - 0.68) / 0.20));
      const wClamp = uClamp * uClamp * (3.0 - 2.0 * uClamp);
      archAlpha = (1.0 - wClamp) + wClamp * rawAlpha;
    }

    const movPreStacks = new Map();
    const movStackMeta = new Map();
    if (isHingedFold && hinge !== null) {
      const [haS, hbS] = hinge;
      movingSet.forEach((tid) => {
        if (!innerPocketMov.has(tid)) {
          const pk = triPosKey(preState[tid]);
          let arr = movPreStacks.get(pk);
          if (!arr) { arr = []; movPreStacks.set(pk, arr); }
          arr.push(tid);
        }
      });
      const flippingGrps = [];
      let baseMaxD = 0.0;
      movPreStacks.forEach((grp) => {
        if (grp.length < 2) return;
        let meanZp = 0, meanZq = 0;
        for (let j = 0; j < grp.length; j++) {
          meanZp += hPre[grp[j]];
          meanZq += hPost[grp[j]];
        }
        meanZp /= grp.length;
        meanZq /= grp.length;
        if (grp.every((i) => (hPre[i] - meanZp) * (meanZq - hPost[i]) >= -1e-9)) {
          let maxAbsD = 0;
          for (let j = 0; j < grp.length; j++) {
            const i = grp[j];
            const a = Math.abs(hPre[i] - meanZp);
            const b = Math.abs(meanZq - hPost[i]);
            if (a > maxAbsD) maxAbsD = a;
            if (b > maxAbsD) maxAbsD = b;
          }
          let nHingeV = 0;
          if (hingeStackClear) {
            const vs0 = preState[grp[0]].verts_2x;
            for (let k = 0; k < 3; k++) {
              if (Math.abs(projectPtToLine2D(gxFn(vs0[k][0]), gyFn(vs0[k][1]), haS, hbS)[2]) < 1e-6) {
                nHingeV += 1;
              }
            }
          }
          if (nHingeV === 2 && maxAbsD > baseMaxD) baseMaxD = maxAbsD;
          flippingGrps.push([grp, meanZp, meanZq, maxAbsD, nHingeV]);
        }
      });
      for (let gIdx = 0; gIdx < flippingGrps.length; gIdx++) {
        const [grp, meanZp, meanZq, maxAbsD, nHingeV] = flippingGrps[gIdx];
        const xySep = Math.min(layerStep, 0.14 / Math.max(0.5, maxAbsD));
        const zMid = restZMov(meanZp, meanZq);
        const wVert = hingeStackClear
          ? smoothRamp(t, 0.39, 0.46) * (1.0 - smoothRamp(t, 0.58, 0.64))
          : 0.0;
        let xySepEff;
        let dtXyOff;
        if (nHingeV === 2) {
          const wHinge = smoothRamp(t, 0.39, 0.46) * (1.0 - smoothRamp(t, 0.72, 0.82));
          const xySepHinge = Math.min(xySep, 0.00045);
          xySepEff = xySep + wHinge * (xySepHinge - xySep);
          dtXyOff = -wHinge * zDir * maxAbsD;
        } else if (nHingeV === 1) {
          const wHinge = smoothRamp(t, 0.39, 0.46) * (1.0 - smoothRamp(t, 0.72, 0.82));
          const wTipNeg = smoothRamp(t, 0.39, 0.46) * (1.0 - smoothRamp(t, 0.58, 0.62));
          const wTipPos = smoothRamp(t, 0.58, 0.62) * (1.0 - smoothRamp(t, 0.72, 0.82));
          const xySepHinge = Math.min(xySep, 0.00045);
          xySepEff = xySep + wHinge * (xySepHinge - xySep);
          dtXyOff = (-wTipNeg * (maxAbsD + 2.0 * baseMaxD + 1.0) + wTipPos * maxAbsD) * zDir;
        } else {
          const xySepVert = Math.max(0.50001 * xySep, Math.min(xySep, 0.50001 * LAYER_STEP_3D));
          xySepEff = xySep + wVert * (xySepVert - xySep);
          dtXyOff = -wVert * zDir * maxAbsD;
        }
        for (let j = 0; j < grp.length; j++) {
          const i = grp[j];
          const d0 = hPre[i] - meanZp;
          const d1 = meanZq - hPost[i];
          const dt = (1.0 - sLateMov) * d0 + sLateMov * d1;
          movStackMeta.set(i, [zMid, dt, dt + dtXyOff, xySepEff]);
        }
      }
    }

    let hingeN = [0.0, 1.0];
    let hingeMovSign = 1.0;
    if (hinge !== null) {
      const [ha, hb] = hinge;
      const projC = projectPtToLine2D(preCx, preCy, ha, hb);
      hingeN = [projC[3], projC[4]];
      let sumSd = 0, cntSd = 0;
      movingSet.forEach((tid) => {
        if (innerPocketMov.has(tid)) return;
        const vs = preState[tid].verts_2x;
        for (let k = 0; k < 3; k++) {
          sumSd += projectPtToLine2D(gxFn(vs[k][0]), gyFn(vs[k][1]), ha, hb)[2];
          cntSd += 1;
        }
      });
      hingeMovSign = (cntSd > 0 && sumSd / cntSd < 0.0) ? -1.0 : 1.0;
    }

    const effArchZ = archZScale * archAlpha;
    const nLenH = Math.hypot(cosThH, effArchZ * sinThH);
    const movPlaneNormal = [
      ((-hingeMovSign * zDir * effArchZ * sinThH) / nLenH) * hingeN[0],
      ((-hingeMovSign * zDir * effArchZ * sinThH) / nLenH) * hingeN[1],
      cosThH / nLenH,
    ];

    const evalMovingPtSingle = (px, py, zpVal, zqVal) => {
      const [ha, hb] = hinge;
      const zHinge = restZMov(zpVal, zqVal);
      const [fx, fy, sdist, nx, ny] = projectPtToLine2D(px, py, ha, hb);
      return [
        fx + sdist * cosThH * nx,
        fy + sdist * cosThH * ny,
        Math.max(0.03, zHinge + zDir * Math.abs(sdist) * sinThH * effArchZ),
      ];
    };

    const evalMovingPtStacked = (px, py, zMid, dt, dtXy, xySep) => {
      const [ha, hb] = hinge;
      const [fx, fy, sdist, nx, ny] = projectPtToLine2D(px, py, ha, hb);
      const signD = hingeMovSign;
      const nHoriz = (-signD * zDir * effArchZ * sinThH) / nLenH;
      const nVert = cosThH / nLenH;
      const xyW = Math.abs(sdist) < 1e-9 ? 0.0 : 1.0;
      return [
        fx + (sdist * cosThH + dtXy * xySep * nHoriz * xyW) * nx,
        fy + (sdist * cosThH + dtXy * xySep * nHoriz * xyW) * ny,
        Math.max(0.03, zMid + zDir * Math.abs(sdist) * sinThH * effArchZ + dt * layerStep * nVert),
      ];
    };

    let pocketCorner2d = null;
    if (innerPocketMov.size > 0 && liftedAnchorEdge !== null && hinge !== null) {
      const [akind, aval] = liftedAnchorEdge;
      const [ha, hb] = hinge;
      if (akind === "H" && Math.abs(hb[1] - ha[1]) > 1e-6) {
        const uInt = (aval - ha[1]) / (hb[1] - ha[1]);
        pocketCorner2d = [ha[0] + uInt * (hb[0] - ha[0]), aval];
      } else if (akind === "V" && Math.abs(hb[0] - ha[0]) > 1e-6) {
        const uInt = (aval - ha[0]) / (hb[0] - ha[0]);
        pocketCorner2d = [aval, ha[1] + uInt * (hb[1] - ha[1])];
      }
    }

    let mcResult = null;
    let mcHoverLift = 0.0;
    if (!isHingedFold && isAction) {
      mcResult = solveMultiCrease3DJS(
        d,
        simStep,
        preState,
        postState,
        step,
        movingSet,
        movingIds,
        hPre,
        hPost,
        gxFn,
        gyFn,
        undersideView,
        t,
        s,
        sinT,
        layerStep,
        baseHover
      );
      mcHoverLift = mcResult ? mcResult.hoverLift : 0.0;
    }

    const tris = [];
    const preV2dAll = [];
    const liftPts = [];
    const preVTo3d = new Map();
    const mov3dPts = mcResult ? mcResult.movPts.slice() : [];
    const tuckZonePts = [];
    const isFlat = sinT < 1e-4;

    for (let i = 0; i < preState.length; i++) {
      const tsPre = preState[i];
      const tid = tsPre.tri_id;
      const isMov = movingSet.has(tid);
      const isInnerPocket = innerPocketMov.has(tid);
      let isLifted = (lockingPacket || splitTip || swingsUp) && (liftedPocketSet.has(tid) || isInnerPocket);
      let pocketSide = isLifted ? zDir : 0;

      const vPreG = tsPre.verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      preV2dAll.push(vPreG);
      const e1x = vPreG[1][0] - vPreG[0][0], e1y = vPreG[1][1] - vPreG[0][1];
      const e2x = vPreG[2][0] - vPreG[0][0], e2y = vPreG[2][1] - vPreG[0][1];
      const preWindingZ = e1x * e2y - e1y * e2x;

      const zp = hPre[tid];
      const zq = hPost[tid];
      const sSort = isMov ? sLateMov : sLate;
      const zRestSort = (1.0 - sSort) * zp + sSort * zq;

      let verts3d = [];
      let drawPass = 1;
      let stackRank = zp;
      let planeNormal = [0.0, 0.0, 1.0];
      let planeOffset = null;
      let rigidFaceId = null;

      if (isHingedFold && hinge !== null) {
        const [ha, hb] = hinge;
        if (swingsUp && isInnerPocket && pocketCorner2d !== null && liftedAnchorEdge !== null) {
          const [akind, aval] = liftedAnchorEdge;
          const pc = [pocketCorner2d[0], pocketCorner2d[1], restZ(zp, zq)];
          const dhx = hb[0] - ha[0], dhy = hb[1] - ha[1];
          for (let k = 0; k < 3; k++) {
            const [px, py] = vPreG[k];
            let hx, hy, ax, ay;
            if (akind === "H") {
              const slope = dhx / dhy;
              hx = pc[0] + (py - pc[1]) * slope;
              hy = py;
              ax = px - (py - aval) * slope;
              ay = aval;
            } else {
              const slope = dhy / dhx;
              hx = px;
              hy = pc[1] + (px - pc[0]) * slope;
              ax = aval;
              ay = py - (px - aval) * slope;
            }
            const pLift = evalLiftedPt(hx, hy, zp, zq);
            const pMov = evalMovingPtSingle(ax, ay, zp, zq);
            verts3d.push([
              pMov[0] + pLift[0] - pc[0],
              pMov[1] + pLift[1] - pc[1],
              Math.max(0.03, pMov[2] + pLift[2] - pc[2]),
            ]);
          }
          if (isFlat) {
            drawPass = 1;
            stackRank = t >= 0.5 ? zq : zp;
            planeNormal = [0.0, 0.0, 1.0];
            planeOffset = layerZ(stackRank);
          } else {
            drawPass = 3;
            stackRank = zRestSort;
            planeNormal = null;
            planeOffset = null;
          }
        } else if (isMov) {
          if (movStackMeta.has(tid)) {
            const [zMid, dt, dtXy, xySep] = movStackMeta.get(tid);
            verts3d = vPreG.map(([px, py]) => evalMovingPtStacked(px, py, zMid, dt, dtXy, xySep));
            if (isFlat) {
              stackRank = t >= 0.5 ? zq : zp;
              planeNormal = [0.0, 0.0, 1.0];
              planeOffset = layerZ(stackRank);
            } else {
              stackRank = cosThH >= 0.0 ? dt : -dt;
              const touchesHinge = vPreG.some(
                ([px, py]) => Math.abs(projectPtToLine2D(px, py, ha, hb)[2]) < 1e-6
              );
              if (touchesHinge) {
                // Hinge-touching stacked layers form a non-parallel wedge fan meeting
                // at zMid along the hinge; leave planeNormal/planeOffset null so
                // layerKey never compares offsets across incompatible tilted normals.
                planeNormal = null;
                planeOffset = null;
              } else {
                planeNormal = movPlaneNormal;
                const centM = [
                  (verts3d[0][0] + verts3d[1][0] + verts3d[2][0]) / 3.0,
                  (verts3d[0][1] + verts3d[1][1] + verts3d[2][1]) / 3.0,
                  (verts3d[0][2] + verts3d[1][2] + verts3d[2][2]) / 3.0,
                ];
                planeOffset = vDot3(centM, planeNormal);
              }
            }
          } else {
            verts3d = vPreG.map(([px, py]) => evalMovingPtSingle(px, py, zp, zq));
            if (isFlat) {
              stackRank = t >= 0.5 ? zq : zp;
              planeNormal = [0.0, 0.0, 1.0];
              planeOffset = layerZ(stackRank);
            } else {
              stackRank = zRestSort;
              const stkArr = movPreStacks.get(triPosKey(tsPre)) || [];
              const isMultiUnflipped = stkArr.length >= 2;
              if (isMultiUnflipped) {
                planeNormal = null;
                planeOffset = null;
              } else {
                planeNormal = movPlaneNormal;
                const centM = [
                  (verts3d[0][0] + verts3d[1][0] + verts3d[2][0]) / 3.0,
                  (verts3d[0][1] + verts3d[1][1] + verts3d[2][1]) / 3.0,
                  (verts3d[0][2] + verts3d[1][2] + verts3d[2][2]) / 3.0,
                ];
                planeOffset = vDot3(centM, movPlaneNormal);
              }
            }
          }
          drawPass = isFlat ? 1 : (swingsUp ? 2 : 0);
          mov3dPts.push(verts3d[0], verts3d[1], verts3d[2]);
        } else {
          const zBase = restZ(zp, zq);
          for (let k = 0; k < 3; k++) {
            const [px, py] = vPreG[k];
            verts3d.push((isLifted && peelAmp > 0.0) ? evalLiftedPt(px, py, zp, zq, tid) : [px, py, zBase]);
          }
          if (isFlat) {
            drawPass = 1;
            stackRank = t >= 0.5 ? zq : zp;
            planeNormal = [0.0, 0.0, 1.0];
            planeOffset = layerZ(stackRank);
          } else {
            drawPass = isLifted && !swingsUp ? -1 : (isLifted || (swingsUp && aboveDirect.has(tid))) ? 4 : 1;
            stackRank = zRestSort;
            if (isLifted && peelAmp > 0.0 && step.fold_type !== "inside_reverse") {
              const e1l = vSub3(verts3d[1], verts3d[0]);
              const e2l = vSub3(verts3d[2], verts3d[0]);
              let lnrm = vNorm3(vCross3(e1l, e2l));
              if (lnrm[2] < 0.0) lnrm = [-lnrm[0], -lnrm[1], -lnrm[2]];
              planeNormal = lnrm;
              planeOffset = null;
            } else if (isLifted && peelAmp > 0.0) {
              planeNormal = null;
              planeOffset = null;
            } else {
              planeNormal = [0.0, 0.0, 1.0];
              planeOffset = zBase;
            }
          }
          if (isLifted && peelAmp > 0.0) {
            const cx3 = (verts3d[0][0] + verts3d[1][0] + verts3d[2][0]) / 3.0;
            const cy3 = (verts3d[0][1] + verts3d[1][1] + verts3d[2][1]) / 3.0;
            const cz3 = (verts3d[0][2] + verts3d[1][2] + verts3d[2][2]) / 3.0;
            liftPts.push([cx3, cy3, cz3]);
            if (aboveDirect.has(tid)) tuckZonePts.push([cx3, cy3, zBase + 0.25]);
          }
        }
      } else {
        verts3d = mcResult.outVerts[tid];
        drawPass = mcResult.outPasses[tid];
        stackRank = mcResult.outRanks[tid];
        planeNormal = mcResult.outNormals[tid];
        planeOffset = mcResult.outPlaneOffsets[tid];
        rigidFaceId = mcResult.outRigidFids ? mcResult.outRigidFids[tid] : null;
        pocketSide = mcResult.outPocketSide ? mcResult.outPocketSide[tid] : 0;
        isLifted = pocketSide > 0;
      }

      for (let k = 0; k < 3; k++) {
        const kx = Math.round(vPreG[k][0] * 4);
        const ky = Math.round(vPreG[k][1] * 4);
        const vk = `${kx},${ky}`;
        const p3 = verts3d[k];
        const prev = preVTo3d.get(vk);
        if (!prev || p3[2] > prev[2][2]) {
          preVTo3d.set(vk, [kx * 0.25, ky * 0.25, p3]);
        }
      }

      tris.push({
        tri_id: tid,
        verts3d,
        uv2x: step0[tid].verts_2x,
        preNz: nzPreFn(tsPre),
        preWindingZ,
        isMoving: isMov,
        isLiftedPocket: isLifted,
        pocketSide,
        borderEdges: edgeFlags[tid],
        drawPass,
        stackRank,
        planeNormal,
        planeOffset,
        rigidFaceId,
      });
    }

    const mapCreasePt = (gx, gy) => {
      if (Math.abs(gx * 4 - Math.round(gx * 4)) < 1e-4 && Math.abs(gy * 4 - Math.round(gy * 4)) < 1e-4) {
        const vk = `${Math.round(gx * 4)},${Math.round(gy * 4)}`;
        const exact = preVTo3d.get(vk);
        if (exact) {
          const p = exact[2];
          return [p[0], p[1], p[2] + 0.03];
        }
      }
      let bestP = null;
      for (let i = 0; i < tris.length; i++) {
        const p0 = preV2dAll[i][0], p1 = preV2dAll[i][1], p2 = preV2dAll[i][2];
        const d0x = p1[0] - p0[0], d0y = p1[1] - p0[1];
        const d1x = p2[0] - p0[0], d1y = p2[1] - p0[1];
        const d2x = gx - p0[0], d2y = gy - p0[1];
        const denom = d0x * d1y - d1x * d0y;
        if (Math.abs(denom) < 1e-9) continue;
        const u = (d2x * d1y - d1x * d2y) / denom;
        const v = (d0x * d2y - d2x * d0y) / denom;
        const w = 1.0 - u - v;
        if (
          u >= -1e-5 && v >= -1e-5 && w >= -1e-5 &&
          u <= 1.0 + 1e-5 && v <= 1.0 + 1e-5 && w <= 1.0 + 1e-5
        ) {
          const q0 = tris[i].verts3d[0], q1 = tris[i].verts3d[1], q2 = tris[i].verts3d[2];
          const px3 = w * q0[0] + u * q1[0] + v * q2[0];
          const py3 = w * q0[1] + u * q1[1] + v * q2[1];
          const pz3 = w * q0[2] + u * q1[2] + v * q2[2];
          if (bestP === null || pz3 > bestP[2]) {
            bestP = [px3, py3, pz3];
          }
        }
      }
      return bestP ? [bestP[0], bestP[1], bestP[2] + 0.03] : null;
    };

    const creases3d = [];
    if (isAction) {
      if (mcResult && mcResult.coarseCreases3d) {
        for (let i = 0; i < mcResult.coarseCreases3d.length; i++) {
          creases3d.push(mcResult.coarseCreases3d[i]);
        }
      } else if (isHingedFold && hinge !== null) {
        const movVTo3d = new Map();
        for (let i = 0; i < tris.length; i++) {
          const tri = tris[i];
          if (!tri.isMoving) continue;
          const tsP = preState[tri.tri_id];
          for (let k = 0; k < 3; k++) {
            const gx = gxFn(tsP.verts_2x[k][0]);
            const gy = gyFn(tsP.verts_2x[k][1]);
            const vk = `${Math.round(gx * 4)},${Math.round(gy * 4)}`;
            const p3 = tri.verts3d[k];
            const prev = movVTo3d.get(vk);
            if (!prev || p3[2] > prev[2]) movVTo3d.set(vk, p3);
          }
        }
        const pol = (step.valley !== undersideView) ? "V" : "M";
        const [ax, ay] = hinge[0];
        const [bx, by] = hinge[1];
        const segLen = Math.hypot(bx - ax, by - ay);
        const samples = Math.max(6, Math.ceil(segLen * 4));
        const onPts = [];
        for (let k = 0; k <= samples; k++) {
          const u = k / samples;
          const gx = ax + (bx - ax) * u;
          const gy = ay + (by - ay) * u;
          const vk = `${Math.round(gx * 4)},${Math.round(gy * 4)}`;
          const p = movVTo3d.get(vk);
          if (p) onPts.push([p[0], p[1], p[2] + 0.03]);
        }
        if (onPts.length >= 2) creases3d.push([onPts[0], onPts[onPts.length - 1], pol]);
      } else if (Array.isArray(step.crease_segments) && step.crease_segments.length > 0) {
        for (let sIdx = 0; sIdx < step.crease_segments.length; sIdx++) {
          const seg = step.crease_segments[sIdx];
          let ax = seg[0][0], ay = seg[0][1];
          let bx = seg[1][0], by = seg[1][1];
          let pol = seg[2];
          if (undersideView) {
            ax = gw - ax;
            bx = gw - bx;
            pol = pol === "M" ? "V" : "M";
          }
          const segLen = Math.hypot(bx - ax, by - ay);
          const samples = Math.max(2, Math.ceil(segLen * 2));
          let run = [];
          for (let k = 0; k <= samples; k++) {
            const u = k / samples;
            const mp = mapCreasePt(ax + (bx - ax) * u, ay + (by - ay) * u);
            if (mp) run.push(mp);
            else {
              if (run.length >= 2) creases3d.push([run[0], run[run.length - 1], pol]);
              run = [];
            }
          }
          if (run.length >= 2) creases3d.push([run[0], run[run.length - 1], pol]);
        }
      } else if (hinge !== null) {
        const pol = (step.valley !== undersideView) ? "V" : "M";
        const [ax, ay] = hinge[0];
        const [bx, by] = hinge[1];
        const segLen = Math.hypot(bx - ax, by - ay);
        const samples = Math.max(4, Math.ceil(segLen * 2));
        const onPts = [];
        for (let k = 0; k <= samples; k++) {
          const u = k / samples;
          const mp = mapCreasePt(ax + (bx - ax) * u, ay + (by - ay) * u);
          if (mp) onPts.push(mp);
        }
        if (onPts.length >= 2) creases3d.push([onPts[0], onPts[onPts.length - 1], pol]);
      }
    }

    let motionArc3d = null;
    if (isAction && !flipBack) {
      if (step.fold_type === "twist") {
        const cpTw = step.compound_params || {};
        let cxTw = gw * 0.5, cyTw = gh * 0.5, maxZTw = 0.5;
        if (cpTw.c0 !== undefined && cpTw.c1 !== undefined) {
          let txS = 0.5 * (Number(cpTw.c0) + Number(cpTw.c1));
          let tyS = txS;
          const tr = Boolean(cpTw.transpose);
          if (tr) {
            const tmp = txS;
            txS = tyS;
            tyS = tmp;
          }
          const outMaxX = gw * subgrid;
          const outMaxY = gh * subgrid;
          if (cpTw.flip_x) txS = outMaxX - txS;
          if (cpTw.flip_y) tyS = outMaxY - tyS;
          cxTw = undersideView ? (gw - txS / subgrid) : (txS / subgrid);
          cyTw = tyS / subgrid;
        } else if (mov3dPts.length > 0) {
          cxTw = mov3dPts.reduce((acc, p) => acc + p[0], 0) / mov3dPts.length;
          cyTw = mov3dPts.reduce((acc, p) => acc + p[1], 0) / mov3dPts.length;
        }
        if (mov3dPts.length > 0) {
          maxZTw = mov3dPts.reduce((mx, p) => (p[2] > mx ? p[2] : mx), -Infinity);
        }
        let crossSum = 0.0;
        movingSet.forEach((tid) => {
          const vp = preState[tid].verts_2x, vq = postState[tid].verts_2x;
          const px = (gxFn(vp[0][0]) + gxFn(vp[1][0]) + gxFn(vp[2][0])) / 3.0 - cxTw;
          const py = (gyFn(vp[0][1]) + gyFn(vp[1][1]) + gyFn(vp[2][1])) / 3.0 - cyTw;
          const qx = (gxFn(vq[0][0]) + gxFn(vq[1][0]) + gxFn(vq[2][0])) / 3.0 - cxTw;
          const qy = (gyFn(vq[0][1]) + gyFn(vq[1][1]) + gyFn(vq[2][1])) / 3.0 - cyTw;
          crossSum += px * qy - py * qx;
        });
        let isCw;
        if (Math.abs(crossSum) > 1e-6) {
          isCw = crossSum > 0.0;
        } else {
          const parity = Boolean(cpTw.transpose) ^ Boolean(cpTw.flip_x) ^ Boolean(cpTw.flip_y);
          isCw = undersideView ? parity : !parity;
        }
        const startDeg = isCw ? -140.0 : -40.0;
        const sweepDeg = isCw ? 135.0 : -135.0;
        const radTw = Math.max(0.55, Math.min(gw, gh) * 0.12);
        motionArc3d = [];
        for (let k = 0; k <= 18; k++) {
          const ang = ((startDeg + sweepDeg * (k / 18.0)) * Math.PI) / 180.0;
          motionArc3d.push([cxTw + radTw * Math.cos(ang), cyTw + radTw * Math.sin(ang), maxZTw + 0.35]);
        }
      } else if (step.fold_type !== "cp_collapse" && movingSet.size > 0 && Math.hypot(mdx, mdy) > 0.18) {
        let tx, ty, tz, sx0, sy0, sz0;
        if (tuckZonePts.length > 0) {
          tx = tuckZonePts.reduce((acc, p) => acc + p[0], 0) / tuckZonePts.length;
          ty = tuckZonePts.reduce((acc, p) => acc + p[1], 0) / tuckZonePts.length;
          tz = tuckZonePts.reduce((acc, p) => acc + p[2], 0) / tuckZonePts.length;
          const nearMov = mov3dPts.filter((p) => Math.abs(p[1] - ty) < 1.2);
          const srcPool = nearMov.length > 0 ? nearMov : mov3dPts;
          if (srcPool.length > 0) {
            sx0 = srcPool.reduce((acc, p) => acc + p[0], 0) / srcPool.length;
            sy0 = srcPool.reduce((acc, p) => acc + p[1], 0) / srcPool.length;
            sz0 = srcPool.reduce((acc, p) => acc + p[2], 0) / srcPool.length + 0.12;
          } else {
            sx0 = preCx;
            sy0 = preCy;
            sz0 = baseHover + 0.2;
          }
        } else {
          tx = postCx;
          ty = postCy;
          let sumHPost = 0;
          for (let j = 0; j < movingIds.length; j++) sumHPost += hPost[movingIds[j]];
          const avgHPost = sumHPost / movingIds.length;
          const trisById = new Map();
          for (let j = 0; j < tris.length; j++) trisById.set(tris[j].tri_id, tris[j]);
          let targetStatMaxZ = baseHover + mcHoverLift;
          for (let j = 0; j < movingIds.length; j++) {
            const tid = movingIds[j];
            const list = postByPos.get(triPosKey(postState[tid])) || [];
            for (let k = 0; k < list.length; k++) {
              const other = list[k];
              if (movingSet.has(other.tri_id)) continue;
              const oTri = trisById.get(other.tri_id);
              if (!oTri) continue;
              for (let vIdx = 0; vIdx < 3; vIdx++) {
                if (oTri.verts3d[vIdx][2] > targetStatMaxZ) targetStatMaxZ = oTri.verts3d[vIdx][2];
              }
            }
          }
          tz = Math.max(baseHover + mcHoverLift + avgHPost * layerStep, targetStatMaxZ) + 0.20;
          if (mov3dPts.length > 0) {
            sx0 = mov3dPts.reduce((acc, p) => acc + p[0], 0) / mov3dPts.length;
            sy0 = mov3dPts.reduce((acc, p) => acc + p[1], 0) / mov3dPts.length;
            sz0 = mov3dPts.reduce((acc, p) => acc + p[2], 0) / mov3dPts.length + 0.10;
          } else {
            sx0 = preCx;
            sy0 = preCy;
            sz0 = baseHover + 0.2;
          }
        }
        motionArc3d = [];
        const stepsArc = 22;
        const dxA = tx - sx0, dyA = ty - sy0;
        const archAmp = (tuckZonePts.length > 0 ? 0.18 : 0.55) * Math.min(1.1, Math.max(0.38, Math.hypot(dxA, dyA) * 0.28));
        for (let k = 0; k <= stepsArc; k++) {
          const u = k / stepsArc;
          const uu = 0.06 + 0.86 * u;
          const ax = sx0 + dxA * uu;
          const ay = sy0 + dyA * uu;
          const az = Math.max(0.10, (1.0 - uu) * sz0 + uu * tz + archAmp * Math.sin(Math.PI * uu));
          motionArc3d.push([ax, ay, az]);
        }
      }
    }

    let liftArrow3d = null;
    if (swingsUp && liftPts.length > 0 && peelAmp > 0.2 && step && (step.fold_type === "weave_tuck" || step.fold_type === "pocket_tuck")) {
      let bestLp = liftPts[0];
      for (let j = 1; j < liftPts.length; j++) {
        if (liftPts[j][2] > bestLp[2]) bestLp = liftPts[j];
      }
      liftArrow3d = [
        [bestLp[0], bestLp[1], bestLp[2] + 0.08],
        [bestLp[0], bestLp[1], bestLp[2] + 0.68],
      ];
    }

    // Step-invariant union XY footprint so scrubbing Fold Angle doesn't jitter camera
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (let i = 0; i < preState.length; i++) {
      for (const stItem of [preState[i], postState[i]]) {
        const vs = stItem.verts_2x;
        for (let k = 0; k < 3; k++) {
          const x = gxFn(vs[k][0]), y = gyFn(vs[k][1]);
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (!Number.isFinite(minX)) {
      minX = 0; maxX = gw; minY = 0; maxY = gh;
    }
    const padMinX = Math.max(0.0, minX - 0.55);
    const padMaxX = Math.min(gw, maxX + 0.55);
    const padMinY = Math.max(0.0, minY - 0.55);
    const padMaxY = Math.min(gh, maxY + 0.55);
    const maxZRef = (step && step.fold_type === "cp_collapse")
      ? Math.max(1.2, Math.max(gw, gh) * 0.36)
      : Math.max(1.2, maxReach * 0.78 + baseHover + 0.5);

    return {
      tris,
      creases3d,
      motionArc3d,
      liftArrow3d,
      azimuthDeg,
      elevationDeg,
      gridSize: gw,
      gridH: gh,
      subgrid,
      foldsUnder: undersideView,
      step,
      stepVis,
      t,
      isAction,
      fitBounds: [padMinX, padMaxX, padMinY, padMaxY, maxZRef],
      coarseFaceTris: mcResult ? (mcResult.coarseFaceTris || null) : null,
    };
  }

  function lookAtCameraJS(target, azimuthDeg, elevationDeg, distance, focal, width, height) {
    const az = (azimuthDeg * Math.PI) / 180.0;
    const el = (elevationDeg * Math.PI) / 180.0;
    const pos = [
      target[0] + distance * Math.cos(el) * Math.sin(az),
      target[1] + distance * Math.cos(el) * Math.cos(az),
      target[2] + distance * Math.sin(el),
    ];
    const fwd = vNorm3(vSub3(target, pos));
    const right = vNorm3(vCross3([0.0, 0.0, 1.0], fwd));
    const up = vNorm3(vCross3(fwd, right));
    return {
      pos,
      target,
      fwd,
      right,
      up,
      focal,
      cx: width * 0.5,
      cy: height * 0.5,
      project(p) {
        const rel = vSub3(p, pos);
        const depth = Math.max(0.15, vDot3(rel, fwd));
        const u = vDot3(rel, right);
        const v = vDot3(rel, up);
        return [this.cx + (u / depth) * this.focal, this.cy - (v / depth) * this.focal, depth];
      },
    };
  }

  function fitCamera3DJS(scene, width, height, azDeg, elDeg) {
    const [bx0, bx1, by0, by1, bzMax] = scene.fitBounds;
    let mzMax = bzMax;
    for (let i = 0; i < scene.tris.length; i++) {
      const vs = scene.tris[i].verts3d;
      for (let k = 0; k < 3; k++) {
        if (vs[k][2] > mzMax) mzMax = vs[k][2];
      }
    }
    const fitPts = [
      [bx0, by0, 0.0],
      [bx1, by0, 0.0],
      [bx0, by1, 0.0],
      [bx1, by1, 0.0],
      [bx0, by0, mzMax],
      [bx1, by0, mzMax],
      [bx0, by1, mzMax],
      [bx1, by1, mzMax],
    ];
    const target = [0.5 * (bx0 + bx1), 0.5 * (by0 + by1), 0.35 * mzMax];
    const span = Math.max(bx1 - bx0, by1 - by0, 3.2);
    const dist = span * 2.15;
    const cam1 = lookAtCameraJS(target, azDeg, elDeg, dist, width * 1.15, width, height);
    const proj1 = fitPts.map((p) => cam1.project(p));
    let minSx = Infinity, maxSx = -Infinity, minSy = Infinity, maxSy = -Infinity;
    for (let i = 0; i < proj1.length; i++) {
      if (proj1[i][0] < minSx) minSx = proj1[i][0];
      if (proj1[i][0] > maxSx) maxSx = proj1[i][0];
      if (proj1[i][1] < minSy) minSy = proj1[i][1];
      if (proj1[i][1] > maxSy) maxSy = proj1[i][1];
    }
    const scale = Math.min((width * 0.86) / Math.max(1.0, maxSx - minSx), (height * 0.82) / Math.max(1.0, maxSy - minSy));
    const cam2 = lookAtCameraJS(target, azDeg, elDeg, dist, cam1.focal * scale, width, height);
    const proj2 = fitPts.map((p) => cam2.project(p));
    let minSx2 = Infinity, maxSx2 = -Infinity, minSy2 = Infinity, maxSy2 = -Infinity;
    for (let i = 0; i < proj2.length; i++) {
      if (proj2[i][0] < minSx2) minSx2 = proj2[i][0];
      if (proj2[i][0] > maxSx2) maxSx2 = proj2[i][0];
      if (proj2[i][1] < minSy2) minSy2 = proj2[i][1];
      if (proj2[i][1] > maxSy2) maxSy2 = proj2[i][1];
    }
    cam2.cx += width * 0.5 - 0.5 * (minSx2 + maxSx2);
    cam2.cy += height * 0.53 - 0.5 * (minSy2 + maxSy2);
    return cam2;
  }

  function clipPolyHalfplane2DJS(poly, a, b) {
    if (!poly || poly.length === 0) return [];
    const ex = b[0] - a[0], ey = b[1] - a[1];
    const out = [];
    const nPts = poly.length;
    for (let idx = 0; idx < nPts; idx++) {
      const cur = poly[idx];
      const nxt = poly[(idx + 1) % nPts];
      const dCur = ex * (cur[1] - a[1]) - ey * (cur[0] - a[0]);
      const dNxt = ex * (nxt[1] - a[1]) - ey * (nxt[0] - a[0]);
      if (dCur >= -1e-9) {
        out.push(cur);
        if (dNxt < -1e-9) {
          const tVal = dCur / (dCur - dNxt);
          out.push([cur[0] + tVal * (nxt[0] - cur[0]), cur[1] + tVal * (nxt[1] - cur[1])]);
        }
      } else if (dNxt >= -1e-9) {
        const tVal = dCur / (dCur - dNxt);
        out.push([cur[0] + tVal * (nxt[0] - cur[0]), cur[1] + tVal * (nxt[1] - cur[1])]);
      }
    }
    return out;
  }

  function triOverlapCentroid2DJS(sA, sB) {
    const areaA = (sA[1][0] - sA[0][0]) * (sA[2][1] - sA[0][1]) - (sA[2][0] - sA[0][0]) * (sA[1][1] - sA[0][1]);
    const areaB = (sB[1][0] - sB[0][0]) * (sB[2][1] - sB[0][1]) - (sB[2][0] - sB[0][0]) * (sB[1][1] - sB[0][1]);
    if (Math.abs(areaA) < MIN_TRI_AREA2_OVERLAP || Math.abs(areaB) < MIN_TRI_AREA2_OVERLAP) return null;
    let poly = [[sA[0][0], sA[0][1]], [sA[1][0], sA[1][1]], [sA[2][0], sA[2][1]]];
    if (areaA < 0.0) poly = [poly[0], poly[2], poly[1]];
    let clip = [[sB[0][0], sB[0][1]], [sB[1][0], sB[1][1]], [sB[2][0], sB[2][1]]];
    if (areaB < 0.0) clip = [clip[0], clip[2], clip[1]];
    for (let k = 0; k < 3; k++) {
      poly = clipPolyHalfplane2DJS(poly, clip[k], clip[(k + 1) % 3]);
      if (poly.length < 3) return null;
    }
    let area2 = 0.0, cx = 0.0, cy = 0.0;
    for (let k = 0; k < poly.length; k++) {
      const p0 = poly[k];
      const p1 = poly[(k + 1) % poly.length];
      const cross = p0[0] * p1[1] - p1[0] * p0[1];
      area2 += cross;
      cx += (p0[0] + p1[0]) * cross;
      cy += (p0[1] + p1[1]) * cross;
    }
    if (Math.abs(area2) < MIN_OVERLAP_AREA2) return null;
    return [cx / (3.0 * area2), cy / (3.0 * area2)];
  }

  function rayDepthAtScreenPtJS(tri, px, py, cam) {
    const [p0, p1, p2] = tri.verts3d;
    const n = vCross3(vSub3(p1, p0), vSub3(p2, p0));
    if (vDot3(n, n) < 1e-18) return null;
    const u = (px - cam.cx) / cam.focal;
    const v = (cam.cy - py) / cam.focal;
    const ray = [
      cam.fwd[0] + u * cam.right[0] + v * cam.up[0],
      cam.fwd[1] + u * cam.right[1] + v * cam.up[1],
      cam.fwd[2] + u * cam.right[2] + v * cam.up[2],
    ];
    const denom = vDot3(ray, n);
    if (Math.abs(denom) < 1e-9) return null;
    return vDot3(vSub3(p0, cam.pos), n) / denom;
  }

  function tarjanSccsJS(nNodes, adj) {
    let indexCounter = 0;
    const indices = new Int32Array(nNodes).fill(-1);
    const lowlink = new Int32Array(nNodes);
    const onStack = new Uint8Array(nNodes);
    const tarjanStack = [];
    const sccs = [];

    for (let start = 0; start < nNodes; start++) {
      if (indices[start] >= 0) continue;
      indices[start] = indexCounter;
      lowlink[start] = indexCounter;
      indexCounter += 1;
      onStack[start] = 1;
      tarjanStack.push(start);
      const callV = [start];
      const callNi = [0];

      while (callV.length > 0) {
        const topIdx = callV.length - 1;
        const v = callV[topIdx];
        const ni = callNi[topIdx];
        const nbrs = adj[v];
        if (ni < nbrs.length) {
          callNi[topIdx] = ni + 1;
          const w = nbrs[ni];
          if (indices[w] < 0) {
            indices[w] = indexCounter;
            lowlink[w] = indexCounter;
            indexCounter += 1;
            onStack[w] = 1;
            tarjanStack.push(w);
            callV.push(w);
            callNi.push(0);
          } else if (onStack[w] && indices[w] < lowlink[v]) {
            lowlink[v] = indices[w];
          }
        } else {
          callV.pop();
          callNi.pop();
          if (callV.length > 0) {
            const pIdx = callV[callV.length - 1];
            if (lowlink[v] < lowlink[pIdx]) lowlink[pIdx] = lowlink[v];
          }
          if (lowlink[v] === indices[v]) {
            const comp = [];
            while (true) {
              const w = tarjanStack.pop();
              onStack[w] = 0;
              comp.push(w);
              if (w === v) break;
            }
            if (comp.length > 1) comp.sort((a, b) => a - b);
            sccs.push(comp);
          }
        }
      }
    }
    return sccs;
  }

  function kahnOrderJS(nNodes, adj, keys = null) {
    const inDeg = new Int32Array(nNodes);
    for (let u = 0; u < nNodes; u++) {
      const nbrs = adj[u];
      for (let j = 0; j < nbrs.length; j++) {
        inDeg[nbrs[j]] += 1;
      }
    }
    const heap = [];
    const lessNode = (a, b) => {
      if (keys !== null) {
        const ka = keys[a], kb = keys[b];
        return ka < kb || (ka === kb && a < b);
      }
      return a < b;
    };
    const heapPush = (node) => {
      heap.push(node);
      let idx = heap.length - 1;
      while (idx > 0) {
        const p = (idx - 1) >> 1;
        if (!lessNode(node, heap[p])) break;
        heap[idx] = heap[p];
        idx = p;
      }
      heap[idx] = node;
    };
    const heapPop = () => {
      const top = heap[0];
      const last = heap.pop();
      if (heap.length > 0) {
        let idx = 0;
        const half = heap.length >> 1;
        while (idx < half) {
          let left = (idx << 1) + 1;
          const right = left + 1;
          if (right < heap.length && lessNode(heap[right], heap[left])) left = right;
          if (!lessNode(heap[left], last)) break;
          heap[idx] = heap[left];
          idx = left;
        }
        heap[idx] = last;
      }
      return top;
    };
    for (let u = 0; u < nNodes; u++) {
      if (inDeg[u] === 0) heapPush(u);
    }
    const res = [];
    while (heap.length > 0) {
      const u = heapPop();
      res.push(u);
      const nbrs = adj[u];
      for (let j = 0; j < nbrs.length; j++) {
        const v = nbrs[j];
        inDeg[v] -= 1;
        if (inDeg[v] === 0) heapPush(v);
      }
    }
    return res;
  }

  function sortSceneTrisJS(scene, cam) {
    const m = scene.tris.length;
    if (m === 0) return [];
    const round6 = (v) => Math.round(v * 1e6) / 1e6;

    const [camPx, camPy, camPz] = cam.pos;
    const [camFx, camFy, camFz] = cam.fwd;
    const [camRx, camRy, camRz] = cam.right;
    const [camUx, camUy, camUz] = cam.up;
    const camFocal = cam.focal;
    const camCx = cam.cx;
    const camCy = cam.cy;

    const rawItems = new Array(m);
    for (let i = 0; i < m; i++) {
      const tri = scene.tris[i];
      const [p0, p1, p2] = tri.verts3d;
      const s0 = cam.project(p0);
      const s1 = cam.project(p1);
      const s2 = cam.project(p2);
      const centroid = [
        (p0[0] + p1[0] + p2[0]) / 3.0,
        (p0[1] + p1[1] + p2[1]) / 3.0,
        (p0[2] + p1[2] + p2[2]) / 3.0,
      ];
      const dxC = centroid[0] - camPx;
      const dyC = centroid[1] - camPy;
      const dzC = centroid[2] - camPz;
      const camDepth = dxC * camFx + dyC * camFy + dzC * camFz;
      const euclidDist = Math.sqrt(dxC * dxC + dyC * dyC + dzC * dzC);
      let layerKey = 0.0;
      if (tri.pocketSide !== 0 && (tri.drawPass === 4 || tri.drawPass === -1)) {
        layerKey = round6(tri.stackRank);
      } else if (tri.planeNormal !== null) {
        const nrm = tri.planeNormal;
        const viewSign =
          (
            (camPx - centroid[0]) * nrm[0] +
            (camPy - centroid[1]) * nrm[1] +
            (camPz - centroid[2]) * nrm[2]
          ) >= 0.0
            ? 1.0
            : -1.0;
        const rawOff =
          tri.planeOffset !== null
            ? tri.planeOffset
            : (centroid[0] * nrm[0] + centroid[1] * nrm[1] + centroid[2] * nrm[2]);
        layerKey = round6(rawOff * viewSign);
      }
      rawItems[i] = {
        tri,
        s0,
        s1,
        s2,
        screenPts: [s0, s1, s2],
        centroid,
        camDepth,
        layerKey,
        negEuclidR: -round6(euclidDist),
        stackRankR: round6(tri.stackRank),
      };
    }

    rawItems.sort((A, B) => {
      if (A.tri.drawPass !== B.tri.drawPass) return A.tri.drawPass - B.tri.drawPass;
      if (A.layerKey !== B.layerKey) return A.layerKey - B.layerKey;
      if (A.negEuclidR !== B.negEuclidR) return A.negEuclidR - B.negEuclidR;
      if (A.stackRankR !== B.stackRankR) return A.stackRankR - B.stackRankR;
      return A.tri.tri_id - B.tri.tri_id;
    });
    if (m === 1) return rawItems;

    const x0Arr = new Float64Array(m);
    const x1Arr = new Float64Array(m);
    const y0Arr = new Float64Array(m);
    const y1Arr = new Float64Array(m);
    const triOk = new Uint8Array(m);
    const sx0Arr = new Float64Array(m);
    const sy0Arr = new Float64Array(m);
    const sx1Arr = new Float64Array(m);
    const sy1Arr = new Float64Array(m);
    const sx2Arr = new Float64Array(m);
    const sy2Arr = new Float64Array(m);
    const pnxArr = new Float64Array(m);
    const pnyArr = new Float64Array(m);
    const pnzArr = new Float64Array(m);
    const pnumArr = new Float64Array(m);
    const planeOk = new Uint8Array(m);
    const isFlatZ = new Uint8Array(m);
    const flatZ = new Float64Array(m);

    let gx0 = Infinity;
    let gx1 = -Infinity;
    let gy0 = Infinity;
    let gy1 = -Infinity;

    for (let i = 0; i < m; i++) {
      const item = rawItems[i];
      const tri = item.tri;
      const [s0, s1, s2] = item.screenPts;
      const x0 = Math.min(s0[0], s1[0], s2[0]);
      const x1 = Math.max(s0[0], s1[0], s2[0]);
      const y0 = Math.min(s0[1], s1[1], s2[1]);
      const y1 = Math.max(s0[1], s1[1], s2[1]);
      x0Arr[i] = x0;
      x1Arr[i] = x1;
      y0Arr[i] = y0;
      y1Arr[i] = y1;

      const area = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1]);
      if (Math.abs(area) >= MIN_TRI_AREA2_OVERLAP) {
        triOk[i] = 1;
        if (x0 < gx0) gx0 = x0;
        if (x1 > gx1) gx1 = x1;
        if (y0 < gy0) gy0 = y0;
        if (y1 > gy1) gy1 = y1;
        sx0Arr[i] = s0[0];
        sy0Arr[i] = s0[1];
        if (area >= 0.0) {
          sx1Arr[i] = s1[0];
          sy1Arr[i] = s1[1];
          sx2Arr[i] = s2[0];
          sy2Arr[i] = s2[1];
        } else {
          sx1Arr[i] = s2[0];
          sy1Arr[i] = s2[1];
          sx2Arr[i] = s1[0];
          sy2Arr[i] = s1[1];
        }
      }

      const [p0, p1, p2] = tri.verts3d;
      const e1x = p1[0] - p0[0], e1y = p1[1] - p0[1], e1z = p1[2] - p0[2];
      const e2x = p2[0] - p0[0], e2y = p2[1] - p0[1], e2z = p2[2] - p0[2];
      const nx = e1y * e2z - e1z * e2y;
      const ny = e1z * e2x - e1x * e2z;
      const nz = e1x * e2y - e1y * e2x;
      if (nx * nx + ny * ny + nz * nz >= 1e-18) {
        planeOk[i] = 1;
        pnxArr[i] = nx;
        pnyArr[i] = ny;
        pnzArr[i] = nz;
        pnumArr[i] = (p0[0] - camPx) * nx + (p0[1] - camPy) * ny + (p0[2] - camPz) * nz;
      }

      if (
        tri.drawPass === 1 &&
        tri.planeNormal !== null &&
        tri.planeNormal[0] === 0.0 &&
        tri.planeNormal[1] === 0.0 &&
        tri.planeNormal[2] === 1.0 &&
        tri.planeOffset !== null &&
        tri.planeOffset !== undefined &&
        Math.abs(p0[2] - tri.planeOffset) < 1e-9 &&
        Math.abs(p1[2] - tri.planeOffset) < 1e-9 &&
        Math.abs(p2[2] - tri.planeOffset) < 1e-9
      ) {
        isFlatZ[i] = 1;
        flatZ[i] = tri.planeOffset;
      }
    }

    const adj = Array.from({ length: m }, () => []);
    const pxBuf0 = new Float64Array(8);
    const pyBuf0 = new Float64Array(8);
    const pxBuf1 = new Float64Array(8);
    const pyBuf1 = new Float64Array(8);
    const cbx = new Float64Array(3);
    const cby = new Float64Array(3);

    const classifyOverlapPair = (aIdx, bIdx) => {
      const triA = rawItems[aIdx].tri;
      const triB = rawItems[bIdx].tri;
      const flatBoth = isFlatZ[aIdx] && isFlatZ[bIdx];
      if (flatBoth) {
        if (
          Math.abs(flatZ[aIdx] - flatZ[bIdx]) <= 1e-6 &&
          Math.abs(triA.stackRank - triB.stackRank) <= 1e-6
        ) {
          return null;
        }
      }

      let pxA = pxBuf0, pyA = pyBuf0, pxB = pxBuf1, pyB = pyBuf1;
      pxA[0] = sx0Arr[aIdx];
      pyA[0] = sy0Arr[aIdx];
      pxA[1] = sx1Arr[aIdx];
      pyA[1] = sy1Arr[aIdx];
      pxA[2] = sx2Arr[aIdx];
      pyA[2] = sy2Arr[aIdx];
      let nPts = 3;
      cbx[0] = sx0Arr[bIdx]; cby[0] = sy0Arr[bIdx];
      cbx[1] = sx1Arr[bIdx]; cby[1] = sy1Arr[bIdx];
      cbx[2] = sx2Arr[bIdx]; cby[2] = sy2Arr[bIdx];

      for (let k = 0; k < 3; k++) {
        const axC = cbx[k], ayC = cby[k];
        const kn = k === 2 ? 0 : k + 1;
        const ex = cbx[kn] - axC;
        const ey = cby[kn] - ayC;
        let outN = 0;
        for (let idxP = 0; idxP < nPts; idxP++) {
          const nxtP = idxP + 1 === nPts ? 0 : idxP + 1;
          const cxP = pxA[idxP], cyP = pyA[idxP];
          const nxP = pxA[nxtP], nyP = pyA[nxtP];
          const dCur = ex * (cyP - ayC) - ey * (cxP - axC);
          const dNxt = ex * (nyP - ayC) - ey * (nxP - axC);
          if (dCur >= -1e-9) {
            pxB[outN] = cxP;
            pyB[outN] = cyP;
            outN += 1;
            if (dNxt < -1e-9) {
              const tv = dCur / (dCur - dNxt);
              pxB[outN] = cxP + tv * (nxP - cxP);
              pyB[outN] = cyP + tv * (nyP - cyP);
              outN += 1;
            }
          } else if (dNxt >= -1e-9) {
            const tv = dCur / (dCur - dNxt);
            pxB[outN] = cxP + tv * (nxP - cxP);
            pyB[outN] = cyP + tv * (nyP - cyP);
            outN += 1;
          }
        }
        nPts = outN;
        if (nPts < 3) return null;
        const tpx = pxA; pxA = pxB; pxB = tpx;
        const tpy = pyA; pyA = pyB; pyB = tpy;
      }

      let area2 = 0.0, ovCx = 0.0, ovCy = 0.0;
      for (let idxP = 0; idxP < nPts; idxP++) {
        const nxtP = idxP + 1 === nPts ? 0 : idxP + 1;
        const px0 = pxA[idxP], py0 = pyA[idxP];
        const px1 = pxA[nxtP], py1 = pyA[nxtP];
        const cr = px0 * py1 - px1 * py0;
        area2 += cr;
        ovCx += (px0 + px1) * cr;
        ovCy += (py0 + py1) * cr;
      }
      if (Math.abs(area2) < MIN_OVERLAP_AREA2) return null;

      if (flatBoth) {
        const fzA = flatZ[aIdx];
        const fzB = flatZ[bIdx];
        const offDiff = fzA - fzB;
        const vsgn = camPz - 0.5 * (fzA + fzB);
        const dn = offDiff * (vsgn >= 0.0 ? 1.0 : -1.0);
        if (Math.abs(dn) > 1e-6) {
          return [dn > 0.0 ? -1 : 1, SCC_TIER_PLANE, round6(Math.abs(dn))];
        }
        if (Math.abs(triA.stackRank - triB.stackRank) > 1e-6) {
          return [triA.stackRank < triB.stackRank ? 1 : -1, SCC_TIER_TIE, SCC_TIE_STACK_RANK];
        }
        return null;
      }

      const ovX = ovCx / (3.0 * area2);
      const ovY = ovCy / (3.0 * area2);
      const rayU = (ovX - camCx) / camFocal;
      const rayV = (camCy - ovY) / camFocal;
      const rx = camFx + rayU * camRx + rayV * camUx;
      const ry = camFy + rayU * camRy + rayV * camUy;
      const rz = camFz + rayU * camRz + rayV * camUz;

      let du = null;
      if (planeOk[aIdx]) {
        const denU = rx * pnxArr[aIdx] + ry * pnyArr[aIdx] + rz * pnzArr[aIdx];
        if (Math.abs(denU) >= 1e-9) du = pnumArr[aIdx] / denU;
      }
      let dv = null;
      if (planeOk[bIdx]) {
        const denV = rx * pnxArr[bIdx] + ry * pnyArr[bIdx] + rz * pnzArr[bIdx];
        if (Math.abs(denV) >= 1e-9) dv = pnumArr[bIdx] / denV;
      }

      if (du !== null && dv !== null && du > 0.0 && dv > 0.0 && Math.abs(du - dv) > OVERLAP_DEPTH_EPS) {
        return [du > dv ? 1 : -1, SCC_TIER_RAY, round6(Math.abs(du - dv))];
      }

      if (triA.planeNormal !== null && triB.planeNormal !== null) {
        const nRef = triA.planeNormal;
        const ndot =
          nRef[0] * triB.planeNormal[0] +
          nRef[1] * triB.planeNormal[1] +
          nRef[2] * triB.planeNormal[2];
        if (Math.abs(ndot) > COPLANAR_NORMAL_DOT) {
          const cu = rawItems[aIdx].centroid;
          const cv = rawItems[bIdx].centroid;
          const mid0 = 0.5 * (cu[0] + cv[0]);
          const mid1 = 0.5 * (cu[1] + cv[1]);
          const mid2 = 0.5 * (cu[2] + cv[2]);
          const vsgn = nRef[0] * (camPx - mid0) + nRef[1] * (camPy - mid1) + nRef[2] * (camPz - mid2);
          const offDiff =
            Math.abs(ndot) > 1.0 - 1e-6 && triA.planeOffset !== null && triB.planeOffset !== null
              ? triA.planeOffset - (ndot >= 0.0 ? triB.planeOffset : -triB.planeOffset)
              : ((cu[0] - cv[0]) * nRef[0] + (cu[1] - cv[1]) * nRef[1] + (cu[2] - cv[2]) * nRef[2]);
          const dn = offDiff * (vsgn >= 0.0 ? 1.0 : -1.0);
          if (Math.abs(dn) > 1e-6) {
            return [dn > 0.0 ? -1 : 1, SCC_TIER_PLANE, round6(Math.abs(dn))];
          }
        }
      }

      if (triA.drawPass !== triB.drawPass) {
        return [triA.drawPass < triB.drawPass ? 1 : -1, SCC_TIER_TIE, SCC_TIE_DRAW_PASS];
      }
      if (Math.abs(triA.stackRank - triB.stackRank) > 1e-6) {
        return [triA.stackRank < triB.stackRank ? 1 : -1, SCC_TIER_TIE, SCC_TIE_STACK_RANK];
      }
      return null;
    };

    if (gx0 < Infinity) {
      const invGw = 32.0 / Math.max(1e-6, gx1 - gx0);
      const invGh = 32.0 / Math.max(1e-6, gy1 - gy0);
      const cx0Arr = new Int32Array(m);
      const cy0Arr = new Int32Array(m);
      const buckets = Array.from({ length: 1024 }, () => []);
      for (let i = 0; i < m; i++) {
        if (!triOk[i]) continue;
        const cx0 = Math.max(0, Math.min(31, Math.floor((x0Arr[i] - gx0) * invGw)));
        const cx1 = Math.max(0, Math.min(31, Math.floor((x1Arr[i] - gx0) * invGw)));
        const cy0 = Math.max(0, Math.min(31, Math.floor((y0Arr[i] - gy0) * invGh)));
        const cy1 = Math.max(0, Math.min(31, Math.floor((y1Arr[i] - gy0) * invGh)));
        cx0Arr[i] = cx0;
        cy0Arr[i] = cy0;
        for (let cy = cy0; cy <= cy1; cy++) {
          const rowOff = cy * 32;
          for (let cx = cx0; cx <= cx1; cx++) {
            buckets[rowOff + cx].push(i);
          }
        }
      }

      for (let cy = 0; cy < 32; cy++) {
        const rowOff = cy * 32;
        for (let cx = 0; cx < 32; cx++) {
          const bkt = buckets[rowOff + cx];
          const blen = bkt.length;
          if (blen < 2) continue;
          for (let ai = 0; ai < blen; ai++) {
            const u = bkt[ai];
            const ux0 = x0Arr[u];
            const ux1 = x1Arr[u];
            const uy0 = y0Arr[u];
            const uy1 = y1Arr[u];
            const ucx0 = cx0Arr[u];
            const ucy0 = cy0Arr[u];
            for (let bi = ai + 1; bi < blen; bi++) {
              const v = bkt[bi];
              if ((cx0Arr[v] > ucx0 ? cx0Arr[v] : ucx0) !== cx) continue;
              if ((cy0Arr[v] > ucy0 ? cy0Arr[v] : ucy0) !== cy) continue;
              if (
                ux1 <= x0Arr[v] + BBOX_OVERLAP_PAD ||
                x1Arr[v] <= ux0 + BBOX_OVERLAP_PAD ||
                uy1 <= y0Arr[v] + BBOX_OVERLAP_PAD ||
                y1Arr[v] <= uy0 + BBOX_OVERLAP_PAD
              ) {
                continue;
              }
              const clsRes = classifyOverlapPair(u, v);
              if (clsRes !== null) {
                if (clsRes[0] > 0) adj[u].push(v);
                else adj[v].push(u);
              }
            }
          }
        }
      }
    }

    for (let i = 0; i < m; i++) {
      if (adj[i].length > 1) adj[i].sort((a, b) => a - b);
    }

    const sccs = tarjanSccsJS(m, adj);
    const compPos = new Int32Array(m).fill(-1);

    const orderCyclicSccJS = (comp) => {
      const k = comp.length;
      for (let li = 0; li < k; li++) compPos[comp[li]] = li;
      const subAdj = Array.from({ length: k }, () => []);
      const intEdges = [];
      for (let lu = 0; lu < k; lu++) {
        const uOrig = comp[lu];
        const outLu = subAdj[lu];
        const nbrs = adj[uOrig];
        for (let vi = 0; vi < nbrs.length; vi++) {
          const vOrig = nbrs[vi];
          const lv = compPos[vOrig];
          if (lv >= 0) {
            outLu.push(lv);
            const aIdx = uOrig < vOrig ? uOrig : vOrig;
            const bIdx = uOrig < vOrig ? vOrig : uOrig;
            const clsRes = classifyOverlapPair(aIdx, bIdx);
            const tier = clsRes !== null ? clsRes[1] : SCC_TIER_TIE;
            const sep = clsRes !== null ? clsRes[2] : SCC_TIE_STACK_RANK;
            intEdges.push([tier, sep, uOrig, vOrig, lu, lv]);
          }
        }
      }
      for (let li = 0; li < k; li++) compPos[comp[li]] = -1;

      const locScc = new Int32Array(k);
      const droppedEdge = new Uint8Array(intEdges.length);
      const maxPeel = Math.min(intEdges.length, SCC_MAX_PEEL_EDGES);
      for (let stepIdx = 0; stepIdx <= maxPeel; stepIdx++) {
        const subSccs = tarjanSccsJS(k, subAdj);
        locScc.fill(-1);
        let cycId = 0;
        for (let si = 0; si < subSccs.length; si++) {
          const sc = subSccs[si];
          if (sc.length > 1) {
            for (let li = 0; li < sc.length; li++) locScc[sc[li]] = cycId;
            cycId += 1;
          }
        }
        if (cycId === 0) {
          const orderLoc = kahnOrderJS(k, subAdj, null);
          if (orderLoc.length !== k) return comp;
          const mapped = new Array(k);
          for (let i = 0; i < k; i++) mapped[i] = comp[orderLoc[i]];
          return mapped;
        }
        let bestEi = -1;
        let bestEdge = null;
        for (let ei = 0; ei < intEdges.length; ei++) {
          if (droppedEdge[ei]) continue;
          const cand = intEdges[ei];
          const lu = cand[4], lv = cand[5];
          const cu = locScc[lu];
          if (cu >= 0 && cu === locScc[lv]) {
            const tier = cand[0], sep = cand[1], uOrig = cand[2], vOrig = cand[3];
            if (
              bestEdge === null ||
              tier < bestEdge[0] ||
              (tier === bestEdge[0] && (
                sep < bestEdge[1] ||
                (sep === bestEdge[1] && (uOrig < bestEdge[2] || (uOrig === bestEdge[2] && vOrig < bestEdge[3])))
              ))
            ) {
              bestEdge = cand;
              bestEi = ei;
            }
          }
        }
        if (bestEdge === null) break;
        droppedEdge[bestEi] = 1;
        const dropLu = bestEdge[4], dropLv = bestEdge[5];
        const remIdx = subAdj[dropLu].indexOf(dropLv);
        if (remIdx >= 0) subAdj[dropLu].splice(remIdx, 1);
      }
      return comp;
    };

    const numScc = sccs.length;
    const compOf = new Int32Array(m);
    const compKey = new Int32Array(numScc);
    for (let cid = 0; cid < numScc; cid++) {
      let comp = sccs[cid];
      compKey[cid] = comp[0];
      if (comp.length > 1) {
        comp = orderCyclicSccJS(comp);
        sccs[cid] = comp;
      }
      for (let k = 0; k < comp.length; k++) {
        compOf[comp[k]] = cid;
      }
    }
    const dagAdj = Array.from({ length: numScc }, () => []);
    const seenMark = new Int32Array(numScc).fill(-1);
    for (let cid = 0; cid < numScc; cid++) {
      const comp = sccs[cid];
      const outList = dagAdj[cid];
      for (let k = 0; k < comp.length; k++) {
        const nbrs = adj[comp[k]];
        for (let r = 0; r < nbrs.length; r++) {
          const cw = compOf[nbrs[r]];
          if (cw !== cid && seenMark[cw] !== cid) {
            seenMark[cw] = cid;
            outList.push(cw);
          }
        }
      }
    }
    const orderedCids = kahnOrderJS(numScc, dagAdj, compKey);
    const result = new Array(m);
    let outIdx = 0;
    for (let oi = 0; oi < orderedCids.length; oi++) {
      const comp = sccs[orderedCids[oi]];
      for (let cIdx = 0; cIdx < comp.length; cIdx++) {
        result[outIdx++] = rawItems[comp[cIdx]];
      }
    }
    return result;
  }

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
    globalThis.__FP_EXPORT_3D__ = {
      buildStep3DSceneJS,
      compareCollapsePoses,
      // Test harness only. Both views use the same dense corner numbering.
      matchRigidFaces,
      getRigidFaces(d, si) {
        const views = _MC_CACHE.get(getGuideStates(d)[si]).get(getGuideSteps(d)[si]);
        return views.values().next().value.rigidFaces;
      },
      getPanelConstraints(d, si) {
        const views = _MC_CACHE.get(getGuideStates(d)[si]).get(getGuideSteps(d)[si]);
        return views.values().next().value.panels;
      },
      relaxMcVerticesPbdJS, MC_CORRIDOR_BOUND_PASSES, MC_CP_POST_GS_MAX_STAT_PASSES,
      sortSceneTrisJS,
      lookAtCameraJS,
      fitCamera3DJS,
      triOverlapCentroid2DJS,
      rayDepthAtScreenPtJS,
      buildTopoAdjJS,
      computeStructuralEdgesJS,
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

  const PINNED_PYODIDE_ORIGIN_PATH = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";

  class WasmCancelledError extends Error {
    constructor(message) {
      super(message || "Cancelled by user.");
      this.name = "WasmCancelledError";
      this.isCancellation = true;
      this.fallbackEligible = false;
    }
  }

  function normalizePyodideUrl(url) {
    const s = String(url || "").trim();
    if (!s) return "";
    return s.endsWith("/") ? s : s + "/";
  }

  function originAndDirPath(urlObj) {
    const path = urlObj.pathname.endsWith("/") ? urlObj.pathname : urlObj.pathname + "/";
    return urlObj.origin + path;
  }

  function validatePyodideUrl(rawOverrideUrl, manifestPyodideUrl, baseUrl) {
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

    const effectiveBase = isResolvableBaseUrl(baseUrl)
      ? baseUrl
      : (typeof window !== "undefined" && window.location ? window.location.href : "");
    const resolveWithBase = (relOrAbs) => {
      if (/^[a-z][a-z0-9+.-]*:/i.test(relOrAbs)) return relOrAbs;
      return isResolvableBaseUrl(effectiveBase) ? new URL(relOrAbs, effectiveBase).href : resolvePageUrl(relOrAbs);
    };
    const resolved = normalizePyodideUrl(resolveWithBase(normalized));
    if (!/^[a-z][a-z0-9+.-]*:/i.test(resolved)) {
      // Relative local path inside a base-less srcdoc preview (only allowed if it equals manifestPyodideUrl or same-path)
      if (!hasOverride || normalized === normalizePyodideUrl(manifestPyodideUrl)) {
        return normalized;
      }
      const err = new Error(`Blocked untrusted ?pyodide= URL in srcdoc context: ${rawOverrideUrl}`);
      err.fallbackEligible = false;
      throw err;
    }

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
    if (isResolvableBaseUrl(effectiveBase)) {
      try {
        baseOrigin = new URL(effectiveBase).origin;
      } catch (_) {
        baseOrigin = "null";
      }
    }

    let manifestKey = "";
    const resolvedManifestIdx = normalizePyodideUrl(resolveWithBase(normalizePyodideUrl(manifestPyodideUrl)));
    if (resolvedManifestIdx && /^[a-z][a-z0-9+.-]*:/i.test(resolvedManifestIdx)) {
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
    const rawIndexUrl = normalizePyodideUrl(requestedPyodideUrl) || normalizePyodideUrl(manifest.pyodide_index_url);
    const resolvedIndexUrl = validatePyodideUrl(requestedPyodideUrl, manifest.pyodide_index_url, resolvePageUrl("./"));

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
    const myCancelSeq = state.wasmCancelSeq;
    state.wasmLoading = true;
    updateRuntimeUi();
    const isCancelledNow = (err) =>
      Boolean((err && err.isCancellation) || myCancelSeq !== state.wasmCancelSeq || state.engineMode !== "wasm");
    try {
      const pyodideUrl = getUrlQueryParam("pyodide") || "";
      const baseUrl = resolvePageUrl("./");
      const forceMainThread =
        getUrlQueryParam("wasm_main_thread") === "1" || typeof Worker === "undefined";
      const bundle = await preloadWasmBundle();
      if (isCancelledNow(null)) {
        throw new WasmCancelledError();
      }
      validatePyodideUrl(pyodideUrl, bundle.manifest.pyodide_index_url, baseUrl);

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
            if (isCancelledNow(err)) {
              throw err && err.isCancellation ? err : new WasmCancelledError();
            }
            if (err && err.fallbackEligible && !state.wasmWorkerIsBlob) {
              terminateWasmWorker("Retrying WASM worker in Blob mode...", { fallbackEligible: true });
              if (isCancelledNow(null)) {
                throw new WasmCancelledError();
              }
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
        } catch (workerErr) {
          if (isCancelledNow(workerErr)) {
            throw workerErr && workerErr.isCancellation ? workerErr : new WasmCancelledError();
          }
          if (!workerErr || !workerErr.fallbackEligible) {
            throw workerErr;
          }
          terminateWasmWorker("Switching to main-thread WASM...", { fallbackEligible: true });
          if (isCancelledNow(null)) {
            throw new WasmCancelledError();
          }
          state.wasmLoading = true;
          updateRuntimeUi();
          showStatus("Web Worker unavailable; loading Pyodide on main thread…", { active: true });
          await initMainThreadWasm(bundle, pyodideUrl);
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
        const params = {
          title: inputTitle.value || "FoldingPuzzle",
          difficulty: state.difficulty,
          grid_size: gridW,
          grid_h: gridH,
          target_size: targetW,
          target_h: targetH,
          seed: inputSeed.value.trim(),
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

  let _cachedScene3D = null;
  let _cachedSorted3D = null;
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

    const compare = compareCollapsePoses(getGuideSteps(d)[state.simStep]);
    collapsePoses.hidden = !compare;
    range3dProgress.hidden = compare;
    lbl3dProgress.parentElement.hidden = compare;
    if (compare) {
      collapseBefore.setAttribute("aria-pressed", String(!afterCollapse));
      collapseAfter.setAttribute("aria-pressed", String(afterCollapse));
    }
    const progress = compare ? Number(afterCollapse) : state.progress3d;
    let scene;
    if (
      _cachedScene3D &&
      _cachedScene3D.d === d &&
      _cachedScene3D.simStep === state.simStep &&
      _cachedScene3D.progress3d === progress &&
      _cachedScene3D.flipBack === state.flipBack
    ) {
      scene = _cachedScene3D.scene;
    } else {
      scene = buildStep3DSceneJS(d, state.simStep, progress, state.flipBack);
      _cachedScene3D = {
        d,
        simStep: state.simStep,
        progress3d: progress,
        flipBack: state.flipBack,
        scene,
      };
    }
    state.lastAutoAz = scene.azimuthDeg;
    state.lastAutoEl = scene.elevationDeg;
    const azDeg = state.userOrbited3d ? state.camAz : scene.azimuthDeg;
    const elDeg = state.userOrbited3d ? state.camEl : scene.elevationDeg;
    const cam = fitCamera3DJS(scene, W, H, azDeg, elDeg);
    const proj = (p) => cam.project(p);

    // Background + perspective tabletop grid
    const simPalette = getSimCanvasPalette(isDarkTheme());
    ctx.fillStyle = simPalette.canvasBg;
    ctx.fillRect(0, 0, W, H);
    const tQuad = [proj([0, 0, 0]), proj([gw, 0, 0]), proj([gw, gh, 0]), proj([0, gh, 0])];
    ctx.beginPath();
    ctx.moveTo(tQuad[0][0], tQuad[0][1]);
    for (let k = 1; k < 4; k++) ctx.lineTo(tQuad[k][0], tQuad[k][1]);
    ctx.closePath();
    ctx.fillStyle = simPalette.tableFill;
    ctx.fill();
    for (let k = 0; k <= gw; k++) {
      const isB = k === 0 || k === gw;
      ctx.strokeStyle = isB ? simPalette.tableBorder : simPalette.tableGrid;
      ctx.lineWidth = isB ? 1.8 : 1;
      const a = proj([k, 0, 0]), b = proj([k, gh, 0]);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    for (let k = 0; k <= gh; k++) {
      const isB = k === 0 || k === gh;
      ctx.strokeStyle = isB ? simPalette.tableBorder : simPalette.tableGrid;
      ctx.lineWidth = isB ? 1.8 : 1;
      const c = proj([0, k, 0]), dd = proj([gw, k, 0]);
      ctx.beginPath(); ctx.moveTo(c[0], c[1]); ctx.lineTo(dd[0], dd[1]); ctx.stroke();
    }

    // Cast drop shadows on tabletop Z=0 (batched single fill; skipped while scrubbing heavy meshes)
    const skipHeavyShadow = (state.dragging3d || state.scrubbing3d) && scene.tris.length > HEAVY_MESH_TRI_LIMIT;
    if (!skipHeavyShadow) {
      ctx.fillStyle = simPalette.shadowFill;
      ctx.beginPath();
      for (let i = 0; i < scene.tris.length; i++) {
        const vs = scene.tris[i].verts3d;
        const sp0 = proj([vs[0][0] + 0.16 * vs[0][2], vs[0][1] + 0.22 * vs[0][2], 0]);
        const sp1 = proj([vs[1][0] + 0.16 * vs[1][2], vs[1][1] + 0.22 * vs[1][2], 0]);
        const sp2 = proj([vs[2][0] + 0.16 * vs[2][2], vs[2][1] + 0.22 * vs[2][2], 0]);
        ctx.moveTo(sp0[0], sp0[1]);
        ctx.lineTo(sp1[0], sp1[1]);
        ctx.lineTo(sp2[0], sp2[1]);
        ctx.closePath();
      }
      ctx.fill();
    }

    // Single-pass painter depth sorting (cached for identical scene+camera) + inline tuck arc insertion
    const lightDir = vNorm3([-0.42, -0.48, 0.77]);
    let sorted;
    if (
      _cachedSorted3D &&
      _cachedSorted3D.scene === scene &&
      _cachedSorted3D.W === W &&
      _cachedSorted3D.H === H &&
      _cachedSorted3D.azDeg === azDeg &&
      _cachedSorted3D.elDeg === elDeg
    ) {
      sorted = _cachedSorted3D.sorted;
    } else {
      sorted = sortSceneTrisJS(scene, cam);
      _cachedSorted3D = { scene, W, H, azDeg, elDeg, sorted };
    }
    const lw = Math.max(2.2, W / 180);
    const tuckUnderLifted = Boolean(scene.liftArrow3d && scene.motionArc3d);
    let arc2dTuck = null;
    let arcInsertIdx = -1;
    if (tuckUnderLifted) {
      arc2dTuck = scene.motionArc3d.map((p) => proj(p));
      const padA = lw + 2.0;
      let ax0 = Infinity, ax1 = -Infinity, ay0 = Infinity, ay1 = -Infinity;
      for (let k = 0; k < arc2dTuck.length; k++) {
        const ax = arc2dTuck[k][0], ay = arc2dTuck[k][1];
        if (ax < ax0) ax0 = ax;
        if (ax > ax1) ax1 = ax;
        if (ay < ay0) ay0 = ay;
        if (ay > ay1) ay1 = ay;
      }
      ax0 -= padA; ax1 += padA; ay0 -= padA; ay1 += padA;
      let firstLifted = -1;
      for (let idxP = 0; idxP < sorted.length; idxP++) {
        const it = sorted[idxP];
        if (!it.tri.isLiftedPocket) continue;
        if (firstLifted < 0) firstLifted = idxP;
        const [s0, s1, s2] = it.screenPts;
        const sx0 = Math.min(s0[0], s1[0], s2[0]);
        const sx1 = Math.max(s0[0], s1[0], s2[0]);
        const sy0 = Math.min(s0[1], s1[1], s2[1]);
        const sy1 = Math.max(s0[1], s1[1], s2[1]);
        if (sx1 >= ax0 && sx0 <= ax1 && sy1 >= ay0 && sy0 <= ay1) {
          arcInsertIdx = idxP;
          break;
        }
      }
      if (arcInsertIdx < 0) {
        arcInsertIdx = firstLifted >= 0 ? firstLifted : sorted.length;
      }
    }

    // Subtle vertical fold-spine strips at t > 0.5 for hinged folds
    if (
      scene.t > 0.5 &&
      scene.step &&
      ["weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"].includes(scene.step.fold_type)
    ) {
      const topoR = getTopoAdjCachedJS(getGuideStates(d)[0]);
      const triMap = new Map(scene.tris.map((tr) => [tr.tri_id, tr]));
      ctx.save();
      ctx.fillStyle = "rgba(216, 223, 232, 0.92)";
      for (let i = 0; i < scene.tris.length; i++) {
        const triA = scene.tris[i];
        if (!triA.isMoving) continue;
        const nbs = topoR.adj[triA.tri_id] || [];
        for (let j = 0; j < nbs.length; j++) {
          const triB = triMap.get(nbs[j]);
          if (!triB || triB.isMoving) continue;
          const sharedPts = [];
          for (let aIdx = 0; aIdx < triA.verts3d.length; aIdx++) {
            const pa = triA.verts3d[aIdx];
            for (let bIdx = 0; bIdx < triB.verts3d.length; bIdx++) {
              const pb = triB.verts3d[bIdx];
              if (Math.hypot(pa[0] - pb[0], pa[1] - pb[1]) < 1e-4 && Math.abs(pa[2] - pb[2]) > 1e-4) {
                sharedPts.push([pa, pb]);
                break;
              }
            }
          }
          if (sharedPts.length >= 2) {
            const [pa0, pb0] = sharedPts[0];
            const [pa1, pb1] = sharedPts[sharedPts.length - 1];
            const qPts = [proj(pa0), proj(pa1), proj(pb1), proj(pb0)];
            ctx.beginPath();
            ctx.moveTo(qPts[0][0], qPts[0][1]);
            for (let k = 1; k < 4; k++) ctx.lineTo(qPts[k][0], qPts[k][1]);
            ctx.closePath();
            ctx.fill();
          }
        }
      }
      ctx.restore();
    }

    for (let idxP = 0; idxP < sorted.length; idxP++) {
      if (arc2dTuck && idxP === arcInsertIdx) {
        drawCurved3DArrowJS(ctx, arc2dTuck, scene.stepVis ? scene.stepVis.stroke : "#059669", lw + 1.2);
      }
      const { tri, s0, s1, s2, centroid } = sorted[idxP];
      const [p0, p1, p2] = tri.verts3d;
      const area2 = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1]);
      if (Math.abs(area2) < 0.35) continue;

      const normal = vNorm3(vCross3(vSub3(p1, p0), vSub3(p2, p0)));
      const viewV = vNorm3(vSub3(cam.pos, centroid));
      const ndotv = vDot3(normal, viewV);
      const sideAAlongN = tri.preWindingZ * tri.preNz > 0;
      const sideAVis = sideAAlongN ? ndotv > 0 : ndotv < 0;
      const orientN = ndotv >= 0 ? normal : [-normal[0], -normal[1], -normal[2]];
      const diff = Math.max(0, vDot3(orientN, lightDir));
      const shade = 0.72 + 0.30 * diff;

      const dstTri = [[s0[0], s0[1]], [s1[0], s1[1]], [s2[0], s2[1]]];
      const tintColor =
        (tri.isMoving && scene.stepVis && !state.flipBack)
          ? scene.stepVis.tint
          : (
              tri.isLiftedPocket &&
              scene.step &&
              (scene.step.fold_type === "weave_tuck" || scene.step.fold_type === "pocket_tuck") &&
              !state.flipBack
            )
            ? "rgba(255, 255, 255, 0.086)"
            : null;

      if (sideAVis) {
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

        const u0x = tri.uv2x[0][0] * imgUnit2xX, u0y = tri.uv2x[0][1] * imgUnit2xY;
        const u1x = tri.uv2x[1][0] * imgUnit2xX, u1y = tri.uv2x[1][1] * imgUnit2xY;
        const u2x = tri.uv2x[2][0] * imgUnit2xX, u2y = tri.uv2x[2][1] * imgUnit2xY;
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

      // Draw only structural outer/crease/grid borders (suppress internal diagonal facet cracks)
      const spts = [dstTri[0], dstTri[1], dstTri[2]];
      const be = tri.borderEdges;
      if (be[0] || be[1] || be[2]) {
        ctx.strokeStyle = (tri.isMoving || tri.pocketSide !== 0) ? "rgba(51, 65, 85, 0.65)" : "rgba(71, 85, 105, 0.45)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (let k = 0; k < 3; k++) {
          if (be[k]) {
            const aPt = spts[k];
            const bPt = spts[(k + 1) % 3];
            ctx.moveTo(aPt[0], aPt[1]);
            ctx.lineTo(bPt[0], bPt[1]);
          }
        }
        ctx.stroke();
      }
    }
    if (arc2dTuck && arcInsertIdx >= sorted.length) {
      drawCurved3DArrowJS(ctx, arc2dTuck, scene.stepVis ? scene.stepVis.stroke : "#059669", lw + 1.2);
    }

    // 3D creases mapped onto folded surface
    const isMvColored = scene.step && ["cp_collapse", "weave_tuck", "miter_squash", "twist"].includes(scene.step.fold_type);
    for (let i = 0; i < scene.creases3d.length; i++) {
      const [p03d, p13d, pol] = scene.creases3d[i];
      const q0 = proj(p03d);
      const q1 = proj(p13d);
      const segCol = isMvColored
        ? (pol === "V" ? "rgba(29, 78, 216, 0.94)" : "rgba(190, 18, 60, 0.94)")
        : (scene.stepVis ? scene.stepVis.stroke : "#1D4ED8");
      draw3DDashedLineJS(ctx, q0, q1, segCol, lw, pol === "V");
    }

    // 3D curved motion/tuck arrow (when not already drawn behind lifted flap) + upward LIFT arrow
    if (scene.motionArc3d && !tuckUnderLifted) {
      const arc2d = scene.motionArc3d.map((p) => proj(p));
      drawCurved3DArrowJS(ctx, arc2d, scene.stepVis ? scene.stepVis.stroke : "#1D4ED8", lw + 1.2);
    }
    if (scene.liftArrow3d) {
      const la0 = proj(scene.liftArrow3d[0]);
      const la1 = proj(scene.liftArrow3d[1]);
      const mid = [0.5 * (la0[0] + la1[0]), 0.5 * (la0[1] + la1[1])];
      drawCurved3DArrowJS(ctx, [la0, mid, la1], "rgba(15, 118, 110, 0.94)", Math.max(2.2, lw));
    }

    // Header badge
    ctx.save();
    ctx.font = "600 13px 'JetBrains Mono', monospace";
    ctx.fillStyle = simPalette.headerBadge;
    const viewMode = scene.foldsUnder ? "3D UNDERSIDE" : "3D VIEW";
    const stepTag = scene.step
      ? `STEP ${scene.step.step_index} (${scene.stepVis.tag})`
      : `SOLVED (${tw}×${th})`;
    const pose = compare ? (afterCollapse ? "AFTER" : "BEFORE") : `${Math.round(scene.t * 100)}%`;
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
      const isHeavy = Boolean(_cachedScene3D && _cachedScene3D.scene && _cachedScene3D.scene.tris.length > HEAVY_MESH_TRI_LIMIT);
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
    const isHeavy = Boolean(_cachedScene3D && _cachedScene3D.scene && _cachedScene3D.scene.tris.length > HEAVY_MESH_TRI_LIMIT);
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
  initSamplesAndEngine().then(() => generatePuzzle());
})();
