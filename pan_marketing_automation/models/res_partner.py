# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import SQL

ORDER = "sale.order"
COMPARE = {
    "<": (SQL("<"), int.__lt__),
    ">": (SQL(">"), int.__gt__),
    "<=": (SQL("<="), int.__le__),
    ">=": (SQL(">="), int.__ge__),
}


class ResPartner(models.Model):
    """How often a customer ordered, for the filter of a campaign. Only with Sales."""

    _inherit = "res.partner"

    pan_order_count = fields.Integer(
        "Confirmed Orders",
        compute="_compute_pan_order_count",
        search="_search_pan_order_count",
        help="Sales orders of this contact, of its company and of the same email address.",
    )

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        result = super().fields_get(allfields, attributes)
        if ORDER not in self.env:
            result.pop("pan_order_count", None)
        return result

    @api.model
    def _pan_sees_orders(self):
        """All of them: somebody with only their own would take a colleague's regular
        customer for one with a single order."""
        return ORDER in self.env and (
            self.env.su
            or self.env.user.has_group("sales_team.group_sale_salesman_all_leads")
        )

    def _compute_pan_order_count(self):
        counts = {}
        if self.ids and self._pan_sees_orders():
            only = SQL("person.id IN %s", tuple(self.ids))
            counts = dict(
                self.env.execute_query(
                    SQL(
                        "SELECT partner_id, COUNT(*) FROM (%s) AS bought"
                        " GROUP BY partner_id",
                        self._pan_orders_sql(only),
                    )
                )
            )
        for partner in self:
            partner.pan_order_count = counts.get(partner._origin.id, 0)

    @api.model
    def _search_pan_order_count(self, operator, value):
        if (
            ORDER not in self.env
        ):  # uninstalled: who never ordered is not known any more
            raise UserError(self.env._("Counting orders needs the Sales app."))
        if not self._pan_sees_orders():
            raise AccessError(
                self.env._("Counting orders needs the right to see all orders.")
            )
        if operator == "in":
            numbers = {int(number) for number in value} or {-1}
            fits, zero = SQL("COUNT(*) IN %s", tuple(numbers)), 0 in numbers
        elif operator in COMPARE:
            sign, compare = COMPARE[operator]
            fits, zero = SQL("COUNT(*) %s %s", sign, value), compare(0, int(value))
        else:
            return NotImplemented
        # Who never ordered has no row, so ask for the others when 0 fits.
        found = SQL(
            "SELECT partner_id FROM (%s) AS bought GROUP BY partner_id HAVING %s",
            self._pan_orders_sql(SQL("TRUE")),
            SQL("NOT (%s)", fits) if zero else fits,
        )
        return Domain.custom(
            to_sql=lambda model, alias, query: SQL(
                "%s %s (%s)",
                SQL.identifier(alias, "id"),
                SQL("NOT IN") if zero else SQL("IN"),
                found,
            )
        )

    @api.model
    def _pan_orders_sql(self, condition):
        """SQL for (partner_id, order_id): the confirmed orders this user may read, for
        everybody they count for. A guest of a webshop is a new contact each time."""
        orders = self.env[ORDER]._search([("state", "=", "sale")])
        self.env[ORDER].flush_model(["state", "partner_id"])
        self.flush_model(["commercial_partner_id", "email_normalized"])
        parts = [
            SQL(
                """SELECT person.id AS partner_id, bought.id AS order_id
                     FROM sale_order bought
                     JOIN res_partner buyer ON buyer.id = bought.partner_id
                     JOIN res_partner person ON %s = %s
                    WHERE bought.id IN %s AND %s""",
                SQL.identifier("person", name),
                SQL.identifier("buyer", name),
                orders.subselect(),
                condition,
            )
            for name in ("commercial_partner_id", "email_normalized")
        ]
        return SQL(" UNION ").join(parts)
