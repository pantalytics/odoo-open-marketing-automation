# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestLists(CampaignCommon):
    """Mailing Lists is the audience."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.news, cls.offers = cls.env["mailing.list"].create(
            [{"name": "News"}, {"name": "Offers"}]
        )

    def test_lists_besides_the_filter(self):
        members = self.make_members(self.news)
        self.make_members(self.offers, start=10)
        campaign = self.on_lists(
            self.news, editable_domain=f"[('id', '!=', {members[0].id})]"
        )
        self.assertEqual(campaign.pan_audience_count, 2)
        campaign.editable_domain = "[]"
        self.assertEqual(campaign.pan_audience_count, 3)

    def test_a_list_in_use_is_not_deleted(self):
        both, only = self.news | self.offers, self.news
        self.make_members(both)
        filtered = f"[('list_ids', 'in', {only.ids})]"
        for campaign in (
            self.on_lists(only),
            self.on_lists(editable_domain=filtered),
            self.on_lists(both),
        ):
            self.add_mailing(campaign, "News")
            self.go(campaign)
            lists = campaign._pan_lists()
            with self.assertRaisesRegex(UserError, "Stop it first"):
                lists.unlink()
            campaign.done_automation()
        self.go(campaign, hours=1)
        only.unlink()
        self.assertEqual(campaign.pan_mailing_list_ids, self.offers)

    def test_a_list_that_people_are_added_to(self):
        """Archived it still takes them. Deleted it would not, so it stays."""
        self.make_members(self.news, 1)
        campaign = self.on_lists(self.news)
        step = self.add_step(
            campaign, "Add", step_type="list", pan_list_id=self.offers.id
        )
        self.go(campaign)
        self.offers.active = False
        later = self.make_members(self.news, 1, start=5)
        self.work(hours=1)
        self.assertEqual(self.activities(step, later).state, "done")
        self.assertIn(self.offers, later.subscription_ids.list_id)
        with self.assertRaisesRegex(UserError, "Welcome.* adds contacts to this"):
            self.offers.unlink()
        campaign.done_automation()
        self.offers.unlink()
        campaign.invalidate_recordset()
        with self.assertRaisesRegex(ValidationError, "Choose a mailing list"):
            campaign.start_automation()

    def test_matching_records_without_who_opted_out(self):
        """As in Records to Add. Who is in and opts out later stays a participant."""
        members = self.make_members(self.news)
        self.make_members(self.news, 2, start=5, opt_out=True)
        campaign = self.on_lists(self.news)
        first = self.add_step(
            campaign, "Add", step_type="list", pan_list_id=self.offers.id
        )
        self.assertEqual(campaign.pan_audience_count, 3)
        self.assertEqual(first.pan_matching_count, 3)
        shown = first.action_pan_view_matching()
        found = self.env[shown["res_model"]].with_context(**shown["context"])
        self.assertEqual(found.search(shown["domain"]), members)

    def test_matching_records_with_only_new(self):
        """Who is on the list for long never gets in, but who is in stays."""
        self.set_date(self.make_members(self.news).subscription_ids, days=-3)
        campaign = self.on_lists(self.news, pan_only_new=True)
        first = self.add_step(
            campaign, "Add", step_type="list", pan_list_id=self.offers.id
        )

        def matching():
            self.env.flush_all()
            first.invalidate_recordset(["pan_matching_count"])
            count = first.pan_matching_count
            self.assertEqual(first.pan_get_flow_filter()["count"], count)
            shown = first.action_pan_view_flow_matching()
            found = self.env[shown["res_model"]].with_context(**shown["context"])
            self.assertEqual(found.search_count(shown["domain"]), count)
            return count

        self.assertEqual((campaign.pan_audience_count, matching()), (0, 0))
        campaign.pan_only_new = False
        self.assertEqual((campaign.pan_audience_count, matching()), (3, 3))
        self.go(campaign)
        campaign.pan_only_new = True
        self.assertEqual(matching(), 3, "They are in")
        late, new = self.make_members(self.news, 2, start=5)
        self.set_date(late.subscription_ids, days=-1)
        self.set_date(new.subscription_ids, hours=1)
        self.assertEqual((campaign.pan_audience_count, matching()), (1, 4))
        self.activities(first)[0].record_id.action_pan_remove()
        self.assertEqual(matching(), 3, "Taken out, and does not get in again")

    def test_only_new_goes_by_the_subscription(self):
        """Also for a contact that is there for long, and from the first Start."""
        old, known = self.make_members([], 2)
        old.subscription_ids = [Command.create({"list_id": self.news.id})]
        self.set_date(old.subscription_ids, days=-3)
        self.set_date(old | known, days=-3)
        campaign = self.on_lists(self.news, pan_only_new=True)
        mail = self.add_mailing(campaign, "Welcome")
        self.go(campaign)
        self.assertFalse(self.activities(mail))
        known.write({"list_ids": [Command.link(self.news.id)]})
        self.assertTrue(known.subscription_ids.create_date, "However it was added")
        self.set_date(known.subscription_ids, hours=1)
        self.work(hours=2)
        self.assertEqual(self.sent_to(), sorted(known.mapped("email")))
        self.assertFalse(self.activities(mail, old))

        start = campaign.pan_started_on
        campaign.done_automation()
        between = self.make_members(self.news, 1, start=5)
        self.set_date(between.subscription_ids, days=1)
        self.go(campaign, days=2)
        self.assertEqual(campaign.pan_started_on, start)
        self.assertEqual(self.sent_to(), sorted(between.mapped("email")))

        copy = campaign.copy()
        self.assertTrue(copy.pan_only_new)
        self.assertFalse(copy.pan_started_on)
        self.go(copy, days=3)
        self.assertFalse(self.activities(copy.automation_step_ids))

    def test_only_new_without_lists(self):
        campaign = self.make_campaign(pan_only_new=True)
        mail = self.add_mailing(campaign, "Welcome")
        self.set_date(self.contacts, days=-1)
        self.go(campaign)
        self.assertFalse(self.activities(mail))
        new = self.make_contacts(1, start=8)
        self.set_date(new, hours=1)
        self.work(hours=2)
        self.assertEqual(self.sent_to(), [new.email_formatted])

    def test_only_new_goes_with_an_export(self):
        campaign = self.make_campaign(pan_only_new=True).with_env(self.env)
        data = campaign._export_configuration()
        self.assertTrue(campaign._create_document_from_data_vals(data)["pan_only_new"])

    def test_nothing_chosen_is_nobody(self):
        self.make_members(self.news)
        campaign = self.on_lists()
        self.add_mailing(campaign, "Welcome")
        self.assertEqual(campaign.pan_audience_count, 0)
        for domain in (
            "[]",
            f"['|', ('list_ids', 'in', {self.news.ids}), ('id', '>', 0)]",
        ):
            campaign.editable_domain = domain
            with (
                self.subTest(domain),
                self.assertRaisesRegex(UserError, "Choose a mailing list"),
            ):
                campaign.start_automation()
        campaign.pan_all_contacts = True
        self.assertEqual(
            campaign.pan_audience_count,
            self.env["mailing.contact"].search_count(
                campaign._pan_company_domain(self.env["mailing.contact"])
            ),
        )
        campaign.start_automation()

    def test_list_in_the_filter_keeps_working(self):
        members = self.make_members(self.news, 2)
        self.make_members(self.offers, 1, start=5)
        for field in ("list_ids", "subscription_ids.list_id"):
            with self.subTest(field):
                campaign = self.on_lists(
                    editable_domain=f"[('{field}', 'in', {self.news.ids})]"
                )
                self.add_mailing(campaign, "Welcome")
                self.go(campaign)
                self.assertEqual(self.sent_to(), sorted(members.mapped("email")))

    def test_a_running_campaign_keeps_a_list(self):
        self.make_members(self.news)
        campaign = self.on_lists(self.news)
        self.add_mailing(campaign, "Welcome")
        self.go(campaign)
        with self.assertRaisesRegex(UserError, "keeps a mailing list"):
            campaign.pan_mailing_list_ids = False
        campaign.done_automation()
        campaign.pan_mailing_list_ids = False
        self.assertFalse(campaign.pan_all_contacts)
        self.assertEqual(campaign.pan_audience_count, 0)

    def test_a_deleted_list_is_not_everybody(self):
        self.make_members(self.news)
        campaign = self.on_lists(self.news)
        mail = self.add_mailing(campaign, "Welcome")
        self.go(campaign)
        # Odoo refuses this while it runs; the database does not.
        self.env.flush_all()
        self.env.cr.execute("DELETE FROM mailing_list WHERE id = %s", self.news.ids)
        self.env.invalidate_all()
        self.assertFalse(campaign.pan_mailing_list_ids)
        self.make_members(self.offers, 1, start=9)
        self.work(hours=1)
        self.assertEqual(len(self.activities(mail)), 3)

    def test_an_archived_list_still_counts(self):
        self.make_members(self.news)
        campaign = self.on_lists(self.news)
        self.news.active = False
        campaign.invalidate_recordset()
        self.assertEqual(campaign.pan_mailing_list_ids, self.news)
        self.assertEqual(campaign.pan_audience_count, 3)

    def test_how_many_more(self):
        self.make_members(self.news)
        self.make_members(self.offers, 2, start=5)
        campaign = self.on_lists(self.news)
        both = {"pan_mailing_list_ids": [Command.link(self.offers.id)]}
        self.assertEqual(campaign.pan_count_extra(both), 0, "Not running")
        self.add_mailing(campaign, "Welcome")
        self.go(campaign)
        self.assertEqual(campaign.pan_count_extra(both), 2)
        self.assertEqual(campaign.pan_mailing_list_ids, self.news, "Nothing is saved")
        self.assertEqual(campaign.pan_count_extra({"name": "Other"}), 0)
        narrower = {"editable_domain": "[('id', '=', 0)]"}
        self.assertEqual(campaign.pan_count_extra(narrower), 0)
        campaign.editable_domain = narrower["editable_domain"]
        self.make_members(self.news, 1, start=9)
        self.assertEqual(campaign.pan_count_extra({"editable_domain": "[]"}), 1)

    def test_only_for_mailing_contacts(self):
        with self.assertRaises(ValidationError):
            self.make_campaign(pan_mailing_list_ids=[Command.set(self.news.ids)])
