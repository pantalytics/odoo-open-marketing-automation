# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestStarters(CampaignCommon):
    def starter(self, key):
        campaigns = self.env["automation.configuration"].with_user(self.user_marketing)
        return campaigns.browse(campaigns.pan_create_starter(key)["res_id"])

    def on_news(self, key):
        campaign = self.starter(key)
        self.news = self.env["mailing.list"].create({"name": "News"})
        campaign.pan_mailing_list_ids = self.news
        return campaign

    def test_offered(self):
        """Only what works with the installed apps and the rights of who looks."""
        campaigns = self.env["automation.configuration"]
        marketing = campaigns.with_user(self.user_marketing).pan_get_starters()
        # Marketing has no rights to leads and orders, so also with those apps:
        offered = [(starter["group"], starter["key"]) for starter in marketing]
        self.assertEqual(
            offered,
            [
                ("Misc", "tag"),
                ("Misc", "prospect"),
                ("Marketing", "welcome"),
                ("Marketing", "double_opt_in"),
                ("eCommerce", "anniversary"),
            ],
        )
        employee = campaigns.with_user(self.user_employee)
        self.assertEqual(employee.pan_get_starters(), [])
        with self.assertRaises(UserError):
            employee.pan_create_starter("welcome")
        with self.assertRaises(UserError):
            campaigns.pan_create_starter("unlink")

    def test_ready_to_start(self):
        """Each starts as it is, and does nothing before."""
        for key in ("welcome", "double_opt_in", "tag"):
            campaign = self.starter(key)
            self.assertEqual(campaign.state, "draft")
            with self.assertRaisesRegex(UserError, "Choose a mailing list"):
                campaign._pan_check_startable()
            if key == "welcome":  # bounced addresses leave a list, so it needs one
                campaign.pan_all_contacts = True
                with self.assertRaisesRegex(ValidationError, "Remove Bounced"):
                    campaign._pan_check_startable()
                news = self.env["mailing.list"].create({"name": "News"})
                campaign.pan_mailing_list_ids = news
            else:
                campaign.pan_all_contacts = True
            campaign._pan_check_startable()
            self.assertEqual({row["problem"] for row in campaign.pan_flow}, {""})

    def test_welcome(self):
        campaign = self.on_news("welcome")
        old = self.make_members(self.news, 1)
        self.set_date(old.subscription_ids, days=-1)
        self.go(campaign)
        self.assertEqual(self._mails, [], "Who was there before Start")
        new = self.make_members(self.news, 1, start=1, name="Anna")
        self.set_date(new.subscription_ids, minutes=10)
        self.work(minutes=30)
        self.assertEqual(self.sent_to(), sorted(new.mapped("email")))
        body = self._mails[0]["body"]
        self.assertIn("Anna", body)
        self.assertNotIn("%%NAME%%", body)
        self.assertIn("/confirm_unsubscribe?", body)
        self.work(days=2)
        self.assertEqual(self._mails, [])
        self.work(days=4)
        self.assertEqual(self._mails[0]["subject"], "Did you see our welcome?")

    def test_welcome_bounced(self):
        """The address that bounced leaves the campaign's list, and gets no reminder."""
        campaign = self.on_news("welcome")
        campaign.pan_only_new = False
        offers = self.env["mailing.list"].create({"name": "Offers"})
        gone, fine = self.make_members(self.news | offers, 2)
        self.go(campaign)
        first = campaign.automation_step_ids.filtered(lambda s: not s.parent_id)
        with self.after(hours=1):
            self.trace(first, gone).set_bounced()
        self.work(hours=2)
        self.env.invalidate_all()
        self.assertEqual(gone.list_ids, offers, "Only the campaign's list")
        self.assertEqual(fine.list_ids, self.news | offers)
        remove = campaign.automation_step_ids.filtered(
            lambda s: s.step_type == "list_remove"
        )
        self.assertEqual(remove._pan_detail_text(), "News")
        self.assertEqual(self.activities(remove, gone).state, "done")
        self.assertFalse(self.activities(remove, fine).filtered("processed_on"))
        self.work(days=4)
        self.assertEqual(self.sent_to(), fine.mapped("email"))
        self.assertEqual(self.activities(first, gone).record_id.state, "done")

    def test_double_opt_in(self):
        campaign = self.on_news("double_opt_in")
        campaign.pan_only_new = False
        contact, silent = self.make_members(self.news, 2)
        self.go(campaign)
        first = campaign.automation_step_ids.filtered(lambda s: not s.parent_id)
        self.assertNotIn("/r/", self._mails[0]["body"].split("Yes, this")[0][-600:])
        with self.after(hours=1):
            self.activities(first, contact)._pan_confirm()
        self.work(hours=2)
        self.env.invalidate_all()
        self.assertEqual(sorted(contact.list_ids.mapped("name")), ["Confirmed", "News"])
        self.assertEqual(silent.list_ids, self.news)
        again = self.starter("double_opt_in").automation_step_ids
        self.assertEqual(
            again.pan_list_id, contact.list_ids - self.news, "The same list"
        )

    def test_tag(self):
        campaign = self.on_news("tag")
        contact = self.make_members(self.news, 1)
        self.go(campaign)
        first = campaign.automation_step_ids.filtered(lambda s: not s.parent_id)
        self.click(first, contact, hours=1)
        self.work(hours=2)
        self.assertEqual(contact.tag_ids.mapped("name"), ["Interested"])

    def test_lead(self):
        """Offered with CRM only. Without it there is nothing more to run."""
        keys = [
            starter["key"]
            for starter in self.env["automation.configuration"].pan_get_starters()
        ]
        self.assertEqual("lead" in keys, "crm.lead" in self.env)
        if "lead" not in keys:
            return
        salesman = self.env.ref("sales_team.group_sale_salesman_all_leads")
        self.user_marketing.group_ids += salesman
        self.env["crm.lead"].search([]).active = False  # demo data
        campaign = self.starter("lead")
        campaign.pan_only_new = False
        lead = self.env["crm.lead"].create(
            {
                "name": "Offer",
                "contact_name": "Anna",
                "email_from": "anna@test.example.com",
                "user_id": self.user_marketing.id,
            }
        )
        self.go(campaign)
        self.work(hours=2)
        self.assertEqual(self.sent_to(), ["anna@test.example.com"])
        self.assertIn("Hello", self._mails[0]["body"])
        self.assertIn("Anna", self._mails[0]["body"])
        first = campaign.automation_step_ids.filtered(lambda s: not s.parent_id)
        self.click(first, lead, hours=3)
        self.work(hours=4)
        self.assertEqual(lead.activity_ids.summary, "Clicked in our mail")
        self.assertEqual(lead.activity_ids.user_id, self.user_marketing)
        lead.action_set_won()
        self.work(days=6)
        self.assertEqual(self._mails, [])


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestConfirm(CampaignCommon, HttpCase):
    """The link of the starter campaign Double Opt-in."""

    def setUp(self):
        super().setUp()
        self.news = self.env["mailing.list"].create({"name": "News"})
        self.member, self.silent = self.make_members(self.news, 2)
        campaigns = self.env["automation.configuration"].with_user(self.user_marketing)
        key = "double_opt_in"
        self.campaign = campaigns.browse(campaigns.pan_create_starter(key)["res_id"])
        self.campaign.write(
            {"pan_mailing_list_ids": self.news.ids, "pan_only_new": False}
        )
        self.first = self.campaign.automation_step_ids.filtered(
            lambda s: not s.parent_id
        )

    def link(self, member):
        mail = next(m for m in self._mails if member.email in m["email_to"][0])
        found = re.search(
            r'href="https?://[^/]+(/campaign/confirm/[^"]+)"', mail["body"]
        )
        self.assertTrue(found, mail["body"])
        return found.group(1)

    def confirm(self, path):
        page = self.url_open(path)
        self.assertEqual(page.status_code, 200)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.url_open(path, data={"csrf_token": token})

    def test_the_button_confirms(self):
        self.go(self.campaign)
        path = self.link(self.member)
        self.assertNotEqual(path, self.link(self.silent))
        page = self.url_open(path)
        self.assertIn("Confirm your email address", page.text)
        # The form and its button work before Odoo's scripts are there, or without.
        self.assertEqual(page.text.count("o_no_wait_lazy_js"), 2)
        self.env.invalidate_all()
        activity = self.activities(self.first, self.member)
        self.assertFalse(activity.pan_confirmed_on, "Opening the link is not enough")
        self.assertIn("Thank you", self.confirm(path).text)
        self.env.invalidate_all()
        self.assertTrue(activity.pan_confirmed_on)
        self.work(hours=1)
        self.env.invalidate_all()
        self.assertEqual(
            sorted(self.member.list_ids.mapped("name")), ["Confirmed", "News"]
        )
        self.assertEqual(self.silent.list_ids, self.news)
        page = self.url_open(path)
        self.assertIn("Thank you", page.text, "Opened once more")
        self.assertNotIn("Confirm your email address", page.text)

    def test_confirming_is_opening_and_clicking(self):
        """No reminder to who confirmed, also with pictures off. Reading the page, as a
        mail filter does, is not confirming."""
        waits = {
            trigger: self.add_tag(
                self.campaign, trigger, self.first, trigger, trigger_interval=48
            )
            for trigger in ("mail_not_open", "mail_not_clicked", "mail_not_confirm")
        }
        self.go(self.campaign)
        self.url_open(self.link(self.silent))
        self.confirm(self.link(self.member))
        self.env.invalidate_all()
        trace = self.trace(self.first, self.member)
        self.assertEqual(trace.trace_status, "open")
        self.assertTrue(trace.links_click_datetime)
        self.assertEqual(self.trace(self.first, self.silent).trace_status, "sent")
        self.assertEqual(
            (self.first.pan_opened_count, self.first.pan_clicked_count), (1, 1)
        )
        self.work(days=3)
        self.env.invalidate_all()
        for trigger, step in waits.items():
            with self.subTest(trigger):
                self.assertNotIn(self.activities(step, self.member).state, ["done"])
                self.assertEqual(self.activities(step, self.silent).state, "done")
        self.assertEqual(
            self.activities(waits["mail_not_confirm"], self.member).pan_reason,
            "The address was confirmed",
        )

    def test_not_confirmed_needs_the_button(self):
        """Without it nobody can confirm, and everybody would get what follows."""
        self.add_tag(self.campaign, "Remind", self.first, "mail_not_confirm")
        self.campaign._pan_check_startable()
        self.first.pan_mailing_id.body_html = "<p>Hello</p>"
        with self.assertRaisesRegex(ValidationError, "no confirm button"):
            self.campaign.start_automation()

    def test_after_a_stop(self):
        """Pressed when the campaign is stopped: what follows waits for Start."""
        self.go(self.campaign)
        path = self.link(self.member)
        self.campaign.done_automation()
        self.assertIn("Thank you", self.confirm(path).text)
        self.work(hours=1)
        self.env.invalidate_all()
        self.assertEqual(self.member.list_ids, self.news)
        self.go(self.campaign, hours=2)
        self.env.invalidate_all()
        self.assertEqual(
            sorted(self.member.list_ids.mapped("name")), ["Confirmed", "News"]
        )
        self.assertEqual(self._mails, [], "Not the first mail again")

    def test_guessed_link(self):
        """Nor does the click that Odoo counts on any link."""
        self.go(self.campaign)
        path = self.link(self.member)
        other = self.activities(self.first, self.silent)
        _empty, base, name, _id, token = path.split("/")
        self.assertEqual(
            self.url_open(f"/{base}/{name}/{other.id}/{token}").status_code, 404
        )
        other._set_mail_clicked()
        self.work(hours=1)
        self.env.invalidate_all()
        self.assertEqual(self.silent.list_ids, self.news)

    def test_page_of_the_company(self):
        other = self.env["res.company"].create({"name": "Other Company"})
        self.user_marketing.company_ids += other
        self.campaign.company_id = other
        self.make_website(other)
        self.go(self.campaign)
        page = self.url_open(self.link(self.member)).text
        self.assert_page_of(other, page)

    def test_in_the_browser(self):
        """The page with the mail has the link of this recipient too."""
        self.go(self.campaign)
        mailing = self.first.sudo().pan_mailing_id
        url = mailing._get_view_url(self.member.email, self.member.id)
        page = self.url_open(re.sub(r"^https?://[^/]+", "", url))
        self.assertIn(self.link(self.member), page.text)

    def test_mail_of_a_test(self):
        wizard = self.env["automation.configuration.test"].create(
            {
                "configuration_id": self.campaign.id,
                "resource_ref": f"mailing.contact,{self.member.id}",
            }
        )
        wizard.test_record()
        step = self.env["automation.record.step"].search(
            [("configuration_id", "=", self.campaign.id), ("is_test", "=", True)]
        )
        with self.outbox():
            step.run()
        self.confirm(self.link(self.env.user))
        self.env.invalidate_all()
        self.assertTrue(step.child_ids.scheduled_date)

    def test_offered_where_the_mail_has_the_link(self):
        triggers = {"mail_confirm", "mail_not_confirm"}
        self.assertLessEqual(triggers, set(self.first._pan_next_types()))
        self.first.pan_mailing_id.body_html = "<p>Hello</p>"
        self.assertFalse(triggers & set(self.first._pan_next_types()))
