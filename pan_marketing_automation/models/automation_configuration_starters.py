# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup

from odoo import api, models
from odoo.exceptions import UserError

from .mail_render_mixin import CONFIRM
from .mailing_mailing import CATALOG, CODE

MODULE = "pan_marketing_automation"
# In a mail's template: becomes the name of the recipient.
NAME = Markup("%%NAME%%")
NAME_FIELD = Markup('<t t-out="object.%s">%s</t>')


class AutomationConfiguration(models.Model):
    """The starter campaigns: a campaign with its mails, to edit and start."""

    _inherit = "automation.configuration"

    @api.model
    def _pan_starters(self):
        """In the order of the screen. ``model`` decides whether it works here, and
        ``right`` whether this user can run it."""
        misc, marketing = self.env._("Misc"), self.env._("Marketing")
        return {
            "tag": {
                "group": misc,
                "name": self.env._("Tag Who Clicks"),
                "text": self.env._("Contacts who click get a tag"),
                "icon": "fa-tag",
                "model": "mailing.contact",
                "only_new": False,
            },
            "prospect": {
                "group": misc,
                "name": self.env._("Commercial Prospection"),
                "text": self.env._("A free catalog, and a call for who looks at it"),
                "icon": "fa-book",
                "model": "res.partner",
                "only_new": False,
                # Contacts are everybody: Start asks for the tag.
                "domain": "[('category_id', 'in', [])]",
            },
            "welcome": {
                "group": marketing,
                "name": self.env._("Welcome"),
                "text": self.env._("A mail and a reminder, bounced addresses leave"),
                "icon": "fa-hand-peace-o",
                "model": "mailing.contact",
            },
            "double_opt_in": {
                "group": marketing,
                "name": self.env._("Double Opt-in"),
                "text": self.env._("New contacts confirm their address"),
                "icon": "fa-check-square-o",
                "model": "mailing.contact",
            },
            **self._pan_starters_crm(),
            **self._pan_starters_ecommerce(),
        }

    @api.model
    def pan_get_starters(self):
        """The starter campaigns that work with the apps and the rights of this user."""
        if not self.has_access("create"):
            return []
        return [
            {"key": key, **starter}
            for key, starter in self._pan_starters().items()
            if starter["model"] in self.env
            and self.env[starter["model"]].has_access("write")
            and self.env.user.has_groups(starter.get("right", "base.group_user"))
        ]

    @api.model
    def pan_create_starter(self, key):
        """Make the campaign and open it. Nobody gets anything until Start."""
        starters = {starter["key"]: starter for starter in self.pan_get_starters()}
        if key not in starters:
            raise UserError(self.env._("This starter campaign does not work here."))
        starter = starters[key]
        campaign = self.create(
            {
                "name": starter["name"],
                "model_id": self.env["ir.model"]._get(starter["model"]).id,
                "pan_only_new": starter.get("only_new", True),
                "pan_known_contact": starter.get("known_contact", False),
                "editable_domain": starter.get("domain", "[]"),
            }
        )
        getattr(campaign, f"_pan_starter_{key}")()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": campaign.id,
            "views": [(False, "form")],
        }

    # ------------------------------------------------------------
    # The campaigns
    # ------------------------------------------------------------

    def _pan_starter_welcome(self):
        _ = self.env._
        first = self._pan_starter_mail("welcome", _("Welcome"), _("Welcome!"))
        self._pan_starter_step(
            _("Remove Bounced Address"),
            step_type="list_remove",
            parent_id=first.id,
            trigger_type="mail_bounce",
        )
        self._pan_starter_mail(
            "reminder",
            _("Reminder"),
            _("Did you see our welcome?"),
            parent_id=first.id,
            trigger_type="mail_not_open",
            trigger_interval=3,
            trigger_interval_type="days",
        )

    def _pan_starter_double_opt_in(self):
        _ = self.env._
        first = self._pan_starter_mail(
            "confirm", _("Confirm"), _("Please confirm your email address")
        )
        self._pan_starter_step(
            _("Add to Confirmed"),
            step_type="list",
            pan_list_id=self._pan_starter_record(
                "mailing.list", "starter_list_confirmed", {"name": _("Confirmed")}
            ).id,
            parent_id=first.id,
            trigger_type="mail_confirm",
        )

    def _pan_starter_tag(self):
        _ = self.env._
        first = self._pan_starter_mail("news", _("News"), _("Something new for you"))
        tag = self._pan_starter_record(
            "res.partner.category",
            "starter_tag_interested",
            {"name": _("Interested")},
        )
        self._pan_starter_step(
            _("Tag"),
            step_type="tag",
            pan_tag_ref=f"{tag._name},{tag.id}",
            parent_id=first.id,
            trigger_type="mail_click",
        )

    def _pan_starter_prospect(self):
        _ = self.env._
        first = self._pan_starter_mail(
            "catalog", _("Catalog"), _("Our catalog, for free")
        )
        again = self._pan_starter_mail(
            "catalog_reminder",
            _("Reminder"),
            _("Did you see our catalog?"),
            parent_id=first.id,
            trigger_type="mail_not_open",
            trigger_interval=5,
            trigger_interval_type="days",
        )
        for mail in (first, again):
            self._pan_starter_activity(
                _("Call"),
                _("Looked at our catalog"),
                parent_id=mail.id,
                trigger_type="mail_click",
            )
            self._pan_starter_activity(
                _("Answer"),
                _("Replied to our catalog"),
                kind="todo",
                parent_id=mail.id,
                trigger_type="mail_reply",
            )

    # ------------------------------------------------------------
    # Their parts
    # ------------------------------------------------------------

    def _pan_starter_step(self, name, **vals):
        return self.env["automation.configuration.step"].create(
            {"name": name, "configuration_id": self.id, **vals}
        )

    def _pan_starter_activity(self, name, summary, kind="call", **vals):
        """A call or to-do for the salesperson of the record. Without one Odoo gives it to
        the campaign's responsible."""
        return self._pan_starter_step(
            name,
            step_type="activity",
            activity_type_id=self.env.ref(f"mail.mail_activity_data_{kind}").id,
            activity_summary=summary,
            activity_user_type="generic",
            activity_user_field_id=self.env["ir.model.fields"]
            ._get(self.model, "user_id")
            .id,
            **vals,
        )

    def _pan_starter_mail(self, template, name, subject, **vals):
        """An activity with its mail, made from a template of this module."""
        step = self._pan_starter_step(name, step_type="mailing", **vals)
        company = self.company_id or self.env.company
        base_url = self.get_base_url()
        body = self.env["ir.qweb"]._render(
            f"{MODULE}.starter_mail_{template}",
            {
                "company": company,
                "site": company.website or base_url,
                "confirm_url": f"{base_url}{CONFIRM}",
                "name": NAME,
                "code": CODE,
                "catalog": CATALOG,
            },
        )
        # An order's own name is its number.
        names = {"crm.lead": "contact_name", "sale.order": "partner_id.name"}
        field = names.get(self.model, "name")
        body = body.replace(NAME, NAME_FIELD % (field, self.env._("there")))
        self.env["mailing.mailing"].create(
            {
                "subject": subject,
                "body_arch": body,
                "body_html": body,
                "mailing_model_id": self.model_id.id,
                "pan_automation_step_id": step.id,
            }
        )
        return step

    @api.model
    def _pan_starter_record(self, model, name, vals):
        """A list, tag or action that a starter campaign uses, made when it is first needed.
        Not under the name of this module: uninstalling it would delete them."""
        xmlid = f"__custom__.pan_marketing_{name}"
        record = self.env.ref(xmlid, raise_if_not_found=False)
        if not record:
            record = self.env[model].sudo().create(vals)
            self.env["ir.model.data"].sudo()._update_xmlids(
                [{"xml_id": xmlid, "record": record, "noupdate": True}]
            )
        return record.sudo(False)
