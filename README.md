# vim.ttf
A Vim-like text editor inside an OpenType font.

I never understood why people debated what the best editor is. It's like debating
what the best sun is. We all know it's Vim, and the only question is how to put Vim
in more applications that process keyboard input. It's very annoying to be using
Google Docs and be trying to get back to normal mode, only to realize it doesn't
have one.

Well, with Vim.ttf, we don't need to any more. It's a font that's Vim. You just use
your keyboard as you normally would in Vim, the only editor that exists, and Vim.ttf
takes care of the rest. No software to install, no code to worry about, just font.

And, lucky you, you can try it right now at
<https://skorokithakis.github.io/vim.ttf/>, on a page which also isn't an editor.

## Build

```sh
./build_font.py
```

This writes `Vim.ttf` next to the script. The default bounded history limit is
32 raw keys; pass `--max-keys N` to rebuild with a different limit. Builds are
byte-reproducible.

## Test

```sh
./test_vim_font.py
```

The tests shape real histories with HarfBuzz and verify the shaped terminal
view: text content and positions, block cursor position, mode and one-based
row/column status, command interactions, boundaries, undo by removing the last
key, outlines, and reproducible builds.

## Demo

Try it live at <https://skorokithakis.github.io/vim.ttf/>, or open `index.html`
in a browser. GitHub Pages serves the repository root from `main`, so every
push redeploys the demo. The editable box holds one raw history line.
The checkbox switches the same editable element between `Vim.ttf` and a system
monospace font, which shows the raw history on one line. Enter types `|` and
Esc types `\`, so the history stays valid without reading the instructions. The
font loads from the `Vim.ttf` file next to the page.

The page also explains how the font works step by step. `index.html` is
generated with `./explainer/build_page.py` after changing the font or
`explainer/template.html`.

Example histories:

- `ihello world|second line\` gives two lines with spaces, a block cursor on
  the last character, and `NORMAL 02:11`.
- `iabc|def\kiX\` gives `abXc` on the first line and `def` on the second.
- `iabc\hx` gives `ac`; Backspace drops the final `x` and returns to `abc`.


## Supported editing

The raw history is one line of printable ASCII (bytes `0x20` to `0x7E`),
starting in normal mode. The font's `rlig` feature processes the history and
its GPOS `mark` feature lays out the terminal view:

- Insert mode: printable characters insert themselves, `|` inserts a line
  break, and `\` leaves insert mode and moves the cursor left onto the previous
  character on the line.
- Normal mode: `i` enters insert mode before the cursor, `a` enters insert mode
  after the current character (staying at column 0 on an empty line), `h` and
  `l` move within the line, `x` deletes the character under the cursor, `0`
  moves to the start of the line, `$` moves to the last character of the line,
  `j` and `k` move down and up while clamping the column to the target line,
  and `dd` deletes the current line. Vertical motion clamps to the target line
  length without Vim's sticky desired-column state. A lone `d` followed by
  another key cancels and processes that key. Other printable keys are no-ops
  in normal mode.
- Removing the last key from the raw history is undo: shaping always recomputes
  the result from the whole history.

## Terminal view

The shaped output is a fixed-cell terminal view positioned with standard
OpenType mark-to-base positioning, with zero advances on all final glyphs:

- Monospace text cells are placed at `column * 500`, `-row * 900` font units.
- The cursor is a block cursor: an inverted block with the character cut out
  over a character, or a solid block on an empty line or past the end of a
  line.
- A bottom status row shows the mode and zero-padded one-based row and column,
  for example `NORMAL 01:01` or `INSERT 02:03`.

Character outlines are derived from the ASCII subset of DejaVu Sans Mono
(Bitstream Vera license, see `LICENSE-DejaVu.txt`), stored in `outlines.json`
for reproducible builds. The font's name table carries the DejaVu copyright and
Bitstream Vera license notice. The block cursor geometry and view layout are
original.

## Measured practical limits

At the default limit of 32 keys the font is about 1.8 MB. A build takes about
23 s on this machine. Shaping in HarfBuzz takes about 0.3 ms for short histories
and 2.3 ms at 32 keys. The view has 33 columns, 32 text rows, and one status row.
The key limit is 32 by default; view coordinates support up to 36 keys. Raw
history is one line of printable ASCII only. `|` in insert mode produces a line
break rather than a literal pipe. An empty raw history produces no shaped
glyphs, so the view requires at least one typed key.
