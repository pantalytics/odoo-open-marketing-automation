# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

import psycopg2

from odoo import SUPERUSER_ID, api
from odoo.addons.pan_marketing_automation.models import (
    automation_record_step_engine as engine,
)
from odoo.addons.pan_marketing_automation.tests.test_transactions import (
    TestTransactions as CommittingCase,
)
from odoo.addons.pan_marketing_automation_sms.models import (
    automation_record_step as sending,
)
from odoo.addons.sms.tools.sms_api import SmsApi
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from .common import SmsTools

LOG = sending.__name__


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestSmsTransactions(SmsTools, TransactionCase):
    """What two runs, a stopped server and a stopped campaign do to each other, with
    cursors that really commit. The provider only counts."""

    other = CommittingCase.other
    begin = CommittingCase.begin
    job = CommittingCase.job
    states = CommittingCase.states
    startPatch = CommittingCase.startPatch

    def setUp(self):
        super().setUp()
        self.texts = []
        self.requests = 0
        self.before, self.during = {}, {}  # number of the request: what happens
        self.startPatch(patch("odoo.modules.module.current_test", False))
        self.startPatch(patch.object(engine, "BATCH", 6))
        self.startPatch(patch.object(sending, "REQUEST", 2))
        self.startPatch(patch.object(SmsApi, "_contact_iap", self.contact()))
        cr = self.registry.cursor()
        self.addCleanup(cr.close)
        self.env = api.Environment(cr, SUPERUSER_ID, {})
        self.accounts = self.env["iap.account"].search([]).ids
        self.addCleanup(self.remove_all)
        self.user_marketing = self.env.ref("base.user_admin")
        self.tag = self.make_tag()
        self.contacts = self.make_contacts(12)
        for i, contact in enumerate(self.contacts):
            contact.phone = self.number(i)
        self.campaign = self.make_campaign(name="Transactions")

    def contact(self):
        test = self

        def _contact_iap(_api, endpoint, params, timeout=15):
            test.requests += 1
            action = test.before.pop(test.requests, None)
            if action:
                action()
            answer = test.answer(params)
            action = test.during.pop(test.requests, None)
            if action:
                action()
            return answer

        return _contact_iap

    def remove_all(self):
        cr = self.registry.cursor()
        with cr:
            env = api.Environment(cr, SUPERUSER_ID, {"active_test": False})
            cr.execute(
                "DELETE FROM sms_sms WHERE mailing_id IN (SELECT id FROM mailing_mailing"
                " WHERE pan_configuration_id = %s)",
                (self.campaign.id,),
            )
            env["iap.account"].search([("id", "not in", self.accounts)]).unlink()
        CommittingCase.remove_all(self)

    def assertOnce(self, count):
        self.assertEqual(len(self.texts), count)
        self.assertEqual(len(set(self.numbers())), count, "Nobody had it twice")

    def test_two_runs_at_the_same_time(self):
        step = self.add_sms(self.campaign, "First")
        self.begin()
        self.before[2] = self.job
        self.job()
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 12})

    def test_queue_during_a_batch(self):
        step = self.add_sms(self.campaign, "First")
        self.begin()

        def queue():
            with self.other() as env:
                env["sms.sms"]._process_queue()

        self.before[1] = queue
        self.job()
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 12})

    def test_stopped_while_it_sends(self):
        step = self.add_sms(self.campaign, "First")
        self.begin()

        def stop():
            with self.other() as env:
                env["automation.configuration"].browse(
                    self.campaign.id
                ).done_automation()

        self.before[2] = stop
        self.job()
        self.assertOnce(4)  # the request that was out, and the one before
        self.assertEqual(self.states(step), {"done": 4, "scheduled": 8})
        self.assertEqual(step.pan_sent_count, 4)
        with self.other() as env:
            env["sms.sms"]._process_queue()
        self.assertOnce(4)
        self.campaign.start_automation()
        self.env.cr.commit()
        self.job()
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 12})

    def cut(self, step, moment):
        """Run the job and lose its connection during the second request."""

        def pull_the_plug():
            with self.other() as env:
                env.cr.execute("SELECT pg_terminate_backend(%s)", (pid,))

        moment[2] = pull_the_plug
        cr = self.registry.cursor()
        pid = cr.connection.get_backend_pid()
        env = api.Environment(cr, SUPERUSER_ID, {})
        with mute_logger("odoo.sql_db", LOG), self.assertRaises(psycopg2.Error):
            env["automation.record.step"]._cron_automation_steps()
        with mute_logger("odoo.sql_db"):
            cr.close()
        self.assertEqual(self.states(step), {"running": 6, "scheduled": 6})

    def test_server_stops_half_way(self):
        step = self.add_sms(self.campaign, "First")
        after = self.add_activity(self.campaign, "After", step)
        self.begin()
        self.cut(step, self.during)
        with mute_logger(engine.__name__):
            self.job()
        self.job()
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 10, "error": 2})
        self.assertEqual(self.states(after), {"done": 10})
        in_flight = self.activities(step).filtered(lambda s: s.state == "error")
        self.assertIn("Interrupted", in_flight[0].pan_reason)

        # The provider had them: its report closes one, a person retries the other.
        reported, other = in_flight
        with self.other() as env:
            tracker = env["mailing.trace"].browse(reported.pan_trace_ids.id)
            tracker.sms_tracker_ids._action_update_from_sms_state("sent")
        self.assertEqual(self.states(step), {"done": 11, "error": 1})
        other.retry()
        self.env.cr.commit()
        self.job()
        self.job()
        self.assertEqual(len(self.texts), 13)
        self.assertEqual(self.states(step), {"done": 12})
        self.assertEqual(self.states(after), {"done": 12})

    def test_report_while_the_batch_is_busy(self):
        """A text of the first request is refused while the second one is out."""
        step = self.add_sms(self.campaign, "First")
        bounced = self.add_activity(self.campaign, "Bounced", step, "sms_bounce")
        silent = self.add_activity(self.campaign, "Silent", step, "sms_not_clicked")
        self.begin()

        def refuse():
            with self.other() as env:
                trace = env["mailing.trace"].search(
                    [
                        ("mass_mailing_id", "=", step.pan_mailing_id.id),
                        ("sms_number", "=", self.texts[0][0]),
                    ]
                )
                self.assertEqual(trace.pan_record_step_id.state, "running")
                trace.sms_tracker_ids._action_update_from_provider_error("rejected")

        self.before[2] = refuse
        self.job()
        self.job()
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 12})
        self.assertEqual(step.pan_bounced_count, 1)
        self.assertEqual(self.states(bounced), {"scheduled": 11, "done": 1})
        self.assertEqual(self.states(silent), {"done": 11, "rejected": 1})

    def test_report_that_misses_the_end_of_the_batch(self):
        """It saw the activity running, and would say nothing: it has to start again,
        as Odoo does with a request that meets a conflict."""
        step = self.add_sms(self.campaign, "First")
        self.begin()
        with self.other() as env:

            def look():
                trace = env["mailing.trace"].search(
                    [
                        ("mass_mailing_id", "=", step.pan_mailing_id.id),
                        ("sms_number", "=", self.texts[0][0]),
                    ]
                )
                self.assertEqual(trace.pan_record_step_id.state, "running")
                self.tracker = trace.sms_tracker_ids

            self.before[2] = look
            self.job()
            with (
                mute_logger("odoo.sql_db"),
                self.assertRaises(psycopg2.errors.SerializationFailure),
            ):
                self.tracker._action_update_from_provider_error("rejected")
                env.flush_all()
            env.cr.rollback()
            env.invalidate_all()
            self.tracker._action_update_from_provider_error("rejected")
        self.assertEqual(self.states(step), {"done": 12})
        self.assertEqual(step.pan_bounced_count, 1)

    def conflict(self, query, params):
        """The job, with a change in another transaction just before the second request."""
        Tracker = self.registry["sms.tracker"]
        lock = Tracker._lock_tracking_records
        calls = []

        def change_first(trackers):
            calls.append(1)
            if len(calls) == 3:  # a request locks twice: we do, then Odoo
                trackers.env.cr.execute("SELECT 1")  # takes the snapshot
                with self.other() as env:
                    env.cr.execute(query, params(trackers))
            return lock(trackers)

        with (
            patch.object(Tracker, "_lock_tracking_records", change_first),
            mute_logger("odoo.sql_db"),
        ):
            self.job()

    def test_text_changed_during_a_batch(self):
        step = self.add_sms(self.campaign, "First")
        self.begin()
        self.conflict(
            "UPDATE mailing_mailing SET preview = 'x' WHERE id = %s",
            lambda trackers: (step.pan_mailing_id.id,),
        )
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 12})

    def test_conflict_before_the_request(self):
        """Nothing went, so it is no error: it goes again."""
        step = self.add_sms(self.campaign, "First")
        self.begin()
        self.conflict(
            "UPDATE mailing_trace SET sms_code = 'x' WHERE id = %s",
            lambda trackers: (trackers.mailing_trace_id[0].id,),
        )
        self.assertOnce(10)
        self.assertEqual(self.states(step), {"done": 10, "scheduled": 2})
        self.activities(step).filtered(
            lambda s: s.state == "scheduled"
        ).scheduled_date = "2020-01-01"
        self.env.cr.commit()
        self.job()
        self.assertOnce(12)
        self.assertEqual(self.states(step), {"done": 12})
