# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class LinkTrackerClick(models.Model):
    _inherit = "link.tracker.click"

    pan_url = fields.Char("URL", related="link_id.url")
