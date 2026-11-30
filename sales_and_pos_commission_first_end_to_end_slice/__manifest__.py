{
    'name': 'Sales and POS Incentives',
    'version': '20.0.1.0.0',
    'license': 'LGPL-3',
    'category': 'Sales',
    'summary': 'Targets, commissions and incentives for Sales and POS staff',
    'depends': ['pos_hr', 'pos_sale', 'sale_margin', 'portal'],
    'data': [
        'security/incentive_groups.xml',
        'security/base/ir.access.csv',
        'data/base_data.xml',
        'views/base/attribution_role_views.xml',
        'views/base/audit_event_views.xml',
        'views/base/reason_code_views.xml',
        'views/base/res_users_views.xml',
        'views/base/menus.xml',
    ],
}
