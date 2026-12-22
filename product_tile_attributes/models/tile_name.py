# -*- coding: utf-8 -*-
"""Plain-Python helpers for tile names (no Odoo imports, easy to test).

Name format:  <design> - <size> - <thickness> - <origin>
              Adresia - 120x240 - 9mm - Turkey
Parts that are not filled in are left out:  Adresia - 120x240
"""
import re

SEP = ' - '

_NUM = r'\d+(?:\.\d+)?'
# 60x120, 60X120, 60 x 120, 163.5x323 (cm); "1200x2700x6mm" keeps the
# trailing "x" with the size so "6mm" is read as the thickness.
SIZE_RE = re.compile(
    r'(?<![\d.])(%s)\s*[xX\u00d7*]\s*(%s)(?![\d.])(?:\s*cm\b)?'
    r'(?:\s*[xX\u00d7*](?=\s*%s\s*mm))?' % (_NUM, _NUM, _NUM), re.I)
# "9mm"; also "9m" at the very end of a name (typo seen in real names).
THICKNESS_RE = re.compile(r'(?<![\d.])(%s)\s*(?:mm\b|m$)' % _NUM, re.I)
# A size followed by a long text is a description, not a tile name
# ("Supply and installation 15x45 slim aluminium profile for ...").
MAX_WORDS_AFTER = 3


def _num(value):
    return ('%.2f' % float(value)).rstrip('0').rstrip('.')


def size_from_numbers(a, b):
    """Normalised size text in cm: 60x120; 1200x2700 (mm) -> 120x270."""
    a, b = float(a), float(b)
    if a >= 500 and b >= 500:  # written in millimetres
        a, b = a / 10, b / 10
    return '%sx%s' % (_num(a), _num(b))


def normalize_size(text):
    """'120X280 ' -> '120x280'. Text that is not a size is only trimmed."""
    text = (text or '').strip()
    m = SIZE_RE.search(text)
    if m and not text[:m.start()].strip() and not text[m.end():].strip():
        return size_from_numbers(m.group(1), m.group(2))
    return text


def size_area(text):
    """SQM of one piece: '120x280' -> 1.2 x 2.8 = 3.36. 0.0 if not a size."""
    m = SIZE_RE.search(normalize_size(text) or '')
    if not m:
        return 0.0
    return round(float(m.group(1)) * float(m.group(2)) / 10000.0, 4)


def normalize_thickness(text):
    """'9MM', '9.0 mm', '9' -> '9mm'. Other text is only trimmed."""
    text = (text or '').strip()
    m = re.fullmatch(r'(%s)\s*(?:mm)?' % _NUM, text, re.I)
    return '%smm' % _num(m.group(1)) if m else text


def thickness_value(text):
    m = re.fullmatch(r'(%s)\s*mm' % _NUM, normalize_thickness(text), re.I)
    return float(m.group(1)) if m else 0.0


def parse_name(name):
    """Read an existing product name.

    Returns (design, size, thickness); size / thickness are None when the
    name does not contain one.
        'Adresia Walnut-60x120-20mm'           -> ('Adresia Walnut', '60x120', '20mm')
        'ONICE REAL RUBBY FEATHER (120X240)-9MM' -> ('ONICE REAL RUBBY FEATHER', '120x240', '9mm')
        'Portland Cream 1200x2700x6mm'          -> ('Portland Cream', '120x270', '6mm')
    """
    name = name or ''
    size = thickness = None
    spans = []
    m = SIZE_RE.search(name)
    if m:
        size = size_from_numbers(m.group(1), m.group(2))
        spans.append(m.span())
    for t in THICKNESS_RE.finditer(name):
        if m and t.start() < m.end() and t.end() > m.start():
            continue
        if thickness is None:
            thickness = '%smm' % _num(t.group(1))
        spans.append(t.span())
    if size is None and thickness is None:
        return name.strip(), None, None
    after = name[max(end for _s, end in spans):]
    if len(re.findall(r'\w+', after)) > MAX_WORDS_AFTER:
        return name.strip(), None, None
    design = name
    for start, end in sorted(spans, reverse=True):
        design = design[:start] + ' ' + design[end:]
    design = re.sub(r'\(\s*\)', ' ', design)                 # "( )" left behind
    design = re.sub(r'(\s*[-_,]\s*){2,}', SEP, design)       # "--", "-," ...
    design = re.sub(r'\s+', ' ', design).strip(' -_,')
    return design, size, thickness


def strip_parts(name, known):
    """Remove trailing ' - <size/thickness/origin>' parts.

    `known` holds the lower-case names of all sizes, thicknesses and origins.
    'Adresia - 120x240 - 9mm - Turkey' -> 'Adresia'
    """
    # Only a dash with spaces around it is the separator ("Gold-Lux" stays).
    parts = re.split(r'\s+-\s+', (name or '').strip())
    copy_mark = ''
    while len(parts) > 1:
        last = parts[-1].strip()
        # Odoo's Duplicate adds "(copy)" at the end: "... - Turkey (copy)".
        # It belongs to the design: "Adresia (copy) - ... - Turkey".
        mark = re.match(r'^(.*\S)\s*(\([^()]*\))$', last)
        if last.lower() in known:
            parts.pop()
        elif mark and mark.group(1).lower() in known:
            copy_mark = ' ' + mark.group(2) + copy_mark
            parts.pop()
        else:
            break
    return SEP.join(p.strip() for p in parts).strip() + copy_mark


def build_name(design, size=None, thickness=None, origin=None):
    return SEP.join(p for p in ((design or '').strip(), size, thickness, origin) if p)
