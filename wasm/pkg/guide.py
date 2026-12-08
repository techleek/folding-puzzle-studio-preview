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
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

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


def _in_bounds(state: Sequence[TriangleState], sim_grid: int) -> bool:
    g2 = 2 * sim_grid
    return all(
        0 <= vx <= g2 and 0 <= vy <= g2
        for ts in state
        for vx, vy in ts.verts_2x
    )


def _rot90_2x(x: int, y: int, k: int) -> Tuple[int, int]:
    for _ in range(k % 4):
        x, y = -y, x
    return (x, y)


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
        and _in_bounds(aligned, topo.grid_size)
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
            face_z_raw.append(settled[0])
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
        and _in_bounds(st, topo.grid_size)
    ):
        return None
    return st


def _extract_folded_crease_segments(
    topo: SheetTopology,
    state_before: Sequence[TriangleState],
    edge_mv: Dict[int, str],
    subgrid: int,
) -> Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]:
    """Merge collinear crease segments using `state_before`'s current folded 2D coordinates."""
    if not edge_mv:
        return ()
    groups: Dict[Tuple[int, int, int, str], List[Tuple[int, int, Tuple[int, int], Tuple[int, int]]]] = defaultdict(list)

    for eid, pol in edge_mv.items():
        t1, _ = topo.edges[eid]
        ia, ib = topo.edge_v_idx_t1[eid]
        pa = state_before[t1].verts_2x[ia]
        pb = state_before[t1].verts_2x[ib]
        if pa == pb:
            continue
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

    scale = float(2 * max(1, subgrid))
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
                        (cur_p0[0] / scale, cur_p0[1] / scale),
                        (cur_p1[0] / scale, cur_p1[1] / scale),
                        pol,
                    )
                )
                cur_t0, cur_t1, cur_p0, cur_p1 = t0, t1, _, p1
        merged.append(
            (
                (cur_p0[0] / scale, cur_p0[1] / scale),
                (cur_p1[0] / scale, cur_p1[1] / scale),
                pol,
            )
        )

    merged.sort(key=lambda s: (s[2], s[0][0], s[0][1], s[1][0], s[1][1]))
    return tuple(merged)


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
) -> FoldStep:
    if flipped_180:
        desc = f"Turn over: Flip the folded {target_size}×{target_size} packet over (180°) so the picture faces up."
    else:
        desc = f"Orient packet: Rotate the folded {target_size}×{target_size} packet to frame the completed picture."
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
        compound_params=None,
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
    by_line: Dict[Tuple[str, int], Set[int]] = defaultdict(set)
    for eid in fe:
        by_line[_edge_line_key(topo, eid)].add(eid)

    vs = sorted(p for k, p in by_line if k == "V")
    hs = sorted(p for k, p in by_line if k == "H")
    if len(vs) != 2 or len(hs) != 2 or any(k not in ("V", "H") for k, _ in by_line):
        return None
    x0, x1 = vs
    y0, y1 = hs

    acx = sum(v[0] for v in topo.init_verts_2x[anchor_tri]) / 3.0
    acy = sum(v[1] for v in topo.init_verts_2x[anchor_tri]) / 3.0
    if not (2 * x0 < acx < 2 * x1 and 2 * y0 < acy < 2 * y1):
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
        if not (check_mesh_isometry(topo, nxt) and check_non_crossing(topo, nxt) and _in_bounds(nxt, topo.grid_size)):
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
            is_subset=True,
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
    by_line: Dict[Tuple[str, int], Set[int]] = defaultdict(set)
    for eid in fe:
        by_line[_edge_line_key(topo, eid)].add(eid)

    vs = sorted(p for k, p in by_line if k == "V")
    hs = sorted(p for k, p in by_line if k == "H")
    diag_edges = [e for (k, _), es in by_line.items() if k in ("D1", "D2") for e in es]
    if len(vs) != 2 or len(hs) != 2 or not diag_edges:
        return None
    x0, x1 = vs
    y0, y1 = hs

    acx = sum(v[0] for v in topo.init_verts_2x[anchor_tri]) / 3.0
    acy = sum(v[1] for v in topo.init_verts_2x[anchor_tri]) / 3.0
    if not (2 * x0 < acx < 2 * x1 and 2 * y0 < acy < 2 * y1):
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
                is_subset=False,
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
                is_subset=(fold_t == "miter_squash"),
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
    by_line: Dict[Tuple[str, int], Set[int]] = defaultdict(set)
    for eid in fe:
        by_line[_edge_line_key(topo, eid)].add(eid)

    diags = sorted(lk for lk in by_line if lk[0] in ("D1", "D2"))
    hs = sorted(lk for lk in by_line if lk[0] == "H")
    vs = sorted(lk for lk in by_line if lk[0] == "V")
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
                is_subset=False,
                moved_tri_ids=moved,
                description=f"{action} {_side_word(k, sgn)} corner {dir_word} across {_line_label(k, par, sub)}.",
                fold_type="simple",
            )
        )
        states.append(nxt_state)
        cur_fe = set(nxt_fe)
        cur_state = nxt_state

    # Now attempt sequential box folds on the protruding tips of the Blintz Base `cur_state`
    x0, x1 = vs[0][1], vs[1][1]
    y0, y1 = hs[0][1], hs[1][1]
    box_lines = [("H", y0, -1), ("H", y1, +1), ("V", x0, -1), ("V", x1, +1)]
    mv_aligned = extract_mv_assignment(topo, aligned_state, fe)

    def _try_box_sequence(start_state: List[TriangleState]) -> Optional[Tuple[List[FoldStep], List[List[TriangleState]]]]:
        # Sort box lines by average z distance to anchor in aligned_state
        def _box_key(item: Tuple[str, int, int]) -> Tuple[float, str, int]:
            k, par, sgn = item
            zs = [
                aligned_state[t].z
                for t in range(topo.num_tris)
                if eval_side_4x(k, par, start_state[t].pos_4x[0], start_state[t].pos_4x[1]) * sgn > 0
            ]
            return (abs((sum(zs) / len(zs)) - anc_z) if zs else 0.0, k, par)

        ordered_box = sorted(box_lines, key=_box_key)
        b_steps: List[FoldStep] = []
        b_states: List[List[TriangleState]] = []
        s_now = start_state
        for step_num, (k, par, sgn) in enumerate(ordered_box):
            moving = tuple(
                ts.tri_id
                for ts in s_now
                if eval_side_4x(k, par, ts.pos_4x[0], ts.pos_4x[1]) * sgn > 0
            )
            if not moving:
                return None
            # Try valley vs mountain fold that brings moving tris to their aligned positions cleanly
            candidates: List[Tuple[int, bool, List[TriangleState]]] = []
            for val in (True, False):
                cand = apply_fold_to_subset(s_now, moving, k, par, valley=val)
                if (
                    check_mesh_isometry(topo, cand)
                    and check_non_crossing(topo, cand)
                    and _in_bounds(cand, topo.grid_size)
                ):
                    z_err = sum(
                        abs((cand[t].z - aligned_state[t].z))
                        for t in moving
                    )
                    candidates.append((z_err, val, cand))
            if not candidates:
                return None
            candidates.sort(key=lambda item: item[0])
            _, chosen_val, nxt = candidates[0]

            # On final box step, verify it reaches aligned_state's exact 2D positions and normals
            if step_num == len(ordered_box) - 1:
                if any(
                    nxt[t].verts_2x != aligned_state[t].verts_2x or nxt[t].nz != aligned_state[t].nz
                    for t in range(topo.num_tris)
                ):
                    return None
                if _states_equal(nxt, aligned_state):
                    fold_t = "simple"
                    action = "Valley-fold" if chosen_val else "Mountain-fold"
                    dir_word = "forward" if chosen_val else "behind"
                    desc = f"{action} {_side_word(k, sgn)} tip {dir_word} across {_line_label(k, par, sub)}."
                    segs: Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...] = ()
                    out_state = nxt
                else:
                    # Inter-layer tuck locks final blintz tip into exact aligned_state layer order
                    fe_now = extract_folded_edges(topo, s_now)
                    mv_now = extract_mv_assignment(topo, s_now, fe_now)
                    active_mv = {
                        e: mv_aligned[e]
                        for e in fe
                        if (e not in fe_now) or (mv_now.get(e) != mv_aligned[e])
                    }
                    segs = _extract_folded_crease_segments(topo, s_now, active_mv, sub)
                    fold_t = "weave_tuck"
                    dir_word = "forward" if chosen_val else "behind"
                    desc = (
                        f"Fold {_side_word(k, sgn)} tip {dir_word} across {_line_label(k, par, sub)} "
                        f"and tuck between front and back layers."
                    )
                    out_state = list(aligned_state)
            else:
                fold_t = "simple"
                action = "Valley-fold" if chosen_val else "Mountain-fold"
                dir_word = "forward" if chosen_val else "behind"
                desc = f"{action} {_side_word(k, sgn)} tip {dir_word} across {_line_label(k, par, sub)}."
                segs = ()
                out_state = nxt

            b_steps.append(
                FoldStep(
                    step_index=0,
                    kind=k,
                    param=par,
                    move_sign=sgn,
                    valley=chosen_val,
                    is_subset=(fold_t != "simple"),
                    moved_tri_ids=moving,
                    description=desc,
                    fold_type=fold_t,
                    crease_segments=segs,
                )
            )
            b_states.append(out_state)
            s_now = out_state
        return b_steps, b_states

    box_res = _try_box_sequence(cur_state)
    if box_res is not None:
        b_steps, b_states = box_res
        steps.extend(b_steps)
        states.extend(b_states)
        return steps, states

    # Fallback after clean Blintz Base: fold all remaining box creases in a single guided step
    remaining_edges = {e: mv_aligned[e] for e in (fe - cur_fe)}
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
            is_subset=True,
            moved_tri_ids=moved_rem,
            description=(
                f"Fold all remaining box corners together along the M/V lines "
                f"to form the {design.target_size}×{design.target_size} square."
            ),
            fold_type="miter_squash",
            crease_segments=segs_rem,
        )
    )
    states.append(list(aligned_state))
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
                f"the {design.target_size}×{design.target_size} square."
            ),
            fold_type="cp_collapse",
            compound_params=orig_step.compound_params,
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
                    and _in_bounds(st, topo.grid_size)
                    for st in c_states
                )
            ):
                chosen = cand
                break

    if chosen is None:
        chosen = _decompose_phased_precrease(topo, design, orig_step, aligned_state, init_state)

    steps, states = chosen
    if not _states_equal(states[-1], final_state):
        steps.append(_make_turn_over_step(design.target_size, topo.num_tris, flipped_180))
        states.append(list(final_state))

    # Avoid emitting rot_k unused warning
    _ = rot_k
    return steps, states


def verify_sequential_guide(design: PuzzleDesign, guide: SequentialGuide) -> bool:
    """Independently verify that every intermediate state of `guide` is valid and non-crossing."""
    if not guide.steps or len(guide.states_by_step) != len(guide.steps) + 1:
        return False
    if not _states_equal(guide.states_by_step[0], design.states_by_step[0]):
        return False
    if not _states_equal(guide.states_by_step[-1], design.states_by_step[-1]):
        return False

    topo = get_topology(design.sim_grid)
    for st in guide.states_by_step:
        if len(st) != topo.num_tris:
            return False
        if not (
            check_mesh_isometry(topo, st)
            and check_non_crossing(topo, st)
            and _in_bounds(st, design.sim_grid)
        ):
            return False

    for idx, step in enumerate(guide.steps, 1):
        if step.step_index != idx:
            return False
        if step.fold_type == "precrease":
            if not _states_equal(guide.states_by_step[idx - 1], guide.states_by_step[idx]):
                return False
        elif step.fold_type == "turn_over":
            fe_prev = extract_folded_edges(topo, guide.states_by_step[idx - 1])
            fe_next = extract_folded_edges(topo, guide.states_by_step[idx])
            if fe_prev != fe_next:
                return False

    return True


def build_sequential_folding_guide(design: PuzzleDesign) -> SequentialGuide:
    """Build a verified step-by-step folding guide from any `PuzzleDesign`."""
    topo = get_topology(design.sim_grid)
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
            guide_steps.append(
                FoldStep(
                    step_index=0,
                    kind=orig_step.kind,
                    param=orig_step.param,
                    move_sign=orig_step.move_sign,
                    valley=orig_step.valley,
                    is_subset=orig_step.is_subset,
                    moved_tri_ids=orig_step.moved_tri_ids,
                    description=act_desc,
                    fold_type=orig_step.fold_type,
                    tuck_after_z=orig_step.tuck_after_z,
                    compound_params=orig_step.compound_params,
                    crease_segments=orig_step.crease_segments,
                )
            )
            guide_states.append(list(st_after))
        else:
            guide_steps.append(
                FoldStep(
                    step_index=0,
                    kind=orig_step.kind,
                    param=orig_step.param,
                    move_sign=orig_step.move_sign,
                    valley=orig_step.valley,
                    is_subset=orig_step.is_subset,
                    moved_tri_ids=orig_step.moved_tri_ids,
                    description=orig_step.description,
                    fold_type=orig_step.fold_type,
                    tuck_after_z=orig_step.tuck_after_z,
                    compound_params=orig_step.compound_params,
                    crease_segments=orig_step.crease_segments,
                )
            )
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
