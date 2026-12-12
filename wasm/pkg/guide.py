"""Sequential step-by-step folding guide decomposer for Crease-Pattern and compound puzzles.

Canonical `PuzzleDesign.steps` (including simultaneous `cp_collapse` steps used by
`verify_puzzle()` and `difficulty.py`) are preserved verbatim. This module builds an
explicit, geometry-verified `SequentialGuide` that decomposes simultaneous crease-pattern
collapses and multi-crease compound steps (`twist`, `waterbomb`) into clear sequential
folding steps with accurate intermediate flat states, active M/V crease overlays, and a
final `turn_over` orientation step when needed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from .cp_solver import (
    _condense_rigid_faces,
    _edge_unit_dir_2x,
    check_kawasaki,
    extract_folded_edges,
    extract_mv_assignment,
    fold_crease_pattern_2d,
)
from .engine import (
    FoldStep,
    PuzzleDesign,
    SheetTopology,
    TriangleState,
    _in_bounds,
    apply_fold_to_subset,
    check_mesh_isometry,
    check_non_crossing,
    eval_side_4x,
    get_topology,
)


@dataclass
class SequentialGuide:
    """Verified step-by-step human folding walkthrough for a `PuzzleDesign`."""

    steps: List[FoldStep]
    states_by_step: List[List[TriangleState]]
    is_expanded: bool


def _states_equal(a: Sequence[TriangleState], b: Sequence[TriangleState]) -> bool:
    if len(a) != len(b):
        return False
    return all(
        ta.verts_2x == tb.verts_2x and ta.z == tb.z and ta.nz == tb.nz
        for ta, tb in zip(a, b)
    )


# Require peeling at least 24 triangles (6 full 8x8 cells) so sequential guides
# keep phased pre-creasing rather than stripping trivial single-corner trims.
_MIN_CP_PREFIX_MOVED_TRIS = 24


def _non_moving_order_matches(
    topo: SheetTopology,
    state_prev: Sequence[TriangleState],
    state_next: Sequence[TriangleState],
    mov_set: Set[int],
) -> bool:
    """Return True if all non-moving triangles keep exact per-stack Z-order between states."""
    by_pos_p: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    by_pos_n: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    for t in range(topo.num_tris):
        if t not in mov_set:
            by_pos_p[state_prev[t].pos_4x].append((state_prev[t].z, t))
            by_pos_n[state_next[t].pos_4x].append((state_next[t].z, t))
    for pos, stk_p in by_pos_p.items():
        stk_n = by_pos_n.get(pos)
        if stk_n is None or len(stk_p) != len(stk_n):
            return False
        stk_p.sort()
        stk_n.sort()
        if [tid for _, tid in stk_p] != [tid for _, tid in stk_n]:
            return False
    return True


def _states_match_by_stack(a: Sequence[TriangleState], b: Sequence[TriangleState]) -> bool:
    """Verify two states have identical geometry and identical per-stack layer order."""
    if len(a) != len(b):
        return False
    stacks_a: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    stacks_b: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    for ta, tb in zip(a, b):
        if ta.tri_id != tb.tri_id or ta.verts_2x != tb.verts_2x or ta.pos_4x != tb.pos_4x or ta.nz != tb.nz:
            return False
        stacks_a[ta.pos_4x].append((ta.z, ta.tri_id))
        stacks_b[tb.pos_4x].append((tb.z, tb.tri_id))
    for pos, sa in stacks_a.items():
        sb = stacks_b.get(pos)
        if sb is None or len(sa) != len(sb):
            return False
        sa.sort()
        sb.sort()
        if [tid for _, tid in sa] != [tid for _, tid in sb]:
            return False
    return True


def _rot90_2x(x: int, y: int, k: int) -> Tuple[int, int]:
    for _ in range(k % 4):
        x, y = -y, x
    return (x, y)


def _is_rigid_d4_isometry(
    prev_st: Sequence[TriangleState],
    next_st: Sequence[TriangleState],
    expect_flipped: bool,
) -> bool:
    """Verify `next_st` is a rigid 3D D4 reorientation of `prev_st` (with or without 180° flip)."""
    if len(prev_st) != len(next_st) or not prev_st:
        return False
    for ta, tb in zip(prev_st, next_st):
        if tb.nz != (-ta.nz if expect_flipped else ta.nz):
            return False

    p0_v = prev_st[0].verts_2x[0]
    q0_v = next_st[0].verts_2x[0]
    fx0 = (-p0_v[0], p0_v[1]) if expect_flipped else p0_v

    matched_transform = False
    for k in range(4):
        rx0, ry0 = _rot90_2x(fx0[0], fx0[1], k)
        dx, dy = q0_v[0] - rx0, q0_v[1] - ry0
        ok = True
        for ta, tb in zip(prev_st, next_st):
            for (vx, vy), target_v in zip(ta.verts_2x, tb.verts_2x):
                fx, fy = (-vx, vy) if expect_flipped else (vx, vy)
                rx, ry = _rot90_2x(fx, fy, k)
                if (rx + dx, ry + dy) != target_v:
                    ok = False
                    break
            if not ok:
                break
        if ok:
            matched_transform = True
            break
    if not matched_transform:
        return False

    # Per-stack relative z order must be preserved (rotate) or reversed (turn_over)
    prev_stacks: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    next_by_tid: Dict[int, TriangleState] = {tb.tri_id: tb for tb in next_st}
    for ta in prev_st:
        prev_stacks[ta.pos_4x].append((ta.z, ta.tri_id))
    for stk in prev_stacks.values():
        stk.sort()
        prev_order = [tid for _, tid in stk]
        next_pairs = sorted((next_by_tid[tid].z, tid) for tid in prev_order)
        next_order = [tid for _, tid in next_pairs]
        expected_order = list(reversed(prev_order)) if expect_flipped else prev_order
        if next_order != expected_order:
            return False
    return True


def _rigid_align_to_anchor(
    topo: SheetTopology,
    final_state: Sequence[TriangleState],
    anchor_tri: int,
) -> Optional[Tuple[List[TriangleState], bool, int]]:
    """Transform `final_state` by a rigid 3D isometry so `anchor_tri` stays fixed at unfolded coords."""
    st = list(final_state)
    flipped_180 = False
    if st[anchor_tri].nz == -1:
        max_z = max(ts.z for ts in st)
        st = [
            TriangleState(
                ts.tri_id,
                tuple((-vx, vy) for vx, vy in ts.verts_2x),  # type: ignore[arg-type]
                (-ts.pos_4x[0], ts.pos_4x[1]),
                max_z - ts.z,
                -ts.nz,
            )
            for ts in st
        ]
        flipped_180 = True

    uv = topo.init_verts_2x[anchor_tri]
    fv = st[anchor_tri].verts_2x
    du = (uv[1][0] - uv[0][0], uv[1][1] - uv[0][1])
    rot_k = -1
    for k in range(4):
        rv0 = _rot90_2x(fv[0][0], fv[0][1], k)
        rv1 = _rot90_2x(fv[1][0], fv[1][1], k)
        if (rv1[0] - rv0[0], rv1[1] - rv0[1]) == du:
            rot_k = k
            break
    if rot_k < 0:
        return None

    rv0 = _rot90_2x(fv[0][0], fv[0][1], rot_k)
    dx = uv[0][0] - rv0[0]
    dy = uv[0][1] - rv0[1]

    aligned: List[TriangleState] = []
    for ts in st:
        nv = tuple(
            (_rot90_2x(vx, vy, rot_k)[0] + dx, _rot90_2x(vx, vy, rot_k)[1] + dy)
            for vx, vy in ts.verts_2x
        )
        rp = _rot90_2x(ts.pos_4x[0], ts.pos_4x[1], rot_k)
        np4 = (rp[0] + 2 * dx, rp[1] + 2 * dy)
        aligned.append(TriangleState(ts.tri_id, nv, np4, ts.z, ts.nz))  # type: ignore[arg-type]

    if aligned[anchor_tri].verts_2x != uv or aligned[anchor_tri].nz != 1:
        return None
    if not (
        check_mesh_isometry(topo, aligned)
        and check_non_crossing(topo, aligned)
        and _in_bounds(aligned, topo.grid_w, topo.grid_h)
    ):
        return None
    return aligned, flipped_180, rot_k


def _inherit_intermediate_state(
    topo: SheetTopology,
    fe_sub: FrozenSet[int],
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
) -> Optional[List[TriangleState]]:
    """Build an exact, non-crossing flat state for crease subset `fe_sub` anchored on `anchor_tri`."""
    if not fe_sub:
        return None
    if not check_kawasaki(topo, fe_sub):
        return None
    f2d = fold_crease_pattern_2d(
        topo,
        fe_sub,
        root_tri=anchor_tri,
        flip_orientation=False,
        center_in_grid=False,
        shift_grid=(0, 0),
    )
    if f2d is None:
        return None
    verts, pos4, nzs, _ = f2d

    face_of, face_tris, _ = _condense_rigid_faces(topo, fe_sub, nzs)
    face_z_raw: List[int] = []
    for tids in face_tris:
        settled = [aligned_state[t].z for t in tids if verts[t] == aligned_state[t].verts_2x]
        if settled:
            face_z_raw.append(settled[0] * 10)
        else:
            avg_z = sum(aligned_state[t].z for t in tids) / len(tids)
            face_z_raw.append(int(round(avg_z * 10)))

    uniq_z = sorted(set(face_z_raw))
    z_rank = {zv: idx for idx, zv in enumerate(uniq_z)}
    st = [
        TriangleState(t, verts[t], pos4[t], z_rank[face_z_raw[face_of[t]]], nzs[t])
        for t in range(topo.num_tris)
    ]
    if not (
        check_mesh_isometry(topo, st)
        and check_non_crossing(topo, st)
        and _in_bounds(st, topo.grid_w, topo.grid_h)
    ):
        return None
    return st


def _merge_collinear_2x_core(
    raw_items: Iterable[Tuple[Tuple[int, int], Tuple[int, int], Optional[str]]],
    subgrid: int = 1,
    round_digits: Optional[int] = 6,
) -> List[Tuple[Tuple[float, float], Tuple[float, float], Optional[str]]]:
    """Merge contiguous/overlapping collinear 2x segments (optionally grouped by polarity)."""
    groups: Dict[Tuple[int, int, int, Optional[str]], List[Tuple[int, int, Tuple[int, int], Tuple[int, int]]]] = defaultdict(list)
    for pa, pb, pol in raw_items:
        if pa == pb:
            continue
        ux, uy = _edge_unit_dir_2x(pa, pb)
        if ux == 0 and uy == 0:
            continue
        if ux < 0 or (ux == 0 and uy < 0):
            ux, uy = -ux, -uy
        ta = ux * pa[0] + uy * pa[1]
        tb = ux * pb[0] + uy * pb[1]
        if ta > tb:
            ta, tb = tb, ta
            pa, pb = pb, pa
        c = uy * pa[0] - ux * pa[1]
        groups[(ux, uy, c, pol)].append((ta, tb, pa, pb))

    scale = float(2 * max(1, subgrid))

    def _conv(pt: Tuple[int, int]) -> Tuple[float, float]:
        x, y = pt[0] / scale, pt[1] / scale
        if round_digits is not None:
            return (round(x, round_digits), round(y, round_digits))
        return (x, y)

    merged: List[Tuple[Tuple[float, float], Tuple[float, float], Optional[str]]] = []
    for (_, _, _, pol), items in groups.items():
        items.sort(key=lambda it: (it[0], it[1]))
        cur_t0, cur_t1, cur_p0, cur_p1 = items[0]
        for t0, t1, p0, p1 in items[1:]:
            if t0 <= cur_t1:
                if t1 > cur_t1:
                    cur_t1 = t1
                    cur_p1 = p1
            else:
                merged.append((_conv(cur_p0), _conv(cur_p1), pol))
                cur_t0, cur_t1, cur_p0, cur_p1 = t0, t1, p0, p1
        merged.append((_conv(cur_p0), _conv(cur_p1), pol))

    merged.sort(key=lambda s: (s[2] or "", s[0][0], s[0][1], s[1][0], s[1][1]))
    return merged


def _extract_folded_crease_segments(
    topo: SheetTopology,
    state_before: Sequence[TriangleState],
    edge_mv: Dict[int, str],
    subgrid: int,
) -> Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]:
    """Merge collinear crease segments using `state_before`'s current folded 2D coordinates."""
    if not edge_mv:
        return ()
    raw_items: List[Tuple[Tuple[int, int], Tuple[int, int], Optional[str]]] = []
    for eid, pol in edge_mv.items():
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = state_before[t1].verts_2x[ia]
        pb = state_before[t1].verts_2x[ib]
        raw_items.append((pa, pb, pol))
    merged = _merge_collinear_2x_core(raw_items, subgrid=subgrid, round_digits=None)
    return tuple((a, b, pol or "V") for a, b, pol in merged)


def _format_coord(param_sim: int, subgrid: int) -> str:
    val = param_sim / float(max(1, subgrid))
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.1f}"


def _format_pt(x_sim: float, y_sim: float, subgrid: int) -> str:
    sub = float(max(1, subgrid))
    xv = x_sim / sub
    yv = y_sim / sub
    xs = str(int(round(xv))) if abs(xv - round(xv)) < 1e-6 else f"{xv:.1f}"
    ys = str(int(round(yv))) if abs(yv - round(yv)) < 1e-6 else f"{yv:.1f}"
    return f"({xs}, {ys})"


def _line_label(kind: str, param_sim: int, subgrid: int) -> str:
    c = _format_coord(param_sim, subgrid)
    if kind == "V":
        return f"x = {c}"
    if kind == "H":
        return f"y = {c}"
    if kind == "D1":
        return f"x - y = {c}"
    return f"x + y = {c}"


def _edge_line_key(topo: SheetTopology, eid: int) -> Tuple[str, int]:
    t1, t2 = topo.edges[eid]
    sh = sorted(set(topo.init_verts_2x[t1]) & set(topo.init_verts_2x[t2]))
    (x1, y1), (x2, y2) = sh
    if x1 == x2:
        return ("V", x1 // 2)
    if y1 == y2:
        return ("H", y1 // 2)
    if (x2 - x1) == (y2 - y1):
        return ("D1", (x1 - y1) // 2)
    return ("D2", (x1 + y1) // 2)


def _edge_mid_2x(topo: SheetTopology, eid: int) -> Tuple[float, float]:
    t1, t2 = topo.edges[eid]
    sh = sorted(set(topo.init_verts_2x[t1]) & set(topo.init_verts_2x[t2]))
    return ((sh[0][0] + sh[1][0]) / 2.0, (sh[0][1] + sh[1][1]) / 2.0)


def _group_creases_by_line(
    topo: SheetTopology, fe: FrozenSet[int]
) -> Tuple[Dict[Tuple[str, int], Set[int]], List[int], List[int], List[Tuple[str, int]]]:
    by_line: Dict[Tuple[str, int], Set[int]] = defaultdict(set)
    for eid in fe:
        by_line[_edge_line_key(topo, eid)].add(eid)
    vs = sorted(p for k, p in by_line if k == "V")
    hs = sorted(p for k, p in by_line if k == "H")
    diags = sorted(lk for lk in by_line if lk[0] in ("D1", "D2"))
    return by_line, vs, hs, diags


def _anchor_in_rect(
    topo: SheetTopology, anchor_tri: int, x0: int, x1: int, y0: int, y1: int
) -> bool:
    acx = sum(v[0] for v in topo.init_verts_2x[anchor_tri]) / 3.0
    acy = sum(v[1] for v in topo.init_verts_2x[anchor_tri]) / 3.0
    return 2 * x0 < acx < 2 * x1 and 2 * y0 < acy < 2 * y1


def _is_actual_subset_fold(
    state_before: Sequence[TriangleState],
    kind: str,
    param: int,
    move_sign: int,
    moved_ids: Sequence[int],
) -> bool:
    """Return True iff `moved_ids` moves strictly fewer triangles than the full half-plane."""
    if kind not in ("V", "H", "D1", "D2"):
        return False
    half_plane_count = sum(
        1
        for ts in state_before
        if eval_side_4x(kind, param, ts.pos_4x[0], ts.pos_4x[1]) * move_sign > 0
    )
    return 0 < len(moved_ids) < half_plane_count


def _side_word(kind: str, move_sign: int) -> str:
    if kind == "V":
        return "left" if move_sign < 0 else "right"
    if kind == "H":
        return "top" if move_sign < 0 else "bottom"
    if kind == "D1":
        return "upper-right" if move_sign > 0 else "lower-left"
    return "upper-left" if move_sign < 0 else "lower-right"


def _make_turn_over_step(
    target_size: int,
    num_tris: int,
    flipped_180: bool,
    rot_k: int = 0,
    target_h: Optional[int] = None,
) -> FoldStep:
    th = target_size if target_h is None else target_h
    dim_s = f"{target_size}×{th}"
    rot_k_mod = rot_k % 4
    if flipped_180:
        if rot_k_mod == 0:
            desc = (
                f"Turn over: Flip the folded {dim_s} packet left-to-right (180°) "
                f"so the picture faces up."
            )
        elif rot_k_mod == 1:
            desc = (
                f"Turn over: Flip the folded {dim_s} packet left-to-right, then "
                f"rotate 90° clockwise (diagonal flip) so the picture faces up."
            )
        elif rot_k_mod == 2:
            desc = (
                f"Turn over: Flip the folded {dim_s} packet top-to-bottom (180°) "
                f"so the picture faces up."
            )
        else:
            desc = (
                f"Turn over: Flip the folded {dim_s} packet left-to-right, then "
                f"rotate 90° counter-clockwise (diagonal flip) so the picture faces up."
            )
        return FoldStep(
            step_index=0,
            kind="MULTI",
            param=0,
            move_sign=1,
            valley=True,
            is_subset=False,
            moved_tri_ids=tuple(range(num_tris)),
            description=desc,
            fold_type="turn_over",
            tuck_after_z=None,
            compound_params={"flipped": True, "rot_k": rot_k_mod},
            crease_segments=(),
        )

    inv_k = (-rot_k_mod) % 4
    rot_deg = {0: 0, 1: 90, 2: 180, 3: -90}[inv_k]
    if inv_k == 1:
        desc = f"Orient packet: Rotate the folded {dim_s} packet 90° clockwise to frame the completed picture."
    elif inv_k == 2:
        desc = f"Orient packet: Rotate the folded {dim_s} packet 180° to frame the completed picture."
    elif inv_k == 3:
        desc = f"Orient packet: Rotate the folded {dim_s} packet 90° counter-clockwise to frame the completed picture."
    else:
        desc = f"Orient packet: Center the folded {dim_s} packet to frame the completed picture."
    return FoldStep(
        step_index=0,
        kind="MULTI",
        param=0,
        move_sign=1,
        valley=True,
        is_subset=False,
        moved_tri_ids=tuple(range(num_tris)),
        description=desc,
        fold_type="rotate",
        tuck_after_z=None,
        compound_params={"flipped": False, "rot_k": inv_k, "rot_deg": rot_deg},
        crease_segments=(),
    )


def _decompose_cyclic_pinwheel(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    if not is_cyclic:
        return None
    by_line, vs, hs, diags = _group_creases_by_line(topo, fe)
    if len(vs) != 2 or len(hs) != 2 or diags:
        return None
    x0, x1 = vs
    y0, y1 = hs
    if not _anchor_in_rect(topo, anchor_tri, x0, x1, y0, y1):
        return None

    flaps: Dict[str, Tuple[str, int, int]] = {
        "top": ("H", y0, -1),
        "right": ("V", x1, +1),
        "bottom": ("H", y1, +1),
        "left": ("V", x0, -1),
    }

    # Determine Mountain vs Valley from middle edges of the top flap relative to anchor
    mv_aligned = extract_mv_assignment(topo, aligned_state, fe)
    top_mid_pols = {
        mv_aligned[e]
        for e in by_line[("H", y0)]
        if 2 * x0 < _edge_mid_2x(topo, e)[0] < 2 * x1
    }
    if len(top_mid_pols) != 1:
        return None
    valley = next(iter(top_mid_pols)) == "V"

    # Identify triangles strictly belonging to each strip & find overlap corner z relationships
    strip_mid_points = {
        "top": (x0 + x1, y0),  # 2x coords inside top strip? Use 4x grid centroids cleanly:
    }
    del strip_mid_points

    def _in_flap_center(name: str, t: int) -> bool:
        p4 = topo.init_pos_4x[t]
        in_x = 4 * x0 < p4[0] < 4 * x1
        in_y = 4 * y0 < p4[1] < 4 * y1
        if name == "top":
            return in_x and p4[1] < 4 * y0
        if name == "right":
            return p4[0] > 4 * x1 and in_y
        if name == "bottom":
            return in_x and p4[1] > 4 * y1
        return p4[0] < 4 * x0 and in_y

    def _corner_pos4(a: str, b: str) -> FrozenSet[Tuple[int, int]]:
        pair = frozenset((a, b))
        if pair == frozenset(("top", "right")):
            tids = [t for t in range(topo.num_tris) if topo.init_pos_4x[t][0] > 4 * x1 and topo.init_pos_4x[t][1] < 4 * y0]
        elif pair == frozenset(("right", "bottom")):
            tids = [t for t in range(topo.num_tris) if topo.init_pos_4x[t][0] > 4 * x1 and topo.init_pos_4x[t][1] > 4 * y1]
        elif pair == frozenset(("bottom", "left")):
            tids = [t for t in range(topo.num_tris) if topo.init_pos_4x[t][0] < 4 * x0 and topo.init_pos_4x[t][1] > 4 * y1]
        else:
            tids = [t for t in range(topo.num_tris) if topo.init_pos_4x[t][0] < 4 * x0 and topo.init_pos_4x[t][1] < 4 * y0]
        return frozenset(aligned_state[t].pos_4x for t in tids)

    def _z_at_corner(flap_name: str, corner_pos: FrozenSet[Tuple[int, int]]) -> Optional[float]:
        zs = [
            aligned_state[t].z
            for t in range(topo.num_tris)
            if _in_flap_center(flap_name, t) and aligned_state[t].pos_4x in corner_pos
        ]
        if not zs:
            return None
        return sum(zs) / float(len(zs))

    # Candidate cycles starting from "top"
    cycles = [
        ("top", "right", "bottom", "left"),
        ("top", "left", "bottom", "right"),
    ]
    chosen_cycle: Optional[Tuple[str, str, str, str]] = None
    for cyc in cycles:
        ok = True
        for i in range(3):
            fa, fb = cyc[i], cyc[i + 1]
            cpos = _corner_pos4(fa, fb)
            za = _z_at_corner(fa, cpos)
            zb = _z_at_corner(fb, cpos)
            if za is None or zb is None:
                ok = False
                break
            # If folding behind (Mountain, valley=False), flap folded LATER sits further behind (smaller z)
            if valley:
                if not (zb > za):
                    ok = False
                    break
            else:
                if not (zb < za):
                    ok = False
                    break
        if ok:
            chosen_cycle = cyc
            break

    if chosen_cycle is None:
        return None

    f0, f1, f2, f3 = chosen_cycle
    corner_name_map = {
        frozenset(("top", "right")): "top-right",
        frozenset(("right", "bottom")): "bottom-right",
        frozenset(("bottom", "left")): "bottom-left",
        frozenset(("left", "top")): "top-left",
    }
    lock_corner = corner_name_map[frozenset((f3, f0))]
    sub = design.subgrid
    dir_word = "forward" if valley else "behind"
    fold_word = "Valley-fold" if valley else "Mountain-fold"

    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]

    cur_state = list(init_state)
    for idx, fname in enumerate((f0, f1, f2)):
        kind, param, sgn = flaps[fname]
        moving = tuple(
            t.tri_id
            for t in cur_state
            if eval_side_4x(kind, param, t.pos_4x[0], t.pos_4x[1]) * sgn > 0
        )
        if not moving:
            return None
        nxt = apply_fold_to_subset(cur_state, moving, kind, param, valley=valley)
        if not (check_mesh_isometry(topo, nxt) and check_non_crossing(topo, nxt) and _in_bounds(nxt, topo.grid_w, topo.grid_h)):
            return None
        line_s = _line_label(kind, param, sub)
        if idx == 0:
            desc = f"{fold_word} {fname} strip {dir_word} across {line_s}; leave {lock_corner} corner loose for Step 4 weave."
        else:
            prev_f = (f0, f1, f2)[idx - 1]
            wrap_prep = "over" if valley else "behind"
            desc = f"{fold_word} {fname} strip {dir_word} across {line_s}, wrapping {wrap_prep} the {prev_f} flap."
        steps.append(
            FoldStep(
                step_index=0,
                kind=kind,
                param=param,
                move_sign=sgn,
                valley=valley,
                is_subset=False,
                moved_tri_ids=moving,
                description=desc,
                fold_type="simple",
            )
        )
        states.append(nxt)
        cur_state = nxt

    # Step 4: Weave tuck f3 from states[-1] into aligned_state!
    fe_s3 = extract_folded_edges(topo, cur_state)
    mv_s3 = extract_mv_assignment(topo, cur_state, fe_s3)
    active_edges = {
        e: mv_aligned[e]
        for e in fe
        if (e not in fe_s3) or (mv_s3.get(e) != mv_aligned[e])
    }
    segs_s3 = _extract_folded_crease_segments(topo, cur_state, active_edges, sub)
    k3, p3, sgn3 = flaps[f3]
    moved4 = tuple(
        t
        for t in range(topo.num_tris)
        if aligned_state[t].verts_2x != cur_state[t].verts_2x
        or aligned_state[t].nz != cur_state[t].nz
    )
    if not moved4 or not segs_s3:
        return None

    desc4 = (
        f"Lift {f0} flap, {fold_word.lower()} {f3} across {_line_label(k3, p3, sub)}, "
        f"and tuck {lock_corner} corner under {f0} to lock weave."
    )
    steps.append(
        FoldStep(
            step_index=0,
            kind=k3,
            param=p3,
            move_sign=sgn3,
            valley=valley,
            is_subset=_is_actual_subset_fold(cur_state, k3, p3, sgn3, moved4),
            moved_tri_ids=moved4,
            description=desc4,
            fold_type="weave_tuck",
            tuck_after_z=None,
            compound_params=None,
            crease_segments=segs_s3,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _decompose_miter_windmill(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    if is_cyclic:
        return None
    by_line, vs, hs, diags = _group_creases_by_line(topo, fe)
    diag_edges = [e for lk in diags for e in by_line[lk]]
    if len(vs) != 2 or len(hs) != 2 or not diag_edges:
        return None
    x0, x1 = vs
    y0, y1 = hs
    if not _anchor_in_rect(topo, anchor_tri, x0, x1, y0, y1):
        return None

    # Check which axis holds the diagonal miters strictly outside the anchor rectangle
    mids = [_edge_mid_2x(topo, e) for e in diag_edges]
    all_out_y = all(my < 2 * y0 or my > 2 * y1 for _, my in mids)
    all_out_x = all(mx < 2 * x0 or mx > 2 * x1 for mx, _ in mids)
    if all_out_y == all_out_x:
        # Either neither or both? Only proceed cleanly when one axis separates top/bot or left/right diags
        if all_out_y:
            all_out_x = False
        elif not all_out_x:
            return None

    sub = design.subgrid
    anc_z = aligned_state[anchor_tri].z

    def _mean_flap_z_dist(lk: Tuple[str, int]) -> Tuple[float, int]:
        k, par = lk
        sgn = -1 if ((k == "V" and par == x0) or (k == "H" and par == y0)) else +1
        ts = [
            aligned_state[t].z
            for t in range(topo.num_tris)
            if eval_side_4x(k, par, topo.init_pos_4x[t][0], topo.init_pos_4x[t][1]) * sgn > 0
        ]
        if not ts:
            return (0.0, par)
        return (abs((sum(ts) / len(ts)) - anc_z), par)

    if all_out_y:
        first_pair = sorted([("V", x0), ("V", x1)], key=_mean_flap_z_dist)
        second_pair = sorted([("H", y0), ("H", y1)], key=_mean_flap_z_dist)
    else:
        first_pair = sorted([("H", y0), ("H", y1)], key=_mean_flap_z_dist)
        second_pair = sorted([("V", x0), ("V", x1)], key=_mean_flap_z_dist)

    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]
    cur_fe: Set[int] = set()
    cur_state = list(init_state)

    # First two straight edge folds
    for k, par in first_pair:
        new_es = by_line[(k, par)]
        nxt_fe = frozenset(cur_fe | new_es)
        nxt_state = _inherit_intermediate_state(topo, nxt_fe, anchor_tri, aligned_state)
        if nxt_state is None:
            return None
        mv_nxt = extract_mv_assignment(topo, nxt_state, nxt_fe)
        pols = {mv_nxt[e] for e in new_es}
        if len(pols) != 1:
            return None
        val = next(iter(pols)) == "V"
        sgn = -1 if par == (x0 if k == "V" else y0) else +1
        moved = tuple(
            t for t in range(topo.num_tris)
            if nxt_state[t].verts_2x != cur_state[t].verts_2x
            or nxt_state[t].nz != cur_state[t].nz
        )
        if not moved:
            return None
        side_name = _side_word(k, sgn)
        action = "Valley-fold" if val else "Mountain-fold"
        dir_word = "forward" if val else "behind"
        steps.append(
            FoldStep(
                step_index=0,
                kind=k,
                param=par,
                move_sign=sgn,
                valley=val,
                is_subset=_is_actual_subset_fold(cur_state, k, par, sgn, moved),
                moved_tri_ids=moved,
                description=f"{action} {side_name} strip {dir_word} across {_line_label(k, par, sub)}.",
                fold_type="simple",
            )
        )
        states.append(nxt_state)
        cur_fe = set(nxt_fe)
        cur_state = nxt_state

    # Next two opposite sides + their outer 45-deg miter diagonal rays
    for s_idx, (k, par) in enumerate(second_pair):
        is_first_outer = (k == "H" and par == y0) or (k == "V" and par == x0)
        sgn = -1 if is_first_outer else +1
        if k == "H":
            attached_diags = {
                e for e in diag_edges
                if (_edge_mid_2x(topo, e)[1] < 2 * par if is_first_outer else _edge_mid_2x(topo, e)[1] > 2 * par)
            }
        else:
            attached_diags = {
                e for e in diag_edges
                if (_edge_mid_2x(topo, e)[0] < 2 * par if is_first_outer else _edge_mid_2x(topo, e)[0] > 2 * par)
            }
        nxt_fe = frozenset(cur_fe | by_line[(k, par)] | attached_diags)
        if s_idx == 1 and nxt_fe != fe:
            nxt_fe = fe
        nxt_state = (
            list(aligned_state)
            if nxt_fe == fe
            else _inherit_intermediate_state(topo, nxt_fe, anchor_tri, aligned_state)
        )
        if nxt_state is None:
            return None

        mv_nxt = extract_mv_assignment(topo, nxt_state, nxt_fe)
        new_edge_set = nxt_fe - cur_fe
        active_mv = {e: mv_nxt[e] for e in new_edge_set}
        segs = _extract_folded_crease_segments(topo, cur_state, active_mv, sub)
        moved = tuple(
            t for t in range(topo.num_tris)
            if nxt_state[t].verts_2x != cur_state[t].verts_2x
            or nxt_state[t].nz != cur_state[t].nz
        )
        if not moved or not segs:
            return None

        line_pols = {mv_nxt[e] for e in (by_line[(k, par)] & new_edge_set)}
        line_val = (next(iter(line_pols)) == "V") if len(line_pols) == 1 else True
        side_name = _side_word(k, sgn)
        line_s = _line_label(k, par, sub)

        if not attached_diags:
            action = "Valley-fold" if line_val else "Mountain-fold"
            dir_word = "forward" if line_val else "behind"
            fold_t = "simple"
            desc = f"{action} {side_name} strip {dir_word} across {line_s}."
            step_segs: Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...] = ()
        else:
            # Find miter vertex coordinate(s) along (k, par) where attached_diags meet the strip line
            miter_pts_2x: Set[Tuple[int, int]] = set()
            for e in attached_diags:
                t1, t2 = topo.edges[e]
                for vx, vy in set(topo.init_verts_2x[t1]) & set(topo.init_verts_2x[t2]):
                    if (k == "H" and vy == 2 * par) or (k == "V" and vx == 2 * par):
                        miter_pts_2x.add((vx, vy))
            corners_str = " & ".join(_format_pt(px / 2.0, py / 2.0, sub) for px, py in sorted(miter_pts_2x))
            fold_t = "miter_squash"
            main_word = "Valley-fold" if (len(line_pols) == 1 and line_val) else (
                "Mountain-fold" if len(line_pols) == 1 else "Pleat"
            )
            desc = (
                f"{main_word} {side_name} strip along {line_s} while squashing "
                f"45° miter at {corners_str}."
                if corners_str
                else f"{main_word} {side_name} strip along {line_s} with 45° miter squash."
            )
            step_segs = segs

        steps.append(
            FoldStep(
                step_index=0,
                kind=k,
                param=par,
                move_sign=sgn,
                valley=line_val,
                is_subset=_is_actual_subset_fold(cur_state, k, par, sgn, moved),
                moved_tri_ids=moved,
                description=desc,
                fold_type=fold_t,
                tuck_after_z=None,
                compound_params=None,
                crease_segments=step_segs,
            )
        )
        states.append(nxt_state)
        cur_fe = set(nxt_fe)
        cur_state = nxt_state

    return steps, states


def _decompose_blintz_cross(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    if is_cyclic:
        return None
    by_line, vs, hs, diags = _group_creases_by_line(topo, fe)
    if len(diags) not in (2, 4) or len(hs) != 2 or len(vs) != 2:
        return None
    if not all(check_kawasaki(topo, frozenset(by_line[dlk])) for dlk in diags):
        return None

    sub = design.subgrid
    anc_pos4 = topo.init_pos_4x[anchor_tri]
    anc_z = aligned_state[anchor_tri].z

    def _diag_z_dist(lk: Tuple[str, int]) -> Tuple[float, str, int]:
        k, par = lk
        anc_side = 1 if eval_side_4x(k, par, anc_pos4[0], anc_pos4[1]) > 0 else -1
        ts = [
            aligned_state[t].z
            for t in range(topo.num_tris)
            if eval_side_4x(k, par, topo.init_pos_4x[t][0], topo.init_pos_4x[t][1]) * anc_side < 0
        ]
        dist = abs((sum(ts) / len(ts)) - anc_z) if ts else 0.0
        return (dist, k, par)

    ordered_diags = sorted(diags, key=_diag_z_dist)
    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]
    cur_fe: Set[int] = set()
    cur_state = list(init_state)

    for lk in ordered_diags:
        k, par = lk
        nxt_fe = frozenset(cur_fe | by_line[lk])
        nxt_state = _inherit_intermediate_state(topo, nxt_fe, anchor_tri, aligned_state)
        if nxt_state is None:
            return None
        mv_nxt = extract_mv_assignment(topo, nxt_state, nxt_fe)
        pols = {mv_nxt[e] for e in by_line[lk]}
        if len(pols) != 1:
            return None
        val = next(iter(pols)) == "V"
        anc_side = 1 if eval_side_4x(k, par, anc_pos4[0], anc_pos4[1]) > 0 else -1
        sgn = -anc_side
        moved = tuple(
            t for t in range(topo.num_tris)
            if nxt_state[t].verts_2x != cur_state[t].verts_2x
            or nxt_state[t].nz != cur_state[t].nz
        )
        if not moved:
            return None
        action = "Valley-fold" if val else "Mountain-fold"
        dir_word = "forward" if val else "behind"
        steps.append(
            FoldStep(
                step_index=0,
                kind=k,
                param=par,
                move_sign=sgn,
                valley=val,
                is_subset=_is_actual_subset_fold(cur_state, k, par, sgn, moved),
                moved_tri_ids=moved,
                description=f"{action} {_side_word(k, sgn)} corner {dir_word} across {_line_label(k, par, sub)}.",
                fold_type="simple",
            )
        )
        states.append(nxt_state)
        cur_fe = set(nxt_fe)
        cur_state = nxt_state

    # Now attempt sequential box folds on the protruding tips of the Blintz Base `cur_state`
    x0, x1 = vs[0], vs[1]
    y0, y1 = hs[0], hs[1]
    box_lines = [("H", y0, -1), ("H", y1, +1), ("V", x0, -1), ("V", x1, +1)]
    mv_aligned = extract_mv_assignment(topo, aligned_state, fe)

    def _try_box_sequence(start_state: List[TriangleState]) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
        def _box_key(item: Tuple[str, int, int]) -> Tuple[float, str, int]:
            k, par, sgn = item
            zs = [
                aligned_state[t].z
                for t in range(topo.num_tris)
                if eval_side_4x(k, par, start_state[t].pos_4x[0], start_state[t].pos_4x[1]) * sgn > 0
            ]
            return (abs((sum(zs) / len(zs)) - anc_z) if zs else 0.0, k, par)

        ordered_box = sorted(box_lines, key=_box_key)
        if not ordered_box:
            return None
        full_mask = (1 << len(ordered_box)) - 1
        failed_memo: Set[
            Tuple[int, Tuple[Tuple[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]], int, int], ...]]
        ] = set()

        def _search_subset(
            used_mask: int,
            s_now: List[TriangleState],
        ) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
            state_sig = tuple((ts.verts_2x, ts.z, ts.nz) for ts in s_now)
            memo_key = (used_mask, state_sig)
            if memo_key in failed_memo:
                return None

            fe_before = extract_folded_edges(topo, s_now)
            for idx, (k, par, sgn) in enumerate(ordered_box):
                if used_mask & (1 << idx):
                    continue
                moving = tuple(
                    ts.tri_id
                    for ts in s_now
                    if eval_side_4x(k, par, ts.pos_4x[0], ts.pos_4x[1]) * sgn > 0
                )
                if not moving:
                    continue
                mov_set = set(moving)

                # Score Valley vs Mountain using aligned M/V polarities and relative z order
                candidates: List[Tuple[int, int, bool, List[TriangleState]]] = []
                for val in (True, False):
                    cand = apply_fold_to_subset(s_now, moving, k, par, valley=val)
                    if not (
                        check_mesh_isometry(topo, cand)
                        and check_non_crossing(topo, cand)
                        and _in_bounds(cand, topo.grid_w, topo.grid_h)
                    ):
                        continue
                    fe_c = extract_folded_edges(topo, cand)
                    mv_c = extract_mv_assignment(topo, cand, fe_c)
                    new_fe = (fe_c - fe_before) & fe
                    mv_err = sum(1 for e in new_fe if mv_c[e] != mv_aligned[e])
                    stat_by_pos: Dict[Tuple[int, int], List[int]] = defaultdict(list)
                    for o in range(topo.num_tris):
                        if o not in mov_set:
                            op = cand[o].pos_4x
                            if op == aligned_state[o].pos_4x:
                                stat_by_pos[op].append(o)
                    rel_z_err = 0
                    for m in moving:
                        mp = cand[m].pos_4x
                        if mp != aligned_state[m].pos_4x:
                            continue
                        cm_z = cand[m].z
                        am_z = aligned_state[m].z
                        for o in stat_by_pos.get(mp, ()):
                            if (cm_z < cand[o].z) != (am_z < aligned_state[o].z):
                                rel_z_err += 1
                    candidates.append((mv_err, rel_z_err, val, cand))
                if not candidates:
                    continue
                candidates.sort(key=lambda item: (item[0], item[1], not item[2]))

                next_mask = used_mask | (1 << idx)
                for mv_err, _, chosen_val, nxt in candidates:
                    if mv_err > 0:
                        continue
                    if next_mask == full_mask:
                        if any(
                            nxt[t].verts_2x != aligned_state[t].verts_2x or nxt[t].nz != aligned_state[t].nz
                            for t in range(topo.num_tris)
                        ):
                            continue
                        # Never silently re-layer non-moving triangles
                        if not _non_moving_order_matches(topo, s_now, aligned_state, mov_set):
                            continue
                        if _states_match_by_stack(nxt, aligned_state):
                            fold_t = "simple"
                            action = "Valley-fold" if chosen_val else "Mountain-fold"
                            dir_word = "forward" if chosen_val else "behind"
                            desc = f"{action} {_side_word(k, sgn)} tip {dir_word} across {_line_label(k, par, sub)}."
                            segs: Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...] = ()
                            out_state = list(aligned_state)
                        else:
                            mv_now = extract_mv_assignment(topo, s_now, fe_before)
                            active_mv = {
                                e: mv_aligned[e]
                                for e in fe
                                if (e not in fe_before) or (mv_now.get(e) != mv_aligned[e])
                            }
                            segs = _extract_folded_crease_segments(topo, s_now, active_mv, sub)
                            fold_t = "weave_tuck"
                            dir_word = "forward" if chosen_val else "behind"
                            desc = (
                                f"Fold {_side_word(k, sgn)} tip {dir_word} across {_line_label(k, par, sub)} "
                                f"and tuck between front and back layers."
                            )
                            out_state = list(aligned_state)
                        step = FoldStep(
                            step_index=0,
                            kind=k,
                            param=par,
                            move_sign=sgn,
                            valley=chosen_val,
                            is_subset=_is_actual_subset_fold(s_now, k, par, sgn, moving),
                            moved_tri_ids=moving,
                            description=desc,
                            fold_type=fold_t,
                            crease_segments=segs,
                        )
                        return [step], [out_state]

                    tail = _search_subset(next_mask, nxt)
                    if tail is not None:
                        action = "Valley-fold" if chosen_val else "Mountain-fold"
                        dir_word = "forward" if chosen_val else "behind"
                        step = FoldStep(
                            step_index=0,
                            kind=k,
                            param=par,
                            move_sign=sgn,
                            valley=chosen_val,
                            is_subset=_is_actual_subset_fold(s_now, k, par, sgn, moving),
                            moved_tri_ids=moving,
                            description=f"{action} {_side_word(k, sgn)} tip {dir_word} across {_line_label(k, par, sub)}.",
                            fold_type="simple",
                            crease_segments=(),
                        )
                        return [step] + tail[0], [nxt] + tail[1]
            failed_memo.add(memo_key)
            return None

        return _search_subset(0, start_state)

    box_res = _try_box_sequence(cur_state)
    if box_res is not None:
        b_steps, b_states = box_res
        steps.extend(b_steps)
        states.extend(b_states)
        return steps, states

    # Fallback after clean Blintz Base: fold all remaining box creases in a single guided step
    mv_cur = extract_mv_assignment(topo, cur_state, frozenset(cur_fe))
    remaining_edges = {
        e: mv_aligned[e]
        for e in fe
        if (e not in cur_fe) or (mv_cur.get(e) != mv_aligned[e])
    }
    segs_rem = _extract_folded_crease_segments(topo, cur_state, remaining_edges, sub)
    moved_rem = tuple(
        t for t in range(topo.num_tris)
        if aligned_state[t].verts_2x != cur_state[t].verts_2x
        or aligned_state[t].nz != cur_state[t].nz
    )
    if not moved_rem or not segs_rem:
        return None
    steps.append(
        FoldStep(
            step_index=0,
            kind="MULTI",
            param=0,
            move_sign=1,
            valley=True,
            is_subset=False,
            moved_tri_ids=moved_rem,
            description=(
                f"Fold all remaining box corners together along the M/V lines "
                f"to form the {design.target_w}×{design.target_h} "
                f"{'square' if design.target_w == design.target_h else 'rectangle'}."
            ),
            fold_type="cp_collapse",
            compound_params=None,
            crease_segments=segs_rem,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _decompose_hybrid_corner_miter(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    if is_cyclic:
        return None
    by_line, vs, hs, diags = _group_creases_by_line(topo, fe)
    if len(vs) != 2 or len(hs) != 2 or not diags:
        return None
    x0, x1 = vs
    y0, y1 = hs
    if not _anchor_in_rect(topo, anchor_tri, x0, x1, y0, y1):
        return None

    mv_aligned = extract_mv_assignment(topo, aligned_state, fe)
    sub = design.subgrid
    anc_pos4 = topo.init_pos_4x[anchor_tri]
    anc_z = aligned_state[anchor_tri].z

    full_diags: List[Tuple[str, int]] = []
    corner_diags: Dict[Tuple[int, int], Set[int]] = defaultdict(set)
    box_corners = [(bx, by) for bx in (x0, x1) for by in (y0, y1)]
    for lk in diags:
        es = by_line[lk]
        if check_kawasaki(topo, frozenset(es)) and len({mv_aligned[e] for e in es}) == 1:
            full_diags.append(lk)
        else:
            # Group non-full diagonal segments by endpoint connectivity so opposite
            # miter corners sharing the same infinite D1/D2 line stay distinct.
            comp_adj: Dict[int, List[int]] = defaultdict(list)
            vert_to_edges: Dict[Tuple[int, int], List[int]] = defaultdict(list)
            for e in es:
                t1, t2 = topo.edges[e]
                for v2x in set(topo.init_verts_2x[t1]) & set(topo.init_verts_2x[t2]):
                    vert_to_edges[v2x].append(e)
            for elst in vert_to_edges.values():
                for i in range(1, len(elst)):
                    comp_adj[elst[0]].append(elst[i])
                    comp_adj[elst[i]].append(elst[0])
            seen_e: Set[int] = set()
            for e0 in es:
                if e0 in seen_e:
                    continue
                comp_es: Set[int] = {e0}
                q_e = [e0]
                seen_e.add(e0)
                while q_e:
                    ce = q_e.pop()
                    for nb_e in comp_adj[ce]:
                        if nb_e not in seen_e:
                            seen_e.add(nb_e)
                            comp_es.add(nb_e)
                            q_e.append(nb_e)
                comp_verts: Set[Tuple[int, int]] = set()
                for e in comp_es:
                    t1, t2 = topo.edges[e]
                    comp_verts.update(set(topo.init_verts_2x[t1]) & set(topo.init_verts_2x[t2]))
                matched = [(bx, by) for (bx, by) in box_corners if (2 * bx, 2 * by) in comp_verts]
                if len(matched) != 1:
                    return None
                corner_diags[matched[0]].update(comp_es)

    if not full_diags or not corner_diags:
        return None

    def _diag_z_dist(lk: Tuple[str, int]) -> Tuple[float, str, int]:
        k, par = lk
        anc_side = 1 if eval_side_4x(k, par, anc_pos4[0], anc_pos4[1]) > 0 else -1
        ts = [
            aligned_state[t].z
            for t in range(topo.num_tris)
            if eval_side_4x(k, par, topo.init_pos_4x[t][0], topo.init_pos_4x[t][1]) * anc_side < 0
        ]
        dist = abs((sum(ts) / len(ts)) - anc_z) if ts else 0.0
        return (dist, k, par)

    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]
    cur_fe: Set[int] = set()
    cur_state = list(init_state)

    # Fold all uniform full 45-degree corner(s) first so they never complicate the miter strip collapse
    for lk in sorted(full_diags, key=_diag_z_dist):
        k, par = lk
        nxt_fe = frozenset(cur_fe | by_line[lk])
        nxt_state = _inherit_intermediate_state(topo, nxt_fe, anchor_tri, aligned_state)
        if nxt_state is None:
            return None
        target_pols = {mv_aligned[e] for e in by_line[lk]}
        if len(target_pols) != 1:
            return None
        target_pol = next(iter(target_pols))
        val = target_pol == "V"
        anc_side = 1 if eval_side_4x(k, par, anc_pos4[0], anc_pos4[1]) > 0 else -1
        sgn = -anc_side
        moved = tuple(
            t for t in range(topo.num_tris)
            if nxt_state[t].verts_2x != cur_state[t].verts_2x
            or nxt_state[t].nz != cur_state[t].nz
        )
        if not moved:
            return None
        expected = apply_fold_to_subset(cur_state, moved, k, par, valley=val)
        if not (
            check_mesh_isometry(topo, expected)
            and check_non_crossing(topo, expected)
            and _in_bounds(expected, topo.grid_w, topo.grid_h)
        ):
            return None
        mv_exp = extract_mv_assignment(topo, expected, nxt_fe)
        if any(mv_exp.get(e) != target_pol for e in by_line[lk]):
            return None
        action = "Valley-fold" if val else "Mountain-fold"
        dir_word = "forward" if val else "behind"
        steps.append(
            FoldStep(
                step_index=0,
                kind=k,
                param=par,
                move_sign=sgn,
                valley=val,
                is_subset=_is_actual_subset_fold(cur_state, k, par, sgn, moved),
                moved_tri_ids=moved,
                description=f"{action} {_side_word(k, sgn)} corner {dir_word} across {_line_label(k, par, sub)}.",
                fold_type="simple",
            )
        )
        states.append(expected)
        cur_fe = set(nxt_fe)
        cur_state = expected

    first_diag_pol = "V" if steps[0].valley else "M"
    raw_box_lines: List[Tuple[str, int, int]] = [("H", y0, -1), ("H", y1, +1), ("V", x0, -1), ("V", x1, +1)]

    def _box_pols_for(k: str, par: int) -> FrozenSet[str]:
        in_box = [
            e for e in by_line[(k, par)]
            if (
                2 * x0 <= _edge_mid_2x(topo, e)[0] <= 2 * x1
                if k == "H"
                else 2 * y0 <= _edge_mid_2x(topo, e)[1] <= 2 * y1
            )
        ]
        src = in_box if in_box else by_line[(k, par)]
        return frozenset(mv_aligned[e] for e in src)

    def _touches_miter(k: str, par: int) -> bool:
        return any(
            (k == "H" and cy == par) or (k == "V" and cx == par)
            for cx, cy in corner_diags
        )

    line_box_pols: Dict[Tuple[str, int], FrozenSet[str]] = {
        (k, par): _box_pols_for(k, par) for k, par, _ in raw_box_lines
    }
    box_lines = sorted(
        raw_box_lines,
        key=lambda item: (
            0 if line_box_pols[(item[0], item[1])] == frozenset((first_diag_pol,)) else 1,
            not _touches_miter(item[0], item[1]),
            item[0],
            item[1],
        ),
    )

    def _search(
        rem_lines: List[Tuple[str, int, int]],
        s_now: List[TriangleState],
        fe_now: FrozenSet[int],
        done_lines: Set[Tuple[str, int]],
    ) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
        if not rem_lines:
            return ([], []) if _states_equal(s_now, aligned_state) else None
        is_last = len(rem_lines) == 1

        candidates_info: List[Tuple[int, int, Tuple[str, int, int], Set[int], Set[Tuple[int, int]]]] = []
        for idx, (k, par, sgn) in enumerate(rem_lines):
            attached: Set[int] = set()
            miter_pts_2x: Set[Tuple[int, int]] = set()
            for (cx, cy), d_es in corner_diags.items():
                if d_es.issubset(fe_now):
                    continue
                if k == "H" and cy == par and ("V", cx) in done_lines:
                    attached.update(d_es)
                    miter_pts_2x.add((2 * cx, 2 * cy))
                elif k == "V" and cx == par and ("H", cy) in done_lines:
                    attached.update(d_es)
                    miter_pts_2x.add((2 * cx, 2 * cy))
            pol_match = line_box_pols[(k, par)] == frozenset((first_diag_pol,))
            if attached and pol_match:
                prio = 0
            elif attached or pol_match:
                prio = 1
            else:
                prio = 2
            candidates_info.append((prio, idx, (k, par, sgn), attached, miter_pts_2x))

        candidates_info.sort(key=lambda item: (item[0], item[1]))

        for _, idx, (k, par, sgn), attached, miter_pts_2x in candidates_info:
            rest = rem_lines[:idx] + rem_lines[idx + 1:]

            if not attached:
                moving = tuple(
                    ts.tri_id
                    for ts in s_now
                    if eval_side_4x(k, par, ts.pos_4x[0], ts.pos_4x[1]) * sgn > 0
                )
                if not moving:
                    continue
                mov_set = set(moving)
                b_pols = line_box_pols[(k, par)]
                prefer_val = (next(iter(b_pols)) == "V") if len(b_pols) == 1 else True
                for val in (prefer_val, not prefer_val):
                    cand = apply_fold_to_subset(s_now, moving, k, par, valley=val)
                    if not (
                        check_mesh_isometry(topo, cand)
                        and check_non_crossing(topo, cand)
                        and _in_bounds(cand, topo.grid_w, topo.grid_h)
                    ):
                        continue
                    fe_c = extract_folded_edges(topo, cand)
                    if not fe_c.issubset(fe):
                        continue
                    new_es = fe_c - fe_now
                    if not new_es:
                        continue
                    mv_c = extract_mv_assignment(topo, cand, fe_c)
                    if any(mv_c[e] != mv_aligned[e] for e in new_es):
                        continue

                    side_name = _side_word(k, sgn)
                    line_s = _line_label(k, par, sub)
                    if is_last:
                        if fe_c != fe:
                            continue
                        if any(
                            cand[t].verts_2x != aligned_state[t].verts_2x
                            or cand[t].nz != aligned_state[t].nz
                            for t in range(topo.num_tris)
                        ):
                            continue
                        if not _non_moving_order_matches(topo, s_now, aligned_state, mov_set):
                            continue
                        if _states_match_by_stack(cand, aligned_state):
                            action = "Valley-fold" if val else "Mountain-fold"
                            dir_word = "forward" if val else "behind"
                            step_last = FoldStep(
                                step_index=0,
                                kind=k,
                                param=par,
                                move_sign=sgn,
                                valley=val,
                                is_subset=_is_actual_subset_fold(s_now, k, par, sgn, moving),
                                moved_tri_ids=moving,
                                description=f"{action} {side_name} strip {dir_word} across {line_s}.",
                                fold_type="simple",
                            )
                            return [step_last], [list(aligned_state)]
                        mv_now = extract_mv_assignment(topo, s_now, fe_now)
                        active_mv = {
                            e: mv_aligned[e]
                            for e in fe
                            if (e not in fe_now) or (mv_now.get(e) != mv_aligned[e])
                        }
                        segs = _extract_folded_crease_segments(topo, s_now, active_mv, sub)
                        if not segs:
                            continue
                        dir_word = "forward" if val else "behind"
                        step_last = FoldStep(
                            step_index=0,
                            kind=k,
                            param=par,
                            move_sign=sgn,
                            valley=val,
                            is_subset=_is_actual_subset_fold(s_now, k, par, sgn, moving),
                            moved_tri_ids=moving,
                            description=(
                                f"Fold {side_name} strip {dir_word} across {line_s} "
                                f"and tuck between front and back layers."
                            ),
                            fold_type="weave_tuck",
                            crease_segments=segs,
                        )
                        return [step_last], [list(aligned_state)]

                    tail = _search(rest, cand, fe_c, done_lines | {(k, par)})
                    if tail is not None:
                        action = "Valley-fold" if val else "Mountain-fold"
                        dir_word = "forward" if val else "behind"
                        step_mid = FoldStep(
                            step_index=0,
                            kind=k,
                            param=par,
                            move_sign=sgn,
                            valley=val,
                            is_subset=_is_actual_subset_fold(s_now, k, par, sgn, moving),
                            moved_tri_ids=moving,
                            description=f"{action} {side_name} strip {dir_word} across {line_s}.",
                            fold_type="simple",
                        )
                        return [step_mid] + tail[0], [cand] + tail[1]
            else:
                extra_on_line = {
                    e
                    for e in (fe - fe_now)
                    if all(
                        eval_side_4x(k, par, 2 * vx, 2 * vy) == 0
                        for vx, vy in (
                            set(s_now[topo.edges[e][0]].verts_2x)
                            & set(s_now[topo.edges[e][1]].verts_2x)
                        )
                    )
                }
                nxt_fe = (
                    fe
                    if is_last
                    else frozenset(fe_now | by_line[(k, par)] | attached | extra_on_line)
                )
                nxt_state = (
                    list(aligned_state)
                    if is_last
                    else _inherit_intermediate_state(topo, nxt_fe, anchor_tri, aligned_state)
                )
                if nxt_state is None:
                    continue
                if extract_folded_edges(topo, nxt_state) != nxt_fe:
                    continue
                new_es = nxt_fe - fe_now
                if not new_es:
                    continue
                mv_nxt = extract_mv_assignment(topo, nxt_state, nxt_fe)
                if any(mv_nxt[e] != mv_aligned[e] for e in new_es):
                    continue
                moved = tuple(
                    t for t in range(topo.num_tris)
                    if nxt_state[t].verts_2x != s_now[t].verts_2x
                    or nxt_state[t].nz != s_now[t].nz
                )
                if not moved or not _non_moving_order_matches(topo, s_now, nxt_state, set(moved)):
                    continue
                segs = _extract_folded_crease_segments(
                    topo, s_now, {e: mv_nxt[e] for e in new_es}, sub
                )
                if not segs:
                    continue

                line_new_es = by_line[(k, par)] & new_es
                if k == "H":
                    main_es = [
                        e for e in line_new_es
                        if 2 * x0 <= _edge_mid_2x(topo, e)[0] <= 2 * x1
                    ]
                else:
                    main_es = [
                        e for e in line_new_es
                        if 2 * y0 <= _edge_mid_2x(topo, e)[1] <= 2 * y1
                    ]
                if not main_es:
                    main_es = list(line_new_es)
                line_pols = {mv_nxt[e] for e in main_es}
                if len(line_pols) == 1:
                    line_val = next(iter(line_pols)) == "V"
                    main_word = "Valley-fold" if line_val else "Mountain-fold"
                else:
                    line_val = True
                    main_word = "Pleat"

                side_name = _side_word(k, sgn)
                line_s = _line_label(k, par, sub)
                corners_str = " & ".join(
                    _format_pt(px / 2.0, py / 2.0, sub) for px, py in sorted(miter_pts_2x)
                )
                desc = (
                    f"{main_word} {side_name} strip along {line_s} while squashing "
                    f"45° miter at {corners_str}."
                    if corners_str
                    else f"{main_word} {side_name} strip along {line_s} with 45° miter squash."
                )
                step_m = FoldStep(
                    step_index=0,
                    kind=k,
                    param=par,
                    move_sign=sgn,
                    valley=line_val,
                    is_subset=_is_actual_subset_fold(s_now, k, par, sgn, moved),
                    moved_tri_ids=moved,
                    description=desc,
                    fold_type="miter_squash",
                    tuck_after_z=None,
                    compound_params=None,
                    crease_segments=segs,
                )
                tail = _search(rest, nxt_state, nxt_fe, done_lines | {(k, par)})
                if tail is not None:
                    return [step_m] + tail[0], [nxt_state] + tail[1]
        return None

    box_res = _search(box_lines, cur_state, frozenset(cur_fe), set())
    if box_res is None:
        return None
    steps.extend(box_res[0])
    states.extend(box_res[1])
    return steps, states


def _decompose_phased_precrease(
    topo: SheetTopology,
    design: PuzzleDesign,
    orig_step: FoldStep,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Tuple[List[FoldStep], List[List[TriangleState]]]:
    segs = orig_step.crease_segments
    orth_segs = tuple(s for s in segs if abs(s[0][0] - s[1][0]) < 1e-6 or abs(s[0][1] - s[1][1]) < 1e-6)
    diag_segs = tuple(s for s in segs if s not in orth_segs)

    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]

    if orth_segs and diag_segs:
        steps.append(
            FoldStep(
                step_index=0,
                kind="MULTI",
                param=0,
                move_sign=1,
                valley=True,
                is_subset=False,
                moved_tri_ids=(),
                description="Pre-crease and unfold the horizontal & vertical lines (red = mountain, blue = valley).",
                fold_type="precrease",
                crease_segments=orth_segs,
            )
        )
        states.append(list(init_state))
        steps.append(
            FoldStep(
                step_index=0,
                kind="MULTI",
                param=0,
                move_sign=1,
                valley=True,
                is_subset=False,
                moved_tri_ids=(),
                description="Pre-crease and unfold the 45° diagonal miter lines connecting the vertices.",
                fold_type="precrease",
                crease_segments=diag_segs,
            )
        )
        states.append(list(init_state))
    elif segs:
        steps.append(
            FoldStep(
                step_index=0,
                kind="MULTI",
                param=0,
                move_sign=1,
                valley=True,
                is_subset=False,
                moved_tri_ids=(),
                description="Pre-crease and unfold all marked crease lines (red = mountain, blue = valley).",
                fold_type="precrease",
                crease_segments=segs,
            )
        )
        states.append(list(init_state))

    moved_all = tuple(
        t for t in range(topo.num_tris)
        if aligned_state[t].verts_2x != init_state[t].verts_2x
        or aligned_state[t].nz != init_state[t].nz
        or aligned_state[t].z != init_state[t].z
    )
    if not moved_all:
        moved_all = tuple(range(topo.num_tris))

    steps.append(
        FoldStep(
            step_index=0,
            kind="MULTI",
            param=0,
            move_sign=1,
            valley=True,
            is_subset=False,
            moved_tri_ids=moved_all,
            description=(
                f"Pinch the pre-creased vertices along the M/V pattern and collapse flat into "
                f"the {design.target_w}×{design.target_h} "
                f"{'square' if design.target_w == design.target_h else 'rectangle'}."
            ),
            fold_type="cp_collapse",
            compound_params=orig_step.compound_params,
            crease_segments=segs,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _decompose_sequential_cp_prefix(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
    orig_compound_params: Optional[Dict[str, object]] = None,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Peel clean full-span orthogonal/diagonal folds with zero M/V reversals on subgrid=1 CPs."""
    if is_cyclic or design.subgrid != 1:
        return None

    mv_aligned = extract_mv_assignment(topo, aligned_state, fe)

    def _rem_moving(st: Sequence[TriangleState]) -> Set[int]:
        return {
            t
            for t in range(topo.num_tris)
            if st[t].verts_2x != aligned_state[t].verts_2x or st[t].nz != aligned_state[t].nz
        }

    cur_state: List[TriangleState] = list(init_state)
    cur_fe: FrozenSet[int] = frozenset()
    rem_init = _rem_moving(init_state)
    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]

    nw = topo.grid_w
    nh = topo.grid_h
    for _ in range(3):
        rem_cur = _rem_moving(cur_state)
        edges_on_line: Dict[Tuple[str, int], Set[int]] = defaultdict(set)
        for e in range(len(topo.edges)):
            t1, t2 = topo.edges[e]
            v1 = cur_state[t1].verts_2x
            v2 = cur_state[t2].verts_2x
            sh0: Optional[Tuple[int, int]] = None
            sh1: Optional[Tuple[int, int]] = None
            cnt_sh = 0
            for pt in v1:
                if pt == v2[0] or pt == v2[1] or pt == v2[2]:
                    if cnt_sh == 0:
                        sh0 = pt
                    elif cnt_sh == 1 and pt != sh0:
                        sh1 = pt
                    cnt_sh += 1
            if cnt_sh == 2 and sh0 is not None and sh1 is not None:
                x1, y1 = sh0
                x2, y2 = sh1
                if x1 == x2 and x1 % 2 == 0:
                    edges_on_line[("V", x1 // 2)].add(e)
                elif y1 == y2 and y1 % 2 == 0:
                    edges_on_line[("H", y1 // 2)].add(e)
                elif x1 - y1 == x2 - y2 and (x1 - y1) % 2 == 0:
                    edges_on_line[("D1", (x1 - y1) // 2)].add(e)
                elif x1 + y1 == x2 + y2 and (x1 + y1) % 2 == 0:
                    edges_on_line[("D2", (x1 + y1) // 2)].add(e)

        best: Optional[
            Tuple[Tuple[int, int, int, int], str, int, int, bool, Tuple[int, ...], List[TriangleState], FrozenSet[int]]
        ] = None
        for k in ("V", "H", "D1", "D2"):
            prange = (
                range(1, nw)
                if k == "V"
                else (
                    range(1, nh)
                    if k == "H"
                    else (range(-(nh - 1), nw) if k == "D1" else range(1, nw + nh))
                )
            )
            for p in prange:
                on_line = edges_on_line.get((k, p))
                if not on_line or not (on_line <= fe) or not (on_line - cur_fe):
                    continue
                anc_s = eval_side_4x(k, p, cur_state[anchor_tri].pos_4x[0], cur_state[anchor_tri].pos_4x[1])
                if anc_s == 0:
                    continue
                sgn = -1 if anc_s > 0 else 1
                mov = tuple(
                    ts.tri_id
                    for ts in cur_state
                    if eval_side_4x(k, p, ts.pos_4x[0], ts.pos_4x[1]) * sgn > 0
                )
                if not mov or len(mov) > (3 * topo.num_tris) // 8:
                    continue
                for val in (True, False):
                    nxt = apply_fold_to_subset(cur_state, mov, k, p, val)
                    if not (
                        _in_bounds(nxt, nw, nh)
                        and check_mesh_isometry(topo, nxt)
                        and check_non_crossing(topo, nxt)
                    ):
                        continue
                    fe_nxt = extract_folded_edges(topo, nxt)
                    if not (fe_nxt <= fe) or len(fe_nxt) <= len(cur_fe):
                        continue
                    new_edges = fe_nxt - cur_fe
                    mv_nxt = extract_mv_assignment(topo, nxt, fe_nxt)
                    if any(mv_nxt[e] != mv_aligned[e] for e in new_edges):
                        continue
                    rem_nxt = _rem_moving(nxt)
                    if len(rem_nxt) >= len(rem_cur) or not _non_moving_order_matches(topo, nxt, aligned_state, rem_nxt):
                        continue
                    score_key = (
                        1 if k in ("V", "H") else 0,
                        len(rem_cur) - len(rem_nxt),
                        1 if k == "V" else 0,
                        -p,
                    )
                    if best is None or score_key > best[0]:
                        best = (score_key, k, p, sgn, val, mov, nxt, fe_nxt)
        if best is None:
            break
        _, k_b, p_b, sgn_b, val_b, mov_b, nxt_b, fe_b = best
        action = "Valley-fold" if val_b else "Mountain-fold"
        dir_word = "forward" if val_b else "behind"
        shape_word = "strip" if k_b in ("V", "H") else "corner"
        steps.append(
            FoldStep(
                step_index=0,
                kind=k_b,
                param=p_b,
                move_sign=sgn_b,
                valley=val_b,
                is_subset=False,
                moved_tri_ids=mov_b,
                description=f"{action} {_side_word(k_b, sgn_b)} {shape_word} {dir_word} across {_line_label(k_b, p_b, 1)}.",
                fold_type="simple",
            )
        )
        states.append(list(nxt_b))
        cur_state = nxt_b
        cur_fe = fe_b

    rem_after = _rem_moving(cur_state)
    if not steps or (len(rem_init) - len(rem_after)) < _MIN_CP_PREFIX_MOVED_TRIS:
        return None
    if cur_fe == fe and _states_match_by_stack(cur_state, aligned_state):
        states[-1] = list(aligned_state)
        return steps, states

    mv_cur = extract_mv_assignment(topo, cur_state, cur_fe)
    active_mv = {
        e: mv_aligned[e]
        for e in fe
        if (e not in cur_fe) or (mv_cur.get(e) != mv_aligned[e])
    }
    segs = _extract_folded_crease_segments(topo, cur_state, active_mv, 1)
    if not segs:
        return None
    rem_mov = tuple(sorted(rem_after)) if rem_after else tuple(range(topo.num_tris))
    steps.append(
        FoldStep(
            step_index=0,
            kind="MULTI",
            param=0,
            move_sign=1,
            valley=True,
            is_subset=False,
            moved_tri_ids=rem_mov,
            description=(
                f"Collapse the remaining pre-creased flaps flat into the "
                f"{design.target_w}×{design.target_h} "
                f"{'square' if design.target_w == design.target_h else 'rectangle'}."
            ),
            fold_type="cp_collapse",
            compound_params=orig_compound_params,
            crease_segments=segs,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _decompose_cp_step(
    topo: SheetTopology,
    design: PuzzleDesign,
    orig_step: FoldStep,
    init_state: Sequence[TriangleState],
    final_state: Sequence[TriangleState],
) -> Tuple[List[FoldStep], List[List[TriangleState]]]:
    cp = orig_step.compound_params or {}
    fe = frozenset(int(e) for e in cp.get("folded_edges", ()))  # type: ignore[union-attr]
    is_cyclic = bool(cp.get("is_cyclic", False))

    if not fe:
        aligned_fallback = list(final_state)
        steps, states = _decompose_phased_precrease(topo, design, orig_step, aligned_fallback, init_state)
        return steps, states

    _, ftris, _ = _condense_rigid_faces(topo, fe, [ts.nz for ts in final_state])
    anchor_tri = max(ftris, key=len)[0]
    aligned_res = _rigid_align_to_anchor(topo, final_state, anchor_tri)
    if aligned_res is None:
        aligned_state = list(final_state)
        flipped_180, rot_k = False, 0
    else:
        aligned_state, flipped_180, rot_k = aligned_res

    chosen: Optional[Tuple[List[FoldStep], List[List[TriangleState]]]] = None
    for decomposer in (
        _decompose_cyclic_pinwheel,
        _decompose_miter_windmill,
        _decompose_blintz_cross,
        _decompose_hybrid_corner_miter,
        lambda t, d, f, c, a, al, i: _decompose_sequential_cp_prefix(
            t, d, f, c, a, al, i, orig_step.compound_params
        ),
    ):
        cand = decomposer(topo, design, fe, is_cyclic, anchor_tri, aligned_state, init_state)
        if cand is not None:
            c_steps, c_states = cand
            # Validate all intermediate states immediately
            if (
                len(c_states) == len(c_steps) + 1
                and _states_equal(c_states[0], init_state)
                and _states_equal(c_states[-1], aligned_state)
                and all(
                    check_mesh_isometry(topo, st)
                    and check_non_crossing(topo, st)
                    and _in_bounds(st, topo.grid_w, topo.grid_h)
                    for st in c_states
                )
            ):
                chosen = cand
                break

    if chosen is None:
        chosen = _decompose_phased_precrease(topo, design, orig_step, aligned_state, init_state)

    steps, states = chosen
    if not _states_equal(states[-1], final_state):
        steps.append(
            _make_turn_over_step(
                design.target_w, topo.num_tris, flipped_180, rot_k, target_h=design.target_h
            )
        )
        states.append(list(final_state))

    return steps, states


def verify_sequential_guide(design: PuzzleDesign, guide: SequentialGuide) -> bool:
    """Independently verify that every intermediate state of `guide` is valid and non-crossing."""
    if not guide.steps or len(guide.states_by_step) != len(guide.steps) + 1:
        return False
    if not _states_equal(guide.states_by_step[0], design.states_by_step[0]):
        return False
    if not _states_equal(guide.states_by_step[-1], design.states_by_step[-1]):
        return False

    topo = get_topology(design.sim_grid_w, design.sim_grid_h)
    for st in guide.states_by_step:
        if len(st) != topo.num_tris:
            return False
        if not (
            check_mesh_isometry(topo, st)
            and check_non_crossing(topo, st)
            and _in_bounds(st, design.sim_grid_w, design.sim_grid_h)
        ):
            return False

    for idx, step in enumerate(guide.steps, 1):
        if step.step_index != idx:
            return False
        prev_st = guide.states_by_step[idx - 1]
        next_st = guide.states_by_step[idx]
        if step.fold_type == "precrease":
            if not _states_equal(prev_st, next_st):
                return False
        elif step.fold_type in ("turn_over", "rotate"):
            fe_prev = extract_folded_edges(topo, prev_st)
            fe_next = extract_folded_edges(topo, next_st)
            if fe_prev != fe_next:
                return False
            if not _is_rigid_d4_isometry(
                prev_st, next_st, expect_flipped=(step.fold_type == "turn_over")
            ):
                return False
        elif step.fold_type in ("simple", "flap") and step.kind in ("V", "H", "D1", "D2"):
            if not step.moved_tri_ids:
                return False
            expected = apply_fold_to_subset(
                prev_st,
                step.moved_tri_ids,
                step.kind,
                step.param,
                step.valley,
                fold_type=step.fold_type,
                tuck_after_z=step.tuck_after_z,
            )
            if not _states_match_by_stack(expected, next_st):
                return False
        elif step.fold_type in ("weave_tuck", "pocket_tuck") and step.kind in ("V", "H", "D1", "D2"):
            if not step.moved_tri_ids:
                return False
            mov_set = set(step.moved_tri_ids)
            expected = apply_fold_to_subset(
                prev_st,
                step.moved_tri_ids,
                step.kind,
                step.param,
                step.valley,
            )
            for t in range(topo.num_tris):
                if (
                    next_st[t].verts_2x != expected[t].verts_2x
                    or next_st[t].pos_4x != expected[t].pos_4x
                    or next_st[t].nz != expected[t].nz
                ):
                    return False
            # Non-moving triangles must preserve their relative stack order
            non_mov_prev: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
            non_mov_next: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
            for t in range(topo.num_tris):
                if t not in mov_set:
                    non_mov_prev[prev_st[t].pos_4x].append((prev_st[t].z, t))
                    non_mov_next[next_st[t].pos_4x].append((next_st[t].z, t))
            for pos, stk_p in non_mov_prev.items():
                stk_n = non_mov_next.get(pos)
                if stk_n is None or len(stk_p) != len(stk_n):
                    return False
                stk_p.sort()
                stk_n.sort()
                if [tid for _, tid in stk_p] != [tid for _, tid in stk_n]:
                    return False

    return True


def build_sequential_folding_guide(design: PuzzleDesign) -> SequentialGuide:
    """Build a verified step-by-step folding guide from any `PuzzleDesign`."""
    topo = get_topology(design.sim_grid_w, design.sim_grid_h)
    guide_steps: List[FoldStep] = []
    guide_states: List[List[TriangleState]] = [list(design.states_by_step[0])]
    expanded = False

    for idx, orig_step in enumerate(design.steps):
        st_before = design.states_by_step[idx]
        st_after = design.states_by_step[idx + 1]

        if orig_step.fold_type == "cp_collapse":
            expanded = True
            cp_steps, cp_states = _decompose_cp_step(topo, design, orig_step, st_before, st_after)
            guide_steps.extend(cp_steps)
            guide_states.extend(cp_states[1:])
        elif orig_step.fold_type in ("twist", "waterbomb") and orig_step.crease_segments:
            expanded = True
            if orig_step.fold_type == "twist":
                pre_desc = "Pre-crease and unfold the 4 diagonal miter pleats & center square (red = M, blue = V)."
                act_desc = "Pinch all 4 pre-creased pleats inward while rotating center square 90° until flat."
            else:
                pre_desc = "Pre-crease and unfold the crossing diagonal and orthogonal lines (red = M, blue = V)."
                act_desc = orig_step.description
            guide_steps.append(
                FoldStep(
                    step_index=0,
                    kind="MULTI",
                    param=0,
                    move_sign=1,
                    valley=True,
                    is_subset=False,
                    moved_tri_ids=(),
                    description=pre_desc,
                    fold_type="precrease",
                    crease_segments=orig_step.crease_segments,
                )
            )
            guide_states.append(list(st_before))
            guide_steps.append(replace(orig_step, step_index=0, description=act_desc))
            guide_states.append(list(st_after))
        else:
            guide_steps.append(replace(orig_step, step_index=0))
            guide_states.append(list(st_after))

    guide_steps = [replace(step, step_index=s_idx) for s_idx, step in enumerate(guide_steps, 1)]

    guide = SequentialGuide(steps=guide_steps, states_by_step=guide_states, is_expanded=expanded)
    if verify_sequential_guide(design, guide):
        return guide

    # Ultimate safe fallback: phased pre-crease directly from canonical steps
    if len(design.steps) == 1 and design.steps[0].fold_type == "cp_collapse":
        fb_steps, fb_states = _decompose_phased_precrease(
            topo,
            design,
            design.steps[0],
            design.states_by_step[-1],
            design.states_by_step[0],
        )
        fb_steps = [replace(step, step_index=s_idx) for s_idx, step in enumerate(fb_steps, 1)]
        fb_guide = SequentialGuide(steps=fb_steps, states_by_step=fb_states, is_expanded=True)
        if verify_sequential_guide(design, fb_guide):
            return fb_guide

    return SequentialGuide(
        steps=list(design.steps),
        states_by_step=[list(st) for st in design.states_by_step],
        is_expanded=False,
    )


def _merge_collinear_segments_2x(
    raw_segs_2x: Iterable[Tuple[Tuple[int, int], Tuple[int, int]]],
    subgrid: int = 1,
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Merge contiguous or overlapping collinear 2x segments and convert to visual grid coordinates."""
    merged = _merge_collinear_2x_core(
        ((pa, pb, None) for pa, pb in raw_segs_2x),
        subgrid=subgrid,
        round_digits=6,
    )
    return [(a, b) for a, b, _ in merged]


def extract_hidden_layer_edges(
    topo: SheetTopology,
    state: Sequence[TriangleState],
    subgrid: int = 1,
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Return X-ray segments for occluded flap boundaries, folded creases, and layer edges.

    Edges coinciding with visible topmost boundary/fold segments are excluded so X-ray
    lines highlight only geometry concealed beneath upper layers.
    """
    stacks: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in state:
        stacks[ts.pos_4x].append(ts)

    is_top: Set[int] = {max(stk, key=lambda t: t.z).tri_id for stk in stacks.values()}
    if len(is_top) == len(state):
        return []

    internal_pairs: List[Set[Tuple[int, int]]] = [set() for _ in range(topo.num_tris)]
    for eid, (t1, t2) in enumerate(topo.edges):
        ia1, ib1 = topo.edge_v_idx_t1[eid]
        ia2, ib2 = topo.edge_v_idx_t2[eid]
        internal_pairs[t1].add((ia1, ib1) if ia1 <= ib1 else (ib1, ia1))
        internal_pairs[t2].add((ia2, ib2) if ia2 <= ib2 else (ib2, ia2))

    folded_edges = extract_folded_edges(topo, state)
    visible_edges_2x: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()
    hidden_edges_2x: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()

    # Outer sheet boundary edges
    for tid in range(topo.num_tris):
        verts = state[tid].verts_2x
        int_set = internal_pairs[tid]
        for ia, ib in ((0, 1), (0, 2), (1, 2)):
            if (ia, ib) in int_set:
                continue
            pa, pb = verts[ia], verts[ib]
            if pa == pb:
                continue
            seg = (pa, pb) if pa <= pb else (pb, pa)
            if tid in is_top:
                visible_edges_2x.add(seg)
            else:
                hidden_edges_2x.add(seg)

    # Internal folded creases & layer-jump hinges
    for eid, (t1, t2) in enumerate(topo.edges):
        if (eid not in folded_edges) and (state[t1].z == state[t2].z):
            continue
        ia1, ib1 = topo.edge_v_idx_t1[eid]
        pa, pb = state[t1].verts_2x[ia1], state[t1].verts_2x[ib1]
        if pa == pb:
            continue
        seg = (pa, pb) if pa <= pb else (pb, pa)
        if (t1 in is_top) or (t2 in is_top):
            visible_edges_2x.add(seg)
        else:
            hidden_edges_2x.add(seg)

    hidden_edges_2x -= visible_edges_2x
    if not hidden_edges_2x:
        return []
    return _merge_collinear_segments_2x(hidden_edges_2x, subgrid=subgrid)


def extract_pocket_insertion_overlay(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    next_state: Sequence[TriangleState],
    moving_ids: Sequence[int],
    fold_type: str,
    subgrid: int = 1,
) -> Dict[str, Any]:
    """Compute X-ray pocket insertion geometry (`slots`, `boundary_edges`, `buried_creases`).

    Detects quarter-slots in `next_state` where `moving_ids` end tucked between or beneath
    stationary layers during `weave_tuck`, `pocket_tuck`, `inside_reverse`, or `sink` steps.
    """
    empty: Dict[str, Any] = {"slots": [], "boundary_edges": [], "buried_creases": []}
    if fold_type not in ("weave_tuck", "pocket_tuck", "inside_reverse", "sink") or not moving_ids:
        return empty
    _ = prev_state

    by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in next_state:
        by_pos[ts.pos_4x].append(ts)

    mov_set = set(moving_ids)
    pocket_pos_to_tri: Dict[Tuple[int, int], TriangleState] = {}
    pocket_tri_ids: Set[int] = set()

    for pos_4x, stk in by_pos.items():
        mov_tris = [ts for ts in stk if ts.tri_id in mov_set]
        stat_zs = [ts.z for ts in stk if ts.tri_id not in mov_set]
        if not mov_tris or not stat_zs:
            continue
        mov_zs = [ts.z for ts in mov_tris]
        sandwiched = min(stat_zs) < min(mov_zs) and max(stat_zs) > max(mov_zs)
        tucked_under = fold_type in ("inside_reverse", "sink") and max(mov_zs) < max(stat_zs)
        if sandwiched or tucked_under:
            pocket_pos_to_tri[pos_4x] = mov_tris[0]
            for ts in mov_tris:
                pocket_tri_ids.add(ts.tri_id)

    if not pocket_pos_to_tri:
        return empty

    scale = float(2 * max(1, subgrid))
    slots: List[List[List[float]]] = [
        [[round(vx / scale, 6), round(vy / scale, 6)] for vx, vy in ts.verts_2x]
        for _, ts in sorted(pocket_pos_to_tri.items())
    ]

    edge_counts: Dict[Tuple[Tuple[int, int], Tuple[int, int]], int] = defaultdict(int)
    for ts in pocket_pos_to_tri.values():
        v = ts.verts_2x
        for ia, ib in ((0, 1), (1, 2), (2, 0)):
            pa, pb = v[ia], v[ib]
            seg = (pa, pb) if pa <= pb else (pb, pa)
            edge_counts[seg] += 1

    boundary_raw_2x: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = {
        seg for seg, cnt in edge_counts.items() if cnt == 1
    }

    buried_raw_2x: Set[Tuple[Tuple[int, int], Tuple[int, int]]] = set()
    folded_nxt = extract_folded_edges(topo, next_state)
    for eid in folded_nxt:
        t1, t2 = topo.edges[eid]
        if (t1 in pocket_tri_ids or t2 in pocket_tri_ids) and (t1 in mov_set and t2 in mov_set):
            ia, ib = topo.edge_v_idx_t1[eid]
            pa, pb = next_state[t1].verts_2x[ia], next_state[t1].verts_2x[ib]
            if pa != pb:
                seg = (pa, pb) if pa <= pb else (pb, pa)
                if seg not in boundary_raw_2x:
                    buried_raw_2x.add(seg)

    boundary_edges = [
        [list(a), list(b)] for a, b in _merge_collinear_segments_2x(boundary_raw_2x, subgrid=subgrid)
    ]
    buried_creases = [
        [list(a), list(b)] for a, b in _merge_collinear_segments_2x(buried_raw_2x, subgrid=subgrid)
    ]
    return {
        "slots": slots,
        "boundary_edges": boundary_edges,
        "buried_creases": buried_creases,
    }
