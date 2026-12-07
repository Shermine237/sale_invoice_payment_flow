# -*- coding: utf-8 -*-

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    sipf_auto_send = fields.Boolean(
        string="Automatically send order, invoice and receipt",
        default=True,
        help=(
            "When a quotation is confirmed, email the customer the sales order, "
            "the unpaid invoice and the payment link. "
            "Once the invoice is paid, email the receipt and the paid invoice."
        ),
    )
