# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from ast import literal_eval

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain


def _literal(text):
    """A filter as a value, to compare two of them however they are written."""
    try:
        return repr(
            [tuple(c) if isinstance(c, list) else c for c in literal_eval(text)]
        )
    except (ValueError, SyntaxError, TypeError):
        return text


class AutomationConfiguration(models.Model):
    """The favorite filters, archived records, and the records behind a number."""

    _inherit = "automation.configuration"

    pan_favorite_id = fields.Many2one(
        "mailing.filter",
        string="Favorite Filter",
        compute="_compute_pan_favorite_id",
        readonly=False,
        domain="[('mailing_model_id', '=', model_id)]",
    )
    pan_include_archived = fields.Boolean(
        "Include Archived", help="Archived records get in too, and stay in."
    )
    pan_can_include_archived = fields.Boolean(
        compute="_compute_pan_can_include_archived"
    )

    # ------------------------------------------------------------
    # Favorite filters
    # ------------------------------------------------------------

    @api.depends("editable_domain", "filter_id", "model_id")
    def _compute_pan_favorite_id(self):
        """The favorite that says the same as the filter. Nothing is linked: the filter
        is a copy, and a favorite that changes later has no part in the campaign."""
        Favorite = self.env["mailing.filter"]
        known = (
            Favorite.search([("mailing_model_id", "in", self.model_id.ids)])
            if Favorite.has_access("read")
            else Favorite
        )
        for campaign in self:
            wanted = _literal(campaign.editable_domain or "[]")
            same = known.filtered(
                lambda f, campaign=campaign, wanted=wanted: (
                    f.mailing_model_id == campaign.model_id
                    and _literal(f.mailing_domain) == wanted
                )
            )
            if campaign.filter_id or wanted == "[]":
                same = Favorite
            campaign.pan_favorite_id = same[:1]

    @api.onchange("pan_favorite_id")
    def _onchange_pan_favorite(self):
        if self.pan_favorite_id.mailing_model_id == self.model_id and self.model_id:
            self.editable_domain = self.pan_favorite_id.mailing_domain

    @api.model
    def pan_save_favorite(self, name, model_id, domain):
        """Save a filter as a favorite of this user. Returns its id."""
        name = name.strip()
        Favorite = self.env["mailing.filter"]
        mine = Favorite.search(
            [("mailing_model_id", "=", model_id), ("create_uid", "=", self.env.uid)]
        )
        if name.casefold() in (known.name.strip().casefold() for known in mine):
            raise UserError(
                self.env._('You have a favorite filter "%s" already.', name)
            )
        campaign = self.new({"model_id": model_id, "editable_domain": domain})
        if problem := campaign._pan_unfilled(campaign._pan_filter):
            raise UserError(problem)
        return Favorite.create(
            {"name": name, "mailing_model_id": model_id, "mailing_domain": domain}
        ).id

    # ------------------------------------------------------------
    # Archived records
    # ------------------------------------------------------------

    @api.depends("model_id")
    def _compute_pan_can_include_archived(self):
        for campaign in self:
            Model = self.env.get(campaign.model_id.sudo().model)
            campaign.pan_can_include_archived = (
                Model is not None and self._pan_archives(Model)
            )

    @api.model
    def _pan_archives(self, Model):
        """Records of this model can be archived, and the database knows which are."""
        field = Model._fields.get(Model._active_name) if Model._active_name else None
        return field is not None and field.name == "active" and bool(field.store)

    def _pan_archived_domain(self, Model):
        """A condition on Active makes Odoo look at archived records as well."""
        if self.pan_include_archived and self._pan_archives(Model):
            return Domain("active", "in", [True, False])
        return Domain.TRUE

    @api.onchange("model_id")
    def _onchange_pan_archives(self):
        if not self.pan_can_include_archived:
            self.pan_include_archived = False

    # ------------------------------------------------------------
    # The records behind a number
    # ------------------------------------------------------------

    def action_pan_view_audience(self):
        """The records that Records to Add counts."""
        self.ensure_one()
        return self._pan_view_records(
            self._fields["pan_audience_count"]._description_string(self.env),
            lambda: [row[0] for row in self.env.execute_query(self._pan_candidates())],
        )

    def _pan_view_records(self, name, find):
        """A list of the records that ``find`` returns the ids of. The campaign counts
        what its responsible reads; the list has what the one who clicks may read."""
        self._pan_check_target()
        if not self.model_id:
            return False
        Model = self.env[self.model_id.sudo().model].with_context(active_test=False)
        Model.check_access("read")
        try:
            with self.env.cr.savepoint():
                ids = find()
        except Exception as error:
            raise UserError(
                self.env._("The audience does not work: %s", error)
            ) from error
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": Model._name,
            "view_mode": "list,form",
            "domain": [("id", "in", Model.search([("id", "in", ids)]).ids)],
            "context": {"create": False, "active_test": False},
        }
