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
  const HINGED_FOLD_TYPES_3D = new Set(["weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"]);
  const DEFAULT_PROGRESS_3D = {
    weave_tuck: 0.28,
    pocket_tuck: 0.36,
    inside_reverse: 0.42,
    miter_squash: 0.35,
    squash: 0.38,
    swivel: 0.38,
    waterbomb: 0.40,
    sink: 0.42,
    twist: 0.42,
    cp_collapse: 0.38,
  };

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
        const t1 = lst[0];
        const t2 = lst[1];
        edges.push([t1, t2]);
        adj[t1].push(t2);
        adj[t2].push(t1);
      }
    });
    return { adj, edges };
  }

  function computeStructuralEdgesJS(stateArr, subgrid) {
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

  function getMultiCreaseCacheJS(d, simStep, preState, postState, step, movingSet, hPre, hPost, undersideView) {
    if (!d._mcCache) d._mcCache = new Map();
    const cacheKey = `${simStep}:${undersideView ? 1 : 0}`;
    if (d._mcCache.has(cacheKey)) return d._mcCache.get(cacheKey);

    const n = d.grid_size;
    const sub = Math.max(1, d.subgrid || 1);
    const scale2x = 2.0 * sub;
    const numTris = preState.length;
    const gStates = getGuideStates(d);
    const step0 = gStates[0];
    if (!d._topoAdj) d._topoAdj = buildTopoAdjJS(step0);
    const topo = d._topoAdj;
    const maxZPost = postState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);

    const gxFn = (vx2x) => {
      const g = vx2x / scale2x;
      return undersideView ? n - g : g;
    };
    const gyFn = (vy2x) => vy2x / scale2x;
    const zPostFn = (ts) => (undersideView ? maxZPost - ts.z : ts.z);

    const vPreAll = new Array(numTris);
    const vPostAll = new Array(numTris);
    const mot = new Array(numTris);
    for (let tid = 0; tid < numTris; tid++) {
      const v0 = preState[tid].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      const v1 = postState[tid].verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      vPreAll[tid] = v0;
      vPostAll[tid] = v1;

      const dx0 = v0[1][0] - v0[0][0], dy0 = v0[1][1] - v0[0][1];
      const ex0 = v0[2][0] - v0[0][0], ey0 = v0[2][1] - v0[0][1];
      const det = dx0 * ey0 - dy0 * ex0;
      if (Math.abs(det) < 1e-9) {
        mot[tid] = { a: 1, b: 0, c: 0, dd: 1, tx: 0, ty: 0, key: "1,0,0,1,0,0" };
      } else {
        const dx1 = v1[1][0] - v1[0][0], dy1 = v1[1][1] - v1[0][1];
        const ex1 = v1[2][0] - v1[0][0], ey1 = v1[2][1] - v1[0][1];
        const a = Math.round((dx1 * ey0 - ex1 * dy0) / det);
        const b = Math.round((-dx1 * ex0 + ex1 * dx0) / det);
        const c = Math.round((dy1 * ey0 - ey1 * dy0) / det);
        const dd = Math.round((-dy1 * ex0 + ey1 * dx0) / det);
        const tx = Math.round((v1[0][0] - (a * v0[0][0] + b * v0[0][1])) * 1e6) / 1e6;
        const ty = Math.round((v1[0][1] - (c * v0[0][0] + dd * v0[0][1])) * 1e6) / 1e6;
        mot[tid] = { a, b, c, dd, tx, ty, key: `${a},${b},${c},${dd},${tx},${ty}` };
      }
    }

    // Union-Find merging physical vertices on same preState layer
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
      if (ra !== rb) parent[ra] = rb;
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

    // Rigid faces: connected components matching (mot, pre.z, post.z)
    const fid = new Int32Array(numTris).fill(-1);
    const faces = [];
    for (let tid = 0; tid < numTris; tid++) {
      if (fid[tid] !== -1) continue;
      const cid = faces.length;
      const comp = [];
      const queue = [tid];
      fid[tid] = cid;
      const mKey = mot[tid].key;
      const zp0 = preState[tid].z;
      const zq0 = postState[tid].z;
      while (queue.length > 0) {
        const u = queue.pop();
        comp.push(u);
        const nbs = topo.adj[u];
        for (let j = 0; j < nbs.length; j++) {
          const nb = nbs[j];
          if (fid[nb] === -1 && mot[nb].key === mKey && preState[nb].z === zp0 && postState[nb].z === zq0) {
            fid[nb] = cid;
            queue.push(nb);
          }
        }
      }
      faces.push(comp);
    }

    // Fold hemisphere (+1 above, -1 below, 0 stationary) per face
    const postStatZ = new Map();
    for (let tid = 0; tid < numTris; tid++) {
      if (!movingSet.has(tid)) {
        const pk = triPosKey(postState[tid]);
        let arr = postStatZ.get(pk);
        if (!arr) {
          arr = [];
          postStatZ.set(pk, arr);
        }
        arr.push(zPostFn(postState[tid]));
      }
    }
    const faceSide = new Int32Array(faces.length);
    for (let fi = 0; fi < faces.length; fi++) {
      const comp = faces[fi];
      if (!movingSet.has(comp[0])) {
        faceSide[fi] = 0;
        continue;
      }
      if (step.fold_type === "sink") {
        faceSide[fi] = -1;
        continue;
      }
      let above = 0, below = 0;
      for (let j = 0; j < comp.length; j++) {
        const tid = comp[j];
        const sz = postStatZ.get(triPosKey(postState[tid]));
        if (!sz || sz.length === 0) continue;
        const mz = zPostFn(postState[tid]);
        let mx = -Infinity, mn = Infinity, sm = 0;
        for (let k = 0; k < sz.length; k++) {
          if (sz[k] > mx) mx = sz[k];
          if (sz[k] < mn) mn = sz[k];
          sm += sz[k];
        }
        if (mz > mx) above += 1;
        else if (mz < mn) below += 1;
        else if (mz >= sm / sz.length) above += 1;
        else below += 1;
      }
      faceSide[fi] = below > above ? -1 : 1;
    }

    // Detect opposite-side outside-reverse fold creases
    const oppWrapDir = new Map();
    for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
      const [t1, t2] = topo.edges[eIdx];
      if (preState[t1].z !== preState[t2].z && movingSet.has(t1) && movingSet.has(t2)) {
        const f1 = fid[t1], f2 = fid[t2];
        if (faceSide[f1] * faceSide[f2] === -1) {
          const u1 = step0[t1].verts_2x;
          const u2 = step0[t2].verts_2x;
          const sh = [];
          for (let k1 = 0; k1 < 3; k1++) {
            const p = u1[k1];
            for (let k2 = 0; k2 < 3; k2++) {
              if (p[0] === u2[k2][0] && p[1] === u2[k2][1]) {
                sh.push(vPreAll[t1][k1]);
                break;
              }
            }
          }
          if (sh.length >= 2) {
            const ex = sh[1][0] - sh[0][0], ey = sh[1][1] - sh[0][1];
            const em = Math.hypot(ex, ey);
            if (em > 1e-6) {
              let nx = -ey / em, ny = ex / em;
              const v1Pre = vPreAll[t1];
              const c1x = (v1Pre[0][0] + v1Pre[1][0] + v1Pre[2][0]) / 3.0;
              const c1y = (v1Pre[0][1] + v1Pre[1][1] + v1Pre[2][1]) / 3.0;
              const mx = 0.5 * (sh[0][0] + sh[1][0]);
              const my = 0.5 * (sh[0][1] + sh[1][1]);
              if ((mx - c1x) * nx + (my - c1y) * ny < 0.0) {
                nx = -nx;
                ny = -ny;
              }
              oppWrapDir.set(f1, [nx, ny]);
              oppWrapDir.set(f2, [nx, ny]);
            }
          }
        }
      }
    }

    // Co-moving stacked reflection groups & close co-stack candidates
    const mcStackBuckets = new Map();
    const coStackBuckets = new Map();
    movingSet.forEach((tid) => {
      const fi = fid[tid];
      const prePk = triPosKey(preState[tid]);
      const postPk = triPosKey(postState[tid]);
      const fs = faceSide[fi];
      const mcKey = `${prePk}|${fs}|${mot[tid].key}|${oppWrapDir.has(fi) ? 1 : 0}`;
      let mb = mcStackBuckets.get(mcKey);
      if (!mb) {
        mb = [];
        mcStackBuckets.set(mcKey, mb);
      }
      mb.push(tid);

      const csKey = `${prePk}|${postPk}|${fs}`;
      let cb = coStackBuckets.get(csKey);
      if (!cb) {
        cb = [];
        coStackBuckets.set(csKey, cb);
      }
      cb.push(tid);
    });

    const mcStackGroups = [];
    mcStackBuckets.forEach((grp) => {
      if (grp.length < 2) return;
      let mzp = 0, mzq = 0;
      for (let j = 0; j < grp.length; j++) {
        mzp += hPre[grp[j]];
        mzq += hPost[grp[j]];
      }
      mzp /= grp.length;
      mzq /= grp.length;
      if (grp.every((i) => (hPre[i] - mzp) * (mzq - hPost[i]) >= -1e-9)) {
        mcStackGroups.push({ tids: grp, mzp, mzq });
      }
    });

    const coStackCandidates = [];
    coStackBuckets.forEach((grp) => {
      if (grp.length >= 2) coStackCandidates.push(grp);
    });

    // Split pinned moving crease vertices by local (hPre, hPost) stack before PBD
    const statRoots = new Set();
    for (let tid = 0; tid < numTris; tid++) {
      if (movingSet.has(tid)) continue;
      for (let k = 0; k < 3; k++) statRoots.add(rootOf[tid * 3 + k]);
    }
    const pbdRootOf = new Int32Array(rootOf.length);
    pbdRootOf.fill(-1);
    const pinnedRoots = new Set();
    const pinKeyToId = new Map();
    let nextNodeId = rootOf.length;
    movingSet.forEach((tid) => {
      for (let k = 0; k < 3; k++) {
        const vr = rootOf[tid * 3 + k];
        if (statRoots.has(vr)) {
          const pk = `${vr},${hPre[tid]},${hPost[tid]}`;
          let nid = pinKeyToId.get(pk);
          if (nid === undefined) {
            nid = nextNodeId++;
            pinKeyToId.set(pk, nid);
            pinnedRoots.add(nid);
          }
          pbdRootOf[tid * 3 + k] = nid;
        } else {
          pbdRootOf[tid * 3 + k] = vr;
        }
      }
    });

    const vTrisMap = new Map();
    movingSet.forEach((tid) => {
      for (let k = 0; k < 3; k++) {
        const vr = pbdRootOf[tid * 3 + k];
        let lst = vTrisMap.get(vr);
        if (!lst) {
          lst = [];
          vTrisMap.set(vr, lst);
        }
        lst.push({ tid, k, isMov: true });
      }
    });
    const rootsList = [];
    vTrisMap.forEach((lst, vr) => {
      rootsList.push({ vr, isPinned: pinnedRoots.has(vr), entries: lst });
    });

    // Active PBD edges & already-folded crease pairs
    const stride = nextNodeId;
    const edgesMap = new Map();
    movingSet.forEach((tid) => {
      const v0 = vPreAll[tid];
      const vrs = [pbdRootOf[tid * 3], pbdRootOf[tid * 3 + 1], pbdRootOf[tid * 3 + 2]];
      for (let k = 0; k < 3; k++) {
        const av = vrs[k];
        const bv = vrs[(k + 1) % 3];
        if (av === bv || (pinnedRoots.has(av) && pinnedRoots.has(bv))) continue;
        const lo = av < bv ? av : bv;
        const hi = av < bv ? bv : av;
        const ek = lo * stride + hi;
        if (!edgesMap.has(ek)) {
          const k1 = (k + 1) % 3;
          const l0 = Math.hypot(v0[k1][0] - v0[k][0], v0[k1][1] - v0[k][1]);
          edgesMap.set(ek, { a: lo, b: hi, l0 });
        }
      }
    });
    const edgeList = Array.from(edgesMap.values());

    const fpMap = new Map();
    for (let eIdx = 0; eIdx < topo.edges.length; eIdx++) {
      const [t1, t2] = topo.edges[eIdx];
      if (preState[t1].z !== preState[t2].z && movingSet.has(t1) && movingSet.has(t2)) {
        const u1 = step0[t1].verts_2x;
        const u2 = step0[t2].verts_2x;
        for (let k1 = 0; k1 < 3; k1++) {
          for (let k2 = 0; k2 < 3; k2++) {
            if (u1[k1][0] === u2[k2][0] && u1[k1][1] === u2[k2][1]) {
              const va = pbdRootOf[t1 * 3 + k1];
              const vb = pbdRootOf[t2 * 3 + k2];
              if (va !== vb && !(pinnedRoots.has(va) && pinnedRoots.has(vb))) {
                const lo = va < vb ? va : vb;
                const hi = va < vb ? vb : va;
                const ek = lo * stride + hi;
                fpMap.set(ek, {
                  a: lo,
                  b: hi,
                  hp1: hPre[t1],
                  hq1: hPost[t1],
                  hp2: hPre[t2],
                  hq2: hPost[t2],
                });
              }
            }
          }
        }
      }
    }
    const fpList = Array.from(fpMap.values());

    const cache = {
      numTris,
      vPreAll,
      vPostAll,
      mot,
      rootOf: pbdRootOf,
      fid,
      faceSide,
      oppWrapDir,
      mcStackGroups,
      coStackCandidates,
      pinnedRoots,
      rootsList,
      edgeList,
      fpList,
    };
    d._mcCache.set(cacheKey, cache);
    return cache;
  }

  function solveMultiCrease3DJS(d, simStep, preState, postState, step, movingSet, hPre, hPost, gxFn, gyFn, undersideView, t, s, sinT, layerStep, baseHover) {
    const numTris = preState.length;
    if (sinT < 1e-6) {
      const usePost = t >= 0.5;
      const outVerts = new Array(numTris);
      const outPasses = new Int32Array(numTris);
      const outRanks = new Float64Array(numTris);
      const outNormals = new Array(numTris);
      const outPlaneOffsets = new Array(numTris);
      const outCoStacks = new Array(numTris);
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
        outCoStacks[tid] = null;
        if (movingSet.has(tid)) {
          movPts.push(pts[0], pts[1], pts[2]);
        }
      }
      return { outVerts, outPasses, outRanks, outNormals, outPlaneOffsets, outCoStacks, movPts };
    }

    const cache = getMultiCreaseCacheJS(d, simStep, preState, postState, step, movingSet, hPre, hPost, undersideView);
    const { vPreAll, mot, rootOf, fid, faceSide, oppWrapDir, mcStackGroups, coStackCandidates, pinnedRoots, rootsList, edgeList, fpList } = cache;

    const mcMeta = new Array(numTris).fill(null);
    for (let gIdx = 0; gIdx < mcStackGroups.length; gIdx++) {
      const { tids, mzp, mzq } = mcStackGroups[gIdx];
      const zMid = baseHover + ((1.0 - s) * mzp + s * mzq) * layerStep;
      for (let j = 0; j < tids.length; j++) {
        const i = tids[j];
        const dt = (1.0 - s) * (hPre[i] - mzp) + s * (mzq - hPost[i]);
        mcMeta[i] = [zMid, dt];
      }
    }

    const archScale = oppWrapDir.size > 0 ? 0.62 : 0.96;
    const rotZScale = oppWrapDir.size > 0 ? 0.24 : 0.42;
    const th = Math.PI * t;
    const cosTh = Math.cos(th);
    const sinTh = Math.sin(th);

    const evalFacePt = (tid, px0, py0, zRest) => {
      const fi = fid[tid];
      const side = faceSide[fi];
      if (side === 0) return [px0, py0, zRest];
      const { a, b, c, dd, tx, ty } = mot[tid];
      const det = a * dd - b * c;
      const px1 = a * px0 + b * py0 + tx;
      const py1 = c * px0 + dd * py0 + ty;
      if (det === 1) {
        if (a === 1 && b === 0 && c === 0 && dd === 1) {
          const disp = Math.hypot(tx, ty);
          return [px0 + s * tx, py0 + s * ty, zRest + side * 0.12 * disp * sinT];
        }
        const dInv = (1 - a) * (1 - dd) - b * c;
        const cx = ((1 - dd) * tx + b * ty) / dInv;
        const cy = (c * tx + (1 - a) * ty) / dInv;
        const phi = Math.atan2(c, a) * s;
        const rx = px0 - cx, ry = py0 - cy;
        const cp = Math.cos(phi), sp = Math.sin(phi);
        const rxR = rx * cp - ry * sp, ryR = rx * sp + ry * cp;
        const rDist = Math.hypot(rx, ry);
        if (mcMeta[tid] !== null && rDist > 1e-6) {
          const [zMid, dt] = mcMeta[tid];
          const urx = rxR / rDist, ury = ryR / rDist;
          return [
            cx + rxR + dt * layerStep * sinTh * urx,
            cy + ryR + dt * layerStep * sinTh * ury,
            zMid + side * rotZScale * rDist * sinT + dt * layerStep * cosTh,
          ];
        }
        return [cx + rxR, cy + ryR, zRest + side * rotZScale * rDist * sinT];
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
      const ow = oppWrapDir.get(fi);
      if (ow) {
        const [ox, oy] = ow;
        const x3 = fx + glide * s * ux + sd * cosTh * nx + Math.abs(sd) * sinTh * 0.45 * ox;
        const y3 = fy + glide * s * uy + sd * cosTh * ny + Math.abs(sd) * sinTh * 0.45 * oy;
        const z3 = zRest + side * (0.12 + 0.14 * Math.abs(sd)) * sinTh;
        return [x3, y3, z3];
      }
      if (mcMeta[tid] !== null && Math.abs(sd) > 1e-6) {
        const [zMid, dt] = mcMeta[tid];
        const signD = sd >= 0.0 ? 1.0 : -1.0;
        const nLen = Math.hypot(cosTh, archScale * sinTh);
        const nHoriz = (-side * signD * archScale * sinTh) / nLen;
        const nVert = cosTh / nLen;
        const x3 = fx + glide * s * ux + (sd * cosTh + dt * layerStep * nHoriz) * nx;
        const y3 = fy + glide * s * uy + (sd * cosTh + dt * layerStep * nHoriz) * ny;
        const z3 = zMid + side * Math.abs(sd) * sinTh * archScale + dt * layerStep * nVert;
        return [x3, y3, z3];
      }
      return [
        fx + glide * s * ux + sd * cosTh * nx,
        fy + glide * s * uy + sd * cosTh * ny,
        zRest + side * Math.abs(sd) * sinTh * archScale,
      ];
    };

    const pos = new Map();
    for (let rIdx = 0; rIdx < rootsList.length; rIdx++) {
      const { vr, isPinned, entries } = rootsList[rIdx];
      if (isPinned) {
        const e = entries[0];
        const [px0, py0] = vPreAll[e.tid][e.k];
        const zPin = baseHover + ((1.0 - s) * hPre[e.tid] + s * hPost[e.tid]) * layerStep;
        pos.set(vr, [px0, py0, zPin]);
      } else {
        let sx = 0, sy = 0, sz = 0, cnt = 0;
        for (let j = 0; j < entries.length; j++) {
          const e = entries[j];
          const [px0, py0] = vPreAll[e.tid][e.k];
          const zR = baseHover + ((1.0 - s) * hPre[e.tid] + s * hPost[e.tid]) * layerStep;
          const p3 = evalFacePt(e.tid, px0, py0, zR);
          sx += p3[0]; sy += p3[1]; sz += p3[2]; cnt += 1;
        }
        pos.set(vr, [sx / cnt, sy / cnt, sz / cnt]);
      }
    }

    for (let iter = 0; iter < 22; iter++) {
      for (let ei = 0; ei < edgeList.length; ei++) {
        const { a, b, l0 } = edgeList[ei];
        const pa = pos.get(a), pb = pos.get(b);
        const dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
        const distL = Math.hypot(dx, dy, dz);
        if (distL < 1e-9) continue;
        const err = (distL - l0) / distL;
        const wa = pinnedRoots.has(a) ? 0.0 : 1.0;
        const wb = pinnedRoots.has(b) ? 0.0 : 1.0;
        const corr = (0.68 * err) / (wa + wb);
        if (wa) { pa[0] += dx * corr; pa[1] += dy * corr; pa[2] += dz * corr; }
        if (wb) { pb[0] -= dx * corr; pb[1] -= dy * corr; pb[2] -= dz * corr; }
      }
      for (let fi = 0; fi < fpList.length; fi++) {
        const { a, b, hp1, hq1, hp2, hq2 } = fpList[fi];
        const targetD = Math.abs(((1.0 - s) * hp1 + s * hq1) - ((1.0 - s) * hp2 + s * hq2)) * layerStep;
        const dMax = Math.max(layerStep * 0.8, targetD);
        const pa = pos.get(a), pb = pos.get(b);
        const dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2];
        const distL = Math.hypot(dx, dy, dz);
        if (distL <= dMax || distL < 1e-9) continue;
        const err = (distL - dMax) / distL;
        const wa = pinnedRoots.has(a) ? 0.0 : 1.0;
        const wb = pinnedRoots.has(b) ? 0.0 : 1.0;
        const corr = (0.50 * err) / (wa + wb);
        if (wa) { pa[0] += dx * corr; pa[1] += dy * corr; pa[2] += dz * corr; }
        if (wb) { pb[0] -= dx * corr; pb[1] -= dy * corr; pb[2] -= dz * corr; }
      }
    }

    let minZ = Infinity;
    pos.forEach((p) => { if (p[2] < minZ) minZ = p[2]; });
    if (!Number.isFinite(minZ)) minZ = baseHover;
    const hoverLift = Math.max(0.0, 0.05 - minZ);

    const movPtsByTid = new Map();
    const movCentByTid = new Map();
    movingSet.forEach((tid) => {
      const pts = [];
      for (let k = 0; k < 3; k++) {
        const p = pos.get(rootOf[tid * 3 + k]);
        pts.push([p[0], p[1], p[2] + hoverLift]);
      }
      movPtsByTid.set(tid, pts);
      movCentByTid.set(tid, [
        (pts[0][0] + pts[1][0] + pts[2][0]) / 3.0,
        (pts[0][1] + pts[1][1] + pts[2][1]) / 3.0,
        (pts[0][2] + pts[1][2] + pts[2][2]) / 3.0,
      ]);
    });

    const coStackMap = new Map();
    let nextCoStackId = 0;
    for (let gIdx = 0; gIdx < coStackCandidates.length; gIdx++) {
      const grp = coStackCandidates[gIdx];
      let mxC = 0, myC = 0, mzC = 0;
      for (let j = 0; j < grp.length; j++) {
        const c = movCentByTid.get(grp[j]);
        mxC += c[0]; myC += c[1]; mzC += c[2];
      }
      mxC /= grp.length; myC /= grp.length; mzC /= grp.length;
      if (grp.every((i) => {
        const c = movCentByTid.get(i);
        return Math.hypot(c[0] - mxC, c[1] - myC, c[2] - mzC) < 0.25;
      })) {
        const cid = nextCoStackId++;
        for (let j = 0; j < grp.length; j++) coStackMap.set(grp[j], cid);
      }
    }

    const outVerts = new Array(numTris);
    const outPasses = new Int32Array(numTris);
    const outRanks = new Float64Array(numTris);
    const outNormals = new Array(numTris);
    const outPlaneOffsets = new Array(numTris);
    const outCoStacks = new Array(numTris);
    const movPts = [];
    for (let tid = 0; tid < numTris; tid++) {
      const zEff = (1.0 - s) * hPre[tid] + s * hPost[tid];
      if (!movingSet.has(tid)) {
        const zStat = baseHover + hoverLift + zEff * layerStep;
        outVerts[tid] = vPreAll[tid].map(([px0, py0]) => [px0, py0, zStat]);
        outPasses[tid] = 1;
        outRanks[tid] = zEff;
        outNormals[tid] = [0.0, 0.0, 1.0];
        outPlaneOffsets[tid] = zStat;
        outCoStacks[tid] = null;
      } else {
        const pts = movPtsByTid.get(tid);
        outVerts[tid] = pts;
        outPasses[tid] = faceSide[fid[tid]] < 0 ? 0 : 2;
        outRanks[tid] = zEff;
        outNormals[tid] = null;
        outPlaneOffsets[tid] = null;
        const cid = coStackMap.get(tid);
        outCoStacks[tid] = cid === undefined ? null : cid;
        movPts.push(pts[0], pts[1], pts[2]);
      }
    }
    return { outVerts, outPasses, outRanks, outNormals, outPlaneOffsets, outCoStacks, movPts };
  }

  function buildStep3DSceneJS(d, simStep, progress3d, flipBack = false) {
    const gSteps = getGuideSteps(d);
    const gStates = getGuideStates(d);
    const n = d.grid_size;
    const subgrid = Math.max(1, d.subgrid || 1);
    const scale2x = 2.0 * subgrid;

    const preState = gStates[simStep];
    const hasNext = simStep >= 0 && simStep < gSteps.length && simStep + 1 < gStates.length;
    const step = hasNext ? gSteps[simStep] : null;
    const postState = hasNext ? gStates[simStep + 1] : preState;
    const stepVis = step ? stepVisuals(step) : null;
    const step0 = gStates[0];
    if (!d._topoAdj) d._topoAdj = buildTopoAdjJS(step0);
    const topo = d._topoAdj;

    const isAction = Boolean(step && !["precrease", "turn_over", "rotate"].includes(step.fold_type));
    let t = 0.0;
    if (isAction) {
      t = (progress3d === null || progress3d === undefined)
        ? (DEFAULT_PROGRESS_3D[step.fold_type] !== undefined ? DEFAULT_PROGRESS_3D[step.fold_type] : 0.50)
        : Math.max(0.0, Math.min(1.0, Number(progress3d)));
    }
    const s = 0.5 * (1.0 - Math.cos(Math.PI * t));
    const sinT = Math.sin(Math.PI * t);
    const uLate = Math.min(1.0, Math.max(0.0, (t - 0.5) / 0.38));
    const sLate = uLate * uLate * (3.0 - 2.0 * uLate);

    const movingSet = new Set(isAction && step.moved_tri_ids ? step.moved_tri_ids : []);
    const hingeRaw = isAction ? getHingeLineGridJS(step) : null;
    const isHingedFold = Boolean(isAction && hingeRaw !== null && HINGED_FOLD_TYPES_3D.has(step.fold_type));
    const foldsUnder = isHingedFold && !step.valley && step.fold_type !== "inside_reverse";
    const undersideView = isAction
      ? (isHingedFold ? (flipBack ? !foldsUnder : foldsUnder) : Boolean(flipBack))
      : Boolean(flipBack);
    const swingsUp = isAction && isHingedFold
      ? (step.fold_type === "inside_reverse" ? !flipBack : (step.valley ? !undersideView : undersideView))
      : true;
    const zDir = swingsUp ? 1 : -1;

    const maxZPre = preState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);
    const maxZPost = postState.reduce((mx, ts) => (ts.z > mx ? ts.z : mx), 1);

    const gxFn = (vx2x) => {
      const g = vx2x / scale2x;
      return undersideView ? n - g : g;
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

    let hinge = null;
    if (hingeRaw !== null) {
      if (undersideView) {
        hinge = [[n - hingeRaw[0][0], hingeRaw[0][1]], [n - hingeRaw[1][0], hingeRaw[1][1]]];
      } else {
        hinge = hingeRaw;
      }
    }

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
    if (swingsUp && aboveDirect.size > 0 && step && ["weave_tuck", "pocket_tuck", "inside_reverse"].includes(step.fold_type)) {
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
    const layerStep = (!isAction || isHingedFold)
      ? LAYER_STEP_3D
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
    const baseHover = (isHingedFold && !swingsUp) ? (0.12 + maxReach * archZScale * sinT) : BASE_HOVER_3D;

    let preCx = n * 0.5, preCy = n * 0.5, postCx = n * 0.5, postCy = n * 0.5, mdx = 0.0, mdy = 0.0;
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
        let bestY = rYs[0], cntY = -1;
        for (let j = 0; j < rYs.length; j++) {
          const c = (countsY.get(rYs[j]) || 0) + 1;
          countsY.set(rYs[j], c);
          if (c > cntY) { cntY = c; bestY = rYs[j]; }
        }
        const countsX = new Map();
        let bestX = rXs[0], cntX = -1;
        for (let j = 0; j < rXs.length; j++) {
          const c = (countsX.get(rXs[j]) || 0) + 1;
          countsX.set(rXs[j], c);
          if (c > cntX) { cntX = c; bestX = rXs[j]; }
        }
        let bestDiag = null;
        for (const sgn of [1, -1]) {
          const counts = new Map();
          for (let j = 0; j < rXs.length; j++) {
            const cv = Math.round((rXs[j] + sgn * rYs[j]) * 1000) / 1000;
            const cnt = (counts.get(cv) || 0) + 1;
            counts.set(cv, cnt);
            if (!bestDiag || cnt > bestDiag.cnt) bestDiag = { cnt, cVal: cv, sgn };
          }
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
          } else if (bestDiag && bestDiag.cnt >= 3) {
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
    const localLiftRadius = 1.6;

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

    const peelCurve = sinT > 0.0 ? (t <= 0.5 ? Math.pow(sinT, 0.7) : (1.0 - sLate)) : 0.0;
    let peelAmp = 0.0;
    if (swingsUp && liftedPocketSet.size > 0 && isAction) {
      if (step.fold_type === "inside_reverse") peelAmp = 0.55 * peelCurve;
      else peelAmp = (step.fold_type === "weave_tuck" ? 1.15 : 0.95) * peelCurve;
    }

    const layerZ = (activeRank) => baseHover + activeRank * layerStep;
    const restZ = (zpVal, zqVal) => layerZ((1.0 - sLate) * zpVal + sLate * zqVal);

    const innerPocketMov = new Set();
    if (swingsUp && liftedPocketSet.size > 0 && liftedAnchorEdge !== null && hinge !== null) {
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

    const evalLiftedPt = (px, py, zpVal, zqVal) => {
      const [ha, hb] = hinge;
      let z3 = restZ(zpVal, zqVal);
      if (peelAmp > 0.0) {
        if (liftedAnchorEdge !== null) {
          const [akind, aval] = liftedAnchorEdge;
          const dAnchor = akind === "H" ? Math.abs(py - aval) : Math.abs(px - aval);
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          let mouthBias;
          if (pinDist !== null && pinDist > 1e-6) {
            const uPin = Math.max(0.0, 1.0 - Math.abs(sdistH) / pinDist);
            mouthBias = uPin * uPin * (3.0 - 2.0 * uPin);
          } else {
            mouthBias = Math.max(0.35, 1.0 - 0.55 * (Math.abs(sdistH) / peelMaxDist));
          }
          z3 += peelAmp * Math.min(1.2, dAnchor / 1.4) * mouthBias;
        } else if (liftedAnchorLine !== null) {
          const dAnchor = Math.abs(projectPtToLine2D(px, py, liftedAnchorLine[0], liftedAnchorLine[1])[2]);
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          let mouthBias;
          if (pinDist !== null && pinDist > 1e-6) {
            const uPin = Math.max(0.0, 1.0 - Math.abs(sdistH) / pinDist);
            mouthBias = uPin * uPin * (3.0 - 2.0 * uPin);
          } else {
            mouthBias = Math.max(0.35, 1.0 - 0.55 * (Math.abs(sdistH) / peelMaxDist));
          }
          z3 += peelAmp * Math.min(1.2, dAnchor / 1.4) * mouthBias;
        } else if (localLiftPts.length > 0) {
          let dMin = Infinity;
          for (let j = 0; j < localLiftPts.length; j++) {
            const dm = Math.hypot(px - localLiftPts[j][0], py - localLiftPts[j][1]);
            if (dm < dMin) dMin = dm;
          }
          const u = Math.max(0.0, 1.0 - dMin / localLiftRadius);
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          const uH = Math.min(1.0, Math.abs(sdistH) / 0.5);
          const hingeW = uH * uH * (3.0 - 2.0 * uH);
          z3 += peelAmp * u * u * (3.0 - 2.0 * u) * hingeW;
        } else {
          const sdistH = projectPtToLine2D(px, py, ha, hb)[2];
          const mouthFactor = Math.max(0.18, 1.0 - 0.72 * (Math.abs(sdistH) / peelMaxDist));
          z3 += peelAmp * mouthFactor;
        }
      }
      return [px, py, z3];
    };

    const thetaH = Math.PI * t;
    const cosThH = Math.cos(thetaH);
    const sinThH = Math.sin(thetaH);

    let archAlpha = 1.0;
    if (isHingedFold && hinge !== null && swingsUp && liftedPocketSet.size > 0 && t > 0.68 && sinThH > 1e-6) {
      const [haL, hbL] = hinge;
      const statCZ = new Float64Array(preState.length).fill(-1.0);
      for (let i = 0; i < preState.length; i++) {
        const sTid = preState[i].tri_id;
        if (movingSet.has(sTid)) continue;
        const szp = hPre[sTid], szq = hPost[sTid];
        if (liftedPocketSet.has(sTid) && peelAmp > 0.0) {
          const vs = preState[i].verts_2x;
          statCZ[sTid] = (
            evalLiftedPt(gxFn(vs[0][0]), gyFn(vs[0][1]), szp, szq)[2] +
            evalLiftedPt(gxFn(vs[1][0]), gyFn(vs[1][1]), szp, szq)[2] +
            evalLiftedPt(gxFn(vs[2][0]), gyFn(vs[2][1]), szp, szq)[2]
          ) / 3.0;
        } else {
          statCZ[sTid] = restZ(szp, szq);
        }
      }
      let rawAlpha = 1.0;
      movingSet.forEach((mTid) => {
        if (innerPocketMov.has(mTid) && peelAmp > 1e-6) return;
        const mPost = postState[mTid];
        const baseMovZ = restZ(hPre[mTid], hPost[mTid]);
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
      movingSet.forEach((tid) => {
        if (!innerPocketMov.has(tid)) {
          const pk = triPosKey(preState[tid]);
          let arr = movPreStacks.get(pk);
          if (!arr) { arr = []; movPreStacks.set(pk, arr); }
          arr.push(tid);
        }
      });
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
          const xySep = Math.min(layerStep, 0.14 / Math.max(0.5, maxAbsD));
          const zMid = restZ(meanZp, meanZq);
          for (let j = 0; j < grp.length; j++) {
            const i = grp[j];
            const d0 = hPre[i] - meanZp;
            const d1 = meanZq - hPost[i];
            const dt = (1.0 - sLate) * d0 + sLate * d1;
            movStackMeta.set(i, [zMid, dt, xySep]);
          }
        }
      });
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
      const zHinge = restZ(zpVal, zqVal);
      const [fx, fy, sdist, nx, ny] = projectPtToLine2D(px, py, ha, hb);
      return [
        fx + sdist * cosThH * nx,
        fy + sdist * cosThH * ny,
        Math.max(0.03, zHinge + zDir * Math.abs(sdist) * sinThH * effArchZ),
      ];
    };

    const evalMovingPtStacked = (px, py, zMid, dt, xySep) => {
      const [ha, hb] = hinge;
      const [fx, fy, sdist, nx, ny] = projectPtToLine2D(px, py, ha, hb);
      const signD = hingeMovSign;
      const nHoriz = (-signD * zDir * effArchZ * sinThH) / nLenH;
      const nVert = cosThH / nLenH;
      const xyW = Math.abs(sdist) < 1e-9 ? 0.0 : 1.0;
      return [
        fx + (sdist * cosThH + dt * xySep * nHoriz * xyW) * nx,
        fy + (sdist * cosThH + dt * xySep * nHoriz * xyW) * ny,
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
    if (!isHingedFold && isAction) {
      mcResult = solveMultiCrease3DJS(
        d,
        simStep,
        preState,
        postState,
        step,
        movingSet,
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
    }

    const tris = [];
    const liftPts = [];
    const preVTo3d = new Map();
    const mov3dPts = mcResult ? mcResult.movPts.slice() : [];
    const tuckZonePts = [];
    const isFlat = !isAction || sinT < 1e-4;

    for (let i = 0; i < preState.length; i++) {
      const tsPre = preState[i];
      const tid = tsPre.tri_id;
      const isMov = movingSet.has(tid);
      const isInnerPocket = innerPocketMov.has(tid);
      const isLifted = swingsUp && (liftedPocketSet.has(tid) || isInnerPocket);

      const vPreG = tsPre.verts_2x.map(([vx, vy]) => [gxFn(vx), gyFn(vy)]);
      const e1x = vPreG[1][0] - vPreG[0][0], e1y = vPreG[1][1] - vPreG[0][1];
      const e2x = vPreG[2][0] - vPreG[0][0], e2y = vPreG[2][1] - vPreG[0][1];
      const preWindingZ = e1x * e2y - e1y * e2x;

      const zp = hPre[tid];
      const zq = hPost[tid];
      const zRestSort = (1.0 - sLate) * zp + sLate * zq;

      let verts3d = [];
      let drawPass = 1;
      let stackRank = zp;
      let planeNormal = [0.0, 0.0, 1.0];
      let planeOffset = null;
      let coStackId = null;

      if (!isAction) {
        const zFlat = layerZ(zp);
        verts3d = vPreG.map(([px, py]) => [px, py, zFlat]);
        drawPass = 1;
        stackRank = zp;
        planeNormal = [0.0, 0.0, 1.0];
        planeOffset = zFlat;
      } else if (isHingedFold && hinge !== null) {
        const [ha, hb] = hinge;
        if (swingsUp && isInnerPocket && pocketCorner2d !== null && liftedAnchorEdge !== null) {
          const [akind, aval] = liftedAnchorEdge;
          const pc = [pocketCorner2d[0], pocketCorner2d[1], restZ(zp, zq)];
          for (let k = 0; k < 3; k++) {
            const [px, py] = vPreG[k];
            const projH = projectPtToLine2D(px, py, ha, hb);
            const pLift = evalLiftedPt(projH[0], projH[1], zp, zq);
            const ax = akind === "H" ? px : aval;
            const ay = akind === "H" ? aval : py;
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
            const [zMid, dt, xySep] = movStackMeta.get(tid);
            verts3d = vPreG.map(([px, py]) => evalMovingPtStacked(px, py, zMid, dt, xySep));
            if (isFlat) {
              stackRank = t >= 0.5 ? zq : zp;
              planeNormal = [0.0, 0.0, 1.0];
              planeOffset = layerZ(stackRank);
            } else {
              stackRank = dt;
              const touchesHinge = vPreG.some(
                ([px, py]) => Math.abs(projectPtToLine2D(px, py, ha, hb)[2]) < 1e-6
              );
              if (touchesHinge) {
                const cr = vCross3(vSub3(verts3d[1], verts3d[0]), vSub3(verts3d[2], verts3d[0]));
                const cLen = Math.hypot(cr[0], cr[1], cr[2]);
                if (cLen > 1e-9) {
                  let tn = [cr[0] / cLen, cr[1] / cLen, cr[2] / cLen];
                  if (vDot3(tn, movPlaneNormal) < 0.0) tn = [-tn[0], -tn[1], -tn[2]];
                  planeNormal = tn;
                } else {
                  planeNormal = movPlaneNormal;
                }
              } else {
                planeNormal = movPlaneNormal;
              }
              planeOffset = zMid * movPlaneNormal[2] + dt * layerStep;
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
                planeOffset = restZ(zp, zq) * movPlaneNormal[2];
              }
            }
          }
          drawPass = isFlat ? 1 : (swingsUp ? 2 : 0);
          mov3dPts.push(verts3d[0], verts3d[1], verts3d[2]);
        } else {
          const zBase = restZ(zp, zq);
          for (let k = 0; k < 3; k++) {
            const [px, py] = vPreG[k];
            verts3d.push((isLifted && peelAmp > 0.0) ? evalLiftedPt(px, py, zp, zq) : [px, py, zBase]);
          }
          if (isFlat) {
            drawPass = 1;
            stackRank = t >= 0.5 ? zq : zp;
            planeNormal = [0.0, 0.0, 1.0];
            planeOffset = layerZ(stackRank);
          } else {
            drawPass = (isLifted || (swingsUp && aboveDirect.has(tid))) ? 4 : 1;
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
        coStackId = mcResult.outCoStacks[tid];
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
        borderEdges: edgeFlags[tid],
        drawPass,
        stackRank,
        planeNormal,
        planeOffset,
        coStackId,
      });
    }

    const mapCreasePt = (gx, gy) => {
      const vk = `${Math.round(gx * 4)},${Math.round(gy * 4)}`;
      const exact = preVTo3d.get(vk);
      if (exact) {
        const p = exact[2];
        return [p[0], p[1], p[2] + 0.03];
      }
      let bestP = null;
      let bestD2 = 0.35 * 0.35;
      preVTo3d.forEach(([kx, ky, p3]) => {
        const d2 = (kx - gx) * (kx - gx) + (ky - gy) * (ky - gy);
        if (d2 < bestD2) {
          bestD2 = d2;
          bestP = p3;
        }
      });
      return bestP ? [bestP[0], bestP[1], bestP[2] + 0.03] : null;
    };

    const creases3d = [];
    if (isAction) {
      if (isHingedFold && hinge !== null) {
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
            ax = n - ax;
            bx = n - bx;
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
        let cxTw = n * 0.5, cyTw = n * 0.5, maxZTw = 0.5;
        if (cpTw.c0 !== undefined && cpTw.c1 !== undefined) {
          let txS = 0.5 * (Number(cpTw.c0) + Number(cpTw.c1));
          let tyS = txS;
          const maxV = n * subgrid;
          if (cpTw.transpose) {
            const tmp = txS;
            txS = tyS;
            tyS = tmp;
          }
          if (cpTw.flip_x) txS = maxV - txS;
          if (cpTw.flip_y) tyS = maxV - tyS;
          cxTw = undersideView ? (n - txS / subgrid) : (txS / subgrid);
          cyTw = tyS / subgrid;
        } else if (mov3dPts.length > 0) {
          cxTw = mov3dPts.reduce((acc, p) => acc + p[0], 0) / mov3dPts.length;
          cyTw = mov3dPts.reduce((acc, p) => acc + p[1], 0) / mov3dPts.length;
        }
        if (mov3dPts.length > 0) {
          maxZTw = mov3dPts.reduce((mx, p) => (p[2] > mx ? p[2] : mx), 0.5);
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
        const radTw = Math.max(0.55, n * 0.12);
        motionArc3d = [];
        for (let k = 0; k <= 18; k++) {
          const ang = ((startDeg + sweepDeg * (k / 18.0)) * Math.PI) / 180.0;
          motionArc3d.push([cxTw + radTw * Math.cos(ang), cyTw + radTw * Math.sin(ang), maxZTw + 0.35]);
        }
      } else if (movingSet.size > 0 && Math.hypot(mdx, mdy) > 0.18) {
        let tx, ty, tz, sx0, sy0, sz0;
        if (tuckZonePts.length > 0) {
          tx = tuckZonePts.reduce((acc, p) => acc + p[0], 0) / tuckZonePts.length;
          ty = tuckZonePts.reduce((acc, p) => acc + p[1], 0) / tuckZonePts.length;
          tz = tuckZonePts.reduce((acc, p) => acc + p[2], 0) / tuckZonePts.length;
          const nearMov = mov3dPts.filter((p) => Math.abs(p[1] - ty) < 1.2);
          const srcPool = nearMov.length > 0 ? nearMov : mov3dPts;
          sx0 = srcPool.reduce((acc, p) => acc + p[0], 0) / srcPool.length;
          sy0 = srcPool.reduce((acc, p) => acc + p[1], 0) / srcPool.length;
          sz0 = srcPool.reduce((acc, p) => acc + p[2], 0) / srcPool.length + 0.12;
        } else {
          tx = postCx;
          ty = postCy;
          let sumPostZ = 0;
          movingSet.forEach((tid) => { sumPostZ += zPostFn(postState[tid]); });
          tz = baseHover + (sumPostZ / movingSet.size) * layerStep + 0.20;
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
      minX = 0; maxX = n; minY = 0; maxY = n;
    }
    const padMinX = Math.max(0.0, minX - 0.55);
    const padMaxX = Math.min(n, maxX + 0.55);
    const padMinY = Math.max(0.0, minY - 0.55);
    const padMaxY = Math.min(n, maxY + 0.55);
    const maxZRef = Math.max(1.2, maxReach * 0.78 + baseHover + 0.5);

    return {
      tris,
      creases3d,
      motionArc3d,
      liftArrow3d,
      azimuthDeg,
      elevationDeg,
      gridSize: n,
      subgrid,
      foldsUnder: undersideView,
      step,
      stepVis,
      t,
      isAction,
      fitBounds: [padMinX, padMaxX, padMinY, padMaxY, maxZRef],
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

  function rayTriHitDistJS(orig, rdir, v0, v1, v2) {
    const e1 = vSub3(v1, v0);
    const e2 = vSub3(v2, v0);
    const h = vCross3(rdir, e2);
    const a = vDot3(e1, h);
    if (Math.abs(a) < 1e-8) return null;
    const f = 1.0 / a;
    const s = vSub3(orig, v0);
    const u = f * vDot3(s, h);
    if (u < 1e-4 || u > 1.0 - 1e-4) return null;
    const q = vCross3(s, e1);
    const v = f * vDot3(rdir, q);
    if (v < 1e-4 || u + v > 1.0 - 1e-4) return null;
    const tHit = f * vDot3(e2, q);
    return tHit > 0.1 ? tHit : null;
  }

  function sortSceneTrisJS(scene, cam) {
    const round6 = (v) => Math.round(v * 1e6) / 1e6;
    const coStackItems = new Map();
    const precomputed = new Array(scene.tris.length);

    for (let i = 0; i < scene.tris.length; i++) {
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
      const camDepth = vDot3(vSub3(centroid, cam.pos), cam.fwd);
      if (tri.planeNormal === null && tri.coStackId !== null) {
        let grp = coStackItems.get(tri.coStackId);
        if (!grp) { grp = []; coStackItems.set(tri.coStackId, grp); }
        grp.push({ tri, centroid, camDepth });
      }
      precomputed[i] = { tri, s0, s1, s2, centroid, camDepth };
    }

    const coStackDepth = new Map();
    const triSubWins = new Map();
    const triSubRank = new Map();
    coStackItems.forEach((entries, cid) => {
      let sumD = 0, sx = 0, sy = 0, sz = 0;
      for (let i = 0; i < entries.length; i++) {
        sumD += entries[i].camDepth;
        sx += entries[i].centroid[0];
        sy += entries[i].centroid[1];
        sz += entries[i].centroid[2];
      }
      coStackDepth.set(cid, sumD / entries.length);
      const wins = new Array(entries.length).fill(0);
      for (let i = 0; i < entries.length; i++) {
        const trI = entries[i].tri;
        const rdI = vNorm3(vSub3(entries[i].centroid, cam.pos));
        for (let j = i + 1; j < entries.length; j++) {
          const trJ = entries[j].tri;
          const rdJ = vNorm3(vSub3(entries[j].centroid, cam.pos));
          let score = 0.0;
          for (const rd of [rdI, rdJ]) {
            const ui = rayTriHitDistJS(cam.pos, rd, trI.verts3d[0], trI.verts3d[1], trI.verts3d[2]);
            const uj = rayTriHitDistJS(cam.pos, rd, trJ.verts3d[0], trJ.verts3d[1], trJ.verts3d[2]);
            if (ui !== null && uj !== null && Math.abs(ui - uj) > 1e-4) {
              score += uj - ui;
            }
          }
          if (score > 0.0) wins[i] += 1;
          else if (score < 0.0) wins[j] += 1;
        }
      }
      const cStk = [sx / entries.length, sy / entries.length, sz / entries.length];
      const rdir = vNorm3(vSub3(cStk, cam.pos));
      for (let i = 0; i < entries.length; i++) {
        const { tri: trE, centroid: centE } = entries[i];
        const [p0, p1, p2] = trE.verts3d;
        const ni = vNorm3(vCross3(vSub3(p1, p0), vSub3(p2, p0)));
        const denom = vDot3(rdir, ni);
        const uHit = Math.abs(denom) > 1e-4
          ? vDot3(vSub3(p0, cam.pos), ni) / denom
          : vDot3(vSub3(centE, cam.pos), rdir);
        triSubWins.set(trE.tri_id, wins[i]);
        triSubRank.set(trE.tri_id, -round6(uHit));
      }
    });

    const items = precomputed.map(({ tri, s0, s1, s2, centroid, camDepth }) => {
      let layerKey = 0.0;
      if (tri.drawPass === 4 && tri.isLiftedPocket) {
        layerKey = round6(tri.stackRank);
      } else if (tri.planeNormal !== null) {
        const nrm = tri.planeNormal;
        const viewSign = vDot3(nrm, vSub3(cam.pos, centroid)) >= 0.0 ? 1.0 : -1.0;
        layerKey = tri.planeOffset !== null
          ? round6(tri.planeOffset * viewSign)
          : round6(vDot3(centroid, nrm) * viewSign);
      }

      let effCamDepth = camDepth;
      let subWins = 0;
      let subRank = 0.0;
      if (tri.coStackId !== null && tri.planeNormal === null) {
        effCamDepth = coStackDepth.get(tri.coStackId);
        subWins = triSubWins.get(tri.tri_id);
        subRank = triSubRank.get(tri.tri_id);
      }
      return {
        drawPass: tri.drawPass,
        layerKey,
        effCamDepth,
        subWins,
        subRank,
        stackRank: tri.stackRank,
        camDepth,
        tri,
        s0,
        s1,
        s2,
        centroid,
      };
    });

    items.sort((A, B) => {
      if (A.drawPass !== B.drawPass) return A.drawPass - B.drawPass;
      if (A.layerKey !== B.layerKey) return A.layerKey - B.layerKey;
      if (A.effCamDepth !== B.effCamDepth) return B.effCamDepth - A.effCamDepth;
      if (A.subWins !== B.subWins) return A.subWins - B.subWins;
      if (A.subRank !== B.subRank) return A.subRank - B.subRank;
      if (A.stackRank !== B.stackRank) return A.stackRank - B.stackRank;
      return A.tri.tri_id - B.tri.tri_id;
    });
    return items;
  }

  if (typeof globalThis !== "undefined" && globalThis.__FP_EXPORT_3D__) {
    globalThis.__FP_EXPORT_3D__ = {
      buildStep3DSceneJS,
      sortSceneTrisJS,
      lookAtCameraJS,
      fitCamera3DJS,
      buildTopoAdjJS,
      computeStructuralEdgesJS,
      getGuideSteps,
      getGuideStates,
    };
    if (typeof document === "undefined") return;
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
      state.userOrbited3d = false;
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
          btnCancelGen.hidden = state.wasmExecMode === "main-thread" || state.engineMode !== "wasm";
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
          allow_half_grid: !chkHalfGrid.disabled && chkHalfGrid.checked ? "true" : "false",
          enable_adversarial: chkAdversarial && !chkAdversarial.checked ? "false" : "true",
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
        fd.append("allow_half_grid", !chkHalfGrid.disabled && chkHalfGrid.checked ? "true" : "false");
        fd.append("enable_adversarial", chkAdversarial && !chkAdversarial.checked ? "false" : "true");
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

  function renderSimulatorCanvas3D(ctx, W, H, d, img) {
    const n = d.grid_size;
    const subgrid = Math.max(1, d.subgrid || 1);
    const simN = n * subgrid;
    const imgUnit2x = img.width / (2 * simN);

    const scene = buildStep3DSceneJS(d, state.simStep, state.progress3d, state.flipBack);
    state.lastAutoAz = scene.azimuthDeg;
    state.lastAutoEl = scene.elevationDeg;
    const azDeg = state.userOrbited3d ? state.camAz : scene.azimuthDeg;
    const elDeg = state.userOrbited3d ? state.camEl : scene.elevationDeg;
    const cam = fitCamera3DJS(scene, W, H, azDeg, elDeg);
    const proj = (p) => cam.project(p);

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
    for (let i = 0; i < scene.tris.length; i++) {
      const sp = scene.tris[i].verts3d.map((p) => proj([p[0] + 0.16 * p[2], p[1] + 0.22 * p[2], 0]));
      ctx.beginPath();
      ctx.moveTo(sp[0][0], sp[0][1]);
      ctx.lineTo(sp[1][0], sp[1][1]);
      ctx.lineTo(sp[2][0], sp[2][1]);
      ctx.closePath();
      ctx.fill();
    }

    // Multi-pass + plane-offset + painter depth sorting
    const lightDir = vNorm3([-0.42, -0.48, 0.77]);
    const sorted = sortSceneTrisJS(scene, cam);
    const lw = Math.max(2.2, W / 180);
    const tuckUnderLifted = Boolean(scene.liftArrow3d && scene.motionArc3d);
    const passes = tuckUnderLifted
      ? [sorted.filter((it) => !it.tri.isLiftedPocket), sorted.filter((it) => it.tri.isLiftedPocket)]
      : [sorted];

    // Subtle vertical fold-spine strips at t > 0.5 for hinged folds
    if (
      scene.t > 0.5 &&
      scene.step &&
      ["weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"].includes(scene.step.fold_type)
    ) {
      const topoR = buildTopoAdjJS(getGuideStates(d)[0]);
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

    for (let passIdx = 0; passIdx < passes.length; passIdx++) {
      if (passIdx === 1 && scene.motionArc3d) {
        const arc2d = scene.motionArc3d.map((p) => proj(p));
        drawCurved3DArrowJS(ctx, arc2d, scene.stepVis ? scene.stepVis.stroke : "#059669", lw + 1.2);
      }

      const passTris = passes[passIdx];
      for (let i = 0; i < passTris.length; i++) {
        const { tri, s0, s1, s2, centroid } = passTris[i];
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
        ctx.save();
        if (sideAVis) {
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

          const srcTri = tri.uv2x.map(([ux, uy]) => [ux * imgUnit2x, uy * imgUnit2x]);
          const [ta, tb, tc, td, te, tf] = solveAffine(srcTri, dstTri);
          ctx.setTransform(ta, tb, tc, td, te, tf);
          ctx.drawImage(img, 0, 0);
          if (shade < 0.98) {
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.fillStyle = `rgba(15, 23, 42, ${((1 - shade) * 0.75).toFixed(3)})`;
            ctx.fill();
          }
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
          ctx.clip();
        }

        if (tri.isMoving && scene.stepVis && !state.flipBack) {
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.fillStyle = scene.stepVis.tint;
          ctx.fill();
        } else if (
          tri.isLiftedPocket &&
          scene.step &&
          (scene.step.fold_type === "weave_tuck" || scene.step.fold_type === "pocket_tuck") &&
          !state.flipBack
        ) {
          ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.fillStyle = "rgba(255, 255, 255, 0.086)";
          ctx.fill();
        }
        ctx.restore();

        // Draw only structural outer/crease/grid borders (suppress internal diagonal facet cracks)
        const spts = [dstTri[0], dstTri[1], dstTri[2]];
        const borderCol = (tri.isMoving || tri.isLiftedPocket) ? "rgba(51, 65, 85, 0.65)" : "rgba(71, 85, 105, 0.45)";
        ctx.strokeStyle = borderCol;
        ctx.lineWidth = 1;
        for (let k = 0; k < 3; k++) {
          if (tri.borderEdges[k]) {
            const aPt = spts[k];
            const bPt = spts[(k + 1) % 3];
            ctx.beginPath();
            ctx.moveTo(aPt[0], aPt[1]);
            ctx.lineTo(bPt[0], bPt[1]);
            ctx.stroke();
          }
        }
      }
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
    ctx.fillStyle = "#0F172A";
    const viewMode = scene.foldsUnder ? "3D UNDERSIDE" : "3D VIEW";
    const stepTag = scene.step
      ? `STEP ${scene.step.step_index} (${scene.stepVis.tag})`
      : `SOLVED (${d.target_size}×${d.target_size})`;
    ctx.fillText(`${viewMode} • ${stepTag} • ${Math.round(scene.t * 100)}%`, 20, 26);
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
    const sub = d.subgrid || 1;
    const simN = n * sub;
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
            const hx0 = pad + (p0[0] * boardPx) / n;
            const hy0 = pad + (p0[1] * boardPx) / n;
            const hx1 = pad + (p1[0] * boardPx) / n;
            const hy1 = pad + (p1[1] * boardPx) / n;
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
              ctx.moveTo(pad + (triPts[0][0] * boardPx) / n, pad + (triPts[0][1] * boardPx) / n);
              ctx.lineTo(pad + (triPts[1][0] * boardPx) / n, pad + (triPts[1][1] * boardPx) / n);
              ctx.lineTo(pad + (triPts[2][0] * boardPx) / n, pad + (triPts[2][1] * boardPx) / n);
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
              const px0 = pad + (p0[0] * boardPx) / n;
              const py0 = pad + (p0[1] * boardPx) / n;
              const px1 = pad + (p1[0] * boardPx) / n;
              const py1 = pad + (p1[1] * boardPx) / n;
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

  function syncHalfGridAvailability() {
    const [gridN] = selectGrid.value.split(",").map(Number);
    const supported = gridN <= 8;
    chkHalfGrid.disabled = !supported;
    if (!supported) {
      chkHalfGrid.checked = false;
    }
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
      state.userOrbited3d = false;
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
    renderSimulatorCanvas();
  });
  const endDrag3d = () => {
    state.dragging3d = false;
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

  // Boot
  syncHalfGridAvailability();
  initSamplesAndEngine().then(() => generatePuzzle());
})();
