# -*- coding: utf-8 -*-

import base64
import logging
import re

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class SipfMailMixin(models.AbstractModel):
    _name = 'sipf.mail.mixin'
    _description = "Sales and payment document emails"

    def _sipf_customer(self):
        """Customer who should receive the documents, preferring the invoice address."""
        self.ensure_one()
        ordered = []
        if 'partner_invoice_id' in self._fields and self.partner_invoice_id:
            ordered.append(self.partner_invoice_id)
        if self.partner_id:
            ordered.append(self.partner_id)
            commercial = self.partner_id.commercial_partner_id
            if commercial:
                ordered.append(commercial)
        for partner in ordered:
            if (partner.email or '').strip():
                return partner
        return ordered[0] if ordered else self.env['res.partner']

    def _sipf_pdf_name(self, prefix, number):
        cleaned = re.sub(r'[\\/:*?"<>|]+', '-', number or 'document')
        return '%s_%s.pdf' % (prefix, cleaned)

    def _sipf_report(self, report_xmlid, report_name):
        report = self.env.ref(report_xmlid, raise_if_not_found=False)
        if not report:
            report = self.env['ir.actions.report'].search(
                [('report_name', '=', report_name)],
                limit=1,
            )
        if not report:
            raise UserError(_("PDF report not found: %s") % report_xmlid)
        return report

    def _sipf_render_pdf(self, report_xmlid, report_name, res_ids, filename):
        """Render a PDF. Tests replace this method so wkhtmltopdf is not required."""
        report = self._sipf_report(report_xmlid, report_name)
        # Odoo 19: report_ref first, then the record ids. A bare list is rejected.
        rendered = report.sudo()._render_qweb_pdf(report, res_ids)
        content = rendered[0] if isinstance(rendered, (tuple, list)) else rendered
        return filename, content

    def _sipf_store_pdfs(self, files):
        self.ensure_one()
        attachments = self.env['ir.attachment']
        for filename, content in files:
            if isinstance(content, str):
                content = content.encode()
            attachments |= self.env['ir.attachment'].sudo().create({
                'name': filename,
                'type': 'binary',
                'datas': base64.b64encode(content),
                'mimetype': 'application/pdf',
                'res_model': self._name,
                'res_id': self.id,
            })
        return attachments

    def _sipf_deliver(self, template_xmlid, partner, attachments):
        """Send the template to the customer. Return False when the email does not go out."""
        self.ensure_one()
        if not partner or not (partner.email or '').strip():
            self.message_post(
                body=_("Automatic sending cancelled: the customer has no email address."),
                subtype_xmlid='mail.mt_note',
            )
            return False

        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        if not template:
            raise UserError(_("Email template not found: %s") % template_xmlid)

        mail_id = template.send_mail(
            self.id,
            force_send=True,
            raise_exception=False,
            email_values={
                'email_to': partner.email,
                'attachment_ids': [(4, attachment.id) for attachment in attachments],
            },
        )
        mail = self.env['mail.mail'].browse(mail_id or False)
        if not mail or mail.state in ('exception', 'cancel'):
            reason = mail.failure_reason if mail else ''
            self.message_post(
                body=_("The email to %s could not be sent. %s") % (partner.email, reason or ''),
                subtype_xmlid='mail.mt_note',
            )
            _logger.warning(
                "SIPF mail failed for %s,%s to %s: %s",
                self._name, self.id, partner.email, reason,
            )
            return False

        _logger.info(
            "SIPF mail %s sent for %s,%s to %s",
            template_xmlid, self._name, self.id, partner.email,
        )
        return True
