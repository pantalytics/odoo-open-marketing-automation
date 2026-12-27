# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json
import logging
import random
import traceback
from contextlib import contextmanager
from datetime import timedelta

import psycopg2
import psycopg2.errors
import psycopg2.extensions

from odoo import api, fields, models, modules
from odoo.addons.base.models.ir_mail_server import MailDeliveryException
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

BATCH = 100
BATCH_SLOW = 20  # server actions: each is saved by itself and can take long
LOCK_SPACE = 1884376420  # any number, to keep our advisory locks apart from others'
CONFLICTS = (
    psycopg2.errors.SerializationFailure,
    psycopg2.errors.DeadlockDetected,
    psycopg2.errors.LockNotAvailable,
)


class AutomationRecordStep(models.Model):
    """The job.

    One batch is one campaign activity for at most BATCH participants:

    1. claim: lock the rows that are due, leave out who may not have it;
    2. mark them ``running`` and commit, before anything leaves the server;
    3. do it, committing after each one;
    4. write down what came of it, and plan what follows.

    When the server dies in between, the next run finds ``running`` activities whose
    advisory lock is gone, and settles them by what was committed.
    """

    _inherit = "automation.record.step"

    # ------------------------------------------------------------
    # Transactions
    # ------------------------------------------------------------

    @api.model
    def _pan_commit(self, processed=0, remaining=0):
        """Commit a batch. Returns the seconds the job has left."""
        if modules.module.current_test:
            self.env.flush_all()
            return float("inf")
        return self.env["ir.cron"]._commit_progress(processed, remaining=remaining)

    @api.model
    def _pan_checkpoint(self):
        if modules.module.current_test:
            self.env.flush_all()
        else:
            self.env.cr.commit()

    @api.model
    def _pan_rollback_if_broken(self):
        status = self.env.cr.connection.get_transaction_status()
        if status == psycopg2.extensions.TRANSACTION_STATUS_INERROR:
            self.env.cr.rollback()

    @contextmanager
    def _pan_running(self):
        """Mark these as running and commit. The lock tells other runs that this one is
        alive; PostgreSQL lets go of it when the connection is lost."""
        token = random.randint(1, 2**31 - 1)
        self.env.cr.execute("SELECT pg_advisory_lock(%s, %s)", (LOCK_SPACE, token))
        try:
            self.write({"state": "running", "pan_run": token, "processed_on": False})
            self._pan_checkpoint()
            yield
        finally:
            self._pan_rollback_if_broken()
            self.env.cr.execute(
                "SELECT pg_advisory_unlock(%s, %s)", (LOCK_SPACE, token)
            )

    # ------------------------------------------------------------
    # The job
    # ------------------------------------------------------------

    @api.model
    def _pan_due_domain(self, running=True):
        now = fields.Datetime.now()
        domain = (
            Domain("state", "=", "scheduled")
            & Domain("scheduled_date", "<=", now)
            & (Domain("expiry_date", "=", False) | Domain("expiry_date", ">", now))
            & Domain("is_test", "=", False)
            & Domain("configuration_step_id", "!=", False)
        )
        return domain & self._pan_live_domain() if running else domain

    @api.model
    def _pan_live_domain(self):
        return Domain("configuration_id.active", "=", True) & Domain(
            "configuration_id.state", "in", ["periodic", "ondemand"]
        )

    @api.model
    def _pan_trigger_cron(self, dates=None):
        """Wake the job at these moments, once a minute at most."""
        cron = self.env.ref("automation_oca.cron_step_execute").sudo()
        if dates is None:
            cron._trigger()
            return
        minutes = {
            (date + timedelta(seconds=59)).replace(second=0, microsecond=0)
            for date in dates
        }
        if minutes:
            known = (
                self.env["ir.cron.trigger"]
                .sudo()
                .search_fetch(
                    [("cron_id", "=", cron.id), ("call_at", "in", list(minutes))],
                    ["call_at"],
                )
            )
            cron._trigger(sorted(minutes - set(known.mapped("call_at"))))

    def _trigger_activities(self):
        """Only wake the job. Nothing real runs in the transaction of who asked."""
        real = self.filtered(
            lambda s: s.state == "scheduled" and s.scheduled_date and not s.is_test
        )
        if real:
            now = fields.Datetime.now()
            if any(step.scheduled_date <= now for step in real):
                self._pan_trigger_cron()
            self._pan_trigger_cron(
                {s.scheduled_date for s in real if s.scheduled_date > now}
            )

    def _cron_automation_steps(self):
        Step = self.sudo()
        Step._pan_recover()
        Step._pan_expire()
        skipped = self.env["automation.configuration.step"].sudo()
        woken = self.env["automation.configuration"].sudo()
        while True:
            held = woken._pan_held_steps()
            woken |= Step._pan_wake_at_opening(held, woken)
            groups = Step._read_group(
                Step._pan_due_domain()
                & Step._pan_not_held_domain(held)
                & Domain("configuration_step_id", "not in", skipped.ids),
                ["configuration_step_id"],
                ["__count"],
                order="__count",
            )
            if not groups:
                break
            remaining = sum(count for _step, count in groups)
            for config_step, _count in groups:
                processed = Step._pan_run_batch(config_step)
                if not processed:
                    skipped |= config_step
                remaining = max(remaining - processed, 0)
                if not Step._pan_commit(processed, remaining=remaining):
                    return
        # What was skipped is not "remaining": Odoo would call this again at once.
        if not Step._pan_commit(remaining=0):
            return

    def _pan_run_batch(self, config_step):
        """Run one activity for some of its participants. Returns how many are not due
        any more: none means that another try has no use."""
        campaign = config_step.configuration_id
        claimed = campaign._pan_guarded(self._pan_claim, config_step, step=config_step)
        if not claimed:
            return 0
        looked_at, ready = claimed
        problem = config_step._pan_problem() if ready else False
        if problem:  # changed while the campaign runs
            ready._pan_not_sent(problem)
        elif ready:
            runner = getattr(ready, f"_pan_run_{config_step.step_type}", None)
            try:
                if runner:
                    runner(config_step, campaign._pan_env())
                else:  # a type of activity from another module of the OCA
                    ready._pan_run_one_by_one(
                        lambda step, record: getattr(
                            step, f"_run_{config_step.step_type}"
                        )(),
                        campaign._pan_env(),
                    )
            except CONFLICTS:
                # Somebody changed the same rows. They are still planned or will be settled.
                _logger.info(
                    "Campaign %s: a batch met another transaction", campaign.id
                )
                self._pan_rollback_if_broken()
                self._pan_trigger_cron([fields.Datetime.now() + timedelta(minutes=1)])
                return 0
        now = fields.Datetime.now()
        return len(
            looked_at.filtered(
                lambda s: s.state != "scheduled" or s.scheduled_date > now
            )
        )

    # ------------------------------------------------------------
    # 1. Claim
    # ------------------------------------------------------------

    def _pan_claim(self, config_step):
        size = BATCH_SLOW if config_step.step_type == "action" else BATCH
        due = self.search(
            self._pan_due_domain()
            & Domain("configuration_step_id", "=", config_step.id)
            & self._pan_not_held_domain(config_step._pan_held()),
            order="scheduled_date, id",
            limit=size,
        ).try_lock_for_update(allow_referencing=True)
        if not due:
            return None
        if problem := config_step._pan_waits_for():
            raise UserError(problem)  # like a filter that does not work: it waits
        return due, due._pan_fitting(config_step)

    def _pan_fitting(self, config_step):
        """Who of these may have the activity now. The others get their reason."""
        _ = self.env._
        campaign = config_step.configuration_id
        env = campaign._pan_env()
        Model = env[campaign.model].with_context(active_test=False)
        steps = self - self._pan_cancel_ended()
        ids = steps.record_id.mapped("res_id")
        existing = Model.sudo().browse(filter(None, ids)).exists()

        gone = steps.filtered(lambda s: s.record_id.res_id not in existing._ids)
        gone.record_id._pan_end("deleted")
        steps -= gone
        if campaign._pan_leaves_archived(env):
            archived = existing.filtered(lambda r: not r.active)
            left = steps.filtered(lambda s: s.record_id.res_id in archived._ids)
            left.record_id._pan_end("archived")
            steps -= left

        opted_out = steps.filtered(
            lambda s: (
                s.record_id.pan_unsubscribed
                and s.step_type in self._pan_opt_out_types()
            )
        )
        opted_out._pan_not_sent(_("Opted Out"))
        steps -= opted_out

        domain = config_step._pan_domain(env) & Domain("id", "in", existing.ids)
        fitting = Model.search(domain)._ids
        rest = steps.filtered(lambda s: s.record_id.res_id not in fitting)
        if rest:
            hidden = Model.sudo().search(domain)._ids
            no_access = rest.filtered(lambda s: s.record_id.res_id in hidden)
            no_access._reject(_("The campaign's responsible may not read the record"))
            (rest - no_access)._reject()
            steps -= rest

        steps._pan_replan()
        now = fields.Datetime.now()
        steps = steps.filtered(
            lambda s: s.state == "scheduled" and s.scheduled_date <= now
        )
        return steps - steps._pan_reject_happened(config_step)

    def _pan_reject_happened(self, config_step):
        """Reject "not opened" and the like when it was, or when no mail went out, and
        "confirmed" when that was in another mail."""
        event, waits = config_step._pan_events().get(
            config_step.trigger_type, (None, False)
        )
        rejected = self.browse()
        if event is None or (waits and event != "confirm"):
            return rejected
        ends = ("confirm_elsewhere",) if waits else ("bounce", event)
        for step in self:
            happened = step.parent_id._pan_happened() if step.parent_id else {}
            found = next((e for e in ends if e in happened), None)
            if found:
                step._reject(config_step._pan_happened_text(found))
            elif not waits and step.parent_id and step.parent_id.state != "done":
                step._reject(self.env._("The activity before it did not run"))
            else:
                continue
            rejected |= step
        return rejected

    def _pan_replan(self):
        """Work the plan out again where the date on the record moved. Returns those."""
        moved = self.browse()
        dated = self.filtered(
            lambda s: s.configuration_step_id.trigger_date_kind == "date"
        )
        records = dated.record_id._pan_records()
        now = fields.Datetime.now()
        for step in dated:
            record = records.get(step.record_id.res_id)
            config_step = step.configuration_step_id
            if record is None:
                continue
            date = config_step._pan_record_date(record)
            if (
                date is None
                or date == step.pan_record_date
                and (date or step.pan_by_hand)
            ):
                continue
            step.write(config_step._pan_plan(record, now, waits=False))
            moved |= step
        return moved

    def _pan_expire(self):
        expired = (
            Domain("state", "=", "scheduled")
            & Domain("expiry_date", "<=", fields.Datetime.now())
            & Domain("is_test", "=", False)
            & self._pan_live_domain()
        )
        while steps := self.search(expired, limit=1000).try_lock_for_update(
            allow_referencing=True
        ):
            (steps - steps._pan_count_from_opening())._expiry()
            if not self._pan_commit(len(steps)):
                return

    # ------------------------------------------------------------
    # 3. Do it: server actions and activities
    # ------------------------------------------------------------

    def _pan_run_action(self, config_step, env):
        context = json.loads(config_step.server_context or "{}")
        action = config_step.server_action_id

        def run(step, record):
            action.with_env(env).with_context(
                **context,
                active_model=record._name,
                active_id=record.id,
                active_ids=record.ids,
            ).run()

        self._pan_run_one_by_one(run, env)

    def _pan_run_one_by_one(self, method, env):
        """What a server action does can leave the server, so each one is marked as
        started and committed first, and what came of it is committed with its changes."""
        children = self.browse()
        with self._pan_running():
            for step in self:
                step.processed_on = fields.Datetime.now()
                self._pan_checkpoint()
                if not step._pan_still_wanted():
                    break
                record = env[step.record_id.model].browse(step.record_id.res_id)
                try:
                    with self.env.cr.savepoint():
                        method(step, record)
                    children |= step._pan_finish()
                except Exception as error:
                    step._pan_after_failure(error)
                self._pan_checkpoint()
            rest = self.filtered(lambda s: s.state == "running")
            rest._pan_plan_again(fields.Datetime.now())
            children._trigger_activities()
            self._pan_checkpoint()

    def _pan_still_wanted(self):
        """The campaign was not stopped meanwhile. A fresh transaction sees that."""
        self.configuration_id.invalidate_recordset(["active", "state"], flush=False)
        return self.configuration_id._pan_is_running()

    def _pan_after_failure(self, error):
        self.ensure_one()
        details = traceback.format_exc()
        self._pan_rollback_if_broken()
        if isinstance(error, psycopg2.errors.InvalidSavepointSpecification):
            self._pan_fail(
                self.env._("The server action saves by itself. What it did is kept."),
                details,
            )
        else:
            self._pan_fail(self._pan_error_text(error), details)

    @api.model
    def _pan_error_text(self, error):
        if isinstance(error, MailDeliveryException):  # in words, not an error number
            kinds = self.env["mail.mail"]._fields["failure_type"]
            return dict(kinds._description_selection(self.env))["mail_smtp"]
        text = (
            str(error.args[0])
            if isinstance(error, UserError) and error.args
            else str(error)
        )
        return (text or repr(error)).strip().splitlines()[0][:500]

    # ------------------------------------------------------------
    # 4. After a crash
    # ------------------------------------------------------------

    def _pan_recover(self):
        """Settle what was running when a server stopped."""
        found = self.search([("state", "=", "running")])
        for token, steps in found.grouped("pan_run").items():
            [(free,)] = self.env.execute_query(
                SQL("SELECT pg_try_advisory_xact_lock(%s, %s)", LOCK_SPACE, token or 0)
            )
            if free:
                _logger.warning(
                    "%s campaign activities were cut off, settling them", len(steps)
                )
                try:
                    steps._pan_settle()
                    self._pan_checkpoint()
                except CONFLICTS:
                    self._pan_rollback_if_broken()

    # ------------------------------------------------------------
    # Test
    # ------------------------------------------------------------

    def _pan_run_test(self, env):
        """One activity for the one who tests, with their own rights."""
        self.ensure_one()
        left_out = False
        config_step = self.configuration_step_id
        record = env[self.record_id.model].browse(self.record_id.res_id)
        record.check_access("read")
        try:
            with self.env.cr.savepoint():
                if config_step.step_type in ("mail", "mailing"):
                    self._pan_send_test(config_step, record)
                elif config_step.step_type == "activity":
                    self._pan_schedule_activity(config_step, record)
                elif config_step.step_type == "tag":
                    self._pan_add_tag(config_step, record)
                elif config_step.step_type == "list":
                    left_out = self._pan_add_to_list(config_step, record)
                elif config_step.step_type == "list_remove":
                    left_out = self._pan_remove_from_lists(config_step, record)
                elif config_step.step_type == "action":
                    context = json.loads(config_step.server_context or "{}")
                    config_step.server_action_id.with_env(env).with_context(
                        **context,
                        active_model=record._name,
                        active_id=record.id,
                        active_ids=record.ids,
                    ).run()
                else:
                    getattr(self, f"_pan_test_{config_step.step_type}")(
                        config_step, record
                    )
        except Exception as error:
            self._pan_after_failure(error)
            return self.browse()
        if left_out:
            self._pan_not_sent(left_out)
            return self.child_ids
        address = self._pan_test_address(self.step_type)
        return self._pan_finish(address and self.env._("Sent to %s", address))

    @api.model
    def _pan_test_address(self, step_type):
        """Where a test of this kind of activity goes, if anywhere."""
        return step_type in ("mail", "mailing") and self.env.user.email_normalized
