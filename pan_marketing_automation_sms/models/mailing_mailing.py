# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MailingMailing(models.Model):
    _inherit = "mailing.mailing"

    def write(self, vals):
        result = super().write(vals)
        if {"body_plaintext", "sms_template_id"} & set(vals):
            self.pan_configuration_id._pan_take_over()
        return result

    def action_send_sms(self, res_ids=None):
        self._pan_refuse_sending()
        return super().action_send_sms(res_ids=res_ids)

    def _get_opt_out_list_sms(self):
        """The composer looks for the people of the batch only."""
        return [] if self.pan_configuration_id else super()._get_opt_out_list_sms()

    def _get_seen_list_sms(self):
        if self.pan_configuration_id:
            return [], []
        return super()._get_seen_list_sms()
