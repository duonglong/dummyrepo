"""Move the calculation and settlement frequency from the plan to each of its versions.

Requirements: FR-SAP-068
"""
from odoo.tools import SQL


def migrate(cr, version):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'incentive_plan' AND column_name = 'calculation_frequency'")
    if not cr.fetchone():
        return
    for column in ('calculation_frequency', 'settlement_frequency'):
        name = SQL.identifier(column)
        cr.execute(SQL("ALTER TABLE incentive_plan_version ADD COLUMN IF NOT EXISTS %s varchar", name))
        cr.execute(SQL(
            "UPDATE incentive_plan_version v SET %(c)s = p.%(c)s FROM incentive_plan p WHERE p.id = v.plan_id", c=name))
