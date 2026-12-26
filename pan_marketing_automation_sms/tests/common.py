# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager
from unittest.mock import patch

from odoo.addons.pan_marketing_automation.tests.common import (
    CampaignCommon,
    CampaignTools,
)
from odoo.addons.sms.tools.sms_api import SmsApi

TEXT = "Hello {{ object.name }}, see https://www.example.com/offer"


class SmsTools(CampaignTools):
    """The provider is replaced where Odoo leaves the server: the call to IAP."""

    def number(self, i):
        return f"+3247000{i:04d}"

    def add_sms(self, campaign, name, parent=None, trigger=None, text=TEXT, **vals):
        step = self.add_step(campaign, name, parent, trigger, step_type="sms", **vals)
        action = step.action_pan_edit_mailing()
        self.env["mailing.mailing"].with_env(campaign.env).with_context(
            **action["context"]
        ).create({"subject": name, "body_plaintext": text})
        return step

    def answer(self, params, answers=None):
        """What the provider says to one request. Those it takes are in self.texts."""
        results = []
        for message in params["messages"]:
            for number in message["numbers"]:
                state = (answers or {}).get(number["number"], "success")
                if state in ("success", "processing"):
                    self.texts.append((number["number"], message["content"]))
                results.append({"uuid": number["uuid"], "state": state, "credit": 1})
        return results

    @contextmanager
    def provider(self, answers=None, error=None):
        self.texts, self.requests = [], 0

        def contact(_api, endpoint, params, timeout=15):
            self.assertEqual(endpoint, "/api/sms/3/send")
            self.requests += 1
            if error:
                raise error
            return self.answer(params, answers)

        with patch.object(SmsApi, "_contact_iap", contact):
            yield

    def numbers(self):
        return sorted(number for number, _text in self.texts)


class SmsCommon(SmsTools, CampaignCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for i, contact in enumerate(cls.contacts):
            contact.phone = cls.number(cls, i)

    def go(self, campaign, answers=None, error=None, **delta):
        with self.provider(answers, error):
            super().go(campaign, **delta)

    def work(self, answers=None, error=None, **delta):
        with self.provider(answers, error):
            super().work(**delta)

    def report(self, trace, status):
        """A delivery report, in the way the provider's call is handled."""
        tracker = trace.sudo().sms_tracker_ids
        self.assertTrue(tracker)
        state = self.env["sms.sms"].IAP_TO_SMS_STATE_SUCCESS.get(status)
        if state:
            tracker._action_update_from_sms_state(state)
        else:
            tracker._action_update_from_provider_error(status)

    def click_sms(self, step, record, **delta):
        trace = self.trace(step, record)
        code = (
            self.env["link.tracker.code"]
            .sudo()
            .search([("link_id.mass_mailing_id", "=", step.pan_mailing_id.id)], limit=1)
        )
        with self.after(**delta):
            self.env["link.tracker.click"].sudo().add_click(
                code.code,
                ip="192.0.2.1",
                country_code="NL",
                mailing_trace_id=trace.id,
            )
