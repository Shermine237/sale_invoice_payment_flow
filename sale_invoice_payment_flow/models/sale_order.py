# -*- coding: utf-8 -*-

import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

_logger = logging.getLogger(__name__)

ORDER_TEMPLATE = 'sale_invoice_payment_flow.mail_template_order_unpaid_invoice'


class SaleOrder(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'sipf.mail.mixin']

    sipf_order_invoice_mail_sent = fields.Boolean(
        string="Order and invoice sent",
        copy=False,
        readonly=True,
        tracking=True,
    )
    sipf_invoice_ordered_qty = fields.Boolean(
        string="Invoice ordered quantities",
        copy=False,
        help="Keeps this order invoiceable from the ordered quantity, including products set to delivered quantities.",
    )

    def action_confirm(self):
        if self.env.context.get('skip_sipf_mail'):
            return super().action_confirm()

        automated = self.filtered('company_id.sipf_auto_send')
        manual = self - automated
        result = True
        if manual:
            result = super(SaleOrder, manual).action_confirm()
        if automated:
            confirmed = super(
                SaleOrder,
                automated.with_context(send_email=False),
            ).action_confirm()
            automated._sipf_send_order_and_unpaid_invoice()
            if result is True:
                result = confirmed
        return result

    def action_sipf_send_order_invoice(self):
        """Resend the sales order, the unpaid invoice and the payment link."""
        if any(order.state != 'sale' for order in self):
            raise UserError(_("Only a confirmed sales order can be sent."))
        self._sipf_send_order_and_unpaid_invoice(force=True)
        return True

    def _sipf_send_order_and_unpaid_invoice(self, force=False):
        for order in self:
            order = order.sudo().with_company(order.company_id)
            if order.state != 'sale':
                continue
            if not force and not order.company_id.sipf_auto_send:
                continue
            if order.sipf_order_invoice_mail_sent and not force:
                continue

            invoices = order._sipf_ensure_customer_invoices()
            unpaid = invoices.filtered(
                lambda move: move.payment_state in ('not_paid', 'partial')
            )
            if unpaid:
                sent = order._sipf_send_unpaid_pack(unpaid)
            elif invoices:
                sent = order._sipf_send_already_paid_pack(invoices)
            else:
                order.message_post(
                    body=_(
                        "No document was sent: the order has no line that can be invoiced."
                    ),
                    subtype_xmlid='mail.mt_note',
                )
                _logger.info("SIPF skipped order %s: nothing to invoice", order.name)
                continue

            if sent:
                order.sipf_order_invoice_mail_sent = True

    def _sipf_ensure_customer_invoices(self):
        """Create and post the customer invoice when it does not exist yet."""
        self.ensure_one()
        existing = self.invoice_ids.filtered(
            lambda move: move.move_type == 'out_invoice' and move.state != 'cancel'
        )
        if not existing:
            # Delivered-quantity products have nothing to invoice at confirmation.
            # Bill the ordered quantity instead, and keep that rule afterwards so
            # a later delivery does not turn the line into a refund.
            self.sipf_invoice_ordered_qty = True
            try:
                existing = self.with_context(sipf_defer_paid_mail=True)._create_invoices()
            except UserError as error:
                self.message_post(body=str(error), subtype_xmlid='mail.mt_note')
                _logger.info("SIPF could not invoice %s: %s", self.name, error)
                return self.env['account.move']

        drafts = existing.filtered(lambda move: move.state == 'draft')
        if drafts:
            drafts.with_context(sipf_defer_paid_mail=True).action_post()
        return existing.filtered(lambda move: move.state == 'posted')

    def _sipf_order_pdf(self):
        self.ensure_one()
        return self._sipf_store_pdfs([
            self._sipf_render_pdf(
                'sale.action_report_saleorder',
                'sale.report_saleorder',
                self.ids,
                self._sipf_pdf_name('Sales_order', self.name),
            ),
        ])

    def _sipf_invoice_pdfs(self, invoices, report_xmlid, report_name):
        self.ensure_one()
        files = []
        for invoice in invoices:
            files.append(self._sipf_render_pdf(
                report_xmlid,
                report_name,
                invoice.ids,
                self._sipf_pdf_name('Invoice', invoice.name),
            ))
        return self._sipf_store_pdfs(files)

    def _sipf_send_unpaid_pack(self, invoices):
        self.ensure_one()
        attachments = self._sipf_order_pdf()
        attachments |= self._sipf_invoice_pdfs(
            invoices,
            'account.account_invoices_without_payment',
            'account.report_invoice',
        )
        return self._sipf_deliver(ORDER_TEMPLATE, self._sipf_customer(), attachments)

    def _sipf_send_already_paid_pack(self, invoices):
        """Order already settled at confirmation (zero amount or immediate payment)."""
        self.ensure_one()
        order_pdf = self._sipf_order_pdf()
        sent = False
        for invoice in invoices:
            if invoice._sipf_send_paid_documents(force=True, extra_attachments=order_pdf):
                sent = True
                order_pdf = self.env['ir.attachment']
        return sent

    def get_sipf_payment_links_html(self):
        """Payment links for invoices that are still due, inserted into the email."""
        self.ensure_one()
        blocks = []
        invoices = self.invoice_ids.filtered(
            lambda move: (
                move.state == 'posted'
                and move.move_type == 'out_invoice'
                and move.payment_state in ('not_paid', 'partial')
            )
        )
        for invoice in invoices:
            url = invoice.get_sipf_payment_url()
            amount = formatLang(
                self.env,
                invoice.amount_residual,
                currency_obj=invoice.currency_id,
            )
            label = '%s - %s' % (invoice.name or invoice.display_name, amount)
            blocks.append(
                Markup('<p><a href="%s">%s</a></p>') % (escape(url), escape(label))
            )
        return Markup('').join(blocks)


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    @api.depends('order_id.sipf_invoice_ordered_qty')
    def _compute_qty_to_invoice(self):
        super()._compute_qty_to_invoice()
        forced = self.filtered(
            lambda line: line.order_id.sipf_invoice_ordered_qty and line.state == 'sale' and not line.display_type
        )
        for line in forced.filtered(lambda line: line.product_id.type != 'combo'):
            line.qty_to_invoice = line.product_uom_qty - line.qty_invoiced
        for line in forced.filtered(lambda line: line.product_id.type == 'combo'):
            invoiced_children = line.linked_line_ids.filtered(
                lambda child: child.combo_item_id and child.qty_to_invoice
            )
            if invoiced_children:
                line.qty_to_invoice = line.product_uom_qty - line.qty_invoiced
            else:
                line.qty_to_invoice = 0
