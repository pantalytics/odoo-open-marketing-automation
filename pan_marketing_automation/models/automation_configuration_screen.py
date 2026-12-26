# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.safe_eval import safe_eval

STATES = [("draft", "New"), ("periodic", "Running"), ("done", "Stopped")]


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
        domain=[("is_mailing_enabled", "=", True), ("model", "!=", "mailing.list")],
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
    record_count = fields.Integer("Participants")
    record_run_count = fields.Integer("In Progress")
    record_done_count = fields.Integer("Completed")
    record_test_count = fields.Integer("Tests")
    activity_mail_count = fields.Integer("Emails Sent")
    click_count = fields.Integer("Clicks")
    pan_flow = fields.Json(compute="_compute_pan_flow")

    @api.depends(
        "model_id",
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

    def _group_expand_states(self, states, domain):
        return [key for key, _name in STATES] + [
            state for state in states if state == "ondemand"
        ]

    @api.onchange("model_id", "pan_mailing_list_ids")
    def _onchange_pan_lists(self):
        """Whom the lists name is the audience, for as long as nobody wrote a filter."""
        if self.model != "mailing.contact" or self.filter_id:
            return
        try:
            domain = safe_eval(self.editable_domain or "[]", self._get_eval_context())
        except Exception:  # a filter somebody is still writing
            return
        ours = len(domain) == 1 and tuple(domain[0])[:2] == ("list_ids", "in")
        if domain and not ours:
            return
        lists = self.pan_mailing_list_ids.ids
        self.editable_domain = str([("list_ids", "in", lists)] if lists else [])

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
        """Ask first: how many get in, and what happens at once after a stop."""
        self.ensure_one()
        if self._pan_is_running():
            return False
        self._pan_check_startable()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Start"),
            "res_model": "pan.campaign.start",
            "view_mode": "form",
            "target": "new",
            "context": {"default_configuration_id": self.id},
        }

    def action_pan_test(self):
        self.ensure_one()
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
