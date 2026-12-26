# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestMail(CampaignCommon):
    def mailing_queue(self):
        with patch.object(
            self.env.registry["ir.cron"], "_commit_progress", return_value=60
        ):
            self.env["mailing.mailing"]._process_mass_mailing_queue()

    def test_sender_and_personal_fields(self):
        campaign = self.make_campaign()
        self.add_mailing(
            campaign,
            "First",
            mailing={"reply_to_mode": "new", "reply_to": "answers@test.example.com"},
        )
        self.go(campaign)
        mail = next(m for m in self._mails if "contact1@" in m["email_to"][0])
        self.assertEqual(mail["email_from"], "marketing@test.example.com")
        self.assertEqual(mail["reply_to"], "answers@test.example.com")
        self.assertEqual(mail["subject"], "First for Contact 1")
        self.assertIn("Dear Contact 1", mail["body"])
        self.assertNotIn("t-out", mail["body"])
        self.assertIn("List-Unsubscribe-Post", mail["headers"])
        self.assertIn("/r/", mail["body"])

    def test_empty_personal_field(self):
        body = "<p>Dear <t t-out=\"object.function or 'reader'\"/></p>"
        campaign = self.make_campaign()
        self.add_mailing(
            campaign, "First", mailing={"body_html": body, "body_arch": body}
        )
        self.go(campaign)
        self.assertIn("Dear reader", self._mails[0]["body"])

    def test_link(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        activity = self.activities(first, self.contacts[1])
        mail = next(m for m in self._mails if "contact1@" in m["email_to"][0])
        self.assertRegex(mail["body"], rf"/r/\w+/m/{activity.pan_trace_ids.id}\b")
        self.click(first, self.contacts[1], hours=1)
        self.assertTrue(activity.pan_trace_ids.links_click_datetime)
        self.assertTrue(activity.mail_clicked_on)
        self.assertEqual(activity.pan_trace_status, "open")
        self.assertFalse(self.activities(first, self.contacts[0]).mail_clicked_on)
        self.assertEqual(campaign.click_count, 1)
        clicks = self.env["link.tracker.click"].search(
            campaign.action_pan_view_clicks()["domain"]
        )
        self.assertEqual(clicks.mailing_trace_id, activity.pan_trace_ids)
        self.assertEqual(clicks.link_id.url, "https://www.example.com/offer")

    def test_not_in_email_marketing(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        mailing = first.pan_mailing_id
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "mass_mailing.mailing_mailing_action_mail"
        )
        listed = self.env["mailing.mailing"].search(safe_eval(action["domain"]))
        self.assertTrue(listed)
        self.assertNotIn(mailing, listed)
        for method in (
            "action_launch",
            "action_put_in_queue",
            "action_send_mail",
            "action_retry_failed",
        ):
            with self.subTest(method), self.assertRaises(UserError):
                getattr(mailing, method)()
        self.assertEqual(mailing._get_remaining_recipients(), [])
        self.assertEqual(
            self.env["res.partner"].search_count(safe_eval(mailing.mailing_domain)), 0
        )
        with self.outbox():
            self.mailing_queue()
        self.assertEqual(self._mails, [])

    def test_no_statistics_mail(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertFalse(first.pan_mailing_id.kpi_mail_required)
        self.assertEqual(first.pan_mailing_id.state, "draft")
        with self.after(days=2), self.outbox():
            self.mailing_queue()
        self.assertFalse(self._new_mails.filtered(lambda m: "24" in (m.subject or "")))

    def test_mail_is_cleaned_up(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", mailing={"keep_archives": True})
        self.go(campaign)
        mails = self.env["mail.mail"].search(
            [("mailing_id", "=", first.pan_mailing_id.id)]
        )
        self.assertEqual(len(mails), 3)
        mails.unlink()
        self.assertEqual(first.pan_sent_count, 3)
