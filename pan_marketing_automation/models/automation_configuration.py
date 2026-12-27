# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import closing

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL, email_normalize

RUNNING = ("periodic", "ondemand")


class AutomationConfiguration(models.Model):
    _inherit = "automation.configuration"

    is_periodic = fields.Boolean(default=True)
    company_id = fields.Many2one(default=lambda self: self._pan_default_company())
    state = fields.Selection(copy=False)
    pan_user_id = fields.Many2one(
        "res.users",
        string="Responsible",
        default=lambda self: self.env.user,
        domain=[("share", "=", False)],
        copy=False,
        tracking=True,
        help="The campaign runs with this user's language, time zone and access rights.",
    )
    pan_mailing_list_ids = fields.Many2many(
        "mailing.list",
        "pan_automation_configuration_mailing_list_rel",
        string="Mailing Lists",
        context={"active_test": False},
        help="Members of these lists get in. The unsubscribe link takes them off.",
    )
    pan_utm_campaign_id = fields.Many2one(
        "utm.campaign", string="UTM Campaign", copy=False, readonly=True
    )
    pan_overdue_count = fields.Integer(
        "Overdue Activities", compute="_compute_pan_overdue_count"
    )

    @api.model
    def _pan_default_company(self):
        """With several companies the one somebody works in: its records, its name."""
        several = self.env["res.company"].sudo().search_count([], limit=2) > 1
        return self.env.company if several else False

    @api.depends("state", "active")
    def _compute_pan_overdue_count(self):
        due = self.env["automation.record.step"].sudo()._pan_due_domain(running=False)
        counts = dict(
            self.env["automation.record.step"]
            .sudo()
            ._read_group(
                due & fields.Domain("configuration_id", "in", self._origin.ids),
                ["configuration_id"],
                ["__count"],
            )
        )
        for campaign in self:
            campaign.pan_overdue_count = counts.get(campaign._origin, 0)

    @api.depends()
    def _compute_activity_count(self):
        super()._compute_activity_count()
        counts = dict(
            self.env["automation.record.step"]._read_group(
                [
                    ("configuration_id", "in", self.ids),
                    ("step_type", "in", self._pan_mailing_step_types()),
                    ("state", "=", "done"),
                    ("is_test", "=", False),
                ],
                ["configuration_id"],
                ["__count"],
            )
        )
        for campaign in self:
            campaign.activity_mail_count += counts.get(campaign._origin, 0)

    @api.model
    def _pan_mailing_step_types(self):
        """The step types that send a mailing.mailing, whose traces tell what happened."""
        return ["mailing"]

    @api.depends("state")
    def _compute_next_execution_date(self):
        # The job itself is readable by an administrator only.
        return super(
            AutomationConfiguration, self.sudo()
        )._compute_next_execution_date()

    # ------------------------------------------------------------
    # Who it runs as
    # ------------------------------------------------------------

    def _pan_env(self, editing=False):
        """The environment the campaign runs in: its responsible's rights, language and
        time zone, in the campaign's company.

        What is not saved yet, or with ``editing``, has the rights of who is writing it:
        its counts would tell them what only somebody else may read."""
        self.ensure_one()
        campaign = self.sudo()
        user = campaign.pan_user_id or campaign.create_uid or self.env.user
        if (editing or not self.id) and not (self.env.su or self.env.user._is_system()):
            user = self.env.user
        company = campaign.company_id or user.company_id
        context = {**user.context_get(), "allowed_company_ids": company.ids}
        return self.env(user=user.id, su=False, context=context)

    def _pan_take_over(self):
        """Who changes a campaign becomes its responsible: otherwise it would do what
        its new author may not. An administrator may do everything already."""
        if self.env.su or self.env.user._is_system():
            return
        campaigns = self.sudo().filtered(lambda c: c.pan_user_id != self.env.user)
        campaigns.write({"pan_user_id": self.env.uid})

    def _pan_check_sees_all(self, before):
        """The responsible reads all participants whose record is there, also those who
        are through: an activity added later is for them as well, and the figures would
        tell what is on a record that is hidden. ``before`` is who can change it."""
        if self.model not in self.env:
            return
        now = self._pan_env()
        self.env.flush_all()
        [(hidden,)] = self.env.execute_query(
            SQL(
                "SELECT COUNT(*) FROM automation_record r JOIN %s target"
                " ON target.id = r.res_id WHERE r.configuration_id = %s"
                " AND r.is_test IS NOT TRUE AND NOT %s",
                SQL.identifier(self.env[self.model]._table),
                self.id,
                self._pan_readable_sql(SQL("r.res_id")),
            )
        )
        if hidden and self.env.user._is_system():
            raise UserError(
                self.env._(
                    "%(user)s cannot read %(count)s participants of %(campaign)s.",
                    user=now.user.name,
                    count=hidden,
                    campaign=self.name,
                )
            )
        if hidden:
            raise UserError(
                self.env._(
                    "%(user)s cannot read %(count)s participants of %(campaign)s."
                    " %(responsible)s or an administrator can change it.",
                    user=now.user.name,
                    count=hidden,
                    campaign=self.name,
                    responsible=before.user.name,
                )
            )

    def _pan_readable_sql(self, res_id):
        """SQL: the responsible may read the target record with this id."""
        env = self._pan_env()
        Model = env.get(self.sudo().model)
        if Model is None or not Model.has_access("read"):
            return SQL("FALSE")
        records = Model.with_context(active_test=False)._search([])
        return SQL("(%s IN %s)", res_id, records.subselect())

    @api.model
    def _pan_check_responsible(self, vals):
        if (
            "pan_user_id" in vals
            and vals["pan_user_id"] != self.env.uid
            and not self.env.su
            and not self.env.user._is_system()
        ):
            raise UserError(
                self.env._("Only an administrator can make somebody else responsible.")
            )

    def _pan_website_context(self):
        """The links of a mail or text go to the website of the campaign's company, also
        for a record that has no company. Odoo looks for ``website_id`` there."""
        company = self.sudo().company_id
        if "website_id" not in company._fields or not company.website_id.domain:
            return {}
        return {"website_id": company.website_id.id}

    # ------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._pan_check_responsible(vals)
        return super().create(vals_list)

    def write(self, vals):
        if "pan_user_id" in vals and any(
            c.pan_user_id.id != vals["pan_user_id"] for c in self
        ):
            self._pan_check_responsible(vals)
        before = [
            (campaign, campaign._pan_env())
            for campaign in self
            if "pan_user_id" in vals and campaign.pan_user_id.id != vals["pan_user_id"]
        ]
        archived = self.filtered(lambda c: not c.active)
        running = self.filtered(lambda c: c._pan_is_running())
        with_lists = running.filtered("pan_mailing_list_ids")
        result = super().write(vals)
        for campaign, env in before:
            campaign._pan_check_sees_all(env)
        if "active" in vals:  # it goes on after Start, not when it is back in the list
            self.filtered(
                lambda c: c.state in RUNNING and (not c.active or c in archived)
            ).state = "done"
        if {"automation_step_ids", *self._pan_audience_fields()} & set(vals):
            self._pan_take_over()
        if {"pan_mailing_list_ids", "model_id", "pan_user_id"} & set(vals):
            self.sudo().automation_step_ids.pan_mailing_id._pan_follow_campaign()
        now_running = self.filtered(lambda c: c._pan_is_running())
        if "pan_mailing_list_ids" in vals:
            (with_lists & now_running)._pan_check_keeps_list()
        if {*self._pan_audience_fields()} & set(vals):
            for campaign in running & now_running:
                campaign._pan_check_audience()
        (running - now_running)._pan_halt()
        if now_running - running:
            now_running.sudo().write({"pan_error": False, "pan_errors": False})
            self._pan_trigger_intake()
            self.env["automation.record.step"]._pan_trigger_cron()
        return result

    def copy(self, default=None):
        copies = super().copy(default)
        for campaign, copy in zip(self, copies):
            if not (default or {}).get("name"):
                copy.name = self.env._("%s (copy)", campaign.name)
            campaign.automation_direct_step_ids._pan_copy_to(copy)
        return copies

    @api.ondelete(at_uninstall=False)
    def _unlink_except_ran(self):
        ran = (
            self.env["automation.record"]
            .sudo()
            ._read_group(
                [("configuration_id", "in", self.ids), ("is_test", "=", False)],
                ["configuration_id"],
            )
        )
        if ran:
            raise UserError(
                self.env._(
                    'Campaign "%s" has had participants. Archive it instead: '
                    "its unsubscribe links have to go on working.",
                    ran[0][0].name,
                )
            )

    def unlink(self):
        self._unlink_except_ran()
        self.check_access("unlink")
        campaigns = self.sudo()
        self.env["automation.record"].sudo().search(
            [("configuration_id", "in", self.ids)]
        ).unlink()
        campaigns.with_context(active_test=False).automation_step_ids.unlink()
        return super().unlink()

    # ------------------------------------------------------------
    # Start and stop
    # ------------------------------------------------------------

    def _pan_is_running(self):
        return self.active and self.state in RUNNING

    def start_automation(self):
        self.ensure_one()
        if self._pan_is_running():
            return  # a second click
        if self.pan_user_id.id == SUPERUSER_ID or not self.pan_user_id:
            self.sudo().pan_user_id = self.env.user
        self._pan_check_startable()
        if not self.pan_started_on:
            self.pan_started_on = fields.Datetime.now()
        if self.state == "done":  # stopped: go on where it was
            self.state = "draft"
        return super().start_automation()

    def _pan_check_startable(self):
        self.ensure_one()
        self._pan_check_target()
        steps = self.sudo().automation_step_ids
        if not steps:
            raise UserError(
                self.env._("Add an activity before you start the campaign.")
            )
        self._pan_check_audience()
        env = self._pan_env()
        user = env.user
        if not user.has_group("mass_mailing.group_mass_mailing_user"):
            raise UserError(self.env._("%s is no user of Email Marketing.", user.name))
        if self.company_id and self.company_id not in user.company_ids:
            raise UserError(
                self.env._(
                    "%(user)s may not work in %(company)s.",
                    user=user.name,
                    company=self.company_id.name,
                )
            )
        try:
            env[self.model].check_access("read")
            sample = env[self.model].search(self._pan_domain(env), limit=1)
        except Exception as error:
            raise UserError(
                self.env._("The audience does not work: %s", self._pan_words(error))
            ) from error
        for step in steps:
            problem = step._pan_problem()
            if problem:
                raise ValidationError(f"{step.name}: {problem}")
            if sample:
                try:
                    with closing(self.env.cr.savepoint()):
                        step._pan_try(env, sample)
                except Exception as error:
                    raise ValidationError(
                        f"{step.name}: {self._pan_words(error)}"
                    ) from error

    def _pan_words(self, error):
        """An error about rights is about those of the responsible, not of who clicks."""
        if not isinstance(error, AccessError):
            return error
        return self.env._(
            "The rights of the responsible, %(user)s, are not enough. %(error)s",
            user=self._pan_env().user.name,
            error=error,
        )

    def _pan_halt(self):
        if self:
            Step = self.env["automation.record.step"]
            Step._pan_take_back(SQL("s.configuration_id IN %s", tuple(self.ids)))

    # ------------------------------------------------------------
    # Unsubscribe
    # ------------------------------------------------------------

    def _pan_unsubscribe(self, email, document_id=None):
        """Take an address off the campaign's lists, and end its mails in this campaign."""
        if not self:
            return
        self.ensure_one()
        campaign = self.sudo()
        normalized = email_normalize(email)
        if not normalized:
            return
        lists = campaign.pan_mailing_list_ids
        if lists:
            lists._update_subscription_from_email(normalized, opt_out=True)
            # Who is on none of them has to be remembered as well.
            contacts = (
                self.env["mailing.contact"].sudo().with_context(active_test=False)
            )
            contact = contacts.search([("email_normalized", "=", normalized)])
            missing = lists - contact.subscription_ids.list_id
            if missing:
                contact = contact[:1] or contacts.create({"email": normalized})
                self.env["mailing.subscription"].sudo().create(
                    [
                        {"contact_id": contact.id, "list_id": mlist.id, "opt_out": True}
                        for mlist in missing
                    ]
                )
        traces = (
            self.env["mailing.trace"]
            .sudo()
            .search(
                [
                    ("pan_record_step_id.configuration_id", "=", campaign.id),
                    ("email", "=", normalized),
                ]
            )
        )
        traces.pan_record_step_id.record_id._pan_opt_out()

    # ------------------------------------------------------------
    # Export and import (OCA's file, with ours in it)
    # ------------------------------------------------------------

    def _export_configuration(self):
        return {
            **super()._export_configuration(),
            "pan_only_new": self.pan_only_new,
            "pan_include_archived": self.pan_include_archived,
            **{name: self[name] for name in self._pan_hours_fields()},
            "pan_known_contact": self.pan_known_contact,
        }

    def _create_document_from_data_vals(self, data):
        return {
            **super()._create_document_from_data_vals(data),
            "pan_only_new": data.get("pan_only_new", False),
            "pan_include_archived": data.get("pan_include_archived", False),
            **{name: data[name] for name in self._pan_hours_fields() if name in data},
            "pan_known_contact": data.get("pan_known_contact", False),
        }

    def _create_step_vals(self, step_data, parent=False):
        vals = super()._create_step_vals(step_data, parent=parent)
        if step_data.get("pan_mailing"):
            vals["pan_mailing_id"] = (
                self.env["mailing.mailing"]
                .create(
                    {**step_data["pan_mailing"], "mailing_model_id": self.model_id.id}
                )
                .id
            )
        if step_data.get("pan_list"):
            Step = self.env["automation.configuration.step"]
            vals.update(Step._pan_list_vals(step_data["pan_list"]))
        return vals

    def _pan_get_utm_campaign(self):
        """The link tracker keeps the clicks per UTM campaign: one for each campaign."""
        self.ensure_one()
        campaign = self.sudo()
        if not campaign.pan_utm_campaign_id:
            campaign.pan_utm_campaign_id = (
                self.env["utm.campaign"]
                .sudo()
                .create(
                    {
                        "title": campaign.name,
                        "user_id": campaign.pan_user_id.id or self.env.uid,
                        "is_auto_campaign": True,
                    }
                )
            )
        return campaign.pan_utm_campaign_id
