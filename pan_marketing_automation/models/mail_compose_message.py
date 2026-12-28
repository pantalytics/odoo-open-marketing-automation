# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.tools import SQL


class MailComposeMessage(models.TransientModel):
    _inherit = "mail.compose.message"

    def _pan_from_context(self, key):
        """Records that our own code put in the context. From outside only plain values
        can come, and those do not count."""
        value = self.env.context.get(key)
        return value if isinstance(value, models.BaseModel) else None

    def _prepare_mail_values(self, res_ids):
        result = super()._prepare_mail_values(res_ids)
        steps = self._pan_from_context("pan_record_steps")
        for step in steps or ():
            vals = result.get(step.record_id.res_id)
            if vals is None:
                continue
            vals["pan_record_step_id"] = step.id
            vals["body_html"] = step._pan_with_confirm(vals.get("body_html") or "")
            if step.step_type == "mail":  # OCA's tracking of opens and clicks
                vals["automation_record_step_id"] = step.id
            for command in vals.get("mailing_trace_ids") or []:
                command[2]["pan_record_step_id"] = step.id
        return result

    def _get_optout_emails(self, mail_values_dict):
        """Who unsubscribed from the campaign's mailing lists, its filter's as well.
        As Odoo: somebody still on another of these lists stays."""
        emails = super()._get_optout_emails(mail_values_dict)
        campaign = self._pan_from_context("pan_campaign")
        lists = campaign._pan_lists() if campaign else None
        addresses = self._pan_addresses(mail_values_dict) if lists else None
        if not addresses:
            return emails
        self.env["mailing.subscription"].flush_model(
            ["contact_id", "list_id", "opt_out"]
        )
        self.env["mailing.contact"].flush_model(["email_normalized"])
        rows = self.env.execute_query(
            SQL(
                """SELECT contact.email_normalized
                     FROM mailing_subscription subscription
                     JOIN mailing_contact contact ON contact.id = subscription.contact_id
                    WHERE subscription.list_id IN %s AND contact.email_normalized IN %s
                    GROUP BY contact.email_normalized
                   HAVING BOOL_AND(COALESCE(subscription.opt_out, FALSE))""",
                tuple(lists.ids),
                tuple(addresses),
            )
        )
        return [*emails, *(row[0] for row in rows)]

    def _get_done_emails(self, mail_values_dict):
        """Who had this mail already, at the same address through another record."""
        emails = super()._get_done_emails(mail_values_dict)
        mailing = self.mass_mailing_id.sudo()
        addresses = (
            self._pan_addresses(mail_values_dict)
            if mailing.pan_configuration_id
            else None
        )
        if not addresses or not self._pan_from_context("pan_record_steps"):
            return emails
        traces = (
            self.env["mailing.trace"]
            .sudo()
            ._read_group(
                [
                    ("mass_mailing_id", "=", mailing.id),
                    ("email", "in", list(addresses)),
                    ("trace_status", "not in", ["cancel", "error"]),
                ],
                ["email"],
            )
        )
        return [*emails, *(email for (email,) in traces)]

    def _process_mail_values_state(self, mail_values_dict):
        """One mail to an address, also when the text differs by a name in it."""
        result = super()._process_mail_values_state(mail_values_dict)
        if not self.mass_mailing_id or not self._pan_from_context("pan_record_steps"):
            return result
        recipients = self._get_recipients_data(mail_values_dict)
        seen = set()
        for res_id, vals in mail_values_dict.items():
            addresses = set(recipients[res_id]["mail_to_normalized"])
            if vals.get("state") == "cancel" or not addresses:
                continue
            if addresses <= seen:
                vals.update(state="cancel", failure_type="mail_dup")
            seen |= addresses
        return result

    def _pan_addresses(self, mail_values_dict):
        recipients = self._get_recipients_data(mail_values_dict)
        return {
            email
            for info in recipients.values()
            for email in info["mail_to_normalized"]
        }
