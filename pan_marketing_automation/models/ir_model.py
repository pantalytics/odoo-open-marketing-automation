# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.addons.base.models.ir_model import MODULE_UNINSTALL_FLAG
from odoo.tools import SQL

MODULE = "pan_marketing_automation"


class IrModel(models.Model):
    _inherit = "ir.model"

    pan_readable = fields.Boolean(
        "Readable",
        compute="_compute_pan_readable",
        search="_search_pan_readable",
        help="This user may read records of this model.",
    )

    @api.depends_context("uid")
    def _compute_pan_readable(self):
        for model in self:
            Model = self.env.get(model.model)
            model.pan_readable = Model is not None and Model.has_access("read")

    @api.model
    def _search_pan_readable(self, operator, value):
        if operator != "in":
            return NotImplemented
        readable = [name for name in self.env if self.env[name].has_access("read")]
        return [("model", "in" if True in value else "not in", readable)]

    def unlink(self):
        """The app of a campaign's target is uninstalled: the campaign stays, stopped, with
        what it did. Our references would keep the model, and with it a table that the app
        cannot be installed on again. So they go to a row that has its name only."""
        uninstalls = self.env.context.get(MODULE_UNINSTALL_FLAG)
        if not uninstalls or MODULE in getattr(self.pool, "uninstalling_modules", ()):
            return super().unlink()
        kept = self._pan_leave_name()
        result = super().unlink()
        for stub, model in kept.items():
            self.env.cr.execute(
                SQL("UPDATE ir_model SET model = %s WHERE id = %s", model, stub)
            )
        return result

    def _pan_leave_name(self):
        """Returns {id of the row with the name: the model}. The app finds it again."""
        env = self.sudo().with_context(active_test=False).env
        env["automation.configuration"]._pan_target_goes(self.mapped("model"))
        env.flush_all()
        kept = {}
        for model in self:
            used = SQL(
                """SELECT 1 FROM automation_configuration WHERE model_id = %(id)s
                   UNION ALL SELECT 1 FROM automation_filter WHERE model_id = %(id)s
                   UNION ALL SELECT 1 FROM mailing_mailing
                    WHERE mailing_model_id = %(id)s AND pan_configuration_id IS NOT NULL
                   LIMIT 1""",
                id=model.id,
            )
            if not env.execute_query(used):
                continue
            [(stub,)] = env.execute_query(
                SQL(
                    """INSERT INTO ir_model (model, name, "order", state)
                       SELECT model || ' (uninstalled)', name, 'id', state
                         FROM ir_model WHERE id = %s RETURNING id""",
                    model.id,
                )
            )
            for update in (
                "UPDATE automation_configuration SET model_id = %s WHERE model_id = %s",
                "UPDATE automation_filter SET model_id = %s WHERE model_id = %s",
                "UPDATE mailing_mailing SET mailing_model_id = %s"
                " WHERE mailing_model_id = %s AND pan_configuration_id IS NOT NULL",
            ):
                env.cr.execute(update, (stub, model.id))
            kept[stub] = model.model
        if kept:
            env.invalidate_all()
        return kept
