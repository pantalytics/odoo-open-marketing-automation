# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class AutomationConfigurationTest(models.TransientModel):
    _inherit = "automation.configuration.test"

    resource_ref = fields.Reference(string="Record")
    pan_send_to = fields.Char("Send To", compute="_compute_pan_send_to")

    @api.depends("configuration_id")
    def _compute_pan_send_to(self):
        """A test sends to who tests, not to the record."""
        for test in self:
            addresses = map(
                self.env["automation.record.step"]._pan_test_address,
                sorted(
                    set(test.configuration_id.automation_step_ids.mapped("step_type"))
                ),
            )
            test.pan_send_to = ", ".join(filter(None, addresses))

    @api.depends("model")
    def _compute_resource_ref(self):
        """Suggest somebody the campaign is for."""
        result = super()._compute_resource_ref()
        for test in self:
            campaign = test.configuration_id
            if not campaign or campaign.model not in self.env:
                continue
            try:
                with self.env.cr.savepoint(flush=False):
                    record = self.env[campaign.model].search(
                        campaign._pan_domain(self.env), limit=1
                    )
            except Exception:  # Start says what is wrong with the filter
                continue
            if record:
                test.resource_ref = f"{record._name},{record.id}"
        return result
