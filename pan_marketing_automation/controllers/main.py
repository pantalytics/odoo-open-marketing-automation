# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup
from werkzeug.exceptions import NotFound

from odoo import http
from odoo.addons.mass_mailing.controllers.main import MassMailController
from odoo.addons.pan_marketing_automation.models.mail_render_mixin import CONFIRM
from odoo.http import request
from odoo.tools import consteq


class ConfirmController(http.Controller):
    @http.route(
        f"{CONFIRM}/<int:step_id>/<string:token>",
        type="http",
        auth="public",
        methods=["GET", "POST"],
        website=True,
        sitemap=False,
    )
    def confirm(self, step_id, token, **post):
        """Where the button of a mail that asks for a confirmation ends. Only the button
        on the page confirms: mail scanners open links as well."""
        step = request.env["automation.record.step"].sudo().browse(step_id).exists()
        if not step or not consteq(token, step._pan_confirm_token()):
            raise NotFound()
        if request.httprequest.method == "POST":
            step._pan_confirm()
        return request.render(
            "pan_marketing_automation.confirm_page",
            {
                "confirmed": bool(step.record_id._pan_confirming()),
                "res_company": step.configuration_id._pan_env().company.sudo(),
            },
        )


class CampaignMailController(MassMailController):
    """The unsubscribe link and the one click header of a campaign's mail. The
    token is checked by Odoo before either method is called."""

    def _pan_in_company(self, response, mailing_id):
        """The page with the logo of the campaign's company."""
        mailing = request.env["mailing.mailing"].sudo().browse(int(mailing_id))
        campaign = mailing.exists().pan_configuration_id
        if campaign and getattr(response, "qcontext", None) is not None:
            response.qcontext["res_company"] = campaign._pan_env().company.sudo()
        return response

    @http.route()
    def mailing_confirm_unsubscribe(self, mailing_id, **kwargs):
        response = super().mailing_confirm_unsubscribe(mailing_id, **kwargs)
        return self._pan_in_company(response, mailing_id)

    @http.route()
    def mailing_confirm_unsubscribe_post(self, mailing_id, **kwargs):
        response = super().mailing_confirm_unsubscribe_post(mailing_id, **kwargs)
        return self._pan_in_company(response, mailing_id)

    @http.route()
    def mailing_unsubscribe(self, mailing_id, **kwargs):
        response = super().mailing_unsubscribe(mailing_id, **kwargs)
        return self._pan_in_company(response, mailing_id)

    def _pan_target_is_gone(self, mailing_id):
        """The app of who the mail went to is uninstalled: there is no record to read."""
        mailing = request.env["mailing.mailing"].sudo().browse(int(mailing_id or 0))
        return mailing.exists() and mailing.mailing_model_real not in request.env

    @http.route()
    def mailing_view_in_browser(self, mailing_id, document_id=None, **kwargs):
        """The mail in the browser has the same confirm link."""
        if self._pan_target_is_gone(mailing_id):
            raise NotFound()
        response = super().mailing_view_in_browser(
            mailing_id, document_id=document_id, **kwargs
        )
        body = (getattr(response, "qcontext", None) or {}).get("body")
        if body and document_id and CONFIRM in body:
            step = (
                request.env["automation.record.step"]
                .sudo()
                .search(
                    [
                        ("configuration_step_id.pan_mailing_id", "=", mailing_id),
                        ("record_id.res_id", "=", int(document_id)),
                        ("is_test", "=", False),
                    ],
                    limit=1,
                )
            )
            if step:
                response.qcontext["body"] = step._pan_with_confirm(Markup(body))
        return response

    @http.route()
    def mailing_send_feedback(
        self, mailing_id=None, email=None, last_action=None, feedback=None, **kwargs
    ):
        """Odoo logs why somebody unsubscribed on the record. When that is gone, it goes
        to the address in the blacklist."""
        on_list = last_action in ("subscription_updated", "subscription_updated_optout")
        log = not on_list and self._pan_target_is_gone(mailing_id)
        result = super().mailing_send_feedback(
            mailing_id=mailing_id,
            email=email,
            last_action=last_action,
            feedback=None if log else feedback,
            **kwargs,
        )
        if log and result is True and feedback and feedback.strip():
            for address in self._fetch_blocklist_record(email) or ():
                address.message_post(body=feedback.strip())
        return result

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
