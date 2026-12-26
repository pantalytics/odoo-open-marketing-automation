# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from urllib.parse import urlencode

from odoo.tests import HttpCase, tagged

from .common import SmsCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestSmsOptOut(SmsCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.news, cls.offers = cls.env["mailing.list"].create(
            [{"name": "News"}, {"name": "Offers"}]
        )

    def subscribe(self, lists, opt_out=False, **vals):
        return self.env["mailing.contact"].create(
            {
                "subscription_ids": [
                    (0, 0, {"list_id": mlist.id, "opt_out": opt_out}) for mlist in lists
                ],
                **vals,
            }
        )

    def opt_out(self, step, contact, number=None):
        """What the page behind the link does when somebody fills in a number."""
        trace = self.trace(step, contact).sudo()
        self.env.flush_all()
        response = self.url_open(
            f"/sms/{step.pan_mailing_id.id}/unsubscribe/{trace.sms_code}?"
            + urlencode({"sms_number": number or trace.sms_number})
        )
        self.assertEqual(response.status_code, 200)
        self.env.invalidate_all()

    def series(self, campaign=None):
        campaign = campaign or self.make_campaign()
        first = self.add_sms(campaign, "First")
        second = self.add_sms(campaign, "Second", first, trigger_interval=1)
        mail = self.add_mailing(campaign, "Mail", second)
        call = self.add_tag(campaign, "Tag", mail)
        return campaign, first, second, mail, call

    def test_link_without_a_list(self):
        campaign, first, second, mail, call = self.series()
        self.go(campaign)
        contact = self.contacts[0]
        self.opt_out(first, contact)
        blacklist = self.env["phone.blacklist"].search([])
        self.assertIn(self.number(0), blacklist.mapped("number"))
        self.assertEqual(self.activities(second, contact).pan_reason, "Opted Out")
        self.work(hours=2)
        self.assertEqual(self.numbers(), [self.number(1), self.number(2)])
        self.assertEqual(
            self.sent_to(), sorted(self.contacts[1:].mapped("email_formatted"))
        )
        self.assertEqual(self.activities(mail, contact).state, "cancel")
        self.assertEqual(self.activities(call, contact).state, "done")

    def test_link_with_a_list(self):
        contact, stranger, other = (
            self.subscribe(self.news | self.offers, mobile=self.number(i))
            for i in range(3)
        )
        campaign, first, second, _mail, _call = self.series(self.on_lists(self.news))
        self.go(campaign)
        self.opt_out(first, contact)
        opted = {s.list_id: s.opt_out for s in contact.subscription_ids}
        self.assertEqual(opted, {self.news: True, self.offers: False})
        self.assertFalse(
            self.env["phone.blacklist"].search([("number", "=", self.number(0))])
        )
        stranger.subscription_ids.unlink()
        self.opt_out(first, stranger)
        self.assertEqual(stranger.subscription_ids.mapped("opt_out"), [True])
        self.work(hours=2)
        self.assertEqual(self.numbers(), [self.number(2)])
        self.assertEqual(self.activities(second, stranger).pan_reason, "Opted Out")

        # Another campaign on the list knows it as well.
        again = self.on_lists(self.news)
        text = self.add_sms(again, "Text")
        self.go(again, hours=3)
        self.assertEqual(self.numbers(), [self.number(2)])
        self.assertEqual(self.activities(text).record_id.mapped("res_id"), other.ids)

    def test_wrong_number_changes_nothing(self):
        campaign, first, second, _mail, _call = self.series()
        self.go(campaign)
        self.opt_out(first, self.contacts[0], number=self.number(1))
        self.assertEqual(set(self.activities(second).mapped("state")), {"scheduled"})
        self.assertFalse(
            self.env["phone.blacklist"].search([("number", "=", self.number(1))])
        )

    def test_opted_out_while_waiting(self):
        """By number and by address, on another contact of the same person."""
        number, email = self.number(0), "one@test.example.com"
        by_number = self.subscribe(self.news, mobile=number)
        by_email = self.subscribe(self.news, mobile=self.number(1), email=email)
        elsewhere = self.subscribe(self.news, mobile=self.number(2))
        campaign = self.on_lists(self.news)
        text = self.add_sms(campaign, "Text", trigger_interval=1)
        self.go(campaign)
        for contact in by_number | by_email:
            contact.subscription_ids.opt_out = True
        self.subscribe(self.offers, True, mobile=self.number(2))
        self.work(hours=2)
        self.assertEqual(self.numbers(), [self.number(2)])
        for contact in by_number | by_email:
            step = self.activities(text, contact)
            self.assertEqual((step.state, step.pan_reason), ("cancel", "Opted Out"))
        self.assertEqual(self.activities(text, elsewhere).state, "done")

    def test_unsubscribed_from_a_mail(self):
        campaign = self.make_campaign()
        mail = self.add_mailing(campaign, "Mail")
        text = self.add_sms(campaign, "Text", mail, trigger_interval=1)
        self.go(campaign)
        campaign._pan_unsubscribe(self.contacts[0].email)
        self.work(hours=2)
        self.assertEqual(self.numbers(), [self.number(1), self.number(2)])
        self.assertEqual(
            self.activities(text, self.contacts[0]).pan_reason, "Opted Out"
        )

    def test_blacklisted_half_way(self):
        campaign, _first, second, _mail, _call = self.series()
        self.go(campaign)
        self.env["phone.blacklist"].add(self.number(0))
        self.work(hours=2)
        self.assertEqual(self.numbers(), [self.number(1), self.number(2)])
        self.assertEqual(
            self.activities(second, self.contacts[0]).pan_reason, "Blacklisted"
        )
