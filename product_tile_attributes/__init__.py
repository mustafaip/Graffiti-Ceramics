# -*- coding: utf-8 -*-
from . import models


def _post_init_hook(env):
    """Existing products: read size and thickness from their names."""
    env['product.template']._tile_fill_from_names()
