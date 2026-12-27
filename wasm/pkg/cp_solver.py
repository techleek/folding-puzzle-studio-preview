"""Pure-Python Crease-Pattern & Constraint Satisfaction (CSP) Layer Ordering Solver.

Complements sequential single-crease simulation with global flat-foldability
and non-crossing layer-assignment solving:
  - Given any CreasePattern (set of folded mesh edges on an N x N quarter-square
    triangulation, with optional partial or full Mountain/Valley constraints):
      1. Validates Kawasaki's theorem at every interior crease vertex.
      2. Folds the entire sheet in 2D via exact integer Coxeter BFS holonomy.
      3. Condenses unfolded connected components into rigid flat faces.
      4. Builds Justin's flat-foldability non-crossing CSP over overlapping faces:
         * Hinge-bridge equalities: x(A, C) == x(B, C)
         * Hinge-hinge non-interleaving: between(C, A, B) == between(D, A, B)
         * Local stack transitivity & Maekawa interior-vertex polarity checks
         * Top-face (+1 Side A) and bottom-face (-1 Side B) visibility propagation
      5. Runs constraint propagation + backtracking DFS, supporting BOTH globally
         acyclic foldings and genuine cyclic pinwheel/weave interlocks (where local
         stack order is strictly non-crossing even when no global z-rank exists).
"""

from __future__ import annotations

from collections import defaultdict, deque
import copy
from dataclasses import dataclass, field, replace
import math
import random
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple, Union

from .engine import (
    MAX_COMPLEX_CP_ANCHOR_RATIO,
    MIN_COMPLEX_CP_BACK_ISLANDS,
    FoldStep,
    PuzzleDesign,
    SheetTopology,
    TriangleState,
    _append_locking_folds,
    _append_stage_folds,
    _build_design_from_steps,
    _d4_apply_pt_f,
    _in_bounds,
    check_mesh_isometry,
    check_non_crossing,
    eval_side_4x,
    evaluate_terminal_state,
    get_topology,
    initial_sheet_state,
    min_complex_cp_stealth,
    reflect_2x,
    reflect_4x,
    transform_design_d4,
    verify_puzzle,
)


# Exact 8-direction angle lookup (degrees in [0, 360)) for quarter-square mesh vectors
_VEC_ANGLE_DEG: Dict[Tuple[int, int], int] = {
    (1, 0): 0,
    (1, 1): 45,
    (0, 1): 90,
    (-1, 1): 135,
    (-1, 0): 180,
    (-1, -1): 225,
    (0, -1): 270,
    (1, -1): 315,
}


_D4_FE_CACHE: Dict[
    Tuple[int, int, Tuple[Tuple[Tuple[float, float], Tuple[float, float]], ...], bool, bool, bool],
    FrozenSet[int],
] = {}


@dataclass(frozen=True)
class CreasePattern:
    """Topological specification of folded mesh edges on a W x H Coxeter grid."""

    grid_size: int
    folded_edges: FrozenSet[int]
    mv_assignment: Dict[int, str] = field(default_factory=dict)
    name: str = "custom"
    grid_h: Optional[int] = None

    def __post_init__(self) -> None:
        if self.grid_h is None:
            object.__setattr__(self, "grid_h", self.grid_size)

    def __setstate__(self, state: Any) -> None:
        data = state[0] or state[1] if isinstance(state, tuple) else state
        for k, v in data.items():
            object.__setattr__(self, k, v)
        if self.__dict__.get("grid_h") is None:
            object.__setattr__(self, "grid_h", self.grid_size)

    @property
    def grid_w(self) -> int:
        return self.grid_size


@dataclass
class LayerOrderSolution:
    """Physically valid flat-folded 3D triangle state recovered by the CSP solver."""

    state: List[TriangleState]
    mv_assignment: Dict[int, str]
    is_cyclic: bool
    num_faces: int
    compound_vertices: int
    non_orthogonal_vertices: int
    is_interlocked: bool
    shift_grid: Tuple[int, int]
    flip_orientation: bool
    root_tri: int = 0


@dataclass
class PacketLayerOrderSolution:
    """Physically valid flat-folded 3D packet state recovered by the subset CSP solver."""

    state: List[TriangleState]
    macro_mv: Dict[int, str]
    folded_edges: FrozenSet[int]
    macro_z_mode: str
    macro_layer_z: List[int]
    is_cyclic: bool
    num_faces: int
    compound_vertices: int
    non_orthogonal_vertices: int
    is_interlocked: bool
    shift_grid: Tuple[int, int]
    flip_orientation: bool
    root_tri: int = 0


def _edge_unit_dir_2x(p: Tuple[int, int], q: Tuple[int, int]) -> Tuple[int, int]:
    dx = q[0] - p[0]
    dy = q[1] - p[1]
    g = math.gcd(abs(dx), abs(dy))
    if g <= 0:
        return (0, 0)
    return (dx // g, dy // g)


def _has_diagonal_edges(topo: SheetTopology, folded_edges: FrozenSet[int]) -> bool:
    """Return True if any crease edge in `folded_edges` is non-orthogonal (45-degree diagonal)."""
    for eid in folded_edges:
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        if pa[0] != pb[0] and pa[1] != pb[1]:
            return True
    return False


def occupied_virtual_tris(topo: SheetTopology, state: Sequence[TriangleState]) -> FrozenSet[int]:
    """Return the set of virtual mesh triangle IDs currently occupied by `state`."""
    pos4_to_vt = {topo.init_pos_4x[vt]: vt for vt in range(topo.num_tris)}
    out: Set[int] = set()
    for ts in state:
        vt = pos4_to_vt.get(ts.pos_4x)
        if vt is not None:
            out.add(vt)
    return frozenset(out)


def edges_from_segments(
    topo: SheetTopology,
    segs_1x: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]],
) -> FrozenSet[int]:
    """Map straight segments (in 1x simulation grid coords) to collinear mesh edges."""
    folded: Set[int] = set()
    segs_2x = [
        (
            (int(round(a[0] * 2.0)), int(round(a[1] * 2.0))),
            (int(round(b[0] * 2.0)), int(round(b[1] * 2.0))),
        )
        for a, b in segs_1x
    ]
    for eid, (t1, _) in enumerate(topo.edges):
        ia, ib = topo.edge_v_idx_t1[eid]
        p = topo.init_verts_2x[t1][ia]
        q = topo.init_verts_2x[t1][ib]
        for a, b in segs_2x:
            dx = b[0] - a[0]
            dy = b[1] - a[1]
            if dx == 0 and dy == 0:
                continue
            if dx * (p[1] - a[1]) - dy * (p[0] - a[0]) != 0:
                continue
            if dx * (q[1] - a[1]) - dy * (q[0] - a[0]) != 0:
                continue
            min_x, max_x = (a[0], b[0]) if a[0] <= b[0] else (b[0], a[0])
            min_y, max_y = (a[1], b[1]) if a[1] <= b[1] else (b[1], a[1])
            if (
                min_x <= p[0] <= max_x
                and min_y <= p[1] <= max_y
                and min_x <= q[0] <= max_x
                and min_y <= q[1] <= max_y
            ):
                folded.add(eid)
                break
    return frozenset(folded)


def edges_from_segments_on_subset(
    topo: SheetTopology,
    segs_1x: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]],
    active_tris: FrozenSet[int],
) -> FrozenSet[int]:
    """Map straight segments to collinear mesh edges strictly inside `active_tris`."""
    return frozenset(
        eid
        for eid in edges_from_segments(topo, segs_1x)
        if topo.edges[eid][0] in active_tris and topo.edges[eid][1] in active_tris
    )


def extract_folded_edges(topo: SheetTopology, state: Sequence[TriangleState]) -> FrozenSet[int]:
    """Return the set of mesh edge IDs whose adjacent triangles have opposite orientations."""
    return frozenset(
        eid for eid, (t1, t2) in enumerate(topo.edges) if state[t1].nz != state[t2].nz
    )


def extract_mv_assignment(
    topo: SheetTopology,
    state: Sequence[TriangleState],
    folded_edges: Optional[FrozenSet[int]] = None,
) -> Dict[int, str]:
    """Derive exact Side-A Mountain ('M') / Valley ('V') polarity across every folded edge."""
    mv: Dict[int, str] = {}
    target_edges = folded_edges if folded_edges is not None else extract_folded_edges(topo, state)
    for eid in target_edges:
        t1, t2 = topo.edges[eid]
        s1, s2 = state[t1], state[t2]
        if s1.nz == s2.nz:
            continue
        pos_s, neg_s = (s1, s2) if s1.nz > 0 else (s2, s1)
        mv[eid] = "V" if neg_s.z > pos_s.z else "M"
    return mv


def check_kawasaki(topo: SheetTopology, folded_edges: FrozenSet[int]) -> bool:
    """Verify Kawasaki's flat-foldability theorem at every interior crease vertex."""
    g2x = 2 * topo.grid_w
    g2y = 2 * topo.grid_h
    vert_angles: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for eid in folded_edges:
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        ux, uy = _edge_unit_dir_2x(pa, pb)
        ang_ab = _VEC_ANGLE_DEG.get((ux, uy))
        ang_ba = _VEC_ANGLE_DEG.get((-ux, -uy))
        if ang_ab is None or ang_ba is None:
            return False
        if 0 < pa[0] < g2x and 0 < pa[1] < g2y:
            vert_angles[pa].append(ang_ab)
        if 0 < pb[0] < g2x and 0 < pb[1] < g2y:
            vert_angles[pb].append(ang_ba)

    for angles in vert_angles.values():
        m = len(angles)
        if m < 2 or m % 2 != 0:
            return False
        angles.sort()
        diffs = [(angles[(i + 1) % m] - angles[i]) % 360 for i in range(m)]
        if sum(diffs[0::2]) != 180 or sum(diffs[1::2]) != 180:
            return False
    return True


def check_maekawa(topo: SheetTopology, mv_assignment: Dict[int, str]) -> bool:
    """Verify Maekawa-Justin's theorem (`|M - V| == 2`) at every interior crease vertex."""
    g2x = 2 * topo.grid_w
    g2y = 2 * topo.grid_h
    vert_counts: Dict[Tuple[int, int], List[int]] = defaultdict(lambda: [0, 0])  # [M, V]
    for eid, pol in mv_assignment.items():
        if pol not in ("M", "V"):
            return False
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        slot = 0 if pol == "M" else 1
        if 0 < pa[0] < g2x and 0 < pa[1] < g2y:
            vert_counts[pa][slot] += 1
        if 0 < pb[0] < g2x and 0 < pb[1] < g2y:
            vert_counts[pb][slot] += 1

    for mc, vc in vert_counts.values():
        if abs(mc - vc) != 2:
            return False
    return True


def _interior_verts_on_subset(
    topo: SheetTopology, active_tris: FrozenSet[int]
) -> Set[Tuple[int, int]]:
    """Return 2x vertices whose every incident mesh triangle belongs to `active_tris`."""
    g2x = 2 * topo.grid_w
    g2y = 2 * topo.grid_h
    total_inc: Dict[Tuple[int, int], int] = defaultdict(int)
    active_inc: Dict[Tuple[int, int], int] = defaultdict(int)
    for tid in range(topo.num_tris):
        in_act = tid in active_tris
        for pt in topo.init_verts_2x[tid]:
            if 0 < pt[0] < g2x and 0 < pt[1] < g2y:
                total_inc[pt] += 1
                if in_act:
                    active_inc[pt] += 1
    return {
        pt for pt, tot in total_inc.items() if active_inc.get(pt, 0) == tot
    }


def check_kawasaki_on_subset(
    topo: SheetTopology,
    folded_edges: FrozenSet[int],
    active_tris: Optional[FrozenSet[int]] = None,
) -> bool:
    """Verify Kawasaki's theorem on the full sheet or at interior vertices of `active_tris`."""
    if active_tris is None:
        return check_kawasaki(topo, folded_edges)
    interior = _interior_verts_on_subset(topo, active_tris)
    vert_angles: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for eid in folded_edges:
        t1, t2 = topo.edges[eid]
        if t1 not in active_tris or t2 not in active_tris:
            return False
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        ux, uy = _edge_unit_dir_2x(pa, pb)
        ang_ab = _VEC_ANGLE_DEG.get((ux, uy))
        ang_ba = _VEC_ANGLE_DEG.get((-ux, -uy))
        if ang_ab is None or ang_ba is None:
            return False
        if pa in interior:
            vert_angles[pa].append(ang_ab)
        if pb in interior:
            vert_angles[pb].append(ang_ba)

    for angles in vert_angles.values():
        m = len(angles)
        if m < 2 or m % 2 != 0:
            return False
        angles.sort()
        diffs = [(angles[(i + 1) % m] - angles[i]) % 360 for i in range(m)]
        if sum(diffs[0::2]) != 180 or sum(diffs[1::2]) != 180:
            return False
    return True


def check_maekawa_on_subset(
    topo: SheetTopology,
    mv_assignment: Dict[int, str],
    active_tris: Optional[FrozenSet[int]] = None,
) -> bool:
    """Verify Maekawa's theorem on the full sheet or at interior vertices of `active_tris`."""
    if active_tris is None:
        return check_maekawa(topo, mv_assignment)
    interior = _interior_verts_on_subset(topo, active_tris)
    vert_counts: Dict[Tuple[int, int], List[int]] = defaultdict(lambda: [0, 0])
    for eid, pol in mv_assignment.items():
        if pol not in ("M", "V"):
            return False
        t1, t2 = topo.edges[eid]
        if t1 not in active_tris or t2 not in active_tris:
            return False
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        slot = 0 if pol == "M" else 1
        if pa in interior:
            vert_counts[pa][slot] += 1
        if pb in interior:
            vert_counts[pb][slot] += 1

    for mc, vc in vert_counts.values():
        if abs(mc - vc) != 2:
            return False
    return True


def count_crease_vertices(
    topo: SheetTopology, folded_edges: FrozenSet[int]
) -> Tuple[int, int]:
    """Return `(compound_vertices, non_orthogonal_vertices)` for interior vertices."""
    g2x = 2 * topo.grid_w
    g2y = 2 * topo.grid_h
    vert_dirs: Dict[Tuple[int, int], Set[Tuple[int, int]]] = defaultdict(set)
    for eid in folded_edges:
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        ux, uy = _edge_unit_dir_2x(pa, pb)
        if 0 < pa[0] < g2x and 0 < pa[1] < g2y:
            vert_dirs[pa].add((ux, uy))
        if 0 < pb[0] < g2x and 0 < pb[1] < g2y:
            vert_dirs[pb].add((-ux, -uy))

    comp_v = 0
    non_orth_v = 0
    for dirs in vert_dirs.values():
        if len(dirs) >= 4:
            comp_v += 1
            axes = {
                (d[0], d[1]) if (d[0] > 0 or (d[0] == 0 and d[1] > 0)) else (-d[0], -d[1])
                for d in dirs
            }
            if len(axes) >= 3:
                non_orth_v += 1
    return comp_v, non_orth_v


def extract_merged_crease_segments(
    topo: SheetTopology,
    mv_assignment: Dict[int, str],
    subgrid: int = 1,
) -> Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]:
    """Merge contiguous collinear edges sharing the same M/V polarity into crisp line segments."""
    # Group by canonical direction (ux, uy), perpendicular offset c, and polarity pol
    groups: Dict[Tuple[int, int, int, str], List[Tuple[int, int, Tuple[int, int], Tuple[int, int]]]] = defaultdict(list)
    for eid, pol in mv_assignment.items():
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        ux, uy = _edge_unit_dir_2x(pa, pb)
        if ux < 0 or (ux == 0 and uy < 0):
            ux, uy = -ux, -uy
        ta = ux * pa[0] + uy * pa[1]
        tb = ux * pb[0] + uy * pb[1]
        if ta > tb:
            ta, tb = tb, ta
            pa, pb = pb, pa
        c = uy * pa[0] - ux * pa[1]
        groups[(ux, uy, c, pol)].append((ta, tb, pa, pb))

    sub = float(2 * max(1, subgrid))
    merged: List[Tuple[Tuple[float, float], Tuple[float, float], str]] = []
    for (_, _, _, pol), items in groups.items():
        items.sort(key=lambda it: (it[0], it[1]))
        cur_t0, cur_t1, cur_p0, cur_p1 = items[0]
        for t0, t1, _, p1 in items[1:]:
            if t0 <= cur_t1:
                if t1 > cur_t1:
                    cur_t1 = t1
                    cur_p1 = p1
            else:
                merged.append(
                    (
                        (cur_p0[0] / sub, cur_p0[1] / sub),
                        (cur_p1[0] / sub, cur_p1[1] / sub),
                        pol,
                    )
                )
                cur_t0, cur_t1, cur_p0, cur_p1 = t0, t1, _, p1
        merged.append(
            (
                (cur_p0[0] / sub, cur_p0[1] / sub),
                (cur_p1[0] / sub, cur_p1[1] / sub),
                pol,
            )
        )

    merged.sort(key=lambda s: (s[2], s[0][0], s[0][1], s[1][0], s[1][1]))
    return tuple(merged)


def fold_crease_pattern_2d(
    topo: SheetTopology,
    folded_edges: FrozenSet[int],
    root_tri: int = 0,
    flip_orientation: bool = False,
    center_in_grid: bool = True,
    shift_grid: Optional[Tuple[int, int]] = None,
) -> Optional[
    Tuple[
        List[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
        List[Tuple[int, int]],
        List[int],
        Tuple[int, int],
    ]
]:
    """Fold the complete sheet strictly in 2D via exact integer Coxeter BFS holonomy.

    Returns `(verts_2x, pos_4x, nz, shift_grid)` centered/shifted into `[0, grid_size]^2`,
    or `None` if holonomy is inconsistent (non-flat-foldable) or exceeds the sheet bounds.
    """
    n = topo.num_tris
    if not (0 <= root_tri < n):
        return None
    verts: List[Optional[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]]] = [None] * n
    nzs = [0] * n
    verts[root_tri] = topo.init_verts_2x[root_tri]
    nzs[root_tri] = 1
    q = deque([root_tri])

    while q:
        u = q.popleft()
        uv = verts[u]
        assert uv is not None
        unz = nzs[u]
        for v, eid in topo.adj[u]:
            t1, _ = topo.edges[eid]
            if u == t1:
                ua, ub = topo.edge_v_idx_t1[eid]
                va, vb = topo.edge_v_idx_t2[eid]
            else:
                ua, ub = topo.edge_v_idx_t2[eid]
                va, vb = topo.edge_v_idx_t1[eid]
            vc = 3 - va - vb
            A, B = uv[ua], uv[ub]
            init_v = topo.init_verts_2x[v]
            uA, uB, uC = init_v[va], init_v[vb], init_v[vc]
            dux, duy = uB[0] - uA[0], uB[1] - uA[1]
            dwx, dwy = uC[0] - uA[0], uC[1] - uA[1]
            dvx, dvy = B[0] - A[0], B[1] - A[1]
            len2 = dux * dux + duy * duy
            dot_u = dwx * dux + dwy * duy
            dot_p = dwx * (-duy) + dwy * dux
            vnz = -unz if (eid in folded_edges) else unz
            num_x = dot_u * dvx + vnz * dot_p * (-dvy)
            num_y = dot_u * dvy + vnz * dot_p * dvx
            if num_x % len2 != 0 or num_y % len2 != 0:
                return None
            C = (A[0] + num_x // len2, A[1] + num_y // len2)
            nv_list: List[Optional[Tuple[int, int]]] = [None, None, None]
            nv_list[va] = A
            nv_list[vb] = B
            nv_list[vc] = C
            new_vt = (nv_list[0], nv_list[1], nv_list[2])
            if verts[v] is None:
                verts[v] = new_vt  # type: ignore[assignment]
                nzs[v] = vnz
                q.append(v)
            elif verts[v] != new_vt or nzs[v] != vnz:
                return None

    full_verts: List[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]] = verts  # type: ignore[assignment]
    if any(vt is None for vt in full_verts):
        return None

    gw = topo.grid_w
    gh = topo.grid_h
    gw2 = 2 * gw
    gw4 = 4 * gw
    gh4 = 4 * gh
    pos4 = [
        (
            (vt[0][0] + vt[1][0] + 2 * vt[2][0]) // 2,
            (vt[0][1] + vt[1][1] + 2 * vt[2][1]) // 2,
        )
        for vt in full_verts
    ]

    if flip_orientation:
        full_verts = [
            ((gw2 - vt[0][0], vt[0][1]), (gw2 - vt[1][0], vt[1][1]), (gw2 - vt[2][0], vt[2][1]))
            for vt in full_verts
        ]
        pos4 = [(gw4 - p[0], p[1]) for p in pos4]
        nzs = [-z for z in nzs]

    min_x = min(p[0] >> 2 for p in pos4)
    max_x = max(p[0] >> 2 for p in pos4) + 1
    min_y = min(p[1] >> 2 for p in pos4)
    max_y = max(p[1] >> 2 for p in pos4) + 1
    w = max_x - min_x
    h = max_y - min_y
    if w > gw or h > gh:
        return None

    if shift_grid is not None:
        dx, dy = shift_grid
    elif center_in_grid:
        target_x0 = (gw - w) // 2
        target_y0 = (gh - h) // 2
        dx = target_x0 - min_x
        dy = target_y0 - min_y
    else:
        dx, dy = 0, 0

    if dx != 0 or dy != 0:
        dx2, dy2 = 2 * dx, 2 * dy
        dx4, dy4 = 4 * dx, 4 * dy
        full_verts = [
            (
                (vt[0][0] + dx2, vt[0][1] + dy2),
                (vt[1][0] + dx2, vt[1][1] + dy2),
                (vt[2][0] + dx2, vt[2][1] + dy2),
            )
            for vt in full_verts
        ]
        pos4 = [(p[0] + dx4, p[1] + dy4) for p in pos4]

    if any(p[0] < 0 or p[0] >= gw4 or p[1] < 0 or p[1] >= gh4 for p in pos4):
        return None

    return full_verts, pos4, nzs, (dx, dy)


def _condense_rigid_faces(
    topo: SheetTopology, folded_edges: FrozenSet[int], nzs: Sequence[int]
) -> Tuple[List[int], List[List[int]], List[int]]:
    """Deterministically group triangles linked by unfolded edges into rigid faces."""
    n = topo.num_tris
    face_of = [-1] * n
    face_tris: List[List[int]] = []
    face_nz: List[int] = []
    for t in range(n):
        if face_of[t] != -1:
            continue
        fid = len(face_tris)
        comp: List[int] = []
        q = deque([t])
        face_of[t] = fid
        while q:
            u = q.popleft()
            comp.append(u)
            for v, eid in topo.adj[u]:
                if eid not in folded_edges and face_of[v] == -1:
                    face_of[v] = fid
                    q.append(v)
        face_tris.append(comp)
        face_nz.append(nzs[t])
    return face_of, face_tris, face_nz


def _condense_rigid_faces_on_subset(
    topo: SheetTopology,
    active_tris: FrozenSet[int],
    folded_edges: FrozenSet[int],
    nzs: Dict[int, int],
) -> Tuple[Dict[int, int], List[List[int]], List[int]]:
    """Deterministically group active triangles linked by unfolded edges into rigid faces."""
    face_of: Dict[int, int] = {}
    face_tris: List[List[int]] = []
    face_nz: List[int] = []
    for t in sorted(active_tris):
        if t in face_of:
            continue
        fid = len(face_tris)
        comp: List[int] = []
        q = deque([t])
        face_of[t] = fid
        while q:
            u = q.popleft()
            comp.append(u)
            for v, eid in topo.adj[u]:
                if v in active_tris and eid not in folded_edges and v not in face_of:
                    face_of[v] = fid
                    q.append(v)
        face_tris.append(comp)
        face_nz.append(nzs[t])
    return face_of, face_tris, face_nz


def fold_crease_pattern_2d_on_subset(
    topo: SheetTopology,
    folded_edges: FrozenSet[int],
    *,
    active_tris: FrozenSet[int],
    root_tri: int,
    flip_orientation: bool = False,
    center_in_grid: bool = True,
    shift_grid: Optional[Tuple[int, int]] = None,
) -> Optional[
    Tuple[
        Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
        Dict[int, Tuple[int, int]],
        Dict[int, int],
        Tuple[int, int],
    ]
]:
    """Fold `active_tris` strictly in 2D via exact integer Coxeter BFS holonomy."""
    if not active_tris or root_tri not in active_tris:
        return None
    verts: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]] = {}
    nzs: Dict[int, int] = {}
    verts[root_tri] = topo.init_verts_2x[root_tri]
    nzs[root_tri] = 1
    q = deque([root_tri])

    while q:
        u = q.popleft()
        uv = verts[u]
        unz = nzs[u]
        for v, eid in topo.adj[u]:
            if v not in active_tris:
                continue
            t1, _ = topo.edges[eid]
            if u == t1:
                ua, ub = topo.edge_v_idx_t1[eid]
                va, vb = topo.edge_v_idx_t2[eid]
            else:
                ua, ub = topo.edge_v_idx_t2[eid]
                va, vb = topo.edge_v_idx_t1[eid]
            vc = 3 - va - vb
            A, B = uv[ua], uv[ub]
            init_v = topo.init_verts_2x[v]
            uA, uB, uC = init_v[va], init_v[vb], init_v[vc]
            dux, duy = uB[0] - uA[0], uB[1] - uA[1]
            dwx, dwy = uC[0] - uA[0], uC[1] - uA[1]
            dvx, dvy = B[0] - A[0], B[1] - A[1]
            len2 = dux * dux + duy * duy
            dot_u = dwx * dux + dwy * duy
            dot_p = dwx * (-duy) + dwy * dux
            vnz = -unz if (eid in folded_edges) else unz
            num_x = dot_u * dvx + vnz * dot_p * (-dvy)
            num_y = dot_u * dvy + vnz * dot_p * dvx
            if num_x % len2 != 0 or num_y % len2 != 0:
                return None
            C = (A[0] + num_x // len2, A[1] + num_y // len2)
            nv_list: List[Optional[Tuple[int, int]]] = [None, None, None]
            nv_list[va] = A
            nv_list[vb] = B
            nv_list[vc] = C
            new_vt = (nv_list[0], nv_list[1], nv_list[2])
            if v not in verts:
                verts[v] = new_vt  # type: ignore[assignment]
                nzs[v] = vnz
                q.append(v)
            elif verts[v] != new_vt or nzs[v] != vnz:
                return None

    if len(verts) != len(active_tris):
        return None

    gw = topo.grid_w
    gh = topo.grid_h
    gw2 = 2 * gw
    gw4 = 4 * gw
    gh4 = 4 * gh
    pos4: Dict[int, Tuple[int, int]] = {
        vt: (
            (vt_pts[0][0] + vt_pts[1][0] + 2 * vt_pts[2][0]) // 2,
            (vt_pts[0][1] + vt_pts[1][1] + 2 * vt_pts[2][1]) // 2,
        )
        for vt, vt_pts in verts.items()
    }

    if flip_orientation:
        verts = {
            vt: (
                (gw2 - vt_pts[0][0], vt_pts[0][1]),
                (gw2 - vt_pts[1][0], vt_pts[1][1]),
                (gw2 - vt_pts[2][0], vt_pts[2][1]),
            )
            for vt, vt_pts in verts.items()
        }
        pos4 = {vt: (gw4 - p[0], p[1]) for vt, p in pos4.items()}
        nzs = {vt: -z for vt, z in nzs.items()}

    min_x = min(p[0] >> 2 for p in pos4.values())
    max_x = max(p[0] >> 2 for p in pos4.values()) + 1
    min_y = min(p[1] >> 2 for p in pos4.values())
    max_y = max(p[1] >> 2 for p in pos4.values()) + 1
    w = max_x - min_x
    h = max_y - min_y
    if w > gw or h > gh:
        return None

    if shift_grid is not None:
        dx, dy = shift_grid
    elif center_in_grid:
        target_x0 = (gw - w) // 2
        target_y0 = (gh - h) // 2
        dx = target_x0 - min_x
        dy = target_y0 - min_y
    else:
        dx, dy = 0, 0

    if dx != 0 or dy != 0:
        dx2, dy2 = 2 * dx, 2 * dy
        dx4, dy4 = 4 * dx, 4 * dy
        verts = {
            vt: (
                (vt_pts[0][0] + dx2, vt_pts[0][1] + dy2),
                (vt_pts[1][0] + dx2, vt_pts[1][1] + dy2),
                (vt_pts[2][0] + dx2, vt_pts[2][1] + dy2),
            )
            for vt, vt_pts in verts.items()
        }
        pos4 = {vt: (p[0] + dx4, p[1] + dy4) for vt, p in pos4.items()}

    if any(p[0] < 0 or p[0] >= gw4 or p[1] < 0 or p[1] >= gh4 for p in pos4.values()):
        return None

    return verts, pos4, nzs, (dx, dy)


def _extract_macro_folded_edges(
    topo: SheetTopology, active_tris: FrozenSet[int], macro_nz: Dict[int, int]
) -> FrozenSet[int]:
    return frozenset(
        eid
        for eid, (t1, t2) in enumerate(topo.edges)
        if t1 in active_tris and t2 in active_tris and macro_nz[t1] != macro_nz[t2]
    )


def _extract_macro_mv_assignment(
    topo: SheetTopology,
    macro_nz: Dict[int, int],
    macro_z: Dict[int, int],
    folded_edges: FrozenSet[int],
) -> Dict[int, str]:
    mv: Dict[int, str] = {}
    for eid in folded_edges:
        t1, t2 = topo.edges[eid]
        nz1, nz2 = macro_nz[t1], macro_nz[t2]
        if nz1 == nz2:
            continue
        pos_vt, neg_vt = (t1, t2) if nz1 > 0 else (t2, t1)
        mv[eid] = "V" if macro_z[neg_vt] > macro_z[pos_vt] else "M"
    return mv


def _check_macro_non_crossing(
    topo: SheetTopology,
    active_tris: FrozenSet[int],
    macro_verts: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    macro_pos4: Dict[int, Tuple[int, int]],
    macro_z: Dict[int, int],
) -> bool:
    seen_pos_z: Dict[Tuple[int, int], Set[int]] = defaultdict(set)
    for vt in active_tris:
        p4 = macro_pos4[vt]
        z = macro_z[vt]
        zs = seen_pos_z[p4]
        if z in zs:
            return False
        zs.add(z)

    seg_bridges: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)
    seg_hinges_neg: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)
    seg_hinges_pos: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)

    for eid, (t1, t2) in enumerate(topo.edges):
        if t1 not in active_tris or t2 not in active_tris:
            continue
        ia, ib = topo.edge_v_idx_t1[eid]
        va, vb = macro_verts[t1][ia], macro_verts[t1][ib]
        a, b = (va, vb) if va < vb else (vb, va)
        ax4, ay4 = 2 * a[0], 2 * a[1]
        dx, dy = 2 * b[0] - ax4, 2 * b[1] - ay4
        p1, p2 = macro_pos4[t1], macro_pos4[t2]
        c1 = dx * (p1[1] - ay4) - dy * (p1[0] - ax4)
        c2 = dx * (p2[1] - ay4) - dy * (p2[0] - ax4)
        s1 = 1 if c1 > 0 else -1
        s2 = 1 if c2 > 0 else -1
        z1, z2 = macro_z[t1], macro_z[t2]
        if s1 == s2:
            zlo, zhi = (z1, z2) if z1 < z2 else (z2, z1)
            if s1 < 0:
                seg_hinges_neg[(a, b)].append((zlo, zhi))
            else:
                seg_hinges_pos[(a, b)].append((zlo, zhi))
        else:
            z_neg = z1 if s1 < 0 else z2
            z_pos = z2 if s1 < 0 else z1
            seg_bridges[(a, b)].append((z_neg, z_pos))

    all_segs = set(seg_bridges.keys()) | set(seg_hinges_neg.keys()) | set(seg_hinges_pos.keys())
    for seg in all_segs:
        bridges = seg_bridges.get(seg, [])
        h_neg = seg_hinges_neg.get(seg, [])
        h_pos = seg_hinges_pos.get(seg, [])
        if len(bridges) > 1:
            bridges.sort()
            for i in range(len(bridges) - 1):
                if bridges[i][1] >= bridges[i + 1][1]:
                    return False
        for hinges in (h_neg, h_pos):
            if len(hinges) > 1:
                hinges.sort(key=lambda x: (x[0], -x[1]))
                for i in range(len(hinges)):
                    lo1, hi1 = hinges[i]
                    for j in range(i + 1, len(hinges)):
                        lo2, hi2 = hinges[j]
                        if lo2 >= hi1:
                            break
                        if hi2 > hi1:
                            return False
        if bridges and h_neg:
            for z_neg, _ in bridges:
                for zlo, zhi in h_neg:
                    if zlo < z_neg < zhi:
                        return False
        if bridges and h_pos:
            for _, z_pos in bridges:
                for zlo, zhi in h_pos:
                    if zlo < z_pos < zhi:
                        return False
    return True


def lift_packet_macro_state(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    macro_verts: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    macro_pos4: Dict[int, Tuple[int, int]],
    macro_nz: Dict[int, int],
    macro_z: Dict[int, int],
) -> Optional[List[TriangleState]]:
    """Lift a virtual packet CP solution onto the physical laminated sheet triangles of `prev_state`."""
    pos4_to_vt = {topo.init_pos_4x[vt]: vt for vt in range(topo.num_tris)}
    max_pz = max((ts.z for ts in prev_state), default=0)
    span = max_pz + 2
    raw_verts: List[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]] = []
    raw_pos4: List[Tuple[int, int]] = []
    raw_nz: List[int] = []
    raw_z: List[int] = []
    for ts in prev_state:
        vt = pos4_to_vt.get(ts.pos_4x)
        if vt is None or vt not in macro_verts or vt not in macro_pos4 or vt not in macro_nz or vt not in macro_z:
            return None
        uv = topo.init_verts_2x[vt]
        mv = macro_verts[vt]
        try:
            nv = (
                mv[uv.index(ts.verts_2x[0])],
                mv[uv.index(ts.verts_2x[1])],
                mv[uv.index(ts.verts_2x[2])],
            )
        except ValueError:
            return None
        mnz = macro_nz[vt]
        sub_z = ts.z if mnz > 0 else (max_pz - ts.z)
        raw_verts.append(nv)
        raw_pos4.append(macro_pos4[vt])
        raw_nz.append(ts.nz * mnz)
        raw_z.append(macro_z[vt] * span + sub_z)
    uniq = sorted(set(raw_z))
    z_rank = {zv: idx for idx, zv in enumerate(uniq)}
    return [
        TriangleState(ts.tri_id, raw_verts[i], raw_pos4[i], z_rank[raw_z[i]], raw_nz[i])
        for i, ts in enumerate(prev_state)
    ]


def solve_layer_order(
    topo: SheetTopology,
    folded_edges: FrozenSet[int],
    *,
    root_tri: int = 0,
    flip_orientation: bool = False,
    fixed_mv: Optional[Dict[int, str]] = None,
    require_top_nz: Optional[int] = 1,
    require_bottom_nz: Optional[int] = -1,
    allow_cyclic: bool = True,
    prefer_cyclic: bool = False,
    max_solutions: int = 6,
    node_limit: int = 35000,
    work_limit: int = 2_000_000,
    rng: Optional[random.Random] = None,
) -> List[LayerOrderSolution]:
    """Solve valid 3D non-crossing layer orderings for a 2D flat-foldable CreasePattern."""
    if not folded_edges:
        return []
    if not check_kawasaki(topo, folded_edges):
        return []

    folded_2d = fold_crease_pattern_2d(
        topo, folded_edges, root_tri=root_tri, flip_orientation=flip_orientation, center_in_grid=True
    )
    if folded_2d is None:
        return []
    verts, pos4, nzs, shift_grid = folded_2d
    n = topo.num_tris

    face_of, face_tris, face_nz = _condense_rigid_faces(topo, folded_edges, nzs)
    num_faces = len(face_tris)
    if num_faces < 2:
        return []

    # 1. Build spatial overlap stacks per pos_4x & verify rigid self-overlap / face requirements
    stacks: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for t in range(n):
        stacks[pos4[t]].append(face_of[t])

    unique_stacks: List[Tuple[int, ...]] = []
    seen_st: Set[Tuple[int, ...]] = set()
    for flist in stacks.values():
        if len(set(flist)) != len(flist):
            return []
        if require_top_nz is not None and not any(face_nz[f] == require_top_nz for f in flist):
            return []
        if require_bottom_nz is not None and not any(face_nz[f] == require_bottom_nz for f in flist):
            return []
        if len(flist) > 1:
            fs = tuple(sorted(flist))
            if fs not in seen_st:
                seen_st.add(fs)
                unique_stacks.append(fs)

    # 2. Extract 2D folded-segment hinges, bridges, and folded-edge face pairs
    seg_hinges: Dict[Tuple[Tuple[Tuple[int, int], Tuple[int, int]], int], Set[Tuple[int, int]]] = defaultdict(set)
    seg_bridges: Dict[Tuple[Tuple[int, int], Tuple[int, int]], Set[int]] = defaultdict(set)
    folded_face_edges: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    edge_pair_list: List[Tuple[int, int, int]] = []  # (eid, f_pos, f_neg)

    for eid, (t1, t2) in enumerate(topo.edges):
        va, vb = topo.edge_v_idx_t1[eid]
        a, b = verts[t1][va], verts[t1][vb]
        if b < a:
            a, b = b, a
        ax4, ay4 = 2 * a[0], 2 * a[1]
        dx, dy = 2 * b[0] - ax4, 2 * b[1] - ay4
        c1 = dx * (pos4[t1][1] - ay4) - dy * (pos4[t1][0] - ax4)
        c2 = dx * (pos4[t2][1] - ay4) - dy * (pos4[t2][0] - ax4)
        s1 = 1 if c1 > 0 else -1
        s2 = 1 if c2 > 0 else -1
        f1, f2 = face_of[t1], face_of[t2]
        if s1 == s2:
            seg_hinges[((a, b), s1)].add((f1, f2) if f1 < f2 else (f2, f1))
        else:
            seg_bridges[(a, b)].add(f1)
        if eid in folded_edges and f1 != f2:
            lo, hi = (f1, f2) if f1 < f2 else (f2, f1)
            folded_face_edges[(lo, hi)].append(eid)
            f_pos, f_neg = (f1, f2) if face_nz[f1] > 0 else (f2, f1)
            edge_pair_list.append((eid, f_pos, f_neg))

    # Index interior vertices for fast incremental Maekawa pruning
    gw2 = 2 * topo.grid_w
    gh2 = 2 * topo.grid_h
    vert_edges: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    for eid, f_pos, f_neg in edge_pair_list:
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        if 0 < pa[0] < gw2 and 0 < pa[1] < gh2:
            vert_edges[pa].append((f_pos, f_neg))
        if 0 < pb[0] < gw2 and 0 < pb[1] < gh2:
            vert_edges[pb].append((f_pos, f_neg))

    verts_by_pair: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    vert_inc_list: List[List[Tuple[int, int]]] = []
    for inc in vert_edges.values():
        vid = len(vert_inc_list)
        vert_inc_list.append(inc)
        seen_vp: Set[Tuple[int, int]] = set()
        for f_pos, f_neg in inc:
            p = (f_pos, f_neg) if f_pos < f_neg else (f_neg, f_pos)
            if p not in seen_vp:
                seen_vp.add(p)
                verts_by_pair[p].append(vid)

    # 3. Collect CSP constraints over active face pairs (a < b)
    eq_adj: Dict[Tuple[int, int], Set[Tuple[Tuple[int, int], int]]] = defaultdict(set)
    hh_pairs: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()
    active_pairs: Set[Tuple[int, int]] = set()

    for st in unique_stacks:
        for i in range(len(st)):
            for j in range(i + 1, len(st)):
                active_pairs.add((st[i], st[j]))
    active_pairs.update(folded_face_edges.keys())

    def _norm_pair(u: int, v: int) -> Tuple[int, int, int]:
        return (u, v, 1) if u < v else (v, u, -1)

    for (seg, _), hinges in seg_hinges.items():
        hlist = sorted(hinges)
        for i in range(len(hlist)):
            a, b = hlist[i]
            for j in range(i + 1, len(hlist)):
                c, d = hlist[j]
                if len({a, b, c, d}) == 4:
                    hh_pairs.add((hlist[i], hlist[j]))
        for c in seg_bridges.get(seg, ()):
            for a, b in hlist:
                if c != a and c != b:
                    p1, q1, s1 = _norm_pair(a, c)
                    p2, q2, s2 = _norm_pair(b, c)
                    sgn = s1 * s2
                    eq_adj[(p1, q1)].add(((p2, q2), sgn))
                    eq_adj[(p2, q2)].add(((p1, q1), sgn))
                    active_pairs.add((p1, q1))
                    active_pairs.add((p2, q2))

    hh_list = list(hh_pairs)
    hh_by_pair: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for idx, ((a, b), (c, d)) in enumerate(hh_list):
        for u, v in ((a, b), (c, d), (a, c), (a, d), (b, c), (b, d)):
            p, q, _ = _norm_pair(u, v)
            hh_by_pair[(p, q)].append(idx)
            active_pairs.add((p, q))

    stacks_by_pair: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    triples_by_pair: Dict[Tuple[int, int], List[Tuple[int, int, int]]] = defaultdict(list)
    seen_triples: Set[Tuple[int, int, int]] = set()
    for s_idx, st in enumerate(unique_stacks):
        m = len(st)
        expand_triples = m <= 24
        for i in range(m):
            for j in range(i + 1, m):
                stacks_by_pair[(st[i], st[j])].append(s_idx)
                if not expand_triples:
                    continue
                for k in range(j + 1, m):
                    t3 = (st[i], st[j], st[k])
                    if t3 not in seen_triples:
                        seen_triples.add(t3)
                        triples_by_pair[(t3[0], t3[1])].append(t3)
                        triples_by_pair[(t3[1], t3[2])].append(t3)
                        triples_by_pair[(t3[0], t3[2])].append(t3)

    # 4. Backtracking state and propagation engine
    # val[a][b] == +1 means face a sits BELOW face b (z[a] < z[b]); -1 means z[a] > z[b]
    val = [[0] * num_faces for _ in range(num_faces)]
    trail: List[Tuple[int, int]] = []
    work = [0]
    budget_hit = [False]

    def _assign(a: int, b: int, v: int) -> bool:
        cur = val[a][b]
        if cur != 0:
            return cur == v
        val[a][b] = v
        val[b][a] = -v
        trail.append((a, b))
        return True

    def _propagate(start_idx: int) -> bool:
        idx = start_idx
        while idx < len(trail):
            work[0] += 1
            if work[0] >= work_limit:
                budget_hit[0] = True
                return False
            u, v = trail[idx]
            idx += 1
            a, b = (u, v) if u < v else (v, u)
            ab = val[a][b]

            # A. Bridge-hinge equalities
            eqs = eq_adj.get((a, b), ())
            work[0] += len(eqs)
            for (p, q), sgn in eqs:
                if not _assign(p, q, ab * sgn):
                    return False

            # B. Local stack 3-cycle prevention
            tlist = triples_by_pair.get((a, b), ())
            work[0] += len(tlist)
            for x, y, z in tlist:
                xy, yz, xz = val[x][y], val[y][z], val[x][z]
                if xy and yz and xy == yz and not _assign(x, z, xy):
                    return False
                if xy and xz and xy == -xz and not _assign(y, z, xz):
                    return False
                if yz and xz and yz == -xz and not _assign(x, y, xz):
                    return False

            # C. Hinge-hinge non-interleaving
            h_idxs = hh_by_pair.get((a, b), ())
            work[0] += len(h_idxs)
            for h_idx in h_idxs:
                (ha, hb), (hc, hd) = hh_list[h_idx]
                for A, B, C, D in ((ha, hb, hc, hd), (hc, hd, ha, hb)):
                    ac, cb = val[A][C], val[C][B]
                    ad, db = val[A][D], val[D][B]
                    bc_known = bool(ac and cb)
                    bd_known = bool(ad and db)
                    if bc_known and bd_known:
                        if (ac == cb) != (ad == db):
                            return False
                    elif bc_known:
                        want_between = ac == cb
                        if ad:
                            if not _assign(D, B, ad if want_between else -ad):
                                return False
                        elif db:
                            if not _assign(A, D, db if want_between else -db):
                                return False
                    elif bd_known:
                        want_between = ad == db
                        if ac:
                            if not _assign(C, B, ac if want_between else -ac):
                                return False
                        elif cb:
                            if not _assign(A, C, cb if want_between else -cb):
                                return False

            # D. Top/bottom visibility propagation on affected stacks (with early exit)
            for s_idx in stacks_by_pair.get((a, b), ()):
                st = unique_stacks[s_idx]
                work[0] += len(st)
                if work[0] >= work_limit:
                    budget_hit[0] = True
                    return False
                if require_top_nz is not None:
                    top_cands: List[int] = []
                    for f in st:
                        if face_nz[f] == require_top_nz:
                            work[0] += len(st)
                            if work[0] >= work_limit:
                                budget_hit[0] = True
                                return False
                            if not any(val[f][g] == 1 for g in st if g != f):
                                top_cands.append(f)
                                if len(top_cands) >= 2:
                                    break
                    if not top_cands:
                        return False
                    if len(top_cands) == 1:
                        w = top_cands[0]
                        for g in st:
                            if g != w and not _assign(g, w, 1):
                                return False
                if require_bottom_nz is not None:
                    bot_cands: List[int] = []
                    for f in st:
                        if face_nz[f] == require_bottom_nz:
                            work[0] += len(st)
                            if work[0] >= work_limit:
                                budget_hit[0] = True
                                return False
                            if not any(val[g][f] == 1 for g in st if g != f):
                                bot_cands.append(f)
                                if len(bot_cands) >= 2:
                                    break
                    if not bot_cands:
                        return False
                    if len(bot_cands) == 1:
                        w = bot_cands[0]
                        for g in st:
                            if g != w and not _assign(w, g, 1):
                                return False

            # E. Incremental Maekawa check on fully decided interior vertices
            vids = verts_by_pair.get((a, b), ())
            work[0] += len(vids)
            for vid in vids:
                inc = vert_inc_list[vid]
                m_cnt = 0
                v_cnt = 0
                all_set = True
                for fp, fn in inc:
                    rel = val[fp][fn]
                    if rel == 0:
                        all_set = False
                        break
                    if rel > 0:
                        v_cnt += 1
                    else:
                        m_cnt += 1
                if all_set and abs(m_cnt - v_cnt) != 2:
                    return False

        return True

    def _undo(mark: int) -> None:
        while len(trail) > mark:
            a, b = trail.pop()
            val[a][b] = 0
            val[b][a] = 0

    # Apply initial visibility bounds and user-supplied fixed_mv constraints
    for st in unique_stacks:
        if require_top_nz is not None:
            pos = [f for f in st if face_nz[f] == require_top_nz]
            if len(pos) == 1:
                w = pos[0]
                for g in st:
                    if g != w and not _assign(g, w, 1):
                        return []
        if require_bottom_nz is not None:
            neg = [f for f in st if face_nz[f] == require_bottom_nz]
            if len(neg) == 1:
                w = neg[0]
                for g in st:
                    if g != w and not _assign(w, g, 1):
                        return []

    if fixed_mv:
        for eid, pol in fixed_mv.items():
            if eid not in folded_edges or pol not in ("M", "V"):
                return []
            t1, t2 = topo.edges[eid]
            f1, f2 = face_of[t1], face_of[t2]
            if f1 == f2:
                return []
            f_pos, f_neg = (f1, f2) if face_nz[f1] > 0 else (f2, f1)
            want = 1 if pol == "V" else -1
            if not _assign(f_pos, f_neg, want):
                return []

    if not _propagate(0):
        return []

    ordered_pairs = sorted(
        active_pairs,
        key=lambda p: -(
            len(eq_adj.get(p, ())) * 4
            + len(hh_by_pair.get(p, ())) * 2
            + len(triples_by_pair.get(p, ())) * 2
            + len(verts_by_pair.get(p, ()))
        ),
    )

    comp_v, non_orth_v = count_crease_vertices(topo, folded_edges)
    pos_to_tris: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for t in range(n):
        pos_to_tris[pos4[t]].append(t)

    cyclic_solutions: List[LayerOrderSolution] = []
    acyclic_solutions: List[LayerOrderSolution] = []
    seen_layouts: Set[Tuple[FrozenSet[int], FrozenSet[int], bool]] = set()
    nodes = [0]

    def _extract_candidate() -> Optional[LayerOrderSolution]:
        indeg = [0] * num_faces
        adj: List[List[int]] = [[] for _ in range(num_faces)]
        for a, b in active_pairs:
            v = val[a][b]
            if v == 1:
                adj[a].append(b)
                indeg[b] += 1
            elif v == -1:
                adj[b].append(a)
                indeg[a] += 1

        q = deque(f for f in range(num_faces) if indeg[f] == 0)
        z_face = [0] * num_faces
        rank = 0
        while q:
            u = q.popleft()
            z_face[u] = rank
            rank += 1
            for w in adj[u]:
                indeg[w] -= 1
                if indeg[w] == 0:
                    q.append(w)

        is_cyclic = rank != num_faces
        if is_cyclic and not allow_cyclic:
            return None
        if not is_cyclic and prefer_cyclic and len(acyclic_solutions) >= max_solutions:
            return None

        if not is_cyclic:
            st = [
                TriangleState(t, verts[t], pos4[t], z_face[face_of[t]], nzs[t])
                for t in range(n)
            ]
        else:
            # Local stack ranks preserve exact Justin non-crossing geometry in cyclic pinwheel weaves!
            z_tri = [0] * n
            for p, flist in stacks.items():
                order = sorted(
                    flist,
                    key=lambda f: (sum(1 for g in flist if g != f and val[g][f] == 1), f),
                )
                rk_map = {f: idx for idx, f in enumerate(order)}
                for t in pos_to_tris[p]:
                    z_tri[t] = rk_map[face_of[t]]
            st = [TriangleState(t, verts[t], pos4[t], z_tri[t], nzs[t]) for t in range(n)]

        if not (check_mesh_isometry(topo, st) and check_non_crossing(topo, st)):
            return None
        mv = extract_mv_assignment(topo, st, folded_edges)
        if len(mv) != len(folded_edges) or not check_maekawa(topo, mv):
            return None
        if fixed_mv:
            for eid, pol in fixed_mv.items():
                if mv.get(eid) != pol:
                    return None

        top_tris: Set[int] = set()
        bot_tris: Set[int] = set()
        for p, flist in stacks.items():
            # Identify actual topmost & bottommost triangle ids for layout deduplication
            tids = pos_to_tris[p]
            top_t = max(tids, key=lambda ti: st[ti].z)
            bot_t = min(tids, key=lambda ti: st[ti].z)
            top_tris.add(top_t)
            bot_tris.add(bot_t)
        lsig = (frozenset(top_tris), frozenset(bot_tris), is_cyclic)
        if lsig in seen_layouts:
            return None
        seen_layouts.add(lsig)

        interlocked = bool(is_cyclic or non_orth_v >= 2 or (comp_v >= 4 and len(folded_edges) >= 32))
        return LayerOrderSolution(
            state=st,
            mv_assignment=mv,
            is_cyclic=is_cyclic,
            num_faces=num_faces,
            compound_vertices=comp_v,
            non_orthogonal_vertices=non_orth_v,
            is_interlocked=interlocked,
            shift_grid=shift_grid,
            flip_orientation=flip_orientation,
            root_tri=root_tri,
        )

    def _done_collecting() -> bool:
        if prefer_cyclic:
            return len(cyclic_solutions) >= max_solutions
        return (len(cyclic_solutions) + len(acyclic_solutions)) >= max_solutions

    def _dfs() -> None:
        if _done_collecting() or nodes[0] >= node_limit or budget_hit[0]:
            return
        nodes[0] += 1
        work[0] += 1
        if work[0] >= work_limit:
            budget_hit[0] = True
            return

        pick: Optional[Tuple[int, int]] = None
        for a, b in ordered_pairs:
            if val[a][b] == 0:
                pick = (a, b)
                break
        if pick is None:
            sol = _extract_candidate()
            if sol is not None:
                if sol.is_cyclic:
                    cyclic_solutions.append(sol)
                else:
                    acyclic_solutions.append(sol)
            return

        a, b = pick
        choices = (1, -1) if (rng is None or rng.random() < 0.5) else (-1, 1)
        for ch in choices:
            mark = len(trail)
            if _assign(a, b, ch) and _propagate(mark):
                _dfs()
            _undo(mark)
            if _done_collecting() or nodes[0] >= node_limit or budget_hit[0]:
                return

    _dfs()
    if prefer_cyclic:
        combined = cyclic_solutions + acyclic_solutions
    else:
        combined = acyclic_solutions + cyclic_solutions
    return combined[:max_solutions]


def solve_packet_layer_order(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    folded_edges: FrozenSet[int],
    *,
    root_tri: Optional[int] = None,
    flip_orientation: bool = False,
    fixed_mv: Optional[Dict[int, str]] = None,
    require_top_nz: Optional[int] = 1,
    require_bottom_nz: Optional[int] = -1,
    allow_cyclic: bool = True,
    prefer_cyclic: bool = False,
    max_solutions: int = 6,
    node_limit: int = 35000,
    work_limit: int = 2_000_000,
    rng: Optional[random.Random] = None,
) -> List[PacketLayerOrderSolution]:
    """Solve valid 3D non-crossing layer orderings for a CreasePattern folded onto `prev_state`."""
    if not folded_edges or len(prev_state) != topo.num_tris:
        return []
    if not (
        check_mesh_isometry(topo, prev_state)
        and check_non_crossing(topo, prev_state)
        and _in_bounds(prev_state, topo.grid_w, topo.grid_h)
    ):
        return []

    active_tris = occupied_virtual_tris(topo, prev_state)
    if len(active_tris) < 2:
        return []
    orig_folded_edges: Set[int] = set()
    for eid in folded_edges:
        if isinstance(eid, bool) or not isinstance(eid, int) or not (0 <= eid < len(topo.edges)):
            return []
        orig_folded_edges.add(eid)
    orig_edges_frozen = frozenset(orig_folded_edges)
    folded_edges = frozenset(
        eid
        for eid in orig_edges_frozen
        if topo.edges[eid][0] in active_tris and topo.edges[eid][1] in active_tris
    )
    if not folded_edges:
        return []
    if fixed_mv is not None:
        if not isinstance(fixed_mv, dict):
            return []
        projected_mv: Dict[int, str] = {}
        for raw_eid, pol in fixed_mv.items():
            if isinstance(raw_eid, bool) or not isinstance(raw_eid, int):
                return []
            if raw_eid not in orig_edges_frozen or pol not in ("M", "V"):
                return []
            if raw_eid in folded_edges:
                projected_mv[raw_eid] = pol
        fixed_mv = projected_mv if projected_mv else None

    pos4_to_vt = {topo.init_pos_4x[vt]: vt for vt in range(topo.num_tris)}
    sheet_vt = [pos4_to_vt[ts.pos_4x] for ts in prev_state]
    active_edge_pairs: Set[Tuple[int, int]] = set()
    for eid in folded_edges:
        t1, t2 = topo.edges[eid]
        active_edge_pairs.add((t1, t2))
        active_edge_pairs.add((t2, t1))
    if not any((sheet_vt[st1], sheet_vt[st2]) in active_edge_pairs for st1, st2 in topo.edges):
        return []

    if root_tri is None:
        root_tri = min(active_tris)
    elif root_tri not in active_tris:
        return []

    if not check_kawasaki_on_subset(topo, folded_edges, active_tris):
        return []

    folded_2d = fold_crease_pattern_2d_on_subset(
        topo,
        folded_edges,
        active_tris=active_tris,
        root_tri=root_tri,
        flip_orientation=flip_orientation,
        center_in_grid=True,
    )
    if folded_2d is None:
        return []
    verts, pos4, nzs, shift_grid = folded_2d

    # Compute top/bottom printed polarity per virtual triangle in prev_state
    by_vt: Dict[int, List[TriangleState]] = defaultdict(list)
    for ts in prev_state:
        by_vt[sheet_vt[ts.tri_id]].append(ts)
    vt_top_nz: Dict[int, int] = {}
    vt_bot_nz: Dict[int, int] = {}
    for vt, grp in by_vt.items():
        vt_top_nz[vt] = max(grp, key=lambda item: item.z).nz
        vt_bot_nz[vt] = min(grp, key=lambda item: item.z).nz

    face_of, face_tris, face_nz = _condense_rigid_faces_on_subset(topo, active_tris, folded_edges, nzs)
    num_faces = len(face_tris)
    if num_faces < 2:
        return []

    stacks_vt: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for vt in sorted(active_tris):
        stacks_vt[pos4[vt]].append(vt)

    unique_stacks: List[Tuple[Tuple[int, bool, bool], ...]] = []
    seen_st: Set[Tuple[Tuple[int, bool, bool], ...]] = set()
    for vt_list in stacks_vt.values():
        flist = [face_of[vt] for vt in vt_list]
        if len(set(flist)) != len(flist):
            return []
        st_items: List[Tuple[int, bool, bool]] = []
        has_top = False
        has_bot = False
        for vt in vt_list:
            f = face_of[vt]
            fnz = face_nz[f]
            top_out = vt_top_nz[vt] if fnz > 0 else -vt_bot_nz[vt]
            bot_out = vt_bot_nz[vt] if fnz > 0 else -vt_top_nz[vt]
            can_top = require_top_nz is None or top_out == require_top_nz
            can_bot = require_bottom_nz is None or bot_out == require_bottom_nz
            if can_top:
                has_top = True
            if can_bot:
                has_bot = True
            st_items.append((f, can_top, can_bot))
        if require_top_nz is not None and not has_top:
            return []
        if require_bottom_nz is not None and not has_bot:
            return []
        if len(st_items) > 1:
            st_key = tuple(sorted(st_items))
            if st_key not in seen_st:
                seen_st.add(st_key)
                unique_stacks.append(st_key)

    seg_hinges: Dict[Tuple[Tuple[Tuple[int, int], Tuple[int, int]], int], Set[Tuple[int, int]]] = defaultdict(set)
    seg_bridges: Dict[Tuple[Tuple[int, int], Tuple[int, int]], Set[int]] = defaultdict(set)
    folded_face_edges: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    edge_pair_list: List[Tuple[int, int, int]] = []

    for eid, (t1, t2) in enumerate(topo.edges):
        if t1 not in active_tris or t2 not in active_tris:
            continue
        va, vb = topo.edge_v_idx_t1[eid]
        a, b = verts[t1][va], verts[t1][vb]
        if b < a:
            a, b = b, a
        ax4, ay4 = 2 * a[0], 2 * a[1]
        dx, dy = 2 * b[0] - ax4, 2 * b[1] - ay4
        c1 = dx * (pos4[t1][1] - ay4) - dy * (pos4[t1][0] - ax4)
        c2 = dx * (pos4[t2][1] - ay4) - dy * (pos4[t2][0] - ax4)
        s1 = 1 if c1 > 0 else -1
        s2 = 1 if c2 > 0 else -1
        f1, f2 = face_of[t1], face_of[t2]
        if s1 == s2:
            seg_hinges[((a, b), s1)].add((f1, f2) if f1 < f2 else (f2, f1))
        else:
            seg_bridges[(a, b)].add(f1)
        if eid in folded_edges and f1 != f2:
            lo, hi = (f1, f2) if f1 < f2 else (f2, f1)
            folded_face_edges[(lo, hi)].append(eid)
            f_pos, f_neg = (f1, f2) if face_nz[f1] > 0 else (f2, f1)
            edge_pair_list.append((eid, f_pos, f_neg))

    interior_verts = _interior_verts_on_subset(topo, active_tris)
    vert_edges: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    for eid, f_pos, f_neg in edge_pair_list:
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = topo.init_verts_2x[t1][ia]
        pb = topo.init_verts_2x[t1][ib]
        if pa in interior_verts:
            vert_edges[pa].append((f_pos, f_neg))
        if pb in interior_verts:
            vert_edges[pb].append((f_pos, f_neg))

    verts_by_pair: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    vert_inc_list: List[List[Tuple[int, int]]] = []
    for inc in vert_edges.values():
        vid = len(vert_inc_list)
        vert_inc_list.append(inc)
        seen_vp: Set[Tuple[int, int]] = set()
        for f_pos, f_neg in inc:
            p = (f_pos, f_neg) if f_pos < f_neg else (f_neg, f_pos)
            if p not in seen_vp:
                seen_vp.add(p)
                verts_by_pair[p].append(vid)

    eq_adj: Dict[Tuple[int, int], Set[Tuple[Tuple[int, int], int]]] = defaultdict(set)
    hh_pairs: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()
    active_pairs: Set[Tuple[int, int]] = set()

    for st_items in unique_stacks:
        m = len(st_items)
        for i in range(m):
            for j in range(i + 1, m):
                fi, fj = st_items[i][0], st_items[j][0]
                active_pairs.add((fi, fj) if fi < fj else (fj, fi))
    active_pairs.update(folded_face_edges.keys())

    def _norm_pair(u: int, v: int) -> Tuple[int, int, int]:
        return (u, v, 1) if u < v else (v, u, -1)

    for (seg, _), hinges in seg_hinges.items():
        hlist = sorted(hinges)
        for i in range(len(hlist)):
            a, b = hlist[i]
            for j in range(i + 1, len(hlist)):
                c, d = hlist[j]
                if len({a, b, c, d}) == 4:
                    hh_pairs.add((hlist[i], hlist[j]))
        for c in seg_bridges.get(seg, ()):
            for a, b in hlist:
                if c != a and c != b:
                    p1, q1, s1 = _norm_pair(a, c)
                    p2, q2, s2 = _norm_pair(b, c)
                    sgn = s1 * s2
                    eq_adj[(p1, q1)].add(((p2, q2), sgn))
                    eq_adj[(p2, q2)].add(((p1, q1), sgn))
                    active_pairs.add((p1, q1))
                    active_pairs.add((p2, q2))

    hh_list = list(hh_pairs)
    hh_by_pair: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for idx, ((a, b), (c, d)) in enumerate(hh_list):
        for u, v in ((a, b), (c, d), (a, c), (a, d), (b, c), (b, d)):
            p, q, _ = _norm_pair(u, v)
            hh_by_pair[(p, q)].append(idx)
            active_pairs.add((p, q))

    stacks_by_pair: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    triples_by_pair: Dict[Tuple[int, int], List[Tuple[int, int, int]]] = defaultdict(list)
    seen_triples: Set[Tuple[int, int, int]] = set()
    for s_idx, st_items in enumerate(unique_stacks):
        st = tuple(sorted(item[0] for item in st_items))
        m = len(st)
        expand_triples = m <= 24
        for i in range(m):
            for j in range(i + 1, m):
                stacks_by_pair[(st[i], st[j])].append(s_idx)
                if not expand_triples:
                    continue
                for k in range(j + 1, m):
                    t3 = (st[i], st[j], st[k])
                    if t3 not in seen_triples:
                        seen_triples.add(t3)
                        triples_by_pair[(t3[0], t3[1])].append(t3)
                        triples_by_pair[(t3[1], t3[2])].append(t3)
                        triples_by_pair[(t3[0], t3[2])].append(t3)

    val = [[0] * num_faces for _ in range(num_faces)]
    trail: List[Tuple[int, int]] = []
    work = [0]
    budget_hit = [False]

    def _assign(a: int, b: int, v: int) -> bool:
        cur = val[a][b]
        if cur != 0:
            return cur == v
        val[a][b] = v
        val[b][a] = -v
        trail.append((a, b))
        return True

    def _propagate(start_idx: int) -> bool:
        idx = start_idx
        while idx < len(trail):
            work[0] += 1
            if work[0] >= work_limit:
                budget_hit[0] = True
                return False
            u, v = trail[idx]
            idx += 1
            a, b = (u, v) if u < v else (v, u)
            ab = val[a][b]

            eqs = eq_adj.get((a, b), ())
            work[0] += len(eqs)
            for (p, q), sgn in eqs:
                if not _assign(p, q, ab * sgn):
                    return False

            tlist = triples_by_pair.get((a, b), ())
            work[0] += len(tlist)
            for x, y, z in tlist:
                xy, yz, xz = val[x][y], val[y][z], val[x][z]
                if xy and yz and xy == yz and not _assign(x, z, xy):
                    return False
                if xy and xz and xy == -xz and not _assign(y, z, xz):
                    return False
                if yz and xz and yz == -xz and not _assign(x, y, xz):
                    return False

            h_idxs = hh_by_pair.get((a, b), ())
            work[0] += len(h_idxs)
            for h_idx in h_idxs:
                (ha, hb), (hc, hd) = hh_list[h_idx]
                for A, B, C, D in ((ha, hb, hc, hd), (hc, hd, ha, hb)):
                    ac, cb = val[A][C], val[C][B]
                    ad, db = val[A][D], val[D][B]
                    bc_known = bool(ac and cb)
                    bd_known = bool(ad and db)
                    if bc_known and bd_known:
                        if (ac == cb) != (ad == db):
                            return False
                    elif bc_known:
                        want_between = ac == cb
                        if ad:
                            if not _assign(D, B, ad if want_between else -ad):
                                return False
                        elif db:
                            if not _assign(A, D, db if want_between else -db):
                                return False
                    elif bd_known:
                        want_between = ad == db
                        if ac:
                            if not _assign(C, B, ac if want_between else -ac):
                                return False
                        elif cb:
                            if not _assign(A, C, cb if want_between else -cb):
                                return False

            for s_idx in stacks_by_pair.get((a, b), ()):
                st_items = unique_stacks[s_idx]
                work[0] += len(st_items)
                if work[0] >= work_limit:
                    budget_hit[0] = True
                    return False
                if require_top_nz is not None:
                    top_cands: List[int] = []
                    for f, can_top, _ in st_items:
                        if can_top:
                            work[0] += len(st_items)
                            if work[0] >= work_limit:
                                budget_hit[0] = True
                                return False
                            if not any(val[f][g] == 1 for g, _, _ in st_items if g != f):
                                top_cands.append(f)
                                if len(top_cands) >= 2:
                                    break
                    if not top_cands:
                        return False
                    if len(top_cands) == 1:
                        w = top_cands[0]
                        for g, _, _ in st_items:
                            if g != w and not _assign(g, w, 1):
                                return False
                if require_bottom_nz is not None:
                    bot_cands: List[int] = []
                    for f, _, can_bot in st_items:
                        if can_bot:
                            work[0] += len(st_items)
                            if work[0] >= work_limit:
                                budget_hit[0] = True
                                return False
                            if not any(val[g][f] == 1 for g, _, _ in st_items if g != f):
                                bot_cands.append(f)
                                if len(bot_cands) >= 2:
                                    break
                    if not bot_cands:
                        return False
                    if len(bot_cands) == 1:
                        w = bot_cands[0]
                        for g, _, _ in st_items:
                            if g != w and not _assign(w, g, 1):
                                return False

            vids = verts_by_pair.get((a, b), ())
            work[0] += len(vids)
            for vid in vids:
                inc = vert_inc_list[vid]
                m_cnt = 0
                v_cnt = 0
                all_set = True
                for fp, fn in inc:
                    rel = val[fp][fn]
                    if rel == 0:
                        all_set = False
                        break
                    if rel > 0:
                        v_cnt += 1
                    else:
                        m_cnt += 1
                if all_set and abs(m_cnt - v_cnt) != 2:
                    return False

        return True

    def _undo(mark: int) -> None:
        while len(trail) > mark:
            a, b = trail.pop()
            val[a][b] = 0
            val[b][a] = 0

    for st_items in unique_stacks:
        if require_top_nz is not None:
            pos = [f for f, can_top, _ in st_items if can_top]
            if len(pos) == 1:
                w = pos[0]
                for g, _, _ in st_items:
                    if g != w and not _assign(g, w, 1):
                        return []
        if require_bottom_nz is not None:
            neg = [f for f, _, can_bot in st_items if can_bot]
            if len(neg) == 1:
                w = neg[0]
                for g, _, _ in st_items:
                    if g != w and not _assign(w, g, 1):
                        return []

    if fixed_mv:
        for eid, pol in fixed_mv.items():
            if eid not in folded_edges or pol not in ("M", "V"):
                return []
            t1, t2 = topo.edges[eid]
            f1, f2 = face_of[t1], face_of[t2]
            if f1 == f2:
                return []
            f_pos, f_neg = (f1, f2) if face_nz[f1] > 0 else (f2, f1)
            want = 1 if pol == "V" else -1
            if not _assign(f_pos, f_neg, want):
                return []

    if not _propagate(0):
        return []

    ordered_pairs = sorted(
        active_pairs,
        key=lambda p: -(
            len(eq_adj.get(p, ())) * 4
            + len(hh_by_pair.get(p, ())) * 2
            + len(triples_by_pair.get(p, ())) * 2
            + len(verts_by_pair.get(p, ()))
        ),
    )

    comp_v, non_orth_v = count_crease_vertices(topo, folded_edges)
    sorted_active = sorted(active_tris)

    cyclic_solutions: List[PacketLayerOrderSolution] = []
    acyclic_solutions: List[PacketLayerOrderSolution] = []
    seen_layouts: Set[Tuple[FrozenSet[int], FrozenSet[int], bool]] = set()
    nodes = [0]

    def _extract_candidate() -> Optional[PacketLayerOrderSolution]:
        indeg = [0] * num_faces
        adj: List[List[int]] = [[] for _ in range(num_faces)]
        for a, b in active_pairs:
            v = val[a][b]
            if v == 1:
                adj[a].append(b)
                indeg[b] += 1
            elif v == -1:
                adj[b].append(a)
                indeg[a] += 1

        q = deque(f for f in range(num_faces) if indeg[f] == 0)
        z_face = [0] * num_faces
        rank = 0
        while q:
            u = q.popleft()
            z_face[u] = rank
            rank += 1
            for w in adj[u]:
                indeg[w] -= 1
                if indeg[w] == 0:
                    q.append(w)

        is_cyclic = rank != num_faces
        if is_cyclic and not allow_cyclic:
            return None
        if not is_cyclic and prefer_cyclic and len(acyclic_solutions) >= max_solutions:
            return None

        if not is_cyclic:
            macro_z = {vt: z_face[face_of[vt]] for vt in sorted_active}
            z_mode = "face"
            macro_layer_z = list(z_face)
        else:
            macro_z = {}
            for vt_list in stacks_vt.values():
                flist = [face_of[vt] for vt in vt_list]
                order = sorted(
                    flist,
                    key=lambda f: (sum(1 for g in flist if g != f and val[g][f] == 1), f),
                )
                rk_map = {f: idx for idx, f in enumerate(order)}
                for vt in vt_list:
                    macro_z[vt] = rk_map[face_of[vt]]
            z_mode = "tri"
            macro_layer_z = [macro_z[vt] for vt in sorted_active]

        if not _check_macro_non_crossing(topo, active_tris, verts, pos4, macro_z):
            return None
        macro_mv = _extract_macro_mv_assignment(topo, nzs, macro_z, folded_edges)
        if len(macro_mv) != len(folded_edges) or not check_maekawa_on_subset(topo, macro_mv, active_tris):
            return None
        if fixed_mv:
            for eid, pol in fixed_mv.items():
                if macro_mv.get(eid) != pol:
                    return None

        lifted = lift_packet_macro_state(topo, prev_state, verts, pos4, nzs, macro_z)
        if lifted is None:
            return None
        if not (
            check_mesh_isometry(topo, lifted)
            and check_non_crossing(topo, lifted)
            and _in_bounds(lifted, topo.grid_w, topo.grid_h)
        ):
            return None

        lifted_stacks: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
        for ts in lifted:
            lifted_stacks[ts.pos_4x].append(ts)
        top_tris: Set[int] = set()
        bot_tris: Set[int] = set()
        for stk in lifted_stacks.values():
            top_ts = max(stk, key=lambda item: item.z)
            bot_ts = min(stk, key=lambda item: item.z)
            if require_top_nz is not None and top_ts.nz != require_top_nz:
                return None
            if require_bottom_nz is not None and bot_ts.nz != require_bottom_nz:
                return None
            top_tris.add(top_ts.tri_id)
            bot_tris.add(bot_ts.tri_id)

        lsig = (frozenset(top_tris), frozenset(bot_tris), is_cyclic)
        if lsig in seen_layouts:
            return None
        seen_layouts.add(lsig)

        interlocked = bool(is_cyclic or non_orth_v >= 2 or (comp_v >= 4 and len(folded_edges) >= 32))
        return PacketLayerOrderSolution(
            state=lifted,
            macro_mv=macro_mv,
            folded_edges=folded_edges,
            macro_z_mode=z_mode,
            macro_layer_z=macro_layer_z,
            is_cyclic=is_cyclic,
            num_faces=num_faces,
            compound_vertices=comp_v,
            non_orthogonal_vertices=non_orth_v,
            is_interlocked=interlocked,
            shift_grid=shift_grid,
            flip_orientation=flip_orientation,
            root_tri=root_tri,
        )

    def _done_collecting() -> bool:
        if prefer_cyclic:
            return len(cyclic_solutions) >= max_solutions
        return (len(cyclic_solutions) + len(acyclic_solutions)) >= max_solutions

    def _dfs() -> None:
        if _done_collecting() or nodes[0] >= node_limit or budget_hit[0]:
            return
        nodes[0] += 1
        work[0] += 1
        if work[0] >= work_limit:
            budget_hit[0] = True
            return

        pick: Optional[Tuple[int, int]] = None
        for a, b in ordered_pairs:
            if val[a][b] == 0:
                pick = (a, b)
                break
        if pick is None:
            sol = _extract_candidate()
            if sol is not None:
                if sol.is_cyclic:
                    cyclic_solutions.append(sol)
                else:
                    acyclic_solutions.append(sol)
            return

        a, b = pick
        choices = (1, -1) if (rng is None or rng.random() < 0.5) else (-1, 1)
        for ch in choices:
            mark = len(trail)
            if _assign(a, b, ch) and _propagate(mark):
                _dfs()
            _undo(mark)
            if _done_collecting() or nodes[0] >= node_limit or budget_hit[0]:
                return

    _dfs()
    if prefer_cyclic:
        combined = cyclic_solutions + acyclic_solutions
    else:
        combined = acyclic_solutions + cyclic_solutions
    return combined[:max_solutions]


def build_cp_collapse_step(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    sol: LayerOrderSolution,
    folded_edges: FrozenSet[int],
    cp_name: str,
    step_index: int = 1,
    subgrid: int = 1,
    cp_template: Optional[str] = None,
) -> FoldStep:
    """Package a CSP LayerOrderSolution into an independently verifiable FoldStep."""
    sorted_eids = sorted(folded_edges)
    mv_str = "".join(sol.mv_assignment[eid] for eid in sorted_eids)
    face_of, _, _ = _condense_rigid_faces(topo, folded_edges, [ts.nz for ts in sol.state])

    if sol.is_cyclic:
        z_mode = "tri"
        layer_z = [ts.z for ts in sol.state]
    else:
        z_mode = "face"
        layer_z = [0] * sol.num_faces
        for tid, fid in enumerate(face_of):
            layer_z[fid] = sol.state[tid].z

    cp_params: Dict[str, object] = {
        "cp_name": cp_name,
        "folded_edges": sorted_eids,
        "mv_str": mv_str,
        "is_cyclic": sol.is_cyclic,
        "flip_orientation": sol.flip_orientation,
        "root_tri": sol.root_tri,
        "shift_grid": [sol.shift_grid[0], sol.shift_grid[1]],
        "z_mode": z_mode,
        "layer_z": layer_z,
        "num_faces": sol.num_faces,
        "compound_vertices": sol.compound_vertices,
    }
    if cp_template:
        cp_params["cp_template"] = cp_template
    segs = extract_merged_crease_segments(topo, sol.mv_assignment, subgrid=subgrid)
    moved_ids = tuple(
        t
        for t in range(topo.num_tris)
        if (
            sol.state[t].verts_2x != prev_state[t].verts_2x
            or sol.state[t].nz != prev_state[t].nz
            or sol.state[t].z != prev_state[t].z
        )
    )
    if not moved_ids:
        moved_ids = tuple(range(topo.num_tris))

    desc = _describe_cp_collapse(cp_name, sol)
    return FoldStep(
        step_index=step_index,
        kind="MULTI",
        param=0,
        move_sign=1,
        valley=True,
        is_subset=False,
        moved_tri_ids=moved_ids,
        description=desc,
        fold_type="cp_collapse",
        tuck_after_z=None,
        compound_params=cp_params,
        crease_segments=segs,
    )


def build_packet_cp_collapse_step(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    sol: PacketLayerOrderSolution,
    cp_name: str,
    step_index: int = 1,
    subgrid: int = 1,
    cp_template: Optional[str] = None,
) -> FoldStep:
    """Package a subset PacketLayerOrderSolution into a verifiable packet_collapse FoldStep."""
    sorted_eids = sorted(sol.folded_edges)
    mv_str = "".join(sol.macro_mv[eid] for eid in sorted_eids)
    cp_params: Dict[str, object] = {
        "stage_mode": "packet_collapse",
        "cp_name": cp_name,
        "folded_edges": sorted_eids,
        "mv_str": mv_str,
        "is_cyclic": sol.is_cyclic,
        "flip_orientation": sol.flip_orientation,
        "root_tri": sol.root_tri,
        "shift_grid": [sol.shift_grid[0], sol.shift_grid[1]],
        "z_mode": sol.macro_z_mode,
        "layer_z": list(sol.macro_layer_z),
        "num_faces": sol.num_faces,
        "compound_vertices": sol.compound_vertices,
    }
    if cp_template:
        cp_params["cp_template"] = cp_template
    segs = extract_merged_crease_segments(topo, sol.macro_mv, subgrid=subgrid)
    moved_ids = tuple(
        t
        for t in range(topo.num_tris)
        if (
            sol.state[t].verts_2x != prev_state[t].verts_2x
            or sol.state[t].nz != prev_state[t].nz
            or sol.state[t].z != prev_state[t].z
        )
    )
    if not moved_ids:
        moved_ids = tuple(range(topo.num_tris))

    desc = _describe_cp_collapse(cp_name, sol)
    return FoldStep(
        step_index=step_index,
        kind="MULTI",
        param=0,
        move_sign=1,
        valley=True,
        is_subset=False,
        moved_tri_ids=moved_ids,
        description=desc,
        fold_type="cp_collapse",
        tuck_after_z=None,
        compound_params=cp_params,
        crease_segments=segs,
    )


def _describe_cp_collapse(
    cp_name: str, sol: Union[LayerOrderSolution, PacketLayerOrderSolution]
) -> str:
    if sol.is_cyclic:
        return (
            f"Cyclic {cp_name} collapse: simultaneously interlock all {sol.num_faces} faces "
            f"into a non-sequential cyclic weave (M/V crease pattern)."
        )
    return (
        f"{cp_name} CP collapse: simultaneously fold all {sol.num_faces} rigid faces "
        f"({sol.compound_vertices} compound vertices) along the full M/V crease pattern."
    )


def verify_cp_collapse_step(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    step: FoldStep,
    sim_grid: int,
    subgrid: int = 1,
    sim_h: Optional[int] = None,
) -> Optional[List[TriangleState]]:
    """Independently replay and verify a CSP Crease-Pattern collapse step."""
    if not step.compound_params:
        return None
    cp = step.compound_params
    stage_mode = str(cp.get("stage_mode", "from_flat"))
    if stage_mode not in ("from_flat", "packet_collapse"):
        return None
    try:
        sorted_eids = [int(e) for e in cp["folded_edges"]]  # type: ignore[index]
        mv_str = str(cp["mv_str"])
        is_cyclic = bool(cp["is_cyclic"])
        flip_orient = bool(cp["flip_orientation"])
        raw_root = cp.get("root_tri", 0)
        if isinstance(raw_root, bool):
            return None
        root_tri = int(raw_root)  # type: ignore[arg-type]
        sx, sy = int(cp["shift_grid"][0]), int(cp["shift_grid"][1])  # type: ignore[index]
        z_mode = str(cp["z_mode"])
        layer_z = [int(z) for z in cp["layer_z"]]  # type: ignore[index]
    except (KeyError, IndexError, TypeError, ValueError):
        return None

    sh = sim_grid if sim_h is None else sim_h
    if topo.grid_w != sim_grid or topo.grid_h != sh or len(prev_state) != topo.num_tris:
        return None
    if len(sorted_eids) != len(mv_str) or not sorted_eids:
        return None
    if sorted_eids != sorted(set(sorted_eids)) or any(e < 0 or e >= len(topo.edges) for e in sorted_eids):
        return None

    folded_edges = frozenset(sorted_eids)
    mv_dict = dict(zip(sorted_eids, mv_str))

    if stage_mode == "packet_collapse":
        if not (
            check_mesh_isometry(topo, prev_state)
            and check_non_crossing(topo, prev_state)
            and _in_bounds(prev_state, sim_grid, sh)
        ):
            return None
        active_tris = occupied_virtual_tris(topo, prev_state)
        if root_tri not in active_tris:
            return None
        if any(
            topo.edges[e][0] not in active_tris or topo.edges[e][1] not in active_tris
            for e in sorted_eids
        ):
            return None
        if not check_kawasaki_on_subset(topo, folded_edges, active_tris) or not check_maekawa_on_subset(
            topo, mv_dict, active_tris
        ):
            return None

        folded_2d_sub = fold_crease_pattern_2d_on_subset(
            topo,
            folded_edges,
            active_tris=active_tris,
            root_tri=root_tri,
            flip_orientation=flip_orient,
            center_in_grid=False,
            shift_grid=(sx, sy),
        )
        if folded_2d_sub is None:
            return None
        verts_m, pos4_m, nzs_m, _ = folded_2d_sub

        face_of_m, face_tris_m, _ = _condense_rigid_faces_on_subset(topo, active_tris, folded_edges, nzs_m)
        num_faces = len(face_tris_m)
        if num_faces < 2:
            return None
        if z_mode == "face":
            if is_cyclic or len(layer_z) != num_faces:
                return None
            macro_z = {vt: layer_z[face_of_m[vt]] for vt in active_tris}
        elif z_mode == "tri":
            sorted_active = sorted(active_tris)
            if not is_cyclic or len(layer_z) != len(sorted_active):
                return None
            macro_z = dict(zip(sorted_active, layer_z))
            pos_stacks_m: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
            for vt in sorted_active:
                pos_stacks_m[pos4_m[vt]].append((macro_z[vt], face_of_m[vt]))
            face_adj_m: List[Set[int]] = [set() for _ in range(num_faces)]
            indeg_m = [0] * num_faces
            for items in pos_stacks_m.values():
                items.sort(key=lambda item: item[0])
                for idx_item in range(len(items) - 1):
                    z_lo, f_lo = items[idx_item]
                    z_hi, f_hi = items[idx_item + 1]
                    if z_lo == z_hi or f_lo == f_hi:
                        return None
                    if f_hi not in face_adj_m[f_lo]:
                        face_adj_m[f_lo].add(f_hi)
                        indeg_m[f_hi] += 1
            qm = deque(f for f in range(num_faces) if indeg_m[f] == 0)
            visited_m = 0
            while qm:
                um = qm.popleft()
                visited_m += 1
                for wm in face_adj_m[um]:
                    indeg_m[wm] -= 1
                    if indeg_m[wm] == 0:
                        qm.append(wm)
            if (visited_m != num_faces) != is_cyclic:
                return None
        else:
            return None

        if not _check_macro_non_crossing(topo, active_tris, verts_m, pos4_m, macro_z):
            return None
        if _extract_macro_folded_edges(topo, active_tris, nzs_m) != folded_edges:
            return None
        if _extract_macro_mv_assignment(topo, nzs_m, macro_z, folded_edges) != mv_dict:
            return None

        nxt_state = lift_packet_macro_state(topo, prev_state, verts_m, pos4_m, nzs_m, macro_z)
        if nxt_state is None:
            return None
        if not (
            check_mesh_isometry(topo, nxt_state)
            and check_non_crossing(topo, nxt_state)
            and _in_bounds(nxt_state, sim_grid, sh)
        ):
            return None

        expected_moved = {
            t
            for t in range(topo.num_tris)
            if (
                nxt_state[t].verts_2x != prev_state[t].verts_2x
                or nxt_state[t].nz != prev_state[t].nz
                or nxt_state[t].z != prev_state[t].z
            )
        }
        if not expected_moved:
            expected_moved = set(range(topo.num_tris))
        if set(step.moved_tri_ids) != expected_moved:
            return None
        expected_segs = extract_merged_crease_segments(topo, mv_dict, subgrid=subgrid)
        if step.crease_segments != expected_segs:
            return None
        return nxt_state

    if not (0 <= root_tri < topo.num_tris):
        return None
    # Verify prev_state matches the unfolded Coxeter triangulation (up to z rank 0)
    if any(prev_state[t].verts_2x != topo.init_verts_2x[t] or prev_state[t].nz != 1 for t in range(topo.num_tris)):
        return None

    if not check_kawasaki(topo, folded_edges) or not check_maekawa(topo, mv_dict):
        return None

    folded_2d = fold_crease_pattern_2d(
        topo,
        folded_edges,
        root_tri=root_tri,
        flip_orientation=flip_orient,
        center_in_grid=False,
        shift_grid=(sx, sy),
    )
    if folded_2d is None:
        return None
    verts, pos4, nzs, _ = folded_2d

    face_of, face_tris, _ = _condense_rigid_faces(topo, folded_edges, nzs)
    num_faces = len(face_tris)
    if z_mode == "face":
        if is_cyclic or len(layer_z) != num_faces:
            return None
        nxt_state = [
            TriangleState(t, verts[t], pos4[t], layer_z[face_of[t]], nzs[t])
            for t in range(topo.num_tris)
        ]
    elif z_mode == "tri":
        if not is_cyclic or len(layer_z) != topo.num_tris:
            return None
        nxt_state = [
            TriangleState(t, verts[t], pos4[t], layer_z[t], nzs[t])
            for t in range(topo.num_tris)
        ]
        # Independently verify that no global topological ordering of rigid faces exists
        pos_stacks: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
        for ts in nxt_state:
            pos_stacks[ts.pos_4x].append((ts.z, face_of[ts.tri_id]))
        face_adj: List[Set[int]] = [set() for _ in range(num_faces)]
        indeg = [0] * num_faces
        for items in pos_stacks.values():
            items.sort(key=lambda item: item[0])
            for idx_item in range(len(items) - 1):
                z_lo, f_lo = items[idx_item]
                z_hi, f_hi = items[idx_item + 1]
                if z_lo == z_hi or f_lo == f_hi:
                    return None
                if f_hi not in face_adj[f_lo]:
                    face_adj[f_lo].add(f_hi)
                    indeg[f_hi] += 1
        q = deque(f for f in range(num_faces) if indeg[f] == 0)
        visited = 0
        while q:
            u = q.popleft()
            visited += 1
            for w in face_adj[u]:
                indeg[w] -= 1
                if indeg[w] == 0:
                    q.append(w)
        actual_cyclic = visited != num_faces
        if actual_cyclic != is_cyclic:
            return None
    else:
        return None

    if not (check_mesh_isometry(topo, nxt_state) and check_non_crossing(topo, nxt_state)):
        return None
    if extract_folded_edges(topo, nxt_state) != folded_edges:
        return None
    if extract_mv_assignment(topo, nxt_state, folded_edges) != mv_dict:
        return None

    expected_moved = {
        t
        for t in range(topo.num_tris)
        if (
            nxt_state[t].verts_2x != prev_state[t].verts_2x
            or nxt_state[t].nz != prev_state[t].nz
            or nxt_state[t].z != prev_state[t].z
        )
    }
    if not expected_moved:
        expected_moved = set(range(topo.num_tris))
    if set(step.moved_tri_ids) != expected_moved:
        return None

    expected_segs = extract_merged_crease_segments(topo, mv_dict, subgrid=subgrid)
    if step.crease_segments != expected_segs:
        return None

    return nxt_state


# ---------------------------------------------------------------------------
# Parameterized Interlocked Crease-Pattern Catalog
# ---------------------------------------------------------------------------

def _xform_cp_segs(
    segs_1x: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]],
    sim_grid: int,
    transpose: bool,
    flip_x: bool,
    flip_y: bool,
    sim_h: Optional[int] = None,
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    gw = float(sim_grid)
    gh = float(sim_grid if sim_h is None else sim_h)
    return [
        (
            _d4_apply_pt_f(float(a[0]), float(a[1]), gw, transpose, flip_x, flip_y, max_y=gh),
            _d4_apply_pt_f(float(b[0]), float(b[1]), gw, transpose, flip_x, flip_y, max_y=gh),
        )
        for a, b in segs_1x
    ]


def _cp_cyclic_pinwheel_segs(
    sim_grid: int,
    ox: int,
    oy: int,
    sim_target: int,
    sim_h: Optional[int] = None,
    sim_th: Optional[int] = None,
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    gw = float(sim_grid)
    gh = float(sim_grid if sim_h is None else sim_h)
    th = sim_target if sim_th is None else sim_th
    x0, x1 = float(ox), float(ox + sim_target)
    y0, y1 = float(oy), float(oy + th)
    return [
        ((x0, 0.0), (x0, gh)),
        ((x1, 0.0), (x1, gh)),
        ((0.0, y0), (gw, y0)),
        ((0.0, y1), (gw, y1)),
    ]


def _cp_blintz_cross_segs(
    sim_grid: int, half_blintz: bool = False
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    # Requires sim_grid = 2 * sim_target and even sim_target (e.g. 8x8->4x4, HG 16x16->8x8)
    m = sim_grid // 4
    c0, c1 = float(m), float(sim_grid - m)
    mid = float(sim_grid // 2)
    g = float(sim_grid)
    diags = [((0.0, mid), (mid, 0.0)), ((g, mid), (mid, g))]
    if not half_blintz:
        diags.extend([((mid, 0.0), (g, mid)), ((mid, g), (0.0, mid))])
    return diags + [
        ((c0, c0), (c1, c0)),
        ((c1, c0), (c1, c1)),
        ((c1, c1), (c0, c1)),
        ((c0, c1), (c0, c0)),
        ((0.0, c0), (c0, c0)),
        ((c0, 0.0), (c0, c0)),
        ((c1, 0.0), (c1, c0)),
        ((g, c0), (c1, c0)),
        ((g, c1), (c1, c1)),
        ((c1, g), (c1, c1)),
        ((c0, g), (c0, c1)),
        ((0.0, c1), (c0, c1)),
    ]


def _clip_diag_seg(
    x0: int, y0: int, dx: int, dy: int, sim_grid: int, sim_h: Optional[int] = None
) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    sh = sim_grid if sim_h is None else sim_h
    tx, ty = x0, y0
    while 0 <= tx + dx <= sim_grid and 0 <= ty + dy <= sh:
        tx += dx
        ty += dy
    return ((float(x0), float(y0)), (float(tx), float(ty)))


def _cp_miter_windmill_segs(
    sim_grid: int,
    ox: int,
    oy: int,
    sim_target: int,
    corners: int = 4,
    sim_h: Optional[int] = None,
    sim_th: Optional[int] = None,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    sh = sim_grid if sim_h is None else sim_h
    th = sim_target if sim_th is None else sim_th
    x0, x1 = ox, ox + sim_target
    y0, y1 = oy, oy + th
    if x0 <= 0 or x1 >= sim_grid or y0 <= 0 or y1 >= sh:
        return None
    gw = float(sim_grid)
    gh = float(sh)
    segs: List[Tuple[Tuple[float, float], Tuple[float, float]]] = [
        ((float(x0), 0.0), (float(x0), gh)),
        ((float(x1), 0.0), (float(x1), gh)),
        ((0.0, float(y0)), (gw, float(y0))),
        ((0.0, float(y1)), (gw, float(y1))),
    ]
    # Add opposing 45-deg rays forming valid Kawasaki vertices at the inner rectangle corners
    if corners == 2:
        segs.extend(
            [
                _clip_diag_seg(x1, y0, -1, -1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y0, 1, -1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y1, -1, 1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y1, 1, 1, sim_grid, sim_h=sh),
            ]
        )
    else:
        segs.extend(
            [
                _clip_diag_seg(x0, y0, -1, -1, sim_grid, sim_h=sh),
                _clip_diag_seg(x0, y0, 1, -1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y0, -1, -1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y0, 1, -1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y1, -1, 1, sim_grid, sim_h=sh),
                _clip_diag_seg(x1, y1, 1, 1, sim_grid, sim_h=sh),
                _clip_diag_seg(x0, y1, -1, 1, sim_grid, sim_h=sh),
                _clip_diag_seg(x0, y1, 1, 1, sim_grid, sim_h=sh),
            ]
        )
    return segs


def _mirror_x_cp_segs(
    half_segs: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]],
    sim_grid: int,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    if sim_grid < 8 or sim_grid % 8 != 0:
        return None
    scale = sim_grid / 8.0
    g = float(sim_grid)
    out: Set[Tuple[Tuple[float, float], Tuple[float, float]]] = set()
    for (x1, y1), (x2, y2) in half_segs:
        sx1, sy1 = float(x1) * scale, float(y1) * scale
        sx2, sy2 = float(x2) * scale, float(y2) * scale
        for a, b in (
            ((sx1, sy1), (sx2, sy2)),
            ((g - sx1, sy1), (g - sx2, sy2)),
        ):
            if a == b:
                continue
            out.add((a, b) if a < b else (b, a))
    return sorted(out)


_BILATERAL_HALF_MOLECULES: Dict[
    str,
    Tuple[Tuple[Tuple[Tuple[float, float], Tuple[float, float]], ...], Tuple[float, ...]],
] = {
    "double": (
        (
            ((0.0, 0.0), (2.0, 2.0)),
            ((2.0, 0.0), (2.0, 8.0)),
            ((2.0, 0.0), (3.0, 1.0)),
            ((3.0, 1.0), (4.0, 1.0)),
            ((3.0, 1.0), (2.0, 2.0)),
            ((3.0, 1.0), (3.0, 5.0)),
            ((0.0, 2.0), (4.0, 2.0)),
            ((0.0, 2.0), (3.0, 5.0)),
            ((0.0, 4.0), (4.0, 4.0)),
            ((0.0, 4.0), (2.0, 6.0)),
            ((2.0, 6.0), (3.0, 5.0)),
            ((3.0, 5.0), (4.0, 5.0)),
        ),
        (1.0, 2.0, 4.0, 5.0),
    ),
    "swivel": (
        (
            ((2.0, 0.0), (2.0, 8.0)),
            ((0.0, 4.0), (4.0, 4.0)),
            ((0.0, 2.0), (3.0, 5.0)),
            ((0.0, 5.0), (4.0, 5.0)),
            ((3.0, 5.0), (2.0, 6.0)),
            ((0.0, 6.0), (4.0, 6.0)),
            ((2.0, 6.0), (4.0, 8.0)),
        ),
        (4.0, 5.0, 6.0),
    ),
    "band": (
        (
            ((0.0, 4.0), (4.0, 8.0)),
            ((0.0, 1.0), (4.0, 1.0)),
            ((1.0, 5.0), (4.0, 5.0)),
            ((0.0, 6.0), (4.0, 6.0)),
            ((3.0, 7.0), (4.0, 7.0)),
            ((1.0, 5.0), (1.0, 8.0)),
            ((2.0, 0.0), (2.0, 8.0)),
            ((3.0, 7.0), (3.0, 8.0)),
        ),
        (1.0, 5.0, 6.0, 7.0),
    ),
}


def _cp_bilateral_double_pleat_segs(
    sim_grid: int,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    """Bilateral nested double-pleat with +/-90 deg ear wings and isolated center island."""
    return _mirror_x_cp_segs(_BILATERAL_HALF_MOLECULES["double"][0], sim_grid)


def _cp_bilateral_swivel_pleat_segs(
    sim_grid: int,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    """Bilateral decoupled side-wrap with horizontal pleat and diagonal swivel ladder."""
    return _mirror_x_cp_segs(_BILATERAL_HALF_MOLECULES["swivel"][0], sim_grid)


def _cp_bilateral_band_pleat_segs(
    sim_grid: int,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    """Bilateral asymmetric diagonal-band pleat with staggered pocket folds."""
    return _mirror_x_cp_segs(_BILATERAL_HALF_MOLECULES["band"][0], sim_grid)


_ASYMMETRIC_CORRIDOR_PARAMS: Tuple[
    Tuple[Tuple[int, int], Tuple[int, int], Tuple[str, int], Tuple[str, int]], ...
] = (
    ((1, 5), (1, 5), ("D1", -4), ("D2", 10)),
    ((3, 7), (1, 5), ("D1", -2), ("D2", 12)),
    ((2, 6), (2, 6), ("D1", -4), ("D1", 4)),
    ((3, 7), (1, 5), ("D1", -2), ("D1", 6)),
)


def _clip_diag_full_cp(
    kind: str, param: int, sim_grid: int, sim_h: Optional[int] = None
) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
    sh = sim_grid if sim_h is None else sim_h
    pts: List[Tuple[float, float]] = []
    for x in range(sim_grid + 1):
        y = x - param if kind == "D1" else param - x
        if 0 <= y <= sh:
            pts.append((float(x), float(y)))
    if len(pts) < 2:
        return None
    return (pts[0], pts[-1])


def _cp_asymmetric_corridor_segs(
    sim_grid: int,
    vx: Tuple[int, int] = (1, 5),
    hy: Tuple[int, int] = (1, 5),
    d1: Tuple[str, int] = ("D1", -4),
    d2: Tuple[str, int] = ("D2", 10),
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    """Asymmetric Foldology-style 8x8 -> 4x4 diagonal corridor + offset box pleats."""
    if sim_grid < 8 or sim_grid % 8 != 0:
        return None
    scale = sim_grid / 8.0
    g = float(sim_grid)
    out: Set[Tuple[Tuple[float, float], Tuple[float, float]]] = set()
    for x in vx:
        sx = float(x) * scale
        a, b = (sx, 0.0), (sx, g)
        out.add((a, b) if a < b else (b, a))
    for y in hy:
        sy = float(y) * scale
        a, b = (0.0, sy), (g, sy)
        out.add((a, b) if a < b else (b, a))
    for k_d, p_d in (d1, d2):
        seg = _clip_diag_full_cp(k_d, int(round(p_d * scale)), sim_grid)
        if seg is None:
            return None
        a, b = seg
        if a != b:
            out.add((a, b) if a < b else (b, a))
    return sorted(out)


def _cp_asymmetric_chimera_segs(
    sim_grid: int,
    variant: str = "double",
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    """Combine a complex bilateral half-molecule (x<=4) with a clean orthogonal right wrap."""
    if sim_grid < 8 or sim_grid % 8 != 0:
        return None
    entry = _BILATERAL_HALF_MOLECULES.get(variant)
    if entry is None:
        return None
    left_half, seam_ys = entry

    scale = sim_grid / 8.0
    out: Set[Tuple[Tuple[float, float], Tuple[float, float]]] = set()
    all_raw: List[Tuple[Tuple[float, float], Tuple[float, float]]] = list(left_half)
    all_raw.extend(((4.0, y), (8.0, y)) for y in seam_ys)
    all_raw.append(((6.0, 0.0), (6.0, 8.0)))
    for (x1, y1), (x2, y2) in all_raw:
        a = (float(x1) * scale, float(y1) * scale)
        b = (float(x2) * scale, float(y2) * scale)
        if a != b:
            out.add((a, b) if a < b else (b, a))
    return sorted(out)


def _master_chevron_pleats() -> List[Tuple[str, List[Tuple[Tuple[float, float], Tuple[float, float]]]]]:
    """Join integer half-molecules to a chevron wrap on an 8x8 sheet."""
    variants = []
    for variant, rims in (("double", (0,)), ("swivel", (8,)), ("band", (0, 8))):
        segments = _cp_asymmetric_chimera_segs(8, variant)
        assert segments is not None
        # Each pair meets the wrap at x=6, one unit inside the rim. The
        # double and band junctions also intersect a horizontal pleat.
        for rim in rims:
            apex = (6, 1 if rim == 0 else 7)
            segments.extend([((5, rim), apex), (apex, (7, rim))])
        variants.append((variant, segments))
    return variants


def _master_asymmetric_coupled_pleats() -> List[
    Tuple[str, List[Tuple[Tuple[float, float], Tuple[float, float]]], Tuple[Tuple[bool, int], ...]]
]:
    """Build verified full-sheet asymmetric integer 8x8 -> 4x4 coupled pleats.

    Each entry returns `(variant, segments, canonical_orders)` coupling a complex
    left half-molecule with a distinct right-side diagonal swivel or offset
    diagonal staircase. Every `(flip_orientation, canonical_seed)` pair in
    `canonical_orders` produces a distinct front/back clue mask with zero mirror
    symmetry, high compound-vertex density, low forced-hinge giveaways, and zero
    3D panel crossings across all 8 D4 orientations.
    """
    double_segs = _cp_asymmetric_chimera_segs(8, "double")
    swivel_segs = _cp_asymmetric_chimera_segs(8, "swivel")
    assert double_segs is not None and swivel_segs is not None

    # Double left half + right diagonal swivel across (5,1)-(6,2)-(8,4) + top chevron
    double_coupled = list(double_segs) + [
        ((6.0, 0.0), (5.0, 1.0)),
        ((5.0, 1.0), (8.0, 4.0)),
        ((5.0, 0.0), (6.0, 1.0)),
        ((6.0, 1.0), (7.0, 0.0)),
    ]
    # Swivel left half + right diagonal swivel across (8,2)-(5,5)-(8,8) + bottom chevron
    swivel_coupled = list(swivel_segs) + [
        ((8.0, 2.0), (5.0, 5.0)),
        ((5.0, 5.0), (8.0, 8.0)),
        ((5.0, 8.0), (6.0, 7.0)),
        ((6.0, 7.0), (7.0, 8.0)),
    ]
    # Band left half + offset right diagonal staircase (8,3)-(3,8) breaking y=6,7 + top chevron
    band_coupled = list(_BILATERAL_HALF_MOLECULES["band"][0]) + [
        ((4.0, 1.0), (8.0, 1.0)),
        ((4.0, 5.0), (8.0, 5.0)),
        ((4.0, 6.0), (5.0, 6.0)),
        ((5.0, 6.0), (5.0, 8.0)),
        ((4.0, 7.0), (4.0, 8.0)),
        ((6.0, 0.0), (6.0, 8.0)),
        ((8.0, 3.0), (3.0, 8.0)),
        ((5.0, 0.0), (6.0, 1.0)),
        ((6.0, 1.0), (7.0, 0.0)),
    ]
    return [
        ("double", double_coupled, ((True, 6), (True, 1), (True, 19))),
        ("swivel", swivel_coupled, ((False, 26), (False, 32), (False, 16))),
        ("band", band_coupled, ((True, 4), (True, 28), (True, 3))),
    ]


def _synthesize_asymmetric_cp_variants(
    sim_grid: int,
    rng: random.Random,
) -> List[Tuple[str, str, List[Tuple[Tuple[float, float], Tuple[float, float]]]]]:
    """Synthesize asymmetric corridor and half-sheet chimera CP candidates for `sim_grid`."""
    out: List[Tuple[str, str, List[Tuple[Tuple[float, float], Tuple[float, float]]]]] = []
    vx, hy, d1, d2 = rng.choice(_ASYMMETRIC_CORRIDOR_PARAMS)
    c_segs = _cp_asymmetric_corridor_segs(sim_grid, vx=vx, hy=hy, d1=d1, d2=d2)
    if c_segs:
        out.append(("Asymmetric Diagonal-Corridor", "asym_corridor", c_segs))
    variant = rng.choice(("double", "swivel", "band"))
    m_segs = _cp_asymmetric_chimera_segs(sim_grid, variant=variant)
    if m_segs:
        out.append((f"Asymmetric {variant.title()}-Pleat", f"asym_{variant}_pleat", m_segs))
    return out


_RECT_CORRIDOR_CATALOG: Dict[
    Tuple[int, int, int, int],
    Tuple[Tuple[Tuple[int, ...], Tuple[int, ...], Tuple[str, int], Tuple[str, int]], ...],
] = {
    (8, 6, 4, 3): (
        ((3, 7), (2, 5), ("D1", -2), ("D2", 12)),
        ((3, 7), (2, 5), ("D1", 5), ("D2", 12)),
        ((3, 7), (1, 4), ("D1", -4), ("D1", -1)),
    ),
    (10, 6, 5, 3): (
        ((4, 9), (2, 5), ("D1", 7), ("D2", 14)),
        ((4, 9), (1, 4), ("D1", 8), ("D2", 13)),
        ((4, 9), (1, 4), ("D1", -4), ("D1", 8)),
    ),
    (8, 8, 6, 4): (
        ((1, 7), (3, 7), ("D1", -6), ("D2", 14)),
    ),
}


def _synthesize_rect_corridor_segs(
    sim_w: int,
    sim_h: int,
    sim_tw: int,
    sim_th: int,
    rng: random.Random,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    """Synthesize asymmetric corridor CP segments for supported rectangular targets."""
    need_tr = sim_w < sim_h or (sim_w == sim_h and sim_tw < sim_th)
    cw, ch = (sim_h, sim_w) if need_tr else (sim_w, sim_h)
    ctw, cth = (sim_th, sim_tw) if need_tr else (sim_tw, sim_th)
    entries = _RECT_CORRIDOR_CATALOG.get((cw, ch, ctw, cth))
    if not entries:
        return None
    vx, hy, da, db = rng.choice(entries)
    gw, gh = float(cw), float(ch)
    out: Set[Tuple[Tuple[float, float], Tuple[float, float]]] = set()
    for x in vx:
        a, b = (float(x), 0.0), (float(x), gh)
        out.add((a, b) if a < b else (b, a))
    for y in hy:
        a, b = (0.0, float(y)), (gw, float(y))
        out.add((a, b) if a < b else (b, a))
    for k_d, p_d in (da, db):
        seg = _clip_diag_full_cp(k_d, p_d, cw, sim_h=ch)
        if seg is None:
            return None
        a, b = seg
        if a != b:
            out.add((a, b) if a < b else (b, a))
    segs = sorted(out)
    if need_tr:
        segs = [((a[1], a[0]), (b[1], b[0])) for a, b in segs]
    return segs


def _fujimoto_diamond_folded_edges(
    topo: SheetTopology,
    sim_grid: int,
    sim_target: int,
    cx: int,
    cy: int,
    r: int = 1,
    sim_h: Optional[int] = None,
    sim_th: Optional[int] = None,
) -> Optional[FrozenSet[int]]:
    """Build exact folded edges of a 45°-diamond Fujimoto Square Twist wrapped to `sim_target` x `sim_th`."""
    sh = sim_grid if sim_h is None else sim_h
    sth = sim_target if sim_th is None else sim_th

    def ray(x: int, y: int, dx: int, dy: int) -> Tuple[Tuple[float, float], Tuple[float, float]]:
        return _clip_diag_seg(x, y, dx, dy, sim_grid, sim_h=sh)

    T = (cx, cy - r)
    R = (cx + r, cy)
    B = (cx, cy + r)
    L = (cx - r, cy)
    twist_segs: List[Tuple[Tuple[float, float], Tuple[float, float]]] = [
        ((float(T[0]), float(T[1])), (float(R[0]), float(R[1]))),
        ((float(R[0]), float(R[1])), (float(B[0]), float(B[1]))),
        ((float(B[0]), float(B[1])), (float(L[0]), float(L[1]))),
        ((float(L[0]), float(L[1])), (float(T[0]), float(T[1]))),
        ray(*T, -1, 0),
        ray(*T, 0, -1),
        ray(*R, 0, -1),
        ray(*R, 1, 0),
        ray(*B, 1, 0),
        ray(*B, 0, 1),
        ray(*L, 0, 1),
        ray(*L, -1, 0),
    ]
    fe = edges_from_segments(topo, twist_segs)
    if not check_kawasaki(topo, fe):
        return None
    f2d = fold_crease_pattern_2d(topo, fe, root_tri=0, center_in_grid=False)
    if f2d is None:
        return None
    verts, pos4, nzs, _ = f2d
    xs = [p[0] >> 2 for p in pos4]
    ys = [p[1] >> 2 for p in pos4]
    x0, x1 = min(xs), max(xs) + 1
    y0, y1 = min(ys), max(ys) + 1
    if (x1 - x0) < sim_target or (y1 - y0) < sth:
        return None
    ox = x0 + (x1 - x0 - sim_target) // 2
    oy = y0 + (y1 - y0 - sth) // 2

    def _ref2d(
        cur_v: List[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
        cur_p: List[Tuple[int, int]],
        cur_nz: List[int],
        kind: str,
        param: int,
        sgn: int,
    ) -> Tuple[
        List[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
        List[Tuple[int, int]],
        List[int],
    ]:
        nv = list(cur_v)
        np4 = list(cur_p)
        nnz = list(cur_nz)
        for t in range(topo.num_tris):
            if eval_side_4x(kind, param, cur_p[t][0], cur_p[t][1]) * sgn > 0:
                nv[t] = tuple(reflect_2x(kind, param, px, py) for px, py in cur_v[t])  # type: ignore[assignment]
                np4[t] = reflect_4x(kind, param, cur_p[t][0], cur_p[t][1])
                nnz[t] = -cur_nz[t]
        return nv, np4, nnz

    for _ in range(16):
        xs = [p[0] >> 2 for p in pos4]
        ys = [p[1] >> 2 for p in pos4]
        cx0, cx1 = min(xs), max(xs) + 1
        cy0, cy1 = min(ys), max(ys) + 1
        if cx0 >= ox and cx1 <= ox + sim_target and cy0 >= oy and cy1 <= oy + sth:
            break
        if ox > cx0:
            verts, pos4, nzs = _ref2d(verts, pos4, nzs, "V", ox, -1)
        elif ox + sim_target < cx1:
            verts, pos4, nzs = _ref2d(verts, pos4, nzs, "V", ox + sim_target, 1)
        elif oy > cy0:
            verts, pos4, nzs = _ref2d(verts, pos4, nzs, "H", oy, -1)
        elif oy + sth < cy1:
            verts, pos4, nzs = _ref2d(verts, pos4, nzs, "H", oy + sth, 1)

    xs = [p[0] >> 2 for p in pos4]
    ys = [p[1] >> 2 for p in pos4]
    cx0, cx1 = min(xs), max(xs) + 1
    cy0, cy1 = min(ys), max(ys) + 1
    if (cx1 - cx0) != sim_target or (cy1 - cy0) != sth:
        return None
    if cx0 < ox or cx1 > ox + sim_target or cy0 < oy or cy1 > oy + sth:
        return None

    return frozenset(eid for eid, (t1, t2) in enumerate(topo.edges) if nzs[t1] != nzs[t2])


def _is_flat_sheet_state(topo: SheetTopology, state: Sequence[TriangleState]) -> bool:
    return len(state) == topo.num_tris and all(
        ts.verts_2x == topo.init_verts_2x[ts.tri_id] and ts.nz == 1 and ts.z == 0
        for ts in state
    )


def _resolve_cp_edges_spec(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    segments_or_edges: Any,
    *,
    cp_name: str = "custom",
    fixed_mv: Optional[Dict[int, str]] = None,
) -> Optional[Tuple[FrozenSet[int], Optional[Dict[int, str]], str, bool]]:
    """Resolve CreasePattern, edge IDs, or segments onto flat or packet `prev_state`."""
    is_flat = _is_flat_sheet_state(topo, prev_state)
    active_tris = occupied_virtual_tris(topo, prev_state) if not is_flat else frozenset(range(topo.num_tris))
    resolved_mv = fixed_mv
    resolved_name = cp_name

    if isinstance(segments_or_edges, CreasePattern):
        cp_gh = segments_or_edges.grid_size if segments_or_edges.grid_h is None else segments_or_edges.grid_h
        if segments_or_edges.grid_size != topo.grid_w or cp_gh != topo.grid_h:
            return None
        raw_edges = [int(e) for e in segments_or_edges.folded_edges]
        if any(e < 0 or e >= len(topo.edges) for e in raw_edges):
            return None
        orig_edges = frozenset(raw_edges)
        folded_edges = (
            orig_edges
            if is_flat
            else frozenset(
                e for e in orig_edges if topo.edges[e][0] in active_tris and topo.edges[e][1] in active_tris
            )
        )
        if resolved_mv is None and segments_or_edges.mv_assignment:
            resolved_mv = segments_or_edges.mv_assignment
        if resolved_name == "custom" and segments_or_edges.name:
            resolved_name = segments_or_edges.name
    elif isinstance(segments_or_edges, (set, frozenset)):
        raw_edges = [int(e) for e in segments_or_edges]
        if any(e < 0 or e >= len(topo.edges) for e in raw_edges):
            return None
        orig_edges = frozenset(raw_edges)
        folded_edges = (
            orig_edges
            if is_flat
            else frozenset(
                e for e in orig_edges if topo.edges[e][0] in active_tris and topo.edges[e][1] in active_tris
            )
        )
    elif (
        isinstance(segments_or_edges, Sequence)
        and not isinstance(segments_or_edges, (str, bytes))
        and len(segments_or_edges) > 0
        and isinstance(segments_or_edges[0], int)
    ):
        raw_edges = [int(e) for e in segments_or_edges]
        if any(e < 0 or e >= len(topo.edges) for e in raw_edges):
            return None
        orig_edges = frozenset(raw_edges)
        folded_edges = (
            orig_edges
            if is_flat
            else frozenset(
                e for e in orig_edges if topo.edges[e][0] in active_tris and topo.edges[e][1] in active_tris
            )
        )
    else:
        orig_edges = edges_from_segments(topo, segments_or_edges)
        folded_edges = (
            orig_edges
            if is_flat
            else frozenset(
                e for e in orig_edges if topo.edges[e][0] in active_tris and topo.edges[e][1] in active_tris
            )
        )

    if not folded_edges or any(e < 0 or e >= len(topo.edges) for e in folded_edges):
        return None
    if resolved_mv is not None:
        if not isinstance(resolved_mv, dict):
            return None
        projected_mv: Dict[int, str] = {}
        for raw_eid, pol in resolved_mv.items():
            if isinstance(raw_eid, bool) or not isinstance(raw_eid, int):
                return None
            if raw_eid not in orig_edges or pol not in ("M", "V"):
                return None
            if raw_eid in folded_edges:
                projected_mv[raw_eid] = pol
        resolved_mv = projected_mv if projected_mv else None
    return folded_edges, resolved_mv, resolved_name, not is_flat


def _parse_strict_int(val: Any) -> Optional[int]:
    if isinstance(val, bool) or not isinstance(val, int):
        return None
    return val


def _preset_cp_segments_for_stage(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    spec: Dict[str, Any],
    *,
    subgrid: int = 1,
) -> Optional[List[Tuple[Tuple[float, float], Tuple[float, float]]]]:
    preset = str(spec.get("preset", "")).strip().lower()
    if not preset:
        return None
    sub = max(1, subgrid)
    xs = [x for ts in prev_state for x, _ in ts.verts_2x]
    ys = [y for ts in prev_state for _, y in ts.verts_2x]
    bx0, bx1 = min(xs) // 2, max(xs) // 2
    by0, by1 = min(ys) // 2, max(ys) // 2
    bw = bx1 - bx0
    bh = by1 - by0
    if bw <= 0 or bh <= 0:
        return None
    if preset in ("blintz", "blintz_cross"):
        if bw != bh or bw < 4 or bw % 4 != 0:
            return None
        local_segs = _cp_blintz_cross_segs(bw, half_blintz=bool(spec.get("half_blintz", False)))
        fx0, fy0 = float(bx0), float(by0)
        return [
            ((ax + fx0, ay + fy0), (bx + fx0, by + fy0))
            for (ax, ay), (bx, by) in local_segs
        ]

    has_tw_key = any(k in spec for k in ("target_w", "target_size", "target"))
    if has_tw_key:
        raw_tw = _parse_strict_int(spec.get("target_w", spec.get("target_size", spec.get("target"))))
        if raw_tw is None or raw_tw <= 0:
            return None
        tw = raw_tw * sub
    else:
        tw = max(1, bw // 2)

    if "target_h" in spec:
        raw_th = _parse_strict_int(spec.get("target_h"))
        if raw_th is None or raw_th <= 0:
            return None
        th = raw_th * sub
    elif has_tw_key:
        th = tw
    else:
        th = max(1, bh // 2)

    if "ox" in spec:
        raw_ox = _parse_strict_int(spec.get("ox"))
        if raw_ox is None:
            return None
        ox = raw_ox * sub
    else:
        ox = bx0 + max(0, (bw - tw) // 2)

    if "oy" in spec:
        raw_oy = _parse_strict_int(spec.get("oy"))
        if raw_oy is None:
            return None
        oy = raw_oy * sub
    else:
        oy = by0 + max(0, (bh - th) // 2)

    if tw <= 0 or th <= 0 or ox < 0 or oy < 0 or ox + tw > topo.grid_w or oy + th > topo.grid_h:
        return None

    if preset in ("pinwheel", "cyclic_pinwheel"):
        return _cp_cyclic_pinwheel_segs(topo.grid_w, ox, oy, tw, sim_h=topo.grid_h, sim_th=th)
    if preset in ("miter2", "miter_2"):
        return _cp_miter_windmill_segs(topo.grid_w, ox, oy, tw, corners=2, sim_h=topo.grid_h, sim_th=th)
    if preset in ("miter4", "miter_windmill"):
        return _cp_miter_windmill_segs(topo.grid_w, ox, oy, tw, corners=4, sim_h=topo.grid_h, sim_th=th)
    return None


def _design_prefers_cyclic_selection(
    found: List[PuzzleDesign],
    prefer_cyclic: bool,
) -> PuzzleDesign:
    if prefer_cyclic:
        cyc_found = [
            d
            for d in found
            if any(
                s.fold_type == "cp_collapse" and s.compound_params and s.compound_params.get("is_cyclic")
                for s in d.steps
            )
        ]
        if cyc_found:
            found = cyc_found
    else:
        acyc_found = [
            d
            for d in found
            if not any(
                s.fold_type == "cp_collapse" and s.compound_params and s.compound_params.get("is_cyclic")
                for s in d.steps
            )
        ]
        if acyc_found:
            found = acyc_found
    return max(
        found,
        key=lambda d: (
            d.metrics.front_islands > 1,
            round(d.metrics.score, 6),
            d.metrics.front_islands,
        ),
    )


def generate_puzzle_from_crease_pattern(
    grid_size: int,
    target_size: int,
    segments_or_edges: Union[
        CreasePattern,
        FrozenSet[int],
        Set[int],
        Sequence[int],
        Sequence[Tuple[Tuple[float, float], Tuple[float, float]]],
    ],
    *,
    subgrid: int = 1,
    difficulty: str = "expert",
    seed: int = 1,
    cp_name: str = "custom",
    fixed_mv: Optional[Dict[int, str]] = None,
    prefer_cyclic: bool = False,
    flip_orientation: Optional[bool] = None,
    work_limit: int = 2_000_000,
    grid_h: Optional[int] = None,
    target_h: Optional[int] = None,
    cp_template: Optional[str] = None,
    preliminary_folds: Sequence[Any] = (),
    locking_folds: Sequence[Any] = (),
) -> Optional[PuzzleDesign]:
    """Generate and verify a PuzzleDesign from a 2D Crease Pattern with optional preliminary/locking folds."""
    gh = grid_size if grid_h is None else grid_h
    th = target_size if target_h is None else target_h
    if grid_size < 1 or gh < 1 or target_size < 1 or th < 1 or target_size > grid_size or th > gh:
        return None
    sub = max(1, subgrid)
    sim_grid = grid_size * sub
    sim_h = gh * sub
    sim_target = target_size * sub
    sim_th = th * sub
    topo = get_topology(sim_grid, sim_h)
    init_state = initial_sheet_state(sim_grid, sim_h)

    pre_steps: List[FoldStep] = []
    pre_states: List[List[TriangleState]] = [init_state]
    if preliminary_folds:
        if not _append_stage_folds(topo, pre_steps, pre_states, preliminary_folds, sub):
            return None

    prev_cp_state = pre_states[-1]
    resolved = _resolve_cp_edges_spec(
        topo, prev_cp_state, segments_or_edges, cp_name=cp_name, fixed_mv=fixed_mv
    )
    if resolved is None:
        return None
    folded_edges, resolved_mv, resolved_name, use_packet = resolved

    rng = random.Random(seed)
    flips = [flip_orientation] if flip_orientation is not None else [False, True]
    req_pairs: List[Tuple[Optional[int], Optional[int]]] = [(1, -1)]
    if locking_folds:
        req_pairs.append((None, None))
    max_sols = 8 if locking_folds else 4

    found: List[PuzzleDesign] = []
    for req_top, req_bot in req_pairs:
        if found:
            break
        for flp in flips:
            if use_packet:
                sols: Sequence[Any] = solve_packet_layer_order(
                    topo,
                    prev_cp_state,
                    folded_edges,
                    root_tri=None,
                    flip_orientation=flp,
                    fixed_mv=resolved_mv,
                    require_top_nz=req_top,
                    require_bottom_nz=req_bot,
                    allow_cyclic=True,
                    prefer_cyclic=prefer_cyclic,
                    max_solutions=max_sols,
                    node_limit=35000,
                    work_limit=work_limit,
                    rng=rng,
                )
            else:
                sols = solve_layer_order(
                    topo,
                    folded_edges,
                    root_tri=0,
                    flip_orientation=flp,
                    fixed_mv=resolved_mv,
                    require_top_nz=req_top,
                    require_bottom_nz=req_bot,
                    allow_cyclic=True,
                    prefer_cyclic=prefer_cyclic,
                    max_solutions=max_sols,
                    node_limit=25000,
                    work_limit=work_limit,
                    rng=rng,
                )
            for sol in sols:
                step_idx = len(pre_steps) + 1
                if use_packet:
                    cp_step = build_packet_cp_collapse_step(
                        topo,
                        prev_cp_state,
                        sol,
                        resolved_name,
                        step_index=step_idx,
                        subgrid=sub,
                        cp_template=cp_template,
                    )
                else:
                    cp_step = build_cp_collapse_step(
                        topo,
                        prev_cp_state,
                        sol,
                        folded_edges,
                        resolved_name,
                        step_index=step_idx,
                        subgrid=sub,
                        cp_template=cp_template,
                    )
                cur_steps = list(pre_steps) + [cp_step]
                cur_states = list(pre_states) + [sol.state]
                if locking_folds:
                    if not _append_locking_folds(topo, cur_steps, cur_states, locking_folds, sub):
                        continue
                term = evaluate_terminal_state(cur_states[-1], sim_target, sim_th)
                if term is None:
                    continue
                design = _build_design_from_steps(
                    topo,
                    grid_size,
                    target_size,
                    difficulty,
                    seed,
                    cur_steps,
                    cur_states,
                    subgrid=sub,
                    grid_h=gh,
                    target_h=th,
                )
                if design is not None and verify_puzzle(design):
                    found.append(design)
    if not found:
        return None
    return _design_prefers_cyclic_selection(found, prefer_cyclic)


def generate_multistage_cp_puzzle(
    grid_size: int,
    target_size: int,
    stages: Sequence[Any],
    *,
    subgrid: int = 1,
    difficulty: str = "master",
    seed: int = 1,
    work_limit: int = 2_000_000,
    grid_h: Optional[int] = None,
    target_h: Optional[int] = None,
) -> Optional[PuzzleDesign]:
    """Generate and verify a multi-stage PuzzleDesign composing fold, compound, and cp_collapse stages."""
    gh = grid_size if grid_h is None else grid_h
    th = target_size if target_h is None else target_h
    if (
        not stages
        or grid_size < 1
        or gh < 1
        or target_size < 1
        or th < 1
        or target_size > grid_size
        or th > gh
    ):
        return None
    sub = max(1, subgrid)
    sim_grid = grid_size * sub
    sim_h = gh * sub
    sim_target = target_size * sub
    sim_th = th * sub
    topo = get_topology(sim_grid, sim_h)
    init_state = initial_sheet_state(sim_grid, sim_h)
    rng = random.Random(seed)
    found: List[PuzzleDesign] = []
    any_prefer_cyclic = any(
        isinstance(st, dict) and bool(st.get("prefer_cyclic", False)) for st in stages
    )

    def _search(
        stage_idx: int,
        cur_steps: List[FoldStep],
        cur_states: List[List[TriangleState]],
    ) -> None:
        if len(found) >= 6:
            return
        if stage_idx == len(stages):
            if evaluate_terminal_state(cur_states[-1], sim_target, sim_th) is None:
                return
            design = _build_design_from_steps(
                topo,
                grid_size,
                target_size,
                difficulty,
                seed,
                cur_steps,
                cur_states,
                subgrid=sub,
                grid_h=gh,
                target_h=th,
            )
            if design is not None and verify_puzzle(design):
                found.append(design)
            return

        spec = stages[stage_idx]
        is_cp_stage = False
        is_fold_group = False
        if isinstance(spec, dict):
            st_kind = str(spec.get("stage", spec.get("stage_type", ""))).strip().lower()
            ft_kind = str(spec.get("fold_type", spec.get("type", ""))).strip().lower()
            if (
                st_kind in ("cp", "cp_collapse", "packet_collapse")
                or ft_kind in ("cp", "cp_collapse", "packet_collapse")
                or any(k in spec for k in ("crease_pattern", "segments", "edges", "preset"))
            ):
                is_cp_stage = True
            elif "folds" in spec and isinstance(spec["folds"], (tuple, list)):
                is_fold_group = True
            elif st_kind not in ("", "fold", "compound"):
                return
        elif not isinstance(spec, (tuple, list)):
            return

        if not is_cp_stage:
            next_steps = list(cur_steps)
            next_states = list(cur_states)
            fold_list = list(spec["folds"]) if is_fold_group else [spec]
            if not _append_stage_folds(topo, next_steps, next_states, fold_list, sub):
                return
            _search(stage_idx + 1, next_steps, next_states)
            return

        assert isinstance(spec, dict)
        prev_state = cur_states[-1]
        cp_spec = spec.get("crease_pattern", spec.get("segments", spec.get("edges")))
        if cp_spec is None and "preset" in spec:
            cp_spec = _preset_cp_segments_for_stage(topo, prev_state, spec, subgrid=sub)
        if cp_spec is None:
            return
        cp_name = str(spec.get("cp_name", spec.get("name", f"Stage {stage_idx + 1} CP Collapse")))
        cp_template = spec.get("cp_template", spec.get("template"))
        if cp_template is not None:
            cp_template = str(cp_template)
        fixed_mv = spec.get("fixed_mv")
        prefer_cyc = bool(spec.get("prefer_cyclic", False))
        allow_cyc = bool(spec.get("allow_cyclic", True))
        flp_arg = spec.get("flip_orientation")
        flips = [bool(flp_arg)] if flp_arg is not None else [False, True]
        raw_max_sols = _parse_strict_int(spec.get("max_solutions", 4))
        raw_node_limit = _parse_strict_int(spec.get("node_limit", 25000))
        if raw_max_sols is None or raw_node_limit is None:
            return
        max_sols = max(1, min(8, raw_max_sols))
        node_limit = max(500, raw_node_limit)

        resolved = _resolve_cp_edges_spec(
            topo, prev_state, cp_spec, cp_name=cp_name, fixed_mv=fixed_mv
        )
        if resolved is None:
            return
        folded_edges, resolved_mv, resolved_name, use_packet = resolved

        is_last_stage = stage_idx == len(stages) - 1
        if "require_top_nz" in spec or "require_bottom_nz" in spec:
            req_top_val = spec.get("require_top_nz")
            req_bot_val = spec.get("require_bottom_nz")
            if (req_top_val is not None and (isinstance(req_top_val, bool) or req_top_val not in (-1, 1))) or (
                req_bot_val is not None and (isinstance(req_bot_val, bool) or req_bot_val not in (-1, 1))
            ):
                return
            req_pairs: List[Tuple[Optional[int], Optional[int]]] = [
                (req_top_val, req_bot_val)
            ]
        elif is_last_stage:
            req_pairs = [(1, -1)]
        else:
            req_pairs = [(1, -1), (None, None)]

        found_before_stage = len(found)
        for req_top, req_bot in req_pairs:
            if len(found) > found_before_stage:
                break
            for flp in flips:
                if len(found) >= 6:
                    break
                if use_packet:
                    sols: Sequence[Any] = solve_packet_layer_order(
                        topo,
                        prev_state,
                        folded_edges,
                        root_tri=None,
                        flip_orientation=flp,
                        fixed_mv=resolved_mv,
                        require_top_nz=req_top,
                        require_bottom_nz=req_bot,
                        allow_cyclic=allow_cyc,
                        prefer_cyclic=prefer_cyc,
                        max_solutions=max_sols,
                        node_limit=max(node_limit, 35000),
                        work_limit=work_limit,
                        rng=rng,
                    )
                else:
                    sols = solve_layer_order(
                        topo,
                        folded_edges,
                        root_tri=0,
                        flip_orientation=flp,
                        fixed_mv=resolved_mv,
                        require_top_nz=req_top,
                        require_bottom_nz=req_bot,
                        allow_cyclic=allow_cyc,
                        prefer_cyclic=prefer_cyc,
                        max_solutions=max_sols,
                        node_limit=node_limit,
                        work_limit=work_limit,
                        rng=rng,
                    )
                for sol in sols:
                    if len(found) >= 6:
                        break
                    step_idx = len(cur_steps) + 1
                    if use_packet:
                        cp_step = build_packet_cp_collapse_step(
                            topo,
                            prev_state,
                            sol,
                            resolved_name,
                            step_index=step_idx,
                            subgrid=sub,
                            cp_template=cp_template,
                        )
                    else:
                        cp_step = build_cp_collapse_step(
                            topo,
                            prev_state,
                            sol,
                            folded_edges,
                            resolved_name,
                            step_index=step_idx,
                            subgrid=sub,
                            cp_template=cp_template,
                        )
                    _search(
                        stage_idx + 1,
                        cur_steps + [cp_step],
                        cur_states + [sol.state],
                    )

    _search(0, [], [init_state])
    if not found:
        return None
    return _design_prefers_cyclic_selection(found, any_prefer_cyclic)


_MULTISTAGE_CP_CANONICAL_CACHE: Dict[Tuple[int, int, str], Optional[PuzzleDesign]] = {}
_MASTER_COUPLED_CANONICAL_CACHE: Dict[Tuple[str, bool, int, str], Optional[PuzzleDesign]] = {}


def generate_cp_candidates(
    topo: SheetTopology,
    sim_grid: int,
    sim_target: int,
    vis_grid: int,
    vis_target: int,
    subgrid: int,
    difficulty: str,
    seed: int,
    rng: random.Random,
    seen_signatures: Set[Tuple[int, FrozenSet[int], FrozenSet[int]]],
    existing_designs: Sequence[PuzzleDesign] = (),
    allow_diagonal: bool = True,
    sim_h: Optional[int] = None,
    sim_th: Optional[int] = None,
    vis_h: Optional[int] = None,
    vis_th: Optional[int] = None,
) -> List[PuzzleDesign]:
    """Produce verified CSP Crease-Pattern candidates (cyclic, interlocked & re-layered)."""
    sh = sim_grid if sim_h is None else sim_h
    sth = sim_target if sim_th is None else sim_th
    vh = vis_grid if vis_h is None else vis_h
    vth = vis_target if vis_th is None else vis_th
    init_state = initial_sheet_state(sim_grid, sh)
    results: List[PuzzleDesign] = []

    def _try_solve_fe(
        fe: FrozenSet[int],
        cp_name: str,
        prefer_cyc: bool,
        max_sols: int = 3,
        node_limit: int = 12000,
        allow_cyc: bool = True,
        cp_template: Optional[str] = None,
    ) -> None:
        if not fe or (not allow_diagonal and _has_diagonal_edges(topo, fe)) or not check_kawasaki(topo, fe):
            return
        tmpl_key = cp_template or cp_name
        flip_order = [False, True] if rng.random() < 0.5 else [True, False]
        for flp in flip_order:
            sols = solve_layer_order(
                topo,
                fe,
                root_tri=0,
                flip_orientation=flp,
                require_top_nz=1,
                require_bottom_nz=-1,
                allow_cyclic=allow_cyc,
                prefer_cyclic=prefer_cyc,
                max_solutions=max_sols,
                node_limit=node_limit,
                rng=rng,
            )
            for sol in sols:
                term = evaluate_terminal_state(sol.state, sim_target, sth)
                if term is None:
                    continue
                if prefer_cyc and not sol.is_cyclic:
                    continue
                step = build_cp_collapse_step(
                    topo, init_state, sol, fe, cp_name, step_index=1, subgrid=subgrid, cp_template=cp_template
                )
                if verify_cp_collapse_step(topo, init_state, step, sim_grid, subgrid=subgrid, sim_h=sh) is None:
                    continue
                design = _build_design_from_steps(
                    topo,
                    vis_grid,
                    vis_target,
                    difficulty,
                    seed,
                    [step],
                    [init_state, sol.state],
                    subgrid=subgrid,
                    grid_h=vh,
                    target_h=vth,
                )
                if design is None or design.metrics.front_islands <= 1:
                    continue
                sig = (
                    subgrid,
                    frozenset(design.front_tri_to_target.keys()),
                    frozenset(design.back_tri_ids),
                )
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    results.append(design)
            min_stealth = min_complex_cp_stealth(sim_grid, sh)
            qualifying = [
                r
                for r in results
                if r.steps[0].compound_params
                and (r.steps[0].compound_params.get("cp_template") or r.steps[0].compound_params.get("cp_name"))
                == tmpl_key
                and r.metrics.back_islands >= MIN_COMPLEX_CP_BACK_ISLANDS
                and r.metrics.max_fragment_tris <= MAX_COMPLEX_CP_ANCHOR_RATIO * max(1, len(r.front_tri_to_target))
                and (prefer_cyc or r.metrics.stealth_creases >= min_stealth)
            ]
            if len(qualifying) >= max_sols:
                break

    # Random D4/D2 transform helper per catalog entry (caches folded_edges by transform key)
    allow_transpose = sim_grid == sh and sim_target == sth

    def _d4_fe(segs: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]]) -> FrozenSet[int]:
        tr = rng.choice((False, True)) if allow_transpose else False
        fx = rng.choice((False, True))
        fy = rng.choice((False, True))
        seg_key = tuple(((a[0], a[1]), (b[0], b[1])) for a, b in segs)
        ck = (sim_grid, sh, seg_key, tr, fx, fy)
        cached_fe = _D4_FE_CACHE.get(ck)
        if cached_fe is not None:
            return cached_fe
        fe_out = edges_from_segments(topo, _xform_cp_segs(segs, sim_grid, tr, fx, fy, sim_h=sh))
        _D4_FE_CACHE[ck] = fe_out
        return fe_out

    # 1. Cyclic 4-Way Pinwheel Interlock (works on integer & half-grid offsets!)
    margin_x = sim_grid - sim_target
    margin_y = sh - sth
    is_sq_cp = sim_grid == sh and sim_target == sth
    hg_min_margin = 8 if is_sq_cp else 6
    cat_limit = 4000 if max(sim_grid, sh) <= 8 else 2500
    if margin_x >= 2 and margin_y >= 2 and sim_target >= 2 and sth >= 2:
        ox = 3 if (subgrid > 1 and margin_x >= hg_min_margin) else max(1, margin_x // 2)
        oy = (
            (5 if margin_y >= 8 else 3)
            if (subgrid > 1 and margin_y >= hg_min_margin)
            else max(1, margin_y // 2)
        )
        fe_cyc = _d4_fe(_cp_cyclic_pinwheel_segs(sim_grid, ox, oy, sim_target, sim_h=sh, sim_th=sth))
        _try_solve_fe(fe_cyc, "4-Way Pinwheel", prefer_cyc=True, max_sols=3, node_limit=cat_limit, cp_template="pinwheel_4way")

    # 2. Blintz-Cross & Asymmetric Half-Blintz-Cross (exact when square sim_grid == 2*sim_target & even)
    if (
        allow_diagonal
        and sim_grid == sh
        and sim_target == sth
        and sim_grid == 2 * sim_target
        and sim_target % 2 == 0
        and subgrid == 1
    ):
        _try_solve_fe(
            _d4_fe(_cp_blintz_cross_segs(sim_grid, half_blintz=False)),
            "Blintz-Cross",
            prefer_cyc=False,
            max_sols=2,
            node_limit=cat_limit,
            cp_template="blintz_cross",
        )
        _try_solve_fe(
            _d4_fe(_cp_blintz_cross_segs(sim_grid, half_blintz=True)),
            "Half-Blintz Pinwheel",
            prefer_cyc=False,
            max_sols=2,
            node_limit=cat_limit,
            cp_template="half_blintz_pinwheel",
        )

    # 3. Kawasaki Miter Windmill (4-corner and asymmetric 2-corner, supports half-grid offsets!)
    if allow_diagonal and margin_x >= 2 and margin_y >= 2:
        if subgrid > 1 and margin_x >= hg_min_margin and margin_y >= hg_min_margin:
            oy2 = 5 if margin_y >= 8 else 3
            m2_segs = _cp_miter_windmill_segs(sim_grid, 3, oy2, sim_target, corners=2, sim_h=sh, sim_th=sth)
            if m2_segs:
                _try_solve_fe(
                    _d4_fe(m2_segs),
                    "Half-Grid 2-Miter Windmill",
                    prefer_cyc=False,
                    max_sols=2,
                    node_limit=cat_limit,
                    cp_template="miter_windmill_2",
                )
            m4_segs = _cp_miter_windmill_segs(sim_grid, 3, 3, sim_target, corners=4, sim_h=sh, sim_th=sth)
            if m4_segs:
                _try_solve_fe(
                    _d4_fe(m4_segs),
                    "Half-Grid Miter Windmill",
                    prefer_cyc=False,
                    max_sols=2,
                    node_limit=cat_limit,
                    cp_template="miter_windmill_4",
                )
        elif subgrid == 1:
            c_cnt = rng.choice((2, 4))
            ox_c = max(1, min(margin_x - 1, margin_x // 2 - (1 if c_cnt == 2 and margin_x >= 4 else 0)))
            oy_c = max(1, min(margin_y - 1, margin_y // 2))
            m_segs = _cp_miter_windmill_segs(sim_grid, ox_c, oy_c, sim_target, corners=c_cnt, sim_h=sh, sim_th=sth)
            if m_segs:
                label = "2-Miter Asymmetric Windmill" if c_cnt == 2 else "4-Corner Miter Windmill"
                tmpl = "miter_windmill_2" if c_cnt == 2 else "miter_windmill_4"
                _try_solve_fe(_d4_fe(m_segs), label, prefer_cyc=False, max_sols=2, node_limit=cat_limit, cp_template=tmpl)

    # 4. Unified Fujimoto Diamond Twist (on N >= 2M + 2 grids like 10x10->4x4, 8x8->3x3)
    if allow_diagonal and sim_grid - 2 >= 2 * sim_target and sh - 2 >= 2 * sth and subgrid == 1:
        cx, cy = sim_grid // 2, sh // 2
        fe_tw = _fujimoto_diamond_folded_edges(topo, sim_grid, sim_target, cx, cy, r=1, sim_h=sh, sim_th=sth)
        if fe_tw is not None:
            _try_solve_fe(
                fe_tw,
                "Fujimoto Diamond Twist",
                prefer_cyc=False,
                max_sols=2,
                node_limit=cat_limit,
                cp_template="fujimoto_diamond",
            )

    # 5. Bilateral & Asymmetric Foldology-style Pleat/Swivel/Corridor Molecules
    # Intentionally scoped to integer 8x8 -> 4x4 (subgrid=1) grids; half-grid master uses
    # 2/4-corner miter windmill templates above while keeping segment builders grid-scalable.
    if allow_diagonal and subgrid == 1 and sim_grid == 8 and sh == 8 and sim_target == 4 and sth == 4:
        for label, tmpl, segs_fn in (
            ("Bilateral Double-Pleat", "bilateral_double_pleat", _cp_bilateral_double_pleat_segs),
            ("Bilateral Swivel-Pleat", "bilateral_swivel_pleat", _cp_bilateral_swivel_pleat_segs),
            ("Bilateral Band-Pleat", "bilateral_band_pleat", _cp_bilateral_band_pleat_segs),
        ):
            b_segs = segs_fn(sim_grid)
            if b_segs:
                _try_solve_fe(
                    _d4_fe(b_segs),
                    label,
                    prefer_cyc=False,
                    allow_cyc=False,
                    max_sols=1,
                    node_limit=cat_limit,
                    cp_template=tmpl,
                )
        for a_label, a_tmpl, a_segs in _synthesize_asymmetric_cp_variants(sim_grid, rng):
            _try_solve_fe(
                _d4_fe(a_segs),
                a_label,
                prefer_cyc=False,
                allow_cyc=False,
                max_sols=1,
                node_limit=cat_limit,
                cp_template=a_tmpl,
            )
    elif allow_diagonal and subgrid == 1 and (sim_grid != sh or sim_target != sth):
        r_segs = _synthesize_rect_corridor_segs(sim_grid, sh, sim_target, sth, rng)
        if r_segs:
            before_n = len(results)
            fe_canon = edges_from_segments(topo, r_segs)
            _try_solve_fe(
                fe_canon,
                "Asymmetric Rectangular Corridor",
                prefer_cyc=False,
                allow_cyc=False,
                max_sols=1,
                node_limit=cat_limit,
                cp_template="rect_corridor",
            )
            fx = rng.choice((False, True))
            fy = rng.choice((False, True))
            if (fx or fy) and len(results) > before_n:
                transformed_tail: List[PuzzleDesign] = []
                for d_sol in results[before_n:]:
                    sig_old = (
                        subgrid,
                        frozenset(d_sol.front_tri_to_target.keys()),
                        frozenset(d_sol.back_tri_ids),
                    )
                    d_t = transform_design_d4(d_sol, False, fx, fy, recompute_metrics=False)
                    sig_t = (
                        subgrid,
                        frozenset(d_t.front_tri_to_target.keys()),
                        frozenset(d_t.back_tri_ids),
                    )
                    seen_signatures.discard(sig_old)
                    if sig_t not in seen_signatures:
                        seen_signatures.add(sig_t)
                        transformed_tail.append(d_t)
                    else:
                        seen_signatures.add(sig_old)
                        transformed_tail.append(d_sol)
                results[before_n:] = transformed_tail

    # 6. CSP Re-Layering of up to 1 existing compound design into alternate non-crossing overlaps
    if allow_diagonal:
        comp_existing = [
            d
            for d in existing_designs
            if d.subgrid == subgrid and d.metrics.compound_folds > 0 and d.metrics.subset_folds == 0
        ]
        if comp_existing:
            from .engine import _candidate_motif_family

            src_design = comp_existing[seed % len(comp_existing)]
            fe_relayer = extract_folded_edges(topo, src_design.states_by_step[-1])
            _try_solve_fe(
                fe_relayer,
                "CSP Re-Layered Molecule",
                prefer_cyc=False,
                max_sols=2,
                node_limit=2500,
                cp_template=f"relayer:{_candidate_motif_family(src_design)}",
            )

    # Rotate a verified layer order with the creases. Solving again after
    # rotation can change the opening wrap and overstretch the swivel.
    if (difficulty == "master" and allow_diagonal and subgrid == 1
            and sim_grid == sh == 8 and sim_target == sth == 4):
        # Vary the family and sheet symmetry, but keep the layer order
        # checked in both 3D views. Other orders can clip during collapse.
        variant, segments = rng.choice(_master_chevron_pleats())
        canonical = generate_puzzle_from_crease_pattern(
            sim_grid, sim_target, segments, difficulty=difficulty, seed=1,
            cp_name=f"Asymmetric Chevron {variant.title()}-Pleat",
            cp_template=f"asym_chevron_{variant}",
        )
        if canonical is not None:
            design = transform_design_d4(
                replace(canonical, seed=seed),
                rng.choice((False, True)), rng.choice((False, True)), rng.choice((False, True)),
            )
            sig = (subgrid, frozenset(design.front_tri_to_target), frozenset(design.back_tri_ids))
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                results.append(design)

        # Emit one full-sheet asymmetric coupled pleat with a verified
        # zero-crossing layer order using an isolated sub-RNG so existing
        # template streams remain unchanged.
        coupled_rng = random.Random(seed ^ 0xC044)
        c_variant, c_segments, c_orders = coupled_rng.choice(_master_asymmetric_coupled_pleats())
        c_flip, c_seed = coupled_rng.choice(c_orders)
        c_key = (c_variant, c_flip, c_seed, difficulty)
        if c_key not in _MASTER_COUPLED_CANONICAL_CACHE:
            _MASTER_COUPLED_CANONICAL_CACHE[c_key] = generate_puzzle_from_crease_pattern(
                sim_grid,
                sim_target,
                c_segments,
                difficulty=difficulty,
                seed=c_seed,
                cp_name=f"Asymmetric Coupled {c_variant.title()}-Pleat",
                cp_template=f"asym_coupled_{c_variant}",
                flip_orientation=c_flip,
                prefer_cyclic=False,
            )
        c_canonical = _MASTER_COUPLED_CANONICAL_CACHE[c_key]
        if c_canonical is not None:
            c_design = transform_design_d4(
                replace(copy.deepcopy(c_canonical), seed=seed),
                coupled_rng.choice((False, True)),
                coupled_rng.choice((False, True)),
                coupled_rng.choice((False, True)),
            )
            c_sig = (subgrid, frozenset(c_design.front_tri_to_target), frozenset(c_design.back_tri_ids))
            if c_sig not in seen_signatures:
                seen_signatures.add(c_sig)
                results.append(c_design)

    if allow_diagonal and subgrid == 1 and difficulty in ("expert", "master"):
        ms_rng = random.Random(seed ^ 0x5A17)

        def _emit_ms_d4(canonical: Optional[PuzzleDesign]) -> None:
            if canonical is None or canonical.metrics.front_islands <= 1:
                return
            tr_m = ms_rng.choice((False, True)) if allow_transpose else False
            fx_m = ms_rng.choice((False, True))
            fy_m = ms_rng.choice((False, True))
            isolated = replace(copy.deepcopy(canonical), seed=seed)
            design_m = transform_design_d4(isolated, tr_m, fx_m, fy_m)
            sig_m = (
                subgrid,
                frozenset(design_m.front_tri_to_target),
                frozenset(design_m.back_tri_ids),
            )
            if sig_m not in seen_signatures:
                seen_signatures.add(sig_m)
                results.append(design_m)

        if sim_grid == sh == 8 and sim_target == sth == 2:
            cache_key = (sim_grid, sim_target, difficulty)
            if cache_key not in _MULTISTAGE_CP_CANONICAL_CACHE:
                _MULTISTAGE_CP_CANONICAL_CACHE[cache_key] = generate_multistage_cp_puzzle(
                    8,
                    2,
                    [
                        {
                            "stage": "cp_collapse",
                            "preset": "pinwheel",
                            "target_w": 4,
                            "target_h": 4,
                            "cp_name": "Pinwheel 4x4 Stage 1",
                            "cp_template": "ms_chained_pinwheel_8_4_2",
                        },
                        {
                            "stage": "cp_collapse",
                            "preset": "pinwheel",
                            "target_w": 2,
                            "target_h": 2,
                            "cp_name": "Pinwheel 2x2 Stage 2",
                            "cp_template": "ms_chained_pinwheel_8_4_2",
                        },
                    ],
                    difficulty=difficulty,
                    seed=1,
                )
            _emit_ms_d4(_MULTISTAGE_CP_CANONICAL_CACHE[cache_key])
        elif sim_grid == sh == 12 and sim_target == sth == 4:
            cache_key = (sim_grid, sim_target, difficulty)
            if cache_key not in _MULTISTAGE_CP_CANONICAL_CACHE:
                _MULTISTAGE_CP_CANONICAL_CACHE[cache_key] = generate_multistage_cp_puzzle(
                    12,
                    4,
                    [
                        {
                            "stage": "cp_collapse",
                            "preset": "pinwheel",
                            "target_w": 8,
                            "target_h": 8,
                            "cp_name": "Pinwheel 8x8 Stage 1",
                            "cp_template": "ms_chained_pinwheel_12_8_4",
                        },
                        {
                            "stage": "cp_collapse",
                            "preset": "pinwheel",
                            "target_w": 4,
                            "target_h": 4,
                            "cp_name": "Pinwheel 4x4 Stage 2",
                            "cp_template": "ms_chained_pinwheel_12_8_4",
                        },
                    ],
                    difficulty=difficulty,
                    seed=1,
                )
            _emit_ms_d4(_MULTISTAGE_CP_CANONICAL_CACHE[cache_key])

    return results
