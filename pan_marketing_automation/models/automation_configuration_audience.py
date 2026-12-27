# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.orm.domains import DomainAnd, DomainCondition, DomainNot, DomainOr
from odoo.tools import SQL
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)

CONTACT = "mailing.contact"
LEAD = "crm.lead"
LISTS = ("list_ids", "subscription_ids.list_id")  # how a filter names a list
MEMBER = ("in", "=", "any", "ilike", "like", "=ilike")


class AutomationConfiguration(models.Model):
    """Who the campaign is for, and Update participants."""

    _inherit = "automation.configuration"

    # Without its filter a campaign would be for everybody.
    filter_id = fields.Many2one(ondelete="restrict")
    pan_all_contacts = fields.Boolean(
        "All Contacts", compute="_compute_pan_all_contacts", store=True, readonly=False
    )
    pan_only_new = fields.Boolean(
        "Only New",
        help="Who joined a list, or was created, after the first Start.",
    )
    pan_known_contact = fields.Boolean(
        "Known Contacts",
        help="Whose contact was there an hour or more before the lead.",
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

    pan_target_problem = fields.Char(
        "Uninstalled Target", compute="_compute_pan_target_problem"
    )

    @api.depends("model_id")
    @api.depends_context("lang")
    def _compute_pan_target_problem(self):
        for campaign in self:
            target = campaign.model_id.sudo()
            campaign.pan_target_problem = (
                self.env._("%s is not installed any more.", target.name)
                if target and target.model not in self.env
                else False
            )

    def _pan_check_target(self):
        if self.pan_target_problem:
            raise UserError(self.pan_target_problem)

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
    @api.depends_context("uid")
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
            "pan_known_contact",
            "editable_domain",
            "filter_id",
            "pan_include_archived",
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
        domain &= campaign._pan_archived_domain(env[campaign.model])
        domain &= campaign._pan_filter()
        if joining and campaign.pan_known_contact and campaign.model == LEAD:
            domain &= Domain.custom(to_sql=self._pan_known_contact_sql)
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

    def _pan_can_get_in(self, env):
        """Who fits and is not in yet, as the job takes them: of two with the same unique
        value one gets in."""
        candidates = self._pan_candidates(env=env)
        return Domain.custom(
            to_sql=lambda model, alias, query: SQL(
                "%s IN (%s)", SQL.identifier(alias, "id"), candidates
            )
        )

    def _pan_matching_domain(self, env):
        """The records in the campaign, whoever joined how, and those that can get in."""
        self.env["automation.record"].flush_model()
        participant = Domain.custom(
            to_sql=lambda model, alias, query: SQL(
                "EXISTS (SELECT 1 FROM automation_record p WHERE p.res_id = %s"
                " AND p.model = %s AND p.configuration_id = %s"
                " AND p.is_test IS NOT TRUE AND p.pan_end_reason IS NULL)",
                SQL.identifier(alias, "id"),
                model._name,
                self._origin.id or 0,
            )
        )
        return self._pan_can_get_in(env) | participant

    @staticmethod
    def _pan_known_contact_sql(model, alias, query):
        """A contact made for the lead, or later when it was converted, is a new one. A
        filter cannot say this: it compares a field with a value, not with another field."""
        return SQL(
            "EXISTS (SELECT 1 FROM res_partner known WHERE known.id = %s"
            " AND known.create_date <= %s - INTERVAL '1 hour')",
            SQL.identifier(alias, "partner_id"),
            SQL.identifier(alias, "create_date"),
        )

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
            and domain.operator in MEMBER
            and bool(domain.value)
        )

    def _pan_lists(self):
        """The lists whose opt-outs count: the campaign's, and those its filter names."""
        campaign = self.sudo().with_context(active_test=False)
        lists = campaign.pan_mailing_list_ids
        conditions = (
            campaign._pan_filter().iter_conditions()
            if campaign.model == CONTACT
            else ()
        )
        for condition in conditions:
            if self._pan_names_list(condition):
                name, value = "display_name", condition.value
                if condition.operator == "any":
                    lists |= lists.search(Domain(value))
                    continue
                values = [value] if isinstance(value, (int, str)) else [*value]
                if all(isinstance(item, int) for item in values):
                    name = "id"
                lists |= lists.search([(name, condition.operator, value)])
        return lists

    def _pan_check_audience(self):
        if not self._pan_has_audience():
            raise UserError(self.env._("Choose a mailing list, or All Contacts."))
        if problem := self._pan_unfilled(self._pan_filter):
            raise UserError(problem)

    def _pan_unfilled(self, get_filter):
        """What is not filled in yet in a filter of this campaign, in words."""
        try:
            empty = self._pan_empty_condition(get_filter())
        except Exception:  # what is wrong with it is said when it is tried
            return False
        return empty and self.env._(
            'Fill in "%s" in the filter.', self._pan_path_label(empty.field_expr)
        )

    def _pan_empty_condition(self, domain, negated=False):
        """The condition whose value is not filled in. It leaves nobody or everybody. Next
        to an OR one that leaves nobody does no harm."""
        if isinstance(domain, DomainNot):
            return self._pan_empty_condition(domain.child, not negated)
        if isinstance(domain, (DomainAnd, DomainOr)):
            empty = [
                self._pan_empty_condition(child, negated) for child in domain.children
            ]
            if isinstance(domain, DomainOr) == negated or all(empty):
                return next(filter(None, empty), None)
            nobody = "not in" if negated else "in"
            return next((x for x in empty if x and x.operator != nobody), None)
        if not isinstance(domain, DomainCondition):
            return None
        operator, value = domain.operator, domain.value
        # 0 is a value. "Starts with" nothing is saved as "%".
        nothing = value is False or (
            isinstance(value, str) and not value.strip().strip("%")
        )
        if operator in ("in", "not in", "child_of", "parent_of"):
            unfilled = isinstance(value, (list, tuple, set)) and not value
        elif operator.endswith("like") or operator in ("=?", "<", ">", "<=", ">="):
            unfilled = nothing
        elif operator in ("=", "!="):  # with False or "" it is "is (not) set"
            unfilled = nothing and value not in (False, "")
            unfilled = unfilled and (operator == "!=") != negated
        elif operator in ("any", "not any") and isinstance(value, (list, Domain)):
            inner = Domain(value)
            unfilled = inner.is_true() or self._pan_empty_condition(inner)
        else:
            unfilled = False
        return domain if unfilled else None

    def _pan_path_label(self, path):
        """The name on the screen of the last field of a path."""
        Model, label = self.env[self.model], path
        for name in path.split("."):
            field = Model._fields.get(name) if Model is not None else None
            if field is None:
                break
            label = field._description_string(self.env)
            Model = self.env[field.comodel_name] if field.relational else None
        return label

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

    def _pan_candidates(self, limit=None, env=None):
        """SQL for the records that fit and are not in yet."""
        self.ensure_one()
        env = env or self._pan_env()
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
        if self._pan_archives(Model):  # not the archived one of two
            active = SQL.identifier(alias, "active")
            query.order = SQL("%s, %s IS NOT TRUE, %s", one_of, active, record)
        return query.select(SQL("DISTINCT ON (%s) %s", one_of, record))

    def _get_automation_records_to_create(self, limit=None):
        rows = self.env.execute_query(self._pan_candidates(limit=limit))
        return self.env[self.model_id.sudo().model].browse(row[0] for row in rows)

    # ------------------------------------------------------------
    # Update participants
    # ------------------------------------------------------------

    def _pan_outdated_sql(self, step):
        """SQL for who is past the point where this activity comes: the participant and
        the activity it follows. Of records the responsible may read."""
        fits = SQL(
            "r.configuration_id = %s AND r.is_test IS NOT TRUE AND r.pan_end_reason IS NULL"
            " AND r.is_orphan_record IS NOT TRUE AND %s AND NOT EXISTS (SELECT 1"
            " FROM automation_record_step had WHERE had.record_id = r.id"
            " AND had.configuration_step_id = %s)",
            self.id,
            self._pan_readable_sql(SQL("r.res_id")),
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
