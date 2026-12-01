import importlib
import pkgutil
from pathlib import Path

from . import test_foundation_acceptance
from . import test_calc_acceptance
from . import test_plan_acceptance
from . import test_engine_rules_acceptance
from . import test_pos_cashier_acceptance
from . import test_sales_gates_acceptance
from . import test_pools_overrides_acceptance
from . import test_attainment_acceptance
from . import test_draw_recovery_acceptance
from . import test_plan_rework_acceptance
from . import test_safety_simulator_acceptance
from . import test_targets_acceptance
from . import test_distribute_templates_acceptance
from . import test_source_events_acceptance
from . import test_periods_acceptance
from . import test_attribution_acceptance
from . import test_credit_change_acceptance
from . import test_ledger_acceptance


def _import_area_tests():
    """Import every test module of every sub-package of tests/ so area tasks never edit this file.

    Odoo loads only the ``test_*`` names of this package, so each module is bound under
    ``test_<area>_<module>``.
    """
    for area in pkgutil.iter_modules([str(Path(__file__).parent)]):
        if not area.ispkg:
            continue
        area_path = str(Path(__file__).parent / area.name)
        for module in pkgutil.iter_modules([area_path]):
            if module.name.startswith('test_'):
                globals()['test_%s_%s' % (area.name, module.name[5:])] = importlib.import_module(
                    '%s.%s.%s' % (__name__, area.name, module.name))


_import_area_tests()
