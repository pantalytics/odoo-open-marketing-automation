# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestDo(CampaignCommon):
    """Tags and lists, what the dialogs say, and what failed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.news, cls.offers = cls.env["mailing.list"].create(
            [{"name": "News"}, {"name": "Offers"}]
        )

    def add_list(self, campaign, mlist, parent=None):
        return self.add_step(
            campaign, "Add", parent, step_type="list", pan_list_id=mlist.id
        )

    def dialog(self, action):
        return (
            self.env[action["res_model"]]
            .with_user(self.user_marketing)
            .browse(action["res_id"])
        )

    def test_add_tag(self):
        members = self.make_members(self.news)
        campaign = self.on_lists(self.news)
        step = self.add_tag(campaign, "Warm")
        self.assertEqual(step._pan_detail_text(), "Warm")
        self.go(campaign)
        self.assertEqual(members.tag_ids.mapped("name"), ["Warm"])
        self.assertEqual(set(self.activities(step).mapped("state")), {"done"})
        step.pan_tag_ref = False
        self.assertEqual(step._pan_problem(), "Choose a tag.")

    def test_add_tag_needs_the_rights(self):
        marketer = new_test_user(
            self.env,
            "marketer",
            groups="base.group_user,mass_mailing.group_mass_mailing_user",
        )
        campaign = self.make_campaign(user=marketer)
        self.add_tag(campaign, "Warm")
        with self.assertRaisesRegex(ValidationError, "Warm"):
            campaign.start_automation()
        admin = self.make_campaign(user=self.env.ref("base.user_admin"))
        self.add_tag(admin, "Hot")
        self.go(admin)
        self.assertIn("Hot", self.contacts[0].category_id.mapped("name"))

    def test_type_choices(self):
        choices = self.add_activity(self.make_campaign(), "Call").pan_type_choices
        self.assertLessEqual({"tag", "list", "mailing"}, set(choices))
        campaign = self.make_campaign(
            model_id=self.env["ir.model"]._get("mailing.list").id, editable_domain="[]"
        )
        choices = self.add_tag(campaign, "Tag").pan_type_choices
        self.assertFalse({"tag", "list"} & set(choices))

    def test_add_a_mailing_contact_to_a_list(self):
        new, out, known = self.make_members(self.news)
        out.subscription_ids = [
            Command.create({"list_id": self.offers.id, "opt_out": True})
        ]
        known.subscription_ids = [Command.create({"list_id": self.offers.id})]
        campaign = self.on_lists(self.news)
        step = self.add_list(campaign, self.offers)
        self.assertEqual(step._pan_detail_text(), "Offers")
        self.go(campaign)
        self.assertIn(self.offers, new.list_ids)
        on_offers = out.subscription_ids.filtered(lambda s: s.list_id == self.offers)
        self.assertTrue(on_offers.opt_out)
        self.assertEqual(self.activities(step, out).pan_reason, "Opted Out")
        self.assertEqual(self.activities(step, known).state, "done")
        self.assertEqual(len(known.subscription_ids), 2)

    def test_add_a_contact_to_a_list(self):
        known = self.env["mailing.contact"].create(
            {"name": "Known", "email": self.contacts[0].email}
        )
        self.contacts[2].email = False
        campaign = self.make_campaign()
        step = self.add_list(campaign, self.offers)
        self.go(campaign)
        self.assertEqual(
            sorted(self.offers.contact_ids.mapped("email")),
            sorted(self.contacts[:2].mapped("email")),
        )
        self.assertIn(known, self.offers.contact_ids)
        self.assertEqual(
            self.activities(step, self.contacts[2]).pan_reason, "Missing email address"
        )

    def test_remove_from_a_list(self):
        """By address, and who opted out stays known as opted out."""
        both = self.news | self.offers
        member, out = self.make_members(both, 2)
        twin = self.make_members(self.offers, 1, email=member.email.upper())
        out_offers, on_offers = (
            m.subscription_ids.filtered(lambda s: s.list_id == self.offers)
            for m in (out, member)
        )
        out_offers.opt_out = True
        campaign = self.on_lists(self.news)
        step = self.add_step(
            campaign, "Off", step_type="list_remove", pan_list_id=self.offers.id
        )
        after = self.add_tag(campaign, "After", step)
        self.assertEqual(step._pan_detail_text(), "Offers")
        self.go(campaign)
        self.env.invalidate_all()
        self.assertFalse((on_offers | twin.subscription_ids).exists())
        self.assertTrue(out_offers.exists().opt_out)
        self.assertEqual((member | out).list_ids, both)
        self.assertEqual(set(self.activities(step).mapped("state")), {"done"})
        self.assertEqual(len(member.tag_ids), 1, "Still on the campaign's list")
        self.assertEqual(self.activities(after, member).state, "done")
        with self.assertRaisesRegex(UserError, "removes contacts from this"):
            self.offers.unlink()

    def test_remove_from_the_campaigns_own_list(self):
        """Who is taken off it leaves the campaign, as when somebody does it by hand."""
        member, out = self.make_members(self.news, 2)
        campaign = self.on_lists(self.news)
        mail = self.add_mailing(campaign, "First")
        step = self.add_step(campaign, "Off", mail, step_type="list_remove")
        after = self.add_mailing(campaign, "After", step)
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
        out.subscription_ids.opt_out = True
        with self.after(), self.outbox():
            self.job()
        self.assertEqual(self.sent_to(), member.mapped("email"))
        self.env.invalidate_all()
        self.assertFalse(member.list_ids)
        self.assertTrue(out.subscription_ids.opt_out)
        self.assertEqual(self.activities(after, member).state, "rejected")
        self.assertFalse(self.activities(after, member).error_trace)
        self.assertEqual(campaign.pan_error, False)
        self.make_members(self.news, 1, start=7)
        self.work(hours=1)
        self.assertEqual(len(self._mails), 1, "It goes on for the others")

    def test_import_keeps_the_list(self):
        """Never the campaign's own list instead of the one that was chosen."""
        campaign = self.on_lists(self.news)
        chosen = self.add_step(
            campaign, "Off", step_type="list_remove", pan_list_id=self.offers.id
        )
        own = self.add_step(campaign, "Own", step_type="list_remove")

        def imported():
            data = campaign.sudo()._export_configuration()
            copy = campaign.sudo()._create_document_from_data(data)
            copy.pan_mailing_list_ids = self.news
            return copy.automation_step_ids.sorted("name")

        off, owned = imported()
        self.assertEqual(off.pan_list_id, chosen.pan_list_id)
        self.assertEqual(owned._pan_leave_lists(), own._pan_leave_lists())
        self.assertEqual(owned._pan_leave_lists(), self.news)
        data = campaign.sudo()._export_configuration()
        self.offers.name = "Other"
        copy = campaign.sudo()._create_document_from_data(data)
        copy.pan_mailing_list_ids = self.news
        off, owned = copy.automation_step_ids.sorted("name")
        self.assertFalse(off._pan_leave_lists())
        with self.assertRaisesRegex(UserError, '"Offers" is not here'):
            copy.start_automation()
        off.pan_list_id = self.offers
        self.assertFalse(off._pan_problem())
        self.assertFalse(owned._pan_problem())

    def test_remove_a_contact_from_a_list(self):
        known = self.make_members(self.offers, 1, email=self.contacts[0].email)
        self.contacts[2].email = False
        campaign = self.make_campaign()
        step = self.add_step(campaign, "Off", step_type="list_remove")
        with self.assertRaisesRegex(ValidationError, "Choose a mailing list"):
            campaign.start_automation()
        step.pan_list_id = self.offers
        self.go(campaign)
        self.env.invalidate_all()
        self.assertFalse(known.subscription_ids)
        self.assertEqual(
            self.activities(step, self.contacts[2]).pan_reason, "Missing email address"
        )

    def test_lists_need_the_rights(self):
        self.make_members(self.news, 1)
        access = self.env.ref("mass_mailing.access_mailing_subscription_mm_user")
        for step_type, right in (
            ("list", "perm_create"),
            ("list_remove", "perm_unlink"),
        ):
            campaign = self.on_lists(self.news)
            vals = {"step_type": step_type, "pan_list_id": self.offers.id}
            self.add_step(campaign, "Change the list", **vals)
            campaign._pan_check_startable()
            access[right] = False
            with (
                self.subTest(step_type),
                self.assertRaisesRegex(ValidationError, "Change the list"),
            ):
                campaign.start_automation()
            access[right] = True

    def test_test_adds_the_tag_too(self):
        member = self.make_members(self.news, 1)
        campaign = self.on_lists(self.news)
        self.add_tag(campaign, "Warm")
        self.add_list(campaign, self.offers)
        off = self.add_step(campaign, "Off", step_type="list_remove")
        _test, participant = self.run_test(campaign, member)
        self.assertEqual(member.tag_ids.mapped("name"), ["Warm"])
        self.assertEqual(member.list_ids, self.offers)
        activity = participant.automation_step_ids.filtered(
            lambda s: s.configuration_step_id == off
        )
        self.assertTrue(activity.pan_runs_for_real, "Said beforehand")

    def run_test(self, campaign, record):
        test = (
            self.env["automation.configuration.test"]
            .with_user(self.user_marketing)
            .create(
                {
                    "configuration_id": campaign.id,
                    "resource_ref": f"{record._name},{record.id}",
                }
            )
        )
        with self.outbox():
            participant = self.env["automation.record"].browse(
                test.test_record()["res_id"]
            )
            for step in participant.automation_step_ids:
                step.with_user(self.user_marketing).run()
        return test, participant

    def test_who_gets_a_test(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        test, participant = self.run_test(campaign, self.contacts[0])
        address = self.user_marketing.email_normalized
        self.assertEqual(test.pan_send_to, address)
        self.assertEqual(
            participant.automation_step_ids.pan_reason, f"Sent to {address}"
        )

    def test_start_says_who_and_what(self):
        members = self.make_members(self.news, 4)
        members[1].email = members[0].email
        members[2].email = False
        campaign = self.on_lists(self.news)
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Tomorrow", trigger_interval=24)
        self.add_mailing(campaign, "Later", first)
        self.add_mailing(campaign, "For One", domain=f"[('id', '=', {members[3].id})]")
        self.add_tag(campaign, "Warm")
        with self.after():
            start = self.dialog(campaign.action_pan_start())
        self.assertEqual(start.audience, "4 (News)")
        self.assertEqual(
            start.now.split("\n"), ["First: 2", "Later: 2", "For One: 1", "Warm: 4"]
        )
        with self.after(), self.outbox():
            start.action_start()
            self.intake()
            self.job()
        self.assertEqual(len(self._mails), 5, "What it said")

    def test_start_again_says_what_is_overdue(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        campaign.done_automation()
        self.env["mail.blacklist"]._add(self.contacts[0].email)
        with self.after(days=1):
            campaign.invalidate_recordset()
            start = self.dialog(campaign.action_pan_start())
            self.assertEqual(start.audience, "0")
            self.assertEqual(start.now, "Second: 2")

    def test_update_says_what_happens_now(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        added = self.add_mailing(campaign, "Added", first, trigger_interval=1)
        self.add_mailing(campaign, "Next week", first, trigger_interval=168)
        with self.after(days=1):
            campaign.invalidate_recordset()
            update = self.dialog(campaign.action_pan_update())
            self.assertTrue(update.only_update)
            self.assertEqual(update.now_updated, "Added: 3")
            self.assertFalse(self.activities(added), "It only looked")
            update.action_start()
        self.work(days=1)
        self.assertEqual(len(self._mails), 3)

    @mute_logger(
        "odoo.addons.mail.models.mail_mail",
        "odoo.addons.pan_marketing_automation.models.automation_record_step_engine",
    )
    def test_mail_server_failure_in_words(self):
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "First")
        refused = ConnectionRefusedError(111, "Connection refused")
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            with patch.object(
                self.env.registry["ir.mail_server"], "_connect__", side_effect=refused
            ):
                self.job()
        failed = self.activities(step)
        self.assertEqual(set(failed.mapped("state")), {"error"})
        self.assertIn("Connection failed", failed[0].pan_reason)
        self.assertIn("111", failed[0].error_trace)
        failed[0].pan_interrupted = True
        with self.after(minutes=5):
            retried = failed.with_user(self.user_marketing).action_pan_retry()
        self.assertEqual(retried["params"]["message"], "2 to retry, 1 not")
        self.assertEqual(failed.mapped("state"), ["error", "scheduled", "scheduled"])
        with self.assertRaises(UserError):
            failed[0].action_pan_retry()
        with self.assertRaises(UserError):
            failed[1].action_pan_retry()
        self.work(minutes=10)
        self.assertEqual(len(self._mails), 2)
        failed[0].retry()  # by hand, for one
        self.assertFalse(failed[0].pan_interrupted)

    def test_ended_because_the_mail_was_not_sent(self):
        self.env["mail.blacklist"]._add(self.contacts[0].email)
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_activity(campaign, "Call", first)
        self.go(campaign)
        blocked = self.activities(first, self.contacts[0]).record_id
        self.assertEqual(blocked.state, "done")
        self.assertEqual(blocked.pan_ended_because, "Blacklisted Address")
        mailed = self.activities(first, self.contacts[1]).record_id
        self.assertFalse(mailed.pan_ended_because)
        mailed.automation_step_ids.state = "scheduled"
        mailed.with_user(self.user_marketing).action_pan_remove()
        self.assertEqual(mailed.pan_ended_because, "Taken out by hand")

    def test_a_tag_that_is_added_is_not_deleted(self):
        """Nor the one above it, which takes it along in the database. A lead's tags are
        of CRM, that need not be there."""
        audiences = [(self.make_campaign(), "res.partner.category")]
        if "crm.tag" in self.env:
            admin = self.env.ref("base.user_admin")
            leads = {
                "model_id": self.env["ir.model"]._get("crm.lead").id,
                "editable_domain": "[('id', '=', 0)]",
            }
            audiences.append((self.make_campaign(admin, **leads), "crm.tag"))
        for campaign, model in audiences:
            with self.subTest(model):
                tag, other = self.env[model].create([{"name": "A"}, {"name": "B"}])
                self.add_step(
                    campaign, "Tag", step_type="tag", pan_tag_ref=f"{model},{tag.id}"
                )
                above = tag
                if "parent_id" in tag._fields:
                    above = tag.create({"name": "Above"})
                    tag.parent_id = above
                self.go(campaign)
                for wanted in (tag, above):
                    with self.assertRaisesRegex(UserError, "Welcome.* adds this tag"):
                        wanted.unlink()
                other.unlink()
                campaign.done_automation()
                above.unlink()
                self.assertFalse(tag.exists())

    def test_update_checks_what_start_checks(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        update = self.dialog(campaign.action_pan_update())
        self.add_step(campaign, "Empty", first, step_type="tag")
        with self.assertRaisesRegex(ValidationError, "Empty: Choose a tag"):
            campaign.action_pan_update()
        with self.assertRaisesRegex(ValidationError, "Empty: Choose a tag"):
            update.action_start()
