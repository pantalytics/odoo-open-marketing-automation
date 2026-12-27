# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain


class AutomationConfiguration(models.Model):
    """Sending hours: what goes to the recipient leaves between two times of the day.

    An activity keeps the date it is due on. The job leaves it alone outside the hours and
    wakes up when they begin, so other hours count from the next run."""

    _inherit = "automation.configuration"

    pan_send_hours = fields.Boolean(
        "Sending Hours",
        help="Emails and text messages go out within these hours only.",
    )
    pan_send_from = fields.Float("Send From", default=8.0)
    pan_send_to = fields.Float("Send To", default=18.0)
    pan_send_working_days = fields.Boolean(
        "Working Days Only", help="Monday to Friday. Holidays are not looked at."
    )
    pan_send_timezone = fields.Char("Time Zone", compute="_compute_pan_send_timezone")

    @api.model
    def _pan_hours_fields(self):
        return [
            "pan_send_hours",
            "pan_send_from",
            "pan_send_to",
            "pan_send_working_days",
        ]

    @api.depends("company_id", "pan_user_id")
    def _compute_pan_send_timezone(self):
        for campaign in self:
            campaign.pan_send_timezone = campaign._pan_timezone().zone

    @api.constrains("pan_send_hours", "pan_send_from", "pan_send_to")
    def _check_pan_send_hours(self):
        for campaign in self.filtered("pan_send_hours"):
            start, end = campaign._pan_send_minutes()
            if not 0 <= start < end <= 24 * 60:
                raise ValidationError(
                    self.env._(
                        "Sending hours begin before they end, between 00:00 and 24:00."
                    )
                )

    def write(self, vals):
        result = super().write(vals)
        if {*self._pan_hours_fields(), "company_id"} & set(vals) and any(
            campaign._pan_is_running() for campaign in self
        ):
            self.env["automation.record.step"]._pan_trigger_cron()
        return result

    def _pan_timezone(self):
        campaign = self.sudo()
        company = (
            campaign.company_id or campaign.pan_user_id.company_id or self.env.company
        )
        name = company.partner_id.tz or campaign.pan_user_id.tz
        return pytz.timezone(name if name in pytz.all_timezones_set else "UTC")

    def _pan_send_minutes(self):
        return round(self.pan_send_from * 60), round(self.pan_send_to * 60)

    def _pan_send_moment(self, date):
        """The first moment from ``date`` on that a mail may go out: that date, or when
        the hours begin. By the clock of the company, whatever summer time does to it."""
        self.ensure_one()
        campaign = self.sudo()
        if not campaign.pan_send_hours:
            return date
        zone = campaign._pan_timezone()
        local = pytz.utc.localize(date).astimezone(zone).replace(tzinfo=None)
        today = local.replace(hour=0, minute=0, second=0, microsecond=0)
        for days in range(8):  # a weekend, and a day whose hours the clock skips
            day = today + timedelta(days=days)
            if campaign.pan_send_working_days and day.weekday() >= 5:
                continue
            start, end = (
                zone.localize(day + timedelta(minutes=minutes))
                .astimezone(pytz.utc)
                .replace(tzinfo=None)
                for minutes in campaign._pan_send_minutes()
            )
            moment = max(start, date)
            if moment < end:
                return moment
        return date

    @api.model
    def _pan_held_steps(self):
        """The activities of running campaigns that are outside their hours now."""
        self.invalidate_model(self._pan_hours_fields())  # somebody can change them
        campaigns = self.search(
            [("pan_send_hours", "=", True), ("state", "in", ["periodic", "ondemand"])]
        )
        return campaigns.automation_step_ids._pan_held()


class AutomationConfigurationStep(models.Model):
    _inherit = "automation.configuration.step"

    def _pan_held(self):
        """Of these activities, those that send and may not do so now."""
        now = fields.Datetime.now()
        return self.filtered(lambda step: step._pan_first_moment(now) > now)

    def _pan_first_moment(self, date):
        """When this activity can run that is due on ``date``."""
        self.ensure_one()
        if (
            self.step_type
            not in self.env["automation.record.step"]._pan_opt_out_types()
        ):
            return date
        return self.configuration_id._pan_send_moment(date)


class AutomationRecordStep(models.Model):
    _inherit = "automation.record.step"

    pan_by_hand = fields.Boolean(
        "By Hand",
        readonly=True,
        help="Somebody asked for it now: it does not wait for the sending hours.",
    )

    @api.model
    def _pan_not_held_domain(self, held):
        """Leave out these activities of campaigns, except what a person asked for."""
        if not held:
            return Domain.TRUE
        return Domain("configuration_step_id", "not in", held.ids) | Domain(
            "pan_by_hand", "=", True
        )

    @api.model
    def _pan_wake_at_opening(self, held, woken):
        """Wake the job when the hours begin of each campaign that something waits for.
        Returns the campaigns looked at."""
        campaigns = held.configuration_id - woken
        if campaigns:
            now = fields.Datetime.now()
            waiting = self._read_group(
                self._pan_due_domain()
                & Domain("configuration_step_id", "in", held.ids)
                & Domain("configuration_id", "in", campaigns.ids),
                ["configuration_id"],
            )
            self._pan_trigger_cron(
                {campaign._pan_send_moment(now) for (campaign,) in waiting}
            )
        return campaigns

    def _pan_count_from_opening(self):
        """Of these activities whose time is up, those that never had a chance: they
        would have expired before the hours began. Their time counts from then.
        Returns those that have time left."""
        now = fields.Datetime.now()
        left = self.browse()
        for step in self:
            due, expiry = step.scheduled_date, step.expiry_date
            if not due or step.pan_by_hand or not step.configuration_step_id:
                continue
            start = step.configuration_step_id._pan_first_moment(due)
            if due < expiry <= start and start + (expiry - due) > now:
                step.expiry_date = start + (expiry - due)
                left |= step
        return left

    def _pan_expected(self):
        """When a planned activity runs, as far as is known now."""
        self.ensure_one()
        due = self.scheduled_date
        if (
            not due
            or self.is_test
            or self.pan_by_hand
            or not self.configuration_step_id
        ):
            return due
        soonest = max(due, fields.Datetime.now())
        moment = self.configuration_step_id._pan_first_moment(soonest)
        return moment if moment > soonest else due
