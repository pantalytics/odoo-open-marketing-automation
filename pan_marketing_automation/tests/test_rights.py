# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import CampaignCommon

INTAKE_LOG = (
    "odoo.addons.pan_marketing_automation.models.automation_configuration_intake"
)


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestRights(CampaignCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.colleague = new_test_user(cls.env, "colleague", groups="base.group_user")

    def test_marketing_user_does_it_all(self):
        self.assertFalse(self.user_marketing.has_group("base.group_system"))
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_activity(campaign, "Call", first)
        campaign.web_read(
            {name: {} for name in campaign._fields if name != "activity_ids"}
        )
        first.web_read({name: {} for name in first._fields})
        self.env["automation.configuration.test"].with_user(self.user_marketing).create(
            {
                "configuration_id": campaign.id,
                "resource_ref": f"res.partner,{self.contacts[0].id}",
            }
        ).test_record()
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)
        participants = campaign.env["automation.record"].search(
            [("configuration_id", "=", campaign.id), ("is_test", "=", False)]
        )
        self.assertEqual(len(participants), 3)
        participants.web_read({"name": {}, "state": {}, "resource_ref": {}})
        participants.automation_step_ids.web_read(
            {name: {} for name in participants.automation_step_ids._fields}
        )
        self.assertEqual(first.pan_sent_count, 3)
        campaign.done_automation()
        self.assertEqual(campaign.state, "done")

    def test_employee_is_refused(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        self.go(campaign)
        for model in (
            "automation.configuration",
            "automation.configuration.step",
            "automation.record",
            "automation.record.step",
        ):
            with self.subTest(model), self.assertRaises(AccessError):
                self.env[model].with_user(self.colleague).search([])
        with self.assertRaises(AccessError):
            campaign.with_user(self.colleague).start_automation()

    def test_server_actions(self):
        campaign = self.make_campaign()
        allowed = self.add_action(campaign, "Allowed", "pass").sudo().server_action_id
        secret = self.env["ir.actions.server"].create(
            {
                "name": "Secret",
                "model_id": campaign.model_id.id,
                "state": "code",
                "code": "pass",
            }
        )
        Action = self.env["ir.actions.server"].with_user(self.user_marketing)
        self.assertIn(allowed, Action.search([]))
        self.assertNotIn(secret, Action.search([]))
        self.assertIn(
            secret, Action.with_user(self.env.ref("base.user_admin")).search([])
        )
        with self.assertRaises(AccessError):
            Action.browse(allowed.id).code = "record.unlink()"
        with self.assertRaises(AccessError):
            Action.create(
                {"name": "Mine", "model_id": campaign.model_id.id, "state": "code"}
            )
        with self.assertRaises(AccessError):
            self.add_step(
                campaign, "Pick", step_type="action", server_action_id=secret.id
            )
        step = campaign.automation_step_ids
        with self.assertRaises(AccessError):
            step.server_action_id = secret.id

    def hide(self, partner):
        """A record the marketing user may not read."""
        self.env["ir.rule"].create(
            {
                "name": "Hide one contact",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "groups": [
                    Command.link(
                        self.env.ref("mass_mailing.group_mass_mailing_user").id
                    )
                ],
                "domain_force": f"[('id', '!=', {partner.id})]",
            }
        )
        self.env["ir.rule"].create(
            {
                "name": "Hide one contact from everybody",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain_force": f"[('id', '!=', {partner.id})]",
            }
        )

    def test_participant_whose_record_is_hidden(self):
        campaign = self.make_campaign(user=self.env.ref("base.user_admin"))
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        hidden = self.contacts[0]
        hidden.name = "Secret Person"
        activity = self.activities(first, hidden)
        self.hide(hidden)
        self.env.invalidate_all()
        Participant = self.env["automation.record"].with_user(self.user_marketing)
        Activity = self.env["automation.record.step"].with_user(self.user_marketing)
        domain = [("configuration_id", "=", campaign.id)]
        self.assertEqual(Participant.search_count(domain), 2)
        self.assertEqual(Activity.search_count(domain), 2)
        self.assertNotIn(activity.id, Activity.search(domain).ids)
        # The figures are of the campaign. The lists behind them are of who looks.
        mine = first.with_user(self.user_marketing)
        self.assertEqual(mine.pan_sent_count, 3)
        self.assertEqual(sum(mine._pan_count_per_day(["sent"]).values()), 3)
        shown = mine.with_context(pan_result="sent").action_pan_view_results()
        self.assertEqual(Activity.search_count(shown["domain"]), 2)
        own = campaign.with_user(self.user_marketing)
        self.assertEqual((own.record_count, own.activity_mail_count), (3, 3))
        with self.assertRaises(AccessError):
            Activity.browse(activity.id).read(["record_id"])
        with self.assertRaises(AccessError):
            Participant.browse(activity.record_id.id).read(["name"])
        name = Participant.browse(activity.record_id.id).sudo().display_name
        self.assertNotIn("Secret", name)

    def test_runs_with_the_responsibles_rights(self):
        hidden = self.contacts[0]
        self.hide(hidden)
        self.env.invalidate_all()
        campaign = self.make_campaign()
        self.assertEqual(campaign.pan_user_id, self.user_marketing)
        first = self.add_activity(campaign, "First", trigger_interval=1)
        self.assertEqual(campaign.pan_audience_count, 2)
        self.go(campaign)
        self.assertEqual(len(self.activities(first)), 2)
        self.env["ir.rule"].create(
            {
                "name": "Hide another",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain_force": f"[('id', '!=', {self.contacts[1].id})]",
            }
        )
        self.work(hours=2)
        self.assertEqual(
            self.activities(first).mapped("pan_reason"),
            ["The campaign's responsible may not read the record", False],
        )

    def test_start_names_the_responsible(self):
        """Their rights are used, whoever clicks."""
        admin = self.env.ref("base.user_admin")
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        self.env["ir.model.access"].search(
            [("model_id.model", "=", "res.partner")]
        ).perm_read = False
        self.env["ir.model.access"].create(
            {
                "name": "Administrators",
                "model_id": campaign.model_id.id,
                "group_id": self.env.ref("base.group_system").id,
                "perm_read": True,
            }
        )
        name = f"rights of the responsible, {self.user_marketing.name}, are not enough"
        with self.assertRaisesRegex(UserError, name):
            campaign.with_user(admin).start_automation()

    def test_targets_somebody_may_read(self):
        """The list of targets has none that Start would refuse."""
        self.env["ir.model.access"].search(
            [("model_id.model", "=", "mailing.contact")]
        ).perm_read = False
        domain = self.env["automation.configuration"]._fields["model_id"].domain
        targets = self.env["ir.model"].with_user(self.user_marketing).search(domain)
        self.assertIn("res.partner", targets.mapped("model"))
        self.assertNotIn("mailing.contact", targets.mapped("model"))
        self.assertFalse(targets.filtered(lambda m: not m.pan_readable))
        contact = self.env["ir.model"]._get("mailing.contact")
        self.assertFalse(contact.with_user(self.user_marketing).pan_readable)

    def test_who_changes_it_answers_for_it(self):
        admin = self.env.ref("base.user_admin")
        campaign = self.make_campaign(user=admin)
        first = self.add_mailing(campaign, "First")
        campaign.invalidate_recordset()
        other = campaign.with_user(self.user_marketing)
        with self.assertRaises(UserError):
            other.pan_user_id = self.user_marketing_1
        self.assertEqual(campaign.pan_user_id, admin)
        first.pan_mailing_id.with_user(self.user_marketing).subject = "Mine"
        self.assertEqual(campaign.pan_user_id, self.user_marketing)
        first.with_user(self.user_marketing_1).domain = "[('active', '=', True)]"
        self.assertEqual(campaign.pan_user_id, self.user_marketing_1)
        campaign.pan_user_id = admin
        other.editable_domain = "[]"
        self.assertEqual(campaign.pan_user_id, self.user_marketing)

    def test_language_and_time_zone_of_the_responsible(self):
        self.user_marketing.tz = "Asia/Tokyo"
        campaign = self.make_campaign()
        env = campaign.sudo()._pan_env()
        self.assertEqual((env.uid, env.su), (self.user_marketing.id, False))
        self.assertEqual(env.context["tz"], "Asia/Tokyo")
        self.assertEqual(env.context["lang"], self.user_marketing.lang)

    def test_filter_has_plain_values_only(self):
        """The job reads filters with all rights, a marketing user writes them."""
        admins = self.env.ref("base.group_system")
        user = self.user_marketing
        make_admin = (
            "[('id', '=', user.write({'group_ids': [(4, %s)]}) and 1)]" % admins.id
        )
        with_ref = "[('id', '=', ref('base.user_admin').id)]"
        for bad in (make_admin, with_ref):
            campaign = self.make_campaign(editable_domain=bad)
            step = self.add_mailing(campaign, "First")
            with self.assertRaises(UserError), mute_logger(INTAKE_LOG):
                campaign.start_automation()
            campaign.editable_domain = "[]"
            step.domain = bad
            with self.assertRaises(ValidationError):
                campaign.start_automation()
            step.domain = "[]"
            campaign.start_automation()
            with self.assertRaises(UserError), self.env.cr.savepoint():
                campaign.editable_domain = bad
            self.break_filter(campaign, bad)
            step.domain = bad
            with self.after(), self.outbox(), mute_logger(INTAKE_LOG):
                self.intake()
                self.job()
            self.assertEqual(self._mails, [])
        self.assertFalse(user.has_group("base.group_system"))
        mine = self.make_campaign(
            editable_domain="[('create_uid', '!=', uid),"
            f" ('category_id', 'in', [{self.tag.id}])]"
        )
        self.assertEqual(mine.pan_audience_count, 3)

    def test_colleague_who_sees_fewer(self):
        """Who would become responsible and not read all participants is refused."""
        admin = self.env.ref("base.user_admin")
        rule = self.env["ir.rule"].create(
            {
                "name": "Hide from one user",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain_force": f"[('id', '!=', {self.contacts[0].id})]"
                f" if user.id == {self.user_marketing.id} else []",
            }
        )
        campaign = self.make_campaign(user=admin)
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        mail = first.pan_mailing_id.with_user(self.user_marketing)
        with self.assertRaises(UserError) as refused:
            mail.subject = "Mine"
        self.assertIn("cannot read 1 participants", str(refused.exception))
        self.assertEqual(campaign.pan_user_id, admin)
        rule.active = False
        mail.subject = "Mine"
        self.assertEqual(campaign.pan_user_id, self.user_marketing)

    def test_another_responsible_sees_fewer(self):
        """Also when somebody is chosen, or takes it over without changing the audience."""
        admin = self.env.ref("base.user_admin")
        self.env["ir.rule"].create(
            {
                "name": "Hide from one user",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain_force": f"[('id', '!=', {self.contacts[0].id})]"
                f" if user.id == {self.user_marketing.id} else []",
            }
        )
        campaign = self.make_campaign(user=admin)
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        for user in (self.user_marketing, admin):
            with self.assertRaises(UserError) as refused, self.env.cr.savepoint():
                campaign.with_user(user).pan_user_id = self.user_marketing
            self.assertIn("cannot read 1 participants", str(refused.exception))
        campaign.invalidate_recordset()
        self.assertEqual(campaign.pan_user_id, admin)
        campaign.with_user(admin).pan_user_id = self.user_marketing_1
        self.assertEqual(campaign.pan_user_id, self.user_marketing_1)

    def test_counts_of_what_is_not_saved(self):
        """A filter somebody is writing counts what they may read themselves: with the
        responsible's rights any question about a record would have an answer."""
        admin = self.env.ref("base.user_admin")
        hidden = self.contacts[0]
        self.hide(hidden)
        campaign = self.make_campaign(user=admin, editable_domain="[('id', '=', 0)]")
        self.add_activity(campaign, "First")
        campaign.start_automation()
        taken = self.make_campaign(user=admin)  # they are in this one
        step = self.add_activity(taken, "First")
        self.go(taken)
        self.env.invalidate_all()
        everybody = f"[('id', 'in', {self.contacts.ids})]"

        def counts(user):
            """The form, the activity's form and the question before saving."""
            mine = campaign.with_user(user)
            form = mine.new({"editable_domain": everybody}, origin=mine)
            named = mine.new(
                {
                    "pan_user_id": admin.id,
                    "model_id": campaign.model_id.id,
                    "editable_domain": everybody,
                }
            )
            own = step.with_user(user)
            vals = {"domain": everybody, "apply_parent_domain": False}
            activity = own.new(vals, origin=own)
            added = own.new({**vals, "configuration_id": taken.id})
            return [
                form.pan_audience_count,
                named.pan_audience_count,
                activity.pan_matching_count,
                added.pan_matching_count,
                mine.pan_count_extra({"editable_domain": everybody}),
            ]

        self.env["ir.rule"].search([("name", "=like", "Hide one contact%")]).write(
            {
                "domain_force": f"[('id', '!=', {hidden.id})]"
                f" if user.id == {self.user_marketing.id} else []"
            }
        )
        self.assertEqual(counts(admin), [3] * 5)
        self.assertEqual(counts(self.user_marketing), [2] * 5)

    def test_copy_is_of_who_copies(self):
        campaign = self.make_campaign(user=self.env.ref("base.user_admin"))
        copy = campaign.with_user(self.user_marketing).copy()
        self.assertEqual(copy.pan_user_id, self.user_marketing)

    def test_company_somebody_works_in(self):
        other = self.env["res.company"].create({"name": "Other Company"})
        self.user_marketing.company_ids += other
        campaign = self.make_campaign()
        self.assertEqual(campaign.company_id, self.env.company)
        Campaign = self.env["automation.configuration"].with_user(self.user_marketing)
        there = Campaign.with_company(other)
        self.assertEqual(there.default_get(["company_id"])["company_id"], other.id)
        patched = patch.object(
            self.registry["res.company"], "search_count", return_value=1
        )
        with patched:
            self.assertFalse(there.default_get(["company_id"]).get("company_id"))

    def test_activity_keeps_to_the_company(self):
        """Also an activity with a filter of its own, and where Odoo has no rule that
        hides the records of another company."""
        self.env.ref("base.res_partner_rule").active = False
        other = self.env["res.company"].create({"name": "Other Company"})
        self.contacts[1].company_id = other
        campaign = self.make_campaign(company_id=self.env.company.id)
        step = self.add_mailing(campaign, "First", trigger_interval=1)
        step.apply_parent_domain = False
        self.go(campaign)
        self.assertEqual(len(self.activities(step)), 2)
        self.contacts[0].company_id = other
        self.work(hours=2)
        self.assertEqual(self.sent_to(), [self.contacts[2].email_formatted])
        self.assertEqual(self.activities(step).mapped("state"), ["rejected", "done"])

    def test_companies(self):
        other = self.env["res.company"].create({"name": "Other Company"})
        admin = self.env.ref("base.user_admin")
        admin.company_ids = [Command.link(other.id)]
        campaign = self.make_campaign(user=admin, company_id=other.id)
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)
        self.assertEqual(campaign.sudo()._pan_env().company, other)
        self.env.invalidate_all()
        for records in (
            campaign,
            first,
            first.pan_mailing_id,
            self.activities(first),
            self.activities(first).record_id,
        ):
            mine = self.env[records._name].with_user(self.user_marketing)
            with self.subTest(records._name):
                self.assertFalse(mine.search([("id", "in", records.ids)]))
        plain = self.env["mailing.mailing"].create(
            {"subject": "Plain", "email_from": "a@b.nl"}
        )
        self.assertTrue(plain.with_user(self.user_marketing).subject)

    def test_no_real_participant_is_deleted(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        participant = (
            self.activities(first).record_id[:1].with_user(self.user_marketing)
        )
        with self.assertRaises(UserError):
            participant.unlink()
