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
    occupied_virtual_tris,
)
from .engine import (
    FoldStep,
    PuzzleDesign,
    SheetTopology,
    TriangleState,
    _in_bounds,
    _compute_subset_flap_candidates_for_valleys,
    apply_fold_to_subset,
    check_mesh_isometry,
    check_non_crossing,
    eval_side_4x,
    find_valid_tuck_and_reverse_levels,
    get_topology,
    reflect_2x,
    verify_inside_reverse,
    verify_pocket_tuck,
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


def _states_equal_up_to_translation(a: Sequence[TriangleState], b: Sequence[TriangleState]) -> bool:
    """Return True if `a` and `b` are identical up to a pure 2D grid translation (same z, nz, orientation)."""
    if len(a) != len(b):
        return False
    if not a:
        return True
    dx = b[0].verts_2x[0][0] - a[0].verts_2x[0][0]
    dy = b[0].verts_2x[0][1] - a[0].verts_2x[0][1]
    if dx == 0 and dy == 0:
        return _states_equal(a, b)
    return all(
        ta.z == tb.z
        and ta.nz == tb.nz
        and (ta.pos_4x[0] + 2 * dx, ta.pos_4x[1] + 2 * dy) == tb.pos_4x
        and all(
            (va[0] + dx, va[1] + dy) == vb
            for va, vb in zip(ta.verts_2x, tb.verts_2x)
        )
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


def _state_visual_dims(state: Sequence[TriangleState], subgrid: int) -> Tuple[int, int]:
    xs = [x for ts in state for x, _ in ts.verts_2x]
    ys = [y for ts in state for _, y in ts.verts_2x]
    div = 2 * max(1, subgrid)
    return max(1, (max(xs) - min(xs)) // div), max(1, (max(ys) - min(ys)) // div)


def _rigid_align_to_anchor(
    topo: SheetTopology,
    final_state: Sequence[TriangleState],
    anchor_tri: int,
    ref_state: Optional[Sequence[TriangleState]] = None,
) -> Optional[Tuple[List[TriangleState], bool, int]]:
    """Transform `final_state` by a rigid 3D isometry so `anchor_tri` matches `ref_state` (or unfolded sheet)."""
    st = list(final_state)
    uv = ref_state[anchor_tri].verts_2x if ref_state is not None else topo.init_verts_2x[anchor_tri]
    ref_nz = ref_state[anchor_tri].nz if ref_state is not None else 1
    flipped_180 = False
    if st[anchor_tri].nz != ref_nz:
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

    if aligned[anchor_tri].verts_2x != uv or aligned[anchor_tri].nz != ref_nz:
        return None
    if not (
        _is_rigid_d4_isometry(aligned, final_state, expect_flipped=flipped_180)
        and check_mesh_isometry(topo, aligned)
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
    *, split_overlaps: bool = False,
) -> Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]:
    """Merge collinear segments in the folded sheet.

    With split_overlaps, double the lattice resolution so coincident mountain
    and valley marks each occupy half the edge without changing its length.
    """
    if not edge_mv:
        return ()
    raw_items: List[Tuple[Tuple[int, int], Tuple[int, int], Optional[str]]] = []
    for eid, pol in edge_mv.items():
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = state_before[t1].verts_2x[ia]
        pb = state_before[t1].verts_2x[ib]
        raw_items.append((pa, pb, pol))
    if split_overlaps:
        # Folded unit edges on this lattice either coincide or meet at a
        # point. Give each polarity half the ink on coincident edges.
        marks = defaultdict(set)
        for a, b, pol in raw_items:
            marks[min(a, b), max(a, b)].add(pol)
        raw_items = []
        subgrid *= 2
        for (a, b), polarities in marks.items():
            start, end = (2 * a[0], 2 * a[1]), (2 * b[0], 2 * b[1])
            if len(polarities) == 2:
                mid = (a[0] + b[0], a[1] + b[1])
                first, second = sorted(polarities)
                raw_items.extend([(start, mid, first), (mid, end, second)])
            else:
                raw_items.append((start, end, next(iter(polarities))))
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


def _line_key_from_pts_2x(
    a: Tuple[int, int], b: Tuple[int, int]
) -> Tuple[str, int]:
    """Classify an axis-aligned or diagonal mesh edge in simulation units."""
    x, y = a
    u, v = b
    if x == u:
        return "V", x // 2
    if y == v:
        return "H", y // 2
    if x - y == u - v:
        return "D1", (x - y) // 2
    return "D2", (x + y) // 2


def _edge_line_key(topo: SheetTopology, eid: int) -> Tuple[str, int]:
    tri, _ = topo.edges[eid]
    i, j = topo.edge_v_idx_t1[eid]
    verts = topo.init_verts_2x[tri]
    return _line_key_from_pts_2x(verts[i], verts[j])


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


def _blintz_tip_step(
    topo: SheetTopology,
    before: Sequence[TriangleState],
    after: Sequence[TriangleState],
    ids: tuple[int, ...],
    kind: str,
    par: int,
    sign: int,
    sub: int,
) -> FoldStep | None:
    """Find a replay of the tip with exactly the requested landing order."""
    side = _side_word(kind, sign)
    line = _line_label(kind, par, sub)
    for valley in (True, False):
        if _states_match_by_stack(apply_fold_to_subset(before, ids, kind, par, valley), after):
            direction = "forward" if valley else "behind"
            return FoldStep(0, kind, par, sign, valley, False, ids, f"Fold the {side} tip {direction} across {line}.")

    # A reverse preserves the two layers' order. An ordinary swing exchanges
    # them. The halves share a spine, so only the combined pose is a step.
    axis = 0 if kind == "H" else 1
    mid = 2 * (topo.grid_w if kind == "H" else topo.grid_h)
    for half_sign in (0, -1, 1):
        reverse = tuple(i for i in ids if not half_sign or (before[i].pos_4x[axis] - mid) * half_sign > 0)
        outer = set(ids) - set(reverse)
        if half_sign and len(reverse) != len(outer):
            continue
        for z in sorted({before[i].z for i in reverse}):
            tucked = apply_fold_to_subset(before, reverse, kind, par, True, "inside_reverse", z)
            if not outer:
                if _states_match_by_stack(tucked, after) and verify_inside_reverse(topo, before, after, set(ids), z):
                    desc = f"Open the {side} tip at {line} and push it between the two layers."
                    return FoldStep(0, kind, par, sign, True, False, ids, desc, "inside_reverse", tuck_after_z=z)
                continue
            for valley in (True, False):
                replay = apply_fold_to_subset(tucked, outer, kind, par, valley)
                if not _states_match_by_stack(replay, after):
                    continue
                half = _side_word("V" if axis == 0 else "H", half_sign)
                direction = "forward" if valley else "behind"
                desc = (f"Fold the {side} tip {direction} across {line}. "
                        f"Tuck its {half} half between the layers and leave the other half outside.")
                old = extract_mv_assignment(topo, before, extract_folded_edges(topo, before))
                new = extract_mv_assignment(topo, after, extract_folded_edges(topo, after))
                segs = _extract_folded_crease_segments(
                    topo, before, {e: v for e, v in new.items() if old.get(e) != v}, sub, split_overlaps=True,
                )
                return FoldStep(0, kind, par, sign, valley, False, ids, desc, "weave_tuck",
                                compound_params={"split_tip": True}, crease_segments=segs)
    return None


def _split_blintz_tips(
    topo: SheetTopology,
    base: list[TriangleState],
    target: Sequence[TriangleState],
    lines: Sequence[tuple[str, int, int]],
    sub: int,
) -> tuple[list[FoldStep], list[list[TriangleState]]] | None:
    """Fold independent double-layer tips, including tips with only one half tucked."""
    steps: list[FoldStep] = []
    states = [base]
    for kind, par, sign in lines:
        before = states[-1]
        ids = tuple(t.tri_id for t in before if eval_side_4x(kind, par, *t.pos_4x) * sign > 0)
        if not ids:
            return None
        landing = {target[i].pos_4x for i in ids}
        # Only settle complete stacks. If another tip shares this landing,
        # replay below cannot match it and the joint collapse is retained.
        after = [target[i] if target[i].pos_4x in landing else t for i, t in enumerate(before)]
        if not (check_mesh_isometry(topo, after) and check_non_crossing(topo, after)):
            return None

        step = _blintz_tip_step(topo, before, after, ids, kind, par, sign, sub)
        if step is None:
            return None
        steps.append(step)
        states.append(after)
    if not _states_match_by_stack(states[-1], target):
        return None
    states[-1] = list(target)
    return steps, states[1:]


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
    if box_res is None and len(diags) == 4:
        box_res = _split_blintz_tips(topo, cur_state, aligned_state, box_lines, sub)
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
    step_target_w: Optional[int] = None,
    step_target_h: Optional[int] = None,
) -> Tuple[List[FoldStep], List[List[TriangleState]]]:
    tw = design.target_w if step_target_w is None else step_target_w
    th = design.target_h if step_target_h is None else step_target_h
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
                f"the {tw}×{th} "
                f"{'square' if tw == th else 'rectangle'}."
            ),
            fold_type="cp_collapse",
            compound_params=orig_step.compound_params,
            crease_segments=segs,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _project_crease_lines(
    topo: SheetTopology, state: Sequence[TriangleState], edges: FrozenSet[int]
) -> Dict[Tuple[str, int], Set[int]]:
    """Group crease edges by line on the current folded sheet."""
    lines: Dict[Tuple[str, int], Set[int]] = defaultdict(set)
    for edge in edges:
        tri, _ = topo.edges[edge]
        i, j = topo.edge_v_idx_t1[edge]
        verts = state[tri].verts_2x
        lines[_line_key_from_pts_2x(verts[i], verts[j])].add(edge)
    return lines


def _pending_lines(
    topo: SheetTopology, state: Sequence[TriangleState], edges: FrozenSet[int]
) -> List[Tuple[str, int]]:
    return sorted(_project_crease_lines(topo, state, edges))


def _wrap_can_release(
    topo: SheetTopology,
    state: Sequence[TriangleState],
    target: Sequence[TriangleState],
    remaining: Set[int],
    wrap_axis: str,
) -> bool:
    """Allow an exposed panel to swing off a settled wrap on a single hinge."""
    locked: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for ts in state:
        if ts.tri_id not in remaining:
            locked[ts.pos_4x].append(ts.tri_id)
    # Only panels already overlapping the wrap must swing off it. Unrelated
    # panels may land on either side during the subsequent CP collapse.
    overlap = [i for i in remaining if state[i].pos_4x in locked]
    if not overlap:
        return True

    # Don't pass through the settled stack. The overlapping portion must
    # depart and land on the same exposed side of the stationary paper.
    sides = set()
    for i in overlap:
        for j in locked[state[i].pos_4x]:
            sides.add(state[i].z > state[j].z)
        for j in locked.get(target[i].pos_4x, ()):
            sides.add(target[i].z > target[j].z)
    if len(sides) != 1:
        return False
    # Only release across a perpendicular hinge attached directly to
    # settled paper. Diagonal swivels can sweep through the folded strip.
    hinges = {e for i in overlap for j, e in topo.adj[i] if j not in remaining}
    lines = _pending_lines(topo, state, frozenset(hinges))
    if len(lines) != 1:
        return False
    kind, param = lines[0]
    if kind not in ("V", "H") or kind == wrap_axis:
        return False
    return all(
        tuple(reflect_2x(kind, param, *v) for v in state[i].verts_2x) == target[i].verts_2x
        for i in overlap
    )


def _can_reverse_wrap(
    topo: SheetTopology,
    kind: str,
    folded: FrozenSet[int],
    reversals: Set[int],
    remaining: Set[int],
) -> bool:
    """Only an initial straight wrap may reverse creases still free to move."""
    return (
        not folded
        and kind in ("V", "H")
        and all(not remaining.isdisjoint(topo.edges[e]) for e in reversals)
    )


def _strip_reversals_allowed(
    topo: SheetTopology, folded: FrozenSet[int], reversals: Set[int], remaining: Set[int],
) -> bool:
    """Keep at least half the marks, and never reverse a settled hinge."""
    return 2 * len(reversals) <= len(folded) and all(
        not remaining.isdisjoint(topo.edges[e]) for e in reversals
    )


def _has_pleat_grid(topo: SheetTopology, fe: FrozenSet[int]) -> bool:
    lines, _, _, diagonals = _group_creases_by_line(topo, fe)
    full_v = sum(k == "V" and len(es) == topo.grid_h for (k, _), es in lines.items())
    full_h = sum(k == "H" and len(es) == topo.grid_w for (k, _), es in lines.items())
    return min(full_v, full_h, len(diagonals)) >= 2


def _strip_clear(
    state: Sequence[TriangleState], moved: Sequence[int], initial: Set[int], remaining: Set[int],
) -> bool:
    if len(moved) < _MIN_CP_PREFIX_MOVED_TRIS or not remaining <= initial:
        return False
    locked = {ts.pos_4x for ts in state if ts.tri_id not in remaining}
    return all(state[i].pos_4x not in locked for i in remaining)


def _remaining_cp_tris(state: Sequence[TriangleState], target: Sequence[TriangleState]) -> Set[int]:
    return {i for i, (a, b) in enumerate(zip(state, target)) if a.verts_2x != b.verts_2x or a.nz != b.nz}


@dataclass
class _PrefixCandidate:
    kind: str
    param: int
    sign: int
    valley: bool
    subset: bool
    moved: Tuple[int, ...]
    state: List[TriangleState]
    folded: FrozenSet[int]
    remaining: Set[int]
    reversals: Set[int]
    marks: int = 0

    @property
    def score(self) -> Tuple[bool, int, int, int, bool, int]:
        # All competitors start with the same number of unsettled triangles.
        return (self.kind in ("V", "H"), -len(self.remaining), -self.marks,
                -len(self.reversals), self.kind == "V", -self.param)

    def improves(self, incumbent, topo: SheetTopology, target: Sequence[TriangleState]) -> bool:
        return (
            (incumbent is None or self.score > incumbent.score)
            and _non_moving_order_matches(topo, self.state, target, self.remaining)
            and check_mesh_isometry(topo, self.state)
            and check_non_crossing(topo, self.state)
        )

    def step(self, *, warn_reversal: bool = False, subgrid: int = 1) -> FoldStep:
        action = "Valley-fold" if self.valley else "Mountain-fold"
        direction = "forward" if self.valley else "behind"
        shape = "flap" if self.subset else "strip" if self.kind in ("V", "H") else "corner"
        description = (
            f"{action} {_side_word(self.kind, self.sign)} {shape} {direction} "
            f"across {_line_label(self.kind, self.param, subgrid)}."
        )
        if warn_reversal and self.reversals:
            description += " Fold the whole strip now, even where the marks reverse."
        return FoldStep(
            step_index=0, kind=self.kind, param=self.param, move_sign=self.sign,
            valley=self.valley, is_subset=self.subset, moved_tri_ids=self.moved,
            description=description, fold_type="flap" if self.subset else "simple",
        )


def _prefix_candidates(
    topo: SheetTopology, fe: FrozenSet[int], anchor_tri: int, aligned_state: Sequence[TriangleState],
    mv_aligned: Dict[int, str], cur_state: Sequence[TriangleState], cur_fe: FrozenSet[int],
    rem_cur: Set[int], *, whole_strip: bool = False,
) -> Iterable[_PrefixCandidate]:
    """Enumerate folds that introduce only target creases and stay on the sheet."""
    for k, p in _pending_lines(topo, cur_state, fe - cur_fe):
        if whole_strip and k not in ("H", "V"):
            continue
        anc_s = eval_side_4x(k, p, *cur_state[anchor_tri].pos_4x)
        if not anc_s:
            continue
        sgn = -1 if anc_s > 0 else 1
        candidates = _compute_subset_flap_candidates_for_valleys(
            topo, cur_state, k, p, sgn, (True, False), include_subset=not whole_strip
        )
        # Valley and mountain folds share geometry but differ in stack order.
        options: Dict[Tuple[int, ...], List[Tuple[bool, bool]]] = {}
        for val, flaps in candidates.items():
            for subset, mov in flaps:
                options.setdefault(mov, []).append((val, subset))
        for mov, variants in options.items():
            if len(mov) > (3 * topo.num_tris) // 8 or rem_cur.isdisjoint(mov):
                continue
            moving = set(mov)
            if any(
                (a in moving) != (b in moving) and (e not in fe or e in cur_fe)
                for e, (a, b) in enumerate(topo.edges)
            ):
                continue
            for idx, (val, subset) in enumerate(variants):
                nxt = apply_fold_to_subset(cur_state, mov, k, p, val)
                if idx == 0:
                    fe_nxt = extract_folded_edges(topo, nxt)
                    if not (cur_fe < fe_nxt <= fe) or not _in_bounds(nxt, topo.grid_w, topo.grid_h):
                        break
                    rem_nxt = _remaining_cp_tris(nxt, aligned_state)
                mv_nxt = extract_mv_assignment(topo, nxt, fe_nxt)
                reversals = {e for e in fe_nxt if mv_nxt[e] != mv_aligned[e]}
                yield _PrefixCandidate(k, p, sgn, val, subset, mov, nxt, fe_nxt, rem_nxt, reversals)


def _stage_pleat_strip(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
    orig_compound_params: Optional[Dict[str, object]] = None,
    step_target_w: Optional[int] = None,
    step_target_h: Optional[int] = None,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Open one full strip after precreasing, even if it settles no paper."""
    if is_cyclic or design.subgrid != 1 or not _has_pleat_grid(topo, fe):
        return None
    target_mv = extract_mv_assignment(topo, aligned_state, fe)
    initial = _remaining_cp_tris(init_state, aligned_state)
    best = None
    for c in _prefix_candidates(
        topo, fe, anchor_tri, aligned_state, target_mv, init_state, frozenset(), initial, whole_strip=True,
    ):
        if (_strip_clear(c.state, c.moved, initial, c.remaining)
                and _strip_reversals_allowed(topo, c.folded, c.reversals, c.remaining)
                and c.improves(best, topo, aligned_state)):
            best = c
    if best is None:
        return None
    plan = _finish_cp_prefix(
        topo, design, fe, aligned_state, target_mv, [best.step(warn_reversal=True)],
        [list(init_state), list(best.state)], best, orig_compound_params, step_target_w, step_target_h,
        stage_strip=True,
    )
    if plan is not None:
        steps, states = plan
        if len(steps) == 2:
            split = _split_strip_turns(topo, steps[0], states[0], states[1], steps[1], states[2])
            if split:
                return split[0], [states[0], *split[1]]
    return plan


def _split_strip_turns(
    topo: SheetTopology, opening: FoldStep, flat: list[TriangleState], before: list[TriangleState],
    step: FoldStep, target: list[TriangleState],
) -> tuple[list[FoldStep], list[list[TriangleState]]] | None:
    """Reach the swivel's pleated pose directly with two replayable parallel folds."""
    paths = (step.compound_params or {}).get("strip_waypoints")
    if not paths or opening.kind not in ("H", "V") or len(next(iter(paths.values()))) != 3:
        return None
    axis, sign = opening.kind, opening.move_sign
    goal = extract_mv_assignment(topo, target)
    lines = [p for k, p in _pending_lines(topo, flat, frozenset(goal)) if k == axis]
    pose = [tuple(paths[str(i)][1]) if str(i) in paths else t.verts_2x for i, t in enumerate(before)]
    # Avoid doubling the strip over itself and then reversing a trapped layer.
    # Fold the wider strip first and bring just its exposed edge back.
    for inner in lines:
        ids = tuple(t.tri_id for t in flat if eval_side_4x(axis, inner, *t.pos_4x) * sign > 0)
        if not set(opening.moved_tri_ids) < set(ids):
            continue
        wrap = apply_fold_to_subset(flat, ids, axis, inner, opening.valley)
        for line in lines:
            if not min(opening.param, line) < inner < max(opening.param, line):
                continue
            flaps = _compute_subset_flap_candidates_for_valleys(topo, wrap, axis, line, -sign, (opening.valley,))
            if (True, opening.moved_tri_ids) not in flaps[opening.valley]:
                continue
            pleat = apply_fold_to_subset(wrap, opening.moved_tri_ids, axis, line, opening.valley)
            if [t.verts_2x for t in pleat] != pose:
                continue
            last = _remaining_cp_tris(pleat, target)
            if (last != set(step.moved_tri_ids) or not _non_moving_order_matches(topo, pleat, target, last)
                    or not all(check_mesh_isometry(topo, st) and check_non_crossing(topo, st)
                               and _in_bounds(st, topo.grid_w, topo.grid_h) for st in (wrap, pleat))):
                continue

            old = extract_mv_assignment(topo, pleat)
            if not old.keys() <= goal.keys():
                continue
            changed = {e: pol for e, pol in goal.items() if old.get(e) != pol}
            marks = _extract_folded_crease_segments(topo, pleat, changed, 1, split_overlaps=True)
            direction = "forward" if opening.valley else "behind"
            warning = ", even where the marks reverse" if any(e in old for e in changed) else ""
            first = replace(opening, param=inner, moved_tri_ids=ids,
                            description=f"Fold the {_side_word(axis, sign)} strip {direction} across "
                                        f"{_line_label(axis, inner, 1)}{warning}.")
            second = replace(opening, param=line, move_sign=-sign, fold_type="flap", is_subset=True,
                             description=f"Fold just the exposed flap back along {_line_label(axis, line, 1)} "
                                         "to form a pleat. Leave the sheet underneath in place.")
            # All vertices moving along the same axis in the last turn
            # share one rotation direction, including the tucked layers.
            fixed = {t.pos_4x: t.z for t in target if t.tri_id not in last}
            # The renderer needs one stationary plane and axis-aligned
            # closing chords. Keep the original plan for other mechanisms.
            if (len(set(fixed.values())) != 1 or any(target[i].pos_4x not in fixed for i in last)
                    or any(p[0] != q[0] and p[1] != q[1] for i in last
                           for p, q in zip(paths[str(i)][2], target[i].verts_2x))):
                continue
            votes = [0, 0]
            for i in last:
                t = target[i]
                for p, q in zip(paths[str(i)][2], t.verts_2x):
                    if p != q:
                        votes[int(p[0] == q[0])] += 1 if t.z > fixed[t.pos_4x] else -1
                        break
            close = replace(step, crease_segments=marks,
                            compound_params={**step.compound_params, "swivel_sides": [1 if v > 0 else -1 for v in votes],
                                             "strip_waypoints": {i: path[2:] for i, path in paths.items()}},
                            description="Swivel both diagonal corners inward, then close the linked flaps "
                                        "together along the remaining marks.")
            return [first, second, close], [wrap, pleat, target]
    return None


def _split_staged_pleat_opening(
    topo: SheetTopology,
    opening: FoldStep,
    flat: list[TriangleState],
    step: FoldStep,
    target: list[TriangleState],
) -> tuple[list[FoldStep], list[list[TriangleState]]] | None:
    """Split a single-strip staged opening into a 2-step strip + flap pleat without strip_waypoints."""
    if opening.kind not in ("H", "V") or not opening.moved_tri_ids:
        return None
    axis, sign = opening.kind, opening.move_sign
    goal = extract_mv_assignment(topo, target)
    lines = sorted({p for k, p in _pending_lines(topo, flat, frozenset(goal)) if k == axis})
    if len(lines) < 2:
        return None
    open_ids = set(opening.moved_tri_ids)
    initial_rem = _remaining_cp_tris(flat, target)
    best_key: tuple[int, int, int, int] | None = None
    best_res: tuple[list[FoldStep], list[list[TriangleState]]] | None = None

    for inner in lines:
        ids1 = tuple(t.tri_id for t in flat if eval_side_4x(axis, inner, *t.pos_4x) * sign > 0)
        if not (open_ids < set(ids1)) or len(ids1) > topo.num_tris // 2:
            continue
        for v_open in (True, False):
            wrap = apply_fold_to_subset(flat, ids1, axis, inner, v_open)
            wrap_fe = extract_folded_edges(topo, wrap)
            if not (wrap_fe <= goal.keys()) or not (
                check_mesh_isometry(topo, wrap)
                and check_non_crossing(topo, wrap)
                and _in_bounds(wrap, topo.grid_w, topo.grid_h)
            ):
                continue
            for line in lines:
                if (line - inner) * sign >= 0:
                    continue
                flaps = _compute_subset_flap_candidates_for_valleys(
                    topo, wrap, axis, line, -sign, (v_open,),
                )
                if (True, opening.moved_tri_ids) not in flaps[v_open]:
                    continue
                pleat = apply_fold_to_subset(wrap, opening.moved_tri_ids, axis, line, v_open)
                pleat_fe = extract_folded_edges(topo, pleat)
                if not (wrap_fe < pleat_fe <= goal.keys()):
                    continue
                rem = _remaining_cp_tris(pleat, target)
                if (
                    rem != set(step.moved_tri_ids)
                    or not _strip_clear(pleat, opening.moved_tri_ids, initial_rem, rem)
                    or not _non_moving_order_matches(topo, pleat, target, rem)
                    or not (
                        check_mesh_isometry(topo, pleat)
                        and check_non_crossing(topo, pleat)
                        and _in_bounds(pleat, topo.grid_w, topo.grid_h)
                    )
                ):
                    continue
                old = extract_mv_assignment(topo, pleat, pleat_fe)
                revs = {e for e, pol in old.items() if goal[e] != pol}
                if not _strip_reversals_allowed(topo, pleat_fe, revs, rem):
                    continue
                changed = {e: pol for e, pol in goal.items() if old.get(e) != pol}
                marks = _extract_folded_crease_segments(topo, pleat, changed, 1, split_overlaps=True)
                if not marks:
                    continue
                cand_key = (len(revs), len(marks), inner, 0 if v_open else 1)
                if best_key is not None and cand_key >= best_key:
                    continue
                direction = "forward" if v_open else "behind"
                warning = ", even where the marks reverse" if any(
                    goal[e] != extract_mv_assignment(topo, wrap, wrap_fe)[e] for e in wrap_fe
                ) else ""
                first = replace(
                    opening,
                    param=inner,
                    valley=v_open,
                    moved_tri_ids=ids1,
                    description=(
                        f"Fold the {_side_word(axis, sign)} strip {direction} across "
                        f"{_line_label(axis, inner, 1)}{warning}."
                    ),
                )
                second = replace(
                    opening,
                    param=line,
                    move_sign=-sign,
                    valley=v_open,
                    fold_type="flap",
                    is_subset=True,
                    description=(
                        f"Fold just the exposed flap back along {_line_label(axis, line, 1)} "
                        "to form a pleat. Leave the sheet underneath in place."
                    ),
                )
                close = replace(
                    step,
                    crease_segments=marks,
                    description=(
                        "Collapse the remaining pre-creased flaps flat into the "
                        f"{step.description.split('flat into the ', 1)[-1]}"
                        if "flat into the " in step.description
                        else step.description
                    ),
                )
                best_key = cand_key
                best_res = ([first, second, close], [wrap, pleat, target])
    return best_res


def _split_residual_swivel_pleat(
    topo: SheetTopology,
    step: FoldStep,
    before: list[TriangleState],
    target: list[TriangleState],
) -> tuple[list[FoldStep], list[list[TriangleState]]] | None:
    """Decompose a residual multi-layer swivel-pleat collapse into simple + flap + SWIVEL & CLOSE."""
    mov_rem = tuple(sorted(_remaining_cp_tris(before, target)))
    if not mov_rem:
        return None
    mov_set = set(mov_rem)
    if set(step.moved_tri_ids) != mov_set:
        return None
    paths = _strip_waypoints(before, target, mov_rem)
    if not paths or len(next(iter(paths.values()))) != 2:
        return None

    # Validate multi-layer stationary base and axis-aligned closing chords before searching pleats.
    fixed_zs: dict[tuple[int, int], list[int]] = defaultdict(list)
    stat_z_counts: dict[int, int] = defaultdict(int)
    for t in target:
        if t.tri_id not in mov_set:
            fixed_zs[t.pos_4x].append(t.z)
            stat_z_counts[t.z] += 1
    if not stat_z_counts:
        return None
    ranked_z = sorted(stat_z_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    dom_z, dom_cnt = ranked_z[0]
    if len(ranked_z) > 1 and dom_cnt == ranked_z[1][1]:
        return None
    if not all(dom_z in zs for zs in fixed_zs.values()):
        return None
    if any(target[i].pos_4x not in fixed_zs for i in mov_rem):
        return None
    if any(
        p[0] != q[0] and p[1] != q[1]
        for i in mov_rem
        for p, q in zip(paths[str(i)][1], target[i].verts_2x)
    ):
        return None
    seen_sides: list[set[int]] = [set(), set()]
    for i in mov_rem:
        t = target[i]
        zs = fixed_zs[t.pos_4x]
        # Reject any moving triangle that lands on or strictly between
        # stationary layers; outer same-side layers are cleared by the
        # swivel_sides stationary-layer compression and stagger schedule.
        if min(zs) <= t.z <= max(zs):
            return None
        side = 1 if t.z > max(zs) else -1
        for p, q in zip(paths[str(i)][1], t.verts_2x):
            if p != q:
                seen_sides[int(p[0] == q[0])].add(side)
                break
    if len(seen_sides[0]) != 1 or len(seen_sides[1]) != 1:
        return None
    swivel_sides = [next(iter(seen_sides[0])), next(iter(seen_sides[1]))]

    goal = extract_mv_assignment(topo, target)
    before_fe = extract_folded_edges(topo, before)
    pose0 = [tuple(paths[str(i)][0]) if str(i) in paths else t.verts_2x for i, t in enumerate(before)]
    pending = _pending_lines(topo, before, frozenset(goal))

    best_key: tuple[int, str, int, int, int, int, tuple[int, ...]] | None = None
    best_res: tuple[list[FoldStep], list[list[TriangleState]]] | None = None
    for axis in ("H", "V"):
        lines = sorted({p for k, p in pending if k == axis})
        if len(lines) < 2:
            continue
        for sign in (-1, 1):
            for inner in lines:
                ids1 = tuple(
                    t.tri_id for t in before
                    if eval_side_4x(axis, inner, *t.pos_4x) * sign > 0
                )
                if not ids1 or len(ids1) == topo.num_tris or not set(ids1) <= mov_set:
                    continue
                for v_open in (True, False):
                    wrap = apply_fold_to_subset(before, ids1, axis, inner, v_open)
                    wrap_fe = extract_folded_edges(topo, wrap)
                    if not (before_fe < wrap_fe <= goal.keys()):
                        continue
                    if not (
                        check_mesh_isometry(topo, wrap)
                        and check_non_crossing(topo, wrap)
                        and _in_bounds(wrap, topo.grid_w, topo.grid_h)
                    ):
                        continue
                    for line in lines:
                        if (line - inner) * sign >= 0:
                            continue
                        flaps = _compute_subset_flap_candidates_for_valleys(
                            topo, wrap, axis, line, -sign, (v_open,),
                        )
                        for is_sub, f_ids in flaps[v_open]:
                            if not is_sub or not (set(f_ids) < set(ids1)):
                                continue
                            pleat = apply_fold_to_subset(wrap, f_ids, axis, line, v_open)
                            if [t.verts_2x for t in pleat] != pose0:
                                continue
                            last = _remaining_cp_tris(pleat, target)
                            if (
                                last != mov_set
                                or not _non_moving_order_matches(topo, pleat, target, last)
                                or not (
                                    check_mesh_isometry(topo, pleat)
                                    and check_non_crossing(topo, pleat)
                                    and _in_bounds(pleat, topo.grid_w, topo.grid_h)
                                )
                            ):
                                continue
                            old = extract_mv_assignment(topo, pleat)
                            if not (wrap_fe < old.keys() <= goal.keys()):
                                continue
                            changed = {e: pol for e, pol in goal.items() if old.get(e) != pol}
                            marks = _extract_folded_crease_segments(
                                topo, pleat, changed, 1, split_overlaps=True,
                            )
                            if not marks:
                                continue
                            revs = sum(1 for e in old if e in changed)
                            cand_key = (revs, axis, sign, inner, line, 0 if v_open else 1, f_ids)
                            if best_key is not None and cand_key >= best_key:
                                continue
                            direction = "forward" if v_open else "behind"
                            first = FoldStep(
                                step_index=0,
                                kind=axis,
                                param=inner,
                                move_sign=sign,
                                valley=v_open,
                                is_subset=False,
                                moved_tri_ids=ids1,
                                fold_type="simple",
                                description=(
                                    f"Fold the {_side_word(axis, sign)} strip {direction} across "
                                    f"{_line_label(axis, inner, 1)}."
                                ),
                            )
                            second = FoldStep(
                                step_index=0,
                                kind=axis,
                                param=line,
                                move_sign=-sign,
                                valley=v_open,
                                is_subset=True,
                                moved_tri_ids=f_ids,
                                fold_type="flap",
                                description=(
                                    f"Fold just the exposed flap back along {_line_label(axis, line, 1)} "
                                    "to form a pleat. Leave the sheet underneath in place."
                                ),
                            )
                            close = replace(
                                step,
                                moved_tri_ids=mov_rem,
                                crease_segments=marks,
                                compound_params={
                                    **(step.compound_params or {}),
                                    "staged_strip": True,
                                    "swivel_sides": swivel_sides,
                                    "strip_waypoints": {i: path[1:] for i, path in paths.items()},
                                },
                                description=(
                                    "Swivel the diagonal corner inward, then close the linked flaps "
                                    "together along the remaining marks."
                                ),
                            )
                            best_key = cand_key
                            best_res = ([first, second, close], [before, wrap, pleat, target])
    return best_res


def _decompose_sequential_cp_prefix(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
    orig_compound_params: Optional[Dict[str, object]] = None,
    step_target_w: Optional[int] = None,
    step_target_h: Optional[int] = None,
    min_moved: int = _MIN_CP_PREFIX_MOVED_TRIS,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Peel settling folds, falling back to a single reversible wrap for short paths."""
    if is_cyclic:
        return None
    target_mv = extract_mv_assignment(topo, aligned_state, fe)
    initial = remaining = _remaining_cp_tris(init_state, aligned_state)
    steps: List[FoldStep] = []
    states = [list(init_state)]
    init_fe: FrozenSet[int] = extract_folded_edges(topo, init_state)
    folded: FrozenSet[int] = init_fe
    fallback = None
    while True:
        best = None
        for c in _prefix_candidates(topo, fe, anchor_tri, aligned_state, target_mv, states[-1], folded, remaining):
            if len(c.remaining) >= len(remaining):
                continue
            if c.reversals:
                if (not init_fe
                        and len(initial) - len(c.remaining) >= min_moved
                        and _can_reverse_wrap(topo, c.kind, folded, c.reversals, c.remaining)
                        and _wrap_can_release(topo, c.state, aligned_state, c.remaining, c.kind)):
                    active = {e: target_mv[e] for e in (fe - c.folded) | c.reversals}
                    c.marks = len(_extract_folded_crease_segments(topo, c.state, active, design.subgrid))
                    if c.improves(fallback, topo, aligned_state):
                        fallback = c
            elif c.improves(best, topo, aligned_state):
                best = c
        if best is None:
            if len(initial) - len(remaining) >= min_moved:
                break
            if fallback is None:
                return None
            # Reversals are only eligible on the initial sheet.
            steps.clear()
            del states[1:]
            best = fallback
        steps.append(best.step(subgrid=design.subgrid))
        states.append(list(best.state))
        last = best
        folded, remaining = best.folded, best.remaining
        if best is fallback:
            break
    return _finish_cp_prefix(
        topo, design, fe, aligned_state, target_mv, steps, states, last,
        orig_compound_params, step_target_w, step_target_h,
    )


def _strip_waypoints(
    before: Sequence[TriangleState], after: Sequence[TriangleState], moving: Sequence[int],
) -> dict[str, list[list[tuple[int, int]]]] | None:
    """Find a short sequence of rigid half-turns for a small staged pleat."""
    # Coincident layers following the same chord must stay together. An
    # extra brace across each unchanged edge prevents folding a rigid face.
    if not moving or len(moving) > 256:
        return None
    index = {}
    edges = set()
    opposite = defaultdict(list)
    for i in moving:
        tri = [index.setdefault(pair, len(index)) for pair in zip(before[i].verts_2x, after[i].verts_2x)]
        for k, v in enumerate(tri):
            edge = tuple(sorted((tri[k-1], tri[k-2])))
            edges.add(edge)
            opposite[edge].append((v, before[i].nz * after[i].nz))
    for group in opposite.values():
        for a, sign in group:
            for b, other in group:
                if a < b and sign == other:
                    edges.add((a, b))
    start, end = zip(*index)
    links = defaultdict(list)
    for a, b in sorted(edges):
        links[a].append(b)
        links[b].append(a)

    def squared(a, b):
        return (a[0] - b[0])**2 + (a[1] - b[1])**2

    # Place one vertex at a time from its known neighbors. Restrict the
    # search to grid isometries, falling back to the general solver when
    # the strip is underconstrained or the frontier grows too large.
    known = {v for v, (a, b) in enumerate(index) if a == b}
    todo = set(range(len(index))) - known
    poses = [list(start)]
    while todo:
        v = max(sorted(todo), key=lambda i: sum(j in known for j in links[i]))
        refs = [j for j in links[v] if j in known]
        if len(refs) < 2:
            return None
        u = refs[0]
        dx, dy = (a - b for a, b in zip(start[v], start[u]))
        offsets = sorted({(sx * x, sy * y) for x, y in ((dx, dy), (dy, dx)) for sx in (-1, 1) for sy in (-1, 1)})
        frontier = []
        for pose in poses:
            for x, y in offsets:
                point = pose[u][0] + x, pose[u][1] + y
                if all(squared(point, pose[j]) == squared(start[v], start[j]) for j in refs):
                    candidate = pose.copy()
                    candidate[v] = point
                    frontier.append(candidate)
                    # Mirrored bands can branch temporarily before the
                    # opposite rim eliminates incompatible placements.
                    if len(frontier) > 512:
                        return None
        poses = frontier
        known.add(v)
        todo.remove(v)

    def compatible(a, b):
        # A semicircle per vertex preserves every edge iff its endpoints
        # move along parallel chords in the same direction (or stay put).
        delta = [(x - u, y - v) for (x, y), (u, v) in zip(a, b)]
        for i, j in edges:
            x, y = delta[i]
            u, v = delta[j]
            if x * v != y * u or x * u + y * v < 0:
                return False
        return True

    # Bound the quadratic transition search separately.
    if len(poses) > 128:
        return None
    queue = [[list(start)]]
    poses.remove(list(start))
    for path in queue:
        if compatible(path[-1], end):
            return {
                str(i): [[pose[index[pair]] for pair in zip(before[i].verts_2x, after[i].verts_2x)]
                         for pose in path[1:]]
                for i in moving
            }
        for pose in poses.copy():
            if compatible(path[-1], pose):
                poses.remove(pose)
                queue.append(path + [pose])
    return None


def _finish_cp_prefix(
    topo: SheetTopology, design: PuzzleDesign, fe: FrozenSet[int], aligned_state: Sequence[TriangleState],
    mv_aligned: Dict[int, str], steps: List[FoldStep], states: List[List[TriangleState]],
    last: _PrefixCandidate, orig_compound_params: Optional[Dict[str, object]],
    step_target_w: Optional[int], step_target_h: Optional[int], *, stage_strip: bool = False,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Append a residual collapse unless the prefix already reaches the target."""
    cur_fe, cur_state, rem_after = last.folded, last.state, last.remaining
    if cur_fe == fe and _states_match_by_stack(cur_state, aligned_state):
        states[-1] = list(aligned_state)
        return steps, states

    mv_cur = extract_mv_assignment(topo, cur_state, cur_fe)
    active_mv = {
        e: mv_aligned[e]
        for e in fe
        if (e not in cur_fe) or (mv_cur.get(e) != mv_aligned[e])
    }
    segs = _extract_folded_crease_segments(
        topo, cur_state, active_mv, design.subgrid, split_overlaps=stage_strip
    )
    if not segs:
        return None
    rem_mov = tuple(sorted(rem_after)) if rem_after else tuple(range(topo.num_tris))
    if stage_strip:
        orig_compound_params = {**(orig_compound_params or {}), "staged_strip": True}
        waypoints = _strip_waypoints(cur_state, aligned_state, rem_mov)
        if waypoints:
            orig_compound_params["strip_waypoints"] = waypoints
    tw = design.target_w if step_target_w is None else step_target_w
    th = design.target_h if step_target_h is None else step_target_h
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
                f"{tw}×{th} "
                f"{'square' if tw == th else 'rectangle'}."
                + (" Where marks overlap, follow each layer's flat pre-creases." if stage_strip else "")
            ),
            fold_type="cp_collapse",
            compound_params=orig_compound_params,
            crease_segments=segs,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _split_locking_tuck(
    topo: SheetTopology,
    step: FoldStep,
    before: List[TriangleState],
    target: List[TriangleState],
    anchor: int,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Find a final pocket insertion by opening a boundary packet backwards."""
    goal = extract_folded_edges(topo, target)
    mv = extract_mv_assignment(topo, target, goal)
    # A hinge on the outline opens into empty space. Cutting the mesh
    # along its folded edges gives the packets that can swing out together.
    by_line = _project_crease_lines(topo, target, goal)
    xs, ys = zip(*(v for ts in target for v in ts.verts_2x))
    for kind, coords in (("V", xs), ("H", ys)):
        for sign, bound in ((-1, min(coords)), (1, max(coords))):
            param = bound // 2
            hinge = by_line.get((kind, param))
            if bound % 2 or not hinge:
                continue
            _, packets, _ = _condense_rigid_faces(topo, frozenset(hinge), [ts.nz for ts in target])
            for packet in packets:
                if anchor in packet or not _MIN_CP_PREFIX_MOVED_TRIS <= len(packet) <= topo.num_tris // 2:
                    continue
                ids = tuple(sorted(packet))
                middle = apply_fold_to_subset(target, ids, kind, param, True)
                if not (_in_bounds(middle, topo.grid_w, topo.grid_h)
                        and check_mesh_isometry(topo, middle) and check_non_crossing(topo, middle)):
                    continue
                edges = extract_folded_edges(topo, middle)
                if not edges or not edges < goal or not extract_mv_assignment(topo, middle, edges).items() <= mv.items():
                    continue

                # Require a real pocket and one insertion depth for the
                # entire packet. A geometry-only match can hide relayering.
                overlay = extract_pocket_insertion_overlay(topo, middle, target, ids, "pocket_tuck")
                if not overlay["slots"]:
                    continue
                valley_levels, mountain_levels, _ = find_valid_tuck_and_reverse_levels(
                    topo, middle, set(ids), kind, param, sorted({ts.z for ts in middle}),
                )
                for depth in valley_levels + mountain_levels:
                    valley = depth in valley_levels
                    replay = apply_fold_to_subset(middle, ids, kind, param, valley, "pocket_tuck", depth)
                    if _states_match_by_stack(replay, target):
                        break
                else:
                    continue

                tw, th = _state_visual_dims(middle, 1)
                side = _side_word(kind, sign)
                first = replace(
                    step, compound_params=None,
                    moved_tri_ids=tuple(ts.tri_id for ts in middle if ts.verts_2x != before[ts.tri_id].verts_2x),
                    crease_segments=_extract_folded_crease_segments(topo, before, {e: mv[e] for e in edges}, 1),
                    description=f"Collapse the marked creases into a {tw}×{th} "
                                f"{'square' if tw == th else 'rectangle'}. Leave the {side} strip open.",
                )
                last = FoldStep(
                    step_index=0, kind=kind, param=param, move_sign=sign, valley=valley,
                    is_subset=False, moved_tri_ids=ids, fold_type="pocket_tuck", tuck_after_z=depth,
                    description=f"Lift the pocket, fold the {side} strip across {_line_label(kind, param, 1)} "
                                "and slide it between the layers.",
                    # The flat precreases carry individual M/V assignments.
                    # The assembled packet swings as one, even where opposite
                    # paper faces project onto the same hinge.
                    compound_params={"locking_packet": True},
                    crease_segments=_extract_folded_crease_segments(
                        topo, middle, {e: "V" if valley else "M" for e in goal - edges}, 1,
                    ),
                )
                return [first, last], [before, middle, target]
    return None


def _split_miter(
    topo: SheetTopology,
    step: FoldStep,
    before: List[TriangleState],
    target: List[TriangleState],
    subgrid: int,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Try folding the diagonal corners separately before closing the strip."""
    goal = extract_folded_edges(topo, target)
    goal_mv = extract_mv_assignment(topo, target, goal)
    active = set(step.moved_tri_ids)
    failed: Set[Tuple[int, Tuple[TriangleState, ...]]] = set()

    def moves(
        state: Sequence[TriangleState],
        candidates: Dict[bool, List[Tuple[bool, Tuple[int, ...]]]],
        kind: str, param: int, allow_reverse: bool, unique_zs: Sequence[int],
    ) -> Iterable[Tuple[bool, bool, Tuple[int, ...], Optional[int]]]:
        # Reverse depths depend on the packet, not the closure polarity.
        tried: Set[Tuple[int, ...]] = set()
        for valley, flaps in candidates.items():
            for subset, moved in flaps:
                if not active.issuperset(moved):
                    continue
                yield valley, subset, moved, None
                # A folded spine can invert into the gap between its two
                # stationary layers. This preserves the packet's inner order.
                if allow_reverse and moved not in tried:
                    tried.add(moved)
                    _, _, depths = find_valid_tuck_and_reverse_levels(
                        topo, state, set(moved), kind, param, unique_zs,
                    )
                    for z in depths:
                        yield valley, subset, moved, z

    def search(state: List[TriangleState], folded: FrozenSet[int], depth: int, allow_reverse: bool):
        # Disjoint corners can be reached in either order. Include depth
        # because it determines how many more diagonal folds are allowed.
        key = (depth, tuple(state))
        if key in failed:
            return None
        lines = [(k, p) for k, p in _pending_lines(topo, state, goal - folded) if k in ("D1", "D2")]
        closing = not lines
        if closing:
            lines.append((step.kind, step.param))
            closing_ids = {t.tri_id for t in state if t.nz != target[t.tri_id].nz}
        elif depth >= 2:
            return None

        reverse = allow_reverse and not closing
        unique_zs = sorted({ts.z for ts in state}) if reverse else []
        for kind, param in lines:
            for sign in ((step.move_sign,) if closing else (-1, 1)):
                if not any(eval_side_4x(kind, param, *state[t].pos_4x) * sign > 0 for t in active):
                    continue
                candidates = _compute_subset_flap_candidates_for_valleys(
                    topo, state, kind, param, sign, (True, False)
                )
                for valley, subset, moved, reverse_depth in moves(
                    state, candidates, kind, param, reverse, unique_zs,
                ):
                    if closing and set(moved) != closing_ids:
                        continue
                    ft = "flap" if subset else "simple"
                    if reverse_depth is not None:
                        ft = "inside_reverse"
                    nxt = apply_fold_to_subset(state, moved, kind, param, valley, ft, reverse_depth)
                    if closing:
                        if not _states_match_by_stack(nxt, target):
                            continue
                        tail_steps, tail_states = [], [target]
                    else:
                        edges = extract_folded_edges(topo, nxt)
                        if not folded < edges < goal:
                            continue
                        # Later folds preserve each folded edge, so both
                        # incident triangles move together and retain its polarity.
                        new_mv = extract_mv_assignment(topo, nxt, edges - folded)
                        if any(goal_mv[e] != polarity for e, polarity in new_mv.items()):
                            continue
                        if not (
                            _in_bounds(nxt, topo.grid_w, topo.grid_h)
                            and check_mesh_isometry(topo, nxt)
                            and check_non_crossing(topo, nxt)
                        ):
                            continue
                        tail = search(nxt, edges, depth + 1, allow_reverse)
                        if tail is None:
                            continue
                        tail_steps, tail_states = tail
                    part = "flap" if subset else ("strip" if closing else "corner")
                    line = _line_label(kind, param, subgrid)
                    side = _side_word(kind, sign)
                    if reverse_depth is not None:
                        description = f"Open the layers and inside-reverse the {side} {part} across {line} between them."
                    else:
                        action = "Valley-fold" if valley else "Mountain-fold"
                        description = f"{action} the {side} {part} across {line}."
                    fold = FoldStep(
                        step_index=0, kind=kind, param=param, move_sign=sign, valley=valley,
                        is_subset=subset, moved_tri_ids=moved, fold_type=ft,
                        tuck_after_z=reverse_depth, description=description,
                    )
                    return [fold, *tail_steps], [state, *tail_states]
        failed.add(key)
        return None

    initial = extract_folded_edges(topo, before)
    for allow_reverse in (False, True):
        failed.clear()
        result = search(before, initial, 0, allow_reverse)
        if result is not None:
            return result
    return None


def _has_stacked_blintz_tips(topo: SheetTopology, base: Sequence[TriangleState]) -> bool:
    """Coincident folded corners form a pocket that a hybrid miter can cut through."""
    tips = {
        original: ts.verts_2x[i]
        for ts in base
        for i, original in enumerate(topo.init_verts_2x[ts.tri_id])
        if original[0] in (0, 2 * topo.grid_w) and original[1] in (0, 2 * topo.grid_h)
    }
    return len(set(tips.values())) < len(tips)


def _make_elementary_fold_step(
    kind: str,
    param: int,
    sign: int,
    valley: bool,
    is_subset: bool,
    moved: Tuple[int, ...],
    fold_type: str,
    tuck_after_z: Optional[int],
    subgrid: int = 1,
) -> FoldStep:
    shape = "flap" if is_subset else ("strip" if kind in ("V", "H") else "corner")
    side = _side_word(kind, sign)
    line = _line_label(kind, param, subgrid)
    if fold_type == "pocket_tuck":
        desc = f"Lift the pocket, fold the {side} {shape} across {line} and slide it between the layers."
    elif fold_type == "inside_reverse":
        desc = f"Open the layers and inside-reverse the {side} {shape} across {line} between them."
    else:
        action = "Valley-fold" if valley else "Mountain-fold"
        direction = "forward" if valley else "behind"
        desc = f"{action} {side} {shape} {direction} across {line}."
    return FoldStep(
        step_index=0,
        kind=kind,
        param=param,
        move_sign=sign,
        valley=valley,
        is_subset=is_subset,
        moved_tri_ids=moved,
        description=desc,
        fold_type=fold_type,
        tuck_after_z=tuck_after_z,
    )


def _decompose_elementary_cp_search(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    is_cyclic: bool,
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Decompose an acyclic CP collapse completely into verified elementary folds via bounded beam search."""
    if is_cyclic:
        return None
    mv_goal = extract_mv_assignment(topo, aligned_state, fe)
    target_v = [ts.verts_2x for ts in aligned_state]
    target_nz = [ts.nz for ts in aligned_state]
    target_z = [ts.z for ts in aligned_state]

    def _settled_z_inversions(cur: Sequence[TriangleState]) -> int:
        by_cell: Dict[Tuple[int, int], List[int]] = {}
        for i, ts in enumerate(cur):
            if ts.verts_2x == target_v[i] and ts.nz == target_nz[i]:
                by_cell.setdefault(ts.pos_4x, []).append(i)
        for tids in by_cell.values():
            if len(tids) < 2:
                continue
            for a_i in range(len(tids)):
                ia = tids[a_i]
                for b_i in range(a_i + 1, len(tids)):
                    ib = tids[b_i]
                    if (cur[ia].z < cur[ib].z) != (target_z[ia] < target_z[ib]):
                        return 1
        return 0

    def _score(cur: Sequence[TriangleState], fe_cur: FrozenSet[int]) -> Tuple[int, int, int]:
        mv_cur = extract_mv_assignment(topo, cur, fe_cur)
        unfolded = len(fe - fe_cur)
        revs = sum(1 for e in fe_cur if mv_cur[e] != mv_goal[e])
        rem_tris = sum(
            1 for i, ts in enumerate(cur) if ts.verts_2x != target_v[i] or ts.nz != target_nz[i]
        )
        return (unfolded + 2 * revs, rem_tris, revs)

    fe0 = extract_folded_edges(topo, init_state)
    init_list = list(init_state)
    init_score = _score(init_list, fe0)
    beam: List[Tuple[Tuple[int, int, int], Tuple[Any, ...], List[TriangleState], FrozenSet[int], List[FoldStep], List[List[TriangleState]]]] = [
        (init_score, (), init_list, fe0, [], [init_list])
    ]
    visited: Set[Tuple[FrozenSet[int], Tuple[Tuple[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]], int], ...]]] = {
        (fe0, tuple((ts.verts_2x, ts.z) for ts in init_list))
    }

    beam_width = 16
    max_depth = 10
    best_metric = init_score[0]
    stall_levels = 0
    ft_pri = {"simple": 0, "flap": 1, "pocket_tuck": 2, "inside_reverse": 3}

    for _depth in range(max_depth):
        next_beam = []
        level_best = best_metric
        for _sc, _tie, cur, fe_cur, steps_path, states_path in beam:
            mv_cur = extract_mv_assignment(topo, cur, fe_cur)
            bad_edges = (fe - fe_cur) | {e for e in fe_cur if mv_cur[e] != mv_goal[e]}
            lines = _pending_lines(topo, cur, frozenset(bad_edges))
            uz = sorted({ts.z for ts in cur})
            for k, p in lines:
                for sgn in (-1, 1):
                    cands = _compute_subset_flap_candidates_for_valleys(
                        topo, cur, k, p, sgn, (True, False), include_subset=True
                    )
                    options: Dict[Tuple[int, ...], List[Tuple[bool, bool]]] = {}
                    for val, flaps in cands.items():
                        for is_sub, mov in flaps:
                            if not mov or len(mov) >= topo.num_tris or anchor_tri in mov:
                                continue
                            options.setdefault(mov, []).append((val, is_sub))
                    for mov in sorted(options):
                        variants = options[mov]
                        moving = set(mov)
                        if any((a in moving) != (b in moving) and e not in fe for e, (a, b) in enumerate(topo.edges)):
                            continue
                        nxt0 = apply_fold_to_subset(cur, mov, k, p, True)
                        fe_nxt = extract_folded_edges(topo, nxt0)
                        if not (fe_nxt <= fe) or not _in_bounds(nxt0, topo.grid_w, topo.grid_h):
                            continue
                        actual_sub = _is_actual_subset_fold(cur, k, p, sgn, mov)
                        trials: List[Tuple[str, bool, bool, Optional[int], List[TriangleState]]] = []
                        for val, is_sub in variants:
                            nxt = nxt0 if val else apply_fold_to_subset(cur, mov, k, p, False)
                            trials.append(("flap" if is_sub else "simple", val, is_sub, None, nxt))
                        if len(uz) > 1:
                            vl, ml, rl = find_valid_tuck_and_reverse_levels(topo, cur, moving, k, p, uz)
                            for ft, val, levels in (("pocket_tuck", True, vl), ("pocket_tuck", False, ml), ("inside_reverse", True, rl)):
                                for z_d in levels:
                                    nxt = apply_fold_to_subset(cur, mov, k, p, val, ft, z_d)
                                    if ft == "pocket_tuck":
                                        if not verify_pocket_tuck(topo, cur, nxt, moving, z_d, val):
                                            continue
                                    elif not verify_inside_reverse(topo, cur, nxt, moving, z_d):
                                        continue
                                    trials.append((ft, val, actual_sub, z_d, nxt))
                        for ft, val, is_sub, z_d, nxt in trials:
                            if _settled_z_inversions(nxt) != 0:
                                continue
                            key = (fe_nxt, tuple((ts.verts_2x, ts.z) for ts in nxt))
                            if key in visited:
                                continue
                            if not (check_mesh_isometry(topo, nxt) and check_non_crossing(topo, nxt)):
                                continue
                            visited.add(key)
                            step = _make_elementary_fold_step(
                                k, p, sgn, val, is_sub, mov, ft, z_d, design.subgrid
                            )
                            if _states_match_by_stack(nxt, aligned_state):
                                return steps_path + [step], states_path + [list(aligned_state)]
                            nsc = _score(nxt, fe_nxt)
                            if nsc[0] < level_best:
                                level_best = nsc[0]
                            tie = (ft_pri[ft], k, p, sgn, 0 if val else 1, -1 if z_d is None else z_d, mov)
                            next_beam.append((nsc, tie, nxt, fe_nxt, steps_path + [step], states_path + [nxt]))
        if not next_beam:
            break
        if level_best < best_metric:
            best_metric = level_best
            stall_levels = 0
        else:
            stall_levels += 1
            if stall_levels >= 2:
                break
        next_beam.sort(key=lambda item: (item[0], item[1]))
        beam = next_beam[:beam_width]
    return None


def _peel_cp_collapse_suffixes(
    topo: SheetTopology,
    steps: List[FoldStep],
    states: List[List[TriangleState]],
    anchor_tri: int,
    *,
    cp_idx: Optional[int] = None,
    subgrid: int = 1,
) -> bool:
    """Iteratively peel clean trailing elementary folds off a multi-layer residual cp_collapse."""
    if cp_idx is None:
        cp_idx = len(steps) - 1
    ft_pri = {"simple": 0, "flap": 1, "pocket_tuck": 2, "inside_reverse": 3}
    peeled_any = False
    for _ in range(6):
        cp_st = steps[cp_idx]
        pre_cp = states[cp_idx]
        post_cp = states[cp_idx + 1]
        fe_pre_cp = extract_folded_edges(topo, pre_cp)
        fe_post_cp = extract_folded_edges(topo, post_cp)
        mov_cp = set(cp_st.moved_tri_ids)
        by_line = _project_crease_lines(topo, post_cp, fe_post_cp)
        best_suf: Optional[Tuple[Tuple[Any, ...], Optional[FoldStep], FoldStep, List[TriangleState]]] = None
        seen_cuts: Set[Tuple[str, int, Tuple[int, ...]]] = set()

        for (kind, param), hinge_edges in sorted(by_line.items()):
            for cut_edges in (frozenset(hinge_edges), frozenset(hinge_edges - fe_pre_cp)):
                if not cut_edges:
                    continue
                _, packets, _ = _condense_rigid_faces(topo, cut_edges, [ts.nz for ts in post_cp])
                if len(packets) < 2:
                    continue
                cand_sets: List[Tuple[int, ...]] = []
                for pkt in packets:
                    if anchor_tri not in pkt:
                        cand_sets.append(tuple(sorted(pkt)))
                for side_s in (-1, 1):
                    u_side = tuple(
                        sorted(
                            t
                            for pkt in packets
                            if anchor_tri not in pkt
                            for t in pkt
                            if eval_side_4x(kind, param, *post_cp[t].pos_4x) * side_s > 0
                        )
                    )
                    if u_side and len(u_side) < topo.num_tris:
                        cand_sets.append(u_side)
                for cand_ids in cand_sets:
                    cut_key = (kind, param, cand_ids)
                    if cut_key in seen_cuts:
                        continue
                    seen_cuts.add(cut_key)
                    if not set(cand_ids) <= mov_cp:
                        continue
                    min_tris = 4 if kind in ("D1", "D2") else 8
                    for v_unf in (True, False):
                        mid_st = apply_fold_to_subset(post_cp, cand_ids, kind, param, v_unf)
                        if not (
                            _in_bounds(mid_st, topo.grid_w, topo.grid_h)
                            and check_mesh_isometry(topo, mid_st)
                            and check_non_crossing(topo, mid_st)
                        ):
                            continue
                        fe_mid = extract_folded_edges(topo, mid_st)
                        if not (fe_pre_cp <= fe_mid < fe_post_cp) or len(fe_post_cp - fe_mid) < 4:
                            continue
                        signs = {
                            1 if eval_side_4x(kind, param, *mid_st[t].pos_4x) > 0 else -1
                            for t in cand_ids
                            if eval_side_4x(kind, param, *mid_st[t].pos_4x) != 0
                        }
                        if len(signs) != 1:
                            continue
                        sign = next(iter(signs))
                        is_sub = _is_actual_subset_fold(mid_st, kind, param, sign, cand_ids)
                        eliminates = _states_match_by_stack(pre_cp, mid_st)
                        if not eliminates and (len(cand_ids) < min_tris or len(cand_ids) >= len(mov_cp)):
                            continue

                        fwd_match: Optional[Tuple[str, bool, Optional[int]]] = None
                        for fv in (True, False):
                            if _states_match_by_stack(
                                apply_fold_to_subset(mid_st, cand_ids, kind, param, fv), post_cp
                            ):
                                fwd_match = ("flap" if is_sub else "simple", fv, None)
                                break
                        if fwd_match is None:
                            uz_m = sorted({ts.z for ts in mid_st})
                            cand_set = set(cand_ids)
                            vl, ml, rl = find_valid_tuck_and_reverse_levels(
                                topo, mid_st, cand_set, kind, param, uz_m
                            )
                            for ft, fv, levels in (
                                ("pocket_tuck", True, vl),
                                ("pocket_tuck", False, ml),
                                ("inside_reverse", True, rl),
                            ):
                                for depth in levels:
                                    rep = apply_fold_to_subset(mid_st, cand_ids, kind, param, fv, ft, depth)
                                    if not _states_match_by_stack(rep, post_cp):
                                        continue
                                    if ft == "pocket_tuck":
                                        if not verify_pocket_tuck(topo, mid_st, rep, cand_set, depth, fv):
                                            continue
                                    elif not verify_inside_reverse(topo, mid_st, rep, cand_set, depth):
                                        continue
                                    fwd_match = (ft, fv, depth)
                                    break
                                if fwd_match is not None:
                                    break
                        if fwd_match is None:
                            continue

                        ft_m, fv_m, depth_m = fwd_match
                        shrunk_cp: Optional[FoldStep] = None
                        if eliminates:
                            rem_ids: Tuple[int, ...] = ()
                        else:
                            rem_ids = tuple(sorted(_remaining_cp_tris(pre_cp, mid_st)))
                            if not rem_ids or len(rem_ids) >= len(mov_cp):
                                continue
                            mv_pre = extract_mv_assignment(topo, pre_cp)
                            mv_mid = extract_mv_assignment(topo, mid_st)
                            changed_mid = {e: pol for e, pol in mv_mid.items() if mv_pre.get(e) != pol}
                            marks_mid = _extract_folded_crease_segments(
                                topo, pre_cp, changed_mid, subgrid, split_overlaps=False
                            )
                            if not marks_mid:
                                continue
                            shrunk_cp = replace(
                                cp_st,
                                moved_tri_ids=rem_ids,
                                crease_segments=marks_mid,
                            )

                        cand_key = (
                            0 if eliminates else 1,
                            ft_pri[ft_m],
                            len(rem_ids),
                            -len(cand_ids),
                            kind,
                            param,
                            sign,
                            0 if fv_m else 1,
                            -1 if depth_m is None else depth_m,
                            cand_ids,
                        )
                        if best_suf is not None and cand_key >= best_suf[0]:
                            break
                        suf_step = _make_elementary_fold_step(
                            kind, param, sign, fv_m, is_sub, cand_ids, ft_m, depth_m, subgrid
                        )
                        best_suf = (cand_key, shrunk_cp, suf_step, list(mid_st))
                        break

        if best_suf is None:
            break
        peeled_any = True
        _, shrunk_cp, suf_step, mid_st = best_suf
        if shrunk_cp is None:
            steps[cp_idx:cp_idx + 1] = [suf_step]
            break
        steps[cp_idx:cp_idx + 1] = [shrunk_cp, suf_step]
        states[cp_idx + 1:cp_idx + 2] = [mid_st, list(post_cp)]
    return peeled_any


def _peel_cp_collapse_zero_rev_prefixes(
    topo: SheetTopology,
    design: PuzzleDesign,
    steps: List[FoldStep],
    states: List[List[TriangleState]],
    anchor_tri: int,
    cp_idx: int,
    followed_by_lock: bool,
) -> Tuple[bool, int]:
    """Peel clean elementary prefix folds with zero new crease reversals off a residual cp_collapse."""
    ft_pri = {"simple": 0, "flap": 1, "pocket_tuck": 2, "inside_reverse": 3}
    peeled_any = False
    for _ in range(4):
        if steps[cp_idx].fold_type != "cp_collapse":
            break
        cp_st = steps[cp_idx]
        pre_cp = states[cp_idx]
        post_cp = states[cp_idx + 1]
        fe_pre = extract_folded_edges(topo, pre_cp)
        fe_post = extract_folded_edges(topo, post_cp)
        mv_pre = extract_mv_assignment(topo, pre_cp, fe_pre)
        mv_post = extract_mv_assignment(topo, post_cp, fe_post)
        revs_pre = sum(1 for e in fe_pre if mv_pre.get(e) != mv_post.get(e))
        mov_set = set(cp_st.moved_tri_ids)
        stat_anchor = next((t for t in range(topo.num_tris) if t not in mov_set), anchor_tri)
        uz = sorted({ts.z for ts in pre_cp})
        lines = _pending_lines(topo, pre_cp, fe_post - fe_pre)

        best: Optional[Tuple[Tuple[Any, ...], FoldStep, Optional[FoldStep], List[TriangleState]]] = None
        for k, p in lines:
            for sgn in (-1, 1):
                cands = _compute_subset_flap_candidates_for_valleys(
                    topo, pre_cp, k, p, sgn, (True, False), include_subset=True
                )
                options: Dict[Tuple[int, ...], List[Tuple[bool, bool]]] = {}
                for val, flaps in cands.items():
                    for is_sub, mov in flaps:
                        if len(mov) < 4 or len(mov) >= topo.num_tris or stat_anchor in mov:
                            continue
                        options.setdefault(mov, []).append((val, is_sub))
                for mov in sorted(options):
                    mset = set(mov)
                    if any(
                        (a in mset) != (b in mset) and e not in fe_post
                        for e, (a, b) in enumerate(topo.edges)
                    ):
                        continue
                    nxt0 = apply_fold_to_subset(pre_cp, mov, k, p, True)
                    fe_n = extract_folded_edges(topo, nxt0)
                    if not (fe_pre < fe_n <= fe_post) or not _in_bounds(nxt0, topo.grid_w, topo.grid_h):
                        continue
                    act_sub = _is_actual_subset_fold(pre_cp, k, p, sgn, mov)
                    trials: List[Tuple[str, bool, bool, Optional[int], List[TriangleState]]] = []
                    for fv, is_sub in options[mov]:
                        nxt = nxt0 if fv else apply_fold_to_subset(pre_cp, mov, k, p, False)
                        trials.append(("flap" if is_sub else "simple", fv, is_sub, None, nxt))
                    if len(uz) > 1:
                        vl, ml, rl = find_valid_tuck_and_reverse_levels(topo, pre_cp, mset, k, p, uz)
                        for ft, fv, lvls in (
                            ("pocket_tuck", True, vl),
                            ("pocket_tuck", False, ml),
                            ("inside_reverse", True, rl),
                        ):
                            for zd in lvls:
                                nxt = apply_fold_to_subset(pre_cp, mov, k, p, fv, ft, zd)
                                if ft == "pocket_tuck":
                                    if not verify_pocket_tuck(topo, pre_cp, nxt, mset, zd, fv):
                                        continue
                                elif not verify_inside_reverse(topo, pre_cp, nxt, mset, zd):
                                    continue
                                trials.append((ft, fv, act_sub, zd, nxt))
                    for ft, fv, sub_f, zd, nxt in trials:
                        if not (check_mesh_isometry(topo, nxt) and check_non_crossing(topo, nxt)):
                            continue
                        mv_n = extract_mv_assignment(topo, nxt, fe_n)
                        if any(mv_n.get(e) != mv_post.get(e) for e in (fe_n - fe_pre)):
                            continue
                        revs_n = sum(1 for e in fe_n if mv_n.get(e) != mv_post.get(e))
                        if revs_n > revs_pre:
                            continue
                        rem_n = _remaining_cp_tris(nxt, post_cp)
                        if not _non_moving_order_matches(topo, nxt, post_cp, rem_n):
                            continue
                        eliminates = _states_match_by_stack(nxt, post_cp)
                        if followed_by_lock and eliminates:
                            continue
                        shrunk_cp: Optional[FoldStep] = None
                        if not eliminates:
                            active_mv = {
                                e: mv_post[e]
                                for e in fe_post
                                if (e not in fe_n) or (mv_n.get(e) != mv_post[e])
                            }
                            marks = _extract_folded_crease_segments(
                                topo, nxt, active_mv, design.subgrid, split_overlaps=False
                            )
                            if not marks:
                                continue
                            rem_mov = tuple(sorted(rem_n)) if rem_n else cp_st.moved_tri_ids
                            shrunk_cp = replace(cp_st, moved_tri_ids=rem_mov, crease_segments=marks)
                        cand_key = (
                            0 if eliminates else 1,
                            -(len(fe_n) - len(fe_pre)),
                            -len(mov),
                            ft_pri[ft],
                            k,
                            p,
                            sgn,
                            0 if fv else 1,
                            -1 if zd is None else zd,
                            mov,
                        )
                        if best is not None and cand_key >= best[0]:
                            continue
                        pref_step = _make_elementary_fold_step(
                            k, p, sgn, fv, sub_f, mov, ft, zd, design.subgrid
                        )
                        best = (cand_key, pref_step, shrunk_cp, list(nxt))
        if best is None:
            break
        peeled_any = True
        _, pref_step, shrunk_cp, nxt_st = best
        if shrunk_cp is None:
            steps[cp_idx:cp_idx + 1] = [pref_step]
            break
        steps[cp_idx:cp_idx + 1] = [pref_step, shrunk_cp]
        states[cp_idx + 1:cp_idx + 2] = [nxt_st, list(post_cp)]
        cp_idx += 1
    return peeled_any, cp_idx


def _dir8_2x(dx: int, dy: int) -> int:
    """Exact 8-way direction index (0..7 in 45-degree CCW steps) on the Coxeter grid."""
    if dx > 0 and dy == 0:
        return 0
    if dx > 0 and dy > 0:
        return 1
    if dx == 0 and dy > 0:
        return 2
    if dx < 0 and dy > 0:
        return 3
    if dx < 0 and dy == 0:
        return 4
    if dx < 0 and dy < 0:
        return 5
    if dx == 0 and dy < 0:
        return 6
    return 7


def _peel_monotone_sub_cp_steps(
    topo: SheetTopology,
    design: PuzzleDesign,
    steps: List[FoldStep],
    states: List[List[TriangleState]],
    anchor_tri: int,
    cp_idx: int,
) -> Tuple[bool, int]:
    """Use bounded monotone Kawasaki+Maekawa sub-CP search to peel elementary or weave_tuck sequences."""
    if design.subgrid != 1 or steps[cp_idx].fold_type != "cp_collapse":
        return False, cp_idx
    cp_st = steps[cp_idx]
    pre_cp = states[cp_idx]
    post_cp = states[cp_idx + 1]
    fe_pre = extract_folded_edges(topo, pre_cp)
    fe_post = extract_folded_edges(topo, post_cp)
    if len(fe_post) > 84 or len(fe_post) <= len(fe_pre) + 4:
        return False, cp_idx
    mv_post = extract_mv_assignment(topo, post_cp, fe_post)
    true_anc = next(
        (
            t
            for t in range(topo.num_tris)
            if post_cp[t].verts_2x == topo.init_verts_2x[t] and post_cp[t].nz == 1
        ),
        anchor_tri,
    )

    v_inc: Dict[Tuple[int, int], Set[int]] = defaultdict(set)
    for e in fe_post:
        t1, _ = topo.edges[e]
        ia, ib = topo.edge_v_idx_t1[e]
        va, vb = topo.init_verts_2x[t1][ia], topo.init_verts_2x[t1][ib]
        v_inc[va].add(e)
        v_inc[vb].add(e)

    def _other_v(e: int, v: Tuple[int, int]) -> Tuple[int, int]:
        t1, _ = topo.edges[e]
        ia, ib = topo.edge_v_idx_t1[e]
        va, vb = topo.init_verts_2x[t1][ia], topo.init_verts_2x[t1][ib]
        return vb if va == v else va

    junctions: Set[Tuple[int, int]] = set()
    for v, inc in v_inc.items():
        if len(inc) == 2:
            e1, e2 = tuple(inc)
            o1, o2 = _other_v(e1, v), _other_v(e2, v)
            if (o1[0] - v[0]) + (o2[0] - v[0]) == 0 and (o1[1] - v[1]) + (o2[1] - v[1]) == 0:
                continue
        junctions.add(v)

    visited_e: Set[int] = set()
    segments: List[FrozenSet[int]] = []
    for e in sorted(fe_post):
        if e in visited_e:
            continue
        seg = {e}
        visited_e.add(e)
        stack = [e]
        while stack:
            ce = stack.pop()
            t1, _ = topo.edges[ce]
            ia, ib = topo.edge_v_idx_t1[ce]
            for v in (topo.init_verts_2x[t1][ia], topo.init_verts_2x[t1][ib]):
                if v not in junctions:
                    for nb in sorted(v_inc[v]):
                        if nb not in visited_e:
                            visited_e.add(nb)
                            seg.add(nb)
                            stack.append(nb)
        segments.append(frozenset(seg))

    n_seg = len(segments)
    if n_seg > 48:
        return False, cp_idx
    seg_of = {e: si for si, seg in enumerate(segments) for e in seg}
    int_juncs = sorted(
        v for v in junctions if 0 < v[0] < 2 * topo.grid_w and 0 < v[1] < 2 * topo.grid_h
    )
    if len(int_juncs) > 16:
        return False, cp_idx

    j_segs: Dict[Tuple[int, int], List[int]] = {}
    j_valid_masks: Dict[Tuple[int, int], List[int]] = {}
    for v in int_juncs:
        inc_s = sorted({seg_of[e] for e in v_inc[v]})
        if len(inc_s) > 8:
            return False, cp_idx
        j_segs[v] = inc_s
        valid: List[int] = []
        for mask in range(1 << len(inc_s)):
            chosen_e = [
                e
                for bi, si in enumerate(inc_s)
                if (mask >> bi) & 1
                for e in (v_inc[v] & segments[si])
            ]
            if not chosen_e:
                valid.append(mask)
                continue
            if len(chosen_e) % 2 == 1:
                continue
            ms = sum(1 for e in chosen_e if mv_post[e] == "M")
            if abs(ms - (len(chosen_e) - ms)) != 2:
                continue
            dirs = sorted(
                _dir8_2x(_other_v(e, v)[0] - v[0], _other_v(e, v)[1] - v[1]) for e in chosen_e
            )
            diffs = [(dirs[(i + 1) % len(dirs)] - dirs[i]) % 8 for i in range(len(dirs))]
            if sum(diffs[0::2]) == 4 and sum(diffs[1::2]) == 4:
                valid.append(mask)
        j_valid_masks[v] = valid

    seg_juncs: List[List[Tuple[int, int]]] = [[] for _ in range(n_seg)]
    for v, inc_s in j_segs.items():
        for si in inc_s:
            seg_juncs[si].append(v)

    assign: List[Optional[int]] = [1 if seg <= fe_pre else None for seg in segments]
    sols: List[FrozenSet[int]] = []
    nodes = [0]

    def _bt(idx: int) -> None:
        if len(sols) >= 96 or nodes[0] >= 4000:
            return
        while idx < n_seg and assign[idx] is not None:
            idx += 1
        if idx == n_seg:
            fz = frozenset(e for si, val in enumerate(assign) if val for e in segments[si])
            if fe_pre < fz < fe_post:
                sols.append(fz)
            return
        nodes[0] += 1
        for val in (0, 1):
            assign[idx] = val
            ok = True
            for v in seg_juncs[idx]:
                inc_s = j_segs[v]
                if not any(
                    all(assign[si] is None or ((m >> bi) & 1) == assign[si] for bi, si in enumerate(inc_s))
                    for m in j_valid_masks[v]
                ):
                    ok = False
                    break
            if ok:
                _bt(idx + 1)
        assign[idx] = None

    _bt(0)
    if not sols:
        return False, cp_idx

    valid_mids: List[Tuple[int, Tuple[int, ...], FrozenSet[int], List[TriangleState]]] = []
    seen_fz: Set[FrozenSet[int]] = set()
    for fz in sorted(sols, key=lambda s: (len(s), sorted(s))):
        if fz in seen_fz:
            continue
        seen_fz.add(fz)
        mid = _inherit_intermediate_state(topo, fz, true_anc, post_cp)
        if mid is None or extract_folded_edges(topo, mid) != fz:
            continue
        mv_pm = _remaining_cp_tris(pre_cp, mid)
        if not mv_pm or not _non_moving_order_matches(topo, pre_cp, mid, mv_pm):
            continue
        valid_mids.append((len(fz), tuple(sorted(fz)), fz, mid))
    if not valid_mids:
        return False, cp_idx

    def _build_shrunk_cp(
        st_a: Sequence[TriangleState],
        st_b: Sequence[TriangleState],
        fe_b: FrozenSet[int],
    ) -> Optional[FoldStep]:
        fe_a = extract_folded_edges(topo, st_a)
        mv_a = extract_mv_assignment(topo, st_a, fe_a)
        mv_b = extract_mv_assignment(topo, st_b, fe_b)
        active = {e: mv_b[e] for e in fe_b if (e not in fe_a) or (mv_a.get(e) != mv_b[e])}
        marks = _extract_folded_crease_segments(topo, st_a, active, design.subgrid, split_overlaps=False)
        if not marks:
            return None
        rem = _remaining_cp_tris(st_a, st_b)
        if not rem:
            return None
        return replace(cp_st, moved_tri_ids=tuple(sorted(rem)), crease_segments=marks)

    best_split: Optional[Tuple[Tuple[Any, ...], bool, List[FoldStep], List[List[TriangleState]], int]] = None

    # A. Try peeling elementary or weave_tuck tail (mid -> post_cp), preferring smallest residual fe_mid.
    for fe_len, fz_key, fz, mid in valid_mids:
        rem_tail = len(fe_post) - fe_len
        if best_split is not None and fe_len > best_split[0][0]:
            break
        shrunk_cp = _build_shrunk_cp(pre_cp, mid, fz)
        if shrunk_cp is None:
            continue
        tail_steps: Optional[List[FoldStep]] = None
        tail_states: Optional[List[List[TriangleState]]] = None

        if rem_tail <= 24:
            elem = _decompose_elementary_cp_search(topo, design, fe_post, False, true_anc, post_cp, mid)
            if elem is not None:
                e_steps, e_states = elem
                if (
                    len(e_states) == len(e_steps) + 1
                    and _states_equal(e_states[0], mid)
                    and _states_equal(e_states[-1], post_cp)
                    and all(
                        check_mesh_isometry(topo, s)
                        and check_non_crossing(topo, s)
                        and _in_bounds(s, topo.grid_w, topo.grid_h)
                        for s in e_states[1:-1]
                    )
                ):
                    tail_steps, tail_states = e_steps, e_states[1:]

        if tail_steps is None:
            tail_lines = _project_crease_lines(topo, mid, fe_post - fz)
            if len(tail_lines) == 1:
                ((kind, param), _), = tail_lines.items()
                mov_ids = tuple(sorted(_remaining_cp_tris(mid, post_cp)))
                if 4 <= len(mov_ids) < topo.num_tris and true_anc not in mov_ids:
                    signs = {
                        1 if eval_side_4x(kind, param, *mid[t].pos_4x) > 0 else -1
                        for t in mov_ids
                        if eval_side_4x(kind, param, *mid[t].pos_4x) != 0
                    }
                    if len(signs) == 1 and _non_moving_order_matches(topo, mid, post_cp, set(mov_ids)):
                        sign = next(iter(signs))
                        is_sub = _is_actual_subset_fold(mid, kind, param, sign, mov_ids)
                        active_w = {e: mv_post[e] for e in (fe_post - fz)}
                        segs_w = _extract_folded_crease_segments(
                            topo, mid, active_w, design.subgrid, split_overlaps=False
                        )
                        if segs_w:
                            pols = {mv_post[e] for e in (fe_post - fz)}
                            val_w = "V" in pols and "M" not in pols
                            side_name = _side_word(kind, sign)
                            dir_word = "forward" if val_w else "behind"
                            line_s = _line_label(kind, param, design.subgrid)
                            w_step = FoldStep(
                                step_index=0,
                                kind=kind,
                                param=param,
                                move_sign=sign,
                                valley=val_w,
                                is_subset=is_sub,
                                moved_tri_ids=mov_ids,
                                description=(
                                    f"Fold {side_name} {'flap' if is_sub else 'strip'} {dir_word} "
                                    f"across {line_s} and tuck between front and back layers."
                                ),
                                fold_type="weave_tuck",
                                crease_segments=segs_w,
                            )
                            tail_steps = [w_step]
                            tail_states = [list(post_cp)]

        if tail_steps is not None and tail_states is not None:
            cand_key = (fe_len, 0, len(tail_steps), fz_key)
            if best_split is None or cand_key < best_split[0]:
                best_split = (
                    cand_key,
                    False,
                    [shrunk_cp, *tail_steps],
                    [mid, *tail_states],
                    cp_idx,
                )

    # B. Try peeling elementary head (pre_cp -> mid), preferring largest fe_mid (smallest residual fe_post - fe_mid).
    for fe_len, fz_key, fz, mid in reversed(valid_mids):
        head_added = fe_len - len(fe_pre)
        rem_fe = len(fe_post) - fe_len
        if head_added > 24:
            continue
        if best_split is not None and (len(fe_post) - head_added) > best_split[0][0]:
            continue
        shrunk_cp = _build_shrunk_cp(mid, post_cp, fe_post)
        if shrunk_cp is None:
            continue
        elem = _decompose_elementary_cp_search(topo, design, fz, False, true_anc, mid, pre_cp)
        if elem is None:
            continue
        e_steps, e_states = elem
        if not (
            len(e_states) == len(e_steps) + 1
            and _states_equal(e_states[0], pre_cp)
            and _states_equal(e_states[-1], mid)
            and all(
                check_mesh_isometry(topo, s)
                and check_non_crossing(topo, s)
                and _in_bounds(s, topo.grid_w, topo.grid_h)
                for s in e_states[1:-1]
            )
        ):
            continue
        # Residual CP edge count is len(fe_pre) + rem_fe = len(fe_post) - head_added
        cand_key = (len(fe_post) - head_added, 1, len(e_steps), fz_key)
        if best_split is None or cand_key < best_split[0]:
            best_split = (
                cand_key,
                True,
                [*e_steps, shrunk_cp],
                [*e_states[1:], list(post_cp)],
                cp_idx + len(e_steps),
            )

    if best_split is None:
        return False, cp_idx
    _, _, new_steps, new_states, new_cp_idx = best_split
    steps[cp_idx:cp_idx + 1] = new_steps
    states[cp_idx + 1:cp_idx + 2] = new_states
    return True, new_cp_idx


def _prepend_flat_precreases_if_needed(
    topo: SheetTopology,
    orig_step: FoldStep,
    steps: List[FoldStep],
    states: List[List[TriangleState]],
) -> None:
    """Ensure any guide retaining a cp_collapse starts with flat-sheet pre-crease steps."""
    if (
        not steps
        or not states
        or not any(s.fold_type == "cp_collapse" for s in steps)
        or any(s.fold_type == "precrease" for s in steps)
        or not _is_flat_guide_state(topo, states[0])
        or not orig_step.crease_segments
    ):
        return
    segs = orig_step.crease_segments
    orth_segs = tuple(s for s in segs if abs(s[0][0] - s[1][0]) < 1e-6 or abs(s[0][1] - s[1][1]) < 1e-6)
    diag_segs = tuple(s for s in segs if abs(s[0][0] - s[1][0]) >= 1e-6 and abs(s[0][1] - s[1][1]) >= 1e-6)
    pre_steps: List[FoldStep] = []
    pre_states: List[List[TriangleState]] = []
    flat0 = list(states[0])
    if orth_segs and diag_segs:
        pre_steps.append(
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
        pre_states.append(list(flat0))
        pre_steps.append(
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
        pre_states.append(list(flat0))
    else:
        pre_steps.append(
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
        pre_states.append(list(flat0))
    steps[0:0] = pre_steps
    states[0:0] = pre_states


def _reduce_residual_cp_collapses(
    topo: SheetTopology,
    design: PuzzleDesign,
    steps: List[FoldStep],
    states: List[List[TriangleState]],
    anchor_tri: int,
    is_cyclic: bool,
    step_tw: int,
    step_th: int,
) -> None:
    """Iteratively peel suffixes and prefixes and run bounded elementary search on residual cp_collapse steps."""
    if is_cyclic:
        return
    cp_idx = 0
    while cp_idx < len(steps):
        st = steps[cp_idx]
        cp_m = st.compound_params or {}
        if (
            st.fold_type != "cp_collapse"
            or cp_m.get("swivel_sides")
            or cp_m.get("staged_strip")
            or cp_m.get("use_cp_pockets")
            or cp_m.get("strip_waypoints")
        ):
            cp_idx += 1
            continue

        for _round in range(4):
            if steps[cp_idx].fold_type != "cp_collapse":
                break
            changed = False
            pre_cp = states[cp_idx]
            is_flat_pre = all(ts.z == 0 for ts in pre_cp)
            followed_by_lock = (
                cp_idx + 1 < len(steps)
                and bool((steps[cp_idx + 1].compound_params or {}).get("locking_packet"))
            )

            # 1. Peel clean trailing elementary suffixes (including from flat pre_cp;
            #    never insert a step between cp_collapse and a locking_packet tuck).
            if not followed_by_lock:
                if _peel_cp_collapse_suffixes(
                    topo, steps, states, anchor_tri, cp_idx=cp_idx, subgrid=design.subgrid
                ):
                    changed = True
                    if steps[cp_idx].fold_type != "cp_collapse":
                        break

            # 2. Peel additional clean elementary prefixes off the residual cp_collapse.
            cp_st = steps[cp_idx]
            pre_cp = states[cp_idx]
            post_cp = states[cp_idx + 1]
            fe_post = extract_folded_edges(topo, post_cp)
            mov_set = set(cp_st.moved_tri_ids)
            stat_anchor = next((t for t in range(topo.num_tris) if t not in mov_set), anchor_tri)
            pref = _decompose_sequential_cp_prefix(
                topo,
                design,
                fe_post,
                False,
                stat_anchor,
                post_cp,
                pre_cp,
                cp_st.compound_params,
                step_tw,
                step_th,
                min_moved=4,
            )
            if pref is not None:
                p_steps, p_states = pref
                if (
                    len(p_states) == len(p_steps) + 1
                    and _states_equal(p_states[0], pre_cp)
                    and _states_equal(p_states[-1], post_cp)
                    and all(
                        check_mesh_isometry(topo, s)
                        and check_non_crossing(topo, s)
                        and _in_bounds(s, topo.grid_w, topo.grid_h)
                        for s in p_states[1:-1]
                    )
                ):
                    res_cps = [idx for idx, ps in enumerate(p_steps) if ps.fold_type == "cp_collapse"]
                    shrinks = (
                        not res_cps
                        or (
                            len(res_cps) == 1
                            and len(p_steps[res_cps[0]].moved_tri_ids) < len(cp_st.moved_tri_ids)
                        )
                    )
                    if shrinks and not (followed_by_lock and not res_cps):
                        steps[cp_idx:cp_idx + 1] = p_steps
                        states[cp_idx + 1:cp_idx + 2] = p_states[1:]
                        if not res_cps:
                            cp_idx += len(p_steps) - 1
                            changed = True
                            break
                        cp_idx += res_cps[0]
                        changed = True

            # 2b. Peel elementary / weave_tuck heads or tails discovered via exact
            #     monotone Kawasaki+Maekawa sub-CP search (before small corner peels
            #     that can hide larger multi-step tail decompositions).
            if (
                steps[cp_idx].fold_type == "cp_collapse"
                and not followed_by_lock
                and not all(ts.z == 0 for ts in states[cp_idx])
            ):
                peeled_sub, cp_idx = _peel_monotone_sub_cp_steps(
                    topo, design, steps, states, anchor_tri, cp_idx
                )
                if peeled_sub:
                    changed = True
                    if steps[cp_idx].fold_type != "cp_collapse":
                        break

            # 2c. Peel zero-new-reversal elementary prefixes (e.g., corner folds or
            #     multi-layer strip prefixes whose triangles move again later).
            if steps[cp_idx].fold_type == "cp_collapse":
                peeled_zr, cp_idx = _peel_cp_collapse_zero_rev_prefixes(
                    topo, design, steps, states, anchor_tri, cp_idx, followed_by_lock
                )
                if peeled_zr:
                    changed = True
                    if steps[cp_idx].fold_type != "cp_collapse":
                        break

            # 3. Retry residual swivel pleat split if suffix/prefix peeling exposed one.
            if (
                steps[cp_idx].fold_type == "cp_collapse"
                and design.subgrid == 1
                and not all(ts.z == 0 for ts in states[cp_idx])
            ):
                split = _split_residual_swivel_pleat(
                    topo, steps[cp_idx], states[cp_idx], states[cp_idx + 1]
                )
                if split is not None:
                    steps[cp_idx:cp_idx + 1] = split[0]
                    states[cp_idx + 1:cp_idx + 2] = split[1][1:]
                    cp_idx += len(split[0]) - 1
                    changed = True
                    break

            if not changed:
                break

        # 4. Bounded elementary search on a shrunk multi-layer residual cp_collapse.
        if steps[cp_idx].fold_type == "cp_collapse":
            cp_st = steps[cp_idx]
            pre_cp = states[cp_idx]
            post_cp = states[cp_idx + 1]
            followed_by_lock = (
                cp_idx + 1 < len(steps)
                and bool((steps[cp_idx + 1].compound_params or {}).get("locking_packet"))
            )
            if (
                not followed_by_lock
                and not all(ts.z == 0 for ts in pre_cp)
                and len(cp_st.moved_tri_ids) <= (3 * topo.num_tris) // 4
            ):
                fe_post = extract_folded_edges(topo, post_cp)
                mov_set = set(cp_st.moved_tri_ids)
                stat_anchor = next((t for t in range(topo.num_tris) if t not in mov_set), anchor_tri)
                elem = _decompose_elementary_cp_search(
                    topo, design, fe_post, False, stat_anchor, post_cp, pre_cp
                )
                if elem is not None:
                    e_steps, e_states = elem
                    if (
                        len(e_states) == len(e_steps) + 1
                        and _states_equal(e_states[0], pre_cp)
                        and _states_equal(e_states[-1], post_cp)
                        and all(
                            check_mesh_isometry(topo, s)
                            and check_non_crossing(topo, s)
                            and _in_bounds(s, topo.grid_w, topo.grid_h)
                            for s in e_states[1:-1]
                        )
                    ):
                        steps[cp_idx:cp_idx + 1] = e_steps
                        states[cp_idx + 1:cp_idx + 2] = e_states[1:]
                        cp_idx += len(e_steps) - 1

        cp_idx += 1


def _cp_plan_cost(steps: Sequence[FoldStep]) -> Tuple[int, int, int, int]:
    """Deterministic cost tuple for comparing candidate CP decompositions (smaller is better)."""
    res_cps = [s for s in steps if s.fold_type == "cp_collapse"]
    has_staged = any(
        bool(
            (s.compound_params or {}).get("staged_strip")
            or (s.compound_params or {}).get("strip_waypoints")
        )
        for s in res_cps
    )
    return (
        sum(len(s.moved_tri_ids) for s in res_cps),
        0 if has_staged else 1,
        sum(len(s.crease_segments or ()) for s in res_cps),
        len(res_cps),
    )


def _stage_bounded_strip_prefix_on_cp(
    topo: SheetTopology,
    design: PuzzleDesign,
    steps: List[FoldStep],
    states: List[List[TriangleState]],
    anchor_tri: int,
    *,
    max_reversals: int = 4,
    min_reduction: int = 24,
) -> bool:
    """Try staging one full H/V strip fold before an eligible residual cp_collapse.

    Allows up to `max_reversals` local pre-crease reversals (matching `_stage_pleat_strip`
    honesty rules) only when doing so shrinks the residual `cp_collapse` by at least
    `min_reduction` moving triangles while preserving exact non-moving stack order.
    """
    if design.subgrid != 1:
        return False
    for cp_idx, cp_st in enumerate(steps):
        if cp_st.fold_type != "cp_collapse":
            continue
        cp_m = cp_st.compound_params or {}
        if (
            cp_m.get("is_cyclic")
            or cp_m.get("swivel_sides")
            or cp_m.get("staged_strip")
            or cp_m.get("use_cp_pockets")
            or cp_m.get("strip_waypoints")
        ):
            continue
        followed_by_lock = (
            cp_idx + 1 < len(steps)
            and bool((steps[cp_idx + 1].compound_params or {}).get("locking_packet"))
        )
        if followed_by_lock:
            continue
        pre_cp = states[cp_idx]
        if not all(ts.z == 0 for ts in pre_cp):
            continue
        post_cp = states[cp_idx + 1]
        fe_pre = extract_folded_edges(topo, pre_cp)
        fe_post = extract_folded_edges(topo, post_cp)
        if len(fe_post) <= len(fe_pre) + 8:
            continue
        mv_post = extract_mv_assignment(topo, post_cp, fe_post)
        mov_cp = set(cp_st.moved_tri_ids)
        stat_anchor = next((t for t in range(topo.num_tris) if t not in mov_cp), anchor_tri)
        max_mov = (3 * topo.num_tris) // 8

        best: Optional[Tuple[Tuple[Any, ...], FoldStep, FoldStep, List[TriangleState]]] = None
        for k, p in _pending_lines(topo, pre_cp, fe_post - fe_pre):
            if k not in ("H", "V"):
                continue
            for sgn in (-1, 1):
                cands = _compute_subset_flap_candidates_for_valleys(
                    topo, pre_cp, k, p, sgn, (True, False), include_subset=False
                )
                for val, flaps in cands.items():
                    for is_sub, mov in flaps:
                        if is_sub or len(mov) < 24 or len(mov) > max_mov or stat_anchor in mov:
                            continue
                        mset = set(mov)
                        if any(
                            (a in mset) != (b in mset) and e not in fe_post
                            for e, (a, b) in enumerate(topo.edges)
                        ):
                            continue
                        nxt = apply_fold_to_subset(pre_cp, mov, k, p, val)
                        if not (
                            _in_bounds(nxt, topo.grid_w, topo.grid_h)
                            and check_mesh_isometry(topo, nxt)
                            and check_non_crossing(topo, nxt)
                        ):
                            continue
                        fe_n = extract_folded_edges(topo, nxt)
                        if not (fe_pre < fe_n < fe_post):
                            continue
                        mv_n = extract_mv_assignment(topo, nxt, fe_n)
                        revs_new = sum(1 for e in (fe_n - fe_pre) if mv_n.get(e) != mv_post.get(e))
                        if revs_new > max_reversals:
                            continue
                        rem_n = _remaining_cp_tris(nxt, post_cp)
                        if len(rem_n) > len(mov_cp) - min_reduction:
                            continue
                        if not _non_moving_order_matches(topo, nxt, post_cp, rem_n):
                            continue
                        changed_rem = {e: pol for e, pol in mv_post.items() if mv_n.get(e) != pol}
                        marks_rem = _extract_folded_crease_segments(
                            topo, nxt, changed_rem, design.subgrid, split_overlaps=False
                        )
                        if not marks_rem:
                            continue
                        pref_step = _make_elementary_fold_step(
                            k, p, sgn, val, False, mov, "simple", None, design.subgrid
                        )
                        if revs_new > 0:
                            pref_step = replace(
                                pref_step,
                                description=pref_step.description + " Fold the whole strip now, even where pre-creases reverse.",
                            )
                        shrunk_cp = replace(
                            cp_st,
                            moved_tri_ids=tuple(sorted(rem_n)),
                            crease_segments=marks_rem,
                        )
                        cand_key = (
                            len(rem_n),
                            revs_new,
                            -len(mov),
                            k,
                            p,
                            sgn,
                            0 if val else 1,
                            mov,
                        )
                        if best is None or cand_key < best[0]:
                            best = (cand_key, pref_step, shrunk_cp, list(nxt))
        if best is not None:
            _, pref_step, shrunk_cp, nxt_st = best
            steps[cp_idx:cp_idx + 1] = [pref_step, shrunk_cp]
            states[cp_idx + 1:cp_idx + 2] = [nxt_st, list(post_cp)]
            return True
    return False


def _make_flat_turn_over_step(
    sheet_w: int,
    sheet_h: int,
    num_tris: int,
    rot_k: int = 0,
) -> FoldStep:
    """Create a turn-over step worded cleanly for flipping a flat pre-creased sheet."""
    dim_s = f"{sheet_w}×{sheet_h}"
    rot_k_mod = rot_k % 4
    if rot_k_mod == 0:
        desc = (
            f"Turn over: Flip the pre-creased {dim_s} sheet left-to-right (180°) "
            f"so the next folds rise face-up."
        )
    elif rot_k_mod == 1:
        desc = (
            f"Turn over: Flip the pre-creased {dim_s} sheet left-to-right, then "
            f"rotate 90° clockwise (diagonal flip) so the next folds rise face-up."
        )
    elif rot_k_mod == 2:
        desc = (
            f"Turn over: Flip the pre-creased {dim_s} sheet top-to-bottom (180°) "
            f"so the next folds rise face-up."
        )
    else:
        desc = (
            f"Turn over: Flip the pre-creased {dim_s} sheet left-to-right, then "
            f"rotate 90° counter-clockwise (diagonal flip) so the next folds rise face-up."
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


def _hoist_flat_turn_over_sequence(
    topo: SheetTopology,
    design: PuzzleDesign,
    steps: Sequence[FoldStep],
    states: Sequence[List[TriangleState]],
    final_state: Sequence[TriangleState],
    *,
    is_last_design_step: bool = True,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    """Hoist a trailing 180-degree turn_over to right after flat pre-creasing so complex
    collapses (`cp_collapse` / `miter_squash`) fold face-up onto the solved picture."""
    first_act = 0
    while first_act < len(steps) and steps[first_act].fold_type == "precrease":
        first_act += 1
    if first_act == 0 or first_act >= len(steps):
        return None
    if not _is_flat_guide_state(topo, states[first_act]):
        return None

    act_steps = steps[first_act:]
    needs_hoist = False
    for idx_rel, st in enumerate(act_steps):
        cp_m = st.compound_params or {}
        if (
            cp_m.get("strip_waypoints")
            or cp_m.get("swivel_sides")
            or cp_m.get("use_cp_pockets")
            or cp_m.get("staged_strip")
        ):
            return None
        if st.fold_type not in (
            "simple",
            "flap",
            "pocket_tuck",
            "inside_reverse",
            "weave_tuck",
            "cp_collapse",
            "miter_squash",
        ):
            return None
        if st.fold_type in ("cp_collapse", "miter_squash"):
            post = states[first_act + idx_rel + 1]
            mov = set(st.moved_tri_ids)
            stat = [t for t in range(topo.num_tris) if t not in mov]
            if stat and mov:
                z_counts: Dict[int, int] = defaultdict(int)
                for t in stat:
                    z_counts[post[t].z] += 1
                z_anchor = min(z_counts.keys(), key=lambda z_val: (-z_counts[z_val], z_val))
                below_cnt = sum(1 for t in mov if post[t].z < z_anchor)
                if below_cnt * 2 >= len(mov):
                    needs_hoist = True
    if not needs_hoist:
        return None

    aligned_end = states[-1]
    a_v = tuple((-vx, vy) for vx, vy in aligned_end[0].verts_2x)
    f_v = final_state[0].verts_2x
    du = (f_v[1][0] - f_v[0][0], f_v[1][1] - f_v[0][1])
    rot_k = -1
    for k in range(4):
        r0 = _rot90_2x(a_v[0][0], a_v[0][1], k)
        r1 = _rot90_2x(a_v[1][0], a_v[1][1], k)
        if (r1[0] - r0[0], r1[1] - r0[1]) == du:
            rot_k = k
            break
    if rot_k < 0:
        return None
    r0 = _rot90_2x(a_v[0][0], a_v[0][1], rot_k)
    exact_dx = f_v[0][0] - r0[0]
    exact_dy = f_v[0][1] - r0[1]

    def _transform_state(st: Sequence[TriangleState], sx: int, sy: int) -> List[TriangleState]:
        max_z = max(ts.z for ts in st)
        out: List[TriangleState] = []
        for ts in st:
            nv = tuple(
                (_rot90_2x(-vx, vy, rot_k)[0] + sx, _rot90_2x(-vx, vy, rot_k)[1] + sy)
                for vx, vy in ts.verts_2x
            )
            rp = _rot90_2x(-ts.pos_4x[0], ts.pos_4x[1], rot_k)
            np4 = (rp[0] + 2 * sx, rp[1] + 2 * sy)
            out.append(TriangleState(ts.tri_id, nv, np4, max_z - ts.z, -ts.nz))  # type: ignore[arg-type]
        return out

    raw_flat = _transform_state(states[first_act], 0, 0)
    flat_dx = -min(p[0] for ts in raw_flat for p in ts.verts_2x)
    flat_dy = -min(p[1] for ts in raw_flat for p in ts.verts_2x)

    shift_candidates: List[Tuple[int, int]] = [(exact_dx, exact_dy)]
    if is_last_design_step and (flat_dx, flat_dy) != (exact_dx, exact_dy):
        shift_candidates.append((flat_dx, flat_dy))

    chosen_shift: Optional[Tuple[int, int]] = None
    t_states: List[List[TriangleState]] = []
    for sx, sy in shift_candidates:
        cand_states = [_transform_state(st, sx, sy) for st in states[first_act:]]
        if all(
            _in_bounds(st, topo.grid_w, topo.grid_h)
            and check_mesh_isometry(topo, st)
            and check_non_crossing(topo, st)
            for st in cand_states
        ):
            chosen_shift = (sx, sy)
            t_states = cand_states
            break
    if chosen_shift is None:
        return None
    use_dx, use_dy = chosen_shift

    if not (
        _states_equal_up_to_translation(t_states[-1], final_state)
        if is_last_design_step
        else _states_equal(t_states[-1], final_state)
    ):
        return None
    if not _is_rigid_d4_isometry(states[first_act], t_states[0], expect_flipped=True):
        return None

    def _transform_line(kind: str, param: int) -> Tuple[str, int]:
        if kind == "V":
            p0, p1 = (2 * param, 0), (2 * param, 2)
        elif kind == "H":
            p0, p1 = (0, 2 * param), (2, 2 * param)
        elif kind == "D1":
            p0, p1 = (2 * param, 0), (2 * param + 2, 2)
        else:
            p0, p1 = (2 * param, 0), (2 * param - 2, 2)
        q0 = (_rot90_2x(-p0[0], p0[1], rot_k)[0] + use_dx, _rot90_2x(-p0[0], p0[1], rot_k)[1] + use_dy)
        q1 = (_rot90_2x(-p1[0], p1[1], rot_k)[0] + use_dx, _rot90_2x(-p1[0], p1[1], rot_k)[1] + use_dy)
        ddx, ddy = q1[0] - q0[0], q1[1] - q0[1]
        if ddx == 0:
            return "V", q0[0] // 2
        if ddy == 0:
            return "H", q0[1] // 2
        if ddx == ddy:
            return "D1", (q0[0] - q0[1]) // 2
        return "D2", (q0[0] + q0[1]) // 2

    new_steps: List[FoldStep] = list(steps[:first_act])
    new_states: List[List[TriangleState]] = [list(s) for s in states[:first_act + 1]]

    tw_f, th_f = _state_visual_dims(states[first_act], design.subgrid)
    new_steps.append(_make_flat_turn_over_step(tw_f, th_f, topo.num_tris, rot_k))
    new_states.append(t_states[0])

    for i_rel, old_s in enumerate(act_steps):
        pre_t = t_states[i_rel]
        post_t = t_states[i_rel + 1]
        if old_s.fold_type in ("simple", "flap", "pocket_tuck", "inside_reverse"):
            if old_s.kind not in ("V", "H", "D1", "D2") or not old_s.moved_tri_ids:
                return None
            nk, np_ = _transform_line(old_s.kind, old_s.param)
            mov = old_s.moved_tri_ids
            signs = {
                1 if eval_side_4x(nk, np_, *pre_t[t].pos_4x) > 0 else -1
                for t in mov
                if eval_side_4x(nk, np_, *pre_t[t].pos_4x) != 0
            }
            if len(signs) != 1:
                return None
            nsgn = next(iter(signs))
            nval = not old_s.valley
            nsub = _is_actual_subset_fold(pre_t, nk, np_, nsgn, mov)
            ntuck: Optional[int] = None
            nft = old_s.fold_type
            if nft in ("pocket_tuck", "inside_reverse"):
                uz = sorted({ts.z for ts in pre_t})
                mset = set(mov)
                for cand_z in uz:
                    cand_post = apply_fold_to_subset(pre_t, mov, nk, np_, nval, nft, cand_z)
                    if not _states_match_by_stack(cand_post, post_t):
                        continue
                    if nft == "pocket_tuck":
                        if not verify_pocket_tuck(topo, pre_t, post_t, mset, cand_z, nval):
                            continue
                    elif not verify_inside_reverse(topo, pre_t, post_t, mset, cand_z):
                        continue
                    ntuck = cand_z
                    break
                if ntuck is None:
                    return None
            else:
                nft = "flap" if nsub else "simple"
                if not _states_match_by_stack(apply_fold_to_subset(pre_t, mov, nk, np_, nval), post_t):
                    return None
            ns = _make_elementary_fold_step(nk, np_, nsgn, nval, nsub, mov, nft, ntuck, design.subgrid)
            if "Fold the whole strip now" in old_s.description:
                ns = replace(
                    ns,
                    description=ns.description + " Fold the whole strip now, even where pre-creases reverse.",
                )
            if old_s.compound_params and old_s.compound_params.get("locking_packet"):
                fe_pre = extract_folded_edges(topo, pre_t)
                fe_post = extract_folded_edges(topo, post_t)
                new_es = fe_post - fe_pre
                tuck_segs = _extract_folded_crease_segments(
                    topo,
                    pre_t,
                    {e: ("V" if nval else "M") for e in new_es},
                    design.subgrid,
                )
                side_w = _side_word(nk, nsgn)
                ns = replace(
                    ns,
                    description=(
                        f"Lift the pocket, fold the {side_w} strip across "
                        f"{_line_label(nk, np_, design.subgrid)} and slide it between the layers."
                    ),
                    compound_params=dict(old_s.compound_params),
                    crease_segments=tuck_segs or None,
                )
                if (
                    new_steps
                    and new_steps[-1].fold_type == "cp_collapse"
                    and " strip open." in new_steps[-1].description
                ):
                    tw_m, th_m = _state_visual_dims(pre_t, design.subgrid)
                    new_steps[-1] = replace(
                        new_steps[-1],
                        description=(
                            f"Collapse the marked creases into a {tw_m}×{th_m} "
                            f"{'square' if tw_m == th_m else 'rectangle'}. Leave the {side_w} strip open."
                        ),
                    )
            new_steps.append(ns)
            new_states.append(post_t)
        elif old_s.fold_type == "weave_tuck":
            if old_s.kind not in ("V", "H", "D1", "D2") or not old_s.moved_tri_ids:
                return None
            nk, np_ = _transform_line(old_s.kind, old_s.param)
            mov = old_s.moved_tri_ids
            signs = {
                1 if eval_side_4x(nk, np_, *pre_t[t].pos_4x) > 0 else -1
                for t in mov
                if eval_side_4x(nk, np_, *pre_t[t].pos_4x) != 0
            }
            if len(signs) != 1:
                return None
            nsgn = next(iter(signs))
            nval = not old_s.valley
            nsub = _is_actual_subset_fold(pre_t, nk, np_, nsgn, mov)
            exp = apply_fold_to_subset(pre_t, mov, nk, np_, nval)
            if any(
                post_t[t].verts_2x != exp[t].verts_2x
                or post_t[t].pos_4x != exp[t].pos_4x
                or post_t[t].nz != exp[t].nz
                for t in range(topo.num_tris)
            ):
                return None
            if not _non_moving_order_matches(topo, pre_t, post_t, set(mov)):
                return None
            dir_w = "forward" if nval else "behind"
            desc = (
                f"Fold the {_side_word(nk, nsgn)} flap {dir_w} across "
                f"{_line_label(nk, np_, design.subgrid)} and weave between the layers."
            )
            ns = replace(
                old_s,
                kind=nk,
                param=np_,
                move_sign=nsgn,
                valley=nval,
                is_subset=nsub,
                description=desc,
                crease_segments=None,
            )
            new_steps.append(ns)
            new_states.append(post_t)
        elif old_s.fold_type in ("cp_collapse", "miter_squash"):
            mv_pre = extract_mv_assignment(topo, pre_t)
            mv_post = extract_mv_assignment(topo, post_t)
            changed = {e: pol for e, pol in mv_post.items() if mv_pre.get(e) != pol}
            marks = _extract_folded_crease_segments(
                topo, pre_t, changed, design.subgrid, split_overlaps=False
            )
            if not marks:
                return None
            if old_s.fold_type == "miter_squash":
                nval = not old_s.valley
                nk, np_, nsgn = old_s.kind, old_s.param, old_s.move_sign
                ndesc = old_s.description
                if old_s.kind in ("V", "H", "D1", "D2"):
                    nk, np_ = _transform_line(old_s.kind, old_s.param)
                    signs = {
                        1 if eval_side_4x(nk, np_, *pre_t[t].pos_4x) > 0 else -1
                        for t in old_s.moved_tri_ids
                        if eval_side_4x(nk, np_, *pre_t[t].pos_4x) != 0
                    }
                    if len(signs) == 1:
                        nsgn = next(iter(signs))
                    dir_w = "forward" if nval else "behind"
                    ndesc = (
                        f"Collapse the {_side_word(nk, nsgn)} miter {dir_w} across "
                        f"{_line_label(nk, np_, design.subgrid)} and squash-fold flat."
                    )
                ns = replace(
                    old_s,
                    kind=nk,
                    param=np_,
                    move_sign=nsgn,
                    valley=nval,
                    description=ndesc,
                    crease_segments=marks,
                )
            else:
                ns = replace(old_s, crease_segments=marks)
            new_steps.append(ns)
            new_states.append(post_t)
        else:
            return None

    return new_steps, new_states


def _decompose_cp_step(
    topo: SheetTopology,
    design: PuzzleDesign,
    orig_step: FoldStep,
    init_state: Sequence[TriangleState],
    final_state: Sequence[TriangleState],
    *,
    is_last_design_step: bool = True,
) -> Tuple[List[FoldStep], List[List[TriangleState]]]:
    cp = orig_step.compound_params or {}
    fe = frozenset(int(e) for e in cp.get("folded_edges", ()))  # type: ignore[union-attr]
    is_cyclic = bool(cp.get("is_cyclic", False))
    step_tw, step_th = _state_visual_dims(final_state, design.subgrid)

    if not fe:
        aligned_fallback = list(final_state)
        steps, states = _decompose_phased_precrease(
            topo,
            design,
            orig_step,
            aligned_fallback,
            init_state,
            step_target_w=step_tw,
            step_target_h=step_th,
        )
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
    corridor_miter = False
    stacked_pocket = False
    best_residual = None
    for decomposer in (
        _decompose_cyclic_pinwheel,
        _decompose_miter_windmill,
        _decompose_blintz_cross,
        _decompose_hybrid_corner_miter,
        lambda t, d, f, c, a, al, i: _decompose_sequential_cp_prefix(
            t,
            d,
            f,
            c,
            a,
            al,
            i,
            orig_step.compound_params,
            step_target_w=step_tw,
            step_target_h=step_th,
        ),
        _decompose_elementary_cp_search,
    ):
        if stacked_pocket and decomposer is _decompose_hybrid_corner_miter:
            continue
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
                residual = [s for s in c_steps if s.fold_type == "cp_collapse"]
                if not residual:
                    if decomposer is _decompose_hybrid_corner_miter:
                        # Full crossing diagonals can form a corridor even
                        # when the blintz planner found no valid sequence.
                        by_line, _, _, diags = _group_creases_by_line(topo, fe)
                        corridor_miter = len(diags) >= 2 and all(
                            check_kawasaki(topo, frozenset(by_line[line])) for line in diags
                        )
                    chosen = cand
                    break
                # A partial prefix cannot establish that it preserves a
                # stacked blintz pocket. Otherwise prefer smaller collapses,
                # breaking ties by the number of marked crease segments.
                cost = (sum(len(s.moved_tri_ids) for s in residual),
                        sum(len(s.crease_segments or ()) for s in residual))
                if not stacked_pocket and (best_residual is None or cost < best_residual):
                    chosen = cand
                    best_residual = cost
                    stacked_pocket = (decomposer is _decompose_blintz_cross
                                      and _has_stacked_blintz_tips(topo, c_states[-2]))

    alt_phased: Optional[Tuple[List[FoldStep], List[List[TriangleState]]]] = None
    if chosen is None:
        chosen = _decompose_phased_precrease(
            topo,
            design,
            orig_step,
            aligned_state,
            init_state,
            step_target_w=step_tw,
            step_target_h=step_th,
        )

        if not is_cyclic and design.subgrid == 1:
            split = _split_locking_tuck(topo, chosen[0][-1], chosen[1][-2], aligned_state, anchor_tri)
            if split is not None:
                chosen[0][-1:] = split[0]
                chosen[1][-1:] = split[1][1:]
            else:
                alt_phased = (list(chosen[0]), [list(st) for st in chosen[1]])
                staged = _stage_pleat_strip(
                    topo, design, fe, is_cyclic, anchor_tri, aligned_state, init_state,
                    orig_step.compound_params, step_tw, step_th,
                )
                if staged is not None:
                    if (
                        len(staged[0]) == 2
                        and not (staged[0][1].compound_params or {}).get("strip_waypoints")
                    ):
                        pleat_split = _split_staged_pleat_opening(
                            topo, staged[0][0], staged[1][0], staged[0][1], staged[1][2],
                        )
                        if pleat_split is not None:
                            staged = (pleat_split[0], [staged[1][0], *pleat_split[1]])
                    # Mark the individual layers while the sheet is flat.
                    # After the strip folds over, their crease lines overlap.
                    chosen[0][-1:] = staged[0]
                    chosen[1][-1:] = staged[1][1:]

    steps, states = [], [chosen[1][0]]
    for step, target in zip(chosen[0], chosen[1][1:]):
        if step.fold_type == "miter_squash":
            split = _split_miter(topo, step, states[-1], target, design.subgrid)
            if split is not None:
                steps.extend(split[0])
                states.extend(split[1][1:])
                continue
            if corridor_miter:
                # The strip still passes through the original collapse's pocket.
                step = replace(step, compound_params={"use_cp_pockets": True})
        elif (
            step.fold_type == "cp_collapse"
            and not is_cyclic
            and design.subgrid == 1
            and not (step.compound_params or {}).get("swivel_sides")
            and not (step.compound_params or {}).get("staged_strip")
            and not (step.compound_params or {}).get("use_cp_pockets")
            and not (step.compound_params or {}).get("strip_waypoints")
            and not all(ts.z == 0 for ts in states[-1])
        ):
            split = _split_residual_swivel_pleat(topo, step, states[-1], target)
            if split is not None:
                steps.extend(split[0])
                states.extend(split[1][1:])
                continue
        steps.append(step)
        states.append(target)

    # Option B2 + D1/D2/D3: Iteratively peel trailing suffixes and leading prefixes
    # (plus bounded elementary search on shrunk residuals) across all eligible
    # residual cp_collapse steps, including half-grid (subgrid > 1) and locking_packet CPs.
    _reduce_residual_cp_collapses(
        topo, design, steps, states, anchor_tri, is_cyclic, step_tw, step_th
    )

    # Multi-track comparison: also evaluate un-staged flat-pre suffix peeling and
    # bounded single-strip prefix staging; keep whichever valid track minimizes residual cp_collapse.
    if not is_cyclic and design.subgrid == 1:
        cand_tracks: List[Tuple[List[FoldStep], List[List[TriangleState]]]] = []
        if alt_phased is not None:
            a_steps = list(alt_phased[0])
            a_states = [list(s) for s in alt_phased[1]]
            _reduce_residual_cp_collapses(
                topo, design, a_steps, a_states, anchor_tri, is_cyclic, step_tw, step_th
            )
            cand_tracks.append((a_steps, a_states))
            b_steps = list(a_steps)
            b_states = [list(s) for s in a_states]
            if _stage_bounded_strip_prefix_on_cp(topo, design, b_steps, b_states, anchor_tri):
                _reduce_residual_cp_collapses(
                    topo, design, b_steps, b_states, anchor_tri, is_cyclic, step_tw, step_th
                )
                cand_tracks.append((b_steps, b_states))
        if any(s.fold_type == "cp_collapse" for s in steps):
            c_steps = list(steps)
            c_states = [list(s) for s in states]
            if _stage_bounded_strip_prefix_on_cp(topo, design, c_steps, c_states, anchor_tri):
                _reduce_residual_cp_collapses(
                    topo, design, c_steps, c_states, anchor_tri, is_cyclic, step_tw, step_th
                )
                cand_tracks.append((c_steps, c_states))
        best_cost = _cp_plan_cost(steps)
        for t_steps, t_states in cand_tracks:
            if (
                len(t_states) == len(t_steps) + 1
                and _states_equal(t_states[0], init_state)
                and _states_equal(t_states[-1], aligned_state)
                and _cp_plan_cost(t_steps) < best_cost
            ):
                steps, states = t_steps, t_states
                best_cost = _cp_plan_cost(steps)

    _prepend_flat_precreases_if_needed(topo, orig_step, steps, states)

    # Whole-sequence early turn_over hoisting: when a trailing 180-degree turn_over
    # would follow an underneath or face-down cp_collapse/miter_squash, flip the flat
    # pre-creased sheet once before folding so every step rises face-up onto final_state.
    if not _states_equal(states[-1], final_state) and flipped_180:
        hoisted = _hoist_flat_turn_over_sequence(
            topo,
            design,
            steps,
            states,
            final_state,
            is_last_design_step=is_last_design_step,
        )
        if hoisted is not None:
            steps, states = hoisted

    # Option B1 fallback: when a trailing 180-degree turn_over immediately follows a
    # multi-layer cp_collapse whose moving triangles fold predominantly underneath
    # the stationary block (>= 75%), flip BEFORE cp_collapse whenever the flipped
    # pre-state stays in bounds so the collapse folds face-up directly onto final_state.
    if (
        not (
            _states_equal_up_to_translation(states[-1], final_state)
            if is_last_design_step
            else _states_equal(states[-1], final_state)
        )
        and flipped_180
        and steps
        and steps[-1].fold_type == "cp_collapse"
        and not _is_flat_guide_state(topo, states[-2])
        and (
            not (steps[-1].compound_params or {}).get("staged_strip")
            or str((steps[-1].compound_params or {}).get("cp_template") or "").startswith("asym_coupled_")
        )
        and not (steps[-1].compound_params or {}).get("strip_waypoints")
        and not (steps[-1].compound_params or {}).get("use_cp_pockets")
    ):
        cp_st = steps[-1]
        pre_cp = states[-2]
        post_cp = states[-1]
        mov_cp = set(cp_st.moved_tri_ids)
        stat_cp = [t for t in range(topo.num_tris) if t not in mov_cp]
        if stat_cp and mov_cp:
            z_stat_min = min(post_cp[t].z for t in stat_cp)
            below_cnt = sum(1 for t in mov_cp if post_cp[t].z < z_stat_min)
            if below_cnt * 4 >= len(mov_cp) * 3:
                flip_res = _rigid_align_to_anchor(topo, pre_cp, stat_cp[0], ref_state=final_state)
                if flip_res is not None and flip_res[1]:
                    pre_flipped = flip_res[0]
                    mv_pre_f = extract_mv_assignment(topo, pre_flipped)
                    mv_fin = extract_mv_assignment(topo, final_state)
                    changed_f = {e: pol for e, pol in mv_fin.items() if mv_pre_f.get(e) != pol}
                    marks_f = _extract_folded_crease_segments(
                        topo, pre_flipped, changed_f, design.subgrid, split_overlaps=False
                    )
                    if marks_f:
                        pre_tw, pre_th = _state_visual_dims(pre_cp, design.subgrid)
                        early_to = _reword_intermediate_orientation(
                            _make_turn_over_step(
                                pre_tw, topo.num_tris, True, rot_k, target_h=pre_th
                            )
                        )
                        steps[-1:] = [early_to, replace(cp_st, crease_segments=marks_f)]
                        states[-1:] = [pre_flipped, list(final_state)]

    if not (
        _states_equal_up_to_translation(states[-1], final_state)
        if is_last_design_step
        else _states_equal(states[-1], final_state)
    ):
        steps.append(
            _make_turn_over_step(
                step_tw, topo.num_tris, flipped_180, rot_k, target_h=step_th
            )
        )
        states.append(list(final_state))

    return steps, states


def _packet_macro_anchor_tri(
    topo: SheetTopology,
    init_state: Sequence[TriangleState],
    fe: FrozenSet[int],
) -> Optional[int]:
    active_tris = occupied_virtual_tris(topo, init_state)
    if not active_tris:
        return None
    visited: Set[int] = set()
    macro_comps: List[List[int]] = []
    for vt in sorted(active_tris):
        if vt in visited:
            continue
        comp: List[int] = []
        stack = [vt]
        visited.add(vt)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb, eid in topo.adj[cur]:
                if nb in active_tris and nb not in visited and eid not in fe:
                    visited.add(nb)
                    stack.append(nb)
        macro_comps.append(comp)
    if not macro_comps:
        return None
    anchor_vt = min(max(macro_comps, key=len))
    anchor_pos4 = topo.init_pos_4x[anchor_vt]
    cands = [ts for ts in init_state if ts.pos_4x == anchor_pos4]
    if not cands:
        return None
    return max(cands, key=lambda ts: ts.z).tri_id


def _decompose_packet_cyclic_pinwheel(
    topo: SheetTopology,
    design: PuzzleDesign,
    fe: FrozenSet[int],
    mv_map: Dict[int, str],
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    by_line: Dict[Tuple[str, int], List[int]] = defaultdict(list)
    for eid in fe:
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        lk = _line_key_from_pts_2x(topo.init_verts_2x[t1][ia], topo.init_verts_2x[t1][ib])
        by_line[lk].append(eid)
    vs = sorted(p for k, p in by_line if k == "V")
    hs = sorted(p for k, p in by_line if k == "H")
    if len(vs) != 2 or len(hs) != 2 or any(k in ("D1", "D2") for k, _ in by_line):
        return None
    x0, x1 = vs
    y0, y1 = hs
    ap4 = init_state[anchor_tri].pos_4x
    if not (4 * x0 < ap4[0] < 4 * x1 and 4 * y0 < ap4[1] < 4 * y1):
        return None

    flaps: Dict[str, Tuple[str, int, int]] = {
        "top": ("H", y0, -1),
        "right": ("V", x1, 1),
        "bottom": ("H", y1, 1),
        "left": ("V", x0, -1),
    }
    top_pols = [
        mv_map[e]
        for e in by_line[("H", y0)]
        if e in mv_map and 2 * x0 < (topo.init_verts_2x[topo.edges[e][0]][topo.edge_v_idx_t1[e][0]][0] + topo.init_verts_2x[topo.edges[e][0]][topo.edge_v_idx_t1[e][1]][0]) // 2 < 2 * x1
    ]
    pref_val = (top_pols.count("V") >= top_pols.count("M")) if top_pols else True
    val_order = (pref_val, not pref_val)

    base_cw = ("top", "right", "bottom", "left")
    base_ccw = ("top", "left", "bottom", "right")
    cycles = [
        tuple(seq[(i + off) % 4] for i in range(4))
        for seq in (base_cw, base_ccw)
        for off in range(4)
    ]
    sub = design.subgrid
    corner_name_map = {
        frozenset(("top", "right")): "top-right",
        frozenset(("right", "bottom")): "bottom-right",
        frozenset(("bottom", "left")): "bottom-left",
        frozenset(("left", "top")): "top-left",
    }

    for valley in val_order:
        dir_word = "forward" if valley else "behind"
        fold_word = "Valley-fold" if valley else "Mountain-fold"
        for f0, f1, f2, f3 in cycles:
            cur_state = list(init_state)
            cur_segs: Dict[int, Tuple[Tuple[int, int], Tuple[int, int]]] = {
                e: (
                    topo.init_verts_2x[topo.edges[e][0]][topo.edge_v_idx_t1[e][0]],
                    topo.init_verts_2x[topo.edges[e][0]][topo.edge_v_idx_t1[e][1]],
                )
                for e in fe
            }
            steps: List[FoldStep] = []
            states: List[List[TriangleState]] = [list(init_state)]
            ok = True
            lock_corner = corner_name_map[frozenset((f3, f0))]
            for idx_f, fname in enumerate((f0, f1, f2)):
                kind, param, sgn = flaps[fname]
                moving = tuple(
                    t.tri_id
                    for t in cur_state
                    if eval_side_4x(kind, param, t.pos_4x[0], t.pos_4x[1]) * sgn > 0
                )
                if not moving or len(moving) == topo.num_tris:
                    ok = False
                    break
                nxt = apply_fold_to_subset(cur_state, moving, kind, param, valley=valley)
                if not (
                    check_mesh_isometry(topo, nxt)
                    and check_non_crossing(topo, nxt)
                    and _in_bounds(nxt, topo.grid_w, topo.grid_h)
                ):
                    ok = False
                    break
                next_segs: Dict[int, Tuple[Tuple[int, int], Tuple[int, int]]] = {}
                for e, (pa, pb) in cur_segs.items():
                    ms = eval_side_4x(kind, param, pa[0] + pb[0], pa[1] + pb[1])
                    if ms * sgn > 0:
                        next_segs[e] = (
                            reflect_2x(kind, param, pa[0], pa[1]),
                            reflect_2x(kind, param, pb[0], pb[1]),
                        )
                    else:
                        next_segs[e] = (pa, pb)
                cur_segs = next_segs
                line_s = _line_label(kind, param, sub)
                if idx_f == 0:
                    desc = f"{fold_word} {fname} strip {dir_word} across {line_s}; leave {lock_corner} corner loose for the closing weave."
                else:
                    prev_f = (f0, f1, f2)[idx_f - 1]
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
            if not ok:
                continue

            k3, p3, sgn3 = flaps[f3]
            moved4 = tuple(
                t
                for t in range(topo.num_tris)
                if aligned_state[t].verts_2x != cur_state[t].verts_2x
                or aligned_state[t].nz != cur_state[t].nz
            )
            if not moved4:
                continue
            expected = apply_fold_to_subset(cur_state, moved4, k3, p3, valley)
            if not all(
                aligned_state[t].verts_2x == expected[t].verts_2x
                and aligned_state[t].pos_4x == expected[t].pos_4x
                and aligned_state[t].nz == expected[t].nz
                for t in range(topo.num_tris)
            ):
                continue
            if not _non_moving_order_matches(topo, cur_state, aligned_state, set(moved4)):
                continue

            cur_xs = [x for ts in cur_state for x, _ in ts.verts_2x]
            cur_ys = [y for ts in cur_state for _, y in ts.verts_2x]
            bx0, bx1, by0, by1 = min(cur_xs), max(cur_xs), min(cur_ys), max(cur_ys)
            raw_s3 = [
                (pa, pb, mv_map.get(e, "V" if valley else "M"))
                for e, (pa, pb) in cur_segs.items()
                if _line_key_from_pts_2x(pa, pb) == (k3, p3)
                and bx0 <= pa[0] <= bx1
                and bx0 <= pb[0] <= bx1
                and by0 <= pa[1] <= by1
                and by0 <= pb[1] <= by1
            ]
            merged_s3 = _merge_collinear_2x_core(raw_s3, subgrid=sub, round_digits=None) if raw_s3 else []
            segs_s3 = tuple((a, b, pol or ("V" if valley else "M")) for a, b, pol in merged_s3)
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
    return None


def _decompose_packet_sequential_prefix(
    topo: SheetTopology,
    design: PuzzleDesign,
    orig_step: FoldStep,
    fe: FrozenSet[int],
    mv_map: Dict[int, str],
    anchor_tri: int,
    aligned_state: Sequence[TriangleState],
    init_state: Sequence[TriangleState],
    step_target_w: int,
    step_target_h: int,
) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
    if bool((orig_step.compound_params or {}).get("is_cyclic")):
        return None

    def _rem_moving(st: Sequence[TriangleState]) -> Set[int]:
        return {
            t
            for t in range(topo.num_tris)
            if st[t].verts_2x != aligned_state[t].verts_2x or st[t].nz != aligned_state[t].nz
        }

    cur_state: List[TriangleState] = list(init_state)
    cur_segs: Dict[int, Tuple[Tuple[int, int], Tuple[int, int]]] = {
        e: (
            topo.init_verts_2x[topo.edges[e][0]][topo.edge_v_idx_t1[e][0]],
            topo.init_verts_2x[topo.edges[e][0]][topo.edge_v_idx_t1[e][1]],
        )
        for e in fe
    }
    folded_eids: Set[int] = set()
    steps: List[FoldStep] = []
    states: List[List[TriangleState]] = [list(init_state)]

    for _ in range(16):
        rem_cur = _rem_moving(cur_state)
        if not rem_cur:
            break
        cand_lines: Set[Tuple[str, int]] = set()
        for e, (pa, pb) in cur_segs.items():
            if e not in folded_eids:
                cand_lines.add(_line_key_from_pts_2x(pa, pb))

        best = None
        for k, p in sorted(cand_lines):
            anc_s = eval_side_4x(k, p, *cur_state[anchor_tri].pos_4x)
            if anc_s == 0:
                continue
            sgn = -1 if anc_s > 0 else 1
            mov = tuple(
                ts.tri_id
                for ts in cur_state
                if eval_side_4x(k, p, *ts.pos_4x) * sgn > 0
            )
            if not mov or rem_cur.isdisjoint(mov) or len(mov) == topo.num_tris:
                continue
            for val in (True, False):
                nxt = apply_fold_to_subset(cur_state, mov, k, p, val)
                if not (
                    _in_bounds(nxt, topo.grid_w, topo.grid_h)
                    and check_mesh_isometry(topo, nxt)
                    and check_non_crossing(topo, nxt)
                ):
                    continue
                rem_nxt = _rem_moving(nxt)
                if len(rem_nxt) >= len(rem_cur):
                    continue
                if not _non_moving_order_matches(topo, nxt, aligned_state, rem_nxt):
                    continue
                settled = len(rem_cur) - len(rem_nxt)
                score = (k in ("V", "H"), settled, k == "V", -p, val)
                if best is None or score > best[0]:
                    best = (score, k, p, sgn, val, mov, nxt)
        if best is None:
            break
        _, k_b, p_b, sgn_b, val_b, mov_b, nxt_b = best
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
                description=f"{action} {_side_word(k_b, sgn_b)} {shape_word} {dir_word} across {_line_label(k_b, p_b, design.subgrid)}.",
                fold_type="simple",
            )
        )
        states.append(list(nxt_b))
        cur_state = nxt_b
        next_segs: Dict[int, Tuple[Tuple[int, int], Tuple[int, int]]] = {}
        for e, (pa, pb) in cur_segs.items():
            ms = eval_side_4x(k_b, p_b, pa[0] + pb[0], pa[1] + pb[1])
            if ms == 0 and _line_key_from_pts_2x(pa, pb) == (k_b, p_b):
                folded_eids.add(e)
                next_segs[e] = (pa, pb)
            elif ms * sgn_b > 0:
                next_segs[e] = (
                    reflect_2x(k_b, p_b, pa[0], pa[1]),
                    reflect_2x(k_b, p_b, pb[0], pb[1]),
                )
            else:
                next_segs[e] = (pa, pb)
        cur_segs = next_segs

    if not steps:
        return None
    if _states_match_by_stack(cur_state, aligned_state):
        states[-1] = list(aligned_state)
        return steps, states

    rem_after = _rem_moving(cur_state)
    rem_items = [
        (pa, pb, mv_map.get(e, "V"))
        for e, (pa, pb) in cur_segs.items()
        if e not in folded_eids
    ]
    merged_rem = _merge_collinear_2x_core(rem_items, subgrid=design.subgrid, round_digits=None) if rem_items else []
    segs = tuple((a, b, pol or "V") for a, b, pol in merged_rem)
    if not segs:
        return None
    rem_lines = {_line_key_from_pts_2x(pa, pb) for pa, pb, _ in rem_items}
    if len(rem_lines) == 1 and rem_after:
        k_rem, p_rem = next(iter(rem_lines))
        rem_mov = tuple(sorted(rem_after))
        anc_s = eval_side_4x(k_rem, p_rem, *cur_state[anchor_tri].pos_4x)
        if anc_s != 0:
            sgn_rem = -1 if anc_s > 0 else 1
            val_pref = sum(1 for _, _, pol in rem_items if pol == "V") >= sum(
                1 for _, _, pol in rem_items if pol == "M"
            )
            for val_rem in (val_pref, not val_pref):
                exp = apply_fold_to_subset(cur_state, rem_mov, k_rem, p_rem, val_rem)
                if (
                    all(
                        aligned_state[t].verts_2x == exp[t].verts_2x
                        and aligned_state[t].pos_4x == exp[t].pos_4x
                        and aligned_state[t].nz == exp[t].nz
                        for t in range(topo.num_tris)
                    )
                    and _non_moving_order_matches(topo, cur_state, aligned_state, set(rem_mov))
                ):
                    fold_word_rem = "Valley-fold" if val_rem else "Mountain-fold"
                    steps.append(
                        FoldStep(
                            step_index=0,
                            kind=k_rem,
                            param=p_rem,
                            move_sign=sgn_rem,
                            valley=val_rem,
                            is_subset=_is_actual_subset_fold(
                                cur_state, k_rem, p_rem, sgn_rem, rem_mov
                            ),
                            moved_tri_ids=rem_mov,
                            description=(
                                f"{fold_word_rem} {_side_word(k_rem, sgn_rem)} flap across "
                                f"{_line_label(k_rem, p_rem, design.subgrid)} and tuck into pocket to lock."
                            ),
                            fold_type="weave_tuck",
                            tuck_after_z=None,
                            compound_params=None,
                            crease_segments=segs,
                        )
                    )
                    states.append(list(aligned_state))
                    return steps, states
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
                f"{step_target_w}×{step_target_h} "
                f"{'square' if step_target_w == step_target_h else 'rectangle'}."
            ),
            fold_type="cp_collapse",
            compound_params=orig_step.compound_params,
            crease_segments=segs,
        )
    )
    states.append(list(aligned_state))
    return steps, states


def _decompose_packet_cp_step(
    topo: SheetTopology,
    design: PuzzleDesign,
    orig_step: FoldStep,
    init_state: Sequence[TriangleState],
    final_state: Sequence[TriangleState],
) -> Tuple[List[FoldStep], List[List[TriangleState]]]:
    cp = orig_step.compound_params or {}
    fe = frozenset(int(e) for e in cp.get("folded_edges", ()))  # type: ignore[union-attr]
    is_cyclic = bool(cp.get("is_cyclic", False))
    pkt_w, pkt_h = _state_visual_dims(final_state, design.subgrid)

    if not fe:
        return _decompose_phased_precrease(
            topo,
            design,
            orig_step,
            final_state,
            init_state,
            step_target_w=pkt_w,
            step_target_h=pkt_h,
        )

    sorted_eids = sorted(fe)
    mv_str = str(cp.get("mv_str", ""))
    mv_map = (
        {eid: mv_str[i] for i, eid in enumerate(sorted_eids)}
        if len(mv_str) == len(sorted_eids)
        else {}
    )

    anchor_tri = _packet_macro_anchor_tri(topo, init_state, fe)
    aligned_res = (
        _rigid_align_to_anchor(topo, final_state, anchor_tri, ref_state=init_state)
        if anchor_tri is not None
        else None
    )
    if aligned_res is None:
        aligned_state = list(final_state)
        flipped_180, rot_k = False, 0
    else:
        aligned_state, flipped_180, rot_k = aligned_res

    chosen: Optional[Tuple[List[FoldStep], List[List[TriangleState]]]] = None
    if anchor_tri is not None:
        if is_cyclic:
            cand = _decompose_packet_cyclic_pinwheel(
                topo, design, fe, mv_map, anchor_tri, aligned_state, init_state
            )
            if cand is not None:
                chosen = cand
        if chosen is None:
            cand = _decompose_packet_sequential_prefix(
                topo,
                design,
                orig_step,
                fe,
                mv_map,
                anchor_tri,
                aligned_state,
                init_state,
                pkt_w,
                pkt_h,
            )
            if cand is not None:
                chosen = cand

    if chosen is None:
        chosen = _decompose_phased_precrease(
            topo,
            design,
            orig_step,
            aligned_state,
            init_state,
            step_target_w=pkt_w,
            step_target_h=pkt_h,
        )

    steps = list(chosen[0])
    states = list(chosen[1])
    if not _states_equal(states[-1], final_state):
        steps.append(
            _make_turn_over_step(
                pkt_w, topo.num_tris, flipped_180, rot_k, target_h=pkt_h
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
    if not _states_equal_up_to_translation(guide.states_by_step[-1], design.states_by_step[-1]):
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
        elif step.fold_type in ("simple", "flap", "pocket_tuck", "inside_reverse") and step.kind in ("V", "H", "D1", "D2"):
            if not step.moved_tri_ids:
                return False
            if step.fold_type == "inside_reverse":
                if type(step.tuck_after_z) is not int or step.move_sign not in (-1, 1):
                    return False
                if any(type(t) is not int or not 0 <= t < topo.num_tris for t in step.moved_tri_ids):
                    return False
                moving = set(step.moved_tri_ids)
                side_ids = {t.tri_id for t in prev_st
                            if eval_side_4x(step.kind, step.param, *t.pos_4x) * step.move_sign > 0}
                if (len(moving) != len(step.moved_tri_ids) or not moving <= side_ids
                        or step.is_subset != (moving < side_ids)
                        or not verify_inside_reverse(topo, prev_st, next_st, moving, step.tuck_after_z)):
                    return False
            if step.fold_type == "pocket_tuck" and (
                type(step.tuck_after_z) is not int
                or type(step.move_sign) is not int or step.move_sign not in (-1, 1)
                or any(type(i) is not int or not 0 <= i < topo.num_tris for i in step.moved_tri_ids)
                or len(set(step.moved_tri_ids)) != len(step.moved_tri_ids)
                or any(eval_side_4x(step.kind, step.param, *prev_st[i].pos_4x) * step.move_sign <= 0
                       for i in step.moved_tri_ids)
                or step.is_subset != _is_actual_subset_fold(
                    prev_st, step.kind, step.param, step.move_sign, step.moved_tri_ids
                )
                or not verify_pocket_tuck(
                    topo, prev_st, next_st, set(step.moved_tri_ids), step.tuck_after_z, step.valley
                )
            ):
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
        elif step.fold_type == "weave_tuck" and step.kind in ("V", "H", "D1", "D2"):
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


def _is_flat_guide_state(topo: SheetTopology, state: Sequence[TriangleState]) -> bool:
    return len(state) == topo.num_tris and all(
        ts.verts_2x == topo.init_verts_2x[ts.tri_id] and ts.nz == 1 and ts.z == 0
        for ts in state
    )


def _reword_intermediate_orientation(step: FoldStep) -> FoldStep:
    desc = step.description
    if step.fold_type in ("rotate", "turn_over"):
        if desc.endswith("to frame the completed picture."):
            return replace(step, description=desc[: -len("to frame the completed picture.")] + "for the next fold.")
        if desc.endswith("so the picture faces up."):
            return replace(step, description=desc[: -len("so the picture faces up.")] + "for the next fold.")
    return step


def build_sequential_folding_guide(design: PuzzleDesign) -> SequentialGuide:
    """Build a verified step-by-step folding guide from any `PuzzleDesign`."""
    topo = get_topology(design.sim_grid_w, design.sim_grid_h)
    guide_steps: List[FoldStep] = []
    guide_states: List[List[TriangleState]] = [list(design.states_by_step[0])]
    expanded = False

    for idx, orig_step in enumerate(design.steps):
        st_before = design.states_by_step[idx]
        st_after = design.states_by_step[idx + 1]
        is_last = idx == len(design.steps) - 1

        if orig_step.fold_type == "cp_collapse":
            expanded = True
            stage_mode = str((orig_step.compound_params or {}).get("stage_mode", ""))
            if stage_mode == "packet_collapse" or not _is_flat_guide_state(topo, st_before):
                cp_steps, cp_states = _decompose_packet_cp_step(topo, design, orig_step, st_before, st_after)
            else:
                cp_steps, cp_states = _decompose_cp_step(
                    topo, design, orig_step, st_before, st_after, is_last_design_step=is_last
                )
            if not is_last:
                cp_steps = [_reword_intermediate_orientation(st_i) for st_i in cp_steps]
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
    if any(s.fold_type == "cp_collapse" for s in design.steps):
        fb_steps: List[FoldStep] = []
        fb_states: List[List[TriangleState]] = [list(design.states_by_step[0])]
        for idx, orig_step in enumerate(design.steps):
            st_before = design.states_by_step[idx]
            st_after = design.states_by_step[idx + 1]
            if orig_step.fold_type == "cp_collapse":
                tw, th = _state_visual_dims(st_after, design.subgrid)
                ph_steps, ph_states = _decompose_phased_precrease(
                    topo,
                    design,
                    orig_step,
                    st_after,
                    st_before,
                    step_target_w=tw,
                    step_target_h=th,
                )
                fb_steps.extend(ph_steps)
                fb_states.extend(ph_states[1:])
            else:
                fb_steps.append(replace(orig_step, step_index=0))
                fb_states.append(list(st_after))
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
