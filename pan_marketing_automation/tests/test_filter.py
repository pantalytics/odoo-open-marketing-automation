# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tests import Form, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestFilter(CampaignCommon):
    """Favorite filters, archived records, and the records behind a number."""

    def participants(self, campaign):
        return (
            self.env["automation.record"]
            .sudo()
            .search([("configuration_id", "=", campaign.id), ("is_test", "=", False)])
        )

    def opened(self, action, user=None):
        """The records in the list that an action opens."""
        Model = self.env[action["res_model"]].with_user(user or self.user_marketing)
        return Model.with_context(**action["context"]).search(action["domain"])

    def favorite(self, domain, model="res.partner"):
        return (
            self.env["mailing.filter"]
            .with_user(self.user_marketing)
            .create(
                {
                    "name": "VIP",
                    "mailing_model_id": self.env["ir.model"]._get(model).id,
                    "mailing_domain": domain,
                }
            )
        )

    # Favorite filters

    def test_favorite_is_copied(self):
        """A favorite that changes later changes nobody's campaign."""
        two = f"[('id', 'in', {self.contacts[:2].ids})]"
        favorite = self.favorite(two)
        campaign = self.make_campaign(editable_domain="[('id', '=', 0)]")
        self.assertFalse(campaign.pan_favorite_id)
        with Form(campaign) as form:
            form.pan_favorite_id = favorite
            self.assertEqual(form.editable_domain, two)
        self.assertEqual(campaign.editable_domain, two)
        self.assertEqual(campaign.pan_favorite_id, favorite)
        self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(len(self._mails), 2)
        favorite.mailing_domain = f"[('id', 'in', {self.contacts.ids})]"
        campaign.invalidate_recordset()
        self.assertEqual(campaign.editable_domain, two)
        self.assertFalse(campaign.pan_favorite_id, "It says something else now")
        self.work(hours=1)
        self.assertEqual(self._mails, [])
        favorite.unlink()
        self.assertEqual(campaign.editable_domain, two)

    def test_save_a_favorite(self):
        """One of a name for a user and a target, and nothing that is half filled in."""
        campaign = self.make_campaign()
        contact, lists = campaign.model_id.id, self.on_lists().model_id.id
        domain = "[('name', '=', 'x')]"
        saved = self.env["mailing.filter"].browse(
            campaign.pan_save_favorite(" VIP ", contact, domain)
        )
        self.assertEqual((saved.name, saved.mailing_domain), ("VIP", domain))
        self.assertEqual(saved.create_uid, self.user_marketing)
        with self.assertRaisesRegex(UserError, '"vip" already'):
            campaign.pan_save_favorite("vip", contact, "[]")
        for bad in ("[('name', 'ilike', '')]", "[('category_id', 'in', [])]"):
            with self.assertRaisesRegex(UserError, "Fill in"):
                campaign.pan_save_favorite("Empty", contact, bad)
        campaign.pan_save_favorite("VIP", lists, domain)
        campaign.with_user(self.user_marketing_1).pan_save_favorite(
            "VIP", contact, domain
        )
        self.assertEqual(saved.search_count([("name", "=", "VIP")]), 3)

    def test_favorite_however_written(self):
        campaign = self.make_campaign(editable_domain="[('name', '=', 'x')]")
        favorite = self.favorite('[["name", "=", "x"]]')
        campaign.invalidate_recordset()
        self.assertEqual(campaign.pan_favorite_id, favorite)
        other = self.on_lists(editable_domain="[('name', '=', 'x')]")
        self.assertFalse(other.pan_favorite_id, "A favorite of another target")

    def test_favorite_on_a_running_campaign(self):
        campaign = self.make_campaign(
            editable_domain=f"[('id', '=', {self.contacts[0].id})]"
        )
        self.add_mailing(campaign, "First")
        self.go(campaign)
        favorite = self.favorite(f"[('id', 'in', {self.contacts.ids})]")
        spec = {"pan_favorite_id": {}, "editable_domain": {}, "model_id": {}}
        changes = campaign.onchange(
            {"pan_favorite_id": favorite.id}, ["pan_favorite_id"], spec
        )["value"]
        self.assertEqual(campaign.pan_count_extra(changes), 2)

    # Archived records

    def test_include_archived(self):
        """They get in, they stay in, and a mail goes to them. Off again: they leave."""
        archived, later = self.contacts[:2]
        archived.active = False
        campaign = self.make_campaign()
        self.assertEqual(campaign.pan_audience_count, 2)
        campaign.pan_include_archived = True
        self.assertEqual(campaign.pan_audience_count, 3)
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        third = self.add_mailing(campaign, "Third", second, trigger_interval=1)
        self.assertEqual(second.pan_matching_count, 3)
        self.assertEqual(campaign._pan_audience_text(), "3 (Include Archived)")
        self.assertEqual(campaign._pan_now_texts()[0], "First: 3")
        self.go(campaign)
        self.assertEqual(
            self.sent_to(), sorted(self.contacts.mapped("email_formatted"))
        )
        later.active = False
        self.work(hours=1, minutes=5)
        self.assertEqual(
            self.sent_to(), sorted(self.contacts.mapped("email_formatted"))
        )
        campaign.pan_include_archived = False
        self.work(hours=3)
        self.assertEqual(self.sent_to(), [self.contacts[2].email_formatted])
        self.assertEqual(
            self.participants(campaign).sorted("res_id").mapped("pan_end_reason"),
            ["archived", "archived", False],
        )
        self.assertEqual(self.activities(third, later).state, "cancel")

    def test_archived_and_an_email_template(self):
        self.contacts[0].active = False
        campaign = self.make_campaign(pan_include_archived=True)
        template = self.env["mail.template"].create(
            {
                "name": "Order",
                "model_id": campaign.model_id.id,
                "subject": "Hello",
                "body_html": "<p>Hello</p>",
                "use_default_to": True,
                "email_from": "marketing@test.example.com",
            }
        )
        self.add_step(campaign, "First", step_type="mail", mail_template_id=template.id)
        self.go(campaign)
        self.assertEqual(
            self.sent_to(), sorted(self.contacts.mapped("email_formatted"))
        )

    def test_archived_on_a_running_campaign(self):
        """Lets more people in, so it is asked first."""
        self.contacts[0].active = False
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(len(self._mails), 2)
        self.assertEqual(campaign.pan_count_extra({"pan_include_archived": True}), 1)
        campaign.pan_include_archived = True
        self.assertEqual(campaign.pan_count_extra({"pan_include_archived": False}), 0)
        self.work(hours=1)
        self.assertEqual(self.sent_to(), [self.contacts[0].email_formatted])

    def test_archived_and_unique(self):
        """Of two with one address one gets in: the one that is not archived."""
        self.contacts[:2].email = "jan@test.example.com"
        self.contacts[0].active = False
        campaign = self.make_campaign(
            pan_include_archived=True,
            field_id=self.env["ir.model.fields"]._get("res.partner", "email").id,
        )
        self.add_mailing(campaign, "First")
        self.assertEqual(campaign.pan_audience_count, 2)
        self.go(campaign)
        self.assertEqual(
            set(self.participants(campaign).mapped("res_id")),
            set(self.contacts[1:].ids),
        )
        self.contacts[1].unlink()
        self.work(hours=1)
        self.assertEqual(self._mails, [], "The address had it")

    def test_archived_without_the_filters_before(self):
        """An activity with a filter of its own only counts archived ones as well."""
        self.contacts[0].active = False
        campaign = self.make_campaign(pan_include_archived=True)
        step = self.add_mailing(
            campaign,
            "First",
            domain=f"[('category_id', 'in', [{self.tag.id}])]",
            apply_parent_domain=False,
        )
        self.assertEqual(step.pan_matching_count, 3)

    def test_target_without_archive(self):
        """Odoo cannot archive a mailing contact: not offered, and it changes nothing."""
        news = self.env["mailing.list"].create({"name": "News"})
        self.make_members(news, 2)
        campaign = self.on_lists(news, pan_include_archived=True)
        self.assertFalse(campaign.pan_can_include_archived)
        self.assertEqual(campaign.pan_audience_count, 2)
        self.assertTrue(self.make_campaign().pan_can_include_archived)
        with Form(self.env["automation.configuration"]) as form:
            form.name = "New"
            form.model_id = self.env["ir.model"]._get("res.partner")
            form.pan_include_archived = True
            form.model_id = self.env["ir.model"]._get("mailing.contact")
        self.assertFalse(form.record.pan_include_archived)

    def test_archived_is_exported_and_copied(self):
        campaign = self.make_campaign(pan_include_archived=True)
        self.assertTrue(campaign.copy().pan_include_archived)
        data = campaign.sudo()._export_configuration()
        self.assertTrue(
            campaign._create_document_from_data_vals(data)["pan_include_archived"]
        )

    # The records behind a number

    def test_records_behind_the_numbers(self):
        self.contacts[0].active = False
        campaign = self.make_campaign(pan_include_archived=True)
        step = self.add_mailing(
            campaign, "First", domain=f"[('id', 'in', {self.contacts[:2].ids})]"
        )
        self.assertEqual(
            self.opened(campaign.action_pan_view_audience()), self.contacts
        )
        self.assertEqual(
            self.opened(step.action_pan_view_matching()), self.contacts[:2]
        )
        self.assertEqual(step.pan_matching_count, 2)
        self.go(campaign)
        self.assertFalse(self.opened(campaign.action_pan_view_audience()))

    def test_records_behind_a_number_are_who_clicks(self):
        """The responsible reads all three, the one who clicks not the first."""
        campaign = self.make_campaign()
        other = new_test_user(
            self.env, "other_marketer", groups="mass_mailing.group_mass_mailing_user"
        )
        self.env["ir.rule"].create(
            {
                "name": "Not the first",
                "model_id": campaign.model_id.id,
                "domain_force": f"[('id', '!=', {self.contacts[0].id})]"
                f" if user.id == {other.id} else [(1, '=', 1)]",
            }
        )
        action = campaign.with_user(other).action_pan_view_audience()
        self.assertEqual(
            Domain(action["domain"]), Domain("id", "in", self.contacts[1:].ids)
        )
        self.env["ir.model.access"].search(
            [("model_id", "=", campaign.model_id.id)]
        ).perm_read = False
        with self.assertRaises(AccessError):
            campaign.with_user(other).action_pan_view_audience()

    # Applied Filter

    def test_applied_filter(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", domain="[('name', '!=', 'a')]")
        second = self.add_mailing(
            campaign, "Second", first, domain=f"[('id', '=', {self.contacts[0].id})]"
        )
        applied = safe_eval(second.pan_applied_domain)
        self.assertEqual(
            {c[0] for c in applied if isinstance(c, (tuple, list))},
            {"id", "name", "category_id"},
        )
        found = self.env["res.partner"].search_count(applied)
        self.assertEqual((found, second.pan_matching_count), (1, 1))
        second.apply_parent_domain = False
        self.assertFalse(second.pan_applied_domain)

    def test_applied_filter_with_nothing_to_add(self):
        campaign = self.make_campaign(editable_domain="[]")
        step = self.add_mailing(campaign, "First", domain="[('name', '=', 'x')]")
        self.assertFalse(step.pan_applied_domain)
        campaign.editable_domain = "[('create_date', '<', context_today())]"
        self.assertNotIn("datetime", step.pan_applied_domain)

    def test_applied_filter_has_the_lists(self):
        news = self.env["mailing.list"].create({"name": "News"})
        self.make_members(news, 2)
        campaign = self.on_lists(news)
        step = self.add_mailing(campaign, "First", domain="[('name', '!=', 'x')]")
        applied = safe_eval(step.pan_applied_domain)
        found = self.env["mailing.contact"].search_count(applied)
        self.assertEqual((found, step.pan_matching_count), (2, 2))

    # Test dialog

    def test_who_may_create_a_record_in_a_test(self):
        campaign = self.make_campaign()
        user = new_test_user(
            self.env, "no_contacts", groups="mass_mailing.group_mass_mailing_user"
        )
        Test = self.env["automation.configuration.test"].with_user(user)
        self.assertFalse(Test.new({"configuration_id": campaign.id}).pan_can_create)
        user.group_ids += self.env.ref("base.group_partner_manager")
        self.env.invalidate_all()
        self.assertTrue(Test.new({"configuration_id": campaign.id}).pan_can_create)

    def test_archived_one_in_the_test_dialog(self):
        self.contacts.active = False
        campaign = self.make_campaign()
        Test = self.env["automation.configuration.test"].with_user(self.user_marketing)
        test = Test.new({"configuration_id": campaign.id})
        self.assertNotIn(test.resource_ref, self.contacts)
        campaign.pan_include_archived = True
        test = Test.new({"configuration_id": campaign.id})
        self.assertIn(test.resource_ref, self.contacts)
