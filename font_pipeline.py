# -*- coding: utf-8 -*-
"""
========================================================================
  Font Pipeline
========================================================================
Turns one order into a finished, deliverable font package.

Input : orders/<order>/source.png   (7-row lettering sheet, black on white)
        orders/<order>/config.txt   (optional: font_name= / preview_text=)

Output: orders/<order>/out/
          <FontName>.ttf          installable font
          preview_watermark.png   send to client before payment
          preview_clean.png       send after payment
          delivery/               TTF + preview + INSTALL.txt + LICENSE.txt
          <order>_delivery.zip    the package to hand over

Usage : python font_pipeline.py <order>
========================================================================
"""
import os, sys, json, zipfile, shutil, datetime
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import cv2
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.svgLib import SVGPath

BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
ORDERS_ROOT = os.path.join(BASE_DIR, 'orders')
SETTINGS    = os.path.join(BASE_DIR, 'settings.json')
BASE_FONT   = os.path.join(BASE_DIR, 'template.ttf')   # skeleton font, see README

# Store name appears in the preview watermark and the license note.
# Written by the GUI into settings.json; falls back to this default.
STORE_NAME = 'Your Studio'
if os.path.exists(SETTINGS):
    try:
        with open(SETTINGS, encoding='utf-8') as fp:
            STORE_NAME = json.load(fp).get('store_name', STORE_NAME)
    except Exception:
        pass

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

# ═══════════ Engine: image -> TTF ═══════════
def build_font(img_path, font_name, output_ttf):
    print("  [1/3] Extracting glyphs from image...")
    arr = np.array(Image.open(img_path).convert('L'))
    _, bw = cv2.threshold(arr, 200, 255, cv2.THRESH_BINARY_INV)

    row_proj = bw.sum(axis=1); in_row = row_proj > 100
    rs, re_ = [], []; prev = False
    for y, v in enumerate(in_row):
        if v and not prev: rs.append(y)
        if not v and prev: re_.append(y)
        prev = v
    if prev: re_.append(len(in_row))
    assert len(rs) == len(ROWS), \
        f"Row count mismatch: found {len(rs)}, expected {len(ROWS)}. " \
        f"Check the sheet is 7 rows, black on white, with blank space between rows."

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
            f"Row {ri+1}: found {len(merged)} characters, expected {len(ROWS[ri])}. " \
            f"Characters are probably touching or spaced too tightly."
        for (c0, c1), ch in zip(merged, ROWS[ri]):
            bb = tight(bw[ys:ye, c0:c1])
            if bb is None: continue
            t, b, l, r = bb
            records.append({'ch':ch,'name':GLYPH_NAMES[ch],'row':ri,
                            'x0':c0+l,'x1':c0+r,'top':ys+t,'bot':ys+b})

    # Per-row baseline, then one global scale factor for the whole sheet
    row_base = {}
    for ri in range(len(ROWS)):
        recs = [g for g in records if g['row']==ri]
        nd = [g['bot'] for g in recs if g['ch'] not in DESCENDER_CHARS]
        row_base[ri] = float(np.median(nd if nd else [g['bot'] for g in recs]))
    cap_recs = [g for g in records if g['row'] in (0,1)]
    cap_px = float(np.median([row_base[g['row']]-g['top'] for g in cap_recs]))
    SCALE = CAP_TARGET / cap_px
    print(f"        cap height={cap_px:.0f}px, scale={SCALE:.3f}")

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
    print(f"        extracted {len(glyph_data)} glyphs")

    print("  [2/3] Building font...")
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
        upd = {1:font_name, 3:f'{font_name} Regular', 4:font_name,
               6:font_name.replace(' ','')+'-Regular'}
        if nr.nameID in upd:
            nr.string = upd[nr.nameID].encode('utf-16-be')

    print("  [3/3] Saving font...")
    if os.path.exists(output_ttf):
        try: os.remove(output_ttf)
        except: pass
    f.save(output_ttf)
    return len(order)

# ═══════════ Previews: clean + watermarked ═══════════
def render_preview(ttf_path, font_name, sample_text, out_clean, out_wm):
    W, H = 1400, 1000
    img = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(img)
    big   = ImageFont.truetype(ttf_path, 150)
    small = ImageFont.truetype(ttf_path, 90)
    label = ImageFont.truetype(ttf_path, 60)
    lines = [
        (label, font_name),
        (big,   'Aa Bb Cc'),
        (small, 'ABCDEFGHIJKLM'),
        (small, 'NOPQRSTUVWXYZ'),
        (small, 'abcdefghijklmnopqrstuvwxyz'),
        (small, '0123456789  & ? ! @ #'),
        (big,   sample_text),
    ]
    y = 70
    for fnt, txt in lines:
        d.text((80, y), txt, fill=(20, 20, 20), font=fnt)
        bbox = d.textbbox((0, 0), txt, font=fnt)
        y += (bbox[3] - bbox[1]) + 55
    img.save(out_clean)

    # Watermarked copy: translucent diagonal tiling over the clean render
    wm_layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wm_layer)
    try:
        wm_font = ImageFont.truetype('arial.ttf', 46)
    except Exception:
        wm_font = ImageFont.load_default()
    mark = f'  PREVIEW - delivered after payment - {STORE_NAME}  '
    for row in range(-2, 14):
        for col in range(-2, 6):
            wd.text((col * 360 - 100, row * 110), mark, font=wm_font, fill=(150, 150, 150, 70))
    wm_layer = wm_layer.rotate(30, expand=False)
    Image.alpha_composite(img.convert('RGBA'), wm_layer).convert('RGB').save(out_wm)

# ═══════════ Delivery package ═══════════
def make_delivery(ttf_path, clean_preview, font_name, out_dir, order_name):
    today = datetime.date.today().isoformat()
    install_txt = (
        f"{font_name} - Installation\n\n"
        "Windows: right-click the .ttf file and choose Install\n"
        "         (or double-click it, then click Install).\n"
        "macOS:   double-click the .ttf file, then click Install Font.\n\n"
        "Once installed, search for the font name in the font list of\n"
        "Word, Photoshop, Illustrator, PowerPoint, etc.\n\n"
        "If the font does not show up, restart that application to\n"
        "refresh its font list.\n"
    )
    license_txt = (
        f"{font_name} - License\n\n"
        f"Licensor:      {STORE_NAME}\n"
        f"Delivery date: {today}\n"
        f"Order:         {order_name}\n\n"
        "This font was custom-built from lettering artwork supplied by the client.\n"
        "Ownership is as agreed between the parties.\n"
        "Scope of use is as agreed between the parties; by default the font may be\n"
        "used commercially for this brand's own design materials.\n"
        "The font source file itself may not be resold without prior agreement.\n"
    )
    pkg_dir = os.path.join(out_dir, 'delivery')
    os.makedirs(pkg_dir, exist_ok=True)
    shutil.copy(ttf_path, os.path.join(pkg_dir, os.path.basename(ttf_path)))
    shutil.copy(clean_preview, os.path.join(pkg_dir, 'preview.png'))
    with open(os.path.join(pkg_dir, 'INSTALL.txt'), 'w', encoding='utf-8') as fp:
        fp.write(install_txt)
    with open(os.path.join(pkg_dir, 'LICENSE.txt'), 'w', encoding='utf-8') as fp:
        fp.write(license_txt)
    zip_path = os.path.join(out_dir, f'{order_name}_delivery.zip')
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(pkg_dir):
            for name in files:
                fp = os.path.join(root, name)
                zf.write(fp, os.path.relpath(fp, pkg_dir))
    return zip_path

# ═══════════ Main ═══════════
def run(order_name):
    order_dir = os.path.join(ORDERS_ROOT, order_name)
    src = os.path.join(order_dir, 'source.png')
    if not os.path.exists(src):
        print(f"[error] Image not found: {src}\n"
              f"        Put the client's lettering sheet in the order folder as source.png")
        return 1
    if not os.path.exists(BASE_FONT):
        print(f"[error] Template font not found: {BASE_FONT}\n"
              f"        See README: a known-installable TTF is required as the skeleton.")
        return 1

    font_name, sample_text = order_name, 'Hello World'
    cfg = os.path.join(order_dir, 'config.txt')
    if os.path.exists(cfg):
        for line in open(cfg, encoding='utf-8'):
            if '=' in line:
                k, v = (p.strip() for p in line.split('=', 1))
                if k == 'font_name':   font_name = v
                if k == 'preview_text': sample_text = v

    out_dir = os.path.join(order_dir, 'out')
    os.makedirs(out_dir, exist_ok=True)
    ttf = os.path.join(out_dir, font_name.replace(' ', '') + '.ttf')

    print(f"\n{'='*56}\n  Order: {order_name}   Font: {font_name}\n{'='*56}")
    n = build_font(src, font_name, ttf)
    clean = os.path.join(out_dir, 'preview_clean.png')
    wm    = os.path.join(out_dir, 'preview_watermark.png')
    render_preview(ttf, font_name, sample_text, clean, wm)
    zip_path = make_delivery(ttf, clean, font_name, out_dir, order_name)

    print(f"\n{'='*56}")
    print(f"  Done. {n} glyphs.")
    print(f"  Send before payment: {wm}")
    print(f"  Send after payment:")
    print(f"     - clean preview: {clean}")
    print(f"     - delivery zip:  {zip_path}")
    print(f"{'='*56}")
    return 0

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("Usage: python font_pipeline.py <order>")
        print(f"Orders root: {ORDERS_ROOT}")
        sys.exit(1)
    sys.exit(run(sys.argv[1]))
