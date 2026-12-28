# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging

import psycopg2

from odoo import api, models
from odoo.addons.pan_marketing_automation.models.automation_record_step_engine import (
    CONFLICTS,
)
from odoo.addons.sms.tools.sms_tools import sms_content_to_rendered_html
from odoo.exceptions import UserError
from odoo.tools import split_every

_logger = logging.getLogger(__name__)

REQUEST = 20  # texts per request: what a stop cannot take back any more
WENT = ("process", "pending", "sent", "open", "reply", "bounce")
UNREACHABLE = ("sms_number_missing", "sms_number_format", "sms_country_not_supported")


class AutomationRecordStep(models.Model):
    """Sending text messages. Each leaves at most once: see _pan_settle_sms."""

    _inherit = "automation.record.step"

    @api.model
    def _pan_opt_out_types(self):
        return [*super()._pan_opt_out_types(), "sms"]

    def _get_step_actions(self):
        if self.step_type != "sms":
            return super()._get_step_actions()
        done = self.state == "done"
        happened = self._pan_happened() if done else {}
        return [
            self._pan_mark("paper-plane-o", self.env._("Sent"), done),
            self._pan_mark(
                "hand-pointer-o", self.env._("Clicked"), "click" in happened
            ),
            self._pan_mark(
                "exclamation-circle",
                self.env._("Bounced"),
                "bounce" in happened,
                "text-danger",
            ),
        ]

    # ------------------------------------------------------------
    # Send
    # ------------------------------------------------------------

    def _pan_make(self, config_step, env):
        if config_step.step_type != "sms":
            return super()._pan_make(config_step, env)
        composer = config_step._pan_sms_composer(env, self.record_id.mapped("res_id"))
        return composer.with_context(pan_record_steps=self)._action_send_sms()

    def _pan_run_sms(self, config_step, env):
        try:
            self._pan_check_not_neutralized()
        except UserError as error:
            self._pan_fail(str(error))
            return
        self._pan_prepare(config_step, env)
        texts = self._pan_sms_rows(env).filtered(lambda s: s.state == "outgoing")
        going = texts.pan_record_step_id
        if not going:
            return
        try:
            with self.env.cr.savepoint():
                requests = [
                    (sms_api, group.browse(ids))
                    for sms_api, group in texts._split_by_api()
                    for ids in split_every(REQUEST, group.ids)
                ]
        except CONFLICTS:
            raise
        except Exception as error:  # no provider to send with
            going._pan_fail(self._pan_error_text(error))
            return
        with going._pan_running():
            try:
                for sms_api, group in requests:
                    if not going[0]._pan_still_wanted():
                        break
                    group._pan_send(sms_api)
            except (psycopg2.Error, OSError):
                _logger.warning("Campaign text messages were cut off", exc_info=True)
                self._pan_rollback_if_broken()
            going._pan_settle_surely()

    def _pan_sms_rows(self, env=None):
        """The texts of these activities, in the campaign's company: that has the account."""
        texts = self.env["sms.sms"].sudo()
        if env:
            texts = texts.with_context(allowed_company_ids=env.company.ids)
        return texts.search([("pan_record_step_id", "in", self.ids)], order="id")

    @api.model
    def _pan_check_not_neutralized(self):
        if self.env["ir.config_parameter"].sudo().get_param("database.is_neutralized"):
            raise UserError(
                self.env._("This is a copy for testing: it sends no text messages.")
            )

    def _pan_plan_again(self, date):
        self._pan_sms_rows().unlink()
        return super()._pan_plan_again(date)

    # ------------------------------------------------------------
    # Settle
    # ------------------------------------------------------------

    def _pan_settle(self, wait=0):
        texts = self.filtered(lambda s: s.step_type == "sms")
        texts._pan_settle_sms(wait)
        return super(AutomationRecordStep, self - texts)._pan_settle(wait)

    def _pan_settle_sms(self, wait):
        """Close running activities by what was committed about each.

        The trace has the provider's answer. Without one the row tells: ``outgoing``,
        nobody tried yet, so it can go again; ``error``, written before the request, so it
        may have gone and a person decides.
        """
        if not self:
            return
        # Reports about the first request can come in while the last one goes out.
        self.env.invalidate_all()
        rows = {sms.pan_record_step_id: sms for sms in self._pan_sms_rows()}
        labels = dict(
            self.env["mailing.trace"]
            ._fields["failure_type"]
            ._description_selection(self.env)
        )
        done, bounced, again = self.browse(), self.browse(), self.browse()
        for step in self.filtered(lambda s: s.state == "running"):
            trace = step.pan_trace_ids[-1:]
            state = rows[step].state if step in rows else False
            late = step.mail_status == "bounce"  # a report about it is there already
            if late or trace.trace_status in WENT or state in WENT:
                done |= step
                if late or trace.trace_status in ("bounce", "error"):
                    bounced |= step
            elif state in ("outgoing", "canceled"):
                again |= step
            elif trace.trace_status == "error":
                label = labels.get(trace.failure_type) or self.env._("Not sent")
                if trace.failure_type in UNREACHABLE:
                    step._pan_not_sent(label)
                else:
                    reason = trace.failure_reason
                    step._pan_fail(f"{label}: {reason}" if reason else label)
            else:
                step._pan_fail_cut_off()
        again._pan_untried(wait)
        bounced.mail_status = "bounce"
        done._pan_finish()._trigger_activities()
        done._pan_log_sms(rows)

    def _pan_log_sms(self, rows):
        """A note on the record, as SMS Marketing makes. Only for what went."""
        for config_step, steps in self.grouped("configuration_step_id").items():
            campaign = config_step.configuration_id
            env = campaign._pan_env()
            bodies = {
                step.record_id.res_id: sms_content_to_rendered_html(rows[step].body)
                for step in steps
                if step in rows
            }
            records = env[campaign.model].browse(bodies).exists()
            if (
                not records
                or not config_step.pan_mailing_id.keep_archives
                or not isinstance(records, self.pool["mail.thread"])
            ):
                continue
            try:
                with self.env.cr.savepoint():
                    records._message_log_batch(
                        {record.id: bodies[record.id] for record in records},
                        message_type="sms",
                    )
            except CONFLICTS:
                raise
            except Exception:
                _logger.warning("No note about a campaign's text", exc_info=True)

    # ------------------------------------------------------------
    # Test
    # ------------------------------------------------------------

    @api.model
    def _pan_test_address(self, step_type):
        if step_type == "sms":
            return self.env.user._phone_format()
        return super()._pan_test_address(step_type)

    def _pan_test_sms(self, config_step, record):
        """The text as this record would get it, to the number of who tests."""
        self._pan_check_not_neutralized()
        number = record.env.user._phone_format()
        if not number:
            raise UserError(self.env._("Fill in your own phone number first."))
        problem = config_step._pan_problem()
        if problem:
            raise UserError(problem)
        env = record.env
        composer = config_step._pan_sms_composer(env, record.ids)
        stop = False
        if composer.mass_sms_allow_unsubscribe:
            url = composer._get_unsubscribe_url(composer.mailing_id.id, "test")
            stop = composer._get_unsubscribe_info(url)
        composer.mailing_id = False  # its links count clicks
        body = composer._prepare_body_values(record)[record.id]
        if stop:
            body = f"{body}\n{stop}"
        company = config_step.configuration_id._pan_env().company
        sms = (
            self.env["sms.sms"]
            .sudo()
            .with_context(allowed_company_ids=company.ids)
            .create({"number": number, "body": body})
        )
        sms.send(raise_exception=True)
        if sms.state in ("error", "outgoing"):
            labels = dict(sms._fields["failure_type"]._description_selection(self.env))
            raise UserError(labels.get(sms.failure_type) or self.env._("Not sent"))
