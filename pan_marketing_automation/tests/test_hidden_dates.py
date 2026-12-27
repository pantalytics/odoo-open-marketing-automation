# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import CampaignCommon

INTAKE_LOG = (
    "odoo.addons.pan_marketing_automation.models.automation_configuration_intake"
)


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
            other = step.sudo()._pan_plan(self.contacts[1], self.start_time)
        self.assertNotIn("state", plan, "It waits: see test_closed_date_field")
        self.assertFalse(plan["pan_record_date"])
        self.assertEqual(plan, other, "It tells nothing of the date")

    def closed(self):
        """Odoo has this for a field of a module, not for one made by hand."""
        field = self.env["res.partner"]._fields["x_day"]
        return patch.object(field, "groups", "base.group_system")

    def test_closed_date_field(self):
        """Start, Update and the campaign say so. Nobody loses the activity."""
        self.make_date_field()
        early, late, empty = self.contacts
        early.x_day = self.start_time + timedelta(days=5)
        late.x_day = self.start_time + timedelta(days=9)
        campaign = self.make_campaign()
        first = self.add_tag(campaign, "First")
        direct = self.add_mailing(campaign, "Direct", **self.on_date())
        said = 'may not read "Day"'
        with self.closed():
            for start in (campaign.action_pan_start, campaign.start_automation):
                with self.assertRaisesRegex(ValidationError, f"Direct: .*{said}"):
                    start()
        self.go(campaign)
        after = self.add_mailing(campaign, "After", first, **self.on_date())
        with self.closed():
            for update in (campaign.action_pan_update, campaign.update_participants):
                with self.assertRaisesRegex(UserError, said):
                    update()
        self.assertFalse(self.activities(after))
        new = self.make_contacts(1, start=50, x_day=self.start_time + timedelta(days=8))
        with self.closed(), mute_logger(INTAKE_LOG):
            self.work(days=6)
            self.assertEqual(self._mails, [])
            self.assertIn(said, campaign.pan_error)
            for step in (direct, after):
                self.assertEqual(self.activities(step, new).state, "scheduled")
            self.assertEqual(self.activities(direct, early).state, "scheduled")
        self.work(days=6, hours=1)
        self.assertFalse(campaign.pan_error)
        self.assertEqual(self.sent_to(), [early.email_formatted], "It was planned then")
        self.work(days=10)
        self.assertEqual(
            self.sent_to(), sorted([late.email_formatted, *[new.email_formatted] * 2])
        )
        self.assertEqual(self.activities(direct, empty).state, "rejected")

    def test_closed_date_field_without_a_date(self):
        """After the repair it is left out, and does not run without its date."""
        self.make_date_field()
        campaign = self.make_campaign()
        first = self.add_tag(campaign, "First")
        after = self.add_mailing(campaign, "After", first, **self.on_date())
        with self.closed(), mute_logger(INTAKE_LOG):
            self.env["automation.configuration"].flush_model()
            campaign.state = "periodic"
            self.work()
        self.assertEqual(set(self.activities(after).mapped("state")), {"scheduled"})
        self.work(hours=1)
        self.assertEqual(self._mails, [])
        self.assertEqual(
            set(self.activities(after).mapped("pan_reason")), {"The record has no date"}
        )
