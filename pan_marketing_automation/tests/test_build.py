# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestBuild(CampaignCommon):
    def test_triggers_after_a_mailing(self):
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "First")
        self.assertEqual(
            set(step.trigger_child_types),
            {
                "after_step",
                "mail_open",
                "mail_not_open",
                "mail_click",
                "mail_not_clicked",
                "mail_reply",
                "mail_not_reply",
                "mail_bounce",
            },
        )

    def test_expiry_on_every_trigger(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=1)
        second = self.add_mailing(
            campaign, "Second", first, expiry=True, expiry_interval=1
        )
        self.assertTrue(second.allow_expiry)
        second.trigger_type = "mail_not_open"
        self.assertTrue(first.expiry and second.expiry)

    def test_duplicate(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, "mail_not_open")
        self.add_activity(campaign, "Call", first, "mail_click")
        self.go(campaign)
        copy = campaign.copy()
        self.assertEqual(copy.state, "draft")
        self.assertEqual(copy.name, "Welcome (copy)")
        self.assertEqual(copy.record_count, 0)
        copied = {step.name: step for step in copy.automation_step_ids}
        self.assertEqual(set(copied), {"First", "Second", "Call"})
        self.assertEqual(copied["Second"].parent_id, copied["First"])
        self.assertEqual(copied["Call"].trigger_type, "mail_click")
        mailing = copied["First"].pan_mailing_id
        self.assertNotEqual(mailing, first.pan_mailing_id)
        self.assertEqual(mailing.pan_configuration_id, copy)
        self.assertEqual(mailing.pan_automation_step_id, copied["First"])
        self.assertEqual(copied["First"].pan_sent_count, 0)
        mailing.subject = "Edited"
        self.assertEqual(first.pan_mailing_id.subject, "First for {{ object.name }}")
        self.assertNotEqual(copy.pan_utm_campaign_id, campaign.pan_utm_campaign_id)

    def test_a_mailing_has_one_activity(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_step(campaign, "Second", first, step_type="mailing")
        second.pan_mailing_id = first.pan_mailing_id
        self.assertTrue(second.pan_mailing_id)
        self.assertNotEqual(second.pan_mailing_id, first.pan_mailing_id)

    def test_incomplete(self):
        campaign = self.make_campaign()
        with self.assertRaises(UserError):
            campaign.start_automation()
        step = self.add_step(campaign, "Empty one", step_type="mailing")
        with self.assertRaisesRegex(
            ValidationError, "Empty one: The activity has no mail"
        ):
            campaign.start_automation()
        self.env["mailing.mailing"].with_user(self.user_marketing).create(
            {
                "subject": " ",
                "email_from": "marketing@test.example.com",
                "pan_automation_step_id": step.id,
                "mailing_model_id": campaign.model_id.id,
            }
        )
        with self.assertRaisesRegex(
            ValidationError, "Empty one: The mail has no subject"
        ):
            campaign.start_automation()
        step.pan_mailing_id.subject = "Hello"
        with self.assertRaisesRegex(ValidationError, "Empty one: The mail has no text"):
            campaign.start_automation()
        step.pan_mailing_id.body_html = "<p>Dear <t t-out='object.no_such_field'/></p>"
        with (
            self.assertRaisesRegex(ValidationError, "no_such_field"),
            mute_logger("odoo.addons.mail.models.mail_render_mixin"),
        ):
            campaign.start_automation()
        self.assertEqual(campaign.state, "draft")
        step.pan_mailing_id.body_html = "<p>Dear you</p>"
        campaign.start_automation()
        self.assertEqual(campaign.state, "periodic")

    def test_a_list_has_no_address(self):
        campaign = self.make_campaign(
            model_id=self.env["ir.model"]._get("mailing.list").id, editable_domain="[]"
        )
        self.add_mailing(campaign, "First")
        with self.assertRaisesRegex(ValidationError, "Use Mailing Contact"):
            campaign.start_automation()

    def test_export_and_import(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", trigger_interval_type="weeks")
        self.add_mailing(campaign, "Second", first, "mail_not_open")
        data = campaign.sudo()._export_configuration()
        copy = self.env["automation.configuration"]._create_document_from_data(data)
        steps = {step.name: step for step in copy.automation_step_ids}
        self.assertEqual(steps["First"].trigger_interval_type, "weeks")
        self.assertEqual(steps["Second"].parent_id, steps["First"])
        mailing = steps["First"].pan_mailing_id
        self.assertEqual(mailing.subject, first.pan_mailing_id.subject)
        self.assertEqual(str(mailing.body_html), str(first.pan_mailing_id.body_html))
        self.assertEqual(mailing.pan_configuration_id, copy)

    def test_edit_action(self):
        campaign = self.make_campaign()
        step = self.add_step(campaign, "First", step_type="mailing")
        action = step.action_pan_edit_mailing()
        mailing = (
            self.env["mailing.mailing"]
            .with_user(self.user_marketing)
            .with_context(**action["context"])
            .create({"subject": "Hello"})
        )
        self.assertEqual(step.pan_mailing_id, mailing)
        self.assertEqual(mailing.mailing_model_real, "res.partner")
        self.assertEqual(step.action_pan_edit_mailing()["res_id"], mailing.id)

    # ------------------------------------------------------------
    # Test
    # ------------------------------------------------------------

    def test_test(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(
            campaign, "Second", first, trigger_interval=3, trigger_interval_type="days"
        )
        call = self.add_activity(campaign, "Call", first, "mail_click")
        contact = self.contacts[0]
        participant = (
            self.env["automation.record"]
            .with_user(self.user_marketing)
            .browse(campaign._create_record(contact, is_test=True).id)
        )
        steps = participant.automation_step_ids
        with self.after(), self.outbox():
            self.job()
            self.assertEqual(self._mails, [], "The job leaves tests alone")
            steps.run()
            self.assertEqual(self.sent_to(), [self.user_marketing.email_formatted])
            self.assertIn("Dear Contact 0", self._mails[0]["body"])
            self.assertIn("Contact 0", self._mails[0]["subject"])
        self.assertEqual(steps.state, "done")
        children = steps.child_ids
        self.assertEqual(set(children.mapped("name")), {"Second", "Call"})
        with self.after(), self.outbox():
            for child in children:
                child.run()
            self.assertEqual(self.sent_to(), [self.user_marketing.email_formatted])
        self.assertEqual(set(children.mapped("state")), {"done"})
        self.assertEqual(contact.activity_ids.summary, "Call")
        self.assertTrue(children.filtered(lambda s: s.name == "Call").pan_runs_for_real)
        self.assertFalse(steps.pan_runs_for_real)
        for step in (first, call):
            self.assertEqual((step.pan_sent_count, step.pan_failed_count), (0, 0))
        self.assertEqual((campaign.record_count, campaign.click_count), (0, 0))
        self.assertFalse(first.pan_mailing_id.mailing_trace_ids)
        self.go(campaign)
        self.assertIn(
            contact.email_formatted, self.sent_to(), "A test is not being in it"
        )
