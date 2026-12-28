# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

from .automation_configuration import RUNNING

TAGS = {
    "mailing.contact": "tag_ids",
    "res.partner": "category_id",
    "crm.lead": "tag_ids",
}
TAG_MODELS = ("res.partner.category", "crm.tag")
NEEDED = {
    "mail.template": ("mail_template_id", ("step_type", "=", "mail")),
    "ir.actions.server": ("server_action_id", ("step_type", "=", "action")),
    "ir.model.fields": ("trigger_date_field_id", ("trigger_date_kind", "=", "date")),
}


class AutomationConfigurationStep(models.Model):
    """Add Tag, Add to and Remove from Mailing List: activities on the record itself."""

    _inherit = "automation.configuration.step"

    pan_tag_model_id = fields.Many2one("ir.model", compute="_compute_pan_choices")
    pan_type_choices = fields.Json(compute="_compute_pan_choices")
    pan_tag_ref = fields.Reference(
        "_selection_pan_tag", string="Tag", help="The tags of the target."
    )
    pan_list_id = fields.Many2one(
        "mailing.list", string="Mailing List", index="btree_not_null"
    )
    pan_missing_list = fields.Char(
        "Missing Mailing List",
        readonly=True,
        help="The mailing list of an imported activity that is not here. Without this "
        "Remove from Mailing List would be about the campaign's own lists.",
    )

    @api.model
    def _selection_pan_tag(self):
        kinds = {
            self.env[model]._fields[name].comodel_name
            for model, name in TAGS.items()
            if model in self.env
        }
        return [(kind, self.env[kind]._description) for kind in sorted(kinds)]

    def _pan_tag_field(self):
        Model = self.env.get(self.configuration_id.model)
        name = TAGS.get(self.configuration_id.model)
        return Model._fields[name] if Model is not None and name else None

    def _pan_tag(self):
        """The tag, when it is there and one for this target."""
        tag, field = self.sudo().pan_tag_ref, self._pan_tag_field()
        if not tag or not field or tag._name != field.comodel_name:
            return None
        return tag.exists()

    @api.model
    def _pan_used_by_running(self, domain):
        """An activity of a running campaign that fits the domain."""
        running = [("configuration_id.state", "in", RUNNING)]
        return self.sudo().search([*running, *domain], limit=1)

    @api.model
    def _pan_check_tags_unused(self, tags):
        """Without its tag an activity leaves everybody out. The tags below a deleted
        one go with it, in the database."""
        if tags._parent_name in tags._fields:
            tags = tags.sudo().with_context(active_test=False)
            tags = tags.search([("id", "child_of", tags.ids)])
        names = [f"{tag._name},{tag.id}" for tag in tags]
        step = self._pan_used_by_running(
            [("step_type", "=", "tag"), ("pan_tag_ref", "in", names)]
        )
        if step:
            raise UserError(
                self.env._(
                    'The running campaign "%s" adds this tag. Stop it first.',
                    step.configuration_id.name,
                )
            )

    @api.model
    def _pan_check_unused(self, records):
        """Without what it does, or the date it counts from, an activity leaves everybody
        out too."""
        field, kind = NEEDED[records._name]
        step = self._pan_used_by_running([kind, (field, "in", records.ids)])
        if step:
            raise UserError(
                self.env._(
                    'The running campaign "%s" uses this. Stop it first.',
                    step.configuration_id.name,
                )
            )

    def _pan_leave_lists(self):
        """The lists that Remove from Mailing List is about: the one chosen, or else the
        campaign's own."""
        step = self.sudo().with_context(active_test=False)
        if step.pan_list_id or step.pan_missing_list:
            return step.pan_list_id
        try:
            return step.configuration_id._pan_lists()
        except Exception:  # its filter does not work, which Start says
            return step.configuration_id.pan_mailing_list_ids

    def _pan_list_vals(self, name):
        """The mailing list of this name, for an imported activity."""
        found = self.env["mailing.list"].search([("name", "=", name)], limit=2)
        if len(found) == 1:
            return {"pan_list_id": found.id}
        return {"pan_missing_list": name}

    @api.depends("configuration_id.model_id")
    def _compute_pan_choices(self):
        every = [key for key, _name in self._fields["step_type"].selection]
        for step in self:
            field = step._pan_tag_field()
            model = field.comodel_name if field else False
            step.pan_tag_model_id = self.env["ir.model"].sudo()._get(model).id
            Model = self.env.get(step.configuration_id.model)
            has_address = Model is not None and "email_normalized" in Model._fields
            fits = {"tag": field, "list": has_address, "list_remove": has_address}
            step.pan_type_choices = [key for key in every if fits.get(key, True)]
