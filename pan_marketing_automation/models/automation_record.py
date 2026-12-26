# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import SQL


class AutomationRecord(models.Model):
    _inherit = "automation.record"

    configuration_id = fields.Many2one(index=True)
    pan_end_reason = fields.Selection(
        [
            ("removed", "Taken out by hand"),
            ("deleted", "Record deleted"),
            ("archived", "Record archived"),
        ],
        string="Left Because",
        readonly=True,
    )
    pan_unsubscribed = fields.Boolean("Unsubscribed", readonly=True)

    _pan_once = models.UniqueIndex(
        "(configuration_id, model, res_id) WHERE is_test IS NOT TRUE AND res_id <> 0",
        "This record is in the campaign already.",
    )

    @api.depends("automation_step_ids.state")
    def _compute_state(self):
        for participant in self:
            open_steps = participant.automation_step_ids.filtered(
                lambda step: step.state in ("scheduled", "running")
            )
            participant.state = "run" if open_steps else "done"

    @api.depends("res_id", "model", "is_orphan_record")
    @api.depends_context("uid")
    def _compute_name(self):
        """The record's name, for who may read the record. This is also what another
        record that links here shows, which Odoo reads without looking at rights."""
        self.name = False
        self.filtered("is_orphan_record").name = self.env._("Deleted record")
        for model, participants in self.filtered("res_id").grouped("model").items():
            if model not in self.env:
                continue
            records = self.env[model].browse(participants.mapped("res_id")).exists()
            readable = set(
                records.sudo(self.env.uid == 1)._filtered_access("read")._ids
            )
            for participant in participants:
                if participant.res_id in readable:
                    participant.name = records.browse(participant.res_id).display_name
                elif participant.res_id in records._ids:
                    participant.name = self.env._("Participant %s", participant.id)
                else:
                    participant.name = self.env._("Deleted record")

    # ------------------------------------------------------------
    # Rights
    # ------------------------------------------------------------

    @api.model
    def _search(
        self, domain, offset=0, limit=None, order=None, *, bypass_access=False, **kwargs
    ):
        """Participants of records the user may read. In the query itself: a list of
        10,000 is not read to show 80 of them."""
        if not self.env.su and not bypass_access:
            self.browse().check_access("read")
            rules = self.env["ir.rule"]._compute_domain(self._name, "read")
            domain = Domain(domain) & rules & self._pan_readable_domain()
            return super()._search(
                domain,
                offset=offset,
                limit=limit,
                order=order,
                bypass_access=True,
                **kwargs,
            )
        return super()._search(
            domain,
            offset=offset,
            limit=limit,
            order=order,
            bypass_access=bypass_access,
            **kwargs,
        )

    @api.model
    def _pan_readable_domain(self):
        used = (
            self.env["automation.configuration"].sudo().with_context(active_test=False)
        )
        readable = Domain("res_id", "=", False)
        for (model,) in used._read_group([], ["model_id"]):
            Model = self.env.get(model.model)
            if Model is None or not Model.has_access("read"):
                continue
            records = Model.with_context(active_test=False)._search([])
            readable |= Domain("model", "=", model.model) & Domain.custom(
                to_sql=lambda participant, alias, query, records=records: SQL(
                    "%s IN %s", SQL.identifier(alias, "res_id"), records.subselect()
                )
            )
        return readable

    @api.ondelete(at_uninstall=False)
    def _unlink_except_real(self):
        if any(not participant.is_test for participant in self.sudo()):
            raise UserError(
                self.env._(
                    "A participant cannot be deleted. Take it out of the campaign."
                )
            )

    # ------------------------------------------------------------
    # Ending
    # ------------------------------------------------------------

    def action_pan_remove(self):
        """Take somebody out by hand: nothing that was planned happens."""
        self.browse().check_access("write")
        self.check_access("read")
        self.sudo()._pan_end("removed")

    def _pan_end(self, reason):
        participants = self.filtered(lambda p: not p.pan_end_reason)
        if not participants:
            return
        vals = {"pan_end_reason": reason}
        if reason == "deleted":
            vals.update(is_orphan_record=True, res_id=False)
        participants.write(vals)
        participants.automation_step_ids.filtered(
            lambda step: step.state == "scheduled"
        )._pan_cancel_ended()
        participants._pan_take_back()

    def _pan_take_back(self):
        """Their mails that wait in a batch that is going out now."""
        if self:
            Step = self.env["automation.record.step"]
            Step._pan_take_back(SQL("s.record_id IN %s", tuple(self.ids)))

    def _pan_opt_out(self):
        """No more mails for these participants. What does not send a mail goes on."""
        self.write({"pan_unsubscribed": True})
        types = self.env["automation.record.step"]._pan_opt_out_types()
        planned = self.automation_step_ids.filtered(
            lambda step: step.state == "scheduled" and step.step_type in types
        )
        planned._pan_not_sent(self.env._("Opted Out"))
        self._pan_take_back()

    def _pan_records(self):
        """The records of these participants that exist, by id."""
        records = {}
        for model, participants in self.filtered("res_id").grouped("model").items():
            found = (
                self.env[model].sudo().browse(participants.mapped("res_id")).exists()
            )
            records.update({record.id: record for record in found})
        return records
