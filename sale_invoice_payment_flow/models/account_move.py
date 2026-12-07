# -*- coding: utf-8 -*-

import logging

from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

_logger = logging.getLogger(__name__)

PAID_TEMPLATE = 'sale_invoice_payment_flow.mail_template_payment_receipt'


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'sipf.mail.mixin']

    sipf_paid_mail_sent = fields.Boolean(
        string="Paid invoice and receipt sent",
        copy=False,
        readonly=True,
        tracking=True,
    )

    def _invoice_paid_hook(self):
        super()._invoice_paid_hook()
        if self.env.context.get('sipf_defer_paid_mail') or self.env.context.get('skip_sipf_mail'):
            return
        self._sipf_send_paid_documents()

    def action_sipf_send_paid_documents(self):
        """Resend the paid invoice and the payment receipt."""
        blocked = self.filtered(
            lambda move: (
                move.move_type != 'out_invoice'
                or move.state != 'posted'
                or move.payment_state not in ('paid', 'in_payment')
            )
        )
        if blocked:
            raise UserError(_("Only a paid customer invoice can be resent."))
        self._sipf_send_paid_documents(force=True)
        return True

    def _sipf_send_paid_documents(self, force=False, extra_attachments=None):
        extra_attachments = extra_attachments or self.env['ir.attachment']
        sent_any = False
        for invoice in self:
            invoice = invoice.sudo().with_company(invoice.company_id)
            if invoice.move_type != 'out_invoice' or invoice.state != 'posted':
                continue
            if invoice.payment_state not in ('paid', 'in_payment'):
                continue
            if not force and not invoice.company_id.sipf_auto_send:
                continue
            if invoice.sipf_paid_mail_sent and not force:
                continue
            if invoice._sipf_send_paid_pack(extra_attachments):
                invoice.sipf_paid_mail_sent = True
                sent_any = True
                extra_attachments = self.env['ir.attachment']
        return sent_any

    def _sipf_send_paid_pack(self, extra_attachments):
        self.ensure_one()
        files = [
            self._sipf_render_pdf(
                'account.account_invoices',
                'account.report_invoice_with_payments',
                self.ids,
                self._sipf_pdf_name('Paid_invoice', self.name),
            ),
        ]
        for payment in self._get_reconciled_payments():
            files.append(self._sipf_render_pdf(
                'account.action_report_payment_receipt',
                'account.report_payment_receipt',
                payment.ids,
                self._sipf_pdf_name('Payment_receipt', payment.name),
            ))
        attachments = extra_attachments | self._sipf_store_pdfs(files)
        return self._sipf_deliver(PAID_TEMPLATE, self._sipf_customer(), attachments)

    def get_sipf_payment_url(self):
        """Portal link that opens payment for this invoice."""
        self.ensure_one()
        link = False
        try:
            link = self._get_portal_payment_link()
        except Exception:
            _logger.exception("SIPF payment link failed for invoice %s", self.id)
        if link:
            return link
        return self.get_portal_url(query_string='&payment=True', anchor='portal_pay')

    def get_sipf_paid_summary_html(self):
        """Reconciled payments, inserted into the receipt email."""
        self.ensure_one()
        items = []
        for payment in self._get_reconciled_payments():
            amount = formatLang(self.env, payment.amount, currency_obj=payment.currency_id)
            label = '%s - %s' % (payment.name or payment.display_name, amount)
            items.append(Markup('<li>%s</li>') % escape(label))
        if not items:
            return Markup('')
        return Markup('<ul>%s</ul>') % Markup('').join(items)
