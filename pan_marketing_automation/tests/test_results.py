# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestResults(CampaignCommon):
    def test_figures_and_their_lists(self):
        self.make_contacts(3, start=10)
        contacts = self.env["res.partner"].search(
            [("category_id", "=", self.tag.id)], order="id"
        )
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.env["mail.blacklist"]._add(contacts[5].email)
        self.go(campaign)
        with self.after(minutes=10):
            self.trace(first, contacts[0]).set_opened()
            replied = self.trace(first, contacts[2])
            replied.set_opened()
            replied.set_replied()
            self.gateway_mail_trace_bounce(first.pan_mailing_id, contacts[3])
        self.click(first, contacts[1], minutes=10)
        expected = {
            "sent": contacts[:5],
            "opened": contacts[:3],
            "clicked": contacts[1],
            "replied": contacts[2],
            "bounced": contacts[3],
            "failed": contacts.browse(),
            "left_out": contacts[5],
        }
        first.invalidate_recordset()
        for result, people in expected.items():
            with self.subTest(result):
                self.assertEqual(first[f"pan_{result}_count"], len(people))
                action = first.with_context(pan_result=result).action_pan_view_results()
                found = (
                    self.env[action["res_model"]]
                    .with_user(self.user_marketing)
                    .search(action["domain"])
                )
                self.assertEqual(sorted(found.record_id.mapped("res_id")), people.ids)
        self.assertEqual(second.pan_sent_count, 0)
        self.assertEqual(campaign.activity_mail_count, 5)

    def test_what_one_contact_had(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(
            campaign, "Dutch", first, domain="[('country_id.code', '=', 'NL')]"
        )
        self.go(campaign)
        self.work(minutes=1)
        steps = self.env["automation.record.step"].search(
            [
                ("record_id.model", "=", "res.partner"),
                ("record_id.res_id", "=", self.contacts[0].id),
                ("configuration_id", "=", campaign.id),
            ],
            order="id",
        )
        self.assertEqual(
            [(s.name, s.state, s.pan_reason) for s in steps],
            [
                ("First", "done", False),
                ("Dutch", "rejected", "The record does not fit the filter"),
            ],
        )
        self.assertTrue(all(step.processed_on for step in steps))
