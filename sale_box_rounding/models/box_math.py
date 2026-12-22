# -*- coding: utf-8 -*-
"""Pure conversion maths (no Odoo imports, so it is trivially testable)."""
import math

RATIO_DIGITS = 6  # absorbs float noise, e.g. 50.4 / 1.44 = 35.00000000000001


def _ceil_ratio(numerator, denominator):
    return int(math.ceil(round(numerator / denominator, RATIO_DIGITS)))


def _ceil_qty_ratio(qty, denominator, qty_digits):
    """Like _ceil_ratio, for a quantity that was itself rounded to
    `qty_digits`: 3 pieces of 0.333 = 0.999, stored as 1.00, must still give
    3 pieces (not 4) when the line is re-read."""
    tolerance = 0.5 * 10 ** -qty_digits if qty_digits is not None else 0.0
    return max(_ceil_ratio(qty - tolerance, denominator), 0)


def _ceil(value):
    return max(int(math.ceil(round(value, RATIO_DIGITS))), 0)


def box_area(sqm_per_piece, pieces_per_box):
    return (sqm_per_piece or 0.0) * (pieces_per_box or 0)


def can_convert(sqm_per_piece, pieces_per_box):
    """Pieces <-> quantity works as soon as one piece has a known size."""
    return (sqm_per_piece or 0.0) > 0


def can_use_boxes(sqm_per_piece, pieces_per_box):
    return can_convert(sqm_per_piece, pieces_per_box) and (pieces_per_box or 0) > 0


def normalize(driver, value, sqm_per_piece, pieces_per_box, qty_digits=2):
    """Return {'qty', 'boxes', 'pieces'} for the field the user just changed.

    driver: 'qty' (product unit, normally SQM), 'boxes' or 'pieces'.

    * Both factors known: everything is rounded UP to whole boxes.
    * Only the piece size known (no box size): rounded UP to whole pieces,
      boxes stay 0.

    Returns None when nothing can be converted (no piece size, typing boxes
    on a product without a box size, or a negative quantity, e.g. a return).
    """
    if not can_convert(sqm_per_piece, pieces_per_box):
        return None
    value = value or 0.0
    if value < 0:
        return None
    if can_use_boxes(sqm_per_piece, pieces_per_box):
        area = box_area(sqm_per_piece, pieces_per_box)
        if driver == 'qty':
            boxes = _ceil_qty_ratio(value, area, qty_digits) if value > 0 else 0
        elif driver == 'boxes':
            boxes = _ceil(value)
        elif driver == 'pieces':
            boxes = _ceil_ratio(value, pieces_per_box) if value > 0 else 0
        else:
            raise ValueError(driver)
        return {
            'qty': round(boxes * area, qty_digits),
            'boxes': boxes,
            'pieces': boxes * pieces_per_box,
        }
    # Piece size only: no boxes to round to.
    if driver == 'qty':
        pieces = _ceil_qty_ratio(value, sqm_per_piece, qty_digits) if value > 0 else 0
    elif driver == 'pieces':
        pieces = _ceil(value)
    elif driver == 'boxes':
        return None
    else:
        raise ValueError(driver)
    return {
        'qty': round(pieces * sqm_per_piece, qty_digits),
        'boxes': 0,
        'pieces': pieces,
    }


def split(qty, sqm_per_piece, pieces_per_box, qty_digits=2):
    """(pieces, boxes) in `qty`, without rounding up to full boxes. A whole
    number of pieces is recognised although `qty` itself was rounded (3 pieces
    of 0.333 are stored as 1.00)."""
    pieces = qty / sqm_per_piece
    if round(round(pieces) * sqm_per_piece, qty_digits) == round(qty, qty_digits):
        pieces = round(pieces)
    pieces = round(pieces, 2)
    return pieces, round(pieces / pieces_per_box, 2) if pieces_per_box else 0


def compute(driver, value, sqm_per_piece, pieces_per_box, sell_by='sqm',
            full_boxes=True, qty_digits=2, pieces_hint=None):
    """Like `normalize`, for a line sold by 'sqm', 'pcs' or 'box'.

    'qty' is the area (product unit), 'sell_qty' the same amount in the unit
    the line is sold by. full_boxes=False keeps exactly what was typed (loose
    or cut pieces, e.g. skirting). `pieces_hint`: the pieces already on the
    line, kept when they still match the (rounded) quantity.
    """
    if not can_convert(sqm_per_piece, pieces_per_box):
        return None
    value = value or 0.0
    if value < 0:
        return None
    if driver == 'qty' and sell_by != 'sqm':
        driver = {'pcs': 'pieces', 'box': 'boxes'}[sell_by]
    if full_boxes:
        res = normalize(driver, value, sqm_per_piece, pieces_per_box, qty_digits)
        if not res:
            return None
    else:
        if driver == 'qty':
            pieces = value / sqm_per_piece
            if pieces_hint and round(pieces_hint * sqm_per_piece, qty_digits) == round(value, qty_digits):
                pieces = pieces_hint
        elif driver == 'boxes':
            if not pieces_per_box:
                return None
            pieces = value * pieces_per_box
        else:
            pieces = value
        res = {
            'qty': round(value if driver == 'qty' else pieces * sqm_per_piece, qty_digits),
            'pieces': round(pieces, 2),
            'boxes': round(pieces / pieces_per_box, 2) if pieces_per_box else 0,
        }
    res['sell_qty'] = {'sqm': res['qty'], 'pcs': res['pieces'], 'box': res['boxes']}[sell_by]
    return res
