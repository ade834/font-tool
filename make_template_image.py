# -*- coding: utf-8 -*-
"""
Generates the two template images:

  template_reference.png    clean 7-row sheet in the exact layout the pipeline
                            expects; also doubles as a self-test input
  client_template_guide.png the same sheet wrapped in written instructions,
                            ready to send straight to a client

Usage: python make_template_image.py
"""
import os, sys
try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.abspath(__file__))
ROWS = [
    'ABCDEFGHIJKLMN', 'OPQRSTUVWXYZ',
    'abcdefghijklmn', 'opqrstuvwxyz',
    '0123456789',
    '~!@#$%^&*()_+-',
    '={}[]|\\:;"\'<>,.?/',
]

HAND_FONT  = r'C:\Windows\Fonts\segoepr.ttf'   # handwriting-style face, for the demo sheet
TITLE_FONT = r'C:\Windows\Fonts\arialbd.ttf'
BODY_FONT  = r'C:\Windows\Fonts\arial.ttf'

CHAR_SIZE = 110    # glyph size
CHAR_GAP  = 55     # gap between characters; must stay above 15px, the pipeline splits on gaps
ROW_GAP   = 70     # blank space between rows
MARGIN    = 80

def render_clean_sample():
    """Draw the 7-row sheet, black on white."""
    fnt = ImageFont.truetype(HAND_FONT, CHAR_SIZE)
    probe = ImageDraw.Draw(Image.new('L', (10, 10)))

    row_layouts, max_w = [], 0
    for row in ROWS:
        xs, x = [], 0
        row_top, row_bot = 10**9, -10**9
        for ch in row:
            bb = probe.textbbox((0, 0), ch, font=fnt)
            w = max(bb[2] - bb[0], 18)
            xs.append((ch, x, bb))
            x += w + CHAR_GAP
            row_top = min(row_top, bb[1]); row_bot = max(row_bot, bb[3])
        row_layouts.append((xs, row_top, row_bot))
        max_w = max(max_w, x - CHAR_GAP)

    W = max_w + 2 * MARGIN
    H = sum(b - t for _, t, b in row_layouts) + ROW_GAP * (len(ROWS) - 1) + 2 * MARGIN
    img = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(img)

    y = MARGIN
    for xs, top, bot in row_layouts:
        for ch, x, bb in xs:
            d.text((MARGIN + x - bb[0], y - top), ch, fill='black', font=fnt)
        y += (bot - top) + ROW_GAP
    return img

def render_client_guide(sample_img):
    """Wrap the clean sheet in instructions, ready to send to a client."""
    title_f = ImageFont.truetype(TITLE_FONT, 58)
    body_f  = ImageFont.truetype(BODY_FONT, 38)
    note_f  = ImageFont.truetype(BODY_FONT, 32)

    instructions = [
        '1. Write all 7 rows in this order: two rows of capitals, two of lowercase,',
        '     one of numbers, two of symbols.',
        '2. Black ink on white paper (or black on white on a tablet). Keep it crisp.',
        '3. Leave a clear gap between characters and blank space between rows.',
        '     Letters must not touch each other.',
        '4. Photograph it straight on, evenly lit, no shadows. 2000px wide or more.',
        '5. Write every character. Anything you skip cannot be typed in the font.',
    ]

    pad = 80
    target_w = 2000
    scale = (target_w - 2 * pad) / sample_img.width
    sm = sample_img.resize((int(sample_img.width * scale), int(sample_img.height * scale)),
                           Image.LANCZOS)

    line_h = 56
    head_h = pad + 84 + 40 + len(instructions) * line_h + 50
    W, H = target_w, head_h + sm.height + pad + 70
    img = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(img)

    d.text((pad, pad), 'Custom Font - Lettering Template', fill=(20, 20, 20), font=title_f)
    d.line([(pad, pad + 86), (W - pad, pad + 86)], fill=(200, 60, 60), width=4)
    y = pad + 114
    for line in instructions:
        d.text((pad, y), line, fill=(40, 40, 40), font=body_f)
        y += line_h

    sy = head_h
    img.paste(sm, (pad, sy))
    d.rectangle([(pad - 6, sy - 6), (pad + sm.width + 6, sy + sm.height + 6)],
                outline=(200, 60, 60), width=4)
    d.text((pad, sy + sm.height + 24),
           'Reference only - use your own handwriting, it does not need to match this.',
           fill=(200, 60, 60), font=note_f)
    return img

if __name__ == '__main__':
    clean = render_clean_sample()
    p1 = os.path.join(BASE, 'template_reference.png')
    clean.save(p1)
    print(f'wrote {p1}  ({clean.width}x{clean.height})')

    guide = render_client_guide(clean)
    p2 = os.path.join(BASE, 'client_template_guide.png')
    guide.save(p2)
    print(f'wrote {p2}  ({guide.width}x{guide.height})')
