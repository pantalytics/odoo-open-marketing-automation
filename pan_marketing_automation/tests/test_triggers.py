# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import CampaignCommon

MAIL = {
    "after_step",
    "mail_open",
    "mail_not_open",
    "mail_reply",
    "mail_not_reply",
    "mail_click",
    "mail_not_clicked",
    "mail_bounce",
}


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestTriggers(CampaignCommon):
    def test_offered_after_each_activity(self):
        """What the public documentation of Odoo lists per kind of parent, in the flow and
        in the dialog."""
        campaign = self.make_campaign()
        mail = self.add_mailing(campaign, "Mail")
        template = self.add_step(campaign, "Template", step_type="mail")
        action = self.add_action(campaign, "Action", "pass")
        self.add_tag(campaign, "Tag")
        for step, expected in (
            (mail, MAIL),
            (template, MAIL),
            (action, {"after_step"}),
        ):
            with self.subTest(step.name):
                row = step._pan_flow_row(0)
                self.assertEqual({n["trigger"] for n in row["next"]}, expected)
                for trigger in expected:
                    child = self.add_tag(campaign, trigger, step, trigger)
                    self.assertEqual(
                        set(child.pan_trigger_choices), {"start", *expected}
                    )
