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
import heapq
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
    if step is None or step.fold_type == "rotate":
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
    draw_pass: int = 1
    stack_rank: float = 0.0
    plane_normal: Optional[Vec3] = None
    plane_offset: Optional[float] = None
    co_stack_id: Optional[int] = None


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


def _solve_multi_crease_3d(
    design: PuzzleDesign,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    moving_set: Set[int],
    h_pre: Dict[int, int],
    h_post: Dict[int, int],
    gx_fn,
    gy_fn,
    z_post_fn,
    t: float,
    s: float,
    sin_t: float,
    layer_step: float,
    base_hover: float,
) -> Tuple[List[List[Vec3]], List[int], List[float], List[Optional[Vec3]], List[Optional[float]], List[Optional[int]], List[Vec3]]:
    """Compute physically faithful 3D triangle vertices for multi-crease collapses.

    Decomposes the step into rigid 2D faces `(M, T)`, identifies fold hemisphere (`+Z` vs `-Z`)
    from stationary occlusion in `post_state`, detects opposite-side outside-reverse wraps,
    initializes each face with its exact analytic 3D rotation/reflection motion, and refines
    unpinned vertices with active Position-Based Dynamics (PBD) edge-length + fold-crease
    constraints so triangles never collapse to zero area or interpenetrate flat sheets.
    """
    from .engine import get_topology

    n = design.grid_size
    sub = max(1, design.subgrid)
    num_tris = len(pre_state)

    if sin_t < 1e-6:
        use_post = t >= 0.5
        out_verts: List[List[Vec3]] = []
        out_passes: List[int] = []
        out_ranks: List[float] = []
        out_normals: List[Optional[Vec3]] = []
        out_plane_offsets: List[Optional[float]] = []
        out_co_stacks: List[Optional[int]] = []
        mov_pts: List[Vec3] = []
        for ts_pre in pre_state:
            tid = ts_pre.tri_id
            ts = post_state[tid] if use_post else ts_pre
            r = h_post[tid] if use_post else h_pre[tid]
            z = base_hover + r * layer_step
            pts = [(gx_fn(vx), gy_fn(vy), z) for vx, vy in ts.verts_2x]
            out_verts.append(pts)
            out_passes.append(1)
            out_ranks.append(float(r))
            out_normals.append((0.0, 0.0, 1.0))
            out_plane_offsets.append(z)
            out_co_stacks.append(None)
            if tid in moving_set:
                mov_pts.extend(pts)
        return out_verts, out_passes, out_ranks, out_normals, out_plane_offsets, out_co_stacks, mov_pts

    topo = get_topology(n * sub)
    v_pre_all: List[List[Vec2]] = [[(gx_fn(vx), gy_fn(vy)) for vx, vy in ts.verts_2x] for ts in pre_state]

    # 1. Exact 2D rigid motion (M, T) per triangle in active view grid coords
    mot: List[Tuple[Tuple[int, int, int, int], Tuple[float, float]]] = []
    for tid in range(num_tris):
        p0, p1 = pre_state[tid].verts_2x, post_state[tid].verts_2x
        v0 = [(gx_fn(vx), gy_fn(vy)) for vx, vy in p0]
        v1 = [(gx_fn(vx), gy_fn(vy)) for vx, vy in p1]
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

    # 2. Union-Find merging physical vertices on the same pre_state layer (0-gap moving seams)
    parent: Dict[Tuple[int, int], Tuple[int, int]] = {
        (tid, k): (tid, k) for tid in range(num_tris) for k in range(3)
    }

    def _find(x: Tuple[int, int]) -> Tuple[int, int]:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a_pt: Tuple[int, int], b_pt: Tuple[int, int]) -> None:
        ra, rb = _find(a_pt), _find(b_pt)
        if ra != rb:
            parent[ra] = rb

    unfolded_all = [design.unfolded_verts_2x(tid) for tid in range(num_tris)]
    for t1, t2 in topo.edges:
        if pre_state[t1].z == pre_state[t2].z:
            u1, u2 = unfolded_all[t1], unfolded_all[t2]
            for k1 in range(3):
                for k2 in range(3):
                    if u1[k1] == u2[k2]:
                        _union((t1, k1), (t2, k2))

    # 3. Rigid faces: connected components of matching (mot, pre.z, post.z)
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

    # 4. Fold hemisphere (+1 above, -1 below, 0 stationary) per face
    post_stat_z: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for ts in post_state:
        if ts.tri_id not in moving_set:
            post_stat_z[ts.pos_4x].append(z_post_fn(ts))

    face_side: List[int] = []
    for comp in faces:
        if comp[0] not in moving_set:
            face_side.append(0)
            continue
        if step.fold_type == "sink":
            face_side.append(-1)
            continue
        above = below = 0
        for tid in comp:
            sz = post_stat_z.get(post_state[tid].pos_4x)
            if not sz:
                continue
            mz = z_post_fn(post_state[tid])
            if mz > max(sz):
                above += 1
            elif mz < min(sz):
                below += 1
            elif mz >= sum(sz) / len(sz):
                above += 1
            else:
                below += 1
        face_side.append(-1 if below > above else 1)

    # 5. Detect opposite-side outside-reverse fold creases
    opp_wrap_dir: Dict[int, Vec2] = {}
    for t1, t2 in topo.edges:
        if pre_state[t1].z != pre_state[t2].z and (t1 in moving_set) and (t2 in moving_set):
            f1, f2 = fid[t1], fid[t2]
            if face_side[f1] * face_side[f2] == -1:
                u1, u2 = unfolded_all[t1], unfolded_all[t2]
                sh = [v_pre_all[t1][k1] for k1 in range(3) if u1[k1] in u2]
                if len(sh) >= 2:
                    ex, ey = sh[1][0] - sh[0][0], sh[1][1] - sh[0][1]
                    em = math.hypot(ex, ey)
                    if em > 1e-6:
                        nx, ny = -ey / em, ex / em
                        c1x = sum(p[0] for p in v_pre_all[t1]) / 3.0
                        c1y = sum(p[1] for p in v_pre_all[t1]) / 3.0
                        mx, my = 0.5 * (sh[0][0] + sh[1][0]), 0.5 * (sh[0][1] + sh[1][1])
                        if (mx - c1x) * nx + (my - c1y) * ny < 0.0:
                            nx, ny = -nx, -ny
                        opp_wrap_dir[f1] = (nx, ny)
                        opp_wrap_dir[f2] = (nx, ny)

    # Group co-moving stacked triangles with identical motion & hemisphere so reflection stacks
    # separate perpendicular to the tilted flap instead of intersecting along Z
    mc_stacks: Dict[
        Tuple[Tuple[int, int], int, Tuple[Tuple[int, int, int, int], Tuple[float, float]], bool],
        List[int],
    ] = defaultdict(list)
    for tid in moving_set:
        fi = fid[tid]
        mc_stacks[(pre_state[tid].pos_4x, face_side[fi], mot[tid], fi in opp_wrap_dir)].append(tid)
    mc_stack_meta: Dict[int, Tuple[float, float, float]] = {}
    for grp in mc_stacks.values():
        if len(grp) < 2:
            continue
        mzp = sum(h_pre[i] for i in grp) / len(grp)
        mzq = sum(h_post[i] for i in grp) / len(grp)
        if all((h_pre[i] - mzp) * (mzq - h_post[i]) >= -1e-9 for i in grp):
            for i in grp:
                dt = (1.0 - s) * (h_pre[i] - mzp) + s * (mzq - h_post[i])
                z_mid = base_hover + ((1.0 - s) * mzp + s * mzq) * layer_step
                mc_stack_meta[i] = (z_mid, dt, 0.0)

    arch_scale = 0.62 if opp_wrap_dir else 0.96
    rot_z_scale = 0.24 if opp_wrap_dir else 0.42
    th = math.pi * t
    cos_th = math.cos(th)
    sin_th = math.sin(th)

    def _eval_face_pt(tid: int, px0: float, py0: float, z_rest: float) -> Vec3:
        fi = fid[tid]
        side = face_side[fi]
        if side == 0:
            return (px0, py0, z_rest)
        (a, b, c, dd), (tx, ty) = mot[tid]
        det = a * dd - b * c
        px1 = a * px0 + b * py0 + tx
        py1 = c * px0 + dd * py0 + ty
        if det == 1:
            if a == 1 and b == 0 and c == 0 and dd == 1:
                disp = math.hypot(tx, ty)
                return (px0 + s * tx, py0 + s * ty, z_rest + side * 0.12 * disp * sin_t)
            d_inv = (1 - a) * (1 - dd) - b * c
            cx = ((1 - dd) * tx + b * ty) / d_inv
            cy = (c * tx + (1 - a) * ty) / d_inv
            phi = math.atan2(c, a) * s
            rx, ry = px0 - cx, py0 - cy
            cp, sp = math.cos(phi), math.sin(phi)
            rx_r, ry_r = rx * cp - ry * sp, rx * sp + ry * cp
            r_dist = math.hypot(rx, ry)
            if tid in mc_stack_meta and r_dist > 1e-6:
                z_mid, dt, _ = mc_stack_meta[tid]
                urx, ury = rx_r / r_dist, ry_r / r_dist
                return (
                    cx + rx_r + dt * layer_step * sin_th * urx,
                    cy + ry_r + dt * layer_step * sin_th * ury,
                    z_mid + side * rot_z_scale * r_dist * sin_t + dt * layer_step * cos_th,
                )
            return (cx + rx_r, cy + ry_r, z_rest + side * rot_z_scale * r_dist * sin_t)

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
        if fi in opp_wrap_dir:
            ox, oy = opp_wrap_dir[fi]
            x3 = fx + glide * s * ux + sd * cos_th * nx + abs(sd) * sin_th * 0.45 * ox
            y3 = fy + glide * s * uy + sd * cos_th * ny + abs(sd) * sin_th * 0.45 * oy
            z3 = z_rest + side * (0.12 + 0.14 * abs(sd)) * sin_th
            return (x3, y3, z3)
        if tid in mc_stack_meta and abs(sd) > 1e-6:
            z_mid, dt, _ = mc_stack_meta[tid]
            sign_d = 1.0 if sd >= 0.0 else -1.0
            n_len = math.hypot(cos_th, arch_scale * sin_th)
            n_horiz = (-side * sign_d * arch_scale * sin_th) / n_len
            n_vert = cos_th / n_len
            x3 = fx + glide * s * ux + (sd * cos_th + dt * layer_step * n_horiz) * nx
            y3 = fy + glide * s * uy + (sd * cos_th + dt * layer_step * n_horiz) * ny
            z3 = z_mid + side * abs(sd) * sin_th * arch_scale + dt * layer_step * n_vert
            return (x3, y3, z3)
        x3 = fx + glide * s * ux + sd * cos_th * nx
        y3 = fy + glide * s * uy + sd * cos_th * ny
        z3 = z_rest + side * abs(sd) * sin_th * arch_scale
        return (x3, y3, z3)

    # 6. Initialize physical sheet vertices & split pinned crease roots by (h_pre, h_post) before PBD
    stat_roots: Set[Tuple[int, int]] = {
        _find((tid, k)) for tid in range(num_tris) if tid not in moving_set for k in range(3)
    }

    def _vkey(tid: int, k: int) -> Tuple[Tuple[int, int], int, int]:
        vr = _find((tid, k))
        if vr in stat_roots:
            return (vr, h_pre[tid], h_post[tid])
        return (vr, -1, -1)

    v_tris: Dict[Tuple[Tuple[int, int], int, int], List[Tuple[int, int]]] = defaultdict(list)
    for tid in moving_set:
        for k in range(3):
            v_tris[_vkey(tid, k)].append((tid, k))

    pos: Dict[Tuple[Tuple[int, int], int, int], List[float]] = {}
    pinned: Set[Tuple[Tuple[int, int], int, int]] = set()
    for vk, lst in v_tris.items():
        if vk[1] >= 0:
            pinned.add(vk)
            t0, k0 = lst[0]
            px0, py0 = v_pre_all[t0][k0]
            pos[vk] = [px0, py0, base_hover + ((1.0 - s) * h_pre[t0] + s * h_post[t0]) * layer_step]
        else:
            mov_pts_v: List[Vec3] = [
                _eval_face_pt(
                    tid,
                    v_pre_all[tid][k][0],
                    v_pre_all[tid][k][1],
                    base_hover + ((1.0 - s) * h_pre[tid] + s * h_post[tid]) * layer_step,
                )
                for tid, k in lst
            ]
            pos[vk] = [sum(p[j] for p in mov_pts_v) / len(mov_pts_v) for j in range(3)]

    # 7. Active PBD edge-length + already-folded crease constraints
    edges: Dict[Tuple[Tuple[Tuple[int, int], int, int], Tuple[Tuple[int, int], int, int]], float] = {}
    for tid in moving_set:
        vrs = [_vkey(tid, k) for k in range(3)]
        v0 = v_pre_all[tid]
        for k in range(3):
            a_v, b_v = vrs[k], vrs[(k + 1) % 3]
            if a_v == b_v or (a_v in pinned and b_v in pinned):
                continue
            ek = (a_v, b_v) if a_v < b_v else (b_v, a_v)
            if ek not in edges:
                edges[ek] = math.hypot(v0[(k + 1) % 3][0] - v0[k][0], v0[(k + 1) % 3][1] - v0[k][1])

    fold_pairs: Dict[Tuple[Tuple[Tuple[int, int], int, int], Tuple[Tuple[int, int], int, int]], float] = {}
    for t1, t2 in topo.edges:
        if pre_state[t1].z != pre_state[t2].z and (t1 in moving_set) and (t2 in moving_set):
            u1, u2 = unfolded_all[t1], unfolded_all[t2]
            for k1 in range(3):
                for k2 in range(3):
                    if u1[k1] == u2[k2]:
                        va, vb = _vkey(t1, k1), _vkey(t2, k2)
                        if va != vb and not (va in pinned and vb in pinned):
                            ek = (va, vb) if va < vb else (vb, va)
                            target_d = abs(
                                ((1.0 - s) * h_pre[t1] + s * h_post[t1])
                                - ((1.0 - s) * h_pre[t2] + s * h_post[t2])
                            ) * layer_step
                            fold_pairs[ek] = max(layer_step * 0.8, target_d)

    edge_list = list(edges.items())
    fp_list = list(fold_pairs.items())
    for _ in range(22):
        for (a_v, b_v), l0 in edge_list:
            pa, pb = pos[a_v], pos[b_v]
            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            dist_l = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dist_l < 1e-9:
                continue
            err = (dist_l - l0) / dist_l
            wa = 0.0 if a_v in pinned else 1.0
            wb = 0.0 if b_v in pinned else 1.0
            corr = 0.68 * err / (wa + wb)
            if wa:
                pa[0] += dx * corr
                pa[1] += dy * corr
                pa[2] += dz * corr
            if wb:
                pb[0] -= dx * corr
                pb[1] -= dy * corr
                pb[2] -= dz * corr
        for (a_v, b_v), d_max in fp_list:
            pa, pb = pos[a_v], pos[b_v]
            dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
            dist_l = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dist_l <= d_max or dist_l < 1e-9:
                continue
            err = (dist_l - d_max) / dist_l
            wa = 0.0 if a_v in pinned else 1.0
            wb = 0.0 if b_v in pinned else 1.0
            corr = 0.50 * err / (wa + wb)
            if wa:
                pa[0] += dx * corr
                pa[1] += dy * corr
                pa[2] += dz * corr
            if wb:
                pb[0] -= dx * corr
                pb[1] -= dy * corr
                pb[2] -= dz * corr

    # Hover lift keeps all behind-folding faces cleanly above the tabletop Z=0
    min_z = min((p[2] for p in pos.values()), default=base_hover)
    hover_lift = max(0.0, 0.05 - min_z)

    mov_pts_by_tid: Dict[int, List[Vec3]] = {}
    mov_cent_by_tid: Dict[int, Vec3] = {}
    for tid in moving_set:
        pts: List[Vec3] = []
        for k in range(3):
            p = pos[_vkey(tid, k)]
            pts.append((p[0], p[1], p[2] + hover_lift))
        mov_pts_by_tid[tid] = pts
        mov_cent_by_tid[tid] = (
            (pts[0][0] + pts[1][0] + pts[2][0]) / 3.0,
            (pts[0][1] + pts[1][1] + pts[2][1]) / 3.0,
            (pts[0][2] + pts[1][2] + pts[2][2]) / 3.0,
        )

    co_stack_groups: Dict[Tuple[Tuple[int, int], Tuple[int, int], int], List[int]] = defaultdict(list)
    for tid in moving_set:
        co_stack_groups[(pre_state[tid].pos_4x, post_state[tid].pos_4x, face_side[fid[tid]])].append(tid)

    co_stack_map: Dict[int, int] = {}
    next_co_stack_id = 0
    for grp in co_stack_groups.values():
        if len(grp) < 2:
            continue
        glen = float(len(grp))
        mx_c = sum(mov_cent_by_tid[i][0] for i in grp) / glen
        my_c = sum(mov_cent_by_tid[i][1] for i in grp) / glen
        mz_c = sum(mov_cent_by_tid[i][2] for i in grp) / glen
        if all(
            math.hypot(mov_cent_by_tid[i][0] - mx_c, mov_cent_by_tid[i][1] - my_c, mov_cent_by_tid[i][2] - mz_c)
            < 0.25
            for i in grp
        ):
            cid = next_co_stack_id
            next_co_stack_id += 1
            for i in grp:
                co_stack_map[i] = cid

    out_verts = []
    out_passes = []
    out_ranks = []
    out_normals = []
    out_plane_offsets: List[Optional[float]] = []
    out_co_stacks: List[Optional[int]] = []
    mov_pts = []
    for tid in range(num_tris):
        z_eff = (1.0 - s) * h_pre[tid] + s * h_post[tid]
        if tid not in moving_set:
            # Stationary triangles keep exact per-stack local heights (never averaged across stacks)
            z_stat = base_hover + hover_lift + z_eff * layer_step
            pts = [(px0, py0, z_stat) for px0, py0 in v_pre_all[tid]]
            out_verts.append(pts)
            out_passes.append(1)
            out_ranks.append(z_eff)
            out_normals.append((0.0, 0.0, 1.0))
            out_plane_offsets.append(z_stat)
            out_co_stacks.append(None)
        else:
            pts = mov_pts_by_tid[tid]
            out_verts.append(pts)
            out_passes.append(0 if face_side[fid[tid]] < 0 else 2)
            out_ranks.append(z_eff)
            out_normals.append(None)
            out_plane_offsets.append(None)
            out_co_stacks.append(co_stack_map.get(tid))
            mov_pts.extend(pts)

    return out_verts, out_passes, out_ranks, out_normals, out_plane_offsets, out_co_stacks, mov_pts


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
            for nb, _ in topo.adj[cur]:
                if nb in moving_set or nb in lifted_pocket_set:
                    continue
                if _z_pre(pre_state[nb]) == cur_zp:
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
            r_xs = [round(qx, 3) for qx in anchor_xs]
            r_ys = [round(qy, 3) for qy in anchor_ys]
            best_y = max(set(r_ys), key=r_ys.count)
            cnt_y = r_ys.count(best_y)
            best_x = max(set(r_xs), key=r_xs.count)
            cnt_x = r_xs.count(best_x)
            best_diag: Optional[Tuple[int, float, int]] = None  # (count, c, sign)
            for sgn in (1, -1):
                keys = [round(qx + sgn * qy, 3) for qx, qy in zip(r_xs, r_ys)]
                c_mode = max(set(keys), key=keys.count)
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
                elif best_diag is not None and best_diag[0] >= 3:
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
    local_lift_radius = 1.6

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

    # Smooth late ramp from pre-fold rank (t <= 0.5) to post-fold rank (t >= 0.88)
    u_late = min(1.0, max(0.0, (t - 0.5) / 0.38))
    s_late = u_late * u_late * (3.0 - 2.0 * u_late)

    peel_curve = ((sin_t ** 0.7) if t <= 0.5 else (1.0 - s_late)) if sin_t > 0.0 else 0.0
    if not lifted_pocket_set:
        peel_amp = 0.0
    elif step.fold_type == "inside_reverse":
        peel_amp = 0.55 * peel_curve
    else:
        peel_amp = (1.15 if step.fold_type == "weave_tuck" else 0.95) * peel_curve

    max_reach = 0.0
    if is_hinged_fold and hinge is not None and moving_set:
        ha, hb = hinge
        for tid in moving_set:
            for vx, vy in pre_state[tid].verts_2x:
                _, _, sd, _, _ = _project_point_to_line(_gx(vx), _gy(vy), ha, hb)
                if abs(sd) > max_reach:
                    max_reach = abs(sd)
    arch_z_scale = 0.65 if max_reach > 1.8 else 0.78

    # Exact resting Z interpolating smoothly from local pre-fold stack rank to post-fold rank
    def _layer_z(active_rank: float) -> float:
        return base_hover + active_rank * layer_step

    def _rest_z(zp_val: float, zq_val: float) -> float:
        return _layer_z((1.0 - s_late) * zp_val + s_late * zq_val)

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

    def _eval_lifted_pt(px: float, py: float, zp_val: int, zq_val: int) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        z3 = _rest_z(zp_val, zq_val)
        if peel_amp > 0.0:
            if lifted_anchor_edge is not None:
                akind, aval = lifted_anchor_edge
                d_anchor = abs(py - aval) if akind == "H" else abs(px - aval)
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                if pin_dist is not None and pin_dist > 1e-6:
                    u_pin = max(0.0, 1.0 - abs(sdist_h) / pin_dist)
                    mouth_bias = u_pin * u_pin * (3.0 - 2.0 * u_pin)
                else:
                    mouth_bias = max(0.35, 1.0 - 0.55 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * min(1.2, d_anchor / 1.4) * mouth_bias
            elif lifted_anchor_line is not None:
                d_anchor = abs(_project_point_to_line(px, py, lifted_anchor_line[0], lifted_anchor_line[1])[2])
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                if pin_dist is not None and pin_dist > 1e-6:
                    u_pin = max(0.0, 1.0 - abs(sdist_h) / pin_dist)
                    mouth_bias = u_pin * u_pin * (3.0 - 2.0 * u_pin)
                else:
                    mouth_bias = max(0.35, 1.0 - 0.55 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * min(1.2, d_anchor / 1.4) * mouth_bias
            elif local_lift_pts:
                d_min = min(math.hypot(px - lx, py - ly) for lx, ly in local_lift_pts)
                u = max(0.0, 1.0 - d_min / local_lift_radius)
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                u_h = min(1.0, abs(sdist_h) / 0.5)
                hinge_w = u_h * u_h * (3.0 - 2.0 * u_h)
                z3 += peel_amp * u * u * (3.0 - 2.0 * u) * hinge_w
            else:
                _, _, sdist_h, _, _ = _project_point_to_line(px, py, ha, hb)
                mouth_factor = max(0.18, 1.0 - 0.72 * (abs(sdist_h) / peel_max_dist))
                z3 += peel_amp * mouth_factor
        return (px, py, z3)

    # Late-fold pocket clearance scalar so tucked flaps remain below the pocket roof during late fold
    theta = math.pi * t
    cos_th = math.cos(theta)
    sin_th = math.sin(theta)
    arch_alpha = 1.0
    if is_hinged_fold and hinge is not None and lifted_pocket_set and t > 0.68 and sin_th > 1e-6:
        ha_l, hb_l = hinge
        stat_c_z: Dict[int, float] = {}
        for ts_s in pre_state:
            s_tid = ts_s.tri_id
            if s_tid in moving_set:
                continue
            szp, szq = h_pre[s_tid], h_post[s_tid]
            if s_tid in lifted_pocket_set and peel_amp > 0.0:
                stat_c_z[s_tid] = sum(_eval_lifted_pt(_gx(vx), _gy(vy), szp, szq)[2] for vx, vy in ts_s.verts_2x) / 3.0
            else:
                stat_c_z[s_tid] = _rest_z(szp, szq)
        raw_alpha = 1.0
        for m_tid in moving_set:
            if m_tid in inner_pocket_mov and peel_amp > 1e-6:
                continue
            m_post = post_state[m_tid]
            m_zp, m_zq = h_pre[m_tid], h_post[m_tid]
            base_mov_z = _rest_z(m_zp, m_zq)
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
    mov_stack_meta: Dict[int, Tuple[float, float, float]] = {}
    if is_hinged_fold and hinge is not None:
        for tid in moving_set:
            if tid not in inner_pocket_mov:
                mov_pre_stacks[pre_state[tid].pos_4x].append(tid)
        for grp in mov_pre_stacks.values():
            if len(grp) < 2:
                continue
            mean_zp = sum(h_pre[i] for i in grp) / len(grp)
            mean_zq = sum(h_post[i] for i in grp) / len(grp)
            if all((h_pre[i] - mean_zp) * (mean_zq - h_post[i]) >= -1e-9 for i in grp):
                max_abs_d = max(
                    max(abs(h_pre[i] - mean_zp), abs(mean_zq - h_post[i])) for i in grp
                )
                xy_sep = min(layer_step, 0.14 / max(0.5, max_abs_d))
                z_mid = _rest_z(mean_zp, mean_zq)
                for i in grp:
                    d0 = h_pre[i] - mean_zp
                    d1 = mean_zq - h_post[i]
                    dt = (1.0 - s_late) * d0 + s_late * d1
                    mov_stack_meta[i] = (z_mid, dt, xy_sep)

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
        z_hinge = _rest_z(zp_val, zq_val)
        fx, fy, sdist, nx, ny = _project_point_to_line(px, py, ha, hb)
        x3 = fx + (sdist * cos_th) * nx
        y3 = fy + (sdist * cos_th) * ny
        z3 = max(0.03, z_hinge + abs(sdist) * sin_th * eff_arch_z)
        return (x3, y3, z3)

    def _eval_moving_pt_stacked(px: float, py: float, z_mid: float, dt: float, xy_sep: float) -> Vec3:
        assert hinge is not None
        ha, hb = hinge
        fx, fy, sdist, nx, ny = _project_point_to_line(px, py, ha, hb)
        sign_d = hinge_mov_sign
        n_horiz = (-sign_d * eff_arch_z * sin_th) / n_len_h
        n_vert = cos_th / n_len_h
        xy_w = 0.0 if abs(sdist) < 1e-9 else 1.0
        x3 = fx + (sdist * cos_th + dt * xy_sep * n_horiz * xy_w) * nx
        y3 = fy + (sdist * cos_th + dt * xy_sep * n_horiz * xy_w) * ny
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

    mc_verts: Optional[List[List[Vec3]]] = None
    mc_passes: Optional[List[int]] = None
    mc_ranks: Optional[List[float]] = None
    mc_normals: Optional[List[Optional[Vec3]]] = None
    mc_plane_offsets: Optional[List[Optional[float]]] = None
    mc_co_stacks: Optional[List[Optional[int]]] = None
    if not (is_hinged_fold and hinge is not None):
        mc_verts, mc_passes, mc_ranks, mc_normals, mc_plane_offsets, mc_co_stacks, mov_3d_pts_mc = _solve_multi_crease_3d(
            design,
            pre_state,
            post_state,
            step,
            moving_set,
            h_pre,
            h_post,
            _gx,
            _gy,
            _z_post,
            t,
            s,
            sin_t,
            layer_step,
            base_hover,
        )
    else:
        mov_3d_pts_mc = []

    tris_3d: List[Tri3D] = []
    lift_pts: List[Vec3] = []
    pre_v_to_3d: Dict[Tuple[int, int], Vec3] = {}
    mov_3d_pts: List[Vec3] = list(mov_3d_pts_mc)
    tuck_zone_pts: List[Vec3] = []
    is_flat = sin_t < 1e-4

    for ts_pre in pre_state:
        tid = ts_pre.tri_id
        ts_post = post_state[tid]
        is_mov = tid in moving_set
        is_inner_pocket = tid in inner_pocket_mov
        is_lifted = (tid in lifted_pocket_set) or is_inner_pocket

        v_pre_g = [(_gx(vx), _gy(vy)) for vx, vy in ts_pre.verts_2x]

        e1x, e1y = v_pre_g[1][0] - v_pre_g[0][0], v_pre_g[1][1] - v_pre_g[0][1]
        e2x, e2y = v_pre_g[2][0] - v_pre_g[0][0], v_pre_g[2][1] - v_pre_g[0][1]
        pre_winding_z = e1x * e2y - e1y * e2x

        zp = h_pre[tid]
        zq = h_post[tid]
        z_rest_sort = (1.0 - s_late) * float(zp) + s_late * float(zq)

        verts_3d_list: List[Vec3] = []
        draw_pass = 1
        stack_rank = float(zp)
        plane_normal: Optional[Vec3] = (0.0, 0.0, 1.0)
        plane_offset: Optional[float] = None
        co_stack_id: Optional[int] = None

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
                    p_mov = _eval_moving_pt_single(ax, ay, zp, zq)
                    verts_3d_list.append((
                        p_mov[0] + p_lift[0] - pc[0],
                        p_mov[1] + p_lift[1] - pc[1],
                        max(0.03, p_mov[2] + p_lift[2] - pc[2]),
                    ))
                z_sort = z_rest_sort + (1.0 - s_late) * 2.6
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
                    z_mid, dt, xy_sep = mov_stack_meta[tid]
                    for px, py in v_pre_g:
                        verts_3d_list.append(_eval_moving_pt_stacked(px, py, z_mid, dt, xy_sep))
                    if is_flat:
                        stack_rank = float(zq if t >= 0.5 else zp)
                        plane_normal = (0.0, 0.0, 1.0)
                        plane_offset = _layer_z(stack_rank)
                    else:
                        stack_rank = dt
                        touches_hinge = any(
                            abs(_project_point_to_line(px, py, ha, hb)[2]) < 1e-6
                            for px, py in v_pre_g
                        )
                        if touches_hinge:
                            cr = _v_cross(
                                _v_sub(verts_3d_list[1], verts_3d_list[0]),
                                _v_sub(verts_3d_list[2], verts_3d_list[0]),
                            )
                            c_len = math.sqrt(_v_dot(cr, cr))
                            if c_len > 1e-9:
                                tn = (cr[0] / c_len, cr[1] / c_len, cr[2] / c_len)
                                if _v_dot(tn, mov_plane_normal) < 0.0:
                                    tn = (-tn[0], -tn[1], -tn[2])
                                plane_normal = tn
                            else:
                                plane_normal = mov_plane_normal
                        else:
                            plane_normal = mov_plane_normal
                        plane_offset = z_mid * mov_plane_normal[2] + dt * layer_step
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
                            plane_offset = _rest_z(zp, zq) * mov_plane_normal[2]
                z_sort = z_rest_sort + (1.0 - s_late) * 0.5
                draw_pass = 1 if is_flat else 2
                mov_3d_pts.extend(verts_3d_list)
            else:
                z_base = _rest_z(zp, zq)
                for px, py in v_pre_g:
                    if is_lifted and peel_amp > 0.0:
                        verts_3d_list.append(_eval_lifted_pt(px, py, zp, zq))
                    else:
                        verts_3d_list.append((px, py, z_base))
                z_sort = z_rest_sort + (1.0 - s_late) * (2.5 if is_lifted and peel_amp > 0.0 else 0.0)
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
            assert (
                mc_verts is not None
                and mc_passes is not None
                and mc_ranks is not None
                and mc_normals is not None
                and mc_plane_offsets is not None
                and mc_co_stacks is not None
            )
            verts_3d_list = mc_verts[tid]
            draw_pass = mc_passes[tid]
            stack_rank = mc_ranks[tid]
            plane_normal = mc_normals[tid]
            plane_offset = mc_plane_offsets[tid]
            co_stack_id = mc_co_stacks[tid]
            z_sort = stack_rank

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
                draw_pass=draw_pass,
                stack_rank=stack_rank,
                plane_normal=plane_normal,
                plane_offset=plane_offset,
                co_stack_id=co_stack_id,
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
        cp_tw = step.compound_params or {}
        if "c0" in cp_tw and "c1" in cp_tw:
            from .engine import _d4_apply_pt_f

            mid_tw = 0.5 * (float(cp_tw["c0"]) + float(cp_tw["c1"]))  # type: ignore[arg-type]
            cx_tw_sim, cy_tw_sim = _d4_apply_pt_f(
                mid_tw,
                mid_tw,
                float(n * subgrid),
                bool(cp_tw.get("transpose", False)),
                bool(cp_tw.get("flip_x", False)),
                bool(cp_tw.get("flip_y", False)),
            )
            cx_tw = (float(n) - cx_tw_sim / subgrid) if underside_view else (cx_tw_sim / subgrid)
            cy_tw = cy_tw_sim / subgrid
        else:
            cx_tw = sum(p[0] for p in mov_3d_pts) / len(mov_3d_pts) if mov_3d_pts else n * 0.5
            cy_tw = sum(p[1] for p in mov_3d_pts) / len(mov_3d_pts) if mov_3d_pts else n * 0.5
        max_z_tw = max((p[2] for p in mov_3d_pts), default=0.5)
        rad_tw = max(0.55, n * 0.12)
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
    """Return centroid of 2D overlap polygon between triangles s_a and s_b if area >= 0.05 px^2."""
    area_a = (s_a[1][0] - s_a[0][0]) * (s_a[2][1] - s_a[0][1]) - (s_a[2][0] - s_a[0][0]) * (s_a[1][1] - s_a[0][1])
    area_b = (s_b[1][0] - s_b[0][0]) * (s_b[2][1] - s_b[0][1]) - (s_b[2][0] - s_b[0][0]) * (s_b[1][1] - s_b[0][1])
    if abs(area_a) < 0.35 or abs(area_b) < 0.35:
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
    if abs(area2) < 0.10:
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


def _sort_projected_tris_exact(
    projected_tris: List[Tuple[float, float, Tri3D, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]], Vec3]],
    cam: Camera3D,
) -> List[Tuple[float, float, Tri3D, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]], Vec3]]:
    """Order projected triangles back-to-front using exact ray-plane depth over 2D overlaps."""
    m = len(projected_tris)
    if m <= 1:
        return projected_tris
    ordered_base = sorted(projected_tris, key=lambda item: (-item[0], item[1]))
    bboxes = []
    for _, _, _, spts, _ in ordered_base:
        xs = (spts[0][0], spts[1][0], spts[2][0])
        ys = (spts[0][1], spts[1][1], spts[2][1])
        bboxes.append((min(xs), max(xs), min(ys), max(ys)))

    adj: List[List[int]] = [[] for _ in range(m)]
    indeg = [0] * m
    for i in range(m):
        x0i, x1i, y0i, y1i = bboxes[i]
        tri_i = ordered_base[i][2]
        s_i = ordered_base[i][3]
        for j in range(i + 1, m):
            x0j, x1j, y0j, y1j = bboxes[j]
            if x1i <= x0j + 0.25 or x1j <= x0i + 0.25 or y1i <= y0j + 0.25 or y1j <= y0i + 0.25:
                continue
            ov = _tri_overlap_centroid_2d(s_i, ordered_base[j][3])
            if ov is None:
                continue
            tri_j = ordered_base[j][2]
            di = _ray_depth_at_screen_pt(tri_i, ov[0], ov[1], cam)
            dj = _ray_depth_at_screen_pt(tri_j, ov[0], ov[1], cam)
            if di is None or dj is None:
                continue
            if abs(di - dj) > 1e-4:
                far, near = (i, j) if di > dj else (j, i)
                adj[far].append(near)
                indeg[near] += 1
            elif abs(tri_i.z_sort_layer - tri_j.z_sort_layer) > 1e-6:
                lo, hi = (i, j) if tri_i.z_sort_layer < tri_j.z_sort_layer else (j, i)
                adj[lo].append(hi)
                indeg[hi] += 1

    # Iterative Tarjan's SCC over `adj` preserves every acyclic dependency `far -> near`,
    # breaking only genuine 3D occlusion cycles internally by base back-to-front order.
    index_counter = 0
    indices = [-1] * m
    lowlink = [0] * m
    on_stack = [False] * m
    tarjan_stack: List[int] = []
    sccs: List[List[int]] = []

    for start in range(m):
        if indices[start] != -1:
            continue
        call_stack: List[Tuple[int, int]] = [(start, 0)]
        indices[start] = index_counter
        lowlink[start] = index_counter
        index_counter += 1
        on_stack[start] = True
        tarjan_stack.append(start)

        while call_stack:
            v, ni = call_stack[-1]
            nbrs = adj[v]
            if ni < len(nbrs):
                call_stack[-1] = (v, ni + 1)
                w = nbrs[ni]
                if indices[w] == -1:
                    indices[w] = index_counter
                    lowlink[w] = index_counter
                    index_counter += 1
                    on_stack[w] = True
                    tarjan_stack.append(w)
                    call_stack.append((w, 0))
                elif on_stack[w] and indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]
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

    result = []
    for comp in reversed(sccs):
        for idx in comp:
            result.append(ordered_base[idx])
    return result


def _ray_tri_hit_dist(orig: Vec3, rdir: Vec3, v0: Vec3, v1: Vec3, v2: Vec3) -> Optional[float]:
    """Moller-Trumbore interior ray-triangle intersection distance, or None if missed."""
    e1 = _v_sub(v1, v0)
    e2 = _v_sub(v2, v0)
    h = _v_cross(rdir, e2)
    a = _v_dot(e1, h)
    if abs(a) < 1e-8:
        return None
    f = 1.0 / a
    s = _v_sub(orig, v0)
    u = f * _v_dot(s, h)
    if u < 1e-4 or u > 1.0 - 1e-4:
        return None
    q = _v_cross(s, e1)
    v = f * _v_dot(rdir, q)
    if v < 1e-4 or u + v > 1.0 - 1e-4:
        return None
    t_hit = f * _v_dot(e2, q)
    return t_hit if t_hit > 0.1 else None


def _sort_scene_tris(
    scene: Step3DScene,
    cam: Camera3D,
) -> List[Tuple[int, float, float, Tri3D, Tuple[Vec3, Vec3, Vec3], Vec3]]:
    """Sort scene triangles back-to-front using pass order + exact plane-offset layering.

    Returns tuples ``(draw_pass, cam_depth, layer_key, tri, (s0, s1, s2), centroid)`` sorted
    in rasterization order. Planar sheets sharing `plane_normal` order strictly by signed plane
    offset `plane_offset * view_sign` (or `dot(centroid, N) * view_sign`) and close co-moving
    multi-crease stacks share a mean camera depth while ordering by centroid-ray occlusion.
    """
    co_stack_items: Dict[int, List[Tuple[Tri3D, Vec3, float]]] = defaultdict(list)
    precomputed = []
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
        if tri.plane_normal is None and tri.co_stack_id is not None:
            co_stack_items[tri.co_stack_id].append((tri, centroid, cam_depth))
        precomputed.append((tri, (s0, s1, s2), centroid, cam_depth))

    co_stack_depth: Dict[int, float] = {}
    tri_sub_rank: Dict[int, Tuple[int, float]] = {}
    for cid, entries in co_stack_items.items():
        k_len = float(len(entries))
        stack_cam_depth = sum(e[2] for e in entries) / k_len
        c_stk = (
            sum(e[1][0] for e in entries) / k_len,
            sum(e[1][1] for e in entries) / k_len,
            sum(e[1][2] for e in entries) / k_len,
        )
        co_stack_depth[cid] = stack_cam_depth
        wins = [0] * len(entries)
        for i in range(len(entries)):
            tr_i, cent_i, _ = entries[i]
            rd_i = _v_norm(_v_sub(cent_i, cam.pos))
            for j in range(i + 1, len(entries)):
                tr_j, cent_j, _ = entries[j]
                rd_j = _v_norm(_v_sub(cent_j, cam.pos))
                score = 0.0
                for rd in (rd_i, rd_j):
                    ui = _ray_tri_hit_dist(cam.pos, rd, *tr_i.verts_3d)
                    uj = _ray_tri_hit_dist(cam.pos, rd, *tr_j.verts_3d)
                    if ui is not None and uj is not None and abs(ui - uj) > 1e-4:
                        score += uj - ui
                if score > 0.0:
                    wins[i] += 1
                elif score < 0.0:
                    wins[j] += 1
        rdir = _v_norm(_v_sub(c_stk, cam.pos))
        for idx_i, (tr_e, cent_e, _) in enumerate(entries):
            p0, p1, p2 = tr_e.verts_3d
            ni = _v_norm(_v_cross(_v_sub(p1, p0), _v_sub(p2, p0)))
            denom = _v_dot(rdir, ni)
            if abs(denom) > 1e-4:
                u_hit = _v_dot(_v_sub(p0, cam.pos), ni) / denom
            else:
                u_hit = _v_dot(_v_sub(cent_e, cam.pos), rdir)
            tri_sub_rank[tr_e.tri_id] = (wins[idx_i], -round(u_hit, 6))

    sortable = []
    for tri, spts3, centroid, cam_depth in precomputed:
        if tri.draw_pass == 4 and tri.is_lifted_pocket:
            # Curved pocket flap: preserve local stack rank above lower pocket sheets
            layer_key = round(tri.stack_rank, 6)
        elif tri.plane_normal is not None:
            nrm = tri.plane_normal
            view_sign = 1.0 if _v_dot(nrm, _v_sub(cam.pos, centroid)) >= 0.0 else -1.0
            if tri.plane_offset is not None:
                layer_key = round(tri.plane_offset * view_sign, 6)
            else:
                layer_key = round(_v_dot(centroid, nrm) * view_sign, 6)
        else:
            layer_key = 0.0

        if tri.co_stack_id is not None and tri.plane_normal is None:
            eff_cam_depth = co_stack_depth[tri.co_stack_id]
            sub_rank = tri_sub_rank[tri.tri_id]
        else:
            eff_cam_depth = cam_depth
            sub_rank = (0, 0.0)

        sort_key = (tri.draw_pass, layer_key, -eff_cam_depth, sub_rank[0], sub_rank[1], tri.stack_rank)
        out_item = (tri.draw_pass, cam_depth, layer_key, tri, spts3, centroid)
        sortable.append((sort_key, out_item))

    sortable.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in sortable]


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

    # 3. Sort 3D triangles back-to-front (multi-pass + planar sheet order + painter's depth)
    light_dir = _v_norm((-0.42, -0.48, 0.77))
    projected_tris = _sort_scene_tris(scene, cam)

    # 4. Rasterize each textured + shaded 3D triangle (plus subtle vertical fold-spine strips at t > 0.5)
    t_eff = _DEFAULT_PROGRESS.get(step.fold_type, 0.50) if progress is None else max(0.0, min(1.0, float(progress)))
    tint_r, tint_g, tint_b, _ = step_tint
    edge_draw = ImageDraw.Draw(canvas)
    lw = max(2, render_px // 115)
    tuck_under_lifted = (scene.lift_arrow_3d is not None) and (scene.motion_arc_3d is not None)
    passes = (
        [
            [item for item in projected_tris if not item[3].is_lifted_pocket],
            [item for item in projected_tris if item[3].is_lifted_pocket],
        ]
        if tuck_under_lifted
        else [projected_tris]
    )

    if t_eff > 0.5 and step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "simple", "flap"):
        from .engine import get_topology

        topo_r = get_topology(n * subgrid)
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

    for pass_idx, pass_tris in enumerate(passes):
        if pass_idx == 1 and scene.motion_arc_3d:
            arc_2d = [cam.project(p)[:2] for p in scene.motion_arc_3d]
            _draw_curved_3d_arrow(edge_draw, arc_2d, (*step_rgb, 250), max(3, lw + 1))

        for _, _, _, tri, (s0, s1, s2), centroid in pass_tris:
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
