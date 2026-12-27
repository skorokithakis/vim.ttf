#! /usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools==4.69.1"]
# ///
import argparse
import json
from pathlib import Path
from fontTools.fontBuilder import FontBuilder
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables.otBase import USE_HARFBUZZ_REPACKER

PRINTABLE = list(range(0x20, 0x7F))
BACKSLASH = 0x5C
PIPE = 0x7C
INSERTABLE = [cp for cp in PRINTABLE if cp not in (BACKSLASH, PIPE)]
BITS = 7
VIEW_BOUND = 32
DOC_CAPACITY = 31
MAX_HISTORY_KEYS = 128
DEFAULT_HISTORY_KEYS = MAX_HISTORY_KEYS
DEFAULT_MAX_KEYS = DEFAULT_HISTORY_KEYS
FIXED_TIMESTAMP = 1735689600
CELL_ADVANCE = 500
LINE_HEIGHT = 900
OUTLINE_SCALE = CELL_ADVANCE / 1233.0
STATUS_ROW_OFFSET = 1
STATUS_BASE_POSITIONS = [0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11]
REMAINING_POSITION = 13
OUTLINES_PATH = Path(__file__).resolve().parent / "outlines.json"
_OUTLINES = json.loads(OUTLINES_PATH.read_text())
DEJAVU_COPYRIGHT = (
    "Copyright (c) 2003 by Bitstream, Inc. All Rights Reserved. "
    "Bitstream Vera is a trademark of Bitstream, Inc. "
    "DejaVu changes are in public domain."
)
DEJAVU_TRADEMARK = "Bitstream Vera is a trademark of Bitstream, Inc."
DEJAVU_LICENSE = """Permission is hereby granted, free of charge, to any person obtaining a copy
of the fonts accompanying this license ("Fonts") and associated
documentation files (the "Font Software"), to reproduce and distribute the
Font Software, including without limitation the rights to use, copy, merge,
publish, distribute, and/or sell copies of the Font Software, and to permit
persons to whom the Font Software is furnished to do so, subject to the
following conditions:

The above copyright and trademark notices and this permission notice shall
be included in all copies of one or more of the Font Software typefaces.

The Font Software may be modified, altered, or added to, and in particular
the designs of glyphs or characters in the Fonts may be modified and
additional glyphs or characters may be added to the Fonts, only if the fonts
are renamed to names not containing either the words "Bitstream" or the word
"Vera".

This License becomes null and void to the extent applicable to Fonts or Font
Software that has been modified and is distributed under the "Bitstream
Vera" names.

The Font Software may be sold as part of a larger software package but no
copy of one or more of the Font Software typefaces may be sold by itself.

THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF COPYRIGHT, PATENT,
TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL BITSTREAM OR THE GNOME
FOUNDATION BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, INCLUDING
ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL DAMAGES,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF
THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM OTHER DEALINGS IN THE
FONT SOFTWARE.

Except as contained in this notice, the names of Gnome, the Gnome
Foundation, and Bitstream Inc., shall not be used in advertising or
otherwise to promote the sale, use or other dealings in this Font Software
without prior written authorization from the Gnome Foundation or Bitstream
Inc., respectively. For further information, contact: fonts at gnome dot
org."""

def replay_outline(codepoint: int, pen) -> None:
    for op, args in _OUTLINES[str(codepoint)]:
        if op == 'moveTo':
            pen.moveTo(tuple(args[0]))
        elif op == 'lineTo':
            pen.lineTo(tuple(args[0]))
        elif op == 'qCurveTo':
            pen.qCurveTo(*[tuple(point) for point in args])
        elif op == 'closePath':
            pen.closePath()
        elif op == 'endPath':
            pen.endPath()
        else:
            raise ValueError(op)

def make_char_glyph(codepoint: int):
    pen = TTGlyphPen(None)
    target = TransformPen(pen, (OUTLINE_SCALE, 0, 0, OUTLINE_SCALE, 0, 0))
    replay_outline(codepoint, target)
    return pen.glyph()

def make_cursor_glyph(codepoint: int):
    pen = TTGlyphPen(None)
    pen.moveTo((0, -210))
    pen.lineTo((CELL_ADVANCE, -210))
    pen.lineTo((CELL_ADVANCE, 690))
    pen.lineTo((0, 690))
    pen.closePath()
    target = TransformPen(pen, (OUTLINE_SCALE, 0, 0, OUTLINE_SCALE, 0, 0))
    replay_outline(codepoint, target)
    return pen.glyph()

def make_block_glyph():
    pen = TTGlyphPen(None)
    pen.moveTo((0, -210))
    pen.lineTo((CELL_ADVANCE, -210))
    pen.lineTo((CELL_ADVANCE, 690))
    pen.lineTo((0, 690))
    pen.closePath()
    return pen.glyph()

def hx(cp): return f"{cp:02x}"
def uni(cp): return f"u{hx(cp)}"
def key(cp): return f"k{hx(cp)}"
def cell(cp): return f"c{hx(cp)}"
def mcell(cp): return f"m{hx(cp)}"
def dcell(cp): return f"d{hx(cp)}"
def bits_of(cp):
    idx = cp - 0x20
    return [(idx >> (BITS - 1 - i)) & 1 for i in range(BITS)]

ST_N='st_n'; ST_I='st_i'; ST_A='st_a'; ST_HL='st_hl'; ST_L='st_l'; ST_LOK='st_lok'; ST_LD='st_ld'
ST_X='st_x'; ST_XS='st_xs'; ST_DD='st_dd'; ST_DDD='st_ddd'; ST_DEL='st_del'; ST_DEL2='st_del2'
ST_LAST='st_last'; ST_LAST2='st_last2'; ST_D='st_d'; ST_Z='st_z'; ST_IC='st_ic'; ST_IB='st_ib'
def jt(t): return f"jst{t}"
def j2t(t): return f"j2st{t}"
def kt(t): return f"kst{t}"
def k2t(t): return f"k2st{t}"
def col(c): return f"col{c}"
def cnt(n): return f"cnt{n}"
def rem(n): return f"rem{n}"

def build(history_keys: int, out_path: Path, write_fea: Path | None = None):
    # The view geometry is fixed at 32 text rows and 33 columns. Raw history is
    # independent of that: each stage processes one history key, document
    # edits stay within DOC_CAPACITY live glyphs (cells plus line breaks), and
    # token transport is capped by the live-document bound rather than history
    # length. The cursor composite carries a live-glyph count between the
    # column counter and state glyph so insertions can be gated at capacity.
    N = VIEW_BOUND
    if not 1 <= history_keys <= MAX_HISTORY_KEYS:
        raise ValueError(f'history_keys must be between 1 and {MAX_HISTORY_KEYS}')
    standard = [uni(cp) for cp in PRINTABLE] + ['u0a']
    keys = [key(cp) for cp in PRINTABLE]
    cells = [cell(cp) for cp in PRINTABLE]
    mcells = [mcell(cp) for cp in PRINTABLE]
    dcells = [dcell(cp) for cp in PRINTABLE]
    cnts = [cnt(n) for n in range(DOC_CAPACITY + 1)]
    rems = [rem(n) for n in range(history_keys + 1)]
    remaining_width = len(str(history_keys))
    count_positions = list(range(REMAINING_POSITION, REMAINING_POSITION + remaining_width))
    status_positions = STATUS_BASE_POSITIONS + count_positions
    cols = [col(c) for c in range(N + 1)]
    simple_states = [ST_N, ST_I, ST_A, ST_HL, ST_L, ST_LOK, ST_LD, ST_X, ST_XS, ST_DD, ST_DDD,
                     ST_DEL, ST_DEL2, ST_LAST, ST_LAST2, ST_D, ST_Z, ST_IC, ST_IB]
    js = [jt(t) for t in range(N + 1)]
    j2s = [j2t(t) for t in range(N + 1)]
    ks = [kt(t) for t in range(N + 1)]
    k2s = [k2t(t) for t in range(N + 1)]
    states = simple_states + js + j2s + ks + k2s
    left_state_glyphs = [ST_HL, ST_Z, ST_DDD, ST_LAST2] + js + ks

    def clp(cp, c): return f"CL{hx(cp)}_{c}"
    def slp(st, cp): return f"SL_{st}_{hx(cp)}"
    def mvp(cp, b): return f"MV{hx(cp)}_{b}"
    def rdp(cp): return f"RD{hx(cp)}"
    def rlop(cp): return f"RL{hx(cp)}"
    def rap(cp): return f"RA{hx(cp)}"
    def ricp(cp): return f"RI{hx(cp)}"
    def rdel(cp): return f"RX{hx(cp)}"
    def rjp(t, cp): return f"RJ_{t}_{hx(cp)}"
    def rj2p(t, cp): return f"RJ2_{t}_{hx(cp)}"
    def rk2p(t, cp): return f"RK2_{t}_{hx(cp)}"
    def cmp(c, cp): return f"CM_{c}_{hx(cp)}"
    def cnlp(c): return f"CNL_{c}"
    def jnlp(t): return f"JNL_{t}"
    def nlkp(t): return f"NLK_{t}"
    def ctlp(cp, n): return f"CTL_{hx(cp)}_{n}"
    def cntmp(n, cp): return f"CNTM_{n}_{hx(cp)}"
    def cndp(n, cp): return f"CND_{n}_{hx(cp)}"
    def cndnlp(n): return f"CNDNL_{n}"
    def cnlp2(n): return f"CNNLL_{n}"
    def nlcnp(n): return f"NLCNR_{n}"
    def nlcndp(n): return f"NLCND_{n}"
    def remkp(cp, n): return f"RP_{hx(cp)}_{n}"
    def remnp(tag): return f"RPN_{tag}_{hx(ord(tag))}"
    misc_pairs = ['P_IBNL', 'P_DELNL', 'P_NLC', 'P_NLL']
    nl_mv_pairs = ['MVNL_0', 'MVNL_1']

    VC = N + 1
    def base_g(r): return f"base{r}"
    def vm_g(cp, c): return f"vm{hx(cp)}_{c}"
    def vcur_g(cp, c): return f"vc{hx(cp)}_{c}"
    def vblock_g(c): return f"vb{c}"
    def cp_g(mode, c): return f"cp_{mode}_{c}"
    def rc_g(row, mode, c): return f"rc_{row}_{mode}_{c}"
    def ovl_g(c): return f"ovl{c}"
    def status_g(cp, pos): return f"vs{hx(cp)}_{pos}"
    def cs_p(mode, c): return f"CS{mode}_{c}"
    def wl_p(cp): return f"WL{hx(cp)}"
    def scan_g(r): return f"scanner{r}"
    def sc_p(r, cp): return f"SC_{r}_{hx(cp)}"
    def sr_p(row, mode, c): return f"SR_{row}_{mode}_{c}"
    def snl_p(r): return f"SNL_{r}"

    view_bases = [base_g(r) for r in range(N)]
    view_vm = [vm_g(cp, c) for cp in PRINTABLE for c in range(VC)]
    view_vcur = [vcur_g(cp, c) for cp in PRINTABLE for c in range(VC)]
    view_vblock = [vblock_g(c) for c in range(VC)]
    view_cp = [cp_g(mode, c) for mode in ('n', 'i') for c in range(VC)]
    view_rc = [rc_g(r, mode, c) for r in range(N) for mode in ('n', 'i') for c in range(VC)]
    view_ovl = [ovl_g(c) for c in range(VC)]
    status_names = set()
    for word in ('NORMAL', 'INSERT'):
        for pos, ch in enumerate(word):
            status_names.add(status_g(ord(ch), pos))
    for pos in (7, 8, 10, 11) + tuple(count_positions):
        for digit in range(10):
            status_names.add(status_g(ord('0') + digit, pos))
    status_names.add(status_g(ord(':'), 9))
    view_status = sorted(status_names)
    view_internal = ['walker'] + [scan_g(r) for r in range(N)]
    view_output_set = set(view_bases + view_vm + view_vcur + view_vblock + view_status)

    view_pair_glyphs = []
    view_pair_glyphs += [cs_p(mode, c) for mode in ('n', 'i') for c in range(VC)]
    view_pair_glyphs += [wl_p(cp) for cp in PRINTABLE] + ['WLNL']
    view_pair_glyphs += [sc_p(r, cp) for r in range(N) for cp in PRINTABLE]
    view_pair_glyphs += [sr_p(r, mode, c) for r in range(N) for mode in ('n', 'i') for c in range(VC)]
    view_pair_glyphs += [snl_p(r) for r in range(N - 1)]

    pair_glyphs = []
    pair_glyphs += [clp(cp, c) for cp in PRINTABLE for c in range(1, N + 1)]
    pair_glyphs += [slp(st, cp) for st in left_state_glyphs for cp in PRINTABLE]
    pair_glyphs += [mvp(cp, b) for cp in PRINTABLE for b in (0, 1)]
    pair_glyphs += [rdp(cp) for cp in PRINTABLE]
    pair_glyphs += [rlop(cp) for cp in PRINTABLE]
    pair_glyphs += [rap(cp) for cp in PRINTABLE]
    pair_glyphs += [ricp(cp) for cp in PRINTABLE]
    pair_glyphs += [rdel(cp) for cp in PRINTABLE]
    pair_glyphs += [rjp(t, cp) for t in range(N + 1) for cp in PRINTABLE]
    pair_glyphs += [rj2p(t, cp) for t in range(1, N + 1) for cp in PRINTABLE]
    pair_glyphs += [rk2p(t, cp) for t in range(1, N + 1) for cp in PRINTABLE]
    pair_glyphs += [cmp(c, cp) for c in range(N) for cp in PRINTABLE]
    pair_glyphs += [cnlp(c) for c in range(N + 1)]
    pair_glyphs += [ctlp(cp, n) for cp in PRINTABLE for n in range(DOC_CAPACITY + 1)]
    pair_glyphs += [cntmp(n, cp) for n in range(DOC_CAPACITY + 1) for cp in PRINTABLE]
    pair_glyphs += [cndp(n, cp) for n in range(1, DOC_CAPACITY + 1) for cp in PRINTABLE]
    pair_glyphs += [cndnlp(n) for n in range(1, DOC_CAPACITY + 1)]
    pair_glyphs += [cnlp2(n) for n in range(DOC_CAPACITY + 1)]
    pair_glyphs += [nlcnp(n) for n in range(DOC_CAPACITY + 1)]
    pair_glyphs += [nlcndp(n) for n in range(1, DOC_CAPACITY + 1)]
    pair_glyphs += [jnlp(t) for t in range(N + 1)]
    pair_glyphs += [nlkp(t) for t in range(N + 1)]
    pair_glyphs += [remkp(cp, n) for cp in PRINTABLE for n in range(1, history_keys + 1)]
    pair_glyphs += [remnp(tag) for tag in ('c', 'n', 's')]
    pair_glyphs += misc_pairs + nl_mv_pairs
    pair_glyphs += view_pair_glyphs

    glyphs = ['.notdef'] + standard + keys + cells + mcells + dcells + ['nl', 'dnl', 'deadkey', 'bit0', 'bit1'] + cols + cnts + rems + states + pair_glyphs + view_bases + view_vm + view_vcur + view_vblock + view_cp + view_rc + view_ovl + view_status + view_internal
    assert len(glyphs) == len(set(glyphs))
    assert len(glyphs) < 65535, len(glyphs)

    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(glyphs)
    builder.setupCharacterMap({cp: uni(cp) for cp in PRINTABLE} | {0x0A: 'u0a'})
    pen = TTGlyphPen(None); empty = pen.glyph()
    char_glyphs = {cp: make_char_glyph(cp) for cp in PRINTABLE}
    cursor_glyphs = {cp: make_cursor_glyph(cp) for cp in PRINTABLE}
    block_glyph = make_block_glyph()
    glyph_map = {g: empty for g in glyphs}
    for cp in PRINTABLE:
        for c in range(VC):
            glyph_map[vm_g(cp, c)] = char_glyphs[cp]
            glyph_map[vcur_g(cp, c)] = cursor_glyphs[cp]
    for c in range(VC):
        glyph_map[vblock_g(c)] = block_glyph
    for name in view_status:
        cp = int(name[2:4], 16)
        glyph_map[name] = char_glyphs[cp]
    builder.setupGlyf(glyph_map)
    builder.setupHorizontalMetrics({g: (0 if g in view_output_set else 500, 0) for g in glyphs})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({
        'familyName': 'Vim',
        'styleName': 'Regular',
        'copyright': DEJAVU_COPYRIGHT,
        'trademark': DEJAVU_TRADEMARK,
        'licenseInfoURL': 'https://dejavu-fonts.github.io/',
    })
    builder.font['name'].setName(DEJAVU_LICENSE, 13, 3, 1, 0x0409)
    builder.setupOS2(); builder.setupPost()

    fea = ['languagesystem DFLT dflt;', 'languagesystem latn dflt;']
    def cls(name, names):
        if names:
            fea.append(f'@{name} = [{" ".join(names)}];')
    cls('RAW', [uni(cp) for cp in PRINTABLE])
    cls('KEY', keys)
    cls('CELL', cells)
    cls('MOVE', cells + ['nl'])
    cls('MCELL', mcells)
    cls('DCELL', dcells)
    cls('BIT', ['bit0', 'bit1'])
    cls('COL', cols)
    cls('CNT', cnts)
    cls('CNT_BELOW', [cnt(n) for n in range(DOC_CAPACITY)])
    cls('CNT_POS', [cnt(n) for n in range(1, DOC_CAPACITY + 1)])
    cls('REM_ALL', rems)
    cls('AFTER_REM', [col(0), cnt(0), ST_N] + keys)
    cls('NL', ['nl'])
    cls('KEY_NON_D', [key(cp) for cp in PRINTABLE if cp != ord('d')])
    cls('INSERT_KEY', [key(cp) for cp in INSERTABLE])
    cls('STATE_ALL', states)
    cls('BOUND', states + cells + ['nl'])
    cls('GATE_STATES', [ST_IC, ST_IB])
    cls('RMOVE1_STATES', [ST_LOK, ST_A, ST_D, ST_IC, ST_DEL] + js)
    cls('JK2_POS', [j2t(t) for t in range(1, N + 1)] + [k2t(t) for t in range(1, N + 1)])
    cls('LEFT_STATES', left_state_glyphs)
    cls('LEFT_TRIGGER', cols + cnts + left_state_glyphs)
    cls('RESET_STATES', js + ks + [ST_LAST2])
    cls('K_STATES', ks)
    cls('J_STATES', js)
    cls('J2_STATES', j2s)
    cls('J2_POS', [j2t(t) for t in range(1, N + 1)])
    cls('K2_STATES', k2s)
    cls('K2_POS', [k2t(t) for t in range(1, N + 1)])
    cls('NL_RESET_STATES', j2s + [ST_I])
    cls('RAW_OR_KEY', [uni(cp) for cp in PRINTABLE] + keys)
    cls('BUFFER', cells + ['nl'])
    cls('CUR_PH', view_cp)
    cls('SCANNERS', [scan_g(r) for r in range(N)])
    cls('BASE', view_bases)
    for c in range(VC):
        cls(f'VMCOL{c}', [vm_g(cp, c) for cp in PRINTABLE] + [vcur_g(cp, c) for cp in PRINTABLE] + [vblock_g(c)])

    def add_lookup(name, rules):
        fea.append(f"lookup {name} {{ {' '.join(rules)} }} {name};")

    # nested base
    add_lookup('to_key', [f'sub {uni(cp)} by {key(cp)};' for cp in PRINTABLE])
    add_lookup('to_init', [f'sub {uni(cp)} by {rem(history_keys)} {col(0)} {cnt(0)} {ST_N} {key(cp)};' for cp in PRINTABLE])
    add_lookup('key_to_bits', [f"sub {key(cp)} by {' '.join('bit%d' % b for b in bits_of(cp))};" for cp in PRINTABLE])
    add_lookup('bits_to_key', [f"sub {' '.join('bit%d' % b for b in bits_of(cp))} by {key(cp)};" for cp in PRINTABLE])
    add_lookup('mv_lig', [f'sub {cell(cp)} bit{b} by {mvp(cp, b)};' for cp in PRINTABLE for b in (0, 1)] + ['sub nl bit0 by MVNL_0;', 'sub nl bit1 by MVNL_1;'])
    add_lookup('mv_exp', [f'sub {mvp(cp, b)} by bit{b} {cell(cp)};' for cp in PRINTABLE for b in (0, 1)] + ['sub MVNL_0 by bit0 nl;', 'sub MVNL_1 by bit1 nl;'])
    add_lookup('cl_l_lig', [f'sub {cell(cp)} {col(c)} by {clp(cp, c)};' for cp in PRINTABLE for c in range(1, N + 1)])
    add_lookup('cl_l_exp', [f'sub {clp(cp, c)} by {col(c - 1)} {cell(cp)};' for cp in PRINTABLE for c in range(1, N + 1)])
    sl_lig_rules = []
    sl_exp_rules = []
    for st in left_state_glyphs:
        target = ST_N if st == ST_HL else st
        for cp in PRINTABLE:
            sl_lig_rules.append(f'sub {cell(cp)} {st} by {slp(st, cp)};')
            sl_exp_rules.append(f'sub {slp(st, cp)} by {target} {cell(cp)};')
    add_lookup('sl_l_lig', sl_lig_rules)
    add_lookup('sl_l_exp', sl_exp_rules)
    add_lookup('rd_d_lig', [f'sub {ST_D} {cell(cp)} by {rdp(cp)};' for cp in PRINTABLE])
    add_lookup('rd_d_exp', [f'sub {rdp(cp)} by {mcell(cp)} {ST_D};' for cp in PRINTABLE])
    add_lookup('rd_lok_lig', [f'sub {ST_LOK} {cell(cp)} by {rlop(cp)};' for cp in PRINTABLE])
    add_lookup('rd_lok_exp', [f'sub {rlop(cp)} by {mcell(cp)} {ST_LD};' for cp in PRINTABLE])
    add_lookup('rd_a_lig', [f'sub {ST_A} {cell(cp)} by {rap(cp)};' for cp in PRINTABLE])
    add_lookup('rd_a_exp', [f'sub {rap(cp)} by {mcell(cp)} {ST_I};' for cp in PRINTABLE])
    add_lookup('rd_ic_lig', [f'sub {ST_IC} {cell(cp)} by {ricp(cp)};' for cp in PRINTABLE])
    add_lookup('rd_ic_exp', [f'sub {ricp(cp)} by {mcell(cp)} {ST_I};' for cp in PRINTABLE])
    add_lookup('rd_del_lig', [f'sub {ST_DEL} {cell(cp)} by {rdel(cp)};' for cp in PRINTABLE])
    add_lookup('rd_del_exp', [f'sub {rdel(cp)} by {dcell(cp)} {ST_DEL};' for cp in PRINTABLE])
    add_lookup('rj_lig', [f'sub {jt(t)} {cell(cp)} by {rjp(t, cp)};' for t in range(N + 1) for cp in PRINTABLE])
    add_lookup('rj_exp', [f'sub {rjp(t, cp)} by {mcell(cp)} {jt(t)};' for t in range(N + 1) for cp in PRINTABLE])
    add_lookup('rj2_lig', [f'sub {j2t(t)} {cell(cp)} by {rj2p(t, cp)};' for t in range(1, N + 1) for cp in PRINTABLE])
    add_lookup('rj2_exp', [f'sub {rj2p(t, cp)} by {mcell(cp)} {j2t(t - 1)};' for t in range(1, N + 1) for cp in PRINTABLE])
    add_lookup('rk2_lig', [f'sub {k2t(t)} {cell(cp)} by {rk2p(t, cp)};' for t in range(1, N + 1) for cp in PRINTABLE])
    add_lookup('rk2_exp', [f'sub {rk2p(t, cp)} by {mcell(cp)} {k2t(t - 1)};' for t in range(1, N + 1) for cp in PRINTABLE])
    add_lookup('cm_lig', [f'sub {col(c)} {mcell(cp)} by {cmp(c, cp)};' for c in range(N) for cp in PRINTABLE])
    add_lookup('cm_exp', [f'sub {cmp(c, cp)} by {cell(cp)} {col(c + 1)};' for c in range(N) for cp in PRINTABLE])
    add_lookup('cnl_lig', [f'sub {col(c)} nl by {cnlp(c)};' for c in range(N + 1)])
    add_lookup('cnl_exp', [f'sub {cnlp(c)} by nl {col(0)};' for c in range(N + 1)])
    add_lookup('jnl_lig', [f'sub {jt(t)} nl by {jnlp(t)};' for t in range(N + 1)])
    add_lookup('jnl_exp', [f'sub {jnlp(t)} by nl {j2t(t)};' for t in range(N + 1)])
    add_lookup('nlk_lig', [f'sub nl {kt(t)} by {nlkp(t)};' for t in range(N + 1)])
    add_lookup('nlk_exp', [f'sub {nlkp(t)} by {kt(t)} nl;' for t in range(N + 1)])
    add_lookup('ibnl_lig', ['sub st_ib nl by P_IBNL;'])
    add_lookup('ibnl_exp', ['sub P_IBNL by nl st_i;'])
    add_lookup('delnl_lig', ['sub st_del nl by P_DELNL;'])
    add_lookup('delnl_exp', ['sub P_DELNL by dnl st_del2;'])
    add_lookup('nlc_lig', ['sub nl col0 by P_NLC;'])
    add_lookup('nlc_exp', [f'sub P_NLC by {col(N)} nl;'])
    add_lookup('nll_lig', ['sub nl st_last by P_NLL;'])
    add_lookup('nll_exp', ['sub P_NLL by st_last2 dnl;'])
    add_lookup('key_to_cell', [f'sub {key(cp)} by {cell(cp)};' for cp in PRINTABLE])
    add_lookup('key_to_dead', [f'sub {key(cp)} by deadkey;' for cp in PRINTABLE])
    add_lookup('pipe_to_nl', [f'sub {key(PIPE)} by nl;'])
    add_lookup('delete_dcell', [f'sub {dcell(cp)} by NULL;' for cp in PRINTABLE])
    add_lookup('cell_to_uni', [f'sub {cell(cp)} by {uni(cp)};' for cp in PRINTABLE])
    add_lookup('nl_to_out', ['sub nl by u0a;'])
    add_lookup('col_to0', [f'sub {col(c)} by {col(0)};' for c in range(N + 1)])
    add_lookup('to_i', [f'sub {ST_N} by {ST_I};'])
    add_lookup('to_a', [f'sub {ST_N} by {ST_A};'])
    add_lookup('a_to_i', [f'sub {ST_A} by {ST_I};'])
    add_lookup('to_hl', [f'sub {ST_N} by {ST_HL};', f'sub {ST_I} by {ST_HL};', f'sub {ST_XS} by {ST_HL};'])
    add_lookup('to_l', [f'sub {ST_N} by {ST_L};'])
    add_lookup('to_lok', [f'sub {ST_L} by {ST_LOK};'])
    add_lookup('to_x', [f'sub {ST_N} by {ST_X};'])
    add_lookup('to_z', [f'sub {ST_N} by {ST_Z};'])
    add_lookup('to_d', [f'sub {ST_N} by {ST_D};'])
    add_lookup('to_dd', [f'sub {ST_N} by {ST_DD};'])
    add_lookup('to_ddd', [f'sub {ST_N} by {ST_DDD};', f'sub {ST_DD} by {ST_DDD};'])
    add_lookup('dd_to_n', [f'sub {ST_DD} by {ST_N};'])
    add_lookup('to_ic', [f'sub {ST_I} by {ST_IC};'])
    add_lookup('to_ib', [f'sub {ST_I} by {ST_IB};'])
    add_lookup('ic_to_i', [f'sub {ST_IC} by {ST_I};'])
    add_lookup('ib_to_i', [f'sub {ST_IB} by {ST_I};'])
    add_lookup('xs_to_n', [f'sub {ST_XS} by {ST_N};'])
    add_lookup('x_to_n', [f'sub {ST_X} by {ST_N};'])
    add_lookup('z_to_n', [f'sub {ST_Z} by {ST_N};'])
    add_lookup('hl_to_n', [f'sub {ST_HL} by {ST_N};'])
    add_lookup('l_to_n', [f'sub {ST_L} by {ST_N};', f'sub {ST_LOK} by {ST_N};'])
    add_lookup('ld_to_n', [f'sub {ST_LD} by {ST_N};'])
    add_lookup('d_to_n', [f'sub {ST_D} by {ST_N};'])
    add_lookup('ddd_to_del', [f'sub {ST_DDD} by {ST_DEL};'])
    add_lookup('del_to_last', [f'sub {ST_DEL} by {ST_LAST};'])
    add_lookup('jk_to2', [f'sub {jt(t)} by {j2t(t)};' for t in range(N + 1)] + [f'sub {kt(t)} by {k2t(t)};' for t in range(N + 1)])
    add_lookup('j2k2_to_n', [f'sub {j2t(t)} by {ST_N};' for t in range(N + 1)] + [f'sub {k2t(t)} by {ST_N};' for t in range(N + 1)])
    for c in range(N + 1):
        add_lookup(f'to_j{c}', [f'sub {ST_N} by {jt(c)};'])
        add_lookup(f'to_k{c}', [f'sub {ST_N} by {kt(c)};'])
    add_lookup('xdel_lig', [f'sub {ST_X} {cell(cp)} by {ST_XS};' for cp in PRINTABLE])
    add_lookup('ctl_lig', [f'sub {cell(cp)} {cnt(n)} by {ctlp(cp, n)};' for cp in PRINTABLE for n in range(DOC_CAPACITY + 1)])
    add_lookup('ctl_exp', [f'sub {ctlp(cp, n)} by {cnt(n)} {cell(cp)};' for cp in PRINTABLE for n in range(DOC_CAPACITY + 1)])
    add_lookup('cntm_lig', [f'sub {cnt(n)} {mcell(cp)} by {cntmp(n, cp)};' for n in range(DOC_CAPACITY + 1) for cp in PRINTABLE])
    add_lookup('cntm_exp', [f'sub {cntmp(n, cp)} by {mcell(cp)} {cnt(n)};' for n in range(DOC_CAPACITY + 1) for cp in PRINTABLE])
    add_lookup('cnd_lig', [f'sub {cnt(n)} {dcell(cp)} by {cndp(n, cp)};' for n in range(1, DOC_CAPACITY + 1) for cp in PRINTABLE])
    add_lookup('cnd_exp', [f'sub {cndp(n, cp)} by {dcell(cp)} {cnt(n - 1)};' for n in range(1, DOC_CAPACITY + 1) for cp in PRINTABLE])
    add_lookup('cndnl_lig', [f'sub {cnt(n)} dnl by {cndnlp(n)};' for n in range(1, DOC_CAPACITY + 1)])
    add_lookup('cndnl_exp', [f'sub {cndnlp(n)} by dnl {cnt(n - 1)};' for n in range(1, DOC_CAPACITY + 1)])
    add_lookup('cnl_left_lig', [f'sub {cnt(n)} nl by {cnlp2(n)};' for n in range(DOC_CAPACITY + 1)])
    add_lookup('cnl_left_exp', [f'sub {cnlp2(n)} by nl {cnt(n)};' for n in range(DOC_CAPACITY + 1)])
    add_lookup('nlcn_lig', [f'sub nl {cnt(n)} by {nlcnp(n)};' for n in range(DOC_CAPACITY + 1)])
    add_lookup('nlcn_exp', [f'sub {nlcnp(n)} by {cnt(n)} nl;' for n in range(DOC_CAPACITY + 1)])
    add_lookup('nlcnd_lig', [f'sub nl {cnt(n)} by {nlcndp(n)};' for n in range(1, DOC_CAPACITY + 1)])
    add_lookup('nlcnd_exp', [f'sub {nlcndp(n)} by {cnt(n - 1)} nl;' for n in range(1, DOC_CAPACITY + 1)])
    add_lookup('cnt_inc', [f'sub {cnt(n)} by {cnt(n + 1)};' for n in range(DOC_CAPACITY)])
    add_lookup('cnt_dec', [f'sub {cnt(n)} by {cnt(n - 1)};' for n in range(1, DOC_CAPACITY + 1)])
    # The remaining-raw-key counter starts at history_keys before the cursor
    # composite and walks right across the queued keys once at initialization,
    # decrementing for each key. Pair glyphs keep the key identity while moving.
    rem_other_pairs = [(remnp('c'), col(0), 'c'), (remnp('n'), cnt(0), 'n'), (remnp('s'), ST_N, 's')]
    add_lookup('rem_move_lig',
        [f'sub {rem(n)} {key(cp)} by {remkp(cp, n)};' for n in range(1, history_keys + 1) for cp in PRINTABLE]
        + [f'sub {rem(history_keys)} {glyph} by {pair};' for pair, glyph, _ in rem_other_pairs]
    )
    add_lookup('rem_move_exp',
        [f'sub {remkp(cp, n)} by {key(cp)} {rem(n - 1)};' for n in range(1, history_keys + 1) for cp in PRINTABLE]
        + [f'sub {pair} by {glyph} {rem(history_keys)};' for pair, glyph, _ in rem_other_pairs]
    )

    # view rendering helpers
    add_lookup('walk_left_lig', [f'sub {cell(cp)} walker by {wl_p(cp)};' for cp in PRINTABLE] + ['sub nl walker by WLNL;'])
    add_lookup('walk_left_exp', [f'sub {wl_p(cp)} by walker {cell(cp)};' for cp in PRINTABLE] + ['sub WLNL by walker nl;'])
    add_lookup('scan_cell_lig', [f'sub {scan_g(r)} {cell(cp)} by {sc_p(r, cp)};' for r in range(N) for cp in PRINTABLE])
    add_lookup('scan_cell_exp', [f'sub {sc_p(r, cp)} by {cell(cp)} {scan_g(r)};' for r in range(N) for cp in PRINTABLE])
    for r in range(N):
        add_lookup(f'scan_cur_lig{r}', [f'sub {scan_g(r)} {cp_g(mode, c)} by {sr_p(r, mode, c)};' for mode in ('n', 'i') for c in range(VC)])
        add_lookup(f'scan_cur_exp{r}', [f'sub {sr_p(r, mode, c)} by {rc_g(r, mode, c)} {scan_g(r)};' for mode in ('n', 'i') for c in range(VC)])
    for r in range(N - 1):
        add_lookup(f'scan_nl_lig{r}', [f'sub {scan_g(r)} nl by {snl_p(r)};'])
        add_lookup(f'scan_nl_exp{r}', [f'sub {snl_p(r)} by {base_g(r + 1)} {scan_g(r + 1)};'])
    for c in range(VC):
        add_lookup(f'cell_to_vm{c}', [f'sub {cell(cp)} by {vm_g(cp, c)};' for cp in PRINTABLE])

    # Top-level lookups must each contribute exactly one subtable: HarfBuzz
    # rejects a GSUB table once its lookups hold 16384 subtables in total.
    # Shared action lookups keep the repeated contexts out of every stage's
    # top-level lookup while still running the same chains of nested lookups.
    left_step_rules = [
        "sub @CELL' lookup cl_l_lig lookup cl_l_exp @COL @CNT @LEFT_STATES;",
        "sub @CELL' lookup ctl_lig lookup ctl_exp @CNT @LEFT_STATES;",
        "sub @CELL' lookup sl_l_lig lookup sl_l_exp @LEFT_STATES;",
    ]
    add_lookup('left_action', left_step_rules)
    add_lookup('pending_action', [
        "sub st_dd' lookup to_ddd k64;",
        "sub st_dd' lookup dd_to_n @KEY_NON_D;",
    ])
    add_lookup('insclass_action', [
        "sub st_i' lookup to_hl k5c;",
        "sub st_i' lookup to_ib k7c;",
        "sub st_i' lookup to_ic @INSERT_KEY;",
    ])
    add_lookup('insgate_action', [
        f"sub {cnt(DOC_CAPACITY)} st_ic' lookup ic_to_i @INSERT_KEY;",
        f"sub {cnt(DOC_CAPACITY)} st_ib' lookup ib_to_i k7c;",
    ])
    add_lookup('rmove1_action', [
        "sub st_lok' lookup rd_lok_lig lookup rd_lok_exp @CELL;",
        "sub st_a' lookup rd_a_lig lookup rd_a_exp @CELL;",
        "sub st_d' lookup rd_d_lig lookup rd_d_exp @CELL @CELL;",
        "sub st_ic' lookup rd_ic_lig lookup rd_ic_exp @CELL;",
        "sub st_del' lookup rd_del_lig lookup rd_del_exp @CELL;",
        "sub @J_STATES' lookup rj_lig lookup rj_exp @CELL;",
    ])
    add_lookup('xres_action', [
        "sub st_xs' lookup xs_to_n @CELL;",
        "sub st_xs' lookup to_hl @NL;",
        "sub st_xs' lookup to_hl @KEY;",
    ])
    add_lookup('cross1_action', [
        "sub nl' lookup nlc_lig lookup nlc_exp col0 @CNT @K_STATES;",
        "sub nl' lookup nlc_lig lookup nlc_exp col0 @CNT st_last;",
    ])
    add_lookup('crosscnt_action', [
        "sub nl' lookup nlcn_lig lookup nlcn_exp @CNT @K_STATES;",
        "sub nl' lookup nlcnd_lig lookup nlcnd_exp @CNT st_last;",
    ])
    add_lookup('cross2_action', [
        "sub nl' lookup nlk_lig lookup nlk_exp @K_STATES;",
        "sub nl' lookup nll_lig lookup nll_exp st_last;",
    ])
    add_lookup('rmove2_action', [
        "sub @J2_POS' lookup rj2_lig lookup rj2_exp @CELL @CELL;",
        "sub @K2_POS' lookup rk2_lig lookup rk2_exp @CELL @CELL;",
    ])

    # top-level
    top = []
    def add_top(name, rules):
        add_lookup(name, rules)
        top.append(name)

    add_top('init_key_rest', ['sub @RAW_OR_KEY @RAW\' lookup to_key;'])
    add_top('init_first', ['sub @RAW\' lookup to_init;'])
    add_top('count_rem', ["sub @REM_ALL' lookup rem_move_lig lookup rem_move_exp @AFTER_REM;"])

    for s in range(1, history_keys + 1):
        add_top(f'tok{s}', ["sub @BOUND @KEY' lookup key_to_bits;"])
        # The first key can only change mode, so at most s - 2 live glyphs can
        # sit between the cursor and key s, and the document itself holds at
        # most DOC_CAPACITY glyphs.
        passes = max(0, min(s - 2, DOC_CAPACITY))
        for p in range(passes):
            add_top(f'mv{s}_{p}', ["sub @MOVE' lookup mv_lig lookup mv_exp @BIT;"])
        add_top(f'dec{s}', ["sub @BIT' lookup bits_to_key;"])
        add_top(f'pending{s}', ["sub st_dd' lookup pending_action;"])
        add_top(f'insclass{s}', ["sub st_i' lookup insclass_action;"])
        add_top(f'insgate{s}', ["sub @GATE_STATES' lookup insgate_action;"])
        norm_rules = [
            "sub st_n' lookup to_i k69;",
            "sub st_n' lookup to_a k61;",
            "sub st_n' lookup to_hl k68;",
            "sub st_n' lookup to_l k6c;",
            "sub st_n' lookup to_x k78;",
            "sub st_n' lookup to_z k30;",
            "sub st_n' lookup to_d k24;",
            "sub st_n' lookup to_dd k64;",
        ]
        for c in range(N + 1):
            norm_rules.append(f"sub {col(c)} @CNT st_n' lookup to_j{c} k6a;")
            norm_rules.append(f"sub {col(c)} @CNT st_n' lookup to_k{c} k6b;")
        add_top(f'normclass{s}', norm_rules)
        add_top(f'inscell{s}', ["sub st_ic @INSERT_KEY' lookup key_to_cell;"])
        add_top(f'inspipe{s}', ["sub st_ib k7c' lookup pipe_to_nl;"])
        add_top(f'delkey{s}', ["sub @STATE_ALL @KEY' lookup key_to_dead;"])
        add_top(f'deldead{s}', ["sub deadkey by NULL;"])
        add_top(f'incins{s}', ["sub @CNT_BELOW' lookup cnt_inc st_ic;"])
        add_top(f'ibstate{s}', ["sub st_ib' lookup ibnl_lig lookup ibnl_exp nl;"])
        add_top(f'xdel{s}', ["sub st_x' lookup xdel_lig @CELL;"])
        add_top(f'xdec{s}', ["sub @CNT_POS' lookup cnt_dec st_xs;"])
        add_top(f'xres{s}', ["sub st_xs' lookup xres_action;"])
        add_top(f'xclean{s}', ["sub st_x' lookup x_to_n;"])
        add_top(f'lgate{s}', ["sub st_l' lookup to_lok @CELL @CELL;"])
        # After s - 1 earlier keys at most s - 2 live glyphs exist. Vertical
        # motion can temporarily park the cursor at column DOC_CAPACITY while
        # scanning a full line, so keep all DOC_CAPACITY left steps.
        left_steps = max(0, min(s - 2, DOC_CAPACITY))
        for i in range(left_steps):
            add_top(f'left1_{s}_{i}', ["sub @CELL' lookup left_action @LEFT_TRIGGER;"])
        add_top(f'clean1{s}', [
            "sub st_z' lookup z_to_n;",
            "sub st_hl' lookup hl_to_n;",
            "sub st_ddd' lookup ddd_to_del;",
        ])
        add_top(f'rmove1{s}', ["sub @RMOVE1_STATES' lookup rmove1_action;"])
        add_top(f'cntm1{s}', ["sub @CNT' lookup cntm_lig lookup cntm_exp @MCELL;"])
        add_top(f'catch1{s}', ["sub @COL' lookup cm_lig lookup cm_exp @MCELL;"])
        add_top(f'postclean1{s}', [
            "sub st_ld by st_n;",
            "sub st_l by st_n;",
            "sub st_lok by st_n;",
            "sub st_d by st_n;",
            "sub st_ic by st_i;",
            "sub st_a by st_i;",
        ])
        add_top(f'jnl{s}', ["sub @J_STATES' lookup jnl_lig lookup jnl_exp nl;"])
        add_top(f'delnl{s}', ["sub st_del' lookup delnl_lig lookup delnl_exp nl;"])
        add_top(f'cntdcells{s}', ["sub @CNT_POS' lookup cnd_lig lookup cnd_exp @DCELL;"])
        add_top(f'cntdnl{s}', ["sub @CNT_POS' lookup cndnl_lig lookup cndnl_exp dnl;"])
        add_top(f'deldcells{s}', ["sub @DCELL' lookup delete_dcell;"])
        add_top(f'dellast{s}', ["sub st_del' lookup del_to_last;"])
        add_top(f'cross1{s}', ["sub nl' lookup cross1_action;"])
        add_top(f'crosscnt{s}', ["sub nl' lookup crosscnt_action;"])
        add_top(f'cross2{s}', ["sub nl' lookup cross2_action;"])
        for i in range(left_steps):
            add_top(f'left2_{s}_{i}', ["sub @CELL' lookup left_action @LEFT_TRIGGER;"])
        add_top(f'resetcol{s}', ["sub @COL' lookup col_to0 @CNT @RESET_STATES;"])
        add_top(f'jkconv{s}', [
            "sub @J_STATES' lookup jk_to2;",
            "sub @K_STATES' lookup jk_to2;",
        ])
        add_top(f'deldnl{s}', ["sub dnl by NULL;"])
        add_top(f'ddclean{s}', [
            "sub st_del2 by st_n;",
            "sub st_last2 by st_n;",
            "sub st_last by st_n;",
            "sub st_del by st_n;",
        ])
        add_top(f'cntib{s}', ["sub @CNT_BELOW' lookup cnt_inc nl st_i;"])
        add_top(f'cntnlleft{s}', ["sub @CNT' lookup cnl_left_lig lookup cnl_left_exp nl @NL_RESET_STATES;"])
        add_top(f'colnlreset{s}', ["sub @COL' lookup cnl_lig lookup cnl_exp nl @CNT @NL_RESET_STATES;"])
        add_top(f'rmove2{s}', ["sub @JK2_POS' lookup rmove2_action;"])
        add_top(f'cntm2{s}', ["sub @CNT' lookup cntm_lig lookup cntm_exp @MCELL;"])
        add_top(f'catch2{s}', ["sub @COL' lookup cm_lig lookup cm_exp @MCELL;"])
        add_top(f'j2clean{s}', [
            "sub @J2_STATES' lookup j2k2_to_n;",
            "sub @K2_STATES' lookup j2k2_to_n;",
        ])

    # final cleanup and view rendering
    add_top('final_xs', ["sub st_xs' lookup to_hl;"])
    add_top('final_left', ["sub @CELL' lookup left_action @LEFT_TRIGGER;"])
    add_top('final_hl', ["sub st_hl' lookup hl_to_n;"])
    add_top('final_norm', [f'sub {st} by {ST_N};' for st in states if st not in (ST_N, ST_I)])
    add_top('final_cnt', [f'sub {cnt(n)} by NULL;' for n in range(DOC_CAPACITY + 1)])
    add_top('render_split', [f'sub {col(c)} st_n by {cs_p("n", c)};' for c in range(VC)] + [f'sub {col(c)} st_i by {cs_p("i", c)};' for c in range(VC)])
    add_top('render_split_exp', [f'sub {cs_p(mode, c)} by walker {cp_g(mode, c)};' for mode in ('n', 'i') for c in range(VC)])
    for i in range(N):
        add_top(f'render_walk{i}', ["sub @BUFFER' lookup walk_left_lig lookup walk_left_exp walker;"])
    add_top('render_init', [f"sub walker by {base_g(0)} {scan_g(0)};"])
    for r in range(N):
        row_rules = [
            "sub @SCANNERS' lookup scan_cell_lig lookup scan_cell_exp @CELL;",
            f"sub {scan_g(r)}' lookup scan_cur_lig{r} lookup scan_cur_exp{r} @CUR_PH;",
        ]
        add_top(f'render_rowmove{r}a', row_rules)
        add_top(f'render_rowmove{r}b', row_rules)
        if r < N - 1:
            add_top(f'render_rowconv{r}', [f"sub {scan_g(r)}' lookup scan_nl_lig{r} lookup scan_nl_exp{r} nl;"])
    add_top('render_delscanner', [f"sub {scan_g(r)} by NULL;" for r in range(N)])
    cur_expand_rules = []
    for r in range(N):
        row_digits = f"{r + 1:02d}"
        for mode in ('n', 'i'):
            word = 'NORMAL' if mode == 'n' else 'INSERT'
            for c in range(VC):
                col_digits = f"{c + 1:02d}"
                sequence = [status_g(ord(ch), pos) for pos, ch in enumerate(word)]
                sequence += [
                    status_g(ord(row_digits[0]), 7),
                    status_g(ord(row_digits[1]), 8),
                    status_g(ord(':'), 9),
                    status_g(ord(col_digits[0]), 10),
                    status_g(ord(col_digits[1]), 11),
                    ovl_g(c),
                ]
                cur_expand_rules.append(f"sub {rc_g(r, mode, c)} by {' '.join(sequence)};")
    add_top('render_cur', cur_expand_rules)
    add_top('render_ovl_char', [f'sub {ovl_g(c)} {cell(cp)} by {vcur_g(cp, c)};' for c in range(VC) for cp in PRINTABLE])
    add_top('render_ovl_blank', [f'sub {ovl_g(c)} by {vblock_g(c)};' for c in range(VC)])
    col_rules = ["sub @BASE @CELL' lookup cell_to_vm0;"]
    for c in range(VC - 1):
        col_rules.append(f"sub @VMCOL{c} @CELL' lookup cell_to_vm{c + 1};")
    add_top('render_coltag', col_rules)
    remaining_rules = []
    for n in range(history_keys + 1):
        digits = str(n)
        glyphs_out = [status_g(ord(ch), count_positions[i]) for i, ch in enumerate(digits)]
        remaining_rules.append(f"sub {rem(n)} by {' '.join(glyphs_out)};")
    add_top('render_rem', remaining_rules)

    fea.append('feature rlig { ' + ' '.join(f'lookup {name};' for name in top) + ' } rlig;')
    # GPOS mark-to-base positioning lays out the fixed-cell terminal view.
    mark_classes = {}
    for c in range(VC):
        mark_classes[f'VC{c}'] = [vm_g(cp, c) for cp in PRINTABLE] + [vcur_g(cp, c) for cp in PRINTABLE] + [vblock_g(c)]
    status_by_pos = {pos: [] for pos in status_positions}
    for name in view_status:
        pos = int(name.rsplit('_', 1)[1])
        status_by_pos[pos].append(name)
    for pos in status_positions:
        mark_classes[f'SC{pos}'] = status_by_pos[pos]
    for clsname, glyph_names in mark_classes.items():
        fea.append(f"markClass [{' '.join(glyph_names)}] <anchor 0 0> @{clsname};")
    fea.append('feature mark {')
    for r in range(N):
        parts = [f'pos base {base_g(r)}']
        for c in range(VC):
            parts.append(f'<anchor {c * CELL_ADVANCE} {-r * LINE_HEIGHT}> mark @VC{c}')
        for pos in status_positions:
            parts.append(f'<anchor {pos * CELL_ADVANCE} {-N * LINE_HEIGHT}> mark @SC{pos}')
        fea.append(' '.join(parts) + ';')
    fea.append('} mark;')
    mark_glyph_names = view_vm + view_vcur + view_vblock + view_status
    fea.append('table GDEF { GlyphClassDef [' + ' '.join(view_bases) + '], [], [' + ' '.join(mark_glyph_names) + '], []; } GDEF;')
    fea_text = '\n'.join(fea) + '\n'
    if write_fea:
        Path(write_fea).write_text(fea_text)
    addOpenTypeFeaturesFromString(builder.font, fea_text)
    font = builder.font
    font.cfg[USE_HARFBUZZ_REPACKER] = False
    font.recalcTimestamp = False
    font['head'].created = FIXED_TIMESTAMP
    font['head'].modified = FIXED_TIMESTAMP
    font.save(out_path)

def history_key_count(value: str) -> int:
    count = int(value)
    if not 1 <= count <= MAX_HISTORY_KEYS:
        raise argparse.ArgumentTypeError(f'must be between 1 and {MAX_HISTORY_KEYS}')
    return count

def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        '--max-keys',
        type=history_key_count,
        default=DEFAULT_HISTORY_KEYS,
        help=f'raw history limit, 1 through {MAX_HISTORY_KEYS} (default: {DEFAULT_HISTORY_KEYS})',
    )
    p.add_argument('--out', type=Path, default=Path(__file__).resolve().parent / 'Vim.ttf')
    p.add_argument('--fea', type=Path, default=None, help=argparse.SUPPRESS)
    a = p.parse_args()
    build(a.max_keys, a.out, a.fea)

if __name__ == '__main__':
    main()
