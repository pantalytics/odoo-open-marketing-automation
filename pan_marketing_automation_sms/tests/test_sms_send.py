# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

from odoo.addons.iap.tools.iap_tools import InsufficientCreditError
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .common import SmsCommon

LOG = "odoo.addons.pan_marketing_automation_sms.models.sms_sms"


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestSmsSend(SmsCommon, HttpCase):
    def test_goes_out_once(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        call = self.add_activity(campaign, "Call", text)
        self.go(campaign)
        self.assertEqual(self.numbers(), [self.number(i) for i in range(3)])
        body = dict(self.texts)[self.number(1)]
        self.assertTrue(body.startswith("Hello Contact 1, see http"), body)
        self.assertNotIn("www.example.com", body, "The link is tracked")
        self.assertIn("STOP SMS", body)
        self.assertEqual(set(self.activities(text).mapped("state")), {"done"})
        self.assertEqual(
            set(self.trace(text, self.contacts).mapped("trace_status")), {"pending"}
        )
        self.assertEqual(len(self.activities(call)), 3)
        self.assertEqual(text.pan_mailing_id.state, "draft")
        self.assertEqual((text.pan_sent_count, text.pan_opened_count), (3, 0))
        self.work(hours=1)
        self.assertEqual(self.texts, [])
        self.assertEqual(set(self.activities(call).mapped("state")), {"done"})
        late = self.make_contacts(1, start=7, phone=self.number(7))
        self.work(hours=2)
        self.assertEqual(self.numbers(), [self.number(7)], "The mailing is not done")
        self.assertIn(
            "Hello Contact 7",
            late.message_ids.filtered(lambda m: m.message_type == "sms").body,
        )

    def test_to_an_archived_record(self):
        self.contacts[0].active = False
        campaign = self.make_campaign(pan_include_archived=True)
        self.add_sms(campaign, "Text")
        self.go(campaign)
        self.assertEqual(self.numbers(), [self.number(i) for i in range(3)])

    def test_links_of_the_company(self):
        site = "https://www.other.example.com"
        with self.other_company(site) as company:
            campaign = self.make_campaign(company_id=company.id)
            self.add_sms(campaign, "Text")
            self.go(campaign)
        self.assertEqual(len(self.texts), 3)
        for _number, body in self.texts:
            self.assertRegex(body, f"see {site}/r/\\w+/s/\\d+")
            self.assertIn(f"{site}/sms/", body)

    def test_left_out_and_failed(self):
        contacts = self.contacts | self.make_contacts(6, start=3)
        no_number, wrong, blacklisted, credit, format_, broken, other = contacts[2:9]
        no_number.phone = False
        wrong.phone = "12"
        for i, contact in enumerate((blacklisted, credit, format_, broken, other), 10):
            contact.phone = self.number(i)
        self.env["phone.blacklist"].add(blacklisted._phone_format())
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        after = self.add_activity(campaign, "After", text)
        clicked = self.add_activity(campaign, "Not clicked", text, "sms_not_clicked")
        self.go(
            campaign,
            {
                self.number(11): "insufficient_credit",
                self.number(12): "wrong_number_format",
                self.number(13): "incompatible_content",
            },
        )
        self.work(minutes=1)
        expected = {
            no_number: ("cancel", "Missing Number"),
            wrong: ("cancel", "Wrong Number Format"),
            blacklisted: ("cancel", "Blacklisted"),
            credit: ("error", "Insufficient Credit"),
            format_: ("cancel", "Wrong Number Format"),
            broken: ("error", "Unknown error: incompatible_content"),
            other: ("done", False),
        }
        for contact, (state, reason) in expected.items():
            step = self.activities(text, contact)
            self.assertEqual(
                (step.state, step.pan_reason), (state, reason), contact.name
            )
            goes_on = {"done"} if state != "error" else set()
            self.assertEqual(
                set(self.activities(after, contact).mapped("state")), goes_on
            )
            went = {"done"} if state == "done" else set()
            self.assertEqual(
                set(self.activities(clicked, contact).mapped("state")), went
            )
        self.assertEqual(
            (text.pan_sent_count, text.pan_failed_count, text.pan_left_out_count),
            (3, 2, 4),
        )
        with self.after(minutes=2):
            self.activities(text, credit).retry()
        self.work(minutes=2)
        self.assertEqual(self.numbers(), [self.number(11)])
        self.assertEqual(self.activities(text, credit).state, "done")

    def test_provider_that_does_not_answer(self):
        """It may have gone, so nobody gets it again by itself."""
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        with mute_logger(LOG):
            self.go(campaign, error=AccessError("The request timed out."))
        steps = self.activities(text)
        self.assertEqual(set(steps.mapped("state")), {"error"})
        self.assertIn("The request timed out.", steps[0].pan_reason)
        self.assertIn("check before you retry", steps[0].pan_reason)
        self.work(days=1)
        self.assertEqual(self.requests, 0)
        self.report(steps[0].pan_trace_ids, "delivered")
        self.assertEqual(steps[0].state, "done", "The report says that it went")
        (steps - steps[0]).retry()
        self.work(days=1)
        self.assertEqual(len(self.texts), 2)
        self.assertEqual(set(steps.mapped("state")), {"done"})

    def test_account_without_credit(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        with mute_logger(LOG):
            self.go(campaign, error=InsufficientCreditError("No credit"))
        self.assertEqual(
            set(self.activities(text).mapped("pan_reason")), {"Insufficient Credit"}
        )

    def test_sent_stays_sent(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        options = {"trigger_interval": 1, "trigger_interval_type": "days"}
        not_clicked = self.add_activity(
            campaign, "Not clicked", text, "sms_not_clicked", **options
        )
        bounced = self.add_activity(campaign, "Bounced", text, "sms_bounce")
        self.go(campaign)
        arrived, refused, expired = self.contacts
        trace = self.trace(text, self.contacts)
        by_contact = {t.res_id: t for t in trace}
        with self.after(hours=1):
            self.report(by_contact[arrived.id], "delivered")
            uuids = by_contact[refused.id].sudo().sms_tracker_ids.mapped("sms_uuid")
            self.env.flush_all()
            self.make_jsonrpc_request(
                "/sms/status",
                {"message_statuses": [{"sms_status": "rejected", "uuids": uuids}]},
            )
            self.env.invalidate_all()
            self.report(by_contact[expired.id], "not_delivered")
        self.assertEqual(set(self.activities(text).mapped("state")), {"done"})
        self.assertEqual((text.pan_sent_count, text.pan_bounced_count), (3, 2))
        self.work(days=2)
        self.assertEqual(self.texts, [])
        states = {
            contact: (
                self.activities(not_clicked, contact).state,
                self.activities(bounced, contact).state,
            )
            for contact in self.contacts
        }
        self.assertEqual(states[arrived], ("done", "scheduled"))
        self.assertEqual(states[refused], ("rejected", "done"))
        self.assertEqual(states[expired], ("rejected", "done"))
        self.assertEqual(
            self.activities(not_clicked, refused).pan_reason,
            "The text message was not delivered",
        )

    def test_click(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text", text="See https://www.example.com/offer")
        options = {"trigger_interval": 1, "trigger_interval_type": "days"}
        clicked = self.add_activity(campaign, "Clicked", text, "sms_click")
        silent = self.add_activity(
            campaign, "Not clicked", text, "sms_not_clicked", **options
        )
        self.go(campaign)
        contact = self.contacts[1]
        body = dict(self.texts)[self.number(1)]
        link = next(word for word in body.split() if "/r/" in word)
        self.env.flush_all()
        with self.after(hours=1):
            response = self.url_open(
                "/r/" + link.split("/r/")[1], allow_redirects=False
            )
        self.assertEqual(response.status_code, 301)
        self.assertIn("www.example.com/offer", response.headers["Location"])
        self.env.invalidate_all()
        # The report that it arrived comes after the click.
        self.report(self.trace(text, contact), "delivered")
        self.click_sms(text, contact, hours=2)
        self.work(days=2)
        self.assertEqual(self.activities(clicked, contact).state, "done")
        self.assertEqual(self.activities(silent, contact).state, "rejected")
        self.assertEqual(
            self.activities(silent, contact).pan_reason, "The text message was clicked"
        )
        others = self.contacts - contact
        self.assertEqual(set(self.activities(silent, others).mapped("state")), {"done"})
        self.assertEqual(
            set(self.activities(clicked, others).mapped("state")), {"scheduled"}
        )
        self.assertEqual((text.pan_clicked_count, text.pan_opened_count), (1, 0))

    def test_one_text_to_a_number(self):
        self.contacts[1].phone = self.contacts[0].phone
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        self.go(campaign)
        self.assertEqual(self.numbers(), [self.number(0), self.number(2)])
        self.assertEqual(
            self.activities(text, self.contacts[1]).pan_reason, "Duplicate"
        )
        late = self.make_contacts(1, start=8, phone=self.number(2))
        self.work(hours=1)
        self.assertEqual(self.texts, [])
        self.assertEqual(self.activities(text, late).pan_reason, "Duplicate")

    def test_test_goes_to_the_tester_only(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        contact = self.contacts[0]
        participant = campaign.env["automation.record"].create(
            {
                "configuration_id": campaign.id,
                "model": "res.partner",
                "res_id": contact.id,
                "is_test": True,
                "automation_step_ids": [
                    (
                        0,
                        0,
                        {
                            "configuration_step_id": text.id,
                            "scheduled_date": "2020-01-01",
                        },
                    )
                ],
            }
        )
        step = participant.automation_step_ids
        self.user_marketing.partner_id.phone = False
        with self.provider(), mute_logger(LOG):
            step.run()
            self.assertEqual(step.state, "error")
            self.assertIn("your own phone number", step.pan_reason)
            self.assertEqual(self.texts, [])
            step.sudo().state = "scheduled"
            self.user_marketing.partner_id.phone = self.number(99)
            step.run()
        self.assertEqual(step.state, "done")
        self.assertEqual(self.numbers(), [self.number(99)])
        self.assertIn("Hello Contact 0", self.texts[0][1])
        self.assertFalse(text.pan_mailing_id.mailing_trace_ids)
        self.assertEqual(text.pan_sent_count, 0)

    def test_stop_and_start_again(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text", trigger_interval=1)
        self.go(campaign)
        campaign.done_automation()
        self.work(hours=2)
        self.assertEqual(self.texts, [])
        with self.after(hours=3):
            campaign.start_automation()
        self.work(hours=3)
        self.work(hours=4)
        self.assertEqual(self.texts, [])
        self.assertEqual(set(self.activities(text).mapped("state")), {"done"})

    def test_queue_leaves_running_texts(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        Step = self.registry["automation.record.step"]
        with (
            patch.object(self.registry["sms.sms"], "_pan_send", lambda *a: None),
            patch.object(Step, "_pan_settle", lambda *a, **k: None),
        ):
            self.go(campaign)
        steps = self.activities(text)
        self.assertEqual(set(steps.mapped("state")), {"running"})
        rows = steps._pan_sms_rows()
        self.assertEqual(rows.mapped("state"), ["outgoing"] * 3)
        plain = self.env["sms.sms"].create({"number": self.number(50), "body": "Hi"})
        with (
            self.provider(),
            patch.object(self.registry["ir.cron"], "_commit_progress"),
        ):
            self.env["sms.sms"]._process_queue()
        self.assertEqual(self.numbers(), [self.number(50)])
        self.assertEqual(plain.state, "pending")
        self.assertEqual(rows.mapped("state"), ["outgoing"] * 3)

    def test_company_has_the_account(self):
        company = self.env["res.company"].create({"name": "Other company"})
        self.user_marketing.company_ids += company
        campaign = self.make_campaign(company_id=company.id)
        self.add_sms(campaign, "Text")
        seen = []
        Api = "odoo.addons.sms.tools.sms_api.SmsApi.__init__"

        def init(api, env, account=None):
            seen.append(env.company)
            api.env, api.company, api.account = env, env.company, account

        with patch(Api, init):
            self.go(campaign)
        self.assertEqual(seen, [company])
        self.assertEqual(len(self.texts), 3)

    def test_sending_hours(self):
        """No text message at night, and each one once."""
        campaign = self.make_campaign(pan_send_hours=True)
        text = self.add_sms(campaign, "Text")
        self.env.company.partner_id.tz = "UTC"
        self.start_time = self.start_time.replace(hour=3)
        self.go(campaign)
        self.assertEqual(self.texts, [])
        self.work(hours=5)
        self.assertEqual(len(self.texts), 3)
        self.work(hours=6)
        self.assertEqual(self.texts, [])
        self.assertEqual(set(self.activities(text).mapped("state")), {"done"})
