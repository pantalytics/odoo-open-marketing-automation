# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models

# Checked at each activity: a lead that was won gets nothing more.
NOT_WON = "[('won_status', '!=', 'won')]"
CONFIRMED = "('state', '=', 'sale')"
CUSTOMER = "('partner_id.active', '=', True)"


class AutomationConfiguration(models.Model):
    """The starter campaigns for CRM, for Sales, and for customers. This app does not
    depend on those: the models that are there decide what is offered."""

    _inherit = "automation.configuration"

    @api.model
    def _pan_starters_crm(self):
        group = self.env._("CRM")
        return {
            "calls": {
                "group": group,
                "name": self.env._("Scheduled Calls"),
                "text": self.env._("A call when a known contact has a new lead"),
                "icon": "fa-phone",
                "model": "crm.lead",
                "domain": NOT_WON,
                "known_contact": True,
            },
            "hot_lead": {
                "group": group,
                "name": self.env._("Prioritize Hot Leads"),
                "text": self.env._("High priority for new leads who open the mail"),
                "icon": "fa-fire",
                "model": "crm.lead",
                "domain": NOT_WON,
            },
            "lead": {
                "group": group,
                "name": self.env._("Follow Up a Lead"),
                "text": self.env._("Two mails, and a call when clicked"),
                "icon": "fa-star-o",
                "model": "crm.lead",
                "domain": NOT_WON,
            },
        }

    @api.model
    def _pan_starters_ecommerce(self):
        group = self.env._("eCommerce")
        return {
            "anniversary": {
                "group": group,
                "name": self.env._("Anniversary Discount"),
                "text": self.env._("A discount code for contacts of one year"),
                "icon": "fa-birthday-cake",
                "model": "res.partner",
                "only_new": False,
                "domain": "[('partner_share', '=', True)]",  # no colleagues
            },
            "purchase": {
                "group": group,
                "name": self.env._("Purchase Follow-up"),
                "text": self.env._("A mail a week after a product was bought"),
                "icon": "fa-shopping-bag",
                "model": "sale.order",
                "only_new": False,
                "domain": f"[{CONFIRMED}, {CUSTOMER}, ('order_line.product_id', 'in', [])]",
            },
            "repeat": {
                "group": group,
                "name": self.env._("Create Repeat Customers"),
                "text": self.env._("A mail four weeks after a first and only order"),
                "icon": "fa-refresh",
                "model": "sale.order",
                "only_new": False,
                "domain": f"[{CONFIRMED}, {CUSTOMER}, ('partner_id.pan_order_count', '=', 1)]",
                "right": "sales_team.group_sale_salesman_all_leads",
            },
        }

    # ------------------------------------------------------------
    # CRM
    # ------------------------------------------------------------

    def _pan_starter_lead(self):
        _ = self.env._
        first = self._pan_starter_mail(
            "lead",
            _("Thank You"),
            _("Thank you for your interest"),
            trigger_interval=1,
        )
        self._pan_starter_activity(
            _("Call"),
            _("Clicked in our mail"),
            parent_id=first.id,
            trigger_type="mail_click",
        )
        self._pan_starter_mail(
            "lead_reminder",
            _("Reminder"),
            _("Can we help you?"),
            parent_id=first.id,
            trigger_type="mail_not_reply",
            trigger_interval=5,
            trigger_interval_type="days",
        )

    def _pan_starter_calls(self):
        _ = self.env._
        self._pan_starter_activity(_("Call"), _("New lead of a known contact"))

    def _pan_starter_hot_lead(self):
        _ = self.env._
        first = self._pan_starter_mail(
            "lead", _("Thank You"), _("Thank you for your interest")
        )
        action = self._pan_starter_record(
            "ir.actions.server",
            "starter_action_high_priority",
            {
                "name": _("High Priority"),
                "model_id": self.model_id.id,
                "state": "object_write",
                "update_path": "priority",
                "value": "2",
                "selection_value": self.env["ir.model.fields.selection"]
                .sudo()
                .search(
                    [
                        ("field_id.model", "=", self.model),
                        ("field_id.name", "=", "priority"),
                        ("value", "=", "2"),
                    ]
                )
                .id,
                # Its rights are those of the campaign's responsible, as with any action.
                "pan_in_campaigns": True,
            },
        )
        self._pan_starter_step(
            _("High Priority"),
            step_type="action",
            server_action_id=action.id,
            domain="[('priority', 'not in', ['2', '3'])]",  # very high stays
            parent_id=first.id,
            trigger_type="mail_open",
        )

    # ------------------------------------------------------------
    # Customers
    # ------------------------------------------------------------

    def _pan_starter_dated_mail(self, template, name, subject, date, number, unit):
        """A mail that long after a date of the record."""
        return self._pan_starter_mail(
            template,
            name,
            subject,
            trigger_date_kind="date",
            trigger_date_field_id=self.env["ir.model.fields"]._get(self.model, date).id,
            trigger_interval=number,
            trigger_interval_type=unit,
        )

    def _pan_starter_anniversary(self):
        _ = self.env._
        self._pan_starter_dated_mail(
            "anniversary",
            _("One Year"),
            _("Our first year together"),
            "create_date",
            12,
            "months",
        )

    def _pan_starter_purchase(self):
        _ = self.env._
        # Confirming an order sets its date.
        self._pan_starter_dated_mail(
            "purchase",
            _("Follow-up"),
            _("How do you like it?"),
            "date_order",
            7,
            "days",
        )

    def _pan_starter_repeat(self):
        _ = self.env._
        self._pan_starter_dated_mail(
            "repeat",
            _("Come Back"),
            _("Time for something new?"),
            "date_order",
            4,
            "weeks",
        )
