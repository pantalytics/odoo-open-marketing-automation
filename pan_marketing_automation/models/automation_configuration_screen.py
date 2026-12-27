# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import SQL

STATES = [("draft", "New"), ("periodic", "Running"), ("done", "Stopped")]
STAGES = {
    "new": ("draft",),
    "running": ("periodic", "ondemand"),
    "stopped": ("done",),
}


class AutomationConfiguration(models.Model):
    """What the screens show of a campaign, and what their buttons do."""

    _inherit = "automation.configuration"
    _description = "Marketing Campaign"
    _order = "id desc"

    name = fields.Char("Campaign Name")
    state = fields.Selection(selection_add=STATES)
    tag_ids = fields.Many2many(string="Tags")
    company_id = fields.Many2one(string="Company")
    model_id = fields.Many2one(
        string="Target",
        domain=[
            ("is_mailing_enabled", "=", True),
            ("model", "!=", "mailing.list"),
            ("pan_readable", "=", True),
        ],
        help="The kind of records that get in.",
    )
    field_id = fields.Many2one(
        string="Unique Field",
        domain="[('model_id', '=', model_id), ('store', '=', True),"
        " ('ttype', 'in', ['char', 'selection', 'integer', 'text', 'many2one'])]",
        help="Records with the same value get in once.",
    )
    editable_domain = fields.Char(string="Filter", help=None)
    filter_id = fields.Many2one(string="Saved Filter")
    # The figures are of all participants, also for who may not read the records: 0 would
    # not be true. The lists behind them show what somebody may read.
    record_count = fields.Integer("Participants", compute_sudo=True)
    record_run_count = fields.Integer("In Progress", compute_sudo=True)
    record_done_count = fields.Integer("Completed", compute_sudo=True)
    record_test_count = fields.Integer("Tests", compute_sudo=True)
    activity_mail_count = fields.Integer("Emails Sent", compute_sudo=True)
    activity_action_count = fields.Integer(compute_sudo=True)
    click_count = fields.Integer("Clicks")
    pan_flow = fields.Json(compute="_compute_pan_flow")
    # The columns of the campaigns: the state, with both ways of running as one.
    pan_stage = fields.Selection(
        [("new", "New"), ("running", "Running"), ("stopped", "Stopped")],
        string="Status",
        compute="_compute_pan_stage",
        search="_search_pan_stage",
        group_expand="_group_expand_pan_stages",
    )
    pan_template_count = fields.Integer(
        "Templates", compute="_compute_pan_template_count"
    )

    @api.depends(
        "model_id",
        "pan_mailing_list_ids",
        "automation_step_ids.parent_id",
        "automation_step_ids.pan_mailing_id",
    )
    def _compute_pan_flow(self):
        """The activities as the flow shows them."""
        for campaign in self:
            steps = campaign._origin.automation_step_ids
            campaign.pan_flow = [
                step._pan_flow_row(depth) for step, depth in steps._pan_in_order()
            ]

    @api.depends("state")
    def _compute_pan_stage(self):
        stages = {state: stage for stage, states in STAGES.items() for state in states}
        for campaign in self:
            campaign.pan_stage = stages.get(campaign.state, "new")

    def _search_pan_stage(self, operator, value):
        if operator != "in":
            return NotImplemented
        states = [state for stage in value for state in STAGES.get(stage, ())]
        return Domain("state", "in", states)

    def _field_to_sql(self, alias, field_expr, query=None):
        """Not stored, but it can be grouped by."""
        if field_expr != "pan_stage":
            return super()._field_to_sql(alias, field_expr, query)
        return SQL(
            "CASE %s WHEN 'draft' THEN 'new' WHEN 'done' THEN 'stopped'"
            " ELSE 'running' END",
            self._field_to_sql(alias, "state", query),
        )

    def _group_expand_pan_stages(self, stages, domain):
        return list(STAGES)

    def _pan_template_domain(self):
        return Domain("pan_configuration_id", "in", self.ids)

    @api.depends("automation_step_ids.pan_mailing_id")
    def _compute_pan_template_count(self):
        for campaign in self:
            campaign.pan_template_count = self.env["mailing.mailing"].search_count(
                campaign._origin._pan_template_domain()
            )

    def _group_expand_states(self, states, domain):
        return [key for key, _name in STATES] + [
            state for state in states if state == "ondemand"
        ]

    @api.onchange("pan_mailing_list_ids")
    def _onchange_pan_lists(self):
        if self.pan_mailing_list_ids and not self.model_id:
            self.model_id = self.env["ir.model"]._get("mailing.contact")

    @api.onchange("model_id")
    def _onchange_pan_target(self):
        if self.model != "mailing.contact":
            self.pan_mailing_list_ids = False

    def write(self, vals):
        result = super().write(vals)
        if vals.get("name"):
            for campaign in self.sudo().filtered("pan_utm_campaign_id"):
                campaign.pan_utm_campaign_id.title = campaign.name
        return result

    # ------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------

    def action_pan_start(self):
        """Ask first: who gets in, and what happens at once."""
        self.ensure_one()
        if self._pan_is_running():
            return False
        self._pan_check_startable()
        return self._pan_ask(self.env._("Start"))

    def action_pan_update(self):
        self.ensure_one()
        self._pan_check_startable()
        return self._pan_ask(self.env._("Update Participants"), only_update=True)

    def _pan_ask(self, name, only_update=False):
        values = {"configuration_id": self.id, "only_update": only_update}
        if not only_update:
            values["audience"] = self._pan_audience_text()
            values["now"], values["later"] = self._pan_now_texts()
        if self.pan_outdated_count:
            values["now_updated"], values["later_updated"] = self._pan_now_texts(
                not only_update, update=True
            )
        if values.get("later") or values.get("later_updated"):
            values["sending_starts"] = self._pan_send_moment(fields.Datetime.now())
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "pan.campaign.start",
            "res_id": self.env["pan.campaign.start"].create(values).id,
            "view_mode": "form",
            "target": "new",
        }

    def action_pan_test(self):
        self.ensure_one()
        self._pan_check_target()
        if not self.automation_step_ids:
            raise UserError(self.env._("Add an activity before you test the campaign."))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Test"),
            "res_model": "automation.configuration.test",
            "view_mode": "form",
            "target": "new",
            "context": {"default_configuration_id": self.id},
        }

    def action_pan_view_participants(self):
        """The participants, or the tests with ``pan_tests`` in the context."""
        self.ensure_one()
        tests = bool(self.env.context.get("pan_tests"))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Tests") if tests else self.env._("Participants"),
            "res_model": "automation.record",
            "view_mode": "list,form",
            "domain": [("configuration_id", "=", self.id), ("is_test", "=", tests)],
            "context": {"create": False, "pan_one_campaign": True},
        }

    def action_pan_view_templates(self):
        """The mails and texts of this campaign's activities."""
        self.ensure_one()
        view = self.env.ref("pan_marketing_automation.mailing_mailing_view_list")
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Templates"),
            "res_model": "mailing.mailing",
            "views": [(view.id, "list")],
            "domain": list(self._pan_template_domain()),
            "context": {"create": False},
        }
