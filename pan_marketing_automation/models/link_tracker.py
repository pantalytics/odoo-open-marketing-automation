# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import SQL


class LinkTrackerClick(models.Model):
    _inherit = "link.tracker.click"

    pan_url = fields.Char("URL", related="link_id.url")
    # A click knows its campaign by the mailing, or by the email template's activity.
    pan_configuration_id = fields.Many2one(
        "automation.configuration",
        string="Marketing Campaign",
        compute="_compute_pan_configuration_id",
        search="_search_pan_configuration_id",
    )
    pan_is_test = fields.Boolean(
        "Test", compute="_compute_pan_is_test", search="_search_pan_is_test"
    )

    @api.depends("automation_configuration_id", "mass_mailing_id.pan_configuration_id")
    def _compute_pan_configuration_id(self):
        for click in self:
            click.pan_configuration_id = (
                click.automation_configuration_id
                or click.mass_mailing_id.pan_configuration_id
            )

    def _search_pan_configuration_id(self, operator, value):
        if operator not in ("in", "any", "any!"):
            return NotImplemented
        return Domain("automation_configuration_id", operator, value) | Domain(
            "mass_mailing_id.pan_configuration_id", operator, value
        )

    def _field_to_sql(self, alias, field_expr, query=None):
        """Not stored, but it can be grouped by."""
        if field_expr != "pan_configuration_id":
            return super()._field_to_sql(alias, field_expr, query)
        self.env["mailing.mailing"].flush_model(["pan_configuration_id"])
        return SQL(
            "COALESCE(%s, (SELECT pan_configuration_id FROM mailing_mailing"
            " WHERE id = %s))",
            self._field_to_sql(alias, "automation_configuration_id", query),
            self._field_to_sql(alias, "mass_mailing_id", query),
        )

    @api.depends(
        "automation_record_step_id.is_test",
        "mailing_trace_id.pan_record_step_id.is_test",
    )
    def _compute_pan_is_test(self):
        for click in self.sudo():
            click.pan_is_test = (
                click.automation_record_step_id.is_test
                or click.mailing_trace_id.pan_record_step_id.is_test
            )

    def _search_pan_is_test(self, operator, value):
        if operator != "in":
            return NotImplemented
        tests = Domain("is_test", "=", True)
        return Domain("automation_record_step_id", "any!", tests) | Domain(
            "mailing_trace_id", "any!", Domain("pan_record_step_id", "any!", tests)
        )
