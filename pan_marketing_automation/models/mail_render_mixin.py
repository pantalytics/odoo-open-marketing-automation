# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models

# In the text of a mail: becomes the link with which this recipient confirms.
CONFIRM = "/campaign/confirm"


class MailRenderMixin(models.AbstractModel):
    _inherit = "mail.render.mixin"

    def _shorten_links(self, html, link_tracker_vals, blacklist=None, base_url=None):
        """The confirm link is no link to track: it is another one for each recipient."""
        return super()._shorten_links(
            html, link_tracker_vals, [*(blacklist or []), CONFIRM], base_url
        )
