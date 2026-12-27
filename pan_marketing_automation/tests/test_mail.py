# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re
from unittest.mock import patch

from odoo.addons.base.models.ir_mail_server import MailDeliveryException
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger
from odoo.tools.safe_eval import safe_eval

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestMail(CampaignCommon, HttpCase):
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
        self.env["mailing.mailing"].create(
            {
                "subject": "Plain",
                "mailing_model_id": self.env.ref("base.model_res_partner").id,
            }
        )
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

    def test_links_of_the_company(self):
        """The links go to the website of the campaign's company, for a record without a
        company as well, and the unsubscribe link still is the recipient's own."""
        site = "https://www.other.example.com"
        news = self.env["mailing.list"].create({"name": "News"})
        self.make_members(news, 1)
        with self.other_company(site) as company:
            contact = self.make_campaign(company_id=company.id)
            member = self.on_lists(news, company_id=company.id)
            for campaign in (contact, member):
                step = self.add_mailing(campaign, "First")
                self.go(campaign)
                mailing = step.pan_mailing_id
                for mail in self._mails:
                    body = mail["body"]
                    self.assertIn(f"{site}/r/", body)
                    self.assertIn(f"{site}/mailing/{mailing.id}/confirm_unsub", body)
                    self.assertIn(f"{site}/mail/track/", body)
                    self.assertNotIn("unsubscribe_from_list", body)
                    self.assertNotIn(self.env["mail.mail"].get_base_url(), body)
                    header = mail["headers"]["List-Unsubscribe"]
                    self.assertTrue(header.startswith(f"<{site}/mailing/"), header)

    def test_author_who_left(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        self.user_marketing.active = False
        self.work(hours=2)
        self.assertEqual(len(self._mails), 3)
        self.assertEqual(
            {m["email_from"] for m in self._mails}, {"marketing@test.example.com"}
        )

    def test_link_opens_the_page_also_when_stopped(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        call = self.add_activity(campaign, "Call", first, "mail_click")
        self.go(campaign)
        campaign.done_automation()
        contact = self.contacts[0]
        mail = next(
            m for m in self._mails if m["email_to"] == [contact.email_formatted]
        )
        path = re.search(r'href="https?://[^/]+(/r/\w+/m/\d+)"', mail["body"]).group(1)
        response = self.url_open(path, allow_redirects=False)
        self.assertTrue(
            response.headers["Location"].startswith("https://www.example.com/offer")
        )
        self.env.invalidate_all()
        self.assertTrue(self.trace(first, contact).links_click_datetime)
        self.work(hours=1)
        self.assertFalse(contact.activity_ids)
        with self.after(hours=2), self.outbox():
            campaign.start_automation()
            self.job()
        self.assertEqual(contact.activity_ids.summary, "Call")
        self.assertEqual(self.activities(call, contact).state, "done")

    def test_reply_that_comes_in(self):
        campaign = self.make_campaign()
        first = self.add_mailing(
            campaign,
            "First",
            mailing={"reply_to_mode": "new", "reply_to": "answers@test.example.com"},
        )
        silent = self.add_activity(
            campaign, "Silent", first, "mail_not_reply", trigger_interval=1
        )
        self.go(campaign)
        contact = self.contacts[0]
        raw = f"""From: {contact.email}
Auto-Submitted: no
X-Auto-Response-Suppress: OOF
To: answers@test.example.com
Subject: Re: First
Message-Id: <reply-1@test.example.com>
In-Reply-To: {self.trace(first, contact).message_id}
References: {self.trace(first, contact).message_id}
Content-Type: text/plain

Thank you"""
        with self.after(minutes=30), self.outbox():
            self.env["mail.thread"].message_process("mailing.contact", raw)
        self.assertEqual(self.trace(first, contact).trace_status, "reply")
        self.work(hours=2)
        self.assertEqual(
            self.activities(silent).mapped("state"), ["rejected", "done", "done"]
        )

    def test_no_mail_server_in_a_test(self):
        """The reason is in words, as for a participant."""
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        self.env["automation.configuration.test"].create(
            {
                "configuration_id": campaign.id,
                "resource_ref": f"res.partner,{self.contacts[0].id}",
            }
        ).test_record()
        step = (
            campaign.sudo()
            .automation_step_ids.env["automation.record.step"]
            .search([("configuration_id", "=", campaign.id), ("is_test", "=", True)])
        )
        refused = MailDeliveryException("Unable to connect", OSError(111, "refused"))
        IrMailServer = self.registry["ir.mail_server"]
        with (
            self.outbox(),
            patch.object(IrMailServer, "_connect__", side_effect=refused),
            mute_logger("odoo.addons.mail.models.mail_mail"),
        ):
            step.run()
        self.assertEqual(step.state, "error")
        self.assertEqual(
            step.pan_reason, "Connection failed (outgoing mail server problem)"
        )
