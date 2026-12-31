"""3D perspective illustration renderer for complex origami folds.

Generates clean, publication-style oblique 3D perspective diagrams (pure Python +
Pillow) for complex multi-layer folds — such as cyclic pinwheel weave tucks,
pocket tucks, inside-reverse folds, miter squashes, compound squashes, and
square twists — where a flat 2D top-down view cannot show layer separation,
lifted flaps, or tucked trajectories.

Also exposes a lightweight JSON-serializable 3D mesh builder so the Web Studio
interactive simulator can render matching 3D perspective views on `<canvas>`.
"""

from __future__ import annotations

from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass, replace
import heapq
import math
from operator import attrgetter
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from PIL import Image, ImageDraw

from .engine import FoldStep, PuzzleDesign, TriangleState
from .renderer import PrintOptions, _load_font, solve_2d_affine

if TYPE_CHECKING:
    from .engine import SheetTopology

COMPLEX_3D_FOLD_TYPES = frozenset({
    "weave_tuck",
    "pocket_tuck",
    "inside_reverse",
    "miter_squash",
    "squash",
    "swivel",
    "waterbomb",
    "sink",
    "twist",
    "cp_collapse",
})

# Default mid-fold progress per fold type chosen for maximum visual clarity
# (~0.34–0.42 keeps moving flaps tilted at ~60°–75° so artwork & tuck trajectories are clearly visible)
_DEFAULT_PROGRESS: Dict[str, float] = {
    "weave_tuck": 0.28,
    "pocket_tuck": 0.36,
    "inside_reverse": 0.64,
    "miter_squash": 0.35,
    "squash": 0.38,
    "swivel": 0.38,
    "waterbomb": 0.40,
    "sink": 0.42,
    "twist": 0.42,
    "cp_collapse": 0.38,
}


def should_render_3d(step: Optional[FoldStep]) -> bool:
    """Return True if `step` is a complex fold that benefits from a 3D perspective view."""
    if step is None or step.fold_type == "rotate":
        return False
    return step.fold_type in COMPLEX_3D_FOLD_TYPES


Vec3 = Tuple[float, float, float]
Vec2 = Tuple[float, float]

# Shared solver & exact painter's sort constants (mirrored verbatim in src/folding_puzzle/web/app.js)
_LAYER_STEP_HINGED = 0.038
_BASE_HOVER = 0.05
_MC_PANEL_REPAIR_STRAIN = 0.04  # Post-GS repair band, independent of final smoothing
_MC_PANEL_MIN_STRAIN = 0.04  # Finish floor protects already relaxed panels
_MC_PANEL_MAX_STRAIN = 0.25
_MC_PANEL_STRAIN_FACTOR = 0.95
_MC_PANEL_FINISH_STIFFNESS = 0.5
_MC_PANEL_FINISH_PASSES = 8  # Reconcile rendered panel normals and edge lengths
_MC_STRIP_EDGE_STIFFNESS = 0.8
_MC_STRIP_EDGE_MIN = 0.91
_MC_STRIP_EDGE_MAX = 1.18
_MC_STRIP_COMPRESSION_LIMIT = 0.75
_MC_STRIP_RECOVERY_SPAN = 0.02
_MC_STRIP_RECOVERY_MIN = 0.95
_MC_FIT_EDGE_STIFFNESS = 0.3
_MC_FIT_WEIGHT = 0.5
_MC_ANCHORED_FIT_WEIGHT = 0.6  # Stronger rest-shape pull before pocket constraints engage
_MC_FIT_STRIP_WEIGHT = 0.2
_MC_FIT_PERIOD = 3
_MC_FIT_SETTLE = 6
_MC_FIT_MIN_AREA = 1e-6
_MC_FIT_PIN_STRAIN = 0.05
_MC_PANEL_PASSES = 3  # Spread midpoint corrections across adjacent cells
_MC_PANEL_STIFFNESS = 0.9  # Leave some freedom at shared hinges
_MC_CP_PANEL_STIFFNESS = 0.575  # Balance the single collapse pass against edge lengths
_MC_POCKET_PANEL_STIFFNESS = 0.02  # Preserve overlap at stationary pockets
_MC_CORRIDOR_PANEL_STIFFNESS = 0.2  # Allow stacked layers to exchange order
_MC_PANEL_BEND_STIFFNESS = 0.14  # Correct normal error separately from strain
_MC_PANEL_EDGE_STIFFNESS = 0.10  # Limit strain between midpoint sweeps
_MC_PANEL_FINAL_STIFFNESS = 0.8  # Restore lengths without undoing the panel solve
_MC_PANEL_STRAIN_LIMIT = 0.10  # Avoid disturbing edges within ten percent of rest length
_MC_PANEL_RELEASE_START = 0.90  # Release shared midpoints before ranks settle
_MC_PANEL_ITERATIONS = 44  # Give competing length and midpoint constraints time to converge
_MC_POCKET_STRAIN_MIN = 0.85  # Allow compression at pinned pocket corners
_MC_POCKET_STRAIN_MAX = 1.30  # Leave room for pocket clearance
_MC_PBD_ITERATIONS = 22
_MC_EDGE_STIFFNESS = 0.68
_MC_CP_POST_GS_MAX_STAT_PASSES = 10  # Max final stationary-clearance reconciliation passes after Z-GS clamps
_MC_CP_POST_GS_STAT_PEN_TOL = 0.005  # Stop post-GS stationary projection once pre-pass penetration <= tol (half 0.01 eps)
_MC_CP_POST_GS_STAT_DELTA_TOL = 1e-4  # Stop post-GS stationary projection once max vertex Z shift reaches fixed point
_MC_CP_STAT_PKT_SKIRT = 0.18  # Exterior XY bevel width around tilted CP pocket faces during Z-GS projection
_MC_CP_STAT_PKT_SLOPE = 1.5  # Vertical bevel slope (dz per XY unit) tapering pocket clearance off free edges
_MC_FOLD_PAIR_STIFFNESS = 0.50
_MC_ARCH_SCALE = 0.96
_MC_ROT_Z_SCALE = 0.42
_MC_TRANSLATE_LIFT = 0.12
_UNDERSIDE_MC_FOLD_TYPES = frozenset(("miter_squash", "squash", "swivel", "waterbomb"))  # Mountain non-CP MC steps flip to underside view
_MC_POCKET_PBD_ITERATIONS = 60  # Extra PBD iterations when pocket caps/floors or local seams engage
_MC_POCKET_FP_STIFFNESS = 0.85  # Stiffer fold-pair pull to hold Z thickness against pocket clamps
_MC_POCKET_PEEL_SLOPE = 0.65  # Vertical peel height gradient per unit distance from pocket hinge
_MC_CP_POCKET_PEEL_SLOPE = 0.80  # Vertical peel slope for non-hinged CP collapse pockets
_MC_CP_POCKET_HINGE_RAD = math.radians(40.0)  # Rigid hinged pocket opening angle for CP collapses
_MC_POCKET_MAX_PEEL = 0.18  # Max pocket lift/drop when a moving crease pins one side of the flap
_MC_POCKET_FALLBACK_LIFT = 0.35  # Uniform pocket offset when a pocket flap has no stationary boundary
_MC_POCKET_Z_SEP_FRAC = 0.30  # Fraction of layer_step clearing moving tris from adjacent stationary faces
_MC_MOV_MOV_Z_SEP_FRAC = 0.85  # Minimum fraction of layer_step separating co-located moving layers
_MC_CORRIDOR_BOUND_PASSES = 24  # Final pair and bound projections after landing
_MC_CORRIDOR_OPEN_END = 0.05  # Progress by which rank adjustment and pocket opening finish
_MC_CORRIDOR_ENTRY_END = 0.45  # Progress where pre-fold spacing finishes shrinking
_MC_CORRIDOR_PRE_SCALE = 1 / math.sqrt(3)  # Pre-fold rank scale to avoid a midpoint tie
_MC_CORRIDOR_SEAM_ACCEL = 4  # Close the seam before free paths finish converging
_MC_CORRIDOR_MIN_LENGTH_SQ = 1e-10  # Skip degenerate edges
_MC_CORRIDOR_ALIGN_START = 0.72  # Standard grid landing
_MC_CORRIDOR_FINE_ALIGN_START = 0.61  # Start fine rim alignment after seeding
_MC_CORRIDOR_FINE_SEED_START = 0.545  # Begin pulling fine vertices toward their landing XY
_MC_CORRIDOR_FINE_SEED_END = 0.605  # Finish the seed ramp before seams converge
_MC_CORRIDOR_FINE_SEED_FRAC = 0.4  # Leave edge relaxation room to correct short edges
_MC_CORRIDOR_ALIGN_END = 0.75  # Standard rim aligned, hinged centers begin their ramp
_MC_CORRIDOR_NORMAL_FRAC = 0.025  # Horizontal offset per layer in units of layer thickness
_MC_CORRIDOR_GAP_FRAC = 0.06  # Nominal Z gap in layer units below which offsets engage
_MC_CORRIDOR_CLAMP_FRAC = 0.01  # Measured gap in layer units detecting co-clamped nodes
_MC_MOV_MOV_XY_T_START = 0.75  # Progress where late corner XY alignment begins pulling co-located moving layers together
_MC_MOV_MOV_XY_STIFFNESS = 0.65  # XY corner alignment stiffness applied across (_MC_MOV_MOV_XY_T_START, 1.0]
_MC_MOV_MOV_Z_GS_ITERS = 12  # Post-PBD Gauss-Seidel iterations projecting moving-vs-moving Z pairs and Z clamps
_MC_GS_EDGE_STIFFNESS = 0.95  # Strain-limiting edge correction stiffness interleaved in post-PBD Z-GS passes
_MC_GS_EDGE_STRAIN_MIN = 0.92  # Lower edge/rest-length deadband bound for post-PBD Z-GS strain limiting
_MC_GS_EDGE_STRAIN_MAX = 1.15  # Upper edge/rest-length deadband bound for post-PBD Z-GS strain limiting
_MC_BELOW_LIFT_MAX_FRAC = 0.22  # Grid-scaled maximum downward clearance floor for -Z pocketed layers below base
_MC_FP_XY_MAX = 0.08  # Max XY separation permitted across folded non-CP crease vertex pairs
_MC_SINK_OPEN_START = 0.35  # Finish packet alignment before bending the receiver
_MC_SINK_ORDER_START = 0.48  # Delay the layer swap until the packet is nearly vertical
_MC_SINK_LANDING = 0.60  # Finish the common hinge rotation
_MC_POCKET_CAP_T_START = 0.55  # Progress where late pocket Z caps/floors begin smoothly blending in
_MC_POCKET_CAP_T_END = 0.75  # Progress where late pocket Z caps/floors reach full target weight
_MC_PEEL_REFRESH_STRIDE = 10  # Refresh nearest-segment pocket peel offsets periodically + final iter
_SQUASH_T_OPEN = 0.12  # Early opening phase swinging the overhanging flap clear before main squash
_SQUASH_OPEN_RAD = math.radians(108.0)  # Peak opening angle holding C/D/E clear of tabletop & folded flap
_SQUASH_ARC_RAD = math.radians(48.0)  # Mid-fold bell term keeping tan(alpha) > sin(theta) until flat
_SCC_MAX_PEEL_EDGES = 128  # Max cycle-breaking peel iterations per cyclic painter overlap SCC
_SCC_TIER_TIE = 0  # Weakest cyclic edge tier: metadata tie-break (stack_rank / draw_pass)
_SCC_TIER_RAY = 1  # Mid cyclic edge tier: ray-depth ordering
_SCC_TIER_PLANE = 2  # Strongest cyclic edge tier: supporting-plane separation
_SCC_TIE_STACK_RANK = 0.0  # Secondary tie weight (inside tier 0): stack_rank separation
_SCC_TIE_DRAW_PASS = 1.0  # Primary tie weight (inside tier 0): draw_pass separation
_OVERLAP_DEPTH_EPS = 1e-4
_COPLANAR_NORMAL_DOT = 0.999
_BBOX_OVERLAP_PAD = 1e-4
_MIN_OVERLAP_AREA2 = 1e-4
_MIN_TRI_AREA2_OVERLAP = 1e-6


def _v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _v_norm(a: Vec3) -> Vec3:
    m = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])
    if m < 1e-12:
        return (0.0, 0.0, 1.0)
    return (a[0] / m, a[1] / m, a[2] / m)


@dataclass
class Camera3D:
    """Oblique perspective camera in grid coordinates (+X right, +Y down/front, +Z up)."""

    pos: Vec3
    target: Vec3
    fwd: Vec3
    right: Vec3
    up: Vec3
    focal: float
    cx: float
    cy: float

    @classmethod
    def look_at(
        cls,
        target: Vec3,
        azimuth_deg: float,
        elevation_deg: float,
        distance: float,
        focal: float,
        width: float,
        height: float,
    ) -> "Camera3D":
        az = math.radians(azimuth_deg)
        el = math.radians(elevation_deg)
        pos = (
            target[0] + distance * math.cos(el) * math.sin(az),
            target[1] + distance * math.cos(el) * math.cos(az),
            target[2] + distance * math.sin(el),
        )
        fwd = _v_norm(_v_sub(target, pos))
        world_up = (0.0, 0.0, 1.0)
        # In +X right, +Y front/down, +Z up coordinates: right = world_up x fwd
        right = _v_norm(_v_cross(world_up, fwd))
        up = _v_norm(_v_cross(fwd, right))
        return cls(
            pos=pos,
            target=target,
            fwd=fwd,
            right=right,
            up=up,
            focal=focal,
            cx=width * 0.5,
            cy=height * 0.5,
        )

    def project(self, p: Vec3) -> Tuple[float, float, float]:
        """Project 3D world point to `(screen_x, screen_y, cam_depth)`."""
        rel = _v_sub(p, self.pos)
        depth = _v_dot(rel, self.fwd)
        if depth < 0.15:
            depth = 0.15
        u = _v_dot(rel, self.right)
        v = _v_dot(rel, self.up)
        sx = self.cx + (u / depth) * self.focal
        sy = self.cy - (v / depth) * self.focal
        return (sx, sy, depth)


@dataclass
class Tri3D:
    """A single 3D-positioned paper triangle for perspective rendering.

    `pocket_side`: `+1` for lifted pocket triangles, `-1` for lowered pockets, `0` otherwise.
    `is_lifted_pocket` is strictly `True` only when `pocket_side > 0` (raised pocket flaps).
    """

    tri_id: int
    verts_3d: Tuple[Vec3, Vec3, Vec3]
    uv_2x: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]
    pre_nz: int
    pre_winding_z: float
    is_moving: bool
    is_lifted_pocket: bool
    border_edges: Tuple[bool, bool, bool]  # Which of edges (0-1, 1-2, 2-0) are structural/outer edges
    draw_pass: int = 1
    stack_rank: float = 0.0
    plane_normal: Optional[Vec3] = None
    plane_offset: Optional[float] = None
    rigid_face_id: Optional[int] = None
    pocket_side: int = 0

    def __post_init__(self) -> None:
        if self.pocket_side < 0 and self.is_lifted_pocket:
            raise ValueError("Tri3D cannot set negative pocket_side with is_lifted_pocket=True")
        if self.pocket_side == 0 and self.is_lifted_pocket:
            self.pocket_side = 1
        elif self.pocket_side > 0 and not self.is_lifted_pocket:
            self.is_lifted_pocket = True


@dataclass(frozen=True)
class ProjectedTri3D:
    """Projected 3D triangle ready for rasterization in back-to-front order."""

    tri: Tri3D
    screen_pts: Tuple[Vec3, Vec3, Vec3]
    centroid: Vec3
    cam_depth: float
    layer_key: float


@dataclass(frozen=True)
class MultiCreaseTriResult:
    """Solved 3D geometry and layering metadata for one triangle in a multi-crease step.

    `pocket_side`: `+1` lifted stationary pocket, `-1` lowered stationary pocket, `0` non-pocket.
    """

    verts_3d: Tuple[Vec3, Vec3, Vec3]
    draw_pass: int
    stack_rank: float
    plane_normal: Optional[Vec3]
    plane_offset: Optional[float]
    rigid_face_id: Optional[int] = None
    is_lifted_pocket: bool = False
    pocket_side: int = 0

    def __post_init__(self) -> None:
        if self.pocket_side < 0 and self.is_lifted_pocket:
            raise ValueError("MultiCreaseTriResult cannot set negative pocket_side with is_lifted_pocket=True")
        if self.pocket_side == 0 and self.is_lifted_pocket:
            object.__setattr__(self, "pocket_side", 1)
        elif self.pocket_side > 0 and not self.is_lifted_pocket:
            object.__setattr__(self, "is_lifted_pocket", True)


@dataclass(frozen=True)
class MultiCreaseSolveResult:
    """Solved 3D mesh for all triangles of a multi-crease collapse step."""

    tris: List[MultiCreaseTriResult]
    moving_pts: List[Vec3]
    hover_lift: float = 0.0
    coarse_face_tris: Optional[List[Tuple[int, Vec3, Vec3, Vec3]]] = None
    coarse_creases_3d: Optional[List[Tuple[Vec3, Vec3, str]]] = None


@dataclass
class Step3DScene:
    """Complete 3D scene for a single folding step at progress `t`."""

    tris: List[Tri3D]
    creases_3d: List[Tuple[Vec3, Vec3, str]]  # (p0, p1, "V"|"M")
    motion_arc_3d: Optional[List[Vec3]]
    lift_arrow_3d: Optional[Tuple[Vec3, Vec3]]
    azimuth_deg: float
    elevation_deg: float
    grid_size: int
    subgrid: int
    folds_under: bool = False
    coarse_face_tris: Optional[List[Tuple[int, Vec3, Vec3, Vec3]]] = None
    grid_h: Optional[int] = None

    def __post_init__(self) -> None:
        if self.grid_h is None:
            self.grid_h = self.grid_size

    def __setstate__(self, state: Dict[str, Any]) -> None:
        self.__dict__.update(state)
        if self.__dict__.get("grid_h") is None:
            self.grid_h = self.grid_size

    @property
    def grid_w(self) -> int:
        return self.grid_size


_COARSE_CP_CACHE: "OrderedDict[Any, Optional[Dict[str, Any]]]" = OrderedDict()
_MAX_COARSE_CP_CACHE = 16
_CP_POSE_CHAIN_CACHE: "OrderedDict[Any, Optional[Dict[str, Any]]]" = OrderedDict()
_MAX_CP_POSE_CHAIN_CACHE = 32
_MC_STEP_CACHE: "OrderedDict[Any, Dict[str, Any]]" = OrderedDict()
_MAX_MC_STEP_CACHE = 64


def _hinge_line_grid(
    step: FoldStep, n: int, subgrid: int, grid_h: Optional[int] = None
) -> Optional[Tuple[Vec2, Vec2]]:
    """Return primary hinge line endpoints `(p0, p1)` in visual grid units `[0..W] x [0..H]`."""
    if step.kind in ("H", "V", "D1", "D2"):
        (x0, y0), (x1, y1) = step.crease_endpoints_grid(n, subgrid, grid_h=grid_h)
        if math.hypot(x1 - x0, y1 - y0) > 1e-4:
            return ((float(x0), float(y0)), (float(x1), float(y1)))
    if step.crease_segments:
        # Pick longest segment matching primary polarity (or overall longest)
        best = max(
            step.crease_segments,
            key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]),
        )
        if math.hypot(best[1][0] - best[0][0], best[1][1] - best[0][1]) > 1e-4:
            return ((float(best[0][0]), float(best[0][1])), (float(best[1][0]), float(best[1][1])))
    return None


def _project_point_to_line(px: float, py: float, a: Vec2, b: Vec2) -> Tuple[float, float, float, float, float]:
    """Return `(foot_x, foot_y, signed_dist, nx, ny)` where `(nx, ny)` is unit normal to `a->b`."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return (a[0], a[1], 0.0, 0.0, 1.0)
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    rx, ry = px - a[0], py - a[1]
    along = rx * ux + ry * uy
    sdist = rx * nx + ry * ny
    return (a[0] + along * ux, a[1] + along * uy, sdist, nx, ny)


def _classify_pocket_layers(
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    moving_set: Set[int],
) -> Tuple[Set[int], Set[int]]:
    """Identify stationary triangles sitting ABOVE vs BELOW the moving flap in `post_state`."""
    post_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in post_state:
        post_by_pos[ts.pos_4x].append(ts)

    above_direct: Set[int] = set()
    below_direct: Set[int] = set()
    for tid in moving_set:
        mts = post_state[tid]
        for other in post_by_pos[mts.pos_4x]:
            if other.tri_id not in moving_set:
                if other.z > mts.z:
                    above_direct.add(other.tri_id)
                elif other.z < mts.z:
                    below_direct.add(other.tri_id)

    # Expand `above_direct` to co-planar stationary triangles sharing the same pre/post z-layer
    # within the same connected component so an entire overlapping flap lifts smoothly as one sheet.
    if not above_direct:
        return set(), below_direct

    above_layers = {(pre_state[t].z, post_state[t].z) for t in above_direct}
    above_expanded: Set[int] = set(above_direct)
    for ts in pre_state:
        if ts.tri_id in moving_set:
            continue
        if (ts.z, post_state[ts.tri_id].z) in above_layers:
            above_expanded.add(ts.tri_id)

    return above_expanded, below_direct


def _compute_structural_edges(
    state: Sequence[TriangleState],
    moving_set: Set[int],
    subgrid: int,
) -> Dict[int, Tuple[bool, bool, bool]]:
    """Determine which triangle edges lie on outer boundaries, creases, or visual grid lines.

    Suppresses internal quarter-triangle diagonals within the same cell & layer so
    the 3D paper renders as smooth origami facets rather than a cluttered mesh.
    """
    edge_counts: Dict[Tuple[int, Tuple[int, int], Tuple[int, int]], int] = defaultdict(int)
    tri_edge_keys: Dict[int, List[Tuple[int, Tuple[int, int], Tuple[int, int]]]] = {}

    for ts in state:
        v = ts.verts_2x
        keys = []
        for k in range(3):
            p0 = v[k]
            p1 = v[(k + 1) % 3]
            ek = (ts.z, p0, p1) if p0 <= p1 else (ts.z, p1, p0)
            edge_counts[ek] += 1
            keys.append(ek)
        tri_edge_keys[ts.tri_id] = keys

    unit_2x = 2 * subgrid
    result: Dict[int, Tuple[bool, bool, bool]] = {}
    for ts in state:
        flags = []
        v = ts.verts_2x
        for k in range(3):
            p0 = v[k]
            p1 = v[(k + 1) % 3]
            ek = tri_edge_keys[ts.tri_id][k]
            is_boundary = edge_counts[ek] == 1
            # Also keep axis-aligned visual grid edges (x or y is a multiple of unit_2x)
            is_vis_grid = (
                (p0[0] == p1[0] and p0[0] % unit_2x == 0)
                or (p0[1] == p1[1] and p0[1] % unit_2x == 0)
            )
            flags.append(is_boundary or is_vis_grid)
        result[ts.tri_id] = (flags[0], flags[1], flags[2])
    return result


def _ear_clip_triangulate_2d(poly: Sequence[int], v_list: Sequence[Vec2]) -> List[Tuple[int, int, int]]:
    """Triangulate a simple 2D polygon into counter-clockwise triangles in `v_list` coords."""
    pts = list(poly)
    if len(pts) < 3:
        return []
    area2 = 0.0
    m0 = len(pts)
    for i in range(m0):
        x0, y0 = v_list[pts[i]]
        x1, y1 = v_list[pts[(i + 1) % m0]]
        area2 += x0 * y1 - x1 * y0
    if area2 < 0.0:
        pts.reverse()

    def _cross2(a: int, b: int, c: int) -> float:
        ax, ay = v_list[a]
        bx, by = v_list[b]
        cx, cy = v_list[c]
        return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)

    def _pt_in_tri(p: int, a: int, b: int, c: int) -> bool:
        px, py = v_list[p]
        ax, ay = v_list[a]
        bx, by = v_list[b]
        cx, cy = v_list[c]
        return (
            (bx - ax) * (py - ay) - (by - ay) * (px - ax) >= -1e-9
            and (cx - bx) * (py - by) - (cy - by) * (px - bx) >= -1e-9
            and (ax - cx) * (py - cy) - (ay - cy) * (px - cx) >= -1e-9
        )

    tris: List[Tuple[int, int, int]] = []
    guard = 0
    while len(pts) > 3 and guard < 256:
        guard += 1
        found = False
        m = len(pts)
        for i in range(m):
            a, b, c = pts[(i - 1) % m], pts[i], pts[(i + 1) % m]
            if _cross2(a, b, c) <= 1e-9:
                continue
            if any(
                _pt_in_tri(pts[j], a, b, c)
                for j in range(m)
                if j not in ((i - 1) % m, i, (i + 1) % m)
            ):
                continue
            tris.append((a, b, c))
            pts.pop(i)
            found = True
            break
        if not found:
            break
    if len(pts) != 3:
        return []
    tris.append((pts[0], pts[1], pts[2]))
    return tris


def _build_coarse_cp_solution(
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    gx_fn,
    gy_fn,
    z_post_fn,
    underside_view: bool,
) -> Optional[Dict[str, Any]]:
    """Build cached 72-step incremental XPBD origami continuation on rigid coarse CP faces."""
    from .engine import get_topology

    gw = design.grid_w
    gh = design.grid_h
    sub = max(1, design.subgrid)
    num_tris = len(pre_state)
    cache_key = (
        gw,
        gh,
        sub,
        bool(underside_view),
        tuple(ts.z for ts in pre_state),
        tuple(ts.nz for ts in pre_state),
        tuple(ts.verts_2x for ts in pre_state),
        tuple(ts.z for ts in post_state),
        tuple(ts.nz for ts in post_state),
        tuple(ts.verts_2x for ts in post_state),
    )
    if cache_key in _COARSE_CP_CACHE:
        _COARSE_CP_CACHE.move_to_end(cache_key)
        return _COARSE_CP_CACHE[cache_key]

    def _compute() -> Optional[Dict[str, Any]]:
        if num_tris == 0 or max((ts.z for ts in pre_state), default=0) != 0:
            return None

        topo = get_topology(gw * sub, gh * sub)
        v_pre: List[List[Vec2]] = [[(gx_fn(vx), gy_fn(vy)) for vx, vy in ts.verts_2x] for ts in pre_state]
        v_post: List[List[Vec2]] = [[(gx_fn(vx), gy_fn(vy)) for vx, vy in ts.verts_2x] for ts in post_state]

        mot: List[Tuple[Tuple[int, int, int, int], Tuple[float, float]]] = []
        for tid in range(num_tris):
            v0, v1 = v_pre[tid], v_post[tid]
            dx0, dy0 = v0[1][0] - v0[0][0], v0[1][1] - v0[0][1]
            ex0, ey0 = v0[2][0] - v0[0][0], v0[2][1] - v0[0][1]
            det = dx0 * ey0 - dy0 * ex0
            if abs(det) < 1e-9:
                return None
            dx1, dy1 = v1[1][0] - v1[0][0], v1[1][1] - v1[0][1]
            ex1, ey1 = v1[2][0] - v1[0][0], v1[2][1] - v1[0][1]
            a = int(round((dx1 * ey0 - ex1 * dy0) / det))
            b = int(round((-dx1 * ex0 + ex1 * dx0) / det))
            c = int(round((dy1 * ey0 - ey1 * dy0) / det))
            dd = int(round((-dy1 * ex0 + ey1 * dx0) / det))
            tx = round(v1[0][0] - (a * v0[0][0] + b * v0[0][1]), 5)
            ty = round(v1[0][1] - (c * v0[0][0] + dd * v0[0][1]), 5)
            mot.append(((a, b, c, dd), (tx, ty)))

        fid = [-1] * num_tris
        faces: List[List[int]] = []
        for tid in range(num_tris):
            if fid[tid] != -1:
                continue
            cid = len(faces)
            comp: List[int] = []
            queue = [tid]
            fid[tid] = cid
            m0 = mot[tid]
            zp0, zq0 = pre_state[tid].z, post_state[tid].z
            while queue:
                u = queue.pop()
                comp.append(u)
                for nb, _ in topo.adj[u]:
                    if (
                        fid[nb] == -1
                        and mot[nb] == m0
                        and pre_state[nb].z == zp0
                        and post_state[nb].z == zq0
                    ):
                        fid[nb] = cid
                        queue.append(nb)
            faces.append(comp)

        if len(faces) < 2:
            return None

        id_faces = [fi for fi, comp in enumerate(faces) if mot[comp[0]] == ((1, 0, 0, 1), (0.0, 0.0))]
        if not id_faces:
            return None
        base_f = max(id_faces, key=lambda fi: len(faces[fi]))
        f_mot = [mot[comp[0]] for comp in faces]
        f_det = [m[0][0] * m[0][3] - m[0][1] * m[0][2] for m in f_mot]
        f_z_post = [z_post_fn(post_state[comp[0]]) for comp in faces]
        z_base_post = f_z_post[base_f]

        # Extract closed boundary polygon loop per rigid face in active CCW XY coords
        f_polys: List[List[Vec2]] = []
        for comp in faces:
            edge_count: Dict[Tuple[Vec2, Vec2], int] = defaultdict(int)
            for tid in comp:
                pts = v_pre[tid]
                ax, ay = pts[0]
                bx, by = pts[1]
                cx, cy = pts[2]
                if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) < 0.0:
                    pts = [pts[0], pts[2], pts[1]]
                for k in range(3):
                    p0 = (round(pts[k][0], 5), round(pts[k][1], 5))
                    p1 = (round(pts[(k + 1) % 3][0], 5), round(pts[(k + 1) % 3][1], 5))
                    if edge_count[(p1, p0)] > 0:
                        edge_count[(p1, p0)] -= 1
                    else:
                        edge_count[(p0, p1)] += 1
            nxt: Dict[Vec2, Vec2] = {}
            for (p0, p1), cnt in edge_count.items():
                if cnt > 1:
                    return None
                if cnt == 1:
                    if p0 in nxt:
                        return None
                    nxt[p0] = p1
            if len(nxt) < 3:
                return None
            start = min(nxt.keys())
            loop = [start]
            cur = nxt.get(start)
            while cur is not None and cur != start and len(loop) <= len(nxt) + 1:
                loop.append(cur)
                cur = nxt.get(cur)
            if cur != start or len(loop) != len(nxt):
                return None
            f_polys.append(loop)

        pt_faces: Dict[Vec2, Set[int]] = defaultdict(set)
        for fi, loop in enumerate(f_polys):
            for p in loop:
                pt_faces[p].add(fi)
        corners: Set[Vec2] = set()
        for loop in f_polys:
            m = len(loop)
            for i in range(m):
                p_prev, p_cur, p_next = loop[(i - 1) % m], loop[i], loop[(i + 1) % m]
                v1x, v1y = p_cur[0] - p_prev[0], p_cur[1] - p_prev[1]
                v2x, v2y = p_next[0] - p_cur[0], p_next[1] - p_cur[1]
                if abs(v1x * v2y - v1y * v2x) > 1e-6 or len(pt_faces[p_cur]) >= 3:
                    corners.add(p_cur)

        v_list = sorted(corners)
        v_idx = {p: i for i, p in enumerate(v_list)}
        polys_idx = [[v_idx[p] for p in loop if p in corners] for loop in f_polys]
        if any(len(poly) < 3 for poly in polys_idx):
            return None

        edge_to_faces: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for fi, pidx in enumerate(polys_idx):
            m = len(pidx)
            for i in range(m):
                a_i, b_i = pidx[i], pidx[(i + 1) % m]
                edge_to_faces[(min(a_i, b_i), max(a_i, b_i))].append(fi)

        creases: Dict[Tuple[int, int], Tuple[int, int, int]] = {}
        v_creases: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
        for (va, vb), flist in edge_to_faces.items():
            if len(flist) > 2:
                return None
            if len(flist) == 2:
                f1, f2 = flist
                z1, z2 = f_z_post[f1], f_z_post[f2]
                pol = (1 if z2 > z1 else -1) if f_det[f1] == 1 else (1 if z1 > z2 else -1)
                creases[(va, vb)] = (f1, f2, pol)
                v_creases[va].append((va, vb))
                v_creases[vb].append((va, vb))

        # 90-degree orthogonal degree-4 vertex scheduling: same-polarity opposite pair leads
        crease_phase: Dict[Tuple[int, int], float] = {}
        for vi in range(len(v_list)):
            elist = v_creases.get(vi)
            if not elist or len(elist) != 4:
                continue
            dirs = []
            pv = v_list[vi]
            for ek in elist:
                other = ek[1] if ek[0] == vi else ek[0]
                po = v_list[other]
                dx, dy = po[0] - pv[0], po[1] - pv[1]
                dm = math.hypot(dx, dy) or 1.0
                dirs.append((math.atan2(dy, dx), dx / dm, dy / dm, ek, creases[ek][2]))
            dirs.sort()
            d01 = abs(dirs[0][1] * dirs[1][1] + dirs[0][2] * dirs[1][2])
            d02 = dirs[0][1] * dirs[2][1] + dirs[0][2] * dirs[2][2]
            d13 = dirs[1][1] * dirs[3][1] + dirs[1][2] * dirs[3][2]
            if d01 < 1e-4 and d02 < -0.999 and d13 < -0.999:
                p02_same = dirs[0][4] == dirs[2][4]
                p13_same = dirs[1][4] == dirs[3][4]
                if p02_same and not p13_same:
                    crease_phase[dirs[0][3]] = 0.0
                    crease_phase[dirs[2][3]] = 0.0
                    crease_phase[dirs[1][3]] = 1.0
                    crease_phase[dirs[3][3]] = 1.0
                elif p13_same and not p02_same:
                    crease_phase[dirs[1][3]] = 0.0
                    crease_phase[dirs[3][3]] = 0.0
                    crease_phase[dirs[0][3]] = 1.0
                    crease_phase[dirs[2][3]] = 1.0

        # Collinear opposite-polarity crease pairs at higher-degree vertices cannot reach 180°
        # before transversal creases open; keep them on the neutral ramp instead of leading.
        for vi in range(len(v_list)):
            elist = v_creases.get(vi)
            if not elist or len(elist) < 4:
                continue
            pv = v_list[vi]
            vdirs = []
            for ek in elist:
                other = ek[1] if ek[0] == vi else ek[0]
                po = v_list[other]
                dx, dy = po[0] - pv[0], po[1] - pv[1]
                dm = math.hypot(dx, dy) or 1.0
                vdirs.append((dx / dm, dy / dm, ek, creases[ek][2]))
            for i in range(len(vdirs)):
                for j in range(i + 1, len(vdirs)):
                    if (
                        vdirs[i][0] * vdirs[j][0] + vdirs[i][1] * vdirs[j][1] < -0.999
                        and vdirs[i][3] != vdirs[j][3]
                    ):
                        if vdirs[i][2] not in crease_phase:
                            crease_phase[vdirs[i][2]] = 0.25
                        if vdirs[j][2] not in crease_phase:
                            crease_phase[vdirs[j][2]] = 0.25

        for ek in creases:
            if ek not in crease_phase:
                crease_phase[ek] = -1.0

        has_deg5 = any(len(elist) >= 5 for elist in v_creases.values())
        has_cross_base = any(
            (f_z_post[cf1] - z_base_post) * (f_z_post[cf2] - z_base_post) < 0
            for cf1, cf2, _ in creases.values()
        )
        wrap_phase: Optional[Dict[Tuple[int, int], float]] = None
        if has_deg5 and has_cross_base:
            # Close above-base and below-base sub-packets before wrap-around
            # creases that bridge opposite sides of base_f, preventing one side
            # from dragging the other through base_f.
            wrap_phase = {
                ek: (1.5 if (f_z_post[cf1] - z_base_post) * (f_z_post[cf2] - z_base_post) < 0 else 0.0)
                for ek, (cf1, cf2, _) in creases.items()
            }

        coarse_tris: List[Tuple[int, int, int, int]] = []
        face_ctris: List[List[int]] = [[] for _ in range(len(faces))]
        for fi, poly in enumerate(polys_idx):
            ect = _ear_clip_triangulate_2d(poly, v_list)
            if len(ect) != len(poly) - 2:
                return None
            for a_i, b_i, c_i in ect:
                ti = len(coarse_tris)
                coarse_tris.append((a_i, b_i, c_i, fi))
                face_ctris[fi].append(ti)

        c_edges: Dict[Tuple[int, int], float] = {}
        tri_by_edge: Dict[Tuple[int, int], List[Tuple[int, int, int, int, int]]] = defaultdict(list)
        for ti, (a_i, b_i, c_i, fi) in enumerate(coarse_tris):
            verts = (a_i, b_i, c_i)
            for k in range(3):
                u_i, v_i, w_i = verts[k], verts[(k + 1) % 3], verts[(k + 2) % 3]
                ek = (min(u_i, v_i), max(u_i, v_i))
                if ek not in c_edges:
                    pu, pv = v_list[u_i], v_list[v_i]
                    c_edges[ek] = math.hypot(pv[0] - pu[0], pv[1] - pu[1])
                tri_by_edge[ek].append((ti, u_i, v_i, w_i, fi))

        hinge_specs: List[Tuple[int, int, int, int, int, bool, Optional[Tuple[int, int]]]] = []
        for ek, inc in tri_by_edge.items():
            if len(inc) > 2:
                return None
            if len(inc) != 2:
                continue
            (_, u1, v1, w1, f1), (_, u2, v2, w2, f2) = inc
            if not (u2 == v1 and v2 == u1):
                return None
            is_cr = f1 != f2
            if is_cr:
                if ek not in creases:
                    return None
                pol = creases[ek][2]
                hinge_ek: Optional[Tuple[int, int]] = ek
            else:
                pol = 0
                hinge_ek = None
                # Brace internal ear-clipping diagonals so multi-triangle rigid faces cannot bend in half
                ck = (min(w1, w2), max(w1, w2))
                if ck not in c_edges:
                    pw1, pw2 = v_list[w1], v_list[w2]
                    c_edges[ck] = math.hypot(pw2[0] - pw1[0], pw2[1] - pw1[1])
            hinge_specs.append((u1, v1, w1, w2, pol, is_cr, hinge_ek))

        # Precompute exact barycentric coords of every fine vertex inside its face's coarse tris
        fine_bary: List[List[Tuple[int, int, int, float, float, float]]] = []
        for tid in range(num_tris):
            fi = fid[tid]
            ctris_f = face_ctris[fi]
            b_tri: List[Tuple[int, int, int, float, float, float]] = []
            for k in range(3):
                px, py = v_pre[tid][k]
                best: Optional[Tuple[int, int, int, float, float, float]] = None
                best_min = -1e9
                for ti in ctris_f:
                    a_i, b_i, c_i, _ = coarse_tris[ti]
                    ax, ay = v_list[a_i]
                    bx, by = v_list[b_i]
                    cx, cy = v_list[c_i]
                    den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
                    if abs(den) < 1e-12:
                        continue
                    wa = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / den
                    wb = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / den
                    wc = 1.0 - wa - wb
                    mv = min(wa, wb, wc)
                    if mv > best_min:
                        best_min = mv
                        best = (a_i, b_i, c_i, wa, wb, wc)
                if best is None:
                    return None
                b_tri.append(best)
            fine_bary.append(b_tri)

        base_verts = set(polys_idx[base_f])
        edge_items = list(c_edges.items())
        n_steps = 72

        def _run_continuation(
            phase_map: Dict[Tuple[int, int], float],
            fine_lo: float,
            fine_hi: float,
        ) -> Optional[List[List[List[float]]]]:
            hinges: List[Tuple[int, int, int, int, int, bool, float]] = [
                (u1, v1, w1, w2, pol, is_cr, phase_map[hinge_ek] if hinge_ek is not None else 0.0)
                for u1, v1, w1, w2, pol, is_cr, hinge_ek in hinge_specs
            ]
            pos = [[v[0], v[1], 0.0] for v in v_list]
            prev_ang = [0.0] * len(hinges)
            keyframes = [[p[:] for p in pos]]

            for step_i in range(1, n_steps + 1):
                tv = step_i / float(n_steps)
                n_iters = 35 if step_i >= n_steps - 4 else 22
                for _ in range(n_iters):
                    for hi, (u_i, v_i, w1, w2, pol, is_cr, ph) in enumerate(hinges):
                        pu, pv, pw1, pw2 = pos[u_i], pos[v_i], pos[w1], pos[w2]
                        ex, ey, ez = pv[0] - pu[0], pv[1] - pu[1], pv[2] - pu[2]
                        elen = math.sqrt(ex * ex + ey * ey + ez * ez)
                        if elen < 1e-8:
                            continue
                        ehx, ehy, ehz = ex / elen, ey / elen, ez / elen
                        p1x, p1y, p1z = pw1[0] - pu[0], pw1[1] - pu[1], pw1[2] - pu[2]
                        p2x, p2y, p2z = pw2[0] - pu[0], pw2[1] - pu[1], pw2[2] - pu[2]
                        n1x = ey * p1z - ez * p1y
                        n1y = ez * p1x - ex * p1z
                        n1z = ex * p1y - ey * p1x
                        n2x = p2y * ez - p2z * ey
                        n2y = p2z * ex - p2x * ez
                        n2z = p2x * ey - p2y * ex
                        l1 = math.sqrt(n1x * n1x + n1y * n1y + n1z * n1z)
                        l2 = math.sqrt(n2x * n2x + n2y * n2y + n2z * n2z)
                        if l1 < 1e-8 or l2 < 1e-8:
                            continue
                        u1x, u1y, u1z = n1x / l1, n1y / l1, n1z / l1
                        u2x, u2y, u2z = n2x / l2, n2y / l2, n2z / l2
                        crx = u1y * u2z - u1z * u2y
                        cry = u1z * u2x - u1x * u2z
                        crz = u1x * u2y - u1y * u2x
                        sin_a = -(crx * ehx + cry * ehy + crz * ehz)
                        cos_a = max(-1.0, min(1.0, u1x * u2x + u1y * u2y + u1z * u2z))
                        raw = math.atan2(sin_a, cos_a)
                        while raw - prev_ang[hi] > math.pi:
                            raw -= 2.0 * math.pi
                        while raw - prev_ang[hi] < -math.pi:
                            raw += 2.0 * math.pi
                        prev_ang[hi] = raw

                        if pol == 0:
                            tgt = 0.0
                        else:
                            if ph < -0.5:
                                t0, t1 = 0.0, 0.45
                            elif ph <= 0.1:
                                t0, t1 = 0.05, 0.60
                            elif ph >= 1.4:
                                t0, t1 = 0.50, 0.82
                            elif ph >= 0.9:
                                t0, t1 = 0.40, 0.88
                            else:
                                t0, t1 = 0.05, 0.88
                            uu = max(0.0, min(1.0, (tv - t0) / (t1 - t0)))
                            tgt = pol * (0.996 * math.pi) * uu * uu * (3.0 - 2.0 * uu)
                        err = tgt - raw
                        if abs(err) < 1e-6:
                            continue
                        stiff = 0.30 if is_cr else 0.72
                        c1, c2 = elen / l1, elen / l2
                        gw1x, gw1y, gw1z = c1 * u1x, c1 * u1y, c1 * u1z
                        gw2x, gw2y, gw2z = c2 * u2x, c2 * u2y, c2 * u2z
                        proj1 = (p1x * ehx + p1y * ehy + p1z * ehz) / elen
                        proj2 = (p2x * ehx + p2y * ehy + p2z * ehz) / elen
                        gvx = -proj1 * gw1x - proj2 * gw2x
                        gvy = -proj1 * gw1y - proj2 * gw2y
                        gvz = -proj1 * gw1z - proj2 * gw2z
                        gux = -(1.0 - proj1) * gw1x - (1.0 - proj2) * gw2x
                        guy = -(1.0 - proj1) * gw1y - (1.0 - proj2) * gw2y
                        guz = -(1.0 - proj1) * gw1z - (1.0 - proj2) * gw2z
                        wu = 0.0 if u_i in base_verts else 1.0
                        wv = 0.0 if v_i in base_verts else 1.0
                        ww1 = 0.0 if w1 in base_verts else 1.0
                        ww2 = 0.0 if w2 in base_verts else 1.0
                        denom = (
                            wu * (gux * gux + guy * guy + guz * guz)
                            + wv * (gvx * gvx + gvy * gvy + gvz * gvz)
                            + ww1 * (gw1x * gw1x + gw1y * gw1y + gw1z * gw1z)
                            + ww2 * (gw2x * gw2x + gw2y * gw2y + gw2z * gw2z)
                        )
                        if denom < 1e-10:
                            continue
                        d_ang = max(-0.15, min(0.15, err)) * stiff
                        lam = d_ang / denom
                        if wu:
                            pu[0] += lam * gux
                            pu[1] += lam * guy
                            pu[2] += lam * guz
                        if wv:
                            pv[0] += lam * gvx
                            pv[1] += lam * gvy
                            pv[2] += lam * gvz
                        if ww1:
                            pw1[0] += lam * gw1x
                            pw1[1] += lam * gw1y
                            pw1[2] += lam * gw1z
                        if ww2:
                            pw2[0] += lam * gw2x
                            pw2[1] += lam * gw2y
                            pw2[2] += lam * gw2z

                    for _ in range(5):
                        for (a_i, b_i), l0 in edge_items:
                            pa, pb = pos[a_i], pos[b_i]
                            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
                            dl = math.sqrt(dx * dx + dy * dy + dz * dz)
                            if dl < 1e-9:
                                continue
                            wa = 0.0 if a_i in base_verts else 1.0
                            wb = 0.0 if b_i in base_verts else 1.0
                            if wa + wb == 0.0:
                                continue
                            corr = 0.92 * ((dl - l0) / dl) / (wa + wb)
                            if wa:
                                pa[0] += dx * corr
                                pa[1] += dy * corr
                                pa[2] += dz * corr
                            if wb:
                                pb[0] -= dx * corr
                                pb[1] -= dy * corr
                                pb[2] -= dz * corr
                keyframes.append([p[:] for p in pos])

            # Convergence safety check against exact post_state XY (at s_end onset and step end)
            for kf_conv in (keyframes[65], keyframes[-1]):
                max_end_xy = 0.0
                for fi, poly in enumerate(polys_idx):
                    (a_m, b_m, c_m, d_m), (tx, ty) = f_mot[fi]
                    for vi in poly:
                        x0, y0 = v_list[vi]
                        ex = a_m * x0 + b_m * y0 + tx
                        ey = c_m * x0 + d_m * y0 + ty
                        p_end = kf_conv[vi]
                        err_xy = math.hypot(p_end[0] - ex, p_end[1] - ey)
                        if err_xy > max_end_xy:
                            max_end_xy = err_xy
                if max_end_xy > 0.25:
                    return None
            for kf in keyframes[1:]:
                for (a_i, b_i), l0 in edge_items:
                    if l0 <= 1e-6:
                        continue
                    pa, pb = kf[a_i], kf[b_i]
                    dl = math.sqrt((pb[0] - pa[0]) ** 2 + (pb[1] - pa[1]) ** 2 + (pb[2] - pa[2]) ** 2)
                    if dl < 0.87 * l0 or dl > 1.13 * l0:
                        return None
            kf_mid = keyframes[n_steps // 2]
            base_z_mid = sum(kf_mid[vi][2] for vi in polys_idx[base_f]) / len(polys_idx[base_f])
            for (f1, f2, _) in creases.values():
                if f1 == base_f or f2 == base_f:
                    other_f = f2 if f1 == base_f else f1
                    poly_o = polys_idx[other_f]
                    cz_mid = sum(kf_mid[vi][2] for vi in poly_o) / len(poly_o)
                    if f_z_post[other_f] < z_base_post and cz_mid >= base_z_mid - 0.002:
                        return None
                    if f_z_post[other_f] > z_base_post and cz_mid <= base_z_mid + 0.002:
                        return None
            # Settled post-hinge XY-overlap Z-side check across all non-base faces
            base_poly = polys_idx[base_f]
            for ki_s in (65, n_steps):
                kf_s = keyframes[ki_s]
                bz_s = sum(kf_s[vi][2] for vi in base_poly) / len(base_poly)
                bxs = [kf_s[vi][0] for vi in base_poly]
                bys = [kf_s[vi][1] for vi in base_poly]
                bx0, bx1, by0, by1 = min(bxs), max(bxs), min(bys), max(bys)
                for fi_s, poly_s in enumerate(polys_idx):
                    if fi_s == base_f or f_z_post[fi_s] == z_base_post:
                        continue
                    fxs = [kf_s[vi][0] for vi in poly_s]
                    fys = [kf_s[vi][1] for vi in poly_s]
                    if max(fxs) <= bx0 + 1e-4 or min(fxs) >= bx1 - 1e-4 or max(fys) <= by0 + 1e-4 or min(fys) >= by1 - 1e-4:
                        continue
                    cz_s = sum(kf_s[vi][2] for vi in poly_s) / len(poly_s)
                    if f_z_post[fi_s] < z_base_post and cz_s > bz_s + 0.045:
                        return None
                    if f_z_post[fi_s] > z_base_post and cz_s < bz_s - 0.045:
                        return None

            # Guard against rigid-face internal-diagonal bending & late s_end snapping distorting fine tris
            for ki in list(range(6, n_steps, 6)) + [68, 70, n_steps]:
                kf = keyframes[ki]
                for tid in range(num_tris):
                    bt = fine_bary[tid]
                    fpts = []
                    for k in range(3):
                        a_i, b_i, c_i, wa, wb, wc = bt[k]
                        pa, pb, pc = kf[a_i], kf[b_i], kf[c_i]
                        fpts.append(
                            (
                                wa * pa[0] + wb * pb[0] + wc * pc[0],
                                wa * pa[1] + wb * pb[1] + wc * pc[1],
                                wa * pa[2] + wb * pb[2] + wc * pc[2],
                            )
                        )
                    vp_tri = v_pre[tid]
                    for k in range(3):
                        kn = (k + 1) % 3
                        l0 = math.hypot(vp_tri[kn][0] - vp_tri[k][0], vp_tri[kn][1] - vp_tri[k][1])
                        if l0 <= 1e-6:
                            continue
                        dx = fpts[kn][0] - fpts[k][0]
                        dy = fpts[kn][1] - fpts[k][1]
                        dz = fpts[kn][2] - fpts[k][2]
                        dl = math.sqrt(dx * dx + dy * dy + dz * dz)
                        if dl < fine_lo * l0 or dl > fine_hi * l0:
                            return None
            for t_sample in (0.92, 0.94, 0.96, 0.98):
                ft = t_sample * n_steps
                k0 = min(n_steps, max(0, int(math.floor(ft))))
                k1 = min(n_steps, k0 + 1)
                al = ft - k0
                kf0, kf1 = keyframes[k0], keyframes[k1]
                p_blend = [
                    (
                        kf0[vi][0] * (1.0 - al) + kf1[vi][0] * al,
                        kf0[vi][1] * (1.0 - al) + kf1[vi][1] * al,
                        kf0[vi][2] * (1.0 - al) + kf1[vi][2] * al,
                    )
                    for vi in range(len(v_list))
                ]
                u_end_s = (t_sample - 0.90) / 0.10
                s_end_s = u_end_s * u_end_s * (3.0 - 2.0 * u_end_s)
                for tid in range(num_tris):
                    fi_t = fid[tid]
                    z_tgt = (f_z_post[fi_t] - z_base_post) * 0.012
                    bt = fine_bary[tid]
                    vp_tri = v_pre[tid]
                    vq_tri = v_post[tid]
                    fpts = []
                    for k in range(3):
                        a_i, b_i, c_i, wa, wb, wc = bt[k]
                        pa, pb, pc = p_blend[a_i], p_blend[b_i], p_blend[c_i]
                        bx = wa * pa[0] + wb * pb[0] + wc * pc[0]
                        by = wa * pa[1] + wb * pb[1] + wc * pc[1]
                        bz = wa * pa[2] + wb * pb[2] + wc * pc[2]
                        fpts.append(
                            (
                                bx * (1.0 - s_end_s) + vq_tri[k][0] * s_end_s,
                                by * (1.0 - s_end_s) + vq_tri[k][1] * s_end_s,
                                bz * (1.0 - s_end_s) + z_tgt * s_end_s,
                            )
                        )
                    for k in range(3):
                        kn = (k + 1) % 3
                        l0 = math.hypot(vp_tri[kn][0] - vp_tri[k][0], vp_tri[kn][1] - vp_tri[k][1])
                        if l0 <= 1e-6:
                            continue
                        dx = fpts[kn][0] - fpts[k][0]
                        dy = fpts[kn][1] - fpts[k][1]
                        dz = fpts[kn][2] - fpts[k][2]
                        dl = math.sqrt(dx * dx + dy * dy + dz * dz)
                        if dl < fine_lo * l0 or dl > fine_hi * l0:
                            return None
            return keyframes

        keyframes: Optional[List[List[List[float]]]] = None
        wrap_last = False
        if wrap_phase is not None:
            keyframes = _run_continuation(wrap_phase, 0.968, 1.032)
            if keyframes is not None:
                wrap_last = True
        if keyframes is None:
            keyframes = _run_continuation(crease_phase, 0.855, 1.149)
        if keyframes is None:
            return None

        coarse_creases = [
            (va, vb, f1, f2, "V" if pol > 0 else "M")
            for (va, vb), (f1, f2, pol) in sorted(creases.items())
        ]
        return {
            "keyframes": keyframes,
            "n_steps": n_steps,
            "fine_bary": fine_bary,
            "faces": faces,
            "fid": fid,
            "base_f": base_f,
            "f_det": f_det,
            "f_mot": f_mot,
            "f_z_post": f_z_post,
            "z_base_post": z_base_post,
            "coarse_tris": coarse_tris,
            "face_ctris": face_ctris,
            "v_list": v_list,
            "v_pre": v_pre,
            "v_post": v_post,
            "coarse_creases": coarse_creases,
            "wrap_last": wrap_last,
        }

    sol = _compute()
    _COARSE_CP_CACHE[cache_key] = sol
    _COARSE_CP_CACHE.move_to_end(cache_key)
    while len(_COARSE_CP_CACHE) > _MAX_COARSE_CP_CACHE:
        _COARSE_CP_CACHE.popitem(last=False)
    return sol


def _eval_coarse_cp_3d(
    sol: Dict[str, Any],
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    moving_set: Set[int],
    h_pre: Dict[int, int],
    h_post: Dict[int, int],
    t: float,
    sin_t: float,
    layer_step: float,
    base_hover: float,
) -> MultiCreaseSolveResult:
    """Evaluate cached coarse origami continuation solution at progress `t`."""
    num_tris = len(pre_state)
    fid: List[int] = sol["fid"]
    base_f: int = sol["base_f"]
    f_det: List[int] = sol["f_det"]
    f_mot = sol["f_mot"]
    f_z_post: List[int] = sol["f_z_post"]
    z_base_post: int = sol["z_base_post"]
    v_list: List[Vec2] = sol["v_list"]
    v_pre: List[List[Vec2]] = sol["v_pre"]
    v_post: List[List[Vec2]] = sol["v_post"]

    if sin_t < 1e-6:
        use_post = t >= 0.5
        out_tris: List[MultiCreaseTriResult] = []
        mov_pts: List[Vec3] = []
        xy_max_z: Dict[Tuple[int, int], float] = {}
        for tid in range(num_tris):
            r = h_post[tid] if use_post else h_pre[tid]
            z = base_hover + r * layer_step
            xy_src = v_post[tid] if use_post else v_pre[tid]
            pts: Tuple[Vec3, Vec3, Vec3] = (
                (xy_src[0][0], xy_src[0][1], z),
                (xy_src[1][0], xy_src[1][1], z),
                (xy_src[2][0], xy_src[2][1], z),
            )
            for px, py, pz in pts:
                kxy = (int(round(px * 8)), int(round(py * 8)))
                if kxy not in xy_max_z or pz > xy_max_z[kxy]:
                    xy_max_z[kxy] = pz
            out_tris.append(
                MultiCreaseTriResult(
                    verts_3d=pts,
                    draw_pass=1,
                    stack_rank=float(r),
                    plane_normal=(0.0, 0.0, 1.0),
                    plane_offset=z,
                    rigid_face_id=None,
                )
            )
            if tid in moving_set and fid[tid] != base_f:
                mov_pts.extend(pts)

        creases_3d: List[Tuple[Vec3, Vec3, str]] = []
        for va, vb, f1, _f2, pol in sol["coarse_creases"]:
            (ma, mb, mc, md), (tx, ty) = f_mot[f1]
            pa0, pb0 = v_list[va], v_list[vb]
            if use_post:
                ax, ay = ma * pa0[0] + mb * pa0[1] + tx, mc * pa0[0] + md * pa0[1] + ty
                bx, by = ma * pb0[0] + mb * pb0[1] + tx, mc * pb0[0] + md * pb0[1] + ty
            else:
                ax, ay = pa0
                bx, by = pb0
            za = xy_max_z.get((int(round(ax * 8)), int(round(ay * 8))), base_hover) + 0.03
            zb = xy_max_z.get((int(round(bx * 8)), int(round(by * 8))), base_hover) + 0.03
            creases_3d.append(((ax, ay, za), (bx, by, zb), pol))

        return MultiCreaseSolveResult(
            tris=out_tris,
            moving_pts=mov_pts,
            hover_lift=0.0,
            coarse_face_tris=None,
            coarse_creases_3d=creases_3d,
        )

    keyframes = sol["keyframes"]
    ns: int = sol["n_steps"]
    ft = t * ns
    k0 = min(ns, max(0, int(math.floor(ft))))
    k1 = min(ns, k0 + 1)
    al = ft - k0
    p_coarse = [
        [keyframes[k0][i][j] * (1.0 - al) + keyframes[k1][i][j] * al for j in range(3)]
        for i in range(len(keyframes[0]))
    ]

    faces = sol["faces"]
    face_ctris = sol["face_ctris"]
    coarse_tris = sol["coarse_tris"]
    f_u: List[Vec3] = []
    for fi in range(len(faces)):
        nx = ny = nz = 0.0
        for ti in face_ctris[fi]:
            a_i, b_i, c_i, _ = coarse_tris[ti]
            pa, pb, pc = p_coarse[a_i], p_coarse[b_i], p_coarse[c_i]
            cr = _v_cross(
                (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]),
                (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]),
            )
            nx += cr[0]
            ny += cr[1]
            nz += cr[2]
        un = _v_norm((nx, ny, nz))
        det_s = float(f_det[fi])
        f_u.append((det_s * un[0], det_s * un[1], det_s * un[2]))

    u_end = max(0.0, min(1.0, (t - 0.90) / 0.10))
    s_end = u_end * u_end * (3.0 - 2.0 * u_end)
    u_sep = max(0.0, min(1.0, (t - 0.45) / 0.35))
    sep_ramp = u_sep * u_sep * (3.0 - 2.0 * u_sep)
    d_sep_max = layer_step if sol.get("wrap_last") else 0.012
    d_sep = d_sep_max * sep_ramp

    f_off: List[Vec3] = []
    for fi in range(len(faces)):
        ux, uy, uz = f_u[fi]
        align = max(0.0, uz)
        dz_f = (f_z_post[fi] - z_base_post) * d_sep * align
        f_off.append((ux * dz_f, uy * dz_f, uz * dz_f))

    fine_bary = sol["fine_bary"]
    raw_verts: List[List[Vec3]] = []
    min_z = 0.0
    for tid in range(num_tris):
        fi = fid[tid]
        ox, oy, oz = f_off[fi]
        z_final = h_post[tid] * layer_step
        pts_list: List[Vec3] = []
        for k in range(3):
            a_i, b_i, c_i, wa, wb, wc = fine_bary[tid][k]
            pa, pb, pc = p_coarse[a_i], p_coarse[b_i], p_coarse[c_i]
            x = wa * pa[0] + wb * pb[0] + wc * pc[0] + ox
            y = wa * pa[1] + wb * pb[1] + wc * pc[1] + oy
            z = wa * pa[2] + wb * pb[2] + wc * pc[2] + oz
            if s_end > 0.0:
                px1, py1 = v_post[tid][k]
                x = x * (1.0 - s_end) + px1 * s_end
                y = y * (1.0 - s_end) + py1 * s_end
                z = z * (1.0 - s_end) + z_final * s_end
            if z < min_z:
                min_z = z
            pts_list.append((x, y, z))
        raw_verts.append(pts_list)

    hover_lift = max(base_hover, 0.05 - min_z)

    coarse_face_tris: List[Tuple[int, Vec3, Vec3, Vec3]] = []
    for a_i, b_i, c_i, fi in coarse_tris:
        ox, oy, oz = f_off[fi]
        (ma, mb, mc, md), (tx, ty) = f_mot[fi]
        cpts: List[Vec3] = []
        for vi in (a_i, b_i, c_i):
            pc0 = p_coarse[vi]
            x, y, z = pc0[0] + ox, pc0[1] + oy, pc0[2] + oz
            if s_end > 0.0:
                vx0, vy0 = v_list[vi]
                x = x * (1.0 - s_end) + (ma * vx0 + mb * vy0 + tx) * s_end
                y = y * (1.0 - s_end) + (mc * vx0 + md * vy0 + ty) * s_end
                z = z * (1.0 - s_end) + ((f_z_post[fi] - z_base_post) * d_sep_max) * s_end
            cpts.append((x, y, z + hover_lift))
        coarse_face_tris.append((fi, cpts[0], cpts[1], cpts[2]))

    out_tris = []
    mov_pts = []
    for tid in range(num_tris):
        fi = fid[tid]
        rv = raw_verts[tid]
        pts3: Tuple[Vec3, Vec3, Vec3] = (
            (rv[0][0], rv[0][1], rv[0][2] + hover_lift),
            (rv[1][0], rv[1][1], rv[1][2] + hover_lift),
            (rv[2][0], rv[2][1], rv[2][2] + hover_lift),
        )
        out_tris.append(
            MultiCreaseTriResult(
                verts_3d=pts3,
                draw_pass=1,
                stack_rank=float(f_z_post[fi]),
                plane_normal=None,
                plane_offset=None,
                rigid_face_id=fi,
            )
        )
        if tid in moving_set and fi != base_f:
            mov_pts.extend(pts3)

    creases_3d = []
    for va, vb, f1, f2, pol in sol["coarse_creases"]:
        ox = 0.5 * (f_off[f1][0] + f_off[f2][0])
        oy = 0.5 * (f_off[f1][1] + f_off[f2][1])
        oz = 0.5 * (f_off[f1][2] + f_off[f2][2])
        (ma, mb, mc, md), (tx, ty) = f_mot[f1]
        ends: List[Vec3] = []
        for vi in (va, vb):
            pc0 = p_coarse[vi]
            x, y, z = pc0[0] + ox, pc0[1] + oy, pc0[2] + oz
            if s_end > 0.0:
                vx0, vy0 = v_list[vi]
                x = x * (1.0 - s_end) + (ma * vx0 + mb * vy0 + tx) * s_end
                y = y * (1.0 - s_end) + (mc * vx0 + md * vy0 + ty) * s_end
                z = z * (1.0 - s_end) + (0.5 * (f_z_post[f1] + f_z_post[f2]) - z_base_post) * 0.012 * s_end
            ends.append((x, y, z + hover_lift + 0.025))
        creases_3d.append((ends[0], ends[1], pol))

    return MultiCreaseSolveResult(
        tris=out_tris,
        moving_pts=mov_pts,
        hover_lift=0.0,
        coarse_face_tris=coarse_face_tris,
        coarse_creases_3d=creases_3d,
    )


def _cp_pose_clip_tri_2d(
    ta: Tuple[Vec2, Vec2, Vec2], tb: Tuple[Vec2, Vec2, Vec2]
) -> List[Vec2]:
    """Clip 2D triangle `ta` against 2D triangle `tb` via Sutherland-Hodgman."""
    bx0, by0 = tb[0]
    bx1, by1 = tb[1]
    bx2, by2 = tb[2]
    area2 = (bx1 - bx0) * (by2 - by0) - (by1 - by0) * (bx2 - bx0)
    if abs(area2) < 1e-12:
        return []
    clip = tb if area2 > 0.0 else (tb[0], tb[2], tb[1])
    poly: List[Vec2] = [ta[0], ta[1], ta[2]]
    for k in range(3):
        ax, ay = clip[k]
        bx, by = clip[(k + 1) % 3]
        ex, ey = bx - ax, by - ay
        out: List[Vec2] = []
        if not poly:
            return []
        prev = poly[-1]
        prev_in = ex * (prev[1] - ay) - ey * (prev[0] - ax) >= -1e-9
        for cur in poly:
            cur_in = ex * (cur[1] - ay) - ey * (cur[0] - ax) >= -1e-9
            if cur_in != prev_in:
                d_prev = ex * (prev[1] - ay) - ey * (prev[0] - ax)
                d_cur = ex * (cur[1] - ay) - ey * (cur[0] - ax)
                denom = d_prev - d_cur
                if abs(denom) > 1e-15:
                    s = d_prev / denom
                    out.append((prev[0] + s * (cur[0] - prev[0]), prev[1] + s * (cur[1] - prev[1])))
            if cur_in:
                out.append(cur)
            prev, prev_in = cur, cur_in
        poly = out
    return poly


def _cp_pose_tri_z_at_xy(
    t3: Tuple[Vec3, Vec3, Vec3], px: float, py: float
) -> Optional[float]:
    """Evaluate plane Z of 3D triangle `t3` at 2D point `(px, py)`."""
    x0, y0, z0 = t3[0]
    x1, y1, z1 = t3[1]
    x2, y2, z2 = t3[2]
    d = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
    if abs(d) < 1e-12:
        return None
    u = ((px - x0) * (y2 - y0) - (py - y0) * (x2 - x0)) / d
    v = ((x1 - x0) * (py - y0) - (y1 - y0) * (px - x0)) / d
    return z0 + u * (z1 - z0) + v * (z2 - z0)


def _cp_pose_fit_tri_2d(
    v0: Tuple[Vec2, Vec2, Vec2], v1: Tuple[Vec2, Vec2, Vec2]
) -> Tuple[Any, ...]:
    """Decompose exact 2D triangle motion `v0 -> v1` into STAT / TRANS / ROT / REFL."""
    if all(abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9 for a, b in zip(v0, v1)):
        return ("STAT", v0)
    x0, y0 = v0[0]
    e1x, e1y = v0[1][0] - x0, v0[1][1] - y0
    e2x, e2y = v0[2][0] - x0, v0[2][1] - y0
    det0 = e1x * e2y - e1y * e2x
    if abs(det0) < 1e-12:
        return ("LIN", v0, v1)
    u0, w0 = v1[0]
    f1x, f1y = v1[1][0] - u0, v1[1][1] - w0
    f2x, f2y = v1[2][0] - u0, v1[2][1] - w0
    inv = 1.0 / det0
    a00 = (f1x * e2y - f2x * e1y) * inv
    a01 = (-f1x * e2x + f2x * e1x) * inv
    a10 = (f1y * e2y - f2y * e1y) * inv
    a11 = (-f1y * e2x + f2y * e1x) * inv
    bx = u0 - (a00 * x0 + a01 * y0)
    by = w0 - (a10 * x0 + a11 * y0)
    if abs(a00 - 1.0) < 1e-5 and abs(a11 - 1.0) < 1e-5 and abs(a01) < 1e-5 and abs(a10) < 1e-5:
        return ("TRANS", v0, (bx, by))
    det_a = a00 * a11 - a01 * a10
    if det_a > 0.0:
        phi = math.atan2(0.0 if abs(a10) < 1e-12 else a10, a00)
        if abs(phi + math.pi) < 1e-6:
            phi = math.pi
        m00, m01 = 1.0 - a00, -a01
        m10, m11 = -a10, 1.0 - a11
        dm = m00 * m11 - m01 * m10
        if abs(dm) < 1e-12:
            return ("LIN", v0, v1)
        cx = (m11 * bx - m01 * by) / dm
        cy = (-m10 * bx + m00 * by) / dm
        rel = ((v0[0][0] - cx, v0[0][1] - cy), (v0[1][0] - cx, v0[1][1] - cy), (v0[2][0] - cx, v0[2][1] - cy))
        return ("ROT", cx, cy, phi, rel)
    c0x, c0y = 1.0 - a00, -a10
    c1x, c1y = -a01, 1.0 - a11
    if c0x * c0x + c0y * c0y >= c1x * c1x + c1y * c1y:
        nx, ny = c0x, c0y
    else:
        nx, ny = c1x, c1y
    nm = math.hypot(nx, ny)
    if nm < 1e-12:
        return ("LIN", v0, v1)
    nx, ny = nx / nm, ny / nm
    if nx < -1e-9 or (abs(nx) <= 1e-9 and ny < 0.0):
        nx, ny = -nx, -ny
    tx, ty = -ny, nx
    d0 = 0.5 * ((x0 + u0) * nx + (y0 + w0) * ny)
    b_par = (u0 - x0) * tx + (w0 - y0) * ty
    sds = (
        v0[0][0] * nx + v0[0][1] * ny - d0,
        v0[1][0] * nx + v0[1][1] * ny - d0,
        v0[2][0] * nx + v0[2][1] * ny - d0,
    )
    pars = (
        (v0[0][0] - sds[0] * nx, v0[0][1] - sds[0] * ny),
        (v0[1][0] - sds[1] * nx, v0[1][1] - sds[1] * ny),
        (v0[2][0] - sds[2] * nx, v0[2][1] - sds[2] * ny),
    )
    sd_sign = 1.0 if (sds[0] + sds[1] + sds[2]) >= -1e-12 else -1.0
    return ("REFL", nx, ny, tx, ty, b_par, pars, sds, sd_sign)


def _cp_pose_eval_tri_xy_dpos(
    m: Tuple[Any, ...], ang: float, al: float, z_scale: float
) -> Tuple[Tuple[Vec2, Vec2, Vec2], Tuple[float, float, float]]:
    """Evaluate 2D vertices and `sin(ang)`-normalized positive Z arch `d_pos` for a triangle motion."""
    kind = m[0]
    if kind == "STAT":
        return m[1], (0.0, 0.0, 0.0)
    if kind == "ARC":
        v0, dv, hl = m[1], m[2], m[3]
        xy = (
            (v0[0][0] + al * dv[0][0], v0[0][1] + al * dv[0][1]),
            (v0[1][0] + al * dv[1][0], v0[1][1] + al * dv[1][1]),
            (v0[2][0] + al * dv[2][0], v0[2][1] + al * dv[2][1]),
        )
        return xy, hl
    if kind == "TRANS":
        v0, (bx, by) = m[1], m[2]
        xy = (
            (v0[0][0] + al * bx, v0[0][1] + al * by),
            (v0[1][0] + al * bx, v0[1][1] + al * by),
            (v0[2][0] + al * bx, v0[2][1] + al * by),
        )
        return xy, (0.0, 0.0, 0.0)
    if kind == "ROT":
        _, cx, cy, phi, rel = m
        a = phi * (ang / math.pi)
        ca, sa = math.cos(a), math.sin(a)
        xy = (
            (cx + ca * rel[0][0] - sa * rel[0][1], cy + sa * rel[0][0] + ca * rel[0][1]),
            (cx + ca * rel[1][0] - sa * rel[1][1], cy + sa * rel[1][0] + ca * rel[1][1]),
            (cx + ca * rel[2][0] - sa * rel[2][1], cy + sa * rel[2][0] + ca * rel[2][1]),
        )
        return xy, (0.0, 0.0, 0.0)
    if kind == "REFL":
        _, nx, ny, tx, ty, b_par, pars, sds, sd_sign = m
        ca = math.cos(ang)
        g = al * b_par
        xy = (
            (pars[0][0] + g * tx + sds[0] * ca * nx, pars[0][1] + g * ty + sds[0] * ca * ny),
            (pars[1][0] + g * tx + sds[1] * ca * nx, pars[1][1] + g * ty + sds[1] * ca * ny),
            (pars[2][0] + g * tx + sds[2] * ca * nx, pars[2][1] + g * ty + sds[2] * ca * ny),
        )
        c = z_scale * sd_sign
        return xy, (c * sds[0], c * sds[1], c * sds[2])
    _, v0, v1 = m
    xy = (
        (v0[0][0] + al * (v1[0][0] - v0[0][0]), v0[0][1] + al * (v1[0][1] - v0[0][1])),
        (v0[1][0] + al * (v1[1][0] - v0[1][0]), v0[1][1] + al * (v1[1][1] - v0[1][1])),
        (v0[2][0] + al * (v1[2][0] - v0[2][0]), v0[2][1] + al * (v1[2][1] - v0[2][1])),
    )
    return xy, (0.0, 0.0, 0.0)


def _cp_bridge_sh_zl(u: float) -> float:
    """Symmetric C1 bell curve on [0, 1] with quartic soft start, constant-speed rise, and smooth peak at u=0.5."""
    v = 2.0 * (u if u <= 0.5 else 1.0 - u)
    c = 800.0 / 709.0
    if v <= 0.145:
        v2 = v * v
        return c * (v2 * v2) / 0.0121945
    if v <= 0.99:
        return (c * 0.03625) + c * (v - 0.145)
    w = 1.0 - v
    return 1.0 - c * (w * w) / 0.02


def _solve_connected_sheet_xpbd(
    init_verts_2x: Sequence[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    topo_edges: Sequence[Tuple[int, int]],
    v_a: Sequence[Tuple[Vec2, Vec2, Vec2]],
    v_b: Sequence[Tuple[Vec2, Vec2, Vec2]],
    z_a: Sequence[float],
    z_b: Sequence[float],
    n_steps: int = 44,
    allow_relaxed: bool = False,
) -> Optional[Dict[str, Any]]:
    """Solve a 100%-connected (0.000 seam tear) 3D origami folding trajectory via
    reverse-unfolding XPBD (`post -> pre`, played forward) on physical sheet vertices."""
    num_tris = len(v_a)
    if num_tris == 0 or len(v_b) != num_tris or len(init_verts_2x) != num_tris:
        return None

    sv_set = sorted({sv for t in range(num_tris) for sv in init_verts_2x[t]})
    n_v = len(sv_set)
    sv_to_i = {sv: idx for idx, sv in enumerate(sv_set)}
    tri_svs: List[Tuple[int, int, int]] = [
        (sv_to_i[init_verts_2x[t][0]], sv_to_i[init_verts_2x[t][1]], sv_to_i[init_verts_2x[t][2]])
        for t in range(num_tris)
    ]

    mots: List[Tuple[int, int, int, int, int, int]] = []
    dets: List[int] = []
    sa_a: List[float] = []
    sa_b: List[float] = []
    is_stat: List[bool] = []
    stat_tris: List[int] = []
    mov_tris: List[int] = []
    for t in range(num_tris):
        v0 = v_a[t]
        v1 = v_b[t]
        dx0 = v0[1][0] - v0[0][0]
        dy0 = v0[1][1] - v0[0][1]
        ex0 = v0[2][0] - v0[0][0]
        ey0 = v0[2][1] - v0[0][1]
        det0 = dx0 * ey0 - dy0 * ex0
        dx1 = v1[1][0] - v1[0][0]
        dy1 = v1[1][1] - v1[0][1]
        ex1 = v1[2][0] - v1[0][0]
        ey1 = v1[2][1] - v1[0][1]
        det1 = dx1 * ey1 - dy1 * ex1
        if abs(det0) < 1e-12 or abs(det1) < 1e-12:
            return None
        sa_a.append(det0)
        sa_b.append(det1)
        ma = int(math.floor((dx1 * ey0 - ex1 * dy0) / det0 + 0.5))
        mb = int(math.floor((-dx1 * ex0 + ex1 * dx0) / det0 + 0.5))
        mc = int(math.floor((dy1 * ey0 - ey1 * dy0) / det0 + 0.5))
        md = int(math.floor((-dy1 * ex0 + ey1 * dx0) / det0 + 0.5))
        det_m = ma * md - mb * mc
        if det_m not in (-1, 1):
            return None
        tx = v1[0][0] - (ma * v0[0][0] + mb * v0[0][1])
        ty = v1[0][1] - (mc * v0[0][0] + md * v0[0][1])
        tx4 = int(math.floor(tx * 4.0 + 0.5))
        ty4 = int(math.floor(ty * 4.0 + 0.5))
        mots.append((ma, mb, mc, md, tx4, ty4))
        dets.append(det_m)
        st_flag = ma == 1 and mb == 0 and mc == 0 and md == 1 and tx4 == 0 and ty4 == 0
        is_stat.append(st_flag)
        if st_flag:
            stat_tris.append(t)
        else:
            mov_tris.append(t)

    if not stat_tris or not mov_tris:
        return None

    pinned_arr = [False] * n_v
    sx0 = 1e9
    sx1 = -1e9
    sy0 = 1e9
    sy1 = -1e9
    for t in stat_tris:
        a_v, b_v, c_v = tri_svs[t]
        pinned_arr[a_v] = True
        pinned_arr[b_v] = True
        pinned_arr[c_v] = True
        for px, py in v_a[t]:
            if px < sx0:
                sx0 = px
            if px > sx1:
                sx1 = px
            if py < sy0:
                sy0 = py
            if py > sy1:
                sy1 = py

    v_pre: List[Optional[Vec2]] = [None] * n_v
    v_post: List[Optional[Vec2]] = [None] * n_v
    v_z_sum = [0.0] * n_v
    v_z_cnt = [0] * n_v
    v_mov_zs: List[List[float]] = [[] for _ in range(n_v)]
    for t in range(num_tris):
        sv_t = tri_svs[t]
        va_t = v_a[t]
        vb_t = v_b[t]
        zb_t = z_b[t]
        for k in range(3):
            vi = sv_t[k]
            v_pre[vi] = va_t[k]
            v_post[vi] = vb_t[k]
            v_z_sum[vi] += zb_t
            v_z_cnt[vi] += 1
            if not is_stat[t]:
                v_mov_zs[vi].append(zb_t)
    if any(p is None for p in v_pre) or any(p is None for p in v_post):
        return None
    vp_list: List[Vec2] = [p for p in v_pre if p is not None]
    vq_list: List[Vec2] = [p for p in v_post if p is not None]

    edges_len: Dict[Tuple[int, int], float] = {}
    for t in range(num_tris):
        sv_t = tri_svs[t]
        for k in range(3):
            a_i = sv_t[k]
            b_i = sv_t[(k + 1) % 3]
            ek = (a_i, b_i) if a_i < b_i else (b_i, a_i)
            if ek not in edges_len:
                dx = vp_list[b_i][0] - vp_list[a_i][0]
                dy = vp_list[b_i][1] - vp_list[a_i][1]
                edges_len[ek] = math.sqrt(dx * dx + dy * dy)

    z_ref = sum(z_b[t] for t in stat_tris) / float(len(stat_tris))
    max_zdist = 0.0
    for t in mov_tris:
        dz = abs(z_b[t] - z_ref)
        if dz > max_zdist:
            max_zdist = dz
    if max_zdist < 1e-9:
        max_zdist = 1.0
    z_base_min = min(z_b[t] for t in stat_tris)
    z_base_max = max(z_b[t] for t in stat_tris)
    all_below_top = all(z_b[t] < z_base_max - 1e-9 for t in mov_tris)
    all_above_bot = all(z_b[t] > z_base_min + 1e-9 for t in mov_tris)
    one_sided_cap = all_below_top != all_above_bot
    clamp_pos: List[int] = []
    clamp_neg: List[int] = []
    for vi in range(n_v):
        if pinned_arr[vi]:
            continue
        mzs = v_mov_zs[vi]
        if one_sided_cap:
            if all_below_top:
                clamp_neg.append(vi)
            else:
                clamp_pos.append(vi)
        elif mzs and all(z > z_base_max + 1e-9 for z in mzs):
            clamp_pos.append(vi)
        elif mzs and all(z < z_base_min - 1e-9 for z in mzs):
            clamp_neg.append(vi)

    hinge_specs: List[Tuple[int, int, int, int, int, float, float, float, float, float, float]] = []
    for t1, t2 in topo_edges:
        in_fe_a = sa_a[t1] * sa_a[t2] < 0.0
        in_fe_b = sa_b[t1] * sa_b[t2] < 0.0
        if in_fe_a and not in_fe_b:
            return None
        if is_stat[t1] and is_stat[t2]:
            continue
        vs1 = tri_svs[t1]
        vs2 = tri_svs[t2]
        sh: List[int] = []
        w1_i = -1
        for vi in vs1:
            if vi in vs2:
                sh.append(vi)
            else:
                w1_i = vi
        w2_i = -1
        for vi in vs2:
            if vi not in vs1:
                w2_i = vi
        if len(sh) != 2 or w1_i < 0 or w2_i < 0:
            continue
        u_i, v_i = sh[0], sh[1]
        if in_fe_a:
            if mots[t1] == mots[t2] and (z_a[t2] - z_a[t1]) * (z_b[t2] - z_b[t1]) * dets[t1] > 0.0:
                ek = (w1_i, w2_i) if w1_i < w2_i else (w2_i, w1_i)
                dx = vp_list[w2_i][0] - vp_list[w1_i][0]
                dy = vp_list[w2_i][1] - vp_list[w1_i][1]
                edges_len[ek] = math.sqrt(dx * dx + dy * dy)
            continue
        eax = vp_list[v_i][0] - vp_list[u_i][0]
        eay = vp_list[v_i][1] - vp_list[u_i][1]
        if eax * (vp_list[w1_i][1] - vp_list[u_i][1]) - eay * (vp_list[w1_i][0] - vp_list[u_i][0]) < 0.0:
            u_i, v_i = v_i, u_i
        if in_fe_b:
            pol = (1 if z_b[t2] > z_b[t1] else -1) if dets[t1] == 1 else (1 if z_b[t1] > z_b[t2] else -1)
        else:
            pol = 0
        dist_n = abs(0.5 * (z_b[t1] + z_b[t2]) - z_ref) / max_zdist
        wu = 0.0 if pinned_arr[u_i] else 1.0
        wv = 0.0 if pinned_arr[v_i] else 1.0
        ww1 = 0.0 if pinned_arr[w1_i] else 1.0
        ww2 = 0.0 if pinned_arr[w2_i] else 1.0
        if wu + wv + ww1 + ww2 == 0.0:
            continue
        hinge_specs.append((u_i, v_i, w1_i, w2_i, pol, 0.30 if pol != 0 else 0.72, dist_n, wu, wv, ww1, ww2))

    active_edges: List[Tuple[int, int, float, float, float, float]] = []
    for (a_i, b_i), l0 in sorted(edges_len.items()):
        wa = 0.0 if pinned_arr[a_i] else 1.0
        wb = 0.0 if pinned_arr[b_i] else 1.0
        if wa + wb == 0.0:
            continue
        active_edges.append((a_i, b_i, l0, wa, wb, 0.94 / (wa + wb)))
    free_vs = [i for i in range(n_v) if not pinned_arr[i]]
    z_norm_scale = 0.30 / max(1e-6, max_zdist)
    pi = math.pi
    two_pi = 2.0 * pi
    max_ang = 0.992 * pi

    def _run_reverse(
        stagger: float,
        ns_run: int,
        c_mode: str,
        strain_lim: float = 0.14,
        pose_lim: float = 0.05,
        edge_iters: int = 5,
    ) -> Tuple[Optional[List[List[List[float]]]], str]:
        _sqrt = math.sqrt
        _atan2 = math.atan2
        pos: List[List[float]] = [
            [
                vq_list[i][0],
                vq_list[i][1],
                0.0 if pinned_arr[i] else ((v_z_sum[i] / float(v_z_cnt[i])) - z_ref) * z_norm_scale,
            ]
            for i in range(n_v)
        ]
        if c_mode == "global":
            for i in clamp_pos:
                if pos[i][2] < 0.0:
                    pos[i][2] = 0.0
            for i in clamp_neg:
                if pos[i][2] > 0.0:
                    pos[i][2] = 0.0
        use_cpos = clamp_pos if (c_mode in ("global", "xy") or (c_mode == "xy_maj" and len(clamp_pos) >= len(clamp_neg))) else ()
        use_cneg = clamp_neg if (c_mode in ("global", "xy") or (c_mode == "xy_maj" and len(clamp_neg) > len(clamp_pos))) else ()
        cpos_b = [pos[i] for i in use_cpos]
        cneg_b = [pos[i] for i in use_cneg]
        free_b = [(pos[i], vp_list[i][0], vp_list[i][1], vq_list[i][0], vq_list[i][1]) for i in free_vs]
        free_pos_b = [pos[i] for i in free_vs]

        hinges_b = []
        prev_ang: List[float] = []
        for u_i, v_i, w1_i, w2_i, pol, stiff, dist_n, wu, wv, ww1, ww2 in hinge_specs:
            if stagger > 0.0:
                t0_h = stagger * dist_n
                t1_h = (0.95 - stagger) + stagger * dist_n
            else:
                t0_h = 0.04
                t1_h = 0.94
            hinges_b.append((pos[u_i], pos[v_i], pos[w1_i], pos[w2_i], pol, stiff, t0_h, 1.0 / (t1_h - t0_h), wu, wv, ww1, ww2))
            prev_ang.append(pol * max_ang if pol != 0 else 0.0)

        edges_b = [(pos[a_i], pos[b_i], l0, wa, wb, scale_c) for a_i, b_i, l0, wa, wb, scale_c in active_edges]
        lo_s = 1.0 - strain_lim
        hi_s = 1.0 + strain_lim
        edges_chk = [
            (pos[a_i], pos[b_i], a_i, b_i, (lo_s * l0) * (lo_s * l0), (hi_s * l0) * (hi_s * l0))
            for a_i, b_i, l0, _, _, _ in active_edges
            if l0 > 1e-6
        ]
        kfs_rev: List[List[List[float]]] = [[p[:] for p in pos]]
        sx0_e = sx0 - 1e-6
        sx1_e = sx1 + 1e-6
        sy0_e = sy0 - 1e-6
        sy1_e = sy1 + 1e-6

        for step_i in range(1, ns_run + 1):
            tv = 1.0 - step_i / float(ns_run)
            uu_g = 0.0 if tv <= 0.0 else (1.0 if tv >= 0.94 else tv / 0.94)
            s_g = uu_g * uu_g * (3.0 - 2.0 * uu_g)
            om_sg = 1.0 - s_g
            wg = 0.025 * (om_sg * _sqrt(om_sg))
            wz = 0.08 * ((0.15 - tv) / 0.15) if tv < 0.15 else 0.0
            n_it = 24 if (step_i <= 5 or step_i >= ns_run - 5) else 15
            tgt_arr: List[float] = []
            for _, _, _, _, pol, _, t0_h, inv_span, _, _, _, _ in hinges_b:
                if pol == 0:
                    tgt_arr.append(0.0)
                else:
                    uh = (tv - t0_h) * inv_span
                    if uh <= 0.0:
                        tgt_arr.append(0.0)
                    elif uh >= 1.0:
                        tgt_arr.append(pol * max_ang)
                    else:
                        tgt_arr.append(pol * max_ang * uh * uh * (3.0 - 2.0 * uh))
            for _ in range(n_it):
                for hi, (pu, pv, pw1, pw2, pol, stiff, _, _, wu, wv, ww1, ww2) in enumerate(hinges_b):
                    ex = pv[0] - pu[0]
                    ey = pv[1] - pu[1]
                    ez = pv[2] - pu[2]
                    elen = _sqrt(ex * ex + ey * ey + ez * ez)
                    if elen < 1e-8:
                        continue
                    inv_e = 1.0 / elen
                    ehx = ex * inv_e
                    ehy = ey * inv_e
                    ehz = ez * inv_e
                    p1x = pw1[0] - pu[0]
                    p1y = pw1[1] - pu[1]
                    p1z = pw1[2] - pu[2]
                    p2x = pw2[0] - pu[0]
                    p2y = pw2[1] - pu[1]
                    p2z = pw2[2] - pu[2]
                    n1x = ey * p1z - ez * p1y
                    n1y = ez * p1x - ex * p1z
                    n1z = ex * p1y - ey * p1x
                    n2x = p2y * ez - p2z * ey
                    n2y = p2z * ex - p2x * ez
                    n2z = p2x * ey - p2y * ex
                    l1 = _sqrt(n1x * n1x + n1y * n1y + n1z * n1z)
                    l2 = _sqrt(n2x * n2x + n2y * n2y + n2z * n2z)
                    if l1 < 1e-8 or l2 < 1e-8:
                        continue
                    il1 = 1.0 / l1
                    il2 = 1.0 / l2
                    u1x = n1x * il1
                    u1y = n1y * il1
                    u1z = n1z * il1
                    u2x = n2x * il2
                    u2y = n2y * il2
                    u2z = n2z * il2
                    sin_a = -(
                        (u1y * u2z - u1z * u2y) * ehx
                        + (u1z * u2x - u1x * u2z) * ehy
                        + (u1x * u2y - u1y * u2x) * ehz
                    )
                    cos_a = u1x * u2x + u1y * u2y + u1z * u2z
                    if cos_a > 1.0:
                        cos_a = 1.0
                    elif cos_a < -1.0:
                        cos_a = -1.0
                    raw = _atan2(sin_a, cos_a)
                    pa_h = prev_ang[hi]
                    while raw - pa_h > pi:
                        raw -= two_pi
                    while raw - pa_h < -pi:
                        raw += two_pi
                    if pol != 0 and raw * pol > pi:
                        raw = pol * pi
                    prev_ang[hi] = raw
                    err = tgt_arr[hi] - raw
                    if -1e-6 < err < 1e-6:
                        continue
                    c1 = elen * il1
                    c2 = elen * il2
                    gw1x = c1 * u1x
                    gw1y = c1 * u1y
                    gw1z = c1 * u1z
                    gw2x = c2 * u2x
                    gw2y = c2 * u2y
                    gw2z = c2 * u2z
                    proj1 = (p1x * ehx + p1y * ehy + p1z * ehz) * inv_e
                    proj2 = (p2x * ehx + p2y * ehy + p2z * ehz) * inv_e
                    gvx = -proj1 * gw1x - proj2 * gw2x
                    gvy = -proj1 * gw1y - proj2 * gw2y
                    gvz = -proj1 * gw1z - proj2 * gw2z
                    om1 = 1.0 - proj1
                    om2 = 1.0 - proj2
                    gux = -om1 * gw1x - om2 * gw2x
                    guy = -om1 * gw1y - om2 * gw2y
                    guz = -om1 * gw1z - om2 * gw2z
                    denom = (
                        wu * (gux * gux + guy * guy + guz * guz)
                        + wv * (gvx * gvx + gvy * gvy + gvz * gvz)
                        + ww1 * (gw1x * gw1x + gw1y * gw1y + gw1z * gw1z)
                        + ww2 * (gw2x * gw2x + gw2y * gw2y + gw2z * gw2z)
                    )
                    if denom < 1e-10:
                        continue
                    if err > 0.15:
                        err = 0.15
                    elif err < -0.15:
                        err = -0.15
                    lam = (err * stiff) / denom
                    if wu:
                        pu[0] += lam * gux
                        pu[1] += lam * guy
                        pu[2] += lam * guz
                    if wv:
                        pv[0] += lam * gvx
                        pv[1] += lam * gvy
                        pv[2] += lam * gvz
                    if ww1:
                        pw1[0] += lam * gw1x
                        pw1[1] += lam * gw1y
                        pw1[2] += lam * gw1z
                    if ww2:
                        pw2[0] += lam * gw2x
                        pw2[1] += lam * gw2y
                        pw2[2] += lam * gw2z
                if wg > 0.0:
                    for pi_v, vpx, vpy, vqx, vqy in free_b:
                        pi_v[0] += wg * (om_sg * vpx + s_g * vqx - pi_v[0])
                        pi_v[1] += wg * (om_sg * vpy + s_g * vqy - pi_v[1])
                if wz > 0.0:
                    om_wz = 1.0 - wz
                    for pi_v in free_pos_b:
                        pi_v[2] *= om_wz
                if c_mode == "global":
                    for p_v in cpos_b:
                        if p_v[2] < 0.0:
                            p_v[2] = 0.0
                    for p_v in cneg_b:
                        if p_v[2] > 0.0:
                            p_v[2] = 0.0
                elif c_mode in ("xy", "xy_maj"):
                    for p_v in cpos_b:
                        if p_v[2] < 0.0 and sx0_e <= p_v[0] <= sx1_e and sy0_e <= p_v[1] <= sy1_e:
                            p_v[2] = 0.0
                    for p_v in cneg_b:
                        if p_v[2] > 0.0 and sx0_e <= p_v[0] <= sx1_e and sy0_e <= p_v[1] <= sy1_e:
                            p_v[2] = 0.0
                for _ in range(edge_iters):
                    for pa, pb, l0, wa, wb, scale_c in edges_b:
                        dx = pb[0] - pa[0]
                        dy = pb[1] - pa[1]
                        dz = pb[2] - pa[2]
                        if l0 < 1e-9:
                            if wa:
                                pa[0] += dx * scale_c
                                pa[1] += dy * scale_c
                                pa[2] += dz * scale_c
                            if wb:
                                pb[0] -= dx * scale_c
                                pb[1] -= dy * scale_c
                                pb[2] -= dz * scale_c
                        else:
                            dl = _sqrt(dx * dx + dy * dy + dz * dz)
                            if dl > 1e-9:
                                corr = scale_c * ((dl - l0) / dl)
                                if wa:
                                    pa[0] += dx * corr
                                    pa[1] += dy * corr
                                    pa[2] += dz * corr
                                if wb:
                                    pb[0] -= dx * corr
                                    pb[1] -= dy * corr
                                    pb[2] -= dz * corr
            prev_kf = kfs_rev[-1]
            for pa1, pb1, a_i, b_i, min_l2, max_l2 in edges_chk:
                d1x = pb1[0] - pa1[0]
                d1y = pb1[1] - pa1[1]
                d1z = pb1[2] - pa1[2]
                dl2 = d1x * d1x + d1y * d1y + d1z * d1z
                if dl2 < min_l2 or dl2 > max_l2:
                    return None, "strain"
                pa0 = prev_kf[a_i]
                pb0 = prev_kf[b_i]
                d0x = pb0[0] - pa0[0]
                d0y = pb0[1] - pa0[1]
                d0z = pb0[2] - pa0[2]
                ddx = d1x - d0x
                ddy = d1y - d0y
                ddz = d1z - d0z
                dd2 = ddx * ddx + ddy * ddy + ddz * ddz
                if dd2 > 1e-12:
                    num = -(d0x * ddx + d0y * ddy + d0z * ddz)
                    if 0.0 < num < dd2:
                        u_m = num / dd2
                        mx = d0x + u_m * ddx
                        my = d0y + u_m * ddy
                        mz = d0z + u_m * ddz
                        if mx * mx + my * my + mz * mz < min_l2:
                            return None, "strain"
            kfs_rev.append([p[:] for p in pos])

        kfs = kfs_rev[::-1]
        for i in range(n_v):
            dx = kfs[0][i][0] - vp_list[i][0]
            dy = kfs[0][i][1] - vp_list[i][1]
            if _sqrt(dx * dx + dy * dy) > pose_lim:
                return None, "pose"
        return kfs, "ok"

    attempts: List[Tuple[float, int, str]]
    if one_sided_cap:
        attempts = [
            (0.0, n_steps, "global"),
            (0.0, n_steps, "xy"),
            (0.0, 64, "xy"),
            (0.20, n_steps, "xy"),
            (0.0, n_steps, "none"),
        ]
    elif clamp_pos or clamp_neg:
        attempts = [
            (0.0, n_steps, "xy_maj"),
            (0.0, n_steps, "none"),
            (0.20, n_steps, "none"),
            (0.0, n_steps, "xy"),
        ]
    else:
        attempts = [
            (0.0, n_steps, "none"),
            (0.20, n_steps, "none"),
        ]

    kfs: Optional[List[List[List[float]]]] = None
    used_ns = n_steps
    tried: Set[Tuple[float, int, str]] = set()
    for stg_v, ns_v, cm_v in attempts:
        if (stg_v, ns_v, cm_v) in tried:
            continue
        tried.add((stg_v, ns_v, cm_v))
        kfs, reason = _run_reverse(stg_v, ns_v, cm_v)
        if kfs is not None:
            used_ns = ns_v
            break
        if reason == "strain" and ns_v < 64 and (stg_v, 64, cm_v) not in tried:
            tried.add((stg_v, 64, cm_v))
            kfs, _ = _run_reverse(stg_v, 64, cm_v)
            if kfs is not None:
                used_ns = 64
                break
    if kfs is None and allow_relaxed:
        # Tier-2 fallback: slightly wider transient strain budget + tighter edge projection
        # so complex multi-stage collapses stay 100% connected instead of shattering into
        # detached BRIDGE slabs.
        tier2: List[Tuple[float, int, str]] = []
        if clamp_pos or clamp_neg:
            tier2.append((0.0, 64, "xy_maj"))
        tier2.extend([(0.0, 64, "none"), (0.20, 64, "none"), (0.0, 88, "none")])
        for stg_v, ns_v, cm_v in tier2:
            kfs, _ = _run_reverse(stg_v, ns_v, cm_v, strain_lim=0.22, pose_lim=0.06, edge_iters=8)
            if kfs is not None:
                used_ns = ns_v
                break
    if kfs is None:
        return None
    # Post-solve stacked-layer Z-ordering relaxation on shared vertices so overlapping
    # sheets never pass through or bury upper layers during the closing half of the
    # collapse, while preserving 0.000 seam tear and negligible edge strain.
    post_stacks: Dict[Tuple[int, int], List[int]] = {}
    for t_idx in range(num_tris):
        vb = v_b[t_idx]
        sk = (
            int(math.floor((vb[0][0] + vb[1][0] + vb[2][0]) * 4.0 + 0.5)),
            int(math.floor((vb[0][1] + vb[1][1] + vb[2][1]) * 4.0 + 0.5)),
        )
        post_stacks.setdefault(sk, []).append(t_idx)
    sp_list: List[Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, ...], Tuple[int, ...], float, float]] = []
    gap_scale = 0.08 / max(1e-6, max_zdist)
    for sk in sorted(post_stacks):
        tids_s = post_stacks[sk]
        if len(tids_s) < 2:
            continue
        tids_s.sort(key=lambda ti: (z_b[ti], ti))
        for si in range(len(tids_s) - 1):
            t_lo = tids_s[si]
            t_hi = tids_s[si + 1]
            dzb = z_b[t_hi] - z_b[t_lo]
            if dzb <= 1e-9:
                continue
            v_lo = tri_svs[t_lo]
            v_hi = tri_svs[t_hi]
            hi_only = tuple(v for v in v_hi if v not in v_lo and not pinned_arr[v])
            lo_only = tuple(v for v in v_lo if v not in v_hi and not pinned_arr[v])
            if not hi_only and not lo_only:
                continue
            min_gap = max(0.002, dzb * gap_scale)
            inv_d = 3.0 / float(len(lo_only) + len(hi_only))
            sp_list.append((v_lo, v_hi, lo_only, hi_only, min_gap, inv_d))
    if sp_list:
        n_kf = len(kfs)
        for ki in range(1, n_kf):
            u_k = ki / float(max(1, n_kf - 1))
            if u_k < 0.45:
                continue
            kf = kfs[ki]
            w_k = 1.0 if u_k >= 0.70 else ((u_k - 0.45) / 0.25)
            stiff_z = 0.75 * w_k
            for _ in range(24):
                any_fix = False
                for v_lo, v_hi, lo_only, hi_only, min_gap, inv_d in sp_list:
                    l0, l1, l2 = kf[v_lo[0]], kf[v_lo[1]], kf[v_lo[2]]
                    h0, h1, h2 = kf[v_hi[0]], kf[v_hi[1]], kf[v_hi[2]]
                    dx_c = (h0[0] + h1[0] + h2[0] - l0[0] - l1[0] - l2[0]) * (1.0 / 3.0)
                    dy_c = (h0[1] + h1[1] + h2[1] - l0[1] - l1[1] - l2[1]) * (1.0 / 3.0)
                    if dx_c * dx_c + dy_c * dy_c < 0.28:
                        dz_c = (h0[2] + h1[2] + h2[2] - l0[2] - l1[2] - l2[2]) * (1.0 / 3.0)
                        if dz_c < min_gap:
                            corr = stiff_z * (min_gap - dz_c) * inv_d
                            for vh in hi_only:
                                kf[vh][2] += corr
                            for vl in lo_only:
                                kf[vl][2] -= corr
                            any_fix = True
                if not any_fix:
                    break
    return {
        "kfs": kfs,
        "tri_svs": tri_svs,
        "v_a": v_a,
        "v_b": v_b,
        "is_stat": is_stat,
        "n_steps": used_ns,
    }


def _build_cp_pose_chain_solution(
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    moving_ids: Sequence[int],
    step: FoldStep,
) -> Optional[Dict[str, Any]]:
    """Build a cached pose-chain (bridged when start and end poses are disconnected) + XY-overlap DAG plan for coupled CP collapses."""
    cp = step.compound_params or {}
    cp_tmpl = cp.get("cp_template")
    if (
        step.fold_type != "cp_collapse"
        or cp.get("use_cp_pockets")
        or cp.get("strip_waypoints")
        or cp.get("swivel_sides")
        or cp.get("is_cyclic")
        or not moving_ids
        or len(moving_ids) > 256
        # Keep CP-solver single-sheet collapses (which carry cp_template,
        # cp_name, or folded_edges) on the coarse/signed-arch solvers, while
        # allowing guide-synthesized template-less single-sheet collapses
        # (e.g. Master seed 13 Step 3) and all acyclic multi-layer CP collapses
        # (including asym_swivel_pleat and band pleats) to route through the
        # pose-chain solver instead of the legacy multi-crease fallback.
        or (
            (cp_tmpl is not None or bool(cp.get("folded_edges")) or bool(cp.get("cp_name")))
            and all(ts.z == 0 for ts in pre_state)
        )
    ):
        return None

    gw = design.grid_w
    gh = design.grid_h
    sub = max(1, design.subgrid)
    moving_tup = tuple(moving_ids)
    use_connected_xpbd = True
    cache_key = (
        gw,
        gh,
        sub,
        moving_tup,
        tuple((ts.z, ts.nz, ts.verts_2x) for ts in pre_state),
        tuple((ts.z, ts.nz, ts.verts_2x) for ts in post_state),
        tuple(step.crease_segments) if step.crease_segments else (),
        use_connected_xpbd,
    )
    if cache_key in _CP_POSE_CHAIN_CACHE:
        _CP_POSE_CHAIN_CACHE.move_to_end(cache_key)
        return _CP_POSE_CHAIN_CACHE[cache_key]

    def _compute() -> Optional[Dict[str, Any]]:
        index: Dict[Tuple[Tuple[int, int], Tuple[int, int]], int] = {}
        edges: Set[Tuple[int, int]] = set()
        opposite: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
        for i in moving_tup:
            tri = [
                index.setdefault(pair, len(index))
                for pair in zip(pre_state[i].verts_2x, post_state[i].verts_2x)
            ]
            nz_prod = pre_state[i].nz * post_state[i].nz
            for k, v in enumerate(tri):
                a_e, b_e = tri[k - 1], tri[k - 2]
                edge = (a_e, b_e) if a_e < b_e else (b_e, a_e)
                edges.add(edge)
                opposite[edge].append((v, nz_prod))
        for group in opposite.values():
            for a_v, sign in group:
                for b_v, other in group:
                    if a_v < b_v and sign == other:
                        edges.add((a_v, b_v))
        if not index:
            return None
        start_pts: List[Tuple[int, int]] = [pair[0] for pair in index]
        end_pts: List[Tuple[int, int]] = [pair[1] for pair in index]
        n_v = len(start_pts)
        edges_list = sorted(edges)
        links: List[List[int]] = [[] for _ in range(n_v)]
        for a_v, b_v in edges_list:
            links[a_v].append(b_v)
            links[b_v].append(a_v)

        def _sq(a_p: Tuple[int, int], b_p: Tuple[int, int]) -> int:
            dx_s = a_p[0] - b_p[0]
            dy_s = a_p[1] - b_p[1]
            return dx_s * dx_s + dy_s * dy_s

        known: Set[int] = {v for v in range(n_v) if start_pts[v] == end_pts[v]}
        if not known:
            return None
        todo: List[int] = [v for v in range(n_v) if v not in known]
        poses: List[List[Tuple[int, int]]] = [list(start_pts)]
        while todo:
            best_v = todo[0]
            best_cnt = -1
            for cand_v in todo:
                cnt = sum(1 for j in links[cand_v] if j in known)
                if cnt > best_cnt:
                    best_cnt = cnt
                    best_v = cand_v
            refs = [j for j in links[best_v] if j in known]
            if len(refs) < 2:
                return None
            u_ref = refs[0]
            dx_r = start_pts[best_v][0] - start_pts[u_ref][0]
            dy_r = start_pts[best_v][1] - start_pts[u_ref][1]
            offsets = sorted({
                (sx * ox, sy * oy)
                for ox, oy in ((dx_r, dy_r), (dy_r, dx_r))
                for sx in (-1, 1)
                for sy in (-1, 1)
            })
            ref_d2 = [_sq(start_pts[best_v], start_pts[j]) for j in refs]
            frontier: List[List[Tuple[int, int]]] = []
            for pose in poses:
                ux, uy = pose[u_ref]
                for ox, oy in offsets:
                    pt = (ux + ox, uy + oy)
                    ok = True
                    for r_idx, j_ref in enumerate(refs):
                        if _sq(pt, pose[j_ref]) != ref_d2[r_idx]:
                            ok = False
                            break
                    if ok:
                        cand = pose.copy()
                        cand[best_v] = pt
                        frontier.append(cand)
                        if len(frontier) > 512:
                            return None
            poses = frontier
            known.add(best_v)
            todo.remove(best_v)

        if len(poses) > 256:
            return None
        si = -1
        ei = -1
        for p_idx, pose in enumerate(poses):
            if si < 0 and pose == start_pts:
                si = p_idx
            if ei < 0 and pose == end_pts:
                ei = p_idx
        if si < 0 or ei < 0:
            return None

        def _compat_violations(pa: List[Tuple[int, int]], pb: List[Tuple[int, int]]) -> int:
            dx_d = [pa[k][0] - pb[k][0] for k in range(n_v)]
            dy_d = [pa[k][1] - pb[k][1] for k in range(n_v)]
            bad = 0
            for i_e, j_e in edges_list:
                x_e, y_e = dx_d[i_e], dy_d[i_e]
                u_e, v_e = dx_d[j_e], dy_d[j_e]
                if x_e * v_e != y_e * u_e or x_e * u_e + y_e * v_e < 0:
                    bad += 1
            return bad

        n_poses = len(poses)
        adj: List[List[int]] = [[] for _ in range(n_poses)]
        for i_p in range(n_poses):
            for j_p in range(i_p + 1, n_poses):
                if _compat_violations(poses[i_p], poses[j_p]) == 0:
                    adj[i_p].append(j_p)
                    adj[j_p].append(i_p)

        def _bfs(root: int) -> Tuple[Dict[int, int], Dict[int, int]]:
            parent: Dict[int, int] = {root: -1}
            dist: Dict[int, int] = {root: 0}
            q: deque[int] = deque([root])
            while q:
                cur = q.popleft()
                for nb in adj[cur]:
                    if nb not in parent:
                        parent[nb] = cur
                        dist[nb] = dist[cur] + 1
                        q.append(nb)
            return parent, dist

        p0, d0 = _bfs(si)
        if ei in p0:
            # Leave single half-turn collapses to the existing solver; multi-stage
            # compatible chains (e.g. asym_chevron_band) animate stage-by-stage here.
            if d0[ei] < 2:
                return None
            chain: List[int] = []
            cur = ei
            while cur != -1:
                chain.append(cur)
                cur = p0[cur]
            chain.reverse()
            is_compat: List[bool] = [True] * (len(chain) - 1)
        else:
            p1, d1 = _bfs(ei)
            best_bridge: Optional[Tuple[Tuple[int, int, int, int, int], int, int]] = None
            for a_p in sorted(p0):
                for b_p in sorted(p1):
                    vbad = _compat_violations(poses[a_p], poses[b_p])
                    chord_d2 = sum(_sq(poses[a_p][k], poses[b_p][k]) for k in range(n_v))
                    key_b = (vbad, d0[a_p] + d1[b_p], chord_d2, a_p, b_p)
                    if best_bridge is None or key_b < best_bridge[0]:
                        best_bridge = (key_b, a_p, b_p)
            if best_bridge is None:
                return None
            _, a_br, b_br = best_bridge
            path0: List[int] = []
            cur = a_br
            while cur != -1:
                path0.append(cur)
                cur = p0[cur]
            path0.reverse()
            path1: List[int] = []
            cur = b_br
            while cur != -1:
                path1.append(cur)
                cur = p1[cur]
            chain = path0 + path1
            is_compat = [True] * (len(path0) - 1) + [False] + [True] * (len(path1) - 1)

        scale = 1.0 / (2.0 * sub)
        n_tris = len(pre_state)
        moving_set = set(moving_tup)
        z_pre = [ts.z for ts in pre_state]
        z_post = [ts.z for ts in post_state]
        max_z_pre = max(z_pre)
        max_z = max(z_post)
        min_z_post = min(z_post)
        ls_mono = min(0.012, 0.12 / max(1, max_z))
        z_scale = 1.0 if use_connected_xpbd else 0.80
        stat_zs = sorted({z_post[i] for i in range(n_tris) if i not in moving_set})
        stat_ref = stat_zs[0] if stat_zs else min_z_post
        from .engine import get_topology
        topo_obj = get_topology(gw * sub, gh * sub)
        topo_edges = topo_obj.edges
        topo_edges_sorted = sorted((min(a, b), max(a, b)) for a, b in topo_edges)

        pose_tri_v: List[List[Tuple[Vec2, Vec2, Vec2]]] = []
        for pidx in chain:
            pose = poses[pidx]
            tv: List[Tuple[Vec2, Vec2, Vec2]] = []
            for i in range(n_tris):
                if i in moving_set:
                    p_a = pose[index[(pre_state[i].verts_2x[0], post_state[i].verts_2x[0])]]
                    p_b = pose[index[(pre_state[i].verts_2x[1], post_state[i].verts_2x[1])]]
                    p_c = pose[index[(pre_state[i].verts_2x[2], post_state[i].verts_2x[2])]]
                    tv.append(((p_a[0] * scale, p_a[1] * scale), (p_b[0] * scale, p_b[1] * scale), (p_c[0] * scale, p_c[1] * scale)))
                else:
                    vp = pre_state[i].verts_2x
                    tv.append(((vp[0][0] * scale, vp[0][1] * scale), (vp[1][0] * scale, vp[1][1] * scale), (vp[2][0] * scale, vp[2][1] * scale)))
            pose_tri_v.append(tv)

        pre_cells_split: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for ts in pre_state:
            pre_cells_split[ts.pos_4x].append(ts.tri_id)

        # When a pose-chain requires a non-compatible BRIDGE transition, first try
        # solving a 100%-connected (0.000 seam tear) reverse-unfolding 3D XPBD
        # origami trajectory — whole-step first, then per-bridge stage — before
        # falling back to exploded split-BRIDGE stages.
        exp_poses: List[List[Tuple[Vec2, Vec2, Vec2]]] = [pose_tri_v[0]]
        exp_compat: List[bool] = []
        exp_weights: List[float] = []
        exp_xpbd: List[Optional[Dict[str, Any]]] = []
        orig_n_stages = len(is_compat)
        xpbd_whole: Optional[Dict[str, Any]] = None
        if use_connected_xpbd:
            xpbd_whole = _solve_connected_sheet_xpbd(
                topo_obj.init_verts_2x,
                topo_edges_sorted,
                pose_tri_v[0],
                pose_tri_v[-1],
                [float(z) for z in z_pre],
                [float(z) for z in z_post],
            )
        if xpbd_whole is not None:
            exp_poses.append(pose_tri_v[-1])
            exp_compat.append(False)
            exp_weights.append(1.0)
            exp_xpbd.append(xpbd_whole)
        else:
            first_mov_orig = [orig_n_stages] * n_tris
            if use_connected_xpbd:
                for i in range(n_tris):
                    for st_k in range(orig_n_stages):
                        if any(
                            abs(p[0] - q[0]) > 1e-9 or abs(p[1] - q[1]) > 1e-9
                            for p, q in zip(pose_tri_v[st_k][i], pose_tri_v[st_k + 1][i])
                        ):
                            first_mov_orig[i] = st_k
                            break
            for st in range(orig_n_stages):
                compat = is_compat[st]
                v_a = pose_tri_v[st]
                v_b = pose_tri_v[st + 1]
                if use_connected_xpbd:
                    z_a_st = [float(z_pre[i]) if first_mov_orig[i] >= st else float(z_post[i]) for i in range(n_tris)]
                    z_b_st = [float(z_post[i]) for i in range(n_tris)]
                    xpbd_st_sol = _solve_connected_sheet_xpbd(
                        topo_obj.init_verts_2x,
                        topo_edges_sorted,
                        v_a,
                        v_b,
                        z_a_st,
                        z_b_st,
                        allow_relaxed=not compat,
                    )
                    if xpbd_st_sol is not None:
                        exp_poses.append(v_b)
                        exp_compat.append(False)
                        exp_weights.append(1.0 if compat else 2.0)
                        exp_xpbd.append(xpbd_st_sol)
                        continue
                if compat:
                    exp_poses.append(v_b)
                    exp_compat.append(True)
                    exp_weights.append(1.0)
                    exp_xpbd.append(None)
                    continue
                mov_z_set: Set[int] = set()
                refl_z_set: Set[int] = set()
                mov_tri_cnt = 0
                for i in range(n_tris):
                    if i not in moving_set:
                        continue
                    if all(abs(p[0] - q[0]) < 1e-9 and abs(p[1] - q[1]) < 1e-9 for p, q in zip(v_a[i], v_b[i])):
                        continue
                    mov_tri_cnt += 1
                    zp = z_post[i]
                    mov_z_set.add(zp)
                    va_i, vb_i = v_a[i], v_b[i]
                    sa_a = (va_i[1][0] - va_i[0][0]) * (va_i[2][1] - va_i[0][1]) - (va_i[1][1] - va_i[0][1]) * (va_i[2][0] - va_i[0][0])
                    sa_b = (vb_i[1][0] - vb_i[0][0]) * (vb_i[2][1] - vb_i[0][1]) - (vb_i[1][1] - vb_i[0][1]) * (vb_i[2][0] - vb_i[0][0])
                    if sa_a * sa_b < -1e-12:
                        refl_z_set.add(zp)
                should_split_bridge = (
                    (orig_n_stages == 1 and len(refl_z_set) >= 7 and mov_tri_cnt >= 80)
                    or (len(refl_z_set) >= 14 and mov_tri_cnt >= 120)
                )
                if not should_split_bridge:
                    exp_poses.append(v_b)
                    exp_compat.append(False)
                    exp_weights.append(1.5)
                    exp_xpbd.append(None)
                    continue
                # Keep any moving z_post layers that share an inverted pre-fold cell
                # inside the same atomic group so pre-folded plies never split early.
                uf_p: Dict[int, int] = {z: z for z in mov_z_set}

                def _uf_find(x: int) -> int:
                    while uf_p[x] != x:
                        uf_p[x] = uf_p[uf_p[x]]
                        x = uf_p[x]
                    return x

                if st == 0:
                    for tids in pre_cells_split.values():
                        m_tids = [i for i in tids if z_post[i] in mov_z_set]
                        if len(m_tids) < 2:
                            continue
                        m_tids.sort(key=lambda i: (z_pre[i], i))
                        for ka in range(len(m_tids)):
                            for kb in range(ka + 1, len(m_tids)):
                                if z_post[m_tids[ka]] > z_post[m_tids[kb]]:
                                    ra = _uf_find(z_post[m_tids[ka]])
                                    rb = _uf_find(z_post[m_tids[kb]])
                                    if ra != rb:
                                        if ra < rb:
                                            uf_p[rb] = ra
                                        else:
                                            uf_p[ra] = rb
                grp_map: Dict[int, Set[int]] = defaultdict(set)
                for z in sorted(mov_z_set):
                    grp_map[_uf_find(z)].add(z)
                groups = [grp_map[r] for r in sorted(grp_map)]
                max_sub = 4 if orig_n_stages == 1 else 3
                n_sub = min(max_sub, len(groups), max(2, (len(refl_z_set) + 3) // 3))
                if n_sub <= 1:
                    exp_poses.append(v_b)
                    exp_compat.append(False)
                    exp_weights.append(1.5)
                    exp_xpbd.append(None)
                    continue
                g_weights = [3 if any(z in refl_z_set for z in g) else 1 for g in groups]
                tot_gw = sum(g_weights)
                bands: List[Set[int]] = []
                cur_band: Set[int] = set()
                acc_gw = 0
                for g_idx, (grp, gw_i) in enumerate(zip(groups, g_weights)):
                    cur_band |= grp
                    acc_gw += gw_i
                    rem_b = n_sub - len(bands) - 1
                    rem_g = len(groups) - g_idx - 1
                    if rem_b > 0 and (acc_gw * n_sub >= tot_gw or rem_g == rem_b):
                        bands.append(cur_band)
                        cur_band = set()
                        acc_gw = 0
                if cur_band:
                    bands.append(cur_band)
                done_z: Set[int] = set()
                sub_w = 1.5 / float(len(bands))
                for b_idx, active_z in enumerate(bands):
                    done_z |= active_z
                    if b_idx == len(bands) - 1:
                        exp_poses.append(v_b)
                    else:
                        v_mid = [v_b[i] if z_post[i] in done_z else v_a[i] for i in range(n_tris)]
                        exp_poses.append(v_mid)
                    exp_compat.append(False)
                    exp_weights.append(sub_w)
                    exp_xpbd.append(None)

        pose_tri_v = exp_poses
        is_compat = exp_compat
        n_stages = len(is_compat)
        weights = exp_weights
        tot_w = sum(weights)
        t_land = 0.82
        intervals: List[Tuple[float, float]] = []
        acc = 0.0
        for w in weights:
            t0_s = t_land * (acc / tot_w)
            acc += w
            t1_s = t_land * (acc / tot_w)
            intervals.append((t0_s, t1_s))
        if use_connected_xpbd and intervals and not is_compat[-1]:
            tail_start = len(is_compat) - 1
            while tail_start > 0 and not is_compat[tail_start - 1]:
                tail_start -= 1
            t_base = intervals[tail_start][0]
            old_span = 0.82 - t_base
            t_land = 0.98
            if old_span > 1e-9:
                scale = (t_land - t_base) / old_span
                for idx_t in range(tail_start, len(intervals)):
                    a_i, b_i = intervals[idx_t]
                    intervals[idx_t] = (
                        t_base + (a_i - t_base) * scale,
                        t_land if idx_t == len(intervals) - 1 else t_base + (b_i - t_base) * scale,
                    )

        all_motions: List[List[Tuple[Any, ...]]] = []
        for st in range(n_stages):
            compat = is_compat[st]
            v_a = pose_tri_v[st]
            v_b = pose_tri_v[st + 1]
            motions: List[Tuple[Any, ...]] = []
            for i in range(n_tris):
                if i not in moving_set:
                    motions.append(("STAT", v_a[i]))
                elif compat:
                    if all(abs(p[0] - q[0]) < 1e-9 and abs(p[1] - q[1]) < 1e-9 for p, q in zip(v_a[i], v_b[i])):
                        motions.append(("STAT", v_a[i]))
                    else:
                        dv = (
                            (v_b[i][0][0] - v_a[i][0][0], v_b[i][0][1] - v_a[i][0][1]),
                            (v_b[i][1][0] - v_a[i][1][0], v_b[i][1][1] - v_a[i][1][1]),
                            (v_b[i][2][0] - v_a[i][2][0], v_b[i][2][1] - v_a[i][2][1]),
                        )
                        hl = (
                            0.5 * math.hypot(dv[0][0], dv[0][1]),
                            0.5 * math.hypot(dv[1][0], dv[1][1]),
                            0.5 * math.hypot(dv[2][0], dv[2][1]),
                        )
                        motions.append(("ARC", v_a[i], dv, hl))
                else:
                    motions.append(_cp_pose_fit_tri_2d(v_a[i], v_b[i]))
            all_motions.append(motions)

        first_mov = [n_stages] * n_tris
        for i in range(n_tris):
            for st in range(n_stages):
                if all_motions[st][i][0] != "STAT":
                    first_mov[i] = st
                    break

        pre_cells: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for ts in pre_state:
            pre_cells[ts.pos_4x].append(ts.tri_id)

        z_pose: List[List[float]] = [[0.0] * n_tris for _ in range(n_stages + 1)]
        z_pre_shift = 0.5 * (max_z - max_z_pre)
        for i in range(n_tris):
            z_pose[0][i] = (z_pre_shift + z_pre[i]) * ls_mono
            z_pose[n_stages][i] = z_post[i] * ls_mono

        post_cells: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for i in range(n_tris):
            post_cells[post_state[i].pos_4x].append(i)

        # Detect multi-ply rigid ARC flaps that flip together on their first move
        # and land packed on `anc` in post_state order at pose[st_f + 1],
        # including right before a bridge stage (bridge lead-in clears layers).
        # On the final stage (where z_pose[n_stages] is unpacked), if a flipped
        # pack straddles intervening co-traveling ARC plies in the same
        # (start, end) cell, unify all co-traveling ARC plies into one
        # reversed-z_post flipped pack so every ply flips together cleanly
        # without landing pass-throughs.
        flipped_packs: List[Tuple[int, List[int], int, float, float]] = []
        co_trans_packs: List[Tuple[int, List[int], int]] = []
        final_rev_packs: List[Tuple[int, List[int], int]] = []
        for tids in pre_cells.values():
            if len(tids) < 2:
                continue
            st_f = first_mov[tids[0]]
            if (
                st_f >= n_stages
                or any(first_mov[i] != st_f or all_motions[st_f][i][0] != "ARC" for i in tids)
            ):
                continue
            u_flip = sorted(tids, key=lambda i: (z_pre[i], i))
            if not any(z_post[u_flip[k]] > z_post[u_flip[k + 1]] for k in range(len(u_flip) - 1)):
                continue
            va_stage = pose_tri_v[st_f]
            vb_stage = pose_tri_v[st_f + 1]
            va0 = va_stage[u_flip[0]]
            vb0 = vb_stage[u_flip[0]]
            c0x = vb0[0][0] + vb0[1][0] + vb0[2][0]
            c0y = vb0[0][1] + vb0[1][1] + vb0[2][1]
            if not all(
                abs((vb_stage[i][0][0] + vb_stage[i][1][0] + vb_stage[i][2][0]) - c0x) < 1e-5
                and abs((vb_stage[i][0][1] + vb_stage[i][1][1] + vb_stage[i][2][1]) - c0y) < 1e-5
                for i in u_flip[1:]
            ):
                continue
            dv0 = all_motions[st_f][u_flip[0]][2]
            best_mag = 0.0
            ux, uy = 0.0, 0.0
            for dk in range(3):
                mag = math.hypot(dv0[dk][0], dv0[dk][1])
                if mag > best_mag:
                    best_mag = mag
                    ux, uy = dv0[dk][0] / mag, dv0[dk][1] / mag
            if best_mag <= 1e-9:
                continue
            anc = min(z_post[i] for i in u_flip)
            # Only apply arc_ply when stage st_f actually flips 2D triangle
            # orientation; flat-translating stacks keep constant z_pre ply
            # separation through st_f until a later stage flips/separates them.
            sa_a = (va0[1][0] - va0[0][0]) * (va0[2][1] - va0[0][1]) - (va0[1][1] - va0[0][1]) * (va0[2][0] - va0[0][0])
            sa_b = (vb0[1][0] - vb0[0][0]) * (vb0[2][1] - vb0[0][1]) - (vb0[1][1] - vb0[0][1]) * (vb0[2][0] - vb0[0][0])
            if sa_a * sa_b >= -1e-12:
                co_trans_packs.append((st_f, u_flip, anc))
                continue
            max_zp = max(z_post[i] for i in u_flip)
            u_flip_set = set(u_flip)
            expanded_pack: Optional[List[int]] = None
            if st_f == n_stages - 1 and st_f >= 1 and any(
                o not in u_flip_set and anc < z_post[o] < max_zp
                for o in post_cells[post_state[u_flip[0]].pos_4x]
            ):
                a0x = va0[0][0] + va0[1][0] + va0[2][0]
                a0y = va0[0][1] + va0[1][1] + va0[2][1]
                g_tids = [
                    o
                    for o in post_cells[post_state[u_flip[0]].pos_4x]
                    if all_motions[st_f][o][0] == "ARC"
                    and abs((va_stage[o][0][0] + va_stage[o][1][0] + va_stage[o][2][0]) - a0x) < 1e-5
                    and abs((va_stage[o][0][1] + va_stage[o][1][1] + va_stage[o][2][1]) - a0y) < 1e-5
                ]
                g_rev = sorted(g_tids, key=lambda i: (-z_post[i], i))
                u_pos = [g_rev.index(i) for i in u_flip if i in g_rev]
                if len(u_pos) == len(u_flip) and u_pos == sorted(u_pos):
                    expanded_pack = g_rev
            if expanded_pack is not None:
                anc_g = min(z_post[i] for i in expanded_pack)
                flipped_packs.append((st_f, expanded_pack, anc_g, ux, uy))
                final_rev_packs.append((st_f, expanded_pack, anc_g))
            else:
                flipped_packs.append((st_f, u_flip, anc, ux, uy))

        fp_eff_anc: List[int] = [anc for _, _, anc, _, _ in flipped_packs]
        for s in range(1, n_stages):
            for i in range(n_tris):
                z_pose[s][i] = z_post[i] * ls_mono
            for tids in pre_cells.values():
                # Keep unmoved stacked plies in pre-fold order right up to the
                # stage where they first move so stationary faces never swap early.
                u_s = sorted((i for i in tids if first_mov[i] >= s), key=lambda i: (z_pre[i], i))
                if (
                    len(u_s) >= 2
                    and any(z_post[u_s[k]] > z_post[u_s[k + 1]] for k in range(len(u_s) - 1))
                ):
                    min_zp = min(z_post[i] for i in u_s)
                    k_u = len(u_s)
                    for r_u, i in enumerate(u_s):
                        z_pose[s][i] = (min_zp + (r_u / float(k_u)) * 0.5) * ls_mono
            for p_idx, (st_f, u_flip, anc, _, _) in enumerate(flipped_packs):
                if s == st_f + 1:
                    eff_anc = anc
                    z_mid_prev = sum(z_pose[st_f][i] for i in u_flip) / len(u_flip)
                    u_flip_set_s = set(u_flip)
                    va_fp = pose_tri_v[st_f]
                    va_fp0 = va_fp[u_flip[0]]
                    c_fp_x = va_fp0[0][0] + va_fp0[1][0] + va_fp0[2][0]
                    c_fp_y = va_fp0[0][1] + va_fp0[1][1] + va_fp0[2][1]
                    max_zp_fp = max(z_post[i] for i in u_flip)
                    for o in range(n_tris):
                        if o in u_flip_set_s or z_pose[st_f][o] >= z_mid_prev - 1e-9:
                            continue
                        vo = va_fp[o]
                        if (
                            abs((vo[0][0] + vo[1][0] + vo[2][0]) - c_fp_x) < 1e-5
                            and abs((vo[0][1] + vo[1][1] + vo[2][1]) - c_fp_y) < 1e-5
                        ):
                            if z_post[o] > eff_anc and z_post[o] <= max_zp_fp:
                                eff_anc = z_post[o]
                    fp_eff_anc[p_idx] = eff_anc
                    k_u = len(u_flip)
                    base_off = 0.5 if eff_anc > anc else 0.0
                    span_off = 0.4 if eff_anc > anc else 0.5
                    for r_u, i in enumerate(reversed(u_flip)):
                        z_pose[s][i] = (eff_anc + base_off + (r_u / float(k_u)) * span_off) * ls_mono
            for st_f, u_trans, anc in co_trans_packs:
                if s == st_f + 1:
                    k_u = len(u_trans)
                    for r_u, i in enumerate(u_trans):
                        z_pose[s][i] = (anc + (r_u / float(k_u)) * 0.5) * ls_mono
            for st_f, g_rev, anc_g in final_rev_packs:
                if s == st_f:
                    k_g = len(g_rev)
                    for r_g, i in enumerate(g_rev):
                        z_pose[s][i] = (anc_g + (r_g / float(k_g)) * 0.5) * ls_mono

        layer_stride = 1 + len(flipped_packs) + len(co_trans_packs) + sum(len(g) for _, g, _ in final_rev_packs)
        stat_zs_scaled = [z * layer_stride for z in stat_zs]
        stat_ref_scaled = stat_ref * layer_stride

        stages: List[Tuple[bool, List[Tuple[Any, ...]], int, Dict[int, float], List[int], List[Optional[Tuple[float, float, float, float, float, float]]]]] = []
        for st in range(n_stages):
            compat = is_compat[st]
            motions = all_motions[st]
            stage_layer = [z * layer_stride for z in z_post]
            if exp_xpbd[st] is not None:
                stages.append((False, motions, 0, {}, stage_layer, [None] * n_tris))
                continue
            zp_a = z_pose[st]
            zp_b = z_pose[st + 1]
            if st + 1 < n_stages:
                for tids in pre_cells.values():
                    u_next = sorted((i for i in tids if first_mov[i] >= st + 1), key=lambda i: (z_pre[i], i))
                    if (
                        len(u_next) >= 2
                        and any(z_post[u_next[k]] > z_post[u_next[k + 1]] for k in range(len(u_next) - 1))
                    ):
                        anc = min(z_post[i] for i in u_next)
                        for i in u_next:
                            stage_layer[i] = anc * layer_stride

            arc_ply: List[Optional[Tuple[float, float, float, float, float, float]]] = [None] * n_tris
            for c_idx, (st_f, u_trans, anc) in enumerate(co_trans_packs):
                if st == st_f:
                    trans_layer = anc * layer_stride + 1 + len(flipped_packs) + c_idx
                    for i in u_trans:
                        stage_layer[i] = trans_layer

            rev_sub_off = 0
            for st_f, g_rev, anc_g in final_rev_packs:
                if st == st_f - 1:
                    base_sub = anc_g * layer_stride + 1 + len(flipped_packs) + len(co_trans_packs) + rev_sub_off
                    refl_by_start: Dict[Tuple[int, int], List[Tuple[int, int]]] = defaultdict(list)
                    va_st = pose_tri_v[st]
                    for r_g, i in enumerate(g_rev):
                        stage_layer[i] = base_sub + r_g
                        if motions[i][0] == "REFL":
                            va_i = va_st[i]
                            ck = (
                                int(round((va_i[0][0] + va_i[1][0] + va_i[2][0]) * 1000.0)),
                                int(round((va_i[0][1] + va_i[1][1] + va_i[2][1]) * 1000.0)),
                            )
                            refl_by_start[ck].append((r_g, i))
                    for grp in refl_by_start.values():
                        if len(grp) < 2:
                            continue
                        g_ids = [i for _, i in grp]
                        if any(zp_a[g_ids[k]] > zp_a[g_ids[k + 1]] for k in range(len(g_ids) - 1)):
                            m0 = motions[g_ids[0]]
                            ux_r = -m0[8] * m0[1]
                            uy_r = -m0[8] * m0[2]
                            z_mid_in = sum(zp_a[i] for i in g_ids) / len(g_ids)
                            z_mid_out = sum(zp_b[i] for i in g_ids) / len(g_ids)
                            pack_sub = base_sub + grp[0][0]
                            for i in g_ids:
                                stage_layer[i] = pack_sub
                                arc_ply[i] = (z_mid_in, z_mid_out, zp_a[i] - z_mid_in, zp_b[i] - z_mid_out, ux_r, uy_r)
                rev_sub_off += len(g_rev)

            for p_idx, (st_f, u_flip, anc, ux, uy) in enumerate(flipped_packs):
                if st == st_f:
                    z_mid_in = sum(zp_a[i] for i in u_flip) / len(u_flip)
                    z_mid_out = sum(zp_b[i] for i in u_flip) / len(u_flip)
                    # Give each flipped_pack its own sub-layer strictly between
                    # eff_anc and eff_anc + 1 so unrelated cells sharing eff_anc
                    # are still separated by the DAG rather than colliding unchecked.
                    pack_layer = fp_eff_anc[p_idx] * layer_stride + 1 + (p_idx if use_connected_xpbd else 0)
                    for i in u_flip:
                        stage_layer[i] = pack_layer
                        arc_ply[i] = (z_mid_in, z_mid_out, zp_a[i] - z_mid_in, zp_b[i] - z_mid_out, ux, uy)

            layer_tris: Dict[int, List[int]] = defaultdict(list)
            for i in range(n_tris):
                layer_tris[stage_layer[i]].append(i)
            layers_sorted = sorted(layer_tris.keys())
            if use_connected_xpbd and not compat:
                # If a single stage_layer contains REFL triangles on both sides
                # of the same reflection line, give that group a single canonical
                # rotation sign (sd_sign = 1.0) so the two halves rotate as one
                # rigid sheet instead of folding into identical 3D vertices at u=0.5.
                for zk in layers_sorted:
                    axis_groups: Dict[Tuple[int, int, int], List[int]] = defaultdict(list)
                    for i in layer_tris[zk]:
                        mi = motions[i]
                        if mi[0] != "REFL":
                            continue
                        d0_k = mi[6][0][0] * mi[1] + mi[6][0][1] * mi[2]
                        ak = (
                            int(math.floor(mi[1] * 1e4 + 0.5)),
                            int(math.floor(mi[2] * 1e4 + 0.5)),
                            int(math.floor(d0_k * 1e3 + 0.5)),
                        )
                        axis_groups[ak].append(i)
                    for g_ids in axis_groups.values():
                        has_pos = any(motions[i][8] > 0.0 for i in g_ids)
                        has_neg = any(motions[i][8] < 0.0 for i in g_ids)
                        if has_pos and has_neg:
                            for i in g_ids:
                                mi = motions[i]
                                if mi[8] != 1.0:
                                    motions[i] = (mi[0], mi[1], mi[2], mi[3], mi[4], mi[5], mi[6], mi[7], 1.0)
            thresholds = [-1, layers_sorted[-1] + 1] + list(stat_zs_scaled if (compat or not use_connected_xpbd) else layers_sorted)

            # In non-compatible bridge stages, smooth vertical layer separation
            # (sh_zl) leads on u in [0, 0.10] and settles on [0.90, 1.0] around
            # rigid-body tilt on [0.10, 0.90] so packed stacks clear cleanly and
            # dp_ratio = sh_dp / sh_zl stays <= 1.0 without end-of-stage inflation.
            sample_us = (
                (
                    0.06, 0.12, 0.18, 0.24, 0.30, 0.36, 0.42, 0.46, 0.49,
                    0.51, 0.54, 0.58, 0.64, 0.70, 0.76, 0.82, 0.88, 0.94,
                )
                if compat
                else (
                    (
                        0.06, 0.12, 0.16, 0.20, 0.24, 0.28, 0.32, 0.36, 0.38, 0.40,
                        0.42, 0.44, 0.47, 0.485, 0.493, 0.507, 0.515, 0.53, 0.56,
                        0.58, 0.60, 0.62, 0.64, 0.68, 0.72, 0.76, 0.80, 0.84, 0.88,
                        0.94,
                    )
                    if use_connected_xpbd
                    else (
                        0.12, 0.16, 0.20, 0.24, 0.28, 0.32, 0.36, 0.40, 0.44, 0.48,
                        0.51, 0.54, 0.55, 0.56, 0.57, 0.59, 0.62, 0.66, 0.70, 0.74,
                        0.78, 0.82, 0.86, 0.90, 0.94, 0.97,
                    )
                )
            )
            margin = 0.035 if compat else 0.055
            req4: Dict[Tuple[int, int], List[float]] = {}

            for u_s in sample_us:
                if compat:
                    ang = math.pi * u_s
                    sh_zl = math.sin(ang)
                    sh_dp = sh_zl
                else:
                    if use_connected_xpbd:
                        sh_zl = _cp_bridge_sh_zl(u_s)
                        um = max(0.0, min(1.0, (u_s - 0.10) / 0.80))
                    else:
                        eu_z = u_s * u_s * (3.0 - 2.0 * u_s)
                        sh_zl = math.sin(math.pi * eu_z)
                        um = max(0.0, min(1.0, (u_s - 0.12) / 0.88))
                    eum = um * um * (3.0 - 2.0 * um)
                    ang = math.pi * eum
                    sh_dp = math.sin(ang)
                cos_a = math.cos(ang)
                al = 0.5 * (1.0 - cos_a)
                sh2 = sh_dp * sh_dp
                sh_dn = sh2 * sh2
                dp_ratio = sh_dp / sh_zl if sh_zl > 1e-9 else 0.0
                sh_denom = sh_zl if sh_zl > 0.10 else 0.10
                tri_xy: List[Tuple[Vec2, Vec2, Vec2]] = []
                tri_xy_p: List[Tuple[Vec2, Vec2, Vec2]] = []
                tri_xy_m: List[Tuple[Vec2, Vec2, Vec2]] = []
                tri_dp: List[Tuple[float, float, float]] = []
                tri_bb: List[Tuple[float, float, float, float]] = []
                tri_dabs: List[float] = []
                tri_zb: List[float] = []
                for i in range(n_tris):
                    xy, dp = _cp_pose_eval_tri_xy_dpos(motions[i], ang, al, z_scale)
                    if not compat:
                        dp = (dp[0] * dp_ratio, dp[1] * dp_ratio, dp[2] * dp_ratio)
                    tri_xy.append(xy)
                    tri_dp.append(dp)
                    ap = arc_ply[i]
                    pad_x = 0.0
                    pad_y = 0.0
                    if ap is not None:
                        zmi, zmo, w0, w1, ux, uy = ap
                        tri_zb.append((1.0 - al) * zmi + al * zmo + (w0 * cos_a if cos_a >= 0.0 else -w1 * cos_a))
                        dn_p = (0.5 * (w0 - w1)) * sh_dn
                        dx_p = dn_p * ux
                        dy_p = dn_p * uy
                        tri_xy_p.append((
                            (xy[0][0] + dx_p, xy[0][1] + dy_p),
                            (xy[1][0] + dx_p, xy[1][1] + dy_p),
                            (xy[2][0] + dx_p, xy[2][1] + dy_p),
                        ))
                        tri_xy_m.append((
                            (xy[0][0] - dx_p, xy[0][1] - dy_p),
                            (xy[1][0] - dx_p, xy[1][1] - dy_p),
                            (xy[2][0] - dx_p, xy[2][1] - dy_p),
                        ))
                        pad_x = abs(dx_p)
                        pad_y = abs(dy_p)
                    else:
                        zb_i = (1.0 - al) * zp_a[i] + al * zp_b[i]
                        if use_connected_xpbd and not compat:
                            zb_i = (1.0 - sh_zl) * zb_i + sh_zl * zp_b[i]
                        tri_zb.append(zb_i)
                        tri_xy_p.append(xy)
                        tri_xy_m.append(xy)
                    x0, y0 = xy[0]
                    x1, y1 = xy[1]
                    x2, y2 = xy[2]
                    tri_bb.append((
                        (x0 if x0 < x1 and x0 < x2 else (x1 if x1 < x2 else x2)) - pad_x,
                        (x0 if x0 > x1 and x0 > x2 else (x1 if x1 > x2 else x2)) + pad_x,
                        (y0 if y0 < y1 and y0 < y2 else (y1 if y1 < y2 else y2)) - pad_y,
                        (y0 if y0 > y1 and y0 > y2 else (y1 if y1 > y2 else y2)) + pad_y,
                    ))
                    d0a, d1a, d2a = abs(dp[0]), abs(dp[1]), abs(dp[2])
                    tri_dabs.append(d0a if d0a > d1a and d0a > d2a else (d1a if d1a > d2a else d2a))

                l_bb: Dict[int, Tuple[float, float, float, float]] = {}
                l_dabs: Dict[int, float] = {}
                l_zb_min: Dict[int, float] = {}
                l_zb_max: Dict[int, float] = {}
                for zk in layers_sorted:
                    tids = layer_tris[zk]
                    lx0, lx1, ly0, ly1 = tri_bb[tids[0]]
                    ld = tri_dabs[tids[0]]
                    zb_mn = tri_zb[tids[0]]
                    zb_mx = zb_mn
                    for i in tids[1:]:
                        bx0, bx1, by0, by1 = tri_bb[i]
                        if bx0 < lx0:
                            lx0 = bx0
                        if bx1 > lx1:
                            lx1 = bx1
                        if by0 < ly0:
                            ly0 = by0
                        if by1 > ly1:
                            ly1 = by1
                        if tri_dabs[i] > ld:
                            ld = tri_dabs[i]
                        zbi = tri_zb[i]
                        if zbi < zb_mn:
                            zb_mn = zbi
                        if zbi > zb_mx:
                            zb_mx = zbi
                    l_bb[zk] = (lx0, lx1, ly0, ly1)
                    l_dabs[zk] = ld
                    l_zb_min[zk] = zb_mn
                    l_zb_max[zk] = zb_mx

                for idx_a in range(len(layers_sorted)):
                    za = layers_sorted[idx_a]
                    ax0, ax1, ay0, ay1 = l_bb[za]
                    lda = l_dabs[za]
                    zba_mx = l_zb_max[za]
                    for idx_b in range(idx_a + 1, len(layers_sorted)):
                        zb = layers_sorted[idx_b]
                        bx0, bx1, by0, by1 = l_bb[zb]
                        if ax1 <= bx0 + 1e-6 or bx1 <= ax0 + 1e-6 or ay1 <= by0 + 1e-6 or by1 <= ay0 + 1e-6:
                            continue
                        key_l = (za, zb)
                        r = req4.get(key_l)
                        if r is None:
                            r = [0.0, 0.0, 0.0, 0.0]
                        ub_l = (
                            lda
                            + l_dabs[zb]
                            + margin
                            + max(0.0, zba_mx - l_zb_min[zb]) / sh_denom
                            + (float(max_z_pre) * 0.65 if (st == 0 and u_s <= 0.06) else 0.0)
                        )
                        if ub_l <= r[0] and ub_l <= r[1] and ub_l <= r[2] and ub_l <= r[3]:
                            continue
                        for ia in layer_tris[za]:
                            tax0, tax1, tay0, tay1 = tri_bb[ia]
                            if tax1 <= bx0 + 1e-6 or bx1 <= tax0 + 1e-6 or tay1 <= by0 + 1e-6 or by1 <= tay0 + 1e-6:
                                continue
                            ta = tri_xy[ia]
                            da = tri_dp[ia]
                            ap_a = arc_ply[ia]
                            ta3 = (
                                (ta[0][0], ta[0][1], da[0]),
                                (ta[1][0], ta[1][1], da[1]),
                                (ta[2][0], ta[2][1], da[2]),
                            )
                            for ib in layer_tris[zb]:
                                tbx0, tbx1, tby0, tby1 = tri_bb[ib]
                                if tax1 <= tbx0 + 1e-6 or tbx1 <= tax0 + 1e-6 or tay1 <= tby0 + 1e-6 or tby1 <= tay0 + 1e-6:
                                    continue
                                dz_base_term = margin + max(0.0, tri_zb[ia] - tri_zb[ib]) / sh_denom
                                if st == 0 and u_s <= 0.06 and z_pre[ia] > z_pre[ib]:
                                    dz_base_term += (z_pre[ia] - z_pre[ib]) * 0.65
                                ub = tri_dabs[ia] + tri_dabs[ib] + dz_base_term
                                if ub <= r[0] and ub <= r[1] and ub <= r[2] and ub <= r[3]:
                                    continue
                                db = tri_dp[ib]
                                if ap_a is None and arc_ply[ib] is None:
                                    tb = tri_xy[ib]
                                    poly = _cp_pose_clip_tri_2d(ta, tb)
                                    if len(poly) < 3:
                                        continue
                                    area2 = 0.0
                                    for pi in range(len(poly)):
                                        px0, py0 = poly[pi]
                                        px1, py1 = poly[(pi + 1) % len(poly)]
                                        area2 += px0 * py1 - px1 * py0
                                    if abs(area2) < 2e-6:
                                        continue
                                    if r[0] < margin:
                                        r[0] = margin
                                    if r[1] < margin:
                                        r[1] = margin
                                    if r[2] < margin:
                                        r[2] = margin
                                    if r[3] < margin:
                                        r[3] = margin
                                    tb3 = (
                                        (tb[0][0], tb[0][1], db[0]),
                                        (tb[1][0], tb[1][1], db[1]),
                                        (tb[2][0], tb[2][1], db[2]),
                                    )
                                    for px, py in poly:
                                        av = _cp_pose_tri_z_at_xy(ta3, px, py)
                                        bv = _cp_pose_tri_z_at_xy(tb3, px, py)
                                        if av is not None and bv is not None:
                                            v00 = av - bv + dz_base_term
                                            v01 = av + bv + dz_base_term
                                            v10 = -av - bv + dz_base_term
                                            v11 = -av + bv + dz_base_term
                                            if v00 > r[0]:
                                                r[0] = v00
                                            if v01 > r[1]:
                                                r[1] = v01
                                            if v10 > r[2]:
                                                r[2] = v10
                                            if v11 > r[3]:
                                                r[3] = v11
                                else:
                                    for slot, sa, sb, ta_s, tb_s in (
                                        (0, 1.0, 1.0, tri_xy_p[ia], tri_xy_p[ib]),
                                        (1, 1.0, -1.0, tri_xy_p[ia], tri_xy_m[ib]),
                                        (2, -1.0, 1.0, tri_xy_m[ia], tri_xy_p[ib]),
                                        (3, -1.0, -1.0, tri_xy_m[ia], tri_xy_m[ib]),
                                    ):
                                        if ub <= r[slot]:
                                            continue
                                        poly = _cp_pose_clip_tri_2d(ta_s, tb_s)
                                        if len(poly) < 3:
                                            continue
                                        area2 = 0.0
                                        for pi in range(len(poly)):
                                            px0, py0 = poly[pi]
                                            px1, py1 = poly[(pi + 1) % len(poly)]
                                            area2 += px0 * py1 - px1 * py0
                                        if abs(area2) < 2e-6:
                                            continue
                                        if r[slot] < margin:
                                            r[slot] = margin
                                        ta3_s = (
                                            (ta_s[0][0], ta_s[0][1], da[0]),
                                            (ta_s[1][0], ta_s[1][1], da[1]),
                                            (ta_s[2][0], ta_s[2][1], da[2]),
                                        )
                                        tb3_s = (
                                            (tb_s[0][0], tb_s[0][1], db[0]),
                                            (tb_s[1][0], tb_s[1][1], db[1]),
                                            (tb_s[2][0], tb_s[2][1], db[2]),
                                        )
                                        for px, py in poly:
                                            av = _cp_pose_tri_z_at_xy(ta3_s, px, py)
                                            bv = _cp_pose_tri_z_at_xy(tb3_s, px, py)
                                            if av is not None and bv is not None:
                                                v_s = sa * av - sb * bv + dz_base_term
                                                if v_s > r[slot]:
                                                    r[slot] = v_s
                        if r[0] > 0.0 or r[1] > 0.0 or r[2] > 0.0 or r[3] > 0.0:
                            req4[key_l] = r

            if use_connected_xpbd and not compat:
                # At bridge midpoint u=0.5 (ang=pi/2), REFL faces stand edge-on
                # in vertical planes (x*nx + y*ny = d0) with zero XY area, so the
                # 2D XY clip loop skips them. Separate any two REFL faces on
                # different layers that share the same vertical plane and overlap
                # along its tangent axis.
                def _tri_dp_range_at_tau(
                    taus: Tuple[float, float, float],
                    dps: Tuple[float, float, float],
                    t_val: float,
                ) -> Tuple[float, float]:
                    z_lo = math.inf
                    z_hi = -math.inf
                    for k0, k1 in ((0, 1), (1, 2), (2, 0)):
                        t0k = taus[k0]
                        t1k = taus[k1]
                        dt = t1k - t0k
                        if abs(dt) <= 1e-12:
                            if abs(t_val - t0k) <= 1e-7:
                                for zv in (dps[k0], dps[k1]):
                                    if zv < z_lo:
                                        z_lo = zv
                                    if zv > z_hi:
                                        z_hi = zv
                        elif (t0k - 1e-7 <= t_val <= t1k + 1e-7) or (t1k - 1e-7 <= t_val <= t0k + 1e-7):
                            frac = max(0.0, min(1.0, (t_val - t0k) / dt))
                            zv = dps[k0] + frac * (dps[k1] - dps[k0])
                            if zv < z_lo:
                                z_lo = zv
                            if zv > z_hi:
                                z_hi = zv
                    return z_lo, z_hi

                refl_mid: Dict[
                    int,
                    List[Tuple[int, float, float, float, float, float, Tuple[float, float, float], Tuple[float, float, float], float]],
                ] = {}
                for zk in layers_sorted:
                    items = []
                    for i in layer_tris[zk]:
                        mi = motions[i]
                        if mi[0] != "REFL":
                            continue
                        _, nx_m, ny_m, tx_m, ty_m, b_par_m, pars_m, sds_m, sd_sign_m = mi
                        d0_m = pars_m[0][0] * nx_m + pars_m[0][1] * ny_m
                        c_m = z_scale * sd_sign_m
                        dp_m = (c_m * sds_m[0], c_m * sds_m[1], c_m * sds_m[2])
                        tau_m = (
                            (pars_m[0][0] + 0.5 * b_par_m * tx_m) * tx_m + (pars_m[0][1] + 0.5 * b_par_m * ty_m) * ty_m,
                            (pars_m[1][0] + 0.5 * b_par_m * tx_m) * tx_m + (pars_m[1][1] + 0.5 * b_par_m * ty_m) * ty_m,
                            (pars_m[2][0] + 0.5 * b_par_m * tx_m) * tx_m + (pars_m[2][1] + 0.5 * b_par_m * ty_m) * ty_m,
                        )
                        ap_m = arc_ply[i]
                        if ap_m is not None:
                            zmi_m, zmo_m, w0_m, w1_m, ux_m, uy_m = ap_m
                            zb_m = 0.5 * (zmi_m + zmo_m)
                            dn_m = 0.5 * (w0_m - w1_m)
                            d0_sh = dn_m * (ux_m * nx_m + uy_m * ny_m)
                            tau_sh = dn_m * (ux_m * tx_m + uy_m * ty_m)
                        else:
                            zb_m = zp_b[i]
                            d0_sh = 0.0
                            tau_sh = 0.0
                        items.append((i, nx_m, ny_m, d0_m, d0_sh, tau_sh, tau_m, dp_m, zb_m))
                    if items:
                        refl_mid[zk] = items

                refl_layers = [zk for zk in layers_sorted if zk in refl_mid]
                for idx_a in range(len(refl_layers)):
                    za = refl_layers[idx_a]
                    items_a = refl_mid[za]
                    for idx_b in range(idx_a + 1, len(refl_layers)):
                        zb = refl_layers[idx_b]
                        items_b = refl_mid[zb]
                        key_l = (za, zb)
                        r = req4.get(key_l)
                        if r is None:
                            r = [0.0, 0.0, 0.0, 0.0]
                        changed = False
                        for _, nxa, nya, d0a, d0sa, tsa, taua, dpa, zba in items_a:
                            for _, nxb, nyb, d0b, d0sb, tsb, taub, dpb, zbb in items_b:
                                if abs(nxa - nxb) > 1e-5 or abs(nya - nyb) > 1e-5:
                                    continue
                                dz_base_mid = margin + max(0.0, zba - zbb)
                                for slot, sa, sb in ((0, 1.0, 1.0), (1, 1.0, -1.0), (2, -1.0, 1.0), (3, -1.0, -1.0)):
                                    if abs((d0a + sa * d0sa) - (d0b + sb * d0sb)) > 1e-4:
                                        continue
                                    ta_s = (taua[0] + sa * tsa, taua[1] + sa * tsa, taua[2] + sa * tsa)
                                    tb_s = (taub[0] + sb * tsb, taub[1] + sb * tsb, taub[2] + sb * tsb)
                                    t_lo = max(min(ta_s), min(tb_s))
                                    t_hi = min(max(ta_s), max(tb_s))
                                    if t_hi - t_lo <= 1e-5:
                                        continue
                                    if r[slot] < margin:
                                        r[slot] = margin
                                        changed = True
                                    da_s = (sa * dpa[0], sa * dpa[1], sa * dpa[2])
                                    db_s = (sb * dpb[0], sb * dpb[1], sb * dpb[2])
                                    for tv in (t_lo, t_hi, ta_s[0], ta_s[1], ta_s[2], tb_s[0], tb_s[1], tb_s[2]):
                                        if tv < t_lo - 1e-7 or tv > t_hi + 1e-7:
                                            continue
                                        _, hi_a = _tri_dp_range_at_tau(ta_s, da_s, tv)
                                        lo_b, _ = _tri_dp_range_at_tau(tb_s, db_s, tv)
                                        if hi_a > -math.inf and lo_b < math.inf:
                                            req_v = hi_a - lo_b + dz_base_mid
                                            if req_v > r[slot]:
                                                r[slot] = req_v
                                                changed = True
                        if changed and (r[0] > 0.0 or r[1] > 0.0 or r[2] > 0.0 or r[3] > 0.0):
                            req4[key_l] = r

            adj_layer_counts: Dict[int, Dict[int, int]] = defaultdict(lambda: defaultdict(int))
            for ea, eb in topo_edges:
                la = stage_layer[ea]
                lb = stage_layer[eb]
                if la != lb:
                    adj_layer_counts[la][lb] += 1
                    adj_layer_counts[lb][la] += 1
            adj_layers: Dict[int, List[Tuple[int, int]]] = {
                lk: sorted(nbrs.items()) for lk, nbrs in adj_layer_counts.items()
            }
            stat_set_scaled = set(stat_zs_scaled)

            best_choice: Optional[Tuple[Tuple[int, int, int, int], int, Dict[int, float]]] = None
            for thr in thresholds:
                zl: Dict[int, float] = {}
                in_edges: Dict[int, List[Tuple[int, float]]] = {z: [] for z in layers_sorted}
                out_edges: Dict[int, List[Tuple[int, float]]] = {z: [] for z in layers_sorted}
                for idx_b, zb in enumerate(layers_sorted):
                    sb_i = 1 if zb < thr else 0
                    best_z = 0.0 if (use_connected_xpbd or idx_b == 0) else zl[layers_sorted[idx_b - 1]]
                    for idx_a in range(idx_b):
                        za = layers_sorted[idx_a]
                        r = req4.get((za, zb))
                        if r is not None:
                            sa_i = 2 if za < thr else 0
                            g = r[sa_i + sb_i]
                            if g > 0.0:
                                in_edges[zb].append((za, g))
                                out_edges[za].append((zb, g))
                                if zl[za] + g > best_z:
                                    best_z = zl[za] + g
                    zl[zb] = best_z
                for _ in range(6 if use_connected_xpbd else 0):
                    for pass_order in (reversed(layers_sorted), layers_sorted):
                        for z_cur in pass_order:
                            lo = -1e9
                            for za, g in in_edges[z_cur]:
                                cand_lo = zl[za] + g
                                if cand_lo > lo:
                                    lo = cand_lo
                            hi = 1e9
                            for zb, g in out_edges[z_cur]:
                                cand_hi = zl[zb] - g
                                if cand_hi < hi:
                                    hi = cand_hi
                            if lo > hi:
                                continue
                            wsum = 0.0
                            vsum = 0.0
                            for nb_l, wt in adj_layers.get(z_cur, ()):
                                wsum += wt
                                vsum += wt * zl[nb_l]
                            if z_cur in stat_set_scaled and stat_ref_scaled in zl:
                                wsum += 20.0
                                vsum += 20.0 * zl[stat_ref_scaled]
                            if wsum > 0.0:
                                tgt = vsum / wsum
                            elif lo > -1e8 and hi < 1e8:
                                tgt = 0.5 * (lo + hi)
                            elif lo > -1e8:
                                tgt = lo
                            elif hi < 1e8:
                                tgt = hi
                            else:
                                tgt = zl.get(stat_ref_scaled, 0.0)
                            if tgt < lo:
                                tgt = lo
                            if tgt > hi:
                                tgt = hi
                            zl[z_cur] = tgt
                shift = zl.get(stat_ref_scaled, 0.0)
                zl = {k: v - shift for k, v in zl.items()}
                stat_vals = [zl[z] for z in stat_zs_scaled if z in zl]
                stat_gap = (max(stat_vals) - min(stat_vals)) if len(stat_vals) > 1 else 0.0
                span = max(zl.values()) - min(zl.values())
                seam = 0.0
                for la, nbrs in adj_layers.items():
                    zla = zl[la]
                    for lb, _ in nbrs:
                        if lb > la:
                            d_se = abs(zla - zl[lb])
                            if d_se > seam:
                                seam = d_se
                score = (
                    int(math.floor(stat_gap * 1e4 + 0.5)),
                    int(math.floor(span * 1e4 + 0.5)),
                    int(math.floor(seam * 1e4 + 0.5)),
                    thr,
                )
                if best_choice is None or score < best_choice[0]:
                    best_choice = (score, thr, zl)
            assert best_choice is not None
            _, best_thr, best_zl = best_choice
            stages.append((compat, motions, best_thr, best_zl, stage_layer, arc_ply))

        def _build_crease_edges(underside: bool) -> List[Tuple[int, int, int, float, float, str]]:
            if not step.crease_segments:
                return []
            top_tris: Set[int] = set()
            for tids in pre_cells.values():
                best_t = (
                    min(tids, key=lambda i: (z_pre[i], i))
                    if underside
                    else max(tids, key=lambda i: (z_pre[i], i))
                )
                top_tris.add(best_t)
            pre_xy = pose_tri_v[0]
            edge_best: Dict[
                Tuple[int, int, int, int],
                Tuple[Tuple[int, int], int, int, int, float, float, str],
            ] = {}
            for (ax, ay), (bx, by), pol in step.crease_segments:
                dx = bx - ax
                dy = by - ay
                seg_len2 = dx * dx + dy * dy
                if seg_len2 < 1e-12:
                    continue
                seg_len = math.sqrt(seg_len2)
                for tid in top_tris:
                    v = pre_xy[tid]
                    for k0, k1 in ((0, 1), (1, 2), (2, 0)):
                        x0, y0 = v[k0]
                        x1, y1 = v[k1]
                        if (
                            abs((x0 - ax) * dy - (y0 - ay) * dx) > 1e-4 * seg_len
                            or abs((x1 - ax) * dy - (y1 - ay) * dx) > 1e-4 * seg_len
                        ):
                            continue
                        ex = x1 - x0
                        ey = y1 - y0
                        elen2 = ex * ex + ey * ey
                        if elen2 < 1e-12:
                            continue
                        sa = ((ax - x0) * ex + (ay - y0) * ey) / elen2
                        sb = ((bx - x0) * ex + (by - y0) * ey) / elen2
                        s_lo = max(0.0, min(sa, sb))
                        s_hi = min(1.0, max(sa, sb))
                        if s_hi - s_lo <= 1e-4:
                            continue
                        if s_lo < 1e-6:
                            s_lo = 0.0
                        if s_hi > 1.0 - 1e-6:
                            s_hi = 1.0
                        cx0 = x0 + s_lo * ex
                        cy0 = y0 + s_lo * ey
                        cx1 = x0 + s_hi * ex
                        cy1 = y0 + s_hi * ey
                        p0k = (int(round(cx0 * 1000.0)), int(round(cy0 * 1000.0)))
                        p1k = (int(round(cx1 * 1000.0)), int(round(cy1 * 1000.0)))
                        ek = (
                            (p0k[0], p0k[1], p1k[0], p1k[1])
                            if p0k <= p1k
                            else (p1k[0], p1k[1], p0k[0], p0k[1])
                        )
                        pri = (-z_post[tid], tid) if underside else (z_post[tid], tid)
                        cur = edge_best.get(ek)
                        if cur is None or pri > cur[0]:
                            edge_best[ek] = (pri, tid, k0, k1, s_lo, s_hi, pol)
            return [
                (tid, k0, k1, s_lo, s_hi, pol)
                for _, (_, tid, k0, k1, s_lo, s_hi, pol) in sorted(edge_best.items())
            ]

        return {
            "stages": stages,
            "xpbd_stages": exp_xpbd,
            "intervals": intervals,
            "t_land": t_land,
            "z_pre": z_pre,
            "z_post": z_post,
            "z_pose": z_pose,
            "max_z_pre": max_z_pre,
            "min_z_pre": min(z_pre),
            "max_z": max_z,
            "min_z_post": min_z_post,
            "ls_mono": ls_mono,
            "z_scale": z_scale,
            "post_xy": pose_tri_v[-1],
            "gw": float(gw),
            "crease_edges_front": _build_crease_edges(False),
            "crease_edges_back": _build_crease_edges(True),
        }

    sol = _compute()
    _CP_POSE_CHAIN_CACHE[cache_key] = sol
    _CP_POSE_CHAIN_CACHE.move_to_end(cache_key)
    while len(_CP_POSE_CHAIN_CACHE) > _MAX_CP_POSE_CHAIN_CACHE:
        _CP_POSE_CHAIN_CACHE.popitem(last=False)
    return sol


def _eval_cp_pose_chain_3d(
    sol: Dict[str, Any],
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    moving_set: Set[int],
    h_pre: Dict[int, int],
    h_post: Dict[int, int],
    gx_fn: Callable[[int], float],
    gy_fn: Callable[[int], float],
    underside_view: bool,
    t: float,
    sin_t: float,
    layer_step: float,
    base_hover: float,
) -> MultiCreaseSolveResult:
    """Evaluate cached pose-chain CP collapse solution (bridged when disconnected) at progress `t`."""
    num_tris = len(pre_state)

    def _eval_creases(
        tris_out: Sequence[MultiCreaseTriResult],
    ) -> Optional[List[Tuple[Vec3, Vec3, str]]]:
        # Map every crease directly onto its owning triangle's 3D edge so
        # separated layers never bridge across empty air with floating chords.
        edges: List[Tuple[int, int, int, float, float, str]] = sol[
            "crease_edges_back" if underside_view else "crease_edges_front"
        ]
        if not edges:
            return None
        creases: List[Tuple[Vec3, Vec3, str]] = []
        for tid, k0, k1, s_lo, s_hi, pol in edges:
            pts3 = tris_out[tid].verts_3d
            a3, b3 = pts3[k0], pts3[k1]
            dx3, dy3, dz3 = b3[0] - a3[0], b3[1] - a3[1], b3[2] - a3[2]
            pol_v = ("V" if pol == "M" else ("M" if pol == "V" else pol)) if underside_view else pol
            creases.append((
                (a3[0] + s_lo * dx3, a3[1] + s_lo * dy3, a3[2] + s_lo * dz3 + 0.025),
                (a3[0] + s_hi * dx3, a3[1] + s_hi * dy3, a3[2] + s_hi * dz3 + 0.025),
                pol_v,
            ))
        return creases

    if sin_t < 1e-6:
        use_post = t >= 0.5
        out_tris: List[MultiCreaseTriResult] = []
        mov_pts: List[Vec3] = []
        for ts_pre in pre_state:
            tid = ts_pre.tri_id
            ts = post_state[tid] if use_post else ts_pre
            r = h_post[tid] if use_post else h_pre[tid]
            z = base_hover + r * layer_step
            pts_list = [(gx_fn(vx), gy_fn(vy), z) for vx, vy in ts.verts_2x]
            pts3: Tuple[Vec3, Vec3, Vec3] = (pts_list[0], pts_list[1], pts_list[2])
            out_tris.append(
                MultiCreaseTriResult(
                    verts_3d=pts3,
                    draw_pass=1,
                    stack_rank=float(r),
                    plane_normal=(0.0, 0.0, 1.0),
                    plane_offset=z,
                )
            )
            if tid in moving_set:
                mov_pts.extend(pts3)
        return MultiCreaseSolveResult(
            tris=out_tris,
            moving_pts=mov_pts,
            hover_lift=0.0,
            coarse_creases_3d=_eval_creases(out_tris),
        )

    gw: float = sol["gw"]
    z_pre: List[int] = sol["z_pre"]
    z_post: List[int] = sol["z_post"]
    max_z_pre: int = sol["max_z_pre"]
    min_z_pre: int = sol["min_z_pre"]
    max_z: int = sol["max_z"]
    min_z_post: int = sol["min_z_post"]
    ls_mono: float = sol["ls_mono"]
    z_scale: float = sol["z_scale"]
    t_land: float = sol["t_land"]

    out_tris = []
    mov_pts = []
    if t >= t_land:
        w = _smooth_ramp(t, t_land, min(1.0, t_land + 0.05))
        post_xy: List[Tuple[Vec2, Vec2, Vec2]] = sol["post_xy"]
        for tid in range(num_tris):
            zv_mono = (max_z - z_post[tid]) * ls_mono if underside_view else (z_post[tid] - min_z_post) * ls_mono
            zv_end = h_post[tid] * layer_step
            z = base_hover + (1.0 - w) * zv_mono + w * zv_end
            xy = post_xy[tid]
            pts3 = (
                ((gw - xy[0][0]) if underside_view else xy[0][0], xy[0][1], z),
                ((gw - xy[1][0]) if underside_view else xy[1][0], xy[1][1], z),
                ((gw - xy[2][0]) if underside_view else xy[2][0], xy[2][1], z),
            )
            out_tris.append(
                MultiCreaseTriResult(
                    verts_3d=pts3,
                    draw_pass=1,
                    stack_rank=float(h_post[tid]),
                    plane_normal=(0.0, 0.0, 1.0),
                    plane_offset=z,
                )
            )
            if tid in moving_set:
                mov_pts.extend(pts3)
        return MultiCreaseSolveResult(
            tris=out_tris,
            moving_pts=mov_pts,
            hover_lift=0.0,
            coarse_creases_3d=_eval_creases(out_tris),
        )

    intervals: List[Tuple[float, float]] = sol["intervals"]
    st = len(intervals) - 1
    for idx, (t0_s, t1_s) in enumerate(intervals):
        if t <= t1_s:
            st = idx
            break
    t0_s, t1_s = intervals[st]
    u = max(0.0, min(1.0, (t - t0_s) / (t1_s - t0_s)))
    compat, motions, thr, zl, stage_layer, arc_ply = sol["stages"][st]
    xpbd_stages: Optional[List[Optional[Dict[str, Any]]]] = sol.get("xpbd_stages")
    xpbd_st = xpbd_stages[st] if xpbd_stages is not None else None
    zp_a: List[float] = sol["z_pose"][st]
    zp_b: List[float] = sol["z_pose"][st + 1]

    raw_verts: List[Tuple[Vec3, Vec3, Vec3]] = []
    z_base_views: List[float] = []
    min_z = math.inf
    max_z_mono = max_z * ls_mono
    sh_dp = 1.0
    xpbd_is_stat: Optional[List[bool]] = None
    xpbd_flat_ends = False
    if xpbd_st is not None:
        kfs_x: List[List[List[float]]] = xpbd_st["kfs"]
        tri_svs_x: List[Tuple[int, int, int]] = xpbd_st["tri_svs"]
        va_x: Sequence[Tuple[Vec2, Vec2, Vec2]] = xpbd_st["v_a"]
        vb_x: Sequence[Tuple[Vec2, Vec2, Vec2]] = xpbd_st["v_b"]
        xpbd_is_stat = xpbd_st["is_stat"]
        ns_x: int = xpbd_st["n_steps"]
        ft = u * ns_x
        k0 = min(ns_x, max(0, int(math.floor(ft))))
        k1 = min(ns_x, k0 + 1)
        frac = ft - k0
        kf0 = kfs_x[k0]
        kf1 = kfs_x[k1]
        om_f = 1.0 - frac
        p_v = [
            (
                kf0[i][0] * om_f + kf1[i][0] * frac,
                kf0[i][1] * om_f + kf1[i][1] * frac,
                kf0[i][2] * om_f + kf1[i][2] * frac,
            )
            for i in range(len(kf0))
        ]
        w_a = 1.0 - _smooth_ramp(u, 0.04, 0.12)
        w_b = _smooth_ramp(u, 0.92, 1.0)
        z_deflate = 1.0 - _smooth_ramp(u, 0.78, 0.98)
        xpbd_flat_ends = w_a >= 0.999999 or w_b >= 0.999999
        u_z = u * u * (3.0 - 2.0 * u)
        sh_z = math.sin(math.pi * u)
        for tid in range(num_tris):
            zb_lin = (1.0 - u_z) * zp_a[tid] + u_z * zp_b[tid]
            if not xpbd_is_stat[tid] and sh_z > 1e-6:
                zb_lin += ((z_post[tid] - 0.5 * max_z) * 0.12) * ls_mono * sh_z
            sv_t = tri_svs_x[tid]
            va_t = va_x[tid]
            vb_t = vb_x[tid]
            c_pts: List[Vec3] = []
            for k in range(3):
                pv = p_v[sv_t[k]]
                x = pv[0]
                y = pv[1]
                z = pv[2] * z_deflate + zb_lin
                if w_a > 0.0:
                    x = x * (1.0 - w_a) + va_t[k][0] * w_a
                    y = y * (1.0 - w_a) + va_t[k][1] * w_a
                    z = z * (1.0 - w_a) + zp_a[tid] * w_a
                if w_b > 0.0:
                    x = x * (1.0 - w_b) + vb_t[k][0] * w_b
                    y = y * (1.0 - w_b) + vb_t[k][1] * w_b
                    z = z * (1.0 - w_b) + zp_b[tid] * w_b
                if underside_view:
                    x = gw - x
                    z = max_z_mono - z
                if z < min_z:
                    min_z = z
                c_pts.append((x, y, z))
            z_base_views.append((max_z_mono - zb_lin) if underside_view else zb_lin)
            raw_verts.append((c_pts[0], c_pts[1], c_pts[2]))
    else:
        if compat:
            eu = u * u * (3.0 - 2.0 * u)
            ang = math.pi * eu
            sh_zl = math.sin(ang)
            sh_dp = sh_zl
        else:
            if z_scale > 0.9:
                sh_zl = _cp_bridge_sh_zl(u)
                um = max(0.0, min(1.0, (u - 0.10) / 0.80))
            else:
                eu_z = u * u * (3.0 - 2.0 * u)
                sh_zl = math.sin(math.pi * eu_z)
                um = max(0.0, min(1.0, (u - 0.12) / 0.88))
            eu = um * um * (3.0 - 2.0 * um)
            ang = math.pi * eu
            sh_dp = math.sin(ang)
        cos_a = math.cos(ang)
        al = 0.5 * (1.0 - cos_a)
        sh2 = sh_dp * sh_dp
        sh_dn = sh2 * sh2

        for tid in range(num_tris):
            zp = stage_layer[tid]
            s_t = -1.0 if zp < thr else 1.0
            xy, dp = _cp_pose_eval_tri_xy_dpos(motions[tid], ang, al, z_scale)
            ap = arc_ply[tid]
            if ap is not None:
                zmi, zmo, w0, w1, ux, uy = ap
                dz_ply = (w0 * cos_a) if cos_a >= 0.0 else (-w1 * cos_a)
                z_base_c = (1.0 - al) * zmi + al * zmo + dz_ply + sh_zl * zl[zp]
                dn = s_t * (0.5 * (w0 - w1)) * sh_dn
                xy = (
                    (xy[0][0] + dn * ux, xy[0][1] + dn * uy),
                    (xy[1][0] + dn * ux, xy[1][1] + dn * uy),
                    (xy[2][0] + dn * ux, xy[2][1] + dn * uy),
                )
            else:
                zb_lin = (1.0 - al) * zp_a[tid] + al * zp_b[tid]
                if z_scale > 0.9 and not compat:
                    zb_lin = (1.0 - sh_zl) * zb_lin + sh_zl * zp_b[tid]
                z_base_c = zb_lin + sh_zl * zl[zp]
            c0 = z_base_c + sh_dp * s_t * dp[0]
            c1 = z_base_c + sh_dp * s_t * dp[1]
            c2 = z_base_c + sh_dp * s_t * dp[2]
            if underside_view:
                z_base_v = max_z_mono - z_base_c
                z0, z1, z2 = max_z_mono - c0, max_z_mono - c1, max_z_mono - c2
                pts3 = (
                    (gw - xy[0][0], xy[0][1], z0),
                    (gw - xy[1][0], xy[1][1], z1),
                    (gw - xy[2][0], xy[2][1], z2),
                )
            else:
                z_base_v = z_base_c
                z0, z1, z2 = c0, c1, c2
                pts3 = (
                    (xy[0][0], xy[0][1], z0),
                    (xy[1][0], xy[1][1], z1),
                    (xy[2][0], xy[2][1], z2),
                )
            if z0 < min_z:
                min_z = z0
            if z1 < min_z:
                min_z = z1
            if z2 < min_z:
                min_z = z2
            z_base_views.append(z_base_v)
            raw_verts.append(pts3)

    if not math.isfinite(min_z):
        min_z = 0.0
    w_start = _smooth_ramp(t, 0.0, min(0.05, intervals[0][1]))
    inv_ls = 1.0 / max(ls_mono, 1e-6)
    deltas: List[float] = []
    min_adj = 0.0
    for tid in range(num_tris):
        z0_canon = ((max_z_pre - z_pre[tid]) if underside_view else (z_pre[tid] - min_z_pre)) * ls_mono
        delta = (1.0 - w_start) * (h_pre[tid] * layer_step - z0_canon)
        deltas.append(delta)
        rv = raw_verts[tid]
        for k in range(3):
            zv = (rv[k][2] - min_z) + delta
            if zv < min_adj:
                min_adj = zv
    z_lift = base_hover - min_adj
    for tid in range(num_tris):
        rv = raw_verts[tid]
        delta = deltas[tid]
        pts3 = (
            (rv[0][0], rv[0][1], z_lift + (rv[0][2] - min_z) + delta),
            (rv[1][0], rv[1][1], z_lift + (rv[1][2] - min_z) + delta),
            (rv[2][0], rv[2][1], z_lift + (rv[2][2] - min_z) + delta),
        )
        if xpbd_is_stat is not None:
            is_flat_tri = xpbd_flat_ends or xpbd_is_stat[tid]
        else:
            is_flat_tri = sh_dp < 1e-6 or motions[tid][0] in ("STAT", "TRANS", "ROT")
        z_rank = (z_base_views[tid] - min_z) + delta - min_adj
        out_tris.append(
            MultiCreaseTriResult(
                verts_3d=pts3,
                draw_pass=1,
                stack_rank=z_rank * inv_ls,
                plane_normal=(0.0, 0.0, 1.0) if is_flat_tri else None,
                plane_offset=pts3[0][2] if is_flat_tri else None,
            )
        )
        if tid in moving_set:
            mov_pts.extend(pts3)
    return MultiCreaseSolveResult(
        tris=out_tris,
        moving_pts=mov_pts,
        hover_lift=0.0,
        coarse_creases_3d=_eval_creases(out_tris),
    )


_MCVKey = Tuple[int, int, int]


class _MCPanel(NamedTuple):
    a: _MCVKey
    b: _MCVKey
    c: _MCVKey
    d: _MCVKey
    h: _MCVKey
    free: List[Tuple[_MCVKey, float]]


_RigidFace = List[Tuple[Tuple[_MCVKey, ...], float, float]]


class _PanelMotion(NamedTuple):
    nodes: List[_MCVKey]
    rest: List[Vec2]
    modes: List[List[float]]
    frames: List[Tuple[List[float], List[float]]]


def _panel_motion(
    panels: Sequence[_MCPanel],
    faces: Sequence[_RigidFace],
    pinned: Set[_MCVKey],
    v_tris: Mapping[_MCVKey, Sequence[Tuple[int, int]]],
    v_pre_all: Sequence[Sequence[Vec2]],
    post_state: Sequence[TriangleState],
) -> Optional[_PanelMotion]:
    """Condense shared midpoint constraints into independent sheet displacements."""
    nodes = sorted(set(v_tris) - pinned)
    if not nodes or not faces:
        return None
    pivots = {}
    # Repeated layers tracing the same chord share a motion before layer offsets.
    shared = {}
    equations = [[(p.a, 1), (p.b, 1), (p.c, -1), (p.d, -1)] for p in panels]
    for v in sorted(v_tris):
        i, k = v_tris[v][0]
        path = (v_pre_all[i][k], post_state[i].verts_2x[k])
        u = shared.setdefault(path, v)
        if u != v:
            equations.append([(u, 1), (v, -1)])
    for equation in equations:
        row = {}
        for v, w in equation:
            if v not in pinned:
                row[v] = row.get(v, 0.0) + w
        while row:
            v = min(row)
            scale = row.pop(v)
            if abs(scale) < 1e-10:
                continue
            if v not in pivots:
                pivots[v] = {k: -w / scale for k, w in row.items()}
                break
            for k, w in pivots[v].items():
                row[k] = row.get(k, 0.0) + scale * w
    free = [v for v in nodes if v not in pivots]
    # Bound the dense solve to 36 unknowns. Larger patterns keep the
    # existing sparse panel and contact projections.
    if not free or len(free) > 12:
        return None
    # Orthonormal modes make projection independent of pivot choice.
    modes = []
    for f in free:
        values = {v: float(v == f) for v in free}
        for v in sorted(pivots, reverse=True):
            values[v] = sum(w * values[k] for k, w in pivots[v].items())
        mode = [values[v] for v in nodes]
        for other in modes:
            dot = sum(x * y for x, y in zip(mode, other))
            mode = [x - dot * y for x, y in zip(mode, other)]
        length = math.sqrt(sum(x * x for x in mode))
        modes.append([x / length for x in mode])
    by_node = dict(zip(nodes, zip(*modes)))
    frames = []
    # Invert each centered rest covariance once, so the fitted axes are
    # linear in the mode coordinates at every animation frame.
    for face in faces:
        xx = sum(x * x for _, x, y in face)
        yy = sum(y * y for _, x, y in face)
        xy = sum(x * y for _, x, y in face)
        det = xx * yy - xy * xy
        if det < 1e-12:
            return None
        a, b = [0.0] * len(free), [0.0] * len(free)
        for group, x, y in face:
            for k, w in enumerate(by_node.get(group[0], ())):
                a[k] += w * (yy * x - xy * y) / det
                b[k] += w * (xx * y - xy * x) / det
        frames.append((a, b))
    rest = [v_pre_all[i][k] for v in nodes for i, k in v_tris[v][:1]]
    return _PanelMotion(nodes, rest, modes, frames)


def _fit_panel_motion(motion: _PanelMotion, delta: List[Vec3], side: int, refine: bool) -> List[Vec3]:
    """Fit orthogonal unit axes without releasing any shared hinge."""
    n = 3 * len(motion.modes)
    q = [sum(w * p[c] for w, p in zip(mode, delta)) for mode in motion.modes for c in range(3)]
    # A strip can approach a singular pose with several hinges vertical.
    # Retry with stronger initial damping only when its axes still stretch.
    seed = q.copy()
    best_error = math.inf
    best = seed
    for iteration in range(35 if side < 0 else 24 if refine else 10):
        damping = 0.0001 if iteration <= 10 else max(1e-7, 0.01 * 0.4 ** (iteration - 11))
        if refine and iteration >= 10:
            damping = 1e-8
        residual = 0.0
        # Damped Gauss-Newton for the two lengths and included angle per panel.
        system = [[0.0] * (n + 1) for _ in range(n)]
        for i in range(n):
            system[i][i] = damping
        for frame in motion.frames:
            axes = [
                [float(c == j) + sum(w * q[3 * k + c] for k, w in enumerate(row)) for c in range(3)]
                for j, row in enumerate(frame)
            ]
            for a, b in ((0, 0), (1, 1), (0, 1)):
                err = float(a == b) - _v_dot(axes[a], axes[b])
                residual = max(residual, abs(err))
                grad = [x * axes[b][c] + y * axes[a][c] for x, y in zip(frame[a], frame[b]) for c in range(3)]
                for i, g in enumerate(grad):
                    row = system[i]
                    row[n] += g * err
                    for j in range(i, n):
                        row[j] += g * grad[j]
        if side < 0:
            if residual < best_error:
                best, best_error = q.copy(), residual
            if residual < 1e-9:
                break
            if iteration == 10:
                if best_error < 1e-5:
                    break
                # Back off the horizontal travel to leave the singular pose.
                q = [x if k % 3 == 2 else x * 0.9 for k, x in enumerate(seed)]
                continue
        # Positive damping keeps the symmetric system definite at flat poses.
        for i in range(n):
            row = system[i]
            for j in range(i + 1, n):
                ratio = row[j] / row[i]
                for k in range(j, n + 1):
                    system[j][k] -= ratio * row[k]
        step = [0.0] * n
        for i in range(n - 1, -1, -1):
            row = system[i]
            step[i] = (row[n] - sum(row[j] * step[j] for j in range(i + 1, n))) / row[i]
            q[i] += step[i]
        if side:
            for row in zip(*motion.modes):
                depth = sum(w * q[k * 3 + 2] for k, w in enumerate(row))
                if depth * side < -1e-9:
                    scale = depth / sum(w * w for w in row)
                    for k, w in enumerate(row):
                        q[k * 3 + 2] -= w * scale
        if max(map(abs, step)) < 1e-9:
            break
    if side < 0:
        q = best
    return [
        tuple(sum(w * q[3 * k + c] for k, w in enumerate(weights)) for c in range(3))
        for weights in zip(*motion.modes)
    ]


def _build_miter_stages(
    topo: Any,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    moving_ids: Sequence[int],
    moving_set: Set[int],
    pass_side: Sequence[int],
    z_post_fn: Callable[[TriangleState], int],
    stage_dir: int,
) -> Optional[Dict[str, Any]]:
    """Decompose a miter_squash where a rotated wing lands beneath a reflected
    fold-side strip into pure 180-degree reflection stages (diagonal corner(s)
    first, then base hinge) when every stage is watertight and single-half-plane."""
    if not moving_ids:
        return None
    upper_paths = {(pre_state[i].pos_4x, post_state[i].pos_4x) for i in moving_ids if pass_side[i] > 0}
    joined = any((pre_state[i].pos_4x, post_state[i].pos_4x) in upper_paths for i in moving_ids if pass_side[i] < 0)
    if not joined and any(pass_side[i] != pass_side[moving_ids[0]] for i in moving_ids):
        return None

    def _aff2x(v0: Sequence[Tuple[int, int]], v1: Sequence[Tuple[int, int]]) -> Optional[Tuple[int, int, int, int, int, int]]:
        (x0, y0), (x1, y1), (x2, y2) = v0
        (u0, w0), (u1, w1), (u2, w2) = v1
        dx1, dy1, dx2, dy2 = x1 - x0, y1 - y0, x2 - x0, y2 - y0
        det = dx1 * dy2 - dy1 * dx2
        if det == 0:
            return None
        du1, dw1, du2, dw2 = u1 - u0, w1 - w0, u2 - u0, w2 - w0
        a = round((du1 * dy2 - du2 * dy1) / det)
        b = round((dx1 * du2 - dx2 * du1) / det)
        c = round((dw1 * dy2 - dw2 * dy1) / det)
        d = round((dx1 * dw2 - dx2 * dw1) / det)
        tx = u0 - (a * x0 + b * y0)
        ty = w0 - (c * x0 + d * y0)
        if any((a * x + b * y + tx, c * x + d * y + ty) != (u, w) for (x, y), (u, w) in zip(v0, v1)):
            return None
        return (a, b, c, d, tx, ty)

    def _is_refl(m: Tuple[int, int, int, int, int, int]) -> bool:
        a, b, c, d, tx, ty = m
        if a * d - b * c != -1:
            return False
        if a * a + b * c != 1 or b * (a + d) != 0 or c * (a + d) != 0 or c * b + d * d != 1:
            return False
        return (a + 1) * tx + b * ty == 0 and c * tx + (d + 1) * ty == 0

    def _compose(
        m2: Tuple[int, int, int, int, int, int],
        m1: Tuple[int, int, int, int, int, int],
    ) -> Tuple[int, int, int, int, int, int]:
        a2, b2, c2, d2, tx2, ty2 = m2
        a1, b1, c1, d1, tx1, ty1 = m1
        return (
            a2 * a1 + b2 * c1,
            a2 * b1 + b2 * d1,
            c2 * a1 + d2 * c1,
            c2 * b1 + d2 * d1,
            a2 * tx1 + b2 * ty1 + tx2,
            c2 * tx1 + d2 * ty1 + ty2,
        )

    def _apply(m: Tuple[int, int, int, int, int, int], pts: Sequence[Tuple[int, int]]) -> Tuple[Tuple[int, int], ...]:
        a, b, c, d, tx, ty = m
        return tuple((a * x + b * y + tx, c * x + d * y + ty) for x, y in pts)

    mots: Dict[int, Tuple[int, int, int, int, int, int]] = {}
    for i in moving_ids:
        m = _aff2x(pre_state[i].verts_2x, post_state[i].verts_2x)
        if m is None:
            return None
        mots[i] = m

    # Trigger only when a fold-side visible reflected moving triangle sits over
    # a rotated moving triangle at the same landing cell.
    by_post: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for i, ts in enumerate(post_state):
        by_post[ts.pos_4x].append(i)
    has_fold_side_inv = False
    for tids in by_post.values():
        vis_i = max(tids, key=lambda i: stage_dir * z_post_fn(post_state[i]))
        if vis_i not in moving_set:
            continue
        mv = mots[vis_i]
        if mv[0] * mv[3] - mv[1] * mv[2] != -1:
            continue
        if any(
            o != vis_i and o in moving_set and mots[o][0] * mots[o][3] - mots[o][1] * mots[o][2] == 1
            for o in tids
        ):
            has_fold_side_inv = True
            break
    if not has_fold_side_inv:
        return None

    base_mots = {mots[i] for i in moving_ids if any(nb not in moving_set for nb, _ in topo.adj[i])}
    if len(base_mots) != 1:
        return None
    base = next(iter(base_mots))
    if not _is_refl(base):
        return None

    ident = (1, 0, 0, 1, 0, 0)
    p2m = {i: _compose(base, mots[i]) for i in moving_ids}
    diags = sorted({m for m in p2m.values() if _is_refl(m)})
    if not (1 <= len(diags) <= 2):
        return None
    c01: Optional[Tuple[int, int, int, int, int, int]] = None
    allowed = {ident, *diags}
    if len(diags) == 2:
        c01 = _compose(diags[1], diags[0])
        if c01 != _compose(diags[0], diags[1]):
            return None
        allowed.add(c01)
    if any(m not in allowed for m in p2m.values()):
        return None

    def _halfplane_ok(
        dm: Tuple[int, int, int, int, int, int],
        cur_v: Mapping[int, Tuple[Tuple[int, int], ...]],
        act_ids: Sequence[int],
    ) -> bool:
        nx = ny = 0
        for i in act_ids:
            nxt_v = _apply(dm, cur_v[i])
            for (x, y), (u, w) in zip(cur_v[i], nxt_v):
                if u != x or w != y:
                    nx, ny = u - x, w - y
                    break
            if nx or ny:
                break
        if nx == 0 and ny == 0:
            return False
        for i in act_ids:
            nxt_v = _apply(dm, cur_v[i])
            for (x, y), (u, w) in zip(cur_v[i], nxt_v):
                if (u - x) * nx + (w - y) * ny < 0:
                    return False
        return True

    def _watertight(nxt_v: Mapping[int, Tuple[Tuple[int, int], ...]]) -> bool:
        for i in moving_ids:
            pi = pre_state[i].verts_2x
            for nb, _ in topo.adj[i]:
                if nb <= i or nb not in moving_set:
                    continue
                pnb = pre_state[nb].verts_2x
                for k in range(3):
                    if pi[k] in pnb:
                        k2 = pnb.index(pi[k])
                        if nxt_v[i][k] != nxt_v[nb][k2]:
                            return False
        return True

    stages: List[Tuple[Dict[int, Tuple[Tuple[int, int], ...]], Dict[int, Tuple[Tuple[int, int], ...]], Set[int]]] = []
    cur: Dict[int, Tuple[Tuple[int, int], ...]] = {i: tuple(pre_state[i].verts_2x) for i in moving_ids}
    has_c01 = c01 is not None and any(p2m[i] == c01 for i in moving_ids)
    if len(diags) == 2 and not has_c01:
        act0 = [i for i in moving_ids if p2m[i] == diags[0]]
        act1 = [i for i in moving_ids if p2m[i] == diags[1]]
        if not (_halfplane_ok(diags[0], cur, act0) and _halfplane_ok(diags[1], cur, act1)):
            return None
        nxt = {
            i: _apply(p2m[i], cur[i]) if p2m[i] != ident else cur[i]
            for i in moving_ids
        }
        if not _watertight(nxt):
            return None
        stages.append((cur, nxt, set(act0) | set(act1)))
        cur = nxt
    else:
        for dm in diags:
            act = [i for i in moving_ids if p2m[i] == dm or (c01 is not None and p2m[i] == c01)]
            if not _halfplane_ok(dm, cur, act):
                return None
            act_set = set(act)
            nxt = {i: (_apply(dm, cur[i]) if i in act_set else cur[i]) for i in moving_ids}
            if not _watertight(nxt):
                return None
            stages.append((cur, nxt, act_set))
            cur = nxt

    if not _halfplane_ok(base, cur, moving_ids):
        return None
    final_v = {i: _apply(base, cur[i]) for i in moving_ids}
    if any(final_v[i] != tuple(post_state[i].verts_2x) for i in moving_ids):
        return None
    stages.append((cur, final_v, set(moving_ids)))

    intervals = ((0.04, 0.26), (0.26, 0.58)) if len(stages) == 2 else ((0.04, 0.16), (0.16, 0.28), (0.28, 0.58))
    return {"stages": stages, "intervals": intervals}


def _rigid_faces(
    neighbors: Mapping[int, Sequence[int]],
    vkey_of: Sequence[_MCVKey],
    v_pre_all: Sequence[Sequence[Vec2]],
    pinned: Set[_MCVKey],
) -> List[_RigidFace]:
    """Cache rest coordinates per connected, co-moving uncreased region within one layer."""
    faces = []
    seen = set()
    for seed in sorted(neighbors):
        if seed in seen:
            continue
        stack = [seed]
        seen.add(seed)
        component = []
        while stack:
            i = stack.pop()
            component.append(i)
            for j in neighbors[i]:
                if j not in seen:
                    seen.add(j)
                    stack.append(j)
        rest = {vkey_of[3 * i + k]: xy for i in sorted(component) for k, xy in enumerate(v_pre_all[i])}
        # Rank variants of a stationary root represent one physical anchor.
        roots = defaultdict(list)
        for v in rest:
            roots[v[0]].append(v)
        corners = [(tuple(sorted(group)), rest[group[0]]) for group in roots.values()]
        anchors = [xy for group, xy in corners if group[0] in pinned] or [xy for _, xy in corners]
        cx = sum(x for x, _ in anchors) / len(anchors)
        cy = sum(y for _, y in anchors) / len(anchors)
        faces.append([(group, x - cx, y - cy) for group, (x, y) in corners])
    return faces


def _match_rigid_faces(
    points: Dict[_MCVKey, List[float]], faces: Sequence[_RigidFace], pinned: Set[_MCVKey], weight: float,
) -> None:
    """Fit a rotation and translation per face, averaging targets on shared hinges."""
    targets = {}
    for face in faces:
        # Rank variants can still differ in height during partial separation.
        # Use one current position per root for every part of the fit.
        current = {
            group[0]: points[group[0]] if len(group) == 1 else
            [sum(points[v][k] for v in group) / len(group) for k in range(3)]
            for group, _, _ in face
        }
        fixed = [(group[0], x, y) for group, x, y in face if group[0] in pinned]
        # A Z-only pocket peel can make a rigid pose through the pins
        # impossible. Leave these faces to the local constraints.
        if any(abs(math.dist(current[a], current[b]) - length) > _MC_FIT_PIN_STRAIN * length
               for i, (a, x, y) in enumerate(fixed) for b, xx, yy in fixed[:i]
               for length in (math.hypot(x - xx, y - yy),)):
            continue
        anchors = [current[v] for v, _, _ in fixed] or list(current.values())
        center = [sum(p[k] for p in anchors) / len(anchors) for k in range(3)]
        u, v = [0., 0., 0.], [0., 0., 0.]
        for group, x, y in face:
            point = current[group[0]]
            for k in range(3):
                delta = point[k] - center[k]
                u[k] += x * delta
                v[k] += y * delta
        # The optimal frame spans the two covariance columns. Maximize
        # X.u + Y.v with Y = normal x X, so X follows u + v x normal.
        normal = _v_cross(tuple(u), tuple(v))
        area = math.sqrt(_v_dot(normal, normal))
        if area <= _MC_FIT_MIN_AREA * (_v_dot(u, u) + _v_dot(v, v)):
            continue
        normal = tuple(c / area for c in normal)
        tangent = _v_cross(tuple(v), normal)
        direction = tuple(u[k] + tangent[k] for k in range(3))
        length = math.sqrt(_v_dot(direction, direction))
        axis = tuple(c / length for c in direction)
        other = _v_cross(normal, axis)
        for group, x, y in face:
            node = group[0]  # Only pinned roots have rank variants.
            if node in pinned:
                continue
            target = targets.setdefault(node, [0., 0., 0., 0])
            for k in range(3):
                target[k] += center[k] + x * axis[k] + y * other[k]
            target[3] += 1
    for node, target in targets.items():
        point = points[node]
        for k in range(3):
            point[k] += weight * (target[k] / target[3] - point[k])


_MCMotion = Tuple[Tuple[int, int, int, int], Tuple[float, float]]
_MCMovMovPair = Tuple[Tuple[_MCVKey, _MCVKey], float]


def _compute_tri_rigid_motions(
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    v_pre_all: Sequence[List[Vec2]],
    gx_fn: Callable[[int], float],
    gy_fn: Callable[[int], float],
) -> List[_MCMotion]:
    """Return exact 2D integer-matrix rigid motion `(M, T)` per triangle from `pre_state` to `post_state`."""
    mot: List[_MCMotion] = []
    for tid in range(len(pre_state)):
        v0 = v_pre_all[tid]
        v1 = [(gx_fn(vx), gy_fn(vy)) for vx, vy in post_state[tid].verts_2x]
        dx0, dy0 = v0[1][0] - v0[0][0], v0[1][1] - v0[0][1]
        ex0, ey0 = v0[2][0] - v0[0][0], v0[2][1] - v0[0][1]
        det = dx0 * ey0 - dy0 * ex0
        if abs(det) < 1e-9:
            mot.append(((1, 0, 0, 1), (0.0, 0.0)))
            continue
        dx1, dy1 = v1[1][0] - v1[0][0], v1[1][1] - v1[0][1]
        ex1, ey1 = v1[2][0] - v1[0][0], v1[2][1] - v1[0][1]
        a = int(round((dx1 * ey0 - ex1 * dy0) / det))
        b = int(round((-dx1 * ex0 + ex1 * dx0) / det))
        c = int(round((dy1 * ey0 - ey1 * dy0) / det))
        dd = int(round((-dy1 * ex0 + ey1 * dx0) / det))
        tx = v1[0][0] - (a * v0[0][0] + b * v0[0][1])
        ty = v1[0][1] - (c * v0[0][0] + dd * v0[0][1])
        mot.append(((a, b, c, dd), (round(tx, 6), round(ty, 6))))
    return mot


def _build_same_layer_vertex_roots(
    num_tris: int,
    pre_state: Sequence[TriangleState],
    unfolded_all: Sequence[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]],
    sorted_topo_edges: Sequence[Tuple[int, int]],
) -> List[int]:
    """Return canonical Union-Find root index (`tid * 3 + k`) merging same-layer vertices."""
    total_corners = num_tris * 3
    parent = list(range(total_corners))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a_pt: int, b_pt: int) -> None:
        ra, rb = _find(a_pt), _find(b_pt)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for t1, t2 in sorted_topo_edges:
        if pre_state[t1].z == pre_state[t2].z:
            u1, u2 = unfolded_all[t1], unfolded_all[t2]
            for k1 in range(3):
                for k2 in range(3):
                    if u1[k1] == u2[k2]:
                        _union(t1 * 3 + k1, t2 * 3 + k2)

    return [_find(i) for i in range(total_corners)]


def _compute_mc_stack_meta(
    moving_ids: Sequence[int],
    pre_state: Sequence[TriangleState],
    motions: Sequence[_MCMotion],
    h_pre: Mapping[int, float],
    h_post: Mapping[int, float],
    ease_s: float,
    layer_step: float,
    base_hover: float,
    out_groups: Optional[List[List[int]]] = None,
) -> Dict[int, Tuple[float, float]]:
    """Compute `(z_mid, dt)` perpendicular stack offsets for co-moving reflected/rotated layers."""
    mc_stacks: Dict[Tuple[Tuple[int, int], _MCMotion], List[int]] = defaultdict(list)
    for tid in moving_ids:
        mc_stacks[(pre_state[tid].pos_4x, motions[tid])].append(tid)

    mc_stack_meta: Dict[int, Tuple[float, float]] = {}
    for grp in mc_stacks.values():
        if len(grp) < 2:
            continue
        mzp = sum(h_pre[i] for i in grp) / len(grp)
        mzq = sum(h_post[i] for i in grp) / len(grp)
        if all((h_pre[i] - mzp) * (mzq - h_post[i]) >= -1e-9 for i in grp):
            if out_groups is not None:
                out_groups.append(grp)
            z_mid = base_hover + ((1.0 - ease_s) * mzp + ease_s * mzq) * layer_step
            for i in grp:
                dt = (1.0 - ease_s) * (h_pre[i] - mzp) + ease_s * (mzq - h_post[i])
                mc_stack_meta[i] = (z_mid, dt)
    return mc_stack_meta


def _eval_mc_face_point(
    tid: int,
    px0: float,
    py0: float,
    z_rest: float,
    motions: Sequence[_MCMotion],
    mc_stack_meta: Dict[int, Tuple[float, float]],
    progress_t: float,
    ease_s: float,
    sin_progress: float,
    layer_step: float,
    arch_sign: float = 1.0,
) -> Vec3:
    """Evaluate exact analytic `+Z` or `-Z` 3D kinematic trajectory for one moving triangle corner."""
    (a, b, c, dd), (tx, ty) = motions[tid]
    det = a * dd - b * c
    px1 = a * px0 + b * py0 + tx
    py1 = c * px0 + dd * py0 + ty
    th = math.pi * progress_t
    cos_th = math.cos(th)
    sin_th = math.sin(th)
    if det == 1:
        if a == 1 and b == 0 and c == 0 and dd == 1:
            disp = math.hypot(tx, ty)
            dz_arch = arch_sign * _MC_TRANSLATE_LIFT * disp * sin_progress
            return (px0 + ease_s * tx, py0 + ease_s * ty, z_rest + dz_arch)
        d_inv = (1 - a) * (1 - dd) - b * c
        cx = ((1 - dd) * tx + b * ty) / d_inv
        cy = (c * tx + (1 - a) * ty) / d_inv
        phi = math.atan2(c, a) * ease_s
        rx, ry = px0 - cx, py0 - cy
        cp, sp = math.cos(phi), math.sin(phi)
        rx_r, ry_r = rx * cp - ry * sp, rx * sp + ry * cp
        r_dist = math.hypot(rx, ry)
        dz_arch = arch_sign * _MC_ROT_Z_SCALE * r_dist * sin_progress
        if tid in mc_stack_meta and r_dist > 1e-6:
            z_mid, dt = mc_stack_meta[tid]
            urx, ury = rx_r / r_dist, ry_r / r_dist
            return (
                cx + rx_r + dt * layer_step * sin_th * urx,
                cy + ry_r + dt * layer_step * sin_th * ury,
                z_mid + dz_arch + dt * layer_step * cos_th,
            )
        return (cx + rx_r, cy + ry_r, z_rest + dz_arch)

    if a + 1 != 0 or c != 0:
        ux, uy = float(a + 1), float(c)
    else:
        ux, uy = float(b), float(dd + 1)
    um = math.hypot(ux, uy) or 1.0
    ux, uy = ux / um, uy / um
    nx, ny = -uy, ux
    c_line = 0.5 * ((px0 + px1) * nx + (py0 + py1) * ny)
    sd = (px0 * nx + py0 * ny) - c_line
    glide = (px1 - px0) * ux + (py1 - py0) * uy
    fx, fy = px0 - sd * nx, py0 - sd * ny
    dz_arch = arch_sign * abs(sd) * sin_th * _MC_ARCH_SCALE
    if tid in mc_stack_meta and abs(sd) > 1e-6:
        z_mid, dt = mc_stack_meta[tid]
        sign_d = 1.0 if sd >= 0.0 else -1.0
        n_len = math.hypot(cos_th, _MC_ARCH_SCALE * sin_th)
        n_horiz = (-arch_sign * sign_d * _MC_ARCH_SCALE * sin_th) / n_len
        n_vert = cos_th / n_len
        x3 = fx + glide * ease_s * ux + (sd * cos_th + dt * layer_step * n_horiz) * nx
        y3 = fy + glide * ease_s * uy + (sd * cos_th + dt * layer_step * n_horiz) * ny
        z3 = z_mid + dz_arch + dt * layer_step * n_vert
        return (x3, y3, z3)
    x3 = fx + glide * ease_s * ux + sd * cos_th * nx
    y3 = fy + glide * ease_s * uy + sd * cos_th * ny
    z3 = z_rest + dz_arch
    return (x3, y3, z3)


def _dist_pt_to_segs(
    px: float,
    py: float,
    segs: Sequence[Tuple[float, float, float, float]],
) -> float:
    """Return minimum 2D Euclidean distance from `(px, py)` to segment list `(ax, ay, bx, by)`."""
    best = math.inf
    for ax, ay, bx, by in segs:
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 < 1e-12:
            d = math.hypot(px - ax, py - ay)
        else:
            u = ((px - ax) * dx + (py - ay) * dy) / l2
            if u < 0.0:
                u = 0.0
            elif u > 1.0:
                u = 1.0
            d = math.hypot(px - (ax + u * dx), py - (ay + u * dy))
        if d < best:
            best = d
    return best


def _pt_in_tri_bary_2d(
    px: float,
    py: float,
    t2: Sequence[Vec2],
    eps: float = 1e-6,
) -> Optional[Tuple[float, float, float]]:
    """Return 2D barycentric weights `(l0, l1, l2)` if `(px, py)` lies in/on triangle `t2`, else `None`."""
    (x0, y0), (x1, y1), (x2, y2) = t2
    den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(den) < 1e-12:
        return None
    l0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / den
    l1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / den
    l2 = 1.0 - l0 - l1
    if l0 >= -eps and l1 >= -eps and l2 >= -eps:
        return (l0, l1, l2)
    return None


def _closest_pt_tri_2d(
    px: float,
    py: float,
    t2: Sequence[Vec2],
) -> Tuple[float, Tuple[float, float, float]]:
    """Return `(dist_sq, bary)` of closest point on triangle `t2` to `(px, py)` (0 dist_sq if inside)."""
    b = _pt_in_tri_bary_2d(px, py, t2, eps=0.0)
    if b is not None:
        return (0.0, b)
    best_d2 = math.inf
    best_x, best_y = px, py
    for k in range(3):
        ax, ay = t2[k]
        bx, by = t2[(k + 1) % 3]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 < 1e-12:
            qx, qy = ax, ay
        else:
            u = ((px - ax) * dx + (py - ay) * dy) / l2
            if u < 0.0:
                u = 0.0
            elif u > 1.0:
                u = 1.0
            qx, qy = ax + u * dx, ay + u * dy
        d2 = (px - qx) ** 2 + (py - qy) ** 2
        if d2 < best_d2:
            best_d2 = d2
            best_x, best_y = qx, qy
    (x0, y0), (x1, y1), (x2, y2) = t2
    den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(den) < 1e-12:
        return (best_d2, (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0))
    l0 = ((y1 - y2) * (best_x - x2) + (x2 - x1) * (best_y - y2)) / den
    l1 = ((y2 - y0) * (best_x - x2) + (x0 - x2) * (best_y - y2)) / den
    return (best_d2, (l0, l1, 1.0 - l0 - l1))


def _seg_seg_intersect_2d(
    a0: Vec2,
    a1: Vec2,
    b0: Vec2,
    b1: Vec2,
) -> Optional[Tuple[float, float]]:
    """Return interior intersection `(u, v)` in `(1e-4, 1 - 1e-4)` of two 2D segments, else `None`."""
    dx1, dy1 = a1[0] - a0[0], a1[1] - a0[1]
    dx2, dy2 = b1[0] - b0[0], b1[1] - b0[1]
    den = dx1 * dy2 - dy1 * dx2
    if abs(den) < 1e-9:
        return None
    rx, ry = b0[0] - a0[0], b0[1] - a0[1]
    u = (rx * dy2 - ry * dx2) / den
    v = (rx * dy1 - ry * dx1) / den
    if 1e-4 < u < 1.0 - 1e-4 and 1e-4 < v < 1.0 - 1e-4:
        return (u, v)
    return None


def _cp_monotone_ranks(
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    z_pre_fn: Callable[[TriangleState], int],
    z_post_fn: Callable[[TriangleState], int],
    h_pre: Mapping[int, int],
    h_post: Mapping[int, int],
    topo: SheetTopology,
) -> Tuple[Dict[int, float], Dict[int, float], List[int], List[int], float]:
    """Compute seam-safe globally monotone sheet heights so flat sheets never step across local cell ranks."""
    zs_pre = sorted({z_pre_fn(ts) for ts in pre_state})
    zs_post = sorted({z_post_fn(ts) for ts in post_state})
    zi_pre = {z: i for i, z in enumerate(zs_pre)}
    zi_post = {z: i for i, z in enumerate(zs_post)}
    s_pre_naive = (max(h_pre.values(), default=1) / max(1, len(zs_pre) - 1)) if len(zs_pre) > 1 else 0.0
    s_post_naive = (max(h_post.values(), default=1) / max(1, len(zs_post) - 1)) if len(zs_post) > 1 else 0.0
    c = 1.0
    for tid in range(len(pre_state)):
        zp_t = pre_state[tid].z
        zq_i = zi_post[z_post_fn(post_state[tid])]
        for nb, _ in topo.adj[tid]:
            if nb <= tid or pre_state[nb].z != zp_t:
                continue
            allow = max(abs(h_pre[tid] - h_pre[nb]), abs(h_post[tid] - h_post[nb]))
            dz_q = abs(zq_i - zi_post[z_post_fn(post_state[nb])])
            if dz_q > 0 and s_post_naive > 0.0 and allow > 0:
                cand = allow / (dz_q * s_post_naive)
                if cand < c:
                    c = cand
    s_post = s_post_naive * c
    s_pre = min(s_pre_naive * c, s_post) if s_post > 0.0 else (s_pre_naive * c)
    zi_pre_of = [zi_pre[z_pre_fn(ts)] for ts in pre_state]
    zi_post_of = [zi_post[z_post_fn(ts)] for ts in post_state]
    hp_m = {tid: zi_pre_of[tid] * s_pre for tid in range(len(pre_state))}
    hq_m = {tid: zi_post_of[tid] * s_post for tid in range(len(post_state))}
    step_scale = min(s_post, 1.0) if s_post > 0.0 else 1.0
    return (hp_m, hq_m, zi_pre_of, zi_post_of, step_scale)


def _flood_mc_pocket_layer(
    seed_tids: Set[int],
    stat_set: Set[int],
    base_stat: Set[int],
    blocked_stat: Set[int],
    z_pre_fn: Callable[[TriangleState], int],
    pre_state: Sequence[TriangleState],
    topo: SheetTopology,
    pre_by_pos: Dict[Tuple[int, int], List[TriangleState]],
    up: bool = True,
) -> Set[int]:
    """Flood same-pre-layer stationary components from overhang seeds without entering base_stat or blocked_stat."""
    comp_of: Dict[int, int] = {}
    comp_tris: Dict[int, Set[int]] = {}
    cid = 0
    for tid in sorted(stat_set):
        if tid in comp_of:
            continue
        z0 = z_pre_fn(pre_state[tid])
        comp: Set[int] = set()
        stk = [tid]
        comp_of[tid] = cid
        while stk:
            u = stk.pop()
            comp.add(u)
            for nb, _ in topo.adj[u]:
                if nb in stat_set and nb not in comp_of and z_pre_fn(pre_state[nb]) == z0:
                    comp_of[nb] = cid
                    stk.append(nb)
        comp_tris[cid] = comp
        cid += 1

    blocked_base = {c for c, tris in comp_tris.items() if tris & base_stat}
    sel: Set[int] = set()
    queue: List[int] = []
    for tid in sorted(seed_tids):
        c = comp_of.get(tid)
        if c is not None and c not in blocked_base and tid not in blocked_stat and tid not in sel:
            sel.add(tid)
            queue.append(tid)

    while queue:
        u = queue.pop()
        zt = z_pre_fn(pre_state[u])
        for nb, _ in topo.adj[u]:
            c = comp_of.get(nb)
            if (
                c is not None
                and c not in blocked_base
                and nb not in blocked_stat
                and nb not in sel
                and z_pre_fn(pre_state[nb]) == zt
            ):
                sel.add(nb)
                queue.append(nb)
        for o in pre_by_pos[pre_state[u].pos_4x]:
            ot = o.tri_id
            oc = comp_of.get(ot)
            if oc is not None and oc not in blocked_base and ot not in blocked_stat and ot not in sel:
                zo = z_pre_fn(o)
                if (up and zo > zt) or ((not up) and zo < zt):
                    sel.add(ot)
                    queue.append(ot)
    return sel


def _relax_mc_vertices_pbd(
    pos: Dict[_MCVKey, List[float]],
    pinned: Set[_MCVKey],
    edge_list: Sequence[Tuple[Tuple[_MCVKey, _MCVKey], float]],
    fp_list: Sequence[Tuple[Tuple[_MCVKey, _MCVKey], float]],
    iterations: int = _MC_PBD_ITERATIONS,
    fp_stiffness: float = _MC_FOLD_PAIR_STIFFNESS,
    enforce_fp_xy: bool = False,
    v_always_floor: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_always_cap: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_late_floor: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_late_cap: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_lifted_late_cap_base: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_lifted_always_floor_base: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_lowered_late_floor_base: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    v_lowered_always_cap_base: Optional[Sequence[Tuple[_MCVKey, float]]] = None,
    lift_dz_fn: Optional[Callable[[float, float], float]] = None,
    low_dz_fn: Optional[Callable[[float, float], float]] = None,
    mm_corner_pairs: Optional[Sequence[_MCMovMovPair]] = None,
    late_weight: float = 1.0,
    late_slack: float = 0.0,
    xy_align_w: float = 0.0,
    z_gs_iters: int = _MC_MOV_MOV_Z_GS_ITERS,
    v_lifted_cap_cids: Optional[Sequence[int]] = None,
    v_lifted_flr_cids: Optional[Sequence[int]] = None,
    v_lowered_flr_cids: Optional[Sequence[int]] = None,
    v_lowered_cap_cids: Optional[Sequence[int]] = None,
    lift_dz_comp_fn: Optional[Callable[[int, float, float], float]] = None,
    low_dz_comp_fn: Optional[Callable[[int, float, float], float]] = None,
    pocket_late_weight: Optional[float] = None,
    packet_fn: Optional[Callable[[], None]] = None,
    stat_proj_fn: Optional[Callable[[float], float]] = None,
    panel_offsets: Optional[Dict[_MCVKey, float]] = None,
    sheet_offsets: Optional[Dict[_MCVKey, float]] = None,
    sheet_weight: float = 1.0,
    seam_weight: float = 0.0,
    landing_rays: Sequence[Sequence[Tuple[_MCVKey, _MCVKey]]] = (),
    panels: Sequence[_MCPanel] = (),
    panel_passes: int = 1,
    panel_weight: float = 1.0,
    pocket_contact: bool = False,
    panel_repair_weight: float = 0.0,
    staged_strip: bool = False,
    faces: Sequence[_RigidFace] = (),
) -> None:
    """Relax unpinned multi-crease vertices via PBD edge-length, fold-pair, per-corner mov-mov Z/XY, and final Z clamps.

    Per-iteration order:
      1. Edge-length constraints (`edge_list`; when `stat_proj_fn is not None`, each iteration runs paired forward and backward half-stiffness Gauss-Seidel sweeps at `0.5 * _MC_EDGE_STIFFNESS` to preserve symmetry without Jacobi overshoot)
      2. Periodic rigid face fitting, followed by uncreased panel midpoint constraints interleaved with edge relaxation, then fold-pair distance & optional XY separation constraints (`fp_list`)
      3. Co-located moving-vs-moving corner Z separation & optional XY alignment (`mm_corner_pairs`, scaled by `w_late = late_weight ** 4` and `xy_align_w`)
      4. Hard & smooth-ramped Z floors and caps LAST so earlier passes never violate Z bounds, followed by `z_gs_iters` post-PBD Gauss-Seidel Z separation/clamp passes (`w_late = late_weight ** 4`) and up to `_MC_CP_POST_GS_MAX_STAT_PASSES` residual-gated stationary-clearance reconciliation passes (`<= _MC_CP_POST_GS_STAT_PEN_TOL`) when `stat_proj_fn is not None`.

    With panels and positive panel_weight, faces are fitted every third
    iteration except the last six. This requires multiple panel passes or
    one pass on a staged strip with packet projection.
    With multiple panel sweeps, pocket_contact skips intermediate edge pulls
    and widens the final strain band to preserve stationary pocket clearance.
    When supplied for panel finishing or rigid fitting (including staged
    strips), panel_offsets must cover every node in pos. The rigid fit
    uses sheet_offsets instead when supplied, removing the full rank
    and pin clearance even while rendered layers are still separating.
    Reconcile rendered bends with edge lengths and refreshed pocket bounds,
    restore fold pairs and progressively settle moving layers.
    Staged strips end with packet clearance instead.

    Packet projections align corridor miters and staged strips during relaxation.
    Both use full pocket weight while guiding vertices. Corridor miters repeat
    blended height clamps and defer pair repair until the next pass or final sweep.
    Staged strips also reconcile edge lengths and realign before contact retries.
    Like ordinary folds they constrain corrections to the actual displacement,
    repair previously ordered pairs immediately and prioritize contact on the
    final pass. Retry if clearance exceeds tolerance or moves a node by more
    than 1e-9, stopping if hard clamps undo the shift.
    Conflicting bounds may leave residual penetration or pair error.

    When `late_weight == 1.0` and `late_slack == 0.0` (the defaults), late caps/floors (`v_late_*`,
    `v_lifted_late_cap_base`, `v_lowered_late_floor_base`) act as strict clamps identical to the always-active
    clamps. During the `_MC_POCKET_CAP_T_START`..`_MC_POCKET_CAP_T_END` transition (`0.0 < late_weight < 1.0`),
    smooth weight `w_late = late_weight ** 4` and `late_slack`
    relax those bounds smoothly so arching flaps ease into pockets without mid-fold Z teleports.
    When `iterations > 0` and `w_late > 0.0`, the final `z_gs_iters` passes interleave strain-limiting
    `_project_edges(_MC_GS_EDGE_STIFFNESS * lw_clamped, _MC_GS_EDGE_STRAIN_MIN, _MC_GS_EDGE_STRAIN_MAX)`
    so Z corrections do not collapse triangle edges outside `[0.92, 1.15]`.
    Nearest-segment pocket peel offsets are refreshed every `_MC_PEEL_REFRESH_STRIDE` iterations
    and on the final iteration.
    """
    lifted_cap_dz = [0.0] * len(v_lifted_late_cap_base) if v_lifted_late_cap_base else []
    lifted_flr_dz = [0.0] * len(v_lifted_always_floor_base) if v_lifted_always_floor_base else []
    lowered_flr_dz = [0.0] * len(v_lowered_late_floor_base) if v_lowered_late_floor_base else []
    lowered_cap_dz = [0.0] * len(v_lowered_always_cap_base) if v_lowered_always_cap_base else []

    if late_weight <= 0.0:
        lw_clamped = 0.0
        w_late = 0.0
    elif late_weight >= 1.0:
        lw_clamped = 1.0
        w_late = 1.0
    else:
        lw_clamped = late_weight
        lw2 = lw_clamped * lw_clamped
        w_late = lw2 * lw2

    def _project_edges(
        e_stiff: float,
        lo_r: float = 1.0,
        hi_r: float = 1.0,
        rev: bool = False,
        points: Dict[_MCVKey, List[float]] = pos,
    ) -> None:
        has_deadband = lo_r < hi_r
        for (a_v, b_v), l0 in (reversed(edge_list) if rev else edge_list):
            pa, pb = points[a_v], points[b_v]
            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            dist_l = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dist_l < 1e-9:
                continue
            if has_deadband:
                lo = lo_r * l0
                hi = hi_r * l0
                if dist_l < lo:
                    err = (dist_l - lo) / dist_l
                elif dist_l > hi:
                    err = (dist_l - hi) / dist_l
                else:
                    continue
            else:
                err = (dist_l - l0) / dist_l
            wa = 0.0 if a_v in pinned else 1.0
            wb = 0.0 if b_v in pinned else 1.0
            corr = e_stiff * err / (wa + wb)
            if wa:
                pa[0] += dx * corr
                pa[1] += dy * corr
                pa[2] += dz * corr
            if wb:
                pb[0] -= dx * corr
                pb[1] -= dy * corr
                pb[2] -= dz * corr

    def _align_rays() -> None:
        # Keep the distance along the seam free so each layer can
        # retain its own slope. A fixed edge determines the direction.
        for ray in landing_rays:
            refs = [(b, a) for b, a in ray if b in pinned] or ray
            x = sum(pos[b][0] - pos[a][0] for b, a in refs)
            y = sum(pos[b][1] - pos[a][1] for b, a in refs)
            r = x * x + y * y
            if r < 1e-10:
                continue
            for b, a in ray:
                if b in pinned:
                    continue
                dx, dy = pos[b][0] - pos[a][0], pos[b][1] - pos[a][1]
                # Ignore divergent paths and nearly edge-on projections.
                cosine = (dx * x + dy * y) / max(1e-8, math.sqrt(r * (dx * dx + dy * dy)))
                shift = seam_weight * _smooth_ramp(cosine, 0.7, 0.95) * (x * dy - y * dx) / r
                pos[b][0] += shift * y
                pos[b][1] -= shift * x

    def _project_bend(points: Dict[_MCVKey, List[float]], strength: float) -> None:
        # Remove out-of-plane error independently of in-plane strain.
        # The shared edge and the line between opposite vertices span
        # the mean panel plane, even when its triangles are stretched.
        for a, b, c, d, h, free in panels:
            pa, pb, pc, pd = points[a], points[b], points[c], points[d]
            normal = _v_cross(_v_sub(pa, pb), _v_sub(points[h], pc))
            norm2 = _v_dot(normal, normal)
            if norm2 < 1e-20:
                continue
            error = sum((pa[k] + pb[k] - pc[k] - pd[k]) * normal[k] for k in range(3))
            scale = strength * error / norm2
            for v, weight in free:
                for k in range(3):
                    points[v][k] -= normal[k] * weight * scale

    def _peak_strain(points: Dict[_MCVKey, List[float]]) -> float:
        return max((abs(math.dist(points[a], points[b]) / rest - 1)
                    for (a, b), rest in edge_list if rest > 0), default=0.0)

    def _project_fp(stiffness: float = fp_stiffness) -> None:
        for (a_v, b_v), d_max in fp_list:
            pa, pb = pos[a_v], pos[b_v]
            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            dist_l = math.sqrt(dx * dx + dy * dy + dz * dz)
            wa = 0.0 if a_v in pinned else 1.0
            wb = 0.0 if b_v in pinned else 1.0
            wsum = wa + wb
            if dist_l > d_max and dist_l >= 1e-9:
                err = (dist_l - d_max) / dist_l
                corr = stiffness * err / wsum
                if wa:
                    pa[0] += dx * corr
                    pa[1] += dy * corr
                    pa[2] += dz * corr
                if wb:
                    pb[0] -= dx * corr
                    pb[1] -= dy * corr
                    pb[2] -= dz * corr
            if enforce_fp_xy:
                ddx, ddy = pb[0] - pa[0], pb[1] - pa[1]
                dxy = math.sqrt(ddx * ddx + ddy * ddy)
                if dxy > _MC_FP_XY_MAX:
                    cxy = stiffness * ((dxy - _MC_FP_XY_MAX) / dxy) / wsum
                    if wa:
                        pa[0] += ddx * cxy
                        pa[1] += ddy * cxy
                    if wb:
                        pb[0] -= ddx * cxy
                        pb[1] -= ddy * cxy

    def _project_mm_z(
        apply_xy: bool, w_z: float, fold_limits: Optional[Dict[Tuple[_MCVKey, _MCVKey], float]] = None,
    ) -> None:
        if not mm_corner_pairs:
            return
        do_xy = apply_xy and xy_align_w > 0.0
        if w_z <= 0.0 and not do_xy:
            return
        for (vk1, vk2), req_sep in mm_corner_pairs:
            p1 = pos[vk1]
            p2 = pos[vk2]
            pin1 = vk1 in pinned
            pin2 = vk2 in pinned
            if pin1 and pin2:
                continue
            if w_z > 0.0:
                req_dz = req_sep * late_weight
                if fold_limits and fold_limits.get((vk1, vk2), req_sep) < req_sep:
                    limit = fold_limits[vk1, vk2]
                    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                    req_dz = min(req_dz, math.sqrt(max(0., limit * limit - dx * dx - dy * dy)))
                dz = p2[2] - p1[2]
                if dz < req_dz:
                    corr_z = (req_dz - dz) * w_z
                    if not pin1 and not pin2:
                        p1[2] -= 0.5 * corr_z
                        p2[2] += 0.5 * corr_z
                    elif not pin2:
                        p2[2] += corr_z
                    else:
                        p1[2] -= corr_z
            if do_xy:
                ddx = p2[0] - p1[0]
                ddy = p2[1] - p1[1]
                if not pin1 and not pin2:
                    p1[0] += 0.5 * xy_align_w * ddx
                    p1[1] += 0.5 * xy_align_w * ddy
                    p2[0] -= 0.5 * xy_align_w * ddx
                    p2[1] -= 0.5 * xy_align_w * ddy
                elif not pin2:
                    p2[0] -= xy_align_w * ddx
                    p2[1] -= xy_align_w * ddy
                else:
                    p1[0] += xy_align_w * ddx
                    p1[1] += xy_align_w * ddy

    has_lift_cap = bool(
        v_lifted_late_cap_base
        and (lift_dz_fn is not None or (lift_dz_comp_fn is not None and v_lifted_cap_cids is not None))
    )
    has_low_flr = bool(
        v_lowered_late_floor_base
        and (low_dz_fn is not None or (low_dz_comp_fn is not None and v_lowered_flr_cids is not None))
    )

    def _apply_z_clamps(refresh_peel: bool, w_late: float, *, guide: bool = False, hard_only: bool = False) -> None:
        if refresh_peel:
            if lift_dz_comp_fn is not None and v_lifted_cap_cids is not None and v_lifted_late_cap_base:
                for idx_c, (vk, _) in enumerate(v_lifted_late_cap_base):
                    lifted_cap_dz[idx_c] = lift_dz_comp_fn(v_lifted_cap_cids[idx_c], pos[vk][0], pos[vk][1])
            elif lift_dz_fn is not None and v_lifted_late_cap_base:
                for idx_c, (vk, _) in enumerate(v_lifted_late_cap_base):
                    lifted_cap_dz[idx_c] = lift_dz_fn(pos[vk][0], pos[vk][1])
            if lift_dz_comp_fn is not None and v_lifted_flr_cids is not None and v_lifted_always_floor_base:
                for idx_c, (vk, _) in enumerate(v_lifted_always_floor_base):
                    lifted_flr_dz[idx_c] = lift_dz_comp_fn(v_lifted_flr_cids[idx_c], pos[vk][0], pos[vk][1])
            elif lift_dz_fn is not None and v_lifted_always_floor_base:
                for idx_c, (vk, _) in enumerate(v_lifted_always_floor_base):
                    lifted_flr_dz[idx_c] = lift_dz_fn(pos[vk][0], pos[vk][1])
            if low_dz_comp_fn is not None and v_lowered_flr_cids is not None and v_lowered_late_floor_base:
                for idx_c, (vk, _) in enumerate(v_lowered_late_floor_base):
                    lowered_flr_dz[idx_c] = low_dz_comp_fn(v_lowered_flr_cids[idx_c], pos[vk][0], pos[vk][1])
            elif low_dz_fn is not None and v_lowered_late_floor_base:
                for idx_c, (vk, _) in enumerate(v_lowered_late_floor_base):
                    lowered_flr_dz[idx_c] = low_dz_fn(pos[vk][0], pos[vk][1])
            if low_dz_comp_fn is not None and v_lowered_cap_cids is not None and v_lowered_always_cap_base:
                for idx_c, (vk, _) in enumerate(v_lowered_always_cap_base):
                    lowered_cap_dz[idx_c] = low_dz_comp_fn(v_lowered_cap_cids[idx_c], pos[vk][0], pos[vk][1])
            elif low_dz_fn is not None and v_lowered_always_cap_base:
                for idx_c, (vk, _) in enumerate(v_lowered_always_cap_base):
                    lowered_cap_dz[idx_c] = low_dz_fn(pos[vk][0], pos[vk][1])

        if v_always_floor:
            for vk, zf in v_always_floor:
                if pos[vk][2] < zf:
                    pos[vk][2] = zf
        if v_always_cap:
            for vk, zc in v_always_cap:
                if pos[vk][2] > zc:
                    pos[vk][2] = zc
        if v_lifted_always_floor_base and (
            lift_dz_fn is not None or (lift_dz_comp_fn is not None and v_lifted_flr_cids is not None)
        ):
            for idx_c, (vk, zb) in enumerate(v_lifted_always_floor_base):
                zf = zb + lifted_flr_dz[idx_c]
                if pos[vk][2] < zf:
                    pos[vk][2] = zf
        if v_lowered_always_cap_base and (
            low_dz_fn is not None or (low_dz_comp_fn is not None and v_lowered_cap_cids is not None)
        ):
            for idx_c, (vk, zb) in enumerate(v_lowered_always_cap_base):
                zc = zb - lowered_cap_dz[idx_c]
                if pos[vk][2] > zc:
                    pos[vk][2] = zc

        # Guide the iterative solve with full pocket bounds. For the final
        # packet, ramp late bounds with layer separation to avoid splitting it.
        w_pkt = w_late if pocket_late_weight is None else pocket_late_weight
        if hard_only:
            w_late = float(w_late == 1.0)
            w_pkt = float(w_pkt == 1.0)
        if guide and packet_fn is not None:
            w_pkt = 1.0
        if w_late <= 0.0 and w_pkt > 0.0:
            if has_lift_cap:
                for idx_c, (vk, zb) in enumerate(v_lifted_late_cap_base):
                    zc_eff = zb + lifted_cap_dz[idx_c] + late_slack
                    if pos[vk][2] > zc_eff:
                        pos[vk][2] += w_pkt * (zc_eff - pos[vk][2])
            if has_low_flr:
                for idx_c, (vk, zb) in enumerate(v_lowered_late_floor_base):
                    zf_eff = zb - lowered_flr_dz[idx_c] - late_slack
                    if pos[vk][2] < zf_eff:
                        pos[vk][2] += w_pkt * (zf_eff - pos[vk][2])

        if w_late > 0.0:
            if v_late_floor:
                for vk, zf in v_late_floor:
                    zf_eff = zf - late_slack
                    if pos[vk][2] < zf_eff:
                        pos[vk][2] += w_late * (zf_eff - pos[vk][2])
            if v_late_cap:
                for vk, zc in v_late_cap:
                    zc_eff = zc + late_slack
                    if pos[vk][2] > zc_eff:
                        pos[vk][2] += w_late * (zc_eff - pos[vk][2])
            if w_pkt > 0.0 and has_lift_cap:
                for idx_c, (vk, zb) in enumerate(v_lifted_late_cap_base):
                    zc_eff = zb + lifted_cap_dz[idx_c] + late_slack
                    if pos[vk][2] > zc_eff:
                        pos[vk][2] += w_pkt * (zc_eff - pos[vk][2])
            if w_pkt > 0.0 and has_low_flr:
                for idx_c, (vk, zb) in enumerate(v_lowered_late_floor_base):
                    zf_eff = zb - lowered_flr_dz[idx_c] - late_slack
                    if pos[vk][2] < zf_eff:
                        pos[vk][2] += w_pkt * (zf_eff - pos[vk][2])

    def _project_panels(scale: float) -> None:
        for a, b, c, d, _, free in panels:
            pa, pb, pc, pd = pos[a], pos[b], pos[c], pos[d]
            dx = pa[0] + pb[0] - pc[0] - pd[0]
            dy = pa[1] + pb[1] - pc[1] - pd[1]
            dz = pa[2] + pb[2] - pc[2] - pd[2]
            for v, weight in free:
                p = pos[v]
                weight *= scale
                p[0] -= dx * weight
                p[1] -= dy * weight
                p[2] -= dz * weight

    fit_weight = _MC_FIT_STRIP_WEIGHT if panel_passes <= 1 else _MC_FIT_WEIGHT
    fit_offsets = sheet_offsets if sheet_offsets is not None else panel_offsets
    fit_strength = fit_weight * panel_weight
    if sheet_offsets is not None:
        fit_strength += (_MC_ANCHORED_FIT_WEIGHT - fit_weight) * sheet_weight * panel_repair_weight
        if panel_offsets is not None and sheet_weight < 1:
            fit_offsets = {v: sheet_weight * z + (1 - sheet_weight) * panel_offsets[v]
                           for v, z in sheet_offsets.items()}
    fit_faces = faces and (panel_passes > 1 or (panel_passes == 1 and staged_strip and packet_fn is not None))

    cp_mm_direct = stat_proj_fn is not None and not staged_strip and packet_fn is None and not pocket_contact
    mm_z_w = lw_clamped if cp_mm_direct else w_late

    for it in range(iterations):
        if stat_proj_fn is not None:
            _project_edges(0.5 * _MC_EDGE_STIFFNESS, 1.0, 1.0, False)
            _project_edges(0.5 * _MC_EDGE_STIFFNESS, 1.0, 1.0, True)
        else:
            _project_edges(_MC_EDGE_STIFFNESS, 1.0, 1.0, False)
        if panels and panel_weight > 0:
            # Give shared hinges two local passes between fits and reserve
            # the last six iterations for edge and pocket constraints.
            if fit_faces and it < iterations - _MC_FIT_SETTLE and it % _MC_FIT_PERIOD == 0:
                # Fit the physical sheet, then return to contact coordinates.
                surface = pos if fit_offsets is None else {
                    v: [x, y, z - fit_offsets[v]] for v, (x, y, z) in pos.items()
                }
                _match_rigid_faces(surface, faces, pinned, fit_strength)
                if fit_offsets is not None:
                    for v, (x, y, z) in surface.items():
                        if v not in pinned:
                            pos[v][:] = x, y, z + fit_offsets[v]
                # Reconcile stretched hinge edges before the midpoint sweeps.
                if panel_passes > 1 and fp_list and not pocket_contact:
                    _project_edges(_MC_FIT_EDGE_STIFFNESS * panel_weight,
                                   1 - _MC_PANEL_STRAIN_LIMIT, 1 + _MC_PANEL_STRAIN_LIMIT)
                    _project_fp()
            for sweep in range(panel_passes):
                if sweep and not pocket_contact:
                    _project_edges(_MC_PANEL_EDGE_STIFFNESS * panel_weight, rev=bool(sweep % 2))
                _project_panels(panel_weight)
            if it == iterations - 1 and panel_passes > 1:
                # Stationary pockets need room to satisfy their hard Z bounds.
                if pocket_contact:
                    _project_edges(panel_weight, _MC_POCKET_STRAIN_MIN, _MC_POCKET_STRAIN_MAX)
                else:
                    _project_edges(_MC_PANEL_FINAL_STIFFNESS * panel_weight,
                                   1 - _MC_PANEL_STRAIN_LIMIT, 1 + _MC_PANEL_STRAIN_LIMIT)
        _project_fp()
        if packet_fn is not None:
            packet_fn()
        _project_mm_z(True, mm_z_w)
        refresh_peel = (it % _MC_PEEL_REFRESH_STRIDE == 0) or (it == iterations - 1)
        _apply_z_clamps(refresh_peel, w_late, guide=True)
        if stat_proj_fn is not None and (((it + 1) % 10 == 0) or (it == iterations - 1)):
            stat_proj_fn(0.5)

    if iterations > 0:
        if stat_proj_fn is not None:
            gs_edge_stiff = max(0.45, _MC_GS_EDGE_STIFFNESS * lw_clamped)
        elif w_late > 0.0:
            gs_edge_stiff = _MC_GS_EDGE_STIFFNESS * lw_clamped
        else:
            gs_edge_stiff = 0.0
    else:
        gs_edge_stiff = 0.0
    # Corridor miters use blended bounds and deferred full gaps. Strips
    # preserve prior order and limit hard clamps to actual displacements.
    corridor_bounds = packet_fn is not None and not staged_strip
    directions = {pair for pair, req in mm_corner_pairs or () if req > 0} if stat_proj_fn else set()
    opposing = {pair for pair in directions if pair[::-1] in directions}
    initial_z = {v: p[2] for v, p in pos.items()} if stat_proj_fn and mm_corner_pairs else {}
    # Repair strain left by fold pairs without pulling against pocket walls.
    # Fade out across 15-20% strain. Forcing length near a collapsed
    # edge can rotate its incident faces sharply (windmill miters).
    # Staged strips need panel repair while the paired layers move together.
    repair = panel_repair_weight if staged_strip else 0.0
    if not staged_strip and iterations > 0 and panels and panel_passes > 1 and not pocket_contact and panel_repair_weight > 0:
        strain = _peak_strain(pos)
        repair = panel_repair_weight * max(0.0, min(1.0, (0.20 - strain) / 0.05))
    for g_it in range(z_gs_iters):
        # Reserve the last strip pass for strain and pocket clearance.
        if staged_strip and g_it == z_gs_iters - 1:
            repair = 0.0
        if repair > 0:
            _project_bend(pos, _MC_PANEL_BEND_STIFFNESS * repair)
            _project_panels(_MC_PANEL_EDGE_STIFFNESS * repair)
            _project_edges(0.30 * repair, 1 - _MC_PANEL_REPAIR_STRAIN, 1 + _MC_PANEL_REPAIR_STRAIN, bool(g_it % 2))
        if staged_strip and packet_fn is not None:
            # Restore strip lengths without separating paired hinge paths.
            # Hold the same floor through all three sweeps so the packet
            # projection cannot toggle recovery within a single iteration.
            shortest = min((math.dist(pos[a], pos[b]) / r for (a, b), r in edge_list if r > 0), default=1.)
            recovery = min(1., max(0., (_MC_STRIP_COMPRESSION_LIMIT - shortest) / _MC_STRIP_RECOVERY_SPAN))
            floor = _MC_STRIP_EDGE_MIN + recovery * (_MC_STRIP_RECOVERY_MIN - _MC_STRIP_EDGE_MIN)
            for sweep in range(3):
                _project_edges(_MC_STRIP_EDGE_STIFFNESS, floor, _MC_STRIP_EDGE_MAX, bool(sweep % 2))
                _project_panels(repair)
                packet_fn()
        if gs_edge_stiff > 0.0:
            _project_edges(gs_edge_stiff, _MC_GS_EDGE_STRAIN_MIN, _MC_GS_EDGE_STRAIN_MAX)
        if packet_fn is not None:
            packet_fn()
        if stat_proj_fn is not None:
            w_s = 1.0 if g_it >= z_gs_iters - 2 else 0.8
            stat_proj_fn(w_s)
        _project_mm_z(cp_mm_direct, mm_z_w)
        refresh_gs = (
            (g_it == 0 and iterations <= 0)
            or (gs_edge_stiff > 0.0 and ((g_it % _MC_PEEL_REFRESH_STRIDE == 0) or (g_it == z_gs_iters - 1)))
        )
        _apply_z_clamps(refresh_gs, w_late, guide=True)

    if not staged_strip and panels and panel_offsets is not None and panel_weight > 0 and iterations > 0:
        # The remaining triangle-specific height is a uniform translation,
        # so removing the node mean gives the actual rendered edge vectors.
        surface = {v: [x, y, z - panel_offsets[v]] for v, (x, y, z) in pos.items()}
        # Target 95% of peak strain. The 4% floor protects relaxed panels,
        # and the 25% cap keeps compressed edges active even with outliers.
        limit = min(_MC_PANEL_MAX_STRAIN, max(_MC_PANEL_MIN_STRAIN, _MC_PANEL_STRAIN_FACTOR * _peak_strain(surface)))
        for sweep in range(_MC_PANEL_FINISH_PASSES):
            _project_bend(surface, _MC_PANEL_FINISH_STIFFNESS * panel_weight)
            _project_edges(panel_weight, 1 - limit, 1 + limit, bool(sweep % 2), surface)
            for v, (x, y, z) in surface.items():
                if v not in pinned:
                    pos[v][:] = x, y, z + panel_offsets[v]
            if fp_list:
                _project_fp()
            _project_mm_z(False, w_late)
            _apply_z_clamps(True, w_late, guide=True)
            if landing_rays:
                _align_rays()
            for v, (x, y, z) in pos.items():
                surface[v][:] = x, y, z - panel_offsets[v]

        # Keep the finish order throughout landing. Ramp both corrections
        # together so fold pairs cannot undo layer order on the last pass.
        if mm_corner_pairs and w_late > 0:
            # Let the main solve align XY before using the remaining fold
            # distance for conflicting Z targets. Accept either pair order.
            fold_limits = {}
            for (a, b), limit in fp_list:
                fold_limits[a, b] = fold_limits[b, a] = limit
            # Even relaxed edges can stretch when a large gap is closed in Z.
            # Blend toward cubic settling across 10–15% existing strain or
            # requested displacement relative to the shortest rest edge.
            shortest = min((r for _, r in edge_list if r > 0), default=math.inf)
            gap = max(req * late_weight - (pos[b][2] - pos[a][2])
                      for (a, b), req in mm_corner_pairs)
            risk = max(_peak_strain(surface), gap / shortest)
            protection = max(0., min(1., (risk - 0.10) / 0.05))
            settle = w_late * (1 - protection * (1 - w_late ** 2))
            for sweep in range(z_gs_iters):
                if fp_list:
                    # Remove residual fold error on the last fully settled pass.
                    _project_fp(settle if sweep == z_gs_iters - 1 else fp_stiffness * settle)
                _project_mm_z(False, settle, fold_limits)
                _apply_z_clamps(bool(fp_list), settle, guide=True)

    if stat_proj_fn is not None:
        if packet_fn is not None:
            packet_fn()

        if staged_strip and packet_fn is not None:
            # Reconcile compression from the last Z clamp before contact checks.
            _project_edges(1.0, 0.85, 1.3)
            packet_fn()

        def clamp_shifts(before):
            # Preserve the edge solve at untouched vertices and do not amplify
            # a small clearance shift into a jump to a distant hard bound.
            shifted = {v: p[2] for v, p in pos.items()}
            _apply_z_clamps(False, w_late, hard_only=True)
            if not corridor_bounds:
                for v, z in shifted.items():
                    lo, hi = sorted((before[v], z))
                    pos[v][2] = max(lo, min(hi, pos[v][2]))

        for attempt in range(_MC_CP_POST_GS_MAX_STAT_PASSES):
            if corridor_bounds:
                for step in range(_MC_CORRIDOR_BOUND_PASSES if w_late > 0.0 else 1):
                    _project_mm_z(False, w_late)
                    _apply_z_clamps(step == 0, w_late)
            # Zero penetration can still mean a vertex moved by the clearance margin.
            previous = {v: p[2] for v, p in pos.items()}
            residual = stat_proj_fn(1.0)
            moved = any(abs(pos[v][2] - z) > 1e-9 for v, z in previous.items())
            if packet_fn is not None or w_late > 0:
                clamp_shifts(previous)
            hard = {v: p[2] for v, p in pos.items()}
            if corridor_bounds:
                _apply_z_clamps(False, w_late)
            if not moved:
                if residual <= _MC_CP_POST_GS_STAT_PEN_TOL:
                    break
                continue
            if all(abs(hard[v] - z) <= 1e-9 for v, z in previous.items()):
                break
            last = attempt + 1 == _MC_CP_POST_GS_MAX_STAT_PASSES
            if corridor_bounds != last or not mm_corner_pairs or w_late <= 0:
                continue

            # A clearance correction propagates in either direction through
            # the stack. Revisit earlier pairs when a later one moves a node.
            gaps = []
            for (lo, hi), req in mm_corner_pairs:
                gap = req * late_weight
                # Opposing constraints must use the same snapshot. Only
                # fall back to the initial order for a tie or a lone inversion.
                prior = previous[hi] - previous[lo]
                if prior == 0 or (prior < 0 and (lo, hi) not in opposing):
                    prior = initial_z[hi] - initial_z[lo]
                if (lo, hi) in opposing and prior <= 0:
                    continue
                if not corridor_bounds:
                    gap = min(prior, gap)
                    if gap <= 0:
                        continue
                gaps.append((lo, hi, gap))
            blocked_up, blocked_down = set(pinned), set(pinned)
            # Ignore soft decay when choosing the propagation direction.
            baseline = {v: z + (pos[v][2] - hard[v]) for v, z in previous.items()}
            # Do not let repair increase any blended bound violation.
            caps, floors = {}, {}
            if corridor_bounds:
                for v, z in v_late_cap or ():
                    caps[v] = max(pos[v][2], z + late_slack)
                for v, z in v_late_floor or ():
                    floors[v] = min(pos[v][2], z - late_slack)
                # A stationary surface on each side can leave less than a
                # layer gap. Keep clearance instead of undoing the push.
                for lo, hi, gap in gaps:
                    if lo in floors and hard[hi] < previous[hi] and pos[hi][2] - floors[lo] < gap:
                        blocked_up.add(hi)
                    if hi in caps and hard[lo] > previous[lo] and caps[hi] - pos[lo][2] < gap:
                        blocked_down.add(lo)
                if pocket_late_weight is None or pocket_late_weight > 0:
                    if has_lift_cap:
                        for j, (v, z) in enumerate(v_lifted_late_cap_base):
                            cap = max(pos[v][2], z + lifted_cap_dz[j] + late_slack)
                            caps[v] = min(caps.get(v, cap), cap)
                    if has_low_flr:
                        for j, (v, z) in enumerate(v_lowered_late_floor_base):
                            floor = min(pos[v][2], z - lowered_flr_dz[j] - late_slack)
                            floors[v] = max(floors.get(v, floor), floor)
            for _ in range(_MC_CORRIDOR_BOUND_PASSES):
                before = {v: p[2] for v, p in pos.items()}
                proposed = {}
                for lo, hi, gap in gaps:
                    # Leave unrelated inversions from the edge solve alone.
                    if not corridor_bounds and pos[lo][2] <= baseline[lo] and pos[hi][2] >= baseline[hi]:
                        continue
                    loss = gap - (pos[hi][2] - pos[lo][2])
                    if loss <= 1e-9:
                        continue
                    if hi not in blocked_up and (lo in blocked_down or pos[lo][2] > baseline[lo]):
                        if lo in blocked_down:
                            blocked_down.add(hi)
                        pos[hi][2] += loss
                        proposed[hi] = pos[hi][2]
                    elif lo not in blocked_down:
                        if hi in blocked_up:
                            blocked_up.add(lo)
                        pos[lo][2] -= loss
                        proposed[lo] = pos[lo][2]
                if not proposed:
                    break
                for v, cap in caps.items():
                    pos[v][2] = min(pos[v][2], cap)
                for v, floor in floors.items():
                    pos[v][2] = max(pos[v][2], floor)
                clamp_shifts(before)
                for v, z in proposed.items():
                    if pos[v][2] < z - 1e-9:
                        blocked_up.add(v)
                    if pos[v][2] > z + 1e-9:
                        blocked_down.add(v)



def _squash_kinematics_schedule(
    t: float,
    is_flat: bool,
    use_post: bool,
) -> Tuple[float, float, Vec3, Vec3, Vec3]:
    """Compute rigid-origami fold angles `(theta, alpha)` and unit ridge directions `(e_cd, e_be, e_de)`.

    Local 5-face `(du, dv)` coordinate layout around canonical squash vertex `(vx, vy)`:
      - `A`: stationary lower layer (`du <= 0` or `dv >= 0`) resting in `lw = 0`.
      - `B`: stationary upper pocket flap hinged along `du = 0` that lifts by angle `alpha` (`e_be`).
      - `C`: moving corner sector (`dv <= 0, du + dv >= 0`) folding by angle `theta` across crease `AC` (`dv = 0` ray), with moving ridge `CD` along `e_cd`.
      - `D`, `E`: triangle gussets (`du >= 0, du + dv <= 0`) sharing the moving valley/mountain ridge `e_de`.
    During `[0, _SQUASH_T_OPEN]`, `B` swings clear to `_SQUASH_OPEN_RAD`; afterwards `theta` folds `0 -> pi`
    while `_SQUASH_ARC_RAD` holds `tan(alpha) > sin(theta)` until flat, keeping `B` clear of `C/D/E`.
    When active, `e_de` solves `e_de · e_cd = e_de · e_be = 1/sqrt(2)` and `|e_de| = 1` via spherical
    intersection `sym_coeff * (e_cd + e_be) + perp_coeff * (e_cd x e_be)`.
    """
    inv_s2 = 1.0 / math.sqrt(2.0)
    if is_flat:
        theta = math.pi if use_post else 0.0
        alpha = 0.0
    elif t <= _SQUASH_T_OPEN:
        u = t / _SQUASH_T_OPEN
        su = u * u * (3.0 - 2.0 * u)
        theta = 0.0
        alpha = _SQUASH_OPEN_RAD * su
    else:
        u = (t - _SQUASH_T_OPEN) / (1.0 - _SQUASH_T_OPEN)
        su = 0.5 * (1.0 - math.cos(math.pi * u))
        theta = math.pi * su
        alpha = _SQUASH_OPEN_RAD * (1.0 - su) + _SQUASH_ARC_RAD * math.sin(math.pi * su)

    e_cd: Vec3 = (inv_s2, -math.cos(theta) * inv_s2, math.sin(theta) * inv_s2)
    e_be: Vec3 = (math.cos(alpha) * inv_s2, -inv_s2, math.sin(alpha) * inv_s2)
    if is_flat:
        e_de: Vec3 = (1.0, 0.0, 0.0) if use_post else (0.0, -1.0, 0.0)
    elif t <= _SQUASH_T_OPEN:
        e_de = (0.0, -1.0, 0.0)
    else:
        dot_cb = e_cd[0] * e_be[0] + e_cd[1] * e_be[1] + e_cd[2] * e_be[2]
        cross_cb = (
            e_cd[1] * e_be[2] - e_cd[2] * e_be[1],
            e_cd[2] * e_be[0] - e_cd[0] * e_be[2],
            e_cd[0] * e_be[1] - e_cd[1] * e_be[0],
        )
        cross_sq = (
            cross_cb[0] * cross_cb[0] + cross_cb[1] * cross_cb[1] + cross_cb[2] * cross_cb[2]
        )
        sym_coeff = inv_s2 / max(1e-9, 1.0 + dot_cb)
        perp_sq = max(0.0, 1.0 - sym_coeff * sym_coeff * (2.0 + 2.0 * dot_cb))
        perp_coeff = math.sqrt(perp_sq / cross_sq) if cross_sq > 1e-12 else 0.0
        e_de = (
            sym_coeff * (e_cd[0] + e_be[0]) + perp_coeff * cross_cb[0],
            sym_coeff * (e_cd[1] + e_be[1]) + perp_coeff * cross_cb[1],
            sym_coeff * (e_cd[2] + e_be[2]) + perp_coeff * cross_cb[2],
        )

    return (theta, alpha, e_cd, e_be, e_de)


def _solve_squash_3d(
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    moving_set: Set[int],
    h_pre: Dict[int, int],
    h_post: Dict[int, int],
    gx_fn: Callable[[int], float],
    gy_fn: Callable[[int], float],
    z_pre_fn: Callable[[TriangleState], int],
    z_post_fn: Callable[[TriangleState], int],
    progress_t: float,
    ease_s: float,
    sin_progress: float,
    layer_step: float,
    base_hover: float,
) -> Optional[MultiCreaseSolveResult]:
    """Compute exact 5-face rigid-origami 3D kinematics for a corner pocket squash fold."""
    from .engine import _d4_apply_pt

    if step.fold_type != "squash":
        return None
    cp = step.compound_params
    if not cp or "vx" not in cp or "vy" not in cp:
        return None

    gw = design.grid_w
    gh = design.grid_h
    sub = max(1, design.subgrid)
    num_tris = len(pre_state)
    if num_tris == 0:
        return None

    stat_z_vals = {z_pre_fn(pre_state[tid]) for tid in range(num_tris) if tid not in moving_set}
    if len(stat_z_vals) != 2:
        return None
    z0, z1 = tuple(stat_z_vals)
    mov_zpost_by_pre: Dict[int, Set[int]] = {z0: set(), z1: set()}
    for tid in moving_set:
        zp = z_pre_fn(pre_state[tid])
        if zp not in mov_zpost_by_pre:
            return None
        mov_zpost_by_pre[zp].add(z_post_fn(post_state[tid]))
    # Face E moves as a single flat sheet from B's z_pre -> 1 distinct z_post;
    # Faces C and D originate on A's z_pre and land at 2 distinct z_post heights.
    if len(mov_zpost_by_pre[z0]) == 1 and len(mov_zpost_by_pre[z1]) == 2:
        z_B_pre, z_A_pre = z0, z1
    elif len(mov_zpost_by_pre[z1]) == 1 and len(mov_zpost_by_pre[z0]) == 2:
        z_B_pre, z_A_pre = z1, z0
    else:
        return None

    e_tids = [tid for tid in moving_set if z_pre_fn(pre_state[tid]) == z_B_pre]
    z_E_post = z_post_fn(post_state[e_tids[0]])
    a_tids = [tid for tid in range(num_tris) if tid not in moving_set and z_pre_fn(pre_state[tid]) == z_A_pre]
    b_tids = [tid for tid in range(num_tris) if tid not in moving_set and z_pre_fn(pre_state[tid]) == z_B_pre]
    d_tids = [
        tid
        for tid in moving_set
        if z_pre_fn(pre_state[tid]) == z_A_pre and z_post_fn(post_state[tid]) == z_E_post
    ]
    c_tids = [
        tid
        for tid in moving_set
        if z_pre_fn(pre_state[tid]) == z_A_pre and z_post_fn(post_state[tid]) != z_E_post
    ]
    if not (a_tids and b_tids and c_tids and d_tids and e_tids):
        return None
    if len(a_tids) + len(b_tids) + len(c_tids) + len(d_tids) + len(e_tids) != num_tris:
        return None

    z_A_post = z_post_fn(post_state[a_tids[0]])
    z_B_post = z_post_fn(post_state[b_tids[0]])
    if z_B_post == z_A_post:
        return None
    z_dir = 1.0 if z_B_post > z_A_post else -1.0

    tr = bool(cp.get("transpose", False))
    fx = bool(cp.get("flip_x", False))
    fy = bool(cp.get("flip_y", False))
    vx = int(cp["vx"])  # type: ignore[arg-type]
    vy = int(cp["vy"])  # type: ignore[arg-type]
    sim_w = gw * sub
    sim_h = gh * sub
    cw, ch = (sim_h, sim_w) if tr else (sim_w, sim_h)

    def _map_canon(cx_s: int, cy_s: int) -> Vec2:
        x2, y2 = _d4_apply_pt(2 * cx_s, 2 * cy_s, 2 * cw, tr, fx, fy, max_y=2 * ch)
        return (gx_fn(x2), gy_fn(y2))

    vx_w, vy_w = _map_canon(vx, vy)
    pu_x, pu_y = _map_canon(vx + 1, vy)
    pv_x, pv_y = _map_canon(vx, vy + 1)
    eu_raw_x, eu_raw_y = pu_x - vx_w, pu_y - vy_w
    ev_raw_x, ev_raw_y = pv_x - vx_w, pv_y - vy_w
    eu_m = math.hypot(eu_raw_x, eu_raw_y)
    ev_m = math.hypot(ev_raw_x, ev_raw_y)
    if eu_m < 1e-6 or ev_m < 1e-6:
        return None
    eu_x, eu_y = eu_raw_x / eu_m, eu_raw_y / eu_m
    ev_x, ev_y = ev_raw_x / ev_m, ev_raw_y / ev_m

    face_of: List[str] = [""] * num_tris
    for tid in a_tids:
        face_of[tid] = "A"
    for tid in b_tids:
        face_of[tid] = "B"
    for tid in c_tids:
        face_of[tid] = "C"
    for tid in d_tids:
        face_of[tid] = "D"
    for tid in e_tids:
        face_of[tid] = "E"

    du_all: List[Tuple[float, float, float]] = []
    dv_all: List[Tuple[float, float, float]] = []
    c_u_max = 0.0
    d_u_max = 0.0
    e_u_max = 0.0
    for tid in range(num_tris):
        dus: List[float] = []
        dvs: List[float] = []
        face = face_of[tid]
        for vx2, vy2 in pre_state[tid].verts_2x:
            px, py = gx_fn(vx2), gy_fn(vy2)
            du = (px - vx_w) * eu_x + (py - vy_w) * eu_y
            dv = (px - vx_w) * ev_x + (py - vy_w) * ev_y
            if face != "A" and du < -1e-6:
                return None
            if face in ("C", "D", "E") and dv > 1e-6:
                return None
            if face in ("D", "E") and (du + dv) > 1e-6:
                return None
            if face == "C" and du > c_u_max:
                c_u_max = du
            if face == "D" and du > d_u_max:
                d_u_max = du
            if face == "E" and du > e_u_max:
                e_u_max = du
            dus.append(du)
            dvs.append(dv)
        du_all.append((dus[0], dus[1], dus[2]))
        dv_all.append((dvs[0], dvs[1], dvs[2]))

    t = max(0.0, min(1.0, progress_t))
    is_flat = sin_progress < 1e-6
    use_post = t >= 0.5
    s2 = math.sqrt(2.0)
    theta, alpha, e_cd, e_be, e_de = _squash_kinematics_schedule(t, is_flat, use_post)
    c_th, s_th = math.cos(theta), math.sin(theta)
    c_al, s_al = math.cos(alpha), math.sin(alpha)

    rank_of: List[float] = [0.0] * num_tris
    for tid in range(num_tris):
        rank_of[tid] = (
            float(h_post[tid] if use_post else h_pre[tid])
            if is_flat
            else ((1.0 - ease_s) * h_pre[tid] + ease_s * h_post[tid])
        )
    if not is_flat:
        # Hold the entire lifted flap B above/below D's active rest rank while open
        # so D cannot pierce B or invert painter order in late fold steps, while
        # relaxing smoothly to h_pre/h_post as alpha closes to 0 at endpoints.
        u_b = min(1.0, max(0.0, alpha / max(1e-6, 0.012 * _SQUASH_OPEN_RAD)))
        b_open_w = u_b * u_b * (3.0 - 2.0 * u_b)
        if b_open_w > 0.0:
            if z_dir > 0.0:
                b_rank_floor = max(rank_of[tid] for tid in d_tids) + 1.0
                for tid in b_tids:
                    if rank_of[tid] < b_rank_floor:
                        rank_of[tid] += b_open_w * (b_rank_floor - rank_of[tid])
            else:
                b_rank_cap = min(rank_of[tid] for tid in d_tids) - 1.0
                for tid in b_tids:
                    if rank_of[tid] > b_rank_cap:
                        rank_of[tid] += b_open_w * (b_rank_cap - rank_of[tid])

    raw_verts: List[Tuple[Vec3, Vec3, Vec3]] = []
    min_z = base_hover
    for tid in range(num_tris):
        face = face_of[tid]
        z_rest = base_hover + rank_of[tid] * layer_step
        pts: List[Vec3] = []
        dus, dvs = du_all[tid], dv_all[tid]
        for k in range(3):
            du, dv = dus[k], dvs[k]
            if face == "A":
                lu, lv, lw = du, dv, 0.0
            elif face == "B":
                lu, lv, lw = du * c_al, dv, du * s_al
            elif face == "C":
                lu, lv, lw = du, dv * c_th, -dv * s_th
            elif face == "D":
                len_diag, len_hinge = s2 * du, -(du + dv)
                lu = len_diag * e_cd[0] + len_hinge * e_de[0]
                lv = len_diag * e_cd[1] + len_hinge * e_de[1]
                lw = len_diag * e_cd[2] + len_hinge * e_de[2]
            else:
                len_diag, len_hinge = s2 * du, -(du + dv)
                lu = len_diag * e_be[0] + len_hinge * e_de[0]
                lv = len_diag * e_be[1] + len_hinge * e_de[1]
                lw = len_diag * e_be[2] + len_hinge * e_de[2]
            pz = z_rest + lw * z_dir
            if (not is_flat) and z_dir < 0.0 and pz < min_z:
                min_z = pz
            pts.append((vx_w + lu * eu_x + lv * ev_x, vy_w + lu * eu_y + lv * ev_y, pz))
        raw_verts.append((pts[0], pts[1], pts[2]))

    z_lift = (base_hover - min_z) if ((not is_flat) and z_dir < 0.0 and min_z < base_hover) else 0.0
    out_tris: List[MultiCreaseTriResult] = []
    mov_pts: List[Vec3] = []
    for tid in range(num_tris):
        face = face_of[tid]
        rank = rank_of[tid]
        p0, p1, p2 = raw_verts[tid]
        pts3: Tuple[Vec3, Vec3, Vec3] = (
            (p0[0], p0[1], p0[2] + z_lift),
            (p1[0], p1[1], p1[2] + z_lift),
            (p2[0], p2[1], p2[2] + z_lift),
        )
        if is_flat:
            draw_pass = 1
            pocket_side = 0
            is_lifted = False
            normal: Vec3 = (0.0, 0.0, 1.0)
            plane_offset = pts3[0][2]
        else:
            if face == "A":
                draw_pass = 1
                pocket_side = 0
                is_lifted = False
            elif face == "B":
                draw_pass = 4 if z_dir > 0.0 else -1
                pocket_side = 1 if z_dir > 0.0 else -1
                is_lifted = z_dir > 0.0
            else:
                draw_pass = 2 if z_dir > 0.0 else 0
                pocket_side = 0
                is_lifted = False
            normal = _v_norm(_v_cross(_v_sub(pts3[1], pts3[0]), _v_sub(pts3[2], pts3[0])))
            if normal[2] < 0.0:
                normal = (-normal[0], -normal[1], -normal[2])
            cent = (
                (pts3[0][0] + pts3[1][0] + pts3[2][0]) / 3.0,
                (pts3[0][1] + pts3[1][1] + pts3[2][1]) / 3.0,
                (pts3[0][2] + pts3[1][2] + pts3[2][2]) / 3.0,
            )
            plane_offset = _v_dot(cent, normal)
        out_tris.append(
            MultiCreaseTriResult(
                verts_3d=pts3,
                draw_pass=draw_pass,
                stack_rank=float(rank),
                plane_normal=normal,
                plane_offset=plane_offset,
                is_lifted_pocket=is_lifted,
                pocket_side=pocket_side,
            )
        )
        if tid in moving_set:
            mov_pts.extend(pts3)

    cd_len = s2 * d_u_max
    be_len = s2 * e_u_max
    z_ac = base_hover + max(rank_of[tid] for tid in c_tids) * layer_step + z_lift + 0.03
    z_cd = base_hover + max(rank_of[tid] for tid in d_tids) * layer_step + z_lift + 0.03
    z_be = base_hover + max(rank_of[tid] for tid in b_tids) * layer_step + z_lift + 0.03
    pol_v = "V" if z_dir > 0.0 else "M"
    pol_m = "M" if z_dir > 0.0 else "V"

    def _to_w(lu: float, lv: float, lw: float, zb: float) -> Vec3:
        return (vx_w + lu * eu_x + lv * ev_x, vy_w + lu * eu_y + lv * ev_y, zb + lw * z_dir)

    creases: List[Tuple[Vec3, Vec3, str]] = [
        (_to_w(0.0, 0.0, 0.0, z_ac), _to_w(c_u_max, 0.0, 0.0, z_ac), pol_v),
        (_to_w(0.0, 0.0, 0.0, z_cd), _to_w(cd_len * e_cd[0], cd_len * e_cd[1], cd_len * e_cd[2], z_cd), pol_m),
        (_to_w(0.0, 0.0, 0.0, z_be), _to_w(be_len * e_be[0], be_len * e_be[1], be_len * e_be[2], z_be), pol_m),
    ]
    return MultiCreaseSolveResult(
        tris=out_tris,
        moving_pts=mov_pts,
        hover_lift=0.0,
        coarse_creases_3d=creases,
    )


def _corridor_pre_scale(t: float) -> float:
    # Irrational spacing keeps inverted integer ranks from tying at midpoint.
    u = min(1.0, t / _MC_CORRIDOR_ENTRY_END)
    return 1 - (1 - _MC_CORRIDOR_PRE_SCALE) * u * u * (3 - 2 * u)


def _sink_receiver_map(
    chords: Iterable[Tuple[Vec2, Vec2]], angle: float, side: int, sub: int,
) -> Callable[[Vec3], Vec3]:
    """Tilt the receiving strip about the sink hinge, easing back to flat beyond the tip."""
    # The longest reflection chord gives the inward normal, a point on
    # the hinge and the full insertion depth, including in underside view.
    (x, y), (ex, ey) = max(chords, key=lambda pair: math.dist(*pair))
    length = math.hypot(ex - x, ey - y)
    if length == 0:
        def noop(pt: Vec3) -> Vec3:
            return pt

        noop.strip_normal = None  # type: ignore[attr-defined]
        noop.in_strip = lambda _verts: False  # type: ignore[attr-defined]
        return noop
    nx, ny = (ex - x) / length, (ey - y) / length
    depth = length / 2
    # Turn the tangent by at most 15 degrees per mesh row. Integrating
    # unit tangents preserves strip length and moves the far sheet rigidly.
    pitch = max(abs(nx), abs(ny)) / sub
    reach = math.ceil(depth / pitch - 1e-9) * pitch
    bands = [(reach, math.cos(angle) - 1, side * math.sin(angle))]
    for j in range(5, 0, -1):
        a = angle * j / 6
        bands.append((pitch, math.cos(a) - 1, side * math.sin(a)))

    def bend(pt: Vec3) -> Vec3:
        px, py, pz = pt
        remaining = (px - x) * nx + (py - y) * ny - depth
        shift = 0.0
        for width, dx, dz in bands:
            if remaining <= 0:
                break
            run = min(width, remaining)
            shift += run * dx
            pz += run * dz
            remaining -= run
        return px + shift * nx, py + shift * ny, pz

    def in_strip(verts: Iterable[Vec3]) -> bool:
        rem_min = math.inf
        rem_max = -math.inf
        for px, py, _ in verts:
            rem = (px - x) * nx + (py - y) * ny - depth
            if rem < rem_min:
                rem_min = rem
            if rem > rem_max:
                rem_max = rem
        return rem_min >= -1e-9 and rem_max <= reach + 1e-9 and rem_max > 1e-9

    # Rotated +Z stack normal for the rigid Band-0 receiving strip.
    bend.strip_normal = (  # type: ignore[attr-defined]
        -side * math.sin(angle) * nx,
        -side * math.sin(angle) * ny,
        math.cos(angle),
    )
    bend.in_strip = in_strip  # type: ignore[attr-defined]
    return bend


def _solve_multi_crease_3d(
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    moving_ids: Sequence[int],
    h_pre: Dict[int, int],
    h_post: Dict[int, int],
    gx_fn: Callable[[int], float],
    gy_fn: Callable[[int], float],
    progress_t: float,
    ease_s: float,
    sin_progress: float,
    layer_step: float,
    base_hover: float,
    z_post_fn: Optional[Callable[[TriangleState], int]] = None,
    z_pre_fn: Optional[Callable[[TriangleState], int]] = None,
    is_cp_collapse: bool = False,
    corridor_miter: bool = False,
    staged_strip: bool = False,
    strip_waypoints: dict[str, list[list[tuple[int, int]]]] | None = None,
    is_sink: bool = False,
    fold_type: str = "",
    swivel_sides: Sequence[int] | None = None,
) -> MultiCreaseSolveResult:
    """Compute 3D triangle geometry and layering metadata for multi-crease collapses.

    Initializes moving faces along exact analytic `+Z` reflection/rotation arcs anchored at
    rest height `base_hover` (or `-Z` arches for flaps that tuck below the stationary base),
    merges same-layer physical seams with a canonical Union-Find, opens overhanging stationary
    pockets (`mc_lifted_set` / `mc_lowered_set`) for non-CP multi-crease folds, and refines
    unpinned vertices via deterministic sorted Position-Based Dynamics (PBD) edge-length,
    fold-pair, co-located moving-vs-moving, and local per-vertex Z-side separation constraints.
    """
    from .engine import get_topology

    staged_strip = staged_strip and not corridor_miter
    gw = design.grid_w
    gh = design.grid_h
    sub = max(1, design.subgrid)
    num_tris = len(pre_state)
    moving_set = set(moving_ids)

    if sin_progress < 1e-6:
        use_post = progress_t >= 0.5
        out_tris: List[MultiCreaseTriResult] = []
        mov_pts: List[Vec3] = []
        for ts_pre in pre_state:
            tid = ts_pre.tri_id
            ts = post_state[tid] if use_post else ts_pre
            r = h_post[tid] if use_post else h_pre[tid]
            z = base_hover + r * layer_step
            pts_list = [(gx_fn(vx), gy_fn(vy), z) for vx, vy in ts.verts_2x]
            pts3: Tuple[Vec3, Vec3, Vec3] = (pts_list[0], pts_list[1], pts_list[2])
            out_tris.append(
                MultiCreaseTriResult(
                    verts_3d=pts3,
                    draw_pass=1,
                    stack_rank=float(r),
                    plane_normal=(0.0, 0.0, 1.0),
                    plane_offset=z,
                )
            )
            if tid in moving_set:
                mov_pts.extend(pts3)
        return MultiCreaseSolveResult(tris=out_tris, moving_pts=mov_pts, hover_lift=0.0)

    is_cp_collapse = is_cp_collapse or corridor_miter
    moving_tup = tuple(moving_ids)
    z_pre_eff = z_pre_fn if z_pre_fn is not None else attrgetter("z")
    mc_key = (
        gw,
        gh,
        sub,
        moving_tup,
        fold_type,
        staged_strip,
        gx_fn(0),
        gx_fn(2 * sub),
        gy_fn(0),
        gy_fn(2 * sub),
        bool(is_cp_collapse),
        corridor_miter,
        bool(z_post_fn is not None),
        tuple(design.unfolded_verts_2x(tid) for tid in range(num_tris)),
        tuple(h_pre[tid] for tid in range(num_tris)),
        tuple(h_post[tid] for tid in range(num_tris)),
        tuple((ts.z, ts.nz, ts.verts_2x) for ts in pre_state),
        tuple((ts.z, ts.nz, ts.verts_2x) for ts in post_state),
        (
            tuple(z_pre_eff(ts) for ts in pre_state),
            tuple(z_post_fn(ts) for ts in post_state),
        )
        if z_post_fn is not None
        else None,
    )
    use_cp_monotone = is_cp_collapse and (z_post_fn is not None)
    step_cache = _MC_STEP_CACHE.get(mc_key)
    if step_cache is not None:
        _MC_STEP_CACHE.move_to_end(mc_key)
    else:
        topo = get_topology(gw * sub, gh * sub)
        sorted_topo_edges = sorted((min(t1, t2), max(t1, t2)) for t1, t2 in topo.edges)
        v_pre_all = [[(gx_fn(vx), gy_fn(vy)) for vx, vy in ts.verts_2x] for ts in pre_state]
        unfolded_all = [design.unfolded_verts_2x(tid) for tid in range(num_tris)]

        if use_cp_monotone:
            assert z_post_fn is not None
            hp_eff, hq_eff, zi_pre_of, zi_post_of, cp_step_scale = _cp_monotone_ranks(
                pre_state, post_state, z_pre_eff, z_post_fn, h_pre, h_post, topo
            )
        else:
            hp_eff: Mapping[int, float] = h_pre
            hq_eff: Mapping[int, float] = h_post
            zi_pre_of = []
            zi_post_of = []
            cp_step_scale = 1.0

        motions = _compute_tri_rigid_motions(pre_state, post_state, v_pre_all, gx_fn, gy_fn)
        root_of = _build_same_layer_vertex_roots(num_tris, pre_state, unfolded_all, sorted_topo_edges)

        stat_roots: Set[int] = {
            root_of[tid * 3 + k] for tid in range(num_tris) if tid not in moving_set for k in range(3)
        }

        vkey_of: List[_MCVKey] = []
        for tid in range(num_tris):
            hp_t = zi_pre_of[tid] if use_cp_monotone else h_pre[tid]
            hq_t = zi_post_of[tid] if use_cp_monotone else h_post[tid]
            base_r = tid * 3
            for k in range(3):
                vr = root_of[base_r + k]
                if vr in stat_roots:
                    vkey_of.append((vr, hp_t, hq_t))
                else:
                    vkey_of.append((vr, -1, -1))

        v_tris: Dict[_MCVKey, List[Tuple[int, int]]] = defaultdict(list)
        for tid in moving_ids:
            base_r = tid * 3
            for k in range(3):
                v_tris[vkey_of[base_r + k]].append((tid, k))
        sorted_v_keys = sorted(v_tris.keys())
        pinned: Set[_MCVKey] = {vk for vk in sorted_v_keys if vk[1] >= 0}

        edges: Dict[Tuple[_MCVKey, _MCVKey], float] = {}
        for tid in moving_ids:
            base_r = tid * 3
            vrs = (vkey_of[base_r], vkey_of[base_r + 1], vkey_of[base_r + 2])
            v0 = v_pre_all[tid]
            for k in range(3):
                a_v, b_v = vrs[k], vrs[(k + 1) % 3]
                if a_v == b_v or (a_v in pinned and b_v in pinned):
                    continue
                ek = (a_v, b_v) if a_v < b_v else (b_v, a_v)
                if ek not in edges:
                    edges[ek] = math.hypot(v0[(k + 1) % 3][0] - v0[k][0], v0[(k + 1) % 3][1] - v0[k][1])
        edge_list = sorted(edges.items(), key=lambda kv: kv[0])

        raw_fp: List[Tuple[Tuple[_MCVKey, _MCVKey], int, int]] = []
        for t1, t2 in sorted_topo_edges:
            if pre_state[t1].z != pre_state[t2].z and (t1 in moving_set) and (t2 in moving_set):
                u1, u2 = unfolded_all[t1], unfolded_all[t2]
                b1, b2 = t1 * 3, t2 * 3
                for k1 in range(3):
                    for k2 in range(3):
                        if u1[k1] == u2[k2]:
                            va, vb = vkey_of[b1 + k1], vkey_of[b2 + k2]
                            if va != vb and not (va in pinned and vb in pinned):
                                ek = (va, vb) if va < vb else (vb, va)
                                raw_fp.append((ek, t1, t2))

        stat_set: Set[int] = {tid for tid in range(num_tris) if tid not in moving_set}
        pre_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
        post_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
        for ts in pre_state:
            pre_by_pos[ts.pos_4x].append(ts)
        for ts in post_state:
            post_by_pos[ts.pos_4x].append(ts)
        for lst_p in post_by_pos.values():
            lst_p.sort(key=attrgetter("tri_id"))

        base_z_post: Optional[int] = None
        base_stat_ids: List[int] = []
        below_base_tids: Set[int] = set()
        if z_post_fn is not None:
            stat_z_counts: Dict[int, int] = defaultdict(int)
            for tid in range(num_tris):
                if tid not in moving_set:
                    stat_z_counts[z_post_fn(post_state[tid])] += 1
            if stat_z_counts:
                base_z_post = min(stat_z_counts.keys(), key=lambda z: (-stat_z_counts[z], z))
                base_stat_ids = [
                    tid for tid in range(num_tris)
                    if tid not in moving_set and z_post_fn(post_state[tid]) == base_z_post
                ]
                for tid in moving_ids:
                    zp_t = z_post_fn(post_state[tid])
                    if zp_t < base_z_post:
                        below_base_tids.add(tid)
        base_stat_set = set(base_stat_ids)
        has_below_base = bool(below_base_tids)
        pass_side: List[int] = [-1 if (has_below_base and tid in below_base_tids) else 1 for tid in range(num_tris)]
        if is_cp_collapse and has_below_base:
            cp_groups_init: List[List[int]] = []
            _compute_mc_stack_meta(
                moving_ids, pre_state, motions, hp_eff, hq_eff, 0.5, 1.0, 0.0, out_groups=cp_groups_init
            )
            for grp in cp_groups_init:
                if any(tid not in below_base_tids for tid in grp):
                    for tid in grp:
                        pass_side[tid] = 1

        mc_lifted_set: Set[int] = set()
        mc_lowered_set: Set[int] = set()
        lift_segs: List[Tuple[float, float, float, float]] = []
        low_segs: List[Tuple[float, float, float, float]] = []
        lifted_roots: Set[int] = set()
        lowered_roots: Set[int] = set()
        has_pin_fp_lift = False
        has_pin_fp_low = False
        cp_lift_comp: Dict[int, int] = {}
        cp_low_comp: Dict[int, int] = {}
        cp_lift_segs: List[List[Tuple[float, float, float, float]]] = []
        cp_low_segs: List[List[Tuple[float, float, float, float]]] = []
        cp_lift_hinges: List[Optional[Tuple[float, float, float, float]]] = []
        cp_low_hinges: List[Optional[Tuple[float, float, float, float]]] = []
        cp_lift_root_cid: Dict[int, int] = {}
        cp_low_root_cid: Dict[int, int] = {}
        covered_above_stat: Set[int] = set()
        covered_below_stat: Set[int] = set()
        mov_stat_above_fixed: Dict[int, List[int]] = defaultdict(list)
        mov_stat_below_fixed: Dict[int, List[int]] = defaultdict(list)
        mov_stat_above_lifted: Dict[int, List[int]] = defaultdict(list)
        mov_stat_below_lifted: Dict[int, List[int]] = defaultdict(list)
        mov_stat_above_lowered: Dict[int, List[int]] = defaultdict(list)
        mov_stat_below_lowered: Dict[int, List[int]] = defaultdict(list)
        mm_corner_raw: List[Tuple[_MCVKey, _MCVKey, int, int, float]] = []

        if z_post_fn is not None:
            over_up_seeds: Set[int] = set()
            under_dn_seeds: Set[int] = set()
            for m in moving_ids:
                is_below_m = (pass_side[m] < 0) if is_cp_collapse else (m in below_base_tids)
                zm = z_post_fn(post_state[m])
                for o in post_by_pos[post_state[m].pos_4x]:
                    if o.tri_id in stat_set:
                        zo = z_post_fn(o)
                        if zo < zm:
                            covered_above_stat.add(o.tri_id)
                            if base_z_post is not None and is_below_m:
                                under_dn_seeds.add(o.tri_id)
                        elif zo > zm:
                            covered_below_stat.add(o.tri_id)
                            if base_z_post is not None and not is_below_m:
                                over_up_seeds.add(o.tri_id)

            if base_z_post is not None:
                if over_up_seeds:
                    over_up_seeds -= covered_above_stat
                if under_dn_seeds:
                    under_dn_seeds -= covered_below_stat
                if over_up_seeds:
                    mc_lifted_set = _flood_mc_pocket_layer(
                        over_up_seeds,
                        stat_set,
                        base_stat_set,
                        covered_above_stat,
                        z_pre_eff,
                        pre_state,
                        topo,
                        pre_by_pos,
                        up=True,
                    )
                if under_dn_seeds:
                    mc_lowered_set = _flood_mc_pocket_layer(
                        under_dn_seeds,
                        stat_set,
                        base_stat_set,
                        covered_below_stat,
                        z_pre_eff,
                        pre_state,
                        topo,
                        pre_by_pos,
                        up=False,
                    )
                lifted_roots = {root_of[u * 3 + k] for u in mc_lifted_set for k in range(3)}
                lowered_roots = {root_of[u * 3 + k] for u in mc_lowered_set for k in range(3)}

                if not is_cp_collapse:
                    def _pocket_anchor_segs(pset: Set[int], proots: Set[int], is_lift: bool) -> List[Tuple[float, float, float, float]]:
                        seen_s: Set[Tuple[Tuple[float, float], Tuple[float, float]]] = set()
                        out_s: List[Tuple[float, float, float, float]] = []
                        for u in sorted(pset):
                            for nb, _ in topo.adj[u]:
                                if nb in stat_set and nb not in pset:
                                    u_v, n_v = unfolded_all[u], unfolded_all[nb]
                                    sh = [k for k in range(3) if u_v[k] in n_v]
                                    if len(sh) == 2:
                                        p0, p1 = v_pre_all[u][sh[0]], v_pre_all[u][sh[1]]
                                        sk = (p0, p1) if p0 <= p1 else (p1, p0)
                                        if sk not in seen_s:
                                            seen_s.add(sk)
                                            out_s.append((p0[0], p0[1], p1[0], p1[1]))
                        # Pin shared same-layer corner vertices joining pocket and un-pocketed stationary tris
                        other_stat_roots = {
                            root_of[u * 3 + k] for u in sorted(stat_set - pset) for k in range(3)
                        }
                        for u in sorted(pset):
                            for k in range(3):
                                if root_of[u * 3 + k] in other_stat_roots:
                                    p0 = v_pre_all[u][k]
                                    sk = (p0, p0)
                                    if sk not in seen_s:
                                        seen_s.add(sk)
                                        out_s.append((p0[0], p0[1], p0[0], p0[1]))
                        # Pin crease vertices in pocket roots where moving side mixes/crosses away from pocket side
                        for vk in sorted_v_keys:
                            if vk[1] >= 0 and vk[0] in proots:
                                lst_vk = v_tris[vk]
                                stays_unshifted = (
                                    not all(pass_side[tid] > 0 for tid, _ in lst_vk)
                                    if is_lift
                                    else not all(pass_side[tid] < 0 for tid, _ in lst_vk)
                                )
                                if stays_unshifted:
                                    t0_vk, k0_vk = lst_vk[0]
                                    p0 = v_pre_all[t0_vk][k0_vk]
                                    sk = (p0, p0)
                                    if sk not in seen_s:
                                        seen_s.add(sk)
                                        out_s.append((p0[0], p0[1], p0[0], p0[1]))
                        return out_s

                    if mc_lifted_set:
                        lift_segs = _pocket_anchor_segs(mc_lifted_set, lifted_roots, True)
                    if mc_lowered_set:
                        low_segs = _pocket_anchor_segs(mc_lowered_set, lowered_roots, False)

                    if lifted_roots or lowered_roots:
                        for t1, t2 in sorted_topo_edges:
                            if pre_state[t1].z != pre_state[t2].z and t1 in moving_set and t2 in moving_set:
                                u1, u2 = unfolded_all[t1], unfolded_all[t2]
                                for k1 in range(3):
                                    for k2 in range(3):
                                        if u1[k1] == u2[k2]:
                                            r1, r2 = root_of[t1 * 3 + k1], root_of[t2 * 3 + k2]
                                            if (r1 in stat_roots) and (r2 in stat_roots):
                                                if (r1 in lifted_roots) != (r2 in lifted_roots):
                                                    has_pin_fp_lift = True
                                                if (r1 in lowered_roots) != (r2 in lowered_roots):
                                                    has_pin_fp_low = True
                else:
                    fp_corner_pairs_cp: List[Tuple[int, int, Tuple[float, float], Tuple[float, float]]] = []
                    if lifted_roots or lowered_roots:
                        for t1, t2 in sorted_topo_edges:
                            if pre_state[t1].z != pre_state[t2].z and t1 in moving_set and t2 in moving_set:
                                u1, u2 = unfolded_all[t1], unfolded_all[t2]
                                for k1 in range(3):
                                    for k2 in range(3):
                                        if u1[k1] == u2[k2]:
                                            r1, r2 = root_of[t1 * 3 + k1], root_of[t2 * 3 + k2]
                                            if (r1 in stat_roots) and (r2 in stat_roots):
                                                fp_corner_pairs_cp.append((r1, r2, v_pre_all[t1][k1], v_pre_all[t2][k2]))

                    def _build_cp_pocket_components(
                        pset: Set[int], is_lift: bool
                    ) -> Tuple[
                        Dict[int, int],
                        List[List[Tuple[float, float, float, float]]],
                        List[Optional[Tuple[float, float, float, float]]],
                        Dict[int, int],
                    ]:
                        if not pset:
                            return {}, [], [], {}
                        other_stat_roots = {
                            root_of[u * 3 + k] for u in sorted(stat_set - pset) for k in range(3)
                        }
                        comp_of_tri: Dict[int, int] = {}
                        comps: List[Set[int]] = []
                        for seed_u in sorted(pset):
                            if seed_u in comp_of_tri:
                                continue
                            cid = len(comps)
                            cset: Set[int] = {seed_u}
                            comp_of_tri[seed_u] = cid
                            q = [seed_u]
                            qi = 0
                            while qi < len(q):
                                u = q[qi]
                                qi += 1
                                zu = z_pre_eff(pre_state[u])
                                for nb, _ in topo.adj[u]:
                                    if nb in pset and nb not in cset and z_pre_eff(pre_state[nb]) == zu:
                                        cset.add(nb)
                                        comp_of_tri[nb] = cid
                                        q.append(nb)
                                for o in pre_by_pos[pre_state[u].pos_4x]:
                                    nb = o.tri_id
                                    if nb in pset and nb not in cset:
                                        cset.add(nb)
                                        comp_of_tri[nb] = cid
                                        q.append(nb)
                            comps.append(cset)

                        root_comps: Dict[int, Set[int]] = defaultdict(set)
                        for cid, cset in enumerate(comps):
                            for u in cset:
                                for k in range(3):
                                    root_comps[root_of[u * 3 + k]].add(cid)
                        shared_comp_roots = {r for r, cids in root_comps.items() if len(cids) >= 2}
                        pin_roots_all = other_stat_roots | shared_comp_roots

                        comp_segs: List[List[Tuple[float, float, float, float]]] = []
                        comp_hinges: List[Optional[Tuple[float, float, float, float]]] = []
                        for cset in comps:
                            croots = {root_of[u * 3 + k] for u in cset for k in range(3)}
                            seen_s: Set[Tuple[Tuple[float, float], Tuple[float, float]]] = set()
                            out_s: List[Tuple[float, float, float, float]] = []
                            real_pts: Set[Tuple[float, float]] = set()
                            for u in sorted(cset):
                                for nb, _ in topo.adj[u]:
                                    if nb in stat_set and nb not in cset:
                                        u_v, n_v = unfolded_all[u], unfolded_all[nb]
                                        sh = [k for k in range(3) if u_v[k] in n_v]
                                        if len(sh) == 2:
                                            p0, p1 = v_pre_all[u][sh[0]], v_pre_all[u][sh[1]]
                                            sk = (p0, p1) if p0 <= p1 else (p1, p0)
                                            if sk not in seen_s:
                                                seen_s.add(sk)
                                                out_s.append((p0[0], p0[1], p1[0], p1[1]))
                                                real_pts.add(p0)
                                                real_pts.add(p1)
                            for u in sorted(cset):
                                for k in range(3):
                                    if root_of[u * 3 + k] in pin_roots_all:
                                        p0 = v_pre_all[u][k]
                                        sk = (p0, p0)
                                        if sk not in seen_s:
                                            seen_s.add(sk)
                                            out_s.append((p0[0], p0[1], p0[0], p0[1]))
                                            real_pts.add(p0)
                            for vk in sorted_v_keys:
                                if vk[1] >= 0 and vk[0] in croots:
                                    lst_vk = v_tris[vk]
                                    stays_unshifted = (
                                        not all(pass_side[tid] > 0 for tid, _ in lst_vk)
                                        if is_lift
                                        else not all(pass_side[tid] < 0 for tid, _ in lst_vk)
                                    )
                                    if stays_unshifted:
                                        t0_vk, k0_vk = lst_vk[0]
                                        p0 = v_pre_all[t0_vk][k0_vk]
                                        sk = (p0, p0)
                                        if sk not in seen_s:
                                            seen_s.add(sk)
                                            out_s.append((p0[0], p0[1], p0[0], p0[1]))
                                            real_pts.add(p0)
                            for r1, r2, p_r1, p_r2 in fp_corner_pairs_cp:
                                if (r1 in croots) != (r2 in croots):
                                    p0 = p_r1 if r1 in croots else p_r2
                                    sk = (p0, p0)
                                    if sk not in seen_s:
                                        seen_s.add(sk)
                                        out_s.append((p0[0], p0[1], p0[0], p0[1]))
                                        real_pts.add(p0)
                            for u in sorted(cset):
                                vs_u = v_pre_all[u]
                                for k in range(3):
                                    p0, p1 = vs_u[k], vs_u[(k + 1) % 3]
                                    if p0 in real_pts and p1 in real_pts:
                                        sk = (p0, p1) if p0 <= p1 else (p1, p0)
                                        if sk not in seen_s:
                                            seen_s.add(sk)
                                            out_s.append((p0[0], p0[1], p1[0], p1[1]))

                            hl: Optional[Tuple[float, float, float, float]] = None
                            if len(real_pts) >= 2:
                                pts_l = sorted(real_pts)
                                p0, p1 = pts_l[0], pts_l[-1]
                                L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                                if L > 1e-6:
                                    nx = -(p1[1] - p0[1]) / L
                                    ny = (p1[0] - p0[0]) / L
                                    if all(abs((p[0] - p0[0]) * nx + (p[1] - p0[1]) * ny) < 1e-6 for p in pts_l):
                                        mn = math.inf
                                        mx = -math.inf
                                        for u in cset:
                                            for vx, vy in v_pre_all[u]:
                                                sd = (vx - p0[0]) * nx + (vy - p0[1]) * ny
                                                if sd < mn:
                                                    mn = sd
                                                if sd > mx:
                                                    mx = sd
                                        if mn >= -1e-6 and mx > 1e-6:
                                            hl = (p0[0], p0[1], nx, ny)
                                        elif mx <= 1e-6 and mn < -1e-6:
                                            hl = (p0[0], p0[1], -nx, -ny)
                            comp_segs.append(out_s)
                            comp_hinges.append(hl)

                        root_to_cid: Dict[int, int] = {
                            r: next(iter(cids))
                            for r, cids in root_comps.items()
                            if len(cids) == 1
                        }
                        return comp_of_tri, comp_segs, comp_hinges, root_to_cid

                    if mc_lifted_set:
                        cp_lift_comp, cp_lift_segs, cp_lift_hinges, cp_lift_root_cid = _build_cp_pocket_components(
                            mc_lifted_set, True
                        )
                    if mc_lowered_set:
                        cp_low_comp, cp_low_segs, cp_low_hinges, cp_low_root_cid = _build_cp_pocket_components(
                            mc_lowered_set, False
                        )

            seen_mm: Set[Tuple[int, int]] = set()
            for m in moving_ids:
                zm = z_post_fn(post_state[m])
                for o in post_by_pos[post_state[m].pos_4x]:
                    ot = o.tri_id
                    if ot in stat_set:
                        zo = z_post_fn(o)
                        if zo > zm:
                            if ot in mc_lifted_set:
                                mov_stat_above_lifted[m].append(ot)
                            elif ot in mc_lowered_set:
                                mov_stat_above_lowered[m].append(ot)
                            else:
                                mov_stat_above_fixed[m].append(ot)
                        elif zo < zm:
                            if ot in mc_lowered_set:
                                mov_stat_below_lowered[m].append(ot)
                            elif ot in mc_lifted_set:
                                mov_stat_below_lifted[m].append(ot)
                            else:
                                mov_stat_below_fixed[m].append(ot)
                    elif ot != m:
                        zm2 = z_post_fn(o)
                        if zm < zm2 and (m, ot) not in seen_mm:
                            seen_mm.add((m, ot))
                            dh = (
                                max(cp_step_scale, hq_eff[ot] - hq_eff[m])
                                if use_cp_monotone
                                else float(max(1, h_post[ot] - h_post[m]))
                            )
                            v1p = post_state[m].verts_2x
                            v2p = post_state[ot].verts_2x
                            for k1 in range(3):
                                p_v = v1p[k1]
                                k2 = v2p.index(p_v) if p_v in v2p else -1
                                if k2 < 0:
                                    continue
                                vk1 = vkey_of[m * 3 + k1]
                                vk2 = vkey_of[ot * 3 + k2]
                                if vk1 == vk2 or (vk1 in pinned and vk2 in pinned):
                                    continue
                                mm_corner_raw.append((vk1, vk2, m, ot, dh))

        # Within one cell opposite corners have the cell center as midpoint.
        # Across a cell boundary, the two centers and the two shared corners
        # have the same midpoint. These affine relations survive a rigid fold.
        panels: List[_MCPanel] = []
        neighbors = defaultdict(list)
        stiffness = _MC_CP_PANEL_STIFFNESS if is_cp_collapse else _MC_PANEL_STIFFNESS
        if corridor_miter:
            stiffness = _MC_CORRIDOR_PANEL_STIFFNESS
        elif is_cp_collapse and (mc_lifted_set or mc_lowered_set):
            stiffness = _MC_POCKET_PANEL_STIFFNESS
        for i, j in sorted_topo_edges:
            if i not in moving_set or j not in moving_set:
                continue
            # Different starting layers or relative motions indicate a crease.
            if pre_state[i].z != pre_state[j].z or motions[i] != motions[j]:
                continue
            neighbors[i].append(j)
            neighbors[j].append(i)
            u, v = unfolded_all[i], unfolded_all[j]
            a = vkey_of[3 * i + next(k for k in range(3) if u[k] not in v)]
            b = vkey_of[3 * j + next(k for k in range(3) if v[k] not in u)]
            radial = u[2] == v[2]
            if radial:
                c = d = vkey_of[3 * i + 2]
                terms = [(a, 1), (b, 1), (c, -2)]
            else:
                c, d = vkey_of[3 * i], vkey_of[3 * i + 1]
                terms = [(a, 1), (b, 1), (c, -1), (d, -1)]
            # Project the midpoint error using only mobile nodes.
            free = [(node, w) for node, w in terms if node not in pinned]
            denom = sum(w * w for _, w in free)
            if denom:
                # c and h span the hinge. For a radial edge c == d is
                # the cell center, so retain its shared corner separately.
                h = vkey_of[3 * i + (0 if u[0] in v else 1)] if radial else d
                panels.append(_MCPanel(
                    a=a, b=b, c=c, d=d, h=h,
                    free=[(node, w / denom * stiffness) for node, w in free],
                ))

        # A root can have several render ranks. Only the stationary
        # triangles in the same incoming layer define its hinge height.
        hinge_refs = defaultdict(list)
        if not is_cp_collapse and not has_below_base and not mc_lifted_set and not mc_lowered_set:
            for i in sorted(stat_set):
                for k in range(3):
                    root, rank, _ = vkey_of[3 * i + k]
                    hinge_refs[root, rank].append(i)

        faces = _rigid_faces(neighbors, vkey_of, v_pre_all, pinned)
        mechanism = None
        if (fold_type in ("swivel", "waterbomb", "twist", "miter_squash") and not corridor_miter) or staged_strip:
            mechanism = _panel_motion(panels, faces, pinned, v_tris, v_pre_all, post_state)
        miter_stages = None
        if mechanism is not None and fold_type == "miter_squash" and not staged_strip:
            upper_m = {(pre_state[i].pos_4x, post_state[i].pos_4x) for i in moving_ids if pass_side[i] > 0}
            joined_m = any((pre_state[i].pos_4x, post_state[i].pos_4x) in upper_m for i in moving_ids if pass_side[i] < 0)
            deep_m = any(
                math.dist(a, b) > sub * min(gw, gh)
                for i in moving_ids for a, b in zip(pre_state[i].verts_2x, post_state[i].verts_2x)
            )
            sum_ps_m = sum(pass_side[i] for i in moving_ids)
            mov_under_stat_m = False
            if joined_m and z_post_fn is not None:
                stat_max_m: Dict[Tuple[int, int], int] = {}
                mov_max_m: Dict[Tuple[int, int], int] = {}
                for i in range(num_tris):
                    p4 = post_state[i].pos_4x
                    zv = z_post_fn(post_state[i])
                    if i not in moving_set:
                        if p4 not in stat_max_m or zv > stat_max_m[p4]:
                            stat_max_m[p4] = zv
                    else:
                        if p4 not in mov_max_m or zv > mov_max_m[p4]:
                            mov_max_m[p4] = zv
                top_stat_m = 0
                top_mov_m = 0
                for p4, m_max in mov_max_m.items():
                    s_max = stat_max_m.get(p4)
                    if s_max is not None:
                        if s_max > m_max:
                            top_stat_m += 1
                        else:
                            top_mov_m += 1
                if top_stat_m > top_mov_m:
                    mov_under_stat_m = True
            below_m = (
                joined_m
                and (sum_ps_m < 0 or mov_under_stat_m)
                and (deep_m or all(
                    math.dist(a, b) <= 4 * sub * _MC_BELOW_LIFT_MAX_FRAC * max(gw, gh)
                    for i in moving_ids
                    for a, b in zip(pre_state[i].verts_2x, post_state[i].verts_2x)
                ))
            )
            stage_dir_m = -1 if (below_m or (not joined_m and sum_ps_m < 0)) else 1
            miter_stages = _build_miter_stages(
                topo, pre_state, post_state, moving_ids, moving_set, pass_side,
                z_post_fn if z_post_fn is not None else attrgetter("z"), stage_dir_m,
            )
            if miter_stages is not None:
                miter_stages["stage_dir"] = stage_dir_m
        step_cache = {
            "mechanism": mechanism,
            "miter_stages": miter_stages,
            "hinge_refs": hinge_refs,
            "v_pre_all": v_pre_all,
            "hp_eff": hp_eff,
            "hq_eff": hq_eff,
            "cp_step_scale": cp_step_scale,
            "motions": motions,
            "vkey_of": vkey_of,
            "v_tris": v_tris,
            "sorted_v_keys": sorted_v_keys,
            "pinned": pinned,
            "panels": panels,
            "faces": faces,
            "edge_list": edge_list,
            "raw_fp": raw_fp,
            "has_below_base": has_below_base,
            "below_base_tids": below_base_tids,
            "pass_side": pass_side,
            "mc_lifted_set": mc_lifted_set,
            "mc_lowered_set": mc_lowered_set,
            "lift_segs": lift_segs,
            "low_segs": low_segs,
            "lifted_roots": lifted_roots,
            "lowered_roots": lowered_roots,
            "has_pin_fp_lift": has_pin_fp_lift,
            "has_pin_fp_low": has_pin_fp_low,
            "cp_lift_comp": cp_lift_comp,
            "cp_low_comp": cp_low_comp,
            "cp_lift_segs": cp_lift_segs,
            "cp_low_segs": cp_low_segs,
            "cp_lift_hinges": cp_lift_hinges,
            "cp_low_hinges": cp_low_hinges,
            "cp_lift_root_cid": cp_lift_root_cid,
            "cp_low_root_cid": cp_low_root_cid,
            "mov_stat_above_fixed": mov_stat_above_fixed,
            "mov_stat_below_fixed": mov_stat_below_fixed,
            "mov_stat_above_lifted": mov_stat_above_lifted,
            "mov_stat_below_lifted": mov_stat_below_lifted,
            "mov_stat_above_lowered": mov_stat_above_lowered,
            "mov_stat_below_lowered": mov_stat_below_lowered,
            "mm_corner_raw": mm_corner_raw,
        }
        _MC_STEP_CACHE[mc_key] = step_cache
        _MC_STEP_CACHE.move_to_end(mc_key)
        while len(_MC_STEP_CACHE) > _MAX_MC_STEP_CACHE:
            _MC_STEP_CACHE.popitem(last=False)

    v_pre_all = step_cache["v_pre_all"]
    hp_eff = step_cache["hp_eff"]
    if corridor_miter:
        scale = _corridor_pre_scale(progress_t)
        hp_eff = {i: h * scale for i, h in hp_eff.items()}
    hq_eff = step_cache["hq_eff"]
    cp_step_scale = step_cache["cp_step_scale"]
    motions = step_cache["motions"]
    vkey_of = step_cache["vkey_of"]
    v_tris = step_cache["v_tris"]
    sorted_v_keys = step_cache["sorted_v_keys"]
    pinned = step_cache["pinned"]
    edge_list = step_cache["edge_list"]
    raw_fp = step_cache["raw_fp"]
    has_below_base = step_cache["has_below_base"]
    below_base_tids = step_cache["below_base_tids"]
    pass_side = list(step_cache["pass_side"])
    mc_lifted_set = step_cache["mc_lifted_set"]
    mc_lowered_set = step_cache["mc_lowered_set"]
    lift_segs = step_cache["lift_segs"]
    low_segs = step_cache["low_segs"]
    lifted_roots = step_cache["lifted_roots"]
    lowered_roots = step_cache["lowered_roots"]
    has_pin_fp_lift = step_cache["has_pin_fp_lift"]
    has_pin_fp_low = step_cache["has_pin_fp_low"]
    cp_lift_comp = step_cache["cp_lift_comp"]
    cp_low_comp = step_cache["cp_low_comp"]
    cp_lift_segs = step_cache["cp_lift_segs"]
    cp_low_segs = step_cache["cp_low_segs"]
    cp_lift_hinges = step_cache["cp_lift_hinges"]
    cp_low_hinges = step_cache["cp_low_hinges"]
    cp_lift_root_cid = step_cache["cp_lift_root_cid"]
    cp_low_root_cid = step_cache["cp_low_root_cid"]
    mov_stat_above_fixed = step_cache["mov_stat_above_fixed"]
    mov_stat_below_fixed = step_cache["mov_stat_below_fixed"]
    mov_stat_above_lifted = step_cache["mov_stat_above_lifted"]
    mov_stat_below_lifted = step_cache["mov_stat_below_lifted"]
    mov_stat_above_lowered = step_cache["mov_stat_above_lowered"]
    mov_stat_below_lowered = step_cache["mov_stat_below_lowered"]
    mm_corner_raw = step_cache["mm_corner_raw"]

    def _vkey(tid: int, k: int) -> _MCVKey:
        return vkey_of[tid * 3 + k]

    # A reflected packet with one common hinge can follow a single arc.
    # Leave mixed motions and opposing passes to the general solver.
    sink_arc = False
    sink_weight = 0.0
    if is_sink and moving_ids and (mc_lifted_set or mc_lowered_set):
        first = moving_ids[0]
        (a, b, c, dd), (tx, ty) = motions[first]
        sink_arc = (
            a * dd - b * c == -1 and (1 + a) * tx + b * ty == 0 and c * tx + (1 + dd) * ty == 0
            and all(motions[i] == motions[first] and pass_side[i] == pass_side[first] for i in moving_ids)
        )
    rank_mix = ease_s
    swivel_h_eff: Optional[List[float]] = None
    swivel_s0_view: Dict[_MCVKey, int] = {}
    swivel_s1_hinge: Dict[int, Tuple[int, float, int]] = {}
    swivel_cover_hinge: Dict[int, Tuple[int, float, int]] = {}
    swivel_stat_tid: Optional[int] = None
    swivel_inner_ax: int = -1
    if swivel_sides and strip_waypoints:
        stat_z_counts: Dict[int, int] = defaultdict(int)
        for i in range(num_tris):
            if i not in moving_set:
                stat_z_counts[post_state[i].z] += 1
        dom_stat_z = max(stat_z_counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        swivel_stat_tid = next(
            i for i in range(num_tris) if i not in moving_set and post_state[i].z == dom_stat_z
        )
        stat_hq = hq_eff[swivel_stat_tid]
        swivel_view = -1 if gx_fn(0) > gx_fn(2) else 1
        m0_tids: List[int] = []
        m0_only_tids: List[int] = []
        m1_set: Set[int] = set()
        s1_groups: Dict[Tuple[int, float], List[int]] = defaultdict(list)
        s1_by_pos: Dict[Tuple[int, int], List[Tuple[int, int, float, int]]] = defaultdict(list)
        for i in moving_ids:
            v0 = pre_state[i].verts_2x
            v1 = strip_waypoints[str(i)][0]
            v2 = post_state[i].verts_2x
            is_m0 = any(a[0] != b[0] or a[1] != b[1] for a, b in zip(v0, v1))
            is_m1 = any(a[0] != b[0] or a[1] != b[1] for a, b in zip(v1, v2))
            if is_m0:
                m0_tids.append(i)
                if not is_m1:
                    m0_only_tids.append(i)
            if is_m1:
                m1_set.add(i)
                for p, q in zip(v1, v2):
                    if p[0] != q[0] or p[1] != q[1]:
                        ax = 1 if p[0] == q[0] else 0
                        h_2x = (p[ax] + q[ax]) / 2.0
                        s1_v = swivel_view * swivel_sides[ax]
                        swivel_s1_hinge[i] = (ax, h_2x, s1_v)
                        s1_groups[(ax, h_2x)].append(i)
                        s1_by_pos[post_state[i].pos_4x].append((i, ax, h_2x, s1_v))
                        break
        # Determine Stage-0 swing side per connected same-layer component from Stage-0-only landings.
        # Only connect across vertices that actually move in Stage 0 so static Stage-0 hinge
        # vertices never glue opposite-side wings into one component.
        m0_by_vk: Dict[_MCVKey, List[int]] = defaultdict(list)
        for i in m0_tids:
            v0 = pre_state[i].verts_2x
            v1 = strip_waypoints[str(i)][0]
            for k in range(3):
                if v0[k][0] != v1[k][0] or v0[k][1] != v1[k][1]:
                    m0_by_vk[_vkey(i, k)].append(i)
        seen_m0: Set[int] = set()
        s0_tri_view: Dict[int, int] = {}
        for seed_i in m0_tids:
            if seed_i in seen_m0:
                continue
            comp: List[int] = []
            stk = [seed_i]
            seen_m0.add(seed_i)
            while stk:
                u_i = stk.pop()
                comp.append(u_i)
                v0_u = pre_state[u_i].verts_2x
                v1_u = strip_waypoints[str(u_i)][0]
                for k in range(3):
                    if v0_u[k][0] == v1_u[k][0] and v0_u[k][1] == v1_u[k][1]:
                        continue
                    for nb in m0_by_vk[_vkey(u_i, k)]:
                        if nb not in seen_m0:
                            seen_m0.add(nb)
                            stk.append(nb)
            vote = sum(1 if hq_eff[i] > stat_hq else -1 for i in comp if i not in m1_set)
            if vote == 0:
                vote = sum(1 if hq_eff[i] > stat_hq else -1 for i in comp)
            s0_v = (1 if vote > 0 else -1) if vote != 0 else -swivel_view
            for i in comp:
                s0_tri_view[i] = s0_v
                v0_i = pre_state[i].verts_2x
                v1_i = strip_waypoints[str(i)][0]
                for k in range(3):
                    if v0_i[k][0] != v1_i[k][0] or v0_i[k][1] != v1_i[k][1]:
                        swivel_s0_view[_vkey(i, k)] = s0_v
        # Keep m0+m1 triangles on their Stage-0 arrival side of wp[0]-overlapping
        # Stage-1 partners until Stage 1 rotates past vertical.
        wp0_m1_only: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for i in m1_set:
            if i not in s0_tri_view:
                v1 = strip_waypoints[str(i)][0]
                pk1 = (sum(p[0] for p in v1), sum(p[1] for p in v1))
                wp0_m1_only[pk1].append(i)
        h_mid: Dict[int, float] = {}
        for i in m1_set:
            if i not in s0_tri_view:
                continue
            s0_v = s0_tri_view[i]
            v1 = strip_waypoints[str(i)][0]
            pk1 = (sum(p[0] for p in v1), sum(p[1] for p in v1))
            ov = [j for j in wp0_m1_only.get(pk1, ()) if (hq_eff[j] - stat_hq) * (hq_eff[i] - stat_hq) > 0]
            if not ov:
                continue
            ref_h = min(hq_eff[j] for j in ov) if s0_v < 0 else max(hq_eff[j] for j in ov)
            if (hq_eff[i] - ref_h) * s0_v < 0:
                cand = ref_h + s0_v * max(0.05, abs(hq_eff[i] - ref_h))
                if hq_eff[i] > stat_hq and cand <= stat_hq:
                    cand = 0.5 * (stat_hq + ref_h)
                elif hq_eff[i] < stat_hq and cand >= stat_hq:
                    cand = 0.5 * (stat_hq + ref_h)
                h_mid[i] = cand
        swivel_inner_ax = -1
        if swivel_sides[0] == swivel_sides[1]:
            ax_dists: Dict[int, List[float]] = {0: [], 1: []}
            for i, (ax, _, _) in swivel_s1_hinge.items():
                ax_dists[ax].append(abs(hq_eff[i] - stat_hq))
            if ax_dists[0] and ax_dists[1]:
                m0_d = sum(ax_dists[0]) / len(ax_dists[0])
                m1_d = sum(ax_dists[1]) / len(ax_dists[1])
                if abs(m0_d - m1_d) > 1e-9:
                    swivel_inner_ax = 0 if m0_d < m1_d else 1
        r0 = _smooth_ramp(progress_t, 0.06, 0.20)
        r1 = _smooth_ramp(progress_t, 0.28, 0.36) if swivel_inner_ax >= 0 else _smooth_ramp(progress_t, 0.30, 0.40)
        r_cp_start = _smooth_ramp(progress_t, 0.0, 0.02) if use_cp_monotone else 1.0
        r_cp_end = _smooth_ramp(progress_t, 0.55, 0.90) if use_cp_monotone else 0.0
        swivel_h_eff = []
        for tid in range(num_tris):
            if tid in h_mid:
                h_s0 = (1.0 - r0) * hp_eff[tid] + r0 * h_mid[tid]
                h_sw = (1.0 - r1) * h_s0 + r1 * hq_eff[tid]
            else:
                h_sw = (1.0 - r0) * hp_eff[tid] + r0 * hq_eff[tid]
            if use_cp_monotone:
                h_sw = (1.0 - r_cp_start) * h_pre[tid] + r_cp_start * h_sw
                h_sw = (1.0 - r_cp_end) * h_sw + r_cp_end * h_post[tid]
            swivel_h_eff.append(h_sw)
        rank_mix = r0
        # Identify Stage-0-only cover sheets that lie outside incoming Stage-1 flaps so they open cleanly.
        cov_by_vk: Dict[_MCVKey, List[int]] = defaultdict(list)
        for i in m0_only_tids:
            for k in range(3):
                cov_by_vk[_vkey(i, k)].append(i)
        seen_cov: Set[int] = set()
        for seed_i in m0_only_tids:
            if seed_i in seen_cov:
                continue
            comp = []
            stk = [seed_i]
            seen_cov.add(seed_i)
            while stk:
                u_i = stk.pop()
                comp.append(u_i)
                for k in range(3):
                    for nb in cov_by_vk[_vkey(u_i, k)]:
                        if nb not in seen_cov:
                            seen_cov.add(nb)
                            stk.append(nb)
            hinge_counts: Dict[Tuple[int, float, int], int] = defaultdict(int)
            under_outer = False
            outer_ax = (1 - swivel_inner_ax) if swivel_inner_ax >= 0 else -1
            for i in comp:
                hi = hq_eff[i]
                for m_i, ax, h_2x, s1_v in s1_by_pos.get(post_state[i].pos_4x, ()):
                    if ax == outer_ax and (hi - hq_eff[m_i]) * s1_v < 0:
                        under_outer = True
                    if (hi - hq_eff[m_i]) * s1_v > 0 and (hi - stat_hq) * s1_v > 0:
                        hinge_counts[(ax, h_2x, s1_v)] += 1
            if hinge_counts:
                cands = hinge_counts
                if swivel_inner_ax >= 0:
                    pref_ax = swivel_inner_ax if under_outer else outer_ax
                    filtered = {k: v for k, v in hinge_counts.items() if k[0] == pref_ax}
                    if filtered:
                        cands = filtered
                best_h = max(cands.items(), key=lambda kv: (kv[0][0] == 0, kv[1], -kv[0][1]))[0]
                for i in comp:
                    swivel_cover_hinge[i] = best_h
    elif swivel_sides:
        # Establish landing order while the panels are still in flight.
        rank_mix = _smooth_ramp(progress_t, 0.12, 0.40)
    miter_sort_h: Optional[List[float]] = None
    miter_h_states: Optional[List[List[float]]] = None
    if step_cache["miter_stages"] is not None:
        ms = step_cache["miter_stages"]
        stages_m = ms["stages"]
        intervals_m = ms["intervals"]
        stage_dir_m = ms["stage_dir"]
        h_states_m: List[List[float]] = [[hp_eff[i] for i in range(num_tris)]]
        for _, _, act_set_m in stages_m[:-1]:
            prev_h = h_states_m[-1]
            inact_h = [prev_h[i] for i in moving_ids if i not in act_set_m]
            act_h = [prev_h[i] for i in moving_ids if i in act_set_m]
            nxt_h = list(prev_h)
            if stage_dir_m > 0:
                base_h = (max(inact_h) + 1.0) if inact_h else 0.0
                hi_act = max(act_h)
                for i in act_set_m:
                    nxt_h[i] = base_h + (hi_act - prev_h[i])
            else:
                base_h = (min(inact_h) - 1.0) if inact_h else 0.0
                lo_act = min(act_h)
                for i in act_set_m:
                    nxt_h[i] = base_h - (prev_h[i] - lo_act)
            h_states_m.append(nxt_h)
        h_states_m.append([hq_eff[i] for i in range(num_tris)])
        miter_h_states = h_states_m
        if progress_t <= intervals_m[0][0]:
            miter_sort_h = h_states_m[0]
        elif progress_t >= intervals_m[-1][1]:
            miter_sort_h = h_states_m[-1]
        else:
            s_idx = len(intervals_m) - 1
            for idx_m, (t0_m, t1_m) in enumerate(intervals_m):
                if progress_t <= t1_m:
                    s_idx = idx_m
                    break
            t0_m, t1_m = intervals_m[s_idx]
            u_m = max(0.0, min(1.0, (progress_t - t0_m) / (t1_m - t0_m)))
            w_m = _smooth_ramp(u_m, 0.25, 0.75)
            h0_m = h_states_m[s_idx]
            h1_m = h_states_m[s_idx + 1]
            is_last_m = s_idx == len(intervals_m) - 1
            miter_sort_h = [
                ((1.0 - w_m) * h0_m[tid] + w_m * h1_m[tid])
                if tid in moving_set
                else (((1.0 - w_m) * hp_eff[tid] + w_m * hq_eff[tid]) if is_last_m else hp_eff[tid])
                for tid in range(num_tris)
            ]
    elif step_cache["mechanism"] and fold_type == "miter_squash" and not staged_strip:
        # Miter flaps pass vertical at t=0.30 (landing=0.60); complete tie-break
        # stack_rank transitions around vertical instead of flipping flat layers at 50%.
        r_m = _smooth_ramp(progress_t, 0.15, 0.45)
        miter_sort_h = [(1.0 - r_m) * hp_eff[tid] + r_m * hq_eff[tid] for tid in range(num_tris)]
    if sink_arc:
        # Once the receiver and packet are parallel their separation
        # comes from layer ranks alone. Finish ordering before overlap.
        rank_mix += (1 - rank_mix) * _smooth_ramp(progress_t, _MC_SINK_ORDER_START, 0.5)
        sink_weight = _smooth_ramp(progress_t, 0.5, _MC_SINK_LANDING)

    mc_stack_groups: List[List[int]] = []
    if is_cp_collapse or not has_below_base:
        mc_stack_meta = _compute_mc_stack_meta(
            moving_ids, pre_state, motions, hp_eff, hq_eff, rank_mix, layer_step, base_hover, out_groups=mc_stack_groups
        )
    else:
        pos_ids = [tid for tid in moving_ids if pass_side[tid] > 0]
        neg_ids = [tid for tid in moving_ids if pass_side[tid] < 0]
        mc_stack_meta = {}
        if pos_ids:
            mc_stack_meta.update(
                _compute_mc_stack_meta(pos_ids, pre_state, motions, hp_eff, hq_eff, rank_mix, layer_step, base_hover)
            )
        if neg_ids:
            mc_stack_meta.update(
                _compute_mc_stack_meta(neg_ids, pre_state, motions, hp_eff, hq_eff, rank_mix, layer_step, base_hover)
            )

    z_stat_base_of = [
        base_hover + (swivel_h_eff[tid] if swivel_h_eff is not None else ((1.0 - rank_mix) * hp_eff[tid] + rank_mix * hq_eff[tid])) * layer_step
        for tid in range(num_tris)
    ]

    if staged_strip:
        # Keep co-moving layers separated as their ranks change.
        first_layer = {}
        partners = {}
        for i in moving_ids:
            path = (pre_state[i].pos_4x, post_state[i].pos_4x)
            j = first_layer.setdefault(path, i)
            if j == i:
                continue
            partners[i] = j
            dz = z_stat_base_of[i] - z_stat_base_of[j]
            if abs(dz) < 0.001:
                direction = dz if abs(dz) > 1e-9 else hp_eff[i] - hp_eff[j]
                shift = (math.copysign(0.001, direction) - dz) / 2
                z_stat_base_of[i] += shift
                z_stat_base_of[j] -= shift

    if is_cp_collapse:
        arch_sign_by_tid: List[float] = [
            -1.0 if (has_below_base and tid in below_base_tids) else 1.0
            for tid in range(num_tris)
        ]
        if has_below_base:
            for grp in mc_stack_groups:
                if any(tid not in below_base_tids for tid in grp):
                    for tid in grp:
                        arch_sign_by_tid[tid] = 1.0
                        pass_side[tid] = 1
    else:
        arch_sign_by_tid = [float(pass_side[tid]) for tid in range(num_tris)]

    # Keep lifted pocket covers open until the miter lands at t=0.60.
    if step_cache["mechanism"] and fold_type == "miter_squash":
        sin_progress *= 1 - _smooth_ramp(progress_t, 0.48, 0.60)
    if step_cache["mechanism"] and staged_strip:
        sin_progress = 0.
    peel_slope = _MC_POCKET_PEEL_SLOPE * sin_progress
    peel_limit = _MC_POCKET_MAX_PEEL * sin_progress
    if sink_arc:
        # Reserve the normal pocket clearance even for an unpaired hinge pin.
        peel_limit = min(peel_limit / sub, layer_step * (1 - _MC_POCKET_Z_SEP_FRAC))
    max_l_up = peel_limit if sink_arc or has_pin_fp_lift else math.inf
    max_l_dn = peel_limit if sink_arc or has_pin_fp_low else math.inf

    def _lift_dz(px: float, py: float) -> float:
        raw = (_MC_POCKET_FALLBACK_LIFT * sin_progress) if not lift_segs else peel_slope * _dist_pt_to_segs(px, py, lift_segs)
        return max_l_up if raw > max_l_up else raw

    def _low_dz(px: float, py: float) -> float:
        raw = (_MC_POCKET_FALLBACK_LIFT * sin_progress) if not low_segs else peel_slope * _dist_pt_to_segs(px, py, low_segs)
        return max_l_dn if raw > max_l_dn else raw

    cp_peel_slope = _MC_CP_POCKET_PEEL_SLOPE * sin_progress
    cp_alpha = _MC_CP_POCKET_HINGE_RAD * sin_progress
    sin_cp_alpha = math.sin(cp_alpha)
    cos_cp_alpha_m1 = math.cos(cp_alpha) - 1.0
    tan_cp_alpha = math.tan(cp_alpha)

    def _cp_lift_dz_comp(cid: int, px: float, py: float) -> float:
        hl = cp_lift_hinges[cid]
        if hl is not None:
            ax, ay, nx, ny = hl
            d_v = (px - ax) * nx + (py - ay) * ny
            return d_v * tan_cp_alpha if d_v > 0.0 else 0.0
        segs = cp_lift_segs[cid]
        return (_MC_POCKET_FALLBACK_LIFT * sin_progress) if not segs else (cp_peel_slope * _dist_pt_to_segs(px, py, segs))

    def _cp_low_dz_comp(cid: int, px: float, py: float) -> float:
        hl = cp_low_hinges[cid]
        if hl is not None:
            ax, ay, nx, ny = hl
            d_v = (px - ax) * nx + (py - ay) * ny
            return d_v * tan_cp_alpha if d_v > 0.0 else 0.0
        segs = cp_low_segs[cid]
        return (_MC_POCKET_FALLBACK_LIFT * sin_progress) if not segs else (cp_peel_slope * _dist_pt_to_segs(px, py, segs))

    def _cp_rigid_pt(cid: int, is_lift: bool, px: float, py: float, pz: float) -> Vec3:
        hinges = cp_lift_hinges if is_lift else cp_low_hinges
        hl = hinges[cid]
        if hl is not None:
            ax, ay, nx, ny = hl
            d_v = (px - ax) * nx + (py - ay) * ny
            if d_v > 0.0:
                sign_z = 1.0 if is_lift else -1.0
                return (
                    px + d_v * cos_cp_alpha_m1 * nx,
                    py + d_v * cos_cp_alpha_m1 * ny,
                    pz + sign_z * d_v * sin_cp_alpha,
                )
            return (px, py, pz)
        dz = _cp_lift_dz_comp(cid, px, py) if is_lift else _cp_low_dz_comp(cid, px, py)
        return (px, py, pz + dz if is_lift else pz - dz)

    if progress_t <= _MC_POCKET_CAP_T_START:
        late_weight = 0.0
    elif progress_t >= _MC_POCKET_CAP_T_END:
        late_weight = 1.0
    else:
        u_t = (progress_t - _MC_POCKET_CAP_T_START) / (_MC_POCKET_CAP_T_END - _MC_POCKET_CAP_T_START)
        late_weight = u_t * u_t * (3.0 - 2.0 * u_t)
    layer_off_w = 1.0 if staged_strip or sink_arc else late_weight

    # During PBD, pos[vk][2] operates in mean-centered Z space rather than world Z so
    # multiple moving layers sharing a crease node can relax coherently before fanning out
    # by _corner_z_off(tid, vk) in raw_mov_verts; every bound and mm pair must subtract it.
    z_vk_mean: Dict[_MCVKey, float] = {}
    for vk in sorted_v_keys:
        lst = v_tris[vk]
        if vk[1] >= 0:
            z_vk_mean[vk] = z_stat_base_of[lst[0][0]]
        else:
            z_vk_mean[vk] = sum(z_stat_base_of[tid] for tid, _ in lst) / len(lst)

    def _corner_z_off(tid: int, vk: _MCVKey) -> float:
        return layer_off_w * (z_stat_base_of[tid] - z_vk_mean[vk])

    below_tbl_limit = base_hover - _MC_BELOW_LIFT_MAX_FRAC * max(gw, gh) * sin_progress
    pos: Dict[_MCVKey, List[float]] = {}
    v_always_floor: List[Tuple[_MCVKey, float]] = []
    v_always_cap: List[Tuple[_MCVKey, float]] = []
    v_late_floor: List[Tuple[_MCVKey, float]] = []
    v_late_cap: List[Tuple[_MCVKey, float]] = []
    v_lifted_late_cap_base: List[Tuple[_MCVKey, float]] = []
    v_lifted_always_floor_base: List[Tuple[_MCVKey, float]] = []
    v_lowered_late_floor_base: List[Tuple[_MCVKey, float]] = []
    v_lowered_always_cap_base: List[Tuple[_MCVKey, float]] = []
    v_lifted_cap_cids: List[int] = []
    v_lifted_flr_cids: List[int] = []
    v_lowered_flr_cids: List[int] = []
    v_lowered_cap_cids: List[int] = []
    z_sep_pocket = _MC_POCKET_Z_SEP_FRAC * layer_step
    has_z_info = z_post_fn is not None

    def _z_sep_pair(m_id: int, s_id: int) -> float:
        if not use_cp_monotone:
            return z_sep_pocket
        dh = abs(hq_eff[m_id] - hq_eff[s_id])
        if dh > 1.0:
            dh = 1.0
        elif dh < cp_step_scale:
            dh = cp_step_scale
        return _MC_POCKET_Z_SEP_FRAC * dh * layer_step

    for vk in sorted_v_keys:
        lst = v_tris[vk]
        if vk[1] >= 0:
            t0, k0 = lst[0]
            px0, py0 = v_pre_all[t0][k0]
            z0 = z_stat_base_of[t0]
            if has_z_info:
                if is_cp_collapse:
                    if vk[0] in cp_lift_root_cid and all(pass_side[tid] > 0 for tid, _ in lst):
                        px0, py0, z0 = _cp_rigid_pt(cp_lift_root_cid[vk[0]], True, px0, py0, z0)
                    elif vk[0] in cp_low_root_cid and all(pass_side[tid] < 0 for tid, _ in lst):
                        px0, py0, z0 = _cp_rigid_pt(cp_low_root_cid[vk[0]], False, px0, py0, z0)
                else:
                    if vk[0] in lifted_roots and all(pass_side[tid] > 0 for tid, _ in lst):
                        z0 += _lift_dz(px0, py0)
                    elif vk[0] in lowered_roots and all(pass_side[tid] < 0 for tid, _ in lst):
                        z0 -= _low_dz(px0, py0)
            pos[vk] = [px0, py0, z0]
        else:
            mov_pts_v: List[Vec3] = []
            for tid, k in lst:
                p3 = _eval_mc_face_point(
                    tid,
                    v_pre_all[tid][k][0],
                    v_pre_all[tid][k][1],
                    z_stat_base_of[tid],
                    motions,
                    mc_stack_meta,
                    progress_t,
                    ease_s,
                    sin_progress,
                    layer_step,
                    arch_sign=arch_sign_by_tid[tid],
                )
                mov_pts_v.append(p3)
            px_v = sum(p[0] for p in mov_pts_v) / len(mov_pts_v)
            py_v = sum(p[1] for p in mov_pts_v) / len(mov_pts_v)
            pz_v = sum(p[2] for p in mov_pts_v) / len(mov_pts_v)
            min_off_vk = min(_corner_z_off(tid, vk) for tid, _ in lst)
            if has_z_info:
                has_neg = any(pass_side[tid] < 0 for tid, _ in lst)
                has_pos = any(pass_side[tid] > 0 for tid, _ in lst)
                caps = [
                    z_stat_base_of[o] - _z_sep_pair(tid, o) - _corner_z_off(tid, vk)
                    for tid, _ in lst
                    for o in mov_stat_above_fixed[tid]
                ]
                floors = [
                    z_stat_base_of[o] + _z_sep_pair(tid, o) - _corner_z_off(tid, vk)
                    for tid, _ in lst
                    for o in mov_stat_below_fixed[tid]
                ]
                if is_cp_collapse:
                    lcaps_c: Dict[int, float] = {}
                    lflrs_c: Dict[int, float] = {}
                    lwflrs_c: Dict[int, float] = {}
                    lwcaps_c: Dict[int, float] = {}
                    for tid, _ in lst:
                        off_tk = _corner_z_off(tid, vk)
                        for o in mov_stat_above_lifted[tid]:
                            cid = cp_lift_comp[o]
                            val = z_stat_base_of[o] - _z_sep_pair(tid, o) - off_tk
                            if cid not in lcaps_c or val < lcaps_c[cid]:
                                lcaps_c[cid] = val
                        for o in mov_stat_below_lifted[tid]:
                            cid = cp_lift_comp[o]
                            val = z_stat_base_of[o] + _z_sep_pair(tid, o) - off_tk
                            if cid not in lflrs_c or val > lflrs_c[cid]:
                                lflrs_c[cid] = val
                        for o in mov_stat_below_lowered[tid]:
                            cid = cp_low_comp[o]
                            val = z_stat_base_of[o] + _z_sep_pair(tid, o) - off_tk
                            if cid not in lwflrs_c or val > lwflrs_c[cid]:
                                lwflrs_c[cid] = val
                        for o in mov_stat_above_lowered[tid]:
                            cid = cp_low_comp[o]
                            val = z_stat_base_of[o] - _z_sep_pair(tid, o) - off_tk
                            if cid not in lwcaps_c or val < lwcaps_c[cid]:
                                lwcaps_c[cid] = val
                else:
                    lcaps = [
                        z_stat_base_of[o] - z_sep_pocket - _corner_z_off(tid, vk)
                        for tid, _ in lst
                        for o in mov_stat_above_lifted[tid]
                    ]
                    lflrs = [
                        z_stat_base_of[o] + z_sep_pocket - _corner_z_off(tid, vk)
                        for tid, _ in lst
                        for o in mov_stat_below_lifted[tid]
                    ]
                    lwflrs = [
                        z_stat_base_of[o] + z_sep_pocket - _corner_z_off(tid, vk)
                        for tid, _ in lst
                        for o in mov_stat_below_lowered[tid]
                    ]
                    lwcaps = [
                        z_stat_base_of[o] - z_sep_pocket - _corner_z_off(tid, vk)
                        for tid, _ in lst
                        for o in mov_stat_above_lowered[tid]
                    ]

                if has_neg and has_pos:
                    if caps and floors:
                        min_c = min(caps)
                        max_f = max(floors)
                        if max_f > min_c:
                            z_mid = 0.5 * (max_f + min_c)
                            v_always_floor.append((vk, z_mid))
                            v_always_cap.append((vk, z_mid))
                            pz_v = z_mid
                        else:
                            v_always_floor.append((vk, max_f))
                            v_always_cap.append((vk, min_c))
                            if pz_v < max_f:
                                pz_v = max_f
                            elif pz_v > min_c:
                                pz_v = min_c
                    elif caps:
                        min_c = min(caps)
                        v_always_cap.append((vk, min_c))
                        if pz_v > min_c:
                            pz_v = min_c
                    elif floors:
                        max_f = max(floors)
                        v_always_floor.append((vk, max_f))
                        if pz_v < max_f:
                            pz_v = max_f
                elif has_neg:
                    # Enforce lower stationary floors immediately on CP collapses, while non-CP
                    # below-base pocket sandwiches defer stationary floors to v_late_floor (mirroring
                    # v_late_cap above base) so enforce_fp_xy flaps can arch without crushing;
                    # below_tbl_floor always holds within min_c to bound z_lift.
                    below_tbl_floor = below_tbl_limit - min_off_vk
                    if caps:
                        min_c = min(caps)
                        if is_cp_collapse:
                            if below_tbl_floor <= min_c:
                                floors.append(below_tbl_floor)
                            if floors:
                                max_f = max(floors)
                                if max_f > min_c:
                                    z_mid = 0.5 * (max_f + min_c)
                                    v_always_cap.append((vk, z_mid))
                                    v_always_floor.append((vk, z_mid))
                                else:
                                    v_always_cap.append((vk, min_c))
                                    v_always_floor.append((vk, max_f))
                            else:
                                v_always_cap.append((vk, min_c))
                        elif floors:
                            max_f = max(floors)
                            if max_f > min_c:
                                z_mid = 0.5 * (max_f + min_c)
                                v_always_cap.append((vk, z_mid))
                                v_late_floor.append((vk, z_mid))
                                if below_tbl_floor <= z_mid:
                                    v_always_floor.append((vk, below_tbl_floor))
                            else:
                                v_always_cap.append((vk, min_c))
                                v_late_floor.append((vk, max_f))
                                if below_tbl_floor <= min_c:
                                    v_always_floor.append((vk, below_tbl_floor))
                        else:
                            v_always_cap.append((vk, min_c))
                            if below_tbl_floor <= min_c:
                                v_always_floor.append((vk, below_tbl_floor))
                    else:
                        floors.append(below_tbl_floor)
                        v_always_floor.append((vk, max(floors)))
                else:
                    # Above-base flaps hold tabletop/stationary floors at all t; upper caps ramp smoothly.
                    tbl_floor = base_hover - min_off_vk
                    floors.append(tbl_floor)
                    max_f = max(floors)
                    if caps:
                        min_c = min(caps)
                        if max_f > min_c:
                            z_mid = max(tbl_floor, 0.5 * (max_f + min_c))
                            v_always_floor.append((vk, z_mid))
                            v_late_cap.append((vk, z_mid))
                        else:
                            v_always_floor.append((vk, max_f))
                            v_late_cap.append((vk, min_c))
                    else:
                        v_always_floor.append((vk, max_f))

                if is_cp_collapse:
                    for cid in sorted(lcaps_c):
                        v_lifted_late_cap_base.append((vk, lcaps_c[cid]))
                        v_lifted_cap_cids.append(cid)
                    for cid in sorted(lflrs_c):
                        v_lifted_always_floor_base.append((vk, lflrs_c[cid]))
                        v_lifted_flr_cids.append(cid)
                    for cid in sorted(lwflrs_c):
                        v_lowered_late_floor_base.append((vk, lwflrs_c[cid]))
                        v_lowered_flr_cids.append(cid)
                    for cid in sorted(lwcaps_c):
                        v_lowered_always_cap_base.append((vk, lwcaps_c[cid]))
                        v_lowered_cap_cids.append(cid)
                else:
                    if lcaps:
                        v_lifted_late_cap_base.append((vk, min(lcaps)))
                    if lflrs:
                        v_lifted_always_floor_base.append((vk, max(lflrs)))
                    if lwflrs:
                        v_lowered_late_floor_base.append((vk, max(lwflrs)))
                    if lwcaps:
                        v_lowered_always_cap_base.append((vk, min(lwcaps)))
            elif not has_below_base:
                v_always_floor.append((vk, base_hover - min_off_vk))
            else:
                v_always_floor.append((vk, below_tbl_limit - min_off_vk))
            pos[vk] = [px_v, py_v, pz_v]

    # In a one-sided miter the opening flap must not start beneath its
    # own fixed rim. Release to the destination ranks after vertical.
    if fold_type == "miter_squash" and step_cache["hinge_refs"]:
        hold = _smooth_ramp(progress_t, 0., 0.3) * (1 - _smooth_ramp(progress_t, 0.5, 0.65))
        for v in pinned:
            refs = step_cache["hinge_refs"].get(v[:2])
            if refs:
                pos[v][2] += hold * max(0., max(z_stat_base_of[i] for i in refs) - pos[v][2])

    fold_pairs: Dict[Tuple[_MCVKey, _MCVKey], float] = {}
    min_fp_dist = layer_step * 0.8
    for ek, t1, t2 in raw_fp:
        target_d = abs(
            ((1.0 - rank_mix) * hp_eff[t1] + rank_mix * hq_eff[t1])
            - ((1.0 - rank_mix) * hp_eff[t2] + rank_mix * hq_eff[t2])
        ) * layer_step
        d_req = min_fp_dist if min_fp_dist > target_d else target_d
        if ek not in fold_pairs:
            fold_pairs[ek] = d_req
        elif is_cp_collapse:
            # Simultaneous CP folds preserve full layer clearance across shared outer seams
            if d_req > fold_pairs[ek]:
                fold_pairs[ek] = d_req
        else:
            # Non-CP multi-crease keeps the tightest layer gap so outer flaps do not crush inner pockets
            if d_req < fold_pairs[ek]:
                fold_pairs[ek] = d_req

    fp_list = sorted(fold_pairs.items(), key=lambda kv: kv[0])
    mm_map: Dict[Tuple[_MCVKey, _MCVKey], float] = {}
    for vk1, vk2, m1, m2, dh in mm_corner_raw:
        req = dh * _MC_MOV_MOV_Z_SEP_FRAC * layer_step - (
            (z_stat_base_of[m2] - z_vk_mean[vk2]) - (z_stat_base_of[m1] - z_vk_mean[vk1])
        )
        pk = (vk1, vk2)
        if pk not in mm_map or req > mm_map[pk]:
            mm_map[pk] = req
    mm_list = sorted(mm_map.items(), key=lambda kv: kv[0])

    if staged_strip:
        # Start lining up the landing before the pocket clamps engage.
        # Otherwise the swivel can catch on the stationary edge.
        u_xy = min(1.0, max(0.0, (progress_t - 0.5) / (_MC_POCKET_CAP_T_END - 0.5)))
        xy_align_w = _MC_MOV_MOV_XY_STIFFNESS * u_xy * u_xy * (3.0 - 2.0 * u_xy)
    elif is_cp_collapse and not corridor_miter and not mc_lifted_set and not mc_lowered_set:
        # Align steep non-pocket CP-collapse layers in XY right after vertical so
        # co-moving faces do not slice across each other while settling in Z.
        u_xy = min(1.0, max(0.0, (progress_t - 0.52) / (_MC_POCKET_CAP_T_END - 0.52)))
        xy_align_w = _MC_MOV_MOV_XY_STIFFNESS * u_xy * u_xy * (3.0 - 2.0 * u_xy)
    elif corridor_miter:
        xy_align_w = _MC_MOV_MOV_XY_STIFFNESS * late_weight
    elif progress_t <= _MC_MOV_MOV_XY_T_START:
        xy_align_w = 0.0
    else:
        u_xy = min(1.0, (progress_t - _MC_MOV_MOV_XY_T_START) / (1.0 - _MC_MOV_MOV_XY_T_START))
        xy_align_w = _MC_MOV_MOV_XY_STIFFNESS * u_xy * u_xy * (3.0 - 2.0 * u_xy)

    cp_lift_dz_comp_fn: Optional[Callable[[int, float, float], float]] = None
    cp_low_dz_comp_fn: Optional[Callable[[int, float, float], float]] = None
    cp_stat_proj_fn: Optional[Callable[[float], float]] = None
    if use_cp_monotone:
        assert z_post_fn is not None
        stat_tris: List[Tuple[int, int, int, Tuple[float, float, float, float], List[Vec2], List[float]]] = []
        stat_grid: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        comp_tris_lift: Dict[int, List[Tuple[List[Vec2], List[float]]]] = defaultdict(list)
        comp_tris_low: Dict[int, List[Tuple[List[Vec2], List[float]]]] = defaultdict(list)
        for tid in range(num_tris):
            if tid in moving_set:
                continue
            zb = z_stat_base_of[tid]
            if tid in mc_lifted_set:
                cid = cp_lift_comp[tid]
                pts_s = [_cp_rigid_pt(cid, True, px0, py0, zb) for px0, py0 in v_pre_all[tid]]
                is_pkt = 1
                if cp_lift_hinges[cid] is None:
                    comp_tris_lift[cid].append(([(p[0], p[1]) for p in pts_s], [p[2] - zb for p in pts_s]))
            elif tid in mc_lowered_set:
                cid = cp_low_comp[tid]
                pts_s = [_cp_rigid_pt(cid, False, px0, py0, zb) for px0, py0 in v_pre_all[tid]]
                is_pkt = -1
                if cp_low_hinges[cid] is None:
                    comp_tris_low[cid].append(([(p[0], p[1]) for p in pts_s], [zb - p[2] for p in pts_s]))
            else:
                pts_s = [(px0, py0, zb) for px0, py0 in v_pre_all[tid]]
                is_pkt = 0
            xs = (pts_s[0][0], pts_s[1][0], pts_s[2][0])
            ys = (pts_s[0][1], pts_s[1][1], pts_s[2][1])
            bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
            idx_s = len(stat_tris)
            stat_tris.append((
                tid,
                z_post_fn(post_state[tid]),
                is_pkt,
                (bx0, bx1, by0, by1),
                [(p[0], p[1]) for p in pts_s],
                [p[2] for p in pts_s],
            ))
            for gx_i in range(math.floor(bx0), math.floor(bx1) + 1):
                for gy_i in range(math.floor(by0), math.floor(by1) + 1):
                    stat_grid[(gx_i, gy_i)].append(idx_s)

        def _cp_lift_dz_comp_clamped(cid: int, px: float, py: float) -> float:
            if cp_lift_hinges[cid] is not None:
                return _cp_lift_dz_comp(cid, px, py)
            ctris = comp_tris_lift.get(cid)
            if not ctris:
                return _cp_lift_dz_comp(cid, px, py)
            best_d2 = math.inf
            best_dz = 0.0
            for t2, dzv in ctris:
                d2, (l0, l1, l2) = _closest_pt_tri_2d(px, py, t2)
                if d2 < best_d2:
                    best_d2 = d2
                    best_dz = l0 * dzv[0] + l1 * dzv[1] + l2 * dzv[2]
                    if d2 == 0.0:
                        break
            return best_dz if best_dz > 0.0 else 0.0

        def _cp_low_dz_comp_clamped(cid: int, px: float, py: float) -> float:
            if cp_low_hinges[cid] is not None:
                return _cp_low_dz_comp(cid, px, py)
            ctris = comp_tris_low.get(cid)
            if not ctris:
                return _cp_low_dz_comp(cid, px, py)
            best_d2 = math.inf
            best_dz = 0.0
            for t2, dzv in ctris:
                d2, (l0, l1, l2) = _closest_pt_tri_2d(px, py, t2)
                if d2 < best_d2:
                    best_d2 = d2
                    best_dz = l0 * dzv[0] + l1 * dzv[1] + l2 * dzv[2]
                    if d2 == 0.0:
                        break
            return best_dz if best_dz > 0.0 else 0.0

        cp_lift_dz_comp_fn = _cp_lift_dz_comp_clamped
        cp_low_dz_comp_fn = _cp_low_dz_comp_clamped

        mov_tri_vks = [
            (
                m,
                (_vkey(m, 0), _vkey(m, 1), _vkey(m, 2)),
                z_post_fn(post_state[m]),
                (
                    _corner_z_off(m, _vkey(m, 0)),
                    _corner_z_off(m, _vkey(m, 1)),
                    _corner_z_off(m, _vkey(m, 2)),
                ),
            )
            for m in moving_ids
        ]

        def _cp_stat_proj_fn(w_proj: float) -> float:
            if not stat_tris:
                return 0.0
            max_pen = 0.0
            req_floor: Dict[_MCVKey, float] = {}
            req_cap: Dict[_MCVKey, float] = {}
            soft_floor: Dict[_MCVKey, float] = {}
            soft_cap: Dict[_MCVKey, float] = {}

            def _add_flr(vk: _MCVKey, val: float) -> None:
                if vk not in req_floor or val > req_floor[vk]:
                    req_floor[vk] = val

            def _add_cap(vk: _MCVKey, val: float) -> None:
                if vk not in req_cap or val < req_cap[vk]:
                    req_cap[vk] = val

            def _add_soft_flr(vk: _MCVKey, val: float) -> None:
                if vk not in soft_floor or val > soft_floor[vk]:
                    soft_floor[vk] = val

            def _add_soft_cap(vk: _MCVKey, val: float) -> None:
                if vk not in soft_cap or val < soft_cap[vk]:
                    soft_cap[vk] = val

            ov_pairs: List[
                Tuple[
                    int,
                    Tuple[_MCVKey, _MCVKey, _MCVKey],
                    Tuple[bool, bool, bool],
                    Tuple[Vec2, Vec2, Vec2],
                    Tuple[float, float, float],
                    bool,
                    float,
                    List[Vec2],
                    List[float],
                ]
            ] = []
            pad_s = _MC_CP_STAT_PKT_SKIRT if w_proj > 0.5 else 0.0
            pad_s2 = pad_s * pad_s
            bb_pad = pad_s if pad_s > 1e-6 else 1e-6
            for m, mvks, mzp, moffs in mov_tri_vks:
                vk0, vk1, vk2 = mvks
                p0, p1, p2 = pos[vk0], pos[vk1], pos[vk2]
                mfree = (vk0 not in pinned, vk1 not in pinned, vk2 not in pinned)
                if not (mfree[0] or mfree[1] or mfree[2]):
                    continue
                mx0 = min(p0[0], p1[0], p2[0])
                mx1 = max(p0[0], p1[0], p2[0])
                my0 = min(p0[1], p1[1], p2[1])
                my1 = max(p0[1], p1[1], p2[1])
                m2 = ((p0[0], p0[1]), (p1[0], p1[1]), (p2[0], p2[1]))
                seen_s: Set[int] = set()
                for gx_i in range(math.floor(mx0 - pad_s), math.floor(mx1 + pad_s) + 1):
                    for gy_i in range(math.floor(my0 - pad_s), math.floor(my1 + pad_s) + 1):
                        for idx_s in stat_grid.get((gx_i, gy_i), ()):
                            if idx_s in seen_s:
                                continue
                            seen_s.add(idx_s)
                            sid, szp, _is_pkt, (sx0, sx1, sy0, sy1), s2_t, szv = stat_tris[idx_s]
                            if szp == mzp:
                                continue
                            if mx1 < sx0 - bb_pad or mx0 > sx1 + bb_pad or my1 < sy0 - bb_pad or my0 > sy1 + bb_pad:
                                continue
                            need_above = mzp > szp
                            zs_pair = _z_sep_pair(m, sid)
                            is_ov = not (
                                mx1 < sx0 - 1e-6 or mx0 > sx1 + 1e-6 or my1 < sy0 - 1e-6 or my0 > sy1 + 1e-6
                            )
                            if is_ov:
                                ov_pairs.append((m, mvks, mfree, m2, moffs, need_above, zs_pair, s2_t, szv))
                            want_skirt = (pad_s > 0.0) and (
                                (_is_pkt < 0 and need_above) or (_is_pkt > 0 and not need_above)
                            )
                            for ci in range(3):
                                if not mfree[ci]:
                                    continue
                                b = _pt_in_tri_bary_2d(m2[ci][0], m2[ci][1], s2_t, eps=1e-6) if is_ov else None
                                if b is None:
                                    if want_skirt:
                                        px_c, py_c = m2[ci]
                                        if sx0 - pad_s <= px_c <= sx1 + pad_s and sy0 - pad_s <= py_c <= sy1 + pad_s:
                                            d2_e, (l0_e, l1_e, l2_e) = _closest_pt_tri_2d(px_c, py_c, s2_t)
                                            if 0.0 < d2_e < pad_s2:
                                                d_e = math.sqrt(d2_e)
                                                zs_e = l0_e * szv[0] + l1_e * szv[1] + l2_e * szv[2]
                                                if need_above:
                                                    _add_soft_flr(
                                                        mvks[ci],
                                                        zs_e + zs_pair - _MC_CP_STAT_PKT_SLOPE * d_e - moffs[ci],
                                                    )
                                                else:
                                                    _add_soft_cap(
                                                        mvks[ci],
                                                        zs_e - zs_pair + _MC_CP_STAT_PKT_SLOPE * d_e - moffs[ci],
                                                    )
                                    continue
                                zs = b[0] * szv[0] + b[1] * szv[1] + b[2] * szv[2]
                                zm_c = pos[mvks[ci]][2] + moffs[ci]
                                pen_c = (zs - zm_c) if need_above else (zm_c - zs)
                                if pen_c > max_pen:
                                    max_pen = pen_c
                                if need_above:
                                    _add_flr(mvks[ci], zs + zs_pair - moffs[ci])
                                else:
                                    _add_cap(mvks[ci], zs - zs_pair - moffs[ci])

            hard_cap_snap = dict(req_cap)
            hard_flr_snap = dict(req_floor)

            for m, mvks, mfree, m2, moffs, need_above, zs_pair, s2_t, szv in ov_pairs:
                vk0, vk1, vk2 = mvks
                p0, p1, p2 = pos[vk0], pos[vk1], pos[vk2]
                o0, o1, o2 = moffs
                if need_above:
                    cm0 = mfree[0] and (vk0 not in hard_cap_snap or p0[2] < hard_cap_snap[vk0] - 1e-4)
                    cm1 = mfree[1] and (vk1 not in hard_cap_snap or p1[2] < hard_cap_snap[vk1] - 1e-4)
                    cm2 = mfree[2] and (vk2 not in hard_cap_snap or p2[2] < hard_cap_snap[vk2] - 1e-4)
                else:
                    cm0 = mfree[0] and (vk0 not in hard_flr_snap or p0[2] > hard_flr_snap[vk0] + 1e-4)
                    cm1 = mfree[1] and (vk1 not in hard_flr_snap or p1[2] > hard_flr_snap[vk1] + 1e-4)
                    cm2 = mfree[2] and (vk2 not in hard_flr_snap or p2[2] > hard_flr_snap[vk2] + 1e-4)
                cm = (cm0, cm1, cm2)
                for sj in range(3):
                    b = _pt_in_tri_bary_2d(s2_t[sj][0], s2_t[sj][1], m2, eps=1e-6)
                    if b is None:
                        continue
                    w0 = (b[0] if b[0] > 0.0 else 0.0) if cm[0] else 0.0
                    w1 = (b[1] if b[1] > 0.0 else 0.0) if cm[1] else 0.0
                    w2 = (b[2] if b[2] > 0.0 else 0.0) if cm[2] else 0.0
                    free_b = w0 + w1 + w2
                    if free_b < 0.05:
                        w0 = (b[0] if b[0] > 0.0 else 0.0) if mfree[0] else 0.0
                        w1 = (b[1] if b[1] > 0.0 else 0.0) if mfree[1] else 0.0
                        w2 = (b[2] if b[2] > 0.0 else 0.0) if mfree[2] else 0.0
                        free_b = w0 + w1 + w2
                        if free_b < 0.05:
                            continue
                    zs = szv[sj]
                    zm = b[0] * (p0[2] + o0) + b[1] * (p1[2] + o1) + b[2] * (p2[2] + o2)
                    pen_s = (zs - zm) if need_above else (zm - zs)
                    if pen_s > max_pen:
                        max_pen = pen_s
                    req_s = zs_pair * free_b
                    err = ((zs + req_s) - zm) if need_above else ((zs - req_s) - zm)
                    if (need_above and err > 1e-12) or ((not need_above) and err < -1e-12):
                        wsum_eff = max(w0 * w0 + w1 * w1 + w2 * w2, 0.04)
                        for k_w, wk in ((0, w0), (1, w1), (2, w2)):
                            if wk > 0.0:
                                tval = pos[mvks[k_w]][2] + err * (wk / wsum_eff)
                                if need_above:
                                    _add_flr(mvks[k_w], tval)
                                else:
                                    _add_cap(mvks[k_w], tval)
                for ei in range(3):
                    ia, ib = ei, (ei + 1) % 3
                    if not (mfree[ia] or mfree[ib]):
                        continue
                    for ej in range(3):
                        ja, jb = ej, (ej + 1) % 3
                        uv = _seg_seg_intersect_2d(m2[ia], m2[ib], s2_t[ja], s2_t[jb])
                        if uv is None:
                            continue
                        u, v = uv
                        wa = (1.0 - u) if cm[ia] else 0.0
                        wb = u if cm[ib] else 0.0
                        free_w = wa + wb
                        if free_w < 0.05:
                            wa = (1.0 - u) if mfree[ia] else 0.0
                            wb = u if mfree[ib] else 0.0
                            free_w = wa + wb
                            if free_w < 0.05:
                                continue
                        zs = (1.0 - v) * szv[ja] + v * szv[jb]
                        zm = (1.0 - u) * (pos[mvks[ia]][2] + moffs[ia]) + u * (
                            pos[mvks[ib]][2] + moffs[ib]
                        )
                        pen_e = (zs - zm) if need_above else (zm - zs)
                        if pen_e > max_pen:
                            max_pen = pen_e
                        req_s = zs_pair * free_w
                        err = ((zs + req_s) - zm) if need_above else ((zs - req_s) - zm)
                        if (need_above and err > 1e-12) or ((not need_above) and err < -1e-12):
                            wsum_eff = max(wa * wa + wb * wb, 0.04)
                            if wa > 0.0:
                                tval = pos[mvks[ia]][2] + err * (wa / wsum_eff)
                                if need_above:
                                    _add_flr(mvks[ia], tval)
                                else:
                                    _add_cap(mvks[ia], tval)
                            if wb > 0.0:
                                tval = pos[mvks[ib]][2] + err * (wb / wsum_eff)
                                if need_above:
                                    _add_flr(mvks[ib], tval)
                                else:
                                    _add_cap(mvks[ib], tval)
            max_corr = 0.0
            for vk in sorted(
                set(req_floor.keys()) | set(req_cap.keys()) | set(soft_floor.keys()) | set(soft_cap.keys())
            ):
                hard_flr = req_floor.get(vk)
                hard_cap = req_cap.get(vk)
                flr = hard_flr
                cap = hard_cap
                s_flr = soft_floor.get(vk)
                s_cap = soft_cap.get(vk)
                if s_flr is not None:
                    if hard_cap is not None and s_flr > hard_cap:
                        s_flr = hard_cap
                    if flr is None or s_flr > flr:
                        flr = s_flr
                if s_cap is not None:
                    if hard_flr is not None and s_cap < hard_flr:
                        s_cap = hard_flr
                    if cap is None or s_cap < cap:
                        cap = s_cap
                cur = pos[vk][2]
                l1_flr = hard_flr_snap.get(vk)
                l1_cap = hard_cap_snap.get(vk)
                if l1_flr is not None and l1_cap is not None and l1_flr > l1_cap:
                    flr = l1_flr
                    cap = l1_cap
                if flr is not None and cap is not None and flr > cap:
                    new_z = cur + w_proj * (0.5 * (flr + cap) - cur)
                else:
                    new_z = cur
                    if flr is not None and new_z < flr:
                        new_z = new_z + w_proj * (flr - new_z)
                    if cap is not None and new_z > cap:
                        new_z = new_z + w_proj * (cap - new_z)
                dz_c = abs(new_z - cur)
                if dz_c > max_corr:
                    max_corr = dz_c
                pos[vk][2] = new_z
            return 0.0 if max_corr <= _MC_CP_POST_GS_STAT_DELTA_TOL else max_pen

        cp_stat_proj_fn = _cp_stat_proj_fn
    elif is_cp_collapse:
        cp_lift_dz_comp_fn = _cp_lift_dz_comp
        cp_low_dz_comp_fn = _cp_low_dz_comp

    # A shared midpoint cannot satisfy different final layer heights. Begin
    # releasing early only for lowered pockets that impose a landing floor.
    pocket_contact = bool(mc_lifted_set or mc_lowered_set)
    panel_weight = 1.0
    if not is_cp_collapse:
        start = _MC_POCKET_CAP_T_START if mc_lowered_set else _MC_PANEL_RELEASE_START
        u = max(0.0, (progress_t - start) / (1.0 - start))
        panel_weight = 1.0 - u * u * (3 - 2 * u)
    packet_fn = None
    if staged_strip:
        # Match shared nodes by both endpoints. Layers heading to opposite
        # sides of a pocket share XY but need independent vertical motion.
        paths = defaultdict(list)
        for vk in sorted_v_keys:
            i, k = v_tris[vk][0]
            paths[pre_state[i].verts_2x[k], post_state[i].verts_2x[k]].append(vk)
        groups = []
        strip_order = []
        for nodes in paths.values():
            if len(nodes) < 2:
                continue
            anchors = [v for v in nodes if v in pinned]
            free = [v for v in nodes if v not in pinned]
            sides = {v: {pass_side[i] for i, _ in v_tris[v]} for v in nodes}
            common = set.intersection(*sides.values())
            side = next(iter(common)) if len(common) == 1 else 0
            # Both-sided seams still share a packet. Only disjoint sides
            # need independent heights.
            groups.append((side, bool(common), anchors or nodes, nodes, free))
            if common and free:
                by_tri = {i: v for v in nodes for i, _ in v_tris[v]}
                mixed = [v for v in nodes if len(sides[v]) > 1]
                for i, v in by_tri.items():
                    j = partners.get(i)
                    if j in by_tri and v != by_tri[j]:
                        strip_order.append((v, by_tri[j], z_stat_base_of[i] - z_stat_base_of[j],
                                            anchors or mixed or nodes, free))

        def _project_strip(final: bool = False) -> None:
            for side, share_z, refs, nodes, free in groups:
                x = sum(pos[v][0] for v in refs) / len(refs)
                y = sum(pos[v][1] for v in refs) / len(refs)
                z = sum(pos[v][2] - z_vk_mean[v] for v in refs) / len(refs)
                if final and side:
                    # Never pull a cleared layer inward toward the seam.
                    outer = min if side < 0 else max
                    z = outer(pos[v][2] - z_vk_mean[v] for v in nodes)
                for v in free:
                    pos[v][:2] = [x, y]
                    if share_z:
                        pos[v][2] = z + z_vk_mean[v]

        packet_fn = _project_strip
    if corridor_miter and z_post_fn is not None:
        # Constrain shared solver nodes, never individual triangle corners.
        # A pinned hinge supplies the reference position but cannot be moved.
        paths = defaultdict(list)
        landing = defaultdict(list)
        for vk in sorted_v_keys:
            i, k = v_tris[vk][0]
            end = post_state[i].verts_2x[k]
            paths[pass_side[i], pre_state[i].verts_2x[k], end].append(vk)
            landing[pass_side[i], end].append(vk)

        def _groups(buckets):
            for key, nodes in buckets.items():
                anchors = [v for v in nodes if v in pinned]
                free = [v for v in nodes if v not in pinned]
                if free and len(nodes) > 1:
                    yield key[0], anchors, free

        # The apparent thickness decreases as the packet turns edge-on.
        thickness = math.hypot(1 - 2 * ease_s, sin_progress * cp_step_scale)
        packets = list(_groups(paths))
        offsets = {}
        for side, anchors, free in packets:
            refs = anchors or free
            i, k = v_tris[free[0]][0]
            x, y = v_pre_all[i][k]
            ex, ey = post_state[i].verts_2x[k]
            dx, dy = gx_fn(ex) - x, gy_fn(ey) - y
            length = math.hypot(dx, dy)
            # As layers exchange order, keep a horizontal component of
            # their normal separation along the fold's direction of travel.
            nodes = anchors + free
            ranks = {v: sum(hp_eff[t] for t, _ in v_tris[v]) / len(v_tris[v]) for v in nodes}
            post_ranks = {v: sum(hq_eff[t] for t, _ in v_tris[v]) / len(v_tris[v]) for v in nodes}
            inverts = any(
                abs(ranks[v] - ranks[o]) > 1e-9 and abs(post_ranks[v] - post_ranks[o]) > 1e-9
                and (ranks[v] - ranks[o]) * (post_ranks[v] - post_ranks[o]) < 0
                for j, v in enumerate(nodes) for o in nodes[:j]
            )
            gap = min(abs(z_vk_mean[v] - z_vk_mean[o]) for v in free for o in nodes if v != o)
            layers = {v: sum(z_pre_eff(pre_state[t]) for t, _ in v_tris[v]) / len(v_tris[v]) for v in nodes}
            weight = max(0.0, 1 - gap / (layer_step * _MC_CORRIDOR_GAP_FRAC)) if inverts else 0.0
            mid = sum(layers[v] for v in refs) / len(refs)
            for v in free:
                d = side * (layers[v] - mid) * layer_step * sin_progress * _MC_CORRIDOR_NORMAL_FRAC
                offsets[v] = (dx * d / length, dy * d / length, weight) if length else (0.0, 0.0, 0.0)
        # A stack of pinned hinges defines a landing seam. Allow free layers
        # to slide along that seam instead of stretching them to its endpoint.
        targets = []
        seams = []
        for _, anchors, free in _groups(landing):
            if not anchors:
                targets.append((free, free))
            elif len(anchors) > 1:
                count = len(seams)
                neighbors = defaultdict(set)
                for v in free:
                    for i, _ in v_tris[v]:
                        for end in post_state[i].verts_2x:
                            neighbors[end].add(post_state[i].pos_4x)
                for a in anchors:
                    edges = set()
                    for j, _ in v_tris[a]:
                        for m, end in enumerate(post_state[j].verts_2x):
                            b = _vkey(j, m)
                            if b not in pinned and neighbors[end] - {post_state[j].pos_4x}:
                                edges.add(b)
                    if len(edges) == 1:
                        seams.append((a, next(iter(edges)), free))
                # Fine cells need to slide along the rim. Pulling directly to
                # pinned points overstretches their shorter edges.
                if sub == 1 and len(seams) == count:
                    targets.append((anchors, free))
            elif sub == 1:
                targets.append((anchors, free))
        # On short fine-grid edges the center of a landing face can lag
        # behind its aligned rim and fold back into the adjacent cell.
        rims = []
        if sub > 1:
            for i in sorted(moving_ids):
                ends = post_state[i].verts_2x
                a, b, v = (_vkey(i, k) for k in range(3))
                if v not in pinned:
                    (x, y), (xx, yy), (cx, cy) = [(gx_fn(u), gy_fn(w)) for u, w in ends]
                    sign = 1 if (xx - x) * (cy - y) > (yy - y) * (cx - x) else -1
                    rims.append((a, b, v, sign))
        duration = _MC_CORRIDOR_ALIGN_END - _MC_CORRIDOR_ALIGN_START
        start = _MC_CORRIDOR_FINE_ALIGN_START if sub > 1 else _MC_CORRIDOR_ALIGN_START
        u = max(0.0, min(1.0, (progress_t - start) / duration))
        align = u * u * (3 - 2 * u)

        centers = {_vkey(i, 2) for i in moving_ids}
        u = max(0.0, min(1.0, (progress_t - _MC_CORRIDOR_ALIGN_END) / duration))
        center_align = u * u * (3 - 2 * u)

        # Hand off to packet constraints before the layers invert and land.
        # On fine grids seed all free vertices over the same interval, before
        # rim alignment can trap a center on the wrong side of a pocket.
        span = _MC_CORRIDOR_FINE_SEED_END - _MC_CORRIDOR_FINE_SEED_START
        u = max(0.0, min(1.0, (progress_t - _MC_CORRIDOR_FINE_SEED_START) / span))
        panel_weight = 1.0 - u * u * (3 - 2 * u)
        if sub > 1:
            seed = _MC_CORRIDOR_FINE_SEED_FRAC * u * u * (3 - 2 * u)
            for vk in sorted_v_keys:
                if vk not in pinned:
                    i, k = v_tris[vk][0]
                    x, y = post_state[i].verts_2x[k]
                    pos[vk][0] += seed * (gx_fn(x) - pos[vk][0])
                    pos[vk][1] += seed * (gy_fn(y) - pos[vk][1])

        def _project_packets() -> None:
            shifts = {}
            for side, anchors, free in packets:
                refs = anchors or free
                x, y = (sum(pos[v][j] for v in refs) / len(refs) for j in (0, 1))
                base = sum(z_vk_mean[v] for v in refs) / len(refs)
                if anchors:
                    z = sum(pos[v][2] for v in anchors) / len(anchors)
                else:
                    # Keep the clearance already achieved by the outermost layer.
                    outer = min if side < 0 else max
                    z = outer(pos[v][2] - (z_vk_mean[v] - base) * thickness for v in free)
                # Hard bounds can put different ranks on the same floor or cap.
                # Measure the actual gap before writing any node in this packet.
                gap = min(abs(pos[v][2] - pos[o][2]) for v in free for o in anchors + free if o != v)
                for v in free:
                    dx, dy, weight = offsets[v]
                    weight = max(weight, 1 - gap / (layer_step * _MC_CORRIDOR_CLAMP_FRAC))
                    if weight > 0:
                        shifts[v] = weight * dx, weight * dy
                    pos[v][:] = [x, y, z + (z_vk_mean[v] - base) * thickness]
            if align:
                # Adjacent cells meet in XY. Leave Z to the pocket constraints.
                for refs, free in targets:
                    # A face center landing on a hinge needs room to clear
                    # the stationary pocket before reaching its endpoint.
                    pull = align
                    if refs is not free and refs[0] in centers:
                        pull = center_align
                    for j in (0, 1):
                        mean = sum(pos[v][j] for v in refs) / len(refs)
                        for v in free:
                            pos[v][j] += pull * (mean - pos[v][j])
                # Close the normal gap before the free paths finish converging.
                seam_weight = min(1.0, _MC_CORRIDOR_SEAM_ACCEL * align)
                for a, b, free in seams:
                    x, y = pos[a][:2]
                    dx, dy = pos[b][0] - x, pos[b][1] - y
                    length_sq = dx * dx + dy * dy
                    if length_sq < _MC_CORRIDOR_MIN_LENGTH_SQ:
                        continue
                    for v in free:
                        px, py = pos[v][:2]
                        along = ((px - x) * dx + (py - y) * dy) / length_sq
                        pos[v][0] += seam_weight * (x + along * dx - px)
                        pos[v][1] += seam_weight * (y + along * dy - py)

                for a, b, v, sign in rims:
                    x, y = pos[a][:2]
                    dx, dy = pos[b][0] - x, pos[b][1] - y
                    length_sq = dx * dx + dy * dy
                    if length_sq < _MC_CORRIDOR_MIN_LENGTH_SQ:
                        continue
                    cross = dx * (pos[v][1] - y) - dy * (pos[v][0] - x)
                    if sign * cross < 0:
                        pos[v][0] += align * cross * dy / length_sq
                        pos[v][1] -= align * cross * dx / length_sq
            for v, (dx, dy) in shifts.items():
                pos[v][0] += dx
                pos[v][1] += dy

        packet_fn = _project_packets

    # Earlier alignment fights the opening arc and can create new
    # crossings. Wait until the pocket clamps are nearly settled.
    seam_weight = _smooth_ramp(late_weight, 0.85, 1.0)
    landing_rays = defaultdict(dict)
    # At a swivel or waterbomb tip, several edges converge on a single
    # projected seam.
    if fold_type in ("swivel", "waterbomb") and seam_weight:
        for i in moving_ids:
            for k in range(3):
                a = _vkey(i, k)
                if a in pinned:
                    for j in range(3):
                        if j != k:
                            landing_rays[post_state[i].verts_2x[k], post_state[i].verts_2x[j]][_vkey(i, j)] = a
    has_any_pocket = has_below_base or pocket_contact
    active_panels = not is_cp_collapse and bool(step_cache["panels"]) and panel_weight > 0
    iterations = _MC_PANEL_ITERATIONS if active_panels else _MC_PBD_ITERATIONS
    # Hand off to the late strain pass before Z bounds start rotating faces.
    fade = min(1.0, max(0.0, (progress_t - 0.5) / (_MC_POCKET_CAP_T_START - 0.5)))
    # Fixed pins carry display-only pocket lift in addition to layer
    # height. Free vertices retain their physical travel above the sheet.
    sheet_offsets = None
    # Opposing passes need separate heights as the pocket closes.
    # Hand off to the contact frame around vertical, before caps engage.
    sheet_weight = 1 - _smooth_ramp(progress_t, 0.45, _MC_POCKET_CAP_T_START) if has_below_base else 1.
    if active_panels and pinned and sheet_weight:
        sheet_offsets = {v: pos[v][2] if v in pinned else z_vk_mean[v] for v in pos}
    mechanism = step_cache["mechanism"]
    analytic = staged_strip or fold_type in ("swivel", "waterbomb", "miter_squash", "twist")
    # Analytic chords replace every free vertex and reset every pin.
    if mechanism is None or not analytic:
        _relax_mc_vertices_pbd(
            pos,
            pinned,
            edge_list,
            fp_list,
            sheet_offsets=sheet_offsets,
            sheet_weight=sheet_weight,
            panel_offsets={v: layer_off_w * z_vk_mean[v] for v in pos} if active_panels or staged_strip else None,
            seam_weight=seam_weight,
            landing_rays=[tuple(ray.items()) for ray in landing_rays.values() if len(ray) > 1],
            panels=step_cache["panels"],
            faces=step_cache["faces"],
            panel_weight=panel_weight,
            pocket_contact=pocket_contact,
            panel_repair_weight=panel_weight * (1 - fade * fade * (3 - 2 * fade)),
            panel_passes=1 if is_cp_collapse else _MC_PANEL_PASSES,
            iterations=_MC_POCKET_PBD_ITERATIONS if has_any_pocket else iterations,
            fp_stiffness=_MC_POCKET_FP_STIFFNESS if (not is_cp_collapse and has_any_pocket) else _MC_FOLD_PAIR_STIFFNESS,
            enforce_fp_xy=(not is_cp_collapse) and has_z_info,
            v_always_floor=v_always_floor,
            v_always_cap=v_always_cap,
            v_late_floor=v_late_floor,
            v_late_cap=v_late_cap,
            v_lifted_late_cap_base=v_lifted_late_cap_base,
            v_lifted_always_floor_base=v_lifted_always_floor_base,
            v_lowered_late_floor_base=v_lowered_late_floor_base,
            v_lowered_always_cap_base=v_lowered_always_cap_base,
            lift_dz_fn=_lift_dz,
            low_dz_fn=_low_dz,
            mm_corner_pairs=mm_list,
            late_weight=late_weight,
            xy_align_w=xy_align_w,
            z_gs_iters=_MC_MOV_MOV_Z_GS_ITERS,
            v_lifted_cap_cids=v_lifted_cap_cids if is_cp_collapse else None,
            v_lifted_flr_cids=v_lifted_flr_cids if is_cp_collapse else None,
            v_lowered_flr_cids=v_lowered_flr_cids if is_cp_collapse else None,
            v_lowered_cap_cids=v_lowered_cap_cids if is_cp_collapse else None,
            lift_dz_comp_fn=cp_lift_dz_comp_fn,
            low_dz_comp_fn=cp_low_dz_comp_fn,
            pocket_late_weight=sink_weight if sink_arc else (1.0 if is_cp_collapse and not corridor_miter else None),
            stat_proj_fn=cp_stat_proj_fn,
            packet_fn=packet_fn,
            staged_strip=staged_strip,
        )

        if staged_strip:
            _project_strip(final=True)
            # Joining a seam can move the opposite face into a stationary
            # pocket. Give contact the last pass, without snapping it back.
            if cp_stat_proj_fn is not None:
                for _ in range(_MC_CP_POST_GS_MAX_STAT_PASSES):
                    if cp_stat_proj_fn(1.0) <= _MC_CP_POST_GS_STAT_PEN_TOL:
                        break
            # Contact can displace just one corner. Restore the relative
            # height only where it inverted, keeping the seam as reference.
            # Strips use layer_off_w == 1, so the full ranked gap applies.
            for v, w, gap, seam, free in strip_order:
                actual = gap + (pos[v][2] - z_vk_mean[v]) - (pos[w][2] - z_vk_mean[w])
                if actual * gap <= 0:
                    z = sum(pos[u][2] - z_vk_mean[u] for u in seam) / len(seam)
                    for u in free:
                        pos[u][2] = z + z_vk_mean[u]
    if mechanism is None and fold_type == "miter_squash" and not is_cp_collapse and seam_weight:
        # At a fixed rim the receiver, rather than the other moving
        # layers, defines the seam. Only remove transverse drift.
        fixed_edges = {tuple(sorted((ts.verts_2x[k], ts.verts_2x[k-1])))
                       for ts in post_state if ts.tri_id not in moving_set for k in range(3)}
        for i in moving_ids:
            verts = post_state[i].verts_2x
            for k in range(3):
                a = _vkey(i, k)
                if a not in pinned:
                    continue
                for j in range(3):
                    b = _vkey(i, j)
                    if b in pinned or tuple(sorted((verts[k], verts[j]))) not in fixed_edges:
                        continue
                    x, y = gx_fn(verts[j][0]) - pos[a][0], gy_fn(verts[j][1]) - pos[a][1]
                    dx, dy = pos[b][0] - pos[a][0], pos[b][1] - pos[a][1]
                    r = x * x + y * y
                    if dx * x + dy * y <= 0 or r < 1e-10:
                        continue
                    # Scale by rest length. Allow more correction on a
                    # foreshortened edge and fade out on divergent paths.
                    error = (x * dy - y * dx) / r
                    limit = min(0.05, 0.005 + 0.25 * max(0., 1 - (dx * x + dy * y) / r))
                    shift = seam_weight * (1 - _smooth_ramp(abs(error), limit, limit + 0.015)) * error
                    pos[b][0] += shift * y
                    pos[b][1] -= shift * x
    bend = None
    if sink_arc:
        # Keep all three coordinates on the same trajectory. Restoring
        # intermediate PBD heights after landing would reopen the packet.
        theta = math.pi * (progress_t + (1 - progress_t) * sink_weight)
        along = (1 - math.cos(theta)) / 2
        height = pass_side[moving_ids[0]] * math.sin(theta) / 2
        if _MC_SINK_OPEN_START < progress_t < _MC_SINK_LANDING:
            # Open before the stack arrives. Once vertical, match its angle
            # so the existing peel and layer offsets separate parallel faces.
            opening = _smooth_ramp(progress_t, _MC_SINK_OPEN_START, 0.5)
            angle = math.pi / 2 * opening if progress_t < 0.5 else math.pi - theta
            chords = ((v_pre_all[i][k], (gx_fn(x), gy_fn(y)))
                      for i in moving_ids for k, (x, y) in enumerate(post_state[i].verts_2x))
            bend = _sink_receiver_map(chords, angle, pass_side[moving_ids[0]], sub)
        for vk, pt in pos.items():
            # The entire packet, including the pinned row, follows the
            # same rotation. Only the receiver carries the pocket lift.
            i, k = v_tris[vk][0]
            x, y = v_pre_all[i][k]
            ex, ey = post_state[i].verts_2x[k]
            dx, dy = gx_fn(ex) - x, gy_fn(ey) - y
            pt[:] = x + along * dx, y + along * dy, z_vk_mean[vk] + height * math.hypot(dx, dy)

    miter_plane_meta: Optional[Tuple[Any, int, bool, bool, bool, float]] = None
    miter_skin: Optional[Dict[int, float]] = None
    if mechanism is not None:
        miter = fold_type == "miter_squash"
        twist = fold_type == "twist"
        planned = strip_waypoints if staged_strip else None
        # Keep a common sheet until the last half-turn reaches the pocket.
        if swivel_sides:
            # Keep a thin ordered stack around the receiving plane while
            # turning. Restore display spacing as the packet lands.
            separate = max(0.008 / max(layer_step * max(hq_eff.values()), 0.008),
                           _smooth_ramp(progress_t, 0.46, 0.50))
            receiver = (
                z_stat_base_of[swivel_stat_tid]
                if swivel_stat_tid is not None
                else next(z for i, z in enumerate(z_stat_base_of) if i not in moving_set)
            )
            view = -1 if gx_fn(0) > gx_fn(2) else 1
        elif staged_strip:
            separate = _smooth_ramp(progress_t, 0.46, 0.50)
        elif miter:
            separate = _smooth_ramp(progress_t, 0.60, 0.625)
        elif twist:
            separate = _smooth_ramp(progress_t, 0.62, 0.68)
        else:
            separate = _smooth_ramp(progress_t, 0.84, 0.94)
        miter_stages = step_cache["miter_stages"]
        separate = max(
            1 - _smooth_ramp(progress_t, 0.0, 0.02 if swivel_sides else (0.04 if miter_stages else 0.12)),
            separate,
        )
        swivel_stage = 0
        swivel_u = 0.0
        miter_stage_idx = 0
        if planned:
            count = len(next(iter(planned.values()))) + 1
            phase = min(1.0, progress_t / 0.46) * count
            stage = min(int(phase), count - 1)
            u = phase - stage
            swivel_stage = stage
            swivel_u = u
            # Come to rest at the change of hinge and at pocket entry.
            angle = math.pi * (u**3 * (10 + u * (-15 + 6 * u)) if swivel_sides else u)
        elif miter_stages:
            intervals_m = miter_stages["intervals"]
            if progress_t <= intervals_m[0][0]:
                miter_stage_idx, u = 0, 0.0
            elif progress_t >= intervals_m[-1][1]:
                miter_stage_idx, u = len(intervals_m) - 1, 1.0
            else:
                miter_stage_idx = len(intervals_m) - 1
                for idx_m, (t0_m, t1_m) in enumerate(intervals_m):
                    if progress_t <= t1_m:
                        miter_stage_idx = idx_m
                        break
                t0_m, t1_m = intervals_m[miter_stage_idx]
                u = max(0.0, min(1.0, (progress_t - t0_m) / (t1_m - t0_m)))
            angle = math.pi * (u**3 * (10 + u * (-15 + 6 * u)))
        else:
            landing = 0.46 if staged_strip else 0.60 if miter or twist else 0.85
            angle = math.pi * _smooth_ramp(progress_t, 0.0, landing)
        along = (1 - math.cos(angle)) / 2
        height = (-1 if staged_strip else 1) * math.sin(angle) / 2
        swivel_u_ax = (swivel_u, swivel_u)
        swivel_ang_ax = (angle, angle)
        swivel_along_ax = (along, along)
        swivel_height_ax = (height, height)
        if swivel_sides and swivel_stage == 1 and swivel_inner_ax >= 0:
            u_in = max(0.0, min(1.0, (swivel_u - 0.20) / 0.40))
            u_out = max(0.0, min(1.0, (swivel_u - 0.20) / 0.80))
            a_in = math.pi * (u_in**3 * (10 + u_in * (-15 + 6 * u_in)))
            a_out = math.pi * (u_out**3 * (10 + u_out * (-15 + 6 * u_out)))
            if swivel_inner_ax == 0:
                swivel_u_ax = (u_in, u_out)
                swivel_ang_ax = (a_in, a_out)
            else:
                swivel_u_ax = (u_out, u_in)
                swivel_ang_ax = (a_out, a_in)
            swivel_along_ax = ((1 - math.cos(swivel_ang_ax[0])) / 2, (1 - math.cos(swivel_ang_ax[1])) / 2)
            swivel_height_ax = (-math.sin(swivel_ang_ax[0]) / 2, -math.sin(swivel_ang_ax[1]) / 2)
        settle = _smooth_ramp(progress_t, 0.6, 0.85)
        # On deep miters, equal arc heights at the two corners leave
        # opposite hinge branches indistinguishable near vertical. Seed
        # the rigid fit with the diagonal component of the chord.
        deep_miter = miter and any(
            math.dist(a, b) > sub * min(gw, gh)
            for i in moving_ids for a, b in zip(pre_state[i].verts_2x, post_state[i].verts_2x)
        )
        delta = []
        ms_cur_v = miter_stages["stages"][miter_stage_idx][0] if miter_stages else None
        ms_nxt_v = miter_stages["stages"][miter_stage_idx][1] if miter_stages else None
        for v, (x, y) in zip(mechanism.nodes, mechanism.rest):
            i, k = v_tris[v][0]
            a, b = post_state[i].verts_2x[k]
            if miter_stages:
                su, sw = ms_cur_v[i][k]
                eu, ew = ms_nxt_v[i][k]
                sx, sy = gx_fn(su), gy_fn(sw)
                dx, dy = gx_fn(eu) - sx, gy_fn(ew) - sy
                delta.append((sx - x + dx * along, sy - y + dy * along, math.hypot(dx, dy) * height))
            elif analytic:
                sx, sy = x, y
                if planned:
                    points = planned[str(i)]
                    if stage:
                        u, w = points[stage - 1][k]
                        sx, sy = gx_fn(u), gy_fn(w)
                    if stage < len(points):
                        a, b = points[stage][k]
                dx, dy = gx_fn(a) - sx, gy_fn(b) - sy
                # Opposing twist arms need opposite heights to select
                # the same rotation branch on both sides of vertical.
                cur_along = along
                cur_height = height
                if swivel_sides and stage and swivel_inner_ax >= 0:
                    ax_v = int(dx == 0)
                    cur_along = swivel_along_ax[ax_v]
                    cur_height = swivel_height_ax[ax_v]
                dz = (dx if twist else math.hypot(dx, dy)) * cur_height
                if deep_miter:
                    dz = abs((-dx if gx_fn(0) > gx_fn(2) else dx) + dy) * cur_height
                if swivel_sides:
                    if stage:
                        dz *= view * -swivel_sides[int(dx == 0)]
                    elif v in swivel_s0_view:
                        dz *= -swivel_s0_view[v]
                    else:
                        dz *= view
                delta.append((sx - x + dx * cur_along, sy - y + dy * cur_along, dz))
            else:
                px, py, pz = pos[v]
                delta.append((
                    px + settle * (gx_fn(a) - px) - x,
                    py + settle * (gy_fn(b) - py) - y,
                    (1 - settle) * (pz - z_vk_mean[v]),
                ))
        side = -1 if staged_strip else int(fold_type in ("swivel", "waterbomb"))
        joined = False
        if miter:
            # Opposing layers covering the same facet must travel together.
            upper = {(pre_state[i].pos_4x, post_state[i].pos_4x) for i in moving_ids if pass_side[i] > 0}
            joined = any((pre_state[i].pos_4x, post_state[i].pos_4x) in upper for i in moving_ids if pass_side[i] < 0)
            side = 1
        shifts = delta if (planned or miter_stages) else _fit_panel_motion(mechanism, delta, side, analytic and not staged_strip)
        rise = 0.0 if pinned else max(0.0, -min(dz for _, _, dz in shifts))
        top = (
            max((z for i, z in enumerate(z_stat_base_of) if i not in moving_set), default=base_hover)
            if miter
            else base_hover
        )
        # Keep joined hinges within the adjacent layers as the stack opens.
        if has_below_base:
            top = min(top, base_hover + (2 + 3 * _smooth_ramp(progress_t, 0.5, 0.56)) * layer_step)
        # Deep packets can use the underside arc with projected clearance.
        sum_ps = sum(pass_side[i] for i in moving_ids)
        mov_under_stat = False
        if miter and joined and z_post_fn is not None:
            stat_max_post_by_pos: Dict[Tuple[int, int], int] = {}
            mov_max_post_by_pos: Dict[Tuple[int, int], int] = {}
            for i in range(num_tris):
                p4 = post_state[i].pos_4x
                zv = z_post_fn(post_state[i])
                if i not in moving_set:
                    if p4 not in stat_max_post_by_pos or zv > stat_max_post_by_pos[p4]:
                        stat_max_post_by_pos[p4] = zv
                else:
                    if p4 not in mov_max_post_by_pos or zv > mov_max_post_by_pos[p4]:
                        mov_max_post_by_pos[p4] = zv
            top_stat_cells = 0
            top_mov_cells = 0
            for p4, m_max in mov_max_post_by_pos.items():
                s_max = stat_max_post_by_pos.get(p4)
                if s_max is not None:
                    if s_max > m_max:
                        top_stat_cells += 1
                    else:
                        top_mov_cells += 1
            if top_stat_cells > top_mov_cells:
                mov_under_stat = True
        below = (
            joined
            and (sum_ps < 0 or mov_under_stat)
            and (deep_miter or all(
                math.dist(a, b) <= 4 * sub * _MC_BELOW_LIFT_MAX_FRAC * max(gw, gh)
                for i in moving_ids
                for a, b in zip(pre_state[i].verts_2x, post_state[i].verts_2x)
            ))
        )
        # Choose the swing side for the packet as a whole. An underside
        # waterbomb must never slice through its stationary receiver.
        under_packet = (fold_type in ("waterbomb", "swivel") and has_below_base
                        and all(pass_side[i] < 0 for i in moving_ids))
        # Apply a single depth projection to the packet, preserving flat
        # faces while keeping the underside arc within table clearance.
        depth_scale = 1.0
        if under_packet or (deep_miter and has_below_base and (below or not joined)):
            clearance = _MC_BELOW_LIFT_MAX_FRAC * max(gw, gh)
            depth_scale = clearance / max(clearance, max((p[2] for p in shifts), default=0.0))
        if joined and progress_t <= 0.5:
            top = min(top, base_hover + (1 + 2 * rank_mix) * layer_step)
        if miter and not corridor_miter and not below:
            mov_pos_4x = {pre_state[i].pos_4x for i in moving_ids} | {post_state[i].pos_4x for i in moving_ids}
            ov_stat_top = max(
                (
                    z_stat_base_of[i]
                    for i in range(num_tris)
                    if i not in moving_set
                    and (pre_state[i].pos_4x in mov_pos_4x or post_state[i].pos_4x in mov_pos_4x)
                ),
                default=base_hover,
            )
            if ov_stat_top > top:
                top = ov_stat_top

        def sheet_z(v: _MCVKey) -> float:
            i = v_tris[v][0][0]
            level = top if (pass_side[i] > 0 or joined) else base_hover
            if below:
                level = base_hover
            if swivel_sides:
                level = receiver
            return level + separate * (z_vk_mean[v] - level)

        for v in pinned:
            i, k = v_tris[v][0]
            pos[v][:] = (*v_pre_all[i][k], sheet_z(v))
        for v, (x, y), (dx, dy, dz) in zip(mechanism.nodes, mechanism.rest, shifts):
            i = v_tris[v][0][0]
            direction = -1 if below or under_packet else pass_side[i] if miter and not joined else 1
            pos[v][:] = x + dx, y + dy, sheet_z(v) + rise + direction * dz * depth_scale
        layer_off_w = separate
        if miter and not corridor_miter:
            miter_plane_meta = (miter_stages, miter_stage_idx, joined, below, under_packet, separate)
            if miter_sort_h is not None and moving_ids:
                gz_pre = [float(z_pre_eff(pre_state[i])) for i in range(num_tris)]
                gz_post = [
                    float(z_post_fn(post_state[i]) if z_post_fn is not None else post_state[i].z)
                    for i in range(num_tris)
                ]
                if miter_stages is not None:
                    stages_g = miter_stages["stages"]
                    intervals_g = miter_stages["intervals"]
                    stage_dir_g = miter_stages["stage_dir"]
                    g_states: List[List[float]] = [gz_pre]
                    for _, _, act_set_g in stages_g[:-1]:
                        prev_g = g_states[-1]
                        inact_g = [prev_g[i] for i in moving_ids if i not in act_set_g]
                        act_g = [prev_g[i] for i in moving_ids if i in act_set_g]
                        nxt_g = list(prev_g)
                        if stage_dir_g > 0:
                            base_g = (max(inact_g) + 1.0) if inact_g else 0.0
                            hi_g = max(act_g)
                            for i in act_set_g:
                                nxt_g[i] = base_g + (hi_g - prev_g[i])
                        else:
                            base_g = (min(inact_g) - 1.0) if inact_g else 0.0
                            lo_g = min(act_g)
                            for i in act_set_g:
                                nxt_g[i] = base_g - (prev_g[i] - lo_g)
                        g_states.append(nxt_g)
                    g_states.append(gz_post)
                    if progress_t <= intervals_g[0][0]:
                        gz_cur = g_states[0]
                    elif progress_t >= intervals_g[-1][1]:
                        gz_cur = g_states[-1]
                    else:
                        t0_g, t1_g = intervals_g[miter_stage_idx]
                        u_g = max(0.0, min(1.0, (progress_t - t0_g) / (t1_g - t0_g)))
                        w_g = _smooth_ramp(u_g, 0.47, 0.53)
                        g0 = g_states[miter_stage_idx]
                        g1 = g_states[miter_stage_idx + 1]
                        gz_cur = [(1.0 - w_g) * g0[i] + w_g * g1[i] for i in range(num_tris)]
                else:
                    r_g = _smooth_ramp(progress_t, 0.27, 0.33)
                    gz_cur = [(1.0 - r_g) * gz_pre[i] + r_g * gz_post[i] for i in range(num_tris)]
                m_h_lo = min(gz_cur[i] for i in moving_ids)
                m_h_hi = max(gz_cur[i] for i in moving_ids)
                miter_skin_step = min(0.5 * layer_step, 0.001)
                miter_skin = {}
                for i in moving_ids:
                    dir_i = -1 if (below or under_packet) else (pass_side[i] if not joined else 1)
                    if dir_i >= 0:
                        miter_skin[i] = (gz_cur[i] - m_h_lo + 1.0) * miter_skin_step
                    else:
                        miter_skin[i] = (gz_cur[i] - m_h_hi - 1.0) * miter_skin_step
        if staged_strip:
            skin = dict.fromkeys(moving_ids, 0.001)
            if swivel_sides:
                # Keep every moving layer strictly on its own side of the
                # stationary receiver while preserving stack order.
                stacks = {}
                for i in moving_ids:
                    if strip_waypoints:
                        if swivel_stage >= 1:
                            s_key = post_state[i].pos_4x
                        else:
                            v1_i = strip_waypoints[str(i)][0]
                            wp0_pos = (sum(p[0] for p in v1_i), sum(p[1] for p in v1_i))
                            s_key = (pre_state[i].pos_4x, wp0_pos)
                    else:
                        s_key = partners.get(i, i)
                    stacks.setdefault(s_key, []).append(i)
                stat_h_cur = swivel_h_eff[swivel_stat_tid] if (swivel_h_eff is not None and swivel_stat_tid is not None) else 0.0
                stat_hq_cur = hq_eff[swivel_stat_tid] if swivel_stat_tid is not None else 0.0
                for stack in stacks.values():
                    if swivel_h_eff is not None and swivel_stat_tid is not None:
                        below_s = [
                            i for i in stack
                            if swivel_h_eff[i] < stat_h_cur - 1e-9
                            or (abs(swivel_h_eff[i] - stat_h_cur) <= 1e-9 and hq_eff[i] < stat_hq_cur)
                        ]
                        below_set = set(below_s)
                        above_s = [i for i in stack if i not in below_set]
                        below_s.sort(key=lambda i: (z_stat_base_of[i], hq_eff[i], i))
                        above_s.sort(key=lambda i: (z_stat_base_of[i], hq_eff[i], i))
                        for rank, i in enumerate(below_s):
                            skin[i] = 0.001 + 0.0005 * (len(below_s) - 1 - rank)
                        for rank, i in enumerate(above_s):
                            skin[i] = -(0.001 + 0.0005 * rank)
                    else:
                        stack.sort(key=z_stat_base_of.__getitem__)
                        for rank, i in enumerate(stack):
                            skin[i] = 0.001 * ((len(stack) - 1) / 2 - rank)
            else:
                for i, j in partners.items():
                    skin[i if z_stat_base_of[i] < z_stat_base_of[j] else j] += 0.001

    raw_mov_verts: Dict[int, List[Vec3]] = {}
    for tid in moving_ids:
        pts_m: List[Vec3] = []
        for k in range(3):
            vk = _vkey(tid, k)
            pv = pos[vk]
            z = pv[2] + _corner_z_off(tid, vk)
            if mechanism and staged_strip:
                z -= (1 - separate) * skin[tid]
            elif miter_skin is not None:
                z += (1.0 - separate) * miter_skin[tid]
            pts_m.append((pv[0], pv[1], z))
        raw_mov_verts[tid] = pts_m

    swivel_planes: Dict[int, Tuple[Vec3, float]] = {}
    if mechanism and swivel_sides and swivel_cover_hinge and swivel_stage == 1 and 0.0 < swivel_u < 1.0:
        active_hinges: Set[Tuple[int, float, int]] = set()
        for tid, hinge_key in swivel_cover_hinge.items():
            ax, h_2x, s1_v = hinge_key
            u_c = swivel_u_ax[ax]
            if swivel_inner_ax >= 0 and ax == 1 - swivel_inner_ax:
                if not (0.0 < swivel_u < 1.0):
                    continue
                if swivel_u < 0.20:
                    u_op = swivel_u / 0.20
                    phi = 0.5 * math.pi * (u_op**3 * (10 + u_op * (-15 + 6 * u_op)))
                elif u_c < 0.5:
                    phi = 0.5 * math.pi
                else:
                    phi = math.pi - swivel_ang_ax[ax]
            else:
                if not (0.0 < u_c < 1.0):
                    continue
                ang_c = swivel_ang_ax[ax]
                phi = ang_c if u_c < 0.5 else (math.pi - ang_c)
            cos_p = math.cos(phi)
            sin_p = math.sin(phi)
            active_hinges.add(hinge_key)
            h_g = gx_fn(h_2x) if ax == 0 else gy_fn(h_2x)
            pts_m = raw_mov_verts[tid]
            c_ax = (pts_m[0][ax] + pts_m[1][ax] + pts_m[2][ax]) / 3.0
            sign_r = 1.0 if c_ax >= h_g else -1.0
            z_base_tri = (pts_m[0][2] + pts_m[1][2] + pts_m[2][2]) / 3.0
            new_pts: List[Vec3] = []
            for px, py, pz in pts_m:
                if ax == 0:
                    r = px - h_g
                    new_pts.append((h_g + r * cos_p, py, pz + s1_v * abs(r) * sin_p))
                else:
                    r = py - h_g
                    new_pts.append((px, h_g + r * cos_p, pz + s1_v * abs(r) * sin_p))
            raw_mov_verts[tid] = new_pts
            nrm = (-sign_r * s1_v * sin_p, 0.0, cos_p) if ax == 0 else (0.0, -sign_r * s1_v * sin_p, cos_p)
            swivel_planes[tid] = (nrm, z_base_tri)
        for tid, hinge_key in swivel_s1_hinge.items():
            if hinge_key not in active_hinges:
                continue
            ax, h_2x, s1_v = hinge_key
            u_c = swivel_u_ax[ax]
            if not (0.5 <= u_c < 1.0):
                continue
            phi = math.pi - swivel_ang_ax[ax]
            cos_p = math.cos(phi)
            sin_p = math.sin(phi)
            h_g = gx_fn(h_2x) if ax == 0 else gy_fn(h_2x)
            v2 = post_state[tid].verts_2x
            c_ax = sum(gx_fn(p[0]) if ax == 0 else gy_fn(p[1]) for p in v2) / 3.0
            sign_r = 1.0 if c_ax >= h_g else -1.0
            z_base_tri = receiver + separate * (z_stat_base_of[tid] - receiver) + rise - (1 - separate) * skin[tid]
            nrm = (-sign_r * s1_v * sin_p, 0.0, cos_p) if ax == 0 else (0.0, -sign_r * s1_v * sin_p, cos_p)
            swivel_planes[tid] = (nrm, z_base_tri)

    use_mc_pockets = miter_plane_meta is None
    z_lift = 0.0
    if has_below_base or (use_mc_pockets and mc_lowered_set) or (is_cp_collapse and any(h_pre[tid] > 0 for tid in range(num_tris))):
        min_z = base_hover
        for pts_m in raw_mov_verts.values():
            for _, _, pz in pts_m:
                if pz < min_z:
                    min_z = pz
        if use_mc_pockets and mc_lowered_set:
            for tid in mc_lowered_set:
                zb = z_stat_base_of[tid]
                if is_cp_collapse:
                    cid = cp_low_comp[tid]
                    for px0, py0 in v_pre_all[tid]:
                        _, _, zv = _cp_rigid_pt(cid, False, px0, py0, zb)
                        if zv < min_z:
                            min_z = zv
                else:
                    for px0, py0 in v_pre_all[tid]:
                        zv = zb - _low_dz(px0, py0)
                        if zv < min_z:
                            min_z = zv
        if min_z < base_hover:
            z_lift = base_hover - min_z

    miter_h_arr: Optional[List[float]] = None
    miter_h_lo = 0.0
    miter_h_hi = 0.0
    miter_eps_scale = 0.0
    if miter_plane_meta is not None:
        m_st_0, m_idx_0, _, _, _, m_sep_0 = miter_plane_meta
        miter_h_arr = (
            miter_h_states[m_idx_0]
            if (m_st_0 is not None and miter_h_states is not None)
            else [hp_eff[i] for i in range(num_tris)]
        )
        miter_h_lo = min(miter_h_arr)
        miter_h_hi = max(miter_h_arr)
        h_span = max(1.0, miter_h_hi - miter_h_lo + 2.0)
        miter_eps_scale = min(1e-4, (0.25 * layer_step) / (2.0 * h_span)) * (1.0 - m_sep_0)

    out_tris = []
    mov_pts = []
    for tid in range(num_tris):
        z_eff = (
            swivel_h_eff[tid]
            if swivel_h_eff is not None
            else (miter_sort_h[tid] if miter_sort_h is not None else ((1.0 - rank_mix) * hp_eff[tid] + rank_mix * hq_eff[tid]))
        )
        if tid not in moving_set:
            z_stat_base = (
                receiver + separate * (z_stat_base_of[tid] - receiver)
                if (mechanism and swivel_sides)
                else z_stat_base_of[tid]
            )
            z_stat = z_stat_base + z_lift
            if has_z_info and use_mc_pockets and tid in mc_lifted_set:
                if is_cp_collapse:
                    cid = cp_lift_comp[tid]
                    pts_s = [_cp_rigid_pt(cid, True, px0, py0, z_stat) for px0, py0 in v_pre_all[tid]]
                else:
                    pts_s = [(px0, py0, z_stat + _lift_dz(px0, py0)) for px0, py0 in v_pre_all[tid]]
                out_tris.append(
                    MultiCreaseTriResult(
                        verts_3d=(pts_s[0], pts_s[1], pts_s[2]),
                        draw_pass=4,
                        stack_rank=z_eff,
                        plane_normal=None,
                        plane_offset=None,
                        is_lifted_pocket=True,
                        pocket_side=1,
                    )
                )
            elif has_z_info and use_mc_pockets and tid in mc_lowered_set:
                if is_cp_collapse:
                    cid = cp_low_comp[tid]
                    pts_s = [_cp_rigid_pt(cid, False, px0, py0, z_stat) for px0, py0 in v_pre_all[tid]]
                else:
                    pts_s = [(px0, py0, z_stat - _low_dz(px0, py0)) for px0, py0 in v_pre_all[tid]]
                out_tris.append(
                    MultiCreaseTriResult(
                        verts_3d=(pts_s[0], pts_s[1], pts_s[2]),
                        draw_pass=-1,
                        stack_rank=z_eff,
                        plane_normal=None,
                        plane_offset=None,
                        is_lifted_pocket=False,
                        pocket_side=-1,
                    )
                )
            else:
                pts_s = [(px0, py0, z_stat) for px0, py0 in v_pre_all[tid]]
                out_tris.append(
                    MultiCreaseTriResult(
                        verts_3d=(pts_s[0], pts_s[1], pts_s[2]),
                        draw_pass=1,
                        stack_rank=z_eff,
                        plane_normal=(0.0, 0.0, 1.0),
                        plane_offset=z_stat,
                        is_lifted_pocket=False,
                        pocket_side=0,
                    )
                )
        else:
            pts_m = raw_mov_verts[tid]
            pts3 = (
                (pts_m[0][0], pts_m[0][1], pts_m[0][2] + z_lift),
                (pts_m[1][0], pts_m[1][1], pts_m[1][2] + z_lift),
                (pts_m[2][0], pts_m[2][1], pts_m[2][2] + z_lift),
            )
            sw_pl = swivel_planes.get(tid)
            p_nrm_m: Optional[Vec3] = sw_pl[0] if sw_pl is not None else None
            p_off_m: Optional[float] = (sw_pl[1] + z_lift) if sw_pl is not None else None
            if sw_pl is None and miter_plane_meta is not None and miter_h_arr is not None:
                p0, p1, p2 = pts3
                e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
                e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
                nx = e1y * e2z - e1z * e2y
                ny = e1z * e2x - e1x * e2z
                nz = e1x * e2y - e1y * e2x
                n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
                if n_len > 1e-12:
                    m_st, m_idx, m_joined, m_below, m_under, _ = miter_plane_meta
                    if m_st is not None:
                        mv = m_st["stages"][m_idx][0][tid]
                        s0 = (gx_fn(mv[0][0]), gy_fn(mv[0][1]))
                        s1 = (gx_fn(mv[1][0]), gy_fn(mv[1][1]))
                        s2 = (gx_fn(mv[2][0]), gy_fn(mv[2][1]))
                    else:
                        s0, s1, s2 = v_pre_all[tid]
                    area0 = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1])
                    ws = 1.0 if area0 >= 0.0 else -1.0
                    nx = (ws * nx) / n_len
                    ny = (ws * ny) / n_len
                    nz = (ws * nz) / n_len
                    cx = (p0[0] + p1[0] + p2[0]) / 3.0
                    cy = (p0[1] + p1[1] + p2[1]) / 3.0
                    cz = (p0[2] + p1[2] + p2[2]) / 3.0
                    dir_m = -1 if (m_below or m_under) else (pass_side[tid] if not m_joined else 1)
                    h_ref = (miter_h_hi + 1.0) if dir_m >= 0 else (miter_h_lo - 1.0)
                    p_nrm_m = (nx, ny, nz)
                    eps_w = max(0.0, 1.0 - 8.0 * abs(nz)) if miter_skin is not None else 1.0
                    p_off_m = cx * nx + cy * ny + cz * nz + (miter_h_arr[tid] - h_ref) * miter_eps_scale * eps_w
            out_tris.append(
                MultiCreaseTriResult(
                    verts_3d=pts3,
                    draw_pass=0 if (has_below_base and arch_sign_by_tid[tid] < 0.0) else 2,
                    stack_rank=z_eff,
                    plane_normal=p_nrm_m,
                    plane_offset=p_off_m,
                )
            )

        # Establish monotone ranks with flat faces before opening the pockets.
        # Applying both changes at once can tilt a flap through its neighbor.
        if corridor_miter and progress_t < _MC_CORRIDOR_OPEN_END:
            u = progress_t / _MC_CORRIDOR_OPEN_END
            r = min(1.0, 2 * u)
            rank_w = r * r * (3 - 2 * r)
            u = max(0.0, 2 * u - 1)
            w = u * u * (3 - 2 * u)
            tri = out_tris[-1]
            z0 = base_hover + (h_pre[tid] + rank_w * (z_eff - h_pre[tid])) * layer_step
            verts = tuple(
                (x0 + w * (x - x0), y0 + w * (y - y0), z0 + w * (z - z0))
                for (x0, y0), (x, y, z) in zip(v_pre_all[tid], tri.verts_3d)
            )
            out_tris[-1] = replace(
                tri, verts_3d=verts, stack_rank=h_pre[tid] + rank_w * (z_eff - h_pre[tid]),
                plane_offset=verts[0][2] if tri.plane_offset is not None else None,
            )
        if tid in moving_set:
            mov_pts.extend(out_tris[-1].verts_3d)

    if bend is not None:
        strip_normal = getattr(bend, "strip_normal", None)
        in_strip = getattr(bend, "in_strip", None)
        for i, tri in enumerate(out_tris):
            if i not in moving_set:
                if strip_normal is not None and in_strip is not None and in_strip(tri.verts_3d):
                    p_nrm: Optional[Vec3] = strip_normal
                    p_off: Optional[float] = (tri.verts_3d[0][2] + tri.verts_3d[1][2] + tri.verts_3d[2][2]) / 3.0
                else:
                    p_nrm = None
                    p_off = None
                out_tris[i] = replace(
                    tri,
                    verts_3d=tuple(map(bend, tri.verts_3d)),
                    plane_normal=p_nrm,
                    plane_offset=p_off,
                )
            elif strip_normal is not None:
                out_tris[i] = replace(
                    tri,
                    plane_normal=strip_normal,
                    plane_offset=z_stat_base_of[i] + z_lift,
                )
        # A downward bend can carry the far edge below the table.
        lift = base_hover - min(z for tri in out_tris for _, _, z in tri.verts_3d)
        if lift > 0:
            out_tris = [replace(tri, verts_3d=tuple((x, y, z + lift) for x, y, z in tri.verts_3d))
                        for tri in out_tris]
            mov_pts = [pt for i in moving_ids for pt in out_tris[i].verts_3d]

    return MultiCreaseSolveResult(tris=out_tris, moving_pts=mov_pts, hover_lift=0.0)


_LOCKING_SWING_END = 0.90  # Match web/app.js.


def _smooth_ramp(t: float, start: float, end: float) -> float:
    u = min(1.0, max(0.0, (t - start) / (end - start)))
    return u * u * (3 - 2 * u)


def build_step_3d_scene(
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    progress: Optional[float] = None,
) -> Step3DScene:
    """Build a 3D perspective scene for `step` transitioning `pre_state -> post_state`.

    For underneath mountain weaves/tucks (`folds_under`), flips the view 180° (left-to-right,
    matching the paper turn-over convention) to the active underside so the base rests flat on
    the tabletop, ALL interlocking flaps are visible in full color, only the receiving pocket
    flap peels upward, and the moving flap hinges smoothly into the wide-open pocket mouth.
    """
    from .engine import get_topology

    gw = design.grid_w
    gh = design.grid_h
    subgrid = max(1, design.subgrid)
    scale2x = 2.0 * subgrid
    t = _DEFAULT_PROGRESS.get(step.fold_type, 0.50) if progress is None else max(0.0, min(1.0, float(progress)))
    s = 0.5 * (1.0 - math.cos(math.pi * t))
    sin_t = math.sin(math.pi * t)

    moving_set = set(step.moved_tri_ids)
    moving_ids = sorted(moving_set)
    hinge_raw = _hinge_line_grid(step, gw, subgrid, grid_h=gh)
    is_hinged_fold = (
        hinge_raw is not None
        and step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap")
    )
    folds_under = (
        (is_hinged_fold or step.fold_type in _UNDERSIDE_MC_FOLD_TYPES)
        and (not step.valley)
        and step.fold_type != "inside_reverse"
    )
    if not folds_under and step.fold_type in ("cp_collapse", "miter_squash") and moving_set:
        stat_ids = [t for t in range(len(post_state)) if t not in moving_set]
        if stat_ids:
            z_counts: Dict[int, int] = defaultdict(int)
            for t in stat_ids:
                z_counts[post_state[t].z] += 1
            z_anchor = min(z_counts.keys(), key=lambda z_val: (-z_counts[z_val], z_val))
            below_cnt = sum(1 for t in moving_set if post_state[t].z < z_anchor)
            if below_cnt * 10 >= len(moving_set) * 7:
                folds_under = True
    # A mountain fold swings the flap BEHIND the sheet, i.e. below the tabletop, which cannot be
    # drawn from above. Show every hinged mountain fold from the active underside instead (paper
    # turned over left-to-right): there it swings up toward the camera, and for weaves & pocket
    # tucks the tuck mouth faces the camera.
    underside_view = folds_under

    max_z_pre = max((ts.z for ts in pre_state), default=1)
    max_z_post = max((ts.z for ts in post_state), default=1)

    # Coordinate helpers that automatically mirror X & invert Z/nz when viewing the active underside
    def _gx(vx_2x: int) -> float:
        g = vx_2x / scale2x
        return (float(gw) - g) if underside_view else g

    def _gy(vy_2x: int) -> float:
        return vy_2x / scale2x

    def _z_pre(ts: TriangleState) -> int:
        return (max_z_pre - ts.z) if underside_view else ts.z

    def _z_post(ts: TriangleState) -> int:
        return (max_z_post - ts.z) if underside_view else ts.z

    def _nz_pre(ts: TriangleState) -> int:
        return (-ts.nz) if underside_view else ts.nz

    # Physical stacking height = rank WITHIN the local stack at each position (not the global
    # rank-compressed `z`, which can be 10+ even where only 2 sheets overlap and would render
    # thin paper as stepped cliffs that overlap neighbouring stacks in perspective).
    def _local_ranks(state: Sequence[TriangleState], z_fn) -> Dict[int, int]:
        stacks: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
        for ts in state:
            stacks[ts.pos_4x].append(ts)
        ranks: Dict[int, int] = {}
        for stk in stacks.values():
            stk.sort(key=z_fn)
            for k, ts in enumerate(stk):
                ranks[ts.tri_id] = k
        return ranks

    h_pre = _local_ranks(pre_state, _z_pre)
    h_post = _local_ranks(post_state, _z_post)
    max_z_all = max(max(h_pre.values(), default=1), max(h_post.values(), default=1), 1)

    hinge: Optional[Tuple[Vec2, Vec2]] = None
    if hinge_raw is not None:
        if underside_view:
            hinge = ((float(gw) - hinge_raw[0][0], hinge_raw[0][1]), (float(gw) - hinge_raw[1][0], hinge_raw[1][1]))
        else:
            hinge = hinge_raw

    # Classify stationary triangles sitting ABOVE vs BELOW the moving flap in the active view!
    post_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in post_state:
        post_by_pos[ts.pos_4x].append(ts)

    above_direct: Set[int] = set()
    below_direct: Set[int] = set()
    for tid in moving_set:
        mts = post_state[tid]
        m_zp = _z_post(mts)
        for other in post_by_pos[mts.pos_4x]:
            if other.tri_id not in moving_set:
                oz = _z_post(other)
                if oz > m_zp:
                    above_direct.add(other.tri_id)
                elif oz < m_zp:
                    below_direct.add(other.tri_id)

    # Identify stationary triangles physically edge-connected to `moving_set` along the hinge
    topo = get_topology(gw * subgrid, gh * subgrid)
    hinge_attached_pre_z: Set[int] = set()
    for tid in moving_set:
        for nb, _ in topo.adj[tid]:
            if nb not in moving_set:
                hinge_attached_pre_z.add(_z_pre(pre_state[nb]))

    # Expand `above_direct` to connected co-layer triangles of the SAME receiving pocket flap
    # (only excluding the bottom-most base layer resting on the tabletop!).
    base_z_floor = min((_z_pre(ts) for ts in pre_state), default=0)
    lifted_pocket_set: Set[int] = set()
    locking_packet = (step.fold_type == "pocket_tuck" and moving_set and hinge is not None
                      and (step.compound_params or {}).get("locking_packet"))
    split_tip = step.fold_type == "weave_tuck" and (step.compound_params or {}).get("split_tip")
    if not locking_packet and not split_tip and above_direct and step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse"):
        seed_tris = [t for t in above_direct if _z_pre(pre_state[t]) > base_z_floor]
        if not seed_tris:
            seed_tris = list(above_direct)
        stack = list(seed_tris)
        lifted_pocket_set.update(seed_tris)
        while stack:
            cur = stack.pop()
            cur_zp = _z_pre(pre_state[cur])
            for nb, _ in topo.adj[cur]:
                if nb in moving_set or nb in lifted_pocket_set:
                    continue
                if _z_pre(pre_state[nb]) == cur_zp:
                    lifted_pocket_set.add(nb)
                    stack.append(nb)

    edge_flags = _compute_structural_edges(pre_state, moving_set, subgrid)

    # Keep stacked paper sheets tight & realistic; only the lifted pocket flap opens dramatically!
    hinged_layer_step = min(_LAYER_STEP_HINGED, max(0.020, 0.36 / float(max_z_all)))
    layer_step = hinged_layer_step if is_hinged_fold else (0.032 + (0.14 * sin_t) / max(1.0, min(max_z_all, 4.0)))
    if step.fold_type == "sink" and max_z_all > 4:
        layer_step = min(layer_step, max(0.014, 0.36 / float(max_z_all)))
    base_hover = _BASE_HOVER

    if step.fold_type in ("precrease", "turn_over", "rotate"):
        rot_info: Optional[Tuple[float, Vec2, Vec2]] = None
        if step.fold_type == "rotate":
            for ts_p, ts_q in zip(pre_state, post_state):
                v0 = [(_gx(vx), _gy(vy)) for vx, vy in ts_p.verts_2x]
                v1 = [(_gx(vx), _gy(vy)) for vx, vy in ts_q.verts_2x]
                dx0, dy0 = v0[1][0] - v0[0][0], v0[1][1] - v0[0][1]
                ex0, ey0 = v0[2][0] - v0[0][0], v0[2][1] - v0[0][1]
                det0 = dx0 * ey0 - dy0 * ex0
                if abs(det0) < 1e-9:
                    continue
                dx1, dy1 = v1[1][0] - v1[0][0], v1[1][1] - v1[0][1]
                ex1, ey1 = v1[2][0] - v1[0][0], v1[2][1] - v1[0][1]
                a_r = int(round((dx1 * ey0 - ex1 * dy0) / det0))
                b_r = int(round((-dx1 * ex0 + ex1 * dx0) / det0))
                c_r = int(round((dy1 * ey0 - ey1 * dy0) / det0))
                d_r = int(round((-dy1 * ex0 + ey1 * dx0) / det0))
                if a_r * d_r - b_r * c_r == 1:
                    phi_total = math.atan2(float(c_r), float(a_r))
                    c_pre = (
                        sum(_gx(vx) for ts in pre_state for vx, _ in ts.verts_2x) / max(1, 3 * len(pre_state)),
                        sum(_gy(vy) for ts in pre_state for _, vy in ts.verts_2x) / max(1, 3 * len(pre_state)),
                    )
                    c_post = (
                        sum(_gx(vx) for ts in post_state for vx, _ in ts.verts_2x) / max(1, 3 * len(post_state)),
                        sum(_gy(vy) for ts in post_state for _, vy in ts.verts_2x) / max(1, 3 * len(post_state)),
                    )
                    rot_info = (phi_total, c_pre, c_post)
                break

        flat_tris: List[Tri3D] = []
        flat_v_to_3d: Dict[Tuple[int, int], Vec3] = {}
        turning = step.fold_type == "turn_over"
        if turning:
            # A reflected edge differs from its original only along the
            # direction perpendicular to the flip axis. Translation cancels.
            before = pre_state[0].verts_2x
            after = post_state[0].verts_2x
            chords = [(_gx(x) - _gx(u), _gy(y) - _gy(v)) for (x, y), (u, v) in zip(before, after)]
            dx, dy = max(((x - chords[0][0], y - chords[0][1]) for x, y in chords), key=lambda v: math.hypot(*v))
            length = math.hypot(dx, dy)
            nx, ny = (dx / length, dy / length) if length else (1., 0.)
            rim = min(nx * _gx(x) + ny * _gy(y) for ts in pre_state for x, y in ts.verts_2x)
            lift = math.sin(math.pi * s)
            travel = (1 - math.cos(math.pi * s)) / 2
        for ts_pre in pre_state:
            tid = ts_pre.tri_id
            v_pre_g = [(_gx(vx), _gy(vy)) for vx, vy in ts_pre.verts_2x]
            e1x, e1y = v_pre_g[1][0] - v_pre_g[0][0], v_pre_g[1][1] - v_pre_g[0][1]
            e2x, e2y = v_pre_g[2][0] - v_pre_g[0][0], v_pre_g[2][1] - v_pre_g[0][1]
            pwz = e1x * e2y - e1y * e2x
            if turning:
                # Rotate the stack thickness with the paper so the layers
                # remain distinct even when the packet is vertical.
                r_fl = (1 - travel) * h_pre[tid] + travel * h_post[tid]
                offset = (h_post[tid] - h_pre[tid]) * hinged_layer_step * lift / 2
                z_fl = base_hover + r_fl * hinged_layer_step
                v3 = [(x + (_gx(u) - x) * travel + nx * offset,
                       y + (_gy(v) - y) * travel + ny * offset,
                       z_fl + (nx * x + ny * y - rim) * lift)
                      for (x, y), (u, v) in zip(v_pre_g, post_state[tid].verts_2x)]
            elif step.fold_type == "rotate" and rot_info is not None:
                phi_total, c_pre, c_post = rot_info
                r_fl = (1.0 - s) * float(h_pre[tid]) + s * float(h_post[tid])
                z_fl = base_hover + r_fl * hinged_layer_step
                phi_s = phi_total * s
                cp_r, sp_r = math.cos(phi_s), math.sin(phi_s)
                cx_s = (1.0 - s) * c_pre[0] + s * c_post[0]
                cy_s = (1.0 - s) * c_pre[1] + s * c_post[1]
                v3 = [
                    (
                        cx_s + (px0 - c_pre[0]) * cp_r - (py0 - c_pre[1]) * sp_r,
                        cy_s + (px0 - c_pre[0]) * sp_r + (py0 - c_pre[1]) * cp_r,
                        z_fl,
                    )
                    for px0, py0 in v_pre_g
                ]
            else:
                ts_src = post_state[tid] if (step.fold_type == "rotate" and t >= 0.5) else ts_pre
                r_fl = float(h_post[tid] if (step.fold_type == "rotate" and t >= 0.5) else h_pre[tid])
                z_fl = base_hover + r_fl * hinged_layer_step
                v3 = [(_gx(vx), _gy(vy), z_fl) for vx, vy in ts_src.verts_2x]
            for p3 in v3:
                vk = (int(round(p3[0] * 4)), int(round(p3[1] * 4)))
                if vk not in flat_v_to_3d or p3[2] > flat_v_to_3d[vk][2]:
                    flat_v_to_3d[vk] = p3
            flat_tris.append(
                Tri3D(
                    tri_id=tid,
                    verts_3d=(v3[0], v3[1], v3[2]),
                    uv_2x=design.unfolded_verts_2x(tid),
                    pre_nz=_nz_pre(ts_pre),
                    pre_winding_z=pwz,
                    is_moving=False,
                    is_lifted_pocket=False,
                    border_edges=edge_flags[tid],
                    draw_pass=1,
                    stack_rank=float(r_fl),
                    plane_normal=None if turning else (0.0, 0.0, 1.0),
                    plane_offset=None if turning else z_fl,
                    rigid_face_id=None,
                )
            )
        flat_creases: List[Tuple[Vec3, Vec3, str]] = []
        if step.fold_type == "precrease" and step.crease_segments:
            for (ax, ay), (bx, by), pol in step.crease_segments:
                za = flat_v_to_3d.get((int(round(ax * 4)), int(round(ay * 4))), (ax, ay, base_hover))[2] + 0.03
                zb = flat_v_to_3d.get((int(round(bx * 4)), int(round(by * 4))), (bx, by, base_hover))[2] + 0.03
                flat_creases.append(((float(ax), float(ay), za), (float(bx), float(by), zb), pol))
        return Step3DScene(
            tris=flat_tris,
            creases_3d=flat_creases,
            motion_arc_3d=None,
            lift_arrow_3d=None,
            azimuth_deg=-26.0,
            elevation_deg=38.0,
            grid_size=gw,
            subgrid=subgrid,
            folds_under=False,
            coarse_face_tris=None,
            grid_h=gh,
        )

    if not is_hinged_fold:
        geom_moving = {
            tid
            for tid in moving_set
            if pre_state[tid].verts_2x != post_state[tid].verts_2x or pre_state[tid].nz != post_state[tid].nz
        }
        if geom_moving:
            moving_set = geom_moving
            moving_ids = sorted(moving_set)

    # Compute moving flap centroid pre/post in active view coords
    mov_pre_pts = [(_gx(vx), _gy(vy)) for tid in moving_set for vx, vy in pre_state[tid].verts_2x]
    mov_post_pts = [(_gx(vx), _gy(vy)) for tid in moving_set for vx, vy in post_state[tid].verts_2x]
    if mov_pre_pts and mov_post_pts:
        pre_cx = sum(p[0] for p in mov_pre_pts) / len(mov_pre_pts)
        pre_cy = sum(p[1] for p in mov_pre_pts) / len(mov_pre_pts)
        post_cx = sum(p[0] for p in mov_post_pts) / len(mov_post_pts)
        post_cy = sum(p[1] for p in mov_post_pts) / len(mov_post_pts)
        mdx, mdy = post_cx - pre_cx, post_cy - pre_cy
    else:
        pre_cx = post_cx = gw * 0.5
        pre_cy = post_cy = gh * 0.5
        mdx = mdy = 0.0

    # Oblique camera for hinged folds. A flap swinging toward or away from the camera barely
    # changes its silhouette (flat and raised look alike), and a camera looking along the hinge
    # sees the flap edge-on. Look roughly ALONG the hinge line instead, turned ~15-30° toward the
    # side the flap lands on, so the swing happens in the image plane and its inner face shows.
    if step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"):
        if mdx > 0.25:
            azimuth_deg = -30.0
        elif mdx < -0.25:
            azimuth_deg = 32.0
        elif mdy < -0.25:
            azimuth_deg = 105.0  # flap swings front -> back: camera on the right, slightly behind
        elif mdy > 0.25:
            azimuth_deg = 75.0  # flap swings back -> front: camera on the right, slightly in front
        else:
            azimuth_deg = 26.0
        elevation_deg = 38.0 if abs(mdy) > 0.25 >= abs(mdx) else 34.0
    elif step.fold_type == "swivel":
        azimuth_deg = 155.0
        elevation_deg = 38.0
    elif step.fold_type in ("twist", "cp_collapse"):
        azimuth_deg = -24.0
        elevation_deg = 42.0
    else:
        azimuth_deg = -26.0
        elevation_deg = 38.0

    # Compute peel-lift anchor for `lifted_pocket_set` (highest at pocket mouth near the hinge!)
    peel_max_dist = 1.0
    if lifted_pocket_set and hinge is not None:
        ha, hb = hinge
        dists = [
            abs(_project_point_to_line(_gx(vx), _gy(vy), ha, hb)[2])
            for tid in lifted_pocket_set
            for vx, vy in pre_state[tid].verts_2x
        ]
        peel_max_dist = max(max(dists, default=1.0), 0.5)

    # Find the physical fold-crease hinge of `lifted_pocket_set` (e.g. y = 1.5 where Top flap TC
    # connects to base CC on a different z_pre layer!) so it lifts like a real hinged paper flap.
    lifted_anchor_edge: Optional[Tuple[str, float]] = None
    lifted_anchor_line: Optional[Tuple[Vec2, Vec2]] = None
    if lifted_pocket_set:
        anchor_xs: List[float] = []
        anchor_ys: List[float] = []
        for tid in lifted_pocket_set:
            tz = _z_pre(pre_state[tid])
            for nb, _ in topo.adj[tid]:
                if nb not in lifted_pocket_set and nb not in moving_set and _z_pre(pre_state[nb]) != tz:
                    shared = set(pre_state[tid].verts_2x) & set(pre_state[nb].verts_2x)
                    for vx, vy in shared:
                        anchor_xs.append(_gx(vx))
                        anchor_ys.append(_gy(vy))
        if anchor_xs and anchor_ys:
            r_xs = [round(qx, 3) for qx in anchor_xs]
            r_ys = [round(qy, 3) for qy in anchor_ys]
            best_y = max(sorted(set(r_ys)), key=r_ys.count)
            cnt_y = r_ys.count(best_y)
            best_x = max(sorted(set(r_xs)), key=r_xs.count)
            cnt_x = r_xs.count(best_x)
            best_diag: Optional[Tuple[int, float, int]] = None  # (count, c, sign)
            for sgn in (1, -1):
                keys = [round(qx + sgn * qy, 3) for qx, qy in zip(r_xs, r_ys)]
                c_mode = max(sorted(set(keys)), key=keys.count)
                cnt = keys.count(c_mode)
                if best_diag is None or cnt > best_diag[0]:
                    best_diag = (cnt, c_mode, sgn)

            if best_diag is not None and best_diag[0] > max(cnt_y, cnt_x) and best_diag[0] >= 3:
                _, c_val, sgn = best_diag
                # Points on x + sgn*y = c
                lifted_anchor_line = ((c_val, 0.0), (c_val - sgn * 1.0, 1.0))
            elif cnt_y >= cnt_x and cnt_y >= 3:
                lifted_anchor_edge = ("H", best_y)
            elif cnt_x >= 3:
                lifted_anchor_edge = ("V", best_x)
            else:
                span_x = max(anchor_xs) - min(anchor_xs)
                span_y = max(anchor_ys) - min(anchor_ys)
                if span_y <= span_x * 0.35:
                    lifted_anchor_edge = ("H", best_y)
                elif span_x <= span_y * 0.35:
                    lifted_anchor_edge = ("V", best_x)
                elif best_diag is not None and best_diag[0] >= 2:
                    _, c_val, sgn = best_diag
                    lifted_anchor_line = ((c_val, 0.0), (c_val - sgn * 1.0, 1.0))

    # An inside-reverse only opens the outer layers locally around the reversed corner; a hinged
    # wing lift would swing the whole sheet. Use a localized bump around the moving flap instead.
    local_lift_pts: List[Vec2] = []
    if step.fold_type == "inside_reverse":
        lifted_anchor_edge = None
        lifted_anchor_line = None
        for tid in moving_set:
            for st_ in (pre_state[tid], post_state[tid]):
                local_lift_pts.append((
                    sum(_gx(vx) for vx, _ in st_.verts_2x) / 3.0,
                    sum(_gy(vy) for _, vy in st_.verts_2x) / 3.0,
                ))
    local_lift_radius = 1.0

    # Paper cannot pass through paper: stationary layers stacked above a lifted pocket ride up
    # with it unless blocked (below_direct, or flat non-pocket sheets attached to moving_set),
    # and any unlifted upper layer pins the lifted pocket down via `pin_dist`.
    pin_dist: Optional[float] = None
    pre_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in pre_state:
        pre_by_pos[ts.pos_4x].append(ts)

    if lifted_pocket_set:

        comp_of: Dict[int, int] = {}
        comp_tris: List[Set[int]] = []
        for ts in pre_state:
            tid0 = ts.tri_id
            if tid0 in moving_set or tid0 in comp_of:
                continue
            cid = len(comp_tris)
            z0 = _z_pre(ts)
            c_set = {tid0}
            comp_of[tid0] = cid
            stk_c = [tid0]
            while stk_c:
                u = stk_c.pop()
                for nb, _ in topo.adj[u]:
                    if nb not in moving_set and nb not in comp_of and _z_pre(pre_state[nb]) == z0:
                        comp_of[nb] = cid
                        c_set.add(nb)
                        stk_c.append(nb)
            comp_tris.append(c_set)

        blocked_comps: Set[int] = set()
        for cid, c_set in enumerate(comp_tris):
            if c_set & below_direct:
                blocked_comps.add(cid)
            elif not (c_set & lifted_pocket_set):
                if any(
                    nb in moving_set and _z_pre(pre_state[nb]) == _z_pre(pre_state[u])
                    for u in c_set
                    for nb, _ in topo.adj[u]
                ):
                    blocked_comps.add(cid)

        # Propagate blocked status downward: layers directly beneath a blocked non-lifted component stay blocked
        blk_changed = True
        while blk_changed:
            blk_changed = False
            for cid in list(blocked_comps):
                for u in comp_tris[cid]:
                    uz = _z_pre(pre_state[u])
                    for other in pre_by_pos[pre_state[u].pos_4x]:
                        ocid = comp_of.get(other.tri_id)
                        if (
                            ocid is not None
                            and ocid not in blocked_comps
                            and _z_pre(other) < uz
                            and not (comp_tris[ocid] & lifted_pocket_set)
                        ):
                            blocked_comps.add(ocid)
                            blk_changed = True

        changed = True
        while changed:
            changed = False
            for tid in list(lifted_pocket_set):
                tz = _z_pre(pre_state[tid])
                for other in pre_by_pos[pre_state[tid].pos_4x]:
                    ocid = comp_of.get(other.tri_id)
                    if (
                        ocid is not None
                        and ocid not in blocked_comps
                        and other.tri_id not in lifted_pocket_set
                        and _z_pre(other) > tz
                    ):
                        for cand in comp_tris[ocid]:
                            lifted_pocket_set.add(cand)
                        changed = True

        if hinge is not None:
            ha_p, hb_p = hinge
            for tid in lifted_pocket_set:
                tz = _z_pre(pre_state[tid])
                if any(
                    other.tri_id not in moving_set
                    and other.tri_id not in lifted_pocket_set
                    and _z_pre(other) > tz
                    for other in pre_by_pos[pre_state[tid].pos_4x]
                ):
                    for vx, vy in pre_state[tid].verts_2x:
                        d_p = abs(_project_point_to_line(_gx(vx), _gy(vy), ha_p, hb_p)[2])
                        if pin_dist is None or d_p < pin_dist:
                            pin_dist = d_p

    ir_pocket_tuck = (
        step.fold_type == "inside_reverse"
        and bool(lifted_pocket_set)
        and is_hinged_fold
        and hinge is not None
        and not locking_packet
        and not split_tip
    )

    # Restrict inside_reverse roof opening strictly to the tucked corner footprint
    # (`above_direct` and any lifted layers stacked directly on those cells), pinned
    # to dz=0 along every interior boundary vertex shared with the rest of the sheet.
    ir_pocket_tris: Set[int] = set()
    ir_pinned_pts: List[Vec2] = []
    ir_max_d_pin = 0.0
    if ir_pocket_tuck and above_direct:
        ad_pos = {pre_state[tid].pos_4x for tid in above_direct if tid in lifted_pocket_set}
        if ad_pos:
            ir_pocket_tris = {
                tid for tid in lifted_pocket_set
                if pre_state[tid].pos_4x in ad_pos
            }
            pocket_verts_by_z: Dict[int, Set[Tuple[int, int]]] = defaultdict(set)
            for tid in ir_pocket_tris:
                pocket_verts_by_z[_z_pre(pre_state[tid])].update(pre_state[tid].verts_2x)
            pinned_v2x: Set[Tuple[int, int]] = set()
            for ts in pre_state:
                tid = ts.tri_id
                if tid in moving_set or tid in ir_pocket_tris:
                    continue
                pv = pocket_verts_by_z.get(_z_pre(ts))
                if pv:
                    for v2x in ts.verts_2x:
                        if v2x in pv:
                            pinned_v2x.add(v2x)
            if pinned_v2x:
                ir_pinned_pts = [(_gx(vx), _gy(vy)) for vx, vy in sorted(pinned_v2x)]
                for tid in ir_pocket_tris:
                    for vx, vy in pre_state[tid].verts_2x:
                        px_, py_ = _gx(vx), _gy(vy)
                        dp = min(math.hypot(px_ - bx, py_ - by) for bx, by in ir_pinned_pts)
                        if dp > ir_max_d_pin:
                            ir_max_d_pin = dp

    # A boundary packet starts outside the stack. Bring it to insertion
    # height before it crosses the hinge, not after it overlaps the base.
    s_late = (_smooth_ramp(t, 0, _LOCKING_SWING_END / 2) if locking_packet
              else _smooth_ramp(t, 0.5, 0.88))
    peel_amp = 0.0
    if lifted_pocket_set and not locking_packet:
        if ir_pocket_tuck:
            if t <= 0.5:
                peel_curve = 0.0
            elif t <= 0.58:
                peel_curve = _smooth_ramp(t, 0.50, 0.58)
            else:
                peel_curve = 1.0 - _smooth_ramp(t, 0.74, 0.94)
            scale = 0.24
        else:
            peel_curve = sin_t ** 0.7 if t <= 0.5 else 1.0 - s_late
            scale = 1.15 if step.fold_type == "weave_tuck" else 0.95
        peel_amp = scale * peel_curve

    max_reach = 0.0
    if is_hinged_fold and hinge is not None and moving_set:
        ha, hb = hinge
        for tid in moving_set:
            for vx, vy in pre_state[tid].verts_2x:
                _, _, sd, _, _ = _project_point_to_line(_gx(vx), _gy(vy), ha, hb)
                if abs(sd) > max_reach:
                    max_reach = abs(sd)
    arch_z_scale = 0.65 if max_reach > 1.8 else 0.78

    # Detect "inner pocket" moving triangles (e.g., TL in Pinwheel Step 4): moving triangles at the
    # same z-layer as `lifted_pocket_set` that are physically edge-connected to `lifted_pocket_set`.
    # When `lifted_pocket_set` (TC) lifts upward while the main moving flap (CL) folds, this corner
    # (TL) opens into a real 3D inner pocket joining TC's lifted mouth to CL's edge!
    inner_pocket_mov: Set[int] = set()
    if not locking_packet and not split_tip and lifted_pocket_set and lifted_anchor_edge is not None and hinge is not None:
        lifted_pre_zs = {_z_pre(pre_state[t_id]) for t_id in lifted_pocket_set}
        seeds = []
        for tid in moving_set:
            if _z_pre(pre_state[tid]) not in lifted_pre_zs:
                continue
            if any(nb in lifted_pocket_set for nb, _ in topo.adj[tid]):
                seeds.append(tid)
        stack = list(seeds)
        inner_pocket_mov.update(seeds)
        while stack:
            cur = stack.pop()
            cz = _z_pre(pre_state[cur])
            for nb, _ in topo.adj[cur]:
                if nb in moving_set and nb not in inner_pocket_mov and _z_pre(pre_state[nb]) == cz:
                    inner_pocket_mov.add(nb)
                    stack.append(nb)

    hinge_stack_clear = False
    if (
        is_hinged_fold
        and hinge is not None
        and not locking_packet
        and not split_tip
        and not ir_pocket_tuck
        and step.fold_type in ("simple", "flap", "subset", "pocket_tuck")
    ):
        mov_pre_mean: Dict[int, float] = {}
        mov_pre_stacked: Set[int] = set()
        for grp_ts in pre_by_pos.values():
            grp_ids = [ts.tri_id for ts in grp_ts if ts.tri_id in moving_set and ts.tri_id not in inner_pocket_mov]
            if len(grp_ids) >= 2:
                mzp = sum(h_pre[i] for i in grp_ids) / len(grp_ids)
                mzq = sum(h_post[i] for i in grp_ids) / len(grp_ids)
                if all((h_pre[i] - mzp) * (mzq - h_post[i]) >= -1e-9 for i in grp_ids):
                    for i in grp_ids:
                        mov_pre_mean[i] = mzp
                        mov_pre_stacked.add(i)
        for m_tid in moving_set:
            if m_tid in inner_pocket_mov:
                continue
            is_stk = m_tid in mov_pre_stacked
            m_base_h = mov_pre_mean[m_tid] if is_stk else h_pre[m_tid]
            m_post = post_state[m_tid]
            for other in post_by_pos[m_post.pos_4x]:
                o_tid = other.tri_id
                if o_tid not in moving_set and o_tid not in lifted_pocket_set and _z_post(m_post) > _z_post(other):
                    s_top = max(h_pre[o_tid], h_post[o_tid])
                    if s_top > m_base_h + (-1e-6 if is_stk else 1e-6):
                        hinge_stack_clear = True
                        break
            if hinge_stack_clear:
                break

    swing = t
    s_late_mov = s_late
    h_post_eff: Mapping[int, float] = h_post
    lock_max_d_hinge = 0.0
    if split_tip:
        # Only the triangular cover over the tucked half opens.
        lifted_pocket_set = above_direct
        peel_amp = arch_z_scale * sin_t
    elif locking_packet:
        # Lift the receiving layers above the packet's entire arc while hinging
        # smoothly from the far spine opposite the crease so the roof stays
        # visually attached to the folded packet instead of floating detached.
        roof = max(_z_post(post_state[i]) for i in moving_set)
        lifted_pocket_set = {ts.tri_id for ts in post_state if _z_post(ts) > roof}
        if lifted_pocket_set and hinge is not None:
            ha_l, hb_l = hinge
            lock_max_d_hinge = max(
                abs(_project_point_to_line(_gx(vx), _gy(vy), ha_l, hb_l)[2])
                for tid in lifted_pocket_set
                for vx, vy in pre_state[tid].verts_2x
            )
        # Local stack heights vary along the hinge. Use one common depth
        # scale during rotation, then settle vertically into local ranks.
        settle = _smooth_ramp(t, _LOCKING_SWING_END, 1)
        h_post_eff = {
            ts.tri_id: (1 - settle) * (_z_post(ts) * max_z_all / max(1, max_z_post)) + settle * h_post[ts.tri_id]
            for ts in post_state
        }
        swing = min(1.0, t / _LOCKING_SWING_END)
        sin_t = math.sin(math.pi * swing)
        peel_amp = max_reach * arch_z_scale * sin_t
    elif hinge_stack_clear:
        # Hold the moving stack vertical on the moving side while raising it to
        # its destination rank over [0.50, 0.58], then complete the swing cleanly
        # above all stationary landing layers without breaking t <= 0.5 watertightness.
        s_late_mov = _smooth_ramp(t, 0.5, 0.58)
        swing = t if t <= 0.5 else (0.5 if t <= 0.58 else 0.5 + 0.5 * (t - 0.58) / 0.42)
        sin_t = math.sin(math.pi * swing)
        if lifted_pocket_set:
            peel_curve = sin_t ** 0.7 if t <= 0.5 else 1.0 - _smooth_ramp(t, 0.78, 0.96)
            peel_amp = (1.15 if step.fold_type == "weave_tuck" else 0.95) * peel_curve
    elif ir_pocket_tuck:
        # Hold the corner at the crease while opening the pocket mouth and
        # lowering the tip below the lifted roof over [0.50, 0.58], then tuck
        # smoothly underneath the outer pocket wall without poking through.
        swing = t if t <= 0.5 else (0.5 if t <= 0.58 else 0.5 + 0.5 * (t - 0.58) / 0.42)
        sin_t = math.sin(math.pi * swing)

    # Exact resting Z interpolating smoothly from local pre-fold stack rank to post-fold rank
    def _layer_z(active_rank: float) -> float:
        return base_hover + active_rank * layer_step

    def _rest_z(zp_val: float, zq_val: float) -> float:
        return _layer_z((1.0 - s_late) * zp_val + s_late * zq_val)

    def _rest_z_mov(zp_val: float, zq_val: float) -> float:
        return _layer_z((1.0 - s_late_mov) * zp_val + s_late_mov * zq_val)

    pocket_hinge_clear = hinge_stack_clear and bool(lifted_pocket_set)

    def _eval_lifted_pt(px: float, py: float, zp_val: int, zq_val: int, tid: int = -1) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        z3 = _rest_z(zp_val, zq_val)
        if split_tip:
            along = abs(px - gw / 2) if step.kind == "H" else abs(py - gh / 2)
            inward = abs(_project_point_to_line(px, py, ha, hb)[2])
            free = max(0.0, max_reach - along - inward)
            return (px, py, z3 + free * peel_amp)
        if locking_packet:
            if lock_max_d_hinge > max_reach + 1e-6:
                d_h = abs(_project_point_to_line(px, py, ha, hb)[2])
                ramp_u = max(0.0, min(1.0, (lock_max_d_hinge - d_h) / (lock_max_d_hinge - max_reach)))
                return (px, py, z3 + peel_amp * ramp_u)
            return (px, py, z3 + peel_amp)
        if peel_amp > 0.0:
            if lifted_anchor_edge is not None:
                akind, aval = lifted_anchor_edge
                d_anchor = abs(py - aval) if akind == "H" else abs(px - aval)
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                if pin_dist is not None:
                    if pin_dist > 1e-6:
                        u_pin = max(0.0, 1.0 - abs(sdist_h) / pin_dist)
                        mouth_bias = u_pin * u_pin * (3.0 - 2.0 * u_pin)
                    else:
                        mouth_bias = 0.0
                else:
                    mouth_bias = max(0.35, 1.0 - 0.55 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * min(1.2, d_anchor / 1.4) * mouth_bias
            elif lifted_anchor_line is not None:
                d_anchor = abs(_project_point_to_line(px, py, lifted_anchor_line[0], lifted_anchor_line[1])[2])
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                if pin_dist is not None:
                    if pin_dist > 1e-6:
                        u_pin = max(0.0, 1.0 - abs(sdist_h) / pin_dist)
                        mouth_bias = u_pin * u_pin * (3.0 - 2.0 * u_pin)
                    else:
                        mouth_bias = 0.0
                else:
                    mouth_bias = max(0.35, 1.0 - 0.55 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * min(1.2, d_anchor / 1.4) * mouth_bias
            elif ir_pocket_tuck and ir_pocket_tris and ir_pinned_pts and ir_max_d_pin > 1e-6:
                if tid in ir_pocket_tris:
                    d_pin = min(math.hypot(px - bx, py - by) for bx, by in ir_pinned_pts)
                    u_pin = min(1.0, d_pin / ir_max_d_pin)
                    z3 += peel_amp * u_pin
            elif local_lift_pts:
                d_min = min(math.hypot(px - lx, py - ly) for lx, ly in local_lift_pts)
                u = max(0.0, 1.0 - d_min / local_lift_radius)
                if ir_pocket_tuck:
                    hinge_w = 1.0
                else:
                    _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                    hinge_w = min(1.0, abs(sdist_h) / 1.0)
                z3 += peel_amp * u * u * (3.0 - 2.0 * u) * hinge_w
            else:
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                mouth_factor = max(0.18, 1.0 - 0.72 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * mouth_factor
        return (px, py, z3)

    # Late-fold pocket clearance scalar so tucked flaps remain below the pocket roof during late fold
    theta = math.pi * swing
    cos_th = math.cos(theta)
    sin_th = math.sin(theta)
    arch_alpha = 1.0
    if split_tip:
        # The diagonal cover loses one unit of clearance per unit of inward travel.
        arch_alpha = min(1.0, 1.0 + cos_th)
    elif (ir_pocket_tuck or pocket_hinge_clear) and t > 0.5 and sin_th > 1e-6:
        ha_l, hb_l = hinge
        # Precompute lifted roof triangles in 3D so moving vertices stay strictly
        # beneath the actual piecewise-linear pocket roof mesh at every live XY.
        roof_tris_3d: List[Tuple[int, float, Tuple[Vec3, Vec3, Vec3], float, float, float, float]] = []
        for ts_s in pre_state:
            s_tid = ts_s.tri_id
            if s_tid in moving_set:
                continue
            szp, szq = h_pre[s_tid], h_post[s_tid]
            if s_tid in lifted_pocket_set and peel_amp > 0.0:
                pts_r = tuple(_eval_lifted_pt(_gx(vx), _gy(vy), szp, szq, s_tid) for vx, vy in ts_s.verts_2x)
            else:
                zb_s = _rest_z(szp, szq)
                pts_r = tuple((_gx(vx), _gy(vy), zb_s) for vx, vy in ts_s.verts_2x)
            xs_r = (pts_r[0][0], pts_r[1][0], pts_r[2][0])
            ys_r = (pts_r[0][1], pts_r[1][1], pts_r[2][1])
            roof_tris_3d.append((
                s_tid,
                _z_post(post_state[s_tid]),
                (pts_r[0], pts_r[1], pts_r[2]),
                min(xs_r),
                max(xs_r),
                min(ys_r),
                max(ys_r),
            ))
        raw_alpha = 1.0
        for m_tid in moving_set:
            if m_tid in inner_pocket_mov and peel_amp > 1e-6:
                continue
            m_post = post_state[m_tid]
            m_zpost = _z_post(m_post)
            base_mov_z = _rest_z_mov(h_pre[m_tid], h_post[m_tid])
            v_pts = [(_gx(vx), _gy(vy)) for vx, vy in pre_state[m_tid].verts_2x]
            if ir_pocket_tuck:
                v_pts.extend([
                    (0.5 * (v_pts[0][0] + v_pts[1][0]), 0.5 * (v_pts[0][1] + v_pts[1][1])),
                    (0.5 * (v_pts[1][0] + v_pts[2][0]), 0.5 * (v_pts[1][1] + v_pts[2][1])),
                    (0.5 * (v_pts[2][0] + v_pts[0][0]), 0.5 * (v_pts[2][1] + v_pts[0][1])),
                ])
            for px, py in v_pts:
                fx, fy, sd, nx, ny = _project_point_to_line(px, py, ha_l, hb_l)
                v_arch = abs(sd) * sin_th * arch_z_scale
                if v_arch <= 1e-6:
                    continue
                min_roof_z: Optional[float] = None
                if pocket_hinge_clear and not ir_pocket_tuck:
                    # Clip the vertex's full receiving-side path u in [1e-3, 1.0] against
                    # every roof triangle so the active roof bound is t-invariant in XY
                    # and smoothly blended in by roof_clamp_w without mid-fold snaps.
                    ax_p, ay_p = fx, fy
                    bx_p, by_p = fx - sd * nx, fy - sd * ny
                    sx0 = min(ax_p, bx_p)
                    sx1 = max(ax_p, bx_p)
                    sy0 = min(ay_p, by_p)
                    sy1 = max(ay_p, by_p)
                    for _stid, s_zpost, rpts, rx0, rx1, ry0, ry1 in roof_tris_3d:
                        if s_zpost <= m_zpost:
                            continue
                        if sx1 < rx0 - 1e-6 or sx0 > rx1 + 1e-6 or sy1 < ry0 - 1e-6 or sy0 > ry1 + 1e-6:
                            continue
                        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = rpts
                        den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
                        if abs(den) < 1e-12:
                            continue
                        ba0 = ((y1 - y2) * (ax_p - x2) + (x2 - x1) * (ay_p - y2)) / den
                        bb0 = ((y2 - y0) * (ax_p - x2) + (x0 - x2) * (ay_p - y2)) / den
                        bc0 = 1.0 - ba0 - bb0
                        ba1 = ((y1 - y2) * (bx_p - x2) + (x2 - x1) * (by_p - y2)) / den
                        bb1 = ((y2 - y0) * (bx_p - x2) + (x0 - x2) * (by_p - y2)) / den
                        bc1 = 1.0 - ba1 - bb1
                        u_lo = 1e-3
                        u_hi = 1.0
                        hit = True
                        for b0, b1 in ((ba0, ba1), (bb0, bb1), (bc0, bc1)):
                            db = b1 - b0
                            if abs(db) < 1e-12:
                                if b0 < -1e-5:
                                    hit = False
                                    break
                            elif db > 0.0:
                                u_lo = max(u_lo, (-1e-5 - b0) / db)
                            else:
                                u_hi = min(u_hi, (-1e-5 - b0) / db)
                        if hit and u_lo <= u_hi:
                            za = ba0 * z0 + bb0 * z1 + bc0 * z2
                            zb = ba1 * z0 + bb1 * z1 + bc1 * z2
                            rz = min(za + u_lo * (zb - za), za + u_hi * (zb - za))
                            if min_roof_z is None or rz < min_roof_z:
                                min_roof_z = rz
                else:
                    # Probe the live vertex XY (or a tiny step onto the receiving side while
                    # holding at d=0) so entry into the pocket stays continuously under the roof.
                    probe_cos = min(cos_th, -1e-3)
                    probe_x = fx + (sd * probe_cos) * nx
                    probe_y = fy + (sd * probe_cos) * ny
                    for _stid, s_zpost, rpts, rx0, rx1, ry0, ry1 in roof_tris_3d:
                        if s_zpost <= m_zpost:
                            continue
                        if probe_x < rx0 - 1e-6 or probe_x > rx1 + 1e-6 or probe_y < ry0 - 1e-6 or probe_y > ry1 + 1e-6:
                            continue
                        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = rpts
                        den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
                        if abs(den) < 1e-12:
                            continue
                        ba = ((y1 - y2) * (probe_x - x2) + (x2 - x1) * (probe_y - y2)) / den
                        bb = ((y2 - y0) * (probe_x - x2) + (x0 - x2) * (probe_y - y2)) / den
                        bc = 1.0 - ba - bb
                        if ba >= -1e-5 and bb >= -1e-5 and bc >= -1e-5:
                            rz = ba * z0 + bb * z1 + bc * z2
                            if min_roof_z is None or rz < min_roof_z:
                                min_roof_z = rz
                if min_roof_z is not None:
                    allowed = max(0.0, (min_roof_z - 0.35 * layer_step - base_mov_z) / v_arch)
                    if allowed < raw_alpha:
                        raw_alpha = allowed
        roof_clamp_w = _smooth_ramp(t, 0.5, 0.58)
        arch_alpha = (1.0 - roof_clamp_w) + roof_clamp_w * raw_alpha
    elif not locking_packet and is_hinged_fold and hinge is not None and lifted_pocket_set and t > 0.68 and sin_th > 1e-6:
        ha_l, hb_l = hinge
        stat_c_z: Dict[int, float] = {}
        for ts_s in pre_state:
            s_tid = ts_s.tri_id
            if s_tid in moving_set:
                continue
            szp, szq = h_pre[s_tid], h_post[s_tid]
            if s_tid in lifted_pocket_set and peel_amp > 0.0:
                stat_c_z[s_tid] = sum(_eval_lifted_pt(_gx(vx), _gy(vy), szp, szq, s_tid)[2] for vx, vy in ts_s.verts_2x) / 3.0
            else:
                stat_c_z[s_tid] = _rest_z(szp, szq)
        raw_alpha = 1.0
        for m_tid in moving_set:
            if m_tid in inner_pocket_mov and peel_amp > 1e-6:
                continue
            m_post = post_state[m_tid]
            m_zp, m_zq = h_pre[m_tid], h_post[m_tid]
            base_mov_z = _rest_z_mov(m_zp, m_zq)
            max_sd = max(abs(_project_point_to_line(_gx(vx), _gy(vy), ha_l, hb_l)[2]) for vx, vy in pre_state[m_tid].verts_2x)
            max_arch = max_sd * sin_th * arch_z_scale
            if max_arch <= 1e-6:
                continue
            for other in post_by_pos[m_post.pos_4x]:
                o_tid = other.tri_id
                if o_tid in stat_c_z and _z_post(other) > _z_post(m_post):
                    allowed = max(0.0, (stat_c_z[o_tid] - 0.25 * layer_step - base_mov_z) / max_arch)
                    if allowed < raw_alpha:
                        raw_alpha = allowed
        u_clamp = min(1.0, max(0.0, (t - 0.68) / 0.20))
        w_clamp = u_clamp * u_clamp * (3.0 - 2.0 * u_clamp)
        arch_alpha = (1.0 - w_clamp) + w_clamp * raw_alpha

    # Group non-inner-pocket moving triangles by pre-fold stack to rotate multi-layer flaps
    # purely along their true surface normal N(theta) with zero tangential shear.
    mov_pre_stacks: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    mov_stack_meta: Dict[int, Tuple[float, float, float, float]] = {}
    if is_hinged_fold and hinge is not None:
        ha_s, hb_s = hinge
        for tid in moving_set:
            if tid not in inner_pocket_mov:
                mov_pre_stacks[pre_state[tid].pos_4x].append(tid)
        flipping_grps: List[Tuple[List[int], float, float, float, int]] = []
        base_max_d = 0.0
        for grp in mov_pre_stacks.values():
            if len(grp) < 2:
                continue
            mean_zp = sum(h_pre[i] for i in grp) / len(grp)
            mean_zq = sum(h_post_eff[i] for i in grp) / len(grp)
            if all((h_pre[i] - mean_zp) * (mean_zq - h_post_eff[i]) >= -1e-9 for i in grp):
                max_abs_d = max(
                    max(abs(h_pre[i] - mean_zp), abs(mean_zq - h_post_eff[i])) for i in grp
                )
                n_hinge_v = (
                    sum(
                        1
                        for vx, vy in pre_state[grp[0]].verts_2x
                        if abs(_project_point_to_line(_gx(vx), _gy(vy), ha_s, hb_s)[2]) < 1e-6
                    )
                    if hinge_stack_clear
                    else 0
                )
                if n_hinge_v == 2 and max_abs_d > base_max_d:
                    base_max_d = max_abs_d
                flipping_grps.append((grp, mean_zp, mean_zq, max_abs_d, n_hinge_v))
        for grp, mean_zp, mean_zq, max_abs_d, n_hinge_v in flipping_grps:
            xy_sep = min(layer_step, 0.14 / max(0.5, max_abs_d))
            z_mid = _rest_z_mov(mean_zp, mean_zq)
            w_vert = (
                _smooth_ramp(t, 0.39, 0.46) * (1.0 - _smooth_ramp(t, 0.58, 0.64))
                if hinge_stack_clear
                else 0.0
            )
            if n_hinge_v == 2:
                # Keep base-on-hinge stacks tightly fanned with 0.00045 step across
                # vertical and early receiving-side swing so they clear _OVERLAP_DEPTH_EPS
                # while staying closer to the hinge than tip-on-hinge stacks.
                w_hinge = _smooth_ramp(t, 0.39, 0.46) * (1.0 - _smooth_ramp(t, 0.72, 0.82))
                xy_sep_hinge = min(xy_sep, 0.00045)
                xy_sep_eff = xy_sep + w_hinge * (xy_sep_hinge - xy_sep)
                dt_xy_off = -w_hinge * max_abs_d
            elif n_hinge_v == 1:
                w_hinge = _smooth_ramp(t, 0.39, 0.46) * (1.0 - _smooth_ramp(t, 0.72, 0.82))
                w_tip_neg = _smooth_ramp(t, 0.39, 0.46) * (1.0 - _smooth_ramp(t, 0.58, 0.62))
                w_tip_pos = _smooth_ramp(t, 0.58, 0.62) * (1.0 - _smooth_ramp(t, 0.72, 0.82))
                xy_sep_hinge = min(xy_sep, 0.00045)
                xy_sep_eff = xy_sep + w_hinge * (xy_sep_hinge - xy_sep)
                dt_xy_off = -w_tip_neg * (max_abs_d + 2.0 * base_max_d + 1.0) + w_tip_pos * max_abs_d
            else:
                xy_sep_vert = max(0.50001 * xy_sep, min(xy_sep, 0.50001 * _LAYER_STEP_HINGED))
                xy_sep_eff = xy_sep + w_vert * (xy_sep_vert - xy_sep)
                dt_xy_off = -w_vert * max_abs_d
            for i in grp:
                d0 = h_pre[i] - mean_zp
                d1 = mean_zq - h_post_eff[i]
                dt = (1.0 - s_late_mov) * d0 + s_late_mov * d1
                mov_stack_meta[i] = (z_mid, dt, dt + dt_xy_off, xy_sep_eff)

    # Hinge normal vector for computing tilted plane_normal N(theta)
    hinge_n: Vec2 = (0.0, 1.0)
    hinge_mov_sign: float = 1.0
    if hinge is not None:
        ha, hb = hinge
        _, _, _, hinge_nx, hinge_ny = _project_point_to_line(pre_cx, pre_cy, ha, hb)
        hinge_n = (hinge_nx, hinge_ny)
        non_ip_sds = [
            _project_point_to_line(_gx(vx), _gy(vy), ha, hb)[2]
            for tid in moving_set
            if tid not in inner_pocket_mov
            for vx, vy in pre_state[tid].verts_2x
        ]
        avg_sd = sum(non_ip_sds) / len(non_ip_sds) if non_ip_sds else 0.0
        hinge_mov_sign = 1.0 if avg_sd >= 0.0 else -1.0

    eff_arch_z = arch_z_scale * arch_alpha
    n_len_h = math.hypot(cos_th, eff_arch_z * sin_th)
    mov_plane_normal: Vec3 = (
        (-hinge_mov_sign * eff_arch_z * sin_th / n_len_h) * hinge_n[0],
        (-hinge_mov_sign * eff_arch_z * sin_th / n_len_h) * hinge_n[1],
        cos_th / n_len_h,
    )

    # Exact 3D positions of single-layer and rigidly stacked moving flaps
    def _eval_moving_pt_single(px: float, py: float, zp_val: float, zq_val: float) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        z_hinge = _rest_z_mov(zp_val, zq_val)
        fx, fy, sdist, nx, ny = _project_point_to_line(px, py, ha, hb)
        x3 = fx + (sdist * cos_th) * nx
        y3 = fy + (sdist * cos_th) * ny
        z3 = max(0.03, z_hinge + abs(sdist) * sin_th * eff_arch_z)
        return (x3, y3, z3)

    def _eval_moving_pt_stacked(px: float, py: float, z_mid: float, dt: float, dt_xy: float, xy_sep: float) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        fx, fy, sdist, nx, ny = _project_point_to_line(px, py, ha, hb)
        sign_d = hinge_mov_sign
        n_horiz = (-sign_d * eff_arch_z * sin_th) / n_len_h
        n_vert = cos_th / n_len_h
        xy_w = 0.0 if abs(sdist) < 1e-9 else 1.0
        x3 = fx + (sdist * cos_th + dt_xy * xy_sep * n_horiz * xy_w) * nx
        y3 = fy + (sdist * cos_th + dt_xy * xy_sep * n_horiz * xy_w) * ny
        z3 = max(0.03, z_mid + abs(sdist) * sin_th * eff_arch_z + dt * layer_step * n_vert)
        return (x3, y3, z3)

    # Corner intersection of `hinge` and `lifted_anchor_edge` (for inner pocket vector sum)
    pocket_corner_2d: Optional[Vec2] = None
    if inner_pocket_mov and lifted_anchor_edge is not None and hinge is not None:
        akind, aval = lifted_anchor_edge
        ha, hb = hinge
        if akind == "H" and abs(hb[1] - ha[1]) > 1e-6:
            u_int = (aval - ha[1]) / (hb[1] - ha[1])
            pocket_corner_2d = (ha[0] + u_int * (hb[0] - ha[0]), aval)
        elif akind == "V" and abs(hb[0] - ha[0]) > 1e-6:
            u_int = (aval - ha[0]) / (hb[0] - ha[0])
            pocket_corner_2d = (aval, ha[1] + u_int * (hb[1] - ha[1]))

    mc_result: Optional[MultiCreaseSolveResult] = None
    if not (is_hinged_fold and hinge is not None):
        coarse_sol = (
            _build_coarse_cp_solution(design, pre_state, post_state, _gx, _gy, _z_post, underside_view)
            if step.fold_type == "cp_collapse"
            else None
        )
        cp_pose_sol = (
            _build_cp_pose_chain_solution(design, pre_state, post_state, moving_ids, step)
            if (step.fold_type == "cp_collapse" and coarse_sol is None)
            else None
        )
        if coarse_sol is not None:
            mc_result = _eval_coarse_cp_3d(
                coarse_sol,
                pre_state,
                post_state,
                moving_set,
                h_pre,
                h_post,
                t,
                sin_t,
                _LAYER_STEP_HINGED,
                base_hover,
            )
        elif cp_pose_sol is not None:
            mc_result = _eval_cp_pose_chain_3d(
                cp_pose_sol,
                pre_state,
                post_state,
                moving_set,
                h_pre,
                h_post,
                _gx,
                _gy,
                underside_view,
                t,
                sin_t,
                layer_step,
                base_hover,
            )
        else:
            squash_res = (
                _solve_squash_3d(
                    design,
                    pre_state,
                    post_state,
                    step,
                    moving_set,
                    h_pre,
                    h_post,
                    _gx,
                    _gy,
                    _z_pre,
                    _z_post,
                    t,
                    s,
                    sin_t,
                    layer_step,
                    base_hover,
                )
                if step.fold_type == "squash"
                else None
            )
            if squash_res is not None:
                mc_result = squash_res
            else:
                mc_result = _solve_multi_crease_3d(
                    design,
                    pre_state,
                    post_state,
                    moving_ids,
                    h_pre,
                    h_post,
                    _gx,
                    _gy,
                    t,
                    s,
                    sin_t,
                    layer_step,
                    base_hover,
                    z_post_fn=_z_post,
                    z_pre_fn=_z_pre,
                    is_cp_collapse=step.fold_type == "cp_collapse",
                    is_sink=step.fold_type == "sink",
                    fold_type=step.fold_type,
                    swivel_sides=(step.compound_params or {}).get("swivel_sides"),
                    strip_waypoints=(step.compound_params or {}).get("strip_waypoints"),
                    staged_strip=bool((step.compound_params or {}).get("staged_strip")),
                    corridor_miter=bool((step.compound_params or {}).get("use_cp_pockets")),
                )
        mov_3d_pts_mc = mc_result.moving_pts
        mc_hover_lift = mc_result.hover_lift
    else:
        mov_3d_pts_mc = []
        mc_hover_lift = 0.0

    tris_3d: List[Tri3D] = []
    pre_v_2d_all: List[List[Vec2]] = []
    lift_pts: List[Vec3] = []
    pre_v_to_3d: Dict[Tuple[int, int], Vec3] = {}
    mov_3d_pts: List[Vec3] = list(mov_3d_pts_mc)
    tuck_zone_pts: List[Vec3] = []
    is_flat = sin_t < 1e-4

    for ts_pre in pre_state:
        tid = ts_pre.tri_id
        is_mov = tid in moving_set
        is_inner_pocket = tid in inner_pocket_mov
        is_lifted = (tid in lifted_pocket_set) or is_inner_pocket
        pocket_side = 1 if is_lifted else 0

        v_pre_g = [(_gx(vx), _gy(vy)) for vx, vy in ts_pre.verts_2x]
        pre_v_2d_all.append(v_pre_g)

        e1x, e1y = v_pre_g[1][0] - v_pre_g[0][0], v_pre_g[1][1] - v_pre_g[0][1]
        e2x, e2y = v_pre_g[2][0] - v_pre_g[0][0], v_pre_g[2][1] - v_pre_g[0][1]
        pre_winding_z = e1x * e2y - e1y * e2x

        zp = h_pre[tid]
        zq = h_post_eff[tid]
        s_sort = s_late_mov if is_mov else s_late
        z_rest_sort = (1.0 - s_sort) * float(zp) + s_sort * float(zq)

        verts_3d_list: List[Vec3] = []
        draw_pass = 1
        stack_rank = float(zp)
        plane_normal: Optional[Vec3] = (0.0, 0.0, 1.0)
        plane_offset: Optional[float] = None
        rigid_face_id: Optional[int] = None

        if is_hinged_fold and hinge is not None:
            ha, hb = hinge
            if is_inner_pocket and pocket_corner_2d is not None and lifted_anchor_edge is not None:
                # Watertight 3D inner pocket opening: spans cleanly between the lifted TC edge
                # (along `hinge`) and the folding CL edge (along `lifted_anchor_edge`)!
                akind, aval = lifted_anchor_edge
                pc = (pocket_corner_2d[0], pocket_corner_2d[1], _rest_z(zp, zq))
                dhx, dhy = hb[0] - ha[0], hb[1] - ha[1]
                for px, py in v_pre_g:
                    # Oblique projection onto `hinge` along `lifted_anchor_edge` and vice versa
                    if akind == "H":
                        slope = dhx / dhy
                        hx, hy = pc[0] + (py - pc[1]) * slope, py
                        ax, ay = px - (py - aval) * slope, aval
                    else:
                        slope = dhy / dhx
                        hx, hy = px, pc[1] + (px - pc[0]) * slope
                        ax, ay = aval, py - (px - aval) * slope
                    p_lift = _eval_lifted_pt(hx, hy, zp, zq)
                    p_mov = _eval_moving_pt_single(ax, ay, zp, zq)
                    verts_3d_list.append((
                        p_mov[0] + p_lift[0] - pc[0],
                        p_mov[1] + p_lift[1] - pc[1],
                        max(0.03, p_mov[2] + p_lift[2] - pc[2]),
                    ))
                if is_flat:
                    draw_pass = 1
                    stack_rank = float(zq if t >= 0.5 else zp)
                    plane_normal = (0.0, 0.0, 1.0)
                    plane_offset = _layer_z(stack_rank)
                else:
                    draw_pass = 3
                    stack_rank = z_rest_sort
                    plane_normal = None
                    plane_offset = None
            elif is_mov:
                if tid in mov_stack_meta:
                    z_mid, dt, dt_xy, xy_sep = mov_stack_meta[tid]
                    for px, py in v_pre_g:
                        verts_3d_list.append(_eval_moving_pt_stacked(px, py, z_mid, dt, dt_xy, xy_sep))
                    if is_flat:
                        stack_rank = float(zq if t >= 0.5 else zp)
                        plane_normal = (0.0, 0.0, 1.0)
                        plane_offset = _layer_z(stack_rank)
                    else:
                        stack_rank = dt if cos_th >= 0.0 else -dt
                        touches_hinge = any(
                            abs(_project_point_to_line(px, py, ha, hb)[2]) < 1e-6
                            for px, py in v_pre_g
                        )
                        if touches_hinge:
                            # Hinge-touching stacked layers form a non-parallel wedge fan meeting
                            # at z_mid along the hinge; leave plane_normal/plane_offset unset so
                            # layer_key never compares offsets across incompatible tilted normals.
                            plane_normal = None
                            plane_offset = None
                        else:
                            plane_normal = mov_plane_normal
                            cent_m = (
                                (verts_3d_list[0][0] + verts_3d_list[1][0] + verts_3d_list[2][0]) / 3.0,
                                (verts_3d_list[0][1] + verts_3d_list[1][1] + verts_3d_list[2][1]) / 3.0,
                                (verts_3d_list[0][2] + verts_3d_list[1][2] + verts_3d_list[2][2]) / 3.0,
                            )
                            plane_offset = _v_dot(cent_m, plane_normal)
                else:
                    for px, py in v_pre_g:
                        verts_3d_list.append(_eval_moving_pt_single(px, py, zp, zq))
                    if is_flat:
                        stack_rank = float(zq if t >= 0.5 else zp)
                        plane_normal = (0.0, 0.0, 1.0)
                        plane_offset = _layer_z(stack_rank)
                    else:
                        stack_rank = z_rest_sort
                        # Non-flipping multi-layer stacks (e.g. inside_reverse) offset in +Z, not N(theta)
                        is_multi_unflipped = len(mov_pre_stacks.get(ts_pre.pos_4x, ())) >= 2
                        if is_multi_unflipped:
                            plane_normal = None
                            plane_offset = None
                        else:
                            plane_normal = mov_plane_normal
                            cent_m = (
                                (verts_3d_list[0][0] + verts_3d_list[1][0] + verts_3d_list[2][0]) / 3.0,
                                (verts_3d_list[0][1] + verts_3d_list[1][1] + verts_3d_list[2][1]) / 3.0,
                                (verts_3d_list[0][2] + verts_3d_list[1][2] + verts_3d_list[2][2]) / 3.0,
                            )
                            plane_offset = _v_dot(cent_m, mov_plane_normal)
                draw_pass = 1 if is_flat else 2
                mov_3d_pts.extend(verts_3d_list)
            else:
                z_base = _rest_z(zp, zq)
                for px, py in v_pre_g:
                    if is_lifted and peel_amp > 0.0:
                        verts_3d_list.append(_eval_lifted_pt(px, py, zp, zq, tid))
                    else:
                        verts_3d_list.append((px, py, z_base))
                if is_flat:
                    draw_pass = 1
                    stack_rank = float(zq if t >= 0.5 else zp)
                    plane_normal = (0.0, 0.0, 1.0)
                    plane_offset = _layer_z(stack_rank)
                else:
                    draw_pass = 4 if (is_lifted or tid in above_direct) else 1
                    stack_rank = z_rest_sort
                    if is_lifted and peel_amp > 0.0 and step.fold_type != "inside_reverse":
                        e1l = _v_sub(verts_3d_list[1], verts_3d_list[0])
                        e2l = _v_sub(verts_3d_list[2], verts_3d_list[0])
                        lnrm = _v_norm(_v_cross(e1l, e2l))
                        if lnrm[2] < 0.0:
                            lnrm = (-lnrm[0], -lnrm[1], -lnrm[2])
                        plane_normal = lnrm
                        plane_offset = None
                    elif is_lifted and peel_amp > 0.0:
                        plane_normal = None
                        plane_offset = None
                    else:
                        plane_normal = (0.0, 0.0, 1.0)
                        plane_offset = z_base
                if is_lifted and peel_amp > 0.0:
                    cx3 = sum(p[0] for p in verts_3d_list) / 3.0
                    cy3 = sum(p[1] for p in verts_3d_list) / 3.0
                    cz3 = sum(p[2] for p in verts_3d_list) / 3.0
                    lift_pts.append((cx3, cy3, cz3))
                    if tid in above_direct:
                        tuck_zone_pts.append((cx3, cy3, z_base + 0.25))
        else:
            assert mc_result is not None
            mc_tri = mc_result.tris[tid]
            verts_3d_list = list(mc_tri.verts_3d)
            draw_pass = mc_tri.draw_pass
            stack_rank = mc_tri.stack_rank
            plane_normal = mc_tri.plane_normal
            plane_offset = mc_tri.plane_offset
            rigid_face_id = mc_tri.rigid_face_id
            pocket_side = mc_tri.pocket_side
            is_lifted = pocket_side > 0

        for k in range(3):
            vk = (int(round(v_pre_g[k][0] * 4)), int(round(v_pre_g[k][1] * 4)))
            p3 = verts_3d_list[k]
            if vk not in pre_v_to_3d or p3[2] > pre_v_to_3d[vk][2]:
                pre_v_to_3d[vk] = p3

        tris_3d.append(
            Tri3D(
                tri_id=tid,
                verts_3d=(verts_3d_list[0], verts_3d_list[1], verts_3d_list[2]),
                uv_2x=design.unfolded_verts_2x(tid),
                pre_nz=_nz_pre(ts_pre),
                pre_winding_z=pre_winding_z,
                is_moving=is_mov,
                is_lifted_pocket=is_lifted,
                border_edges=edge_flags[tid],
                draw_pass=draw_pass,
                stack_rank=stack_rank,
                plane_normal=plane_normal,
                plane_offset=plane_offset,
                rigid_face_id=rigid_face_id,
                pocket_side=pocket_side,
            )
        )

    # Helper: map a 2D crease endpoint onto the actual 3D folded paper surface
    def _map_crease_pt(gx: float, gy: float) -> Optional[Vec3]:
        if abs(gx * 4 - round(gx * 4)) < 1e-4 and abs(gy * 4 - round(gy * 4)) < 1e-4:
            vk = (int(round(gx * 4)), int(round(gy * 4)))
            if vk in pre_v_to_3d:
                p = pre_v_to_3d[vk]
                return (p[0], p[1], p[2] + 0.03)
        best_p: Optional[Vec3] = None
        for idx, tri in enumerate(tris_3d):
            p0, p1, p2 = pre_v_2d_all[idx]
            d0x, d0y = p1[0] - p0[0], p1[1] - p0[1]
            d1x, d1y = p2[0] - p0[0], p2[1] - p0[1]
            d2x, d2y = gx - p0[0], gy - p0[1]
            denom = d0x * d1y - d1x * d0y
            if abs(denom) < 1e-9:
                continue
            u = (d2x * d1y - d1x * d2y) / denom
            v = (d0x * d2y - d2x * d0y) / denom
            w = 1.0 - u - v
            if (
                u >= -1e-5
                and v >= -1e-5
                and w >= -1e-5
                and u <= 1.0 + 1e-5
                and v <= 1.0 + 1e-5
                and w <= 1.0 + 1e-5
            ):
                q0, q1, q2 = tri.verts_3d
                px3 = w * q0[0] + u * q1[0] + v * q2[0]
                py3 = w * q0[1] + u * q1[1] + v * q2[1]
                pz3 = w * q0[2] + u * q1[2] + v * q2[2]
                if best_p is None or pz3 > best_p[2]:
                    best_p = (px3, py3, pz3)
        if best_p is not None:
            return (best_p[0], best_p[1], best_p[2] + 0.03)
        return None

    # Build 3D crease segments clipped/mapped cleanly onto the 3D paper surface
    creases_3d: List[Tuple[Vec3, Vec3, str]] = []
    if mc_result is not None and mc_result.coarse_creases_3d is not None:
        creases_3d = mc_result.coarse_creases_3d
    elif is_hinged_fold and hinge is not None:
        mov_v_to_3d: Dict[Tuple[int, int], Vec3] = {}
        for tri in tris_3d:
            if not tri.is_moving:
                continue
            ts_p = pre_state[tri.tri_id]
            for k in range(3):
                gx = _gx(ts_p.verts_2x[k][0])
                gy = _gy(ts_p.verts_2x[k][1])
                vk = (int(round(gx * 4)), int(round(gy * 4)))
                p3 = tri.verts_3d[k]
                if vk not in mov_v_to_3d or p3[2] > mov_v_to_3d[vk][2]:
                    mov_v_to_3d[vk] = p3

        # From the underside, a Mountain fold IS a Valley fold!
        pol = "V" if (step.valley or underside_view) else "M"
        ax, ay = hinge[0]
        bx, by = hinge[1]
        seg_len = math.hypot(bx - ax, by - ay)
        samples = max(6, int(math.ceil(seg_len * 4)))
        on_pts: List[Vec3] = []
        for k in range(samples + 1):
            u = k / samples
            gx = ax + (bx - ax) * u
            gy = ay + (by - ay) * u
            vk = (int(round(gx * 4)), int(round(gy * 4)))
            if vk in mov_v_to_3d:
                p = mov_v_to_3d[vk]
                on_pts.append((p[0], p[1], p[2] + 0.03))
        if len(on_pts) >= 2:
            creases_3d.append((on_pts[0], on_pts[-1], pol))
    elif step.crease_segments:
        for (ax, ay), (bx, by), pol in step.crease_segments:
            if underside_view:
                ax, bx = float(gw) - ax, float(gw) - bx
                pol = "V" if pol == "M" else "M"
            seg_len = math.hypot(bx - ax, by - ay)
            samples = max(2, int(math.ceil(seg_len * 2)))
            run: List[Vec3] = []
            for k in range(samples + 1):
                u = k / samples
                mp = _map_crease_pt(ax + (bx - ax) * u, ay + (by - ay) * u)
                if mp is not None:
                    run.append(mp)
                elif len(run) >= 2:
                    creases_3d.append((run[0], run[-1], pol))
                    run = []
                else:
                    run = []
            if len(run) >= 2:
                creases_3d.append((run[0], run[-1], pol))
    elif hinge is not None:
        pol = "V" if (step.valley or underside_view) else "M"
        ax, ay = hinge[0]
        bx, by = hinge[1]
        seg_len = math.hypot(bx - ax, by - ay)
        samples = max(4, int(math.ceil(seg_len * 2)))
        on_pts = []
        for k in range(samples + 1):
            u = k / samples
            mp = _map_crease_pt(ax + (bx - ax) * u, ay + (by - ay) * u)
            if mp is not None:
                on_pts.append(mp)
        if len(on_pts) >= 2:
            creases_3d.append((on_pts[0], on_pts[-1], pol))

    # Build 3D curved motion/tuck arrow aiming RIGHT INTO the open lifted pocket!
    motion_arc_3d: Optional[List[Vec3]] = None
    if step.fold_type == "twist":
        cp_tw = step.compound_params or {}
        if "c0" in cp_tw and "c1" in cp_tw:
            from .engine import _d4_apply_pt_f

            mid_tw = 0.5 * (float(cp_tw["c0"]) + float(cp_tw["c1"]))  # type: ignore[arg-type]
            tr_tw = bool(cp_tw.get("transpose", False))
            canon_w = float((gh if tr_tw else gw) * subgrid)
            canon_h = float((gw if tr_tw else gh) * subgrid)
            cx_tw_sim, cy_tw_sim = _d4_apply_pt_f(
                mid_tw,
                mid_tw,
                canon_w,
                tr_tw,
                bool(cp_tw.get("flip_x", False)),
                bool(cp_tw.get("flip_y", False)),
                max_y=canon_h,
            )
            cx_tw = (float(gw) - cx_tw_sim / subgrid) if underside_view else (cx_tw_sim / subgrid)
            cy_tw = cy_tw_sim / subgrid
        else:
            cx_tw = sum(p[0] for p in mov_3d_pts) / len(mov_3d_pts) if mov_3d_pts else gw * 0.5
            cy_tw = sum(p[1] for p in mov_3d_pts) / len(mov_3d_pts) if mov_3d_pts else gh * 0.5
        max_z_tw = max((p[2] for p in mov_3d_pts), default=0.5)
        rad_tw = max(0.55, min(gw, gh) * 0.12)
        cross_sum = 0.0
        for tid in moving_set:
            px = sum(_gx(vx) for vx, _ in pre_state[tid].verts_2x) / 3.0 - cx_tw
            py = sum(_gy(vy) for _, vy in pre_state[tid].verts_2x) / 3.0 - cy_tw
            qx = sum(_gx(vx) for vx, _ in post_state[tid].verts_2x) / 3.0 - cx_tw
            qy = sum(_gy(vy) for _, vy in post_state[tid].verts_2x) / 3.0 - cy_tw
            cross_sum += px * qy - py * qx
        if abs(cross_sum) > 1e-6:
            is_cw = cross_sum > 0.0
        else:
            parity = (
                bool(cp_tw.get("transpose", False))
                ^ bool(cp_tw.get("flip_x", False))
                ^ bool(cp_tw.get("flip_y", False))
            )
            is_cw = not parity
            if underside_view:
                is_cw = not is_cw
        start_deg = -140.0 if is_cw else -40.0
        sweep_deg = 135.0 if is_cw else -135.0
        arc_pts = []
        for k in range(19):
            ang = math.radians(start_deg + sweep_deg * (k / 18.0))
            arc_pts.append((cx_tw + rad_tw * math.cos(ang), cy_tw + rad_tw * math.sin(ang), max_z_tw + 0.35))
        motion_arc_3d = arc_pts
    elif step.fold_type != "cp_collapse" and moving_set and math.hypot(mdx, mdy) > 0.18:
        # Aim specifically at the open pocket under `lifted_pocket_set` when present!
        if tuck_zone_pts:
            tx = sum(p[0] for p in tuck_zone_pts) / len(tuck_zone_pts)
            ty = sum(p[1] for p in tuck_zone_pts) / len(tuck_zone_pts)
            tz = sum(p[2] for p in tuck_zone_pts) / len(tuck_zone_pts)
            # Start on the corresponding corner of the moving flap (same Y band as tuck zone!)
            near_mov = [p for p in mov_3d_pts if abs(p[1] - ty) < 1.2]
            src_pool = near_mov if near_mov else mov_3d_pts
            if src_pool:
                sx0 = sum(p[0] for p in src_pool) / len(src_pool)
                sy0 = sum(p[1] for p in src_pool) / len(src_pool)
                sz0 = sum(p[2] for p in src_pool) / len(src_pool) + 0.12
            else:
                sx0, sy0, sz0 = pre_cx, pre_cy, base_hover + 0.2
        else:
            tx, ty = post_cx, post_cy
            avg_h_post = sum(h_post_eff[tid] for tid in moving_ids) / len(moving_ids)
            tris_by_id = {tr.tri_id: tr for tr in tris_3d}
            target_stat_max_z = max(
                (
                    max(p[2] for p in tris_by_id[other.tri_id].verts_3d)
                    for tid in moving_ids
                    for other in post_by_pos[post_state[tid].pos_4x]
                    if other.tri_id not in moving_set
                ),
                default=base_hover + mc_hover_lift,
            )
            tz = max(base_hover + mc_hover_lift + avg_h_post * layer_step, target_stat_max_z) + 0.20
            if mov_3d_pts:
                sx0 = sum(p[0] for p in mov_3d_pts) / len(mov_3d_pts)
                sy0 = sum(p[1] for p in mov_3d_pts) / len(mov_3d_pts)
                sz0 = sum(p[2] for p in mov_3d_pts) / len(mov_3d_pts) + 0.10
            else:
                sx0, sy0, sz0 = pre_cx, pre_cy, base_hover + 0.2

        arc_pts = []
        steps_arc = 22
        dx_a, dy_a = tx - sx0, ty - sy0
        arch_amp = (0.18 if tuck_zone_pts else 0.55) * min(1.1, max(0.38, math.hypot(dx_a, dy_a) * 0.28))
        for k in range(steps_arc + 1):
            u = k / steps_arc
            uu = 0.06 + 0.86 * u
            ax = sx0 + dx_a * uu
            ay = sy0 + dy_a * uu
            az = max(0.10, (1.0 - uu) * sz0 + uu * tz + arch_amp * math.sin(math.pi * uu))
            arc_pts.append((ax, ay, az))
        motion_arc_3d = arc_pts

    # Build upward "LIFT" indicator arrow on the lifted receiving pocket flap!
    lift_arrow_3d: Optional[Tuple[Vec3, Vec3]] = None
    if lift_pts and peel_amp > 0.2 and step.fold_type in ("weave_tuck", "pocket_tuck"):
        # Pick the highest-lifted point on the open mouth of the lifted flap
        best_lp = max(lift_pts, key=lambda p: p[2])
        lift_arrow_3d = (
            (best_lp[0], best_lp[1], best_lp[2] + 0.08),
            (best_lp[0], best_lp[1], best_lp[2] + 0.68),
        )

    return Step3DScene(
        tris=tris_3d,
        creases_3d=creases_3d,
        motion_arc_3d=motion_arc_3d,
        lift_arrow_3d=lift_arrow_3d,
        azimuth_deg=azimuth_deg,
        elevation_deg=elevation_deg,
        grid_size=gw,
        subgrid=subgrid,
        folds_under=underside_view,
        coarse_face_tris=mc_result.coarse_face_tris if mc_result is not None else None,
        grid_h=gh,
    )


def _fit_camera(scene: Step3DScene, width: int, height: int) -> Camera3D:
    """Fit perspective camera tightly around the occupied 3D paper mesh (with subtle tabletop context)."""
    gw = float(scene.grid_size)
    gh = float(scene.grid_h if scene.grid_h is not None else scene.grid_size)
    mesh_pts: List[Vec3] = []
    for tri in scene.tris:
        mesh_pts.extend(tri.verts_3d)
    if scene.motion_arc_3d:
        mesh_pts.extend(scene.motion_arc_3d)
    if scene.lift_arrow_3d:
        mesh_pts.extend(scene.lift_arrow_3d)

    if not mesh_pts:
        mesh_pts = [(0.0, 0.0, 0.0), (gw, gh, 0.0)]

    # Pad occupied footprint slightly on Z=0 so the tabletop grid provides spatial grounding
    mx0 = max(0.0, min(p[0] for p in mesh_pts) - 0.55)
    mx1 = min(gw, max(p[0] for p in mesh_pts) + 0.55)
    my0 = max(0.0, min(p[1] for p in mesh_pts) - 0.55)
    my1 = min(gh, max(p[1] for p in mesh_pts) + 0.55)
    fit_pts: List[Vec3] = list(mesh_pts) + [
        (mx0, my0, 0.0),
        (mx1, my0, 0.0),
        (mx0, my1, 0.0),
        (mx1, my1, 0.0),
    ]

    xs = [p[0] for p in fit_pts]
    ys = [p[1] for p in fit_pts]
    zs = [p[2] for p in fit_pts]
    target = (
        0.5 * (min(xs) + max(xs)),
        0.5 * (min(ys) + max(ys)),
        0.35 * max(zs),
    )
    span = max(max(xs) - min(xs), max(ys) - min(ys), 3.2)
    dist = span * 2.15
    cam = Camera3D.look_at(
        target=target,
        azimuth_deg=scene.azimuth_deg,
        elevation_deg=scene.elevation_deg,
        distance=dist,
        focal=width * 1.15,
        width=float(width),
        height=float(height),
    )

    proj = [cam.project(p) for p in fit_pts]
    min_sx = min(p[0] for p in proj)
    max_sx = max(p[0] for p in proj)
    min_sy = min(p[1] for p in proj)
    max_sy = max(p[1] for p in proj)
    cur_w = max(1.0, max_sx - min_sx)
    cur_h = max(1.0, max_sy - min_sy)
    avail_w = width * 0.86
    avail_h = height * 0.82
    scale = min(avail_w / cur_w, avail_h / cur_h)
    new_focal = cam.focal * scale

    cam2 = Camera3D.look_at(
        target=target,
        azimuth_deg=scene.azimuth_deg,
        elevation_deg=scene.elevation_deg,
        distance=dist,
        focal=new_focal,
        width=float(width),
        height=float(height),
    )
    proj2 = [cam2.project(p) for p in fit_pts]
    cx_shift = width * 0.5 - 0.5 * (min(p[0] for p in proj2) + max(p[0] for p in proj2))
    cy_shift = height * 0.53 - 0.5 * (min(p[1] for p in proj2) + max(p[1] for p in proj2))
    cam2.cx += cx_shift
    cam2.cy += cy_shift
    return cam2


def _draw_3d_dashed_line(
    draw: ImageDraw.ImageDraw,
    p0: Vec2,
    p1: Vec2,
    color: Tuple[int, int, int, int],
    width: int,
    valley: bool,
) -> None:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return
    ux, uy = dx / dist, dy / dist
    dash = max(7.0, width * 3.2)
    gap = max(4.5, width * 2.0)
    pos = 0.0
    idx = 0
    while pos < dist:
        if valley or idx % 2 == 0:
            seg = min(dash, dist - pos)
            a = (p0[0] + ux * pos, p0[1] + uy * pos)
            b = (p0[0] + ux * (pos + seg), p0[1] + uy * (pos + seg))
            draw.line([a, b], fill=color, width=width)
            pos += seg + gap
        else:
            cx, cy = p0[0] + ux * pos, p0[1] + uy * pos
            r = max(1.4, width * 0.65)
            draw.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=color)
            pos += gap
        idx += 1


def _draw_curved_3d_arrow(
    draw: ImageDraw.ImageDraw,
    pts_2d: Sequence[Vec2],
    color: Tuple[int, int, int, int],
    width: int,
) -> None:
    if len(pts_2d) < 3:
        return
    halo = (255, 255, 255, 235)
    draw.line(list(pts_2d), fill=halo, width=width + 4, joint="curve")
    draw.line(list(pts_2d), fill=color, width=width, joint="curve")

    # Start dot
    sx, sy = pts_2d[0]
    r0 = max(3.0, width * 1.05)
    draw.ellipse([(sx - r0 - 1.5, sy - r0 - 1.5), (sx + r0 + 1.5, sy + r0 + 1.5)], fill=halo)
    draw.ellipse([(sx - r0, sy - r0), (sx + r0, sy + r0)], fill=color)

    # Arrowhead
    ex, ey = pts_2d[-1]
    px, py = pts_2d[-2]
    ang = math.atan2(ey - py, ex - px)
    hl = max(10.0, width * 3.1)
    tip = (ex + hl * 0.35 * math.cos(ang), ey + hl * 0.35 * math.sin(ang))
    left = (tip[0] - hl * math.cos(ang - 0.52), tip[1] - hl * math.sin(ang - 0.52))
    right = (tip[0] - hl * math.cos(ang + 0.52), tip[1] - hl * math.sin(ang + 0.52))
    # Halo triangle
    hl_o = hl + 3.0
    tip_o = (ex + hl_o * 0.42 * math.cos(ang), ey + hl_o * 0.42 * math.sin(ang))
    left_o = (tip_o[0] - hl_o * math.cos(ang - 0.58), tip_o[1] - hl_o * math.sin(ang - 0.58))
    right_o = (tip_o[0] - hl_o * math.cos(ang + 0.58), tip_o[1] - hl_o * math.sin(ang + 0.58))
    draw.polygon([tip_o, left_o, right_o], fill=halo)
    draw.polygon([tip, left, right], fill=color)


def _clip_poly_halfplane(
    poly: List[Tuple[float, float]], a: Tuple[float, float], b: Tuple[float, float]
) -> List[Tuple[float, float]]:
    """Clip 2D polygon against directed edge a->b keeping left side ((b-a) x (p-a) >= 0)."""
    if not poly:
        return []
    ex, ey = b[0] - a[0], b[1] - a[1]
    out: List[Tuple[float, float]] = []
    n_pts = len(poly)
    for idx in range(n_pts):
        cur = poly[idx]
        nxt = poly[(idx + 1) % n_pts]
        d_cur = ex * (cur[1] - a[1]) - ey * (cur[0] - a[0])
        d_nxt = ex * (nxt[1] - a[1]) - ey * (nxt[0] - a[0])
        if d_cur >= -1e-9:
            out.append(cur)
            if d_nxt < -1e-9:
                t_val = d_cur / (d_cur - d_nxt)
                out.append((cur[0] + t_val * (nxt[0] - cur[0]), cur[1] + t_val * (nxt[1] - cur[1])))
        elif d_nxt >= -1e-9:
            t_val = d_cur / (d_cur - d_nxt)
            out.append((cur[0] + t_val * (nxt[0] - cur[0]), cur[1] + t_val * (nxt[1] - cur[1])))
    return out


def _tri_overlap_centroid_2d(
    s_a: Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]],
    s_b: Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]],
) -> Optional[Tuple[float, float]]:
    """Return centroid of 2D overlap polygon between triangles s_a and s_b if area exceeds tolerance."""
    area_a = (s_a[1][0] - s_a[0][0]) * (s_a[2][1] - s_a[0][1]) - (s_a[2][0] - s_a[0][0]) * (s_a[1][1] - s_a[0][1])
    area_b = (s_b[1][0] - s_b[0][0]) * (s_b[2][1] - s_b[0][1]) - (s_b[2][0] - s_b[0][0]) * (s_b[1][1] - s_b[0][1])
    if abs(area_a) < _MIN_TRI_AREA2_OVERLAP or abs(area_b) < _MIN_TRI_AREA2_OVERLAP:
        return None
    poly = [(s_a[0][0], s_a[0][1]), (s_a[1][0], s_a[1][1]), (s_a[2][0], s_a[2][1])]
    if area_a < 0.0:
        poly = [poly[0], poly[2], poly[1]]
    clip = [(s_b[0][0], s_b[0][1]), (s_b[1][0], s_b[1][1]), (s_b[2][0], s_b[2][1])]
    if area_b < 0.0:
        clip = [clip[0], clip[2], clip[1]]
    for k in range(3):
        poly = _clip_poly_halfplane(poly, clip[k], clip[(k + 1) % 3])
        if len(poly) < 3:
            return None
    area2 = 0.0
    cx = 0.0
    cy = 0.0
    for k in range(len(poly)):
        p0 = poly[k]
        p1 = poly[(k + 1) % len(poly)]
        cross = p0[0] * p1[1] - p1[0] * p0[1]
        area2 += cross
        cx += (p0[0] + p1[0]) * cross
        cy += (p0[1] + p1[1]) * cross
    if abs(area2) < _MIN_OVERLAP_AREA2:
        return None
    return (cx / (3.0 * area2), cy / (3.0 * area2))


def _ray_depth_at_screen_pt(
    tri: Tri3D, px: float, py: float, cam: Camera3D
) -> Optional[float]:
    p0, p1, p2 = tri.verts_3d
    n = _v_cross(_v_sub(p1, p0), _v_sub(p2, p0))
    if _v_dot(n, n) < 1e-18:
        return None
    u = (px - cam.cx) / cam.focal
    v = (cam.cy - py) / cam.focal
    ray = (
        cam.fwd[0] + u * cam.right[0] + v * cam.up[0],
        cam.fwd[1] + u * cam.right[1] + v * cam.up[1],
        cam.fwd[2] + u * cam.right[2] + v * cam.up[2],
    )
    denom = _v_dot(ray, n)
    if abs(denom) < 1e-9:
        return None
    return _v_dot(_v_sub(p0, cam.pos), n) / denom


def _tarjan_sccs(
    n_nodes: int,
    adj: Sequence[Sequence[int]],
) -> List[List[int]]:
    """Compute strongly connected components via iterative Tarjan's algorithm (sorted within each SCC)."""
    index_counter = 0
    indices = [-1] * n_nodes
    lowlink = [0] * n_nodes
    on_stack = [False] * n_nodes
    tarjan_stack: List[int] = []
    sccs: List[List[int]] = []

    for start in range(n_nodes):
        if indices[start] >= 0:
            continue
        indices[start] = index_counter
        lowlink[start] = index_counter
        index_counter += 1
        on_stack[start] = True
        tarjan_stack.append(start)
        call_stack: List[Tuple[int, int, Sequence[int]]] = [(start, 0, adj[start])]

        while call_stack:
            v, ni, nbrs = call_stack[-1]
            if ni < len(nbrs):
                call_stack[-1] = (v, ni + 1, nbrs)
                w = nbrs[ni]
                if indices[w] < 0:
                    indices[w] = index_counter
                    lowlink[w] = index_counter
                    index_counter += 1
                    on_stack[w] = True
                    tarjan_stack.append(w)
                    call_stack.append((w, 0, adj[w]))
                elif on_stack[w] and indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent_idx = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent_idx]:
                        lowlink[parent_idx] = lowlink[v]
                if lowlink[v] == indices[v]:
                    comp: List[int] = []
                    while True:
                        w = tarjan_stack.pop()
                        on_stack[w] = False
                        comp.append(w)
                        if w == v:
                            break
                    comp.sort()
                    sccs.append(comp)
    return sccs


def _kahn_order(
    n_nodes: int,
    adj: Sequence[Sequence[int]],
    keys: Optional[Sequence[int]] = None,
) -> List[int]:
    """Emit a deterministic min-heap Kahn topological order over `0..n_nodes-1`."""
    in_deg = [0] * n_nodes
    for u in range(n_nodes):
        for v in adj[u]:
            in_deg[v] += 1
    if keys is None:
        ready: List[Tuple[int, int]] = [(u, u) for u in range(n_nodes) if in_deg[u] == 0]
    else:
        ready = [(keys[u], u) for u in range(n_nodes) if in_deg[u] == 0]
    heapq.heapify(ready)
    res: List[int] = []
    while ready:
        _, u = heapq.heappop(ready)
        res.append(u)
        for v in adj[u]:
            in_deg[v] -= 1
            if in_deg[v] == 0:
                heapq.heappush(ready, (v if keys is None else keys[v], v))
    return res


def _sort_scene_tris(
    scene: Step3DScene,
    cam: Camera3D,
) -> List[ProjectedTri3D]:
    """Sort scene triangles back-to-front via exact 2D-overlap ray-plane depth + Tarjan SCC.

    Primary ordering for any screen-overlapping triangle pair is true ray-plane depth along the
    viewing ray through their 2D overlap centroid, across all passes and normal-less triangles.
    Co-planar ties (`|du - dv| <= 1e-4`) are broken using shared-viewpoint normal separation,
    `draw_pass`, and `stack_rank`. Condensed Tarjan SCCs are emitted via min-heap Kahn topological
    sort so independent triangles preserve `ordered_base` instead of being reversed.
    """
    m = len(scene.tris)
    if m == 0:
        return []

    cam_px, cam_py, cam_pz = cam.pos
    cam_fx, cam_fy, cam_fz = cam.fwd
    cam_rx, cam_ry, cam_rz = cam.right
    cam_ux, cam_uy, cam_uz = cam.up
    cam_focal = cam.focal
    cam_cx = cam.cx
    cam_cy = cam.cy

    raw_items: List[Tuple[Tuple[int, float, float, float, int], ProjectedTri3D]] = []
    for tri in scene.tris:
        p0, p1, p2 = tri.verts_3d
        s0 = cam.project(p0)
        s1 = cam.project(p1)
        s2 = cam.project(p2)
        centroid = (
            (p0[0] + p1[0] + p2[0]) / 3.0,
            (p0[1] + p1[1] + p2[1]) / 3.0,
            (p0[2] + p1[2] + p2[2]) / 3.0,
        )
        dx_c = centroid[0] - cam_px
        dy_c = centroid[1] - cam_py
        dz_c = centroid[2] - cam_pz
        cam_depth = dx_c * cam_fx + dy_c * cam_fy + dz_c * cam_fz
        euclid_dist = math.sqrt(dx_c * dx_c + dy_c * dy_c + dz_c * dz_c)
        if tri.pocket_side != 0 and tri.draw_pass in (-1, 4):
            layer_key = round(tri.stack_rank, 6)
        elif tri.plane_normal is not None:
            nrm = tri.plane_normal
            view_sign = (
                1.0
                if (
                    (cam_px - centroid[0]) * nrm[0]
                    + (cam_py - centroid[1]) * nrm[1]
                    + (cam_pz - centroid[2]) * nrm[2]
                )
                >= 0.0
                else -1.0
            )
            raw_off = (
                tri.plane_offset
                if tri.plane_offset is not None
                else (centroid[0] * nrm[0] + centroid[1] * nrm[1] + centroid[2] * nrm[2])
            )
            layer_key = round(raw_off * view_sign, 6)
        else:
            layer_key = 0.0

        base_key = (tri.draw_pass, layer_key, -round(euclid_dist, 6), round(tri.stack_rank, 6), tri.tri_id)
        item = ProjectedTri3D(
            tri=tri,
            screen_pts=(s0, s1, s2),
            centroid=centroid,
            cam_depth=cam_depth,
            layer_key=layer_key,
        )
        raw_items.append((base_key, item))

    raw_items.sort(key=lambda pair: pair[0])
    ordered_base = [pair[1] for pair in raw_items]
    if m == 1:
        return ordered_base

    x0_arr = [0.0] * m
    x1_arr = [0.0] * m
    y0_arr = [0.0] * m
    y1_arr = [0.0] * m
    tri_ok = [False] * m
    sx0_arr = [0.0] * m
    sy0_arr = [0.0] * m
    sx1_arr = [0.0] * m
    sy1_arr = [0.0] * m
    sx2_arr = [0.0] * m
    sy2_arr = [0.0] * m
    pnx_arr = [0.0] * m
    pny_arr = [0.0] * m
    pnz_arr = [0.0] * m
    pnum_arr = [0.0] * m
    plane_ok = [False] * m
    is_flat_z = [False] * m
    flat_z = [0.0] * m

    gx0 = math.inf
    gx1 = -math.inf
    gy0 = math.inf
    gy1 = -math.inf

    for i in range(m):
        item = ordered_base[i]
        tri = item.tri
        s0, s1, s2 = item.screen_pts
        x0 = min(s0[0], s1[0], s2[0])
        x1 = max(s0[0], s1[0], s2[0])
        y0 = min(s0[1], s1[1], s2[1])
        y1 = max(s0[1], s1[1], s2[1])
        x0_arr[i] = x0
        x1_arr[i] = x1
        y0_arr[i] = y0
        y1_arr[i] = y1

        area = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1])
        if abs(area) >= _MIN_TRI_AREA2_OVERLAP:
            tri_ok[i] = True
            if x0 < gx0:
                gx0 = x0
            if x1 > gx1:
                gx1 = x1
            if y0 < gy0:
                gy0 = y0
            if y1 > gy1:
                gy1 = y1
            sx0_arr[i] = s0[0]
            sy0_arr[i] = s0[1]
            if area >= 0.0:
                sx1_arr[i] = s1[0]
                sy1_arr[i] = s1[1]
                sx2_arr[i] = s2[0]
                sy2_arr[i] = s2[1]
            else:
                sx1_arr[i] = s2[0]
                sy1_arr[i] = s2[1]
                sx2_arr[i] = s1[0]
                sy2_arr[i] = s1[1]

        p0, p1, p2 = tri.verts_3d
        e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        if nx * nx + ny * ny + nz * nz >= 1e-18:
            plane_ok[i] = True
            pnx_arr[i] = nx
            pny_arr[i] = ny
            pnz_arr[i] = nz
            pnum_arr[i] = (p0[0] - cam_px) * nx + (p0[1] - cam_py) * ny + (p0[2] - cam_pz) * nz

        if (
            tri.draw_pass == 1
            and tri.plane_normal == (0.0, 0.0, 1.0)
            and tri.plane_offset is not None
            and abs(p0[2] - tri.plane_offset) < 1e-9
            and abs(p1[2] - tri.plane_offset) < 1e-9
            and abs(p2[2] - tri.plane_offset) < 1e-9
        ):
            is_flat_z[i] = True
            flat_z[i] = tri.plane_offset

    adj: List[List[int]] = [[] for _ in range(m)]
    px_buf0 = [0.0] * 8
    py_buf0 = [0.0] * 8
    px_buf1 = [0.0] * 8
    py_buf1 = [0.0] * 8
    cbx = [0.0, 0.0, 0.0]
    cby = [0.0, 0.0, 0.0]

    def _classify_overlap_pair(a_idx: int, b_idx: int) -> Optional[Tuple[int, int, float]]:
        """Classify overlap `(a_idx, b_idx)` as `(direction, tier, sep)` or `None` if tied/disjoint."""
        tri_a = ordered_base[a_idx].tri
        tri_b = ordered_base[b_idx].tri
        flat_both = is_flat_z[a_idx] and is_flat_z[b_idx]
        if flat_both:
            if (
                abs(flat_z[a_idx] - flat_z[b_idx]) <= 1e-6
                and abs(tri_a.stack_rank - tri_b.stack_rank) <= 1e-6
            ):
                return None

        px_a, py_a, px_b, py_b = px_buf0, py_buf0, px_buf1, py_buf1
        px_a[0] = sx0_arr[a_idx]
        py_a[0] = sy0_arr[a_idx]
        px_a[1] = sx1_arr[a_idx]
        py_a[1] = sy1_arr[a_idx]
        px_a[2] = sx2_arr[a_idx]
        py_a[2] = sy2_arr[a_idx]
        n_pts = 3
        cbx[0], cby[0] = sx0_arr[b_idx], sy0_arr[b_idx]
        cbx[1], cby[1] = sx1_arr[b_idx], sy1_arr[b_idx]
        cbx[2], cby[2] = sx2_arr[b_idx], sy2_arr[b_idx]

        for k in range(3):
            ax_c, ay_c = cbx[k], cby[k]
            kn = 0 if k == 2 else k + 1
            ex = cbx[kn] - ax_c
            ey = cby[kn] - ay_c
            out_n = 0
            for idx_p in range(n_pts):
                nxt_p = 0 if idx_p + 1 == n_pts else idx_p + 1
                cx_p, cy_p = px_a[idx_p], py_a[idx_p]
                nx_p, ny_p = px_a[nxt_p], py_a[nxt_p]
                d_cur = ex * (cy_p - ay_c) - ey * (cx_p - ax_c)
                d_nxt = ex * (ny_p - ay_c) - ey * (nx_p - ax_c)
                if d_cur >= -1e-9:
                    px_b[out_n] = cx_p
                    py_b[out_n] = cy_p
                    out_n += 1
                    if d_nxt < -1e-9:
                        tv = d_cur / (d_cur - d_nxt)
                        px_b[out_n] = cx_p + tv * (nx_p - cx_p)
                        py_b[out_n] = cy_p + tv * (ny_p - cy_p)
                        out_n += 1
                elif d_nxt >= -1e-9:
                    tv = d_cur / (d_cur - d_nxt)
                    px_b[out_n] = cx_p + tv * (nx_p - cx_p)
                    py_b[out_n] = cy_p + tv * (ny_p - cy_p)
                    out_n += 1
            n_pts = out_n
            if n_pts < 3:
                return None
            px_a, px_b = px_b, px_a
            py_a, py_b = py_b, py_a

        area2 = 0.0
        ov_cx = 0.0
        ov_cy = 0.0
        for idx_p in range(n_pts):
            nxt_p = 0 if idx_p + 1 == n_pts else idx_p + 1
            px0, py0 = px_a[idx_p], py_a[idx_p]
            px1, py1 = px_a[nxt_p], py_a[nxt_p]
            cr = px0 * py1 - px1 * py0
            area2 += cr
            ov_cx += (px0 + px1) * cr
            ov_cy += (py0 + py1) * cr
        if abs(area2) < _MIN_OVERLAP_AREA2:
            return None

        if flat_both:
            fz_a = flat_z[a_idx]
            fz_b = flat_z[b_idx]
            off_diff = fz_a - fz_b
            vsgn = cam_pz - 0.5 * (fz_a + fz_b)
            dn = off_diff * (1.0 if vsgn >= 0.0 else -1.0)
            if abs(dn) > 1e-6:
                return (-1 if dn > 0.0 else 1, _SCC_TIER_PLANE, round(abs(dn), 6))
            if abs(tri_a.stack_rank - tri_b.stack_rank) > 1e-6:
                return (1 if tri_a.stack_rank < tri_b.stack_rank else -1, _SCC_TIER_TIE, _SCC_TIE_STACK_RANK)
            return None

        ov_x = ov_cx / (3.0 * area2)
        ov_y = ov_cy / (3.0 * area2)
        ray_u = (ov_x - cam_cx) / cam_focal
        ray_v = (cam_cy - ov_y) / cam_focal
        rx = cam_fx + ray_u * cam_rx + ray_v * cam_ux
        ry = cam_fy + ray_u * cam_ry + ray_v * cam_uy
        rz = cam_fz + ray_u * cam_rz + ray_v * cam_uz

        du: Optional[float] = None
        if plane_ok[a_idx]:
            den_u = rx * pnx_arr[a_idx] + ry * pny_arr[a_idx] + rz * pnz_arr[a_idx]
            if abs(den_u) >= 1e-9:
                du = pnum_arr[a_idx] / den_u
        dv: Optional[float] = None
        if plane_ok[b_idx]:
            den_v = rx * pnx_arr[b_idx] + ry * pny_arr[b_idx] + rz * pnz_arr[b_idx]
            if abs(den_v) >= 1e-9:
                dv = pnum_arr[b_idx] / den_v

        if du is not None and dv is not None and du > 0.0 and dv > 0.0 and abs(du - dv) > _OVERLAP_DEPTH_EPS:
            return (1 if du > dv else -1, _SCC_TIER_RAY, round(abs(du - dv), 6))

        if tri_a.plane_normal is not None and tri_b.plane_normal is not None:
            n_ref = tri_a.plane_normal
            ndot = (
                n_ref[0] * tri_b.plane_normal[0]
                + n_ref[1] * tri_b.plane_normal[1]
                + n_ref[2] * tri_b.plane_normal[2]
            )
            if abs(ndot) > _COPLANAR_NORMAL_DOT:
                cu = ordered_base[a_idx].centroid
                cv = ordered_base[b_idx].centroid
                mid0 = 0.5 * (cu[0] + cv[0])
                mid1 = 0.5 * (cu[1] + cv[1])
                mid2 = 0.5 * (cu[2] + cv[2])
                vsgn = n_ref[0] * (cam_px - mid0) + n_ref[1] * (cam_py - mid1) + n_ref[2] * (cam_pz - mid2)
                if abs(ndot) > 1.0 - 1e-6 and tri_a.plane_offset is not None and tri_b.plane_offset is not None:
                    off_diff = tri_a.plane_offset - (tri_b.plane_offset if ndot >= 0.0 else -tri_b.plane_offset)
                else:
                    off_diff = (
                        (cu[0] - cv[0]) * n_ref[0]
                        + (cu[1] - cv[1]) * n_ref[1]
                        + (cu[2] - cv[2]) * n_ref[2]
                    )
                dn = off_diff * (1.0 if vsgn >= 0.0 else -1.0)
                if abs(dn) > 1e-6:
                    return (-1 if dn > 0.0 else 1, _SCC_TIER_PLANE, round(abs(dn), 6))

        if tri_a.draw_pass != tri_b.draw_pass:
            return (1 if tri_a.draw_pass < tri_b.draw_pass else -1, _SCC_TIER_TIE, _SCC_TIE_DRAW_PASS)
        if abs(tri_a.stack_rank - tri_b.stack_rank) > 1e-6:
            return (1 if tri_a.stack_rank < tri_b.stack_rank else -1, _SCC_TIER_TIE, _SCC_TIE_STACK_RANK)
        return None

    if gx0 < math.inf:
        inv_gw = 16.0 / max(1e-6, gx1 - gx0)
        inv_gh = 16.0 / max(1e-6, gy1 - gy0)
        cx0_arr = [0] * m
        cy0_arr = [0] * m
        buckets: List[List[int]] = [[] for _ in range(256)]
        for i in range(m):
            if not tri_ok[i]:
                continue
            cx0 = max(0, min(15, math.floor((x0_arr[i] - gx0) * inv_gw)))
            cx1 = max(0, min(15, math.floor((x1_arr[i] - gx0) * inv_gw)))
            cy0 = max(0, min(15, math.floor((y0_arr[i] - gy0) * inv_gh)))
            cy1 = max(0, min(15, math.floor((y1_arr[i] - gy0) * inv_gh)))
            cx0_arr[i] = cx0
            cy0_arr[i] = cy0
            for cy in range(cy0, cy1 + 1):
                row_off = cy * 16
                for cx in range(cx0, cx1 + 1):
                    buckets[row_off + cx].append(i)

        for cy in range(16):
            row_off = cy * 16
            for cx in range(16):
                bkt = buckets[row_off + cx]
                blen = len(bkt)
                if blen < 2:
                    continue
                for ai in range(blen):
                    u = bkt[ai]
                    ux0 = x0_arr[u]
                    ux1 = x1_arr[u]
                    uy0 = y0_arr[u]
                    uy1 = y1_arr[u]
                    ucx0 = cx0_arr[u]
                    ucy0 = cy0_arr[u]
                    for bi in range(ai + 1, blen):
                        v = bkt[bi]
                        if (cx0_arr[v] if cx0_arr[v] > ucx0 else ucx0) != cx:
                            continue
                        if (cy0_arr[v] if cy0_arr[v] > ucy0 else ucy0) != cy:
                            continue
                        if (
                            ux1 <= x0_arr[v] + _BBOX_OVERLAP_PAD
                            or x1_arr[v] <= ux0 + _BBOX_OVERLAP_PAD
                            or uy1 <= y0_arr[v] + _BBOX_OVERLAP_PAD
                            or y1_arr[v] <= uy0 + _BBOX_OVERLAP_PAD
                        ):
                            continue
                        cls_res = _classify_overlap_pair(u, v)
                        if cls_res is not None:
                            if cls_res[0] > 0:
                                adj[u].append(v)
                            else:
                                adj[v].append(u)

    for nbrs in adj:
        if len(nbrs) > 1:
            nbrs.sort()

    sccs = _tarjan_sccs(m, adj)
    comp_pos = [-1] * m

    def _order_cyclic_scc(comp: List[int]) -> List[int]:
        k = len(comp)
        for li, u_orig in enumerate(comp):
            comp_pos[u_orig] = li
        sub_adj: List[List[int]] = [[] for _ in range(k)]
        int_edges: List[Tuple[int, float, int, int, int, int]] = []
        for lu, u_orig in enumerate(comp):
            out_lu = sub_adj[lu]
            for v_orig in adj[u_orig]:
                lv = comp_pos[v_orig]
                if lv >= 0:
                    out_lu.append(lv)
                    a_idx, b_idx = (u_orig, v_orig) if u_orig < v_orig else (v_orig, u_orig)
                    cls_res = _classify_overlap_pair(a_idx, b_idx)
                    if cls_res is not None:
                        tier, sep = cls_res[1], cls_res[2]
                    else:
                        tier, sep = _SCC_TIER_TIE, _SCC_TIE_STACK_RANK
                    int_edges.append((tier, sep, u_orig, v_orig, lu, lv))
        for u_orig in comp:
            comp_pos[u_orig] = -1

        loc_scc = [-1] * k
        dropped_edge = [False] * len(int_edges)
        max_peel = min(len(int_edges), _SCC_MAX_PEEL_EDGES)
        for _ in range(max_peel + 1):
            sub_sccs = _tarjan_sccs(k, sub_adj)
            for li in range(k):
                loc_scc[li] = -1
            cyc_id = 0
            for sc in sub_sccs:
                if len(sc) > 1:
                    for li in sc:
                        loc_scc[li] = cyc_id
                    cyc_id += 1
            if cyc_id == 0:
                order_loc = _kahn_order(k, sub_adj)
                return [comp[li] for li in order_loc] if len(order_loc) == k else comp
            best_ei = -1
            best_edge: Optional[Tuple[int, float, int, int, int, int]] = None
            for ei, (tier, sep, u_orig, v_orig, lu, lv) in enumerate(int_edges):
                if dropped_edge[ei]:
                    continue
                cu = loc_scc[lu]
                if cu >= 0 and cu == loc_scc[lv]:
                    cand = (tier, sep, u_orig, v_orig, lu, lv)
                    if best_edge is None or cand[:4] < best_edge[:4]:
                        best_edge = cand
                        best_ei = ei
            if best_edge is None:
                break
            dropped_edge[best_ei] = True
            _, _, _, _, drop_lu, drop_lv = best_edge
            sub_adj[drop_lu].remove(drop_lv)
        return comp

    num_scc = len(sccs)
    comp_of = [0] * m
    comp_key = [0] * num_scc
    for cid, comp in enumerate(sccs):
        comp_key[cid] = comp[0]
        if len(comp) > 1:
            comp = _order_cyclic_scc(comp)
            sccs[cid] = comp
        for idx in comp:
            comp_of[idx] = cid

    dag_adj: List[List[int]] = [[] for _ in range(num_scc)]
    seen_mark = [-1] * num_scc
    for cid, comp in enumerate(sccs):
        out_list = dag_adj[cid]
        for u in comp:
            for w in adj[u]:
                cw = comp_of[w]
                if cw != cid and seen_mark[cw] != cid:
                    seen_mark[cw] = cid
                    out_list.append(cw)

    ordered_cids = _kahn_order(num_scc, dag_adj, comp_key)
    return [ordered_base[idx] for cid in ordered_cids for idx in sccs[cid]]


def _find_tri_bary_for_grid_pt(
    pre_state: Sequence[TriangleState],
    pt_grid: Vec2,
    subgrid: int = 1,
) -> Optional[Tuple[int, Tuple[float, float, float]]]:
    """Find the top-most triangle in `pre_state` containing `pt_grid` (with nearest-vertex fallback)."""
    if not pre_state:
        return None
    px2 = pt_grid[0] * 2.0 * max(1, subgrid)
    py2 = pt_grid[1] * 2.0 * max(1, subgrid)
    best_in: Optional[Tuple[int, int, Tuple[float, float, float]]] = None
    best_near: Optional[Tuple[float, int, int, Tuple[float, float, float]]] = None
    for ts in pre_state:
        v = ts.verts_2x
        x0, y0 = float(v[0][0]), float(v[0][1])
        x1, y1 = float(v[1][0]), float(v[1][1])
        x2, y2 = float(v[2][0]), float(v[2][1])
        den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(den) > 1e-9:
            w0 = ((y1 - y2) * (px2 - x2) + (x2 - x1) * (py2 - y2)) / den
            w1 = ((y2 - y0) * (px2 - x2) + (x0 - x2) * (py2 - y2)) / den
            w2 = 1.0 - w0 - w1
            if w0 >= -0.05 and w1 >= -0.05 and w2 >= -0.05:
                cw0, cw1, cw2 = max(0.0, w0), max(0.0, w1), max(0.0, w2)
                s = cw0 + cw1 + cw2
                w = (cw0 / s, cw1 / s, cw2 / s) if s > 1e-9 else (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
                if best_in is None or ts.z > best_in[0]:
                    best_in = (ts.z, ts.tri_id, w)
        for k, (vx, vy) in enumerate(v):
            d2 = (vx - px2) ** 2 + (vy - py2) ** 2
            w_v = (1.0 if k == 0 else 0.0, 1.0 if k == 1 else 0.0, 1.0 if k == 2 else 0.0)
            cand_n = (d2, -ts.z, ts.tri_id, w_v)
            if best_near is None or cand_n[:2] < best_near[:2]:
                best_near = cand_n
    if best_in is not None:
        return best_in[1], best_in[2]
    if best_near is not None:
        return best_near[2], best_near[3]
    return None


def _eval_tri_3d(
    tri_map: Mapping[int, ProjectedTri3D],
    tid: int,
    w: Tuple[float, float, float],
) -> Optional[Vec3]:
    tri = tri_map.get(tid)
    if tri is None:
        return None
    pts = tri.verts_3d
    return (
        w[0] * pts[0][0] + w[1] * pts[1][0] + w[2] * pts[2][0],
        w[0] * pts[0][1] + w[1] * pts[1][1] + w[2] * pts[2][1],
        w[0] * pts[0][2] + w[1] * pts[1][2] + w[2] * pts[2][2],
    )


def _draw_phase_dashed_3d_line(
    draw: ImageDraw.ImageDraw,
    p0: Vec2,
    p1: Vec2,
    color: Tuple[int, int, int, int],
    width: int,
    valley: bool,
) -> None:
    """Draw a canonical-direction dashed (valley) or dash-dot (mountain) segment so adjacent triangles align."""
    va, vb = (p0, p1) if (p0[0], p0[1]) <= (p1[0], p1[1]) else (p1, p0)
    dx, dy = vb[0] - va[0], vb[1] - va[1]
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return
    ux, uy = dx / dist, dy / dist
    dash = max(6.5, width * 3.0)
    gap = max(4.0, width * 1.9)
    if valley:
        period = dash + gap
        pos = 0.0
        while pos < dist:
            s1 = min(dist, pos + dash)
            if s1 > pos + 0.8:
                draw.line(
                    [(va[0] + ux * pos, va[1] + uy * pos), (va[0] + ux * s1, va[1] + uy * s1)],
                    fill=color,
                    width=width,
                )
            pos += period
    else:
        period = dash + gap * 2.0
        pos = 0.0
        while pos < dist:
            s1 = min(dist, pos + dash)
            if s1 > pos + 0.8:
                draw.line(
                    [(va[0] + ux * pos, va[1] + uy * pos), (va[0] + ux * s1, va[1] + uy * s1)],
                    fill=color,
                    width=width,
                )
            dpos = pos + dash + gap * 0.5
            if 0.5 <= dpos <= dist - 0.5:
                r = max(1.3, width * 0.62)
                cx, cy = va[0] + ux * dpos, va[1] + uy * dpos
                draw.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=color)
            pos += period


def _draw_smooth_3d_landmark_arrow(
    draw: ImageDraw.ImageDraw,
    pts: Sequence[Vec2],
    color: Tuple[int, int, int, int],
    width: int,
) -> None:
    if len(pts) < 2:
        return
    for i in range(len(pts) - 1):
        draw.line([pts[i], pts[i + 1]], fill=(255, 255, 255, 235), width=width + 3)
    for i in range(len(pts) - 1):
        draw.line([pts[i], pts[i + 1]], fill=color, width=width)
    p0, p1 = pts[-2], pts[-1]
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1.0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    head = max(7.5, width * 3.3)
    hw = head * 0.56
    tip = (p1[0] + ux * 2.0, p1[1] + uy * 2.0)
    b1 = (tip[0] - ux * head + px * hw, tip[1] - uy * head + py * hw)
    b2 = (tip[0] - ux * head - px * hw, tip[1] - uy * head - py * hw)
    draw.polygon([tip, b1, b2], fill=color, outline=(255, 255, 255, 235))


def _classify_collapse_3d_edges(
    topo: "SheetTopology",
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    folds_under: bool,
    include_anchor: bool,
) -> Tuple[Set[Tuple[int, int]], Dict[Tuple[int, int], str], Set[int], Set[Tuple[int, int]]]:
    """Classify outer sheet boundaries, active fold creases, and stationary anchor edges using
    exact unfolded `SheetTopology` edge-slot adjacency (immune to overlapping flat-folded layers)."""
    from .renderer import _tri_rigid_sig

    n_tris = len(pre_state)
    outer_sheet_edges: Set[Tuple[int, int]] = set()
    active_edge_pol: Dict[Tuple[int, int], str] = {}
    anchor_tids: Set[int] = set()
    anchor_perim_edges: Set[Tuple[int, int]] = set()
    if n_tris == 0 or n_tris != len(post_state):
        return outer_sheet_edges, active_edge_pol, anchor_tids, anchor_perim_edges

    # Map each physical triangle edge slot (tri_id, k) -> adjacent tri_id via unfolded topology.
    # For distinct vertex slots u, v in {0, 1, 2}, k = (4 - u - v) % 3 satisfies {k, (k+1)%3} == {u, v}.
    edge_nb: Dict[Tuple[int, int], int] = {}
    for eid, (t1, t2) in enumerate(topo.edges):
        if t1 < n_tris and t2 < n_tris:
            u1, v1 = topo.edge_v_idx_t1[eid]
            u2, v2 = topo.edge_v_idx_t2[eid]
            edge_nb[(t1, (4 - u1 - v1) % 3)] = t2
            edge_nb[(t2, (4 - u2 - v2) % 3)] = t1

    sigs = [_tri_rigid_sig(a, b) for a, b in zip(pre_state, post_state)]
    for ta in range(n_tris):
        for k in range(3):
            tb = edge_nb.get((ta, k))
            if tb is None:
                outer_sheet_edges.add((ta, k))
            elif sigs[ta] != sigs[tb]:
                hi = ta if post_state[ta].z >= post_state[tb].z else tb
                pol = "M" if post_state[hi].nz == pre_state[hi].nz else "V"
                if folds_under:
                    pol = "V" if pol == "M" else "M"
                active_edge_pol[(ta, k)] = pol

    if include_anchor:
        anchor_tids = {
            ts0.tri_id
            for ts0 in pre_state
            if ts0.verts_2x == post_state[ts0.tri_id].verts_2x
            and ts0.nz == post_state[ts0.tri_id].nz
        }
        for ta in anchor_tids:
            for k in range(3):
                tb = edge_nb.get((ta, k))
                if tb is None or tb not in anchor_tids:
                    anchor_perim_edges.add((ta, k))

    return outer_sheet_edges, active_edge_pol, anchor_tids, anchor_perim_edges


def render_3d_step_diagram(
    unfolded_clean: Image.Image,
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    diagram_px: int,
    step_rgb: Tuple[int, int, int],
    step_tint: Tuple[int, int, int, int],
    opts: Optional[PrintOptions] = None,
    progress: Optional[float] = None,
    in_progress: bool = False,
    push_arrows_grid: Optional[Sequence[Tuple[Vec2, Vec2]]] = None,
    badge_label: Optional[str] = None,
    crease_style: str = "normal",
    collapse_landmarks: Optional[Sequence[Tuple[str, Vec2, Vec2]]] = None,
    show_anchor_highlight: bool = False,
) -> Image.Image:
    """Render a crisp 3D perspective illustration of a complex folding step."""
    # Slight internal supersampling for crisp edges & text
    render_px = max(diagram_px, min(520, int(round(diagram_px * 1.4))))
    is_collapse_early = crease_style == "in_progress_early"
    is_collapse_late = crease_style == "in_progress_late"
    is_collapse_panel = is_collapse_early or is_collapse_late
    t_eff = _DEFAULT_PROGRESS.get(step.fold_type, 0.50) if progress is None else max(0.0, min(1.0, float(progress)))

    scene = build_step_3d_scene(design, pre_state, post_state, step, progress=progress)
    scene_next: Optional[Step3DScene] = None
    if is_collapse_early and collapse_landmarks:
        scene_next = build_step_3d_scene(
            design,
            pre_state,
            post_state,
            step,
            progress=min(0.92, t_eff + 0.14),
        )

    if is_collapse_panel:
        # Keep top-of-sheet aligned with Panel A (never flipped 180° upside-down on BACK swivels)
        el = 48.0 if is_collapse_early else 44.0
        az = -22.0 if (step.fold_type == "swivel" and scene.folds_under) else -24.0
        scene = replace(scene, elevation_deg=el, azimuth_deg=az)

    cam = _fit_camera(scene, render_px, render_px)

    gw = design.grid_w
    gh = design.grid_h
    subgrid = max(1, design.subgrid)
    sim_w = gw * subgrid
    sim_h = gh * subgrid
    uv_scale_x = unfolded_clean.width / (2.0 * sim_w)
    uv_scale_y = unfolded_clean.height / (2.0 * sim_h)

    outer_sheet_edges: Set[Tuple[int, int]] = set()
    active_edge_pol: Dict[Tuple[int, int], str] = {}
    anchor_tids: Set[int] = set()
    anchor_perim_edges: Set[Tuple[int, int]] = set()
    tri_map_3d: Dict[int, ProjectedTri3D] = {t.tri_id: t for t in scene.tris}

    if is_collapse_panel and len(pre_state) == len(post_state) and pre_state:
        from .engine import get_topology

        topo_c = get_topology(sim_w, sim_h)
        outer_sheet_edges, active_edge_pol, anchor_tids, anchor_perim_edges = _classify_collapse_3d_edges(
            topo_c,
            pre_state,
            post_state,
            folds_under=scene.folds_under,
            include_anchor=is_collapse_early and show_anchor_highlight,
        )

    canvas = Image.new("RGBA", (render_px, render_px), (248, 250, 252, 255))
    draw = ImageDraw.Draw(canvas)

    # 1. Perspective tabletop reference W x H grid at Z = 0
    table_quad = [cam.project((0.0, 0.0, 0.0))[:2], cam.project((float(gw), 0.0, 0.0))[:2],
                  cam.project((float(gw), float(gh), 0.0))[:2], cam.project((0.0, float(gh), 0.0))[:2]]
    draw.polygon(table_quad, fill=(241, 245, 249, 255))
    for k in range(gw + 1):
        kf = float(k)
        a = cam.project((kf, 0.0, 0.0))[:2]
        b = cam.project((kf, float(gh), 0.0))[:2]
        is_border = k == 0 or k == gw
        gcol = (186, 198, 214, 255) if is_border else (218, 226, 236, 255)
        line_w = 2 if is_border else 1
        draw.line([a, b], fill=gcol, width=line_w)
    for k in range(gh + 1):
        kf = float(k)
        c = cam.project((0.0, kf, 0.0))[:2]
        d = cam.project((float(gw), kf, 0.0))[:2]
        is_border = k == 0 or k == gh
        gcol = (186, 198, 214, 255) if is_border else (218, 226, 236, 255)
        line_w = 2 if is_border else 1
        draw.line([c, d], fill=gcol, width=line_w)

    # 2. Soft cast drop shadow on tabletop Z = 0
    shadow_layer = Image.new("RGBA", (render_px, render_px), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)
    for tri in scene.tris:
        spts = [
            cam.project((p[0] + 0.16 * p[2], p[1] + 0.22 * p[2], 0.0))[:2]
            for p in tri.verts_3d
        ]
        sdraw.polygon(spts, fill=(15, 23, 42, 24 if is_collapse_panel else 28))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    # 3. Sort 3D triangles back-to-front via exact ray-plane depth + Tarjan SCC
    light_dir = _v_norm((-0.42, -0.48, 0.77))
    projected_tris = _sort_scene_tris(scene, cam)

    # 4. Rasterize each textured + shaded 3D triangle (plus subtle vertical fold-spine strips at t > 0.5)
    tint_r, tint_g, tint_b, _ = step_tint
    edge_draw = ImageDraw.Draw(canvas)
    lw = max(2, render_px // 115)
    inpass_lw = max(2, int(round((render_px / 145.0) * (1.0 if is_collapse_early else 0.7))))
    inpass_crease_alpha = 235 if is_collapse_early else 140
    tuck_under_lifted = (scene.lift_arrow_3d is not None) and (scene.motion_arc_3d is not None)
    arc_2d_tuck: Optional[List[Vec2]] = None
    arc_insert_idx = -1
    if tuck_under_lifted:
        assert scene.motion_arc_3d is not None
        arc_2d_tuck = [cam.project(p)[:2] for p in scene.motion_arc_3d]
        pad_a = float(lw + 2)
        ax0 = min(p[0] for p in arc_2d_tuck) - pad_a
        ax1 = max(p[0] for p in arc_2d_tuck) + pad_a
        ay0 = min(p[1] for p in arc_2d_tuck) - pad_a
        ay1 = max(p[1] for p in arc_2d_tuck) + pad_a
        first_lifted = -1
        for idx_p, it in enumerate(projected_tris):
            if not it.tri.is_lifted_pocket:
                continue
            if first_lifted < 0:
                first_lifted = idx_p
            s0, s1, s2 = it.screen_pts
            sx0 = min(s0[0], s1[0], s2[0])
            sx1 = max(s0[0], s1[0], s2[0])
            sy0 = min(s0[1], s1[1], s2[1])
            sy1 = max(s0[1], s1[1], s2[1])
            if sx1 >= ax0 and sx0 <= ax1 and sy1 >= ay0 and sy0 <= ay1:
                arc_insert_idx = idx_p
                break
        if arc_insert_idx < 0:
            arc_insert_idx = first_lifted if first_lifted >= 0 else len(projected_tris)

    if t_eff > 0.5 and step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"):
        from .engine import get_topology

        topo_r = get_topology(sim_w, sim_h)
        tri_map = {t.tri_id: t for t in scene.tris}
        spine_draw = ImageDraw.Draw(canvas)
        for tid_a, tri_a in tri_map.items():
            if not tri_a.is_moving:
                continue
            for tid_b, _ in topo_r.adj[tid_a]:
                tri_b = tri_map.get(tid_b)
                if tri_b is None or tri_b.is_moving:
                    continue
                shared_pts: List[Tuple[Vec3, Vec3]] = []
                for pa in tri_a.verts_3d:
                    for pb in tri_b.verts_3d:
                        if math.hypot(pa[0] - pb[0], pa[1] - pb[1]) < 1e-4 and abs(pa[2] - pb[2]) > 1e-4:
                            shared_pts.append((pa, pb))
                            break
                if len(shared_pts) >= 2:
                    pa0, pb0 = shared_pts[0]
                    pa1, pb1 = shared_pts[-1]
                    q_pts = [
                        cam.project(pa0)[:2],
                        cam.project(pa1)[:2],
                        cam.project(pb1)[:2],
                        cam.project(pb0)[:2],
                    ]
                    spine_draw.polygon(q_pts, fill=(216, 223, 232, 235))

    unfolded_rgb = unfolded_clean if unfolded_clean.mode == "RGB" else unfolded_clean.convert("RGB")
    if is_collapse_early:
        paper_wash = Image.new("RGB", unfolded_rgb.size, (250, 249, 246))
        unfolded_rgb = Image.blend(unfolded_rgb, paper_wash, 0.18)

    _MOVING_TINT_ALPHA = 38.0 / 255.0
    _LIFTED_WHITE_ALPHA = 22.0 / 255.0
    _ANCHOR_EMERALD_ALPHA = 0.22

    def _overlay_blend_params(overlay_mode: int) -> Tuple[float, Tuple[float, float, float]]:
        if overlay_mode == 1:
            alpha = _MOVING_TINT_ALPHA
            return 1.0 - alpha, (tint_r * alpha, tint_g * alpha, tint_b * alpha)
        if overlay_mode == 2:
            alpha = _LIFTED_WHITE_ALPHA
            ov_w = 255.0 * alpha
            return 1.0 - alpha, (ov_w, ov_w, ov_w)
        if overlay_mode == 3:
            alpha = _ANCHOR_EMERALD_ALPHA
            return 1.0 - alpha, (16.0 * alpha, 185.0 * alpha, 129.0 * alpha)
        return 1.0, (0.0, 0.0, 0.0)

    lut_cache: Dict[Tuple[int, int], List[int]] = {}

    def _get_rgb_lut(shade_val: float, overlay_mode: int) -> List[int]:
        s_bucket = 100 if abs(shade_val - 1.0) <= 0.03 else int(round(shade_val * 100))
        key = (s_bucket, overlay_mode)
        cached = lut_cache.get(key)
        if cached is not None:
            return cached
        s_eff = 1.0 if s_bucket == 100 else (s_bucket / 100.0)
        inv_a, ov = _overlay_blend_params(overlay_mode)
        lut: List[int] = []
        for ch in range(3):
            ov_c = ov[ch]
            for v in range(256):
                sv = min(255.0, v * s_eff)
                lut.append(min(255, max(0, int(round(sv * inv_a + ov_c)))))
        lut_cache[key] = lut
        return lut

    for idx_p, item in enumerate(projected_tris):
        if arc_2d_tuck is not None and idx_p == arc_insert_idx:
            _draw_curved_3d_arrow(edge_draw, arc_2d_tuck, (*step_rgb, 250), max(3, lw + 1))

        tri = item.tri
        s0, s1, s2 = item.screen_pts
        centroid = item.centroid
        p0, p1, p2 = tri.verts_3d
        # Screen-space degenerate check
        area2 = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s2[0] - s0[0]) * (s1[1] - s0[1])
        if abs(area2) < 0.35:
            continue

        # 3D surface normal & front/back side visibility
        e1 = _v_sub(p1, p0)
        e2 = _v_sub(p2, p0)
        normal = _v_norm(_v_cross(e1, e2))
        view_vec = _v_norm(_v_sub(cam.pos, centroid))
        ndotv = _v_dot(normal, view_vec)

        side_a_along_normal = (tri.pre_winding_z * tri.pre_nz) > 0.0
        side_a_visible = (ndotv > 0.0) if side_a_along_normal else (ndotv < 0.0)

        orient_normal = normal if ndotv >= 0.0 else (-normal[0], -normal[1], -normal[2])
        diffuse = max(0.0, _v_dot(orient_normal, light_dir))
        if is_collapse_early:
            shade = 0.58 + 0.44 * diffuse
        elif is_collapse_late:
            shade = 0.68 + 0.34 * diffuse
        else:
            shade = 0.72 + 0.30 * diffuse

        xs_2d = (s0[0], s1[0], s2[0])
        ys_2d = (s0[1], s1[1], s2[1])
        bx0 = max(0, int(math.floor(min(xs_2d))))
        by0 = max(0, int(math.floor(min(ys_2d))))
        bx1 = min(render_px - 1, int(math.ceil(max(xs_2d))))
        by1 = min(render_px - 1, int(math.ceil(max(ys_2d))))
        bw = bx1 - bx0 + 1
        bh = by1 - by0 + 1
        if bw <= 0 or bh <= 0:
            continue

        if is_collapse_panel:
            overlay_mode = 3 if (is_collapse_early and tri.tri_id in anchor_tids) else 0
        else:
            overlay_mode = (
                1
                if tri.is_moving
                else (2 if (tri.is_lifted_pocket and step.fold_type in ("weave_tuck", "pocket_tuck")) else 0)
            )
        spts = (s0[:2], s1[:2], s2[:2])

        if side_a_visible:
            local_pts = [(s0[0] - bx0, s0[1] - by0), (s1[0] - bx0, s1[1] - by0), (s2[0] - bx0, s2[1] - by0)]
            u_pts = tuple((ux * uv_scale_x, uy * uv_scale_y) for ux, uy in tri.uv_2x)
            try:
                aff = solve_2d_affine(
                    (local_pts[0], local_pts[1], local_pts[2]),
                    (u_pts[0], u_pts[1], u_pts[2]),
                )
            except ValueError:
                continue
            mask = Image.new("L", (bw, bh), 0)
            ImageDraw.Draw(mask).polygon(local_pts, fill=255)
            patch = unfolded_rgb.transform(
                (bw, bh),
                Image.Transform.AFFINE,
                tuple(round(v, 6) for v in aff),
                resample=Image.Resampling.BILINEAR,
            )
            if abs(shade - 1.0) > 0.03 or overlay_mode != 0:
                patch = patch.point(_get_rgb_lut(shade, overlay_mode))
            canvas.paste(patch, (bx0, by0), mask)
        else:
            if is_collapse_panel:
                r_base = min(255.0, 246.0 * shade)
                g_base = min(255.0, 242.0 * shade)
                b_base = min(255.0, 234.0 * shade)
            else:
                r_base = min(255.0, 242.0 * shade)
                g_base = min(255.0, 246.0 * shade)
                b_base = min(255.0, 251.0 * shade)
            inv_a, ov = _overlay_blend_params(overlay_mode)
            r = min(255, max(0, int(round(r_base * inv_a + ov[0]))))
            g = min(255, max(0, int(round(g_base * inv_a + ov[1]))))
            b = min(255, max(0, int(round(b_base * inv_a + ov[2]))))
            edge_draw.polygon(spts, fill=(r, g, b, 255))

        if is_collapse_panel:
            for k in range(3):
                p_a, p_b = spts[k], spts[(k + 1) % 3]
                is_outer = (tri.tri_id, k) in outer_sheet_edges
                pol = active_edge_pol.get((tri.tri_id, k))
                if is_outer:
                    edge_draw.line([p_a, p_b], fill=(30, 41, 59, 230), width=max(2, inpass_lw))
                elif tri.border_edges[k]:
                    edge_draw.line([p_a, p_b], fill=(71, 85, 105, 95), width=1)
                if pol is not None:
                    edge_draw.line(
                        [p_a, p_b],
                        fill=(71, 85, 105, 90 if is_collapse_early else 60),
                        width=1,
                    )
                    seg_col = (
                        (29, 78, 216, inpass_crease_alpha)
                        if pol == "V"
                        else (190, 18, 60, inpass_crease_alpha)
                    )
                    _draw_phase_dashed_3d_line(
                        edge_draw,
                        p_a,
                        p_b,
                        seg_col,
                        max(2, inpass_lw) if is_collapse_early else max(1, inpass_lw),
                        valley=(pol == "V"),
                    )
                elif is_collapse_early and (tri.tri_id, k) in anchor_perim_edges:
                    edge_draw.line([p_a, p_b], fill=(5, 150, 105, 225), width=max(2, inpass_lw))
        else:
            for k in range(3):
                if tri.border_edges[k]:
                    ecol = (51, 65, 85, 165) if (tri.is_moving or tri.pocket_side != 0) else (71, 85, 105, 115)
                    edge_draw.line([spts[k], spts[(k + 1) % 3]], fill=ecol, width=1)

    if arc_2d_tuck is not None and arc_insert_idx >= len(projected_tris):
        _draw_curved_3d_arrow(edge_draw, arc_2d_tuck, (*step_rgb, 250), max(3, lw + 1))

    # 5. Overlay 3D crease lines along active hinges (skipped on collapse panels where creases are drawn depth-occluded in-pass)
    odraw = ImageDraw.Draw(canvas)
    if not is_collapse_panel:
        is_mv_colored = step.fold_type in (
            "cp_collapse",
            "weave_tuck",
            "miter_squash",
            "twist",
            "waterbomb",
            "squash",
            "swivel",
        )
        if in_progress:
            crease_lw = max(1, int(round(lw * 0.55)))
            crease_alpha = 185
        else:
            crease_lw = lw
            crease_alpha = 240
        for p0_3d, p1_3d, pol in scene.creases_3d:
            q0 = cam.project(p0_3d)[:2]
            q1 = cam.project(p1_3d)[:2]
            seg_col = (
                (29, 78, 216, crease_alpha) if pol == "V" else (190, 18, 60, crease_alpha)
            ) if is_mv_colored else (*step_rgb, crease_alpha)
            _draw_3d_dashed_line(odraw, q0, q1, seg_col, crease_lw, valley=(pol == "V"))

    # 6. Overlay 3D curved motion/tuck arrow or 3D landmark continuity badges
    suppress_arrows = is_collapse_panel
    if (not suppress_arrows) and scene.motion_arc_3d and not tuck_under_lifted:
        arc_2d = [cam.project(p)[:2] for p in scene.motion_arc_3d]
        aw = max(3, lw + 1)
        _draw_curved_3d_arrow(odraw, arc_2d, (*step_rgb, 250), aw)
    elif (not suppress_arrows) and in_progress and push_arrows_grid:
        from .renderer import _draw_hollow_push_arrow

        max_scene_z = max((v[2] for tri in scene.tris for v in tri.verts_3d), default=0.35)
        for p0_g, p1_g in push_arrows_grid:
            x0_raw = (float(gw) - p0_g[0]) if scene.folds_under else p0_g[0]
            x1_raw = (float(gw) - p1_g[0]) if scene.folds_under else p1_g[0]
            y0_raw, y1_raw = p0_g[1], p1_g[1]
            # Shift forward slightly so the 3D arrow sits over the mid-collapse flap rather than empty tabletop
            dx_a = x1_raw - x0_raw
            dy_a = y1_raw - y0_raw
            x0_a = x0_raw + 0.35 * dx_a
            y0_a = y0_raw + 0.35 * dy_a
            x1_a = x1_raw + 0.20 * dx_a
            y1_a = y1_raw + 0.20 * dy_a
            mx_a, my_a = 0.5 * (x0_a + x1_a), 0.5 * (y0_a + y1_a)
            local_z = 0.0
            for tri in scene.tris:
                for vx, vy, vz in tri.verts_3d:
                    if (vx - mx_a) * (vx - mx_a) + (vy - my_a) * (vy - my_a) <= 2.25:
                        if vz > local_z:
                            local_z = vz
            z_arr = (local_z if local_z > 1e-4 else max_scene_z * 0.75) + 0.16
            q0 = cam.project((x0_a, y0_a, z_arr))[:2]
            q1 = cam.project((x1_a, y1_a, z_arr))[:2]
            _draw_hollow_push_arrow(odraw, q0, q1, max(2, lw))

    if (not suppress_arrows) and scene.lift_arrow_3d:
        la0 = cam.project(scene.lift_arrow_3d[0])[:2]
        la1 = cam.project(scene.lift_arrow_3d[1])[:2]
        mid = (0.5 * (la0[0] + la1[0]), 0.5 * (la0[1] + la1[1]))
        _draw_curved_3d_arrow(odraw, [la0, mid, la1], (15, 118, 110, 240), max(2, lw))

    avoid_pts_3d: List[Vec2] = []
    if is_collapse_early and collapse_landmarks and scene_next is not None:
        tri_map_next = {t.tri_id: t for t in scene_next.tris}
        lm_font = _load_font(max(11, render_px // 28), bold=True)
        rad = max(10, render_px // 38)
        for label, src_pt, _dst_pt in collapse_landmarks:
            bary = _find_tri_bary_for_grid_pt(pre_state, src_pt, subgrid=subgrid)
            if bary is None:
                continue
            tid_b, w_b = bary
            p_cur = _eval_tri_3d(tri_map_3d, tid_b, w_b)
            p_nxt = _eval_tri_3d(tri_map_next, tid_b, w_b)
            if p_cur is None or p_nxt is None:
                continue
            q_cur = cam.project(p_cur)[:2]
            q_nxt = cam.project(p_nxt)[:2]
            dx_l, dy_l = q_nxt[0] - q_cur[0], q_nxt[1] - q_cur[1]
            dist_l = math.hypot(dx_l, dy_l)
            if dist_l >= 9.0:
                scale_a = min(1.0, (render_px * 0.14) / dist_l)
                end_pt = (q_cur[0] + dx_l * scale_a, q_cur[1] + dy_l * scale_a)
                mx_l, my_l = 0.5 * (q_cur[0] + end_pt[0]), 0.5 * (q_cur[1] + end_pt[1])
                nx_l, ny_l = -dy_l / dist_l, dx_l / dist_l
                bend = min(9.0, dist_l * scale_a * 0.16)
                ctrl = (mx_l + nx_l * bend, my_l + ny_l * bend)
                arc_pts: List[Vec2] = []
                for step_i in range(9):
                    u = step_i / 8.0
                    ax_p = (1.0 - u) ** 2 * q_cur[0] + 2.0 * (1.0 - u) * u * ctrl[0] + u * u * end_pt[0]
                    ay_p = (1.0 - u) ** 2 * q_cur[1] + 2.0 * (1.0 - u) * u * ctrl[1] + u * u * end_pt[1]
                    arc_pts.append((ax_p, ay_p))
                _draw_smooth_3d_landmark_arrow(
                    odraw,
                    arc_pts,
                    (15, 23, 42, 235),
                    max(2, render_px // 160),
                )
                avoid_pts_3d.append(end_pt)
            cx_l = max(rad + 4.0, min(render_px - rad - 4.0, q_cur[0]))
            cy_l = max(rad + 4.0, min(render_px - rad - 4.0, q_cur[1]))
            avoid_pts_3d.append((cx_l, cy_l))
            odraw.ellipse(
                [(cx_l - rad - 1.5, cy_l - rad - 1.5), (cx_l + rad + 1.5, cy_l + rad + 1.5)],
                fill=(255, 255, 255, 245),
            )
            odraw.ellipse(
                [(cx_l - rad, cy_l - rad), (cx_l + rad, cy_l + rad)],
                fill=(15, 23, 42, 245),
            )
            tb_l = odraw.textbbox((0, 0), label, font=lm_font)
            tw_l, th_l = tb_l[2] - tb_l[0], tb_l[3] - tb_l[1]
            odraw.text(
                (cx_l - tw_l / 2.0 - tb_l[0], cy_l - th_l / 2.0 - tb_l[1]),
                label,
                fill=(255, 255, 255, 255),
                font=lm_font,
            )

    if is_collapse_early and anchor_tids:
        anchor_pts_3d = [p for tid in anchor_tids if tid in tri_map_3d for p in tri_map_3d[tid].verts_3d]
        stat_area_vis = len(anchor_tids) / (4.0 * subgrid * subgrid)
        if anchor_pts_3d and stat_area_vis >= 1.5:
            ax_c = sum(p[0] for p in anchor_pts_3d) / len(anchor_pts_3d)
            ay_c = sum(p[1] for p in anchor_pts_3d) / len(anchor_pts_3d)
            az_c = sum(p[2] for p in anchor_pts_3d) / len(anchor_pts_3d)
            qa = cam.project((ax_c, ay_c, az_c))[:2]
            hf_font = _load_font(max(9, render_px // 42), bold=True)
            hf_txt = "HOLD FLAT"
            tb_h = odraw.textbbox((0, 0), hf_txt, font=hf_font)
            tw_h, th_h = tb_h[2] - tb_h[0], tb_h[3] - tb_h[1]
            pad_hx, pad_hy = 6, 3
            pw_h, ph_h = tw_h + 2 * pad_hx, th_h + 2 * pad_hy
            min_cx_h = pw_h / 2.0 + 6.0
            max_cx_h = render_px - pw_h / 2.0 - 6.0
            min_cy_h = max(36.0 + ph_h / 2.0, ph_h / 2.0 + 6.0)
            max_cy_h = render_px - ph_h / 2.0 - 6.0
            base_cx = max(min_cx_h, min(max_cx_h, qa[0]))
            base_cy = max(min_cy_h, min(max_cy_h, qa[1]))
            best_cx, best_cy = base_cx, base_cy
            if avoid_pts_3d:
                lm_r = max(10.0, render_px / 38.0) + 6.0
                best_score: Optional[Tuple[int, float, float]] = None
                for oy in (0.0, 18.0, -18.0, 34.0, -34.0):
                    for ox in (0.0, 22.0, -22.0, 42.0, -42.0):
                        cx_c = max(min_cx_h, min(max_cx_h, base_cx + ox))
                        cy_c = max(min_cy_h, min(max_cy_h, base_cy + oy))
                        overlaps = 0
                        min_clear = 1e9
                        for avx, avy in avoid_pts_3d:
                            dx_c = abs(cx_c - avx) - (pw_h / 2.0 + lm_r)
                            dy_c = abs(cy_c - avy) - (ph_h / 2.0 + lm_r)
                            clear = max(dx_c, dy_c)
                            if clear < 0.0:
                                overlaps += 1
                            if clear < min_clear:
                                min_clear = clear
                        dist0 = math.hypot(cx_c - base_cx, cy_c - base_cy)
                        score = (overlaps, -min(0.0, min_clear), dist0)
                        if best_score is None or score < best_score:
                            best_score = score
                            best_cx, best_cy = cx_c, cy_c
            hx0 = best_cx - pw_h / 2.0
            hy0 = best_cy - ph_h / 2.0
            odraw.rounded_rectangle(
                [(hx0, hy0), (hx0 + pw_h, hy0 + ph_h)],
                radius=5,
                fill=(236, 253, 245, 235),
                outline=(5, 150, 105, 245),
                width=2,
            )
            odraw.text(
                (hx0 + pad_hx - tb_h[0], hy0 + pad_hy - tb_h[1]),
                hf_txt,
                fill=(6, 95, 70, 255),
                font=hf_font,
            )

    # 7. Crisp "3D VIEW" / "IN PROGRESS" corner pill badge + frame border
    badge_font = _load_font(max(10, render_px // 30), bold=True)
    if badge_label:
        badge_txt = f"{badge_label} • BACK" if scene.folds_under else badge_label
        badge_bg = (3, 105, 161, 215) if in_progress else (15, 23, 42, 205)
    elif in_progress:
        badge_txt = "IN PROGRESS • BACK" if scene.folds_under else "IN PROGRESS"
        badge_bg = (3, 105, 161, 215)
    else:
        badge_txt = "3D UNDERSIDE" if scene.folds_under else "3D VIEW"
        badge_bg = (15, 23, 42, 205)
    tb = odraw.textbbox((0, 0), badge_txt, font=badge_font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad_x, pad_y = max(6, render_px // 65), max(3, render_px // 110)
    bx, by = max(8, render_px // 42), max(8, render_px // 42)
    odraw.rounded_rectangle(
        [(bx, by), (bx + tw + 2 * pad_x, by + th + 2 * pad_y)],
        radius=max(4, render_px // 80),
        fill=badge_bg,
    )
    odraw.text((bx + pad_x, by + pad_y - tb[1]), badge_txt, fill=(255, 255, 255, 248), font=badge_font)

    odraw.rectangle([(0, 0), (render_px - 1, render_px - 1)], outline=(148, 163, 184, 255), width=2)
    return canvas.convert("RGB").resize((diagram_px, diagram_px), Image.Resampling.LANCZOS)
