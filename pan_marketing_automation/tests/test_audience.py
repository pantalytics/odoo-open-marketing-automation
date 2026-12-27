# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

import psycopg2

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import CampaignCommon

INTAKE_LOG = (
    "odoo.addons.pan_marketing_automation.models.automation_configuration_intake"
)


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestAudience(CampaignCommon):
    """Who gets in, and who leaves by itself."""

    def by_email(self, **vals):
        return self.make_campaign(
            field_id=self.env["ir.model.fields"]._get("res.partner", "email").id, **vals
        )

    def participants(self, campaign):
        return (
            campaign.sudo()
            .env["automation.record"]
            .search([("configuration_id", "=", campaign.id), ("is_test", "=", False)])
        )

    def test_added_later(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "Welcome")
        self.assertEqual(campaign.pan_audience_count, 3)
        self.go(campaign)
        self.assertEqual(len(self.participants(campaign)), 3)
        new = self.make_contacts(1, start=50)
        self.work(minutes=30)
        self.assertEqual(self.sent_to(), [new.email_formatted])
        self.work(minutes=60)
        self.assertEqual(self._mails, [])

    def test_within_the_hour(self):
        cron = self.env.ref("automation_oca.cron_configuration_run")
        self.assertEqual((cron.interval_number, cron.interval_type), (30, "minutes"))

    def test_start_twice(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "Welcome")
        with self.after(), self.outbox():
            campaign.start_automation()
            campaign.start_automation()
            self.intake()
            campaign.run_automation()
            self.job()
        self.assertEqual(len(self.participants(campaign)), 3)
        self.assertEqual(len(self._mails), 3)

    def test_unique_by_email(self):
        first, second, third = self.contacts
        first.email = "Jan@test.example.com"
        second.email = " jan@TEST.example.com "
        campaign = self.by_email()
        self.add_mailing(campaign, "Welcome")
        self.assertEqual(campaign.pan_audience_count, 2)
        self.go(campaign)
        self.assertEqual(
            set(self.participants(campaign).mapped("res_id")), {first.id, third.id}
        )
        self.make_contacts(1, start=60, email="JAN@test.example.com")
        self.work(hours=1)
        self.assertEqual(self._mails, [])

    def test_same_address_without_unique_field(self):
        self.contacts[:2].email = "jan@test.example.com"
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "Welcome")
        self.go(campaign)
        self.assertEqual(len(self._mails), 2)
        self.assertEqual(
            self.activities(step).mapped("pan_reason"),
            [False, "Duplicated Email", False],
        )
        self.make_contacts(1, start=60, email="Jan@test.example.com")
        self.work(hours=1)
        self.assertEqual(self._mails, [], "Not in a later batch either")

    def test_without_an_address(self):
        self.contacts.email = False
        campaign = self.by_email()
        step = self.add_mailing(campaign, "Welcome")
        call = self.add_activity(campaign, "Call", step)
        self.go(campaign)
        self.assertEqual(self._mails, [])
        self.assertEqual(set(self.activities(step).mapped("state")), {"cancel"})
        self.assertEqual(
            set(self.activities(step).mapped("pan_reason")), {"Missing email address"}
        )
        self.assertEqual(self.activities(call).mapped("state"), ["done"] * 3)

    def test_members_of_a_list(self):
        news = self.env["mailing.list"].create({"name": "News"})
        members = self.make_members(news, 2)
        self.make_members([], 1, start=5)
        campaign = self.on_lists(news)
        self.assertEqual(campaign.pan_audience_count, 2)
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        self.assertEqual(len(self._mails), 2)
        members[0].list_ids = [Command.unlink(news.id)]
        self.env["mailing.contact"].create(
            {"name": "New", "email": "new@test.example.com", "list_ids": [(4, news.id)]}
        )
        self.work(hours=2)
        self.assertEqual(len(self._mails), 2)
        self.assertNotIn(members[0].email, self.sent_to())
        self.assertEqual(self.activities(second, members[0]).state, "rejected")

    def test_archived_and_deleted(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        archived, deleted, stays = self.contacts
        archived_step = self.activities(second, archived)
        deleted_step = self.activities(second, deleted)
        archived.active = False
        deleted.unlink()
        with self.after(hours=2), self.outbox():
            self.job()
        self.assertEqual(self.sent_to(), [stays.email_formatted])
        self.assertEqual(archived_step.record_id.pan_end_reason, "archived")
        self.assertEqual(archived_step.pan_reason, "Record archived")
        self.assertEqual(deleted_step.record_id.pan_end_reason, "deleted")
        participants = campaign.env["automation.record"].search(
            [("configuration_id", "=", campaign.id)]
        )
        self.assertEqual(len(participants), 3)
        participants.web_read(
            {"name": {}, "resource_ref": {}, "state": {}, "automation_step_ids": {}}
        )
        self.assertIn("Deleted record", participants.mapped("name"))

    def test_intake_ends_who_is_gone(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First", trigger_interval=50)
        self.go(campaign)
        self.contacts[0].active = False
        self.contacts[1].unlink()
        with self.after(hours=1):
            self.intake()
        participants = self.participants(campaign).sorted("id")
        self.assertEqual(
            participants.mapped("pan_end_reason"), ["archived", "deleted", False]
        )
        self.assertEqual(participants.mapped("state"), ["done", "done", "run"])

    def test_filter_that_asks_for_archived(self):
        self.contacts[0].active = False
        campaign = self.make_campaign(
            editable_domain=f"[('category_id', 'in', [{self.tag.id}]), ('active', 'in', [True, False])]"
        )
        self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)

    def test_corrected_address(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        self.contacts[0].email = "corrected@test.example.com"
        self.work(hours=2)
        self.assertIn(self.contacts[0].email_formatted, self.sent_to())

    def test_fits_again(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        self.contacts[0].category_id = False
        self.work(hours=2)
        self.assertEqual(len(self._mails), 2)
        self.contacts[0].category_id = self.tag
        self.work(hours=3)
        self.assertEqual(self._mails, [])

    def test_wider_and_narrower_filter(self):
        campaign = self.make_campaign(
            editable_domain=f"[('id', 'in', {self.contacts[:2].ids})]"
        )
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=2)
        self.go(campaign)
        campaign.editable_domain = f"[('id', 'in', {self.contacts[1:].ids})]"
        self.work(hours=1)
        self.assertEqual(self.sent_to(), [self.contacts[2].email_formatted])
        self.work(hours=2, minutes=1)
        self.assertEqual(self.sent_to(), [self.contacts[1].email_formatted])

    def test_intake_in_batches(self):
        self.make_contacts(5, start=10)
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        module = "odoo.addons.pan_marketing_automation.models.automation_configuration_intake"
        with self.after(), patch(f"{module}.INTAKE_BATCH", 3):
            campaign.start_automation()
            self.intake()
        self.assertEqual(len(self.participants(campaign)), 8)

    def test_company(self):
        other = self.env["res.company"].create({"name": "Other Company"})
        self.contacts[0].company_id = other
        self.contacts[1].company_id = self.env.company
        campaign = self.make_campaign(company_id=self.env.company.id)
        self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(
            self.sent_to(), sorted(c.email_formatted for c in self.contacts[1:])
        )

    def test_saved_filter_in_use(self):
        """Without its filter the campaign would be for everybody."""
        saved = self.env["automation.filter"].create(
            {
                "name": "Newsletter",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain": f"[('category_id', 'in', [{self.tag.id}])]",
            }
        )
        campaign = self.make_campaign(filter_id=saved.id, editable_domain="[]")
        self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)
        with (
            self.assertRaises(psycopg2.Error),
            mute_logger("odoo.sql_db"),
            self.env.cr.savepoint(),
        ):
            saved.unlink()
        self.env.invalidate_all()
        self.assertEqual(campaign.filter_id, saved)
        self.work(hours=1)
        self.assertEqual(self._mails, [])

    def test_saved_filter_of_a_running_campaign(self):
        """Emptied it would be for everybody. Refused, and with SQL nobody gets in."""
        saved = self.env["automation.filter"].create(
            {
                "name": "Newsletter",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain": f"[('category_id', 'in', [{self.tag.id}])]",
            }
        )
        campaign = self.make_campaign(filter_id=saved.id, editable_domain="[]")
        self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)
        everybody = "[('name', 'ilike', '')]"
        with (
            self.assertRaisesRegex(UserError, 'Fill in "Name" in the filter'),
            self.env.cr.savepoint(),
        ):
            saved.domain = everybody
        self.env.invalidate_all()
        self.env.cr.execute(
            "UPDATE automation_filter SET domain = %s WHERE id = %s",
            [everybody, saved.id],
        )
        self.env.invalidate_all()
        with mute_logger(INTAKE_LOG):
            self.work(hours=1)
        self.assertEqual(self._mails, [])
        self.assertEqual(campaign.record_count, 3)
        self.assertIn('Fill in "Name"', campaign.pan_error)
        campaign.done_automation()
        saved.domain = everybody
        with self.assertRaisesRegex(UserError, "Fill in"):
            campaign.start_automation()
        saved.domain = f"[('category_id', 'in', [{self.tag.id}])]"
        self.go(campaign, hours=2)
        self.assertFalse(campaign.pan_error)

    def test_filter_of_an_activity_without_a_value(self):
        """It waits and the campaign says so: nobody loses the activity."""
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "Broken")
        with self.after(), self.outbox(), mute_logger(INTAKE_LOG):
            campaign.start_automation()
            self.intake()
            step.domain = "[('category_id', 'in', [])]"
            self.job()
        self.assertEqual(self._mails, [])
        self.assertEqual(set(self.activities(step).mapped("state")), {"scheduled"})
        self.assertEqual(campaign.pan_error, 'Broken: Fill in "Tags" in the filter.')
        self.contacts[0].phone = "+31 20 555 0100"
        step.domain = "[('phone', '!=', '')]"
        self.work(hours=1)
        self.assertEqual(self.sent_to(), [self.contacts[0].email_formatted])
        self.assertFalse(campaign.pan_error)

    def merge(self, *contacts):
        """Contacts > Merge. The last one stays."""
        contacts = self.env["res.partner"].union(*contacts)
        self.env["base.partner.merge.automatic.wizard"].create({})._merge(
            contacts.ids, contacts[-1]
        )

    def test_merged_contact(self):
        """The contact that stays goes on where the other was, at its own address."""
        double, stays = self.contacts[:2]
        stays.category_id = False
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, "mail_not_open", trigger_interval=2)
        self.go(campaign)
        self.assertEqual(len(self._mails), 2)
        before = self.participants(campaign)
        self.merge(double, stays)
        self.assertEqual(stays.category_id, self.tag)
        self.work(hours=1)
        self.assertEqual(self._mails, [])
        self.assertEqual(self.participants(campaign), before)
        self.work(hours=3)
        self.assertEqual(
            self.sent_to(),
            sorted((stays + self.contacts[2]).mapped("email_formatted")),
        )

    def test_merged_contacts_that_are_both_in(self):
        """One of the two goes on."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=2)
        self.go(campaign)
        self.merge(*self.contacts[:2])
        self.work(hours=1)
        self.assertEqual(self._mails, [])
        self.work(hours=3)
        self.assertEqual(
            self.sent_to(), sorted(c.email_formatted for c in self.contacts[1:])
        )
        # Two that go, into one that was not in.
        new = self.make_contacts(1, start=20, category_id=False)
        self.merge(*self.contacts[1:], new)
        self.work(hours=4)
        self.assertEqual(self._mails, [])
        self.assertEqual(self.participants(campaign).mapped("res_id").count(new.id), 1)
