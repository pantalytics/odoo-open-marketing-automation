# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


def _is_automatic(message):
    """The headers say that a program wrote it, such as an out-of-office (RFC 3834 and
    what was used before it). ``X-Auto-Response-Suppress`` says nothing about who wrote
    it: Outlook puts it on mails of people as well."""

    def values(name):
        return [str(v).split(";")[0].strip().lower() for v in message.get_all(name, [])]

    return (
        any(value not in ("", "no") for value in values("Auto-Submitted"))
        or any(
            value != "no" for value in values("X-Autoreply") + values("X-Autorespond")
        )
        or "auto_reply" in values("Precedence")
    )


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    @api.model
    def _message_route_process(self, message, message_dict, routes):
        """An automatic answer to a campaign's mail lands as any other, but nobody read
        the mail or replied to it."""
        if _is_automatic(message):
            self = self.with_context(pan_automatic_answer=True)
        return super()._message_route_process(message, message_dict, routes)
