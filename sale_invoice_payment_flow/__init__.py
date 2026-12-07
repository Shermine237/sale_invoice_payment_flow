# -*- coding: utf-8 -*-

from . import models


def post_init_hook(env):
    """Enable the flow on existing companies and turn on portal invoice payment."""
    env['res.company'].sudo().search([('sipf_auto_send', '=', False)]).write({
        'sipf_auto_send': True,
    })
    env['ir.config_parameter'].sudo().set_param(
        'account_payment.enable_portal_payment',
        'True',
    )
