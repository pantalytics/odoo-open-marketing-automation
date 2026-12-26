# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class Base(models.AbstractModel):
    _inherit = "base"

    def _pan_opt_out_email(self):
        """The address this record's person can have opted out with."""
        self.ensure_one()
        record = self.sudo()
        if "email_normalized" not in record._fields:
            record = record._mail_get_partners()[record.id][:1]
        return record.email_normalized


class SmsComposer(models.TransientModel):
    _inherit = "sms.composer"

    def _pan_record_steps(self):
        """The participants' activities by record. Our own code puts them in the context;
        from outside only plain values can come, and those do not count."""
        steps = self.env.context.get("pan_record_steps")
        if not isinstance(steps, models.BaseModel):
            return {}
        return {step.record_id.res_id: step for step in steps}

    def _prepare_mass_sms_values(self, records):
        result = super()._prepare_mass_sms_values(records)
        for res_id, step in self._pan_record_steps().items():
            if res_id in result:
                result[res_id]["pan_record_step_id"] = step.id
        return result

    def _prepare_mass_sms_trace_values(self, record, sms_values):
        vals = super()._prepare_mass_sms_trace_values(record, sms_values)
        step = self._pan_record_steps().get(record.id)
        if step:
            vals["pan_record_step_id"] = step.id
        return vals

    def _get_optout_record_ids(self, records, recipients_info):
        """Who opted out of the campaign's mailing lists, with this number or with the
        email address, whatever the audience is. As Odoo: somebody still on another of
        these lists stays."""
        result = super()._get_optout_record_ids(records, recipients_info)
        lists = self.mailing_id.sudo().pan_configuration_id.pan_mailing_list_ids
        if not lists:
            return result
        people = {
            record.id: (
                recipients_info[record.id]["sanitized"],
                record._pan_opt_out_email(),
            )
            for record in records
        }
        numbers = {number for number, _email in people.values() if number}
        emails = {email for _number, email in people.values() if email}
        opted_out = {}
        subscriptions = (
            self.env["mailing.subscription"]
            .sudo()
            .with_context(active_test=False)
            .search_fetch(
                [
                    ("list_id", "in", lists.ids),
                    "|",
                    ("contact_id.phone_sanitized", "in", list(numbers)),
                    ("contact_id.email_normalized", "in", list(emails)),
                ],
                ["contact_id", "opt_out"],
            )
        )
        for subscription in subscriptions:
            contact = subscription.contact_id
            for key in (contact.phone_sanitized, contact.email_normalized):
                if key:
                    before = opted_out.get(key, True)
                    opted_out[key] = before and subscription.opt_out
        return [
            *result,
            *(
                res_id
                for res_id, keys in people.items()
                if any(opted_out.get(key) for key in keys)
            ),
        ]

    def _get_done_record_ids(self, records, recipients_info):
        """Who had this message already, at the same number through another record."""
        result = super()._get_done_record_ids(records, recipients_info)
        mailing = self.mailing_id.sudo()
        if not mailing.pan_configuration_id or not self._pan_record_steps():
            return result
        numbers = {info["sanitized"] for info in recipients_info.values()} - {False}
        had = {
            number
            for (number,) in self.env["mailing.trace"]
            .sudo()
            ._read_group(
                [
                    ("mass_mailing_id", "=", mailing.id),
                    ("pan_record_step_id", "!=", False),
                    ("sms_number", "in", list(numbers)),
                    ("trace_status", "not in", ["cancel", "error"]),
                ],
                ["sms_number"],
            )
        }
        return [
            *result,
            *(r.id for r in records if recipients_info[r.id]["sanitized"] in had),
        ]
