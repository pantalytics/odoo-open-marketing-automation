# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import http
from odoo.addons.mass_mailing.controllers.main import MassMailController


class ConfirmedController(http.Controller):
    @http.route(
        "/campaign/confirmed", type="http", auth="public", methods=["GET"], website=True
    )
    def confirmed(self):
        """Where the button of the starter campaign Double Opt-in ends. The click on
        the way here is what confirms; this page only says so."""
        return http.request.render("pan_marketing_automation.confirmed_page", {})


class CampaignMailController(MassMailController):
    """The unsubscribe link and the one click header of a campaign's mail. The
    token is checked by Odoo before either method is called."""

    def _mailing_unsubscribe_from_document(
        self, mailing, document_id, email, hash_token
    ):
        campaign = mailing.sudo().pan_configuration_id
        if campaign.pan_mailing_list_ids:
            return self._mailing_unsubscribe_from_list(
                mailing, document_id, email, hash_token
            )
        campaign._pan_unsubscribe(email, document_id)
        return super()._mailing_unsubscribe_from_document(
            mailing, document_id, email, hash_token
        )

    def _mailing_unsubscribe_from_list(self, mailing, document_id, email, hash_token):
        mailing.sudo().pan_configuration_id._pan_unsubscribe(email, document_id)
        return super()._mailing_unsubscribe_from_list(
            mailing, document_id, email, hash_token
        )
