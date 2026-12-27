# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging
from datetime import date, datetime

from odoo import api, fields, models
from odoo.fields import Domain

_logger = logging.getLogger(__name__)


def _plain(value):
    """A filter with its dates as text, as the browser reads them."""
    if isinstance(value, datetime):
        return fields.Datetime.to_string(value)
    if isinstance(value, date):
        return fields.Date.to_string(value)
    if isinstance(value, (list, tuple)):
        return type(value)(map(_plain, value))
    return value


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
    """The figures of an activity. Each figure and the list behind it have one domain; the
    figure is of all participants, the list has those the user may read."""

    _inherit = "automation.configuration.step"

    pan_matching_count = fields.Integer(
        "Matching Records", compute="_compute_pan_matching_count"
    )
    pan_applied_domain = fields.Char(
        "Applied Filter",
        compute="_compute_pan_applied_domain",
        help="This filter, those of the activities before it and the campaign's.",
    )
    pan_scheduled_count = fields.Integer(
        "Scheduled", compute="_compute_pan_results", compute_sudo=True
    )
    pan_sent_count = fields.Integer(
        "Sent", compute="_compute_pan_results", compute_sudo=True
    )
    pan_opened_count = fields.Integer(
        "Opened", compute="_compute_pan_results", compute_sudo=True
    )
    pan_clicked_count = fields.Integer(
        "Clicked", compute="_compute_pan_results", compute_sudo=True
    )
    pan_replied_count = fields.Integer(
        "Replied", compute="_compute_pan_results", compute_sudo=True
    )
    pan_bounced_count = fields.Integer(
        "Bounced", compute="_compute_pan_results", compute_sudo=True
    )
    pan_failed_count = fields.Integer(
        "Failed", compute="_compute_pan_results", compute_sudo=True
    )
    pan_left_out_count = fields.Integer(
        "Left Out", compute="_compute_pan_results", compute_sudo=True
    )

    @api.depends(
        "domain",
        "apply_parent_domain",
        "parent_id",
        "configuration_id.editable_domain",
        "configuration_id.filter_id",
        "configuration_id.pan_include_archived",
        "configuration_id.pan_mailing_list_ids",
        "configuration_id.pan_all_contacts",
        "configuration_id.pan_only_new",
        "configuration_id.pan_known_contact",
        "configuration_id.company_id",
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
                    ].search_count(step._pan_matching_domain(env))
            except Exception as error:  # a filter somebody is still writing
                _logger.info("No count for activity %s: %s", step.id, error)

    def _pan_matching_domain(self, env):
        """Whom this activity is for: of who fits, those who are in the campaign, and
        those who can get in by the rules of Records to Add."""
        self.ensure_one()
        first = self
        while first.apply_parent_domain and first.parent_id:
            first = first.parent_id
        domain = self._pan_domain(env)
        if not first.apply_parent_domain:
            return domain
        return domain & self.configuration_id._pan_matching_domain(env)

    def action_pan_view_matching(self):
        """The records that Matching Records counts."""
        self.ensure_one()
        campaign = self.configuration_id
        env = campaign._pan_env()
        return campaign._pan_view_records(
            self._fields["pan_matching_count"]._description_string(self.env),
            lambda: env[campaign.model].search(self._pan_matching_domain(env)).ids,
        )

    @api.depends(
        "domain",
        "apply_parent_domain",
        "parent_id",
        "configuration_id.editable_domain",
        "configuration_id.filter_id",
        "configuration_id.pan_mailing_list_ids",
    )
    @api.depends_context("uid")
    def _compute_pan_applied_domain(self):
        """Empty when nothing comes on top of the activity's own filter."""
        for step in self:
            step.pan_applied_domain = False
            if not step.configuration_id.model:
                continue
            try:
                env = step.configuration_id._pan_env(editing=not step.id)
                added = step.with_env(env).sudo()._pan_added_filter()
                if not added.is_true():
                    own = step.with_env(env).sudo()._pan_own_filter()
                    step.pan_applied_domain = repr(_plain(list(own & added)))
            except Exception as error:  # a filter somebody is still writing
                _logger.info("No applied filter for %s: %s", step.id, error)

    def _pan_added_filter(self):
        """The filters that count with this activity's own, as the engine applies them:
        of the activities before it, the campaign's, and its mailing lists."""
        if not self.apply_parent_domain:
            return Domain.TRUE
        if self.parent_id:
            return self.parent_id._pan_own_filter() & self.parent_id._pan_added_filter()
        campaign = self.configuration_id
        lists = campaign.pan_mailing_list_ids.ids
        members = Domain("list_ids", "in", lists) if lists else Domain.TRUE
        return members & campaign._pan_filter()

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
        return Domain("pan_configuration_id", "in", self.ids) & Domain(
            "pan_is_test", "=", False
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
