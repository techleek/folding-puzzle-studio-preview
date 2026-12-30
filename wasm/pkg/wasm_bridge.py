"""FastAPI-free studio bridge for Pyodide/WebAssembly and server sharing.

This module keeps all studio serialization, preview rendering, and lazy
300-DPI export logic decoupled from FastAPI so the exact same pipeline runs
both inside a Pyodide Web Worker in the browser and behind the FastAPI server.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
import io
import json
import base64
import math
import os
from typing import Any, Dict, Optional, Sequence, Tuple, Union
import uuid

from PIL import Image

from .engine import PuzzleDesign, generate_puzzle, get_topology, verify_puzzle
from .guide import (
    SequentialGuide,
    build_sequential_folding_guide,
    extract_hidden_layer_edges,
    extract_pocket_insertion_overlay,
)
from .renderer import (
    PrintOptions,
    prepare_base_image,
    render_back_grid_image,
    render_pdf_bundle,
    render_printable_puzzle_page,
    render_puzzle_image,
    render_solution_image,
)

DEFAULT_PYODIDE_INDEX_URL = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"

WASM_PYTHON_FILES: Tuple[str, ...] = (
    "__init__.py",
    "cp_solver.py",
    "difficulty.py",
    "engine.py",
    "guide.py",
    "perspective3d.py",
    "renderer.py",
    "wasm_bridge.py",
)

WASM_FONT_FILES: Tuple[str, ...] = (
    "fonts/DejaVuSans.ttf",
    "fonts/DejaVuSans-Bold.ttf",
    "fonts/DejaVuSansMono.ttf",
    "fonts/LICENSE.txt",
)

WASM_RUST_FILES: Tuple[str, ...] = (
    "fp_wasm.js",
    "fp_wasm_bg.wasm",
)

BUILTIN_SAMPLES = [
    {
        "id": "red_panda",
        "title": "Autumn Red Panda",
        "filename": "red_panda.jpg",
        "description": "Gouache woodland red panda with lantern, birdhouse & autumn leaves",
    },
    {
        "id": "koi_pond",
        "title": "Yin-Yang Koi Pond",
        "filename": "koi_pond.jpg",
        "description": "Vermilion & indigo koi circling lotus blossoms and emerald lily pads",
    },
]

_VALID_PNG_ASSETS = frozenset({"puzzle_sheet", "puzzle_square", "back_grid", "solution_guide"})


class CachedWasmJob:
    """In-memory puzzle job retained briefly for lazy 300-DPI export."""

    def __init__(
        self,
        base_img: Image.Image,
        design: PuzzleDesign,
        opts: PrintOptions,
        guide: Optional[SequentialGuide] = None,
    ) -> None:
        self.base_img = base_img
        self.design = design
        self.opts = opts
        self.guide = guide


_WASM_JOB_CACHE: "OrderedDict[str, CachedWasmJob]" = OrderedDict()
_MAX_WASM_JOBS = 4


def clear_wasm_cache() -> None:
    """Clear all cached WASM generation jobs."""
    _WASM_JOB_CACHE.clear()


def _store_wasm_job(job: CachedWasmJob) -> str:
    jid = uuid.uuid4().hex[:12]
    _WASM_JOB_CACHE[jid] = job
    _WASM_JOB_CACHE.move_to_end(jid)
    while len(_WASM_JOB_CACHE) > _MAX_WASM_JOBS:
        _WASM_JOB_CACHE.popitem(last=False)
    return jid


def _get_wasm_job(job_id: str) -> CachedWasmJob:
    job = _WASM_JOB_CACHE.get(job_id)
    if job is None:
        raise KeyError(f"Puzzle session '{job_id}' expired; please generate again.")
    _WASM_JOB_CACHE.move_to_end(job_id)
    return job


def parse_bool_override(value: Optional[Union[str, bool]]) -> Optional[bool]:
    """Parse tri-state studio override ('auto'/None, 'true'/True, 'false'/False)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    norm = str(value).strip().lower()
    if norm in ("", "auto", "none", "null"):
        return None
    if norm in ("true", "1", "yes"):
        return True
    if norm in ("false", "0", "no"):
        return False
    return None


def parse_crop_box(
    crop_value: Optional[Union[str, Sequence[Any]]],
) -> Optional[Tuple[float, float, float]]:
    """Parse 'cx,cy,scale' crop box string or 3-element numeric sequence."""
    if crop_value is None:
        return None
    if isinstance(crop_value, str):
        text = crop_value.strip()
        if not text:
            return None
        parts: Sequence[Any] = [p.strip() for p in text.split(",")]
    elif isinstance(crop_value, (list, tuple)):
        parts = crop_value
    else:
        raise ValueError("Invalid crop_box: expected 'cx,cy,scale' string or 3-element sequence.")

    if len(parts) != 3:
        raise ValueError("Invalid crop_box: expected 3 values (cx, cy, scale).")

    try:
        vals = []
        for item in parts:
            if isinstance(item, bool):
                raise ValueError("Boolean value is not allowed in crop_box.")
            num = float(item)
            if not math.isfinite(num):
                raise ValueError("Non-finite value is not allowed in crop_box.")
            vals.append(num)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid crop_box: {exc}") from exc
    return (vals[0], vals[1], vals[2])


def img_to_data_url(img: Image.Image, max_side: int = 960, fmt: str = "PNG") -> str:
    """Encode a PIL image as a base64 data URL scaled within ``max_side``."""
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        img = img.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = "image/png" if fmt.upper() == "PNG" else "image/jpeg"
    return f"data:{mime};base64,{b64}"


def serialize_design_with_guide(
    design: PuzzleDesign,
    guide: Optional[SequentialGuide] = None,
) -> Dict[str, Any]:
    """Serialize ``PuzzleDesign`` alongside expanded sequential guide steps & states."""
    if guide is None:
        guide = build_sequential_folding_guide(design)
    topo = get_topology(design.sim_grid_w, design.sim_grid_h)
    design_payload = design.to_dict()
    design_payload["guide_expanded"] = guide.is_expanded
    design_payload["guide_steps"] = [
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
            "crease_line": [
                list(p)
                for p in st.crease_endpoints_grid(design.grid_w, design.subgrid, grid_h=design.grid_h)
            ],
            "crease_segments": [[list(a), list(b), pol] for a, b, pol in st.crease_segments],
            "hidden_edges": (
                [
                    [list(a), list(b)]
                    for a, b in extract_hidden_layer_edges(
                        topo, guide.states_by_step[idx], subgrid=design.subgrid
                    )
                ]
                if st.fold_type not in ("turn_over", "rotate")
                else []
            ),
            "pocket_outline": (
                extract_pocket_insertion_overlay(
                    topo,
                    guide.states_by_step[idx],
                    guide.states_by_step[idx + 1],
                    st.moved_tri_ids,
                    st.fold_type,
                    subgrid=design.subgrid,
                )
                if (st.fold_type not in ("turn_over", "rotate") and idx + 1 < len(guide.states_by_step))
                else {"slots": [], "boundary_edges": [], "buried_creases": []}
            ),
        }
        for idx, st in enumerate(guide.steps)
    ]
    design_payload["guide_states"] = [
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
        for step_state in guide.states_by_step
    ]
    return design_payload


def build_wasm_manifest(
    pyodide_index_url: Optional[str] = None,
    asset_base: str = "wasm/pkg",
    rust_wasm_base: str = "wasm/rust",
) -> Dict[str, Any]:
    """Return the manifest consumed by ``wasm_worker.js`` and ``app.js``."""
    resolved_url = (
        pyodide_index_url
        or os.environ.get("FOLDING_PUZZLE_PYODIDE_URL")
        or DEFAULT_PYODIDE_INDEX_URL
    )
    if not resolved_url.endswith("/"):
        resolved_url = f"{resolved_url}/"
    rust_base = rust_wasm_base.rstrip("/")
    files = [*WASM_PYTHON_FILES, *WASM_FONT_FILES]
    return {
        "runtime": "rust",
        "rust_wasm": {
            "base": rust_base,
            "js": f"{rust_base}/fp_wasm.js",
            "wasm": f"{rust_base}/fp_wasm_bg.wasm",
        },
        "pyodide_index_url": resolved_url,
        "packages": ["pillow"],
        "package_name": "folding_puzzle",
        "asset_base": asset_base.rstrip("/"),
        "files": files,
        "python_files": list(WASM_PYTHON_FILES),
        "font_files": list(WASM_FONT_FILES),
    }


def _coerce_image_bytes(image_bytes: Any) -> bytes:
    if image_bytes is None:
        raise ValueError("Missing image bytes.")
    if hasattr(image_bytes, "to_bytes"):
        raw = bytes(image_bytes.to_bytes())
    else:
        raw = bytes(image_bytes)
    if not raw:
        raise ValueError("Empty image file.")
    return raw


def parse_optional_int(value: Any, name: str) -> Optional[int]:
    """Parse an optional integer parameter, treating None/blank as None and rejecting booleans."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, not bool.")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return None
        try:
            return int(text)
        except ValueError as exc:
            raise ValueError(f"{name} must be an integer, got {value!r}.") from exc
    raise ValueError(f"{name} must be an integer, got {value!r}.")


def _parse_required_int(value: Any, name: str) -> int:
    parsed = parse_optional_int(value, name)
    if parsed is None:
        raise ValueError(f"{name} must be an integer.")
    return parsed


def _parse_seed(seed: Optional[Union[int, str]]) -> Optional[int]:
    if seed is None or isinstance(seed, bool):
        return None
    if isinstance(seed, int):
        return seed
    text = str(seed).strip()
    if text == "":
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise ValueError("Seed must be an integer.") from exc


def generate_design_from_params(
    *,
    difficulty: str = "medium",
    grid_size: int = 8,
    target_size: int = 4,
    grid_h: Optional[int] = None,
    target_h: Optional[int] = None,
    seed: Optional[Union[int, str]] = None,
    allow_diagonal: Optional[Union[str, bool]] = None,
    allow_advanced: Optional[Union[str, bool]] = None,
    allow_compound: Optional[Union[str, bool]] = None,
    allow_half_grid: Optional[Union[str, bool]] = None,
    allow_cp_solver: Optional[Union[str, bool]] = None,
    enable_adversarial: Optional[Union[str, bool]] = True,
    base_image: Optional[Image.Image] = None,
    crop_box: Optional[Tuple[float, float, float]] = None,
) -> PuzzleDesign:
    """Resolve UI parameters, generate a puzzle design, and verify correctness."""
    parsed_grid_size = _parse_required_int(grid_size, "grid_size")
    parsed_target_size = _parse_required_int(target_size, "target_size")
    parsed_grid_h = parse_optional_int(grid_h, "grid_h")
    parsed_target_h = parse_optional_int(target_h, "target_h")
    parsed_seed = _parse_seed(seed)
    diag_override = parse_bool_override(allow_diagonal)
    adv_override = parse_bool_override(allow_advanced)

    comp_override: Optional[bool] = adv_override if adv_override is False else None
    parsed_comp = parse_bool_override(allow_compound)
    if parsed_comp is not None:
        comp_override = parsed_comp

    hg_override = parse_bool_override(allow_half_grid)

    cp_override: Optional[bool] = (
        False if (adv_override is False or comp_override is False) else None
    )
    parsed_cp = parse_bool_override(allow_cp_solver)
    if parsed_cp is not None:
        cp_override = parsed_cp

    parsed_adv_score = parse_bool_override(enable_adversarial)
    adv_score_flag = False if parsed_adv_score is False else True

    design = generate_puzzle(
        grid_size=parsed_grid_size,
        target_size=parsed_target_size,
        grid_h=parsed_grid_h,
        target_h=parsed_target_h,
        difficulty=str(difficulty),
        seed=parsed_seed,
        allow_diagonal=diag_override,
        allow_subset=adv_override,
        allow_tuck=adv_override,
        allow_reverse=adv_override,
        allow_compound=comp_override,
        allow_half_grid=hg_override,
        allow_cp_solver=cp_override,
        enable_adversarial_scoring=adv_score_flag,
        base_image=base_image,
        crop_box=crop_box,
    )
    if not verify_puzzle(design):
        raise RuntimeError("Generated puzzle failed verification.")
    return design


def render_previews_dict(
    base_img: Image.Image,
    design: PuzzleDesign,
    opts: PrintOptions,
    *,
    guide: Optional[SequentialGuide] = None,
) -> Dict[str, str]:
    """Render fast preview PNG data URLs for the interactive studio."""
    preview_opts = replace(opts, dpi=150, cell_px=120)
    unfolded_clean = render_puzzle_image(base_img, design, preview_opts, draw_overlays=False)
    unfolded_with_grid = render_puzzle_image(base_img, design, preview_opts, draw_overlays=True)
    sheet_preview = render_printable_puzzle_page(base_img, design, preview_opts)
    back_preview = render_back_grid_image(design, preview_opts)
    sol_preview = (
        render_solution_image(base_img, design, preview_opts)
        if guide is None
        else render_solution_image(base_img, design, preview_opts, guide=guide)
    )
    scale_base = 480.0 / max(1, max(design.target_w, design.target_h))
    bw = max(1, int(round(design.target_w * scale_base)))
    bh = max(1, int(round(design.target_h * scale_base)))
    sq_base_preview = prepare_base_image(base_img, bw, bh, opts.crop_box)
    return {
        "base_square": img_to_data_url(sq_base_preview, max_side=480),
        "unfolded_clean": img_to_data_url(unfolded_clean, max_side=960),
        "unfolded_grid": img_to_data_url(unfolded_with_grid, max_side=960),
        "sheet_page": img_to_data_url(sheet_preview, max_side=980),
        "back_page": img_to_data_url(back_preview, max_side=980),
        "solution_page": img_to_data_url(sol_preview, max_side=1080),
    }


def _design_dim_tag(design: PuzzleDesign) -> str:
    if design.grid_w == design.grid_h and design.target_w == design.target_h:
        return ""
    return f"{design.grid_w}x{design.grid_h}_to_{design.target_w}x{design.target_h}"


def _export_filename_prefix(design: PuzzleDesign) -> str:
    tag = _design_dim_tag(design)
    return f"folding_puzzle_{tag}" if tag else "folding_puzzle"


def _png_export_asset_label(design: PuzzleDesign, asset_name: str) -> str:
    if asset_name == "puzzle_square" and design.grid_w != design.grid_h:
        return "puzzle_unfolded"
    return asset_name


def render_export_pdf_bytes(
    base_img: Image.Image,
    design: PuzzleDesign,
    opts: PrintOptions,
    *,
    guide: Optional[SequentialGuide] = None,
) -> Tuple[bytes, str]:
    """Render the 300-DPI multi-page PDF bundle and return (bytes, filename)."""
    hi_opts = replace(opts, dpi=300, cell_px=240)
    pdf_bytes = (
        render_pdf_bundle(base_img, design, hi_opts)
        if guide is None
        else render_pdf_bundle(base_img, design, hi_opts, guide=guide)
    )
    fname = f"{_export_filename_prefix(design)}_{design.difficulty}_{design.seed}.pdf"
    return pdf_bytes, fname


def render_export_png_bytes(
    base_img: Image.Image,
    design: PuzzleDesign,
    opts: PrintOptions,
    asset_name: str,
    *,
    guide: Optional[SequentialGuide] = None,
) -> Tuple[bytes, str]:
    """Render a 300-DPI PNG asset and return (bytes, filename)."""
    hi_opts = replace(opts, dpi=300, cell_px=240)
    if asset_name == "puzzle_sheet":
        img = render_printable_puzzle_page(base_img, design, hi_opts)
    elif asset_name == "puzzle_square":
        img = render_puzzle_image(base_img, design, hi_opts, draw_overlays=True)
    elif asset_name == "back_grid":
        img = render_back_grid_image(design, hi_opts)
    elif asset_name == "solution_guide":
        img = (
            render_solution_image(base_img, design, hi_opts)
            if guide is None
            else render_solution_image(base_img, design, hi_opts, guide=guide)
        )
    else:
        raise ValueError(f"Unknown asset '{asset_name}'")

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(300, 300))
    prefix = _export_filename_prefix(design)
    label = _png_export_asset_label(design, asset_name)
    fname = f"{prefix}_{label}_{design.seed}.png"
    return buf.getvalue(), fname


def generate_studio_payload(
    image_bytes: Any,
    *,
    title: str = "FoldingPuzzle",
    difficulty: str = "medium",
    grid_size: int = 8,
    target_size: int = 4,
    grid_h: Optional[int] = None,
    target_h: Optional[int] = None,
    seed: Optional[Union[int, str]] = None,
    allow_diagonal: Optional[Union[str, bool]] = None,
    allow_advanced: Optional[Union[str, bool]] = None,
    allow_compound: Optional[Union[str, bool]] = None,
    allow_half_grid: Optional[Union[str, bool]] = None,
    allow_cp_solver: Optional[Union[str, bool]] = None,
    enable_adversarial: Optional[Union[str, bool]] = True,
    paper_size: str = "letter",
    puzzle_inches: float = 6.0,
    back_color: str = "#BAE6FD",
    gray_color: str = "#CBD5E1",
    include_duplex_back: bool = True,
    include_solution: bool = True,
    crop_box: Optional[Union[str, Sequence[float]]] = None,
    foldology_tile_marks: Optional[Union[str, bool]] = True,
    optimize_orientation: Optional[Union[str, bool]] = True,
    cache_job: bool = True,
) -> Dict[str, Any]:
    """Generate puzzle, sequential guide, and studio previews from image bytes."""
    raw = _coerce_image_bytes(image_bytes)
    try:
        base_img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as exc:
        raise ValueError(f"Invalid image file: {exc}") from exc

    parsed_crop = parse_crop_box(crop_box)
    parsed_opt_orient = parse_bool_override(optimize_orientation)
    opt_orient_flag = True if parsed_opt_orient is None else parsed_opt_orient
    parsed_tile_marks = parse_bool_override(foldology_tile_marks)
    tile_marks_flag = True if parsed_tile_marks is None else parsed_tile_marks

    design = generate_design_from_params(
        difficulty=difficulty,
        grid_size=grid_size,
        target_size=target_size,
        grid_h=grid_h,
        target_h=target_h,
        seed=seed,
        allow_diagonal=allow_diagonal,
        allow_advanced=allow_advanced,
        allow_compound=allow_compound,
        allow_half_grid=allow_half_grid,
        allow_cp_solver=allow_cp_solver,
        enable_adversarial=enable_adversarial,
        base_image=base_img if opt_orient_flag else None,
        crop_box=parsed_crop if opt_orient_flag else None,
    )

    opts = PrintOptions(
        title=str(title).strip() or "FoldingPuzzle",
        paper_size=str(paper_size),
        dpi=300,
        puzzle_inches=float(puzzle_inches),
        cell_px=180,
        back_color=str(back_color),
        gray_color=str(gray_color),
        include_duplex_back=bool(include_duplex_back),
        include_solution=bool(include_solution),
        crop_box=parsed_crop,
        foldology_tile_marks=tile_marks_flag,
    )

    guide = build_sequential_folding_guide(design)
    job_id = (
        _store_wasm_job(CachedWasmJob(base_img, design, opts, guide=guide))
        if cache_job
        else uuid.uuid4().hex[:12]
    )
    previews = render_previews_dict(base_img, design, opts, guide=guide)
    design_payload = serialize_design_with_guide(design, guide=guide)
    prefix = _export_filename_prefix(design)
    square_label = _png_export_asset_label(design, "puzzle_square")

    return {
        "job_id": job_id,
        "design": design_payload,
        "previews": previews,
        "exports": {
            "pdf_filename": f"{prefix}_{design.difficulty}_{design.seed}.pdf",
            "puzzle_png_filename": f"{prefix}_puzzle_sheet_{design.seed}.png",
            "square_png_filename": f"{prefix}_{square_label}_{design.seed}.png",
            "back_png_filename": f"{prefix}_back_grid_{design.seed}.png",
            "solution_png_filename": f"{prefix}_solution_guide_{design.seed}.png",
        },
    }


def generate_studio_json(
    image_bytes: Any,
    params_json: str = "{}",
) -> str:
    """Entry point invoked from Pyodide JS; returns serialized JSON payload."""
    params = json.loads(params_json) if params_json else {}
    payload = generate_studio_payload(
        image_bytes,
        title=params.get("title", "FoldingPuzzle"),
        difficulty=params.get("difficulty", "medium"),
        grid_size=params.get("grid_size", 8),
        target_size=params.get("target_size", 4),
        grid_h=params.get("grid_h"),
        target_h=params.get("target_h"),
        seed=params.get("seed"),
        allow_diagonal=params.get("allow_diagonal"),
        allow_advanced=params.get("allow_advanced"),
        allow_compound=params.get("allow_compound"),
        allow_half_grid=params.get("allow_half_grid"),
        allow_cp_solver=params.get("allow_cp_solver"),
        enable_adversarial=params.get("enable_adversarial", True),
        paper_size=params.get("paper_size", "letter"),
        puzzle_inches=params.get("puzzle_inches", 6.0),
        back_color=params.get("back_color", "#BAE6FD"),
        gray_color=params.get("gray_color", "#CBD5E1"),
        include_duplex_back=params.get("include_duplex_back", True),
        include_solution=params.get("include_solution", True),
        crop_box=params.get("crop_box"),
        foldology_tile_marks=params.get("foldology_tile_marks", True),
        optimize_orientation=params.get("optimize_orientation", True),
    )
    return json.dumps(payload)


def export_studio_pdf(job_id: str) -> bytes:
    """Lazily render 300-DPI multi-page PDF bytes for a cached WASM job."""
    job = _get_wasm_job(job_id)
    pdf_bytes, _ = render_export_pdf_bytes(job.base_img, job.design, job.opts, guide=job.guide)
    return pdf_bytes


def export_studio_png(job_id: str, asset_name: str) -> bytes:
    """Lazily render a 300-DPI PNG asset for a cached WASM job."""
    if asset_name not in _VALID_PNG_ASSETS:
        raise ValueError(f"Unknown asset '{asset_name}'")
    job = _get_wasm_job(job_id)
    png_bytes, _ = render_export_png_bytes(
        job.base_img, job.design, job.opts, asset_name, guide=job.guide
    )
    return png_bytes
