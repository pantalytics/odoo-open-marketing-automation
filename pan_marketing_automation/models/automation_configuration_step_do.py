# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models

TAGS = {
    "mailing.contact": "tag_ids",
    "res.partner": "category_id",
    "crm.lead": "tag_ids",
}


class AutomationConfigurationStep(models.Model):
    """Add Tag and Add to Mailing List: activities on the record itself."""

    _inherit = "automation.configuration.step"

    pan_tag_model_id = fields.Many2one("ir.model", compute="_compute_pan_choices")
    pan_type_choices = fields.Json(compute="_compute_pan_choices")
    pan_tag_ref = fields.Reference(
        "_selection_pan_tag", string="Tag", help="The tags of the target."
    )
    pan_list_id = fields.Many2one(
        "mailing.list", string="Mailing List", index="btree_not_null"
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

    @api.depends("configuration_id.model_id")
    def _compute_pan_choices(self):
        every = [key for key, _name in self._fields["step_type"].selection]
        for step in self:
            field = step._pan_tag_field()
            model = field.comodel_name if field else False
            step.pan_tag_model_id = self.env["ir.model"].sudo()._get(model).id
            Model = self.env.get(step.configuration_id.model)
            fits = {
                "tag": field,
                "list": Model is not None and "email_normalized" in Model._fields,
            }
            step.pan_type_choices = [key for key in every if fits.get(key, True)]
