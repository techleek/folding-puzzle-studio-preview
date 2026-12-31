"""High-DPI print & preview renderer for FoldingPuzzle.

Renders:
  1. Unfolded puzzle square image (exact vertex-to-vertex pixel mapping)
  2. Print-formatted Puzzle Page (Letter / A4 / Square at 300 DPI with crop marks)
  3. Optional Duplex Back-Side Alignment Grid Page (registered to Page 1)
  4. Step-by-Step Visual Folding Solution Sheet (with origami valley/mountain
     crease notation, moving-flap highlights, arrows, and Front/Back verification)
  5. Multi-page print-ready PDF bundle
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import io
import math
import os
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageColor, ImageDraw, ImageFont

from .engine import (
    FoldStep,
    PuzzleDesign,
    TriangleState,
    _compute_crop_rect,
    get_topology,
    reflect_4x,
)
from .guide import (
    SequentialGuide,
    build_sequential_folding_guide,
    extract_hidden_layer_edges,
    extract_pocket_insertion_overlay,
)

PAPER_SIZES_INCHES: Dict[str, Tuple[float, float]] = {
    "letter": (8.5, 11.0),
    "a4": (8.27, 11.69),
    "square": (6.0, 6.0),
}

PACKAGE_FONTS_DIR = Path(__file__).resolve().parent / "fonts"

_FONT_FILENAMES_REGULAR = ["DejaVuSans.ttf"]
_FONT_FILENAMES_BOLD = ["DejaVuSans-Bold.ttf"]
_FONT_FILENAMES_MONO = ["DejaVuSansMono.ttf"]

_FONT_PATHS_REGULAR = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
]
_FONT_PATHS_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]
_FONT_PATHS_MONO = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
]


@lru_cache(maxsize=64)
def _load_font_cached(
    size: int,
    bold: bool,
    mono: bool,
    env_dir: str,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    filenames = _FONT_FILENAMES_MONO if mono else (_FONT_FILENAMES_BOLD if bold else _FONT_FILENAMES_REGULAR)
    candidates: List[str] = []
    if env_dir:
        for name in filenames:
            candidates.append(str(Path(env_dir) / name))
    for name in filenames:
        candidates.append(str(PACKAGE_FONTS_DIR / name))
    candidates.extend(_FONT_PATHS_MONO if mono else (_FONT_PATHS_BOLD if bold else _FONT_PATHS_REGULAR))
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _load_font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    env_dir = os.environ.get("FOLDING_PUZZLE_FONT_DIR", "")
    return _load_font_cached(size, bold, mono, env_dir)


@dataclass
class PrintOptions:
    """Configuration for puzzle rendering and print page layout."""

    title: str = "FoldingPuzzle"
    paper_size: str = "letter"  # "letter", "a4", "square"
    dpi: int = 300
    puzzle_inches: float = 6.0
    cell_px: int = 240  # Must be even; 240 * 8 = 1920 px crisp master square
    back_color: str = "#BAE6FD"  # Light sky-blue ink-saving solid back squares
    gray_color: str = "#CBD5E1"  # Neutral origami gray interior squares
    grid_color: str = "#64748B"
    show_grid: bool = True
    show_back_diagonals: bool = True
    include_duplex_back: bool = True
    include_solution: bool = True
    show_3d_diagrams: bool = True
    crop_box: Optional[Tuple[float, float, float]] = None  # normalized (x0, y0, size) in [0, 1]
    foldology_tile_marks: bool = True


_MASK_CACHE: Dict[int, Tuple[Image.Image, Image.Image, Image.Image, Image.Image]] = {}


def _quarter_masks(cell_px: int) -> Tuple[Image.Image, Image.Image, Image.Image, Image.Image]:
    """Build 4 exact, mutually-exclusive, exhaustive 1-bit masks partitioning [0..S-1]^2
    into North (0), East (1), South (2), West (3) quarter-triangles.
    """
    if cell_px % 2 != 0:
        raise ValueError(f"cell_px must be even, got {cell_px}")
    if cell_px in _MASK_CACHE:
        return _MASK_CACHE[cell_px]

    buffers = [bytearray(cell_px * cell_px) for _ in range(4)]
    s = cell_px
    for ly in range(s):
        for lx in range(s):
            # Compare against main diagonal (lx == ly) and anti-diagonal (lx + ly == s - 1)
            above_main = ly < lx
            on_main = ly == lx
            above_anti = (lx + ly) < (s - 1)
            on_anti = (lx + ly) == (s - 1)
            if (above_main or on_main) and above_anti:
                q = 0  # North
            elif above_main and (not above_anti):
                q = 1  # East
            elif (not above_main) and (not above_anti) and (not on_anti):
                q = 2  # South
            elif (not above_main) and (above_anti or on_anti):
                q = 3  # West
            else:
                q = 2
            buffers[q][ly * s + lx] = 255

    masks = tuple(Image.frombytes("L", (s, s), bytes(buf)) for buf in buffers)
    _MASK_CACHE[cell_px] = masks  # type: ignore[assignment]
    return masks  # type: ignore[return-value]


def prepare_base_image(
    img: Image.Image,
    target_w_px: int,
    target_h_px: int,
    crop_box: Optional[Tuple[float, float, float]] = None,
) -> Image.Image:
    """Convert `img` to RGB and center-crop (or custom-crop) to `target_w_px x target_h_px`."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    aspect = target_w_px / float(max(1, target_h_px))
    cropped = rgb.crop(_compute_crop_rect(w, h, target_aspect=aspect, crop_box=crop_box))
    return cropped.resize((target_w_px, target_h_px), Image.Resampling.LANCZOS)


def prepare_square_base_image(
    img: Image.Image,
    target_px: int,
    crop_box: Optional[Tuple[float, float, float]] = None,
) -> Image.Image:
    """Convert `img` to RGB and center-crop (or custom square-crop) to `target_px x target_px`."""
    return prepare_base_image(img, target_px, target_px, crop_box)


def solve_2d_affine(
    src_pts: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
    dst_pts: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
) -> Tuple[float, float, float, float, float, float]:
    """Solve exact 2D affine matrix (a, b, c, d, e, f) mapping src_pts[k] -> dst_pts[k]:
        dst_x = a * src_x + b * src_y + c
        dst_y = d * src_x + e * src_y + f
    """
    (x0, y0), (x1, y1), (x2, y2) = src_pts
    (u0, v0), (u1, v1), (u2, v2) = dst_pts
    det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if abs(det) < 1e-9:
        raise ValueError("Degenerate source triangle")
    a = ((u1 - u0) * (y2 - y0) - (u2 - u0) * (y1 - y0)) / det
    b = ((x1 - x0) * (u2 - u0) - (x2 - x0) * (u1 - u0)) / det
    c = u0 - a * x0 - b * y0
    d = ((v1 - v0) * (y2 - y0) - (v2 - v0) * (y1 - y0)) / det
    e = ((x1 - x0) * (v2 - v0) - (x2 - x0) * (v1 - v0)) / det
    f = v0 - d * x0 - e * y0
    return (a, b, c, d, e, f)


def render_puzzle_image(
    base_image: Image.Image,
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
    draw_overlays: bool = True,
) -> Image.Image:
    """Render the unfolded W x H puzzle sheet at `(W * s_vis) x (H * s_vis)` pixels."""
    opts = options or PrintOptions()
    subgrid = max(1, design.subgrid)
    gw = design.grid_w
    gh = design.grid_h
    tw = design.target_w
    th = design.target_h
    sim_w = gw * subgrid
    sim_h = gh * subgrid
    unit_mult = 2 * subgrid
    s_vis = ((max(16, opts.cell_px) + unit_mult - 1) // unit_mult) * unit_mult
    s_sim = s_vis // subgrid
    half_s = s_sim // 2
    sheet_w_px = gw * s_vis
    sheet_h_px = gh * s_vis
    base_w_px = tw * s_vis
    base_h_px = th * s_vis

    sq_base = prepare_base_image(base_image, base_w_px, base_h_px, opts.crop_box)
    gray_rgb = ImageColor.getrgb(opts.gray_color)
    back_rgb = ImageColor.getrgb(opts.back_color)
    g_rgb = ImageColor.getrgb(opts.grid_color)
    back_tile = Image.new("RGB", (s_sim, s_sim), back_rgb)
    masks = _quarter_masks(s_sim)

    mark_tiles = draw_overlays and opts.show_grid and opts.foldology_tile_marks
    if mark_tiles:
        # Pre-render cell-sized origami facets (gray) and contrast X marks (back) at sub-cell s_sim
        g_base = Image.new("RGBA", (s_sim, s_sim), (*gray_rgb, 255))
        g_ov = Image.new("RGBA", (s_sim, s_sim), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(g_ov)
        facet_w = max(1, s_sim // 140)
        cx_c = cy_c = 0.5 * s_sim
        gdraw.polygon([(0, 0), (s_sim, 0), (cx_c, cy_c)], fill=(255, 255, 255, 26))
        gdraw.polygon([(s_sim, 0), (s_sim, s_sim), (cx_c, cy_c)], fill=(255, 255, 255, 8))
        gdraw.polygon([(s_sim, s_sim), (0, s_sim), (cx_c, cy_c)], fill=(15, 23, 42, 20))
        gdraw.polygon([(0, s_sim), (0, 0), (cx_c, cy_c)], fill=(15, 23, 42, 10))
        gdraw.line([(0, 0), (s_sim - 1, s_sim - 1)], fill=(g_rgb[0], g_rgb[1], g_rgb[2], 70), width=facet_w)
        gdraw.line([(s_sim - 1, 0), (0, s_sim - 1)], fill=(g_rgb[0], g_rgb[1], g_rgb[2], 70), width=facet_w)
        gray_tile = Image.alpha_composite(g_base, g_ov).convert("RGB")

        lum = 0.299 * back_rgb[0] + 0.587 * back_rgb[1] + 0.114 * back_rgb[2]
        x_col = (255, 255, 255, 118) if lum < 140.0 else (15, 23, 42, 118)
        b_base = Image.new("RGBA", (s_sim, s_sim), (*back_rgb, 255))
        b_ov = Image.new("RGBA", (s_sim, s_sim), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(b_ov)
        inset = max(3, int(round(s_sim * 0.16)))
        xw = max(2, s_sim // 68)
        bdraw.line([(inset, inset), (s_sim - 1 - inset, s_sim - 1 - inset)], fill=x_col, width=xw)
        bdraw.line([(s_sim - 1 - inset, inset), (inset, s_sim - 1 - inset)], fill=x_col, width=xw)
        back_tile_marked = Image.alpha_composite(b_base, b_ov).convert("RGB")
    else:
        gray_tile = None
        back_tile_marked = back_tile

    canvas = Image.new("RGB", (sheet_w_px, sheet_h_px), gray_rgb)
    front_map = design.front_tri_to_target
    back_ids = design.back_tri_ids

    # Render each simulation cell (i, j)
    for j in range(sim_h):
        for i in range(sim_w):
            cell_x, cell_y = i * s_sim, j * s_sim
            base_tid = (j * sim_w + i) * 4
            cell_patch = gray_tile.copy() if gray_tile is not None else Image.new("RGB", (s_sim, s_sim), gray_rgb)

            cached_transforms: Dict[Tuple[int, ...], Image.Image] = {}
            for q in range(4):
                tid = base_tid + q
                if tid in front_map:
                    u_verts = design.unfolded_verts_2x(tid)
                    t_verts = front_map[tid]
                    src_local = tuple(
                        ((vx * half_s) - cell_x, (vy * half_s) - cell_y) for vx, vy in u_verts
                    )
                    dst_base = tuple((vx * half_s, vy * half_s) for vx, vy in t_verts)
                    aff = solve_2d_affine(src_local, dst_base)  # type: ignore[arg-type]
                    key = tuple(int(round(v * 16)) for v in aff)
                    if key not in cached_transforms:
                        rounded_aff = tuple(round(v, 6) for v in aff)
                        cached_transforms[key] = sq_base.transform(
                            (s_sim, s_sim),
                            Image.Transform.AFFINE,
                            rounded_aff,
                            resample=Image.Resampling.NEAREST,
                        )
                    cell_patch.paste(cached_transforms[key], (0, 0), masks[q])
                elif tid in back_ids:
                    cell_patch.paste(back_tile_marked, (0, 0), masks[q])

            canvas.paste(cell_patch, (cell_x, cell_y))

    if draw_overlays and opts.show_grid:
        line_w = max(2, s_vis // 96)
        border_w = max(3, s_vis // 60)
        overlay = Image.new("RGBA", (sheet_w_px, sheet_h_px), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)

        if opts.foldology_tile_marks:
            # Picture-masked visual W x H gridlines drawn strictly on non-front half-seams
            # using Porter-Duff pre-blended center highlight (preserves continuous front art).
            grid_base_rgba = (g_rgb[0], g_rgb[1], g_rgb[2], 125)
            ah = 42.0 / 255.0
            ab = 125.0 / 255.0
            a_out = ah + ab * (1.0 - ah)
            grid_hi_rgba = (
                int(round((255.0 * ah + g_rgb[0] * ab * (1.0 - ah)) / a_out)),
                int(round((255.0 * ah + g_rgb[1] * ab * (1.0 - ah)) / a_out)),
                int(round((255.0 * ah + g_rgb[2] * ab * (1.0 - ah)) / a_out)),
                int(round(a_out * 255.0)),
            )
            half_w = max(1, line_w // 2)
            # Vertical boundary segments across all simulation rows j
            for k in range(1, gw):
                pos = k * s_vis
                sim_c = k * subgrid
                for j in range(sim_h):
                    y0 = j * s_sim
                    y1 = (j + 1) * s_sim - 1
                    tid_l = (j * sim_w + (sim_c - 1)) * 4 + 1
                    if tid_l not in front_map:
                        q0_f = (tid_l - 1) in front_map
                        q2_f = (tid_l + 1) in front_map
                        for d in range(half_w):
                            col = grid_hi_rgba if d == 0 else grid_base_rgba
                            ya = y0 + (d if q0_f else 0)
                            yb = y1 - ((d + 1) if q2_f else 0)
                            if ya <= yb:
                                x = pos - 1 - d
                                odraw.line([(x, ya), (x, yb)], fill=col, width=1)
                    tid_r = (j * sim_w + sim_c) * 4 + 3
                    if tid_r not in front_map:
                        q0_f = (tid_r - 3) in front_map
                        q2_f = (tid_r - 1) in front_map
                        for d in range(half_w):
                            col = grid_hi_rgba if d == 0 else grid_base_rgba
                            ya = y0 + ((d + 1) if q0_f else 0)
                            yb = y1 - (d if q2_f else 0)
                            if ya <= yb:
                                x = pos + d
                                odraw.line([(x, ya), (x, yb)], fill=col, width=1)
            # Horizontal boundary segments across all simulation cols i
            for k in range(1, gh):
                pos = k * s_vis
                sim_r = k * subgrid
                for i in range(sim_w):
                    x0 = i * s_sim
                    x1 = (i + 1) * s_sim - 1
                    tid_t = ((sim_r - 1) * sim_w + i) * 4 + 2
                    if tid_t not in front_map:
                        q3_f = (tid_t + 1) in front_map
                        q1_f = (tid_t - 1) in front_map
                        for d in range(half_w):
                            col = grid_hi_rgba if d == 0 else grid_base_rgba
                            xa = x0 + ((d + 1) if q3_f else 0)
                            xb = x1 - (d if q1_f else 0)
                            if xa <= xb:
                                y = pos - 1 - d
                                odraw.line([(xa, y), (xb, y)], fill=col, width=1)
                    tid_b = (sim_r * sim_w + i) * 4
                    if tid_b not in front_map:
                        q3_f = (tid_b + 3) in front_map
                        q1_f = (tid_b + 1) in front_map
                        for d in range(half_w):
                            col = grid_hi_rgba if d == 0 else grid_base_rgba
                            xa = x0 + (d if q3_f else 0)
                            xb = x1 - ((d + 1) if q1_f else 0)
                            if xa <= xb:
                                y = pos + d
                                odraw.line([(xa, y), (xb, y)], fill=col, width=1)
        else:
            # Visual W x H grid across the sheet (half-grid pieces visibly cross grid cells)
            for k in range(1, gw):
                pos = k * s_vis
                odraw.line([(pos, 0), (pos, sheet_h_px)], fill=(g_rgb[0], g_rgb[1], g_rgb[2], 125), width=line_w)
                odraw.line([(pos, 0), (pos, sheet_h_px)], fill=(255, 255, 255, 42), width=1)
            for k in range(1, gh):
                pos = k * s_vis
                odraw.line([(0, pos), (sheet_w_px, pos)], fill=(g_rgb[0], g_rgb[1], g_rgb[2], 125), width=line_w)
                odraw.line([(0, pos), (sheet_w_px, pos)], fill=(255, 255, 255, 42), width=1)

        odraw.rectangle(
            [(0, 0), (sheet_w_px - 1, sheet_h_px - 1)],
            outline=(30, 41, 59, 220),
            width=border_w,
        )
        canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")

    return canvas


def verify_rendered_puzzle_pixels(
    base_image: Image.Image,
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
) -> Tuple[bool, float, float]:
    """Digitally refold the rendered unfolded puzzle sheet (without grid overlay)
    and check pixel-level accuracy of:
      1. Reconstructed tw x th Front vs `base_image` (returns max/mean RGB diff)
      2. Reconstructed tw x th Back vs solid `back_color` (returns max diff)
    """
    opts = options or PrintOptions()
    subgrid = max(1, design.subgrid)
    s_vis = 64  # fast exact check resolution (divisible by 2 and 4)
    s_sim = s_vis // subgrid
    sim_tw = design.sim_target_w
    sim_th = design.sim_target_h
    w_tot = sim_tw * s_sim
    h_tot = sim_th * s_sim
    test_opts = PrintOptions(
        cell_px=s_vis,
        back_color=opts.back_color,
        gray_color=opts.gray_color,
        show_grid=False,
        crop_box=opts.crop_box,
    )
    unfolded_img = render_puzzle_image(base_image, design, test_opts, draw_overlays=False)
    expected_front = prepare_base_image(base_image, w_tot, h_tot, opts.crop_box)
    expected_back_rgb = ImageColor.getrgb(opts.back_color)

    half_s = s_sim // 2
    masks = _quarter_masks(s_sim)
    ox2, oy2 = 2 * design.target_origin[0], 2 * design.target_origin[1]

    final_state = design.states_by_step[-1]
    stacks: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in final_state:
        stacks[ts.pos_4x].append(ts)

    reconstructed_front = Image.new("RGB", (w_tot, h_tot), (0, 0, 0))
    reconstructed_back = Image.new("RGB", (w_tot, h_tot), (0, 0, 0))

    for pos_4x, stk in stacks.items():
        stk.sort(key=lambda t: t.z)
        top_ts = stk[-1]
        bot_ts = stk[0]

        tx = (pos_4x[0] >> 2) - design.target_origin[0]
        ty = (pos_4x[1] >> 2) - design.target_origin[1]
        rx, ry = pos_4x[0] & 3, pos_4x[1] & 3
        from .engine import OFFSET_4X_TO_Q
        q_target = OFFSET_4X_TO_Q[(rx, ry)]
        cell_px_x, cell_px_y = tx * s_sim, ty * s_sim

        t_local = tuple(
            (((vx - ox2) * half_s) - cell_px_x, ((vy - oy2) * half_s) - cell_px_y)
            for vx, vy in top_ts.verts_2x
        )
        u_global_top = tuple((vx * half_s, vy * half_s) for vx, vy in design.unfolded_verts_2x(top_ts.tri_id))
        aff_top = solve_2d_affine(t_local, u_global_top)  # type: ignore[arg-type]
        sampled_top = unfolded_img.transform(
            (s_sim, s_sim),
            Image.Transform.AFFINE,
            tuple(round(v, 6) for v in aff_top),
            resample=Image.Resampling.NEAREST,
        )
        reconstructed_front.paste(sampled_top, (cell_px_x, cell_px_y), masks[q_target])

        b_local = tuple(
            (((vx - ox2) * half_s) - cell_px_x, ((vy - oy2) * half_s) - cell_px_y)
            for vx, vy in bot_ts.verts_2x
        )
        u_global_bot = tuple((vx * half_s, vy * half_s) for vx, vy in design.unfolded_verts_2x(bot_ts.tri_id))
        aff_bot = solve_2d_affine(b_local, u_global_bot)  # type: ignore[arg-type]
        sampled_bot = unfolded_img.transform(
            (s_sim, s_sim),
            Image.Transform.AFFINE,
            tuple(round(v, 6) for v in aff_bot),
            resample=Image.Resampling.NEAREST,
        )
        reconstructed_back.paste(sampled_bot, (cell_px_x, cell_px_y), masks[q_target])

    p_front = reconstructed_front.tobytes()
    p_exp = expected_front.tobytes()
    back_bytes = reconstructed_back.tobytes()

    total_abs = 0
    count_channels = 0
    max_back_err = 0.0

    for y in range(h_tot):
        ly = y % s_sim
        for x in range(w_tot):
            lx = x % s_sim
            if lx == ly or (lx + ly) == (s_sim - 1):
                continue
            off = (y * w_tot + x) * 3
            total_abs += (
                abs(p_front[off] - p_exp[off])
                + abs(p_front[off + 1] - p_exp[off + 1])
                + abs(p_front[off + 2] - p_exp[off + 2])
            )
            count_channels += 3
            err = max(
                abs(back_bytes[off] - expected_back_rgb[0]),
                abs(back_bytes[off + 1] - expected_back_rgb[1]),
                abs(back_bytes[off + 2] - expected_back_rgb[2]),
            )
            if err > max_back_err:
                max_back_err = float(err)

    mean_front_err = total_abs / max(1, count_channels)
    passed = (mean_front_err < 1.0) and (max_back_err == 0.0)
    return passed, mean_front_err, max_back_err


def _draw_crop_marks(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    box_w: int,
    dpi: int,
    box_h: Optional[int] = None,
) -> None:
    """Draw clean printer's crop/scissor marks around [x0, y0, x0+box_w, y0+box_h]."""
    bh = box_w if box_h is None else box_h
    gap = max(8, int(0.05 * dpi))
    length = max(24, int(0.22 * dpi))
    w = max(2, dpi // 120)
    col = (51, 65, 85)
    x1, y1 = x0 + box_w, y0 + bh

    # Top-left
    draw.line([(x0 - gap - length, y0), (x0 - gap, y0)], fill=col, width=w)
    draw.line([(x0, y0 - gap - length), (x0, y0 - gap)], fill=col, width=w)
    # Top-right
    draw.line([(x1 + gap, y0), (x1 + gap + length, y0)], fill=col, width=w)
    draw.line([(x1, y0 - gap - length), (x1, y0 - gap)], fill=col, width=w)
    # Bottom-left
    draw.line([(x0 - gap - length, y1), (x0 - gap, y1)], fill=col, width=w)
    draw.line([(x0, y1 + gap), (x0, y1 + gap + length)], fill=col, width=w)
    # Bottom-right
    draw.line([(x1 + gap, y1), (x1 + gap + length, y1)], fill=col, width=w)
    draw.line([(x1, y1 + gap), (x1, y1 + gap + length)], fill=col, width=w)


def _page_geometry(
    options: PrintOptions, aspect_wh: float = 1.0
) -> Tuple[int, int, int, int, int, int]:
    """Return (page_w_px, page_h_px, box_x, box_y, box_w_px, box_h_px) so front & back pages register 1:1."""
    key = options.paper_size.lower()
    if key not in PAPER_SIZES_INCHES:
        key = "letter"
    pw_in, ph_in = PAPER_SIZES_INCHES[key]
    dpi = options.dpi
    pw, ph = int(round(pw_in * dpi)), int(round(ph_in * dpi))
    asp = max(0.1, float(aspect_wh))

    if key == "square":
        margin = int(round(0.25 * dpi))
        avail_w = pw - 2 * margin
        avail_h = ph - 2 * margin
        if asp >= 1.0:
            box_w = avail_w
            box_h = max(1, int(round(box_w / asp)))
            if box_h > avail_h:
                box_h = avail_h
                box_w = max(1, int(round(box_h * asp)))
        else:
            box_h = avail_h
            box_w = max(1, int(round(box_h * asp)))
            if box_w > avail_w:
                box_w = avail_w
                box_h = max(1, int(round(box_w / asp)))
        bx = (pw - box_w) // 2
        by = (ph - box_h) // 2
        return pw, ph, bx, by, box_w, box_h

    max_w_in = pw_in - 1.1
    max_h_in = ph_in - 2.6
    target_long = max(2.5, options.puzzle_inches)
    if asp >= 1.0:
        w_in = min(target_long, max_w_in, max_h_in * asp)
        h_in = w_in / asp
    else:
        h_in = min(target_long, max_h_in, max_w_in / asp)
        w_in = h_in * asp
    box_w = int(round(w_in * dpi))
    box_h = int(round(h_in * dpi))
    bx = (pw - box_w) // 2
    by = int(round(1.35 * dpi)) + ((ph - int(round(2.45 * dpi)) - box_h) // 2)
    return pw, ph, bx, by, box_w, box_h


def render_printable_puzzle_page(
    base_image: Image.Image,
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
) -> Image.Image:
    """Render Page 1: Print-ready unfolded puzzle page with header, instructions & crop marks."""
    opts = options or PrintOptions()
    dpi = opts.dpi
    aspect_wh = design.grid_w / float(max(1, design.grid_h))
    pw, ph, bx, by, box_w, box_h = _page_geometry(opts, aspect_wh=aspect_wh)
    page = Image.new("RGB", (pw, ph), (255, 255, 255))
    draw = ImageDraw.Draw(page)

    puzzle_sq = render_puzzle_image(base_image, design, opts, draw_overlays=True)
    puzzle_resized = puzzle_sq.resize((box_w, box_h), Image.Resampling.LANCZOS)
    page.paste(puzzle_resized, (bx, by))
    _draw_crop_marks(draw, bx, by, box_w, dpi, box_h=box_h)

    if opts.paper_size.lower() != "square":
        f_title = _load_font(max(18, int(0.22 * dpi)), bold=True)
        text_x = bx if box_w >= int(5.5 * dpi) else int(0.55 * dpi)
        text_w = max(1, pw - 2 * text_x)
        header_y = int(0.48 * dpi)
        title_txt = opts.title
        for scale in (0.22, 0.20, 0.18, 0.16, 0.14, 0.125, 0.11):
            cand_title = _load_font(max(12, int(scale * dpi)), bold=True)
            tbox = draw.textbbox((0, 0), title_txt, font=cand_title)
            f_title = cand_title
            if (tbox[2] - tbox[0]) <= text_w:
                break
        else:
            while len(title_txt) > 1:
                cand_txt = title_txt[:-1].rstrip() + "…"
                tbox = draw.textbbox((0, 0), cand_txt, font=f_title)
                if (tbox[2] - tbox[0]) <= text_w:
                    title_txt = cand_txt
                    break
                title_txt = title_txt[:-1]
        draw.text((text_x, header_y), title_txt, fill=(15, 23, 42), font=f_title)
        badge_txt = (
            f"{design.difficulty.upper()}  •  {design.grid_w}×{design.grid_h} → "
            f"{design.target_w}×{design.target_h}"
            + ("  •  HALF-GRID" if design.subgrid > 1 else "")
            + f"  •  SEED #{design.seed}"
            + (
                f"  •  RATING {design.metrics.deductive_score:.0f}/100 ({design.metrics.difficulty_grade.upper()})"
                if design.metrics.deductive_score is not None and design.metrics.difficulty_grade
                else ""
            )
        )
        f_meta = _load_font(max(9, int(0.11 * dpi)), mono=True)
        for scale in (0.11, 0.10, 0.092, 0.082, 0.072):
            cand_meta = _load_font(max(9, int(scale * dpi)), mono=True)
            mbox = draw.textbbox((0, 0), badge_txt, font=cand_meta)
            f_meta = cand_meta
            if (mbox[2] - mbox[0]) <= text_w:
                break
        draw.text((text_x, header_y + int(0.30 * dpi)), badge_txt, fill=(71, 85, 105), font=f_meta)

        # Goal instructions at bottom
        fy = by + box_h + int(0.36 * dpi)
        half_note = " (including ½-grid lines)" if design.subgrid > 1 else ""
        sheet_shape = "square" if design.grid_w == design.grid_h else "rectangle"
        targ_shape = "square" if design.target_w == design.target_h else "rectangle"
        cut_w_in = box_w / float(dpi)
        cut_h_in = box_h / float(dpi)
        rules = [
            f"1. Cut cleanly along the outer {sheet_shape} border ({cut_w_in:.1f}\" × {cut_h_in:.1f}\").",
            f"2. Fold into a flat {design.target_w}×{design.target_h} {targ_shape} using horizontal, vertical, or 45° diagonal creases{half_note}:",
            "   • FRONT SIDE must show the complete reassembled picture.",
            "   • BACK SIDE must show ONLY the solid colored back squares (all gray squares fold inside).",
        ]
        f_sub = _load_font(max(12, int(0.11 * dpi)), bold=False)
        f_foot = _load_font(max(11, int(0.105 * dpi)), bold=False)
        for r_scale in (1.0, 0.92, 0.85, 0.78):
            cand_sub = _load_font(max(10, int(0.11 * r_scale * dpi)), bold=False)
            cand_foot = _load_font(max(9, int(0.105 * r_scale * dpi)), bold=False)
            f_sub, f_foot = cand_sub, cand_foot
            if all(
                (draw.textbbox((0, 0), ln, font=(cand_sub if i < 2 else cand_foot))[2]
                 - draw.textbbox((0, 0), ln, font=(cand_sub if i < 2 else cand_foot))[0]) <= text_w
                for i, ln in enumerate(rules)
            ):
                break
        line_step = int(0.165 * dpi)
        rendered_rules: List[Tuple[str, bool]] = []
        for idx, line in enumerate(rules):
            is_main = idx < 2
            fnt = f_sub if is_main else f_foot
            lbox = draw.textbbox((0, 0), line, font=fnt)
            if (lbox[2] - lbox[0]) <= text_w:
                rendered_rules.append((line, is_main))
            else:
                indent = "   " if line.startswith("   ") else ""
                indent_w = (draw.textbbox((0, 0), indent, font=fnt)[2] - draw.textbbox((0, 0), indent, font=fnt)[0]) if indent else 0
                wrapped = _wrap_text(line.strip(), fnt, max(40, text_w - indent_w), draw)
                for w_i, w_ln in enumerate(wrapped):
                    rendered_rules.append(((indent + w_ln) if (indent and w_i == 0) else (f"{indent}  {w_ln}" if indent else w_ln), is_main))
        max_fy = ph - int(0.25 * dpi)
        for r_i, (line, is_main) in enumerate(rendered_rules):
            ly = fy + r_i * line_step
            if ly + int(0.12 * dpi) > max_fy:
                break
            draw.text(
                (text_x, ly),
                line,
                fill=(30, 41, 59) if is_main else (71, 85, 105),
                font=f_sub if is_main else f_foot,
            )

    return page


def render_back_grid_image(
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
) -> Image.Image:
    """Render Page 2: Duplex Back-Side Alignment Grid registered identically to Page 1."""
    opts = options or PrintOptions()
    dpi = opts.dpi
    aspect_wh = design.grid_w / float(max(1, design.grid_h))
    pw, ph, bx, by, box_w, box_h = _page_geometry(opts, aspect_wh=aspect_wh)
    # Mirror horizontal x for long-edge duplex flip (since bx is centered, pw - bx - box_w == bx,
    # and mirroring explicitly guarantees exact registration even if asymmetric!)
    bx_mirrored = pw - bx - box_w

    page = Image.new("RGB", (pw, ph), (255, 255, 255))
    draw = ImageDraw.Draw(page)
    gw = design.grid_w
    gh = design.grid_h

    # Subtle diagonal helper lines if enabled
    if opts.show_back_diagonals:
        diag_col = (226, 232, 240)
        for j in range(gh):
            for i in range(gw):
                x0 = bx_mirrored + int(round(i * box_w / gw))
                y0 = by + int(round(j * box_h / gh))
                x1 = bx_mirrored + int(round((i + 1) * box_w / gw))
                y1 = by + int(round((j + 1) * box_h / gh))
                draw.line([(x0, y0), (x1, y1)], fill=diag_col, width=max(1, dpi // 200))
                draw.line([(x1, y0), (x0, y1)], fill=diag_col, width=max(1, dpi // 200))

    # Crisp orthogonal alignment grid
    grid_col = (148, 163, 184)
    major_col = (100, 116, 139)
    for k in range(gw + 1):
        gx = bx_mirrored + int(round(k * box_w / gw))
        is_mid = (k == gw // 2) or (k == 0) or (k == gw)
        col = major_col if is_mid else grid_col
        w = max(2, dpi // 110) if is_mid else max(1, dpi // 160)
        draw.line([(gx, by), (gx, by + box_h)], fill=col, width=w)
    for k in range(gh + 1):
        gy = by + int(round(k * box_h / gh))
        is_mid = (k == gh // 2) or (k == 0) or (k == gh)
        col = major_col if is_mid else grid_col
        w = max(2, dpi // 110) if is_mid else max(1, dpi // 160)
        draw.line([(bx_mirrored, gy), (bx_mirrored + box_w, gy)], fill=col, width=w)

    _draw_crop_marks(draw, bx_mirrored, by, box_w, dpi, box_h=box_h)

    if opts.paper_size.lower() != "square":
        text_x = bx_mirrored if box_w >= int(5.5 * dpi) else int(0.55 * dpi)
        text_w = max(1, pw - 2 * text_x)
        back_hdr = f"REVERSE ALIGNMENT GRID  •  DUPLEX PRINT (FLIP ON LONG EDGE)  •  SEED #{design.seed}"
        f_meta = _load_font(max(9, int(0.10 * dpi)), mono=True)
        for scale in (0.10, 0.092, 0.084, 0.076, 0.068):
            cand_meta = _load_font(max(8, int(scale * dpi)), mono=True)
            mbox = draw.textbbox((0, 0), back_hdr, font=cand_meta)
            f_meta = cand_meta
            if (mbox[2] - mbox[0]) <= text_w:
                break
        draw.text(
            (text_x, int(0.55 * dpi)),
            back_hdr,
            fill=(148, 163, 184),
            font=f_meta,
        )

    return page


def _step_style(step: FoldStep) -> Tuple[str, Tuple[int, int, int], Tuple[int, int, int, int]]:
    """Return `(badge_label, rgb_color, flap_tint_rgba)` for a fold step."""
    if step.fold_type == "precrease":
        return "PRE-CREASE", (15, 118, 110), (0, 0, 0, 0)
    if step.fold_type == "weave_tuck":
        return "WEAVE TUCK", (5, 150, 105), (16, 185, 129, 44)
    if step.fold_type == "miter_squash":
        return "MITER SQUASH", (180, 83, 9), (245, 158, 11, 46)
    if step.fold_type == "turn_over":
        return "TURN OVER", (51, 65, 85), (0, 0, 0, 0)
    if step.fold_type == "rotate":
        cp = step.compound_params or {}
        rot_deg = int(cp.get("rot_deg", 0))  # type: ignore[arg-type]
        if rot_deg == 180:
            label = "ROTATE 180°"
        elif rot_deg == 90:
            label = "ROTATE 90° CW"
        elif rot_deg == -90:
            label = "ROTATE 90° CCW"
        else:
            label = "ROTATE"
        return label, (51, 65, 85), (0, 0, 0, 0)
    if step.fold_type == "squash":
        return "SQUASH FOLD", (180, 83, 9), (245, 158, 11, 64)
    if step.fold_type == "swivel":
        return "SWIVEL FOLD", (180, 83, 9), (245, 158, 11, 64)
    if step.fold_type == "waterbomb":
        return "WATERBOMB", (15, 118, 110), (20, 184, 166, 62)
    if step.fold_type == "sink":
        return "CLOSED SINK", (67, 56, 202), (99, 102, 241, 64)
    if step.fold_type == "cp_collapse":
        is_cyc = bool(step.compound_params and step.compound_params.get("is_cyclic"))
        label = "CYCLIC CP COLLAPSE" if is_cyc else "CP COLLAPSE"
        return label, (3, 105, 161), (14, 165, 233, 24)
    if step.fold_type == "twist":
        return "SQUARE TWIST", (190, 24, 93), (236, 72, 153, 58)
    if step.fold_type == "pocket_tuck":
        label = "FLAP TUCK" if step.is_subset else "POCKET TUCK"
        return label, (5, 150, 105), (16, 185, 129, 58)
    if step.fold_type == "inside_reverse":
        return "INSIDE-REVERSE", (126, 34, 206), (147, 51, 234, 58)
    if step.is_subset or step.fold_type == "flap":
        if step.valley:
            return "FLAP VALLEY", (29, 78, 216), (37, 99, 235, 64)
        return "FLAP MOUNTAIN", (190, 18, 60), (225, 29, 72, 64)
    if step.valley:
        return "VALLEY", (29, 78, 216), (37, 99, 235, 52)
    return "MOUNTAIN", (190, 18, 60), (225, 29, 72, 52)


MULTI_CREASE_COLLAPSE_TYPES = frozenset({
    "cp_collapse",
    "twist",
    "miter_squash",
    "waterbomb",
    "squash",
    "swivel",
})


def _extract_collapse_push_arrows(
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    subgrid: int = 1,
) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Derive 1-3 well-spaced Yoshizawa-Randlett push-in arrows (in visual grid coords)
    from the dominant rigid-motion clusters between `pre_state` and `post_state`."""
    if not step.moved_tri_ids or len(pre_state) != len(post_state):
        return []
    scale4 = 4.0 * max(1, subgrid)

    # Identify top-of-stack visible triangles in pre_state so we prioritize visible flaps
    top_by_pos: Dict[Tuple[int, int], Tuple[int, int]] = {}
    for ts in pre_state:
        cur = top_by_pos.get(ts.pos_4x)
        if cur is None or ts.z > cur[0]:
            top_by_pos[ts.pos_4x] = (ts.z, ts.tri_id)
    visible_pre = {tid for _, tid in top_by_pos.values()}

    # Paper footprint in visual grid coordinates (for clamping arrow endpoints cleanly)
    min_gx = min(vx for ts in pre_state for vx, _ in ts.verts_2x) / (2.0 * max(1, subgrid))
    max_gx = max(vx for ts in pre_state for vx, _ in ts.verts_2x) / (2.0 * max(1, subgrid))
    min_gy = min(vy for ts in pre_state for _, vy in ts.verts_2x) / (2.0 * max(1, subgrid))
    max_gy = max(vy for ts in pre_state for _, vy in ts.verts_2x) / (2.0 * max(1, subgrid))

    clusters: Dict[Tuple[int, int, int, int, int, int], List[int]] = defaultdict(list)
    for tid in step.moved_tri_ids:
        if tid < 0 or tid >= len(pre_state):
            continue
        ts0 = pre_state[tid]
        ts1 = post_state[tid]
        v0 = ts0.verts_2x
        v1 = ts1.verts_2x
        dx0, dy0 = v0[1][0] - v0[0][0], v0[1][1] - v0[0][1]
        ex0, ey0 = v0[2][0] - v0[0][0], v0[2][1] - v0[0][1]
        det0 = dx0 * ey0 - dy0 * ex0
        if det0 == 0:
            continue
        dx1, dy1 = v1[1][0] - v1[0][0], v1[1][1] - v1[0][1]
        ex1, ey1 = v1[2][0] - v1[0][0], v1[2][1] - v1[0][1]
        ma = int(round((dx1 * ey0 - ex1 * dy0) / det0))
        mb = int(round((-dx1 * ex0 + ex1 * dx0) / det0))
        mc = int(round((dy1 * ey0 - ey1 * dy0) / det0))
        md = int(round((-dy1 * ex0 + ey1 * dx0) / det0))
        tx = v1[0][0] - (ma * v0[0][0] + mb * v0[0][1])
        ty = v1[0][1] - (mc * v0[0][0] + md * v0[0][1])
        if (ma, mb, mc, md, tx, ty) == (1, 0, 0, 1, 0, 0):
            continue
        clusters[(ma, mb, mc, md, tx, ty)].append(tid)

    cands: List[Tuple[int, int, float, float, float, float, float]] = []
    for tids in clusters.values():
        if len(tids) < 2:
            continue
        n = float(len(tids))
        px = sum(pre_state[t].pos_4x[0] for t in tids) / (scale4 * n)
        py = sum(pre_state[t].pos_4x[1] for t in tids) / (scale4 * n)
        qx = sum(post_state[t].pos_4x[0] for t in tids) / (scale4 * n)
        qy = sum(post_state[t].pos_4x[1] for t in tids) / (scale4 * n)
        dist = math.hypot(qx - px, qy - py)
        if dist < 0.45:
            continue
        vis_cnt = sum(1 for t in tids if t in visible_pre)
        cands.append((vis_cnt, len(tids), dist, px, py, qx, qy))

    cands.sort(key=lambda c: (-c[0], -c[1], -round(c[2], 3), round(c[3], 3), round(c[4], 3)))
    max_arrows = 3 if step.fold_type in ("cp_collapse", "twist") else 2
    chosen: List[Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = []
    pad = 0.25
    lo_x = min_gx + pad
    hi_x = max(lo_x, max_gx - pad)
    lo_y = min_gy + pad
    hi_y = max(lo_y, max_gy - pad)

    for _vis, _cnt, dist, px, py, qx, qy in cands:
        ux, uy = (qx - px) / dist, (qy - py) / dist
        alen = min(max(0.85, dist * 0.60), 1.65)
        sx = min(hi_x, max(lo_x, px - ux * 0.12))
        sy = min(hi_y, max(lo_y, py - uy * 0.12))
        ex = min(hi_x, max(lo_x, sx + ux * alen))
        ey = min(hi_y, max(lo_y, sy + uy * alen))
        if math.hypot(ex - sx, ey - sy) < 0.45:
            continue
        dup = False
        for (os_x, os_y), _oe, (oux, ouy) in chosen:
            if math.hypot(sx - os_x, sy - os_y) < 1.35 and (ux * oux + uy * ouy) > 0.60:
                dup = True
                break
        if dup:
            continue
        chosen.append(((sx, sy), (ex, ey), (ux, uy)))
        if len(chosen) >= max_arrows:
            break

    if not chosen:
        n = float(len(step.moved_tri_ids))
        px = sum(pre_state[t].pos_4x[0] for t in step.moved_tri_ids) / (scale4 * n)
        py = sum(pre_state[t].pos_4x[1] for t in step.moved_tri_ids) / (scale4 * n)
        qx = sum(post_state[t].pos_4x[0] for t in step.moved_tri_ids) / (scale4 * n)
        qy = sum(post_state[t].pos_4x[1] for t in step.moved_tri_ids) / (scale4 * n)
        dist = math.hypot(qx - px, qy - py)
        if dist >= 0.30:
            ux, uy = (qx - px) / dist, (qy - py) / dist
            alen = min(max(0.75, dist * 0.65), 1.55)
            chosen.append(((px, py), (px + ux * alen, py + uy * alen), (ux, uy)))

    return [(s, e) for s, e, _ in chosen]


def _extract_collapse_pinch_vertices_from_segments(
    segments: Sequence[Tuple[Tuple[float, float], Tuple[float, float], str]],
) -> List[Tuple[float, float]]:
    """Return active interior crease intersection vertices (degree >= 4 or mixed-polarity degree >= 3)."""
    if not segments:
        return []
    inc: Dict[Tuple[int, int], List[str]] = defaultdict(list)
    for (ax, ay), (bx, by), pol in segments:
        ka = (int(round(ax * 100.0)), int(round(ay * 100.0)))
        kb = (int(round(bx * 100.0)), int(round(by * 100.0)))
        if ka == kb:
            continue
        inc[ka].append(pol)
        inc[kb].append(pol)
    pts: List[Tuple[float, float]] = []
    for (kx, ky), pols in sorted(inc.items()):
        if len(pols) >= 4 or (len(pols) >= 3 and ("M" in pols) and ("V" in pols)):
            pts.append((kx / 100.0, ky / 100.0))
    return pts


def _extract_collapse_pinch_vertices(
    step: FoldStep,
) -> List[Tuple[float, float]]:
    """Return active interior crease intersection vertices from `step.crease_segments`."""
    return _extract_collapse_pinch_vertices_from_segments(step.crease_segments)


def _tri_rigid_sig(
    ts0: TriangleState,
    ts1: TriangleState,
) -> Optional[Tuple[int, int, int, int, int, int, bool]]:
    """Exact integer 2D rigid-motion signature `(ma, mb, mc, md, tx, ty, nz_flipped)` from `ts0` to `ts1`."""
    v0 = ts0.verts_2x
    v1 = ts1.verts_2x
    dx0, dy0 = v0[1][0] - v0[0][0], v0[1][1] - v0[0][1]
    ex0, ey0 = v0[2][0] - v0[0][0], v0[2][1] - v0[0][1]
    det0 = dx0 * ey0 - dy0 * ex0
    if det0 == 0:
        return None
    dx1, dy1 = v1[1][0] - v1[0][0], v1[1][1] - v1[0][1]
    ex1, ey1 = v1[2][0] - v1[0][0], v1[2][1] - v1[0][1]
    ma = int(round((dx1 * ey0 - ex1 * dy0) / det0))
    mb = int(round((-dx1 * ex0 + ex1 * dx0) / det0))
    mc = int(round((dy1 * ey0 - ey1 * dy0) / det0))
    md = int(round((-dy1 * ex0 + ey1 * dx0) / det0))
    tx = v1[0][0] - (ma * v0[0][0] + mb * v0[0][1])
    ty = v1[0][1] - (mc * v0[0][0] + md * v0[0][1])
    return (ma, mb, mc, md, tx, ty, ts0.nz != ts1.nz)


def _merge_collinear_2x_segments(
    unit_segs: Sequence[Tuple[Tuple[int, int], Tuple[int, int], str]],
    subgrid: int = 1,
) -> List[Tuple[Tuple[float, float], Tuple[float, float], str]]:
    """Merge touching collinear 2x integer crease segments with matching polarity."""
    groups: Dict[Tuple[str, int, int, int], List[Tuple[int, int, Tuple[int, int], Tuple[int, int]]]] = defaultdict(list)
    for p0, p1, pol in unit_segs:
        if p0 == p1:
            continue
        a, b = (p0, p1) if p0 < p1 else (p1, p0)
        dx, dy = b[0] - a[0], b[1] - a[1]
        g = math.gcd(abs(dx), abs(dy))
        if g == 0:
            continue
        ux, uy = dx // g, dy // g
        line_c = a[0] * uy - a[1] * ux
        s0 = a[0] * ux + a[1] * uy
        s1 = b[0] * ux + b[1] * uy
        if s0 > s1:
            s0, s1 = s1, s0
            a, b = b, a
        groups[(pol, ux, uy, line_c)].append((s0, s1, a, b))

    inv_s = 1.0 / (2.0 * max(1, subgrid))
    merged: List[Tuple[Tuple[float, float], Tuple[float, float], str]] = []
    for (pol, _ux, _uy, _c), items in sorted(groups.items()):
        items.sort(key=lambda it: (it[0], it[1]))
        cur_s0, cur_s1, cur_a, cur_b = items[0]
        for s0, s1, a, b in items[1:]:
            if s0 <= cur_s1:
                if s1 > cur_s1:
                    cur_s1 = s1
                    cur_b = b
            else:
                merged.append(((cur_a[0] * inv_s, cur_a[1] * inv_s), (cur_b[0] * inv_s, cur_b[1] * inv_s), pol))
                cur_s0, cur_s1, cur_a, cur_b = s0, s1, a, b
        merged.append(((cur_a[0] * inv_s, cur_a[1] * inv_s), (cur_b[0] * inv_s, cur_b[1] * inv_s), pol))
    return merged


def _extract_collapse_layer_creases(
    topo: Any,
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    subgrid: int = 1,
) -> Tuple[
    List[Tuple[Tuple[float, float], Tuple[float, float], str]],
    List[Tuple[Tuple[float, float], Tuple[float, float], str]],
]:
    """Classify active collapse creases into `(top_visible_segments, hidden_only_segments)`.

    Top-layer creases connect two triangles that are both on the visible top surface of
    `pre_state`. Hidden-layer creases lie exclusively on folded-under layers and never
    collide with top-layer segments.
    """
    if len(pre_state) != len(post_state) or not pre_state:
        return list(step.crease_segments), []

    max_z: Dict[Tuple[int, int], int] = {}
    for ts in pre_state:
        cur = max_z.get(ts.pos_4x)
        if cur is None or ts.z > cur:
            max_z[ts.pos_4x] = ts.z
    top_tids = {ts.tri_id for ts in pre_state if ts.z == max_z[ts.pos_4x]}

    xfs: Dict[int, Optional[Tuple[int, int, int, int, int, int, bool]]] = {
        ts.tri_id: _tri_rigid_sig(pre_state[ts.tri_id], post_state[ts.tri_id])
        for ts in pre_state
    }

    top_unit: Dict[Tuple[Tuple[int, int], Tuple[int, int]], str] = {}
    hidden_unit: Dict[Tuple[Tuple[int, int], Tuple[int, int]], str] = {}

    for ta, tb in topo.edges:
        if xfs.get(ta) == xfs.get(tb):
            continue
        va = pre_state[ta].verts_2x
        vb = pre_state[tb].verts_2x
        shared = [v for v in va if v in vb]
        if len(shared) != 2:
            continue
        p0, p1 = (shared[0], shared[1]) if shared[0] < shared[1] else (shared[1], shared[0])
        hi = ta if post_state[ta].z >= post_state[tb].z else tb
        pol = "M" if post_state[hi].nz == pre_state[hi].nz else "V"
        if (ta in top_tids) and (tb in top_tids):
            top_unit[(p0, p1)] = pol
        else:
            hidden_unit.setdefault((p0, p1), pol)

    top_segs = _merge_collinear_2x_segments(
        [(p0, p1, pol) for (p0, p1), pol in top_unit.items()],
        subgrid=subgrid,
    )
    hidden_segs = _merge_collinear_2x_segments(
        [(p0, p1, pol) for (p0, p1), pol in hidden_unit.items() if (p0, p1) not in top_unit],
        subgrid=subgrid,
    )
    if not top_segs and not hidden_segs:
        return list(step.crease_segments), []
    return top_segs, hidden_segs


def _extract_collapse_anchor(
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    subgrid: int = 1,
) -> Tuple[
    List[List[Tuple[float, float]]],
    List[Tuple[Tuple[float, float], Tuple[float, float]]],
    Optional[Tuple[float, float]],
]:
    """Identify the stationary top-visible anchor region ("HOLD FLAT") for a collapse step."""
    if len(pre_state) != len(post_state) or not pre_state:
        return [], [], None

    max_z: Dict[Tuple[int, int], int] = {}
    for ts in pre_state:
        cur = max_z.get(ts.pos_4x)
        if cur is None or ts.z > cur:
            max_z[ts.pos_4x] = ts.z

    inv_s = 1.0 / (2.0 * max(1, subgrid))
    stat_tris: List[List[Tuple[float, float]]] = []
    edge_counts: Dict[Tuple[Tuple[int, int], Tuple[int, int]], int] = defaultdict(int)
    cell_stat_q: Dict[Tuple[int, int], int] = defaultdict(int)

    for ts0 in pre_state:
        if ts0.z != max_z[ts0.pos_4x]:
            continue
        ts1 = post_state[ts0.tri_id]
        if ts0.verts_2x != ts1.verts_2x or ts0.nz != ts1.nz:
            continue
        v = ts0.verts_2x
        stat_tris.append([(vx * inv_s, vy * inv_s) for vx, vy in v])
        for k in range(3):
            a, b = v[k], v[(k + 1) % 3]
            ek = (a, b) if a < b else (b, a)
            edge_counts[ek] += 1
        cell_stat_q[(ts0.pos_4x[0] >> 2, ts0.pos_4x[1] >> 2)] += 1

    if not stat_tris:
        return [], [], None

    boundary_edges = [
        ((a[0] * inv_s, a[1] * inv_s), (b[0] * inv_s, b[1] * inv_s))
        for (a, b), cnt in sorted(edge_counts.items())
        if cnt == 1
    ]

    # Pick a clean label center inside the largest 4-connected stationary cell block
    stat_area_vis = len(stat_tris) / (4.0 * max(1, subgrid) * max(1, subgrid))
    label_center: Optional[Tuple[float, float]] = None
    if stat_area_vis >= 1.5:
        full_cells = {c for c, cnt in cell_stat_q.items() if cnt >= 3}
        if not full_cells:
            full_cells = set(cell_stat_q.keys())
        visited: set[Tuple[int, int]] = set()
        best_comp: List[Tuple[int, int]] = []
        for c in sorted(full_cells):
            if c in visited:
                continue
            comp: List[Tuple[int, int]] = []
            q = [c]
            visited.add(c)
            while q:
                cx, cy = q.pop()
                comp.append((cx, cy))
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if (nx, ny) in full_cells and (nx, ny) not in visited:
                        visited.add((nx, ny))
                        q.append((nx, ny))
            if len(comp) > len(best_comp):
                best_comp = comp
        if best_comp:
            mean_x = sum(c[0] + 0.5 for c in best_comp) / len(best_comp)
            mean_y = sum(c[1] + 0.5 for c in best_comp) / len(best_comp)
            # Snap to the interior cell closest to the component mean so the badge sits cleanly inside
            best_c = min(
                best_comp,
                key=lambda c: (
                    (c[0] + 0.5 - mean_x) ** 2 + (c[1] + 0.5 - mean_y) ** 2,
                    c[1],
                    c[0],
                ),
            )
            # Use exact mean if it lies in a stationary cell; otherwise snapped interior cell
            mean_cell = (int(math.floor(mean_x)), int(math.floor(mean_y)))
            lx, ly = (mean_x, mean_y) if mean_cell in full_cells else (best_c[0] + 0.5, best_c[1] + 0.5)
            label_center = (lx / float(max(1, subgrid)), ly / float(max(1, subgrid)))

    return stat_tris, boundary_edges, label_center


def _extract_collapse_landmarks(
    pre_state: Sequence[TriangleState],
    post_state: Sequence[TriangleState],
    step: FoldStep,
    subgrid: int = 1,
) -> List[Tuple[str, Tuple[float, float], Tuple[float, float]]]:
    """Select 1-3 Yoshizawa-Randlett registration landmarks `[('A', start, end), ...]`
    on distinct outer moving flaps so the folder can match grab points to landing points."""
    if not step.moved_tri_ids or len(pre_state) != len(post_state):
        return []
    inv_s = 1.0 / (2.0 * max(1, subgrid))

    max_z: Dict[Tuple[int, int], int] = {}
    for ts in pre_state:
        cur = max_z.get(ts.pos_4x)
        if cur is None or ts.z > cur:
            max_z[ts.pos_4x] = ts.z
    top_tids = {ts.tri_id for ts in pre_state if ts.z == max_z[ts.pos_4x]}

    # Identify outer boundary edges and corners of the visible paper footprint
    vis_edge_counts: Dict[Tuple[Tuple[int, int], Tuple[int, int]], int] = defaultdict(int)
    for tid in top_tids:
        v = pre_state[tid].verts_2x
        for k in range(3):
            a, b = v[k], v[(k + 1) % 3]
            ek = (a, b) if a < b else (b, a)
            vis_edge_counts[ek] += 1

    outer_dirs: Dict[Tuple[int, int], set[Tuple[int, int]]] = defaultdict(set)
    for (a, b), cnt in vis_edge_counts.items():
        if cnt != 1:
            continue
        dx, dy = b[0] - a[0], b[1] - a[1]
        g = math.gcd(abs(dx), abs(dy))
        if g > 0:
            ux, uy = dx // g, dy // g
            if (ux, uy) < (0, 0):
                ux, uy = -ux, -uy
            outer_dirs[a].add((ux, uy))
            outer_dirs[b].add((ux, uy))

    # Group visible moving triangles by exact 2D rigid motion
    clusters: Dict[Tuple[int, int, int, int, int, int, bool], List[int]] = defaultdict(list)
    for tid in step.moved_tri_ids:
        if tid < 0 or tid >= len(pre_state) or tid not in top_tids:
            continue
        sig = _tri_rigid_sig(pre_state[tid], post_state[tid])
        if sig is None or sig == (1, 0, 0, 1, 0, 0, False):
            continue
        clusters[sig].append(tid)

    # Fallback to all moving triangles if none are top-visible
    if not clusters:
        for tid in step.moved_tri_ids:
            if tid < 0 or tid >= len(pre_state):
                continue
            sig = _tri_rigid_sig(pre_state[tid], post_state[tid])
            if sig is None or sig == (1, 0, 0, 1, 0, 0, False):
                continue
            clusters[sig].append(tid)

    cands: List[Tuple[float, Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = []
    min_tris = 4 if any(len(tids) >= 4 for tids in clusters.values()) else 2

    for tids in clusters.values():
        if len(tids) < min_tris:
            continue
        # Evaluate unique vertices of this rigid cluster
        best_v: Optional[Tuple[float, Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = None
        seen_v: set[Tuple[int, int]] = set()
        for tid in tids:
            ts0 = pre_state[tid]
            ts1 = post_state[tid]
            for k in range(3):
                v0 = ts0.verts_2x[k]
                if v0 in seen_v:
                    continue
                seen_v.add(v0)
                v1 = ts1.verts_2x[k]
                sx, sy = v0[0] * inv_s, v0[1] * inv_s
                ex, ey = v1[0] * inv_s, v1[1] * inv_s
                dist = math.hypot(ex - sx, ey - sy)
                if dist < 0.85:
                    continue
                od = outer_dirs.get(v0)
                is_outer = 1.0 if od else 0.0
                is_corner = 1.0 if (od and len(od) >= 2) else 0.0
                score = (
                    is_outer * 5.0
                    + is_corner * 3.5
                    + min(len(tids), 36) * 0.16
                    + min(dist, 5.0) * 0.65
                )
                ux, uy = (ex - sx) / dist, (ey - sy) / dist
                cand = (score, (sx, sy), (ex, ey), (ux, uy))
                if best_v is None or (
                    round(cand[0], 4),
                    -round(sx, 3),
                    -round(sy, 3),
                ) > (
                    round(best_v[0], 4),
                    -round(best_v[1][0], 3),
                    -round(best_v[1][1], 3),
                ):
                    best_v = cand
        if best_v is not None:
            cands.append(best_v)

    cands.sort(key=lambda c: (-round(c[0], 4), round(c[1][1], 3), round(c[1][0], 3)))
    max_lm = 3 if step.fold_type in ("cp_collapse", "twist") else 2
    chosen: List[Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = []
    for _score, p_s, p_e, u_d in cands:
        dup = False
        for os_p, oe_p, ou_d in chosen:
            ds = math.hypot(p_s[0] - os_p[0], p_s[1] - os_p[1])
            de = math.hypot(p_e[0] - oe_p[0], p_e[1] - oe_p[1])
            if ds < 1.75:
                dup = True
                break
            if ds < 2.60 and (u_d[0] * ou_d[0] + u_d[1] * ou_d[1]) > 0.72:
                dup = True
                break
            if de < 0.60 and ds < 2.40:
                dup = True
                break
        if dup:
            continue
        chosen.append((p_s, p_e, u_d))
        if len(chosen) >= max_lm:
            break

    # Deterministic reading order: top-to-bottom, left-to-right
    chosen.sort(key=lambda item: (round(item[0][1], 2), round(item[0][0], 2)))
    labels = ("A", "B", "C")
    return [(labels[idx], p_s, p_e) for idx, (p_s, p_e, _u) in enumerate(chosen)]



def _render_state_diagram(
    unfolded_clean: Image.Image,
    design: PuzzleDesign,
    step_idx: int,
    next_step: Optional[FoldStep],
    diagram_px: int,
    opts: PrintOptions,
    flip_back: bool = False,
    states_by_step: Optional[Sequence[Sequence[TriangleState]]] = None,
    collapse_diagram: bool = False,
    push_arrows_grid: Optional[Sequence[Tuple[Tuple[float, float], Tuple[float, float]]]] = None,
    landmarks_grid: Optional[Sequence[Tuple[str, Tuple[float, float], Tuple[float, float]]]] = None,
) -> Image.Image:
    """Render the folded paper state at `step_idx` inside a `W x H` reference frame,
    optionally overlaying `next_step`'s crease line(s), moving flap tint, and fold arrow.
    """
    gw = design.grid_w
    gh = design.grid_h
    subgrid = max(1, design.subgrid)
    sim_w = gw * subgrid
    sim_h = gh * subgrid
    cell_s_sim = max(8, (diagram_px // max(sim_w, sim_h)) // 2 * 2)
    cell_s_vis = cell_s_sim * subgrid
    half_s = cell_s_sim // 2
    canvas_w = sim_w * cell_s_sim
    canvas_h = sim_h * cell_s_sim
    unfolded_scaled = unfolded_clean.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR)
    masks = _quarter_masks(cell_s_sim)

    bg = Image.new("RGBA", (canvas_w, canvas_h), (248, 250, 252, 255))
    bdraw = ImageDraw.Draw(bg)
    # Faint reference W x H background grid
    for k in range(gw + 1):
        p = k * cell_s_vis
        bdraw.line([(p, 0), (p, canvas_h - 1)], fill=(226, 232, 240, 255), width=1)
    for k in range(gh + 1):
        p = k * cell_s_vis
        bdraw.line([(0, p), (canvas_w - 1, p)], fill=(226, 232, 240, 255), width=1)

    active_states = states_by_step if states_by_step is not None else design.states_by_step
    state = active_states[step_idx]
    stacks: Dict[Tuple[int, int], List[TriangleState]] = defaultdict(list)
    for ts in state:
        stacks[ts.pos_4x].append(ts)

    from .engine import OFFSET_4X_TO_Q

    paper_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    hide_moving_tint = (
        collapse_diagram
        or (next_step is not None and next_step.fold_type in ("precrease", "turn_over", "rotate"))
    )
    moving_set = set(next_step.moved_tri_ids) if (next_step is not None and not hide_moving_tint) else set()
    step_rgb = (29, 78, 216)
    step_tint = (37, 99, 235, 52)
    if next_step is not None:
        _, step_rgb, step_tint = _step_style(next_step)
    moving_mask_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))

    reverse_side_tile = Image.new("RGBA", (cell_s_sim, cell_s_sim), (241, 245, 249, 255))
    rdraw = ImageDraw.Draw(reverse_side_tile)
    rdraw.rectangle([(0, 0), (cell_s_sim - 1, cell_s_sim - 1)], outline=(203, 213, 225, 255), width=1)

    for pos_4x, stk in stacks.items():
        stk.sort(key=lambda t: t.z)
        vis_ts = stk[0] if flip_back else stk[-1]
        cx_grid = pos_4x[0] >> 2
        cy_grid = pos_4x[1] >> 2
        if not (0 <= cx_grid < sim_w and 0 <= cy_grid < sim_h):
            continue
        q_slot = OFFSET_4X_TO_Q[(pos_4x[0] & 3, pos_4x[1] & 3)]
        px0, py0 = cx_grid * cell_s_sim, cy_grid * cell_s_sim

        side_a_visible = (vis_ts.nz == -1) if flip_back else (vis_ts.nz == 1)
        if side_a_visible:
            t_local = tuple(
                ((vx * half_s) - px0, (vy * half_s) - py0) for vx, vy in vis_ts.verts_2x
            )
            u_global = tuple(
                (vx * half_s, vy * half_s) for vx, vy in design.unfolded_verts_2x(vis_ts.tri_id)
            )
            aff = solve_2d_affine(t_local, u_global)  # type: ignore[arg-type]
            sampled = unfolded_scaled.transform(
                (cell_s_sim, cell_s_sim),
                Image.Transform.AFFINE,
                tuple(round(v, 6) for v in aff),
                resample=Image.Resampling.NEAREST,
            ).convert("RGBA")
            paper_layer.paste(sampled, (px0, py0), masks[q_slot])
        else:
            paper_layer.paste(reverse_side_tile, (px0, py0), masks[q_slot])

        if any(t.tri_id in moving_set for t in stk):
            tint_tile = Image.new("RGBA", (cell_s_sim, cell_s_sim), step_tint)
            moving_mask_layer.paste(tint_tile, (px0, py0), masks[q_slot])

    alpha_mask = paper_layer.getchannel("A")

    # On multi-crease collapse maps, wash out the busy photo artwork toward crisp off-white
    # paper (~28% art retained) so Red Mountain & Blue Valley creases pop at 100% contrast.
    if collapse_diagram:
        wash_overlay = Image.new("RGBA", (canvas_w, canvas_h), (252, 253, 255, 184))
        wash_overlay.putalpha(
            Image.composite(wash_overlay.getchannel("A"), Image.new("L", (canvas_w, canvas_h), 0), alpha_mask)
        )
        paper_layer = Image.alpha_composite(paper_layer, wash_overlay)

    # Subtle visual W x H grid over occupied paper slots
    grid_overlay = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid_overlay)
    for k in range(gw + 1):
        p = k * cell_s_vis
        gdraw.line([(p, 0), (p, canvas_h - 1)], fill=(71, 85, 105, 85 if collapse_diagram else 95), width=1)
    for k in range(gh + 1):
        p = k * cell_s_vis
        gdraw.line([(0, p), (canvas_w - 1, p)], fill=(71, 85, 105, 85 if collapse_diagram else 95), width=1)
    grid_overlay.putalpha(Image.composite(grid_overlay.getchannel("A"), Image.new("L", (canvas_w, canvas_h), 0), alpha_mask))

    composed = Image.alpha_composite(bg, paper_layer)
    composed = Image.alpha_composite(composed, grid_overlay)
    composed = Image.alpha_composite(composed, moving_mask_layer)

    lw = max(2, max(canvas_w, canvas_h) // 95)

    # Highlight stationary "HOLD FLAT" anchor region on collapse crease maps
    resolved_lms: Optional[List[Tuple[str, Tuple[float, float], Tuple[float, float]]]] = None
    if (
        collapse_diagram
        and (not flip_back)
        and (next_step is not None)
        and (step_idx + 1 < len(active_states))
    ):
        resolved_lms = (
            list(landmarks_grid)
            if landmarks_grid is not None
            else _extract_collapse_landmarks(state, active_states[step_idx + 1], next_step, subgrid=subgrid)
        )
        stat_tris, anchor_edges, anchor_center = _extract_collapse_anchor(
            state, active_states[step_idx + 1], next_step, subgrid=subgrid
        )
        if stat_tris:
            anchor_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
            adraw = ImageDraw.Draw(anchor_layer)
            for tri_pts in stat_tris:
                poly = [(px * cell_s_vis, py * cell_s_vis) for px, py in tri_pts]
                adraw.polygon(poly, fill=(16, 185, 129, 44))
            for (ax, ay), (bx, by) in anchor_edges:
                adraw.line(
                    [(ax * cell_s_vis, ay * cell_s_vis), (bx * cell_s_vis, by * cell_s_vis)],
                    fill=(5, 120, 87, 215),
                    width=max(2, lw),
                )
            composed = Image.alpha_composite(composed, anchor_layer)
            if anchor_center is not None:
                lm_span = float(min(canvas_w, canvas_h))
                lm_pad = max(9.5, min(16.0, lm_span * 0.037)) + 4.0
                avoid_pts: List[Tuple[float, float]] = []
                for _lbl, p_s, p_e in resolved_lms:
                    avoid_pts.append((
                        min(max(p_s[0] * cell_s_vis, lm_pad), canvas_w - lm_pad),
                        min(max(p_s[1] * cell_s_vis, lm_pad), canvas_h - lm_pad),
                    ))
                    avoid_pts.append((
                        min(max(p_e[0] * cell_s_vis, lm_pad), canvas_w - lm_pad),
                        min(max(p_e[1] * cell_s_vis, lm_pad), canvas_h - lm_pad),
                    ))
                anchor_xs = [px * cell_s_vis for tri_pts in stat_tris for px, _py in tri_pts]
                anchor_ys = [py * cell_s_vis for tri_pts in stat_tris for _px, py in tri_pts]
                anchor_bounds = (
                    min(anchor_xs),
                    min(anchor_ys),
                    max(anchor_xs),
                    max(anchor_ys),
                )
                _draw_hold_flat_pill(
                    ImageDraw.Draw(composed),
                    (anchor_center[0] * cell_s_vis, anchor_center[1] * cell_s_vis),
                    canvas_w,
                    canvas_h,
                    avoid_pts=avoid_pts,
                    anchor_bounds=anchor_bounds,
                )

    if (not flip_back) and (next_step is not None) and (next_step.fold_type not in ("turn_over", "rotate")):
        topo = get_topology(sim_w, sim_h)
        if not collapse_diagram:
            hidden_segs = extract_hidden_layer_edges(topo, state, subgrid=subgrid)
            if hidden_segs:
                xray_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                xdraw = ImageDraw.Draw(xray_layer)
                for (ax, ay), (bx, by) in hidden_segs:
                    _draw_dotted_xray_line(
                        xdraw,
                        (ax * cell_s_vis, ay * cell_s_vis),
                        (bx * cell_s_vis, by * cell_s_vis),
                        color=(51, 65, 85, 130),
                        width=max(2, lw - 1),
                        halo_color=(255, 255, 255, 110),
                    )
                composed = Image.alpha_composite(composed, xray_layer)

        if next_step.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "sink") and (
            step_idx + 1 < len(active_states)
        ):
            pocket = extract_pocket_insertion_overlay(
                topo,
                state,
                active_states[step_idx + 1],
                next_step.moved_tri_ids,
                next_step.fold_type,
                subgrid=subgrid,
            )
            if pocket["slots"] or pocket["boundary_edges"] or pocket["buried_creases"]:
                pocket_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                pkdraw = ImageDraw.Draw(pocket_layer)
                fill_col = (*step_rgb, 36)
                for tri_pts in pocket["slots"]:
                    poly = [(px * cell_s_vis, py * cell_s_vis) for px, py in tri_pts]
                    pkdraw.polygon(poly, fill=fill_col)
                dot_col = (*step_rgb, 240)
                for (ax, ay), (bx, by) in pocket["boundary_edges"]:
                    _draw_dotted_xray_line(
                        pkdraw,
                        (ax * cell_s_vis, ay * cell_s_vis),
                        (bx * cell_s_vis, by * cell_s_vis),
                        color=dot_col,
                        width=max(2, lw),
                        halo_color=(255, 255, 255, 195),
                    )
                for (ax, ay), (bx, by) in pocket["buried_creases"]:
                    _draw_dotted_xray_line(
                        pkdraw,
                        (ax * cell_s_vis, ay * cell_s_vis),
                        (bx * cell_s_vis, by * cell_s_vis),
                        color=dot_col,
                        width=max(2, lw),
                        halo_color=(255, 255, 255, 195),
                    )
                composed = Image.alpha_composite(composed, pocket_layer)

    # Draw crease line(s) + direction arrow / landmarks (or turn-over / rotate icon)
    if next_step is not None:
        cdraw = ImageDraw.Draw(composed)
        col = (*step_rgb, 245)
        if next_step.fold_type == "turn_over":
            vxs = [vx * half_s for ts in state for vx, _ in ts.verts_2x]
            vys = [vy * half_s for ts in state for _, vy in ts.verts_2x]
            if vxs and vys:
                cp = next_step.compound_params or {}
                _draw_turn_over_icon(
                    cdraw,
                    (float(min(vxs)), float(min(vys)), float(max(vxs)), float(max(vys))),
                    max(2, lw),
                    rot_k=int(cp.get("rot_k", 0)),  # type: ignore[arg-type]
                )
        elif next_step.fold_type == "rotate":
            vxs = [vx * half_s for ts in state for vx, _ in ts.verts_2x]
            vys = [vy * half_s for ts in state for _, vy in ts.verts_2x]
            if vxs and vys:
                cp = next_step.compound_params or {}
                _draw_rotate_icon(
                    cdraw,
                    (float(min(vxs)), float(min(vys)), float(max(vxs)), float(max(vys))),
                    max(2, lw),
                    rot_deg=int(cp.get("rot_deg", 180)),  # type: ignore[arg-type]
                )
        elif next_step.crease_segments or collapse_diagram:
            is_mv_colored = (
                next_step.fold_type in ("precrease", "weave_tuck")
                or next_step.fold_type in MULTI_CREASE_COLLAPSE_TYPES
            )
            if collapse_diagram and (step_idx + 1 < len(active_states)):
                topo_c = get_topology(sim_w, sim_h)
                top_segs, hidden_only_segs = _extract_collapse_layer_creases(
                    topo_c, state, active_states[step_idx + 1], next_step, subgrid=subgrid
                )
                # 1. Hidden-layer creases drawn faintly (dotted) so they never collide with top creases
                if hidden_only_segs:
                    h_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                    hdraw = ImageDraw.Draw(h_layer)
                    for (ax, ay), (bx, by), pol in hidden_only_segs:
                        hcol = (29, 78, 216, 100) if pol == "V" else (190, 18, 60, 100)
                        _draw_dotted_xray_line(
                            hdraw,
                            (ax * cell_s_vis, ay * cell_s_vis),
                            (bx * cell_s_vis, by * cell_s_vis),
                            color=hcol,
                            width=max(1, lw - 1),
                            halo_color=None,
                        )
                    composed = Image.alpha_composite(composed, h_layer)
                    cdraw = ImageDraw.Draw(composed)
                # 2. Top-layer creases drawn bold with crisp white halo
                for (ax, ay), (bx, by), pol in top_segs:
                    _draw_styled_line(
                        cdraw,
                        (ax * cell_s_vis, ay * cell_s_vis),
                        (bx * cell_s_vis, by * cell_s_vis),
                        (255, 255, 255, 232),
                        lw + 2,
                        valley=(pol == "V"),
                    )
                for (ax, ay), (bx, by), pol in top_segs:
                    seg_col = (29, 78, 216, 252) if pol == "V" else (190, 18, 60, 252)
                    _draw_styled_line(
                        cdraw,
                        (ax * cell_s_vis, ay * cell_s_vis),
                        (bx * cell_s_vis, by * cell_s_vis),
                        seg_col,
                        lw,
                        valley=(pol == "V"),
                    )
                # 3. Pinch vertex markers ONLY on active top-layer intersections
                for vx, vy in _extract_collapse_pinch_vertices_from_segments(top_segs):
                    _draw_pinch_vertex_marker(
                        cdraw,
                        (vx * cell_s_vis, vy * cell_s_vis),
                        max(4.0, lw * 1.35),
                    )
                # 4. Yoshizawa-Randlett A -> A' dot landmarks (fallback to push arrows only if empty)
                lms = (
                    resolved_lms
                    if resolved_lms is not None
                    else (
                        list(landmarks_grid)
                        if landmarks_grid is not None
                        else _extract_collapse_landmarks(state, active_states[step_idx + 1], next_step, subgrid=subgrid)
                    )
                )
                if lms:
                    lm_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                    lmdraw = ImageDraw.Draw(lm_layer)
                    _draw_collapse_landmarks(
                        lmdraw,
                        [
                            (lbl, (sx_g * cell_s_vis, sy_g * cell_s_vis), (ex_g * cell_s_vis, ey_g * cell_s_vis))
                            for lbl, (sx_g, sy_g), (ex_g, ey_g) in lms
                        ],
                        canvas_w,
                        canvas_h,
                        max(2, lw),
                    )
                    composed = Image.alpha_composite(composed, lm_layer)
                    cdraw = ImageDraw.Draw(composed)
                elif push_arrows_grid:
                    for (sx_g, sy_g), (ex_g, ey_g) in push_arrows_grid:
                        _draw_hollow_push_arrow(
                            cdraw,
                            (sx_g * cell_s_vis, sy_g * cell_s_vis),
                            (ex_g * cell_s_vis, ey_g * cell_s_vis),
                            max(2, lw),
                        )
            else:
                for (ax, ay), (bx, by), pol in next_step.crease_segments:
                    seg_col = col
                    if is_mv_colored:
                        seg_col = (29, 78, 216, 248) if pol == "V" else (190, 18, 60, 248)
                    _draw_styled_line(
                        cdraw,
                        (ax * cell_s_vis, ay * cell_s_vis),
                        (bx * cell_s_vis, by * cell_s_vis),
                        seg_col,
                        lw,
                        valley=(pol == "V"),
                    )
                mov_pts_pre = [state[tid].pos_4x for tid in next_step.moved_tri_ids]
                show_arrow = (
                    next_step.fold_type not in ("precrease", "turn_over", "rotate")
                    and not (next_step.fold_type == "cp_collapse" and len(next_step.moved_tri_ids) > 0.7 * len(state))
                )
                if show_arrow and mov_pts_pre and step_idx + 1 < len(active_states):
                    nxt_state = active_states[step_idx + 1]
                    mov_pts_post = [nxt_state[tid].pos_4x for tid in next_step.moved_tri_ids]
                    mx0 = sum(p[0] for p in mov_pts_pre) / len(mov_pts_pre)
                    my0 = sum(p[1] for p in mov_pts_pre) / len(mov_pts_pre)
                    mx1 = sum(p[0] for p in mov_pts_post) / len(mov_pts_post)
                    my1 = sum(p[1] for p in mov_pts_post) / len(mov_pts_post)
                    scale4 = 4.0 * subgrid
                    _draw_arrow(
                        cdraw,
                        ((mx0 / scale4) * cell_s_vis, (my0 / scale4) * cell_s_vis),
                        ((mx1 / scale4) * cell_s_vis, (my1 / scale4) * cell_s_vis),
                        col,
                        max(2, lw),
                    )
        else:
            (gx0, gy0), (gx1, gy1) = next_step.crease_endpoints_grid(gw, subgrid, grid_h=gh)
            lx0, ly0 = gx0 * cell_s_vis, gy0 * cell_s_vis
            lx1, ly1 = gx1 * cell_s_vis, gy1 * cell_s_vis
            dashed = next_step.valley and (next_step.fold_type not in ("inside_reverse", "sink"))
            _draw_styled_line(cdraw, (lx0, ly0), (lx1, ly1), col, lw, valley=dashed)

            mov_pts = [state[tid].pos_4x for tid in next_step.moved_tri_ids]
            if mov_pts:
                mx4 = sum(p[0] for p in mov_pts) / len(mov_pts)
                my4 = sum(p[1] for p in mov_pts) / len(mov_pts)
                rx4, ry4 = reflect_4x(next_step.kind, next_step.param, int(round(mx4)), int(round(my4)))
                scale4 = 4.0 * subgrid
                sx, sy = (mx4 / scale4) * cell_s_vis, (my4 / scale4) * cell_s_vis
                ex, ey = (rx4 / scale4) * cell_s_vis, (ry4 / scale4) * cell_s_vis
                _draw_arrow(cdraw, (sx, sy), (ex, ey), col, max(2, lw))

    fdraw = ImageDraw.Draw(composed)
    fdraw.rectangle([(0, 0), (canvas_w - 1, canvas_h - 1)], outline=(148, 163, 184, 255), width=2)
    composed_rgb = composed.convert("RGB")
    if canvas_w == canvas_h:
        return composed_rgb.resize((diagram_px, diagram_px), Image.Resampling.LANCZOS)
    scale_fit = min(diagram_px / float(canvas_w), diagram_px / float(canvas_h))
    fit_w = max(1, int(round(canvas_w * scale_fit)))
    fit_h = max(1, int(round(canvas_h * scale_fit)))
    resized = composed_rgb.resize((fit_w, fit_h), Image.Resampling.LANCZOS)
    out_diag = Image.new("RGB", (diagram_px, diagram_px), (248, 250, 252))
    out_diag.paste(resized, ((diagram_px - fit_w) // 2, (diagram_px - fit_h) // 2))
    return out_diag


def _draw_dotted_xray_line(
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    color: Tuple[int, int, int, int],
    width: int,
    halo_color: Optional[Tuple[int, int, int, int]] = None,
) -> None:
    """Draw a crisp X-ray dotted line indicating hidden flaps or pocket insertion boundaries."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    r = max(1.4, width * 0.52)
    step = max(6.5, width * 2.4)
    pos = 0.0
    while pos <= dist + 1e-4:
        cx, cy = p0[0] + ux * pos, p0[1] + uy * pos
        if halo_color is not None:
            hr = r + 1.1
            draw.ellipse([(cx - hr, cy - hr), (cx + hr, cy + hr)], fill=halo_color)
        draw.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=color)
        pos += step


def _draw_styled_line(
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    color: Tuple[int, int, int, int],
    width: int,
    valley: bool,
) -> None:
    """Draw standard origami Valley (dashed) or Mountain (dash-dot) crease line."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        return
    ux, uy = dx / dist, dy / dist
    dash = max(8.0, width * 4.0)
    gap = max(5.0, width * 2.5)
    pos = 0.0
    idx = 0
    while pos < dist:
        if valley or idx % 2 == 0:
            seg_len = min(dash, dist - pos)
            a = (p0[0] + ux * pos, p0[1] + uy * pos)
            b = (p0[0] + ux * (pos + seg_len), p0[1] + uy * (pos + seg_len))
            draw.line([a, b], fill=color, width=width)
            pos += seg_len + gap
        else:
            cx, cy = p0[0] + ux * pos, p0[1] + uy * pos
            r = max(1.5, width * 0.7)
            draw.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=color)
            pos += gap
        idx += 1


def _draw_arrow(
    draw: ImageDraw.ImageDraw,
    start: Tuple[float, float],
    end: Tuple[float, float],
    color: Tuple[int, int, int, int],
    width: int,
) -> None:
    dx, dy = end[0] - start[0], end[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist < 6.0:
        return
    ux, uy = dx / dist, dy / dist
    s_pt = (start[0] + ux * (dist * 0.15), start[1] + uy * (dist * 0.15))
    e_pt = (start[0] + ux * (dist * 0.82), start[1] + uy * (dist * 0.82))
    draw.line([s_pt, e_pt], fill=color, width=width)
    head = max(7.0, width * 3.6)
    angle = math.atan2(uy, ux)
    p_left = (
        e_pt[0] - head * math.cos(angle - 0.5),
        e_pt[1] - head * math.sin(angle - 0.5),
    )
    p_right = (
        e_pt[0] - head * math.cos(angle + 0.5),
        e_pt[1] - head * math.sin(angle + 0.5),
    )
    draw.polygon([e_pt, p_left, p_right], fill=color)
    r = max(2.5, width * 1.2)
    draw.ellipse([(s_pt[0] - r, s_pt[1] - r), (s_pt[0] + r, s_pt[1] + r)], fill=color)


def _draw_hollow_push_arrow(
    draw: ImageDraw.ImageDraw,
    start: Tuple[float, float],
    end: Tuple[float, float],
    width: int,
    outline_color: Tuple[int, int, int, int] = (15, 23, 42, 248),
) -> None:
    """Draw a standard Yoshizawa-Randlett hollow (white-filled) push/collapse arrow."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist < 12.0:
        return
    ux, uy = dx / dist, dy / dist
    px, py = -uy, ux

    shaft_half = max(3.2, min(dist * 0.13, width * 1.25))
    head_half = shaft_half * 2.15
    head_len = min(dist * 0.44, max(head_half * 1.35, width * 3.6))
    neck_len = max(2.0, dist - head_len)

    p0 = (start[0] + px * shaft_half, start[1] + py * shaft_half)
    p1 = (start[0] + ux * neck_len + px * shaft_half, start[1] + uy * neck_len + py * shaft_half)
    p2 = (start[0] + ux * neck_len + px * head_half, start[1] + uy * neck_len + py * head_half)
    p3 = end
    p4 = (start[0] + ux * neck_len - px * head_half, start[1] + uy * neck_len - py * head_half)
    p5 = (start[0] + ux * neck_len - px * shaft_half, start[1] + uy * neck_len - py * shaft_half)
    p6 = (start[0] - px * shaft_half, start[1] - py * shaft_half)
    poly = [p0, p1, p2, p3, p4, p5, p6]

    out_w = max(2, int(round(width * 0.72)))
    # Crisp outer white halo so the dark border pops over dark artwork
    draw.line(poly + [poly[0]], fill=(255, 255, 255, 215), width=out_w + 3, joint="curve")
    draw.polygon(poly, fill=(255, 255, 255, 248))
    draw.line(poly + [poly[0]], fill=outline_color, width=out_w, joint="curve")


def _draw_pinch_vertex_marker(
    draw: ImageDraw.ImageDraw,
    center: Tuple[float, float],
    radius: float,
) -> None:
    """Draw a crisp Yoshizawa-Randlett pinch/intersection landmark ring at `center`."""
    cx, cy = center
    r_out = radius + 1.5
    draw.ellipse([(cx - r_out, cy - r_out), (cx + r_out, cy + r_out)], fill=(255, 255, 255, 225))
    draw.ellipse([(cx - radius, cy - radius), (cx + radius, cy + radius)], fill=(15, 23, 42, 240))
    r_in = max(1.8, radius * 0.52)
    draw.ellipse([(cx - r_in, cy - r_in), (cx + r_in, cy + r_in)], fill=(255, 255, 255, 252))


def _draw_hold_flat_pill(
    draw: ImageDraw.ImageDraw,
    center: Tuple[float, float],
    canvas_w: int,
    canvas_h: int,
    avoid_pts: Optional[Sequence[Tuple[float, float]]] = None,
    anchor_bounds: Optional[Tuple[float, float, float, float]] = None,
) -> None:
    """Draw a compact emerald 'HOLD FLAT' pill badge centered inside the stationary anchor region."""
    txt = "HOLD FLAT"
    span = float(min(canvas_w, canvas_h))
    fsize = max(9, min(18, int(round(span * 0.036))))
    font = _load_font(fsize, bold=True)
    tb = draw.textbbox((0, 0), txt, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad_x = max(5, fsize // 2)
    pad_y = max(3, fsize // 4)
    pw = tw + 2 * pad_x
    ph = th + 2 * pad_y
    min_cx = pw / 2.0 + 4.0
    max_cx = canvas_w - pw / 2.0 - 4.0
    min_cy = ph / 2.0 + 4.0
    max_cy = canvas_h - ph / 2.0 - 4.0
    base_cx = min(max(center[0], min_cx), max_cx)
    base_cy = min(max(center[1], min_cy), max_cy)
    cx, cy = base_cx, base_cy

    if avoid_pts:
        lm_rad = max(9.5, min(16.0, span * 0.037)) + 6.0
        cands: List[Tuple[float, float]] = [(base_cx, base_cy)]
        if anchor_bounds is not None:
            ax0, ay0, ax1, ay1 = anchor_bounds
            ix0 = min(max(ax0 + pw / 2.0 + 3.0, min_cx), max_cx)
            ix1 = min(max(ax1 - pw / 2.0 - 3.0, min_cx), max_cx)
            iy0 = min(max(ay0 + ph / 2.0 + 3.0, min_cy), max_cy)
            iy1 = min(max(ay1 - ph / 2.0 - 3.0, min_cy), max_cy)
            if ix1 < ix0:
                ix0 = ix1 = min(max(0.5 * (ax0 + ax1), min_cx), max_cx)
            if iy1 < iy0:
                iy0 = iy1 = min(max(0.5 * (ay0 + ay1), min_cy), max_cy)
            for fy in (0.15, 0.32, 0.50, 0.68, 0.85):
                for fx in (0.18, 0.50, 0.82):
                    cands.append((ix0 + (ix1 - ix0) * fx, iy0 + (iy1 - iy0) * fy))
        step_x = max(14.0, pw * 0.45)
        step_y = max(14.0, ph * 1.15)
        for ky in (-2, -1, 0, 1, 2):
            for kx in (-1, 0, 1):
                cands.append((
                    min(max(base_cx + kx * step_x, min_cx), max_cx),
                    min(max(base_cy + ky * step_y, min_cy), max_cy),
                ))

        best_score: Optional[Tuple[int, float, float]] = None
        for ccx, ccy in cands:
            overlaps = 0
            min_clear = 1e9
            for ax, ay in avoid_pts:
                clear_x = abs(ccx - ax) - (pw / 2.0 + lm_rad)
                clear_y = abs(ccy - ay) - (ph / 2.0 + lm_rad)
                clear = max(clear_x, clear_y)
                if clear < 0.0:
                    overlaps += 1
                if clear < min_clear:
                    min_clear = clear
            dist0 = math.hypot(ccx - base_cx, ccy - base_cy)
            score = (overlaps, -min(0.0, min_clear), dist0)
            if best_score is None or score < best_score:
                best_score = score
                cx, cy = ccx, ccy

    x0, y0 = cx - pw / 2.0, cy - ph / 2.0
    x1, y1 = cx + pw / 2.0, cy + ph / 2.0
    draw.rounded_rectangle(
        [(x0 - 1.5, y0 - 1.5), (x1 + 1.5, y1 + 1.5)],
        radius=max(4, ph // 2),
        fill=(255, 255, 255, 225),
    )
    draw.rounded_rectangle(
        [(x0, y0), (x1, y1)],
        radius=max(4, ph // 2),
        fill=(5, 120, 87, 228),
    )
    draw.text((x0 + pad_x - tb[0], y0 + pad_y - tb[1]), txt, fill=(255, 255, 255, 250), font=font)


def _draw_collapse_landmark(
    draw: ImageDraw.ImageDraw,
    label: str,
    start_px: Tuple[float, float],
    end_px: Tuple[float, float],
    canvas_w: int,
    canvas_h: int,
    width: int,
) -> None:
    """Draw a Yoshizawa-Randlett registration landmark pair: solid dot `A` -> curved arc -> hollow ring `A'`."""
    span = float(min(canvas_w, canvas_h))
    rad = max(9.5, min(16.0, span * 0.037))
    pad = rad + 4.0

    sx = min(max(start_px[0], pad), canvas_w - pad)
    sy = min(max(start_px[1], pad), canvas_h - pad)
    ex = min(max(end_px[0], pad), canvas_w - pad)
    ey = min(max(end_px[1], pad), canvas_h - pad)

    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    ink = (15, 23, 42, 245)
    halo = (255, 255, 255, 235)

    # 1. Curved thin trajectory arc from start rim to target rim with arrowhead
    if dist > rad * 2.35:
        ux, uy = dx / dist, dy / dist
        # Gently bow away from diagram center so arc doesn't cut right over dense inner creases
        px, py = -uy, ux
        mx, my = 0.5 * (sx + ex), 0.5 * (sy + ey)
        cx_c, cy_c = canvas_w * 0.5, canvas_h * 0.5
        if (mx - cx_c) * px + (my - cy_c) * py < 0.0:
            px, py = -px, -py
        bow = min(dist * 0.16, span * 0.065)
        ctrl_x = min(max(mx + px * bow, pad), canvas_w - pad)
        ctrl_y = min(max(my + py * bow, pad), canvas_h - pad)

        n_seg = 24
        curve_pts: List[Tuple[float, float]] = []
        for i in range(n_seg + 1):
            t = i / float(n_seg)
            omt = 1.0 - t
            qx = omt * omt * sx + 2.0 * omt * t * ctrl_x + t * t * ex
            qy = omt * omt * sy + 2.0 * omt * t * ctrl_y + t * t * ey
            curve_pts.append((qx, qy))

        # Trim arc ends cleanly to circle rims
        trimmed = [
            pt for pt in curve_pts
            if math.hypot(pt[0] - sx, pt[1] - sy) >= rad * 0.95
            and math.hypot(pt[0] - ex, pt[1] - ey) >= rad * 1.10
        ]
        if len(trimmed) >= 2:
            arc_w = max(2, int(round(width * 0.85)))
            draw.line(trimmed, fill=halo, width=arc_w + 3, joint="curve")
            draw.line(trimmed, fill=ink, width=arc_w, joint="curve")
            tip = trimmed[-1]
            prev = trimmed[-2]
            ang = math.atan2(tip[1] - prev[1], tip[0] - prev[0])
            head_len = max(7.5, arc_w * 3.4)
            # Extend tip slightly to touch outer ring of A'
            tip_ext = (tip[0] + 2.0 * math.cos(ang), tip[1] + 2.0 * math.sin(ang))
            h_l = (tip_ext[0] - head_len * math.cos(ang - 0.52), tip_ext[1] - head_len * math.sin(ang - 0.52))
            h_r = (tip_ext[0] - head_len * math.cos(ang + 0.52), tip_ext[1] - head_len * math.sin(ang + 0.52))
            draw.polygon([tip_ext, h_l, h_r], fill=ink)

    font_s = _load_font(max(9, int(round(rad * 1.18))), bold=True)
    font_t = _load_font(max(8, int(round(rad * 1.05))), bold=True)

    # 2. Target hollow ring badge `A'`
    r_out = rad + 2.0
    draw.ellipse([(ex - r_out, ey - r_out), (ex + r_out, ey + r_out)], fill=halo)
    draw.ellipse([(ex - rad, ey - rad), (ex + rad, ey + rad)], fill=(255, 255, 255, 252), outline=ink, width=max(2, width))
    t_lbl = f"{label}'"
    tb = draw.textbbox((0, 0), t_lbl, font=font_t)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    draw.text((ex - tw / 2.0 - tb[0], ey - th / 2.0 - tb[1]), t_lbl, fill=ink, font=font_t)

    # 3. Start solid filled badge `A`
    draw.ellipse([(sx - r_out, sy - r_out), (sx + r_out, sy + r_out)], fill=halo)
    draw.ellipse([(sx - rad, sy - rad), (sx + rad, sy + rad)], fill=ink)
    sb = draw.textbbox((0, 0), label, font=font_s)
    sw, sh = sb[2] - sb[0], sb[3] - sb[1]
    draw.text((sx - sw / 2.0 - sb[0], sy - sh / 2.0 - sb[1]), label, fill=(255, 255, 255, 252), font=font_s)


def _draw_collapse_landmarks(
    draw: ImageDraw.ImageDraw,
    landmarks_px: Sequence[Tuple[str, Tuple[float, float], Tuple[float, float]]],
    canvas_w: int,
    canvas_h: int,
    width: int,
) -> None:
    """Draw Yoshizawa-Randlett landmark pairs, merging colliding landing targets into combined pills (e.g. `B'/C'`)."""
    if not landmarks_px:
        return
    span = float(min(canvas_w, canvas_h))
    rad = max(9.5, min(16.0, span * 0.037))
    pad = rad + 4.0
    ink = (15, 23, 42, 245)
    halo = (255, 255, 255, 235)
    merge_dist = max(12.0, rad * 1.45)

    font_s = _load_font(max(9, int(round(rad * 1.18))), bold=True)
    font_t = _load_font(max(8, int(round(rad * 1.05))), bold=True)
    font_t_multi = _load_font(max(8, int(round(rad * 0.94))), bold=True)

    # Group landmarks whose landing points collide so a shared target draws one clean pill
    groups: List[Tuple[float, float, List[Tuple[str, float, float]]]] = []
    for label, start_px, end_px in landmarks_px:
        sx = min(max(start_px[0], pad), canvas_w - pad)
        sy = min(max(start_px[1], pad), canvas_h - pad)
        ex = min(max(end_px[0], pad), canvas_w - pad)
        ey = min(max(end_px[1], pad), canvas_h - pad)
        placed = False
        for gx, gy, items in groups:
            if math.hypot(ex - gx, ey - gy) < merge_dist:
                items.append((label, sx, sy))
                placed = True
                break
        if not placed:
            groups.append((ex, ey, [(label, sx, sy)]))

    # Compute clamped target badge centers and radii for each group
    resolved_groups: List[Tuple[float, float, float, float, str, List[Tuple[str, float, float]]]] = []
    for ex, ey, items in groups:
        if len(items) == 1:
            t_lbl = f"{items[0][0]}'"
            rx, ry = rad, rad
        else:
            t_lbl = "/".join(f"{it[0]}'" for it in items)
            tb = draw.textbbox((0, 0), t_lbl, font=font_t_multi)
            tw = float(tb[2] - tb[0])
            rx = max(rad, tw * 0.5 + 6.0)
            ry = max(8.5, rad - 0.5)
        cx_t = min(max(ex, rx + 4.0), canvas_w - rx - 4.0)
        cy_t = min(max(ey, ry + 4.0), canvas_h - ry - 4.0)
        resolved_groups.append((cx_t, cy_t, rx, ry, t_lbl, items))

    # 1. Draw all curved trajectory arcs first
    for ex, ey, rx, ry, _t_lbl, items in resolved_groups:
        stop_r = max(rx, ry) * 1.08
        for _label, sx, sy in items:
            dx, dy = ex - sx, ey - sy
            dist = math.hypot(dx, dy)
            if dist <= rad + stop_r + 4.0:
                continue
            ux, uy = dx / dist, dy / dist
            px, py = -uy, ux
            mx, my = 0.5 * (sx + ex), 0.5 * (sy + ey)
            cx_c, cy_c = canvas_w * 0.5, canvas_h * 0.5
            if (mx - cx_c) * px + (my - cy_c) * py < 0.0:
                px, py = -px, -py
            bow = min(dist * 0.16, span * 0.065)
            ctrl_x = min(max(mx + px * bow, pad), canvas_w - pad)
            ctrl_y = min(max(my + py * bow, pad), canvas_h - pad)

            n_seg = 24
            curve_pts: List[Tuple[float, float]] = []
            for i in range(n_seg + 1):
                t = i / float(n_seg)
                omt = 1.0 - t
                qx = omt * omt * sx + 2.0 * omt * t * ctrl_x + t * t * ex
                qy = omt * omt * sy + 2.0 * omt * t * ctrl_y + t * t * ey
                curve_pts.append((qx, qy))

            trimmed = [
                pt for pt in curve_pts
                if math.hypot(pt[0] - sx, pt[1] - sy) >= rad * 0.95
                and ((pt[0] - ex) / max(rx + 2.0, 1.0)) ** 2 + ((pt[1] - ey) / max(ry + 2.0, 1.0)) ** 2 >= 1.15
            ]
            if len(trimmed) >= 2:
                arc_w = max(2, int(round(width * 0.85)))
                draw.line(trimmed, fill=halo, width=arc_w + 3, joint="curve")
                draw.line(trimmed, fill=ink, width=arc_w, joint="curve")
                tip = trimmed[-1]
                prev = trimmed[-2]
                ang = math.atan2(tip[1] - prev[1], tip[0] - prev[0])
                head_len = max(7.5, arc_w * 3.4)
                tip_ext = (tip[0] + 2.0 * math.cos(ang), tip[1] + 2.0 * math.sin(ang))
                h_l = (tip_ext[0] - head_len * math.cos(ang - 0.52), tip_ext[1] - head_len * math.sin(ang - 0.52))
                h_r = (tip_ext[0] - head_len * math.cos(ang + 0.52), tip_ext[1] - head_len * math.sin(ang + 0.52))
                draw.polygon([tip_ext, h_l, h_r], fill=ink)

    # 2. Target hollow ring (`A'`) or combined pill (`B'/C'`)
    r_out = rad + 2.0
    for ex, ey, rx, ry, t_lbl, items in resolved_groups:
        if len(items) == 1:
            draw.ellipse([(ex - r_out, ey - r_out), (ex + r_out, ey + r_out)], fill=halo)
            draw.ellipse([(ex - rad, ey - rad), (ex + rad, ey + rad)], fill=(255, 255, 255, 252), outline=ink, width=max(2, width))
            tb = draw.textbbox((0, 0), t_lbl, font=font_t)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            draw.text((ex - tw / 2.0 - tb[0], ey - th / 2.0 - tb[1]), t_lbl, fill=ink, font=font_t)
        else:
            draw.rounded_rectangle(
                [(ex - rx - 2.0, ey - ry - 2.0), (ex + rx + 2.0, ey + ry + 2.0)],
                radius=ry + 2.0,
                fill=halo,
            )
            draw.rounded_rectangle(
                [(ex - rx, ey - ry), (ex + rx, ey + ry)],
                radius=ry,
                fill=(255, 255, 255, 252),
                outline=ink,
                width=max(2, width),
            )
            tb = draw.textbbox((0, 0), t_lbl, font=font_t_multi)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            draw.text((ex - tw / 2.0 - tb[0], ey - th / 2.0 - tb[1]), t_lbl, fill=ink, font=font_t_multi)

    # 3. Start solid filled badges (`A`, `B`, `C`) on top
    for _ex, _ey, _rx, _ry, _t_lbl, items in resolved_groups:
        for label, sx, sy in items:
            draw.ellipse([(sx - r_out, sy - r_out), (sx + r_out, sy + r_out)], fill=halo)
            draw.ellipse([(sx - rad, sy - rad), (sx + rad, sy + rad)], fill=ink)
            sb = draw.textbbox((0, 0), label, font=font_s)
            sw, sh = sb[2] - sb[0], sb[3] - sb[1]
            draw.text((sx - sw / 2.0 - sb[0], sy - sh / 2.0 - sb[1]), label, fill=(255, 255, 255, 252), font=font_s)



def _draw_turn_over_icon(
    draw: ImageDraw.ImageDraw,
    bbox_px: Tuple[float, float, float, float],
    width: int,
    rot_k: int = 0,
) -> None:
    """Draw a high-contrast curved turn-over flip arrow centered over `bbox_px`."""
    bx0, by0, bx1, by1 = bbox_px
    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    span = min(bx1 - bx0, by1 - by0)
    rad = max(16.0, span * 0.29)
    arc_w = max(4, width + 2)
    halo_w = arc_w + 4

    pts: List[Tuple[float, float]] = []
    num_pts = 48
    for i in range(num_pts + 1):
        ang = math.radians(-162.0 + (144.0 * i / num_pts))
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    start_pt = pts[0]
    end_pt = pts[-1]
    prev_pt = pts[-2]
    head_len = max(10.0, arc_w * 2.8)
    tan_ang = math.atan2(end_pt[1] - prev_pt[1], end_pt[0] - prev_pt[0])
    tip = (end_pt[0] + head_len * 0.45 * math.cos(tan_ang), end_pt[1] + head_len * 0.45 * math.sin(tan_ang))
    h_left = (tip[0] - head_len * math.cos(tan_ang - 0.56), tip[1] - head_len * math.sin(tan_ang - 0.56))
    h_right = (tip[0] - head_len * math.cos(tan_ang + 0.56), tip[1] - head_len * math.sin(tan_ang + 0.56))

    halo_col = (15, 23, 42, 235)
    core_col = (255, 255, 255, 252)

    # Flip axis indicator: vertical (L-R flip, rot_k=0), horizontal (T-B flip, rot_k=2), or diagonal (rot_k=1,3)
    k_mod = rot_k % 4
    ax_len = rad * 0.72
    if k_mod == 0:
        ax0, ax1 = (cx, cy - ax_len), (cx, cy + ax_len)
    elif k_mod == 2:
        ax0, ax1 = (cx - ax_len, cy + rad * 0.28), (cx + ax_len, cy + rad * 0.28)
    elif k_mod == 1:
        d = ax_len * 0.72
        ax0, ax1 = (cx - d, cy + d), (cx + d, cy - d)
    else:
        d = ax_len * 0.72
        ax0, ax1 = (cx - d, cy - d), (cx + d, cy + d)
    draw.line([ax0, ax1], fill=halo_col, width=max(4, arc_w))
    draw.line([ax0, ax1], fill=core_col, width=max(2, arc_w - 2))

    # Dark outer halo + crisp bright white inner curved arrow (readable on both light & dark paper)
    draw.line(pts, fill=halo_col, width=halo_w, joint="curve")
    hr_s = halo_w / 2.0
    draw.ellipse([(start_pt[0] - hr_s, start_pt[1] - hr_s), (start_pt[0] + hr_s, start_pt[1] + hr_s)], fill=halo_col)
    pad_hl = head_len + 3.0
    h_tip_o = (tip[0] + 2.5 * math.cos(tan_ang), tip[1] + 2.5 * math.sin(tan_ang))
    h_lo = (h_tip_o[0] - pad_hl * math.cos(tan_ang - 0.62), h_tip_o[1] - pad_hl * math.sin(tan_ang - 0.62))
    h_ro = (h_tip_o[0] - pad_hl * math.cos(tan_ang + 0.62), h_tip_o[1] - pad_hl * math.sin(tan_ang + 0.62))
    draw.polygon([h_tip_o, h_lo, h_ro], fill=halo_col)

    draw.line(pts, fill=core_col, width=arc_w, joint="curve")
    cr_s = arc_w / 2.0
    draw.ellipse([(start_pt[0] - cr_s, start_pt[1] - cr_s), (start_pt[0] + cr_s, start_pt[1] + cr_s)], fill=core_col)
    draw.polygon([tip, h_left, h_right], fill=core_col)


def _draw_rotate_icon(
    draw: ImageDraw.ImageDraw,
    bbox_px: Tuple[float, float, float, float],
    width: int,
    rot_deg: int = 180,
) -> None:
    """Draw a high-contrast in-plane circular rotation arrow with degree label over `bbox_px`."""
    bx0, by0, bx1, by1 = bbox_px
    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    span = min(bx1 - bx0, by1 - by0)
    rad = max(16.0, span * 0.27)
    arc_w = max(4, width + 2)
    halo_w = arc_w + 4

    sweep = -235.0 if rot_deg < 0 else (245.0 if abs(rot_deg) == 180 else 235.0)
    start_deg = -130.0 if sweep > 0 else -50.0
    pts: List[Tuple[float, float]] = []
    num_pts = 56
    for i in range(num_pts + 1):
        ang = math.radians(start_deg + (sweep * i / num_pts))
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    start_pt = pts[0]
    end_pt = pts[-1]
    prev_pt = pts[-2]
    head_len = max(10.0, arc_w * 2.8)
    tan_ang = math.atan2(end_pt[1] - prev_pt[1], end_pt[0] - prev_pt[0])
    tip = (end_pt[0] + head_len * 0.45 * math.cos(tan_ang), end_pt[1] + head_len * 0.45 * math.sin(tan_ang))
    h_left = (tip[0] - head_len * math.cos(tan_ang - 0.56), tip[1] - head_len * math.sin(tan_ang - 0.56))
    h_right = (tip[0] - head_len * math.cos(tan_ang + 0.56), tip[1] - head_len * math.sin(tan_ang + 0.56))

    halo_col = (15, 23, 42, 235)
    core_col = (255, 255, 255, 252)

    draw.line(pts, fill=halo_col, width=halo_w, joint="curve")
    hr_s = halo_w / 2.0
    draw.ellipse([(start_pt[0] - hr_s, start_pt[1] - hr_s), (start_pt[0] + hr_s, start_pt[1] + hr_s)], fill=halo_col)
    pad_hl = head_len + 3.0
    h_tip_o = (tip[0] + 2.5 * math.cos(tan_ang), tip[1] + 2.5 * math.sin(tan_ang))
    h_lo = (h_tip_o[0] - pad_hl * math.cos(tan_ang - 0.62), h_tip_o[1] - pad_hl * math.sin(tan_ang - 0.62))
    h_ro = (h_tip_o[0] - pad_hl * math.cos(tan_ang + 0.62), h_tip_o[1] - pad_hl * math.sin(tan_ang + 0.62))
    draw.polygon([h_tip_o, h_lo, h_ro], fill=halo_col)

    draw.line(pts, fill=core_col, width=arc_w, joint="curve")
    cr_s = arc_w / 2.0
    draw.ellipse([(start_pt[0] - cr_s, start_pt[1] - cr_s), (start_pt[0] + cr_s, start_pt[1] + cr_s)], fill=core_col)
    draw.polygon([tip, h_left, h_right], fill=core_col)

    if rot_deg != 0:
        lbl = f"{abs(rot_deg)}°"
        font = _load_font(max(10, int(rad * 0.62)), bold=True)
        tb = draw.textbbox((0, 0), lbl, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        tx, ty = cx - tw / 2.0 - tb[0], cy - th / 2.0 - tb[1]
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, -2), (0, 2), (-2, 0), (2, 0)):
            draw.text((tx + dx, ty + dy), lbl, fill=halo_col, font=font)
        draw.text((tx, ty), lbl, fill=core_col, font=font)


def _wrap_text(text: str, font: ImageFont.ImageFont, max_width: int, draw: ImageDraw.ImageDraw) -> List[str]:
    words = text.split()
    lines: List[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        bbox = draw.textbbox((0, 0), cand, font=font)
        if (bbox[2] - bbox[0]) <= max_width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render_folded_check_images(
    base_image: Image.Image,
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
    size_px: int = 480,
) -> Tuple[Image.Image, Image.Image]:
    """Render clean `(front_img, back_img)` showing the solved folded result."""
    opts = options or PrintOptions()
    tw = design.target_w
    th = design.target_h
    long_t = max(tw, th, 1)
    fw = max(1, int(round(size_px * tw / long_t)))
    fh = max(1, int(round(size_px * th / long_t)))
    front = prepare_base_image(base_image, fw, fh, opts.crop_box)
    back = Image.new("RGB", (fw, fh), ImageColor.getrgb(opts.back_color))
    for img in (front, back):
        d = ImageDraw.Draw(img)
        for k in range(1, tw):
            p = int(round(k * fw / tw))
            d.line([(p, 0), (p, fh)], fill=(255, 255, 255), width=1)
        for k in range(1, th):
            p = int(round(k * fh / th))
            d.line([(0, p), (fw, p)], fill=(255, 255, 255), width=1)
        d.rectangle([(0, 0), (fw - 1, fh - 1)], outline=(15, 23, 42), width=3)
    return front, back


def _collapse_close_flat_caption(
    post_state: Sequence[TriangleState],
    design: PuzzleDesign,
) -> str:
    """Return Panel C ('CLOSE FLAT') caption, naming target dimensions only when `post_state`
    actually reaches the final target footprint (never on intermediate compound collapses)."""
    if post_state:
        inv_s = 1.0 / (2.0 * max(1, design.subgrid))
        xs = [vx * inv_s for ts in post_state for vx, _ in ts.verts_2x]
        ys = [vy * inv_s for ts in post_state for _, vy in ts.verts_2x]
        if xs and ys:
            span_w = max(xs) - min(xs)
            span_h = max(ys) - min(ys)
            tw, th = float(design.target_w), float(design.target_h)
            matches_target = (
                (abs(span_w - tw) < 1e-4 and abs(span_h - th) < 1e-4)
                or (abs(span_w - th) < 1e-4 and abs(span_h - tw) < 1e-4)
            )
            if matches_target:
                return (
                    f"2/2: Stack the pleated layers in this order into the "
                    f"{design.target_w}×{design.target_h} packet and press flat."
                )
    return "2/2: Stack the folded layers in this order and press flat before the next step."


def render_solution_image(
    base_image: Image.Image,
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
    guide: Optional[SequentialGuide] = None,
) -> Image.Image:
    """Render a standalone Printable Step-by-Step Folding Solution Guide sheet."""
    opts = options or PrintOptions()
    dpi = opts.dpi
    key = opts.paper_size.lower()
    pw_in, ph_in = PAPER_SIZES_INCHES.get(key if key != "square" else "letter", (8.5, 11.0))
    pw, ph = int(round(pw_in * dpi)), int(round(ph_in * dpi))

    page = Image.new("RGB", (pw, ph), (255, 255, 255))
    draw = ImageDraw.Draw(page)

    margin_x = int(0.55 * dpi)
    f_title = _load_font(max(16, int(0.20 * dpi)), bold=True)
    f_step_b = _load_font(max(10, int(0.095 * dpi)), bold=True)
    f_step = _load_font(max(9, int(0.082 * dpi)), bold=False)

    avail_w = pw - 2 * margin_x
    guide = guide if guide is not None else build_sequential_folding_guide(design)
    g_steps = guide.steps
    g_states = guide.states_by_step

    draw.text((margin_x, int(0.42 * dpi)), f"{opts.title} — Folding Solution Guide", fill=(15, 23, 42), font=f_title)
    step_count_label = (
        f"{len(g_steps)} {'STEP' if len(g_steps) == 1 else 'STEPS'}"
        if guide.is_expanded
        else f"{len(design.steps)} {'FOLD' if len(design.steps) == 1 else 'FOLDS'}"
    )
    legend_parts = [
        f"SEED #{design.seed}",
        step_count_label,
    ]
    if design.metrics.deductive_score is not None and design.metrics.difficulty_grade:
        legend_parts.append(
            f"SCORE {design.metrics.deductive_score:.0f}/100 ({design.metrics.difficulty_grade.upper()})"
        )
    legend_parts.extend([
        "BLUE DASHED = VALLEY",
        "RED DASH-DOT = MOUNTAIN",
    ])
    if design.subgrid > 1:
        legend_parts.append("HALF-GRID (.5)")
    if any(s.fold_type == "precrease" for s in g_steps):
        legend_parts.append("TEAL = PRE-CREASE")
    tuck_types = [kind for kind in ("WEAVE", "POCKET")
                  if any(s.fold_type == kind.lower() + "_tuck" for s in g_steps)]
    if tuck_types:
        legend_parts.append("GREEN = " + " / ".join(tuck_types) + " TUCK")
    if any(s.fold_type == "inside_reverse" for s in g_steps):
        legend_parts.append("PURPLE = INSIDE-REVERSE")
    if any(s.fold_type == "sink" for s in g_steps):
        legend_parts.append("INDIGO = CLOSED SINK")
    if any(s.fold_type == "miter_squash" for s in g_steps):
        legend_parts.append("AMBER = MITER SQUASH")
    if any(s.fold_type in ("squash", "swivel", "waterbomb", "twist") for s in g_steps):
        legend_parts.append("AMBER/TEAL/PINK = COMPOUND")
    from .perspective3d import render_3d_step_diagram, should_render_3d

    has_collapse_steps = any(s.fold_type in MULTI_CREASE_COLLAPSE_TYPES for s in g_steps)
    has_3d_steps = opts.show_3d_diagrams and any(should_render_3d(s) for s in g_steps)
    if any(s.fold_type == "cp_collapse" for s in g_steps):
        legend_parts.append("CYAN = CP COLLAPSE")
    if has_collapse_steps:
        legend_parts.append("GREEN = HOLD FLAT")
        legend_parts.append("A→A' = MATCH POINTS")
    if len(g_steps) > 1 or any(
        s.fold_type in ("weave_tuck", "pocket_tuck", "inside_reverse", "sink") for s in g_steps
    ):
        legend_parts.append("DOTTED = HIDDEN LAYER")
    if has_3d_steps:
        legend_parts.append("3D / IN PROGRESS = COMPLEX FOLDS" if has_collapse_steps else "3D VIEW = COMPLEX FOLDS")
    legend = "  •  ".join(legend_parts)

    legend_font = _load_font(max(9, int(0.095 * dpi)), mono=True)
    for scale in (0.095, 0.082, 0.072, 0.064, 0.056, 0.050, 0.044, 0.039):
        cand_font = _load_font(max(7, int(scale * dpi)), mono=True)
        lbox = draw.textbbox((0, 0), legend, font=cand_font)
        legend_font = cand_font
        if (lbox[2] - lbox[0]) <= avail_w:
            break
    draw.text((margin_x, int(0.70 * dpi)), legend, fill=(71, 85, 105), font=legend_font)

    unfolded_clean = render_puzzle_image(
        base_image,
        design,
        PrintOptions(
            cell_px=96,
            back_color=opts.back_color,
            gray_color=opts.gray_color,
            show_grid=False,
            crop_box=opts.crop_box,
        ),
        draw_overlays=False,
    )

    # Build ordered solution card list:
    # Multi-crease collapses expand into a 3-panel origami-book sequence:
    #   Na: Faded-art Crease Map with HOLD FLAT anchor, top-vs-hidden creases, and A->A' landmarks
    #   Nb: 3D 35% open pinch view (IN PROGRESS • 1/2)
    #   Nc: 3D 78% closing/layering view (IN PROGRESS • 2/2)
    cards: List[Tuple[str, Optional[int]]] = []
    for s_idx, st in enumerate(g_steps):
        if (
            opts.show_3d_diagrams
            and st.fold_type in MULTI_CREASE_COLLAPSE_TYPES
            and should_render_3d(st)
            and (s_idx + 1 < len(g_states))
        ):
            cards.append(("collapse_creases", s_idx))
            cards.append(("collapse_early", s_idx))
            cards.append(("collapse_late", s_idx))
        else:
            cards.append(("step", s_idx))
    cards.append(("solved_front", None))
    cards.append(("solved_back", None))

    total_cards = len(cards)
    cols = 3 if total_cards <= 9 else (4 if total_cards <= 16 else 5)
    rows = math.ceil(total_cards / cols)

    avail_h = ph - int(1.35 * dpi)
    gap_x = int((0.18 if cols <= 3 else 0.14) * dpi)
    gap_y = int((0.18 if rows <= 3 else 0.14) * dpi)
    card_w = (avail_w - (cols - 1) * gap_x) // cols
    card_h = (avail_h - (rows - 1) * gap_y) // rows
    card_h = min(card_h, int(card_w * 1.48))
    diag_px = min(card_w - int(0.16 * dpi), int(card_h * 0.66))

    if cols >= 4:
        f_step = _load_font(max(8, int(0.072 * dpi)), bold=False)
    line_h = int((0.105 if cols <= 3 else 0.092) * dpi)
    title_max_w = card_w - int(0.18 * dpi)
    title_font_scales = (0.095, 0.086, 0.078, 0.070, 0.062) if cols <= 3 else (0.082, 0.074, 0.066, 0.058)

    def _fit_title_font(text: str) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        chosen_f = f_step_b
        for sc in title_font_scales:
            cf = _load_font(max(8, int(sc * dpi)), bold=True)
            tb = draw.textbbox((0, 0), text, font=cf)
            chosen_f = cf
            if (tb[2] - tb[0]) <= title_max_w:
                break
        return chosen_f

    landmarks_cache: Dict[int, List[Tuple[str, Tuple[float, float], Tuple[float, float]]]] = {}
    anchor_cache: Dict[int, bool] = {}

    def _get_landmarks(s_idx: int) -> List[Tuple[str, Tuple[float, float], Tuple[float, float]]]:
        if s_idx not in landmarks_cache:
            if s_idx + 1 < len(g_states):
                landmarks_cache[s_idx] = _extract_collapse_landmarks(
                    g_states[s_idx],
                    g_states[s_idx + 1],
                    g_steps[s_idx],
                    design.subgrid,
                )
                stat_tris, _edges, _ctr = _extract_collapse_anchor(
                    g_states[s_idx],
                    g_states[s_idx + 1],
                    g_steps[s_idx],
                    design.subgrid,
                )
                anchor_cache[s_idx] = bool(stat_tris)
            else:
                landmarks_cache[s_idx] = []
                anchor_cache[s_idx] = False
        return landmarks_cache[s_idx]

    start_y = int(0.98 * dpi)
    for card_idx, (card_kind, s_idx) in enumerate(cards):
        r = card_idx // cols
        c = card_idx % cols
        cx = margin_x + c * (card_w + gap_x)
        cy = start_y + r * (card_h + gap_y)

        draw.rounded_rectangle(
            [(cx, cy), (cx + card_w, cy + card_h)],
            radius=max(6, int(0.05 * dpi)),
            fill=(248, 250, 252),
            outline=(203, 213, 225),
            width=max(1, dpi // 150),
        )

        dx = cx + (card_w - diag_px) // 2
        dy = cy + int(0.08 * dpi)

        if card_kind in ("step", "collapse_creases", "collapse_early", "collapse_late") and s_idx is not None:
            st = g_steps[s_idx]
            kind_tag, badge_col, badge_tint = _step_style(st)
            if card_kind == "collapse_creases":
                lms = _get_landmarks(s_idx)
                diag = _render_state_diagram(
                    unfolded_clean,
                    design,
                    s_idx,
                    st,
                    diag_px,
                    opts,
                    flip_back=False,
                    states_by_step=g_states,
                    collapse_diagram=True,
                    landmarks_grid=lms,
                )
                title_line = f"Step {st.step_index}a: {kind_tag} — CREASE MAP"
                lm_str = ", ".join(f"{lbl}→{lbl}'" for lbl, _, _ in lms)
                has_anchor = anchor_cache.get(s_idx, False)
                if has_anchor and lm_str:
                    desc_txt = f"Hold green base flat. Pinch M/V creases and guide {lm_str}."
                elif lm_str:
                    desc_txt = f"Pinch red mountain & blue valley creases; guide {lm_str} inward."
                elif st.fold_type == "cp_collapse":
                    desc_txt = "Hold green base flat; pinch red mountain & blue valley creases together."
                else:
                    desc_txt = st.description.split(": ", 1)[-1]
            elif card_kind == "collapse_early":
                lms = _get_landmarks(s_idx)
                has_anchor = anchor_cache.get(s_idx, False)
                early_prog = 0.17 if st.fold_type == "cp_collapse" else 0.28
                diag = render_3d_step_diagram(
                    unfolded_clean,
                    design,
                    g_states[s_idx],
                    g_states[s_idx + 1],
                    st,
                    diag_px,
                    badge_col,
                    badge_tint,
                    opts=opts,
                    progress=early_prog,
                    in_progress=True,
                    push_arrows_grid=None,
                    badge_label="IN PROGRESS • 1/2",
                    crease_style="in_progress_early",
                    collapse_landmarks=lms,
                    show_anchor_highlight=has_anchor,
                )
                title_line = f"Step {st.step_index}b: {kind_tag} — START PINCH"
                lm_names = ", ".join(lbl for lbl, _, _ in lms)
                if has_anchor and lm_names:
                    desc_txt = f"1/2: Hold green base flat; pinch M/V ridges and guide {lm_names} into this open 3D shape."
                elif lm_names:
                    desc_txt = f"1/2: Pinch red mountain & blue valley ridges and guide {lm_names} into this open 3D shape."
                else:
                    desc_txt = "1/2: Lift red mountain ridges and dip blue valleys into this open 3D shape."
            elif card_kind == "collapse_late":
                diag = render_3d_step_diagram(
                    unfolded_clean,
                    design,
                    g_states[s_idx],
                    g_states[s_idx + 1],
                    st,
                    diag_px,
                    badge_col,
                    badge_tint,
                    opts=opts,
                    progress=0.78,
                    in_progress=True,
                    push_arrows_grid=None,
                    badge_label="IN PROGRESS • 2/2",
                    crease_style="in_progress_late",
                )
                title_line = f"Step {st.step_index}c: {kind_tag} — CLOSE FLAT"
                desc_txt = _collapse_close_flat_caption(g_states[s_idx + 1], design)
            else:
                if opts.show_3d_diagrams and should_render_3d(st) and (s_idx + 1 < len(g_states)):
                    diag = render_3d_step_diagram(
                        unfolded_clean,
                        design,
                        g_states[s_idx],
                        g_states[s_idx + 1],
                        st,
                        diag_px,
                        badge_col,
                        badge_tint,
                        opts=opts,
                    )
                else:
                    is_collapse_2d = st.fold_type in MULTI_CREASE_COLLAPSE_TYPES
                    diag = _render_state_diagram(
                        unfolded_clean,
                        design,
                        s_idx,
                        st,
                        diag_px,
                        opts,
                        flip_back=False,
                        states_by_step=g_states,
                        collapse_diagram=is_collapse_2d,
                        landmarks_grid=_get_landmarks(s_idx) if is_collapse_2d else None,
                    )
                title_line = f"Step {st.step_index}: {kind_tag}"
                desc_txt = st.description.split(": ", 1)[-1]

            page.paste(diag, (dx, dy))
            t_font = _fit_title_font(title_line)
            draw.text((cx + int(0.09 * dpi), dy + diag_px + int(0.05 * dpi)), title_line, fill=badge_col, font=t_font)
            if desc_txt:
                desc_txt = desc_txt[0].upper() + desc_txt[1:]
            wrapped = _wrap_text(desc_txt, f_step, title_max_w, draw)
            for l_i, ln in enumerate(wrapped[:3]):
                draw.text(
                    (cx + int(0.09 * dpi), dy + diag_px + int(0.17 * dpi) + l_i * line_h),
                    ln,
                    fill=(51, 65, 85),
                    font=f_step,
                )
        elif card_kind == "solved_front":
            diag = _render_state_diagram(
                unfolded_clean,
                design,
                len(g_steps),
                None,
                diag_px,
                opts,
                flip_back=False,
                states_by_step=g_states,
            )
            page.paste(diag, (dx, dy))
            t_font = _fit_title_font("Solved — Front Side")
            draw.text(
                (cx + int(0.09 * dpi), dy + diag_px + int(0.05 * dpi)),
                "Solved — Front Side",
                fill=(21, 128, 61),
                font=t_font,
            )
            draw.text(
                (cx + int(0.09 * dpi), dy + diag_px + int(0.17 * dpi)),
                f"Completed {design.target_w}×{design.target_h} picture!",
                fill=(51, 65, 85),
                font=f_step,
            )
        else:
            diag = _render_state_diagram(
                unfolded_clean,
                design,
                len(g_steps),
                None,
                diag_px,
                opts,
                flip_back=True,
                states_by_step=g_states,
            )
            page.paste(diag, (dx, dy))
            t_font = _fit_title_font("Solved — Reverse Side")
            draw.text(
                (cx + int(0.09 * dpi), dy + diag_px + int(0.05 * dpi)),
                "Solved — Reverse Side",
                fill=(15, 23, 42),
                font=t_font,
            )
            draw.text(
                (cx + int(0.09 * dpi), dy + diag_px + int(0.17 * dpi)),
                f"Solid {design.target_w}×{design.target_h} back squares.",
                fill=(51, 65, 85),
                font=f_step,
            )

    return page


def render_pdf_bundle(
    base_image: Image.Image,
    design: PuzzleDesign,
    options: Optional[PrintOptions] = None,
    guide: Optional[SequentialGuide] = None,
) -> bytes:
    """Render a multi-page 300-DPI print-ready PDF bundle in memory:
      - Page 1: Unfolded Puzzle Sheet
      - Page 2 (if include_duplex_back): Duplex Back-Side Alignment Grid (prints on back of Sheet 1!)
      - Last Page (if include_solution): Step-by-Step Folding Solution Sheet (prints on Sheet 2!)
    """
    opts = options or PrintOptions()
    pages: List[Image.Image] = [render_printable_puzzle_page(base_image, design, opts)]
    if opts.include_duplex_back:
        pages.append(render_back_grid_image(design, opts))
    if opts.include_solution:
        pages.append(render_solution_image(base_image, design, opts, guide=guide))

    buf = io.BytesIO()
    pages[0].save(
        buf,
        format="PDF",
        resolution=float(opts.dpi),
        save_all=True,
        append_images=pages[1:],
    )
    return buf.getvalue()
