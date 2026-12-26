# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestChange(CampaignCommon):
    """A campaign that is changed while it runs."""

    def test_changed_text(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        first.pan_mailing_id.subject = "Changed first"
        second.pan_mailing_id.subject = "Changed second"
        self.work(hours=2)
        self.assertEqual({m["subject"] for m in self._mails}, {"Changed second"})
        self.assertEqual(len(self._mails), 3)

    def test_added_activity(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        added = self.add_mailing(
            campaign, "Added", first, trigger_interval=2, trigger_interval_type="days"
        )
        new = self.make_contacts(1, start=70)
        self.work(hours=1)
        self.assertEqual(self.activities(added).record_id.res_id, new.id)
        campaign.invalidate_recordset(["pan_outdated_count"])
        self.assertEqual(campaign.pan_outdated_count, 3)
        with self.after(days=1):
            campaign.update_participants()
            campaign.update_participants()
        self.assertEqual(campaign.pan_outdated_count, 0)
        self.assertEqual(len(self.activities(added)), 4)
        planned = self.activities(added, self.contacts[0])
        self.assertEqual(
            planned.scheduled_date, self.start_time + timedelta(days=2, minutes=5)
        )
        self.work(days=2, hours=2)
        self.assertEqual(len(self._mails), 4)
        with self.after(days=3):
            campaign.update_participants()
        self.work(days=9)
        self.assertEqual(self._mails, [])

    def test_incomplete_activity_in_a_running_campaign(self):
        """Start refuses it. Added or emptied later it is left out, with the reason."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        call = self.add_activity(campaign, "Call", second)
        self.go(campaign)
        second.pan_mailing_id.write({"body_html": False, "body_arch": False})
        self.work(hours=2)
        self.assertEqual(self._mails, [], "No empty mail")
        left_out = self.activities(second)
        self.assertEqual(set(left_out.mapped("state")), {"cancel"})
        self.assertEqual(set(left_out.mapped("pan_reason")), {"The mail has no text."})
        self.assertEqual(set(self.activities(call).mapped("state")), {"done"})

    def test_added_not_opened(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.go(campaign)
        opened, clicked, silent = self.contacts
        with self.after(hours=1):
            self.trace(first, opened).set_opened()
        self.click(first, clicked, hours=1)
        reminder = self.add_mailing(
            campaign,
            "Reminder",
            first,
            "mail_not_open",
            trigger_interval=3,
            trigger_interval_type="days",
        )
        call = self.add_activity(campaign, "Call", first, "mail_click")
        with self.after(days=2):
            campaign.update_participants()
        self.assertEqual(self.activities(call, clicked).state, "scheduled")
        self.assertTrue(self.activities(call, clicked).scheduled_date)
        self.assertFalse(self.activities(call, opened).scheduled_date)
        self.work(days=3, hours=1)
        self.assertEqual(self.sent_to(), [silent.email_formatted])
        self.assertEqual(self.activities(reminder, opened).state, "rejected")
        self.assertEqual(self.activities(call, clicked).state, "done")

    def test_outdated_whatever_the_order(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", trigger_interval=9)
        self.add_mailing(campaign, "Sooner", first, trigger_interval=1)
        self.go(campaign)
        self.assertEqual(campaign.automation_step_ids[0].name, "Sooner")
        self.assertEqual(campaign.pan_outdated_count, 0)

    def test_added_at_the_start(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        self.go(campaign)
        added = self.add_activity(campaign, "Added")
        gone = self.env["automation.record"].search(
            [
                ("configuration_id", "=", campaign.id),
                ("res_id", "=", self.contacts[0].id),
            ]
        )
        gone.with_user(self.user_marketing).action_pan_remove()
        with self.after(days=1):
            campaign.update_participants()
        self.assertEqual(len(self.activities(added)), 2, "Not who was taken out")

    def test_changed_delay(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_activity(
            campaign, "Second", first, trigger_interval=3, trigger_interval_type="days"
        )
        self.go(campaign)
        second.trigger_interval = 5
        self.make_contacts(1, start=70)
        self.work(minutes=30)
        waits = [
            (s.scheduled_date - s.parent_id.processed_on).days
            for s in self.activities(second)
        ]
        self.assertEqual(waits, [3, 3, 3, 5])

    def test_deleted_activity(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        third = self.add_mailing(campaign, "Third", second)
        other = self.add_activity(campaign, "Other", first, trigger_interval=1)
        self.go(campaign)
        waiting = self.activities(second)
        had = self.activities(first)
        mailings = second.pan_mailing_id | third.pan_mailing_id
        second.unlink()
        self.assertFalse(third.exists())
        self.assertFalse(mailings.exists())
        self.assertEqual(set(waiting.mapped("state")), {"cancel"})
        self.assertEqual(
            set(waiting.mapped("pan_reason")), {"The activity was deleted"}
        )
        self.work(hours=2)
        self.assertEqual(self._mails, [])
        self.assertEqual(set(self.activities(other).mapped("state")), {"done"})
        mailing = first.pan_mailing_id
        first.unlink()
        self.assertTrue(mailing.exists())
        self.assertFalse(mailing.active)
        self.assertEqual(len(mailing.mailing_trace_ids), 3)
        self.assertEqual(set(had.mapped("state")), {"done"})
        self.assertEqual(set(had.mapped("name")), {"First"})
        self.assertEqual(had.configuration_id, campaign.sudo())

    def test_taken_out_by_hand(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        activity = self.activities(second, self.contacts[0])
        activity.record_id.with_user(self.user_marketing).action_pan_remove()
        self.assertEqual(
            (activity.state, activity.pan_reason), ("cancel", "Taken out by hand")
        )
        self.work(hours=2)
        self.assertEqual(len(self._mails), 2)
        self.assertNotIn(self.contacts[0].email_formatted, self.sent_to())
        with self.assertRaises(UserError):
            activity.with_user(self.user_marketing).retry()

    def test_delete_a_campaign(self):
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "First")
        mailing = step.pan_mailing_id
        unused = self.make_campaign(name="Unused")
        unused_step = self.add_mailing(unused, "Unused")
        unused_mailing = unused_step.pan_mailing_id
        test = unused._create_record(self.contacts[0], is_test=True)
        self.go(campaign)
        with self.assertRaises(UserError):
            campaign.unlink()
        self.assertTrue(mailing.exists())
        unused.unlink()
        self.assertFalse(unused_mailing.exists())
        self.assertFalse(unused_step.exists())
        self.assertFalse(test.exists())
