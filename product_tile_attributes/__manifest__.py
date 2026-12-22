# -*- coding: utf-8 -*-
{
    'name': 'Tile Size, Thickness, Origin and Brand',
    'version': '20.0.1.1.1',
    'category': 'Sales',
    'summary': 'Build the product name from Size / Thickness / Origin and report sales by them.',
    'description': """
Tile Size, Thickness and Origin
===============================
On the product form, under the name, pick **Size**, **Thickness** and
**Origin** from lists. The product name is built from them:

    Name: Adresia   Size: 120x240   Thickness: 9mm   Origin: Turkey
    -> Adresia - 120x240 - 9mm - Turkey

Parts left empty are left out of the name; changing one rebuilds the name.
Products that have none of them (sanitary ware, services) are not touched.

* **Brand** is a separate field for every product (tiles, sanitary ware...). It
  is not part of the name.
* **SQM per Piece** is filled in from the size for products sold in SQM
  (120x280 cm = 1.2 x 2.8 = 3.36).
* **Lists**: Sales > Configuration > Tiles > Sizes / Thicknesses /
  Origins / Brands.
* **Reports**: Sales Analysis and Invoices Analysis can be filtered and grouped
  by Design, Size, Thickness, Origin and Brand. Sales > Reporting > Brands
  opens the sales per brand.
* **Existing products**: on install, size and thickness are read from the
  current names ("Adresia Walnut-60x120-20mm" -> "Adresia Walnut - 60x120 -
  20mm"). Later on, select products > Actions > Read Size / Thickness from
  Name does the same.
* The Community <-> Enterprise connector syncs the four fields (install the
  module on both databases).
""",
    'author': 'amp Data Solutions',
    'license': 'LGPL-3',
    'depends': ['sale', 'account', 'sale_box_rounding'],
    'data': [
        'security/ir.access.csv',
        'data/tile_lists.xml',
        'views/tile_lists_views.xml',
        'views/product_views.xml',
        'views/report_views.xml',
    ],
    'post_init_hook': '_post_init_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}
