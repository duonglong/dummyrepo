{
    'name': 'Sales and POS Incentive Analytics',
    'summary': 'Dashboards, analysis, forecast and plan simulation for sales and POS incentives',
    'version': '20.0.1.0.0',
    'license': 'LGPL-3',
    'category': 'Sales',
    'depends': ['sales_and_pos_commission_first_end_to_end_slice'],
    'data': [
        'views/menus.xml',
        'security/ir.access-analysis.csv',
        'report/incentive_analysis_views.xml',
    ],
    'installable': True,
}
