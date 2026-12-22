# -*- coding: utf-8 -*-
{
    'name': 'Sale Box Rounding (SQM / Pieces / Boxes)',
    'version': '20.0.1.3.0',
    'category': 'Sales',
    'summary': 'Sell by SQM, Pcs or Box; round up to whole boxes or allow loose pieces.',
    'description': """
Sale Box Rounding
=================
Products carry two conversion factors:

* **SQM per Piece**   - area of one piece (e.g. 0.72)
* **Pieces per Box**  - number of pieces in one box (e.g. 2)

By default lines are sold in SQM. On every Quotation / Sales Order line
the quantity is rounded UP to a whole number of boxes, and two extra columns
(Pieces, Boxes) are shown:

    SQM per Box = SQM per Piece x Pieces per Box      (0.72 x 2 = 1.44)
    Boxes       = ceil(Qty SQM / SQM per Box)         (50 / 1.44 = 34.72 -> 35)
    Pieces      = Boxes x Pieces per Box              (35 x 2 = 70)
    Qty SQM     = Boxes x SQM per Box                 (35 x 1.44 = 50.40)

Typing Pcs or Boxes instead of SQM works too; the other two columns follow:

* SQM per Piece + Pieces per Box: everything rounds up to whole boxes.
* SQM per Piece only (no box size): rounds up to whole pieces, no boxes.
* Sold in Units with Pieces per Box: 1 piece = 1 unit, whole boxes.

**Sell by** (SQM / Pcs / Box, default on the product, editable per line): the
quantity, unit price and total follow it, on the invoice too. Deliveries and
stock stay in the product's own unit. Behind it are real "Pcs" / "Box" units of
measure, one per piece / box size, created automatically.

**Full Boxes Only** (product, default on): switch it off for products sold loose
or cut (skirting): 3 or 0.5 pieces are then kept exactly as typed.

Products without a piece size, and lines in any other unit of measure, are
left completely untouched.
""",
    'author': 'amp Data Solutions',
    'license': 'LGPL-3',
    'depends': ['sale'],
    'data': [
        'data/uom_group.xml',
        'views/product_views.xml',
        'views/sale_order_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'sale_box_rounding/static/src/js/box_sell_by_field.js',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
