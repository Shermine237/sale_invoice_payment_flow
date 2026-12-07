# -*- coding: utf-8 -*-
{
    'name': 'Sales order, invoice and payment link',
    'version': '19.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': "Emails the sales order, the invoice and a payment link, then the receipt once paid.",
    'description': """
When a quotation is confirmed, the customer receives an email with:
- the sales order PDF;
- the unpaid invoice PDF;
- the invoice payment link.

When the customer invoice is paid, a second email contains:
- the payment receipt PDF;
- the paid invoice PDF.
    """,
    'author': 'Custom',
    'license': 'LGPL-3',
    'depends': [
        'sale_management',
        'account_payment',
    ],
    'data': [
        'data/mail_template_data.xml',
        'views/res_config_settings_views.xml',
        'views/sale_order_views.xml',
        'views/account_move_views.xml',
    ],
    'installable': True,
    'application': False,
    'post_init_hook': 'post_init_hook',
}
