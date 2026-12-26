# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestStarters(CampaignCommon):
    def starter(self, key):
        campaigns = self.env["automation.configuration"].with_user(self.user_marketing)
        with self.after(hours=-1):
            return campaigns.browse(campaigns.pan_create_starter(key)["res_id"])

    def new_contact(self):
        return self.env["mailing.contact"].create(
            {"name": "Anna", "email": "anna@test.example.com"}
        )

    def test_offered(self):
        """Only what works with the installed apps and the rights of who looks."""
        campaigns = self.env["automation.configuration"]
        marketing = campaigns.with_user(self.user_marketing).pan_get_starters()
        keys = [starter["key"] for starter in marketing]
        self.assertEqual(keys, ["welcome", "double_opt_in", "tag"])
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
            campaign._pan_check_startable()
            self.assertEqual([row["problem"] for row in campaign.pan_flow], ["", ""])

    def test_welcome(self):
        self.env["mailing.contact"].create(
            {"name": "Old", "email": "old@test.example.com"}
        ).flush_recordset()
        self.env.cr.execute("UPDATE mailing_contact SET create_date = '2020-01-01'")
        self.env.invalidate_all()
        campaign = self.starter("welcome")
        self.new_contact()
        self.go(campaign)
        self.assertEqual(self.sent_to(), ["anna@test.example.com"])
        body = self._mails[0]["body"]
        self.assertIn("Anna", body)
        self.assertNotIn("%%NAME%%", body)
        self.assertIn("/confirm_unsubscribe?", body)
        self.work(days=2)
        self.assertEqual(self._mails, [])
        self.work(days=4)
        self.assertEqual(self._mails[0]["subject"], "Did you see our welcome?")

    def test_double_opt_in(self):
        campaign = self.starter("double_opt_in")
        contact = self.new_contact()
        silent = contact.copy({"email": "silent@test.example.com"})
        self.go(campaign)
        first = campaign.automation_step_ids.filtered(lambda s: not s.parent_id)
        self.click(first, contact, hours=1)
        self.work(hours=2)
        self.assertEqual(contact.list_ids.mapped("name"), ["Confirmed"])
        self.assertFalse(silent.list_ids)
        # A second campaign uses the same list.
        contact._pan_confirm()
        self.assertEqual(len(contact.subscription_ids), 1)

    def test_tag(self):
        contact = self.new_contact()
        campaign = self.starter("tag")
        campaign.editable_domain = f"[('id', '=', {contact.id})]"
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
        campaign = self.starter("lead")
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
class TestConfirmedPage(HttpCase):
    def test_page(self):
        page = self.url_open("/campaign/confirmed")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Thank you", page.text)
