# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_marketing_automation_sms.hooks import uninstall_hook
from odoo.tests import tagged
from odoo.tools import file_open

from .common import SmsCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestSmsUninstall(SmsCommon):
    def test_uninstall_hook(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        clicked = self.add_activity(campaign, "Clicked", text, "sms_click")
        second = self.add_sms(campaign, "Second", text, trigger_interval=1)
        call = self.add_activity(campaign, "Call", second)
        silent = self.add_activity(campaign, "Silent", second, "sms_not_clicked")
        # Once a mail: its body may not go out instead.
        second.pan_mailing_id.body_html = "<p>Old mail</p>"
        self.go(campaign)
        self.click_sms(text, self.contacts[0])
        uninstall_hook(self.env)
        self.assertEqual(campaign.state, "periodic")
        self.assertEqual((text | second).mapped("step_type"), ["mailing"] * 2)
        self.assertEqual(clicked.trigger_type, "mail_click")
        self.assertEqual(silent.trigger_type, "mail_not_clicked")
        history = self.activities(text)
        self.assertEqual(set(history.mapped("step_type")), {"mailing"})
        self.assertEqual(set(history.mapped("state")), {"done"})
        self.assertEqual((text.pan_sent_count, text.pan_clicked_count), (3, 1))
        campaign.invalidate_recordset(["pan_flow"])
        row = campaign.pan_flow[0]
        self.assertEqual(row["type_label"], "SMS")
        self.assertEqual(row["problem"], "SMS is not installed any more.")
        action = self.env.ref("mass_mailing_sms.mailing_mailing_action_sms")
        self.assertEqual(action.domain, "[('mailing_type', '=', 'sms')]")

        late = self.make_contacts(1, start=5, phone=self.number(5))
        self.work(hours=2)
        self.work(hours=4)
        self.assertEqual((self.texts, self._mails), ([], []))
        left_out = self.activities(second)
        self.assertEqual(set(left_out.mapped("state")), {"cancel"})
        self.assertEqual(
            set(left_out.mapped("pan_reason")), {"SMS is not installed any more."}
        )
        self.assertEqual(len(left_out), 4)
        self.assertEqual(self.activities(call, late).state, "done")
        self.assertFalse(self.activities(silent))
        self.assertEqual(self.activities(clicked, self.contacts[0]).state, "done")
        self.assertFalse(campaign.pan_error)

    def test_neutralize(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        waiting = self.env["sms.sms"].create(
            {"number": self.number(1), "body": "Hi", "state": "outgoing"}
        )
        self.go(campaign)
        waiting.pan_record_step_id = self.activities(text)[0]
        for path in ("pan_marketing_automation", "pan_marketing_automation_sms"):
            self.env.flush_all()
            with file_open(f"{path}/data/neutralize.sql") as script:
                self.env.cr.execute(script.read())
        self.env["ir.config_parameter"].set_param("database.is_neutralized", True)
        self.env.invalidate_all()
        self.assertEqual(waiting.state, "canceled")
        self.assertEqual(campaign.state, "done")
        self.make_contacts(1, start=5, phone=self.number(5))
        self.go(campaign, hours=1)
        self.assertEqual(self.requests, 0)
        self.assertIn(
            "copy for testing",
            self.activities(text).filtered(lambda s: s.state == "error").pan_reason,
        )
