# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestScreens(CampaignCommon):
    def flow(self, campaign):
        campaign.invalidate_recordset(["pan_flow"])
        return campaign.pan_flow

    # The flow of a campaign

    def test_flow_order(self):
        """Children right after their parent, the soonest first."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_activity(campaign, "Second", trigger_interval=5)
        late = self.add_mailing(campaign, "Late", first, trigger_interval=9)
        self.add_mailing(campaign, "Soon", first, "mail_open", trigger_interval=1)
        self.add_activity(campaign, "Last", late)
        rows = [(row["name"], row["depth"]) for row in self.flow(campaign)]
        expected = [("First", 0), ("Soon", 1), ("Late", 1), ("Last", 2), ("Second", 0)]
        self.assertEqual(rows, expected)
        self.assertEqual(second.parent_id.id, False)

    def test_flow_words(self):
        campaign = self.make_campaign()
        date = self.env["ir.model.fields"]._get("res.partner", "create_date")
        first = self.add_mailing(campaign, "First")
        for vals, words in [
            ({"trigger_interval": 0}, "Immediately"),
            ({"trigger_interval": 1}, "After 1 hour"),
            ({"trigger_interval": 3, "trigger_interval_type": "days"}, "After 3 days"),
            (
                {"trigger_date_kind": "date", "trigger_date_field_id": date.id},
                "3 days after Created on",
            ),
            ({"trigger_interval": -1}, "1 day before Created on"),
            ({"trigger_interval": 0}, "On Created on"),
        ]:
            first.write(vals)
            self.assertEqual(self.flow(campaign)[0]["when"], words)

    def test_flow_next(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "Mail")
        self.add_activity(campaign, "Call", trigger_interval=1)
        mail, call = self.flow(campaign)
        self.assertEqual(
            {row["trigger"] for row in mail["next"]},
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
        self.assertNotIn("mail_open", {row["trigger"] for row in call["next"]})
        self.assertIn("activity_done", {row["trigger"] for row in call["next"]})

    def test_flow_figures(self):
        """None before it ran; then what was sent, also when nobody opened."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_activity(campaign, "Later", first, trigger_interval=2)
        self.assertEqual(self.flow(campaign)[0]["results"], [])
        self.go(campaign)
        self.click(first, self.contacts[0], hours=1)
        mail, later = self.flow(campaign)
        figures = {
            row["result"]: (row["count"], row["share"]) for row in mail["results"]
        }
        self.assertEqual(figures["sent"], (3, None))
        self.assertEqual(figures["clicked"], (1, 33))
        self.assertEqual(figures["replied"], (0, 0))
        self.assertEqual(
            [(row["result"], row["count"]) for row in later["results"]],
            [("scheduled", 3), ("sent", 0)],
        )
        listed = first.with_context(pan_result="clicked").action_pan_view_results()
        self.assertTrue(listed["res_model"])
        waiting = campaign.automation_step_ids.filtered(lambda s: s.name == "Later")
        action = waiting.with_context(pan_result="scheduled").action_pan_view_results()
        self.assertEqual(
            self.env[action["res_model"]].search_count(action["domain"]), 3
        )

    # The dialog of an activity

    def test_delay(self):
        """No minus sign: a number, and before or after the date."""
        campaign = self.make_campaign()
        steps = campaign.automation_step_ids.with_context(
            default_configuration_id=campaign.id
        )
        with Form(steps) as form:
            form.name = "Birthday"
            form.step_type = "activity"
            form.activity_type_id = self.env.ref("mail.mail_activity_data_todo")
            form.pan_delay = 2
            self.assertEqual(form.activity_user_type, "specific")
            self.assertEqual(form.activity_user_id, self.user_marketing)
        step = form.save()
        date = self.env["ir.model.fields"]._get("res.partner", "create_date")
        with Form(step) as form:
            self.assertEqual((form.pan_delay, form.pan_delay_side), (2, "after"))
            form.trigger_date_kind = "date"
            form.trigger_date_field_id = date
            form.pan_delay = 7
            form.pan_delay_side = "before"
        self.assertEqual(step.trigger_interval, -7)
        with Form(step) as form:
            self.assertEqual((form.pan_delay, form.pan_delay_side), (7, "before"))
            form.trigger_date_kind = "offset"
        self.assertEqual(step.trigger_interval, 7)

    def test_trigger_choices(self):
        campaign = self.make_campaign()
        mail = self.add_mailing(campaign, "Mail")
        call = self.add_activity(campaign, "Call", mail, "mail_click")
        self.assertIn("mail_open", call.pan_trigger_choices)
        self.assertNotIn("activity_done", call.pan_trigger_choices)
        self.assertNotIn("mail_open", mail.pan_trigger_choices)

    def test_no_activities_on_this_target(self):
        """Odoo has no activities on a mailing contact: said now, not per participant."""
        campaign = self.make_campaign(
            model_id=self.env["ir.model"]._get("mailing.contact").id,
            editable_domain="[]",
            pan_all_contacts=True,
        )
        self.add_activity(campaign, "Call")
        self.assertIn("no activities", self.flow(campaign)[0]["problem"])
        with self.assertRaises(ValidationError):
            campaign._pan_check_startable()

    def test_impossible_flows(self):
        campaign, other = self.make_campaign(), self.make_campaign()
        mail = self.add_mailing(campaign, "Mail")
        child = self.add_activity(campaign, "Child", mail, "mail_open")
        with self.assertRaises(ValidationError):
            mail.write({"trigger_type": "after_step", "parent_id": child.id})
        with self.assertRaises(ValidationError):
            child.parent_id = self.add_mailing(other, "Other")
        with self.assertRaises(ValidationError):
            todo = self.env.ref("mail.mail_activity_data_todo")
            mail.write({"step_type": "activity", "activity_type_id": todo.id})

    # Audience, test and start

    def test_lists_choose_the_target(self):
        news = self.env["mailing.list"].create({"name": "News"})
        campaigns = self.env["automation.configuration"].with_user(self.user_marketing)
        with Form(campaigns) as form:
            form.name = "News"
            form.pan_mailing_list_ids.add(news)
            self.assertEqual(form.model_id.model, "mailing.contact")
            self.assertEqual(form.editable_domain, "[]", "The filter stays the user's")
            self.assertTrue(form._get_modifier("pan_all_contacts", "invisible"))
            form.model_id = self.env["ir.model"]._get("res.partner")
            self.assertFalse(form.pan_mailing_list_ids.ids)
            self.assertTrue(form._get_modifier("pan_mailing_list_ids", "invisible"))
        with self.assertRaises(ValidationError):
            form.record.pan_mailing_list_ids = news

    def test_stop_on_a_phone(self):
        """A phone shows the first button, the others are behind a menu."""
        arch = self.env["automation.configuration"].get_view(view_type="form")["arch"]
        buttons = etree.fromstring(arch).findall(".//header/button")
        for state, first in (
            ("draft", "action_pan_start"),
            ("done", "action_pan_start"),
            ("periodic", "done_automation"),
            ("ondemand", "done_automation"),
        ):
            values = {"state": state, "active": True, "pan_target_problem": False}
            shown = [
                button.get("name")
                for button in buttons
                if not safe_eval(button.get("invisible", "False"), dict(values))
            ]
            self.assertEqual(shown[0], first, state)

    def test_start_dialog(self):
        campaign = self.make_campaign()
        with self.assertRaises(UserError):
            campaign.action_pan_start()
        first = self.add_activity(campaign, "First")
        self.add_activity(campaign, "Second", first, trigger_interval=2)
        starts = self.env["pan.campaign.start"].with_user(self.user_marketing)
        action = campaign.action_pan_start()
        self.assertEqual(campaign.state, "draft")
        start = starts.browse(action["res_id"])
        self.assertEqual((start.audience_count, start.overdue_count), (3, 0))
        with self.after():
            start.action_start()
            self.intake()
            self.job()
        self.assertEqual(campaign.state, "periodic")
        self.assertFalse(campaign.action_pan_start())
        start.action_start()  # a second tab
        campaign.done_automation()
        with self.after(days=3):
            campaign.invalidate_recordset()
            again = starts.create({"configuration_id": campaign.id})
            self.assertEqual(again.overdue_count, 3)

    def test_start_updates_participants(self):
        for update in (True, False):
            campaign = self.make_campaign()
            first = self.add_activity(campaign, "First")
            self.go(campaign)
            campaign.done_automation()
            added = self.add_activity(campaign, "Added", first, trigger_interval=1)
            campaign.invalidate_recordset()
            start = (
                self.env["pan.campaign.start"]
                .with_user(self.user_marketing)
                .create(
                    {"configuration_id": campaign.id, "update_participants": update}
                )
            )
            self.assertEqual(start.outdated_count, 3)
            start.action_start()
            self.assertEqual(len(self.activities(added)), 3 if update else 0)

    def test_test_dialog(self):
        campaign = self.make_campaign()
        with self.assertRaises(UserError):
            campaign.action_pan_test()
        self.add_mailing(campaign, "First")
        action = campaign.action_pan_test()
        tests = self.env[action["res_model"]].with_user(self.user_marketing)
        form = Form(tests.with_context(action["context"]))
        self.assertIn(form.resource_ref, [f"res.partner,{c.id}" for c in self.contacts])
        self.assertEqual(form.pan_send_to, self.user_marketing.email_normalized)

    # Participants

    def test_participant(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_activity(campaign, "Clicked", first, "mail_click")
        self.add_activity(
            campaign, "Rejected", first, trigger_interval=1, domain="[('id', '=', 0)]"
        )
        self.go(campaign)
        self.click(first, self.contacts[0], minutes=10)
        self.work(hours=2)
        step = self.activities(first, self.contacts[0])
        rows = {
            row["name"]: row
            for row in step.record_id.with_user(self.user_marketing).pan_flow
        }
        self.assertIn("Clicked", [mark["name"] for mark in rows["First"]["marks"]])
        self.assertEqual(rows["Clicked"]["state"], "done")
        self.assertEqual(rows["Rejected"]["state"], "rejected")
        self.assertTrue(rows["Rejected"]["reason"])
        self.assertFalse(rows["Rejected"]["retry"])
        self.assertEqual(rows["First"]["depth"], 0)
        self.assertEqual(rows["Rejected"]["depth"], 1)

    def test_find_participant(self):
        campaign = self.make_campaign()
        self.add_activity(campaign, "First")
        self.contacts[1].name = "Zebediah Quux"
        self.go(campaign)
        participants = self.env["automation.record"].with_user(self.user_marketing)
        found = participants.search([("name", "ilike", "zebediah")])
        self.assertEqual(found.res_id, self.contacts[1].id)
        steps = self.env["automation.record.step"].with_user(self.user_marketing)
        found = steps.search([("record_id.name", "ilike", "zebediah")])
        self.assertEqual(found.record_id.res_id, self.contacts[1].id)
        action = found.action_pan_open_participant()
        self.assertEqual(action["res_id"], found.record_id.id)

    # Menus

    def test_one_app(self):
        self.assertFalse(self.env.ref("automation_oca.automation_root_menu").active)
        menus = self.env["ir.ui.menu"].with_user(self.user_marketing)
        root = self.env.ref("pan_marketing_automation.menu_root")
        self.assertIn(root.id, menus._visible_menu_ids())
        employee = menus.with_user(self.user_employee)
        self.assertNotIn(root.id, employee._visible_menu_ids())
