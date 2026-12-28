# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from dateutil.relativedelta import relativedelta

from odoo import Command, fields, models

from .automation_record_step_engine import CONFLICTS


class AutomationRecordStep(models.Model):
    """What an activity does in this database: a to-do, a tag, a mailing list."""

    _inherit = "automation.record.step"

    def _pan_run_activity(self, config_step, env):
        self._pan_run_here("_pan_schedule_activity", config_step, env)

    def _pan_run_tag(self, config_step, env):
        self._pan_run_here("_pan_add_tag", config_step, env)

    def _pan_run_list(self, config_step, env):
        self._pan_run_here("_pan_add_to_list", config_step, env)

    def _pan_run_list_remove(self, config_step, env):
        self._pan_run_here("_pan_remove_from_lists", config_step, env)

    def _pan_run_here(self, method, config_step, env):
        """What stays in this database is saved with its result, a batch at a time. The
        method returns why somebody is left out, if so."""
        done = self.browse()
        for step in self:
            record = env[step.record_id.model].browse(step.record_id.res_id)
            try:
                with self.env.cr.savepoint():
                    left_out = getattr(step, method)(config_step, record)
            except CONFLICTS:
                raise
            except Exception as error:
                step._pan_after_failure(error)
                continue
            if left_out:
                step._pan_not_sent(left_out)
            else:
                done |= step
        done._pan_finish()._trigger_activities()

    def _pan_schedule_activity(self, config_step, record):
        vals = {
            "activity_type_id": config_step.activity_type_id.id,
            "summary": config_step.activity_summary or "",
            "note": config_step.activity_note or "",
            "automation_record_step_id": self.id,
        }
        if config_step.activity_date_deadline_range > 0:
            unit = config_step.activity_date_deadline_range_type or "days"
            vals["date_deadline"] = fields.Date.context_today(record) + relativedelta(
                **{unit: config_step.activity_date_deadline_range}
            )
        user = config_step.activity_user_id
        if config_step.activity_user_type == "generic":
            name = config_step.activity_user_field_id.name
            user = record[name] if name else user.browse()
        # Nobody on the record: it is the campaign's responsible's to look at.
        vals["user_id"] = user[:1].id or record.env.uid
        record.activity_schedule(**vals)

    def _pan_add_tag(self, config_step, record):
        field = config_step._pan_tag_field()
        record[field.name] = [Command.link(config_step._pan_tag().id)]

    def _pan_add_to_list(self, config_step, record):
        """By address: a person can be more than one mailing contact. Who opted out of the
        list stays out."""
        email = record.email_normalized
        if not email:
            return self.env._("Missing email address")
        contacts = record.env["mailing.contact"].search(
            [("email_normalized", "=", email)]
        )
        subscriptions = contacts.subscription_ids.filtered(
            lambda s: s.list_id == config_step.pan_list_id
        )
        if subscriptions:
            opted_out = all(subscriptions.mapped("opt_out"))
            return self.env._("Opted Out") if opted_out else False
        contact = record if record._name == contacts._name else contacts[:1]
        if not contact:
            name = "contact_name" if "contact_name" in record else "name"
            contact = contacts.create({"name": record[name], "email": email})
        record.env["mailing.subscription"].create(
            {"contact_id": contact.id, "list_id": config_step.pan_list_id.id}
        )
        return False

    def _pan_remove_from_lists(self, config_step, record):
        """By address, as for adding. Who opted out stays on the list as opted out: without
        that they could be added again."""
        email = record.email_normalized
        if not email:
            return self.env._("Missing email address")
        record.env["mailing.subscription"].search(
            [
                ("contact_id", "any", [("email_normalized", "=", email)]),
                ("list_id", "in", config_step._pan_leave_lists().ids),
                ("opt_out", "=", False),
            ]
        ).unlink()
        return False
