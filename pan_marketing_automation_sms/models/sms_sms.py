# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging

import psycopg2

from odoo import api, fields, models
from odoo.addons.iap.tools.iap_tools import InsufficientCreditError
from odoo.addons.pan_marketing_automation.models.automation_record_step_engine import (
    CONFLICTS,
)
from odoo.fields import Domain

_logger = logging.getLogger(__name__)


class SmsSms(models.Model):
    _inherit = "sms.sms"

    pan_record_step_id = fields.Many2one(
        "automation.record.step",
        string="Campaign Activity",
        ondelete="set null",
        index="btree_not_null",
        readonly=True,
    )

    # ------------------------------------------------------------
    # Odoo's own queue
    # ------------------------------------------------------------

    @api.model
    def _process_queue(self):
        """The campaign that is sending a text does so itself: two senders are two texts."""
        return super(SmsSms, self.with_context(pan_sms_queue=True))._process_queue()

    @api.model
    def _search(self, domain, *args, **kwargs):
        if self.env.context.get("pan_sms_queue"):
            domain = Domain(domain) & (
                Domain("pan_record_step_id", "=", False)
                | Domain("pan_record_step_id.state", "!=", "running")
            )
        return super()._search(domain, *args, **kwargs)

    # ------------------------------------------------------------
    # The campaign's sending
    # ------------------------------------------------------------

    def _pan_send(self, sms_api):
        """One request to the provider for these texts, committed as failed before it goes.
        When the server stops, or the answer does not come, that is what is left."""
        Step = self.env["automation.record.step"]
        self.invalidate_recordset(["state"])
        texts = self.try_lock_for_update().filtered(lambda s: s.state == "outgoing")
        if not texts:
            return
        texts.write({"state": "error", "failure_type": "unknown"})
        Step._pan_checkpoint()
        try:
            # Odoo does this as well, but a conflict has to come before the request.
            texts.sms_tracker_id._lock_tracking_records()
        except CONFLICTS:
            Step._pan_rollback_if_broken()
            texts.write({"state": "outgoing", "failure_type": False})
            Step._pan_checkpoint()
            return
        try:
            with self.env.cr.savepoint():
                texts.with_context(sms_api=sms_api, pan_sms_answer=True)._send(
                    raise_exception=True
                )
        except psycopg2.Error:
            raise
        except Exception as error:
            _logger.warning("Campaign text messages failed", exc_info=True)
            failure_type, reason = "sms_server", Step._pan_error_text(error)
            if isinstance(error, InsufficientCreditError):
                failure_type, reason = "sms_credit", False
            else:
                reason = f"{reason} {Step._pan_cut_off_text()}"
            texts.write({"failure_type": failure_type})
            trackers = texts.with_context(pan_sms_answer=True).sms_tracker_id
            trackers._action_update_from_sms_state(
                "error", failure_type=failure_type, failure_reason=reason
            )
        Step._pan_checkpoint()
