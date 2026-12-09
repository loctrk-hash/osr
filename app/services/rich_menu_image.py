from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.services.rich_menu_definitions import (
    RICH_MENU_COLUMNS,
    RICH_MENU_HEIGHT,
    RICH_MENU_ROWS,
    RICH_MENU_WIDTH,
    RichMenuSpec,
    all_specs,
    area_bounds,
)

IMAGE_BYTES_LIMIT = 1024 * 1024  # LINE rejects rich menu images larger than 1MB.
BACKGROUND_COLOR = "#EEF1F5"
BLANK_FILL = "#F7F8FA"
BLANK_BORDER = "#D8DEE6"
TEXT_COLOR = "#FFFFFF"
CELL_INSET = 18
PANEL_INSET = 26
PANEL_RADIUS = 28
BORDER_WIDTH = 3

FONT_CANDIDATES = (
    "~/.fonts/NotoSansSC-Regular.otf",
    "~/.local/share/fonts/NotoSansSC-Regular.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKtc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJKtc-Regular.otf",
)


def resolve_font_path(font_path: str | Path | None = None) -> Path:
    """Locate a CJK-capable font; an explicit path or env var wins."""
    candidates: list[Path] = []
    if font_path:
        candidates.append(Path(font_path).expanduser())
    env_font = os.environ.get("RICH_MENU_FONT_PATH")
    if env_font:
        candidates.append(Path(env_font).expanduser())
    candidates.extend(Path(path).expanduser() for path in FONT_CANDIDATES)

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    tried = "\n".join(f"  - {path}" for path in candidates)
    raise FileNotFoundError(
        "找不到可用的中文字型。請安裝 Noto Sans CJK，或以 --font / "
        f"RICH_MENU_FONT_PATH 指定字型檔。已嘗試：\n{tried}"
    )


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    font_path: Path,
    max_width: int,
    *,
    start_size: int = 132,
    min_size: int = 48,
    step: int = 6,
) -> ImageFont.FreeTypeFont:
    size = start_size
    while size > min_size:
        font = ImageFont.truetype(str(font_path), size)
        left, _, right, _ = draw.textbbox((0, 0), text, font=font, anchor="mm")
        if right - left <= max_width:
            return font
        size -= step
    return ImageFont.truetype(str(font_path), min_size)


def render_rich_menu(
    spec: RichMenuSpec,
    output_path: str | Path,
    *,
    font_path: str | Path | None = None,
) -> Path:
    resolved_font = resolve_font_path(font_path)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    image = Image.new("RGB", (RICH_MENU_WIDTH, RICH_MENU_HEIGHT), BACKGROUND_COLOR)
    draw = ImageDraw.Draw(image)
    items_by_cell = {(item.row, item.column): item for item in spec.items}

    for row in range(RICH_MENU_ROWS):
        for column in range(RICH_MENU_COLUMNS):
            bounds = area_bounds(row, column)
            box = (
                bounds["x"] + CELL_INSET,
                bounds["y"] + CELL_INSET,
                bounds["x"] + bounds["width"] - CELL_INSET,
                bounds["y"] + bounds["height"] - CELL_INSET,
            )
            item = items_by_cell.get((row, column))

            if item is None:
                # Keep the six-cell layout visible while leaving the cell empty.
                draw.rounded_rectangle(
                    box,
                    radius=PANEL_RADIUS,
                    fill=BLANK_FILL,
                    outline=BLANK_BORDER,
                    width=BORDER_WIDTH,
                )
                continue

            draw.rounded_rectangle(
                box,
                radius=PANEL_RADIUS,
                fill=spec.color,
            )

            text_box = (
                box[0] + PANEL_INSET,
                box[1] + PANEL_INSET,
                box[2] - PANEL_INSET,
                box[3] - PANEL_INSET,
            )
            max_text_width = text_box[2] - text_box[0]
            font = _fit_font(draw, item.label, resolved_font, max_text_width)
            center = ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
            draw.text(center, item.label, font=font, fill=TEXT_COLOR, anchor="mm")

    image.save(output, format="PNG", optimize=True, compress_level=9)
    if output.stat().st_size > IMAGE_BYTES_LIMIT:
        # Flat-color artwork should normally fit already; quantizing is a fallback.
        image.convert("P", palette=Image.ADAPTIVE, colors=64).save(
            output, format="PNG", optimize=True, compress_level=9
        )
    if output.stat().st_size > IMAGE_BYTES_LIMIT:
        raise ValueError(
            f"{output} is larger than 1MB ({output.stat().st_size} bytes)"
        )

    return output


def render_all(
    output_dir: str | Path,
    *,
    font_path: str | Path | None = None,
) -> list[tuple[RichMenuSpec, Path]]:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    rendered: list[tuple[RichMenuSpec, Path]] = []
    for spec in all_specs():
        output = directory / f"{spec.role.lower()}.png"
        render_rich_menu(spec, output, font_path=font_path)
        rendered.append((spec, output))
    return rendered
