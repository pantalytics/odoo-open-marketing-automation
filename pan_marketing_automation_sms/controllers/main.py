# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.mass_mailing_sms.controllers.main import MailingSMSController
from odoo.http import route


class CampaignSmsController(MailingSMSController):
    @route()
    def blacklist_number(self, mailing_id, trace_code, **post):
        """The opt-out link of a campaign's text message ends the campaign's messages as
        well. The code and the number have to belong to one message, as Odoo checks."""
        number = post.get("sms_number", "").strip(" ")
        traces = self._check_trace(mailing_id, trace_code).get("trace")
        if number and traces and number in traces.mapped("sms_number"):
            campaign = traces.mass_mailing_id.pan_configuration_id
            campaign._pan_unsubscribe_number(number)
        return super().blacklist_number(mailing_id, trace_code, **post)
