# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models
from odoo.tools import SQL

from odoo.addons.base.models.ir_model import MODULE_UNINSTALL_FLAG


class IrModel(models.Model):
    _inherit = "ir.model"

    def unlink(self):
        uninstalling = getattr(self.pool, "uninstalling_modules", ())
        if (
            self.env.context.get(MODULE_UNINSTALL_FLAG)
            and "automation_oca" not in uninstalling
        ):
            self._unlink_automation_records()
        return super().unlink()

    def _unlink_automation_records(self):
        """The configurations go with their model, but not as long as they have records
        or steps. Then the model stays without its table, and its module cannot be
        installed again. By SQL: columns of other modules can be gone already."""
        self.env.flush_all()
        for table in ("automation_record", "automation_configuration_step"):
            self.env.cr.execute(
                SQL(
                    """
                    DELETE FROM %s WHERE configuration_id IN (
                        SELECT id FROM automation_configuration WHERE model_id = ANY(%s)
                    )
                    """,
                    SQL.identifier(table),
                    self.ids,
                )
            )
        self.env.invalidate_all()
