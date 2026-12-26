# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_marketing_automation.hooks import post_init_hook, uninstall_hook
from odoo.tests import tagged
from odoo.tools import file_open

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
