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
        merged = Participant.search([*real, ("res_id", "in", src_partners.ids)])
        for campaign, participants in merged.grouped("configuration_id").items():
            stays = known.filtered(lambda p, c=campaign: p.configuration_id == c)
            if not stays:
                going_on = participants.filtered(lambda p: p.state == "run")
                stays = (going_on or participants)[0]
                stays.res_id = dst_partner
            stays._pan_take_confirmation(participants - stays)
        return super()._update_reference_fields(src_partners, dst_partner)
