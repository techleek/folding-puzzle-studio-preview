"""Adversarial deductive difficulty scorer & visual clue analyzer for FoldingPuzzle.

Evaluates each generated puzzle from the solver's perspective rather than counting
structural features alone:
  1. Visual Clue Analyzer (`analyze_visual_clues`): partitions every true crease
     (`nz1 != nz2`) into three mutually exclusive visual classes:
       - `forced_clue_edges`: `front<->back` creases (`{1, 2}`) that reveal both a
         front/back color contrast and a guaranteed fold hinge.
       - `boundary_clue_edges`: `front/back<->gray` creases (`{1, 0}` or `{2, 0}`)
         where a visible color edge sits directly on an actual fold line.
       - `stealth_creases`: hidden same-role creases (`gray<->gray`, `{0, 0}`) that
         show no color discontinuity at all on the unfolded sheet.
     Non-creases (`nz1 == nz2`) bridging different roles (`{1, 0}` or `{2, 0}`) are
     counted as `decoy_seams` because they look identical to `boundary_clue_edges`
     on the unfolded square yet remain completely flat.
  2. Blind Greedy Human Solver (`simulate_greedy_human_solver`): attempts to solve
     the unfolded sheet using whole-packet straight folds guided only by visual
     clues, intact picture continuity, and exact whole-packet exposure invariants.
     Detects intuitive solvability (`easy`/`medium`), budget exhaustion vs. true
     dead-ends, and unintended simple-fold shortcuts on advanced candidates.
  3. Calibrated Deductive Difficulty Scorer (`evaluate_deductive_difficulty`):
     combines solver resistance, clue stealth, decoy density, fragmentation,
     orientations, and structural technique depth into a 0-100 rating & grade.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from .cp_solver import count_crease_vertices, extract_folded_edges
from .engine import (
    SheetTopology, TriangleState, get_topology, is_dense_acyclic_cp, qualifies_master_integer_cp_bonus,
)

if TYPE_CHECKING:
    from .engine import PuzzleDesign


# Mid-Fiendish floor (Fiendish starts at 74.0, Grandmaster at 88.0) so Master
# seeds reliably land in upper-Fiendish / Grandmaster whenever qualifying designs exist.
MASTER_MIN_DEDUCTIVE_SCORE = 80.0

# Single-source solver budget defaults and per-tier adversarial evaluation presets.
# Keeping uniform (12, 8, 60) bounds across all five tiers guarantees that `hard`
# never evaluates candidates with a narrower beam than default, preventing
# shortcut-solvable layouts from being falsely scored as solver-defeating.
# Keys:
#   - pool_limit: max diverse candidates evaluated by the blind solver
#   - pool_capture_band: raw structural score window below top_raw admitted to eval_pool
#   - final_score_band: post-rerank final_score window below best allowed in top_tier
#   - cp_target: reserved CP-collapse slots in eval_pool
#   - max_subgrid2_eval (optional): cap on expensive subgrid=2 candidates in eval_pool
#   - integer_preferred_score (optional): preferred floor for integer-only Master finalists
#   - min_deductive_score (optional): deductive score floor before top_band slicing
DEFAULT_SOLVER_BEAM_WIDTH = 12
DEFAULT_SOLVER_MAX_DEPTH = 8
DEFAULT_SOLVER_MAX_NODES = 60
_INTACT_BACK_DEDUCTIVE_PENALTY = 3.0
MASTER_MIRROR_SYMMETRY_DEDUCTIVE_PENALTY = 2.0
MASTER_MIRROR_SYMMETRY_RERANK_PENALTY = 2.5
DEDUCTIVE_SINGLE_AXIS_SLAB_SLOPE = 45.0
DEDUCTIVE_SINGLE_AXIS_SLAB_CAP = 8.0

ADVERSARIAL_PRESETS: Dict[str, Dict[str, Any]] = {
    "easy": {
        "pool_limit": 10,
        "beam_width": DEFAULT_SOLVER_BEAM_WIDTH,
        "max_depth": DEFAULT_SOLVER_MAX_DEPTH,
        "max_nodes": DEFAULT_SOLVER_MAX_NODES,
        "pool_capture_band": 18.0,
        "final_score_band": 14.0,
        "cp_target": 0,
    },
    "medium": {
        "pool_limit": 8,
        "beam_width": DEFAULT_SOLVER_BEAM_WIDTH,
        "max_depth": DEFAULT_SOLVER_MAX_DEPTH,
        "max_nodes": DEFAULT_SOLVER_MAX_NODES,
        "pool_capture_band": 18.0,
        "final_score_band": 14.0,
        "cp_target": 0,
    },
    "hard": {
        "pool_limit": 10,
        "beam_width": DEFAULT_SOLVER_BEAM_WIDTH,
        "max_depth": DEFAULT_SOLVER_MAX_DEPTH,
        "max_nodes": DEFAULT_SOLVER_MAX_NODES,
        "pool_capture_band": 20.0,
        "final_score_band": 20.0,
        "cp_target": 0,
    },
    "expert": {
        "pool_limit": 9,
        "beam_width": DEFAULT_SOLVER_BEAM_WIDTH,
        "max_depth": DEFAULT_SOLVER_MAX_DEPTH,
        "max_nodes": DEFAULT_SOLVER_MAX_NODES,
        "pool_capture_band": 18.0,
        "final_score_band": 15.0,
        "cp_target": 4,
    },
    "master": {
        "pool_limit": 6,
        "beam_width": DEFAULT_SOLVER_BEAM_WIDTH,
        "max_depth": DEFAULT_SOLVER_MAX_DEPTH,
        "max_nodes": DEFAULT_SOLVER_MAX_NODES,
        "pool_capture_band": 18.0,
        "final_score_band": 16.0,
        "cp_target": 3,
        "max_subgrid2_eval": 4,
        "min_deductive_score": MASTER_MIN_DEDUCTIVE_SCORE,
        "integer_preferred_score": 82.0,
    },
}

# Greedy solver heuristic weights (calibrated for unit_scale = 256 / num_tris)
_CLUE_WEIGHT_FRONT_SEAM = 3       # broken picture continuity across adjacent front tris
_CLUE_WEIGHT_FRONT_BACK = 3       # front<->back crease line weight
_CLUE_WEIGHT_COLOR_BOUNDARY = 1   # front/back<->gray color transition line weight
_HEUR_ALIGNED_FRONT_WEIGHT = 4.0  # reward front tris snapped into dominant target frame
_HEUR_BACK_ALIGNED_WEIGHT = 2.5   # reward back tris aligned opposite front normal
_HEUR_OUTSIDE_PENALTY = 2.0       # penalize tris outside the target frame bbox
_HEUR_FOOTPRINT_PENALTY = 1.5     # reward compacting distinct overlap footprint count
_BORDER_LINE_BONUS = 10.0         # prefer folds along dominant target frame boundaries
_CLUE_LINE_BONUS_SCALE = 1.2      # per-unit bonus for unfolded visual clue alignment
_CLUE_LINE_BONUS_CAP = 8          # cap line clue bonus so picture continuity dominates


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
    """Return exact 4x-scaled integer centroid of a 2x-scaled right triangle."""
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


def _design_uses_advanced_technique(design: PuzzleDesign) -> bool:
    """Single source of truth for whether a design uses any non-simple or half-grid technique."""
    m = design.metrics
    return bool(
        m.subset_folds > 0
        or m.pocket_tucks > 0
        or m.inside_reverses > 0
        or m.compound_folds > 0
        or m.cp_collapses > 0
        or m.half_grid_folds > 0
    )


@dataclass(frozen=True)
class VisualClueReport:
    """Three-way partition of true creases plus non-crease decoy color seams."""

    true_creases: int
    forced_clue_edges: int
    boundary_clue_edges: int
    stealth_creases: int
    decoy_seams: int
    clue_reveal_ratio: float
    stealth_crease_ratio: float
    floating_front_islands: int = 0
    mirror_symmetric: bool = False

    def to_dict(self) -> Dict[str, object]:
        return {
            "true_creases": self.true_creases,
            "forced_clue_edges": self.forced_clue_edges,
            "boundary_clue_edges": self.boundary_clue_edges,
            "stealth_creases": self.stealth_creases,
            "decoy_seams": self.decoy_seams,
            "clue_reveal_ratio": round(self.clue_reveal_ratio, 4),
            "stealth_crease_ratio": round(self.stealth_crease_ratio, 4),
            "floating_front_islands": self.floating_front_islands,
            "mirror_symmetric": self.mirror_symmetric,
        }


@dataclass(frozen=True)
class HumanSolverReport:
    """Result of blind whole-packet greedy search on the unfolded puzzle clue state.

    Attributes:
        greedy_solved: True iff a whole-packet simple fold sequence solved the sheet.
        greedy_solution_steps: Step count of the whole-packet solution if solved.
        nodes_expanded: Number of beam search states expanded before termination.
        backtracks: Estimated exploration overhead (`max(0, nodes - depth) + dead_branches`).
        dead_ends: Count of physically invalid states or zero-outside traps pruned.
        uses_advanced_design: True iff `design` uses non-simple folds or half-grid creases.
        bypasses_intended_technique: True if solved cleanly despite an advanced design.
        shorter_simple_solution: True if solved in strictly fewer steps than `design.steps`.
        has_simple_shortcut: True if either `bypasses_intended_technique` or `shorter_simple_solution`.
        requires_advanced_technique: True iff the simple solver failed AND design uses advanced tech.
        budget_exhausted: True iff search hit depth or node limits before exhausting branches.
        pleat_or_flap_shortcut: True iff a Z-pleat or single corner-flap probe led to a quick solve.
    """

    greedy_solved: bool
    greedy_solution_steps: Optional[int]
    nodes_expanded: int
    backtracks: int
    dead_ends: int
    uses_advanced_design: bool
    bypasses_intended_technique: bool
    shorter_simple_solution: bool
    has_simple_shortcut: bool
    requires_advanced_technique: bool
    budget_exhausted: bool
    pleat_or_flap_shortcut: bool = False

    def to_dict(self) -> Dict[str, object]:
        return {
            "greedy_solved": self.greedy_solved,
            "greedy_solution_steps": self.greedy_solution_steps,
            "nodes_expanded": self.nodes_expanded,
            "backtracks": self.backtracks,
            "dead_ends": self.dead_ends,
            "uses_advanced_design": self.uses_advanced_design,
            "bypasses_intended_technique": self.bypasses_intended_technique,
            "shorter_simple_solution": self.shorter_simple_solution,
            "has_simple_shortcut": self.has_simple_shortcut,
            "requires_advanced_technique": self.requires_advanced_technique,
            "budget_exhausted": self.budget_exhausted,
            "pleat_or_flap_shortcut": self.pleat_or_flap_shortcut,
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
    """Map a 0-100 deductive difficulty score into one of six named difficulty grades."""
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


def has_clue_mirror_symmetry(
    topo: SheetTopology,
    front_ids: Set[int],
    back_ids: Set[int],
) -> bool:
    """Return True if the unfolded front/back/gray role mask has a reflection symmetry.

    Checks vertical (`x <-> W-1-x`), horizontal (`y <-> H-1-y`), and on square
    sheets both diagonal reflections (`x <-> y` and anti-diagonal). Strictly
    invariant under D4 sheet transforms (D2 on rectangles).
    """
    gw = topo.grid_w
    gh = topo.grid_h
    n = topo.num_tris
    if n != 4 * gw * gh or (not front_ids and not back_ids):
        return False
    roles = [0] * n
    for t in front_ids:
        if 0 <= t < n:
            roles[t] = 1
    for t in back_ids:
        if 0 <= t < n:
            roles[t] = 2

    # Quarter-square triangle order inside cell (x, y): 0=Top, 1=Right, 2=Bottom, 3=Left.
    # Vertical mirror (x -> gw-1-x): (0, 3, 2, 1)
    if all(
        roles[4 * (y * gw + x) + k1] == roles[4 * (y * gw + (gw - 1 - x)) + k2]
        for y in range(gh)
        for x in range(gw)
        for k1, k2 in ((0, 0), (1, 3), (2, 2), (3, 1))
    ):
        return True
    # Horizontal mirror (y -> gh-1-y): (2, 1, 0, 3)
    if all(
        roles[4 * (y * gw + x) + k1] == roles[4 * ((gh - 1 - y) * gw + x) + k2]
        for y in range(gh)
        for x in range(gw)
        for k1, k2 in ((0, 2), (1, 1), (2, 0), (3, 3))
    ):
        return True
    if gw == gh:
        # Main diagonal mirror (x, y) -> (y, x): (3, 2, 1, 0)
        if all(
            roles[4 * (y * gw + x) + k1] == roles[4 * (x * gw + y) + k2]
            for y in range(gh)
            for x in range(gw)
            for k1, k2 in ((0, 3), (1, 2), (2, 1), (3, 0))
        ):
            return True
        # Anti-diagonal mirror (x, y) -> (gw-1-y, gw-1-x): (1, 0, 3, 2)
        if all(
            roles[4 * (y * gw + x) + k1] == roles[4 * ((gw - 1 - x) * gw + (gw - 1 - y)) + k2]
            for y in range(gh)
            for x in range(gw)
            for k1, k2 in ((0, 1), (1, 0), (2, 3), (3, 2))
        ):
            return True
    return False


def analyze_visual_clues_raw(
    topo: SheetTopology,
    front_map: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    back_ids: Set[int],
    final_state: Sequence[TriangleState],
) -> VisualClueReport:
    """Partition true creases into forced, boundary-clue, and stealth classes plus decoys.

    Conserves `forced_clue_edges + boundary_clue_edges + stealth_creases == true_creases`:
      - True crease (`nz1 != nz2`):
        - `{1, 2}` (front<->back): `forced_clue_edges`
        - `{1, 0}` or `{2, 0}` (front/back<->gray): `boundary_clue_edges`
        - `{r, r}` (typically gray<->gray): `stealth_creases`
      - Non-crease (`nz1 == nz2`) with `role1 != role2`: `decoy_seams`
    """
    true_creases = extract_folded_edges(topo, final_state)
    front_set = set(front_map.keys())
    back_set = set(back_ids)

    forced_clue_edges = 0
    boundary_clue_edges = 0
    stealth_creases = 0
    decoy_seams = 0

    for eid, (t1, t2) in enumerate(topo.edges):
        r1 = 1 if t1 in front_set else (2 if t1 in back_set else 0)
        r2 = 1 if t2 in front_set else (2 if t2 in back_set else 0)
        is_crease = eid in true_creases

        if is_crease:
            if (r1 == 1 and r2 == 2) or (r1 == 2 and r2 == 1):
                forced_clue_edges += 1
            elif r1 != r2:
                boundary_clue_edges += 1
            else:
                stealth_creases += 1
        elif r1 != r2:
            decoy_seams += 1

    seen_f: Set[int] = set()
    floating_front_islands = 0
    for tid in front_set:
        if tid in seen_f:
            continue
        seen_f.add(tid)
        stack = [tid]
        touches_back = False
        while stack:
            u = stack.pop()
            for nb, _ in topo.adj[u]:
                if nb in back_set:
                    touches_back = True
                elif nb in front_set and nb not in seen_f:
                    seen_f.add(nb)
                    stack.append(nb)
        if not touches_back:
            floating_front_islands += 1

    denom = max(1, len(true_creases))
    reveal_weighted = forced_clue_edges + 0.5 * boundary_clue_edges
    mirror_sym = has_clue_mirror_symmetry(topo, front_set, back_set)
    return VisualClueReport(
        true_creases=len(true_creases),
        forced_clue_edges=forced_clue_edges,
        boundary_clue_edges=boundary_clue_edges,
        stealth_creases=stealth_creases,
        decoy_seams=decoy_seams,
        clue_reveal_ratio=round(reveal_weighted / denom, 4),
        stealth_crease_ratio=round(stealth_creases / denom, 4),
        floating_front_islands=floating_front_islands,
        mirror_symmetric=mirror_sym,
    )


def analyze_visual_clues(design: PuzzleDesign) -> VisualClueReport:
    """Compute visual clue giveaway, stealth crease, and decoy seam metrics for a puzzle."""
    topo = get_topology(design.sim_grid_w, design.sim_grid_h)
    return analyze_visual_clues_raw(
        topo,
        design.front_tri_to_target,
        design.back_tri_ids,
        design.states_by_step[-1],
    )


@dataclass(frozen=True)
class _GreedySolverContext:
    """Precomputed geometry, role lookup, and visual clue metadata for greedy solving.

    Coordinate convention:
      - Vertex coordinates in `SheetTopology.init_verts_2x` use `2x` integer scale.
      - Triangle centroids (`px`, `py`, `t_pos_x`, `t_pos_y`) use `4x` integer scale so
        every quarter-square triangle centroid is strictly integer.
      - A fold line parameterized by `param` corresponds to `p4 = 4 * param` and reflects
        points via `p8 - c` (`p8 = 8 * param`) for V/H folds and `y + p4`/`x - p4` (D1) or
        `p4 - y`/`p4 - x` (D2) for 45-degree diagonals.
    """

    num_tris: int
    span_x_4x: int
    span_y_4x: int
    unit_scale: float
    front_ids: Tuple[int, ...]
    back_ids: Tuple[int, ...]
    n_front: int
    n_back: int
    t_pos_x: Tuple[int, ...]
    t_pos_y: Tuple[int, ...]
    t_inv_u2t: Tuple[int, ...]
    intact_front_edges: Tuple[Tuple[int, int], ...]
    clue_line_weight: Dict[Tuple[str, int], int]
    all_lines: Tuple[Tuple[str, int], ...]
    init_px: Tuple[int, ...]
    init_py: Tuple[int, ...]
    init_d4: Tuple[int, ...]
    init_z: Tuple[int, ...]


def _build_solver_context(design: PuzzleDesign) -> _GreedySolverContext:
    sim_w = design.sim_grid_w
    sim_h = design.sim_grid_h
    sim_tw = design.sim_target_w
    sim_th = design.sim_target_h
    span_x_4x = 4 * sim_tw
    span_y_4x = 4 * sim_th
    topo = get_topology(sim_w, sim_h)
    init = design.states_by_step[0]
    T = len(init)
    step_inc = design.subgrid if design.subgrid > 1 else 1

    front_map = design.front_tri_to_target
    front_ids = tuple(front_map.keys())
    back_ids = tuple(design.back_tri_ids)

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
            clue_line_weight[lkey] += _CLUE_WEIGHT_FRONT_SEAM
            if lkey[0] in ("D1", "D2"):
                has_diag_clue = True
        elif (r1 == 1 and r2 == 2) or (r1 == 2 and r2 == 1):
            clue_line_weight[lkey] += _CLUE_WEIGHT_FRONT_BACK
            if lkey[0] in ("D1", "D2"):
                has_diag_clue = True
        elif r1 != r2:
            clue_line_weight[lkey] += _CLUE_WEIGHT_COLOR_BOUNDARY
            if lkey[0] in ("D1", "D2"):
                has_diag_clue = True

    cand_line_set: Set[Tuple[str, int]] = set()
    for p in range(step_inc, sim_w, step_inc):
        cand_line_set.add(("V", p))
    for p in range(step_inc, sim_h, step_inc):
        cand_line_set.add(("H", p))
    if has_diag_clue:
        for p in range(-sim_h + step_inc, sim_w, step_inc):
            cand_line_set.add(("D1", p))
        for p in range(step_inc, sim_w + sim_h, step_inc):
            cand_line_set.add(("D2", p))
    if design.subgrid > 1:
        # Half-grid border/diagonal clues (e.g. .5 lines) can expose pure simple-fold shortcuts.
        for p in range(1, sim_w):
            cand_line_set.add(("V", p))
        for p in range(1, sim_h):
            cand_line_set.add(("H", p))
        cand_line_set.update(clue_line_weight.keys())

    return _GreedySolverContext(
        num_tris=T,
        span_x_4x=span_x_4x,
        span_y_4x=span_y_4x,
        unit_scale=256.0 / max(1, T),
        front_ids=front_ids,
        back_ids=back_ids,
        n_front=len(front_ids),
        n_back=len(back_ids),
        t_pos_x=tuple(t_pos_x),
        t_pos_y=tuple(t_pos_y),
        t_inv_u2t=tuple(t_inv_u2t),
        intact_front_edges=tuple(intact_front_edges),
        clue_line_weight=dict(clue_line_weight),
        all_lines=tuple(sorted(cand_line_set)),
        init_px=tuple(ts.pos_4x[0] for ts in init),
        init_py=tuple(ts.pos_4x[1] for ts in init),
        init_d4=(0,) * T,
        init_z=tuple(ts.z for ts in init),
    )


_SolverState = Tuple[Tuple[int, ...], Tuple[int, ...], Tuple[int, ...], Tuple[int, ...]]


class _SolverEval(NamedTuple):
    solved: bool
    heuristic: float
    outside: int
    box: Tuple[int, int, int, int]
    sig: int


class _BeamSearchResult(NamedTuple):
    solved: bool
    steps: Optional[int]
    nodes_expanded: int
    dead_ends: int
    dead_branches: int
    best_depth_reached: int
    budget_exhausted: bool


_BeamItem = Tuple[
    float,
    int,
    Tuple[int, int, int, int],
    Optional[Tuple[str, int]],
    _SolverState,
]


def _evaluate_solver_state_2d(
    ctx: _GreedySolverContext,
    px: Tuple[int, ...],
    py: Tuple[int, ...],
) -> Optional[Tuple[Dict[int, int], Dict[int, int]]]:
    """Check unique 2D footprints for front and back triangles and return position maps."""
    front_pos: Dict[int, int] = {}
    for tid in ctx.front_ids:
        pos = (px[tid] << 16) | (py[tid] & 0xFFFF)
        if pos in front_pos:
            return None
        front_pos[pos] = tid

    back_pos: Dict[int, int] = {}
    for tid in ctx.back_ids:
        pos = (px[tid] << 16) | (py[tid] & 0xFFFF)
        if pos in back_pos:
            return None
        back_pos[pos] = tid

    return front_pos, back_pos


def _build_exposure_reqs(
    d4: Sequence[int],
    front_pos: Dict[int, int],
    back_pos: Dict[int, int],
) -> Optional[Tuple[Dict[int, int], Dict[int, int]]]:
    """Build required topmost (`nz == +1`) and bottommost (`nz == -1`) tri_id per 2D slot."""
    d4_det = _D4_DET
    req_top: Dict[int, int] = {}
    req_bot: Dict[int, int] = {}
    for pos, tid in front_pos.items():
        if d4_det[d4[tid]] == 1:
            req_top[pos] = tid
        else:
            req_bot[pos] = tid
    for pos, tid in back_pos.items():
        if d4_det[d4[tid]] == 1:
            if pos in req_top:
                return None
            req_top[pos] = tid
        else:
            if pos in req_bot:
                return None
            req_bot[pos] = tid
    return req_top, req_bot


def _check_z_exposure(
    pos_keys: Sequence[int],
    zs: Sequence[int],
    req_top: Dict[int, int],
    req_bot: Dict[int, int],
) -> bool:
    """Return True iff every required front/back triangle sits strictly on its exposed extreme Z."""
    get_top = req_top.get
    get_bot = req_bot.get
    for i, pos in enumerate(pos_keys):
        top_tid = get_top(pos)
        if top_tid is not None and i != top_tid and zs[i] >= zs[top_tid]:
            return False
        bot_tid = get_bot(pos)
        if bot_tid is not None and i != bot_tid and zs[i] <= zs[bot_tid]:
            return False
    return True


def _evaluate_solver_state_z(
    ctx: _GreedySolverContext,
    px: Tuple[int, ...],
    py: Tuple[int, ...],
    d4: Tuple[int, ...],
    zs: Tuple[int, ...],
    front_pos: Dict[int, int],
    back_pos: Dict[int, int],
) -> Optional[_SolverEval]:
    """Verify Side A/B Z-exposure invariants and compute greedy alignment heuristic."""
    reqs = _build_exposure_reqs(d4, front_pos, back_pos)
    if reqs is None:
        return None
    pos_keys = [(px[i] << 16) | (py[i] & 0xFFFF) for i in range(ctx.num_tris)]
    if not _check_z_exposure(pos_keys, zs, reqs[0], reqs[1]):
        return None

    d4_det = _D4_DET
    frame_counts: Counter[Tuple[int, int, int]] = Counter()
    for tid in ctx.front_ids:
        f = _D4_MUL[d4[tid]][ctx.t_inv_u2t[tid]]
        m = _D4_MATS[f]
        tx, ty = ctx.t_pos_x[tid], ctx.t_pos_y[tid]
        ox = px[tid] - (m[0] * tx + m[1] * ty)
        oy = py[tid] - (m[2] * tx + m[3] * ty)
        frame_counts[(f, ox, oy)] += 1
    (best_f, best_ox, best_oy), aligned_front = frame_counts.most_common(1)[0]
    bm = _D4_MATS[best_f]
    front_nz = d4_det[best_f]

    c2x = bm[0] * ctx.span_x_4x + bm[1] * ctx.span_y_4x + best_ox
    c2y = bm[2] * ctx.span_x_4x + bm[3] * ctx.span_y_4x + best_oy
    tx0, tx1 = (best_ox, c2x) if best_ox < c2x else (c2x, best_ox)
    ty0, ty1 = (best_oy, c2y) if best_oy < c2y else (c2y, best_oy)

    outside = 0
    for i in range(ctx.num_tris):
        x, y = px[i], py[i]
        if x < tx0 or x > tx1 or y < ty0 or y > ty1:
            outside += 1

    back_ok = 0
    for pos, tid in back_pos.items():
        x = pos >> 16
        y = ((pos & 0xFFFF) ^ 0x8000) - 0x8000
        if tx0 <= x <= tx1 and ty0 <= y <= ty1 and d4_det[d4[tid]] == -front_nz:
            back_ok += 1

    npos = len(set(pos_keys))
    solved = (
        outside == 0
        and npos == ctx.n_front
        and aligned_front == ctx.n_front
        and back_ok == ctx.n_back
    )
    h = ctx.unit_scale * (
        aligned_front * _HEUR_ALIGNED_FRONT_WEIGHT
        + back_ok * _HEUR_BACK_ALIGNED_WEIGHT
        - outside * _HEUR_OUTSIDE_PENALTY
        - npos * _HEUR_FOOTPRINT_PENALTY
    )
    sig = hash((px, py, zs))
    return _SolverEval(solved, h, outside, (tx0, tx1, ty0, ty1), sig)


def _evaluate_solver_state(
    ctx: _GreedySolverContext,
    px: Tuple[int, ...],
    py: Tuple[int, ...],
    d4: Tuple[int, ...],
    zs: Tuple[int, ...],
) -> Optional[_SolverEval]:
    """Verify Side A/B exposure invariants and compute greedy alignment heuristic."""
    pos_2d = _evaluate_solver_state_2d(ctx, px, py)
    if pos_2d is None:
        return None
    front_pos, back_pos = pos_2d
    return _evaluate_solver_state_z(ctx, px, py, d4, zs, front_pos, back_pos)


def _evaluate_whole_packet_fold_pair(
    ctx: _GreedySolverContext,
    px: Tuple[int, ...],
    py: Tuple[int, ...],
    d4: Tuple[int, ...],
    zs: Tuple[int, ...],
    kind: str,
    param: int,
) -> Tuple[List[Tuple[_SolverState, _SolverEval]], int]:
    """Evaluate valley and mountain whole-packet folds while sharing 2D geometry checks."""
    p4 = 4 * param
    intact = ctx.intact_front_edges
    if kind == "V":
        for t1, t2 in intact:
            if (px[t1] > p4) != (px[t2] > p4):
                return ([], 0)
    elif kind == "H":
        for t1, t2 in intact:
            if (py[t1] > p4) != (py[t2] > p4):
                return ([], 0)
    elif kind == "D1":
        for t1, t2 in intact:
            if ((px[t1] - py[t1]) > p4) != ((px[t2] - py[t2]) > p4):
                return ([], 0)
    else:
        for t1, t2 in intact:
            if ((px[t1] + py[t1]) > p4) != ((px[t2] + py[t2]) > p4):
                return ([], 0)

    T = ctx.num_tris
    if kind == "V":
        pos_side = [i for i in range(T) if px[i] > p4]
    elif kind == "H":
        pos_side = [i for i in range(T) if py[i] > p4]
    elif kind == "D1":
        pos_side = [i for i in range(T) if (px[i] - py[i]) > p4]
    else:
        pos_side = [i for i in range(T) if (px[i] + py[i]) > p4]

    n_pos = len(pos_side)
    if n_pos == 0 or n_pos == T:
        return ([], 0)
    if n_pos <= T - n_pos:
        moving = pos_side
    else:
        pos_set = set(pos_side)
        moving = [i for i in range(T) if i not in pos_set]

    npx = list(px)
    npy = list(py)
    nd4 = list(d4)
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

    pos_keys = [(npx[i] << 16) | (npy[i] & 0xFFFF) for i in range(T)]
    front_pos: Dict[int, int] = {}
    for tid in ctx.front_ids:
        pos = pos_keys[tid]
        if pos in front_pos:
            return ([], 2)
        front_pos[pos] = tid

    back_pos: Dict[int, int] = {}
    for tid in ctx.back_ids:
        pos = pos_keys[tid]
        if pos in back_pos:
            return ([], 2)
        back_pos[pos] = tid

    reqs = _build_exposure_reqs(nd4, front_pos, back_pos)
    if reqs is None:
        return ([], 2)
    req_top, req_bot = reqs

    max_z = max(zs)
    min_z = min(zs)
    nzs_val = list(zs)
    base_val = 2 * max_z + 1
    for i in moving:
        nzs_val[i] = base_val - zs[i]
    ok_val = _check_z_exposure(pos_keys, nzs_val, req_top, req_bot)

    nzs_mtn = list(zs)
    base_mtn = 2 * min_z - 1
    for i in moving:
        nzs_mtn[i] = base_mtn - zs[i]
    ok_mtn = _check_z_exposure(pos_keys, nzs_mtn, req_top, req_bot)

    pair_dead_ends = (0 if ok_val else 1) + (0 if ok_mtn else 1)
    if not ok_val and not ok_mtn:
        return ([], pair_dead_ends)

    t_npx = tuple(npx)
    t_npy = tuple(npy)
    t_nd4 = tuple(nd4)
    d4_det = _D4_DET

    frame_counts: Counter[Tuple[int, int, int]] = Counter()
    for tid in ctx.front_ids:
        f = _D4_MUL[nd4[tid]][ctx.t_inv_u2t[tid]]
        m = _D4_MATS[f]
        tx, ty = ctx.t_pos_x[tid], ctx.t_pos_y[tid]
        ox = npx[tid] - (m[0] * tx + m[1] * ty)
        oy = npy[tid] - (m[2] * tx + m[3] * ty)
        frame_counts[(f, ox, oy)] += 1
    (best_f, best_ox, best_oy), aligned_front = frame_counts.most_common(1)[0]
    bm = _D4_MATS[best_f]
    front_nz = d4_det[best_f]

    c2x = bm[0] * ctx.span_x_4x + bm[1] * ctx.span_y_4x + best_ox
    c2y = bm[2] * ctx.span_x_4x + bm[3] * ctx.span_y_4x + best_oy
    tx0, tx1 = (best_ox, c2x) if best_ox < c2x else (c2x, best_ox)
    ty0, ty1 = (best_oy, c2y) if best_oy < c2y else (c2y, best_oy)

    outside = 0
    for i in range(T):
        x, y = npx[i], npy[i]
        if x < tx0 or x > tx1 or y < ty0 or y > ty1:
            outside += 1

    back_ok = 0
    for pos, tid in back_pos.items():
        x = pos >> 16
        y = ((pos & 0xFFFF) ^ 0x8000) - 0x8000
        if tx0 <= x <= tx1 and ty0 <= y <= ty1 and d4_det[nd4[tid]] == -front_nz:
            back_ok += 1

    box = (tx0, tx1, ty0, ty1)
    npos = len(set(pos_keys))
    solved = (
        outside == 0
        and npos == ctx.n_front
        and aligned_front == ctx.n_front
        and back_ok == ctx.n_back
    )
    h = ctx.unit_scale * (
        aligned_front * _HEUR_ALIGNED_FRONT_WEIGHT
        + back_ok * _HEUR_BACK_ALIGNED_WEIGHT
        - outside * _HEUR_OUTSIDE_PENALTY
        - npos * _HEUR_FOOTPRINT_PENALTY
    )

    out_states: List[Tuple[_SolverState, _SolverEval]] = []
    if ok_val:
        zmap_val = {zv: idx for idx, zv in enumerate(sorted(set(nzs_val)))}
        t_nzs_val = tuple(zmap_val[zv] for zv in nzs_val)
        out_states.append(
            ((t_npx, t_npy, t_nd4, t_nzs_val), _SolverEval(solved, h, outside, box, hash((t_npx, t_npy, t_nzs_val))))
        )
    if ok_mtn:
        zmap_mtn = {zv: idx for idx, zv in enumerate(sorted(set(nzs_mtn)))}
        t_nzs_mtn = tuple(zmap_mtn[zv] for zv in nzs_mtn)
        out_states.append(
            ((t_npx, t_npy, t_nd4, t_nzs_mtn), _SolverEval(solved, h, outside, box, hash((t_npx, t_npy, t_nzs_mtn))))
        )
    return (out_states, pair_dead_ends)


def _run_whole_packet_beam_search(
    ctx: _GreedySolverContext,
    start_state: _SolverState,
    start_ev: _SolverEval,
    *,
    beam_width: int,
    max_depth: int,
    max_nodes: int,
    skip_unclued_depth1_diag: bool,
) -> _BeamSearchResult:
    """Shared deterministic whole-packet beam search used by main solver and shortcut probes."""
    if start_ev.solved:
        return _BeamSearchResult(True, 0, 0, 0, 0, 0, False)

    visited: Set[int] = {start_ev.sig}
    beam: List[_BeamItem] = [(start_ev.heuristic, start_ev.outside, start_ev.box, None, start_state)]
    nodes_expanded = 0
    dead_ends = 0
    dead_branches = 0
    best_depth_reached = 0
    budget_exhausted = False

    for depth in range(1, max_depth + 1):
        if nodes_expanded >= max_nodes:
            budget_exhausted = True
            break
        next_cands: List[Tuple[float, int, Tuple[int, int, int, int], Tuple[str, int], int, _SolverState]] = []
        for _, _, cur_box, last_line, (px, py, d4, zs) in beam:
            if nodes_expanded >= max_nodes:
                budget_exhausted = True
                break
            nodes_expanded += 1
            if depth - 1 > best_depth_reached:
                best_depth_reached = depth - 1
            tx0, tx1, ty0, ty1 = cur_box
            bx0, bx1 = min(px), max(px)
            by0, by1 = min(py), max(py)
            had_child = False

            for kind, param in ctx.all_lines:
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

                cw = ctx.clue_line_weight.get((kind, param), 0)
                if skip_unclued_depth1_diag and depth == 1 and kind in ("D1", "D2") and cw == 0:
                    continue
                on_border = (kind == "V" and p4 in (tx0, tx1)) or (kind == "H" and p4 in (ty0, ty1))

                surviving, pair_dead = _evaluate_whole_packet_fold_pair(ctx, px, py, d4, zs, kind, param)
                dead_ends += pair_dead
                for res, ev in surviving:
                    if ev.solved:
                        return _BeamSearchResult(
                            True,
                            depth,
                            nodes_expanded,
                            dead_ends,
                            dead_branches,
                            best_depth_reached,
                            False,
                        )
                    if ev.sig in visited:
                        continue
                    if ev.outside == 0:
                        dead_ends += 1
                        visited.add(ev.sig)
                        continue
                    had_child = True
                    bonus = (_BORDER_LINE_BONUS if on_border else 0.0) + min(cw, _CLUE_LINE_BONUS_CAP) * _CLUE_LINE_BONUS_SCALE
                    next_cands.append((ev.heuristic + bonus, ev.outside, ev.box, (kind, param), ev.sig, res))

            if not had_child:
                dead_branches += 1

        if budget_exhausted or not next_cands:
            break
        next_cands.sort(key=lambda item: item[0], reverse=True)
        new_beam: List[_BeamItem] = []
        for score, _, nbox, lkey, nsig, res in next_cands:
            if nsig in visited:
                continue
            visited.add(nsig)
            new_beam.append((score, 0, nbox, lkey, res))
            if len(new_beam) >= beam_width:
                break
        if not new_beam:
            break
        beam = new_beam
        if depth == max_depth:
            budget_exhausted = True

    return _BeamSearchResult(
        False,
        None,
        nodes_expanded,
        dead_ends,
        dead_branches,
        best_depth_reached,
        budget_exhausted,
    )


def _probe_pleat_and_flap_shortcuts(
    ctx: _GreedySolverContext,
    design: PuzzleDesign,
    max_depth: int,
) -> Tuple[Optional[str], Optional[int]]:
    """Probe whether 1 parallel Z-pleat or 1 corner-flap unlocks a quick whole-packet solve.

    Returns `("pleat", total_steps)` when a parallel 2-line Z-pleat succeeds,
    `("simple", total_steps)` when a single whole-packet diagonal fold + simple suffix
    succeeds, or `(None, None)` when neither probe solves the sheet.
    """
    nw = design.sim_grid_w
    nh = design.sim_grid_h
    px0, py0, d40 = ctx.init_px, ctx.init_py, ctx.init_d4
    sub_depth = min(4, max(1, max_depth - 2))
    dp_vals = (1, 2) if design.subgrid == 1 else (1, 2, 4)

    # Pre-filter candidate orthogonal coordinates against intact front edges once
    valid_orth: Dict[str, List[int]] = {}
    for kind in ("V", "H"):
        coords = px0 if kind == "V" else py0
        lim = nw if kind == "V" else nh
        kept: List[int] = []
        for p in range(1, lim):
            p4 = 4 * p
            if not any((coords[t1] > p4) != (coords[t2] > p4) for t1, t2 in ctx.intact_front_edges):
                kept.append(p)
        valid_orth[kind] = kept

    # Probe A: parallel 2-line Z-pleats on initial flat sheet (steps by 1 sim unit to cover subgrid=2 0.5x pleats)
    pleat_cands: List[Tuple[float, _SolverState, _SolverEval]] = []
    for kind in ("V", "H"):
        ref_tbl = _KIND_REF_TABLE[kind]
        coords = px0 if kind == "V" else py0
        valid_set = set(valid_orth[kind])
        for p1 in valid_orth[kind]:
            p1_4 = 4 * p1
            for dp in dp_vals:
                p2 = p1 + dp
                if p2 not in valid_set:
                    continue
                if ctx.clue_line_weight.get((kind, p1), 0) == 0 and ctx.clue_line_weight.get((kind, p2), 0) == 0:
                    continue
                p2_4 = 4 * p2
                shift = 2 * (p2_4 - p1_4)
                for move_hi in (True, False):
                    npx = list(px0)
                    npy = list(py0)
                    nd4 = list(d40)
                    arr = npx if kind == "V" else npy
                    for i in range(ctx.num_tris):
                        c = coords[i]
                        if move_hi:
                            if c > p2_4:
                                arr[i] = c - shift
                            elif c > p1_4:
                                arr[i] = 2 * p1_4 - c
                                nd4[i] = ref_tbl[d40[i]]
                        else:
                            if c < p1_4:
                                arr[i] = c + shift
                            elif c < p2_4:
                                arr[i] = 2 * p2_4 - c
                                nd4[i] = ref_tbl[d40[i]]
                    t_px, t_py, t_d4 = tuple(npx), tuple(npy), tuple(nd4)
                    pos_2d = _evaluate_solver_state_2d(ctx, t_px, t_py)
                    if pos_2d is None:
                        continue
                    front_pos, back_pos = pos_2d
                    for top_outer in (True, False):
                        nzs = [0] * ctx.num_tris
                        for i in range(ctx.num_tris):
                            c = coords[i]
                            if move_hi:
                                if c > p2_4:
                                    nzs[i] = 2 if top_outer else 0
                                elif c > p1_4:
                                    nzs[i] = 1
                                else:
                                    nzs[i] = 0 if top_outer else 2
                            else:
                                if c < p1_4:
                                    nzs[i] = 2 if top_outer else 0
                                elif c < p2_4:
                                    nzs[i] = 1
                                else:
                                    nzs[i] = 0 if top_outer else 2
                        t_zs = tuple(nzs)
                        ev = _evaluate_solver_state_z(ctx, t_px, t_py, t_d4, t_zs, front_pos, back_pos)
                        if ev is not None:
                            if ev.solved:
                                return ("pleat", 2)
                            pleat_cands.append((ev.heuristic, (t_px, t_py, t_d4, t_zs), ev))

    probe_a_budget = 36
    pleat_cands.sort(key=lambda item: item[0], reverse=True)
    seen_sigs: Set[int] = set()
    tried = 0
    for _, st_p, ev_p in pleat_cands:
        if ev_p.sig in seen_sigs or probe_a_budget <= 0:
            continue
        seen_sigs.add(ev_p.sig)
        res_p = _run_whole_packet_beam_search(
            ctx,
            st_p,
            ev_p,
            beam_width=6,
            max_depth=sub_depth,
            max_nodes=min(15, probe_a_budget),
            skip_unclued_depth1_diag=False,
        )
        probe_a_budget -= res_p.nodes_expanded
        if res_p.solved and res_p.steps is not None:
            return ("pleat", 2 + res_p.steps)
        tried += 1
        if tried >= 3:
            break

    # Probe B: isolated single-corner diagonal folds via whole-packet reflection table
    flap_cands: List[Tuple[float, _SolverState, _SolverEval]] = []
    for d in dp_vals:
        if d >= nw or d >= nh:
            continue
        for kind, param in (("D2", d), ("D2", nw + nh - d), ("D1", nw - d), ("D1", -(nh - d))):
            if ctx.clue_line_weight.get((kind, param), 0) <= 0:
                continue
            surviving, _ = _evaluate_whole_packet_fold_pair(ctx, px0, py0, d40, ctx.init_z, kind, param)
            for st_f, ev_f in surviving:
                if ev_f.solved:
                    return ("simple", 1)
                flap_cands.append((ev_f.heuristic, st_f, ev_f))

    probe_b_budget = 24
    flap_cands.sort(key=lambda item: item[0], reverse=True)
    tried_f = 0
    for _, st_f, ev_f in flap_cands:
        if ev_f.sig in seen_sigs or probe_b_budget <= 0:
            continue
        seen_sigs.add(ev_f.sig)
        res_f = _run_whole_packet_beam_search(
            ctx,
            st_f,
            ev_f,
            beam_width=6,
            max_depth=sub_depth,
            max_nodes=min(20, probe_b_budget),
            skip_unclued_depth1_diag=False,
        )
        probe_b_budget -= res_f.nodes_expanded
        if res_f.solved and res_f.steps is not None:
            return ("simple", 1 + res_f.steps)
        tried_f += 1
        if tried_f >= 2:
            break

    return (None, None)


def simulate_greedy_human_solver(
    design: PuzzleDesign,
    beam_width: int = DEFAULT_SOLVER_BEAM_WIDTH,
    max_depth: int = DEFAULT_SOLVER_MAX_DEPTH,
    max_nodes: int = DEFAULT_SOLVER_MAX_NODES,
) -> HumanSolverReport:
    """Run a blind whole-packet human-strategy search without access to `design.steps`.

    Guides search purely by:
      - Unfolded visual boundaries (`clue_line_weight`) and picture continuity
        (`intact_front_edges` cannot be torn apart).
      - Dominant picture anchor alignment (`best_f`, `best_ox`, `best_oy`).
      - Exact whole-packet physical invariants (front/back collision rejection and
        permanent outward exposure of printed Side A on front/back pieces).
    """
    ctx = _build_solver_context(design)
    uses_advanced = _design_uses_advanced_technique(design)

    s0 = _evaluate_solver_state(ctx, ctx.init_px, ctx.init_py, ctx.init_d4, ctx.init_z)
    if s0 is None:
        return HumanSolverReport(
            greedy_solved=False,
            greedy_solution_steps=None,
            nodes_expanded=0,
            backtracks=0,
            dead_ends=1,
            uses_advanced_design=uses_advanced,
            bypasses_intended_technique=False,
            shorter_simple_solution=False,
            has_simple_shortcut=False,
            requires_advanced_technique=uses_advanced,
            budget_exhausted=False,
        )

    start_state: _SolverState = (ctx.init_px, ctx.init_py, ctx.init_d4, ctx.init_z)
    res = _run_whole_packet_beam_search(
        ctx,
        start_state,
        s0,
        beam_width=beam_width,
        max_depth=max_depth,
        max_nodes=max_nodes,
        skip_unclued_depth1_diag=True,
    )
    if res.solved and res.steps is not None:
        backtracks = max(0, res.nodes_expanded - res.steps) + res.dead_branches
        bypasses = uses_advanced
        shorter = res.steps < len(design.steps)
        return HumanSolverReport(
            greedy_solved=True,
            greedy_solution_steps=res.steps,
            nodes_expanded=res.nodes_expanded,
            backtracks=backtracks,
            dead_ends=res.dead_ends,
            uses_advanced_design=uses_advanced,
            bypasses_intended_technique=bypasses,
            shorter_simple_solution=shorter,
            has_simple_shortcut=(bypasses or shorter),
            requires_advanced_technique=False,
            budget_exhausted=False,
        )

    backtracks = max(0, res.nodes_expanded - res.best_depth_reached) + res.dead_branches
    probe_kind, probe_steps = (
        _probe_pleat_and_flap_shortcuts(ctx, design, max_depth)
        if uses_advanced
        else (None, None)
    )
    if probe_kind == "simple" and probe_steps is not None:
        shorter_p = probe_steps < len(design.steps)
        return HumanSolverReport(
            greedy_solved=True,
            greedy_solution_steps=probe_steps,
            nodes_expanded=res.nodes_expanded,
            backtracks=backtracks,
            dead_ends=res.dead_ends,
            uses_advanced_design=uses_advanced,
            bypasses_intended_technique=uses_advanced,
            shorter_simple_solution=shorter_p,
            has_simple_shortcut=(uses_advanced or shorter_p),
            pleat_or_flap_shortcut=False,
            requires_advanced_technique=False,
            budget_exhausted=False,
        )

    return HumanSolverReport(
        greedy_solved=False,
        greedy_solution_steps=None,
        nodes_expanded=res.nodes_expanded,
        backtracks=backtracks,
        dead_ends=res.dead_ends,
        uses_advanced_design=uses_advanced,
        bypasses_intended_technique=False,
        shorter_simple_solution=False,
        has_simple_shortcut=False,
        pleat_or_flap_shortcut=(probe_kind == "pleat"),
        requires_advanced_technique=uses_advanced,
        budget_exhausted=res.budget_exhausted,
    )


JUNCTION_FULL_REVEAL = 0.35
JUNCTION_ZERO_REVEAL = 0.50
MAX_JUNCTION_BONUS = 8.0


def _junction_bonus(junctions: int, reveal: float) -> float:
    window = JUNCTION_ZERO_REVEAL - JUNCTION_FULL_REVEAL
    concealment = max(0.0, min(1.0, (JUNCTION_ZERO_REVEAL - reveal) / window))
    return min(MAX_JUNCTION_BONUS, junctions) * concealment


def evaluate_deductive_difficulty(
    design: PuzzleDesign,
    beam_width: int = DEFAULT_SOLVER_BEAM_WIDTH,
    max_depth: int = DEFAULT_SOLVER_MAX_DEPTH,
    max_nodes: int = DEFAULT_SOLVER_MAX_NODES,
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

    # 1. Solver resistance & backtracking (0-36 pts)
    if not sr.greedy_solved:
        if sr.uses_advanced_design:
            # Rapid whole-packet contradiction (<= 3 nodes) gets full 36 pts;
            # budget-bounded deep dead-ends scale cleanly from 30..36 pts.
            if sr.nodes_expanded <= 3:
                solver_pts = 36.0
            else:
                solver_pts = 30.0 + min(6.0, 1.5 + 0.03 * sr.backtracks + 0.004 * sr.dead_ends)
        else:
            solver_pts = 22.0 + min(5.0, 0.06 * sr.backtracks + 0.003 * sr.dead_ends)
        if sr.pleat_or_flap_shortcut:
            solver_pts = max(0.0, solver_pts - 5.0)
    else:
        raw_pts = (
            min(14.0, (sr.greedy_solution_steps or 1) * 1.9)
            + min(10.0, sr.backtracks * 0.22)
            + min(6.0, sr.dead_ends * 0.008)
        )
        if sr.has_simple_shortcut:
            # Strict penalty with zero floor inversion so shortcuts always score lower
            # than equivalent honest solves and stay bounded below unsolved layouts.
            solver_pts = max(0.0, min(raw_pts, 24.0) - 4.0)
        else:
            solver_pts = raw_pts

    # 2. Clue stealth & decoy density (0-20 pts; calibrated to 3-class reveal ratio)
    reveal_pts = max(0.0, min(9.0, (0.68 - vc.clue_reveal_ratio) * 24.0))
    stealth_pts = min(5.5, vc.stealth_crease_ratio * 13.0)
    decoy_pts = min(5.5, (vc.decoy_seams / max(1, design.subgrid)) * 0.20)

    # 3. Fragmentation, floating islands & orientation entropy (up to 18.5 pts before penalties)
    frag_pts = min(7.0, max(0, m.front_islands - 1) * 1.1)
    rot_pts = min(5.0, max(0, len(m.rotations_used) - 1) * 1.7)
    from .engine import (
        SINGLE_AXIS_SLAB_RATIO,
        front_orientation_slab_stats,
        get_topology,
        has_intact_back,
        is_single_axis_slab,
    )

    intact_back = has_intact_back(m.back_islands)
    anchor_ratio = m.max_fragment_tris / max(1, len(design.front_tri_to_target))
    anchor_pts = 0.0 if intact_back else min(4.0, max(0.0, (0.60 - anchor_ratio) * 10.0))
    intact_back_pen = _INTACT_BACK_DEDUCTIVE_PENALTY if intact_back else 0.0
    float_pts = min(2.5, vc.floating_front_islands * 1.25)
    has_front = len(design.front_tri_to_target) > 0
    chunk_pen = (
        min(4.0, (anchor_ratio - 0.50) * 16.0)
        if (has_front and anchor_ratio > 0.50)
        else 0.0
    )
    topo = get_topology(design.sim_grid_w, design.sim_grid_h)
    orient_axes, top2_same_rot_ratio = front_orientation_slab_stats(topo, design.front_tri_to_target)
    # Apply slab penalty whenever front geometry exists (including 1-island monolithic layouts).
    single_axis_slab_pen = (
        min(
            DEDUCTIVE_SINGLE_AXIS_SLAB_CAP,
            (top2_same_rot_ratio - SINGLE_AXIS_SLAB_RATIO) * DEDUCTIVE_SINGLE_AXIS_SLAB_SLOPE,
        )
        if (has_front and is_single_axis_slab(orient_axes, top2_same_rot_ratio))
        else 0.0
    )

    # 4. Origami technique depth (0-28 pts)
    diag_pts = min(4.0, m.diagonal_folds * 1.5)
    adv_seq_pts = min(6.0, m.subset_folds * 2.0 + m.pocket_tucks * 3.0 + m.inside_reverses * 3.5)
    compound_pts = min(13.0, m.compound_folds * 10.5)
    is_cyc = any(
        s.fold_type == "cp_collapse" and bool(s.compound_params and s.compound_params.get("is_cyclic"))
        for s in design.steps
    )
    cp_pts = 0.0
    hg_pts = (10.0 + min(4.0, m.half_grid_folds * 0.8)) if m.half_grid_folds > 0 else 0.0
    if m.cp_collapses:
        dense = is_dense_acyclic_cp(vc.true_creases, vc.stealth_creases, design.sim_grid_w, sim_h=design.sim_grid_h)
        cp_pts = 16.5 if is_cyc or dense else 12.0
        # A simultaneous collapse gets up to eight extra technique points
        # for precision or concealed junctions. Keep the sequence bonus
        # for multi-step half-grid designs outside the CP solver.
        hg_pts = min(8.0, hg_pts)
        if (
            design.difficulty.lower() == "master" and design.subgrid == 1 and dense
            and not sr.has_simple_shortcut
            and qualifies_master_integer_cp_bonus(
                m.front_islands, m.back_islands, m.max_fragment_tris,
                len(design.front_tri_to_target), vc, design.sim_grid_w, design.sim_grid_h,
            )
        ):
            edges = extract_folded_edges(topo, design.states_by_step[-1])
            junctions, _ = count_crease_vertices(topo, edges)
            cp_pts += _junction_bonus(junctions, vc.clue_reveal_ratio)
        if not sr.has_simple_shortcut and len(design.steps) > 1:
            cp_pts += 2.5 if (m.cp_collapses >= 2 or m.compound_folds >= 1) else 1.5
    tech_pts = min(28.0, diag_pts + adv_seq_pts + max(compound_pts, cp_pts) + hg_pts)

    mirror_sym_pen = (
        MASTER_MIRROR_SYMMETRY_DEDUCTIVE_PENALTY
        if (design.difficulty.lower() == "master" and vc.mirror_symmetric)
        else 0.0
    )

    total = (
        solver_pts
        + reveal_pts
        + stealth_pts
        + decoy_pts
        + frag_pts
        + rot_pts
        + anchor_pts
        + float_pts
        + tech_pts
        - intact_back_pen
        - chunk_pen
        - single_axis_slab_pen
        - mirror_sym_pen
    )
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
    """Return tier-specific score adjustment for top-K candidate reranking.

    Rewards intuitive low-backtrack solves on `easy`/`medium` while penalizing
    simple-fold shortcuts and rewarding stealthier low-reveal crease layouts on
    `hard`/`expert`/`master`.
    """
    sr = report.solver
    vc = report.visual_clues
    diff = difficulty.lower()

    if diff == "easy":
        # Prefer clearly intuitive puzzles solvable without deep backtracking
        sol_adj = 6.0 if sr.greedy_solved else -8.0
        clarity_adj = -min(6.0, sr.backtracks * 0.12) + min(4.0, vc.clue_reveal_ratio * 12.0)
        return sol_adj + clarity_adj

    if diff == "medium":
        # Prefer puzzles that still yield to simple whole-packet logic after some searching
        if sr.greedy_solved:
            return 6.0 + min(5.0, sr.backtracks * 0.12 + sr.dead_ends * 0.005)
        return -2.0 + min(3.0, sr.backtracks * 0.05)

    if diff == "hard":
        # Reward non-shortcut candidates; strongly demote unintended simple shortcuts
        if not sr.greedy_solved:
            sol_adj = 8.0 - (5.0 if sr.pleat_or_flap_shortcut else 0.0)
        elif sr.has_simple_shortcut:
            sol_adj = -6.0
        else:
            sol_adj = min(4.0, sr.backtracks * 0.08)
        stealth_adj = min(
            4.0, vc.stealth_crease_ratio * 6.0 + max(0.0, (0.52 - vc.clue_reveal_ratio) * 10.0)
        )
        return sol_adj + stealth_adj

    if diff == "expert":
        if not sr.greedy_solved:
            sol_adj = 10.0 + (9.5 if is_interlocked else 0.0) - (5.0 if sr.pleat_or_flap_shortcut else 0.0)
        elif sr.has_simple_shortcut:
            sol_adj = -18.0
        else:
            sol_adj = 0.0
        stealth_adj = min(
            5.0, vc.stealth_crease_ratio * 6.0 + max(0.0, (0.52 - vc.clue_reveal_ratio) * 10.0)
        )
        return sol_adj + stealth_adj

    # master
    if not sr.greedy_solved:
        sol_adj = 10.0 + (8.0 if is_interlocked else 0.0) - (5.0 if sr.pleat_or_flap_shortcut else 0.0)
    elif sr.has_simple_shortcut:
        sol_adj = -22.0
    else:
        sol_adj = 0.0
    stealth_adj = min(
        5.0, vc.stealth_crease_ratio * 6.0 + max(0.0, (0.52 - vc.clue_reveal_ratio) * 10.0)
    )
    sym_adj = -MASTER_MIRROR_SYMMETRY_RERANK_PENALTY if vc.mirror_symmetric else 0.0
    return sol_adj + stealth_adj + sym_adj
