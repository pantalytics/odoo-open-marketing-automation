# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging

from odoo import api, fields, models
from odoo.fields import Domain

_logger = logging.getLogger(__name__)

RESULTS = (
    "scheduled",
    "sent",
    "opened",
    "clicked",
    "replied",
    "bounced",
    "failed",
    "left_out",
)


class AutomationConfigurationStep(models.Model):
    """The figures of an activity. Each figure and the list behind it have one domain."""

    _inherit = "automation.configuration.step"

    pan_matching_count = fields.Integer(
        "Matching Records", compute="_compute_pan_matching_count"
    )
    pan_scheduled_count = fields.Integer("Scheduled", compute="_compute_pan_results")
    pan_sent_count = fields.Integer("Sent", compute="_compute_pan_results")
    pan_opened_count = fields.Integer("Opened", compute="_compute_pan_results")
    pan_clicked_count = fields.Integer("Clicked", compute="_compute_pan_results")
    pan_replied_count = fields.Integer("Replied", compute="_compute_pan_results")
    pan_bounced_count = fields.Integer("Bounced", compute="_compute_pan_results")
    pan_failed_count = fields.Integer("Failed", compute="_compute_pan_results")
    pan_left_out_count = fields.Integer("Left Out", compute="_compute_pan_results")

    @api.depends(
        "domain",
        "apply_parent_domain",
        "parent_id",
        "configuration_id.editable_domain",
        "configuration_id.filter_id",
    )
    @api.depends_context("uid")
    def _compute_pan_matching_count(self):
        for step in self:
            step.pan_matching_count = 0
            if not step.configuration_id.model:
                continue
            try:
                with self.env.cr.savepoint(flush=False):
                    env = step.configuration_id._pan_env(editing=not step.id)
                    step.pan_matching_count = env[
                        step.configuration_id.model
                    ].search_count(step._pan_domain(env))
            except Exception as error:  # a filter somebody is still writing
                _logger.info("No count for activity %s: %s", step.id, error)

    @api.model
    def _pan_result_domains(self):
        """For each kind of activity, a domain on the participants' activities per figure."""
        done = Domain("state", "=", "done")
        ended = {
            "scheduled": Domain("state", "in", ["scheduled", "running"]),
            "failed": Domain("state", "=", "error"),
            "left_out": Domain("state", "in", ["cancel", "rejected", "expired"]),
        }

        def trace(*condition):
            return Domain("pan_trace_ids", "any", [condition])

        mailing = {
            "sent": trace(
                "trace_status", "in", ["pending", "sent", "open", "reply", "bounce"]
            ),
            "opened": trace("trace_status", "in", ["open", "reply"]),
            "clicked": trace("links_click_datetime", "!=", False),
            "replied": trace("trace_status", "=", "reply"),
            "bounced": trace("trace_status", "=", "bounce"),
            **ended,
        }
        types = self.env["automation.configuration"]._pan_mailing_step_types()
        return {
            **dict.fromkeys(types, mailing),
            "mail": {
                "sent": done,
                "opened": done & Domain("mail_status", "in", ["open", "reply"]),
                "clicked": done & Domain("mail_clicked_on", "!=", False),
                "replied": done & Domain("mail_status", "=", "reply"),
                "bounced": done & Domain("mail_status", "=", "bounce"),
                **ended,
            },
        }

    def _pan_result_domain(self, result, step_type):
        domains = self._pan_result_domains()
        default = {"sent": Domain("state", "=", "done"), **domains["mail"]}
        if step_type not in domains and result not in (
            "scheduled",
            "sent",
            "failed",
            "left_out",
        ):
            return Domain.FALSE
        return (
            domains.get(step_type, default)[result]
            & Domain("configuration_step_id", "in", self.ids)
            & Domain("is_test", "=", False)
        )

    @api.depends()
    def _compute_pan_results(self):
        Step = self.env["automation.record.step"]
        for result in RESULTS:
            counts = {}
            for step_type, steps in self._origin.grouped("step_type").items():
                domain = steps._pan_result_domain(result, step_type)
                counts.update(
                    Step._read_group(domain, ["configuration_step_id"], ["__count"])
                )
            for step in self:
                step[f"pan_{result}_count"] = counts.get(step._origin, 0)

    def action_pan_view_results(self):
        """The participants behind a figure, named by ``pan_result`` in the context."""
        self.ensure_one()
        result = self.env.context.get("pan_result")
        if result not in RESULTS:
            result = "sent"
        return {
            "type": "ir.actions.act_window",
            "name": self._fields[f"pan_{result}_count"]._description_string(self.env),
            "res_model": "automation.record.step",
            "view_mode": "list,form",
            "domain": list(self._pan_result_domain(result, self.step_type)),
            "context": {"create": False, "pan_one_campaign": True},
        }


class AutomationConfiguration(models.Model):
    _inherit = "automation.configuration"

    def _pan_click_domain(self):
        return Domain("automation_configuration_id", "in", self.ids) | Domain(
            "mass_mailing_id.pan_configuration_id", "in", self.ids
        )

    @api.depends()
    def _compute_click_count(self):
        Click = self.env["link.tracker.click"].sudo()
        for campaign in self:
            campaign.click_count = Click.search_count(
                campaign._origin._pan_click_domain()
            )

    def action_pan_view_clicks(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Clicks"),
            "res_model": "link.tracker.click",
            "views": [
                (
                    self.env.ref(
                        "pan_marketing_automation.link_tracker_click_view_list"
                    ).id,
                    "list",
                )
            ],
            "search_view_id": self.env.ref(
                "pan_marketing_automation.link_tracker_click_view_search"
            ).id,
            "domain": list(self._pan_click_domain()),
            "context": {
                "create": False,
                "pan_one_campaign": True,
                "search_default_group_link": 1,
            },
        }
