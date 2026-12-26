# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo.tests import HttpCase, tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestOptOut(CampaignCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.news, cls.offers = cls.env["mailing.list"].create(
            [{"name": "News", "is_public": True}, {"name": "Offers", "is_public": True}]
        )

    def subscribe(self, email, mailing_lists, opt_out=False):
        return self.env["mailing.contact"].create(
            {
                "email": email,
                "subscription_ids": [
                    (0, 0, {"list_id": mlist.id, "opt_out": opt_out})
                    for mlist in mailing_lists
                ],
            }
        )

    def series(self, **vals):
        campaign = self.make_campaign(**vals)
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        call = self.add_activity(campaign, "Call", second)
        return campaign, first, second, call

    def one_click(self, record):
        mail = next(m for m in self._mails if m["email_to"] == [record.email_formatted])
        url = mail["headers"]["List-Unsubscribe"].strip("<>")
        return self.url_open(re.sub(r"^https?://[^/]+", "", url), method="POST")

    def test_one_click_from_a_list(self):
        campaign, _first, second, call = self.series(
            pan_mailing_list_ids=[(6, 0, self.news.ids)]
        )
        contact = self.contacts[0]
        member = self.subscribe(contact.email, self.news | self.offers)
        self.go(campaign)
        self.assertEqual(self.one_click(contact).status_code, 200)
        self.env.invalidate_all()
        opted = {s.list_id: s.opt_out for s in member.subscription_ids}
        self.assertEqual(opted, {self.news: True, self.offers: False})
        self.assertFalse(
            self.env["mail.blacklist"].search([("email", "=", contact.email)])
        )
        planned = self.activities(second, contact)
        self.assertEqual((planned.state, planned.pan_reason), ("cancel", "Opted Out"))
        self.assertTrue(planned.record_id.pan_unsubscribed)
        self.work(hours=2)
        self.assertEqual(len(self._mails), 2)
        self.assertNotIn(contact.email_formatted, self.sent_to())
        self.assertEqual(
            self.activities(call, contact).state, "done", "No mail, so it goes on"
        )

    def test_unsubscribe_who_is_on_no_list(self):
        campaign, _first, _second, _call = self.series(
            pan_mailing_list_ids=[(6, 0, self.news.ids)]
        )
        contact = self.contacts[0]
        self.go(campaign)
        self.one_click(contact)
        subscription = self.env["mailing.subscription"].search(
            [
                ("contact_id.email_normalized", "=", contact.email),
                ("list_id", "=", self.news.id),
            ]
        )
        self.assertTrue(subscription.opt_out)
        other = self.make_campaign(
            name="Other", pan_mailing_list_ids=[(6, 0, self.news.ids)]
        )
        self.add_mailing(other, "Other")
        self.go(other, hours=3)
        self.assertNotIn(contact.email_formatted, self.sent_to())

    def test_without_a_list_it_is_the_blacklist(self):
        campaign, first, second, _call = self.series()
        contact = self.contacts[0]
        reward = self.add_activity(campaign, "Reward", first, "mail_click")
        self.go(campaign)
        self.one_click(contact)
        self.env.invalidate_all()
        self.assertTrue(
            self.env["mail.blacklist"].search([("email", "=", contact.email)])
        )
        self.assertEqual(self.activities(second, contact).state, "cancel")
        trace = self.trace(first, contact)
        self.assertFalse(trace.links_click_datetime, "Unsubscribing is no click")
        self.assertEqual(self.activities(reward, contact).state, "scheduled")
        self.assertFalse(self.activities(reward, contact).scheduled_date)

    def test_link_in_an_archived_campaign(self):
        campaign, _first, _second, _call = self.series(
            pan_mailing_list_ids=[(6, 0, self.news.ids)]
        )
        contact = self.contacts[0]
        self.subscribe(contact.email, self.news)
        self.go(campaign)
        campaign.done_automation()
        campaign.action_archive()
        body = next(
            m["body"] for m in self._mails if m["email_to"] == [contact.email_formatted]
        )
        url = re.search(
            r'href="https?://[^/]+(/mailing/\d+/confirm_unsubscribe[^"]+)"', body
        )
        path = url.group(1).replace("&amp;", "&")
        self.assertEqual(self.url_open(path).status_code, 200)
        self.assertEqual(
            self.url_open(
                path.replace("confirm_unsubscribe", "unsubscribe")
            ).status_code,
            200,
        )
        self.env.invalidate_all()
        self.assertTrue(self.news.subscription_ids.opt_out)

    def test_guessed_link(self):
        campaign, first, _second, _call = self.series()
        contact = self.contacts[0]
        self.go(campaign)
        path = f"/mailing/{first.pan_mailing_id.id}/unsubscribe_oneclick"
        query = f"?document_id={contact.id}&email={contact.email}&hash_token=guess"
        self.assertEqual(self.url_open(path + query, method="POST").status_code, 401)
        self.env.invalidate_all()
        self.assertFalse(
            self.env["mail.blacklist"].search([("email", "=", contact.email)])
        )

    def test_opted_out_before(self):
        campaign, first, _second, _call = self.series(
            pan_mailing_list_ids=[(6, 0, (self.news | self.offers).ids)]
        )
        self.subscribe(self.contacts[0].email.upper(), self.news, opt_out=True)
        self.subscribe(self.contacts[1].email, self.news, opt_out=True)
        self.subscribe(self.contacts[1].email, self.offers)
        self.go(campaign)
        self.assertEqual(
            self.sent_to(),
            sorted(c.email_formatted for c in self.contacts[1:]),
            "As Odoo does",
        )
        activity = self.activities(first, self.contacts[0])
        self.assertEqual((activity.state, activity.pan_reason), ("cancel", "Opted Out"))

    def test_blacklist_and_not_opened(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        reminder = self.add_mailing(
            campaign, "Reminder", first, "mail_not_open", trigger_interval=1
        )
        call = self.add_activity(campaign, "Call", first)
        self.env["mail.blacklist"]._add(self.contacts[0].email)
        self.go(campaign)
        activity = self.activities(first, self.contacts[0])
        self.assertEqual(
            (activity.state, activity.pan_reason), ("cancel", "Blacklisted Address")
        )
        self.assertFalse(self.activities(reminder, self.contacts[0]))
        self.assertEqual(self.activities(call, self.contacts[0]).state, "done")
        self.env["mail.blacklist"]._add(self.contacts[1].email)
        self.work(hours=2)
        self.assertEqual(self.sent_to(), [self.contacts[2].email_formatted])

    def test_template_step_too(self):
        campaign = self.make_campaign(pan_mailing_list_ids=[(6, 0, self.news.ids)])
        template = self.env["mail.template"].create(
            {
                "name": "Follow up",
                "model_id": campaign.model_id.id,
                "subject": "Hello",
                "body_html": "<p>Hello</p>",
                "email_to": "{{ object.email }}",
                "use_default_to": False,
            }
        )
        step = self.add_step(
            campaign, "Follow up", step_type="mail", mail_template_id=template.id
        )
        self.subscribe(self.contacts[0].email, self.news, opt_out=True)
        self.env["mail.blacklist"]._add(self.contacts[1].email)
        self.go(campaign)
        self.assertEqual(len(self._mails), 1)
        self.assertEqual(
            self.activities(step).mapped("pan_reason"),
            ["Opted Out", "Blacklisted Address", False],
        )
        done = self.activities(step, self.contacts[2])
        self.assertEqual((done.state, done.mail_status), ("done", "sent"))
