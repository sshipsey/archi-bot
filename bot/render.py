"""Render Archipelago text-client-style log images with Pillow."""
from __future__ import annotations

import io
from PIL import Image, ImageDraw, ImageFont

# Colors matching the Archipelago text client (CommonClient / kvui palette)
COLORS = {
    "player": "#FAFAD2",       # other players (yellow)
    "goal_player": "#EE00EE",  # the slot that completed (magenta)
    "location": "#00FF7F",     # green
    "progression": "#AF99EF",  # plum
    "useful": "#6D8BE8",       # slateblue
    "trap": "#FA8072",         # salmon
    "filler": "#00EEEE",       # cyan
    "entrance": "#6F87DE",     # blue
    "text": "#FFFFFF",
    "bg": "#0E0E1A",
    "title": "#FFD700",
}

# Map AP "color" JSONMessagePart values to hex
AP_COLOR_MAP = {
    "red": "#EE0000", "green": "#00FF7F", "yellow": "#FAFAD2", "blue": "#6F87DE",
    "magenta": "#EE00EE", "cyan": "#00EEEE", "white": "#FFFFFF", "black": "#000000",
    "slateblue": "#6D8BE8", "plum": "#AF99EF", "salmon": "#FA8072", "orange": "#FF7700",
}

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
]

FONT_SIZE = 15
LINE_HEIGHT = 21
PAD = 18
COL_GAP = 36
MAX_LINES_PER_COL = 55
MAX_COLS = 5


def _load_font(size: int = FONT_SIZE):
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_log(title: str, lines: list[list[tuple[str, str]]]) -> bytes:
    """Render a titled log image.

    lines: each line is a list of (text, hex_color) segments.
    Returns PNG bytes.
    """
    font = _load_font()
    title_font = _load_font(FONT_SIZE + 4)

    def line_width(line) -> float:
        return sum(font.getlength(t) for t, _ in line)

    n = max(len(lines), 1)
    cols = min(MAX_COLS, (n + MAX_LINES_PER_COL - 1) // MAX_LINES_PER_COL)
    per_col = (n + cols - 1) // cols
    columns = [lines[i * per_col:(i + 1) * per_col] for i in range(cols)]

    col_widths = [max((line_width(l) for l in col), default=100) for col in columns]
    title_w = title_font.getlength(title)
    body_w = sum(col_widths) + COL_GAP * (cols - 1)
    width = int(max(body_w, title_w)) + PAD * 2
    title_h = LINE_HEIGHT + 14
    height = title_h + per_col * LINE_HEIGHT + PAD * 2

    img = Image.new("RGB", (width, height), COLORS["bg"])
    draw = ImageDraw.Draw(img)
    draw.text((PAD, PAD), title, font=title_font, fill=COLORS["title"])
    draw.line(
        [(PAD, PAD + title_h - 8), (width - PAD, PAD + title_h - 8)],
        fill="#333355", width=1,
    )

    x = PAD
    for col, cw in zip(columns, col_widths):
        for row, line in enumerate(col):
            cx = x
            y = PAD + title_h + row * LINE_HEIGHT
            for text, color in line:
                draw.text((cx, y), text, font=font, fill=color)
                cx += font.getlength(text)
        x += cw + COL_GAP

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
