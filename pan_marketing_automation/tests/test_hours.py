# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch

import pytz
from freezegun import freeze_time

from odoo import fields
from odoo.addons.pan_marketing_automation.models import (
    automation_record_step_engine as engine,
)
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import CampaignCommon

AMSTERDAM = pytz.timezone("Europe/Amsterdam")
# 14 January 2031 is a Tuesday.
NIGHT, BEFORE, OPENS = "2031-01-14 03:00", "2031-01-14 07:59", "2031-01-14 08:00"


def utc(local):
    """That time on the clock in Amsterdam, as Odoo keeps it."""
    value = AMSTERDAM.localize(datetime.strptime(local, "%Y-%m-%d %H:%M"))
    return value.astimezone(pytz.utc).replace(tzinfo=None)


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestHours(CampaignCommon):
    @contextmanager
    def at(self, local):
        with freeze_time(utc(local)) as clock, self.outbox():
            yield clock

    def with_hours(self, **vals):
        return self.make_campaign(pan_send_hours=True, **vals)

    def begin(self, campaign, local=NIGHT):
        """Start and take in, before the job runs."""
        with self.at(local):
            campaign.start_automation()
            self.intake()

    def job_at(self, local):
        """How many mails went out then."""
        with self.at(local):
            self.job()
        return len(self._mails)

    def wakes(self):
        cron = self.env.ref("automation_oca.cron_step_execute")
        triggers = self.env["ir.cron.trigger"].search([("cron_id", "=", cron.id)])
        return triggers.mapped("call_at")

    def test_off_by_default(self):
        campaign = self.make_campaign()
        self.assertFalse(campaign.pan_send_hours)
        self.add_mailing(campaign, "First")
        self.begin(campaign)
        self.assertEqual(self.job_at(NIGHT), 3)

    def test_nothing_at_night(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First")
        inside = [
            self.add_tag(campaign, "Tag"),
            self.add_activity(campaign, "Call"),
            self.add_action(campaign, "Action", "record.write({'comment': 'done'})"),
        ]
        after = self.add_tag(campaign, "After", first)
        other = self.make_campaign(name="Other")
        self.add_mailing(other, "Other")
        self.begin(campaign)
        self.begin(other)
        self.assertEqual(self.job_at(NIGHT), 3)
        self.assertEqual({m["subject"][:5] for m in self._mails}, {"Other"})
        self.assertEqual(set(self.activities(first).mapped("state")), {"scheduled"})
        self.assertFalse(self.activities(after))
        for step in inside:
            self.assertEqual(set(self.activities(step).mapped("state")), {"done"})
        self.assertIn(utc(OPENS), self.wakes())
        self.assertEqual(self.job_at(BEFORE), 0)
        self.assertEqual(self.job_at(OPENS), 3)
        self.assertEqual({m["subject"][:5] for m in self._mails}, {"First"})
        self.assertEqual(set(self.activities(after).mapped("state")), {"done"})
        for later in (OPENS, "2031-01-14 12:00", "2031-01-15 08:00"):
            self.assertEqual(self.job_at(later), 0, "Nobody gets a mail twice")

    def test_the_job_does_not_ask_for_another_run(self):
        """With something left Odoo calls the job again at once, all night long."""
        campaign = self.with_hours()
        self.add_mailing(campaign, "First")
        self.begin(campaign)
        Step = self.env.registry["automation.record.step"]
        commit, left = Step._pan_commit, []

        def spy(model, processed=0, remaining=0):
            left.append(remaining)
            return commit(model, processed, remaining)

        with patch.object(Step, "_pan_commit", spy):
            self.assertEqual(self.job_at(NIGHT), 0)
        self.assertEqual(set(left), {0})

    def test_hours_end_between_two_batches(self):
        """Also not the first batch of the next mail."""
        campaign = self.with_hours()
        steps = [self.add_mailing(campaign, name) for name in ("First", "Second")]
        self.begin(campaign)
        Step = self.env.registry["automation.record.step"]
        run_batch = Step._pan_run_batch
        with (
            self.at("2031-01-14 17:59") as clock,
            patch.object(engine, "BATCH", 2),
        ):

            def run_until_six(model, config_step):
                result = run_batch(model, config_step)
                clock.move_to(utc("2031-01-14 18:00"))
                return result

            with patch.object(Step, "_pan_run_batch", run_until_six):
                self.job()
            self.assertEqual(len(self._mails), 2)
        self.assertIn(utc("2031-01-15 08:00"), self.wakes())
        self.assertEqual(self.job_at("2031-01-15 08:00"), 4)
        for step in steps:
            self.assertEqual(set(self.activities(step).mapped("state")), {"done"})

    # ------------------------------------------------------------
    # Expiry and what is counted from sending
    # ------------------------------------------------------------

    def test_expiry_counts_from_the_opening(self):
        for job_at, state in (
            ("2031-01-14 09:59", "done"),
            ("2031-01-14 10:01", "expired"),
        ):
            campaign = self.with_hours()
            first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=2)
            self.begin(campaign)
            self.job_at("2031-01-14 06:00")
            self.job_at(job_at)
            self.assertEqual(set(self.activities(first).mapped("state")), {state})

    def test_expiry_when_the_hours_came_later(self):
        """Planned without hours, so its time was up in the night."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=2)
        call = self.add_activity(campaign, "Call", expiry=True, expiry_interval=2)
        self.begin(campaign)
        campaign.pan_send_hours = True
        self.job_at("2031-01-14 06:00")
        self.assertEqual(set(self.activities(first).mapped("state")), {"scheduled"})
        self.assertEqual(set(self.activities(call).mapped("state")), {"expired"})
        self.assertEqual(self.activities(first)[0].expiry_date, utc("2031-01-14 10:00"))
        self.assertEqual(self.job_at("2031-01-14 10:01"), 0)
        self.assertEqual(set(self.activities(first).mapped("state")), {"expired"})

    def test_expiry_within_the_hours(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=2)
        self.begin(campaign, "2031-01-14 15:00")
        self.assertEqual(self.job_at("2031-01-14 17:01"), 0)
        self.assertEqual(set(self.activities(first).mapped("state")), {"expired"})

    def test_expiry_does_not_run_while_closed(self):
        """What is due just before the hours end has the rest of its time after them."""
        for job_at, state in (
            ("2031-01-15 09:57", "done"),
            ("2031-01-15 09:59", "expired"),
        ):
            campaign = self.with_hours()
            first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=2)
            self.begin(campaign, "2031-01-14 17:58")
            self.assertEqual(self.job_at("2031-01-14 18:00"), 0)
            self.job_at(job_at)
            self.assertEqual(set(self.activities(first).mapped("state")), {state})

    def test_expiry_over_a_weekend(self):
        """Friday 17:00 and three hours; a day more is not a day of open hours."""
        campaign = self.with_hours(pan_send_working_days=True)
        hours = self.add_mailing(campaign, "Hours", expiry=True, expiry_interval=3)
        day = self.add_mailing(
            campaign, "Day", expiry=True, expiry_interval=1, expiry_interval_type="days"
        )
        self.begin(campaign, "2031-01-17 17:00")
        self.assertEqual(self.activities(hours)[0].expiry_date, utc("2031-01-20 10:00"))
        self.assertEqual(self.activities(day)[0].expiry_date, utc("2031-01-20 18:00"))

    def test_clicked_again_while_it_waits(self):
        """The second click finds a mail that waits for the morning, not an expired one."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        thanks = self.add_mailing(
            campaign, "Thanks", first, "mail_click", expiry=True, expiry_interval=1
        )
        self.begin(campaign, "2031-01-14 17:00")
        self.assertEqual(self.job_at("2031-01-14 17:00"), 3)
        self.start_time = utc("2031-01-14 17:30")
        contact = self.contacts[0]
        self.click(first, contact)
        campaign.pan_send_hours = True
        activity = self.activities(thanks, contact)
        activity.scheduled_date = utc("2031-01-14 20:00")
        activity.expiry_date = utc("2031-01-14 21:00")
        with self.at("2031-01-14 22:00"):
            activity.parent_id._pan_on_event("click")
        self.assertEqual(activity.state, "scheduled")
        self.assertEqual(self.job_at("2031-01-15 08:00"), 1)

    def test_not_opened_counts_from_sending(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First")
        remind = self.add_mailing(
            campaign,
            "Remind",
            first,
            "mail_not_open",
            trigger_interval=3,
            trigger_interval_type="days",
        )
        self.begin(campaign)
        self.assertEqual(self.job_at(OPENS), 3)
        self.assertEqual(
            set(self.activities(remind).mapped("scheduled_date")),
            {utc("2031-01-17 08:00")},
        )
        self.activities(remind).scheduled_date = utc("2031-01-16 22:00")
        self.assertEqual(self.job_at("2031-01-16 22:00"), 0)
        with self.at("2031-01-16 23:00"):  # opened while the reminder waits
            self.trace(first, self.contacts[0]).set_opened()
        self.assertEqual(self.job_at("2031-01-17 08:00"), 2)
        self.assertEqual(
            self.activities(remind).mapped("state"), ["rejected", "done", "done"]
        )

    def test_opted_out_while_it_waits(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First")
        self.begin(campaign)
        self.assertEqual(self.job_at(NIGHT), 0)
        blocked, unsubscribed, stays = self.contacts
        self.env["mail.blacklist"]._add(blocked.email)
        self.activities(first, unsubscribed).record_id._pan_opt_out()
        self.assertEqual(self.job_at(OPENS), 1)
        self.assertEqual(self.sent_to(), [stays.email_formatted])

    # ------------------------------------------------------------
    # A person asks for it
    # ------------------------------------------------------------

    def test_by_hand(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First")
        self.begin(campaign)
        run, failed, waits = self.activities(first)
        failed.state = "error"
        with self.at(NIGHT):
            run.with_user(self.user_marketing).run()
            failed.with_user(self.user_marketing).action_pan_retry()
            self.job()
            self.assertEqual(len(self._mails), 2)
            self.job()
            self.assertEqual(len(self._mails), 2)
        self.assertEqual((run + failed).mapped("state"), ["done", "done"])
        self.assertEqual(waits.state, "scheduled")
        self.assertEqual(self.job_at(OPENS), 1)

    def test_in_a_test(self):
        campaign = self.with_hours()
        self.add_mailing(campaign, "First")
        with self.at(NIGHT):
            self.env["automation.configuration.test"].with_user(
                self.user_marketing
            ).create(
                {
                    "configuration_id": campaign.id,
                    "resource_ref": f"res.partner,{self.contacts[0].id}",
                }
            ).test_record()
            step = self.env["automation.record.step"].search(
                [("configuration_id", "=", campaign.id), ("is_test", "=", True)]
            )
            self.assertEqual(
                step.record_id.pan_flow[0]["date"], str(step.scheduled_date)
            )
            step.with_user(self.user_marketing).run()
            self.assertEqual(step.state, "done", step.pan_reason)
            self.assertEqual(self.sent_to(), [self.user_marketing.email_formatted])

    # ------------------------------------------------------------
    # Changing them, and what the screens say
    # ------------------------------------------------------------

    def test_change_while_it_runs(self):
        campaign = self.with_hours()
        self.add_mailing(campaign, "First")
        self.begin(campaign)
        self.assertEqual(self.job_at("2031-01-14 06:00"), 0)
        with self.at("2031-01-14 06:30"):
            campaign.pan_send_from = 6
            self.assertIn(utc("2031-01-14 06:30"), self.wakes())
            self.job()
            self.assertEqual(len(self._mails), 3)

    def test_later_hours_wake_the_job_later(self):
        campaign = self.with_hours()
        self.add_mailing(campaign, "First")
        self.begin(campaign)
        self.assertEqual(self.job_at("2031-01-14 06:00"), 0)
        campaign.pan_send_from = 10
        self.assertEqual(self.job_at(OPENS), 0)
        self.assertIn(utc("2031-01-14 10:00"), self.wakes())
        self.assertEqual(self.job_at("2031-01-14 10:00"), 3)

    def shown(self, step):
        flow = self.activities(step)[0].record_id.with_user(self.user_marketing)
        flow.invalidate_recordset(["pan_flow"])
        return next(row for row in flow.pan_flow if row["name"] == step.name)["date"]

    def test_participant_shows_when_it_is_expected(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First")
        call = self.add_activity(campaign, "Call", trigger_interval=1)
        self.begin(campaign)
        with self.at(NIGHT):
            self.assertEqual(self.shown(first), str(utc(OPENS)))
            self.assertEqual(self.shown(call), str(utc("2031-01-14 04:00")))
        with self.at("2031-01-14 20:00"):  # the job was off all day
            self.assertEqual(self.shown(first), str(utc("2031-01-15 08:00")))
        with self.at("2031-01-14 09:00"):
            self.assertEqual(self.shown(first), str(utc(NIGHT)))

    def ask(self, campaign, method="action_pan_start"):
        action = getattr(campaign, method)()
        return self.env["pan.campaign.start"].browse(action["res_id"])

    def test_start_says_what_waits(self):
        campaign = self.with_hours()
        first = self.add_mailing(campaign, "First")
        self.add_tag(campaign, "After", first)
        self.add_activity(campaign, "Call")
        with self.at(NIGHT):
            start = self.ask(campaign)
            self.assertEqual(start.now, "Call: 3")
            self.assertEqual(start.later, "First: 3\nAfter: 3")
            self.assertEqual(start.sending_starts, utc(OPENS))
        with self.at(OPENS):
            start = self.ask(campaign)
            self.assertEqual(start.now, "First: 3\nAfter: 3\nCall: 3")
            self.assertFalse(start.later)
            self.assertFalse(start.sending_starts)

    def test_update_says_what_waits(self):
        campaign = self.with_hours()
        self.add_activity(campaign, "Call")
        self.begin(campaign)
        self.job_at(NIGHT)
        self.add_mailing(campaign, "Added")
        with self.at(NIGHT):
            update = self.ask(campaign, "action_pan_update")
            self.assertEqual(update.now_updated, "Nothing")
            self.assertEqual(update.later_updated, "Added: 3")
            self.assertEqual(update.sending_starts, utc(OPENS))
            update.action_start()
            self.job()
            self.assertEqual(self._mails, [])
        self.assertEqual(self.job_at(OPENS), 3)

    # ------------------------------------------------------------
    # The clock
    # ------------------------------------------------------------

    def assert_moment(self, campaign, date, moment):
        with self.subTest(date=date):
            self.assertEqual(campaign._pan_send_moment(utc(date)), utc(moment))

    def test_working_days(self):
        campaign = self.with_hours(pan_send_working_days=True)
        for date, moment in (
            ("2031-01-17 17:59", "2031-01-17 17:59"),
            ("2031-01-17 18:00", "2031-01-20 08:00"),
            ("2031-01-18 12:00", "2031-01-20 08:00"),
            ("2031-01-19 23:59", "2031-01-20 08:00"),
        ):
            self.assert_moment(campaign, date, moment)
        campaign.pan_send_working_days = False
        self.assert_moment(campaign, "2031-01-18 12:00", "2031-01-18 12:00")

    def test_until_midnight(self):
        campaign = self.with_hours(pan_send_from=9.5, pan_send_to=24)
        self.assert_moment(campaign, "2031-01-14 23:59", "2031-01-14 23:59")
        self.assert_moment(campaign, "2031-01-15 00:00", "2031-01-15 09:30")

    def test_the_clock_changes(self):
        """Summer time begins on 30 March 2031 at 2:00 and ends on 26 October at 3:00."""
        campaign = self.with_hours()
        self.assert_moment(campaign, "2031-03-29 20:00", "2031-03-30 08:00")
        self.assert_moment(campaign, "2031-10-25 20:00", "2031-10-26 08:00")
        self.assertEqual(utc("2031-03-30 08:00"), datetime(2031, 3, 30, 6, 0))
        self.assertEqual(utc("2031-10-26 08:00"), datetime(2031, 10, 26, 7, 0))
        # Hours that do not exist that day: the next day.
        campaign.write({"pan_send_from": 2, "pan_send_to": 3})
        self.assert_moment(campaign, "2031-03-29 20:00", "2031-03-31 02:00")

    def test_hours_that_make_no_sense(self):
        campaign = self.with_hours()
        for start, end in ((18, 8), (9, 9), (-1, 8), (8, 24.5)):
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                campaign.write({"pan_send_from": start, "pan_send_to": end})
        campaign.write({"pan_send_from": 0, "pan_send_to": 24})

    def test_copy_and_export(self):
        campaign = self.with_hours(
            pan_send_from=9, pan_send_to=17.5, pan_send_working_days=True
        )
        fields_ = campaign._pan_hours_fields()
        data = campaign.sudo()._export_configuration()
        vals = campaign._create_document_from_data_vals({"name": "In", **data})
        for name in fields_:
            self.assertEqual(campaign.copy()[name], campaign[name])
            self.assertEqual(vals[name], campaign[name])
        without = {k: v for k, v in data.items() if k not in fields_}
        self.assertNotIn(
            "pan_send_from", campaign._create_document_from_data_vals(without)
        )

    def test_a_date_on_the_record(self):
        """A birthday on Saturday: the mail comes on Monday."""
        field = self.env["ir.model.fields"].create(
            {
                "name": "x_birthday",
                "field_description": "Birthday",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "ttype": "date",
            }
        )
        campaign = self.with_hours(pan_send_working_days=True)
        self.add_mailing(
            campaign,
            "Birthday",
            trigger_date_kind="date",
            trigger_date_field_id=field.id,
        )
        self.contacts.x_birthday = fields.Date.to_date("2031-01-18")
        self.begin(campaign, "2031-01-14 12:00")
        self.assertEqual(self.job_at("2031-01-18 12:00"), 0)
        self.assertEqual(self.job_at("2031-01-20 08:00"), 3)
