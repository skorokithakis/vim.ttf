#! /usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["uharfbuzz", "fonttools==4.69.1"]
# ///
import difflib
import html
import re
import sys
import tempfile
from pathlib import Path
from typing import Callable

import uharfbuzz
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_font

EXPLAINER_DIRECTORY = ROOT / "explainer"
FONT_PATH = ROOT / "Vim.ttf"

# Measured on one machine with build_font.py --max-keys N. Each row is
# (key limit, font bytes, glyph count, rlig lookup count, build seconds).
SIZES = [
    (4, 2145772, 46939, 321, 22.43),
    (8, 2159664, 47323, 543, 23.97),
    (16, 2189956, 48101, 1131, 24.40),
    (32, 2250612, 49637, 2883, 28.61),
    (64, 2375188, 52709, 7203, 38.94),
    (128, 2628464, 58863, 15843, 105.62),
]


def build_features_for_committed_font() -> str:
    with tempfile.TemporaryDirectory() as directory:
        temporary_font = Path(directory) / "Vim.ttf"
        temporary_feature_file = Path(directory) / "vim.fea"
        build_font.build(
            build_font.DEFAULT_MAX_KEYS, temporary_font, temporary_feature_file
        )
        if temporary_font.read_bytes() != FONT_PATH.read_bytes():
            raise SystemExit(
                "The generated font does not match Vim.ttf. Rebuild Vim.ttf with "
                "./build_font.py before generating the page, so the traces describe "
                "the committed font."
            )
        return temporary_feature_file.read_text()


def rlig_feature_names(feature_text: str) -> list[str]:
    feature_body = re.search(r"feature rlig \{(.*?)\} rlig;", feature_text, re.S)
    if feature_body is None:
        raise ValueError("The generated feature file has no rlig feature.")
    return re.findall(r"lookup (\S+);", feature_body.group(1))


def rlig_lookup_names(feature_text: str) -> dict[int, str]:
    top_level_names = rlig_feature_names(feature_text)
    glyph_substitution = TTFont(str(FONT_PATH))["GSUB"].table
    feature = next(
        feature_record.Feature
        for feature_record in glyph_substitution.FeatureList.FeatureRecord
        if feature_record.FeatureTag == "rlig"
    )
    if len(feature.LookupListIndex) != len(top_level_names):
        raise ValueError(
            f"The rlig feature has {len(feature.LookupListIndex)} lookups in "
            f"Vim.ttf but {len(top_level_names)} names in the generated feature file."
        )
    # Nested and anonymous lookups are not listed in the rlig feature, so only
    # top-level lookups get a readable name.
    return dict(zip(feature.LookupListIndex, top_level_names))


def trace_history(
    text: str, font: uharfbuzz.Font, lookup_names: dict[int, str]
) -> tuple[list[tuple[str, list[str]]], list[tuple[str, int, int, int]]]:
    buffer = uharfbuzz.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    snapshots: list[tuple[str, list[str]]] = []
    errors: list[Exception] = []

    def message(message_text: str) -> bool:
        try:
            match = re.fullmatch(r"end lookup (\d+) feature 'rlig'", message_text)
            if match:
                lookup_index = int(match.group(1))
                if lookup_index not in lookup_names:
                    raise KeyError(
                        f"Unknown rlig lookup index {lookup_index} in HarfBuzz trace."
                    )
                name = lookup_names[lookup_index]
                glyphs = [
                    font.glyph_to_string(glyph.codepoint)
                    for glyph in buffer.glyph_infos
                ]
                snapshots.append((name, glyphs))
        except Exception as error:
            # HarfBuzz discards exceptions raised inside the message callback,
            # so keep the error and re-raise it once shaping returns.
            errors.append(error)
            return False
        return True

    buffer.set_message_func(message)
    uharfbuzz.shape(font, buffer, {"rlig": True, "mark": True})
    if errors:
        raise errors[0]
    final = [
        (
            font.glyph_to_string(glyph.codepoint),
            position.x_offset,
            position.y_offset,
            position.x_advance,
        )
        for glyph, position in zip(buffer.glyph_infos, buffer.glyph_positions)
    ]
    changes: list[tuple[str, list[str]]] = []
    previous: list[str] | None = None
    for name, glyphs in snapshots:
        if glyphs != previous:
            changes.append((name, glyphs))
            previous = glyphs
    return changes, final


STATE_LABELS = {
    "st_n": "normal",
    "st_i": "insert",
    "st_ic": "insert char",
    "st_ib": "insert line",
    "st_hl": "left, then normal",
    "st_x": "delete char",
    "st_xs": "deleted",
    "st_a": "append",
    "st_l": "right",
    "st_lok": "right",
    "st_ld": "right",
    "st_d": "d pending",
    "st_dd": "dd",
    "st_ddd": "dd",
    "st_del": "deleting",
    "st_del2": "line deleted",
    "st_last": "last line",
    "st_last2": "last line deleted",
    "st_z": "line start",
}


def escape(text: str) -> str:
    return html.escape(text, quote=True)


def show_character(hexadecimal_codepoint: str) -> str:
    character = chr(int(hexadecimal_codepoint, 16))
    return "␣" if character == " " else character


def chip_parts(name: str) -> tuple[str, str]:
    """Return (kind, readable label) for a glyph name."""
    if match := re.fullmatch(r"u([0-9a-f]{2})", name):
        return "raw", show_character(match.group(1))
    if match := re.fullmatch(r"k([0-9a-f]{2})", name):
        return "key", show_character(match.group(1))
    if match := re.fullmatch(r"c([0-9a-f]{2})", name):
        return "cell", show_character(match.group(1))
    if match := re.fullmatch(r"m([0-9a-f]{2})", name):
        return "marked", show_character(match.group(1))
    if match := re.fullmatch(r"d([0-9a-f]{2})", name):
        return "marked", show_character(match.group(1))
    if name in ("nl", "dnl"):
        return "nl", "↵"
    if name == "deadkey":
        return "dead", "×"
    if name in ("bit0", "bit1"):
        return "bit", name[-1]
    if match := re.fullmatch(r"col(\d+)", name):
        return "col", match.group(1)
    if match := re.fullmatch(r"cnt(\d+)", name):
        return "count", match.group(1)
    if match := re.fullmatch(r"rem(\d+)", name):
        return "remain", match.group(1)
    if name in STATE_LABELS:
        return "state", STATE_LABELS[name]
    if match := re.fullmatch(r"(j|k)(2?)st(\d+)", name):
        letter, phase, column = match.groups()
        if phase:
            return "state", f"{letter}: {column} to go"
        return "state", f"{letter}: col {column}"
    if match := re.fullmatch(r"vs([0-9a-f]{2})_\d+", name):
        return "view", show_character(match.group(1))
    if match := re.fullmatch(r"vm([0-9a-f]{2})_(\d+)", name):
        return "view", show_character(match.group(1))
    if match := re.fullmatch(r"vc([0-9a-f]{2})_(\d+)", name):
        return "viewcursor", show_character(match.group(1))
    if re.fullmatch(r"vb\d+", name):
        return "viewcursor", " "
    if match := re.fullmatch(r"base(\d+)", name):
        return "base", f"row {match.group(1)}"
    if name == "walker":
        return "render", "walker"
    if match := re.fullmatch(r"scanner(\d+)", name):
        return "render", f"scan row {match.group(1)}"
    if match := re.fullmatch(r"cp_([ni])_(\d+)", name):
        mode = "normal" if match.group(1) == "n" else "insert"
        return "render", f"cursor {mode} c{match.group(2)}"
    if match := re.fullmatch(r"CS([ni])_(\d+)", name):
        mode = "normal" if match.group(1) == "n" else "insert"
        return "render", f"cursor {mode} c{match.group(2)}"
    if match := re.fullmatch(r"rc_(\d+)_([ni])_(\d+)", name):
        mode = "normal" if match.group(2) == "n" else "insert"
        return "render", f"cursor r{match.group(1)} c{match.group(3)}"
    if match := re.fullmatch(r"ovl(\d+)", name):
        return "render", f"overlay c{match.group(1)}"
    return "other", name


def chip(name: str, changed: bool = False) -> str:
    kind, label = chip_parts(name)
    classes = f"g g-{kind}" + (" changed" if changed else "")
    return (
        f'<span class="{classes}" title="{escape(name)}">'
        f'<b>{escape(label)}</b><i>{escape(name)}</i></span>'
    )


def tape(glyphs: list[str], previous: list[str] | None = None) -> str:
    changed = set()
    if previous is not None:
        matcher = difflib.SequenceMatcher(a=previous, b=glyphs, autojunk=False)
        for tag, _, _, start, end in matcher.get_opcodes():
            if tag != "equal":
                changed.update(range(start, end))
    chips = "".join(
        chip(glyph, index in changed) for index, glyph in enumerate(glyphs)
    )
    return f'<div class="tape">{chips}</div>'


PREFIXES = sorted(
    [
        "tok", "dec", "pending", "insclass", "insgate", "normclass", "inscell",
        "inspipe", "delkey", "deldead", "incins", "ibstate", "xdel", "xdec",
        "xres", "xclean", "lgate", "clean1", "rmove1", "cntm1", "catch1",
        "postclean1", "jnl", "delnl", "cntdcells", "cntdnl", "deldcells",
        "dellast", "cross1", "crosscnt", "cross2", "resetcol", "jkconv",
        "deldnl", "ddclean", "cntib", "cntnlleft", "colnlreset", "rmove2",
        "cntm2", "catch2", "j2clean",
    ],
    key=len,
    reverse=True,
)

DESCRIPTIONS = {
    "init_key_rest": "Turn every typed character after the first into a key glyph.",
    "init_first": "Turn the first character into the remaining-key counter, the column counter (0), the live count (0), the normal-mode state and a key.",
    "count_rem": "Move the remaining-raw-key counter past the queued keys, counting down once per key.",
    "tok": "Split the next key into 7 bit glyphs.",
    "mv": "Move the group of bits one cell to the left.",
    "dec": "Join the bits back into the key, now next to the state.",
    "normclass": "Read the key in normal mode and change the state.",
    "insclass": "Read the key in insert mode and change the state.",
    "insgate": "At document capacity, cancel insert mode so the key is ignored.",
    "incins": "Increment the live document glyph count after inserting a cell.",
    "delkey": "Mark the used key as dead.",
    "deldead": "Delete the dead key.",
    "inscell": "Turn the key into a text cell.",
    "rmove1": "Move the state right over one cell, and mark that cell.",
    "rmove2": "Move the state right over one cell, and count down.",
    "catch1": "Move the column counter over the marked cell, and add 1.",
    "catch2": "Move the column counter over the marked cell, and add 1.",
    "left1": "Move one cell from the left of the cursor to the right, and subtract 1 from the column.",
    "left2": "Move one cell from the left of the cursor to the right.",
    "xdel": "Delete the cell under the cursor.",
    "xdec": "Decrement the live document glyph count after deleting a cell.",
    "xres": "Return to normal mode.",
    "cntm1": "Move the live document count past a marked cell.",
    "cntm2": "Move the live document count past a marked cell.",
    "cntdcells": "Decrement the live document count for each deleted cell.",
    "cntdnl": "Decrement the live document count for a deleted line break.",
    "cntib": "Increment the live document count after inserting a line break.",
    "cntnlleft": "Move the live document count past a line break.",
    "crosscnt": "Move a line break across the live document count.",
    "cross1": "At a line break, set the column to the largest value. The true value is not known yet.",
    "cross2": "Move the state over the line break onto the previous line.",
    "resetcol": "At the start of the line, set the column counter to 0.",
    "jkconv": "Start the second phase of the move: walk right to the target column.",
    "j2clean": "Return to normal mode.",
    "colnlreset": "After a new line break, set the column to 0.",
    "ibstate": "Insert a line break.",
    "inspipe": "Turn the | key into a line break.",
    "postclean1": "Change the temporary state back to normal or insert mode.",
    "clean1": "Change the temporary state back to normal mode.",
    "final": "Clean up the states that remain.",
    "render_split": "Join the column counter and the state into one cursor glyph.",
    "render_split_exp": "Split it into a walker and a cursor placeholder.",
    "render_walk": "Move the walker one glyph to the left.",
    "render_init": "Replace the walker with the row 0 base and a scanner.",
    "render_rowmove": "Move the scanner right over the cells. At the cursor placeholder, record the row.",
    "render_rowconv": "At a line break, start the next row: add its base and change to the next scanner.",
    "render_delscanner": "Delete the scanner.",
    "render_cur": "Write the status line and a cursor overlay.",
    "render_ovl_char": "Join the overlay with the character under it, to make an inverted character.",
    "render_ovl_blank": "Change an overlay with no character into a solid block.",
    "render_coltag": "Give each remaining cell its column number.",
    "render_rem": "Turn the remaining-raw-key counter into status digits.",
}


def step_of(name: str) -> int | None:
    if match := re.fullmatch(r"(left[12])_(\d+)_\d+", name):
        return int(match.group(2))
    if match := re.fullmatch(r"mv(\d+)_\d+", name):
        return int(match.group(1))
    for prefix in PREFIXES:
        if name.startswith(prefix) and name[len(prefix):].isdigit():
            return int(name[len(prefix):])
    return None


def description_of(name: str) -> str:
    if name in DESCRIPTIONS:
        return DESCRIPTIONS[name]
    if name.startswith("final"):
        return DESCRIPTIONS["final"]
    if match := re.fullmatch(r"(left[12])_\d+_\d+", name):
        return DESCRIPTIONS[match.group(1)]
    if re.fullmatch(r"mv\d+_\d+", name):
        return DESCRIPTIONS["mv"]
    for prefix in sorted(DESCRIPTIONS, key=len, reverse=True):
        rest = name[len(prefix):]
        if name.startswith(prefix) and (rest.isdigit() or re.fullmatch(r"\d+[ab]?", rest)):
            return DESCRIPTIONS[prefix]
    return ""


def frames_table(
    changes: list[tuple[str, list[str]]],
    names: list[str] | None = None,
    predicate: Callable[[str], bool] | None = None,
) -> str:
    rows = []
    previous = None
    for name, glyphs in changes:
        selected = (names is None or name in names) and (predicate is None or predicate(name))
        if selected:
            rows.append(
                '<div class="frame">'
                f'<div class="frame-head"><code>{escape(name)}</code>'
                f'<span>{escape(description_of(name))}</span></div>'
                f"{tape(glyphs, previous)}</div>"
            )
        previous = glyphs
    return '<div class="frames">' + "".join(rows) + "</div>"


def key_frames(changes: list[tuple[str, list[str]]], history: str) -> str:
    """One frame per key: the list after the last lookup that changed it in that step."""
    last_by_step: dict[int, list[str]] = {}
    setup = None
    for name, glyphs in changes:
        if name in ("init_first", "count_rem"):
            setup = glyphs
        step = step_of(name)
        if step is not None:
            last_by_step[step] = glyphs
    explanations = {
        "i": "Enter insert mode. The key is used, so the font deletes it.",
        "a": "Insert mode: the key becomes a cell, and the cursor moves right. The column is now 1.",
        "b": "Another cell. The column is now 2.",
        "\\": "Leave insert mode, and move left onto the last character. The column is now 1, and the cursor is on b.",
        "h": "Move left. The column is now 0, and the cursor is on a.",
        "x": "Delete the character under the cursor. The cursor stays at column 0, now on b.",
    }
    rows = [
        '<div class="frame"><div class="frame-head"><span class="keycap">start</span>'
        "<span>The first character becomes the column counter, the live count, the normal-mode state and a key. The other characters become keys, and the remaining-key counter walks past them.</span></div>"
        f"{tape(setup)}</div>"
    ]
    previous = setup
    for index, character in enumerate(history, start=1):
        glyphs = last_by_step[index]
        rows.append(
            '<div class="frame">'
            f'<div class="frame-head"><span class="keycap">{escape(character)}</span>'
            f"<span>{escape(explanations[character])}</span></div>"
            f"{tape(glyphs, previous)}</div>"
        )
        previous = glyphs
    return '<div class="frames">' + "".join(rows) + "</div>"


def lookups_chart(feature_text: str) -> tuple[str, int, int]:
    step_counts: dict[int, int] = {}
    bit_counts: dict[int, int] = {}
    left_counts: dict[int, int] = {}
    names = rlig_feature_names(feature_text)
    max_key = build_font.DEFAULT_HISTORY_KEYS
    for name in names:
        step = step_of(name)
        if step is None or not 1 <= step <= max_key:
            continue
        step_counts[step] = step_counts.get(step, 0) + 1
        if name.startswith("mv"):
            bit_counts[step] = bit_counts.get(step, 0) + 1
        elif name.startswith(("left1", "left2")):
            left_counts[step] = left_counts.get(step, 0) + 1
    steps = list(range(1, max_key + 1))
    fixed = step_counts[1]
    bit_moves = [bit_counts.get(step, 0) for step in steps]
    left_moves = [left_counts.get(step, 0) for step in steps]
    totals = [step_counts[step] for step in steps]
    width, height = 900, 260
    left, bottom, top_margin = 44, 30, 14
    plot_height = height - bottom - top_margin
    bar_width = (width - left - 10) / max_key
    maximum = max(20, ((max(totals) + 34) // 35) * 35)
    ticks = [maximum * index // 4 for index in range(5)]
    parts = []
    for tick in ticks:
        vertical = top_margin + plot_height * (1 - tick / maximum)
        parts.append(f'<line x1="{left}" x2="{width - 6}" y1="{vertical:.1f}" y2="{vertical:.1f}" class="gridline"/>')
        parts.append(f'<text x="{left - 6}" y="{vertical + 4:.1f}" class="axis" text-anchor="end">{tick}</text>')
    for step in steps:
        horizontal = left + (step - 1) * bar_width + 1
        base = top_margin + plot_height
        for value, class_name in (
            (fixed, "bar-fixed"),
            (bit_moves[step - 1], "bar-bits"),
            (left_moves[step - 1], "bar-left"),
        ):
            bar_height = plot_height * value / maximum
            base -= bar_height
            parts.append(
                f'<rect x="{horizontal:.1f}" y="{base:.1f}" width="{bar_width - 2:.1f}" height="{bar_height:.1f}" class="{class_name}">'
                f"<title>Key {step}: {fixed} fixed, {bit_moves[step - 1]} bit moves, {left_moves[step - 1]} left moves</title></rect>"
            )
    x_ticks = sorted({1, max_key // 4, max_key // 2, 3 * max_key // 4, max_key})
    for step in x_ticks:
        horizontal = left + (step - 1) * bar_width + bar_width / 2 - 2
        parts.append(
            f'<text x="{horizontal:.1f}" y="{height - 10}" class="axis" text-anchor="middle">{step}</text>'
        )
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" '
        f'aria-label="Lookups in each key step, from {totals[0]} for key 1 to {totals[-1]} for key {max_key}">'
        + "".join(parts)
        + "</svg>"
    ), fixed, max(totals)

def line_chart(
    points: list[tuple[float, float]],
    maximum_vertical: float,
    vertical_ticks: list[float],
    format_vertical_tick: Callable[[float], str],
    label: str,
    limit: float | None = None,
    limit_label: str = "",
) -> str:
    width, height = 340, 200
    left, bottom, top_margin, right = 52, 28, 14, 12
    plot_width = width - left - right
    plot_height = height - bottom - top_margin

    horizontal_max = build_font.DEFAULT_HISTORY_KEYS

    def to_coordinates(
        horizontal_value: float, vertical_value: float
    ) -> tuple[float, float]:
        return (
            left + plot_width * (horizontal_value - 4) / (horizontal_max - 4),
            top_margin + plot_height * (1 - vertical_value / maximum_vertical),
        )

    parts = []
    for tick in vertical_ticks:
        _, vertical_pixel = to_coordinates(4, tick)
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{vertical_pixel:.1f}" y2="{vertical_pixel:.1f}" class="gridline"/>')
        parts.append(f'<text x="{left - 6}" y="{vertical_pixel + 4:.1f}" class="axis" text-anchor="end">{format_vertical_tick(tick)}</text>')
    for tick in (4, horizontal_max // 4, horizontal_max // 2, 3 * horizontal_max // 4, horizontal_max):
        horizontal_pixel, _ = to_coordinates(tick, 0)
        parts.append(f'<text x="{horizontal_pixel:.1f}" y="{height - 8}" class="axis" text-anchor="middle">{tick}</text>')
    if limit is not None:
        _, vertical_pixel = to_coordinates(4, limit)
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{vertical_pixel:.1f}" y2="{vertical_pixel:.1f}" class="limit"/>')
        parts.append(f'<text x="{width - right}" y="{vertical_pixel - 5:.1f}" class="axis limit-text" text-anchor="end">{escape(limit_label)}</text>')
    path_parts = []
    for index, (horizontal_value, vertical_value) in enumerate(points):
        horizontal_pixel, vertical_pixel = to_coordinates(
            horizontal_value, vertical_value
        )
        command = "M" if index == 0 else "L"
        path_parts.append(f"{command}{horizontal_pixel:.1f},{vertical_pixel:.1f}")
    path = " ".join(path_parts)
    parts.append(f'<path d="{path}" class="line"/>')
    for horizontal_value, vertical_value in points:
        horizontal_pixel, vertical_pixel = to_coordinates(
            horizontal_value, vertical_value
        )
        highlight = " dot-current" if horizontal_value == build_font.DEFAULT_HISTORY_KEYS else ""
        parts.append(f'<circle cx="{horizontal_pixel:.1f}" cy="{vertical_pixel:.1f}" r="3.5" class="dot{highlight}"><title>N = {horizontal_value}: {format_vertical_tick(vertical_value)}</title></circle>')
    return f'<svg viewBox="0 0 {width} {height}" class="chart small" role="img" aria-label="{escape(label)}">' + "".join(parts) + "</svg>"


def grid_figure(final: list[tuple[str, int, int, int]]) -> str:
    """Draw the final glyph positions from HarfBuzz for the k example."""
    unit = 0.07  # pixels per font unit
    cell_width = 500 * unit
    row_height = 900 * unit
    top_padding = 10
    origin_left = 70
    origin_top = top_padding + 690 * unit
    status_top = origin_top + 3 * row_height  # Draw the status row closer, with a break.
    parts = []
    columns = build_font.REMAINING_POSITION + len(str(build_font.DEFAULT_HISTORY_KEYS))
    for row in range(2):
        row_top = origin_top + row * row_height
        for column in range(4):
            column_left = origin_left + column * cell_width
            parts.append(f'<rect x="{column_left:.1f}" y="{row_top - 690 * unit:.1f}" width="{cell_width:.1f}" height="{row_height:.1f}" class="cellbox"/>')
    for column in range(columns):
        column_left = origin_left + column * cell_width
        parts.append(f'<rect x="{column_left:.1f}" y="{status_top - 690 * unit:.1f}" width="{cell_width:.1f}" height="{row_height:.1f}" class="cellbox"/>')
    parts.append(
        f'<text x="{origin_left + 4 * cell_width + 14:.1f}" y="{origin_top + 1.9 * row_height:.1f}" class="note">rows 2 to 31 are empty</text>'
    )
    parts.append(
        f'<line x1="{origin_left - 6}" x2="{origin_left + columns * cell_width + 6:.1f}" y1="{origin_top + 1.75 * row_height:.1f}" y2="{origin_top + 1.75 * row_height:.1f}" class="break"/>'
    )
    for name, horizontal_offset, vertical_offset, _ in final:
        kind, label = chip_parts(name)
        if kind == "base":
            row = int(name[4:])
            vertical = origin_top + row * row_height
            parts.append(f'<circle cx="{origin_left}" cy="{vertical:.1f}" r="4" class="anchor"/>')
            parts.append(f'<text x="{origin_left - 10}" y="{vertical + 4:.1f}" class="axis" text-anchor="end">{escape(name)}</text>')
            continue
        row = round(-vertical_offset / 900)
        vertical = status_top if row == 32 else origin_top + row * row_height
        horizontal = origin_left + horizontal_offset * unit
        if kind == "viewcursor":
            parts.append(f'<rect x="{horizontal:.1f}" y="{vertical - 690 * unit:.1f}" width="{cell_width:.1f}" height="{row_height:.1f}" class="cursorbox"/>')
            parts.append(f'<text x="{horizontal + cell_width / 2:.1f}" y="{vertical:.1f}" class="glyph inverted" text-anchor="middle">{escape(label)}</text>')
        else:
            parts.append(f'<text x="{horizontal + cell_width / 2:.1f}" y="{vertical:.1f}" class="glyph" text-anchor="middle">{escape(label)}</text>')
    parts.append(f'<circle cx="{origin_left}" cy="{status_top:.1f}" r="4" class="anchor anchor-hollow"/>')
    parts.append(f'<text x="{origin_left - 10}" y="{status_top + 4:.1f}" class="axis" text-anchor="end">row 32</text>')
    # Offset arrows for two glyphs, to show the anchor arithmetic.
    second_row_baseline = origin_top + row_height
    parts.append(f'<line x1="{origin_left}" y1="{second_row_baseline + 14:.1f}" x2="{origin_left + cell_width:.1f}" y2="{second_row_baseline + 14:.1f}" class="dim"/>')
    parts.append(f'<text x="{origin_left + cell_width / 2:.1f}" y="{second_row_baseline + 27:.1f}" class="axis" text-anchor="middle">500</text>')
    dimension_left = origin_left + 4 * cell_width + 14
    parts.append(f'<line x1="{dimension_left:.1f}" y1="{origin_top:.1f}" x2="{dimension_left:.1f}" y2="{second_row_baseline:.1f}" class="dim"/>')
    parts.append(f'<text x="{dimension_left + 6:.1f}" y="{origin_top + row_height / 2 + 4:.1f}" class="axis">900</text>')
    width = origin_left + columns * cell_width + 20
    height = status_top + 40
    return f'<svg viewBox="0 0 {width:.0f} {height:.0f}" class="chart grid" role="img" aria-label="Final glyph positions on the grid">' + "".join(parts) + "</svg>"


def legend() -> str:
    items = [
        ("key", "k78", "Key not processed yet"),
        ("bit", "bit1", "Bit of a key in transit"),
        ("state", "st_n", "State: mode and cursor position"),
        ("col", "col1", "Cursor column counter"),
        ("count", "cnt2", "Live document glyph count"),
        ("remain", "rem122", "Remaining raw keystrokes"),
        ("cell", "c61", "Text cell"),
        ("nl", "nl", "Line break in the text"),
        ("marked", "m61", "Cell marked by a move"),
        ("dead", "deadkey", "Used key, about to be deleted"),
        ("render", "walker", "Temporary glyph for drawing"),
        ("base", "base0", "Row base (GPOS anchor point)"),
        ("view", "vm61_0", "Final visible glyph"),
    ]
    rows = "".join(f'<li>{chip(name)}<span>{escape(text)}</span></li>' for _, name, text in items)
    return f'<ul class="legend">{rows}</ul>'


def screen(history: str, extra_class: str = "") -> str:
    return f'<div class="screen-wrap {extra_class}"><div class="screen" aria-label="{escape(history)} rendered by Vim.ttf">{escape(history)}</div></div>'


def main() -> None:
    feature_text = build_features_for_committed_font()
    lookup_names = rlig_lookup_names(feature_text)
    font = uharfbuzz.Font(
        uharfbuzz.Face(uharfbuzz.Blob.from_file_path(str(FONT_PATH)))
    )
    delete_changes, _ = trace_history("iab\\hx", font, lookup_names)
    move_changes, move_final = trace_history("iab|cd\\k", font, lookup_names)

    bit_frames = frames_table(delete_changes, names=["tok6", "mv6_0", "mv6_1", "dec6", "normclass6", "delkey6", "deldead6", "xdel6", "xdec6", "xres6"])
    move_frames = frames_table(
        move_changes,
        names=["dec8", "normclass8", "left1_8_0", "cross18", "crosscnt8", "cross28", "left2_8_0", "left2_8_1", "resetcol8", "jkconv8", "rmove28", "cntm28", "catch28", "j2clean8"],
    )
    render_frames = frames_table(move_changes, predicate=lambda name: name.startswith("render"))
    delete_all_frames = frames_table(delete_changes)
    delete_key_frames = key_frames(delete_changes, "iab\\hx")

    size_chart = line_chart([(key_limit, size / 1e6) for key_limit, size, *_ in SIZES], 2.8, [0, 0.7, 1.4, 2.1, 2.8], lambda value: f"{value:.1f} MB", "Font size against key limit")
    glyph_chart = line_chart([(key_limit, glyph_count) for key_limit, _, glyph_count, *_ in SIZES], 70000, [0, 20000, 40000, 60000], lambda value: f"{value / 1000:.0f}k", "Glyph count against key limit", limit=65535, limit_label="65,535 glyph limit")
    time_chart = line_chart([(key_limit, seconds) for key_limit, *_, seconds in SIZES], 120, [0, 30, 60, 90, 120], lambda value: f"{value:.0f} s", "Build time against key limit")

    font_table = TTFont(str(FONT_PATH))
    glyph_count = len(font_table.getGlyphOrder())
    gsub_table = font_table["GSUB"].table
    rlig_feature = next(
        feature_record.Feature
        for feature_record in gsub_table.FeatureList.FeatureRecord
        if feature_record.FeatureTag == "rlig"
    )
    rlig_lookup_count = len(rlig_feature.LookupListIndex)
    nested_lookup_count = min(rlig_feature.LookupListIndex)
    subtable_count = sum(len(lookup.SubTable) for lookup in gsub_table.LookupList.Lookup)
    lookups_svg, stage_fixed, stage_max = lookups_chart(feature_text)

    template = (EXPLAINER_DIRECTORY / "template.html").read_text()
    page = (
        template.replace("{{LEGEND}}", legend())
        .replace("{{LAYOUT_TAPE}}", "".join(chip(glyph) for glyph in next(glyphs for name, glyphs in delete_changes if name == "left1_4_0")))
        .replace("{{KEY_FRAMES}}", delete_key_frames)
        .replace("{{BIT_FRAMES}}", bit_frames)
        .replace("{{K_FRAMES}}", move_frames)
        .replace("{{RENDER_FRAMES}}", render_frames)
        .replace("{{ALL_FRAMES}}", delete_all_frames)
        .replace("{{LOOKUPS_CHART}}", lookups_svg)
        .replace("{{SIZE_CHART}}", size_chart)
        .replace("{{GLYPH_CHART}}", glyph_chart)
        .replace("{{TIME_CHART}}", time_chart)
        .replace("{{GRID}}", grid_figure(move_final))
        .replace("{{SCREEN_X}}", screen("iab\\hx", "mini"))
        .replace("{{SCREEN_K}}", screen("iab|cd\\k", "mini"))
        .replace("{{CHANGE_COUNT_X}}", str(len(delete_changes)))
        .replace("{{MAX_KEYS}}", str(build_font.DEFAULT_HISTORY_KEYS))
        .replace("{{LIVE_CAPACITY}}", str(build_font.DOC_CAPACITY))
        .replace("{{GLYPH_COUNT}}", f"{glyph_count:,}")
        .replace("{{RLIG_LOOKUPS}}", f"{rlig_lookup_count:,}")
        .replace("{{NESTED_LOOKUPS}}", f"{nested_lookup_count:,}")
        .replace("{{SUBTABLES}}", f"{subtable_count:,}")
        .replace("{{STAGE_FIXED}}", str(stage_fixed))
        .replace("{{STAGE_MAX}}", str(stage_max))
        .replace("{{LAYOUT_REMAINING}}", str(build_font.DEFAULT_HISTORY_KEYS - 6))
        .replace("{{CHIP_STATE}}", chip("st_n"))
        .replace("{{CHIP_COL}}", chip("col1"))
        .replace("{{CHIP_CNT}}", chip("cnt2"))
        .replace("{{CHIP_REM}}", chip("rem122"))
        .replace("{{CHIP_CELL}}", chip("c61"))
        .replace("{{CHIP_KEY}}", chip("k78"))
        .replace("{{CHIP_BASE}}", chip("base0"))
        .replace("{{CHIP_VIEW}}", chip("vm61_0"))
    )
    assert "{{" not in page, re.findall(r"\{\{\w+\}\}", page)
    header = (
        "<!-- Generated by explainer/build_page.py from explainer/template.html; "
        "do not edit by hand. -->\n"
    )
    (ROOT / "index.html").write_text(header + page)


if __name__ == "__main__":
    main()
