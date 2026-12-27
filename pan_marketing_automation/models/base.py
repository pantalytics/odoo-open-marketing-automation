# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models

from .automation_configuration_step_do import NEEDED, TAG_MODELS


class Base(models.AbstractModel):
    _inherit = "base"

    @api.ondelete(at_uninstall=False)
    def _unlink_except_tag_of_campaign(self):
        """Here for the tags of leads: CRM is no dependency."""
        if self._name in TAG_MODELS:
            self.env["automation.configuration.step"]._pan_check_tags_unused(self)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_needed_by_campaign(self):
        if self._name in NEEDED:
            self.env["automation.configuration.step"]._pan_check_unused(self)
