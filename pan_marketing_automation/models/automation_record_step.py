# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

MAIL_EVENTS = ("open", "click", "reply", "bounce", "confirm")


def _stop_running(steps):
    steps.write({"state": "error"})


class AutomationRecordStep(models.Model):
    """One activity of one participant: its plan, what happened to it, what follows."""

    _inherit = "automation.record.step"

    record_id = fields.Many2one(index=True)
    configuration_step_id = fields.Many2one(index=True)
    configuration_id = fields.Many2one(index=True)
    parent_id = fields.Many2one(index="btree_not_null")
    message_id = fields.Char(index="btree_not_null")
    state = fields.Selection(
        selection_add=[("running", "Running"), ("done",)],
        ondelete={"running": _stop_running},
    )
    pan_reason = fields.Char("Reason", readonly=True)
    pan_run = fields.Integer(
        "Run", readonly=True, help="The batch that is doing it now."
    )
    pan_record_date = fields.Datetime(
        "Date on the Record", readonly=True, help="The date the plan was made with."
    )
    pan_interrupted = fields.Boolean(
        readonly=True, help="It may have gone out: a person decides about each."
    )
    pan_not_sent = fields.Boolean(
        readonly=True, help="The mail was left out, not failed."
    )
    pan_confirmed_on = fields.Datetime("Confirmed On", readonly=True)
    pan_trace_ids = fields.One2many(
        "mailing.trace", "pan_record_step_id", string="Traces"
    )
    pan_trace_status = fields.Selection(
        selection=lambda self: (
            self.env["mailing.trace"]._fields["trace_status"].selection
        ),
        string="Trace Status",
        compute="_compute_pan_trace_status",
    )
    pan_runs_for_real = fields.Boolean(
        compute="_compute_pan_runs_for_real",
        help="A test of this activity does it on the real record.",
    )

    _pan_once = models.UniqueIndex(
        "(record_id, configuration_step_id) WHERE configuration_step_id IS NOT NULL",
        "This participant has the activity already.",
    )
    _pan_due = models.Index(
        "(configuration_step_id, scheduled_date) WHERE state IN ('scheduled', 'running')"
    )

    @api.depends("pan_trace_ids.trace_status")
    def _compute_pan_trace_status(self):
        for step in self:
            step.pan_trace_status = step.pan_trace_ids[-1:].trace_status

    @api.depends("step_type", "is_test")
    def _compute_pan_runs_for_real(self):
        for step in self:
            step.pan_runs_for_real = step.is_test and step.step_type in (
                "action",
                "activity",
                "tag",
                "list",
                "list_remove",
            )

    # ------------------------------------------------------------
    # Rights: who may not see the record does not see what it had
    # ------------------------------------------------------------

    @api.model
    def _search(self, domain, *args, bypass_access=False, **kwargs):
        query = super()._search(domain, *args, bypass_access=bypass_access, **kwargs)
        if not self.env.su and not bypass_access and not query.is_empty():
            visible = self.env["automation.record"]._search([])
            query.add_where(
                SQL(
                    "%s IN %s",
                    SQL.identifier(query.table, "record_id"),
                    visible.subselect(),
                )
            )
        return query

    def _check_access(self, operation):
        result = super()._check_access(operation)
        if result or self.env.su or not any(self._ids):
            return result
        forbidden = self - self.with_context(active_test=False).search(
            [("id", "in", self.ids)]
        )
        if forbidden:
            return forbidden, lambda: self.env["ir.rule"]._make_access_error(
                operation, forbidden
            )
        return None

    def _pan_as_user(self):
        """These activities without the limits of the user, who may manage campaigns and
        read the records. Checked here."""
        self.check_access("write")
        return self.sudo()

    # ------------------------------------------------------------
    # By hand
    # ------------------------------------------------------------

    def run(self, trigger_activity=True):
        """Run now. In a test that is at once; for a participant the job does it, so that
        nobody can do it a second time meanwhile."""
        self.ensure_one()
        step = self._pan_as_user()
        if step.state != "scheduled":
            return self.browse()
        if step.is_test:
            return step._pan_run_test(self.env)
        if not step.configuration_id._pan_is_running():
            raise UserError(self.env._("The campaign is stopped."))
        step.write({"scheduled_date": fields.Datetime.now(), "pan_by_hand": True})
        step._trigger_activities()
        return self.browse()

    def cancel(self):
        steps = self._pan_as_user().filtered(lambda step: step.state == "scheduled")
        steps._pan_cancel(self.env._("Cancelled by hand"))

    def retry(self):
        """Do it once more, now. What followed the first time does not come again."""
        steps = self._pan_as_user()
        for step in steps:
            if step.state in ("scheduled", "running", "done"):
                raise ValidationError(
                    self.env._("Only an activity that did not run can be retried.")
                )
            if step.record_id.pan_end_reason:
                raise UserError(self.env._("This participant has left the campaign."))
        now = fields.Datetime.now()
        steps.filtered(
            lambda s: s.expiry_date and s.expiry_date <= now
        ).expiry_date = False
        steps._pan_plan_again(now)
        steps.pan_by_hand = True
        steps._trigger_activities()

    def action_pan_retry(self):
        """Retry a selection. The job runs them in batches. What may have gone out stays:
        that is looked at one by one."""
        steps = self._pan_as_user().filtered(
            lambda s: (
                s.state in ("error", "cancel")
                and s.configuration_step_id
                and not s.record_id.pan_end_reason
            )
        )
        again = steps.filtered(lambda s: not s.pan_interrupted)
        if steps and not again:
            raise UserError(self._pan_cut_off_text())
        if not steps:
            raise UserError(
                self.env._("Only an activity that did not run can be retried.")
            )
        again.retry()
        message = self.env._("%s to retry", len(again))
        if left := len(self) - len(again):
            message = self.env._(
                "%(count)s to retry, %(left)s not", count=len(again), left=left
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": message,
                "type": "success",
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    # ------------------------------------------------------------
    # States
    # ------------------------------------------------------------

    def _pan_set_state(self, state, reason=False, **vals):
        self.write(
            {
                "state": state,
                "pan_reason": reason,
                "pan_run": 0,
                "pan_interrupted": False,
                "processed_on": fields.Datetime.now(),
                **vals,
            }
        )

    def _pan_cancel(self, reason):
        self._pan_set_state("cancel", reason)

    def _reject(self, reason=None):
        self._pan_set_state(
            "rejected", reason or self.env._("The record does not fit the filter")
        )

    def _expiry(self):
        self._pan_set_state("expired", self.env._("Expired before it ran"))

    def _pan_fail(self, reason, trace=False):
        self._pan_set_state("error", reason, error_trace=trace or reason)

    def _pan_fail_cut_off(self):
        self._pan_fail(self._pan_cut_off_text())
        self.write({"pan_interrupted": True})

    def _pan_cancel_ended(self):
        """Nothing more for who left the campaign. Returns those."""
        ended = self.filtered("record_id.pan_end_reason")
        labels = dict(
            ended.record_id._fields["pan_end_reason"]._description_selection(self.env)
        )
        for reason, steps in ended.grouped(
            lambda s: s.record_id.pan_end_reason
        ).items():
            steps._pan_cancel(labels[reason])
        return ended

    def _pan_not_sent(self, reason):
        """The mail is left out for a reason that is no error. What comes after this
        activity goes on, what waits for the mail does not: it never went."""
        reached = self.filtered("scheduled_date")
        self._pan_set_state("cancel", reason, pan_not_sent=True)
        reached._pan_create_children()._trigger_activities()

    def _pan_plan_again(self, date):
        """Back to the plan, without the mail that did not go."""
        self.env["mail.mail"].sudo().search(
            [("pan_record_step_id", "in", self.ids)]
        ).unlink()
        self.pan_trace_ids.filtered(
            lambda trace: (
                trace.trace_status in ("outgoing", "process", "error", "cancel")
            )
        ).unlink()
        (self - self._pan_cancel_ended()).write(
            {
                "state": "scheduled",
                "scheduled_date": date,
                "pan_reason": False,
                "pan_run": 0,
                "pan_not_sent": False,
                "pan_interrupted": False,
                "error_trace": False,
                "processed_on": False,
            }
        )

    def _pan_finish(self, reason=False):
        """Done: mark it and plan what follows."""
        self._pan_set_state("done", reason, error_trace=False, pan_not_sent=False)
        self.filtered(
            lambda step: (
                step.step_type in self._pan_opt_out_types() and not step.mail_status
            )
        ).write({"mail_status": "sent"})
        return self._pan_create_children()

    # ------------------------------------------------------------
    # What follows
    # ------------------------------------------------------------

    def _pan_happened(self):
        """What the recipient did with this activity, and when."""
        self.ensure_one()
        now = fields.Datetime.now()
        trace = self.pan_trace_ids[-1:]
        dates = {
            "open": trace.open_datetime or self.mail_opened_on,
            "click": trace.links_click_datetime or self.mail_clicked_on,
            "reply": trace.reply_datetime or self.mail_replied_on,
            "confirm": self.pan_confirmed_on,
            "done": self.activity_done_on,
            "cancel": self.activity_cancel_on,
        }
        if "bounce" in (trace.trace_status, self.mail_status):
            dates["bounce"] = trace.write_date or now
        return {event: date for event, date in dates.items() if date}

    def _pan_create_children(self, only=None):
        """Plan the activities after these, each once. Counted from when these ran."""
        records = self.record_id._pan_records()
        planned = defaultdict(set)
        for child in self.search([("record_id", "in", self.record_id.ids)]):
            planned[child.record_id.id].add(child.configuration_step_id.id)
        vals_list = []
        for step in self:
            participant = step.record_id
            record = records.get(participant.res_id)
            if record is None or participant.pan_end_reason:
                continue
            base = step.processed_on or fields.Datetime.now()
            happened = step._pan_happened()
            for child in only or step.configuration_step_id.child_ids:
                if child.id in planned[participant.id]:
                    continue
                if step.pan_not_sent and child.trigger_type != "after_step":
                    continue
                planned[participant.id].add(child.id)
                vals_list.append(
                    {
                        "record_id": participant.id,
                        "parent_id": step.id,
                        "configuration_step_id": child.id,
                        **child._pan_plan_after(record, base, happened),
                    }
                )
        return self.create(vals_list)

    def _fill_childs(self, **kwargs):
        return self._pan_create_children()

    def _pan_on_event(self, event):
        """The recipient did something: start what waits for it, and reject what was only
        for who did not."""
        Config = self.env["automation.configuration.step"]
        now = fields.Datetime.now()
        waiting = self.child_ids.filtered(
            lambda s: s.state == "scheduled" and s.trigger_type
        )
        started = self.browse()
        for child in waiting:
            listens, waits = Config._pan_events().get(child.trigger_type, (None, False))
            if listens is None:
                continue
            if waits and listens == event:
                if child.expiry_date and child.expiry_date <= now:
                    (child - child._pan_count_from_opening())._expiry()
                elif not child.scheduled_date:
                    record = child.record_id._pan_records().get(child.record_id.res_id)
                    if record is not None:
                        child.write(
                            child.configuration_step_id._pan_plan(
                                record, now, waits=False
                            )
                        )
                        started |= child
            elif listens == event or (event == "bounce" and listens in MAIL_EVENTS):
                child._reject(child.configuration_step_id._pan_happened_text(event))
        started._trigger_activities()

    # OCA's names for what happened, called by its tracking and by the traces.

    def _set_mail_open(self):
        if self.env.context.get("pan_automatic_answer"):
            return
        steps = self.exists()
        steps.filtered(
            lambda s: not s.mail_opened_on
        ).mail_opened_on = fields.Datetime.now()
        steps.filtered(
            lambda s: s.mail_status not in ("open", "reply")
        ).mail_status = "open"
        steps._pan_on_event("open")

    def _set_mail_clicked(self):
        steps = self.exists()
        steps.filtered(
            lambda s: not s.mail_clicked_on
        ).mail_clicked_on = fields.Datetime.now()
        steps._pan_on_event("click")

    def _set_mail_reply(self):
        if self.env.context.get("pan_automatic_answer"):
            return
        steps = self.exists()
        steps.filtered(
            lambda s: not s.mail_replied_on
        ).mail_replied_on = fields.Datetime.now()
        steps.mail_status = "reply"
        steps._pan_on_event("reply")

    def _set_mail_bounced(self):
        steps = self.exists()
        steps.mail_status = "bounce"
        steps._pan_on_event("bounce")

    def _pan_confirm(self):
        """The button on the page of the confirm link in this activity's mail. Who gets
        there opened the mail and clicked in it, as Odoo counts a click on a link."""
        steps = self.exists()
        new = steps.filtered(lambda s: not s.pan_confirmed_on)
        new.pan_confirmed_on = fields.Datetime.now()
        new.pan_trace_ids.set_opened()
        new.pan_trace_ids.set_clicked()
        cleaned_up = new.filtered(lambda s: not s.pan_trace_ids)
        cleaned_up._set_mail_open()
        cleaned_up._set_mail_clicked()
        steps._pan_on_event("confirm")

    def _set_activity_done(self):
        super()._set_activity_done()
        self._pan_on_event("done")

    def _set_activity_cancel(self):
        super()._set_activity_cancel()
        self._pan_on_event("cancel")

    def _activate(self):
        """OCA starts what waits here; _pan_on_event does that with our dates."""

    def _get_step_actions(self):
        if (
            self.step_type
            in self.env["automation.configuration"]._pan_mailing_step_types()
        ):
            happened = self._pan_happened() if self.state == "done" else {}
            bounced = "bounce" in happened
            return [
                self._pan_mark(
                    "paper-plane-o", self.env._("Sent"), self.state == "done"
                ),
                self._pan_mark(
                    "envelope-open-o", self.env._("Opened"), "open" in happened
                ),
                self._pan_mark(
                    "hand-pointer-o", self.env._("Clicked"), "click" in happened
                ),
                self._pan_mark("reply", self.env._("Replied"), "reply" in happened),
                self._pan_mark(
                    "exclamation-circle", self.env._("Bounced"), bounced, "text-danger"
                ),
            ]
        return super()._get_step_actions()

    @api.model
    def _pan_mark(self, icon, name, done, color="text-success"):
        return {"icon": f"fa fa-{icon}", "name": name, "done": done, "color": color}

    @api.model
    def _pan_opt_out_types(self):
        """The activities somebody who unsubscribed does not get."""
        return ["mail", *self.env["automation.configuration"]._pan_mailing_step_types()]
