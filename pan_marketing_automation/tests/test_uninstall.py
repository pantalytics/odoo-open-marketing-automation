# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from lxml import etree

from odoo.addons.pan_marketing_automation.hooks import post_init_hook, uninstall_hook
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import SQL, file_open

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestUninstall(CampaignCommon):
    def running_campaign(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        return campaign, first, second

    def test_uninstall_hook(self):
        campaign = self.running_campaign()[0]
        stopped = self.activities(self.running_campaign()[2])
        stopped.configuration_id.done_automation()
        first, second = campaign.automation_step_ids
        confirmed = self.add_activity(campaign, "Confirmed", first, "mail_confirm")
        silent = self.add_activity(campaign, "Silent", first, "mail_not_confirm")
        campaign.update_participants()
        mailings = first.pan_mailing_id | second.pan_mailing_id
        group = self.env.ref("mass_mailing.group_mass_mailing_user")
        manager = self.env.ref("automation_oca.group_automation_manager")
        self.assertIn(manager, group.implied_ids)
        menu = self.env.ref("automation_oca.automation_root_menu")
        self.assertFalse(menu.active)
        uninstall_hook(self.env)
        campaign, first, mailings = campaign.sudo(), first.sudo(), mailings.sudo()
        self.assertEqual(campaign.state, "done")
        self.assertEqual(set(self.activities(second).mapped("state")), {"cancel"})
        self.assertEqual(set(stopped.mapped("state")), {"cancel"})
        self.assertEqual(confirmed.sudo().trigger_type, "mail_click")
        self.assertEqual(
            self.activities(confirmed).mapped("trigger_type"), ["mail_click"] * 3
        )
        self.assertEqual(silent.sudo().trigger_type, "mail_not_clicked")
        self.assertEqual(
            set(self.activities(silent).mapped("trigger_type")), {"mail_not_clicked"}
        )
        self.assertEqual(mailings.mapped("state"), ["done", "done"])
        self.assertEqual(mailings.mapped("kpi_mail_required"), [False, False])
        for mailing in mailings:
            recipients = mailing._parse_mailing_domain()
            self.assertEqual(self.env["res.partner"].search_count(recipients), 0)
        self.assertEqual(len(first.pan_mailing_id.mailing_trace_ids), 3)
        action = self.env.ref("mass_mailing.mailing_mailing_action_mail")
        self.assertEqual(action.domain, "[('mailing_type', '=', 'mail')]")
        cron = self.env.ref("automation_oca.cron_configuration_run")
        self.assertEqual((cron.interval_number, cron.interval_type), (6, "hours"))
        self.assertNotIn(manager, group.implied_ids)
        self.assertTrue(menu.active)
        post_init_hook(self.env)
        self.assertEqual((cron.interval_number, cron.interval_type), (30, "minutes"))

    def test_the_target_goes(self):
        """The app of a campaign's target is uninstalled; tools/uninstall_target_test.py
        does that for real."""
        campaign, _first, second = self.running_campaign()
        tag = self.add_tag(campaign, "Tag")
        self.env["automation.configuration"].sudo()._pan_target_goes(
            ["res.partner", "res.partner.category"]
        )
        self.assertEqual(campaign.state, "done")
        self.assertFalse(tag.pan_tag_ref)
        participants = self.activities(second).record_id
        self.assertEqual(participants.mapped("res_id"), [0, 0, 0])
        self.assertEqual(
            set(self.activities(second).mapped("pan_reason")), {"Record deleted"}
        )
        # What is left of the app is the name of the model.
        [(gone,)] = self.env.execute_query(
            SQL(
                """INSERT INTO ir_model (model, name, "order", state)
                   VALUES ('gone.app', '{"en_US": "Gone"}', 'id', 'base') RETURNING id"""
            )
        )
        self.env.cr.execute(
            "UPDATE automation_configuration SET model_id = %s WHERE id = %s",
            [gone, campaign.id],
        )
        self.env.cr.execute(
            "UPDATE automation_record SET model = 'gone.app' WHERE configuration_id = %s",
            [campaign.id],
        )
        self.env.invalidate_all()
        reason = "Gone is not installed any more."
        for user in (self.user_marketing, self.env.ref("base.user_admin")):
            seen = campaign.with_user(user)
            for model in (seen, seen.automation_step_ids, participants):
                records = model.with_user(user)
                arch = records.get_view(view_type="form")["arch"]
                shown = {
                    node.get("name")
                    for node in etree.fromstring(arch).iter("field")
                    if node.get("name") in records._fields
                }
                self.assertTrue(records.read(sorted(shown)))
            self.assertEqual(seen.pan_target_problem, reason)
            for method in (seen.action_pan_start, seen.action_pan_test):
                with self.assertRaisesRegex(UserError, reason):
                    method()
        self.work(hours=3)
        self.assertEqual(self._mails, [])

    def test_neutralize(self):
        campaign, _first, second = self.running_campaign()
        server = self.env["ir.mail_server"].create(
            {"name": "Out", "smtp_host": "192.0.2.1"}
        )
        second.pan_mailing_id.mail_server_id = server
        self.env.flush_all()
        with file_open("pan_marketing_automation/data/neutralize.sql") as script:
            self.env.cr.execute(script.read())
        self.env.invalidate_all()
        self.assertEqual(campaign.state, "done")
        self.assertFalse(second.pan_mailing_id.mail_server_id)
        self.work(hours=2)
        self.assertEqual(self._mails, [])
