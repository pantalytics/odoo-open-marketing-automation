# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging
import re
import smtplib
import traceback
from datetime import timedelta

import psycopg2

from odoo import api, fields, models, modules, tools
from odoo.exceptions import UserError
from odoo.tools import SQL

from .automation_record_step_engine import CONFLICTS
from .mail_render_mixin import CONFIRM

_logger = logging.getLogger(__name__)


class PanSending:
    """In the context while a batch goes out. An object of our own: nobody can put one
    in the context from outside."""


class AutomationConfigurationStep(models.Model):
    _inherit = "automation.configuration.step"

    def _pan_composer(self, env, res_ids, track=True):
        """One composer for all these records, made by the campaign's responsible."""
        self.ensure_one()
        vals = {
            "model": self.configuration_id.sudo().model,
            "composition_mode": "mass_mail",
            "force_send": False,
        }
        context = {
            **self.configuration_id._pan_website_context(),
            "active_ids": res_ids,
            "pan_campaign": self.configuration_id,
        }
        if self.step_type == "mail":
            author = self.mail_author_id
            vals["template_id"] = self.mail_template_id.id
            if author:
                vals.update(author_id=author.id, email_from=author.email_formatted)
        else:
            mailing = self.pan_mailing_id
            if track:
                context["post_convert_links"] = mailing._get_link_tracker_values()
            vals.update(
                mass_mailing_id=mailing.id,
                subject=mailing.subject,
                body=mailing._prepend_preview(mailing.body_html or "", mailing.preview),
                email_from=mailing.email_from,
                author_id=env.user.partner_id.id,
                mail_server_id=mailing.mail_server_id.id,
                attachment_ids=[fields.Command.set(mailing.attachment_ids.ids)],
                auto_delete=not mailing.keep_archives,
                auto_delete_keep_log=mailing.reply_to_mode == "update",
                reply_to_force_new=mailing.reply_to_mode == "new",
                use_exclusion_list=mailing.use_exclusion_list,
            )
            if mailing.reply_to_mode == "new":
                vals["reply_to"] = mailing.reply_to
        return env["mail.compose.message"].with_context(**context).create(vals)


class AutomationRecordStep(models.Model):
    """Sending. Each mail leaves at most once: see _pan_settle."""

    _inherit = "automation.record.step"

    def _pan_run_mailing(self, config_step, env):
        self._pan_send(config_step, env)

    def _pan_run_mail(self, config_step, env):
        self._pan_send(config_step, env)

    def _pan_send(self, config_step, env):
        self._pan_prepare(config_step, env)
        mails = (
            self.env["mail.mail"]
            .sudo()
            .search(
                [("pan_record_step_id", "in", self.ids), ("state", "=", "outgoing")],
                order="id",
            )
        )
        going = mails.pan_record_step_id
        if not going:
            return
        with going._pan_running():
            try:
                if going[0]._pan_still_wanted():
                    mails.with_context(pan_sending=PanSending()).send(
                        auto_commit=not modules.module.current_test,
                        post_send_callback=going._pan_stop_when_halted,
                    )
                    self._pan_checkpoint()
            except (psycopg2.Error, smtplib.SMTPException, OSError):
                _logger.warning("Campaign mails were cut off", exc_info=True)
                self._pan_rollback_if_broken()
            going._pan_settle_surely()

    @api.model
    def _pan_take_back(self, whose):
        """Cancel the mails that wait for the mail server in a batch that is going out
        now. The batch reads each mail again before it sends it.

        :param whose: SQL condition on the activity ``s``
        """
        self.env["mail.mail"].flush_model()
        self.flush_model()
        self.env.cr.execute(
            SQL(
                """UPDATE mail_mail SET state = 'cancel' WHERE id IN (
                       SELECT m.id FROM mail_mail m
                         JOIN automation_record_step s ON s.id = m.pan_record_step_id
                        WHERE %s AND s.state = 'running' AND m.state = 'outgoing'
                          FOR UPDATE OF m SKIP LOCKED)""",
                whose,
            )
        )
        self.env["mail.mail"].invalidate_model(["state"])

    def _pan_stop_when_halted(self, _mail_ids):
        """After each mail: when the campaign was stopped, the rest stays here."""
        if not self[:1]._pan_still_wanted():
            self.env["mail.mail"].sudo().search(
                [("pan_record_step_id", "in", self.ids), ("state", "=", "outgoing")]
            ).write({"state": "cancel"})

    # ------------------------------------------------------------
    # Prepare
    # ------------------------------------------------------------

    def _pan_prepare(self, config_step, env):
        """Make the mails. One that cannot be made does not stop the others."""
        if not self:
            return
        try:
            with self.env.cr.savepoint():
                self._pan_make(config_step, env)
        except CONFLICTS:
            raise
        except Exception as error:
            if len(self) == 1:
                self._pan_fail(self._pan_error_text(error), traceback.format_exc())
                return
            half = len(self) // 2
            self[:half]._pan_prepare(config_step, env)
            self[half:]._pan_prepare(config_step, env)
            return
        self._pan_leave_out()

    def _pan_make(self, config_step, env):
        """Make the messages of these participants. Nothing leaves the server yet."""
        composer = config_step._pan_composer(env, self.record_id.mapped("res_id"))
        composer.with_context(pan_record_steps=self)._action_send_mail()

    def _pan_confirm_token(self):
        self.ensure_one()
        return tools.hmac(
            self.env(su=True), "pan_marketing_automation-confirm", self.id
        )

    def _pan_with_confirm(self, body):
        """The mail's text with the confirm link of this participant."""
        path = f"{CONFIRM}/{self.id}/{self._pan_confirm_token()}"
        return type(body)(re.sub(f"{CONFIRM}(?=[\"'])", path, str(body)))

    def _pan_leave_out(self):
        """Who Odoo leaves out: blacklist, opt-out, no address, had it already."""
        Mail = self.env["mail.mail"].sudo()
        mails = Mail.search([("pan_record_step_id", "in", self.ids)])
        failures = {
            mail.pan_record_step_id: mail.failure_type
            for mail in mails
            if mail.state in ("cancel", "exception")
        }
        failures.update(
            {
                trace.pan_record_step_id: trace.failure_type
                for trace in self.pan_trace_ids
                if trace.trace_status in ("cancel", "error")
            }
        )
        labels = dict(
            self.env["mailing.trace"]
            ._fields["failure_type"]
            ._description_selection(self.env)
        )
        for failure_type in set(failures.values()):
            steps = self.filtered(
                lambda s, kind=failure_type: s in failures and failures[s] == kind
            )
            steps._pan_not_sent(labels.get(failure_type) or self.env._("Not sent"))

    # ------------------------------------------------------------
    # Settle
    # ------------------------------------------------------------

    def _pan_settle_surely(self):
        """Somebody can open the first mail while the last one goes out."""
        for attempt in range(3):
            try:
                self._pan_settle(wait=5)
                self._pan_checkpoint()
                return
            except CONFLICTS:
                _logger.info(
                    "Settling campaign mails, attempt %s met a conflict", attempt + 1
                )
                self._pan_rollback_if_broken()
        # Still running: the next run settles them.

    def _pan_settle(self, wait=0):
        """Close running activities by what was committed about each.

        The mail row says how far it came. ``outgoing``: nobody tried yet, so it can go
        again. ``exception``: written before the mail server is called, so it may have
        gone; a person decides. Gone or ``sent``: the mail server took it.

        :param wait: minutes before one that nobody tried goes again
        """
        mails = (
            self.env["mail.mail"]
            .sudo()
            .search([("pan_record_step_id", "in", self.ids)])
        )
        by_step = {mail.pan_record_step_id: mail for mail in mails}
        done, again = self.browse(), self.browse()
        for step in self.filtered(lambda s: s.state == "running"):
            mail = by_step.get(step)
            trace = step.pan_trace_ids[-1:]
            if step.step_type not in self._pan_opt_out_types():
                if step.processed_on:
                    step._pan_fail_cut_off()
                else:
                    again |= step
            elif mail and mail.state == "exception":
                step._pan_fail_mail(mail.failure_reason, trace or mail)
            elif mail and mail.state in ("outgoing", "cancel"):
                again |= step
            elif not mail and trace.trace_status in (
                "outgoing",
                "process",
                "error",
                "cancel",
            ):
                step._pan_fail_mail(trace.failure_reason, trace)
            else:
                done |= step
        again._pan_untried(wait)
        done._pan_finish()._trigger_activities()

    def _pan_fail_mail(self, details, failed):
        """In words. What the mail server said, such as an error number, is for the log.

        :param failed: the trace or the mail, which knows the kind of failure
        """
        if not details or details == self._pan_cut_off_text():
            self._pan_fail_cut_off()
            return
        kinds = dict(failed._fields["failure_type"]._description_selection(self.env))
        lines = [
            line for line in details.strip().splitlines() if not line.strip().isdigit()
        ]
        known = failed.failure_type not in (False, "unknown")
        reason = kinds.get(failed.failure_type) if known else " ".join(lines[:1])
        self._pan_fail((reason or kinds["unknown"])[:500], details)

    def _pan_untried(self, wait=0):
        """Nobody tried to send these yet: plan them again."""
        if not self:
            return
        # Still here although the campaign runs: a mail server that gives them out slowly.
        live = self.filtered(lambda s: s.configuration_id._pan_is_running())
        now = fields.Datetime.now()
        (self - live)._pan_plan_again(now)
        live._pan_plan_again(now + timedelta(minutes=wait))
        live._trigger_activities()

    @api.model
    def _pan_cut_off_text(self):
        return self.env._("Interrupted. It may have gone out: check before you retry.")

    # ------------------------------------------------------------
    # Test
    # ------------------------------------------------------------

    def _pan_send_test(self, config_step, record):
        """The mail as this record would get it, to the address of who tests."""
        user = record.env.user
        if not user.email_formatted:
            raise UserError(self.env._("Fill in your own email address first."))
        composer = config_step._pan_composer(record.env, record.ids, track=False)
        vals = composer._prepare_mail_values(record.ids)[record.id]
        for name in (
            "recipient_ids",
            "partner_ids",
            "email_cc",
            "mailing_id",
            "mailing_trace_ids",
            "state",
            "failure_type",
            "failure_reason",
            "model",
            "res_id",
            "scheduled_date",
        ):
            vals.pop(name, None)
        vals.update(
            email_to=user.email_formatted,
            subject=self.env._("[TEST] %s", vals.get("subject") or ""),
            auto_delete=True,
            is_notification=False,
            body_html=self._pan_with_confirm(vals.get("body_html") or ""),
        )
        self.env["mail.mail"].sudo().create(vals).send(raise_exception=True)
