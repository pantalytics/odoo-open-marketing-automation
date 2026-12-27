# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from .common import SmsCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestSmsBuild(SmsCommon):
    def test_triggers_after_a_text(self):
        """Clicked, not clicked, bounced and after it. Nobody knows who read a text."""
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        mail = self.add_mailing(campaign, "Mail")
        self.assertEqual(
            set(text.trigger_child_types),
            {"after_step", "sms_click", "sms_not_clicked", "sms_bounce"},
        )
        self.assertFalse({"sms_click", "sms_bounce"} & set(mail.trigger_child_types))
        with self.assertRaises(ValidationError):
            self.add_activity(campaign, "Opened", text, "mail_open")
        for trigger in text.trigger_child_types:
            child = self.add_tag(campaign, trigger, text, trigger)
            self.assertEqual(
                set(child.pan_trigger_choices), {"start", *text.trigger_child_types}
            )

    def test_the_text_belongs_to_the_campaign(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        mailing = text.pan_mailing_id
        self.assertEqual(mailing.mailing_type, "sms")
        self.assertTrue(mailing.sms_allow_unsubscribe)
        action = self.env.ref("mass_mailing_sms.mailing_mailing_action_sms")
        self.assertIn("('pan_configuration_id', '=', False)", action.domain)
        for method in ("action_put_in_queue", "action_send_sms", "action_send_mail"):
            with self.assertRaises(UserError):
                getattr(mailing, method)()
        with self.assertRaises(UserError):
            mailing.action_send_sms(res_ids=self.contacts.ids)

    def test_form(self):
        campaign = self.make_campaign()
        steps = self.env["automation.configuration.step"].with_env(campaign.env)
        with Form(steps.with_context(default_configuration_id=campaign.id)) as f:
            f.name = "Text"
            f.step_type = "sms"
        self.assertEqual(f.record.step_type, "sms")

    def test_not_startable(self):
        campaign = self.make_campaign()
        step = self.add_step(campaign, "Text", step_type="sms")
        with self.assertRaisesRegex(ValidationError, "Text: .* no text message"):
            campaign.start_automation()
        step.unlink()
        step = self.add_sms(campaign, "Empty", text=" ")
        with self.assertRaisesRegex(ValidationError, "Empty: .* no text"):
            campaign.start_automation()
        step.pan_mailing_id.body_plaintext = "Dear {{ object.no_such_field }}"
        with self.assertRaisesRegex(ValidationError, "Empty: "):
            campaign.start_automation()
        step.pan_mailing_id.body_plaintext = "Dear {{ object.name }}"
        campaign.start_automation()
        self.assertEqual(campaign.state, "periodic")

    def test_records_without_a_number(self):
        campaign = self.make_campaign(
            model_id=self.env["ir.model"]._get("mailing.list").id, editable_domain="[]"
        )
        step = self.add_step(campaign, "Text", step_type="sms")
        self.assertEqual(step._pan_problem(), "These records have no phone number.")

    def test_changing_the_type_keeps_both_texts(self):
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "First")
        mailing = step.pan_mailing_id
        step.step_type = "sms"
        self.assertEqual(mailing.mailing_type, "sms")
        self.assertEqual(step._pan_problem(), "The text message has no text.")
        mailing.body_plaintext = "Hello"
        step.step_type = "mailing"
        self.assertEqual(mailing.mailing_type, "mail")
        self.assertIn("Offer", mailing.body_html)
        self.assertEqual(mailing.body_plaintext, "Hello")

    def test_copy_and_export(self):
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        self.add_activity(campaign, "Clicked", text, "sms_click")
        copy = campaign.copy().automation_direct_step_ids
        self.assertNotEqual(copy.pan_mailing_id, text.pan_mailing_id)
        self.assertEqual(copy.pan_mailing_id.mailing_type, "sms")
        copy.pan_mailing_id.body_plaintext = "Other"
        self.assertIn("Hello", text.pan_mailing_id.body_plaintext)
        data = text.sudo()._export_step(
            {"activity_types": {}, "mail_templates": {}, "server_actions": {}}
        )
        vals = campaign._create_step_vals(data)
        imported = self.env["mailing.mailing"].browse(vals["pan_mailing_id"])
        for name in ("mailing_type", "body_plaintext", "sms_allow_unsubscribe"):
            self.assertEqual(imported[name], text.pan_mailing_id[name], name)

    def test_who_changes_the_text_becomes_responsible(self):
        admin = self.env.ref("base.user_admin")
        campaign = self.make_campaign(user=admin)
        text = self.add_sms(campaign, "Text")
        self.assertEqual(campaign.pan_user_id, admin)
        text.pan_mailing_id.with_user(self.user_marketing).body_plaintext = "Mine"
        self.assertEqual(campaign.pan_user_id, self.user_marketing)

    def test_screens(self):
        """A text shows as a text: its own button, and nothing opened or replied."""
        campaign = self.make_campaign()
        text = self.add_sms(campaign, "Text")
        self.add_activity(campaign, "Later", text, trigger_interval=1)
        self.go(campaign)
        self.click_sms(text, self.contacts[0])
        campaign.invalidate_recordset(["pan_flow"])
        row = campaign.pan_flow[0]
        self.assertEqual(row["type_label"], "SMS")
        self.assertEqual(row["edit_action"], "action_pan_edit_mailing")
        self.assertEqual(
            [figure["result"] for figure in row["results"]],
            ["sent", "clicked", "bounced"],
        )
        names = [following["name"] for following in row["next"]]
        self.assertIn("Not clicked", names)
        participant = self.activities(text, self.contacts[0]).record_id
        marks = [mark["name"] for mark in participant.pan_flow[0]["marks"]]
        self.assertEqual(marks, ["Clicked"])

    def test_no_sending_from_the_form(self):
        """Odoo's own buttons and the recipients are not on the form of an activity."""
        form = self.env["mailing.mailing"].get_view(view_type="form")["arch"]
        tree = etree.fromstring(form)
        for path in (
            "//button[@name='action_launch']",
            "//button[@name='action_schedule']",
            "//button[@name='action_put_in_queue']",
            "//button[@name='action_send_mail']",
            "//page[@name='ab_testing']",
            "//div[@name='mailing_model_id_container']",
        ):
            nodes = tree.xpath(path)
            self.assertTrue(nodes, path)
            for node in nodes:
                self.assertIn("pan_automation_step_id", node.get("invisible"), path)

    def test_text_between_the_templates(self):
        """Of its campaign: with the editor for texts, and sent by the campaign only."""
        campaign = self.make_campaign()
        self.add_mailing(campaign, "Mail")
        text = self.add_sms(campaign, "Text").pan_mailing_id
        self.assertEqual(campaign.pan_template_count, 2)
        action = campaign.action_pan_view_templates()
        self.assertIn(text, text.search(action["domain"]))
        view = self.env["mailing.mailing"].get_view(action["views"][0][0], "list")
        self.assertIn("mailing_type", view["arch"])
        editor = text.action_pan_edit_template()
        self.assertEqual(editor["res_id"], text.id)
        self.assertTrue(editor["context"]["mailing_sms"])
        for method in ("action_put_in_queue", "action_send_mail"):
            with self.subTest(method), self.assertRaises(UserError):
                getattr(text, method)()

    def test_graph_of_a_text(self):
        campaign = self.make_campaign()
        step = self.add_sms(campaign, "Text")
        self.contacts[0].phone = False
        self.go(campaign)
        self.env.flush_all()
        lines = campaign.pan_get_flow_graph()["steps"][str(step.id)]
        self.assertEqual((sum(lines["success"]), sum(lines["rejected"])), (2, 1))
        self.assertEqual(step.pan_sent_count, 2)
