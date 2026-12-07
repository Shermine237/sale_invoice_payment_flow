# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sipf_auto_send = fields.Boolean(
        related='company_id.sipf_auto_send',
        readonly=False,
        string="Automatically send order, invoice and receipt",
    )
