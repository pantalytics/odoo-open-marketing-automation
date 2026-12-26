# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging
from datetime import timedelta

from odoo import api, fields, models, modules
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.orm.domains import DomainAnd, DomainCondition, DomainOr
from odoo.tools import SQL
from odoo.tools.safe_eval import safe_eval

from .automation_record_step_engine import CONFLICTS

_logger = logging.getLogger(__name__)

INTAKE_BATCH = 500
CONTACT = "mailing.contact"
LISTS = ("list_ids", "subscription_ids.list_id")  # how a filter names a list


class AutomationConfiguration(models.Model):
    """Who gets in, who leaves by itself, and Update participants."""

    _inherit = "automation.configuration"

    pan_all_contacts = fields.Boolean(
        "All Contacts", compute="_compute_pan_all_contacts", store=True, readonly=False
    )
    pan_only_new = fields.Boolean(
        "Only New",
        help="Who joined a list, or was created, after the first Start.",
    )
    pan_started_on = fields.Datetime("First Start", copy=False, readonly=True)
    pan_audience_count = fields.Integer(
        "Records to Add", compute="_compute_pan_audience_count"
    )
    pan_outdated_count = fields.Integer(
        "Participants to Update",
        compute="_compute_pan_outdated_count",
        help="Participants who are past an activity that was added later.",
    )

    @api.constrains("field_id")
    def _check_pan_field(self):
        for campaign in self:
            if campaign.field_id and not campaign.field_id.sudo().store:
                raise ValidationError(
                    self.env._(
                        '"%s" is not stored, it cannot keep the participants unique.',
                        campaign.field_id.sudo().field_description,
                    )
                )

    @api.constrains("model_id", "pan_mailing_list_ids")
    def _check_pan_lists(self):
        for campaign in self:
            if campaign.pan_mailing_list_ids and campaign.model != CONTACT:
                raise ValidationError(
                    self.env._("Mailing lists go with the target Mailing Contact.")
                )

    @api.depends("model_id", "pan_mailing_list_ids")
    def _compute_pan_all_contacts(self):
        """Ticked by a person, for a campaign without lists only: losing its last list
        does not make a campaign one for everybody."""
        for campaign in self:
            campaign.pan_all_contacts = (
                campaign.pan_all_contacts
                and campaign.model == CONTACT
                and not campaign.pan_mailing_list_ids
            )

    @api.depends(lambda self: (*self._pan_audience_fields(), "state"))
    def _compute_pan_audience_count(self):
        for campaign in self:
            campaign.pan_audience_count = 0
            if not campaign.model_id:
                continue
            try:
                with self.env.cr.savepoint(flush=False):
                    query = campaign._pan_candidates()
                    [(count,)] = self.env.execute_query(
                        SQL("SELECT COUNT(*) FROM (%s) AS candidate", query)
                    )
                    campaign.pan_audience_count = count
            except Exception as error:  # a filter somebody is still writing
                _logger.info("No count for campaign %s: %s", campaign.id, error)

    # ------------------------------------------------------------
    # The audience
    # ------------------------------------------------------------

    @api.model
    def _pan_audience_fields(self):
        """What decides who gets in."""
        return [
            "model_id",
            "pan_mailing_list_ids",
            "pan_all_contacts",
            "pan_only_new",
            "editable_domain",
            "filter_id",
            "field_id",
            "company_id",
        ]

    def _pan_domain(self, env, joining=False):
        """Whom the campaign is for: its lists and its filter, for records of its company
        or of no company.

        :param joining: who gets in now. Without it also who opted out or was there before
            Start: they stay in when they are.
        """
        self.ensure_one()
        campaign = self.with_env(env).sudo()
        domain = campaign._pan_company_domain(env[campaign.model])
        domain &= campaign._pan_filter()
        start = campaign.pan_started_on or fields.Datetime.now()
        if campaign.pan_mailing_list_ids:
            member = Domain("list_id", "in", campaign.pan_mailing_list_ids.ids)
            if joining:
                member &= Domain("opt_out", "=", False)
            if joining and campaign.pan_only_new:
                member &= Domain("create_date", ">=", start)
            return domain & Domain("subscription_ids", "any", member)
        if not campaign._pan_has_audience():
            return Domain.FALSE
        if joining and campaign.pan_only_new:
            domain &= Domain("create_date", ">=", start)
        return domain

    def _pan_filter(self):
        return Domain(safe_eval(self.domain or "[]", self._get_eval_context()))

    def _pan_has_audience(self):
        """Nothing chosen is nobody. A filter can name the list as well."""
        return (
            self.model != CONTACT
            or bool(self.pan_mailing_list_ids)
            or self.pan_all_contacts
            or self._pan_names_list(self._pan_filter())
        )

    def _pan_names_list(self, domain):
        """Only members of a list fit this filter."""
        if isinstance(domain, DomainAnd):
            return any(map(self._pan_names_list, domain.children))
        if isinstance(domain, DomainOr):
            return all(map(self._pan_names_list, domain.children))
        return (
            isinstance(domain, DomainCondition)
            and domain.field_expr in LISTS
            and domain.operator in ("in", "=", "any", "ilike", "like", "=ilike")
            and bool(domain.value)
        )

    def _pan_check_audience(self):
        if not self._pan_has_audience():
            raise UserError(self.env._("Choose a mailing list, or All Contacts."))

    def _pan_check_keeps_list(self):
        for campaign in self:
            if not campaign.pan_mailing_list_ids:
                raise UserError(
                    self.env._(
                        "A running campaign keeps a mailing list. Stop it first."
                    )
                )

    def pan_count_extra(self, vals):
        """How many more get in when a running campaign is saved with these values."""
        self.ensure_one()
        self.check_access("write")
        if not self._pan_is_running() or not {*self._pan_audience_fields()} & {*vals}:
            return 0
        try:
            with self.env.cr.savepoint(flush=False):
                changed = self.new(vals, origin=self)
                wider = changed._pan_candidates()
                changed.invalidate_recordset(flush=False)
                [(count,)] = self.env.execute_query(
                    SQL(
                        "SELECT COUNT(*) FROM ((%s) EXCEPT (%s)) AS extra",
                        wider,
                        self._pan_candidates(),
                    )
                )
                return count
        except Exception as error:  # saving says what is wrong
            _logger.info("No count for campaign %s: %s", self.id, error)
            return 0

    def _pan_company_domain(self, Model):
        if self.company_id and "company_id" in Model._fields:
            return Domain("company_id", "in", [self.company_id.id, False])
        return Domain.TRUE

    def _pan_unique_sql(self, Model, alias, query):
        """The value of the unique field, as two records are compared by it: an email
        address in another spelling is the same one, and nothing is not a value."""
        field = self.field_id.sudo()
        name = field.name
        if (
            name == getattr(Model, "_primary_email", None)
            and "email_normalized" in Model._fields
        ):
            name = "email_normalized"
        sql = Model.sudo()._field_to_sql(alias, name, query)
        if Model._fields[name].type in ("char", "text"):
            return SQL("NULLIF(LOWER(BTRIM(%s)), '')", sql)
        return SQL("(%s)::text", sql)

    def _pan_candidates(self, limit=None):
        """SQL for the records that fit and are not in yet."""
        self.ensure_one()
        env = self._pan_env()
        campaign_id = self._origin.id or 0
        Model = env[self.model_id.sudo().model]
        self.env["automation.record"].flush_model()
        query = Model._search(self._pan_domain(env, joining=True))
        alias = query.table
        record = SQL.identifier(alias, "id")
        participant = SQL(
            "participant.configuration_id = %s AND participant.model = %s"
            " AND participant.is_test IS NOT TRUE",
            campaign_id,
            Model._name,
        )
        query.add_where(
            SQL(
                "NOT EXISTS (SELECT 1 FROM automation_record participant"
                " WHERE %s AND participant.res_id = %s)",
                participant,
                record,
            )
        )
        query.limit = limit
        if not self.field_id:
            query.order = record
            return query.select(record)
        value = self._pan_unique_sql(Model, alias, query)
        query.add_where(
            SQL(
                "NOT EXISTS (SELECT 1 FROM automation_record participant"
                " JOIN %s known ON known.id = participant.res_id"
                " WHERE %s AND %s = %s)",
                SQL.identifier(Model._table),
                participant,
                self._pan_unique_sql(Model, "known", query),
                value,
            )
        )
        one_of = SQL("COALESCE(%s, '/' || %s)", value, record)
        query.order = SQL("%s, %s", one_of, record)
        return query.select(SQL("DISTINCT ON (%s) %s", one_of, record))

    def _get_automation_records_to_create(self, limit=None):
        rows = self.env.execute_query(self._pan_candidates(limit=limit))
        return self.env[self.model_id.sudo().model].browse(row[0] for row in rows)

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

    def _pan_guarded(self, method, *args):
        """Run one campaign's part of a job. When it fails, the campaign shows why and
        the others go on."""
        self.ensure_one()
        campaign = self
        try:
            with self.env.cr.savepoint():
                result = method(*args)
                if campaign.pan_error:
                    campaign.pan_error = False
                return result
        except CONFLICTS:
            # Somebody changed the same rows. No error of the campaign: the next run does it.
            _logger.info("Campaign %s met another transaction", campaign.id)
            if not modules.module.current_test:
                self.env.cr.rollback()
            Step = self.env["automation.record.step"]
            Step._pan_trigger_cron([fields.Datetime.now() + timedelta(minutes=1)])
        except Exception as error:
            _logger.warning(
                "Campaign %s stopped on an error", campaign.id, exc_info=True
            )
            self.env["automation.record.step"]._pan_rollback_if_broken()
            campaign.pan_error = str(error) or repr(error)
        return None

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

    def _pan_leaves_archived(self, env, domain=None):
        """An archived record leaves, unless the filter asks for archived ones."""
        Model = env[self.sudo().model]
        active = Model._fields.get(Model._active_name) if Model._active_name else None
        if active is None or not active.store or active.name != "active":
            return False
        domain = self._pan_domain(env) if domain is None else domain
        return all(c.field_expr != "active" for c in domain.iter_conditions())

    def _pan_refresh_dates(self):
        """Work the dates out again for activities on a date of the record."""
        self.ensure_one()
        for step in self.automation_step_ids:
            if step.trigger_date_kind != "date":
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

    # ------------------------------------------------------------
    # Update participants
    # ------------------------------------------------------------

    def _pan_outdated_sql(self, step):
        """SQL for who is past the point where this activity comes: the participant and
        the activity it follows."""
        fits = SQL(
            "r.configuration_id = %s AND r.is_test IS NOT TRUE AND r.pan_end_reason IS NULL"
            " AND r.is_orphan_record IS NOT TRUE AND NOT EXISTS (SELECT 1"
            " FROM automation_record_step had WHERE had.record_id = r.id"
            " AND had.configuration_step_id = %s)",
            self.id,
            step.id,
        )
        if not step.parent_id:
            return SQL(
                "SELECT r.id, NULL::integer FROM automation_record r WHERE %s", fits
            )
        went_on = SQL("before.state = 'done'")
        if step.trigger_type == "after_step":
            went_on = SQL("(before.state = 'done' OR before.pan_not_sent)")
        return SQL(
            "SELECT r.id, before.id FROM automation_record_step before"
            " JOIN automation_record r ON r.id = before.record_id"
            " WHERE before.configuration_step_id = %s AND %s AND %s",
            step.parent_id.id,
            went_on,
            fits,
        )

    @api.depends("automation_step_ids")
    def _compute_pan_outdated_count(self):
        self.env.flush_all()
        for campaign in self:
            campaign.pan_outdated_count = 0
            parts = [
                campaign._origin._pan_outdated_sql(step)
                for step in campaign._origin.sudo().automation_step_ids
            ]
            if parts:
                [(count,)] = self.env.execute_query(
                    SQL(
                        "SELECT COUNT(DISTINCT outdated.participant_id)"
                        " FROM (%s) AS outdated (participant_id, before_id)",
                        SQL(" UNION ALL ").join(parts),
                    )
                )
                campaign.pan_outdated_count = count

    def update_participants(self):
        """Plan the activities that were added later for who is past that point. The time
        counts from what they follow, not from now. Returns the activities planned."""
        self.ensure_one()
        self.check_access("write")
        campaign = self.sudo()
        Step = campaign.env["automation.record.step"]
        added = Step
        for step in campaign.automation_step_ids.sorted("parent_position"):
            self.env.flush_all()
            rows = self.env.execute_query(campaign._pan_outdated_sql(step))
            if not rows:
                continue
            if step.parent_id:
                added |= Step.browse(row[1] for row in rows)._pan_create_children(step)
                continue
            participants = campaign.env["automation.record"].browse(
                row[0] for row in rows
            )
            records = participants._pan_records()
            added |= Step.create(
                [
                    {
                        "record_id": participant.id,
                        "configuration_step_id": step.id,
                        **step._pan_plan(
                            records[participant.res_id], participant.create_date
                        ),
                    }
                    for participant in participants
                    if participant.res_id in records
                ]
            )
        added._trigger_activities()
        self.invalidate_recordset(["pan_outdated_count"])
        return added
