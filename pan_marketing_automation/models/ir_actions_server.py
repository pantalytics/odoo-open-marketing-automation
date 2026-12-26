# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class IrActionsServer(models.Model):
    _inherit = "ir.actions.server"

    pan_in_campaigns = fields.Boolean(
        "Available in Campaigns",
        help="Users of Email Marketing can put this action in a campaign. "
        "It runs with the rights of the campaign's responsible.",
    )
