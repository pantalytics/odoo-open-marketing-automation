# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import closing

from odoo import api, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.orm.domains import DomainAnd, DomainCondition, DomainNot, DomainOr


class AutomationConfiguration(models.Model):
    """What may be wrong with who a campaign is for: at Start, and when it is changed."""

    _inherit = "automation.configuration"

    # ------------------------------------------------------------
    # The target
    # ------------------------------------------------------------

    def write(self, vals):
        if "model_id" in vals:
            self._pan_check_keeps_target(vals["model_id"])
        return super().write(vals)

    def _pan_check_keeps_target(self, model_id):
        """A participant is an id of the target. With another one it is somebody else."""
        changed = self.filtered(lambda c: c.model_id.id != model_id)
        used = (
            self.env["automation.record"]
            .sudo()
            .search(
                [("configuration_id", "in", changed.ids), ("is_test", "=", False)],
                limit=1,
            )
        )
        if used:
            raise UserError(
                self.env._(
                    'Campaign "%s" has had participants, so its target cannot change.',
                    used.configuration_id.name,
                )
            )

    @api.constrains("filter_id", "model_id")
    def _check_pan_filter_target(self):
        for campaign in self.sudo().filtered("filter_id"):
            if campaign.filter_id.model_id != campaign.model_id:
                raise ValidationError(
                    self.env._(
                        'The filter "%(filter)s" is not for the target of campaign '
                        '"%(campaign)s".',
                        filter=campaign.filter_id.name,
                        campaign=campaign.name,
                    )
                )

    # ------------------------------------------------------------
    # The audience
    # ------------------------------------------------------------

    def _pan_audience_problem(self):
        """What is missing in who the campaign is for, in words."""
        if not self._pan_has_audience():
            return self.env._("Choose a mailing list, or All Contacts.")
        return self._pan_unfilled(self._pan_filter)

    def _pan_check_audience(self):
        if problem := self._pan_audience_problem():
            raise UserError(problem)

    def _pan_find_sample(self):
        """Somebody the campaign is for. An error says what is wrong with its filter."""
        env = self._pan_env()
        try:
            with closing(self.env.cr.savepoint()):
                env[self.model].check_access("read")
                return env[self.model].search(self._pan_domain(env), limit=1)
        except Exception as error:
            raise UserError(
                self.env._("The audience does not work: %s", self._pan_words(error))
            ) from error

    def _pan_check_running(self):
        """Of campaigns that run, what decides who gets in was changed."""
        for campaign in self:
            campaign._pan_find_sample()
            campaign._pan_check_audience()

    def _pan_unfilled(self, get_filter):
        """What is not filled in yet in a filter of this campaign, in words."""
        try:
            empty = self._pan_empty_condition(get_filter())
        except Exception:  # what is wrong with it is said when it is tried
            return False
        return empty and self.env._(
            'Fill in "%s" in the filter.', self._pan_path_label(empty.field_expr)
        )

    def _pan_empty_condition(self, domain, negated=False):
        """The condition whose value is not filled in. It leaves nobody or everybody. Next
        to an OR one that leaves nobody does no harm."""
        if isinstance(domain, DomainNot):
            return self._pan_empty_condition(domain.child, not negated)
        if isinstance(domain, (DomainAnd, DomainOr)):
            empty = [
                self._pan_empty_condition(child, negated) for child in domain.children
            ]
            if isinstance(domain, DomainOr) == negated or all(empty):
                return next(filter(None, empty), None)
            nobody = "not in" if negated else "in"
            return next((x for x in empty if x and x.operator != nobody), None)
        if not isinstance(domain, DomainCondition):
            return None
        operator, value = domain.operator, domain.value
        # 0 is a value. "Starts with" nothing is saved as "%".
        nothing = value is False or (
            isinstance(value, str) and not value.strip().strip("%")
        )
        if operator in ("in", "not in", "child_of", "parent_of"):
            unfilled = isinstance(value, (list, tuple, set)) and not value
        elif operator.endswith("like") or operator in ("=?", "<", ">", "<=", ">="):
            unfilled = nothing
        elif operator in ("=", "!="):  # with False or "" it is "is (not) set"
            unfilled = nothing and value not in (False, "")
            unfilled = unfilled and (operator == "!=") != negated
        elif operator in ("any", "not any") and isinstance(value, (list, Domain)):
            inner = Domain(value)
            unfilled = inner.is_true() or self._pan_empty_condition(inner)
        else:
            unfilled = False
        return domain if unfilled else None

    def _pan_path_label(self, path):
        """The name on the screen of the last field of a path."""
        Model, label = self.env[self.model], path
        for name in path.split("."):
            field = Model._fields.get(name) if Model is not None else None
            if field is None:
                break
            label = field._description_string(self.env)
            Model = self.env[field.comodel_name] if field.relational else None
        return label

    def _pan_check_keeps_list(self):
        for campaign in self:
            if not campaign.pan_mailing_list_ids:
                raise UserError(
                    self.env._(
                        "A running campaign keeps a mailing list. Stop it first."
                    )
                )
