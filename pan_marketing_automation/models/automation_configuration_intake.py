# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging
from datetime import timedelta

from odoo import api, fields, models, modules
from odoo.fields import Domain
from odoo.tools import SQL

from .automation_record_step_engine import CONFLICTS

_logger = logging.getLogger(__name__)

INTAKE_BATCH = 500


class AutomationConfiguration(models.Model):
    """The job that takes records in, and lets those go that left by themselves."""

    _inherit = "automation.configuration"

    pan_error = fields.Text("Error", copy=False, readonly=True)
    pan_errors = fields.Json(
        copy=False, readonly=True, help="The error of each job and activity."
    )

    # ------------------------------------------------------------
    # Getting in
    # ------------------------------------------------------------

    @api.model
    def _pan_trigger_intake(self):
        self.env.ref("automation_oca.cron_configuration_run").sudo()._trigger()

    def run_automation(self, limit=None):
        self.ensure_one()
        self.check_access("write")
        if not self._pan_is_running():
            return self.env["automation.record"]
        self.sudo()._pan_check_audience()  # a value can be gone since Start
        participants = self._pan_take_in(
            self._get_automation_records_to_create(limit=limit)
        )
        participants.automation_step_ids._trigger_activities()
        return participants

    def _pan_take_in(self, records):
        steps = self.sudo().automation_direct_step_ids
        now = fields.Datetime.now()
        campaign = self.sudo()
        records = records.sudo()
        return campaign.env["automation.record"].create(
            [
                {
                    "res_id": record.id,
                    "model": record._name,
                    "configuration_id": campaign.id,
                    "automation_step_ids": [
                        fields.Command.create(
                            {
                                "configuration_step_id": step.id,
                                **step._pan_plan(record, now),
                            }
                        )
                        for step in steps
                    ],
                }
                for record in records
            ]
        )

    def cron_automation(self):
        """Every run: dates that moved, records that are gone, then the new ones, a
        batch per campaign in turn."""
        Step = self.env["automation.record.step"]
        campaigns = self.sudo().search([("state", "in", ["periodic", "ondemand"])])
        for campaign in campaigns:
            campaign._pan_guarded(campaign._pan_end_gone)
            campaign._pan_guarded(campaign._pan_refresh_dates)
        waiting = campaigns.filtered(lambda c: c.state == "periodic")
        Step._pan_commit(remaining=len(waiting))
        while waiting:
            for campaign in waiting:
                took = campaign._pan_guarded(campaign.run_automation, INTAKE_BATCH)
                full = took and len(took) == INTAKE_BATCH
                if not full:
                    waiting -= campaign
                if not Step._pan_commit(len(took or []) or 1, remaining=len(waiting)):
                    return

    def _pan_guarded(self, method, *args, step=None):
        """Run one campaign's part of a job, or one activity's (``step``). When it fails,
        the campaign shows why and the others go on."""
        self.ensure_one()
        key = f"step_{step.id}" if step else method.__name__
        try:
            with self.env.cr.savepoint():
                result = method(*args)
                self._pan_note_error(key)
                return result
        except CONFLICTS:
            # Somebody changed the same rows. No error of the campaign: the next run does it.
            _logger.info("Campaign %s met another transaction", self.id)
            if not modules.module.current_test:
                self.env.cr.rollback()
            Step = self.env["automation.record.step"]
            Step._pan_trigger_cron([fields.Datetime.now() + timedelta(minutes=1)])
        except Exception as error:
            _logger.warning("Campaign %s stopped on an error", self.id, exc_info=True)
            self.env["automation.record.step"]._pan_rollback_if_broken()
            text = str(error) or repr(error)
            self._pan_note_error(key, f"{step.name}: {text}" if step else text)
        return None

    def _pan_note_error(self, key, text=None):
        """Each job clears only its own error."""
        errors = dict(self.pan_errors or {})
        if errors.get(key) == (text or None):
            return
        errors.pop(key, None)
        if text:
            errors[key] = text
        shown = "\n".join(dict.fromkeys(errors.values()))
        self.write({"pan_errors": errors or False, "pan_error": shown or False})

    # ------------------------------------------------------------
    # Leaving, and dates that moved
    # ------------------------------------------------------------

    def _pan_end_gone(self):
        """End the participants whose record was deleted or archived."""
        self.ensure_one()
        env = self._pan_env()
        Model = env[self.model].sudo().with_context(active_test=False)
        running = [
            ("configuration_id", "=", self.id),
            ("state", "=", "run"),
            ("is_test", "=", False),
            ("res_id", "!=", False),
        ]
        Participant = self.env["automation.record"].sudo()
        self.env.flush_all()

        def gone(condition):
            return Participant.search(
                Domain(running)
                & Domain.custom(
                    to_sql=lambda model, alias, query: SQL(
                        "NOT EXISTS (SELECT 1 FROM %s target WHERE target.id = %s %s)",
                        SQL.identifier(Model._table),
                        SQL.identifier(alias, "res_id"),
                        condition,
                    )
                )
            )

        gone(SQL())._pan_end("deleted")
        if self._pan_leaves_archived(env):
            gone(SQL("AND target.active IS TRUE"))._pan_end("archived")

    @api.model
    def _pan_target_goes(self, models):
        """The app of these models is uninstalled: stop, and forget the records and tags.
        Another one can get the same id when the app is back."""
        campaigns = self.search([("model_id.model", "in", models)])
        running = campaigns.filtered(lambda c: c._pan_is_running())
        running.state = "done"
        Participant = self.env["automation.record"].sudo()
        Participant.search([("model", "in", models), ("state", "=", "run")])._pan_end(
            "deleted"
        )
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE automation_record SET res_id = NULL, is_orphan_record = TRUE"
            " WHERE model = ANY(%s)",
            [models],
        )
        self.env.cr.execute(
            "UPDATE automation_configuration_step SET pan_tag_ref = NULL"
            " WHERE SPLIT_PART(pan_tag_ref, ',', 1) = ANY(%s)",
            [models],
        )
        self.env.invalidate_all()

    def _pan_leaves_archived(self, env, domain=None):
        """An archived record leaves, unless the campaign includes archived ones or its
        filter asks for them: both are a condition on Active."""
        if not self._pan_archives(env[self.sudo().model]):
            return False
        domain = self._pan_domain(env) if domain is None else domain
        return all(c.field_expr != "active" for c in domain.iter_conditions())

    def _pan_refresh_dates(self):
        """Work the dates out again for activities on a date of the record."""
        self.ensure_one()
        for step in self.automation_step_ids:
            closed = step._pan_closed_date()
            if not closed and f"date_{step.id}" in (self.pan_errors or {}):
                # Perhaps none of them is due now, with the date they get below.
                self._pan_note_error(f"step_{step.id}")
            self._pan_note_error(f"date_{step.id}", closed and f"{step.name}: {closed}")
            if closed or step.trigger_date_kind != "date":
                continue
            planned = self.env["automation.record.step"].search(
                [
                    ("configuration_step_id", "=", step.id),
                    ("state", "=", "scheduled"),
                    ("scheduled_date", "!=", False),
                    ("is_test", "=", False),
                ]
            )
            moved = planned._pan_replan()
            moved._trigger_activities()
