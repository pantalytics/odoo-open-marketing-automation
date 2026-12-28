# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytz

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestPlan(CampaignCommon):
    """When an activity runs, and when it does not."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.birthday = cls.env["ir.model.fields"].create(
            {
                "name": "x_birthday",
                "field_description": "Birthday",
                "model_id": cls.env["ir.model"]._get("res.partner").id,
                "ttype": "date",
            }
        )

    def test_units(self):
        campaign = self.make_campaign()
        units = {"hours": 1, "days": 1, "weeks": 1, "months": 1}
        steps = {
            unit: self.add_activity(
                campaign, unit, trigger_interval=number, trigger_interval_type=unit
            )
            for unit, number in units.items()
        }
        campaign.sudo().company_id.partner_id.tz = "UTC"
        with self.after():
            campaign.start_automation()
            self.intake()
        start = self.start_time
        for unit, days in (("days", 1), ("weeks", 7)):
            planned = self.activities(steps[unit])[0].scheduled_date
            self.assertEqual(planned, start + timedelta(minutes=5, days=days))
        month = self.activities(steps["months"])[0].scheduled_date
        self.assertEqual(month.day, min(start.day, month.day))
        self.assertIn((month - start).days, range(28, 32))
        self.assertEqual(steps["weeks"].trigger_interval_hours, 168)

    def dated(self, **vals):
        campaign = self.make_campaign()
        vals = {
            "trigger_date_kind": "date",
            "trigger_date_field_id": self.birthday.id,
            "trigger_interval_type": "days",
            **vals,
        }
        return campaign, self.add_mailing(campaign, "Birthday", **vals)

    def today(self):
        """The company's day: late in the evening it is a day ahead of UTC."""
        zone = pytz.timezone(self.env.company.partner_id.tz)
        return pytz.utc.localize(self.start_time).astimezone(zone).date()

    def test_date_on_the_record(self):
        campaign, step = self.dated(trigger_interval=-7)
        today = self.today()
        soon, empty, passed = self.contacts
        soon.x_birthday = today + timedelta(days=10)
        passed.x_birthday = today - timedelta(days=30)
        self.go(campaign)
        self.assertEqual(self._mails, [])
        self.assertEqual(self.activities(step, empty).state, "rejected")
        self.assertEqual(
            self.activities(step, empty).pan_reason, "The record has no date"
        )
        self.assertEqual(self.activities(step, passed).state, "rejected")
        self.assertEqual(
            self.activities(step, passed).pan_reason, "The date has passed"
        )
        self.work(days=1)
        self.assertEqual(self._mails, [])
        self.work(days=4)
        self.assertEqual(self.sent_to(), [soon.email_formatted])

    def test_date_moves(self):
        campaign, step = self.dated()
        today = self.today()
        self.contacts.x_birthday = today + timedelta(days=5)
        self.go(campaign)
        earlier, later, late = self.contacts
        earlier.x_birthday = today + timedelta(days=2)
        later.x_birthday = today + timedelta(days=9)
        self.work(days=2)
        self.assertEqual(self.sent_to(), [earlier.email_formatted])
        with self.after(days=6), self.outbox():
            self.job()  # the plan is looked at again when it is due
        self.assertEqual(self.sent_to(), [late.email_formatted])
        self.work(days=10)
        self.assertEqual(self.sent_to(), [later.email_formatted])

    def test_day_in_the_company_time_zone(self):
        _campaign, step = self.dated()
        contact = self.contacts[0]
        contact.x_birthday = date(2027, 7, 14)
        self.assertEqual(step._pan_record_date(contact), datetime(2027, 7, 13, 22, 0))
        contact.x_birthday = date(2027, 1, 14)
        self.assertEqual(step._pan_record_date(contact), datetime(2027, 1, 13, 23, 0))
        # A week before the first day of summer time is still midnight.
        contact.x_birthday = date(2027, 4, 1)
        step.trigger_interval = -7
        self.assertEqual(
            step._pan_shift(step._pan_record_date(contact)),
            datetime(2027, 3, 24, 23, 0),
        )

    def test_filter_on_an_activity(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        dutch = self.add_mailing(
            campaign,
            "Dutch",
            first,
            domain="[('country_id.code', '=', 'NL')]",
            trigger_interval=1,
        )
        after = self.add_activity(campaign, "After", dutch)
        self.go(campaign)
        fits = self.contacts[0]
        fits.country_id = self.env.ref("base.nl")
        self.work(hours=2)
        self.assertEqual(self.sent_to(), [fits.email_formatted])
        self.assertEqual(
            self.activities(dutch).mapped("state"), ["done", "rejected", "rejected"]
        )
        self.assertEqual(self.activities(after).record_id.res_id, fits.id)
        self.assertEqual(dutch.pan_matching_count, 1)
        self.assertEqual(first.pan_matching_count, 3)

    def test_expiry_of_a_click(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        call = self.add_activity(
            campaign,
            "Call",
            first,
            "mail_click",
            expiry=True,
            expiry_interval=2,
            expiry_interval_type="days",
        )
        self.go(campaign)
        in_time, too_late = self.contacts[:2]
        self.click(first, in_time, days=1)
        self.work(days=1)
        self.work(days=3)
        self.click(first, too_late, days=3)
        self.work(days=3)
        self.assertEqual(self.activities(call, in_time).state, "done")
        self.assertEqual(self.activities(call, too_late).state, "expired")
        self.assertFalse(too_late.activity_ids)

    def test_not_clicked_counts_from_sending(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        options = {"trigger_interval": 3, "trigger_interval_type": "days"}
        not_clicked = self.add_activity(
            campaign, "Not clicked", first, "mail_not_clicked", **options
        )
        not_replied = self.add_activity(
            campaign, "Not replied", first, "mail_not_reply", **options
        )
        not_opened = self.add_activity(
            campaign, "Not opened", first, "mail_not_open", **options
        )
        self.go(campaign)
        never, opened, clicked = self.contacts
        with self.after(days=2):
            self.trace(first, opened).set_opened()
        for _i in range(3):
            self.click(first, clicked, days=2)
        self.work(days=2, hours=23)
        self.assertFalse(self.contacts.activity_ids)
        self.work(days=3, hours=1)
        self.assertEqual(
            self.activities(not_clicked).mapped("state"), ["done", "done", "rejected"]
        )
        self.assertEqual(self.activities(not_replied).mapped("state"), ["done"] * 3)
        self.assertEqual(
            self.activities(not_opened).mapped("state"),
            ["done", "rejected", "rejected"],
        )
        self.assertEqual(self.activities(first, clicked).pan_trace_status, "open")

    def test_clicked_three_times(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_activity(campaign, "Call", first, "mail_click")
        self.go(campaign)
        for _i in range(3):
            self.click(first, self.contacts[0], hours=1)
            self.work(hours=1)
        self.assertEqual(len(self.contacts[0].activity_ids), 1)

    def test_replied(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        thanks = self.add_activity(campaign, "Thanks", first, "mail_reply")
        silent = self.add_activity(
            campaign, "Silent", first, "mail_not_reply", trigger_interval=1
        )
        self.go(campaign)
        contact = self.contacts[0]
        with self.after(minutes=30):
            self.env["mailing.trace"].set_replied(
                domain=[("message_id", "=", self.trace(first, contact).message_id)]
            )
        self.work(hours=2)
        self.assertEqual(
            self.activities(thanks).mapped("state"), ["done", "scheduled", "scheduled"]
        )
        self.assertEqual(
            self.activities(silent).mapped("state"), ["rejected", "done", "done"]
        )

    def test_bounced(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        others = [
            self.add_activity(campaign, name, first, name, trigger_interval=1)
            for name in (
                "mail_not_open",
                "mail_not_clicked",
                "mail_not_reply",
                "mail_click",
            )
        ]
        wrong = self.add_activity(campaign, "Wrong address", first, "mail_bounce")
        self.go(campaign)
        contact = self.contacts[0]
        with self.after(minutes=30):
            self.gateway_mail_trace_bounce(first.pan_mailing_id, contact)
        self.work(hours=2)
        self.assertEqual(self.activities(wrong, contact).state, "done")
        for step in others:
            self.assertEqual(self.activities(step, contact).state, "rejected")
            self.assertEqual(
                self.activities(step, contact).pan_reason, "The mail bounced"
            )
        self.assertEqual(self.activities(others[0], self.contacts[1]).state, "done")

    def test_activity_of_a_colleague(self):
        campaign = self.make_campaign()
        call = self.add_activity(campaign, "Call")
        done = self.add_activity(campaign, "Done", call, "activity_done")
        dropped = self.add_activity(campaign, "Dropped", call, "activity_cancel")
        late = self.add_activity(
            campaign, "Late", call, "activity_not_done", trigger_interval=1
        )
        self.go(campaign)
        first, second, _third = self.contacts
        with self.after(minutes=30):
            first.activity_ids.action_done()
            second.activity_ids.unlink()
        self.work(hours=2)
        states = {
            step.name: self.activities(step).mapped("state")
            for step in (done, dropped, late)
        }
        self.assertEqual(
            states,
            {
                "Done": ["done", "rejected", "scheduled"],
                "Dropped": ["rejected", "done", "scheduled"],
                "Late": ["rejected", "done", "done"],
            },
        )

    def test_unique_field_has_to_be_stored(self):
        campaign = self.make_campaign()
        campaign.field_id = self.env["ir.model.fields"]._get("res.partner", "email")
        not_stored = self.env["ir.model.fields"].search(
            [
                ("model", "=", "res.partner"),
                ("store", "=", False),
                ("ttype", "=", "char"),
            ],
            limit=1,
        )
        with self.assertRaises(ValidationError):
            campaign.field_id = not_stored

    def test_click_after_it_expired(self):
        """Clicked before the job came by to expire it."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        call = self.add_activity(
            campaign, "Call", first, "mail_click", expiry=True, expiry_interval=2
        )
        self.go(campaign)
        self.click(first, self.contacts[0], hours=3)
        self.assertEqual(self.activities(call, self.contacts[0]).state, "expired")

    def test_retry_what_expired(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=1)
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
        self.work(hours=2)
        activity = self.activities(first, self.contacts[0])
        self.assertEqual(activity.state, "expired")
        with self.after(hours=3), self.outbox():
            activity.with_user(self.user_marketing).retry()
            self.job()
        self.assertEqual(activity.state, "done", "A person asked for it")

    def test_wakes_the_job_once_a_minute(self):
        campaign = self.make_campaign()
        first = self.add_activity(campaign, "First")
        self.add_activity(campaign, "Second", first, trigger_interval=2)
        self.make_contacts(10, start=10)
        cron = self.env.ref("automation_oca.cron_step_execute")
        triggers = self.env["ir.cron.trigger"]
        self.go(campaign)
        later = triggers.search(
            [("cron_id", "=", cron.id), ("call_at", ">", self.start_time.replace())]
        ).filtered(lambda t: t.call_at.hour == (self.start_time.hour + 2) % 24)
        self.assertEqual(len(later), 1)

    def test_wakes_the_job_once_a_batch(self):
        campaign = self.make_campaign()
        first = self.add_action(campaign, "First", "pass")
        self.add_activity(campaign, "Second", first, trigger_interval=2)
        Step = self.registry["automation.record.step"]
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            with patch.object(Step, "_pan_trigger_cron") as wake:
                self.job()
        self.assertEqual(set(self.activities(first).mapped("state")), {"done"})
        self.assertEqual(wake.call_count, 1)
