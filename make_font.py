# -*- coding: utf-8 -*-
r"""
========================================================================
  Single-shot image to TTF
========================================================================
The minimal version: edit the 3 settings below, then run

    python make_font.py

For order-based work with previews and a delivery package, use
font_pipeline.py (or the GUI) instead.

Image requirements - 7 rows, in this exact order:
    row 1: A B C D E F G H I J K L M N
    row 2: O P Q R S T U V W X Y Z
    row 3: a b c d e f g h i j k l m n
    row 4: o p q r s t u v w x y z
    row 5: 0 1 2 3 4 5 6 7 8 9
    row 6: ~ ! @ # $ % ^ & * ( ) _ + -
    row 7: = { } [ ] | \ : ; " ' < > , . ? /
Black on white, gaps between characters, the higher resolution the better.
========================================================================
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ┌─────────────────── edit these ───────────────────┐
IMG_PATH   = os.path.join(BASE_DIR, 'template_reference.png')
FONT_NAME  = 'My Font'
OUTPUT_TTF = os.path.join(BASE_DIR, 'MyFont.ttf')
# └──────────────────────────────────────────────────┘

BASE_FONT = os.path.join(BASE_DIR, 'template.ttf')   # skeleton font, see README

import numpy as np
from PIL import Image
import cv2
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.svgLib import SVGPath

# Font metrics, proportioned after MV Boli
UPM, CAP_TARGET, ASCENDER, DESCENDER, SIDE_BEARING = 1000, 700, 820, -450, 45

ROWS = [
    list('ABCDEFGHIJKLMN'), list('OPQRSTUVWXYZ'),
    list('abcdefghijklmn'), list('opqrstuvwxyz'),
    list('0123456789'),
    list('~!@#$%^&*()_+-'),
    list('={}[]|\\:;"\'<>,.?/'),
]
GLYPH_NAMES = {
    **{c: f'cap_{c}' for c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'},
    **{c: c for c in 'abcdefghijklmnopqrstuvwxyz'},
    '0':'zero','1':'one','2':'two','3':'three','4':'four','5':'five',
    '6':'six','7':'seven','8':'eight','9':'nine',
    '~':'tilde','!':'exclam','@':'at','#':'numbersign','$':'dollar',
    '%':'percent','^':'asciicircum','&':'ampersand','*':'asterisk',
    '(':'parenleft',')':'parenright','_':'underscore','+':'plus','-':'hyphen',
    '=':'equal','{':'braceleft','}':'braceright','[':'bracketleft',
    ']':'bracketright','|':'bar','\\':'backslash',':':'colon',
    ';':'semicolon','"':'quotedbl',"'":'quotesingle','<':'less',
    '>':'greater',',':'comma','.':'period','?':'question','/':'slash',
}
DESCENDER_CHARS = set('gjpqy')

def glyph_to_unicode(gname):
    if gname.startswith('cap_'): return ord(gname[4:])
    if len(gname) == 1: return ord(gname)
    return {
        'zero':0x30,'one':0x31,'two':0x32,'three':0x33,'four':0x34,'five':0x35,
        'six':0x36,'seven':0x37,'eight':0x38,'nine':0x39,'period':0x2E,
        'question':0x3F,'comma':0x2C,'semicolon':0x3B,'colon':0x3A,'hyphen':0x2D,
        'equal':0x3D,'greater':0x3E,'less':0x3C,'slash':0x2F,'quotesingle':0x27,
        'quotedbl':0x22,'bracketright':0x5D,'backslash':0x5C,'bracketleft':0x5B,
        'bar':0x7C,'braceleft':0x7B,'braceright':0x7D,'underscore':0x5F,
        'exclam':0x21,'percent':0x25,'tilde':0x7E,'plus':0x2B,'numbersign':0x23,
        'parenleft':0x28,'parenright':0x29,'asterisk':0x2A,'ampersand':0x26,
        'asciicircum':0x5E,'at':0x40,'dollar':0x24,
    }.get(gname)

# ═══ Step 1: extract glyphs and measure ═══
print("[1/3] Extracting glyphs from image...")
arr = np.array(Image.open(IMG_PATH).convert('L'))
_, bw = cv2.threshold(arr, 200, 255, cv2.THRESH_BINARY_INV)

row_proj = bw.sum(axis=1); in_row = row_proj > 100
rs, re_ = [], []; prev = False
for y, v in enumerate(in_row):
    if v and not prev: rs.append(y)
    if not v and prev: re_.append(y)
    prev = v
if prev: re_.append(len(in_row))
assert len(rs) == len(ROWS), f"Row count mismatch: found {len(rs)}, expected {len(ROWS)}"

def tight(region):
    ys = np.where(region.sum(axis=1) > 0)[0]
    xs = np.where(region.sum(axis=0) > 0)[0]
    return (ys[0], ys[-1]+1, xs[0], xs[-1]+1) if len(ys) and len(xs) else None

records = []
for ri, (ys, ye) in enumerate(zip(rs, re_)):
    col_proj = bw[ys:ye, :].sum(axis=0); in_col = col_proj > 10
    cs, ce = [], []; prev = False
    for x, v in enumerate(in_col):
        if v and not prev: cs.append(x)
        if not v and prev: ce.append(x)
        prev = v
    if prev: ce.append(bw.shape[1])
    merged = []
    if cs:
        a, b = cs[0], ce[0]
        for s, e in zip(cs[1:], ce[1:]):
            if s - b < 15: b = e
            else: merged.append((a, b)); a, b = s, e
        merged.append((a, b))
    assert len(merged) == len(ROWS[ri]), \
        f"Row {ri+1}: found {len(merged)} characters, expected {len(ROWS[ri])}"
    for (c0, c1), ch in zip(merged, ROWS[ri]):
        bb = tight(bw[ys:ye, c0:c1])
        if bb is None: continue
        t, b, l, r = bb
        records.append({'ch':ch,'name':GLYPH_NAMES[ch],'row':ri,
                        'x0':c0+l,'x1':c0+r,'top':ys+t,'bot':ys+b})

# Per-row baseline, then one global scale factor
row_base = {}
for ri in range(len(ROWS)):
    recs = [g for g in records if g['row']==ri]
    nd = [g['bot'] for g in recs if g['ch'] not in DESCENDER_CHARS]
    row_base[ri] = float(np.median(nd if nd else [g['bot'] for g in recs]))
cap_recs = [g for g in records if g['row'] in (0,1)]
cap_px = float(np.median([row_base[g['row']]-g['top'] for g in cap_recs]))
SCALE = CAP_TARGET / cap_px
print(f"      cap height={cap_px:.0f}px, scale={SCALE:.3f}")

def crop_svg(crop):
    cnts, _ = cv2.findContours(crop, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_TC89_KCOS)
    if not cnts: return None, 0, 0
    h, w = crop.shape; paths = []
    for cnt in cnts:
        pts = cv2.approxPolyDP(cnt, 0.5, True).reshape(-1, 2)
        if len(pts) < 3: continue
        d = f'M {pts[0][0]},{pts[0][1]}' + ''.join(f' L {p[0]},{p[1]}' for p in pts[1:]) + ' Z'
        paths.append(d)
    if not paths: return None, 0, 0
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}"><path d="{" ".join(paths)}"/></svg>', w, h

glyph_data = {}
for g in records:
    crop = bw[g['top']:g['bot'], g['x0']:g['x1']]
    svg, w, h = crop_svg(crop)
    if svg is None: continue
    glyph_data[g['name']] = {'svg': svg, 'w': w, 'h': h,
                             'above_px': row_base[g['row']] - g['top']}
print(f"      extracted {len(glyph_data)} glyphs")

# ═══ Step 2: build glyph outlines ═══
print("[2/3] Building font...")
def build_glyph(gd):
    above_units = gd['above_px'] * SCALE
    rec = RecordingPen()
    SVGPath.fromstring(gd['svg'].encode('utf-8')).draw(rec)
    pen = TTGlyphPen(None)
    cu2qu = Cu2QuPen(TransformPen(pen, (SCALE,0,0,-SCALE,SIDE_BEARING,above_units)), 1.0)
    rec.replay(cu2qu)
    advance = int(gd['w'] * SCALE) + 2 * SIDE_BEARING
    return pen.glyph(), advance

f = TTFont(BASE_FONT)
for t in ['glyf','hmtx','cmap','hhea','OS/2','head','post','maxp','name','loca']:
    _ = f[t]

new_glyphs  = {'.notdef': f['glyf'].glyphs['.notdef'], 'space': TTGlyphPen(None).glyph()}
new_metrics = {'.notdef': (500, 0), 'space': (int(CAP_TARGET*0.4), 0)}
new_cmap    = {0x20: 'space'}

for gname, gd in sorted(glyph_data.items()):
    uni = glyph_to_unicode(gname)
    if uni is None: continue
    glyph, adv = build_glyph(gd)
    new_glyphs[gname]  = glyph
    new_metrics[gname] = (adv, 0)
    new_cmap[uni] = gname

# glyphOrder must match the physical key order of glyf, or characters get swapped
order = list(new_glyphs.keys())
f['glyf'].glyphs = new_glyphs
f['glyf'].glyphOrder = order
f.setGlyphOrder(order)
f['hmtx'].metrics = new_metrics

# post 2.0 persists glyph names; 3.0 drops them on reopen
f['post'].formatType = 2.0
f['post'].extraNames = []
f['post'].mapping = {}
f['post'].glyphOrder = order

# Rebuild cmap from scratch; the existing table object caches and silently drops new glyphs
cmap = newTable('cmap'); cmap.tableVersion = 0
def mksub(pid, eid):
    s = CmapSubtable.getSubtableClass(4)(4)
    s.platformID, s.platEncID, s.format, s.language = pid, eid, 4, 0
    s.cmap = dict(new_cmap)
    return s
cmap.tables = [mksub(0,3), mksub(3,1)]
f['cmap'] = cmap

f['hhea'].ascent = ASCENDER; f['hhea'].descent = DESCENDER
o = f['OS/2']
o.sTypoAscender=CAP_TARGET; o.sTypoDescender=DESCENDER
o.usWinAscent=ASCENDER; o.usWinDescent=abs(DESCENDER)
o.sxHeight=int(CAP_TARGET*0.564); o.sCapHeight=CAP_TARGET

for nr in f['name'].names:
    upd = {1:FONT_NAME, 3:f'{FONT_NAME} Regular', 4:FONT_NAME,
           6:FONT_NAME.replace(' ','')+'-Regular'}
    if nr.nameID in upd:
        nr.string = upd[nr.nameID].encode('utf-16-be')

# ═══ Step 3: save and verify ═══
print("[3/3] Saving font...")
if os.path.exists(OUTPUT_TTF):
    try: os.remove(OUTPUT_TTF)
    except: pass
f.save(OUTPUT_TTF)

print(f"\n{'='*50}")
print(f"  Done. Font: {FONT_NAME}")
print(f"  Glyphs: {len(order)}")
print(f"  Output: {OUTPUT_TTF}")
try:
    import ctypes
    ok = ctypes.windll.gdi32.AddFontResourceW(OUTPUT_TTF)
    print(f"  Windows check: {'OK' if ok else 'FAILED'}")
except Exception:
    pass
print(f"{'='*50}")
print("  Double-click the TTF to install.")
