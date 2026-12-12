# -*- coding: utf-8 -*-

from contextlib import contextmanager
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.sale.tests.common import TestSaleCommon


@tagged('post_install', '-at_install', 'sipf')
class TestSaleInvoicePaymentFlow(TestSaleCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.sipf_auto_send = True
        cls.env['ir.config_parameter'].sudo().set_param(
            'account_payment.enable_portal_payment',
            'True',
        )
        cls.partner_a.email = 'client.sipf@example.com'
        if 'invoice_policy' in cls.product_a._fields:
            cls.product_a.invoice_policy = 'order'

    def _new_order(self):
        return self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.product_a.id,
                'product_uom_qty': 1.0,
                'price_unit': 150.0,
            })],
        })

    def _bank_journal(self):
        journal = self.env['account.journal'].search([
            ('company_id', '=', self.company.id),
            ('type', '=', 'bank'),
        ], limit=1)
        self.assertTrue(journal, "A bank journal is required to register the payment.")
        return journal

    def _pay(self, invoice, amount=None):
        values = {'journal_id': self._bank_journal().id}
        if amount is not None:
            values['amount'] = amount
        wizard = self.env['account.payment.register'].with_context(
            active_model='account.move',
            active_ids=invoice.ids,
        ).create(values)
        return wizard._create_payments()

    def _mails_since(self, previous_ids):
        return self.env['mail.mail'].search([('id', 'not in', list(previous_ids))])

    @contextmanager
    def _patch_delivery(self, send_state='sent'):
        calls = []

        def _fake_pdf(record, report_xmlid, report_name, res_ids, filename):
            calls.append(report_xmlid)
            return filename, b'%PDF-1.4\n%fake\n'

        def _fake_send(records, auto_commit=False, raise_exception=False, post_send_callback=None):
            values = {'state': send_state}
            if send_state == 'exception' and 'failure_reason' in records._fields:
                values['failure_reason'] = 'smtp down'
            records.write(values)
            return True

        with patch.object(type(self.env['sale.order']), '_sipf_render_pdf', _fake_pdf), \
                patch.object(type(self.env['account.move']), '_sipf_render_pdf', _fake_pdf), \
                patch.object(type(self.env['mail.mail']), 'send', _fake_send):
            yield calls

    def test_confirm_sends_order_unpaid_invoice_and_payment_link(self):
        order = self._new_order()
        before = set(self.env['mail.mail'].search([]).ids)

        with self._patch_delivery() as reports:
            order.action_confirm()

        self.assertEqual(order.state, 'sale')
        self.assertTrue(order.sipf_order_invoice_mail_sent)
        invoice = order.invoice_ids
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.state, 'posted')
        self.assertEqual(invoice.move_type, 'out_invoice')
        self.assertIn(invoice.payment_state, ('not_paid', 'partial'))
        self.assertGreater(invoice.amount_residual, 0)
        self.assertFalse(invoice.sipf_paid_mail_sent)

        self.assertNotIn('sale.action_report_saleorder', reports)
        self.assertIn('account.account_invoices_without_payment', reports)
        self.assertNotIn('account.action_report_payment_receipt', reports)

        mails = self._mails_since(before).filtered(
            lambda mail: order.name in (mail.subject or '')
        )
        self.assertEqual(len(mails), 1)
        mail = mails
        self.assertEqual(mail.email_to, 'client.sipf@example.com')
        self.assertIn('invoice to pay', mail.subject)
        body = str(mail.body_html or '')
        self.assertIn('/my/invoices/%s' % invoice.id, body)
        names = mail.attachment_ids.mapped('name')
        self.assertFalse(any(name.startswith('Sales_order_') for name in names))
        self.assertTrue(any(name.startswith('Invoice_') for name in names))

    def test_delivered_policy_is_invoiced_on_ordered_quantity(self):
        if 'invoice_policy' not in self.product_a._fields:
            self.skipTest("This database has no invoicing policy on products.")
        self.product_a.invoice_policy = 'delivery'
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()

        self.assertTrue(order.sipf_invoice_ordered_qty)
        self.assertTrue(order.sipf_order_invoice_mail_sent)
        invoice = order.invoice_ids
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.state, 'posted')
        line = order.order_line.filtered(lambda item: not item.display_type)[:1]
        self.assertEqual(line.qty_invoiced, line.product_uom_qty)
        self.assertEqual(line.qty_to_invoice, 0)

    def test_payment_sends_receipt_and_paid_invoice_once(self):
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()
        invoice = order.invoice_ids
        before = set(self.env['mail.mail'].search([]).ids)

        with self._patch_delivery() as reports:
            payments = self._pay(invoice)

        self.assertTrue(payments)
        invoice.invalidate_recordset()
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))
        self.assertTrue(invoice.sipf_paid_mail_sent)
        self.assertIn('account.account_invoices', reports)
        self.assertIn('account.action_report_payment_receipt', reports)

        mails = self._mails_since(before).filtered(
            lambda mail: 'Payment received' in (mail.subject or '')
        )
        self.assertEqual(len(mails), 1)
        self.assertEqual(mails.email_to, 'client.sipf@example.com')
        names = mails.attachment_ids.mapped('name')
        self.assertTrue(any(name.startswith('Paid_invoice_') for name in names))
        self.assertTrue(any(name.startswith('Payment_receipt_') for name in names))
        self.assertIn(payments[:1].name, str(mails.body_html or ''))

        with self._patch_delivery():
            invoice._invoice_paid_hook()
        again = self._mails_since(before).filtered(
            lambda mail: 'Payment received' in (mail.subject or '')
        )
        self.assertEqual(len(again), 1)

    def test_partial_payment_does_not_send_receipt(self):
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()
        invoice = order.invoice_ids
        half = invoice.currency_id.round(invoice.amount_residual / 2.0)
        self.assertGreater(half, 0)
        self.assertLess(half, invoice.amount_residual)
        before = set(self.env['mail.mail'].search([]).ids)

        with self._patch_delivery():
            self._pay(invoice, amount=half)

        invoice.invalidate_recordset()
        self.assertEqual(invoice.payment_state, 'partial')
        self.assertFalse(invoice.sipf_paid_mail_sent)
        mails = self._mails_since(before).filtered(
            lambda mail: 'Payment received' in (mail.subject or '')
        )
        self.assertFalse(mails)

    def test_disabled_setting_keeps_standard_confirmation(self):
        self.company.sipf_auto_send = False
        order = self._new_order()
        before = set(self.env['mail.mail'].search([]).ids)
        with self._patch_delivery():
            order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertFalse(order.invoice_ids)
        self.assertFalse(order.sipf_order_invoice_mail_sent)
        self.assertFalse(self._mails_since(before).filtered(
            lambda mail: order.name in (mail.subject or '') and 'invoice to pay' in (mail.subject or '')
        ))

    def test_skip_context_does_not_invoice_or_mail(self):
        order = self._new_order()
        before = set(self.env['mail.mail'].search([]).ids)
        with self._patch_delivery():
            order.with_context(skip_sipf_mail=True).action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertFalse(order.invoice_ids)
        self.assertFalse(self._mails_since(before))

    def test_missing_email_does_not_mark_sent_and_can_be_resent(self):
        self.partner_a.email = False
        self.partner_a.commercial_partner_id.email = False
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertEqual(len(order.invoice_ids), 1)
        self.assertFalse(order.sipf_order_invoice_mail_sent)
        notes = order.message_ids.filtered(lambda message: 'no email address' in (message.body or ''))
        self.assertTrue(notes)

        self.partner_a.email = 'client.sipf@example.com'
        before = set(self.env['mail.mail'].search([]).ids)
        with self._patch_delivery():
            order.action_sipf_send_order_invoice()
        self.assertTrue(order.sipf_order_invoice_mail_sent)
        self.assertEqual(len(order.invoice_ids), 1)
        mails = self._mails_since(before)
        self.assertEqual(len(mails), 1)
        self.assertEqual(mails.email_to, 'client.sipf@example.com')

    def test_mail_failure_keeps_the_confirmed_order(self):
        order = self._new_order()
        with self._patch_delivery(send_state='exception'):
            order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.invoice_ids.state, 'posted')
        self.assertFalse(order.sipf_order_invoice_mail_sent)
        notes = order.message_ids.filtered(
            lambda message: 'could not be sent' in (message.body or '')
        )
        self.assertTrue(notes)

    def test_payment_url_falls_back_to_the_portal(self):
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()
        invoice = order.invoice_ids

        def _broken(record):
            raise UserError('provider missing')

        with patch.object(type(invoice), '_get_portal_payment_link', _broken):
            url = invoice.get_sipf_payment_url()
        self.assertIn('/my/invoices/%s' % invoice.id, url)
        self.assertIn('payment', url)

    def test_resend_button_on_paid_invoice(self):
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()
            self._pay(order.invoice_ids)
        invoice = order.invoice_ids
        self.assertTrue(invoice.sipf_paid_mail_sent)
        before = set(self.env['mail.mail'].search([]).ids)
        with self._patch_delivery():
            invoice.action_sipf_send_paid_documents()
        mails = self._mails_since(before).filtered(
            lambda mail: 'Payment received' in (mail.subject or '')
        )
        self.assertEqual(len(mails), 1)

    def test_paid_button_rejects_unpaid_invoice(self):
        order = self._new_order()
        with self._patch_delivery():
            order.action_confirm()
        with self.assertRaises(UserError):
            order.invoice_ids.action_sipf_send_paid_documents()
