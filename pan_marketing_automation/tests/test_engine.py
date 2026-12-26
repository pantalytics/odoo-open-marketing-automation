# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest.mock import patch

from odoo import fields
from odoo.addons.base.models.ir_mail_server import MailDeliveryException
from odoo.addons.pan_marketing_automation.models import (
    automation_record_step_engine as engine,
)
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import CampaignCommon

ENGINE_LOG = (
    "odoo.addons.pan_marketing_automation.models.automation_configuration_intake"
)


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestEngine(CampaignCommon):
    def test_three_step_campaign(self):
        campaign = self.make_campaign()
        welcome = self.add_mailing(campaign, "Welcome")
        reminder = self.add_mailing(
            campaign,
            "Reminder",
            welcome,
            "mail_not_open",
            trigger_interval=3,
            trigger_interval_type="days",
        )
        call = self.add_activity(campaign, "Call", welcome, "mail_click")
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)
        clicker = self.contacts[0]
        self.click(welcome, clicker, days=1)
        self.work(days=1)
        self.assertEqual(self._mails, [])
        self.assertEqual(clicker.activity_ids.summary, "Call")
        self.assertEqual(clicker.activity_ids.user_id, self.user_marketing)
        self.assertFalse(self.contacts[1:].activity_ids)
        self.work(days=3, hours=1)
        self.assertEqual(
            self.sent_to(),
            sorted(c.email_formatted for c in self.contacts[1:]),
        )
        self.assertEqual(self.activities(reminder, clicker).state, "rejected")
        self.assertEqual(
            self.activities(reminder, clicker).pan_reason, "The mail was opened"
        )
        self.assertEqual(self.activities(call, self.contacts[1]).state, "scheduled")
        self.work(days=9)
        self.assertEqual(self._mails, [], "Nobody gets a mail twice")

    def test_one_composer_for_a_batch(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "Welcome")
        self.make_contacts(20, start=10)
        Composer = self.env.registry["mail.compose.message"]
        with patch.object(
            Composer,
            "_action_send_mail",
            autospec=True,
            side_effect=Composer._action_send_mail,
        ) as send:
            self.go(campaign)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(len(self._mails), 23)

    def test_batches(self):
        campaign = self.make_campaign()
        welcome = self.add_mailing(campaign, "Welcome")
        with (
            patch.object(engine, "BATCH", 2),
            patch.object(
                self.env.registry["automation.record.step"],
                "_pan_commit",
                autospec=True,
                return_value=0,  # the time is up after each batch
            ),
        ):
            with self.after(), self.outbox():
                campaign.start_automation()
                self.intake()
                for sent in (2, 3, 3):
                    self.job()
                    self.assertEqual(len(self._mails), sent)
        self.assertEqual(set(self.activities(welcome).mapped("state")), {"done"})

    def test_small_campaign_first(self):
        big, small = self.make_campaign(name="Big"), self.make_campaign(name="Small")
        self.add_mailing(big, "Big")
        self.add_mailing(small, "Small")
        self.make_contacts(4, start=10)
        small.editable_domain = f"[('id', '=', {self.contacts[0].id})]"
        order = []
        Step = self.env.registry["automation.record.step"]
        run_batch = Step._pan_run_batch

        def spy(model, config_step):
            order.append(config_step.name)
            return run_batch(model, config_step)

        with (
            patch.object(engine, "BATCH", 3),
            patch.object(Step, "_pan_run_batch", spy),
        ):
            with self.after(), self.outbox():
                big.start_automation()
                small.start_automation()
                self.intake()
                self.job()
        self.assertEqual(order[:2], ["Small", "Big"])
        self.assertEqual(order.count("Big"), 3)
        self.assertEqual(len(self._mails), 8)

    def test_stop_and_start_again(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(
            campaign, "Second", first, trigger_interval=1, trigger_interval_type="hours"
        )
        self.go(campaign)
        campaign.done_automation()
        self.work(hours=2)
        self.assertEqual(self._mails, [])
        self.click(first, self.contacts[0], hours=2)
        with self.after(days=7):
            campaign.invalidate_recordset(["pan_overdue_count"])
            self.assertEqual(campaign.pan_overdue_count, 3)
        self.go(campaign, days=7)
        self.assertEqual(len(self._mails), 3)
        self.assertTrue(all("Second" in mail["subject"] for mail in self._mails))
        self.assertEqual(set(self.activities(second).mapped("state")), {"done"})

    def test_archive_stops(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        campaign.action_archive()
        self.work(hours=2)
        self.assertEqual(self._mails, [])

    def test_job_was_off(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        late = self.add_mailing(campaign, "Late", first, trigger_interval=1)
        old = self.add_mailing(
            campaign, "Old", first, trigger_interval=1, expiry=True, expiry_interval=5
        )
        self.go(campaign)
        self.work(days=3)
        self.assertEqual(len(self._mails), 3)
        self.assertEqual(set(self.activities(late).mapped("state")), {"done"})
        self.assertEqual(set(self.activities(old).mapped("state")), {"expired"})
        self.work(days=4)
        self.assertEqual(self._mails, [])

    def test_failing_server_action(self):
        campaign = self.make_campaign()
        code = f"""
record.write({{'comment': 'touched'}})
if record.id == {self.contacts[1].id}:
    raise UserError('No such thing')
"""
        action = self.add_action(campaign, "Tag", code)
        after = self.add_mailing(campaign, "After", action)
        with mute_logger("odoo.addons.base.models.ir_actions"):
            self.go(campaign)
        failed = self.activities(action, self.contacts[1])
        self.assertEqual(failed.state, "error")
        self.assertEqual(failed.pan_reason, "No such thing")
        self.assertFalse(self.contacts[1].comment)
        self.assertIn("touched", self.contacts[0].comment)
        self.assertEqual(len(self._mails), 2)
        self.assertFalse(self.activities(after, self.contacts[1]))

    def test_mail_that_cannot_be_made(self):
        campaign = self.make_campaign()
        body = """<p>Sum: <t t-out="1 / (object.color - 1)"/></p>"""
        step = self.add_mailing(
            campaign, "Maths", mailing={"body_html": body, "body_arch": body}
        )
        self.make_contacts(5, start=10)
        with self.after(), self.outbox():
            campaign.start_automation()
            self.contacts[1].color = 1
            self.intake()
            with mute_logger("odoo.addons.mail.models.mail_render_mixin"):
                self.job()
        self.assertEqual(len(self._mails), 7)
        failed = self.activities(step, self.contacts[1])
        self.assertEqual(failed.state, "error")
        self.assertTrue(failed.pan_reason)
        self.contacts[1].color = 0
        with self.after(hours=1), self.outbox():
            failed.with_user(self.user_marketing).retry()
            self.job()
        self.assertEqual(self.sent_to(), [self.contacts[1].email_formatted])

    def test_mail_server_down_and_retry(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        after = self.add_activity(campaign, "After", first)
        with (
            self.after(),
            self.outbox(),
            self.mock_send_email_delivery_exception(
                [self.contacts[1].email_formatted], "Out of order"
            ),
            mute_logger("odoo.addons.mail.models.mail_mail"),
        ):
            campaign.start_automation()
            self.intake()
            self.job()
        failed = self.activities(first, self.contacts[1])
        self.assertEqual(failed.state, "error")
        self.assertIn("Out of order", failed.pan_reason)
        self.assertFalse(self.activities(after, self.contacts[1]))
        first.invalidate_recordset()
        self.assertEqual((first.pan_sent_count, first.pan_failed_count), (2, 1))
        self.work(hours=1)
        self.assertEqual(self._mails, [], "Not again by itself")
        with self.after(hours=2), self.outbox():
            failed.with_user(self.user_marketing).retry()
            self.job()
        self.assertEqual(self.sent_to(), [self.contacts[1].email_formatted])
        self.assertEqual(self.activities(after, self.contacts[1]).state, "done")
        self.assertEqual(len(failed.pan_trace_ids), 1)

    def test_broken_filter_stops_only_its_campaign(self):
        broken, good = (
            self.make_campaign(name="Broken"),
            self.make_campaign(name="Good"),
        )
        self.add_mailing(broken, "Broken")
        self.add_mailing(good, "Good")
        with self.after(), self.outbox():
            broken.start_automation()
            good.start_automation()
            self.intake()
            broken.sudo().editable_domain = "[('x_gone', '=', 1)]"
            with mute_logger(ENGINE_LOG):
                self.intake()
                self.job()
        self.assertEqual(len(self._mails), 3)
        self.assertTrue(broken.pan_error)
        self.assertFalse(good.pan_error)
        broken.editable_domain = f"[('category_id', 'in', [{self.tag.id}])]"
        self.work(hours=1)
        self.assertEqual(len(self._mails), 3)
        self.assertFalse(broken.pan_error)

    def test_run_by_hand_leaves_it_to_the_job(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", trigger_interval=5)
        self.go(campaign)
        activity = self.activities(first, self.contacts[0]).with_user(
            self.user_marketing
        )
        with self.after(hours=1), self.outbox():
            activity.run()
            activity.run()
            self.assertEqual(self._mails, [])
            self.job()
        self.assertEqual(self.sent_to(), [self.contacts[0].email_formatted])
        campaign.done_automation()
        with self.assertRaises(UserError):
            self.activities(first, self.contacts[1]).with_user(
                self.user_marketing
            ).run()

    def test_cut_off_run(self):
        """What a stopped server leaves, settled by the next run."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        action = self.add_action(
            campaign, "Action", "record.write({'comment': 'done'})"
        )
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            steps = self.activities(first)
            steps._pan_prepare(first, campaign._pan_env())
            mails = self.env["mail.mail"].search(
                [("pan_record_step_id", "in", steps.ids)]
            )
            by_step = {mail.pan_record_step_id: mail for mail in mails}
            sent, in_flight, waiting = steps
            by_step[sent].mailing_trace_ids.set_sent()
            by_step[sent].unlink()
            by_step[in_flight].state = "exception"
            started, not_started, other = self.activities(action)
            other.cancel()
            (steps | started | not_started).write({"state": "running", "pan_run": 7})
            started.processed_on = fields.Datetime.now()
            self._mails.clear()
            with mute_logger(engine.__name__):
                self.job()
        self.assertEqual(sent.state, "done")
        self.assertEqual(in_flight.state, "error")
        self.assertIn("Interrupted", in_flight.pan_reason)
        self.assertEqual(started.state, "error")
        self.assertEqual(not_started.state, "done")
        self.assertEqual(waiting.state, "done")
        contact = self.contacts.browse(waiting.record_id.res_id)
        self.assertEqual(self.sent_to(), [contact.email_formatted])

    def test_queue_leaves_running_mails(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            steps = self.activities(first)
            steps._pan_prepare(first, campaign._pan_env())
            steps.write({"state": "running", "pan_run": 7})
            self.env["mail.mail"].process_email_queue()
        # Other apps' demo data can have mails of their own in the queue.
        ours = [
            m for m in self._mails if m["email_to"][0] in self.contacts.mapped("email")
        ]
        self.assertEqual(ours, [])

    def test_wakes_the_job_once_a_minute(self):
        campaign = self.make_campaign()
        first = self.add_activity(campaign, "First")
        self.add_activity(campaign, "Second", first, trigger_interval=2)
        self.make_contacts(10, start=10)
        cron = self.env.ref("automation_oca.cron_step_execute")
        triggers = self.env["ir.cron.trigger"]
        self.go(campaign)
        later = triggers.search(
            [("cron_id", "=", cron.id), ("call_at", ">", self.start_time.replace())]
        ).filtered(lambda t: t.call_at.hour == (self.start_time.hour + 2) % 24)
        self.assertEqual(len(later), 1)

    def test_two_records_deleted(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        planned = self.activities(second)
        self.contacts[0].unlink()
        self.contacts[1].unlink()
        self.work(hours=2)
        self.assertFalse(campaign.pan_error)
        self.assertEqual(self.sent_to(), [self.contacts[2].email_formatted])
        self.assertEqual(
            planned.record_id.mapped("pan_end_reason"), ["deleted", "deleted", False]
        )

    def test_ended_participant_has_no_next_activity(self):
        """Ended without its activities being cancelled, as a batch that runs leaves it:
        nothing goes out, and the job does not go on for ever."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        self.add_activity(campaign, "Next", first)
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            activity = self.activities(first, self.contacts[0])
            activity.record_id.pan_end_reason = "archived"
            Step = self.registry["automation.record.step"]
            claim, claims = Step._pan_claim, []

            def counted(steps, config_step):
                claims.append(config_step)
                self.assertLess(len(claims), 10, "The job does not end")
                return claim(steps, config_step)

            with patch.object(Step, "_pan_claim", counted):
                self.job()
        self.assertEqual(len(self._mails), 2)
        self.assertEqual(
            (activity.state, activity.pan_reason), ("cancel", "Record archived")
        )
        activity.record_id.pan_end_reason = "removed"
        activity._pan_set_state("done")
        self.assertFalse(activity._pan_create_children())

    def test_broken_activity_filter(self):
        """The other branches go on, and the error stays for as long as it is there."""
        campaign = self.make_campaign()
        broken = self.add_mailing(campaign, "Broken")
        good = self.add_mailing(campaign, "Good")
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            broken.sudo().domain = "[('x_gone', '=', 1)]"
            with mute_logger(ENGINE_LOG):
                self.job()
        self.assertEqual(set(self.activities(good).mapped("state")), {"done"})
        self.assertEqual(set(self.activities(broken).mapped("state")), {"scheduled"})
        self.assertIn("Broken: ", campaign.pan_error)
        with self.after(hours=1):
            self.intake()
        self.assertTrue(campaign.pan_error, "Another job does not clear it")
        broken.domain = "[]"
        self.work(hours=1)
        self.assertEqual(len(self._mails), 3)
        self.assertFalse(campaign.pan_error)

    def test_error_of_a_deleted_activity(self):
        campaign = self.make_campaign()
        broken = self.add_mailing(campaign, "Broken")
        self.add_mailing(campaign, "Good")
        with self.after(), self.outbox(), mute_logger(ENGINE_LOG):
            campaign.start_automation()
            self.intake()
            broken.sudo().domain = "[('x_gone', '=', 1)]"
            self.job()
        self.assertTrue(campaign.pan_error)
        broken.unlink()
        self.assertFalse(campaign.pan_error)

    def test_sent_from_the_list_of_emails(self):
        """A failed mail that Odoo sent after all is done: no second one with Retry."""
        campaign = self.on_template()
        step = campaign.automation_step_ids
        out_of_order = self.mock_send_email_delivery_exception(
            [self.contacts[1].email_formatted], "Out of order"
        )
        with (
            self.after(),
            self.outbox(),
            out_of_order,
            mute_logger("odoo.addons.mail.models.mail_mail"),
        ):
            campaign.start_automation()
            self.intake()
            self.job()
        failed = self.activities(step, self.contacts[1])
        self.assertEqual(failed.state, "error")
        mail = self.env["mail.mail"].search([("pan_record_step_id", "=", failed.id)])
        with self.after(hours=1), self.outbox():
            mail.mark_outgoing()
            mail.send()
        self.assertEqual(len(self._mails), 1)
        self.assertEqual(failed.state, "done")
        with self.assertRaises(UserError):
            failed.retry()

    def on_template(self):
        campaign = self.make_campaign()
        template = self.env["mail.template"].create(
            {
                "name": "Follow up",
                "model_id": campaign.model_id.id,
                "subject": "Hello",
                "body_html": "<p>Hello</p>",
                "email_to": "{{ object.email }}",
                "use_default_to": False,
            }
        )
        self.add_step(
            campaign, "Follow up", step_type="mail", mail_template_id=template.id
        )
        return campaign

    def test_expired_is_not_due(self):
        """Also when it expires between two batches of one run."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First", expiry=True, expiry_interval=1)
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
        Step = self.registry["automation.record.step"]
        with self.after(hours=2), self.outbox(), patch.object(Step, "_pan_expire"):
            self.job()
        self.assertEqual(self._mails, [])
        self.assertEqual(set(self.activities(first).mapped("state")), {"scheduled"})

    def test_wakes_the_job_once_a_batch(self):
        campaign = self.make_campaign()
        first = self.add_action(campaign, "First", "pass")
        self.add_activity(campaign, "Second", first, trigger_interval=2)
        Step = self.registry["automation.record.step"]
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            with patch.object(Step, "_pan_trigger_cron") as wake:
                self.job()
        self.assertEqual(set(self.activities(first).mapped("state")), {"done"})
        self.assertEqual(wake.call_count, 1)

    def test_no_mail_server_in_a_test(self):
        """The reason is in words, as for a participant."""
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        self.env["automation.configuration.test"].create(
            {
                "configuration_id": campaign.id,
                "resource_ref": f"res.partner,{self.contacts[0].id}",
            }
        ).test_record()
        step = (
            campaign.sudo()
            .automation_step_ids.env["automation.record.step"]
            .search([("configuration_id", "=", campaign.id), ("is_test", "=", True)])
        )
        refused = MailDeliveryException("Unable to connect", OSError(111, "refused"))
        IrMailServer = self.registry["ir.mail_server"]
        with (
            self.outbox(),
            patch.object(IrMailServer, "_connect__", side_effect=refused),
            mute_logger("odoo.addons.mail.models.mail_mail"),
        ):
            step.run()
        self.assertEqual(step.state, "error")
        self.assertEqual(
            step.pan_reason, "Connection failed (outgoing mail server problem)"
        )
