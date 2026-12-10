"""Exact computational origami folding engine for FoldingPuzzle.

Uses the crystallographic Coxeter reflection group of right-isosceles
quarter-square triangles: each unit cell [i, i+1] x [j, j+1] of an N x N sheet
is subdivided along both diagonals into 4 triangles (0=N, 1=E, 2=S, 3=W).
This triangulation is strictly closed under all horizontal (H), vertical (V),
main-diagonal (D1: x - y = c), and anti-diagonal (D2: x + y = c) grid folds.

Every candidate fold step (both whole-packet simple folds and independent
multi-layer subset flap folds) is verified against Justin's non-crossing
conditions so that every generated puzzle is 100% physically foldable by hand
without tearing or self-intersection, and folds into an M x M square whose:
  - Topmost layer everywhere has Side A facing UP (+1) -> complete picture
  - Bottommost layer everywhere has Side A facing DOWN (-1) -> solid dark back
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
import random
from typing import TYPE_CHECKING, Any, Dict, FrozenSet, List, NamedTuple, Optional, Sequence, Set, Tuple

if TYPE_CHECKING:
    from PIL import Image as PILImage

MAX_GRID_SIZE = 16
MAX_HALF_GRID_SIZE = MAX_GRID_SIZE // 2
MIN_COMPLEX_CP_FRONT_ISLANDS = 4
MIN_COMPLEX_CP_BACK_ISLANDS = 2
MAX_COMPLEX_CP_ANCHOR_RATIO = 0.50
MIN_COMPLEX_CP_STEALTH_AT_8X8 = 16
MIN_COMPLEX_CP_TRUE_CREASES_AT_8X8 = 48

# Quarter-triangle sample offsets inside a 4x-scaled cell [4i, 4i+4] x [4j, 4j+4]
# 0 = North, 1 = East, 2 = South, 3 = West
Q_TO_OFFSET_4X: Dict[int, Tuple[int, int]] = {
    0: (2, 1),
    1: (3, 2),
    2: (2, 3),
    3: (1, 2),
}
OFFSET_4X_TO_Q: Dict[Tuple[int, int], int] = {v: k for k, v in Q_TO_OFFSET_4X.items()}

DIFFICULTY_PRESETS: Dict[str, Dict[str, object]] = {
    "easy": {
        "label": "Easy",
        "allow_diagonal": False,
        "allow_subset": False,
        "allow_tuck": False,
        "allow_reverse": False,
        "allow_compound": False,
        "allow_half_grid": False,
        "allow_cp_solver": False,
        "min_steps": 4,
        "max_steps": 5,
        "min_front_islands": 2,
        "target_islands": 4,
        "max_fragment_ratio": 0.60,
        "beam_width": 5,
    },
    "medium": {
        "label": "Medium",
        "allow_diagonal": True,
        "allow_subset": False,
        "allow_tuck": False,
        "allow_reverse": False,
        "allow_compound": False,
        "allow_half_grid": False,
        "allow_cp_solver": False,
        "min_steps": 5,
        "max_steps": 8,
        "min_front_islands": 4,
        "target_islands": 6,
        "max_fragment_ratio": 0.45,
        "beam_width": 6,
    },
    "hard": {
        "label": "Hard",
        "allow_diagonal": True,
        "allow_subset": True,
        "allow_tuck": True,
        "allow_reverse": True,
        "allow_compound": False,
        "allow_half_grid": False,
        "allow_cp_solver": False,
        "min_steps": 5,
        "max_steps": 8,
        "min_front_islands": 4,
        "target_islands": 7,
        "max_fragment_ratio": 0.45,
        "beam_width": 7,
    },
    "expert": {
        "label": "Expert",
        "allow_diagonal": True,
        "allow_subset": True,
        "allow_tuck": True,
        "allow_reverse": True,
        "allow_compound": True,
        "allow_half_grid": False,
        "allow_cp_solver": True,
        "min_steps": 4,
        "max_steps": 10,
        "min_front_islands": 5,
        "target_islands": 8,
        "max_fragment_ratio": 0.40,
        "beam_width": 8,
    },
    "master": {
        "label": "Master",
        "allow_diagonal": True,
        "allow_subset": True,
        "allow_tuck": True,
        "allow_reverse": True,
        "allow_compound": True,
        "allow_half_grid": True,
        "allow_cp_solver": True,
        "min_steps": 4,
        "max_steps": 10,
        "min_front_islands": 5,
        "target_islands": 10,
        "max_fragment_ratio": 0.38,
        "beam_width": 8,
    },
}


@dataclass(frozen=True)
class TriangleState:
    """State of a single atomic quarter-triangle at a given step.

    Coordinates `verts_2x` are in 2x simulation grid units (so an 8x8 sheet with
    subgrid=1 spans 0..16, and with subgrid=2 spans 0..32).
    `pos_4x` is the exact integer sample point in 4x simulation grid units.
    `z` is the rank-compressed vertical layer index (0 = bottommost, max = topmost).
    `nz` is +1 if printed Side A faces UP toward the viewer, or -1 if Side A faces DOWN.
    """

    tri_id: int
    verts_2x: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]
    pos_4x: Tuple[int, int]
    z: int
    nz: int


@dataclass(frozen=True)
class FoldStep:
    """A single physically executable fold or compound origami collapse operation."""

    step_index: int
    kind: str  # "V", "H", "D1", "D2", or "MULTI" for multi-crease collapses
    param: int  # integer line constant in 1x simulation grid units
    move_sign: int  # -1 or +1 indicating which half-plane swings across the line
    valley: bool  # True = fold forward/over top (+z), False = mountain/behind (-z)
    is_subset: bool  # True if only an unblocked top/bottom connected flap moves
    moved_tri_ids: Tuple[int, ...]
    description: str
    fold_type: str = "simple"  # "simple", "flap", "pocket_tuck", "inside_reverse", "sink", "squash", "swivel", "waterbomb", "twist"
    tuck_after_z: Optional[int] = None
    compound_params: Optional[Dict[str, object]] = None
    crease_segments: Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...] = ()

    def crease_endpoints_grid(self, grid_size: int, subgrid: int = 1) -> Tuple[Tuple[float, float], Tuple[float, float]]:
        """Clip infinite crease line to [0, grid_size]^2 in visual 1x grid coordinates."""
        if self.kind == "MULTI" or (self.kind not in ("V", "H", "D1", "D2") and self.crease_segments):
            if self.crease_segments:
                return (self.crease_segments[0][0], self.crease_segments[0][1])
            g_vis = float(grid_size)
            return ((0.0, 0.0), (g_vis, g_vis))
        pts: List[Tuple[float, float]] = []
        sub = max(1, subgrid)
        g = float(grid_size * sub)
        p = float(self.param)
        if self.kind == "V":
            return ((p / sub, 0.0), (p / sub, g / sub))
        if self.kind == "H":
            return ((0.0, p / sub), (g / sub, p / sub))
        if self.kind == "D1":
            # x - y = p => y = x - p, x = y + p
            for x in (0.0, g):
                y = x - p
                if 0.0 <= y <= g:
                    pts.append((x, y))
            for y in (0.0, g):
                x = y + p
                if 0.0 < x < g:
                    pts.append((x, y))
        elif self.kind == "D2":
            # x + y = p => y = p - x
            for x in (0.0, g):
                y = p - x
                if 0.0 <= y <= g:
                    pts.append((x, y))
            for y in (0.0, g):
                x = p - y
                if 0.0 < x < g:
                    pts.append((x, y))
        unique: List[Tuple[float, float]] = []
        for pt in pts:
            if all(abs(pt[0] - u[0]) > 1e-6 or abs(pt[1] - u[1]) > 1e-6 for u in unique):
                unique.append(pt)
        if len(unique) >= 2:
            return (
                (unique[0][0] / sub, unique[0][1] / sub),
                (unique[1][0] / sub, unique[1][1] / sub),
            )
        return ((0.0, 0.0), (float(grid_size), float(grid_size)))


@dataclass(frozen=True)
class PuzzleMetrics:
    """Structural complexity and playability metrics of a generated puzzle."""

    total_steps: int
    diagonal_folds: int
    subset_folds: int
    front_islands: int
    back_islands: int
    rotations_used: Tuple[int, ...]  # subset of (0, 90, 180, 270)
    clue_edges: int  # unfolded edges where picture directly touches dark back
    max_fragment_tris: int  # size of largest contiguous picture island (out of 4*sim_M^2)
    score: float
    pocket_tucks: int = 0
    inside_reverses: int = 0
    compound_folds: int = 0
    half_grid_folds: int = 0
    cp_collapses: int = 0
    is_interlocked: bool = False
    rerank_adjustment: float = 0.0
    deductive_score: Optional[float] = None
    difficulty_grade: Optional[str] = None
    clue_reveal_ratio: float = 0.0
    stealth_creases: int = 0
    decoy_seams: int = 0
    greedy_solved: Optional[bool] = None
    solver_backtracks: Optional[int] = None
    requires_advanced_technique: Optional[bool] = None
    has_simple_shortcut: Optional[bool] = None

    @property
    def final_score(self) -> float:
        return self.score + self.rerank_adjustment


@dataclass
class PuzzleDesign:
    """Complete mathematical specification of a generated FoldingPuzzle."""

    grid_size: int  # visual N (e.g. 8 for 8x8 unfolded sheet)
    target_size: int  # visual M (e.g. 4 for 4x4 folded square)
    difficulty: str
    seed: int
    steps: List[FoldStep]
    states_by_step: List[List[TriangleState]]  # length = len(steps) + 1
    target_origin: Tuple[int, int]  # (min_x, min_y) in 1x simulation grid units
    front_tri_to_target: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]]
    # Maps unfolded tri_id -> its 3 vertices in 2x simulation target-local coords [0..2*sim_target]^2
    back_tri_ids: Set[int]
    gray_tri_ids: Set[int]
    metrics: PuzzleMetrics = field(default_factory=lambda: PuzzleMetrics(0, 0, 0, 0, 0, (0,), 0, 0, 0.0, 0, 0, 0, 0))
    subgrid: int = 1  # 1 = integer grid creases, 2 = half-grid creases (0.5 visual units)

    @property
    def sim_grid(self) -> int:
        return self.grid_size * self.subgrid

    @property
    def sim_target(self) -> int:
        return self.target_size * self.subgrid

    def unfolded_verts_2x(self, tri_id: int) -> Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]:
        return self.states_by_step[0][tri_id].verts_2x

    def to_dict(self) -> Dict[str, object]:
        """Serialize full puzzle design + step states for JSON / Web Studio."""
        return {
            "grid_size": self.grid_size,
            "target_size": self.target_size,
            "subgrid": self.subgrid,
            "difficulty": self.difficulty,
            "seed": self.seed,
            "target_origin": list(self.target_origin),
            "front_tri_to_target": {
                str(tid): [list(v) for v in verts]
                for tid, verts in self.front_tri_to_target.items()
            },
            "back_tri_ids": sorted(self.back_tri_ids),
            "gray_tri_ids": sorted(self.gray_tri_ids),
            "metrics": {
                "total_steps": self.metrics.total_steps,
                "diagonal_folds": self.metrics.diagonal_folds,
                "subset_folds": self.metrics.subset_folds,
                "pocket_tucks": self.metrics.pocket_tucks,
                "inside_reverses": self.metrics.inside_reverses,
                "compound_folds": self.metrics.compound_folds,
                "half_grid_folds": self.metrics.half_grid_folds,
                "cp_collapses": self.metrics.cp_collapses,
                "is_interlocked": self.metrics.is_interlocked,
                "front_islands": self.metrics.front_islands,
                "back_islands": self.metrics.back_islands,
                "rotations_used": list(self.metrics.rotations_used),
                "clue_edges": self.metrics.clue_edges,
                "max_fragment_tris": self.metrics.max_fragment_tris,
                "score": round(self.metrics.score, 2),
                "rerank_adjustment": round(self.metrics.rerank_adjustment, 2),
                "final_score": round(self.metrics.final_score, 2),
                "deductive_score": (
                    round(self.metrics.deductive_score, 2)
                    if self.metrics.deductive_score is not None
                    else None
                ),
                "difficulty_grade": self.metrics.difficulty_grade,
                "clue_reveal_ratio": round(self.metrics.clue_reveal_ratio, 4),
                "stealth_creases": self.metrics.stealth_creases,
                "decoy_seams": self.metrics.decoy_seams,
                "greedy_solved": self.metrics.greedy_solved,
                "solver_backtracks": self.metrics.solver_backtracks,
                "requires_advanced_technique": self.metrics.requires_advanced_technique,
                "has_simple_shortcut": self.metrics.has_simple_shortcut,
            },
            "steps": [
                {
                    "step_index": st.step_index,
                    "kind": st.kind,
                    "param": st.param,
                    "move_sign": st.move_sign,
                    "valley": st.valley,
                    "is_subset": st.is_subset,
                    "fold_type": st.fold_type,
                    "tuck_after_z": st.tuck_after_z,
                    "compound_params": st.compound_params,
                    "moved_tri_ids": list(st.moved_tri_ids),
                    "description": st.description,
                    "crease_line": [list(p) for p in st.crease_endpoints_grid(self.grid_size, self.subgrid)],
                    "crease_segments": [[list(a), list(b), pol] for a, b, pol in st.crease_segments],
                }
                for st in self.steps
            ],
            "states_by_step": [
                [
                    {
                        "tri_id": ts.tri_id,
                        "verts_2x": [list(v) for v in ts.verts_2x],
                        "pos_4x": list(ts.pos_4x),
                        "z": ts.z,
                        "nz": ts.nz,
                    }
                    for ts in step_state
                ]
                for step_state in self.states_by_step
            ],
        }


class SheetTopology:
    """Precomputed topology and adjacency of the 4*N^2 quarter-triangle mesh."""

    def __init__(self, grid_size: int) -> None:
        self.grid_size = grid_size
        self.num_tris = 4 * grid_size * grid_size
        self.init_verts_2x: List[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]] = []
        self.init_pos_4x: List[Tuple[int, int]] = []
        self.adj: List[List[Tuple[int, int]]] = [[] for _ in range(self.num_tris)]
        # Each sheet edge: (t1, t2) where t1 < t2, plus matched vertex slot pairs on t1 & t2
        self.edges: List[Tuple[int, int]] = []
        self.edge_v_idx_t1: List[Tuple[int, int]] = []
        self.edge_v_idx_t2: List[Tuple[int, int]] = []

        for j in range(grid_size):
            for i in range(grid_size):
                x0, y0 = 2 * i, 2 * j
                cx, cy = x0 + 1, y0 + 1
                corners = [(x0, y0), (x0 + 2, y0), (x0 + 2, y0 + 2), (x0, y0 + 2)]
                for q in range(4):
                    v0 = corners[q]
                    v1 = corners[(q + 1) % 4]
                    v2 = (cx, cy)
                    self.init_verts_2x.append((v0, v1, v2))
                    dx, dy = Q_TO_OFFSET_4X[q]
                    self.init_pos_4x.append((4 * i + dx, 4 * j + dy))

        # Build undirected sheet edges by matching shared unfolded 2x segments
        seg_to_tri: Dict[Tuple[Tuple[int, int], Tuple[int, int]], Tuple[int, int, int]] = {}
        for tid, verts in enumerate(self.init_verts_2x):
            for ia, ib in ((0, 1), (1, 2), (2, 0)):
                a, b = verts[ia], verts[ib]
                seg = (a, b) if a < b else (b, a)
                if seg in seg_to_tri:
                    other, o_ia, o_ib = seg_to_tri[seg]
                    eid = len(self.edges)
                    if other < tid:
                        self.edges.append((other, tid))
                        self.edge_v_idx_t1.append((o_ia, o_ib))
                        u_other = self.init_verts_2x[other]
                        pair_t2 = (ia, ib) if verts[ia] == u_other[o_ia] else (ib, ia)
                        self.edge_v_idx_t2.append(pair_t2)
                    else:
                        self.edges.append((tid, other))
                        self.edge_v_idx_t1.append((ia, ib))
                        u_other = self.init_verts_2x[other]
                        pair_t2 = (o_ia, o_ib) if u_other[o_ia] == verts[ia] else (o_ib, o_ia)
                        self.edge_v_idx_t2.append(pair_t2)
                    self.adj[other].append((tid, eid))
                    self.adj[tid].append((other, eid))
                else:
                    seg_to_tri[seg] = (tid, ia, ib)


_TOPOLOGY_CACHE: Dict[int, SheetTopology] = {}


def get_topology(grid_size: int) -> SheetTopology:
    if grid_size not in _TOPOLOGY_CACHE:
        _TOPOLOGY_CACHE[grid_size] = SheetTopology(grid_size)
    return _TOPOLOGY_CACHE[grid_size]


def eval_side_4x(kind: str, param: int, x4: int, y4: int) -> int:
    p4 = 4 * param
    if kind == "V":
        return x4 - p4
    if kind == "H":
        return y4 - p4
    if kind == "D1":
        return (x4 - y4) - p4
    if kind == "D2":
        return (x4 + y4) - p4
    raise ValueError(f"Unknown crease kind: {kind}")


def reflect_2x(kind: str, param: int, x2: int, y2: int) -> Tuple[int, int]:
    p2 = 2 * param
    if kind == "V":
        return (2 * p2 - x2, y2)
    if kind == "H":
        return (x2, 2 * p2 - y2)
    if kind == "D1":
        return (y2 + p2, x2 - p2)
    if kind == "D2":
        return (p2 - y2, p2 - x2)
    raise ValueError(f"Unknown crease kind: {kind}")


def reflect_4x(kind: str, param: int, x4: int, y4: int) -> Tuple[int, int]:
    p4 = 4 * param
    if kind == "V":
        return (2 * p4 - x4, y4)
    if kind == "H":
        return (x4, 2 * p4 - y4)
    if kind == "D1":
        return (y4 + p4, x4 - p4)
    if kind == "D2":
        return (p4 - y4, p4 - x4)
    raise ValueError(f"Unknown crease kind: {kind}")


def shared_folded_segment_and_sides(
    s1: TriangleState, s2: TriangleState, vi_a: int, vi_b: int
) -> Tuple[Tuple[Tuple[int, int], Tuple[int, int]], int, int]:
    """Return canonical folded segment (A, B) shared by adjacent triangles s1, s2,
    and the signed side (-1 or +1) of s1 and s2 relative to directed vector A -> B.
    """
    va, vb = s1.verts_2x[vi_a], s1.verts_2x[vi_b]
    a, b = (va, vb) if va < vb else (vb, va)
    # Determine side using 4x sample points vs 2*a -> 2*b
    ax4, ay4 = 2 * a[0], 2 * a[1]
    bx4, by4 = 2 * b[0], 2 * b[1]
    dx, dy = bx4 - ax4, by4 - ay4
    c1 = dx * (s1.pos_4x[1] - ay4) - dy * (s1.pos_4x[0] - ax4)
    c2 = dx * (s2.pos_4x[1] - ay4) - dy * (s2.pos_4x[0] - ax4)
    side1 = 1 if c1 > 0 else -1
    side2 = 1 if c2 > 0 else -1
    return (a, b), side1, side2


def check_non_crossing(topo: SheetTopology, state: Sequence[TriangleState]) -> bool:
    """Verify Justin's flat-foldability non-crossing conditions across every mesh edge."""
    # Check distinct z at every occupied pos_4x
    seen_pos_z: Dict[Tuple[int, int], Set[int]] = defaultdict(set)
    for ts in state:
        zs = seen_pos_z[ts.pos_4x]
        if ts.z in zs:
            return False
        zs.add(ts.z)

    # Group sheet connections by their 2D folded segment
    # Bridges: (z_neg, z_pos)
    # Hinges on side -1: (z_lo, z_hi)
    # Hinges on side +1: (z_lo, z_hi)
    seg_bridges: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)
    seg_hinges_neg: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)
    seg_hinges_pos: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)

    for eid, (t1, t2) in enumerate(topo.edges):
        s1, s2 = state[t1], state[t2]
        vi_a, vi_b = topo.edge_v_idx_t1[eid]
        seg, side1, side2 = shared_folded_segment_and_sides(s1, s2, vi_a, vi_b)
        if side1 == side2:
            zlo, zhi = (s1.z, s2.z) if s1.z < s2.z else (s2.z, s1.z)
            if side1 < 0:
                seg_hinges_neg[seg].append((zlo, zhi))
            else:
                seg_hinges_pos[seg].append((zlo, zhi))
        else:
            z_neg = s1.z if side1 < 0 else s2.z
            z_pos = s2.z if side1 < 0 else s1.z
            seg_bridges[seg].append((z_neg, z_pos))

    all_segs = set(seg_bridges.keys()) | set(seg_hinges_neg.keys()) | set(seg_hinges_pos.keys())
    for seg in all_segs:
        bridges = seg_bridges.get(seg, [])
        h_neg = seg_hinges_neg.get(seg, [])
        h_pos = seg_hinges_pos.get(seg, [])

        # 1. Two bridges cannot cross in z
        nb = len(bridges)
        if nb > 1:
            bridges.sort()
            for i in range(nb - 1):
                if bridges[i][1] >= bridges[i + 1][1]:
                    return False

        # 2. Same-side hinges cannot partially interleave
        for hinges in (h_neg, h_pos):
            nh = len(hinges)
            if nh > 1:
                hinges.sort(key=lambda x: (x[0], -x[1]))
                for i in range(nh):
                    lo1, hi1 = hinges[i]
                    for j in range(i + 1, nh):
                        lo2, hi2 = hinges[j]
                        if lo2 >= hi1:
                            break
                        if hi2 > hi1:
                            return False

        # 3. Hinge on side s cannot trap a bridge at height inside [zlo, zhi] on side s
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


def check_mesh_isometry(topo: SheetTopology, state: Sequence[TriangleState]) -> bool:
    """Verify exact piecewise isometric continuity of the quarter-triangle mesh:
    1. Every triangle preserves its exact quarter-square area (`abs(cross) == 2` in 2x coords).
    2. Every shared unfolded sheet edge maps to identical vertex coordinates on both sides.
    """
    if len(state) != topo.num_tris:
        return False
    for ts in state:
        (x0, y0), (x1, y1), (x2, y2) = ts.verts_2x
        if abs((x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)) != 2:
            return False
    for eid, (t1, t2) in enumerate(topo.edges):
        s1, s2 = state[t1], state[t2]
        ia, ib = topo.edge_v_idx_t1[eid]
        ja, jb = topo.edge_v_idx_t2[eid]
        if s1.verts_2x[ia] != s2.verts_2x[ja] or s1.verts_2x[ib] != s2.verts_2x[jb]:
            return False
    return True


def _fmt_param(param: int, subgrid: int = 1) -> str:
    sub = max(1, subgrid)
    val = param / sub
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:g}"


def describe_fold(
    kind: str,
    param: int,
    move_sign: int,
    valley: bool,
    is_subset: bool,
    grid_size: int,
    fold_type: str = "simple",
    subgrid: int = 1,
    compound_params: Optional[Dict[str, object]] = None,
) -> str:
    sim_grid = grid_size * max(1, subgrid)
    cp = compound_params or {}
    tr = bool(cp.get("transpose", False))
    fx = bool(cp.get("flip_x", False))
    fy = bool(cp.get("flip_y", False))

    if fold_type == "squash":
        vx_t, vy_t = _d4_apply_pt_f(
            float(int(cp.get("vx", 2))),
            float(int(cp.get("vy", 2))),
            float(sim_grid),
            tr,
            fx,
            fy,
        )
        vx_s = _fmt_param(int(round(vx_t)), subgrid)
        vy_s = _fmt_param(int(round(vy_t)), subgrid)
        edge_dir = _d4_dir_name(*_d4_apply_dir(0, -1, tr, fx, fy))
        return (
            f"Squash fold (open pocket flat): pry open folded pocket at ({vx_s}, {vy_s}) "
            f"and flatten its {edge_dir} edge."
        )
    if fold_type == "swivel":
        vx_t, vy_t = _d4_apply_pt_f(
            float(int(cp.get("vx", 2))),
            float(int(cp.get("vy", 2))),
            float(sim_grid),
            tr,
            fx,
            fy,
        )
        vx_s = _fmt_param(int(round(vx_t)), subgrid)
        vy_s = _fmt_param(int(round(vy_t)), subgrid)
        return f"Swivel collapse (simultaneous 4-crease vertex): swivel around ({vx_s}, {vy_s}) across orthogonal and 45° creases."
    if fold_type == "waterbomb":
        if cp.get("vy2") is not None:
            pockets_pair = "left & right" if tr else "top & bottom"
            wings_pair = "top/bottom" if tr else "left/right"
            return (
                f"Double waterbomb collapse (simultaneous 4-vertex base): collapse {pockets_pair} "
                f"diagonal pockets while folding {wings_pair} wings inward."
            )
        pocket_dir = _d4_dir_name(*_d4_apply_dir(0, -1, tr, fx, fy))
        wings_pair = "top/bottom" if pocket_dir in ("left", "right") else "left/right"
        return (
            f"Waterbomb strip collapse (simultaneous 2-vertex base): collapse both {pocket_dir} 45° diagonal pockets "
            f"while folding outer {wings_pair} wings inward."
        )
    if fold_type == "twist":
        c0 = int(cp.get("c0", 3))
        c1 = int(cp.get("c1", 4))
        ax, ay = _d4_apply_pt_f(float(c0), float(c0), float(sim_grid), tr, fx, fy)
        bx, by = _d4_apply_pt_f(float(c1), float(c1), float(sim_grid), tr, fx, fy)
        x0, x1 = int(round(min(ax, bx))), int(round(max(ax, bx)))
        y0, y1 = int(round(min(ay, by))), int(round(max(ay, by)))
        x0_s = _fmt_param(x0, subgrid)
        x1_s = _fmt_param(x1, subgrid)
        y0_s = _fmt_param(y0, subgrid)
        y1_s = _fmt_param(y1, subgrid)
        center_box = f"[{x0_s}..{x1_s}]²" if (x0 == y0 and x1 == y1) else f"[{x0_s}..{x1_s}]×[{y0_s}..{y1_s}]"
        return (
            f"Origami 90° square twist: rotate center {center_box} by 90° while collapsing all "
            "4 pleated corner pairs simultaneously."
        )

    p_str = _fmt_param(param, subgrid)
    flap_prefix = "top flap" if (is_subset and valley) else ("bottom flap" if is_subset else "sheet")
    if kind == "V":
        side_name = "left side" if move_sign < 0 else "right side"
        line_desc = f"vertical column line x = {p_str}"
    elif kind == "H":
        side_name = "top side" if move_sign < 0 else "bottom side"
        line_desc = f"horizontal row line y = {p_str}"
    elif kind == "D1":
        side_name = "upper-right" if move_sign > 0 else "lower-left"
        line_desc = f"diagonal (45°) line x - y = {p_str}"
    elif kind == "D2":
        side_name = "upper-left" if move_sign < 0 else "lower-right"
        line_desc = f"diagonal (45°) line x + y = {p_str}"
    else:
        side_name = "moving side"
        line_desc = f"{kind} = {p_str}"

    if fold_type == "sink":
        return (
            f"Closed corner sink (invert folded pyramid inward): sink {side_name} corner pyramid "
            f"across {line_desc} between inner layers."
        )
    if fold_type == "pocket_tuck":
        dir_word = "forward" if valley else "behind"
        return (
            f"Pocket tuck (fold {dir_word} and slide between layers): fold {side_name} {flap_prefix} "
            f"{dir_word} across {line_desc} and tuck into the open pocket between layers."
        )
    if fold_type == "inside_reverse":
        return (
            f"Inside-reverse fold (push folded edge inward): open the layers and "
            f"reverse-fold {side_name} across {line_desc} between outer layers."
        )
    if fold_type == "flap" or is_subset:
        if valley:
            return f"Partial-flap valley fold (lift top flap only): fold {side_name} top flap across {line_desc}."
        return f"Partial-flap mountain fold (fold bottom flap only): fold {side_name} bottom flap across {line_desc}."

    action = "Valley fold (forward over top)" if valley else "Mountain fold (behind underneath)"
    return f"{action}: fold {side_name} {flap_prefix} across {line_desc}."


def apply_fold_to_subset(
    state: Sequence[TriangleState],
    moving_ids: Sequence[int] | Set[int],
    kind: str,
    param: int,
    valley: bool,
    fold_type: str = "simple",
    tuck_after_z: Optional[int] = None,
) -> List[TriangleState]:
    if fold_type == "sink" and tuck_after_z is not None:
        return apply_closed_sink(state, moving_ids, kind, param, tuck_after_z)
    moving_set = set(moving_ids)
    z_vals = [ts.z for ts in state]
    z_max, z_min = max(z_vals), min(z_vals)
    span = (z_max - z_min) + 2
    updated: List[TriangleState] = []
    for ts in state:
        if ts.tri_id in moving_set:
            v0, v1, v2 = ts.verts_2x
            nv = (
                reflect_2x(kind, param, v0[0], v0[1]),
                reflect_2x(kind, param, v1[0], v1[1]),
                reflect_2x(kind, param, v2[0], v2[1]),
            )
            np4 = reflect_4x(kind, param, ts.pos_4x[0], ts.pos_4x[1])
            if tuck_after_z is None:
                nz_val = (z_max + 1 + (z_max - ts.z)) if valley else (z_min - 1 - (ts.z - z_min))
                nz_scaled = nz_val * span
            elif fold_type == "inside_reverse":
                # Inside-reverse preserves internal z ordering while inserting into the pocket
                nz_scaled = tuck_after_z * span + 1 + (ts.z - z_min)
            else:
                # Pocket tuck swings the flap rigidly, inverting its internal z order
                nz_scaled = tuck_after_z * span + 1 + (z_max - ts.z)
            updated.append(TriangleState(ts.tri_id, nv, np4, nz_scaled, -ts.nz))
        else:
            updated.append(TriangleState(ts.tri_id, ts.verts_2x, ts.pos_4x, ts.z * span, ts.nz))

    # Rank-compress z to 0..K-1
    unique_z = sorted({ts.z for ts in updated})
    z_rank = {zv: idx for idx, zv in enumerate(unique_z)}
    return [
        TriangleState(ts.tri_id, ts.verts_2x, ts.pos_4x, z_rank[ts.z], ts.nz)
        for ts in updated
    ]


def compute_subset_flap_candidates(
    topo: SheetTopology,
    state: Sequence[TriangleState],
    kind: str,
    param: int,
    move_sign: int,
    valley: bool,
    include_subset: bool = True,
) -> List[Tuple[bool, Tuple[int, ...]]]:
    """Return valid moving triangle sets: always includes whole-half-plane if non-empty,
    plus all unblocked free connected flaps strictly smaller than the whole half-plane.
    """
    h_move: Set[int] = set()
    h_stay: Set[int] = set()
    for ts in state:
        if eval_side_4x(kind, param, ts.pos_4x[0], ts.pos_4x[1]) * move_sign > 0:
            h_move.add(ts.tri_id)
        else:
            h_stay.add(ts.tri_id)

    if not h_move or not h_stay:
        return []

    whole_tup = tuple(sorted(h_move))
    results: List[Tuple[bool, Tuple[int, ...]]] = [(False, whole_tup)]
    if not include_subset:
        return results

    # 1. Uncreased sheet continuity inside h_move
    must_follow: Dict[int, Set[int]] = defaultdict(set)
    bridges_by_seg: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[Tuple[int, int]]] = defaultdict(list)
    for eid, (t1, t2) in enumerate(topo.edges):
        in1, in2 = (t1 in h_move), (t2 in h_move)
        if in1 and in2:
            must_follow[t1].add(t2)
            must_follow[t2].add(t1)
        elif in1 != in2:
            tm = t1 if in1 else t2
            ts_id = t2 if in1 else t1
            vi_a, vi_b = topo.edge_v_idx_t1[eid]
            seg, _, _ = shared_folded_segment_and_sides(state[t1], state[t2], vi_a, vi_b)
            bridges_by_seg[seg].append((tm, ts_id))

    # Find sheet-connected components inside h_move; single component => no partial flap exists
    visited: Set[int] = set()
    comp_reps: List[int] = []
    for tid in whole_tup:
        if tid in visited:
            continue
        comp_reps.append(tid)
        q: deque[int] = deque([tid])
        visited.add(tid)
        while q:
            cur = q.popleft()
            for nxt in must_follow[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)

    if len(comp_reps) <= 1:
        return results

    # 2. Vertical layer closure inside h_move
    stacks_move: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
    for tid in whole_tup:
        stacks_move[state[tid].pos_4x].append((state[tid].z, tid))

    for stk in stacks_move.values():
        if len(stk) > 1:
            stk.sort()
            if valley:
                for i in range(len(stk)):
                    for j in range(i + 1, len(stk)):
                        must_follow[stk[i][1]].add(stk[j][1])
            else:
                for i in range(len(stk)):
                    for j in range(i):
                        must_follow[stk[i][1]].add(stk[j][1])

    # 3. Bridge ordering along crease line
    for br_list in bridges_by_seg.values():
        if len(br_list) > 1:
            br_list.sort(key=lambda item: state[item[1]].z)
            if valley:
                for i in range(len(br_list)):
                    for j in range(i + 1, len(br_list)):
                        must_follow[br_list[i][0]].add(br_list[j][0])
            else:
                for i in range(len(br_list)):
                    for j in range(i):
                        must_follow[br_list[i][0]].add(br_list[j][0])

    # 4. Enumerate all unblocked closed flaps across every connected component
    seen: Set[Tuple[int, ...]] = {whole_tup}
    for rep in comp_reps:
        closure: Set[int] = {rep}
        q = deque([rep])
        while q:
            cur = q.popleft()
            for nxt in must_follow[cur]:
                if nxt not in closure:
                    closure.add(nxt)
                    q.append(nxt)
        if 0 < len(closure) < len(h_move):
            tup = tuple(sorted(closure))
            if tup not in seen:
                seen.add(tup)
                results.append((True, tup))

    return results


def find_valid_tuck_and_reverse_levels(
    topo: SheetTopology,
    state: Sequence[TriangleState],
    moving_set: Set[int],
    kind: str,
    param: int,
    unique_zs: Sequence[int],
) -> Tuple[List[int], List[int], List[int]]:
    """Fast pre-filter returning plausible `(valley_tuck_zs, mountain_tuck_zs, inside_reverse_zs)`."""
    if len(unique_zs) < 2 or not moving_set:
        return [], [], []

    landing_pos = {
        reflect_4x(kind, param, state[tid].pos_4x[0], state[tid].pos_4x[1])
        for tid in moving_set
    }
    stay_land_zs: Set[int] = set()
    for ts in state:
        if ts.tri_id not in moving_set and ts.pos_4x in landing_pos:
            stay_land_zs.add(ts.z)
    if len(stay_land_zs) < 2:
        return [], [], []

    min_sl, max_sl = min(stay_land_zs), max(stay_land_zs)
    c_zs: List[int] = []
    m_z_min = min(state[tid].z for tid in moving_set)
    m_z_max = max(state[tid].z for tid in moving_set)
    spine_spans: List[Tuple[int, int]] = []

    for t1, t2 in topo.edges:
        m1 = t1 in moving_set
        m2 = t2 in moving_set
        if m1 != m2:
            c_zs.append(state[t2 if m1 else t1].z)
        elif m1 and m2:
            z1, z2 = state[t1].z, state[t2].z
            if z1 != z2:
                spine_spans.append((z1, z2) if z1 < z2 else (z2, z1))

    if not c_zs:
        return [], [], []

    c_min, c_max = min(c_zs), max(c_zs)
    valley_tucks: List[int] = []
    mtn_tucks: List[int] = []
    inside_revs: List[int] = []

    for tz in unique_zs[:-1]:
        if not (min_sl <= tz < max_sl):
            continue
        if c_max <= tz:
            valley_tucks.append(tz)
        elif c_min > tz:
            mtn_tucks.append(tz)
        elif m_z_min <= tz < m_z_max and c_min <= tz < c_max:
            if any(lo <= tz < hi for lo, hi in spine_spans):
                inside_revs.append(tz)

    return valley_tucks, mtn_tucks, inside_revs


def verify_pocket_tuck(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    nxt_state: Sequence[TriangleState],
    moving_set: Set[int],
    tuck_after_z: int,
    valley: bool,
) -> bool:
    """Verify an open-pocket tuck: moving flap lands between staying layers, attaches cleanly
    on one side of the pocket gap, and satisfies Justin's non-crossing conditions.
    """
    landing_pos = {nxt_state[tid].pos_4x for tid in moving_set}
    stay_zs = {ts.z for ts in prev_state if ts.tri_id not in moving_set and ts.pos_4x in landing_pos}
    if not (any(z <= tuck_after_z for z in stay_zs) and any(z > tuck_after_z for z in stay_zs)):
        return False

    for t1, t2 in topo.edges:
        m1, m2 = (t1 in moving_set), (t2 in moving_set)
        if m1 != m2:
            ts_id = t2 if m1 else t1
            if valley and prev_state[ts_id].z > tuck_after_z:
                return False
            if (not valley) and prev_state[ts_id].z <= tuck_after_z:
                return False

    return check_non_crossing(topo, nxt_state)


def verify_inside_reverse(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    nxt_state: Sequence[TriangleState],
    moving_set: Set[int],
    tuck_after_z: int,
) -> bool:
    """Verify an inside-reverse fold: moving spine spans both sides of the opening, outer
    staying layers bracket the landing zone, and the resulting state is non-crossing.
    """
    if not (
        any(prev_state[tid].z <= tuck_after_z for tid in moving_set)
        and any(prev_state[tid].z > tuck_after_z for tid in moving_set)
    ):
        return False

    landing_pos = {nxt_state[tid].pos_4x for tid in moving_set}
    stay_zs = {ts.z for ts in prev_state if ts.tri_id not in moving_set and ts.pos_4x in landing_pos}
    if not (any(z <= tuck_after_z for z in stay_zs) and any(z > tuck_after_z for z in stay_zs)):
        return False

    has_spine = False
    c_lo = False
    c_hi = False
    for t1, t2 in topo.edges:
        m1, m2 = (t1 in moving_set), (t2 in moving_set)
        if m1 and m2:
            if (prev_state[t1].z <= tuck_after_z) != (prev_state[t2].z <= tuck_after_z):
                has_spine = True
        elif m1 != m2:
            ts_id = t2 if m1 else t1
            if prev_state[ts_id].z <= tuck_after_z:
                c_lo = True
            else:
                c_hi = True

    return has_spine and c_lo and c_hi and check_non_crossing(topo, nxt_state)


def apply_closed_sink(
    state: Sequence[TriangleState],
    moving_ids: Sequence[int] | Set[int],
    kind: str,
    param: int,
    split_z: int,
) -> List[TriangleState]:
    """Execute a multi-layer origami Closed Corner Sink: reflect the folded corner pyramid
    across `(kind, param)` and invert all layers around pocket gap `(split_z, split_z + 1)`
    so closed pyramid ridges turn inside out between surrounding layers.
    """
    mset = set(moving_ids)
    z_vals = [ts.z for ts in state]
    z_min, z_max = min(z_vals), max(z_vals)
    span = (z_max - z_min) + 4
    below_count = (split_z - z_min) + 1
    out: List[TriangleState] = []
    for ts in state:
        if ts.tri_id in mset:
            v0, v1, v2 = ts.verts_2x
            nv = (
                reflect_2x(kind, param, v0[0], v0[1]),
                reflect_2x(kind, param, v1[0], v1[1]),
                reflect_2x(kind, param, v2[0], v2[1]),
            )
            np4 = reflect_4x(kind, param, ts.pos_4x[0], ts.pos_4x[1])
            if ts.z <= split_z:
                offset = 1 + (split_z - ts.z)
            else:
                offset = 1 + below_count + (z_max - ts.z)
            out.append(TriangleState(ts.tri_id, nv, np4, split_z * span + offset, -ts.nz))
        else:
            out.append(TriangleState(ts.tri_id, ts.verts_2x, ts.pos_4x, ts.z * span, ts.nz))

    uniq = sorted({t.z for t in out})
    z_rank = {zv: idx for idx, zv in enumerate(uniq)}
    return [TriangleState(t.tri_id, t.verts_2x, t.pos_4x, z_rank[t.z], t.nz) for t in out]


def verify_closed_sink(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    nxt_state: Sequence[TriangleState],
    moving_set: Set[int],
    split_z: int,
) -> bool:
    """Verify a multi-layer closed corner sink (invert folded pyramid inside pocket gap)."""
    mov_zs = {prev_state[tid].z for tid in moving_set}
    if len(mov_zs) < 3:
        return False
    if not (any(z <= split_z for z in mov_zs) and any(z > split_z for z in mov_zs)):
        return False

    landing_pos = {nxt_state[tid].pos_4x for tid in moving_set}
    stay_zs = {ts.z for ts in prev_state if ts.tri_id not in moving_set and ts.pos_4x in landing_pos}
    if not (any(z <= split_z for z in stay_zs) and any(z > split_z for z in stay_zs)):
        return False

    has_spine = False
    c_lo = False
    c_hi = False
    for t1, t2 in topo.edges:
        m1, m2 = (t1 in moving_set), (t2 in moving_set)
        if m1 and m2:
            if (prev_state[t1].z <= split_z) != (prev_state[t2].z <= split_z):
                has_spine = True
        elif m1 != m2:
            ts_id = t2 if m1 else t1
            if prev_state[ts_id].z <= split_z:
                c_lo = True
            else:
                c_hi = True

    return (
        has_spine
        and c_lo
        and c_hi
        and check_mesh_isometry(topo, nxt_state)
        and check_non_crossing(topo, nxt_state)
    )


def _verify_step(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    next_state: Sequence[TriangleState],
    moving_set: Set[int],
    fold_type: str,
    tuck_after_z: Optional[int],
    valley: bool,
    is_subset: bool = False,
) -> bool:
    """Verify a single fold step uniformly across generation, filtering, and replay."""
    if fold_type == "pocket_tuck":
        return tuck_after_z is not None and verify_pocket_tuck(
            topo, prev_state, next_state, moving_set, tuck_after_z, valley
        )
    if fold_type == "inside_reverse":
        return tuck_after_z is not None and verify_inside_reverse(
            topo, prev_state, next_state, moving_set, tuck_after_z
        )
    if fold_type == "sink":
        return tuck_after_z is not None and verify_closed_sink(
            topo, prev_state, next_state, moving_set, tuck_after_z
        )
    return check_non_crossing(topo, next_state)


def _d4_apply_pt(x: int, y: int, max_v: int, transpose: bool, flip_x: bool, flip_y: bool) -> Tuple[int, int]:
    if transpose:
        x, y = y, x
    if flip_x:
        x = max_v - x
    if flip_y:
        y = max_v - y
    return (x, y)


def _d4_inv_pt(x: int, y: int, max_v: int, transpose: bool, flip_x: bool, flip_y: bool) -> Tuple[int, int]:
    if flip_y:
        y = max_v - y
    if flip_x:
        x = max_v - x
    if transpose:
        x, y = y, x
    return (x, y)


def _d4_apply_pt_f(x: float, y: float, max_v: float, transpose: bool, flip_x: bool, flip_y: bool) -> Tuple[float, float]:
    if transpose:
        x, y = y, x
    if flip_x:
        x = max_v - x
    if flip_y:
        y = max_v - y
    return (x, y)


def _d4_apply_dir(dx: int, dy: int, transpose: bool, flip_x: bool, flip_y: bool) -> Tuple[int, int]:
    if transpose:
        dx, dy = dy, dx
    if flip_x:
        dx = -dx
    if flip_y:
        dy = -dy
    return (dx, dy)


def _d4_dir_name(dx: int, dy: int) -> str:
    if (dx, dy) == (0, -1):
        return "top"
    if (dx, dy) == (0, 1):
        return "bottom"
    if (dx, dy) == (-1, 0):
        return "left"
    if (dx, dy) == (1, 0):
        return "right"
    return "top"


def _clip_ray_to_grid(ox: float, oy: float, dx: float, dy: float, g: float) -> Tuple[float, float]:
    cands: List[float] = []
    if dx > 1e-9:
        cands.append((g - ox) / dx)
    elif dx < -1e-9:
        cands.append(-ox / dx)
    if dy > 1e-9:
        cands.append((g - oy) / dy)
    elif dy < -1e-9:
        cands.append(-oy / dy)
    pos = [v for v in cands if v > 1e-9]
    t = min(pos) if pos else 0.0
    return (ox + t * dx, oy + t * dy)


def _xform_seg(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    pol: str,
    sim_grid: int,
    subgrid: int,
    transpose: bool,
    flip_x: bool,
    flip_y: bool,
) -> Tuple[Tuple[float, float], Tuple[float, float], str]:
    sub = float(max(1, subgrid))
    sx0, sy0 = _d4_apply_pt_f(ax, ay, float(sim_grid), transpose, flip_x, flip_y)
    sx1, sy1 = _d4_apply_pt_f(bx, by, float(sim_grid), transpose, flip_x, flip_y)
    return ((sx0 / sub, sy0 / sub), (sx1 / sub, sy1 / sub), pol)


def apply_swivel_or_squash(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    sim_grid: int,
    vx: int,
    vy: int,
    transpose: bool = False,
    flip_x: bool = False,
    flip_y: bool = False,
    invert_z: bool = True,
    fold_type: str = "swivel",
    subgrid: int = 1,
) -> Tuple[List[TriangleState], Tuple[int, ...], Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]]:
    """Compute exact 4-sector (90°, 45°, 90°, 135°) Swivel / Pocket Squash collapse around (vx, vy)."""
    vx4, vy4 = 4 * vx, 4 * vy
    p_d2 = vx + vy
    out: List[TriangleState] = []
    for tid in range(topo.num_tris):
        ux4, uy4 = _d4_inv_pt(*topo.init_pos_4x[tid], 4 * sim_grid, transpose, flip_x, flip_y)
        uv = [_d4_inv_pt(v[0], v[1], 2 * sim_grid, transpose, flip_x, flip_y) for v in topo.init_verts_2x[tid]]
        dx, dy = ux4 - vx4, uy4 - vy4
        if dx > 0 and dy > 0:
            z = 0
            cv = uv
            cp4 = (ux4, uy4)
            nz = 1
        elif dx > 0 and dy < 0 and (dx + dy) > 0:
            z = 1
            cv = [reflect_2x("H", vy, v[0], v[1]) for v in uv]
            cp4 = reflect_4x("H", vy, ux4, uy4)
            nz = -1
        elif (dx + dy) < 0 and (dx - dy) > 0:
            z = 2
            cv = [reflect_2x("H", vy, *reflect_2x("D2", p_d2, v[0], v[1])) for v in uv]
            cp4 = reflect_4x("H", vy, *reflect_4x("D2", p_d2, ux4, uy4))
            nz = 1
        else:
            z = 3
            cv = [reflect_2x("V", vx, v[0], v[1]) for v in uv]
            cp4 = reflect_4x("V", vx, ux4, uy4)
            nz = -1

        if invert_z:
            z = 3 - z
        nv = (
            _d4_apply_pt(cv[0][0], cv[0][1], 2 * sim_grid, transpose, flip_x, flip_y),
            _d4_apply_pt(cv[1][0], cv[1][1], 2 * sim_grid, transpose, flip_x, flip_y),
            _d4_apply_pt(cv[2][0], cv[2][1], 2 * sim_grid, transpose, flip_x, flip_y),
        )
        np4 = _d4_apply_pt(cp4[0], cp4[1], 4 * sim_grid, transpose, flip_x, flip_y)
        out.append(TriangleState(tid, nv, np4, z, nz))

    moved = tuple(
        t.tri_id
        for t, nt in zip(prev_state, out)
        if nt.verts_2x != t.verts_2x or nt.pos_4x != t.pos_4x or nt.nz != t.nz
    )

    g = float(sim_grid)
    vxf, vyf = float(vx), float(vy)
    e_end = _clip_ray_to_grid(vxf, vyf, 1.0, 0.0, g)
    ne_end = _clip_ray_to_grid(vxf, vyf, 1.0, -1.0, g)
    nw_end = _clip_ray_to_grid(vxf, vyf, -1.0, -1.0, g)
    p_m = "M" if invert_z else "V"
    p_v = "V" if invert_z else "M"
    segs_raw: List[Tuple[float, float, float, float, str]] = [
        (vxf, vyf, *e_end, p_m),
        (vxf, vyf, *ne_end, p_v),
        (vxf, vyf, *nw_end, p_m),
    ]
    if fold_type != "squash":
        s_end = _clip_ray_to_grid(vxf, vyf, 0.0, 1.0, g)
        segs_raw.append((vxf, vyf, *s_end, p_m))

    segs = tuple(
        _xform_seg(ax, ay, bx, by, pol, sim_grid, subgrid, transpose, flip_x, flip_y)
        for ax, ay, bx, by, pol in segs_raw
    )
    return out, moved, segs


def apply_waterbomb_collapse(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    sim_grid: int,
    vx1: int,
    vx2: int,
    vy1: int,
    vy2: Optional[int] = None,
    transpose: bool = False,
    flip_x: bool = False,
    flip_y: bool = False,
    invert_z: bool = True,
    subgrid: int = 1,
) -> Tuple[List[TriangleState], Tuple[int, ...], Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]]:
    """Compute single (2-vertex) or double (4-vertex) Waterbomb strip collapse."""
    vx1_4, vx2_4, vy1_4 = 4 * vx1, 4 * vx2, 4 * vy1
    vy2_4 = 4 * vy2 if vy2 is not None else None
    out: List[TriangleState] = []

    for tid in range(topo.num_tris):
        ux4, uy4 = _d4_inv_pt(*topo.init_pos_4x[tid], 4 * sim_grid, transpose, flip_x, flip_y)
        uv = [_d4_inv_pt(v[0], v[1], 2 * sim_grid, transpose, flip_x, flip_y) for v in topo.init_verts_2x[tid]]
        in_center_y = (vy1_4 < uy4 < vy2_4) if vy2_4 is not None else (uy4 > vy1_4)
        if vx1_4 < ux4 < vx2_4 and in_center_y:
            z, cv, cp4, nz = 0, uv, (ux4, uy4), 1
        elif uy4 < vy1_4 and (ux4 + uy4) > (vx1_4 + vy1_4) and (ux4 - uy4) < (vx2_4 - vy1_4):
            z = 1
            cv = [reflect_2x("H", vy1, v[0], v[1]) for v in uv]
            cp4 = reflect_4x("H", vy1, ux4, uy4)
            nz = -1
        elif vy2 is not None and vy2_4 is not None and uy4 > vy2_4 and (ux4 - uy4) > (vx1_4 - vy2_4) and (ux4 + uy4) < (vx2_4 + vy2_4):
            z = 1
            cv = [reflect_2x("H", vy2, v[0], v[1]) for v in uv]
            cp4 = reflect_4x("H", vy2, ux4, uy4)
            nz = -1
        elif (ux4 + uy4) < (vx1_4 + vy1_4) and (ux4 - uy4) > (vx1_4 - vy1_4):
            z = 2
            p = vx1 + vy1
            cv = [reflect_2x("H", vy1, *reflect_2x("D2", p, v[0], v[1])) for v in uv]
            cp4 = reflect_4x("H", vy1, *reflect_4x("D2", p, ux4, uy4))
            nz = 1
        elif (ux4 - uy4) > (vx2_4 - vy1_4) and (ux4 + uy4) < (vx2_4 + vy1_4):
            z = 2
            p = vx2 - vy1
            cv = [reflect_2x("H", vy1, *reflect_2x("D1", p, v[0], v[1])) for v in uv]
            cp4 = reflect_4x("H", vy1, *reflect_4x("D1", p, ux4, uy4))
            nz = 1
        elif vy2 is not None and vy2_4 is not None and (ux4 - uy4) < (vx1_4 - vy2_4) and (ux4 + uy4) > (vx1_4 + vy2_4):
            z = 2
            p = vx1 - vy2
            cv = [reflect_2x("H", vy2, *reflect_2x("D1", p, v[0], v[1])) for v in uv]
            cp4 = reflect_4x("H", vy2, *reflect_4x("D1", p, ux4, uy4))
            nz = 1
        elif vy2 is not None and vy2_4 is not None and (ux4 + uy4) > (vx2_4 + vy2_4) and (ux4 - uy4) < (vx2_4 - vy2_4):
            z = 2
            p = vx2 + vy2
            cv = [reflect_2x("H", vy2, *reflect_2x("D2", p, v[0], v[1])) for v in uv]
            cp4 = reflect_4x("H", vy2, *reflect_4x("D2", p, ux4, uy4))
            nz = 1
        elif ux4 < vx1_4:
            z = 3
            cv = [reflect_2x("V", vx1, v[0], v[1]) for v in uv]
            cp4 = reflect_4x("V", vx1, ux4, uy4)
            nz = -1
        else:
            z = 4
            cv = [reflect_2x("V", vx2, v[0], v[1]) for v in uv]
            cp4 = reflect_4x("V", vx2, ux4, uy4)
            nz = -1

        if invert_z:
            z = 4 - z
        nv = (
            _d4_apply_pt(cv[0][0], cv[0][1], 2 * sim_grid, transpose, flip_x, flip_y),
            _d4_apply_pt(cv[1][0], cv[1][1], 2 * sim_grid, transpose, flip_x, flip_y),
            _d4_apply_pt(cv[2][0], cv[2][1], 2 * sim_grid, transpose, flip_x, flip_y),
        )
        np4 = _d4_apply_pt(cp4[0], cp4[1], 4 * sim_grid, transpose, flip_x, flip_y)
        out.append(TriangleState(tid, nv, np4, z, nz))

    moved = tuple(
        t.tri_id
        for t, nt in zip(prev_state, out)
        if nt.verts_2x != t.verts_2x or nt.pos_4x != t.pos_4x or nt.nz != t.nz
    )

    g = float(sim_grid)
    x1f, x2f, y1f = float(vx1), float(vx2), float(vy1)
    y_bot = float(vy2) if vy2 is not None else g
    top_ne = _clip_ray_to_grid(x1f, y1f, 1.0, -1.0, g)
    top_nw = _clip_ray_to_grid(x1f, y1f, -1.0, -1.0, g)
    top_nw2 = _clip_ray_to_grid(x2f, y1f, -1.0, -1.0, g)
    top_ne2 = _clip_ray_to_grid(x2f, y1f, 1.0, -1.0, g)
    p_m = "M" if invert_z else "V"
    p_v = "V" if invert_z else "M"
    segs_raw: List[Tuple[float, float, float, float, str]] = [
        (x1f, y1f, x2f, y1f, p_m),
        (x1f, y1f, x1f, y_bot, p_m),
        (x2f, y1f, x2f, y_bot, p_m),
        (x1f, y1f, *top_ne, p_v),
        (x1f, y1f, *top_nw, p_m),
        (x2f, y1f, *top_nw2, p_v),
        (x2f, y1f, *top_ne2, p_m),
    ]
    if vy2 is not None:
        y2f = float(vy2)
        b_sw = _clip_ray_to_grid(x1f, y2f, -1.0, 1.0, g)
        b_se = _clip_ray_to_grid(x1f, y2f, 1.0, 1.0, g)
        b_sw2 = _clip_ray_to_grid(x2f, y2f, -1.0, 1.0, g)
        b_se2 = _clip_ray_to_grid(x2f, y2f, 1.0, 1.0, g)
        segs_raw.extend([
            (x1f, y2f, x2f, y2f, p_m),
            (x1f, y2f, *b_se, p_v),
            (x1f, y2f, *b_sw, p_m),
            (x2f, y2f, *b_sw2, p_v),
            (x2f, y2f, *b_se2, p_m),
        ])

    segs = tuple(
        _xform_seg(ax, ay, bx, by, pol, sim_grid, subgrid, transpose, flip_x, flip_y)
        for ax, ay, bx, by, pol in segs_raw
    )
    return out, moved, segs


def apply_square_twist(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    sim_grid: int,
    c0: int,
    c1: int,
    transpose: bool = False,
    flip_x: bool = False,
    flip_y: bool = False,
    zmap: Optional[Dict[str, int]] = None,
    subgrid: int = 1,
) -> Tuple[List[TriangleState], Tuple[int, ...], Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]]:
    """Compute exact 9-region flat-foldable 90-degree origami Square Twist around [c0, c1]^2."""
    if zmap is None:
        zmap = {"C": 6, "PN": 1, "PE": 7, "PS": 5, "PW": 3, "QNW": 2, "QNE": 0, "QSE": 8, "QSW": 4}
    s = c1 - c0
    c0s, c1s, ss = 4 * c0, 4 * c1, 4 * s
    out: List[TriangleState] = []

    for tid in range(topo.num_tris):
        ux4, uy4 = _d4_inv_pt(*topo.init_pos_4x[tid], 4 * sim_grid, transpose, flip_x, flip_y)
        uv = [_d4_inv_pt(v[0], v[1], 2 * sim_grid, transpose, flip_x, flip_y) for v in topo.init_verts_2x[tid]]
        if c0s < ux4 < c1s and c0s < uy4 < c1s:
            reg, cp4, nz = "C", (c0s + c1s - uy4, ux4), 1
        elif uy4 < c0s and 0 < (ux4 - uy4) < ss:
            reg, cp4, nz = "PN", (ss + uy4, ux4), -1
        elif ux4 > c1s and (c0s + c1s) < (ux4 + uy4) < 2 * c1s:
            reg, cp4, nz = "PE", (c0s + c1s - uy4, 2 * c1s - ux4), -1
        elif uy4 > c1s and -ss < (ux4 - uy4) < 0:
            reg, cp4, nz = "PS", (uy4 - ss, ux4), -1
        elif ux4 < c0s and 2 * c0s < (ux4 + uy4) < (c0s + c1s):
            reg, cp4, nz = "PW", (c0s + c1s - uy4, 2 * c0s - ux4), -1
        elif (ux4 - uy4) < 0 and (ux4 + uy4) < 2 * c0s:
            reg, cp4, nz = "QNW", (ux4 + ss, uy4), 1
        elif (ux4 - uy4) > ss and (ux4 + uy4) < (c0s + c1s):
            reg, cp4, nz = "QNE", (ux4, uy4 + ss), 1
        elif (ux4 - uy4) > 0 and (ux4 + uy4) > 2 * c1s:
            reg, cp4, nz = "QSE", (ux4 - ss, uy4), 1
        else:
            reg, cp4, nz = "QSW", (ux4, uy4 - ss), 1

        cv = [
            (2 * (c0 + c1) - v[1], v[0]) if reg == "C" else
            (2 * s + v[1], v[0]) if reg == "PN" else
            (2 * (c0 + c1) - v[1], 4 * c1 - v[0]) if reg == "PE" else
            (v[1] - 2 * s, v[0]) if reg == "PS" else
            (2 * (c0 + c1) - v[1], 4 * c0 - v[0]) if reg == "PW" else
            (v[0] + 2 * s, v[1]) if reg == "QNW" else
            (v[0], v[1] + 2 * s) if reg == "QNE" else
            (v[0] - 2 * s, v[1]) if reg == "QSE" else
            (v[0], v[1] - 2 * s)
            for v in uv
        ]
        nv = (
            _d4_apply_pt(cv[0][0], cv[0][1], 2 * sim_grid, transpose, flip_x, flip_y),
            _d4_apply_pt(cv[1][0], cv[1][1], 2 * sim_grid, transpose, flip_x, flip_y),
            _d4_apply_pt(cv[2][0], cv[2][1], 2 * sim_grid, transpose, flip_x, flip_y),
        )
        np4 = _d4_apply_pt(cp4[0], cp4[1], 4 * sim_grid, transpose, flip_x, flip_y)
        out.append(TriangleState(tid, nv, np4, zmap[reg], nz))

    moved = tuple(
        t.tri_id
        for t, nt in zip(prev_state, out)
        if nt.verts_2x != t.verts_2x or nt.pos_4x != t.pos_4x or nt.nz != t.nz
    )

    g = float(sim_grid)
    a, b = float(c0), float(c1)
    segs_raw: List[Tuple[float, float, float, float, str]] = [
        (a, a, b, a, "M"),
        (b, a, b, b, "M"),
        (b, b, a, b, "M"),
        (a, b, a, a, "M"),
    ]
    ray_specs = [
        (a, a, -1.0, -1.0, "V"),
        (a, a, -1.0, 1.0, "M"),
        (b, a, -1.0, -1.0, "M"),
        (b, a, 1.0, -1.0, "V"),
        (b, b, 1.0, -1.0, "M"),
        (b, b, 1.0, 1.0, "V"),
        (a, b, -1.0, 1.0, "V"),
        (a, b, 1.0, 1.0, "M"),
    ]
    for ox, oy, dx, dy, pol in ray_specs:
        ex, ey = _clip_ray_to_grid(ox, oy, dx, dy, g)
        segs_raw.append((ox, oy, ex, ey, pol))

    segs = tuple(
        _xform_seg(ax, ay, bx, by, pol, sim_grid, subgrid, transpose, flip_x, flip_y)
        for ax, ay, bx, by, pol in segs_raw
    )
    return out, moved, segs


def apply_compound_step(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    fold_type: str,
    compound_params: Dict[str, object],
    sim_grid: int,
    subgrid: int = 1,
) -> Tuple[List[TriangleState], Tuple[int, ...], Tuple[Tuple[Tuple[float, float], Tuple[float, float], str], ...]]:
    """Deterministic dispatcher for multi-crease compound origami collapses."""
    tr = bool(compound_params.get("transpose", False))
    fx = bool(compound_params.get("flip_x", False))
    fy = bool(compound_params.get("flip_y", False))

    if fold_type in ("squash", "swivel"):
        return apply_swivel_or_squash(
            topo,
            prev_state,
            sim_grid,
            vx=int(compound_params["vx"]),  # type: ignore[arg-type]
            vy=int(compound_params["vy"]),  # type: ignore[arg-type]
            transpose=tr,
            flip_x=fx,
            flip_y=fy,
            invert_z=bool(compound_params.get("invert_z", True)),
            fold_type=fold_type,
            subgrid=subgrid,
        )
    if fold_type == "waterbomb":
        vy2_val = compound_params.get("vy2")
        return apply_waterbomb_collapse(
            topo,
            prev_state,
            sim_grid,
            vx1=int(compound_params["vx1"]),  # type: ignore[arg-type]
            vx2=int(compound_params["vx2"]),  # type: ignore[arg-type]
            vy1=int(compound_params["vy1"]),  # type: ignore[arg-type]
            vy2=int(vy2_val) if vy2_val is not None else None,  # type: ignore[arg-type]
            transpose=tr,
            flip_x=fx,
            flip_y=fy,
            invert_z=bool(compound_params.get("invert_z", True)),
            subgrid=subgrid,
        )
    if fold_type == "twist":
        return apply_square_twist(
            topo,
            prev_state,
            sim_grid,
            c0=int(compound_params["c0"]),  # type: ignore[arg-type]
            c1=int(compound_params["c1"]),  # type: ignore[arg-type]
            transpose=tr,
            flip_x=fx,
            flip_y=fy,
            subgrid=subgrid,
        )
    raise ValueError(f"Unknown compound fold_type: {fold_type}")


def _verify_compound_prev_state(
    topo: SheetTopology,
    prev_state: Sequence[TriangleState],
    fold_type: str,
    compound_params: Dict[str, object],
    sim_grid: int,
) -> bool:
    """Ensure `prev_state` matches the exact incoming geometry expected by a compound op."""
    if len(prev_state) != topo.num_tris:
        return False
    if fold_type in ("swivel", "waterbomb", "twist"):
        return all(
            ts.verts_2x == topo.init_verts_2x[tid]
            and ts.pos_4x == topo.init_pos_4x[tid]
            and ts.nz == 1
            for tid, ts in enumerate(prev_state)
        )
    if fold_type == "squash":
        tr = bool(compound_params.get("transpose", False))
        fx = bool(compound_params.get("flip_x", False))
        fy = bool(compound_params.get("flip_y", False))
        vx = int(compound_params["vx"])  # type: ignore[arg-type]
        invert_z = bool(compound_params.get("invert_z", True))
        k2, p2, ms2 = _transform_line_d4("V", vx, -1, sim_grid, tr, fx, fy)
        flat = initial_sheet_state(sim_grid)
        mov = tuple(
            ts.tri_id
            for ts in flat
            if eval_side_4x(k2, p2, ts.pos_4x[0], ts.pos_4x[1]) * ms2 > 0
        )
        expected = apply_fold_to_subset(flat, mov, k2, p2, valley=(not invert_z))
        return all(
            ts.verts_2x == exp.verts_2x
            and ts.pos_4x == exp.pos_4x
            and ts.nz == exp.nz
            and ts.z == exp.z
            for ts, exp in zip(prev_state, expected)
        )
    return False


def initial_sheet_state(grid_size: int) -> List[TriangleState]:
    topo = get_topology(grid_size)
    return [
        TriangleState(
            tri_id=tid,
            verts_2x=topo.init_verts_2x[tid],
            pos_4x=topo.init_pos_4x[tid],
            z=0,
            nz=1,
        )
        for tid in range(topo.num_tris)
    ]


def evaluate_terminal_state(
    state: Sequence[TriangleState], target_size: int
) -> Optional[Tuple[Tuple[int, int], Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]], Set[int], Set[int]]]:
    """Check if `state` forms a valid M x M folded puzzle square with:
    - Exact M x M bounding box and full coverage of all 4*M^2 quarter-triangles
    - Every topmost triangle has nz == +1 (Side A facing UP)
    - Every bottommost triangle has nz == -1 (Side A facing DOWN)
    Returns (target_origin, front_tri_to_target, back_tri_ids, gray_tri_ids) or None.
    """
    xs = [ts.pos_4x[0] >> 2 for ts in state]
    ys = [ts.pos_4x[1] >> 2 for ts in state]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    if (max_x - min_x + 1) != target_size or (max_y - min_y + 1) != target_size:
        return None

    stacks: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in state:
        stacks[ts.pos_4x].append(ts)

    if len(stacks) != 4 * target_size * target_size:
        return None

    ox2, oy2 = 2 * min_x, 2 * min_y
    front_map: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]] = {}
    back_ids: Set[int] = set()

    for stk in stacks.values():
        stk.sort(key=lambda t: t.z)
        top_ts = stk[-1]
        bot_ts = stk[0]
        if top_ts.nz != 1 or bot_ts.nz != -1:
            return None
        v0, v1, v2 = top_ts.verts_2x
        front_map[top_ts.tri_id] = (
            (v0[0] - ox2, v0[1] - oy2),
            (v1[0] - ox2, v1[1] - oy2),
            (v2[0] - ox2, v2[1] - oy2),
        )
        back_ids.add(bot_ts.tri_id)

    all_ids = {ts.tri_id for ts in state}
    gray_ids = all_ids - set(front_map.keys()) - back_ids
    return (min_x, min_y), front_map, back_ids, gray_ids


def triangle_rotation_deg(
    unfolded_verts_2x: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]],
    target_verts_2x: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]],
) -> int:
    """Compute exact 2D rotation angle (0, 90, 180, 270) carrying unfolded -> target."""
    ux = unfolded_verts_2x[1][0] - unfolded_verts_2x[0][0]
    uy = unfolded_verts_2x[1][1] - unfolded_verts_2x[0][1]
    tx = target_verts_2x[1][0] - target_verts_2x[0][0]
    ty = target_verts_2x[1][1] - target_verts_2x[0][1]
    dot = ux * tx + uy * ty
    cross = ux * ty - uy * tx
    if dot > 0 and cross == 0:
        return 0
    if dot == 0 and cross > 0:
        return 90
    if dot < 0 and cross == 0:
        return 180
    if dot == 0 and cross < 0:
        return 270
    return 0


def _count_connected_islands(topo: SheetTopology, subset_ids: Set[int]) -> Tuple[int, int]:
    """Return (number of connected components on unfolded sheet, size of largest component)."""
    visited: Set[int] = set()
    islands = 0
    max_sz = 0
    for tid in subset_ids:
        if tid in visited:
            continue
        islands += 1
        sz = 0
        q = deque([tid])
        visited.add(tid)
        while q:
            cur = q.popleft()
            sz += 1
            for nxt, _ in topo.adj[cur]:
                if nxt in subset_ids and nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        if sz > max_sz:
            max_sz = sz
    return islands, max_sz


def front_orientation_slab_stats(
    topo: SheetTopology,
    front_map: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
) -> Tuple[int, float]:
    """Return D4-invariant ``(orient_axes, top2_same_rot_ratio)`` for front triangles.

    ``orient_axes`` is the number of orthogonal orientation axes (0/180 vs 90/270)
    present in ``front_map``. ``top2_same_rot_ratio`` is the fraction of all front
    triangles covered by the two largest same-rotation connected components.
    """
    total_front = len(front_map)
    if total_front == 0:
        return 0, 0.0
    rots: Dict[int, int] = {
        tid: triangle_rotation_deg(topo.init_verts_2x[tid], target_verts)
        for tid, target_verts in front_map.items()
    }
    orient_axes = len({r % 180 for r in rots.values()})
    sizes: List[int] = []
    visited: Set[int] = set()
    for tid in front_map:
        if tid in visited:
            continue
        r0 = rots[tid]
        q = deque([tid])
        visited.add(tid)
        sz = 0
        while q:
            cur = q.popleft()
            sz += 1
            for nxt, _ in topo.adj[cur]:
                if nxt in front_map and nxt not in visited and rots[nxt] == r0:
                    visited.add(nxt)
                    q.append(nxt)
        sizes.append(sz)
    sizes.sort(reverse=True)
    return orient_axes, sum(sizes[:2]) / total_front


def _clue_bonus(
    difficulty: str,
    clue_edges: int,
    subgrid: int,
    vc: Optional[Any],
) -> float:
    """Compute difficulty-calibrated visual clue / stealth bonus for candidate scoring."""
    if vc is None:
        return min(clue_edges, 16) * (0.25 if difficulty in ("expert", "master") else 0.6)
    if difficulty == "easy":
        return min(clue_edges, 16) * 0.60
    if difficulty == "medium":
        return (
            min(clue_edges, 16) * 0.30
            + min(vc.decoy_seams / max(1, subgrid), 16.0) * 0.25
        )
    base = (
        max(0.0, (0.58 - vc.clue_reveal_ratio) * 18.0)
        + min(vc.stealth_crease_ratio, 0.55) * 8.0
        + min(vc.decoy_seams / max(1, subgrid), 24.0) * 0.25
    )
    forced_ratio = vc.forced_clue_edges / max(1, vc.true_creases)
    return base - max(0.0, (forced_ratio - 0.30) * 10.0)


INTACT_BACK_MAX_ISLANDS = 1
# An intact 1-island reverse lets a solver treat the entire back as a rigid box-lid giveaway.
_INTACT_BACK_PENALTY_MASTER = 26.0
_INTACT_BACK_PENALTY_HARD_EXPERT = 12.0
_DOMINANT_BACK_FRAG_PENALTY_MASTER = 6.0


def has_intact_back(back_islands: int) -> bool:
    """Return True when the reverse face remains a single intact island (box-lid giveaway)."""
    return back_islands <= INTACT_BACK_MAX_ISLANDS


def is_dense_acyclic_cp(true_creases: int, stealth_creases: int, sim_grid: int) -> bool:
    """Return True when an acyclic CP meets grid-scaled crease density & stealth thresholds."""
    scale = max(1.0, sim_grid / 8.0)
    min_true = int(round(MIN_COMPLEX_CP_TRUE_CREASES_AT_8X8 * scale))
    min_stealth = int(round(MIN_COMPLEX_CP_STEALTH_AT_8X8 * scale))
    return true_creases >= min_true and stealth_creases >= min_stealth


def qualifies_master_integer_cp_bonus(
    front_islands: int,
    back_islands: int,
    max_frag: int,
    total_front: int,
    vc: Optional[Any],
    sim_grid: int,
) -> bool:
    """Shared quality gate for non-half-grid master CP bonuses and solver acceptance."""
    min_stealth = int(round(MIN_COMPLEX_CP_STEALTH_AT_8X8 * max(1.0, sim_grid / 8.0)))
    return (
        front_islands >= MIN_COMPLEX_CP_FRONT_ISLANDS
        and back_islands >= MIN_COMPLEX_CP_BACK_ISLANDS
        and max_frag <= MAX_COMPLEX_CP_ANCHOR_RATIO * max(1, total_front)
        and vc is not None
        and vc.stealth_creases >= min_stealth
    )


def _compute_square_crop_rect(
    w: int,
    h: int,
    crop_box: Optional[Tuple[float, float, float]] = None,
) -> Tuple[int, int, int, int]:
    """Compute `(x0, y0, x1, y1)` pixel square crop coordinates within an image of size `(w, h)`."""
    if crop_box is not None:
        nx, ny, nsize = crop_box
        side = max(1, int(round(min(w, h) * max(0.05, min(1.0, nsize)))))
        x0 = max(0, min(w - side, int(round(nx * w))))
        y0 = max(0, min(h - side, int(round(ny * h))))
    else:
        side = min(w, h)
        x0 = (w - side) // 2
        y0 = (h - side) // 2
    return (x0, y0, x0 + side, y0 + side)


def score_puzzle_candidate(
    topo: SheetTopology,
    steps: Sequence[FoldStep],
    front_map: Dict[int, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    back_ids: Set[int],
    difficulty: str,
    subgrid: int = 1,
    final_state: Optional[Sequence[TriangleState]] = None,
) -> PuzzleMetrics:
    preset = DIFFICULTY_PRESETS[difficulty]
    front_ids = set(front_map.keys())
    front_islands, max_frag = _count_connected_islands(topo, front_ids)
    back_islands, max_back_frag = _count_connected_islands(topo, back_ids)

    rots = sorted(
        {
            triangle_rotation_deg(topo.init_verts_2x[tid], tverts)
            for tid, tverts in front_map.items()
        }
    )
    diag_folds = 0
    for s in steps:
        if s.kind in ("D1", "D2") or s.fold_type in ("squash", "swivel", "waterbomb", "twist"):
            diag_folds += 1
        elif s.fold_type == "cp_collapse" and any(
            abs(b[0] - a[0]) > 1e-6 and abs(b[1] - a[1]) > 1e-6
            for a, b, _ in s.crease_segments
        ):
            diag_folds += 1

    subset_folds = sum(
        1
        for s in steps
        if s.is_subset and s.fold_type not in ("pocket_tuck", "inside_reverse", "sink", "cp_collapse")
    )
    pocket_tucks = sum(1 for s in steps if s.fold_type == "pocket_tuck")
    inside_reverses = sum(1 for s in steps if s.fold_type == "inside_reverse")
    compound_folds = sum(
        1 for s in steps if s.fold_type in ("squash", "swivel", "waterbomb", "sink", "twist")
    )
    cp_collapses = sum(1 for s in steps if s.fold_type == "cp_collapse")
    is_interlocked = any(s.fold_type in ("cp_collapse", "twist") for s in steps)
    half_grid_folds = 0
    if subgrid > 1:
        for s in steps:
            if s.crease_segments:
                if any(
                    abs(coord - round(coord)) > 1e-6
                    for a, b, _ in s.crease_segments
                    for pt in (a, b)
                    for coord in pt
                ):
                    half_grid_folds += 1
            elif s.param % subgrid != 0:
                half_grid_folds += 1

    adv_moves = subset_folds + pocket_tucks + inside_reverses + compound_folds + cp_collapses

    clue_edges = 0
    for t1, t2 in topo.edges:
        if (t1 in front_ids and t2 in back_ids) or (t2 in front_ids and t1 in back_ids):
            clue_edges += 1

    target_islands = int(preset["target_islands"])
    min_islands = int(preset["min_front_islands"])
    island_fit = -abs(front_islands - target_islands) * (0.9 if difficulty in ("expert", "master") else 3.0)
    if front_islands < min_islands and not ((compound_folds > 0 or cp_collapses > 0) and difficulty in ("expert", "master")):
        island_fit -= (min_islands - front_islands) * 18.0
    if front_islands <= 1:
        island_fit -= 60.0

    total_front = len(front_ids)
    max_ratio = float(preset["max_fragment_ratio"])
    if max_frag > 0.75 * total_front:
        island_fit -= 25.0
    elif max_frag > max_ratio * total_front:
        island_fit -= (max_frag - max_ratio * total_front) * (0.35 if difficulty in ("expert", "master") else 1.1)

    intact_back = has_intact_back(back_islands)
    if difficulty == "master":
        if intact_back:
            island_fit -= _INTACT_BACK_PENALTY_MASTER
        elif max_back_frag > 0.80 * max(1, len(back_ids)):
            island_fit -= _DOMINANT_BACK_FRAG_PENALTY_MASTER
    elif difficulty in ("expert", "hard"):
        if intact_back:
            island_fit -= _INTACT_BACK_PENALTY_HARD_EXPERT

    if difficulty in ("expert", "master"):
        orient_axes, top2_same_rot_ratio = front_orientation_slab_stats(topo, front_map)
        slab_pen = 0.0
        if orient_axes == 1 and top2_same_rot_ratio > 0.58:
            slab_pen += min(22.0, (top2_same_rot_ratio - 0.58) * 140.0)
        if (
            difficulty == "master"
            and cp_collapses == 0
            and top2_same_rot_ratio > 0.62
            and max_frag > 0.40 * max(1, total_front)
        ):
            slab_pen += min(10.0, (top2_same_rot_ratio - 0.62) * 150.0)
        island_fit -= slab_pen

    vc = None
    if final_state is not None:
        from .difficulty import analyze_visual_clues_raw

        vc = analyze_visual_clues_raw(topo, front_map, back_ids, final_state)

    rot_bonus = (
        min(len(rots), 3) * 3.0 if difficulty in ("expert", "master") else len(rots) * (4.5 if difficulty != "easy" else 2.0)
    )
    is_cyc = any(
        bool(s.compound_params and s.compound_params.get("is_cyclic"))
        for s in steps
        if s.fold_type == "cp_collapse"
    )
    tier_bonus = 0.0
    if difficulty == "easy":
        tier_bonus = -40.0 * diag_folds - 30.0 * adv_moves
    elif difficulty == "medium":
        tier_bonus = (16.0 if 1 <= diag_folds <= 4 else -16.0) - 8.0 * adv_moves
    elif difficulty == "hard":
        tier_bonus = 8.0 * min(diag_folds, 4) - 20.0 * (compound_folds + cp_collapses)
        if adv_moves == 0:
            tier_bonus -= 40.0
        else:
            tier_bonus += 34.0 + 4.0 * min(adv_moves - 1, 1)
    elif difficulty == "expert":
        tier_bonus = 4.0 * min(diag_folds, 3) + min(front_islands, 7) * 0.8
        if adv_moves == 0:
            tier_bonus -= 55.0
        elif cp_collapses > 0:
            tier_bonus += 50.0 + (7.0 if is_cyc else 0.0)
        elif compound_folds > 0:
            tier_bonus += (
                48.0
                + 6.0 * min(compound_folds - 1, 1)
                + 4.0 * int(inside_reverses > 0 or pocket_tucks > 0 or subset_folds > 0)
            )
        elif adv_moves == 1:
            tier_bonus += 12.0
        else:
            tier_bonus += 42.0 + 4.0 * min(adv_moves - 2, 2)
    else:  # master
        tier_bonus = 4.0 * min(diag_folds, 3) + min(front_islands, 7) * 0.8
        if half_grid_folds > 0:
            tier_bonus += 44.0 + 1.5 * min(half_grid_folds, 3)
        elif cp_collapses > 0 and subgrid == 1 and qualifies_master_integer_cp_bonus(
            front_islands, back_islands, max_frag, total_front, vc, topo.grid_size
        ):
            tier_bonus += 32.0
        else:
            tier_bonus -= 25.0
        if cp_collapses > 0:
            tier_bonus += 38.0 + (6.0 if is_cyc else 0.0)
        elif compound_folds > 0:
            tier_bonus += (
                30.0
                + 6.0 * min(compound_folds - 1, 1)
                + 4.0 * int(subset_folds > 0 or inside_reverses > 0 or pocket_tucks > 0)
            )
        elif adv_moves >= 2:
            tier_bonus += 28.0 + 3.0 * min(adv_moves - 2, 1)
        elif adv_moves == 1:
            tier_bonus += 20.0

    clue_bonus = _clue_bonus(difficulty, clue_edges, subgrid, vc)

    back_bonus = min(back_islands, 8) * (0.4 if difficulty in ("expert", "master") else 0.9)
    mid_steps = 5.5 if difficulty in ("expert", "master") else 0.5 * (int(preset["min_steps"]) + int(preset["max_steps"]))
    step_fit = -abs(len(steps) - mid_steps) * (0.9 if difficulty in ("expert", "master") else 1.8)

    score = 100.0 + island_fit + rot_bonus + tier_bonus + clue_bonus + back_bonus + step_fit
    return PuzzleMetrics(
        total_steps=len(steps),
        diagonal_folds=diag_folds,
        subset_folds=subset_folds,
        front_islands=front_islands,
        back_islands=back_islands,
        rotations_used=tuple(rots),
        clue_edges=clue_edges,
        max_fragment_tris=max_frag,
        score=score,
        pocket_tucks=pocket_tucks,
        inside_reverses=inside_reverses,
        compound_folds=compound_folds,
        half_grid_folds=half_grid_folds,
        cp_collapses=cp_collapses,
        is_interlocked=is_interlocked,
        clue_reveal_ratio=vc.clue_reveal_ratio if vc is not None else 0.0,
        stealth_creases=vc.stealth_creases if vc is not None else 0,
        decoy_seams=vc.decoy_seams if vc is not None else 0,
    )


def _enumerate_reasonable_lines(
    state: Sequence[TriangleState],
    grid_size: int,
    target_size: int,
    allow_diagonal: bool,
) -> List[Tuple[str, int, int]]:
    xs = [ts.pos_4x[0] for ts in state]
    ys = [ts.pos_4x[1] for ts in state]
    min_x, max_x = min(xs) >> 2, (max(xs) >> 2) + 1
    min_y, max_y = min(ys) >> 2, (max(ys) >> 2) + 1

    lines: List[Tuple[str, int, int]] = []
    for vx in range(min_x + 1, max_x):
        if 2 * vx - min_x <= grid_size + 1:
            lines.append(("V", vx, -1))
        if 2 * vx - max_x >= -1:
            lines.append(("V", vx, +1))

    for hy in range(min_y + 1, max_y):
        if 2 * hy - min_y <= grid_size + 1:
            lines.append(("H", hy, -1))
        if 2 * hy - max_y >= -1:
            lines.append(("H", hy, +1))

    if allow_diagonal:
        d1s = [(ts.pos_4x[0] - ts.pos_4x[1]) >> 2 for ts in state]
        d2s = [(ts.pos_4x[0] + ts.pos_4x[1]) >> 2 for ts in state]
        min_d1, max_d1 = min(d1s), max(d1s) + 1
        min_d2, max_d2 = min(d2s), max(d2s) + 1
        for c in range(min_d1 + 1, max_d1):
            lines.append(("D1", c, -1))
            lines.append(("D1", c, +1))
        for c in range(min_d2 + 1, max_d2):
            lines.append(("D2", c, -1))
            lines.append(("D2", c, +1))

    return lines


def _transform_line_d4(
    kind: str,
    param: int,
    move_sign: int,
    grid_size: int,
    transpose: bool,
    flip_x: bool,
    flip_y: bool,
) -> Tuple[str, int, int]:
    """Apply an exact dihedral symmetry from D4 to a crease half-plane `(kind, param, move_sign)`."""
    k, p, ms = kind, param, move_sign
    if transpose:
        if k == "V":
            k = "H"
        elif k == "H":
            k = "V"
        elif k == "D1":
            p, ms = -p, -ms
    if flip_x:
        if k == "V":
            p, ms = grid_size - p, -ms
        elif k == "D1":
            k, p, ms = "D2", grid_size - p, -ms
        elif k == "D2":
            k, p, ms = "D1", grid_size - p, -ms
    if flip_y:
        if k == "H":
            p, ms = grid_size - p, -ms
        elif k == "D1":
            k, p = "D2", p + grid_size
        elif k == "D2":
            k, p = "D1", p - grid_size
    return k, p, ms


# Tuple format: (kind, param, move_sign, valley, fold_type, tuck_after_z)
_CuratedStepSpec = Tuple[str, int, int, bool, str, Optional[int]]
# Extended tuple supporting multi-crease compound specs; for non-MULTI flap steps,
# the optional 7th dict may specify {"pleat_prev": True} to refold the prior moving packet.
_CompoundStepSpec = Tuple[str, int, int, bool, str, Optional[int], Optional[Dict[str, object]]]
_ALLOWED_NON_MULTI_CSPEC_KEYS = frozenset({"pleat_prev"})


def _in_bounds(state: Sequence[TriangleState], sim_grid: int) -> bool:
    """Return True when all state vertices remain within [0, 2 * sim_grid]."""
    g2 = 2 * sim_grid
    return all(
        0 <= vx <= g2 and 0 <= vy <= g2
        for ts in state
        for vx, vy in ts.verts_2x
    )


def _curated_seed_sequences(
    grid_size: int,
    target_size: int,
    allow_diagonal: bool,
    allow_subset: bool,
    allow_tuck: bool,
    allow_reverse: bool,
) -> List[List[_CuratedStepSpec]]:
    """Curated, physically verified integer-grid origami folding motifs."""
    seqs: List[List[_CuratedStepSpec]] = []
    if grid_size == 8 and target_size == 4:
        # 1. Classic 4-edge alternating wrap (Easy)
        seqs.append([
            ("V", 2, -1, False, "simple", None),
            ("V", 6, +1, False, "simple", None),
            ("H", 2, -1, True, "simple", None),
            ("H", 6, +1, True, "simple", None),
        ])
        # 2. Off-center asymmetric wrap (Easy)
        seqs.append([
            ("V", 1, -1, False, "simple", None),
            ("V", 5, +1, False, "simple", None),
            ("H", 3, -1, True, "simple", None),
            ("H", 7, +1, True, "simple", None),
        ])
        # 3. 5-step asymmetric edge pleat + wrap (Easy)
        seqs.append([
            ("V", 2, -1, False, "simple", None),
            ("V", 6, +1, False, "simple", None),
            ("H", 2, -1, True, "simple", None),
            ("H", 7, +1, False, "simple", None),
            ("H", 6, +1, True, "simple", None),
        ])

        if allow_subset and not allow_diagonal:
            # 14. Orthogonal double partial-flap Z-pleat (Hard/Expert with --no-diagonal)
            seqs.append([
                ("V", 2, -1, True, "simple", None),
                ("V", 6, +1, True, "simple", None),
                ("V", 3, +1, True, "flap", None),
                ("V", 5, -1, True, "flap", None),
                ("H", 2, -1, False, "simple", None),
                ("H", 6, +1, False, "simple", None),
            ])

        if allow_diagonal:
            # 4. Asymmetric 1-diagonal + off-center wrap (Medium: 6 islands, 3 rotations)
            seqs.append([
                ("V", 2, -1, False, "simple", None),
                ("V", 6, +1, False, "simple", None),
                ("H", 5, +1, True, "simple", None),
                ("D2", 3, -1, False, "simple", None),
                ("H", 1, -1, True, "simple", None),
            ])
            # 5. Opposite 2-corner diagonal miter + wrap (Medium)
            seqs.append([
                ("D2", 4, -1, False, "simple", None),
                ("D2", 12, +1, False, "simple", None),
                ("V", 2, -1, False, "simple", None),
                ("V", 6, +1, False, "simple", None),
                ("H", 2, -1, True, "simple", None),
                ("H", 6, +1, True, "simple", None),
            ])
            # 6. Adjacent 2-corner diagonal miter + wrap (Medium: all 4 rotations)
            seqs.append([
                ("D2", 4, -1, False, "simple", None),
                ("D1", 4, +1, False, "simple", None),
                ("V", 2, -1, False, "simple", None),
                ("V", 6, +1, False, "simple", None),
                ("H", 2, -1, True, "simple", None),
                ("H", 6, +1, True, "simple", None),
            ])
            # 7. Classic 4-corner Blintz (Medium)
            seqs.append([
                ("D2", 4, -1, False, "simple", None),
                ("D1", 4, +1, False, "simple", None),
                ("D2", 12, +1, False, "simple", None),
                ("D1", -4, -1, False, "simple", None),
                ("V", 2, -1, True, "simple", None),
                ("V", 6, +1, True, "simple", None),
                ("H", 2, -1, True, "simple", None),
                ("H", 6, +1, True, "simple", None),
            ])

            if allow_tuck:
                # 8. Asymmetric 2-diagonal open-pocket tuck (Hard: 7 islands, all 4 rotations)
                seqs.append([
                    ("D2", 4, -1, False, "simple", None),
                    ("D1", 4, +1, False, "simple", None),
                    ("V", 3, -1, False, "pocket_tuck", 0),
                    ("V", 7, +1, False, "simple", None),
                    ("H", 3, -1, True, "simple", None),
                    ("H", 7, +1, True, "simple", None),
                ])

            if allow_reverse:
                # 9. Diagonal inside-reverse fold + wrap (Hard)
                seqs.append([
                    ("V", 6, +1, False, "simple", None),
                    ("V", 2, -1, False, "simple", None),
                    ("H", 2, -1, True, "simple", None),
                    ("D2", 12, +1, True, "inside_reverse", 1),
                    ("H", 6, +1, True, "simple", None),
                ])
                # 10. Double diagonal inside-reverse + wrap (Hard/Expert)
                seqs.append([
                    ("V", 6, +1, False, "simple", None),
                    ("V", 2, -1, False, "simple", None),
                    ("D2", 12, +1, True, "inside_reverse", 1),
                    ("D1", -4, -1, True, "inside_reverse", 1),
                    ("H", 2, -1, True, "simple", None),
                    ("H", 6, +1, True, "simple", None),
                ])

            if allow_subset:
                # 11. Double partial-flap Z-pleat + 2-corner diagonal (Hard/Expert)
                seqs.append([
                    ("D2", 4, -1, False, "simple", None),
                    ("D1", 4, +1, False, "simple", None),
                    ("V", 2, -1, True, "simple", None),
                    ("V", 6, +1, True, "simple", None),
                    ("V", 3, +1, True, "flap", None),
                    ("V", 5, -1, True, "flap", None),
                    ("H", 2, -1, True, "simple", None),
                    ("H", 6, +1, False, "simple", None),
                ])

            if allow_tuck and allow_reverse:
                # 12. Combo open-pocket tuck + inside-reverse variant A (Expert: 7 islands, all 4 rotations)
                seqs.append([
                    ("D2", 4, -1, False, "simple", None),
                    ("D1", 4, +1, False, "simple", None),
                    ("V", 3, -1, False, "pocket_tuck", 0),
                    ("V", 7, +1, False, "simple", None),
                    ("H", 3, -1, True, "simple", None),
                    ("D2", 14, +1, True, "inside_reverse", 0),
                    ("H", 7, +1, True, "simple", None),
                ])
                # 13. Combo open-pocket tuck + inside-reverse variant B (Expert: 7 islands, all 4 rotations)
                seqs.append([
                    ("D2", 4, -1, False, "simple", None),
                    ("D1", 4, +1, False, "simple", None),
                    ("V", 3, -1, False, "pocket_tuck", 0),
                    ("V", 7, +1, False, "simple", None),
                    ("H", 3, -1, True, "simple", None),
                    ("D1", -4, -1, True, "inside_reverse", 3),
                    ("H", 7, +1, True, "simple", None),
                ])

    elif grid_size == 10 and target_size == 4 and allow_tuck:
        # 15. Double orthogonal open-pocket tuck for 10x10 -> 4x4
        seqs.append([
            ("V", 3, -1, False, "simple", None),
            ("V", 7, +1, False, "pocket_tuck", 0),
            ("H", 3, -1, True, "simple", None),
            ("H", 7, +1, True, "pocket_tuck", 2),
        ])

    return seqs


def _curated_compound_sequences(
    sim_grid: int,
    sim_target: int,
    subgrid: int,
    allow_diagonal: bool,
    allow_tuck: bool,
    allow_reverse: bool,
    allow_compound: bool,
    allow_subset: bool = True,
) -> List[List[_CompoundStepSpec]]:
    """Curated compound multi-crease collapse sequences and half-grid (subgrid=2) motifs."""
    seqs: List[List[_CompoundStepSpec]] = []

    if subgrid == 1 and allow_compound and allow_diagonal:
        if sim_grid == 8 and sim_target == 4:
            # C1. Pocket Squash + 2 Diagonals + Wrap (Expert)
            seqs.append([
                ("V", 2, -1, False, "simple", None, None),
                ("MULTI", 0, 1, False, "squash", None, {"vx": 2, "vy": 2, "invert_z": True}),
                ("D1", 4, +1, False, "simple", None, None),
                ("D2", 12, +1, False, "simple", None, None),
                ("V", 6, +1, False, "simple", None, None),
                ("H", 6, +1, True, "simple", None, None),
                ("H", 2, -1, True, "simple", None, None),
            ])
            # C2. Pocket Squash + Diagonal Inside-Reverse + Wrap (Expert)
            if allow_reverse:
                seqs.append([
                    ("V", 2, -1, False, "simple", None, None),
                    ("MULTI", 0, 1, False, "squash", None, {"vx": 2, "vy": 2, "invert_z": True}),
                    ("V", 6, +1, False, "simple", None, None),
                    ("D2", 12, +1, True, "inside_reverse", 0, None),
                    ("H", 6, +1, True, "simple", None, None),
                    ("H", 2, -1, True, "simple", None, None),
                ])
            # C3. Simultaneous 4-crease Swivel Collapse + Diagonal + Wrap (Expert)
            seqs.append([
                ("MULTI", 0, 1, False, "swivel", None, {"vx": 2, "vy": 2, "invert_z": True}),
                ("D2", 12, +1, False, "simple", None, None),
                ("V", 6, +1, False, "simple", None, None),
                ("H", 6, +1, True, "simple", None, None),
                ("H", 2, -1, True, "simple", None, None),
            ])
            # C4. Single Waterbomb Strip Collapse + Wrap (Expert)
            seqs.append([
                ("MULTI", 0, 1, False, "waterbomb", None, {"vx1": 2, "vx2": 6, "vy1": 2, "invert_z": True}),
                ("H", 6, +1, True, "simple", None, None),
                ("H", 2, -1, True, "simple", None, None),
            ])
            # C5. Double Waterbomb Strip Collapse + Wrap (Expert)
            seqs.append([
                ("MULTI", 0, 1, False, "waterbomb", None, {"vx1": 2, "vx2": 6, "vy1": 2, "vy2": 6, "invert_z": True}),
                ("H", 2, -1, True, "simple", None, None),
                ("H", 6, +1, True, "simple", None, None),
            ])
            # C6. Single 4-Layer Closed Corner Sink + Wrap (Expert)
            seqs.append([
                ("V", 2, -1, False, "simple", None, None),
                ("V", 6, +1, False, "simple", None, None),
                ("H", 2, -1, True, "simple", None, None),
                ("D2", 5, -1, True, "sink", 2, None),
                ("H", 4, -1, True, "simple", None, None),
            ])
            # C7. Double 4-Layer Closed Corner Sink + Wrap (Expert)
            seqs.append([
                ("V", 2, -1, False, "simple", None, None),
                ("V", 6, +1, False, "simple", None, None),
                ("H", 2, -1, True, "simple", None, None),
                ("D2", 5, -1, True, "sink", 2, None),
                ("D1", 3, +1, True, "sink", 3, None),
                ("H", 4, -1, True, "simple", None, None),
            ])
            if allow_subset:
                # C11. Waterbomb Strip Collapse + Interior H-Pleat + Wrap (Expert)
                seqs.append([
                    ("MULTI", 0, 1, False, "waterbomb", None, {"vx1": 2, "vx2": 6, "vy1": 1, "invert_z": True}),
                    ("H", 4, +1, True, "simple", None, None),
                    ("H", 3, -1, True, "flap", None, {"pleat_prev": True}),
                    ("H", 5, +1, True, "simple", None, None),
                    ("H", 1, -1, True, "simple", None, None),
                ])
                # C12. Swivel Collapse + Interior H-Pleat + Diagonal + Wrap (Expert)
                seqs.append([
                    ("MULTI", 0, 1, False, "swivel", None, {"vx": 2, "vy": 2, "invert_z": True}),
                    ("H", 5, +1, True, "simple", None, None),
                    ("H", 4, -1, True, "flap", None, {"pleat_prev": True}),
                    ("D1", 4, +1, False, "simple", None, None),
                    ("V", 6, +1, False, "simple", None, None),
                    ("H", 2, -1, True, "simple", None, None),
                ])
        elif sim_grid == 10 and sim_target == 4:
            # C8. 90-degree Square Twist [4, 5] + 4 Edge Wraps (10x10 -> 4x4)
            seqs.append([
                ("MULTI", 0, 1, False, "twist", None, {"c0": 4, "c1": 5}),
                ("V", 3, -1, False, "simple", None, None),
                ("V", 7, +1, False, "simple", None, None),
                ("H", 3, -1, False, "simple", None, None),
                ("H", 7, +1, False, "simple", None, None),
            ])
            # C9. 90-degree Square Twist [4, 5] + 2 Diagonals + 4 Wraps
            seqs.append([
                ("MULTI", 0, 1, False, "twist", None, {"c0": 4, "c1": 5}),
                ("D2", 6, -1, False, "simple", None, None),
                ("D1", 4, +1, False, "simple", None, None),
                ("V", 3, -1, False, "simple", None, None),
                ("V", 7, +1, False, "simple", None, None),
                ("H", 3, -1, False, "simple", None, None),
                ("H", 7, +1, False, "simple", None, None),
            ])
        elif sim_grid == 8 and sim_target == 3:
            # C10. 90-degree Square Twist [3, 4] + 4 Edge Wraps (8x8 -> 3x3)
            seqs.append([
                ("MULTI", 0, 1, False, "twist", None, {"c0": 3, "c1": 4}),
                ("V", 3, -1, False, "simple", None, None),
                ("V", 6, +1, False, "simple", None, None),
                ("H", 3, -1, False, "simple", None, None),
                ("H", 6, +1, False, "simple", None, None),
            ])

    elif subgrid == 2 and sim_grid == 16 and sim_target == 8:
        # Half-grid sequences (visual coordinates are exact multiples of 0.5!)
        # HG-0: Orthogonal half-grid wrap (x=1.5/5.5, y=1.5/5.5; works even with allow_diagonal=False)
        seqs.append([
            ("V", 3, -1, False, "simple", None, None),
            ("V", 11, +1, False, "simple", None, None),
            ("H", 3, -1, True, "simple", None, None),
            ("H", 11, +1, True, "simple", None, None),
        ])
        if allow_diagonal:
            # HG-1: Half-grid off-center wrap + diagonal (x=1.5/5.5, y=4.5/0.5, D2=2)
            seqs.append([
                ("V", 3, -1, False, "simple", None, None),
                ("V", 11, +1, False, "simple", None, None),
                ("H", 9, +1, True, "simple", None, None),
                ("D2", 4, -1, False, "simple", None, None),
                ("H", 1, -1, True, "simple", None, None),
            ])
            if allow_reverse:
                # HG-2: Half-grid all-odd wrap + diagonal inside-reverse (x=1.5/5.5, y=1.5/5.5, x+y=11.5)
                seqs.append([
                    ("V", 3, -1, False, "simple", None, None),
                    ("V", 11, +1, False, "simple", None, None),
                    ("H", 3, -1, True, "simple", None, None),
                    ("D2", 23, +1, True, "inside_reverse", 1, None),
                    ("H", 11, +1, True, "simple", None, None),
                ])
            if allow_tuck and allow_reverse:
                # HG-3: Half-grid 2-diag + half-grid pocket tuck + inside-reverse (x=2.5/6.5, y=2.5/6.5; 7 islands, 4 rots)
                seqs.append([
                    ("D2", 8, -1, False, "simple", None, None),
                    ("D1", 8, +1, False, "simple", None, None),
                    ("V", 5, -1, False, "pocket_tuck", 0, None),
                    ("V", 13, +1, False, "simple", None, None),
                    ("H", 5, -1, True, "simple", None, None),
                    ("D2", 26, +1, True, "inside_reverse", 0, None),
                    ("H", 13, +1, True, "simple", None, None),
                ])
            if allow_compound:
                # HG-4: Half-grid Pocket Squash at (1.5, 1.5) + diagonal + half-grid wrap
                seqs.append([
                    ("V", 3, -1, False, "simple", None, None),
                    ("MULTI", 0, 1, False, "squash", None, {"vx": 3, "vy": 3, "invert_z": True}),
                    ("D2", 22, +1, False, "simple", None, None),
                    ("V", 11, +1, False, "simple", None, None),
                    ("H", 11, +1, True, "simple", None, None),
                    ("H", 3, -1, True, "simple", None, None),
                ])
                # HG-5: Half-grid Swivel at (1.5, 1.5) + diagonal + half-grid wrap
                seqs.append([
                    ("MULTI", 0, 1, False, "swivel", None, {"vx": 3, "vy": 3, "invert_z": True}),
                    ("D2", 22, +1, False, "simple", None, None),
                    ("V", 11, +1, False, "simple", None, None),
                    ("H", 11, +1, True, "simple", None, None),
                    ("H", 3, -1, True, "simple", None, None),
                ])
                # HG-6: Half-grid Waterbomb (x=1.5/5.5, y=2.0) + wrap
                seqs.append([
                    ("MULTI", 0, 1, False, "waterbomb", None, {"vx1": 3, "vx2": 11, "vy1": 4, "invert_z": True}),
                    ("H", 12, +1, True, "simple", None, None),
                    ("H", 4, -1, True, "simple", None, None),
                ])
                # HG-7: Half-grid Double 4-Layer Closed Corner Sink (x=1.5/5.5, y=1.5)
                seqs.append([
                    ("V", 3, -1, False, "simple", None, None),
                    ("V", 11, +1, False, "simple", None, None),
                    ("H", 3, -1, True, "simple", None, None),
                    ("D2", 10, -1, True, "sink", 2, None),
                    ("D1", 6, +1, True, "sink", 3, None),
                    ("H", 8, -1, True, "simple", None, None),
                ])
                if allow_subset:
                    # HG-8: Half-grid Waterbomb + Mountain Interior H-Pleat (Grandmaster, F/B=7/4)
                    seqs.append([
                        ("MULTI", 0, 1, False, "waterbomb", None, {"vx1": 3, "vx2": 11, "vy1": 4, "invert_z": True}),
                        ("H", 10, +1, False, "simple", None, None),
                        ("H", 9, -1, False, "flap", None, {"pleat_prev": True}),
                        ("H", 13, +1, True, "simple", None, None),
                        ("H", 5, -1, True, "simple", None, None),
                    ])
                    # HG-9: Half-grid Waterbomb + Valley Interior H-Pleat (Grandmaster, F/B=7/4)
                    seqs.append([
                        ("MULTI", 0, 1, False, "waterbomb", None, {"vx1": 3, "vx2": 11, "vy1": 4, "invert_z": True}),
                        ("H", 11, +1, True, "simple", None, None),
                        ("H", 10, -1, True, "flap", None, {"pleat_prev": True}),
                        ("H", 13, +1, True, "simple", None, None),
                        ("H", 5, -1, True, "simple", None, None),
                    ])
                    # HG-10: Half-grid Swivel + Wide Interior H-Pleat (Grandmaster, F/B=5/4)
                    seqs.append([
                        ("MULTI", 0, 1, False, "swivel", None, {"vx": 5, "vy": 3, "invert_z": True}),
                        ("H", 9, +1, True, "simple", None, None),
                        ("H", 7, -1, True, "flap", None, {"pleat_prev": True}),
                        ("V", 13, +1, False, "simple", None, None),
                        ("H", 11, +1, True, "simple", None, None),
                        ("H", 3, -1, True, "simple", None, None),
                    ])
                    # HG-11: Half-grid Pocket Squash + Wide Interior H-Pleat + Diagonal (Grandmaster, F/B=5/5)
                    seqs.append([
                        ("V", 5, -1, False, "simple", None, None),
                        ("MULTI", 0, 1, False, "squash", None, {"vx": 5, "vy": 3, "invert_z": True}),
                        ("H", 9, +1, True, "simple", None, None),
                        ("H", 7, -1, True, "flap", None, {"pleat_prev": True}),
                        ("D1", 10, +1, False, "simple", None, None),
                        ("V", 13, +1, False, "simple", None, None),
                        ("H", 11, +1, True, "simple", None, None),
                        ("H", 3, -1, True, "simple", None, None),
                    ])

    return seqs


def _target_window_stats(
    state: Sequence[TriangleState],
    tx: int,
    ty: int,
    target_size: int,
    init_pos_4x: Sequence[Tuple[int, int]],
) -> Tuple[int, int, int, int, int]:
    tx0, tx1 = 4 * tx, 4 * (tx + target_size)
    ty0, ty1 = 4 * ty, 4 * (ty + target_size)
    in_top: Dict[Tuple[int, int], Tuple[int, int, int]] = {}
    in_bot: Dict[Tuple[int, int], Tuple[int, int]] = {}
    outside_slots: Set[Tuple[int, int]] = set()
    for ts in state:
        px, py = ts.pos_4x
        if tx0 <= px < tx1 and ty0 <= py < ty1:
            cur_top = in_top.get((px, py))
            if cur_top is None or ts.z > cur_top[0]:
                in_top[(px, py)] = (ts.z, ts.nz, ts.tri_id)
            cur_bot = in_bot.get((px, py))
            if cur_bot is None or ts.z < cur_bot[0]:
                in_bot[(px, py)] = (ts.z, ts.nz)
        else:
            outside_slots.add((px, py))

    uncovered = (4 * target_size * target_size) - len(in_top)
    bad_top = sum(1 for _, nz, _ in in_top.values() if nz != 1)
    bad_bot = sum(1 for _, nz in in_bot.values() if nz != -1)
    moved_top = sum(1 for _, _, tid in in_top.values() if state[tid].pos_4x != init_pos_4x[tid])
    return len(outside_slots), uncovered, bad_top, bad_bot, moved_top


def _target_guided_lines(
    state: Sequence[TriangleState],
    grid_size: int,
    tx: int,
    ty: int,
    target_size: int,
    allow_diagonal: bool,
) -> List[Tuple[str, int, int]]:
    lines: List[Tuple[str, int, int]] = [
        ("V", tx, -1),
        ("V", tx + target_size, +1),
        ("H", ty, -1),
        ("H", ty + target_size, +1),
    ]
    xs = [ts.pos_4x[0] >> 2 for ts in state]
    ys = [ts.pos_4x[1] >> 2 for ts in state]
    mnx, mxx = min(xs), max(xs) + 1
    mny, mxy = min(ys), max(ys) + 1
    for vx in range(mnx + 1, mxx):
        if vx != tx:
            lines.append(("V", vx, -1))
        if vx != tx + target_size:
            lines.append(("V", vx, +1))
    for hy in range(mny + 1, mxy):
        if hy != ty:
            lines.append(("H", hy, -1))
        if hy != ty + target_size:
            lines.append(("H", hy, +1))

    if allow_diagonal:
        d1_cands: Set[int] = set()
        d2_cands: Set[int] = set()
        half_m = max(1, target_size // 2)
        for cx in (tx, tx + half_m, tx + target_size):
            for cy in (ty, ty + half_m, ty + target_size):
                d1_cands.add(cx - cy)
                d2_cands.add(cx + cy)
        for delta in (-2, -1, 1, 2):
            d1_cands.add((tx - ty) + delta)
            d2_cands.add((tx + ty) + delta)
            d2_cands.add((tx + target_size + ty + target_size) + delta)
        d1s = [(ts.pos_4x[0] - ts.pos_4x[1]) >> 2 for ts in state]
        d2s = [(ts.pos_4x[0] + ts.pos_4x[1]) >> 2 for ts in state]
        mn1, mx1 = min(d1s), max(d1s) + 1
        mn2, mx2 = min(d2s), max(d2s) + 1
        for c in sorted(d1_cands):
            if mn1 < c < mx1:
                lines.append(("D1", c, -1))
                lines.append(("D1", c, +1))
        for c in sorted(d2_cands):
            if mn2 < c < mx2:
                lines.append(("D2", c, -1))
                lines.append(("D2", c, +1))

    return lines


class _BeamStep(NamedTuple):
    kind: str
    param: int
    move_sign: int
    valley: bool
    is_subset: bool
    fold_type: str
    tuck_after_z: Optional[int]
    moved_tri_ids: Tuple[int, ...]


class _BeamNode(NamedTuple):
    cost: float
    state: List[TriangleState]
    history: List[_BeamStep]


class _RawCandidate(NamedTuple):
    cost: float
    next_state: List[TriangleState]
    history: List[_BeamStep]
    needs_check: bool
    fold_type: str
    tuck_after_z: Optional[int]
    valley: bool
    moved_set: Set[int]
    prev_state: List[TriangleState]
    state_key: Tuple[int, int, int, int, int, Tuple[Tuple[int, int, int], ...]]


def _target_guided_beam_search(
    topo: SheetTopology,
    sim_grid: int,
    sim_target: int,
    vis_grid: int,
    vis_target: int,
    subgrid: int,
    difficulty: str,
    seed: int,
    rng: random.Random,
    allow_diag: bool,
    allow_sub: bool,
    allow_tuck: bool,
    allow_rev: bool,
    allow_compound: bool,
    max_steps: int,
    beam_width: int,
    seen_signatures: Set[Tuple[int, FrozenSet[int], FrozenSet[int]]],
    max_evals: int = 750,
) -> List[PuzzleDesign]:
    """Target-guided lazy beam search exploring simple, flap, pocket-tuck, inside-reverse, and sink folds."""
    init_state = initial_sheet_state(sim_grid)
    init_pos = topo.init_pos_4x
    margin = sim_grid - sim_target
    windows: List[Tuple[int, int]] = []
    if subgrid > 1:
        odd_wins = [
            (ox, oy)
            for ox in range(1, margin)
            for oy in range(1, margin)
            if (ox % subgrid != 0) or (oy % subgrid != 0)
        ]
        if odd_wins:
            rng.shuffle(odd_wins)
            windows.extend(odd_wins[:2])
    else:
        windows.append((margin // 2, margin // 2))
        if margin >= 2:
            all_asym = [
                (ox, oy)
                for ox in range(margin + 1)
                for oy in range(margin + 1)
                if (ox, oy) != windows[0]
            ]
            if all_asym:
                windows.append(rng.choice(all_asym))

    found_designs: List[PuzzleDesign] = []
    evals = 0
    min_steps = int(DIFFICULTY_PRESETS[difficulty]["min_steps"])

    for tx, ty in windows:
        if evals >= max_evals or len(found_designs) >= 8:
            break
        beam: List[_BeamNode] = [_BeamNode(0.0, init_state, [])]

        for step in range(1, max_steps + 1):
            if evals >= max_evals or len(found_designs) >= 8:
                break
            raw_next: List[_RawCandidate] = []
            seen_states: Set[Tuple[int, int, int, int, int, Tuple[Tuple[int, int, int], ...]]] = set()
            rem = max_steps - step

            for node in beam:
                if evals >= max_evals or len(found_designs) >= 8:
                    break
                cur_state = node.state
                hist = node.history
                lines = _target_guided_lines(
                    cur_state, sim_grid, tx, ty, sim_target, allow_diag and rem >= 1
                )
                b_lines = lines[:4]
                rest = lines[4:]
                rng.shuffle(rest)
                pick_lines = b_lines + rest[:8]
                unique_zs = sorted({ts.z for ts in cur_state})

                for li, (kind, param, ms) in enumerate(pick_lines):
                    if evals >= max_evals or len(found_designs) >= 8:
                        break
                    mov_list = [
                        ts.tri_id
                        for ts in cur_state
                        if eval_side_4x(kind, param, ts.pos_4x[0], ts.pos_4x[1]) * ms > 0
                    ]
                    if not mov_list or len(mov_list) == len(cur_state):
                        continue
                    whole_tup = tuple(mov_list)
                    whole_set = set(mov_list)
                    moves: List[Tuple[bool, Tuple[int, ...], Set[int], bool, str, Optional[int]]] = [
                        (False, whole_tup, whole_set, True, "simple", None),
                        (False, whole_tup, whole_set, False, "simple", None),
                    ]

                    if (allow_tuck or allow_rev or allow_compound) and len(unique_zs) >= 2 and li < 8:
                        vt, mt, rv = find_valid_tuck_and_reverse_levels(
                            topo, cur_state, whole_set, kind, param, unique_zs
                        )
                        if allow_tuck:
                            for tz in vt:
                                moves.append((False, whole_tup, whole_set, True, "pocket_tuck", tz))
                            for tz in mt:
                                moves.append((False, whole_tup, whole_set, False, "pocket_tuck", tz))
                        if allow_rev:
                            for tz in rv:
                                moves.append((False, whole_tup, whole_set, True, "inside_reverse", tz))
                        if allow_compound and len(unique_zs) >= 4 and li < 6:
                            for tz in rv[:2]:
                                moves.append((False, whole_tup, whole_set, True, "sink", tz))

                    if allow_sub and step >= 2 and li < 5 and subgrid == 1:
                        for val in (True, False):
                            for is_sub, mtup in compute_subset_flap_candidates(
                                topo, cur_state, kind, param, ms, val, include_subset=True
                            ):
                                if is_sub:
                                    mset = set(mtup)
                                    moves.append((True, mtup, mset, val, "flap", None))
                                    if allow_tuck and len(unique_zs) >= 2:
                                        vt, mt, _ = find_valid_tuck_and_reverse_levels(
                                            topo, cur_state, mset, kind, param, unique_zs
                                        )
                                        for tz in (vt if val else mt):
                                            moves.append((True, mtup, mset, val, "pocket_tuck", tz))

                    for is_sub, mtup, mset, val, ftype, tz in moves:
                        if evals >= max_evals or len(found_designs) >= 8:
                            break
                        evals += 1
                        nxt = apply_fold_to_subset(
                            cur_state, mtup, kind, param, val, fold_type=ftype, tuck_after_z=tz
                        )
                        out, unc, bt, bb, mtop = _target_window_stats(
                            nxt, tx, ty, sim_target, init_pos
                        )
                        if unc > 0 and rem <= 1:
                            continue
                        if rem == 0 and (out > 0 or unc > 0 or bt > 0 or bb > 0):
                            continue

                        nhist = hist + [_BeamStep(kind, param, ms, val, is_sub, ftype, tz, mtup)]
                        if out == 0 and unc == 0 and bt == 0 and bb == 0 and len(nhist) >= min_steps:
                            if not _verify_step(
                                topo, cur_state, nxt, mset, ftype, tz, val, is_subset=is_sub
                            ):
                                continue

                            built_steps: List[FoldStep] = []
                            states_seq: List[List[TriangleState]] = [init_state]
                            cur_replay = init_state
                            for s_idx, bstep in enumerate(nhist, start=1):
                                desc = describe_fold(
                                    bstep.kind,
                                    bstep.param,
                                    bstep.move_sign,
                                    bstep.valley,
                                    bstep.is_subset,
                                    vis_grid,
                                    fold_type=bstep.fold_type,
                                    subgrid=subgrid,
                                )
                                built_steps.append(
                                    FoldStep(
                                        s_idx,
                                        bstep.kind,
                                        bstep.param,
                                        bstep.move_sign,
                                        bstep.valley,
                                        bstep.is_subset,
                                        bstep.moved_tri_ids,
                                        desc,
                                        bstep.fold_type,
                                        bstep.tuck_after_z,
                                    )
                                )
                                cur_replay = apply_fold_to_subset(
                                    cur_replay,
                                    bstep.moved_tri_ids,
                                    bstep.kind,
                                    bstep.param,
                                    bstep.valley,
                                    fold_type=bstep.fold_type,
                                    tuck_after_z=bstep.tuck_after_z,
                                )
                                states_seq.append(cur_replay)

                            design = _build_design_from_steps(
                                topo, vis_grid, vis_target, difficulty, seed, built_steps, states_seq, subgrid=subgrid
                            )
                            if design is not None:
                                sig = (
                                    subgrid,
                                    frozenset(design.front_tri_to_target.keys()),
                                    frozenset(design.back_tri_ids),
                                )
                                if sig not in seen_signatures:
                                    seen_signatures.add(sig)
                                    found_designs.append(design)
                            continue

                        if rem == 0:
                            continue
                        stride = max(1, len(nxt) // 32)
                        st_key = (
                            out,
                            unc,
                            bt,
                            bb,
                            mtop,
                            tuple((t.pos_4x[0], t.pos_4x[1], t.z) for t in nxt[::stride]),
                        )

                        cost = out * 1.4 + unc * 6.0 + bt * 0.9 + bb * 1.1 - mtop * 1.5
                        if ftype == "sink":
                            cost -= 24.0
                        elif ftype == "pocket_tuck":
                            cost -= 22.0
                        elif ftype == "inside_reverse":
                            cost -= 16.0
                        elif is_sub:
                            cost -= 16.0
                        if kind in ("D1", "D2"):
                            cost -= 11.0
                        if subgrid > 1 and param % subgrid != 0:
                            cost -= 10.0
                        cost += rng.random() * 14.0
                        needs_check = (ftype != "simple") or is_sub
                        raw_next.append(
                            _RawCandidate(
                                cost,
                                nxt,
                                nhist,
                                needs_check,
                                ftype,
                                tz,
                                val,
                                mset,
                                cur_state,
                                st_key,
                            )
                        )

            raw_next.sort(key=lambda item: item.cost)
            beam = []
            for cand in raw_next:
                if cand.needs_check and not _verify_step(
                    topo,
                    cand.prev_state,
                    cand.next_state,
                    cand.moved_set,
                    cand.fold_type,
                    cand.tuck_after_z,
                    cand.valley,
                ):
                    continue
                if cand.state_key in seen_states:
                    continue
                seen_states.add(cand.state_key)
                beam.append(_BeamNode(cand.cost, cand.next_state, cand.history))
                if len(beam) >= beam_width:
                    break
            if not beam:
                break

    return found_designs


def _build_design_from_steps(
    topo: SheetTopology,
    grid_size: int,
    target_size: int,
    difficulty: str,
    seed: int,
    steps: List[FoldStep],
    states_by_step: List[List[TriangleState]],
    subgrid: int = 1,
) -> Optional[PuzzleDesign]:
    sim_target = target_size * max(1, subgrid)
    term = evaluate_terminal_state(states_by_step[-1], sim_target)
    if term is None:
        return None
    target_origin, front_map, back_ids, gray_ids = term
    metrics = score_puzzle_candidate(
        topo,
        steps,
        front_map,
        back_ids,
        difficulty,
        subgrid=subgrid,
        final_state=states_by_step[-1],
    )
    return PuzzleDesign(
        grid_size=grid_size,
        target_size=target_size,
        difficulty=difficulty,
        seed=seed,
        steps=steps,
        states_by_step=states_by_step,
        target_origin=target_origin,
        front_tri_to_target=front_map,
        back_tri_ids=back_ids,
        gray_tri_ids=gray_ids,
        metrics=metrics,
        subgrid=subgrid,
    )


def _run_curated_sequence(
    topo: SheetTopology,
    init_state: List[TriangleState],
    base_seq: Sequence[_CompoundStepSpec],
    vis_grid: int,
    vis_target: int,
    subgrid: int,
    difficulty: str,
    seed: int,
    transpose: bool,
    flip_x: bool,
    flip_y: bool,
) -> Optional[PuzzleDesign]:
    sim_grid = vis_grid * max(1, subgrid)
    cur_state = init_state
    states: List[List[TriangleState]] = [cur_state]
    built_steps: List[FoldStep] = []
    prev_mov: Optional[Tuple[int, ...]] = None

    for idx, (kind, param, ms, val, ftype, tz, cspec) in enumerate(base_seq):
        if ftype in ("squash", "swivel", "waterbomb", "twist"):
            if cspec is None:
                return None
            cp = dict(cspec)
            cp["transpose"] = transpose
            cp["flip_x"] = flip_x
            cp["flip_y"] = flip_y
            if not _verify_compound_prev_state(topo, cur_state, ftype, cp, sim_grid):
                return None
            nxt_state, mov_ids, segs = apply_compound_step(
                topo, cur_state, ftype, cp, sim_grid, subgrid=subgrid
            )
            if not mov_ids or not check_mesh_isometry(topo, nxt_state) or not check_non_crossing(topo, nxt_state):
                return None
            if not _in_bounds(nxt_state, sim_grid):
                return None
            desc = describe_fold("MULTI", 0, 1, val, False, vis_grid, fold_type=ftype, subgrid=subgrid, compound_params=cp)
            built_steps.append(
                FoldStep(idx + 1, "MULTI", 0, 1, val, False, mov_ids, desc, ftype, None, cp, segs)
            )
            cur_state = nxt_state
            states.append(cur_state)
            prev_mov = mov_ids
            continue

        if cspec is not None:
            unknown = set(cspec.keys()) - _ALLOWED_NON_MULTI_CSPEC_KEYS
            if unknown:
                raise ValueError(f"Unknown cspec keys for non-MULTI step {ftype}: {sorted(unknown)}")

        k2, p2, ms2 = _transform_line_d4(kind, param, ms, sim_grid, transpose, flip_x, flip_y)
        is_sub = False
        mov_ids_single: Tuple[int, ...]

        if ftype == "flap" and cspec and cspec.get("pleat_prev"):
            if prev_mov is None:
                return None
            mov_ids_single = tuple(
                tid
                for tid in prev_mov
                if eval_side_4x(k2, p2, cur_state[tid].pos_4x[0], cur_state[tid].pos_4x[1]) * ms2 > 0
            )
            if not mov_ids_single or len(mov_ids_single) == len(cur_state):
                return None
            is_sub = True
            nxt_state = apply_fold_to_subset(cur_state, mov_ids_single, k2, p2, val, fold_type="flap")
            if not _verify_step(topo, cur_state, nxt_state, set(mov_ids_single), "flap", None, val, is_subset=True):
                return None
        elif ftype == "flap":
            flap_opts = compute_subset_flap_candidates(
                topo, cur_state, k2, p2, ms2, val, include_subset=True
            )
            sub_only = [opt for opt in flap_opts if opt[0]]
            picked: Optional[Tuple[bool, Tuple[int, ...], List[TriangleState]]] = None
            for opt_sub, opt_ids in sorted(sub_only, key=lambda item: len(item[1])):
                cand_state = apply_fold_to_subset(cur_state, opt_ids, k2, p2, val, fold_type="flap")
                if _verify_step(topo, cur_state, cand_state, set(opt_ids), "flap", None, val, is_subset=True):
                    picked = (opt_sub, opt_ids, cand_state)
                    break
            if picked is None:
                if not flap_opts:
                    return None
                is_sub, mov_ids_single = flap_opts[0]
                ftype = "simple"
                nxt_state = apply_fold_to_subset(cur_state, mov_ids_single, k2, p2, val)
                if not _verify_step(topo, cur_state, nxt_state, set(mov_ids_single), ftype, tz, val, is_subset=is_sub):
                    return None
            else:
                is_sub, mov_ids_single, nxt_state = picked
        else:
            mov_ids_single = tuple(
                ts.tri_id
                for ts in cur_state
                if eval_side_4x(k2, p2, ts.pos_4x[0], ts.pos_4x[1]) * ms2 > 0
            )
            if not mov_ids_single or len(mov_ids_single) == len(cur_state):
                return None
            nxt_state = apply_fold_to_subset(
                cur_state, mov_ids_single, k2, p2, val, fold_type=ftype, tuck_after_z=tz
            )
            if not _verify_step(topo, cur_state, nxt_state, set(mov_ids_single), ftype, tz, val, is_subset=is_sub):
                return None

        if not _in_bounds(nxt_state, sim_grid):
            return None

        desc = describe_fold(k2, p2, ms2, val, is_sub, vis_grid, fold_type=ftype, subgrid=subgrid)
        built_steps.append(
            FoldStep(idx + 1, k2, p2, ms2, val, is_sub, mov_ids_single, desc, ftype, tz)
        )
        cur_state = nxt_state
        states.append(cur_state)
        prev_mov = mov_ids_single

    return _build_design_from_steps(
        topo, vis_grid, vis_target, difficulty, seed, built_steps, states, subgrid=subgrid
    )


_D4_ORIENTATIONS: Tuple[Tuple[bool, bool, bool], ...] = (
    (False, False, False),
    (False, True, False),
    (False, False, True),
    (False, True, True),
    (True, False, False),
    (True, True, False),
    (True, False, True),
    (True, True, True),
)


def _compose_d4(
    outer: Tuple[bool, bool, bool],
    inner: Tuple[bool, bool, bool],
) -> Tuple[bool, bool, bool]:
    """Return the `(transpose, flip_x, flip_y)` tuple for `outer(inner(x, y))`."""
    if outer[0]:
        return (not inner[0], inner[2] ^ outer[1], inner[1] ^ outer[2])
    return (inner[0], inner[1] ^ outer[1], inner[2] ^ outer[2])


def _effective_target_d4(
    g: Tuple[bool, bool, bool],
    flip_orientation: bool,
) -> Tuple[bool, bool, bool]:
    """Return effective target-space D4 symmetry for a step with unfolded D4 `g`.

    When `fold_crease_pattern_2d(..., flip_orientation=True)` folds a CP onto the
    sheet's opposite side prior to post-fold alignment, flipping across X conjugates
    the folded target coordinates: `flip_x ∘ g ∘ flip_x`.
    """
    if flip_orientation:
        return _compose_d4((False, True, False), _compose_d4(g, (False, True, False)))
    return g


def _transform_cp_collapse_step_d4(
    topo: SheetTopology,
    step: FoldStep,
    cur_state: Sequence[TriangleState],
    orig_after_cp: Sequence[TriangleState],
    orig_g: Tuple[bool, bool, bool],
    t_map: Sequence[int],
    inv_t_map: Sequence[int],
    sim_grid: int,
    sub: int,
) -> Tuple[FoldStep, List[TriangleState], Tuple[bool, bool, bool]]:
    """Transform a `cp_collapse` step and its post-state under unfolded D4 `orig_g`."""
    from .cp_solver import (
        LayerOrderSolution,
        _condense_rigid_faces,
        build_cp_collapse_step,
        count_crease_vertices,
        fold_crease_pattern_2d,
    )

    cp: Dict[str, object] = dict(step.compound_params or {})
    raw_edges = cp["folded_edges"]
    if not isinstance(raw_edges, (tuple, list, frozenset, set)):
        raise RuntimeError("D4 transform expected sequence folded_edges.")
    orig_edges = [int(e) for e in raw_edges]
    mv_str = str(cp["mv_str"])
    is_cyclic = bool(cp["is_cyclic"])
    orig_flip = bool(cp["flip_orientation"])
    raw_root = cp.get("root_tri", 0)
    orig_root = int(raw_root) if isinstance(raw_root, int) else 0
    cp_name = str(cp.get("cp_name", "CP Collapse"))

    edge_lookup = {
        (min(a, b), max(a, b)): eid
        for eid, (a, b) in enumerate(topo.edges)
    }
    new_mv: Dict[int, str] = {}
    for eid, pol in zip(orig_edges, mv_str):
        a, b = topo.edges[eid]
        na, nb = t_map[a], t_map[b]
        new_eid = edge_lookup[(min(na, nb), max(na, nb))]
        new_mv[new_eid] = pol
    new_folded_edges = frozenset(new_mv.keys())
    new_root = t_map[orig_root]
    cur_space_d4 = _effective_target_d4(orig_g, orig_flip)

    centered = fold_crease_pattern_2d(
        topo,
        new_folded_edges,
        root_tri=new_root,
        flip_orientation=orig_flip,
        center_in_grid=True,
        shift_grid=None,
    )
    if centered is None:
        raise RuntimeError("D4 transform failed centered CP folding.")
    verts_c, pos4_c, nzs_c, (dx_c, dy_c) = centered
    ox_r, oy_r = orig_after_cp[orig_root].pos_4x
    exp_p4 = _d4_apply_pt(ox_r, oy_r, 4 * sim_grid, *cur_space_d4)
    dx4 = exp_p4[0] - pos4_c[new_root][0]
    dy4 = exp_p4[1] - pos4_c[new_root][1]
    if dx4 % 4 != 0 or dy4 % 4 != 0:
        raise RuntimeError("D4 transform produced non-integer CP shift.")
    new_shift = (dx_c + dx4 // 4, dy_c + dy4 // 4)
    if dx4 == 0 and dy4 == 0:
        verts, pos4, nzs = verts_c, pos4_c, nzs_c
    else:
        folded_res = fold_crease_pattern_2d(
            topo,
            new_folded_edges,
            root_tri=new_root,
            flip_orientation=orig_flip,
            center_in_grid=False,
            shift_grid=new_shift,
        )
        if folded_res is None:
            raise RuntimeError("D4 transform exceeded sheet bounds for CP.")
        verts, pos4, nzs, _ = folded_res
    nxt_state = [
        TriangleState(t, verts[t], pos4[t], orig_after_cp[inv_t_map[t]].z, nzs[t])
        for t in range(topo.num_tris)
    ]
    _, face_tris, _ = _condense_rigid_faces(topo, new_folded_edges, nzs)
    comp_v, non_orth_v = count_crease_vertices(topo, new_folded_edges)
    sol = LayerOrderSolution(
        state=nxt_state,
        mv_assignment=new_mv,
        is_cyclic=is_cyclic,
        num_faces=len(face_tris),
        compound_vertices=comp_v,
        non_orthogonal_vertices=non_orth_v,
        is_interlocked=bool(is_cyclic or comp_v > 0),
        shift_grid=new_shift,
        flip_orientation=orig_flip,
        root_tri=new_root,
    )
    return (
        build_cp_collapse_step(
            topo,
            cur_state,
            sol,
            new_folded_edges,
            cp_name,
            step_index=step.step_index,
            subgrid=sub,
        ),
        nxt_state,
        cur_space_d4,
    )


def _apply_d4_metrics(rebuilt: PuzzleDesign, orig: PuzzleDesign, recompute: bool) -> None:
    """Copy or recompute deductive/rerank metrics on `rebuilt` after a D4 transform."""
    if recompute and orig.metrics.deductive_score is not None:
        from .difficulty import adversarial_rerank_adjustment, evaluate_deductive_difficulty

        rep = evaluate_deductive_difficulty(rebuilt)
        rerank = adversarial_rerank_adjustment(
            rep,
            rebuilt.difficulty,
            is_interlocked=rebuilt.metrics.is_interlocked,
        )
        rebuilt.metrics = replace(
            rebuilt.metrics,
            rerank_adjustment=rerank,
            deductive_score=rep.deductive_score,
            difficulty_grade=rep.difficulty_grade,
            greedy_solved=rep.solver.greedy_solved,
            solver_backtracks=rep.solver.backtracks,
            requires_advanced_technique=rep.solver.requires_advanced_technique,
            has_simple_shortcut=rep.has_simple_shortcut,
        )
        return
    rebuilt.metrics = replace(
        rebuilt.metrics,
        rerank_adjustment=orig.metrics.rerank_adjustment,
        deductive_score=orig.metrics.deductive_score,
        difficulty_grade=orig.metrics.difficulty_grade,
        greedy_solved=orig.metrics.greedy_solved,
        solver_backtracks=orig.metrics.solver_backtracks,
        requires_advanced_technique=orig.metrics.requires_advanced_technique,
        has_simple_shortcut=orig.metrics.has_simple_shortcut,
    )


def transform_design_d4(
    design: PuzzleDesign,
    transpose: bool,
    flip_x: bool,
    flip_y: bool,
    recompute_metrics: bool = False,
) -> PuzzleDesign:
    """Apply an exact D4 symmetry to an entire `PuzzleDesign` and re-verify it.

    By default (`recompute_metrics=False`), deductive/adversarial metrics are copied
    pre-transform for speed; pass `recompute_metrics=True` to re-run
    `evaluate_deductive_difficulty` and `adversarial_rerank_adjustment` under the new
    tie-breaking orientation.
    """
    if not (transpose or flip_x or flip_y):
        return design

    sub = max(1, design.subgrid)
    sim_grid = design.sim_grid
    topo = get_topology(sim_grid)
    pos4_to_tid = {topo.init_pos_4x[t]: t for t in range(topo.num_tris)}
    t_map = [
        pos4_to_tid[_d4_apply_pt(topo.init_pos_4x[t][0], topo.init_pos_4x[t][1], 4 * sim_grid, transpose, flip_x, flip_y)]
        for t in range(topo.num_tris)
    ]
    inv_t_map = [0] * topo.num_tris
    for orig_t, new_t in enumerate(t_map):
        inv_t_map[new_t] = orig_t

    orig_g = (transpose, flip_x, flip_y)
    cur_space_d4 = orig_g
    cur_state = initial_sheet_state(sim_grid)
    new_steps: List[FoldStep] = []
    new_states: List[List[TriangleState]] = [cur_state]

    for s_idx, step in enumerate(design.steps):
        if step.fold_type in ("squash", "swivel", "waterbomb", "twist"):
            cp = dict(step.compound_params or {})
            inner_g = (
                bool(cp.get("transpose", False)),
                bool(cp.get("flip_x", False)),
                bool(cp.get("flip_y", False)),
            )
            new_tr, new_fx, new_fy = _compose_d4(orig_g, inner_g)
            cp["transpose"] = new_tr
            cp["flip_x"] = new_fx
            cp["flip_y"] = new_fy
            nxt_state, mov_ids, segs = apply_compound_step(
                topo, cur_state, step.fold_type, cp, sim_grid, subgrid=sub
            )
            desc = describe_fold(
                "MULTI",
                0,
                1,
                step.valley,
                False,
                design.grid_size,
                fold_type=step.fold_type,
                subgrid=sub,
                compound_params=cp,
            )
            new_steps.append(
                FoldStep(
                    step.step_index,
                    "MULTI",
                    0,
                    1,
                    step.valley,
                    False,
                    mov_ids,
                    desc,
                    step.fold_type,
                    None,
                    cp,
                    segs,
                )
            )
            cur_state = nxt_state
            new_states.append(cur_state)
        elif step.fold_type == "cp_collapse":
            cp_step, nxt_state, cur_space_d4 = _transform_cp_collapse_step_d4(
                topo,
                step,
                cur_state,
                design.states_by_step[s_idx + 1],
                orig_g,
                t_map,
                inv_t_map,
                sim_grid,
                sub,
            )
            new_steps.append(cp_step)
            cur_state = nxt_state
            new_states.append(cur_state)
        else:
            k2, p2, ms2 = _transform_line_d4(step.kind, step.param, step.move_sign, sim_grid, *cur_space_d4)
            mov2 = tuple(sorted(t_map[tid] for tid in step.moved_tri_ids))
            nxt_state = apply_fold_to_subset(
                cur_state,
                mov2,
                k2,
                p2,
                step.valley,
                fold_type=step.fold_type,
                tuck_after_z=step.tuck_after_z,
            )
            desc = describe_fold(
                k2,
                p2,
                ms2,
                step.valley,
                step.is_subset,
                design.grid_size,
                fold_type=step.fold_type,
                subgrid=sub,
            )
            new_steps.append(
                FoldStep(
                    step.step_index,
                    k2,
                    p2,
                    ms2,
                    step.valley,
                    step.is_subset,
                    mov2,
                    desc,
                    step.fold_type,
                    step.tuck_after_z,
                )
            )
            cur_state = nxt_state
            new_states.append(cur_state)

    rebuilt = _build_design_from_steps(
        topo,
        design.grid_size,
        design.target_size,
        design.difficulty,
        design.seed,
        new_steps,
        new_states,
        subgrid=sub,
    )
    if rebuilt is None:
        raise RuntimeError("D4 transform failed terminal state reconstruction.")
    _apply_d4_metrics(rebuilt, design, recompute_metrics)
    if not verify_puzzle(rebuilt):
        raise RuntimeError("D4 transformed puzzle failed verification invariant!")
    return rebuilt


def optimize_design_orientation_for_image(
    design: PuzzleDesign,
    base_image: PILImage.Image,
    crop_box: Optional[Tuple[float, float, float]] = None,
) -> PuzzleDesign:
    """Pick the D4 orientation of `design` aligning picture cuts/fragments with image detail."""
    from PIL import Image

    rgb = base_image.convert("RGB")
    w_img, h_img = rgb.size
    crop_rect = _compute_square_crop_rect(w_img, h_img, crop_box)
    sq64 = rgb.crop(crop_rect).resize((64, 64), Image.Resampling.LANCZOS).convert("L")
    raw = sq64.tobytes()
    grad = [0.0] * (64 * 64)
    for y in range(64):
        row = y * 64
        row_m = max(0, y - 1) * 64
        row_p = min(63, y + 1) * 64
        for x in range(64):
            xm = max(0, x - 1)
            xp = min(63, x + 1)
            grad[row + x] = float(abs(raw[row + xp] - raw[row + xm]) + abs(raw[row_p + x] - raw[row_m + x]))

    topo = get_topology(design.sim_grid)
    front_map = design.front_tri_to_target
    sim_target = max(1, design.sim_target)
    total_front = max(1, len(front_map))
    adj_set = {tid: {nb for nb, _ in topo.adj[tid] if nb in front_map} for tid in front_map}

    # Build unfolded/target-coherent front islands and normalized centroids
    island_id: Dict[int, int] = {}
    island_sizes: Dict[int, int] = {}
    cur_iid = 0
    for tid0 in front_map:
        if tid0 in island_id:
            continue
        cur_iid += 1
        comp: List[int] = [tid0]
        island_id[tid0] = cur_iid
        q = deque([tid0])
        t_vset_cache: Dict[int, Set[Tuple[int, int]]] = {tid0: set(front_map[tid0])}
        while q:
            u = q.popleft()
            u_tset = t_vset_cache[u]
            for nb in adj_set[u]:
                if nb not in island_id:
                    nb_tset = set(front_map[nb])
                    if len(u_tset & nb_tset) >= 2:
                        island_id[nb] = cur_iid
                        t_vset_cache[nb] = nb_tset
                        comp.append(nb)
                        q.append(nb)
        for tid in comp:
            island_sizes[tid] = len(comp)

    frag_pts: List[Tuple[float, float, float, bool, Tuple[int, int], Tuple[int, int]]] = []
    edge_tris: Dict[Tuple[Tuple[int, int], Tuple[int, int]], List[int]] = defaultdict(list)
    for tid, t_verts in front_map.items():
        u_verts = design.unfolded_verts_2x(tid)
        is_rot_base = triangle_rotation_deg(u_verts, t_verts) != 0
        u_vec = (u_verts[1][0] - u_verts[0][0], u_verts[1][1] - u_verts[0][1])
        t_vec = (t_verts[1][0] - t_verts[0][0], t_verts[1][1] - t_verts[0][1])
        base_weight = 1.0 - island_sizes[tid] / total_front
        cx = sum(v[0] for v in t_verts) / (6.0 * sim_target)
        cy = sum(v[1] for v in t_verts) / (6.0 * sim_target)
        frag_pts.append((cx, cy, base_weight, is_rot_base, u_vec, t_vec))
        for k in range(3):
            a = t_verts[k]
            b = t_verts[(k + 1) % 3]
            ek = (a, b) if a < b else (b, a)
            edge_tris[ek].append(tid)

    cut_seams: List[Tuple[float, float]] = []
    for (va, vb), tids in edge_tris.items():
        if len(tids) == 2:
            t1, t2 = tids
            if island_id[t1] != island_id[t2] or t2 not in adj_set[t1]:
                cut_seams.append(((va[0] + vb[0]) / (4.0 * sim_target), (va[1] + vb[1]) / (4.0 * sim_target)))

    has_flip_cp = any(
        s.fold_type == "cp_collapse" and bool(s.compound_params and s.compound_params.get("flip_orientation"))
        for s in design.steps
    )

    def _sample_grad(nx: float, ny: float, ht: Tuple[bool, bool, bool]) -> float:
        gx_f, gy_f = _d4_apply_pt_f(nx, ny, 1.0, *ht)
        ix = min(63, max(0, int(round(gx_f * 63.0))))
        iy = min(63, max(0, int(round(gy_f * 63.0))))
        return grad[iy * 64 + ix]

    best_g = (False, False, False)
    best_score = -1.0
    for g in _D4_ORIENTATIONS:
        ht = _effective_target_d4(g, has_flip_cp)
        cut_sal = (
            sum(_sample_grad(mx, my, ht) for mx, my in cut_seams) / len(cut_seams)
            if cut_seams
            else 0.0
        )
        if frag_pts:
            frag_sum = 0.0
            for cx, cy, base_w, is_rot_base, u_vec, t_vec in frag_pts:
                if has_flip_cp:
                    is_rot = _d4_apply_dir(u_vec[0], u_vec[1], *g) != _d4_apply_dir(t_vec[0], t_vec[1], *ht)
                else:
                    is_rot = is_rot_base
                frag_sum += (base_w + (0.35 if is_rot else 0.0)) * _sample_grad(cx, cy, ht)
            frag_sal = frag_sum / len(frag_pts)
        else:
            frag_sal = 0.0
        sc = cut_sal + 1.5 * frag_sal
        if best_score < 0.0 or sc > best_score + 1e-6:
            best_score = sc
            best_g = g

    if best_g == (False, False, False):
        return design
    return transform_design_d4(design, *best_g, recompute_metrics=True)


def generate_puzzle(
    grid_size: int = 8,
    target_size: int = 4,
    difficulty: str = "medium",
    seed: Optional[int] = None,
    allow_diagonal: Optional[bool] = None,
    allow_subset: Optional[bool] = None,
    allow_tuck: Optional[bool] = None,
    allow_reverse: Optional[bool] = None,
    allow_compound: Optional[bool] = None,
    allow_half_grid: Optional[bool] = None,
    allow_cp_solver: Optional[bool] = None,
    enable_adversarial_scoring: bool = True,
    base_image: Optional[PILImage.Image] = None,
    crop_box: Optional[Tuple[float, float, float]] = None,
) -> PuzzleDesign:
    """Procedurally generate and physically verify a high-quality folding puzzle.

    Searches over physically valid sequences of orthogonal and 45-degree diagonal
    folds (including partial-flap lifts, open-pocket tucks, inside-reverse folds,
    multi-crease compound collapses, half-grid creases, and global CP layer solving)
    and selects a diverse puzzle matching the requested difficulty.

    Args:
        grid_size: Side length of the unfolded square sheet (4 <= grid_size <= MAX_GRID_SIZE).
        target_size: Side length of the folded target square (2 <= target_size < grid_size).
        difficulty: Difficulty preset ("easy", "medium", "hard", "expert", "master").
        seed: Optional integer PRNG seed for reproducible generation.
        allow_diagonal: Override the preset flag enabling 45-degree diagonal folds when set.
        allow_subset: Override the preset flag enabling partial-flap subset lifts when set.
        allow_tuck: Override the preset flag enabling open-pocket tucks when set.
        allow_reverse: Override the preset flag enabling inside-reverse folds when set.
        allow_compound: Override the preset flag enabling compound folds when set.
        allow_half_grid: Override the preset flag enabling half-grid creases when set
            (supported only for `grid_size <= MAX_HALF_GRID_SIZE`, i.e., `<= 8`; raises
            `ValueError` if explicitly requested on larger grids). On `master` with `<= 8`,
            `None` evaluates both `subgrid=2` half-grid layouts and qualifying `subgrid=1`
            integer Foldology CP collapses, whereas `True` filters strictly to half-grid
            layouts and `False` restricts to `subgrid=1`.
        allow_cp_solver: Override the preset flag enabling CSP crease-pattern collapses when set.
        enable_adversarial_scoring: Run blind whole-packet solver evaluation on top
            candidates to rerank layouts, suppress simple-fold shortcuts on higher
            tiers, and compute 0-100 deductive scores/grades (defaults to `True`, which
            may change default seed selection relative to `enable_adversarial_scoring=False`).
        base_image: Optional source image used on hard/expert/master tiers to orient cuts
            and rotated fragments toward visually detailed regions via D4 symmetry (this can
            vary layout orientation for the same seed unless omitted).
        crop_box: Optional normalized `(x0, y0, size)` crop box matching `base_image`.
    """
    difficulty = difficulty.lower()
    if difficulty not in DIFFICULTY_PRESETS:
        raise ValueError(f"Unknown difficulty '{difficulty}'. Choose from {list(DIFFICULTY_PRESETS)}")
    if grid_size > MAX_GRID_SIZE:
        raise ValueError(
            f"Unsupported grid_size={grid_size}: maximum supported size is {MAX_GRID_SIZE}."
        )
    if allow_half_grid is True and grid_size > MAX_HALF_GRID_SIZE:
        raise ValueError(
            f"Half-grid creases (subgrid=2) require grid_size <= {MAX_HALF_GRID_SIZE} (got {grid_size})."
        )
    if grid_size < 4 or target_size < 2 or target_size >= grid_size:
        raise ValueError(f"Invalid grid_size={grid_size}, target_size={target_size} (need 2 <= target < grid)")
    if grid_size * grid_size < 2 * target_size * target_size:
        raise ValueError(
            f"Single-sided folding puzzles require unfolded area >= 2 * target area "
            f"(got {grid_size}^2={grid_size*grid_size} < 2*{target_size}^2={2*target_size*target_size})."
        )

    if seed is None:
        seed = random.SystemRandom().randint(1, 999_999_999)
    rng = random.Random(seed)

    preset = DIFFICULTY_PRESETS[difficulty]
    use_diag = bool(preset["allow_diagonal"] if allow_diagonal is None else allow_diagonal)
    use_subset = bool(preset["allow_subset"] if allow_subset is None else allow_subset)
    use_tuck = bool(preset["allow_tuck"] if allow_tuck is None else allow_tuck)
    use_rev = bool(preset["allow_reverse"] if allow_reverse is None else allow_reverse)
    use_comp = bool(preset.get("allow_compound", False) if allow_compound is None else allow_compound)
    use_hg = bool(preset.get("allow_half_grid", False) if allow_half_grid is None else allow_half_grid)
    use_cp = bool(preset.get("allow_cp_solver", False) if allow_cp_solver is None else allow_cp_solver)
    if allow_cp_solver is None and not use_comp:
        use_cp = False
    max_steps = int(preset["max_steps"])
    beam_width = int(preset["beam_width"])

    candidates: List[PuzzleDesign] = []
    seen_signatures: Set[Tuple[int, FrozenSet[int], FrozenSet[int]]] = set()

    subgrids_to_run: List[int] = [2, 1] if (use_hg and grid_size <= MAX_HALF_GRID_SIZE) else [1]
    for sub in subgrids_to_run:
        sim_grid = grid_size * sub
        sim_target = target_size * sub
        topo = get_topology(sim_grid)
        init_state = initial_sheet_state(sim_grid)

        raw_seqs: List[List[_CompoundStepSpec]] = []
        if sub == 1:
            for sseq in _curated_seed_sequences(grid_size, target_size, use_diag, use_subset, use_tuck, use_rev):
                raw_seqs.append([(k, p, ms, v, ft, tz, None) for k, p, ms, v, ft, tz in sseq])
        raw_seqs.extend(
            _curated_compound_sequences(
                sim_grid, sim_target, sub, use_diag, use_tuck, use_rev, use_comp, allow_subset=use_subset
            )
        )

        for base_seq in raw_seqs:
            design = _run_curated_sequence(
                topo,
                init_state,
                base_seq,
                vis_grid=grid_size,
                vis_target=target_size,
                subgrid=sub,
                difficulty=difficulty,
                seed=seed,
                transpose=rng.choice([False, True]),
                flip_x=rng.choice([False, True]),
                flip_y=rng.choice([False, True]),
            )
            if design is not None:
                sig = (sub, frozenset(design.front_tri_to_target.keys()), frozenset(design.back_tri_ids))
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    candidates.append(design)

        if sim_grid <= MAX_GRID_SIZE:
            eval_budget = (
                400
                if len(subgrids_to_run) > 1
                else (750 if sim_grid <= 8 else (550 if sim_grid <= 12 else 320))
            )
            beam_designs = _target_guided_beam_search(
                topo=topo,
                sim_grid=sim_grid,
                sim_target=sim_target,
                vis_grid=grid_size,
                vis_target=target_size,
                subgrid=sub,
                difficulty=difficulty,
                seed=seed,
                rng=rng,
                allow_diag=use_diag,
                allow_sub=use_subset,
                allow_tuck=use_tuck,
                allow_rev=use_rev,
                allow_compound=use_comp,
                max_steps=max_steps,
                beam_width=beam_width,
                seen_signatures=seen_signatures,
                max_evals=eval_budget,
            )
            candidates.extend(beam_designs)

        if use_cp:
            from .cp_solver import generate_cp_candidates

            cp_designs = generate_cp_candidates(
                topo=topo,
                sim_grid=sim_grid,
                sim_target=sim_target,
                vis_grid=grid_size,
                vis_target=target_size,
                subgrid=sub,
                difficulty=difficulty,
                seed=seed,
                rng=rng,
                seen_signatures=seen_signatures,
                existing_designs=candidates,
                allow_diagonal=use_diag,
            )
            candidates.extend(cp_designs)

    if not candidates:
        candidates.append(_deterministic_fallback_puzzle(grid_size, target_size, difficulty, seed, rng))

    if allow_half_grid is True:
        hg_cands = [c for c in candidates if c.subgrid == 2 and c.metrics.half_grid_folds > 0]
        if hg_cands:
            candidates = hg_cands

    candidates.sort(key=lambda d: _candidate_sort_key(d, use_final=False), reverse=True)

    if enable_adversarial_scoring:
        top_tier = _rerank_candidates_adversarially(candidates, difficulty)
    else:
        top_tier = [c for c in candidates if c.metrics.score >= candidates[0].metrics.score - 14.0]
        top_tier = _balance_cp_top_tier(top_tier)

    chosen = top_tier[seed % len(top_tier)]
    if base_image is not None and difficulty not in ("easy", "medium"):
        chosen = optimize_design_orientation_for_image(chosen, base_image, crop_box=crop_box)
    if not verify_puzzle(chosen):
        raise RuntimeError("Generated puzzle failed verification invariant!")
    return chosen


def _candidate_sort_key(d: PuzzleDesign, use_final: bool = False) -> Tuple[object, ...]:
    rank_score = d.metrics.final_score if use_final else d.metrics.score
    return (
        round(rank_score, 6),
        (
            d.metrics.half_grid_folds
            + d.metrics.compound_folds
            + d.metrics.cp_collapses
            + d.metrics.pocket_tucks
            + d.metrics.inside_reverses
            + d.metrics.subset_folds
        ),
        -len(d.steps),
        tuple((s.kind, s.param, s.fold_type) for s in d.steps),
    )


def _candidate_technique_tag(cand: PuzzleDesign) -> str:
    for st in cand.steps:
        if st.fold_type == "cp_collapse":
            is_cyc = bool(st.compound_params and st.compound_params.get("is_cyclic"))
            return "cp_cyclic" if is_cyc else "cp_acyclic"
    for st in cand.steps:
        if st.fold_type in ("squash", "swivel", "waterbomb", "sink", "twist"):
            return f"{st.fold_type}_pleat" if cand.metrics.subset_folds > 0 else st.fold_type
    if cand.metrics.inside_reverses > 0:
        return "inside_reverse"
    if cand.metrics.pocket_tucks > 0:
        return "pocket_tuck"
    if cand.metrics.subset_folds > 0:
        return "flap"
    return "simple"


def _select_adversarial_pool(
    candidates: Sequence[PuzzleDesign],
    difficulty: str,
    preset_cfg: Dict[str, Any],
) -> List[PuzzleDesign]:
    """Select a technique-diverse candidate pool within the top structural score band."""
    pool_limit = int(preset_cfg["pool_limit"])
    capture_band = max(16.0, float(preset_cfg["score_band"]))
    cp_target = int(preset_cfg.get("cp_target", 0))

    band_cands = [
        c for c in candidates if c.metrics.score >= candidates[0].metrics.score - capture_band
    ]
    eval_pool: List[PuzzleDesign] = []
    seen_tags: Set[str] = set()
    seen_cands: Set[int] = set()

    if cp_target > 0:
        cp_band_cands = [
            c for c in candidates if c.metrics.score >= candidates[0].metrics.score - 22.0
        ]
        cp_seeded = 0
        for c in cp_band_cands:
            if c.metrics.cp_collapses > 0:
                seen_tags.add(_candidate_technique_tag(c))
                eval_pool.append(c)
                seen_cands.add(id(c))
                cp_seeded += 1
                if cp_seeded >= cp_target or len(eval_pool) >= pool_limit:
                    break

    for c in band_cands:
        if len(eval_pool) >= pool_limit:
            break
        if id(c) in seen_cands:
            continue
        tag = _candidate_technique_tag(c)
        if tag not in seen_tags:
            seen_tags.add(tag)
            eval_pool.append(c)
            seen_cands.add(id(c))

    if len(eval_pool) < pool_limit:
        for c in band_cands:
            if id(c) not in seen_cands:
                eval_pool.append(c)
                seen_cands.add(id(c))
                if len(eval_pool) >= pool_limit:
                    break

    return eval_pool or [candidates[0]]


def _rerank_candidates_adversarially(
    candidates: Sequence[PuzzleDesign],
    difficulty: str,
) -> List[PuzzleDesign]:
    """Score top candidates with the uniform blind solver and filter simple shortcuts."""
    from .difficulty import (
        ADVERSARIAL_PRESETS,
        adversarial_rerank_adjustment,
        evaluate_deductive_difficulty,
    )

    cfg = ADVERSARIAL_PRESETS[difficulty]
    eval_pool = _select_adversarial_pool(candidates, difficulty, cfg)
    bw = int(cfg["beam_width"])
    md = int(cfg["max_depth"])
    mn = int(cfg["max_nodes"])

    for cand in eval_pool:
        rep = evaluate_deductive_difficulty(cand, beam_width=bw, max_depth=md, max_nodes=mn)
        adj = adversarial_rerank_adjustment(
            rep,
            difficulty,
            is_interlocked=(cand.metrics.is_interlocked and not has_intact_back(cand.metrics.back_islands)),
        )
        cand.metrics = replace(
            cand.metrics,
            rerank_adjustment=round(adj, 3),
            deductive_score=rep.deductive_score,
            difficulty_grade=rep.difficulty_grade,
            clue_reveal_ratio=rep.visual_clues.clue_reveal_ratio,
            stealth_creases=rep.visual_clues.stealth_creases,
            decoy_seams=rep.visual_clues.decoy_seams,
            greedy_solved=rep.solver.greedy_solved,
            solver_backtracks=rep.solver.backtracks,
            requires_advanced_technique=rep.solver.requires_advanced_technique,
            has_simple_shortcut=rep.has_simple_shortcut,
        )

    eval_pool.sort(key=lambda d: _candidate_sort_key(d, use_final=True), reverse=True)
    score_band = float(cfg["score_band"])
    top_band = [
        c for c in eval_pool if c.metrics.final_score >= eval_pool[0].metrics.final_score - score_band
    ]
    if difficulty in ("hard", "expert", "master"):
        honest = [c for c in top_band if not c.metrics.has_simple_shortcut]
        if honest:
            top_band = honest
    return _balance_cp_top_tier(top_band)


def _balance_cp_top_tier(top_tier: List[PuzzleDesign]) -> List[PuzzleDesign]:
    """Keep 1-step CP collapses balanced with multi-step designs in `top_tier`."""
    cp_cands = [c for c in top_tier if c.metrics.cp_collapses > 0]
    non_cp = [c for c in top_tier if c.metrics.cp_collapses == 0]
    if not cp_cands or not non_cp:
        return top_tier
    capped_cp = cp_cands[: len(non_cp)]
    cp_first = top_tier[0].metrics.cp_collapses > 0
    merged: List[PuzzleDesign] = []
    for a, b in zip(capped_cp, non_cp):
        merged.extend((a, b) if cp_first else (b, a))
    if len(non_cp) > len(capped_cp):
        merged.extend(non_cp[len(capped_cp) :])
    return merged


def _deterministic_fallback_puzzle(
    grid_size: int, target_size: int, difficulty: str, seed: int, rng: random.Random
) -> PuzzleDesign:
    """Guaranteed orthogonal accordion/edge-wrap fallback for any grid_size > target_size."""
    topo = get_topology(grid_size)
    margin = grid_size - target_size
    lo_trim = max(0, margin - target_size)
    hi_trim = min(margin, target_size)
    trials: List[Tuple[int, int, bool, bool]] = []
    if lo_trim <= hi_trim:
        trials.append(
            (
                rng.randint(lo_trim, hi_trim),
                rng.randint(lo_trim, hi_trim),
                rng.choice([False, True]),
                rng.choice([False, True]),
            )
        )
    trials.append((margin // 2, margin // 2, False, False))

    for left_trim, top_trim, h_first, first_valley in trials:
        cur_state = initial_sheet_state(grid_size)
        states = [cur_state]
        steps: List[FoldStep] = []
        right_trim = margin - left_trim
        bot_trim = margin - top_trim
        v_valley = (not first_valley) if h_first else first_valley
        h_valley = first_valley if h_first else (not first_valley)

        def _trim_v() -> None:
            nonlocal cur_state
            cur_min_x, cur_max_x = 0, grid_size
            while cur_min_x < left_trim:
                step_w = min(left_trim - cur_min_x, target_size)
                vx = cur_min_x + step_w
                _, mov_ids = compute_subset_flap_candidates(topo, cur_state, "V", vx, -1, v_valley)[0]
                cur_state = apply_fold_to_subset(cur_state, mov_ids, "V", vx, v_valley)
                steps.append(
                    FoldStep(
                        len(steps) + 1,
                        "V",
                        vx,
                        -1,
                        v_valley,
                        False,
                        mov_ids,
                        describe_fold("V", vx, -1, v_valley, False, grid_size),
                    )
                )
                states.append(cur_state)
                cur_min_x = vx
            while cur_max_x > grid_size - right_trim:
                step_w = min(cur_max_x - (grid_size - right_trim), target_size)
                vx = cur_max_x - step_w
                _, mov_ids = compute_subset_flap_candidates(topo, cur_state, "V", vx, +1, v_valley)[0]
                cur_state = apply_fold_to_subset(cur_state, mov_ids, "V", vx, v_valley)
                steps.append(
                    FoldStep(
                        len(steps) + 1,
                        "V",
                        vx,
                        +1,
                        v_valley,
                        False,
                        mov_ids,
                        describe_fold("V", vx, +1, v_valley, False, grid_size),
                    )
                )
                states.append(cur_state)
                cur_max_x = vx

        def _trim_h() -> None:
            nonlocal cur_state
            cur_min_y, cur_max_y = 0, grid_size
            while cur_min_y < top_trim:
                step_h = min(top_trim - cur_min_y, target_size)
                hy = cur_min_y + step_h
                _, mov_ids = compute_subset_flap_candidates(topo, cur_state, "H", hy, -1, h_valley)[0]
                cur_state = apply_fold_to_subset(cur_state, mov_ids, "H", hy, h_valley)
                steps.append(
                    FoldStep(
                        len(steps) + 1,
                        "H",
                        hy,
                        -1,
                        h_valley,
                        False,
                        mov_ids,
                        describe_fold("H", hy, -1, h_valley, False, grid_size),
                    )
                )
                states.append(cur_state)
                cur_min_y = hy
            while cur_max_y > grid_size - bot_trim:
                step_h = min(cur_max_y - (grid_size - bot_trim), target_size)
                hy = cur_max_y - step_h
                _, mov_ids = compute_subset_flap_candidates(topo, cur_state, "H", hy, +1, h_valley)[0]
                cur_state = apply_fold_to_subset(cur_state, mov_ids, "H", hy, h_valley)
                steps.append(
                    FoldStep(
                        len(steps) + 1,
                        "H",
                        hy,
                        +1,
                        h_valley,
                        False,
                        mov_ids,
                        describe_fold("H", hy, +1, h_valley, False, grid_size),
                    )
                )
                states.append(cur_state)
                cur_max_y = hy

        if h_first:
            _trim_h()
            _trim_v()
        else:
            _trim_v()
            _trim_h()

        design = _build_design_from_steps(topo, grid_size, target_size, difficulty, seed, steps, states)
        if design is not None and verify_puzzle(design):
            return design

    raise RuntimeError(
        f"Could not construct valid single-sided folding puzzle for {grid_size}x{grid_size} -> {target_size}x{target_size} "
        f"(note: single-sided folding puzzles require unfolded area >= 2 * target area, i.e. N^2 >= 2 * M^2)."
    )


def verify_puzzle(design: PuzzleDesign) -> bool:
    """Independently replay all fold steps from a flat unfolded sheet and verify:
    1. Every step preserves mesh isometry and satisfies Justin's non-crossing invariants
    2. Final silhouette is an exact M x M square (in simulation subgrid coords)
    3. Every topmost facet has nz == +1 and matches `front_tri_to_target`
    4. Every bottommost facet has nz == -1 and matches `back_tri_ids`
    """
    sub = max(1, design.subgrid)
    sim_grid = design.grid_size * sub
    sim_target = design.target_size * sub
    topo = get_topology(sim_grid)
    state = initial_sheet_state(sim_grid)
    if not check_non_crossing(topo, state):
        return False

    for step in design.steps:
        if not step.moved_tri_ids:
            return False
        if step.fold_type in ("squash", "swivel", "waterbomb", "twist"):
            if not step.compound_params:
                return False
            if not _verify_compound_prev_state(topo, state, step.fold_type, step.compound_params, sim_grid):
                return False
            next_state, exp_moved, exp_segs = apply_compound_step(
                topo, state, step.fold_type, step.compound_params, sim_grid, subgrid=sub
            )
            if set(step.moved_tri_ids) != set(exp_moved) or step.crease_segments != exp_segs:
                return False
            if not (check_mesh_isometry(topo, next_state) and check_non_crossing(topo, next_state)):
                return False
        elif step.fold_type == "cp_collapse":
            from .cp_solver import verify_cp_collapse_step

            nxt_cp = verify_cp_collapse_step(topo, state, step, sim_grid, subgrid=sub)
            if nxt_cp is None:
                return False
            next_state = nxt_cp
        else:
            for tid in step.moved_tri_ids:
                ts = state[tid]
                if eval_side_4x(step.kind, step.param, ts.pos_4x[0], ts.pos_4x[1]) * step.move_sign <= 0:
                    return False
            next_state = apply_fold_to_subset(
                state,
                step.moved_tri_ids,
                step.kind,
                step.param,
                step.valley,
                fold_type=step.fold_type,
                tuck_after_z=step.tuck_after_z,
            )
            mset = set(step.moved_tri_ids)
            if not _verify_step(
                topo,
                state,
                next_state,
                mset,
                step.fold_type,
                step.tuck_after_z,
                step.valley,
                is_subset=step.is_subset,
            ):
                return False
        state = next_state

    if not check_mesh_isometry(topo, state):
        return False
    term = evaluate_terminal_state(state, sim_target)
    if term is None:
        return False
    origin, front_map, back_ids, gray_ids = term
    return (
        origin == design.target_origin
        and front_map == design.front_tri_to_target
        and back_ids == design.back_tri_ids
        and gray_ids == design.gray_tri_ids
    )
