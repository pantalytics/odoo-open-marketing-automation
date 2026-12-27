# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

import psycopg2
from freezegun import freeze_time

from odoo import SUPERUSER_ID, api, fields
from odoo.addons.base.models.ir_mail_server import IrMail_Server
from odoo.addons.pan_marketing_automation.models import (
    automation_record_step_engine as engine,
)
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from .common import CampaignTools

SENDER_LOG = "odoo.addons.pan_marketing_automation.models.automation_record_step_mail"


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestTransactions(CampaignTools, TransactionCase):
    """What two runs, a stopped server and a stopped campaign do to each other. With
    cursors that really commit, and a mail server that only counts."""

    def setUp(self):
        super().setUp()
        self.sent = []
        self.on_send = {}  # number of the mail: what happens while it goes out
        self.startPatch(patch("odoo.modules.module.current_test", False))
        self.startPatch(patch.object(engine, "BATCH", 5))
        self.startPatch(
            patch.object(IrMail_Server, "_connect__", autospec=True, return_value=None)
        )
        self.startPatch(patch.object(IrMail_Server, "send_email", self.fake_send()))
        cr = self.registry.cursor()
        self.addCleanup(cr.close)
        self.real_env = self.env
        self.env = api.Environment(cr, SUPERUSER_ID, {})
        self.addCleanup(self.remove_all)
        self.user_marketing = self.env.ref("base.user_admin")
        self.tag = self.make_tag()
        self.contacts = self.make_contacts(12)
        self.campaign = self.make_campaign(name="Transactions")

    def startPatch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_send(self):
        test = self

        def send_email(_server, message, *args, **kwargs):
            test.sent.append(message["To"])
            action = test.on_send.pop(len(test.sent), None)
            if action:
                action()
            return message["Message-Id"]

        return send_email

    def remove_all(self):
        """The cursors committed, so clean up by hand; the ORM keeps who took part."""
        cr = self.registry.cursor()
        with cr:
            cr.execute(
                "SELECT id FROM automation_configuration WHERE name = 'Transactions'",
            )
            ids = tuple(row[0] for row in cr.fetchall())
            if not ids:
                return
            env = api.Environment(cr, SUPERUSER_ID, {"active_test": False})
            campaign = env["automation.configuration"].browse(ids)
            mailings = campaign.automation_step_ids.pan_mailing_id
            contacts = env["res.partner"].search([("category_id", "=", self.tag.id)])
            env["mail.mail"].search([("mailing_id", "in", mailings.ids)]).unlink()
            env["mailing.trace"].search(
                [("mass_mailing_id", "in", mailings.ids)]
            ).unlink()
            env["automation.record.step"].search(
                [("configuration_id", "in", ids)]
            ).unlink()
            cr.execute(
                "DELETE FROM automation_record WHERE configuration_id IN %s", (ids,)
            )
            env.invalidate_all()
            campaign.unlink()
            contacts.unlink()
            env["res.partner.category"].browse(self.tag.id).unlink()

    @contextmanager
    def other(self):
        """Another connection to the database: another worker, or a user."""
        with self.registry.cursor() as cr:
            yield api.Environment(cr, SUPERUSER_ID, {})

    def begin(self):
        self.campaign.start_automation()
        self.env.cr.commit()
        self.campaign.run_automation()
        self.env.cr.commit()

    def job(self):
        with self.other() as env:
            env["automation.record.step"]._cron_automation_steps()

    def states(self, step):
        self.env.cr.rollback()
        self.env.invalidate_all()
        found = self.activities(step)
        return {
            s: len(found.filtered(lambda a, s=s: a.state == s))
            for s in found.mapped("state")
        }

    def test_two_runs_at_the_same_time(self):
        step = self.add_mailing(self.campaign, "First")
        self.begin()
        self.on_send[2] = self.job  # a second run starts while the first one sends
        self.job()
        self.assertEqual(len(self.sent), 12)
        self.assertEqual(len(set(self.sent)), 12)
        self.assertEqual(self.states(step), {"done": 12})

    def test_a_row_that_somebody_holds(self):
        step = self.add_mailing(self.campaign, "First")
        self.begin()
        held = self.activities(step)[0]
        with self.other() as env:
            env.cr.execute(
                "SELECT id FROM automation_record_step WHERE id = %s FOR UPDATE",
                (held.id,),
            )
            self.job()
            self.assertEqual(len(self.sent), 11)
        self.job()
        self.assertEqual(len(set(self.sent)), 12)
        self.assertEqual(self.states(step), {"done": 12})

    def test_server_stops_half_way(self):
        step = self.add_mailing(self.campaign, "First")
        after = self.add_activity(self.campaign, "After", step)
        self.begin()

        def pull_the_plug():
            with self.other() as env:
                env.cr.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                    " WHERE pid = %s",
                    (self.running_pid,),
                )

        self.on_send[3] = pull_the_plug
        cr = self.registry.cursor()
        self.running_pid = cr.connection.get_backend_pid()
        env = api.Environment(cr, SUPERUSER_ID, {})
        loggers = ("odoo.sql_db", "odoo.addons.mail.models.mail_mail", SENDER_LOG)
        with mute_logger(*loggers), self.assertRaises(psycopg2.Error):
            env["automation.record.step"]._cron_automation_steps()
        with mute_logger("odoo.sql_db"):
            cr.close()
        self.assertEqual(self.states(step), {"running": 5, "scheduled": 7})

        with mute_logger(engine.__name__):
            self.job()
        self.assertEqual(len(self.sent), 12)
        self.assertEqual(len(set(self.sent)), 12, "Nobody had it twice")
        self.assertEqual(self.states(step), {"done": 11, "error": 1})
        self.assertEqual(self.states(after), {"done": 11})
        in_flight = self.activities(step).filtered(lambda s: s.state == "error")
        self.assertIn("Interrupted", in_flight.pan_reason)
        self.job()
        self.assertEqual(len(self.sent), 12, "Not again by itself")

        in_flight.retry()
        self.env.cr.commit()
        self.job()
        self.job()
        self.assertEqual(len(self.sent), 13)
        self.assertEqual(self.states(step), {"done": 12})
        self.assertEqual(self.states(after), {"done": 12})

    def test_stopped_while_it_sends(self):
        step = self.add_mailing(self.campaign, "First")
        self.begin()

        def stop():
            with self.other() as env:
                env["automation.configuration"].browse(
                    self.campaign.id
                ).done_automation()

        self.on_send[2] = stop
        self.job()
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.states(step), {"done": 2, "scheduled": 10})
        self.assertEqual(step.pan_sent_count, 2)
        self.campaign.start_automation()
        self.env.cr.commit()
        self.job()
        self.assertEqual(len(self.sent), 12)
        self.assertEqual(len(set(self.sent)), 12)

    def test_server_action_that_saves(self):
        code = """
record.write({'comment': 'saved'})
if record.name == 'Contact 3':
    env.cr.commit()
"""
        step = self.add_action(self.campaign, "Saves", code)
        self.begin()
        with mute_logger("odoo.sql_db"):
            self.job()
        self.assertEqual(self.states(step), {"done": 11, "error": 1})
        failed = self.activities(step).filtered(lambda s: s.state == "error")
        self.assertIn("saves by itself", failed.pan_reason)
        self.assertEqual(self.contacts.filtered("comment"), self.contacts)

    def test_mail_server_that_is_gone(self):
        step = self.add_mailing(self.campaign, "First")
        self.begin()
        with (
            patch.object(
                IrMail_Server, "_connect__", side_effect=OSError("No route to host")
            ),
            mute_logger(SENDER_LOG),
        ):
            self.job()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.states(step), {"error": 12})
        failed = self.activities(step)
        self.assertIn("mail server", failed[0].pan_reason)
        self.assertIn("No route to host", failed[0].error_trace)
        self.assertEqual(step.pan_sent_count, 0)
        failed.retry()
        self.env.cr.commit()
        self.job()
        self.assertEqual(len(set(self.sent)), 12)
        self.assertEqual(len(self.sent), 12)

    def test_conflict_is_no_error_of_the_campaign(self):
        step = self.add_mailing(self.campaign, "First")
        self.begin()
        changed = []

        def change_elsewhere(model, *args):
            """Another transaction changes a row after this one took its snapshot."""
            claimed = claim(model, *args)
            if not changed:
                changed.append(1)
                with self.other() as env:
                    env.cr.execute(
                        "UPDATE automation_configuration SET pan_error = NULL WHERE id = %s",
                        (self.campaign.id,),
                    )
                model.env.cr.execute(
                    "UPDATE automation_configuration SET pan_error = 'x' WHERE id = %s",
                    (self.campaign.id,),
                )
            return claimed

        Step = self.registry["automation.record.step"]
        claim = Step._pan_claim
        with (
            patch.object(Step, "_pan_claim", change_elsewhere),
            mute_logger("odoo.sql_db"),
        ):
            self.job()
        self.env.invalidate_all()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.states(step), {"scheduled": 12})
        self.assertFalse(self.campaign.pan_error)
        self.job()
        self.assertEqual(len(self.sent), 12)

    def test_two_mails_confirmed_at_the_same_moment(self):
        """The second click waits for the first, and is tried again by Odoo: then the
        participant has confirmed."""
        first = self.add_mailing(self.campaign, "First")
        second = self.add_mailing(self.campaign, "Second", first)
        for parent in (first, second):
            self.add_tag(self.campaign, "Confirmed", parent, "mail_confirm")
        self.begin()
        self.job()
        self.job()
        self.env.cr.rollback()
        self.env.invalidate_all()
        ids = [self.activities(step)[0].id for step in (first, second)]
        with self.other() as env:
            step = env["automation.record.step"].browse(ids[1])
            step.record_id.read(["state"])  # its snapshot is from before the first
            with self.other() as env_1:
                env_1["automation.record.step"].browse(ids[0])._pan_confirm()
            with (
                mute_logger("odoo.sql_db"),
                self.assertRaises(psycopg2.errors.SerializationFailure),
            ):
                step._pan_confirm()
            env.cr.rollback()
            env.invalidate_all()
            step._pan_confirm()
        self.job()
        self.assertEqual(self.confirmed_tags(ids), ["done", "rejected"])

    def confirmed_tags(self, ids):
        self.env.cr.rollback()
        self.env.invalidate_all()
        sent = self.env["automation.record.step"].browse(ids)
        return [
            step.child_ids.filtered(lambda s: s.trigger_type == "mail_confirm").state
            for step in sent
        ]

    def test_taken_out_while_it_sends(self):
        step = self.add_mailing(self.campaign, "First")
        self.begin()
        last = self.activities(step)[4]

        def take_out():
            with self.other() as env:
                env["automation.record"].browse(last.record_id.id).action_pan_remove()

        self.on_send[2] = take_out
        self.job()
        self.assertEqual(len(self.sent), 11)
        self.campaign.done_automation()
        self.campaign.start_automation()
        self.env.cr.commit()
        self.job()
        self.assertEqual(len(self.sent), 11)
        self.assertEqual(self.states(step), {"done": 11, "cancel": 1})
        self.assertEqual(last.pan_reason, "Taken out by hand")

    def test_expires_while_the_campaign_is_stopped(self):
        step = self.add_mailing(self.campaign, "First", expiry=True, expiry_interval=1)
        self.begin()

        def stop():
            with self.other() as env:
                env["automation.configuration"].browse(
                    self.campaign.id
                ).done_automation()

        self.on_send[2] = stop
        self.job()
        self.assertEqual(self.states(step), {"done": 2, "scheduled": 10})
        self.campaign.start_automation()
        self.env.cr.commit()
        with freeze_time(fields.Datetime.now() + timedelta(hours=2)):
            self.job()
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.states(step), {"done": 2, "expired": 10})

    def test_stopped_while_it_runs_actions(self):
        step = self.add_action(self.campaign, "Action", "pass")
        self.begin()
        Step = self.registry["automation.record.step"]
        finish, finished = Step._pan_finish, []

        def finish_and_stop(steps, reason=False):
            finished.append(steps)
            if len(finished) == 2:
                with self.other() as env:
                    env["automation.configuration"].browse(
                        self.campaign.id
                    ).done_automation()
            return finish(steps, reason)

        with patch.object(Step, "_pan_finish", finish_and_stop):
            self.job()
        self.assertEqual(self.states(step), {"done": 2, "scheduled": 10})

    def test_sending_hours_end_while_it_sends(self):
        """The batch that is going goes on, the rest waits for the morning."""
        self.campaign.write({"pan_send_hours": True})
        self.campaign.pan_user_id.company_id.partner_id.tz = "UTC"
        step = self.add_mailing(self.campaign, "First")
        self.begin()
        due = fields.Datetime.now() + timedelta(days=2)
        with freeze_time(due.replace(hour=17, minute=59)) as clock:
            self.on_send[3] = lambda: clock.move_to(due.replace(hour=18, minute=0))
            self.job()
            self.assertEqual(self.states(step), {"done": 5, "scheduled": 7})
            self.job()
            self.assertEqual(len(self.sent), 5)
            clock.move_to((due + timedelta(days=1)).replace(hour=8, minute=0))
            self.on_send[7] = self.job  # a second run at the opening
            self.job()
            self.job()
        self.assertEqual(self.states(step), {"done": 12})
        self.assertEqual(len(self.sent), 12)
        self.assertEqual(len(set(self.sent)), 12, "Nobody had it twice")
