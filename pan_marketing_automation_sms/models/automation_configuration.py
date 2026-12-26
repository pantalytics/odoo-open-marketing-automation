# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class AutomationConfiguration(models.Model):
    _inherit = "automation.configuration"

    def _pan_unsubscribe_number(self, number):
        """Take the person with this number off the campaign's lists, and end the messages
        of this campaign for them. Without lists Odoo blacklists the number."""
        if not self or not number:
            return
        self.ensure_one()
        campaign = self.sudo()
        traces = campaign.env["mailing.trace"].search(
            [
                ("pan_record_step_id.configuration_id", "=", campaign.id),
                ("sms_number", "=", number),
            ]
        )
        participants = traces.pan_record_step_id.record_id
        lists = campaign.pan_mailing_list_ids
        if lists:
            records = participants._pan_records().values()
            for email in {r._pan_opt_out_email() for r in records} - {False}:
                campaign._pan_unsubscribe(email)
            contacts = campaign.env["mailing.contact"].with_context(active_test=False)
            contact = contacts.search([("phone_sanitized", "=", number)])
            contact.subscription_ids.filtered(
                lambda s: s.list_id in lists and not s.opt_out
            ).opt_out = True
            # Who is on none of them has to be remembered as well.
            missing = lists - contact.subscription_ids.list_id
            if missing:
                contact = contact[:1] or contacts.create({"mobile": number})
                contact.subscription_ids = [
                    fields.Command.create({"list_id": mlist.id, "opt_out": True})
                    for mlist in missing
                ]
        participants._pan_opt_out()
