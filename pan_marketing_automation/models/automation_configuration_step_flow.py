# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging
from datetime import timedelta

from odoo import fields, models
from odoo.fields import Domain
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

GRAPH_DAYS = 90


class AutomationConfiguration(models.Model):
    _inherit = "automation.configuration"

    def pan_get_flow_graph(self):
        """What the graphs in the flow show, for all activities at once.

        The days are those of the user, up to the last one something happened on, so a
        campaign that ended long ago still shows its graphs. ``since`` is the first day
        when there is more before it."""
        self.ensure_one()
        self.check_access("read")
        steps = self.automation_step_ids
        lines = {
            "success": steps._pan_count_per_day(["sent"]),
            "rejected": steps._pan_count_per_day(["failed", "left_out"]),
        }
        happened = {day for counts in lines.values() for _step, day in counts}
        if not happened:
            return {"days": [], "since": False, "steps": {}}
        last = max(happened)
        first = max(min(happened), last - timedelta(days=GRAPH_DAYS - 1))
        since = first if first > min(happened) else False
        if first == last:
            first -= timedelta(days=1)  # one day alone is a dot
        days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        graphs = {}
        for step in steps:
            graph = {
                name: [counts.get((step.id, day), 0) for day in days]
                for name, counts in lines.items()
            }
            if any(map(any, graph.values())):
                graphs[str(step.id)] = graph
        return {
            "days": [fields.Date.to_string(day) for day in days],
            "since": fields.Date.to_string(since) if since else False,
            "steps": graphs,
        }


class AutomationConfigurationStep(models.Model):
    """What the flow asks for once it is on the screen."""

    _inherit = "automation.configuration.step"

    def _pan_count_per_day(self, results):
        """{(activity id, day): count}, from the domains of the figures."""
        if not self:
            return {}
        Step = self.env["automation.record.step"].sudo()
        query = Step._search(
            Domain.OR(
                steps._pan_result_domain(result, step_type)
                for step_type, steps in self.grouped("step_type").items()
                for result in results
            )
        )
        if query.is_empty():
            return {}
        table = query.table
        activity = Step._field_to_sql(table, "configuration_step_id", query)
        # Left out before its turn: the day it was planned for.
        moment = SQL(
            "COALESCE(%s, %s, %s)",
            Step._field_to_sql(table, "processed_on", query),
            Step._field_to_sql(table, "scheduled_date", query),
            Step._field_to_sql(table, "create_date", query),
        )
        day = SQL(
            "(%s AT TIME ZONE 'UTC' AT TIME ZONE %s)::date", moment, self.env.tz.zone
        )
        query.groupby = SQL("1, 2")
        rows = self.env.execute_query(query.select(activity, day, SQL("COUNT(*)")))
        return {(step_id, date): count for step_id, date, count in rows}

    def _pan_flow_filters(self):
        """The filters that count for this activity, the nearest first."""
        self.ensure_one()
        steps, step = self, self
        while step.apply_parent_domain and step.parent_id:
            step = step.parent_id
            steps |= step
        return [s.domain for s in steps if (s.domain or "[]").strip() != "[]"]

    def _pan_flow_matching(self):
        """The model and the domain of who fits. The filter is read as the campaign
        reads it, but the records are those the user may see: the number and the list
        behind it agree, and neither tells of a record that is hidden."""
        self.ensure_one()
        self.check_access("read")
        campaign = self.configuration_id
        Model = self.env.get(campaign.model)
        if Model is None or not Model.has_access("read"):
            return None, None
        return Model, self._pan_matching_domain(campaign._pan_env())

    def pan_get_flow_filter(self):
        """The filter of an activity in the flow: ``count`` is False when it does not
        work or when the user may not read these records."""
        count = False
        self.ensure_one()
        self.check_access("read")
        try:
            with self.env.cr.savepoint(flush=False):
                Model, domain = self._pan_flow_matching()
                if Model is not None:
                    count = Model.search_count(domain)
        except Exception as error:  # a filter somebody is still writing
            _logger.info("No count for activity %s: %s", self.id, error)
        return {
            "model": self.configuration_id.model,
            "filters": self._pan_flow_filters(),
            "count": count,
        }

    def action_pan_view_flow_matching(self):
        """The records that fit, with the rights of who clicks."""
        self.ensure_one()
        self.check_access("read")
        self.env[self.configuration_id.model].check_access("read")
        Model, domain = self._pan_flow_matching()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Matching Records"),
            "res_model": Model._name,
            "view_mode": "list,form",
            "domain": list(domain),
            "context": {"create": False},
        }
