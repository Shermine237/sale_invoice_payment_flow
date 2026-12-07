# Sales order, invoice and payment link

Odoo 19 module that emails the customer the sales documents and a payment link when a quotation is confirmed, then the receipt and the paid invoice when the invoice is paid.

Technical name: `sale_invoice_payment_flow`.

## What it does

When **Automatically send order, invoice and receipt** is enabled on the company:

1. Confirming a quotation posts the customer invoice and sends one email with:
   - the sales order PDF (`Sales_order_…`);
   - the unpaid invoice PDF (`Invoice_…`);
   - a portal payment link for each invoice that is still due.

Products set to **Delivered quantities** are still invoiced on the ordered quantity, so the invoice exists before the delivery. A later delivery does not turn that quantity into a refund.

2. When that customer invoice becomes fully paid (`paid` or `in_payment`), a second email is sent with:
   - the paid invoice PDF (`Paid_invoice_…`);
   - one payment receipt PDF per reconciled payment (`Payment_receipt_…`).

A partial payment does not send the receipt email. The standard sales-order confirmation email is not sent when this automation runs.

If the customer has no email address, or the mail server rejects the message, the order stays confirmed and a note is posted on the document. The sent flag stays unset, so the email can be sent again from the form.

## Requirements

- Odoo 19 Community (or Enterprise) with `sale_management` and `account_payment`.
- An outgoing mail server.
- A **published payment provider** if the customer should be able to pay online. The module only builds the link. Installing it also sets the system parameter `account_payment.enable_portal_payment` to `True`.

## Installation

The addons path must be the repository root (the folder that contains `sale_invoice_payment_flow/` and this README), not the module directory itself.

```text
--addons-path=/path/to/odoo/addons,/path/to/this/repository
```

Then update the app list and install **Sales order, invoice and payment link**.

On databases that already have companies, the post-install hook turns the automation on for every company.

## Configuration

**Sales → Configuration → Settings → Quotations & Orders**

- **Automatically send order, invoice and receipt** is company-dependent and enabled by default.

The two emails are the mail templates **Sales: order, unpaid invoice and payment link** and **Accounting: payment receipt and paid invoice** (Settings → Technical → Email → Templates). They are created with `noupdate`, so a later module upgrade does not overwrite a template you have edited.

## Manual send

- On a confirmed sales order, **Resend order and invoice** (Sales user).
- On a posted, paid customer invoice, **Resend paid invoice and receipt** (Billing user).

These buttons ignore the company setting and the “already sent” flags.

To confirm an order without this automation, call `action_confirm` with context `skip_sipf_mail=True`.

## Tests and CI

Tests live in `sale_invoice_payment_flow/tests`. They mock PDF rendering and `mail.mail.send`, so wkhtmltopdf and a real SMTP server are not required.

GitHub Actions (`.github/workflows/ci.yml`) lints the module with flake8 and runs only this module’s tests on Odoo 19 with PostgreSQL 16:

```bash
--test-tags /sale_invoice_payment_flow
```

## License

LGPL-3.
