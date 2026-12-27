#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools==4.69.1", "uharfbuzz"]
# ///

import random
import sys
import tempfile
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

import build_font

ROOT = Path(__file__).resolve().parent
FONT_PATH = ROOT / "Vim.ttf"
PRINTABLE_CHARS = [chr(cp) for cp in range(0x20, 0x7F)]
HISTORY_KEYS = build_font.DEFAULT_HISTORY_KEYS
DOC_CAPACITY = build_font.DOC_CAPACITY
VIEW_BOUND = build_font.VIEW_BOUND
VIEW_COLS = VIEW_BOUND + 1
CELL = build_font.CELL_ADVANCE
LINE = build_font.LINE_HEIGHT
STATUS_Y = -VIEW_BOUND * LINE
REMAINING_POSITION = build_font.REMAINING_POSITION
REMAINING_WIDTH = len(str(HISTORY_KEYS))
STATUS_WIDTH = REMAINING_POSITION + REMAINING_WIDTH


def load_font(path: Path) -> hb.Font:
    return hb.Font(hb.Face(path.read_bytes()))


def model_state(history: str) -> tuple[list[str], int, int, str]:
    lines = [""]
    row = 0
    col = 0
    mode = "normal"
    pending_d = False
    for ch in history:
        line = lines[row]
        doc_length = sum(len(item) for item in lines) + len(lines) - 1
        if mode == "insert":
            pending_d = False
            if ch == "\\":
                mode = "normal"
                col = col - 1 if col > 0 else 0
            elif ch == "|":
                if doc_length < DOC_CAPACITY:
                    lines[row] = line[:col]
                    lines.insert(row + 1, line[col:])
                    row += 1
                    col = 0
            elif doc_length < DOC_CAPACITY:
                lines[row] = line[:col] + ch + line[col:]
                col += 1
            continue
        if pending_d:
            pending_d = False
            if ch == "d":
                if row < len(lines) - 1:
                    lines.pop(row)
                    col = 0
                elif row > 0:
                    lines.pop(row)
                    row -= 1
                    col = 0
                else:
                    lines = [""]
                    row = 0
                    col = 0
                continue
        if ch == "i":
            mode = "insert"
        elif ch == "a":
            mode = "insert"
            col = min(col + 1, len(line))
        elif ch == "h":
            if col > 0:
                col -= 1
        elif ch == "l":
            if col < len(line) - 1:
                col += 1
        elif ch == "x":
            if line:
                updated = line[:col] + line[col + 1 :]
                lines[row] = updated
                if col >= len(updated):
                    col = max(0, len(updated) - 1)
        elif ch == "0":
            col = 0
        elif ch == "$":
            col = max(0, len(line) - 1)
        elif ch == "j":
            if row < len(lines) - 1:
                row += 1
                col = min(col, max(0, len(lines[row]) - 1))
        elif ch == "k":
            if row > 0:
                row -= 1
                col = min(col, max(0, len(lines[row]) - 1))
        elif ch == "d":
            pending_d = True
    return lines, row, col, mode


def shape_view(font: hb.Font, history: str) -> dict:
    buf = hb.Buffer()
    buf.add_str(history)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    entries = []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        entries.append(
            (
                font.glyph_to_string(info.codepoint),
                pos.x_offset,
                pos.y_offset,
                pos.x_advance,
                pos.y_advance,
            )
        )
    return {
        "entries": entries,
        "bases": [],
        "text": {},
        "text_positions": {},
        "cursor": None,
        "status": {},
        "status_positions": {},
    }


def check_view(font: hb.Font, history: str) -> dict:
    view = shape_view(font, history)
    lines, row, col, mode = model_state(history)
    for name, x, y, xa, ya in view["entries"]:
        if name.startswith("base"):
            assert x == 0 and y == 0 and xa == 0 and ya == 0, (history, name, x, y, xa, ya)
            view["bases"].append(name)
        elif name.startswith(("vm", "vc")):
            cp = int(name[2:4], 16)
            mark_col = int(name.split("_")[1])
            mark_row = len(view["bases"]) - 1
            assert x == mark_col * CELL and y == -mark_row * LINE and xa == 0 and ya == 0, (
                history,
                name,
                x,
                y,
                mark_row,
                mark_col,
            )
            view["text"][(mark_row, mark_col)] = chr(cp)
            view["text_positions"][(mark_row, mark_col)] = (x, y)
            if name.startswith("vc"):
                assert view["cursor"] is None, (history, "multiple cursors")
                view["cursor"] = ("vc", mark_row, mark_col, chr(cp))
        elif name.startswith("vb"):
            mark_col = int(name[2:])
            mark_row = len(view["bases"]) - 1
            assert x == mark_col * CELL and y == -mark_row * LINE and xa == 0 and ya == 0, (
                history,
                name,
                x,
                y,
                mark_row,
                mark_col,
            )
            assert view["cursor"] is None, (history, "multiple cursors")
            view["cursor"] = ("vb", mark_row, mark_col, None)
        elif name.startswith("vs"):
            cp = int(name[2:4], 16)
            status_pos = int(name.rsplit("_", 1)[1])
            assert x == status_pos * CELL and y == STATUS_Y and xa == 0 and ya == 0, (
                history,
                name,
                x,
                y,
            )
            view["status"][status_pos] = chr(cp)
            view["status_positions"][status_pos] = (x, y)
        else:
            raise AssertionError((history, "unexpected output glyph", name))

    expected_bases = [f"base{r}" for r in range(len(lines))]
    assert view["bases"] == expected_bases, (history, "bases", view["bases"], expected_bases)
    expected_text = {
        (r, c): ch for r, line in enumerate(lines) for c, ch in enumerate(line)
    }
    assert view["text"] == expected_text, (history, "text", view["text"], expected_text)

    assert view["cursor"] is not None, (history, "missing cursor")
    kind, cursor_row, cursor_col, cursor_char = view["cursor"]
    assert (cursor_row, cursor_col) == (row, col), (
        history,
        "cursor position",
        view["cursor"],
        (row, col),
    )
    if col < len(lines[row]):
        assert kind == "vc" and cursor_char == lines[row][col], (
            history,
            "cursor should cover character",
            view["cursor"],
        )
    else:
        assert kind == "vb", (history, "cursor should be blank cell", view["cursor"])

    remaining = HISTORY_KEYS - len(history)
    expected_status = (
        ("INSERT" if mode == "insert" else "NORMAL")
        + f" {row + 1:02d}:{col + 1:02d} {remaining}"
    ).ljust(STATUS_WIDTH)
    actual_status = "".join(view["status"].get(pos, " ") for pos in range(STATUS_WIDTH))
    assert actual_status == expected_status, (
        history,
        "status",
        repr(actual_status),
        repr(expected_status),
    )
    return view


def test_single_line_examples(font: hb.Font) -> None:
    cases = {
        "iabc\\hx": "ac",
        "iabc\\h": "abc",
        "iabc": "abc",
        "iabc\\": "abc",
        "iabc\\hhx": "bc",
        "iabc\\hhhiX\\": "Xabc",
        "iabc\\hhliX\\": "aXbc",
        "iabc\\lliX\\": "abXc",
        "iabc\\x": "ab",
        "iabc\\xiX\\": "aXb",
        "iabc\\hhx\\liY\\hhx": "Yc",
        "x": "",
        "h": "",
        "l": "",
        "i": "",
        "\\": "",
        "ih": "h",
        "i\\": "",
        "i\\\\": "",
        "i0\\0x": "",
        "iabc\\hhh": "abc",
        "iabc\\llll": "abc",
        "iabc\\aX\\": "abcX",
        "iabc\\hhaX\\": "aXbc",
        "iabc\\0aX\\": "aXbc",
        "i\\aX\\": "X",
        "iabc\\ha\\": "abc",
    }
    for history, expected_text in cases.items():
        view = check_view(font, history)
        actual_text = "\n".join(
            "".join(view["text"].get((r, c), "") for c in range(VIEW_COLS))
            for r in range(len(view["bases"]))
        )
        assert actual_text == expected_text, f"{history!r}: got {actual_text!r}"


def test_multiline_examples(font: hb.Font) -> None:
    cases = {
        "iabc|def\\kiX\\": "abXc\ndef",
        "iabcdef|xy\\kiZ\\": "aZbcdef\nxy",
        "iabc|def\\0iX\\": "abc\nXdef",
        "iabc|def\\$iY\\": "abc\ndeYf",
        "iabc|def\\dd": "abc",
        "iabc|def\\kdd": "def",
        "iabc|def|ghi\\kkdd": "def\nghi",
        "iabcd\\hhi|X\\": "a\nXbcd",
        "iab|cd\\hhx": "ab\nd",
        "iab|cd\\kdd": "cd",
        "i|abc\\dd": "",
        "iabc|\\dd": "abc",
        "i|\\kdd": "",
        "dd": "",
        "iabc|def\\dix\\": "abc\ndexf",
        "iabc|def\\diX\\": "abc\ndeXf",
        "iabc|def\\d\\iX\\": "abc\ndeXf",
        "iabc|def\\aX\\": "abc\ndefX",
        "iabc|def\\k$aX\\": "abcX\ndef",
        "iabc|def\\khaX\\": "abXc\ndef",
        "iabc|def\\k0aX\\": "aXbc\ndef",
        "iabc||def\\kaX\\": "abc\nX\ndef",
        "iabc\\a|X\\": "abc\nX",
        "iabc|def\\a|X\\": "abc\ndef\nX",
    }
    for history, expected_text in cases.items():
        view = check_view(font, history)
        actual_text = "\n".join(
            "".join(view["text"].get((r, c), "") for c in range(VIEW_COLS))
            for r in range(len(view["bases"]))
        )
        assert actual_text == expected_text, f"{history!r}: got {actual_text!r}"


def test_every_printable_character(font: hb.Font) -> None:
    for ch in PRINTABLE_CHARS:
        if ch in ("\\", "|"):
            continue
        history = "i" + ch + "\\"
        view = check_view(font, history)
        assert view["text"] == {(0, 0): ch}, (ch, view["text"])
    assert check_view(font, "i|")["text"] == {}
    assert check_view(font, "i|\\")["text"] == {}
    assert check_view(font, "|")["text"] == {}


def test_seeded_fuzz(font: hb.Font) -> None:
    rng = random.Random(20261227)
    for case_index in range(250):
        length = HISTORY_KEYS if case_index % 3 == 0 else rng.randint(1, HISTORY_KEYS)
        history = "".join(rng.choice(PRINTABLE_CHARS) for _ in range(length))
        check_view(font, history)


def test_seeded_command_fuzz(font: hb.Font) -> None:
    rng = random.Random(9173)
    for _ in range(400):
        chars: list[str] = []
        while len(chars) < HISTORY_KEYS:
            roll = rng.random()
            if roll < 0.35:
                chars.append(rng.choice("abcXYZ09 ."))
            elif roll < 0.55:
                chars.append("|")
            elif roll < 0.7:
                chars.append("\\")
            elif roll < 0.8:
                chars.append("i")
            elif roll < 0.93:
                chars.append(rng.choice("ahjklx0$"))
            else:
                chars.append("d")
        check_view(font, "".join(chars[:HISTORY_KEYS]))


def test_boundaries(font: hb.Font) -> None:
    many_rows = "i" + "|" * (HISTORY_KEYS - 1)
    view = check_view(font, many_rows)
    assert len(view["bases"]) == DOC_CAPACITY + 1
    assert view["cursor"] == ("vb", DOC_CAPACITY, 0, None)
    expected_status = f"INSERT {DOC_CAPACITY + 1:02d}:01 0".ljust(STATUS_WIDTH)
    actual_status = "".join(view["status"].get(pos, " ") for pos in range(STATUS_WIDTH))
    assert actual_status == expected_status, (actual_status, expected_status)

    full_line = "i" + "a" * (HISTORY_KEYS - 1)
    view = check_view(font, full_line)
    assert view["cursor"] == ("vb", 0, DOC_CAPACITY, None)
    assert view["text"] == {(0, c): "a" for c in range(DOC_CAPACITY)}
    expected_status = f"INSERT 01:{DOC_CAPACITY + 1:02d} 0".ljust(STATUS_WIDTH)
    actual_status = "".join(view["status"].get(pos, " ") for pos in range(STATUS_WIDTH))
    assert actual_status == expected_status, (actual_status, expected_status)


def test_document_capacity(font: hb.Font) -> None:
    over = "i" + "a" * (DOC_CAPACITY + 1)
    view = check_view(font, over)
    assert view["text"] == {(0, c): "a" for c in range(DOC_CAPACITY)}
    assert view["cursor"] == ("vb", 0, DOC_CAPACITY, None)

    newline_over = "i" + "a" * DOC_CAPACITY + "|b"
    view = check_view(font, newline_over)
    assert view["text"] == {(0, c): "a" for c in range(DOC_CAPACITY)}
    assert view["cursor"] == ("vb", 0, DOC_CAPACITY, None)

    reuse = "i" + "a" * DOC_CAPACITY + "\\x0iB\\"
    view = check_view(font, reuse)
    assert view["text"] == {(0, 0): "B", **{(0, c + 1): "a" for c in range(DOC_CAPACITY - 1)}}

    delete_line = "i" + "a" * 10 + "|" + "b" * 20 + "\\kddiC\\"
    view = check_view(font, delete_line)
    assert view["text"] == {(0, 0): "C", **{(0, c + 1): "b" for c in range(20)}}

    ignored_at_start = "i" + "a" * DOC_CAPACITY + "\\0iB\\"
    view = check_view(font, ignored_at_start)
    assert view["text"] == {(0, c): "a" for c in range(DOC_CAPACITY)}


def test_128_key_history(font: hb.Font) -> None:
    motion = "hjllllllkkj"
    history = ("i" + "a" * 30 + "|" + "b" + "\\" + motion * 10)[: HISTORY_KEYS - 1] + "j"
    assert len(history) == HISTORY_KEYS
    check_view(font, history)
    multiline_motion = (
        "i" + "a" * 10 + "|" + "b" * 10 + "|" + "c" * 8 + "\\" + motion * 10
    )[: HISTORY_KEYS - 1] + "j"
    assert len(multiline_motion) == HISTORY_KEYS
    check_view(font, multiline_motion)
    at_capacity = ("i" + "z" * 31 + "|" + "q" * 10 + "\\" + motion * 8 + "x")[:HISTORY_KEYS - 1] + "k"
    assert len(at_capacity) == HISTORY_KEYS
    check_view(font, at_capacity)


def test_remaining_counter(font: hb.Font) -> None:
    seed = "i" + "abc|def" * 20
    for length in (1, 2, 10, 32, 64, 126, 127, 128):
        history = seed[:length]
        view = check_view(font, history)
        suffix = "".join(
            view["status"].get(pos, " ")
            for pos in range(REMAINING_POSITION, STATUS_WIDTH)
        ).rstrip()
        assert suffix == str(HISTORY_KEYS - length), (length, suffix)
    full = seed[:HISTORY_KEYS]
    for removed in (1, 2, 3):
        view = check_view(font, full[:-removed])
        suffix = "".join(
            view["status"].get(pos, " ")
            for pos in range(REMAINING_POSITION, STATUS_WIDTH)
        ).rstrip()
        assert suffix == str(removed), (removed, suffix)


def test_max_distance_transport(font: hb.Font) -> None:
    line_history = "i" + "a" * 31 + "\\0x"
    view = check_view(font, line_history)
    assert view["text"] == {(0, c): "a" for c in range(30)}

    newline_history = "i" + "|" * 31 + "\\" + "k" * 31 + "dd" + "iZ"
    view = check_view(font, newline_history)
    assert view["text"] == {(0, 0): "Z"}
    assert len(view["bases"]) == 31
    assert view["cursor"] == ("vb", 0, 1, None)


def test_font_limits() -> None:
    font = TTFont(FONT_PATH)
    glyph_count = len(font.getGlyphOrder())
    assert glyph_count < 65535, glyph_count
    gsub = font["GSUB"].table
    subtable_count = sum(len(lookup.SubTable) for lookup in gsub.LookupList.Lookup)
    assert subtable_count < 16384, subtable_count


def test_build_bounds() -> None:
    assert build_font.MAX_HISTORY_KEYS == 128
    assert build_font.history_key_count("1") == 1
    assert build_font.history_key_count("128") == 128
    for invalid in ("0", "129"):
        try:
            build_font.history_key_count(invalid)
        except build_font.argparse.ArgumentTypeError:
            pass
        else:
            raise AssertionError(f"history_key_count accepted {invalid}")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "rejected.ttf"
        for invalid in (0, 129):
            try:
                build_font.build(invalid, out)
            except ValueError:
                pass
            else:
                raise AssertionError(f"build accepted history_keys={invalid}")
            assert not out.exists(), invalid


def test_outlines() -> None:
    font = TTFont(FONT_PATH)
    glyf = font["glyf"]
    assert glyf["vm61_0"].numberOfContours > 0
    assert glyf["vm20_0"].numberOfContours == 0
    assert glyf["vb0"].numberOfContours == 1
    assert glyf["vc61_0"].numberOfContours == glyf["vm61_0"].numberOfContours + 1
    coords, ends, _ = glyf["vc61_0"].getCoordinates(glyf)
    start = 0
    areas = []
    for end in ends:
        points = coords[start : end + 1]
        areas.append(
            sum(
                points[i][0] * points[(i + 1) % len(points)][1]
                - points[(i + 1) % len(points)][0] * points[i][1]
                for i in range(len(points))
            )
            / 2
        )
        start = end + 1
    assert any(area < 0 for area in areas), "cursor glyph needs a cut-out contour"
    assert glyf["vs4e_0"].numberOfContours > 0
    assert (ROOT / "LICENSE-DejaVu.txt").exists()
    assert (ROOT / "outlines.json").exists()
    names = {}
    for record in font["name"].names:
        if record.platformID == 3 and record.langID == 0x0409:
            names[record.nameID] = record.toUnicode()
    assert "Bitstream" in names.get(0, "") and "Copyright" in names.get(0, "")
    assert "Bitstream Vera" in names.get(7, "")
    assert "Permission is hereby granted" in names.get(13, "")
    assert "Bitstream" in names.get(13, "")
    assert names.get(14, "").startswith("https://")


def test_undo_by_removing_last_key(font: hb.Font) -> None:
    histories = [
        "iabc|def\\kiX\\",
        "iabcdef|xy\\kiZ\\",
        "iabc|def|ghi\\kkdd",
        "iabcd\\hhi|X\\",
        "iabc|def\\0iX\\",
        "iabc|def\\$iY\\",
        "iabc|def\\aX\\",
        "iabc||def\\kaX\\",
        ("i" + "a" * 30 + "|" + "b" * 20 + "\\" + "hjllllllkkj" * 10)[: HISTORY_KEYS],
    ]
    for history in histories:
        for removed in (1, 2, 3):
            if len(history) > removed:
                check_view(font, history[:-removed])


def test_font_is_reproducible() -> None:
    expected = FONT_PATH.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        rebuilt = Path(tmp) / "Vim.ttf"
        build_font.build(HISTORY_KEYS, rebuilt)
        assert rebuilt.read_bytes() == expected, "Vim.ttf does not match build_font.py output"


def main() -> None:
    font = load_font(FONT_PATH)
    tests = [
        ("single-line examples", lambda: test_single_line_examples(font)),
        ("multiline examples", lambda: test_multiline_examples(font)),
        ("every printable character", lambda: test_every_printable_character(font)),
        ("seeded history fuzz", lambda: test_seeded_fuzz(font)),
        ("seeded command fuzz", lambda: test_seeded_command_fuzz(font)),
        ("boundaries", lambda: test_boundaries(font)),
        ("document capacity", lambda: test_document_capacity(font)),
        ("remaining counter", lambda: test_remaining_counter(font)),
        ("max-distance transport", lambda: test_max_distance_transport(font)),
        ("128-key history", lambda: test_128_key_history(font)),
        ("font limits", test_font_limits),
        ("build bounds", test_build_bounds),
        ("outlines", test_outlines),
        ("undo by removing last key", lambda: test_undo_by_removing_last_key(font)),
        ("reproducible build", test_font_is_reproducible),
    ]
    for name, test in tests:
        test()
        print(f"ok: {name}")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)
