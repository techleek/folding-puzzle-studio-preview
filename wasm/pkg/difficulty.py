"""Adversarial deductive difficulty scorer & visual clue analyzer for FoldingPuzzle.

Evaluates each generated puzzle through the eyes of a solver rather than counting
structural features alone:
  1. Visual Clue Analyzer (`analyze_visual_clues`): classifies every interior sheet
     edge into forced color clues (`front<->back`, discontinuous picture seams),
     zero-cue stealth creases (`gray<->gray`, `back<->back`, continuous `front`),
     and decoy color boundaries (`front<->gray` or `back<->gray` that remain flat).
  2. Blind Greedy Human Solver (`simulate_greedy_human_solver`): attempts to solve
     the unfolded sheet using whole-packet straight folds guided only by visual
     clues, intact picture continuity, and exact whole-packet exposure invariants.
     Detects both intuitive solvability (`easy`/`medium`) and unintended simple-fold
     shortcuts on `hard`/`expert`/`master` candidates.
  3. Calibrated Deductive Difficulty Scorer (`evaluate_deductive_difficulty`):
     combines solver resistance, clue stealth, decoy density, fragmentation,
     orientations, and structural technique depth into a 0-100 rating & grade.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Set, Tuple

from .cp_solver import extract_folded_edges
from .engine import SheetTopology, TriangleState, get_topology

if TYPE_CHECKING:
    from .engine import PuzzleDesign


# Dihedral symmetry group D4 as 2x2 integer matrices (r00, r01, r10, r11)
_D4_MATS: Tuple[Tuple[int, int, int, int], ...] = (
    (1, 0, 0, 1),    # 0: identity (det +1)
    (0, -1, 1, 0),   # 1: rot90 (det +1)
    (-1, 0, 0, -1),  # 2: rot180 (det +1)
    (0, 1, -1, 0),   # 3: rot270 (det +1)
    (-1, 0, 0, 1),   # 4: reflect V (det -1)
    (1, 0, 0, -1),   # 5: reflect H (det -1)
    (0, 1, 1, 0),    # 6: reflect D1 (det -1)
    (0, -1, -1, 0),  # 7: reflect D2 (det -1)
)
_MAT_TO_IDX: Dict[Tuple[int, int, int, int], int] = {m: idx for idx, m in enumerate(_D4_MATS)}


def _mat_mul(
    a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]
) -> Tuple[int, int, int, int]:
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
    )


_D4_MUL: Tuple[Tuple[int, ...], ...] = tuple(
    tuple(_MAT_TO_IDX[_mat_mul(a, b)] for b in _D4_MATS) for a in _D4_MATS
)
_D4_INV: Tuple[int, ...] = tuple(_MAT_TO_IDX[(m[0], m[2], m[1], m[3])] for m in _D4_MATS)
_D4_DET: Tuple[int, ...] = tuple(m[0] * m[3] - m[1] * m[2] for m in _D4_MATS)
_KIND_REF_IDX: Dict[str, int] = {"V": 4, "H": 5, "D1": 6, "D2": 7}
_KIND_REF_TABLE: Dict[str, Tuple[int, ...]] = {
    kind: tuple(_D4_MUL[ref_idx][i] for i in range(8))
    for kind, ref_idx in _KIND_REF_IDX.items()
}


def _infer_d4_from_verts(
    v_from: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]],
    v_to: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]],
) -> int:
    u1 = (v_from[1][0] - v_from[0][0], v_from[1][1] - v_from[0][1])
    u2 = (v_from[2][0] - v_from[0][0], v_from[2][1] - v_from[0][1])
    w1 = (v_to[1][0] - v_to[0][0], v_to[1][1] - v_to[0][1])
    w2 = (v_to[2][0] - v_to[0][0], v_to[2][1] - v_to[0][1])
    for idx, (a, b, c, d) in enumerate(_D4_MATS):
        if (a * u1[0] + b * u1[1], c * u1[0] + d * u1[1]) == w1 and (
            a * u2[0] + b * u2[1],
            c * u2[0] + d * u2[1],
        ) == w2:
            return idx
    raise ValueError("Triangle pair is not related by a rigid D4 isometry.")


def _verts2x_to_pos4x(
    verts_2x: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]],
) -> Tuple[int, int]:
    v0, v1, v2 = verts_2x
    d01 = (v0[0] - v1[0]) ** 2 + (v0[1] - v1[1]) ** 2
    d12 = (v1[0] - v2[0]) ** 2 + (v1[1] - v2[1]) ** 2
    d20 = (v2[0] - v0[0]) ** 2 + (v2[1] - v0[1]) ** 2
    if d01 > d12 and d01 > d20:
        a, b, c = v0, v1, v2
    elif d12 > d01 and d12 > d20:
        a, b, c = v1, v2, v0
    else:
        a, b, c = v2, v0, v1
    return ((a[0] + b[0] + 2 * c[0]) // 2, (a[1] + b[1] + 2 * c[1]) // 2)


@dataclass(frozen=True)
class VisualClueReport:
    """Breakdown of visual crease giveaways, stealth folds, and decoy seams."""

    true_creases: int
    forced_clue_edges: int
    front_back_clue_edges: int
    picture_seam_edges: int
    clue_reveal_ratio: float
    stealth_creases: int
    stealth_crease_ratio: float
    decoy_seams: int

    def to_dict(self) -> Dict[str, object]:
        return {
            "true_creases": self.true_creases,
            "forced_clue_edges": self.forced_clue_edges,
            "front_back_clue_edges": self.front_back_clue_edges,
            "picture_seam_edges": self.picture_seam_edges,
            "clue_reveal_ratio": round(self.clue_reveal_ratio, 4),
            "stealth_creases": self.stealth_creases,
            "stealth_crease_ratio": round(self.stealth_crease_ratio, 4),
            "decoy_seams": self.decoy_seams,
        }


@dataclass(frozen=True)
class HumanSolverReport:
    """Result of blind whole-packet greedy search trying to solve the puzzle."""

    greedy_solved: bool
    simple_shortcut_steps: Optional[int]
    nodes_explored: int
    backtracks: int
    dead_end_traps: int
    requires_advanced_technique: bool
    has_simple_shortcut: bool

    def to_dict(self) -> Dict[str, object]:
        return {
            "greedy_solved": self.greedy_solved,
            "simple_shortcut_steps": self.simple_shortcut_steps,
            "nodes_explored": self.nodes_explored,
            "backtracks": self.backtracks,
            "dead_end_traps": self.dead_end_traps,
            "requires_advanced_technique": self.requires_advanced_technique,
            "has_simple_shortcut": self.has_simple_shortcut,
        }


@dataclass(frozen=True)
class DeductiveDifficultyReport:
    """Combined adversarial deductive difficulty rating (0-100) and breakdown."""

    visual_clues: VisualClueReport
    solver: HumanSolverReport
    deductive_score: float
    difficulty_grade: str
    has_simple_shortcut: bool

    def to_dict(self) -> Dict[str, object]:
        return {
            "deductive_score": round(self.deductive_score, 2),
            "difficulty_grade": self.difficulty_grade,
            "has_simple_shortcut": self.has_simple_shortcut,
            "visual_clues": self.visual_clues.to_dict(),
            "solver": self.solver.to_dict(),
        }


def grade_deductive_score(score: float) -> str:
    """Map a 0-100 deductive difficulty score into a human-readable tier grade."""
    if score < 25.0:
        return "Gentle"
    if score < 42.0:
        return "Moderate"
    if score < 58.0:
        return "Tricky"
    if score < 74.0:
        return "Devious"
    if score < 88.0:
        return "Fiendish"
    return "Grandmaster"


def analyze_visual_clues_raw(
    topo: SheetTopology,
    front_map: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    back_ids: Set[int],
    final_state: Sequence[TriangleState],
) -> VisualClueReport:
    """Classify all interior sheet edges by visual cue strength vs. ground-truth creases."""
    true_creases = extract_folded_edges(topo, final_state)
    front_set = set(front_map.keys())
    back_set = set(back_ids)

    forced_clue_edges = 0
    front_back_clue_edges = 0
    picture_seam_edges = 0
    stealth_creases = 0
    decoy_seams = 0

    for eid, (t1, t2) in enumerate(topo.edges):
        r1 = 1 if t1 in front_set else (2 if t1 in back_set else 0)
        r2 = 1 if t2 in front_set else (2 if t2 in back_set else 0)
        is_crease = eid in true_creases

        is_fb = (r1 == 1 and r2 == 2) or (r1 == 2 and r2 == 1)
        is_seam = False
        if r1 == 1 and r2 == 1:
            if len(set(front_map[t1]) & set(front_map[t2])) < 2:
                is_seam = True

        if is_fb or is_seam:
            if is_crease:
                forced_clue_edges += 1
                if is_fb:
                    front_back_clue_edges += 1
                else:
                    picture_seam_edges += 1
        elif r1 == r2:
            if is_crease:
                stealth_creases += 1
        else:
            if not is_crease:
                decoy_seams += 1

    denom = max(1, len(true_creases))
    return VisualClueReport(
        true_creases=len(true_creases),
        forced_clue_edges=forced_clue_edges,
        front_back_clue_edges=front_back_clue_edges,
        picture_seam_edges=picture_seam_edges,
        clue_reveal_ratio=round(forced_clue_edges / denom, 4),
        stealth_creases=stealth_creases,
        stealth_crease_ratio=round(stealth_creases / denom, 4),
        decoy_seams=decoy_seams,
    )


def analyze_visual_clues(design: PuzzleDesign) -> VisualClueReport:
    """Compute visual clue giveaway, stealth crease, and decoy seam metrics for a puzzle."""
    topo = get_topology(design.sim_grid)
    return analyze_visual_clues_raw(
        topo,
        design.front_tri_to_target,
        design.back_tri_ids,
        design.states_by_step[-1],
    )


def simulate_greedy_human_solver(
    design: PuzzleDesign,
    beam_width: int = 10,
    max_depth: int = 8,
    max_nodes: int = 55,
) -> HumanSolverReport:
    """Run a blind whole-packet human-strategy search without access to `design.steps`.

    Guides search purely by:
      - Unfolded visual boundaries (`clue_line_weight`) and picture continuity
        (`intact_front_edges` cannot be torn apart).
      - Dominant picture anchor alignment (`best_f`, `best_ox`, `best_oy`).
      - Exact whole-packet physical invariants (front/back collision rejection and
        permanent outward exposure of printed Side A on front/back pieces).
    """
    sim_n = design.sim_grid
    sim_m = design.sim_target
    span_4x = 4 * sim_m
    topo = get_topology(sim_n)
    init = design.states_by_step[0]
    T = len(init)

    if design.subgrid > 1:
        step_inc = design.subgrid
        eff_width = min(beam_width, 5)
        eff_depth = min(max_depth, 6)
        eff_max_nodes = min(max_nodes, 18)
    elif sim_n > 10:
        step_inc = 1
        eff_width = min(beam_width, 5)
        eff_depth = min(max_depth, 6)
        eff_max_nodes = min(max_nodes, 18)
    elif sim_n > 8:
        step_inc = 1
        eff_width = min(beam_width, 8)
        eff_depth = min(max_depth, 7)
        eff_max_nodes = min(max_nodes, 36)
    else:
        step_inc = 1
        eff_width = beam_width
        eff_depth = max_depth
        eff_max_nodes = max_nodes

    front_map = design.front_tri_to_target
    front_ids = list(front_map.keys())
    back_ids = list(design.back_tri_ids)
    n_front = len(front_ids)
    n_back = len(back_ids)
    unit_scale = 256.0 / max(1, T)

    role = [0] * T
    for tid in front_ids:
        role[tid] = 1
    for tid in back_ids:
        role[tid] = 2

    t_pos_x = [0] * T
    t_pos_y = [0] * T
    t_inv_u2t = [0] * T
    for tid, tverts in front_map.items():
        tpx, tpy = _verts2x_to_pos4x(tverts)
        t_pos_x[tid] = tpx
        t_pos_y[tid] = tpy
        t_inv_u2t[tid] = _D4_INV[_infer_d4_from_verts(init[tid].verts_2x, tverts)]

    intact_front_edges: List[Tuple[int, int]] = []
    clue_line_weight: Counter[Tuple[str, int]] = Counter()
    has_diag_clue = False
    for t1, t2 in topo.edges:
        r1, r2 = role[t1], role[t2]
        shared = list(set(init[t1].verts_2x) & set(init[t2].verts_2x))
        if len(shared) != 2:
            continue
        (ax, ay), (bx, by) = shared
        dx, dy = bx - ax, by - ay
        if dx == 0:
            lkey = ("V", ax // 2)
        elif dy == 0:
            lkey = ("H", ay // 2)
        elif dx == dy:
            lkey = ("D1", (ax - ay) // 2)
        elif dx == -dy:
            lkey = ("D2", (ax + ay) // 2)
        else:
            continue

        if r1 == 1 and r2 == 1:
            if t_inv_u2t[t1] == t_inv_u2t[t2]:
                m = _D4_MATS[t_inv_u2t[t1]]
                p1x, p1y = init[t1].pos_4x
                p2x, p2y = init[t2].pos_4x
                if (
                    p1x - (m[0] * t_pos_x[t1] + m[1] * t_pos_y[t1]),
                    p1y - (m[2] * t_pos_x[t1] + m[3] * t_pos_y[t1]),
                ) == (
                    p2x - (m[0] * t_pos_x[t2] + m[1] * t_pos_y[t2]),
                    p2y - (m[2] * t_pos_x[t2] + m[3] * t_pos_y[t2]),
                ):
                    intact_front_edges.append((t1, t2))
                    continue
            clue_line_weight[lkey] += 3
            if lkey[0] in ("D1", "D2"):
                has_diag_clue = True
        elif (r1 == 1 and r2 == 2) or (r1 == 2 and r2 == 1):
            clue_line_weight[lkey] += 3
            if lkey[0] in ("D1", "D2"):
                has_diag_clue = True
        elif r1 != r2:
            clue_line_weight[lkey] += 1
            if lkey[0] in ("D1", "D2"):
                has_diag_clue = True

    cand_line_set: Set[Tuple[str, int]] = set()
    for p in range(step_inc, sim_n, step_inc):
        cand_line_set.add(("V", p))
        cand_line_set.add(("H", p))
    if has_diag_clue:
        for p in range(-sim_n + step_inc, sim_n, step_inc):
            cand_line_set.add(("D1", p))
        for p in range(step_inc, 2 * sim_n, step_inc):
            cand_line_set.add(("D2", p))
    all_lines = sorted(cand_line_set)

    init_px = tuple(ts.pos_4x[0] for ts in init)
    init_py = tuple(ts.pos_4x[1] for ts in init)
    init_d4 = (0,) * T
    init_z = tuple(ts.z for ts in init)

    def eval_state(
        px: Tuple[int, ...],
        py: Tuple[int, ...],
        d4: Tuple[int, ...],
        zs: Tuple[int, ...],
    ) -> Optional[Tuple[bool, float, int, Tuple[int, int, int, int], int]]:
        front_pos: Dict[Tuple[int, int], int] = {}
        for tid in front_ids:
            pos = (px[tid], py[tid])
            if pos in front_pos:
                return None
            front_pos[pos] = tid

        back_pos: Dict[Tuple[int, int], int] = {}
        for tid in back_ids:
            pos = (px[tid], py[tid])
            if pos in back_pos:
                return None
            back_pos[pos] = tid

        top_z: Dict[Tuple[int, int], int] = {}
        top_i: Dict[Tuple[int, int], int] = {}
        bot_z: Dict[Tuple[int, int], int] = {}
        bot_i: Dict[Tuple[int, int], int] = {}
        for i in range(T):
            pos = (px[i], py[i])
            z = zs[i]
            tz = top_z.get(pos)
            if tz is None:
                top_z[pos] = z
                top_i[pos] = i
                bot_z[pos] = z
                bot_i[pos] = i
            else:
                if z > tz:
                    top_z[pos] = z
                    top_i[pos] = i
                if z < bot_z[pos]:
                    bot_z[pos] = z
                    bot_i[pos] = i

        for pos, tid in front_pos.items():
            nz = _D4_DET[d4[tid]]
            if (nz == 1 and top_i[pos] != tid) or (nz == -1 and bot_i[pos] != tid):
                return None
        for pos, tid in back_pos.items():
            nz = _D4_DET[d4[tid]]
            if (nz == 1 and top_i[pos] != tid) or (nz == -1 and bot_i[pos] != tid):
                return None

        frame_counts: Counter[Tuple[int, int, int]] = Counter()
        for tid in front_ids:
            f = _D4_MUL[d4[tid]][t_inv_u2t[tid]]
            m = _D4_MATS[f]
            tx, ty = t_pos_x[tid], t_pos_y[tid]
            ox = px[tid] - (m[0] * tx + m[1] * ty)
            oy = py[tid] - (m[2] * tx + m[3] * ty)
            frame_counts[(f, ox, oy)] += 1
        (best_f, best_ox, best_oy), aligned_front = frame_counts.most_common(1)[0]
        bm = _D4_MATS[best_f]
        front_nz = _D4_DET[best_f]

        c2x = bm[0] * span_4x + bm[1] * span_4x + best_ox
        c2y = bm[2] * span_4x + bm[3] * span_4x + best_oy
        tx0, tx1 = (best_ox, c2x) if best_ox < c2x else (c2x, best_ox)
        ty0, ty1 = (best_oy, c2y) if best_oy < c2y else (c2y, best_oy)

        outside = 0
        for i in range(T):
            x, y = px[i], py[i]
            if x < tx0 or x > tx1 or y < ty0 or y > ty1:
                outside += 1

        back_ok = 0
        for (x, y), tid in back_pos.items():
            if tx0 <= x <= tx1 and ty0 <= y <= ty1 and _D4_DET[d4[tid]] == -front_nz:
                back_ok += 1

        npos = len(top_i)
        solved = (
            outside == 0
            and npos == n_front
            and aligned_front == n_front
            and back_ok == n_back
        )
        h = unit_scale * (
            aligned_front * 4.0
            + back_ok * 2.5
            - outside * 2.0
            - npos * 1.5
        )
        sig = (outside, npos, aligned_front, back_ok, hash((px, py, zs)))
        return solved, h, outside, (tx0, tx1, ty0, ty1), sig

    def apply_whole_fold(
        px: Tuple[int, ...],
        py: Tuple[int, ...],
        d4: Tuple[int, ...],
        zs: Tuple[int, ...],
        kind: str,
        param: int,
        valley: bool,
    ) -> Optional[Tuple[Tuple[int, ...], Tuple[int, ...], Tuple[int, ...], Tuple[int, ...]]]:
        p4 = 4 * param
        pos_side: List[int] = []
        neg_side: List[int] = []
        if kind == "V":
            for i in range(T):
                if px[i] > p4:
                    pos_side.append(i)
                else:
                    neg_side.append(i)
        elif kind == "H":
            for i in range(T):
                if py[i] > p4:
                    pos_side.append(i)
                else:
                    neg_side.append(i)
        elif kind == "D1":
            for i in range(T):
                if (px[i] - py[i]) > p4:
                    pos_side.append(i)
                else:
                    neg_side.append(i)
        else:
            for i in range(T):
                if (px[i] + py[i]) > p4:
                    pos_side.append(i)
                else:
                    neg_side.append(i)

        if not pos_side or not neg_side:
            return None
        moving = pos_side if len(pos_side) <= len(neg_side) else neg_side
        mset = set(moving)
        for t1, t2 in intact_front_edges:
            if (t1 in mset) != (t2 in mset):
                return None

        npx = list(px)
        npy = list(py)
        nd4 = list(d4)
        nzs = list(zs)
        rtab = _KIND_REF_TABLE[kind]
        p8 = 8 * param

        if kind == "V":
            for i in moving:
                npx[i] = p8 - px[i]
                nd4[i] = rtab[d4[i]]
        elif kind == "H":
            for i in moving:
                npy[i] = p8 - py[i]
                nd4[i] = rtab[d4[i]]
        elif kind == "D1":
            for i in moving:
                npx[i] = py[i] + p4
                npy[i] = px[i] - p4
                nd4[i] = rtab[d4[i]]
        else:
            for i in moving:
                npx[i] = p4 - py[i]
                npy[i] = p4 - px[i]
                nd4[i] = rtab[d4[i]]

        max_z = max(zs)
        min_z = min(zs)
        if valley:
            for i in moving:
                nzs[i] = 2 * max_z + 1 - zs[i]
        else:
            for i in moving:
                nzs[i] = 2 * min_z - 1 - zs[i]
        uniq_z = sorted(set(nzs))
        zmap = {zv: idx for idx, zv in enumerate(uniq_z)}
        return (tuple(npx), tuple(npy), tuple(nd4), tuple(zmap[zv] for zv in nzs))

    uses_advanced = (
        any(s.is_subset or s.fold_type != "simple" for s in design.steps)
        or design.metrics.half_grid_folds > 0
    )

    s0 = eval_state(init_px, init_py, init_d4, init_z)
    if s0 is None:
        return HumanSolverReport(
            greedy_solved=False,
            simple_shortcut_steps=None,
            nodes_explored=0,
            backtracks=0,
            dead_end_traps=1,
            requires_advanced_technique=True,
            has_simple_shortcut=False,
        )

    visited: Set[int] = {s0[4]}
    beam: List[
        Tuple[
            float,
            int,
            Tuple[int, int, int, int],
            Optional[Tuple[str, int]],
            Tuple[Tuple[int, ...], Tuple[int, ...], Tuple[int, ...], Tuple[int, ...]],
        ]
    ] = [(s0[1], s0[2], s0[3], None, (init_px, init_py, init_d4, init_z))]

    nodes_explored = 0
    traps = 0
    dead_branches = 0
    sol_steps: Optional[int] = None
    best_depth_reached = 0

    for depth in range(1, eff_depth + 1):
        if nodes_explored >= eff_max_nodes:
            break
        next_cands = []
        for _, _, cur_box, last_line, (px, py, d4, zs) in beam:
            if nodes_explored >= eff_max_nodes:
                break
            nodes_explored += 1
            if depth - 1 > best_depth_reached:
                best_depth_reached = depth - 1
            tx0, tx1, ty0, ty1 = cur_box
            bx0, bx1 = min(px), max(px)
            by0, by1 = min(py), max(py)
            had_child = False

            for kind, param in all_lines:
                if (kind, param) == last_line:
                    continue
                p4 = 4 * param
                if kind == "V" and not (bx0 < p4 < bx1):
                    continue
                if kind == "H" and not (by0 < p4 < by1):
                    continue
                if kind == "D1" and not (bx0 - by1 < p4 < bx1 - by0):
                    continue
                if kind == "D2" and not (bx0 + by0 < p4 < bx1 + by1):
                    continue

                cw = clue_line_weight.get((kind, param), 0)
                if depth == 1 and kind in ("D1", "D2") and cw == 0:
                    continue
                on_border = (
                    (kind == "V" and p4 in (tx0, tx1))
                    or (kind == "H" and p4 in (ty0, ty1))
                )

                for valley in (True, False):
                    res = apply_whole_fold(px, py, d4, zs, kind, param, valley)
                    if res is None:
                        continue
                    ev = eval_state(*res)
                    if ev is None:
                        traps += 1
                        continue
                    solved, h, nout, nbox, nsig = ev
                    if solved:
                        sol_steps = depth
                        backtracks = max(0, nodes_explored - depth) + dead_branches
                        has_shortcut = bool(uses_advanced or sol_steps < len(design.steps))
                        return HumanSolverReport(
                            greedy_solved=True,
                            simple_shortcut_steps=sol_steps,
                            nodes_explored=nodes_explored,
                            backtracks=backtracks,
                            dead_end_traps=traps,
                            requires_advanced_technique=False,
                            has_simple_shortcut=has_shortcut,
                        )
                    if nsig in visited:
                        continue
                    if nout == 0:
                        traps += 1
                        visited.add(nsig)
                        continue
                    had_child = True
                    bonus = (10.0 if on_border else 0.0) + min(cw, 8) * 1.2
                    next_cands.append((h + bonus, nout, nbox, (kind, param), nsig, res))

            if not had_child:
                dead_branches += 1

        if not next_cands:
            break
        next_cands.sort(key=lambda item: item[0], reverse=True)
        new_beam = []
        for score, nout, nbox, lkey, nsig, res in next_cands:
            if nsig in visited:
                continue
            visited.add(nsig)
            new_beam.append((score, nout, nbox, lkey, res))
            if len(new_beam) >= eff_width:
                break
        if not new_beam:
            break
        beam = new_beam

    backtracks = max(0, nodes_explored - best_depth_reached) + dead_branches
    return HumanSolverReport(
        greedy_solved=False,
        simple_shortcut_steps=None,
        nodes_explored=nodes_explored,
        backtracks=backtracks,
        dead_end_traps=traps,
        requires_advanced_technique=uses_advanced,
        has_simple_shortcut=False,
    )


def evaluate_deductive_difficulty(
    design: PuzzleDesign,
    beam_width: int = 10,
    max_depth: int = 8,
    max_nodes: int = 55,
) -> DeductiveDifficultyReport:
    """Compute adversarial solver resistance, visual clue stealth, and a 0-100 rating."""
    vc = analyze_visual_clues(design)
    sr = simulate_greedy_human_solver(
        design,
        beam_width=beam_width,
        max_depth=max_depth,
        max_nodes=max_nodes,
    )
    m = design.metrics
    uses_advanced = (
        any(s.is_subset or s.fold_type != "simple" for s in design.steps)
        or m.half_grid_folds > 0
    )

    # 1. Solver resistance & backtracking (0-36 pts)
    if not sr.greedy_solved:
        if uses_advanced:
            if sr.nodes_explored <= 3:
                solver_pts = 36.0
            else:
                solver_pts = 30.0 + min(6.0, 1.5 + 0.03 * sr.backtracks + 0.004 * sr.dead_end_traps)
        else:
            solver_pts = 22.0 + min(5.0, 0.06 * sr.backtracks + 0.003 * sr.dead_end_traps)
    else:
        raw_pts = (
            min(14.0, (sr.simple_shortcut_steps or 1) * 1.9)
            + min(10.0, sr.backtracks * 0.22)
            + min(6.0, sr.dead_end_traps * 0.008)
        )
        if sr.has_simple_shortcut:
            solver_pts = max(12.0, min(raw_pts, 26.0) - 2.0)
        else:
            solver_pts = raw_pts

    # 2. Clue stealth & decoy density (0-20 pts)
    reveal_pts = max(0.0, min(9.0, (0.45 - vc.clue_reveal_ratio) * 28.0))
    stealth_pts = min(5.5, vc.stealth_crease_ratio * 13.0)
    decoy_pts = min(5.5, (vc.decoy_seams / max(1, design.subgrid)) * 0.20)

    # 3. Fragmentation & orientation entropy (0-16 pts)
    frag_pts = min(7.0, max(0, m.front_islands - 1) * 1.1)
    rot_pts = min(5.0, max(0, len(m.rotations_used) - 1) * 1.7)
    anchor_ratio = m.max_fragment_tris / max(1, len(design.front_tri_to_target))
    anchor_pts = min(4.0, max(0.0, (0.60 - anchor_ratio) * 10.0))

    # 4. Origami technique depth (0-28 pts)
    diag_pts = min(4.0, m.diagonal_folds * 1.5)
    adv_seq_pts = min(6.0, m.subset_folds * 2.5 + m.pocket_tucks * 3.5 + m.inside_reverses * 4.0)
    compound_pts = min(9.0, m.compound_folds * 7.5)
    is_cyc = any(
        s.fold_type == "cp_collapse" and bool(s.compound_params and s.compound_params.get("is_cyclic"))
        for s in design.steps
    )
    cp_pts = (14.0 if is_cyc else 8.5) if m.cp_collapses > 0 else 0.0
    hg_pts = (10.0 + min(4.0, m.half_grid_folds * 0.8)) if m.half_grid_folds > 0 else 0.0
    tech_pts = min(28.0, diag_pts + adv_seq_pts + max(compound_pts, cp_pts) + hg_pts)

    total = solver_pts + reveal_pts + stealth_pts + decoy_pts + frag_pts + rot_pts + anchor_pts + tech_pts
    deductive_score = round(max(0.0, min(100.0, total)), 2)
    difficulty_grade = grade_deductive_score(deductive_score)

    return DeductiveDifficultyReport(
        visual_clues=vc,
        solver=sr,
        deductive_score=deductive_score,
        difficulty_grade=difficulty_grade,
        has_simple_shortcut=sr.has_simple_shortcut,
    )


def adversarial_rerank_adjustment(
    report: DeductiveDifficultyReport,
    difficulty: str,
    is_interlocked: bool = False,
) -> float:
    """Return tier-specific score adjustment for top-K candidate reranking."""
    sr = report.solver
    vc = report.visual_clues
    diff = difficulty.lower()

    if diff == "easy":
        sol_adj = 6.0 if sr.greedy_solved else -8.0
        clarity_adj = -min(6.0, sr.backtracks * 0.12) + min(4.0, vc.clue_reveal_ratio * 12.0)
        return sol_adj + clarity_adj

    if diff == "medium":
        if sr.greedy_solved:
            return 6.0 + min(5.0, sr.backtracks * 0.12 + sr.dead_end_traps * 0.005)
        return -2.0 + min(3.0, sr.backtracks * 0.05)

    if diff == "hard":
        if not sr.greedy_solved:
            sol_adj = 8.0
        elif sr.has_simple_shortcut:
            sol_adj = -6.0
        else:
            sol_adj = min(4.0, sr.backtracks * 0.08)
        stealth_adj = min(
            4.0, vc.stealth_crease_ratio * 6.0 + max(0.0, (0.30 - vc.clue_reveal_ratio) * 10.0)
        )
        return sol_adj + stealth_adj

    if diff == "expert":
        if not sr.greedy_solved:
            sol_adj = 10.0 + (9.5 if is_interlocked else 0.0)
        elif sr.has_simple_shortcut:
            sol_adj = -18.0
        else:
            sol_adj = 0.0
        stealth_adj = min(
            5.0, vc.stealth_crease_ratio * 6.0 + max(0.0, (0.30 - vc.clue_reveal_ratio) * 12.0)
        )
        return sol_adj + stealth_adj

    # master
    if not sr.greedy_solved:
        sol_adj = 10.0
    elif sr.has_simple_shortcut:
        sol_adj = -22.0
    else:
        sol_adj = 0.0
    stealth_adj = min(
        5.0, vc.stealth_crease_ratio * 6.0 + max(0.0, (0.30 - vc.clue_reveal_ratio) * 12.0)
    )
    return sol_adj + stealth_adj
