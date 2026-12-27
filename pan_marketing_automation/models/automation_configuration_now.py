# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import Counter
from contextlib import closing
from datetime import timedelta

from odoo import fields, models
from odoo.fields import Domain
from odoo.tools import SQL


class AutomationConfiguration(models.Model):
    """What Start and Update Participants say before they do it."""

    _inherit = "automation.configuration"

    def _pan_audience_text(self):
        """How many get in, and from where."""
        self.ensure_one()
        count = self.pan_audience_count
        source = ", ".join(self.pan_mailing_list_ids.sudo().mapped("name"))
        if not source and self.pan_all_contacts:
            source = self._fields["pan_all_contacts"]._description_string(self.env)
        if self.pan_only_new:
            only_new = self._fields["pan_only_new"]._description_string(self.env)
            source = f"{source}, {only_new}" if source else only_new
        if self.pan_include_archived and self.pan_can_include_archived:
            archived = self._fields["pan_include_archived"]
            archived = archived._description_string(self.env)
            source = f"{source}, {archived}" if source else archived
        return f"{count} ({source})" if source else str(count)

    def _pan_now_texts(self, joining=True, update=False):
        """The activities that run at once, and those that wait for the sending hours,
        each with for how many."""
        self.ensure_one()
        counts = self._pan_count_now(joining, update)
        steps = [step for step, _depth in self.automation_step_ids._pan_in_order()]
        now, later = (
            "\n".join(
                f"{step.name}: {counts[step, held]}"
                for step in steps
                if counts[step, held]
            )
            for held in (False, True)
        )
        return now or self.env._("Nothing"), later

    def _pan_count_now(self, joining, update):
        """{(activity, waits for the sending hours): for how many it is due}: of who gets
        in with ``joining``, who is overdue after a stop, and who gets an added activity
        with ``update``."""
        campaign = self.sudo()
        env = campaign._pan_env()
        counts = Counter()
        if joining:
            candidates = campaign._pan_candidates()
            fits = Domain.custom(
                to_sql=lambda model, alias, query: SQL(
                    "%s IN (%s)", SQL.identifier(alias, "id"), candidates
                )
            )
            for step in campaign.automation_direct_step_ids:
                step._pan_count_from(env, step._pan_due_at_start(env, fits), counts)
        Step = campaign.env["automation.record.step"]
        due = Step._pan_due_domain(running=False) & Domain(
            "configuration_id", "=", campaign.id
        )
        with closing(self.env.cr.savepoint()):  # looks, and takes it back
            planned = campaign.update_participants() if update else Step
            planned = Step.search(due & Domain("id", "in", planned.ids))
            if joining:
                planned |= Step.search(due)
            for (step, by_hand), activities in planned.grouped(
                lambda s: (s.configuration_step_id, s.pan_by_hand)
            ).items():
                fitting = activities._pan_fitting(step).record_id.mapped("res_id")
                held = bool(step._pan_held()) and not by_hand
                step._pan_count_from(env, Domain("id", "in", fitting), counts, held)
        return counts


class AutomationConfigurationStep(models.Model):
    _inherit = "automation.configuration.step"

    def _pan_due_at_start(self, env, domain):
        """Of these records, a domain for whom this activity is due as soon as they are in."""
        self.ensure_one()
        now = fields.Datetime.now()
        domain &= self._pan_domain(env)
        if self.trigger_date_kind != "date":
            return Domain.FALSE if now + self._pan_delta() > now else domain
        # Around today, then exactly.
        name, near = self.trigger_date_field_id.name, now - self._pan_delta()
        records = env[self.configuration_id.model].search(
            domain
            & Domain(name, ">=", near - timedelta(days=4))
            & Domain(name, "<=", near + timedelta(days=4))
        )
        due = [
            record.id
            for record in records
            if (plan := self._pan_plan(record, now)).get("state") != "rejected"
            and plan["scheduled_date"] <= now
        ]
        return Domain("id", "in", due)

    def _pan_count_from(self, env, domain, counts, held=None):
        """Count this activity for these records, and what follows it at once. What
        follows a mail that waits for the sending hours waits with it."""
        held = bool(self._pan_held()) if held is None else held
        counts[self, held] += self._pan_count_reached(env, domain)
        for child in self.child_ids.filtered(lambda s: s.trigger_type == "after_step"):
            due = child._pan_due_at_start(env, domain)
            if not due.is_false():
                child._pan_count_from(env, due, counts, held or bool(child._pan_held()))

    def _pan_count_reached(self, env, domain):
        """For how many of these records it does something: a mail goes to an address, once,
        and not when it is on the blacklist."""
        Model = env[self.configuration_id.model].with_context(active_test=False)
        name = "email_normalized"
        if self.step_type not in ("mail", "mailing") or name not in Model._fields:
            return Model.search_count(domain)
        domain &= Domain(name, "!=", False) & Domain("is_blacklisted", "=", False)
        if self.step_type == "mail":
            return Model.search_count(domain)
        return Model._read_group(domain, [], [f"{name}:count_distinct"])[0][0]
