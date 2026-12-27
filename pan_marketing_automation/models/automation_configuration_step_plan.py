# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools.safe_eval import safe_eval

# trigger: (what has to happen to the activity before, does it wait for that or
# run because it did not happen)
EVENTS = {
    "mail_open": ("open", True),
    "mail_not_open": ("open", False),
    "mail_reply": ("reply", True),
    "mail_not_reply": ("reply", False),
    "mail_click": ("click", True),
    "mail_not_clicked": ("click", False),
    "mail_bounce": ("bounce", True),
    "mail_confirm": ("confirm", True),
    "mail_not_confirm": ("confirm", False),
    "activity_done": ("done", True),
    "activity_cancel": ("cancel", True),
    "activity_not_done": ("done", False),
}


class AutomationConfigurationStep(models.Model):
    """When an activity runs, and for whom."""

    _inherit = "automation.configuration.step"

    @api.model
    def _pan_events(self):
        """What each trigger listens to. For other modules with a channel of their own."""
        return EVENTS

    def _pan_waits(self):
        """The activity waits for something the recipient does."""
        self.ensure_one()
        return self._pan_events().get(self.trigger_type, (None, False))[1]

    # ------------------------------------------------------------
    # The date
    # ------------------------------------------------------------

    def _pan_delta(self):
        return relativedelta(**{self.trigger_interval_type: self.trigger_interval})

    def _pan_timezone(self):
        return self.sudo().configuration_id._pan_timezone()

    def _pan_record_date(self, record):
        """The record's date in UTC. A date without a time is that day in the company's
        time zone. None when the campaign's responsible may not read it: when an activity
        runs, and whether it does, would tell."""
        step = self.sudo()
        name = step.trigger_date_field_id.name
        if not name:
            return False
        mine = record.with_env(step.configuration_id._pan_env())
        if not mine._has_field_access(mine._fields[name], "read"):
            return None
        if not mine.has_access("read"):
            return None
        value = record.sudo()[name]
        if not value:
            return False
        if isinstance(value, datetime):
            return value
        local = self._pan_timezone().localize(datetime.combine(value, time.min))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def _pan_closed_date(self):
        """In words: the responsible may read the records, but not this date on them."""
        name = self.trigger_date_kind == "date" and self.trigger_date_field_id.name
        env = self.configuration_id._pan_env()
        Model = env.get(self.configuration_id.sudo().model)
        field = Model._fields.get(name) if Model is not None and name else None
        if field is None or Model._has_field_access(field, "read"):
            return False
        return self.env._(
            'The responsible, %(user)s, may not read "%(field)s".',
            user=env.user.name,
            field=field._description_string(self.env),
        )

    def _pan_shift(self, date):
        """The date plus the delay, by the calendar of the company: a day before 00:00
        stays 00:00 when the clocks change."""
        zone = self._pan_timezone()
        local = pytz.utc.localize(date).astimezone(zone).replace(tzinfo=None)
        moved = zone.localize(local + self._pan_delta())
        return moved.astimezone(pytz.utc).replace(tzinfo=None)

    def _pan_plan(self, record, base, waits=None):
        """The values of a participant's activity.

        :param base: the moment the delay counts from
        :param waits: False when what it waits for has happened
        """
        self.ensure_one()
        step = self.sudo()
        waits = step._pan_waits() if waits is None else waits
        vals = {"pan_record_date": False, "do_not_wait": False}
        if waits:
            return {
                **vals,
                "scheduled_date": False,
                "expiry_date": step._pan_expiry(base),
            }
        date = base + step._pan_delta()
        if step._pan_closed_date():  # due, so that it waits and the campaign says why
            return {
                **vals,
                "scheduled_date": fields.Datetime.now(),
                "expiry_date": False,
            }
        if step.trigger_date_kind == "date":
            value = step._pan_record_date(record)
            vals["pan_record_date"] = value or False
            date = value and step._pan_shift(value)
            reason = False
            if value is None:
                reason = self.env._("The campaign's responsible may not read the date")
            elif not date:
                reason = self.env._("The record has no date")
            elif date < fields.Datetime.now() - timedelta(days=1):
                reason = self.env._("The date has passed")
            if reason:
                return {
                    **vals,
                    **self._pan_rejection(reason),
                    "scheduled_date": date or False,
                }
        start = step._pan_first_moment(date)
        expiry = step._pan_open_expiry(start, step._pan_expiry(start))
        return {**vals, "scheduled_date": date, "expiry_date": expiry}

    @api.model
    def _pan_rejection(self, reason):
        return {
            "state": "rejected",
            "pan_reason": reason,
            "processed_on": fields.Datetime.now(),
        }

    def _pan_expiry(self, date):
        if not self.expiry or not self.expiry_interval:
            return False
        return date + relativedelta(**{self.expiry_interval_type: self.expiry_interval})

    def _get_trigger_interval_hours(self):
        hours = {"weeks": 7 * 24, "months": 30 * 24}.get(self.trigger_interval_type)
        return (
            self.trigger_interval * hours
            if hours
            else super()._get_trigger_interval_hours()
        )

    # OCA's own calls, answered by the plan above.

    def _get_record_activity_scheduled_date(self, record, force=False):
        plan = self._pan_plan(
            record, fields.Datetime.now(), waits=False if force else None
        )
        return plan["scheduled_date"]

    def _create_record_activity_vals(self, record, **kwargs):
        return {
            "configuration_step_id": self.id,
            **self._pan_plan(record, fields.Datetime.now()),
            **kwargs,
        }

    # ------------------------------------------------------------
    # What follows an activity
    # ------------------------------------------------------------

    def _pan_plan_after(self, record, base, happened):
        """Plan this activity after one that has been done.

        :param dict happened: what the recipient did with that one, and when
        """
        self.ensure_one()
        event, waits = self._pan_events().get(self.trigger_type, (None, False))
        if event is None:
            return self._pan_plan(record, base)
        if waits and f"{event}_elsewhere" in happened:
            return {
                **self._pan_rejection(self._pan_happened_text(f"{event}_elsewhere")),
                "scheduled_date": False,
            }
        if waits and event in happened:
            return self._pan_plan(record, happened[event], waits=False)
        if "bounce" in happened:
            return {
                **self._pan_rejection(self._pan_happened_text("bounce")),
                "scheduled_date": False,
            }
        if not waits and event in happened:
            return {
                **self._pan_rejection(self._pan_happened_text(event)),
                "scheduled_date": False,
            }
        return self._pan_plan(record, base)

    def _pan_happened_text(self, event):
        """Why this activity does not run, by what happened to the one before it."""
        return {
            "open": self.env._("The mail was opened"),
            "click": self.env._("The mail was clicked"),
            "reply": self.env._("The mail was replied to"),
            "bounce": self.env._("The mail bounced"),
            "confirm": self.env._("The address was confirmed"),
            "confirm_elsewhere": self.env._("Confirmed in another mail"),
            "done": self.env._("The activity was done"),
            "cancel": self.env._("The activity was cancelled"),
        }.get(event, event)

    # ------------------------------------------------------------
    # The filter
    # ------------------------------------------------------------

    def _pan_own_filter(self):
        context = self.configuration_id._get_eval_context()
        return Domain(safe_eval(self.domain or "[]", context))

    def _pan_waits_for(self):
        """In words, what is wrong for everybody: a value that is not filled in, in any
        filter that counts here, or the date. It waits for that and rejects nobody."""
        campaign = self.configuration_id
        step = self
        while step:
            if problem := campaign._pan_unfilled(step._pan_own_filter):
                return problem
            if not step.apply_parent_domain:
                break
            step = step.parent_id
        else:
            if problem := campaign._pan_audience_problem():
                return problem
        return self._pan_closed_date()

    def _pan_domain(self, env):
        """Whom this activity is for, for the campaign's responsible (``env``)."""
        self.ensure_one()
        step = self.with_env(env).sudo()
        campaign = step.configuration_id
        domain = step._pan_own_filter()
        if not step.apply_parent_domain:
            Model = env[campaign.model]
            domain &= campaign._pan_archived_domain(Model)
            return domain & campaign._pan_company_domain(Model)
        if step.parent_id:
            return domain & step.parent_id._pan_domain(env)
        return domain & campaign._pan_domain(env)
