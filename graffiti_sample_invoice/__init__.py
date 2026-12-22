from . import models


def _post_init_hook(env):
    env['account.journal']._create_sample_journals()
