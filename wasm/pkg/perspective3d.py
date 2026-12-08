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

from collections import defaultdict
from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Sequence, Set, Tuple

from PIL import Image, ImageDraw, ImageEnhance

from .engine import FoldStep, PuzzleDesign, TriangleState
from .renderer import PrintOptions, _load_font, solve_2d_affine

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
    "inside_reverse": 0.42,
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
    if step is None:
        return False
    return step.fold_type in COMPLEX_3D_FOLD_TYPES


Vec3 = Tuple[float, float, float]
Vec2 = Tuple[float, float]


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
    """A single 3D-positioned paper triangle for perspective rendering."""

    tri_id: int
    verts_3d: Tuple[Vec3, Vec3, Vec3]
    uv_2x: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]
    pre_nz: int
    pre_winding_z: float
    is_moving: bool
    is_lifted_pocket: bool
    z_sort_layer: float
    border_edges: Tuple[bool, bool, bool]  # Which of edges (0-1, 1-2, 2-0) are structural/outer edges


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


def _hinge_line_grid(step: FoldStep, n: int, subgrid: int) -> Optional[Tuple[Vec2, Vec2]]:
    """Return primary hinge line endpoints `(p0, p1)` in visual grid units `[0..N]`."""
    if step.kind in ("H", "V", "D1", "D2"):
        (x0, y0), (x1, y1) = step.crease_endpoints_grid(n, subgrid)
        if math.hypot(x1 - x0, y1 - y0) > 1e-4:
            return ((float(x0), float(y0)), (float(x1), float(y1)))
    if step.crease_segments:
        # Pick longest segment matching primary polarity (or overall longest)
        best = max(
            step.crease_segments,
            key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]),
        )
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

    n = design.grid_size
    subgrid = max(1, design.subgrid)
    scale2x = 2.0 * subgrid
    t = _DEFAULT_PROGRESS.get(step.fold_type, 0.50) if progress is None else max(0.0, min(1.0, float(progress)))
    s = 0.5 * (1.0 - math.cos(math.pi * t))
    sin_t = math.sin(math.pi * t)

    moving_set = set(step.moved_tri_ids)
    hinge_raw = _hinge_line_grid(step, n, subgrid)
    is_hinged_fold = (
        hinge_raw is not None
        and step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap")
    )
    folds_under = is_hinged_fold and (not step.valley) and step.fold_type != "inside_reverse"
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
        return (float(n) - g) if underside_view else g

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
            hinge = ((float(n) - hinge_raw[0][0], hinge_raw[0][1]), (float(n) - hinge_raw[1][0], hinge_raw[1][1]))
        else:
            hinge = hinge_raw

    # Classify stationary triangles sitting ABOVE vs BELOW the moving flap in the active view!
    post_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in post_state:
        post_by_pos[ts.pos_4x].append(ts)

    above_direct: Set[int] = set()
    for tid in moving_set:
        mts = post_state[tid]
        m_zp = _z_post(mts)
        for other in post_by_pos[mts.pos_4x]:
            if other.tri_id not in moving_set and _z_post(other) > m_zp:
                above_direct.add(other.tri_id)

    # Identify stationary triangles physically edge-connected to `moving_set` along the hinge
    topo = get_topology(n * subgrid)
    hinge_attached_pre_z: Set[int] = set()
    for tid in moving_set:
        for nb, _ in topo.adj[tid]:
            if nb not in moving_set:
                hinge_attached_pre_z.add(_z_pre(pre_state[nb]))

    # Expand `above_direct` to connected co-layer triangles of the SAME receiving pocket flap
    # (only excluding the bottom-most base layer resting on the tabletop!).
    base_z_floor = min((_z_pre(ts) for ts in pre_state), default=0)
    lifted_pocket_set: Set[int] = set()
    if above_direct and step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse"):
        seed_tris = [t for t in above_direct if _z_pre(pre_state[t]) > base_z_floor]
        if not seed_tris:
            seed_tris = list(above_direct)
        stack = list(seed_tris)
        lifted_pocket_set.update(seed_tris)
        while stack:
            cur = stack.pop()
            cur_zp = _z_pre(pre_state[cur])
            cur_zq = _z_post(post_state[cur])
            for nb, _ in topo.adj[cur]:
                if nb in moving_set or nb in lifted_pocket_set:
                    continue
                if _z_pre(pre_state[nb]) == cur_zp and _z_post(post_state[nb]) == cur_zq:
                    lifted_pocket_set.add(nb)
                    stack.append(nb)

    edge_flags = _compute_structural_edges(pre_state, moving_set, subgrid)

    # Keep stacked paper sheets tight & realistic; only the lifted pocket flap opens dramatically!
    layer_step = 0.038 if is_hinged_fold else (0.032 + (0.14 * sin_t) / max(1.0, min(max_z_all, 4.0)))
    base_hover = 0.05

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
        pre_cx = pre_cy = post_cx = post_cy = n * 0.5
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
            span_x = max(anchor_xs) - min(anchor_xs)
            span_y = max(anchor_ys) - min(anchor_ys)
            if span_y <= span_x * 0.35:
                # Horizontal anchor crease (pick most frequent y value)
                best_y = max(set(anchor_ys), key=anchor_ys.count)
                lifted_anchor_edge = ("H", best_y)
            elif span_x <= span_y * 0.35:
                best_x = max(set(anchor_xs), key=anchor_xs.count)
                lifted_anchor_edge = ("V", best_x)
            else:
                # Diagonal (45°) anchor crease, e.g. a corner flap folded behind along x + y = c.
                # Shared hinge vertices form a sawtooth around the crease, so take the most common
                # x - y (or x + y) value as the crease line.
                best: Optional[Tuple[int, float, int]] = None  # (count, c, sign)
                for sgn in (1, -1):
                    keys = [round(qx + sgn * qy, 3) for qx, qy in zip(anchor_xs, anchor_ys)]
                    c_mode = max(set(keys), key=keys.count)
                    if best is None or keys.count(c_mode) > best[0]:
                        best = (keys.count(c_mode), c_mode, sgn)
                if best is not None and best[0] >= 3:
                    _, c_val, sgn = best
                    # Points on x + sgn*y = c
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
    local_lift_radius = 1.6

    # Paper cannot pass through paper: every stationary layer stacked ABOVE a lifted layer rides
    # up with it (same lift field + its own stacking offset), so lifted sheets never poke through.
    if lifted_pocket_set:
        pre_by_pos: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
        for ts in pre_state:
            pre_by_pos[ts.pos_4x].append(ts)
        for tid in list(lifted_pocket_set):
            tz = _z_pre(pre_state[tid])
            for other in pre_by_pos[pre_state[tid].pos_4x]:
                if other.tri_id not in moving_set and _z_pre(other) > tz:
                    lifted_pocket_set.add(other.tri_id)

    if not lifted_pocket_set:
        peel_amp = 0.0
    elif step.fold_type == "inside_reverse":
        peel_amp = 0.55 * sin_t
    else:
        peel_amp = (1.15 if step.fold_type == "weave_tuck" else 0.95) * sin_t

    max_reach = 0.0
    if is_hinged_fold and hinge is not None and moving_set:
        ha, hb = hinge
        for tid in moving_set:
            for vx, vy in pre_state[tid].verts_2x:
                _, _, sd, _, _ = _project_point_to_line(_gx(vx), _gy(vy), ha, hb)
                if abs(sd) > max_reach:
                    max_reach = abs(sd)
    arch_z_scale = 0.65 if max_reach > 1.8 else 0.78

    # Exact hinge Z for each active pre_z layer
    def _layer_z(active_pre_z: float) -> float:
        return base_hover + active_pre_z * layer_step

    def _rest_z(zp_val: int, zq_val: int) -> float:
        # Resting layer height eases from the pre-fold stack slot to the post-fold one, so the
        # flap lands exactly in its final layer order (and layers it slides under rise by the
        # paper thickness) instead of keeping its starting height.
        return _layer_z((1.0 - s) * zp_val + s * zq_val)

    # Detect "inner pocket" moving triangles (e.g., TL in Pinwheel Step 4): moving triangles at the
    # same z-layer as `lifted_pocket_set` that are physically edge-connected to `lifted_pocket_set`.
    # When `lifted_pocket_set` (TC) lifts upward while the main moving flap (CL) folds, this corner
    # (TL) opens into a real 3D inner pocket joining TC's lifted mouth to CL's edge!
    inner_pocket_mov: Set[int] = set()
    if lifted_pocket_set and lifted_anchor_edge is not None and hinge is not None:
        lifted_pre_zs = {_z_pre(pre_state[t]) for t in lifted_pocket_set}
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

    # Helper functions for exact 3D positions of moving flap and lifted pocket flap
    def _eval_moving_pt(px: float, py: float, zp_val: int, zq_val: int) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        z_hinge = _rest_z(zp_val, zq_val)
        theta = math.pi * t
        cos_th = math.cos(theta)
        sin_th = math.sin(theta)
        layer_n_off_base = (zp_val - max_z_all * 0.5) * 0.012 * sin_th
        fx, fy, sdist, nx, ny = _project_point_to_line(px, py, ha, hb)
        sign_d = 1.0 if sdist >= 0.0 else -1.0
        dist_w = min(1.0, abs(sdist) * 2.0)
        loff = layer_n_off_base * dist_w
        x3 = fx + (sdist * cos_th) * nx + loff * (-sign_d * sin_th) * nx
        y3 = fy + (sdist * cos_th) * ny + loff * (-sign_d * sin_th) * ny
        z3 = max(0.03, z_hinge + abs(sdist) * sin_th * arch_z_scale + loff * cos_th)
        return (x3, y3, z3)

    def _eval_lifted_pt(px: float, py: float, zp_val: int, zq_val: int) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        z3 = _rest_z(zp_val, zq_val)
        if peel_amp > 0.0:
            if lifted_anchor_edge is not None:
                akind, aval = lifted_anchor_edge
                d_anchor = abs(py - aval) if akind == "H" else abs(px - aval)
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                mouth_bias = max(0.35, 1.0 - 0.55 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * min(1.2, d_anchor / 1.4) * mouth_bias
            elif lifted_anchor_line is not None:
                d_anchor = abs(_project_point_to_line(px, py, lifted_anchor_line[0], lifted_anchor_line[1])[2])
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                mouth_bias = max(0.35, 1.0 - 0.55 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * min(1.2, d_anchor / 1.4) * mouth_bias
            elif local_lift_pts:
                d_min = min(math.hypot(px - lx, py - ly) for lx, ly in local_lift_pts)
                u = max(0.0, 1.0 - d_min / local_lift_radius)
                z3 += peel_amp * u * u * (3.0 - 2.0 * u)
            else:
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                mouth_factor = max(0.18, 1.0 - 0.72 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * mouth_factor
        return (px, py, z3)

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

    tris_3d: List[Tri3D] = []
    lift_pts: List[Vec3] = []
    pre_v_to_3d: Dict[Tuple[int, int], Vec3] = {}
    mov_3d_pts: List[Vec3] = []
    tuck_zone_pts: List[Vec3] = []

    for ts_pre in pre_state:
        tid = ts_pre.tri_id
        ts_post = post_state[tid]
        is_mov = tid in moving_set
        is_inner_pocket = tid in inner_pocket_mov
        is_lifted = (tid in lifted_pocket_set) or is_inner_pocket

        v_pre_g = [(_gx(vx), _gy(vy)) for vx, vy in ts_pre.verts_2x]
        v_post_g = [(_gx(vx), _gy(vy)) for vx, vy in ts_post.verts_2x]

        e1x, e1y = v_pre_g[1][0] - v_pre_g[0][0], v_pre_g[1][1] - v_pre_g[0][1]
        e2x, e2y = v_pre_g[2][0] - v_pre_g[0][0], v_pre_g[2][1] - v_pre_g[0][1]
        pre_winding_z = e1x * e2y - e1y * e2x

        zp = h_pre[tid]
        zq = h_post[tid]

        verts_3d_list: List[Vec3] = []
        if is_hinged_fold and hinge is not None:
            ha, hb = hinge
            if is_inner_pocket and pocket_corner_2d is not None and lifted_anchor_edge is not None:
                # Watertight 3D inner pocket opening: spans cleanly between the lifted TC edge
                # (along `hinge`) and the folding CL edge (along `lifted_anchor_edge`)!
                akind, aval = lifted_anchor_edge
                pc = (pocket_corner_2d[0], pocket_corner_2d[1], _rest_z(zp, zq))
                for px, py in v_pre_g:
                    # Point projected onto `hinge` -> follows lifted TC mouth
                    hx, hy, _, _, _ = _project_point_to_line(px, py, ha, hb)
                    p_lift = _eval_lifted_pt(hx, hy, zp, zq)
                    # Point projected onto `lifted_anchor_edge` -> follows folding CL edge
                    ax, ay = (px, aval) if akind == "H" else (aval, py)
                    p_mov = _eval_moving_pt(ax, ay, zp, zq)
                    verts_3d_list.append((
                        p_mov[0] + p_lift[0] - pc[0],
                        p_mov[1] + p_lift[1] - pc[1],
                        max(0.03, p_mov[2] + p_lift[2] - pc[2]),
                    ))
                z_sort = float(zp) + 2.6
            elif is_mov:
                for px, py in v_pre_g:
                    verts_3d_list.append(_eval_moving_pt(px, py, zp, zq))
                z_sort = float(zp) + 0.5
                mov_3d_pts.extend(verts_3d_list)
            else:
                z_base = _rest_z(zp, zq)
                for px, py in v_pre_g:
                    if is_lifted and peel_amp > 0.0:
                        verts_3d_list.append(_eval_lifted_pt(px, py, zp, zq))
                    else:
                        verts_3d_list.append((px, py, z_base))
                z_sort = float(zp) + (2.5 if is_lifted and peel_amp > 0.0 else 0.0)
                if is_lifted and peel_amp > 0.0:
                    cx3 = sum(p[0] for p in verts_3d_list) / 3.0
                    cy3 = sum(p[1] for p in verts_3d_list) / 3.0
                    cz3 = sum(p[2] for p in verts_3d_list) / 3.0
                    lift_pts.append((cx3, cy3, cz3))
                    if tid in above_direct:
                        tuck_zone_pts.append((cx3, cy3, z_base + 0.25))
        else:
            # Multi-crease watertight kinematic interpolation (miter_squash, squash, twist, waterbomb, sink, cp_collapse)
            z_eff = (1.0 - s) * zp + s * zq
            z_base = base_hover + z_eff * layer_step
            arch_dir = -1.0 if (step.fold_type == "sink") else 1.0
            for k in range(3):
                px0, py0 = v_pre_g[k]
                px1, py1 = v_post_g[k]
                x3 = (1.0 - s) * px0 + s * px1
                y3 = (1.0 - s) * py0 + s * py1
                disp = math.hypot(px1 - px0, py1 - py0)
                ridge_h = arch_dir * 0.36 * disp * sin_t
                if step.fold_type == "twist" and disp > 0.05:
                    ridge_h += 0.14 * sin_t
                if disp > 0.15 and max_z_all > 1:
                    ux_d, uy_d = (px1 - px0) / disp, (py1 - py0) / disp
                    off = (zp - max_z_all * 0.5) * 0.016 * sin_t
                    x3 += ux_d * off
                    y3 += uy_d * off
                z3 = max(0.03, z_base + ridge_h)
                verts_3d_list.append((x3, y3, z3))
            z_sort = z_eff
            if is_mov:
                mov_3d_pts.extend(verts_3d_list)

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
                z_sort_layer=z_sort,
                border_edges=edge_flags[tid],
            )
        )

    # Helper: map a 2D crease endpoint onto the actual 3D folded paper surface
    def _map_crease_pt(gx: float, gy: float) -> Optional[Vec3]:
        vk = (int(round(gx * 4)), int(round(gy * 4)))
        if vk in pre_v_to_3d:
            p = pre_v_to_3d[vk]
            return (p[0], p[1], p[2] + 0.03)
        best_p: Optional[Vec3] = None
        best_d2 = 0.35 * 0.35
        for (kx, ky), p3 in pre_v_to_3d.items():
            d2 = (kx * 0.25 - gx) ** 2 + (ky * 0.25 - gy) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best_p = p3
        if best_p is not None:
            return (best_p[0], best_p[1], best_p[2] + 0.03)
        return None

    # Build 3D crease segments clipped/mapped cleanly onto the 3D paper surface
    creases_3d: List[Tuple[Vec3, Vec3, str]] = []
    if is_hinged_fold and hinge is not None:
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
                ax, bx = float(n) - ax, float(n) - bx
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
        cx_tw = sum(p[0] for p in mov_3d_pts) / len(mov_3d_pts) if mov_3d_pts else n * 0.5
        cy_tw = sum(p[1] for p in mov_3d_pts) / len(mov_3d_pts) if mov_3d_pts else n * 0.5
        max_z_tw = max((p[2] for p in mov_3d_pts), default=0.5)
        rad_tw = max(0.55, n * 0.12)
        arc_pts = []
        for k in range(19):
            ang = math.radians(-140.0 + 135.0 * (k / 18.0))
            arc_pts.append((cx_tw + rad_tw * math.cos(ang), cy_tw + rad_tw * math.sin(ang), max_z_tw + 0.35))
        motion_arc_3d = arc_pts
    elif moving_set and math.hypot(mdx, mdy) > 0.18:
        # Aim specifically at the open pocket under `lifted_pocket_set` when present!
        if tuck_zone_pts:
            tx = sum(p[0] for p in tuck_zone_pts) / len(tuck_zone_pts)
            ty = sum(p[1] for p in tuck_zone_pts) / len(tuck_zone_pts)
            tz = sum(p[2] for p in tuck_zone_pts) / len(tuck_zone_pts)
            # Start on the corresponding corner of the moving flap (same Y band as tuck zone!)
            near_mov = [p for p in mov_3d_pts if abs(p[1] - ty) < 1.2]
            src_pool = near_mov if near_mov else mov_3d_pts
            sx0 = sum(p[0] for p in src_pool) / len(src_pool)
            sy0 = sum(p[1] for p in src_pool) / len(src_pool)
            sz0 = sum(p[2] for p in src_pool) / len(src_pool) + 0.12
        else:
            tx, ty = post_cx, post_cy
            avg_m_post_z = sum(_z_post(post_state[tid]) for tid in moving_set) / len(moving_set)
            tz = base_hover + avg_m_post_z * layer_step + 0.20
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
        grid_size=n,
        subgrid=subgrid,
        folds_under=underside_view,
    )


def _fit_camera(scene: Step3DScene, width: int, height: int) -> Camera3D:
    """Fit perspective camera tightly around the occupied 3D paper mesh (with subtle tabletop context)."""
    n = float(scene.grid_size)
    mesh_pts: List[Vec3] = []
    for tri in scene.tris:
        mesh_pts.extend(tri.verts_3d)
    if scene.motion_arc_3d:
        mesh_pts.extend(scene.motion_arc_3d)
    if scene.lift_arrow_3d:
        mesh_pts.extend(scene.lift_arrow_3d)

    if not mesh_pts:
        mesh_pts = [(0.0, 0.0, 0.0), (n, n, 0.0)]

    # Pad occupied footprint slightly on Z=0 so the tabletop grid provides spatial grounding
    mx0 = max(0.0, min(p[0] for p in mesh_pts) - 0.55)
    mx1 = min(n, max(p[0] for p in mesh_pts) + 0.55)
    my0 = max(0.0, min(p[1] for p in mesh_pts) - 0.55)
    my1 = min(n, max(p[1] for p in mesh_pts) + 0.55)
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
) -> Image.Image:
    """Render a crisp 3D perspective illustration of a complex folding step."""
    # Slight internal supersampling for crisp edges & text
    render_px = max(diagram_px, min(520, int(round(diagram_px * 1.4))))
    scene = build_step_3d_scene(design, pre_state, post_state, step, progress=progress)
    cam = _fit_camera(scene, render_px, render_px)

    n = design.grid_size
    subgrid = max(1, design.subgrid)
    sim_n = n * subgrid
    tex_px = unfolded_clean.width
    uv_scale = tex_px / (2.0 * sim_n)

    canvas = Image.new("RGBA", (render_px, render_px), (248, 250, 252, 255))
    draw = ImageDraw.Draw(canvas)

    # 1. Perspective tabletop reference N x N grid at Z = 0
    table_quad = [cam.project((0.0, 0.0, 0.0))[:2], cam.project((float(n), 0.0, 0.0))[:2],
                  cam.project((float(n), float(n), 0.0))[:2], cam.project((0.0, float(n), 0.0))[:2]]
    draw.polygon(table_quad, fill=(241, 245, 249, 255))
    for k in range(n + 1):
        kf = float(k)
        a = cam.project((kf, 0.0, 0.0))[:2]
        b = cam.project((kf, float(n), 0.0))[:2]
        c = cam.project((0.0, kf, 0.0))[:2]
        d = cam.project((float(n), kf, 0.0))[:2]
        is_border = k == 0 or k == n
        gcol = (186, 198, 214, 255) if is_border else (218, 226, 236, 255)
        gw = 2 if is_border else 1
        draw.line([a, b], fill=gcol, width=gw)
        draw.line([c, d], fill=gcol, width=gw)

    # 2. Soft cast drop shadow on tabletop Z = 0
    shadow_layer = Image.new("RGBA", (render_px, render_px), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)
    for tri in scene.tris:
        spts = [
            cam.project((p[0] + 0.16 * p[2], p[1] + 0.22 * p[2], 0.0))[:2]
            for p in tri.verts_3d
        ]
        sdraw.polygon(spts, fill=(15, 23, 42, 28))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    # 3. Sort 3D triangles back-to-front (painter's algorithm with layer tie-breaking)
    light_dir = _v_norm((-0.42, -0.48, 0.77))
    projected_tris = []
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
        cam_depth = _v_dot(_v_sub(centroid, cam.pos), cam.fwd)
        # Primary sort by camera depth (far -> near); for co-located stacked layers,
        # lower Z has larger cam_depth from an elevated camera so it naturally draws first.
        projected_tris.append((cam_depth, -tri.z_sort_layer, tri, (s0, s1, s2), centroid))

    projected_tris.sort(key=lambda item: (-item[0], item[1]))

    # 4. Rasterize each textured + shaded 3D triangle
    # When a pocket flap is lifted (`lift_arrow_3d` present), draw non-lifted triangles first,
    # then the tuck arrow diving into the pocket, then the lifted pocket flap ON TOP so the
    # lifted flap genuinely occludes the tucked arrow tip!
    tint_r, tint_g, tint_b, _ = step_tint
    edge_draw = ImageDraw.Draw(canvas)
    lw = max(2, render_px // 115)
    tuck_under_lifted = (scene.lift_arrow_3d is not None) and (scene.motion_arc_3d is not None)
    passes = (
        [
            [item for item in projected_tris if not item[2].is_lifted_pocket],
            [item for item in projected_tris if item[2].is_lifted_pocket],
        ]
        if tuck_under_lifted
        else [projected_tris]
    )

    for pass_idx, pass_tris in enumerate(passes):
        if pass_idx == 1 and scene.motion_arc_3d:
            arc_2d = [cam.project(p)[:2] for p in scene.motion_arc_3d]
            _draw_curved_3d_arrow(edge_draw, arc_2d, (*step_rgb, 250), max(3, lw + 1))

        for _, _, tri, (s0, s1, s2), centroid in pass_tris:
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

            local_pts = [(s0[0] - bx0, s0[1] - by0), (s1[0] - bx0, s1[1] - by0), (s2[0] - bx0, s2[1] - by0)]
            mask = Image.new("L", (bw, bh), 0)
            ImageDraw.Draw(mask).polygon(local_pts, fill=255)

            if side_a_visible:
                u_pts = tuple((ux * uv_scale, uy * uv_scale) for ux, uy in tri.uv_2x)
                try:
                    aff = solve_2d_affine(
                        (local_pts[0], local_pts[1], local_pts[2]),
                        (u_pts[0], u_pts[1], u_pts[2]),
                    )
                except ValueError:
                    continue
                patch = unfolded_clean.transform(
                    (bw, bh),
                    Image.Transform.AFFINE,
                    tuple(round(v, 6) for v in aff),
                    resample=Image.Resampling.BILINEAR,
                )
                if abs(shade - 1.0) > 0.03:
                    patch = ImageEnhance.Brightness(patch).enhance(shade)
                patch_rgba = patch.convert("RGBA")
            else:
                base_r = int(min(255, round(242 * shade)))
                base_g = int(min(255, round(246 * shade)))
                base_b = int(min(255, round(251 * shade)))
                patch_rgba = Image.new("RGBA", (bw, bh), (base_r, base_g, base_b, 255))

            if tri.is_moving:
                tint_overlay = Image.new("RGBA", (bw, bh), (tint_r, tint_g, tint_b, 38))
                patch_rgba = Image.alpha_composite(patch_rgba, tint_overlay)
            elif tri.is_lifted_pocket and step.fold_type in ("weave_tuck", "pocket_tuck"):
                lift_overlay = Image.new("RGBA", (bw, bh), (255, 255, 255, 22))
                patch_rgba = Image.alpha_composite(patch_rgba, lift_overlay)

            canvas.paste(patch_rgba, (bx0, by0), mask)

            spts = (s0[:2], s1[:2], s2[:2])
            for k in range(3):
                if tri.border_edges[k]:
                    ecol = (51, 65, 85, 165) if (tri.is_moving or tri.is_lifted_pocket) else (71, 85, 105, 115)
                    edge_draw.line([spts[k], spts[(k + 1) % 3]], fill=ecol, width=1)

    # 5. Overlay 3D crease lines along the active hinges
    odraw = ImageDraw.Draw(canvas)
    is_mv_colored = step.fold_type in ("cp_collapse", "weave_tuck", "miter_squash", "twist")
    for p0_3d, p1_3d, pol in scene.creases_3d:
        q0 = cam.project(p0_3d)[:2]
        q1 = cam.project(p1_3d)[:2]
        seg_col = (
            (29, 78, 216, 240) if pol == "V" else (190, 18, 60, 240)
        ) if is_mv_colored else (*step_rgb, 240)
        _draw_3d_dashed_line(odraw, q0, q1, seg_col, lw, valley=(pol == "V"))

    # 6. Overlay 3D curved motion/tuck arrow (when not already occluded under lifted flap) + upward LIFT arrow
    if scene.motion_arc_3d and not tuck_under_lifted:
        arc_2d = [cam.project(p)[:2] for p in scene.motion_arc_3d]
        aw = max(3, lw + 1)
        _draw_curved_3d_arrow(odraw, arc_2d, (*step_rgb, 250), aw)

    if scene.lift_arrow_3d:
        la0 = cam.project(scene.lift_arrow_3d[0])[:2]
        la1 = cam.project(scene.lift_arrow_3d[1])[:2]
        mid = (0.5 * (la0[0] + la1[0]), 0.5 * (la0[1] + la1[1]))
        _draw_curved_3d_arrow(odraw, [la0, mid, la1], (15, 118, 110, 240), max(2, lw))

    # 7. Crisp "3D VIEW" / "3D UNDERSIDE" corner pill badge + frame border
    badge_font = _load_font(max(10, render_px // 30), bold=True)
    badge_txt = "3D UNDERSIDE" if scene.folds_under else "3D VIEW"
    tb = odraw.textbbox((0, 0), badge_txt, font=badge_font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad_x, pad_y = max(6, render_px // 65), max(3, render_px // 110)
    bx, by = max(8, render_px // 42), max(8, render_px // 42)
    odraw.rounded_rectangle(
        [(bx, by), (bx + tw + 2 * pad_x, by + th + 2 * pad_y)],
        radius=max(4, render_px // 80),
        fill=(15, 23, 42, 205),
    )
    odraw.text((bx + pad_x, by + pad_y - tb[1]), badge_txt, fill=(255, 255, 255, 248), font=badge_font)

    odraw.rectangle([(0, 0), (render_px - 1, render_px - 1)], outline=(148, 163, 184, 255), width=2)
    return canvas.convert("RGB").resize((diagram_px, diagram_px), Image.Resampling.LANCZOS)
