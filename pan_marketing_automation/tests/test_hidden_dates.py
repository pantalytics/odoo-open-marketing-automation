# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestHiddenDates(CampaignCommon):
    """What a campaign does with the date of a record its responsible may not read."""

    def make_date_field(self):
        self.day = self.env["ir.model.fields"].create(
            {
                "name": "x_day",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "ttype": "date",
                "field_description": "Day",
            }
        )

    def on_date(self, days=0):
        return {
            "trigger_date_kind": "date",
            "trigger_date_field_id": self.day.id,
            "trigger_interval_type": "days",
            "trigger_interval": days,
        }

    def hide(self, partner, user):
        self.env["ir.rule"].create(
            {
                "name": "Hide from one user",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain_force": f"[('id', '!=', {partner.id})]"
                f" if user.id == {user.id} else []",
            }
        )

    def test_dates_that_somebody_may_not_read(self):
        """Not by an activity on such a date, for who becomes responsible or is it: how
        many are planned and how many left out would tell the date."""
        admin = self.env.ref("base.user_admin")
        hidden = self.contacts[0]
        self.make_date_field()
        campaign = self.make_campaign(user=admin)
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        self.assertEqual(set(self.activities(first).mapped("state")), {"done"})
        self.hide(hidden, self.user_marketing)
        self.env.invalidate_all()
        mine = campaign.with_user(self.user_marketing)
        with (
            self.assertRaisesRegex(UserError, "cannot read 1 participants"),
            self.env.cr.savepoint(),
        ):
            self.add_tag(mine, "Birthday", **self.on_date(days=1))
        campaign.invalidate_recordset()
        self.assertEqual(campaign.pan_user_id, admin)
        hidden.unlink()
        self.add_tag(mine, "Birthday", **self.on_date(days=1))
        self.assertEqual(campaign.pan_user_id, self.user_marketing)

    def test_dates_that_the_responsible_may_not_read_any_more(self):
        hidden, seen, _other = self.contacts
        self.make_date_field()
        self.contacts.x_day = self.start_time + timedelta(days=30)
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        planned = self.add_tag(campaign, "Planned", **self.on_date())
        self.go(campaign)
        dates = self.activities(planned).mapped("scheduled_date")
        self.assertEqual(len(dates), 3)
        self.hide(hidden, self.user_marketing)
        hidden.x_day = self.start_time + timedelta(days=10)
        seen.x_day = self.start_time + timedelta(days=20)
        self.env.invalidate_all()
        self.assertFalse(campaign.pan_outdated_count)
        direct = self.add_tag(campaign, "Direct", **self.on_date())
        after = self.add_tag(campaign, "After", first, **self.on_date())
        self.assertEqual(campaign.pan_outdated_count, 2)
        with self.after(hours=1):
            campaign.update_participants()
            self.intake()
        self.assertEqual(campaign.pan_outdated_count, 0)
        for step in (direct, after):
            self.assertEqual(
                (step.pan_scheduled_count, step.pan_left_out_count), (2, 0)
            )
            self.assertFalse(self.activities(step, hidden))
        self.assertEqual(self.activities(planned, hidden).scheduled_date, dates[0])
        self.assertNotEqual(self.activities(planned, seen).scheduled_date, dates[0])

    def test_date_field_somebody_may_not_read(self):
        self.make_date_field()
        self.contacts.x_day = self.start_time + timedelta(days=30)
        campaign = self.make_campaign()
        step = self.add_tag(campaign, "Planned", **self.on_date())
        field = self.env["res.partner"]._fields["x_day"]
        with patch.object(field, "groups", "base.group_system"):
            plan = step.sudo()._pan_plan(self.contacts[0], self.start_time)
        self.assertEqual(plan["state"], "rejected")
        self.assertFalse(plan["scheduled_date"] or plan["pan_record_date"])
