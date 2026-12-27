# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo.tests import HttpCase, tagged

from .common import BODY, CampaignCommon

BUTTON = BODY + '<a href="/campaign/confirm">Confirm</a>'


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestConfirmOnce(CampaignCommon, HttpCase):
    """A campaign with the confirm button in two mails. A participant confirms once."""

    def setUp(self):
        super().setUp()
        self.campaign = self.make_campaign()
        button = {"body_html": BUTTON, "body_arch": BUTTON}
        wait = {"trigger_interval": 2, "trigger_interval_type": "days"}
        self.first = self.add_mailing(self.campaign, "First", mailing=button)
        self.reminder = self.add_mailing(
            self.campaign,
            "Reminder",
            self.first,
            "mail_not_confirm",
            mailing=button,
            **wait,
        )
        self.last = self.add_mailing(
            self.campaign, "Last", self.reminder, "mail_not_confirm", **wait
        )
        self.welcome = self.add_mailing(
            self.campaign, "Welcome", self.first, "mail_confirm"
        )
        self.welcome_2 = self.add_mailing(
            self.campaign, "Welcome", self.reminder, "mail_confirm"
        )
        self.bye = self.add_mailing(
            self.campaign,
            "Bye",
            self.first,
            "mail_not_confirm",
            **{**wait, "trigger_interval": 7},
        )
        self.contact = self.contacts[0]

    def begin(self):
        """First and Reminder went out. The links in them, for one contact."""
        self.go(self.campaign)
        links = [self.link()]
        self.work(days=3)
        self.assertEqual(self.activities(self.reminder, self.contact).state, "done")
        return [*links, self.link()]

    def link(self):
        body = next(
            m["body"] for m in self._mails if self.contact.email in m["email_to"][0]
        )
        return re.search(r'href="https?://[^/]+(/campaign/confirm/[^"]+)"', body)[1]

    def press(self, path, page=None, **delta):
        """The button, on this page or on one that is opened now."""
        with self.after(**delta):
            page = page or self.url_open(path).text
            token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
            answer = self.url_open(path, data={"csrf_token": token}).text
        self.env.invalidate_all()
        return answer

    def got(self, contact=None):
        """What went out to this contact until long after the last activity."""
        subjects = []
        contact = contact or self.contact
        for days in (4, 6, 8, 20):
            self.work(days=days)
            subjects += [
                mail["subject"].split(" for ")[0]
                for mail in self._mails
                if contact.email in mail["email_to"][0]
            ]
        return sorted(subjects)

    def test_by_the_first_mail_after_the_reminder(self):
        first, _reminder = self.begin()
        self.assertIn("Thank you", self.press(first, days=3, hours=1))
        self.assertEqual(self.got(), ["Welcome"])
        waited = self.activities(self.welcome_2, self.contact)
        self.assertEqual(waited.state, "rejected")
        self.assertEqual(waited.pan_reason, "Confirmed in another mail")
        self.assertEqual(waited.record_id.state, "done")

    def test_by_the_reminder(self):
        first, reminder = self.begin()
        self.press(reminder, days=3, hours=1)
        self.assertNotIn('name="csrf_token"', self.url_open(first).text)
        self.assertEqual(self.got(), ["Welcome"])
        self.assertEqual(
            self.activities(self.bye, self.contact).pan_reason,
            "The address was confirmed",
        )

    def test_by_both(self):
        first, reminder = self.begin()
        page = self.url_open(reminder).text
        self.press(first, days=3, hours=1)
        self.assertIn("Thank you", self.press(reminder, page, days=3, hours=2))
        self.assertFalse(self.activities(self.reminder, self.contact).pan_confirmed_on)
        self.assertTrue(
            self.trace(self.reminder, self.contact).links_click_datetime,
            "That mail was opened and clicked as well",
        )
        self.assertEqual(self.got(), ["Welcome"])

    def test_who_does_not_confirm(self):
        self.begin()
        self.assertEqual(self.got(), ["Bye", "Last"])

    def test_before_the_reminder(self):
        self.go(self.campaign)
        self.press(self.link(), hours=1)
        self.assertEqual(self.got(), ["Welcome"])
        self.assertFalse(self.activities(self.reminder, self.contact).pan_trace_ids)

    def test_a_mail_that_goes_out_after_confirming(self):
        """Nothing starts by its button, nor does somebody wait for that."""
        button = {"body_html": BUTTON, "body_arch": BUTTON}
        news = self.add_mailing(
            self.campaign,
            "News",
            self.first,
            "after_step",
            trigger_interval=5,
            trigger_interval_type="days",
            mailing=button,
        )
        again = self.add_mailing(self.campaign, "Again", news, "mail_confirm")
        remind = self.add_mailing(self.campaign, "Remind", news, "mail_not_confirm")
        first, _reminder = self.begin()
        self.press(first, days=3, hours=1)
        self.assertEqual(self.got(), ["News", "Welcome"])
        for step in (again, remind):
            self.assertEqual(self.activities(step, self.contact).state, "rejected")

    def test_added_later(self):
        """Update Participants: for who confirmed by the mail it comes after."""
        first, _reminder = self.begin()
        self.press(first, days=3, hours=1)
        self.assertEqual(self.got(), ["Welcome"])
        added = self.add_mailing(self.campaign, "More", self.first, "mail_confirm")
        other = self.add_mailing(
            self.campaign, "Welcome", self.reminder, "mail_confirm"
        )
        unconfirmed = self.add_mailing(
            self.campaign, "Late", self.reminder, "mail_not_confirm"
        )
        with self.after(days=21), self.outbox():
            self.campaign.update_participants()
            self.job()
        got = [
            m["subject"] for m in self._mails if self.contact.email in m["email_to"][0]
        ]
        self.assertEqual(got, [f"More for {self.contact.name}"])
        self.assertEqual(self.activities(added, self.contact).state, "done")
        for step in (other, unconfirmed):
            self.assertEqual(self.activities(step, self.contact).state, "rejected")
        silent = self.activities(unconfirmed, self.contacts[1])
        self.assertEqual(silent.state, "done")

    def test_retry(self):
        """Of what was cancelled before somebody confirmed, and of what waited."""
        first, _reminder = self.begin()
        last = self.activities(self.last, self.contact)
        last.cancel()
        self.press(first, days=3, hours=1)
        welcome = self.activities(self.welcome, self.contact)
        welcome.cancel()
        waited = self.activities(self.welcome_2, self.contact)
        with self.after(days=3, hours=2):
            (last | waited).retry()
        self.assertEqual(self.got(), [])
        self.assertEqual(set((last | waited).mapped("state")), {"rejected"})
        with self.after(days=20):
            welcome.retry()
        self.assertEqual(self.got(), ["Welcome"], "This one was for them")

    def test_in_a_test(self):
        """The same for who tries the campaign out."""
        wizard = self.env["automation.configuration.test"].create(
            {
                "configuration_id": self.campaign.id,
                "resource_ref": f"res.partner,{self.contact.id}",
            }
        )
        wizard.test_record()
        steps = self.env["automation.record.step"].search(
            [("configuration_id", "=", self.campaign.id), ("is_test", "=", True)]
        )
        with self.outbox():
            steps.run()
        reminder = steps.child_ids.filtered(
            lambda s: s.configuration_step_id == self.reminder
        )
        with self.outbox():
            reminder.run()
        reminder._pan_confirm()
        ends = {
            s.configuration_step_id: s.state
            for s in steps.record_id.automation_step_ids
        }
        self.assertEqual(ends[self.bye], "rejected")
        self.assertEqual(ends[self.welcome], "rejected")
        self.assertEqual(ends[self.welcome_2], "scheduled")
