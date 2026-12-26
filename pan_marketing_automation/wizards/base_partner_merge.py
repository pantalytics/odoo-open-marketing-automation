# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class BasePartnerMergeAutomaticWizard(models.TransientModel):
    _inherit = "base.partner.merge.automatic.wizard"

    @api.model
    def _update_reference_fields(self, src_partners, dst_partner):
        """Who is merged goes on in their campaigns as the contact that stays. Otherwise
        that one would get in as a new participant, and have the first mail again."""
        Participant = self.env["automation.record"].sudo()
        real = [("model", "=", "res.partner"), ("is_test", "=", False)]
        known = Participant.search([*real, ("res_id", "=", dst_partner.id)])
        merged = Participant.search(
            [
                *real,
                ("res_id", "in", src_partners.ids),
                ("configuration_id", "not in", known.configuration_id.ids),
            ],
        )
        for participants in merged.grouped("configuration_id").values():
            going_on = participants.filtered(lambda p: p.state == "run")
            (going_on or participants)[0].res_id = dst_partner
        return super()._update_reference_fields(src_partners, dst_partner)
