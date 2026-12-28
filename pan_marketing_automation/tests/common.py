# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import Command, fields
from odoo.addons.mass_mailing.tests.common import MassMailCommon
from odoo.models import BaseModel
from odoo.tools import SQL

BODY = """<div><p>Dear <t t-out="object.name or 'reader'"/></p>
<a href="https://www.example.com/offer">Offer</a>
<a href="/unsubscribe_from_list">Unsubscribe</a></div>"""


class CampaignTools:
    """What the tests build campaigns with. Works on self.env, committed or not."""

    def make_tag(self):
        return self.env["res.partner.category"].create({"name": "Campaign audience"})

    def make_contacts(self, count, start=0, **vals):
        return self.env["res.partner"].create(
            [
                {
                    "name": f"Contact {i}",
                    "email": f"contact{i}@test.example.com",
                    "category_id": [Command.link(self.tag.id)],
                    **vals,
                }
                for i in range(start, start + count)
            ]
        )

    def make_campaign(self, user=None, **vals):
        user = user or self.user_marketing
        return (
            self.env["automation.configuration"]
            .with_user(user)
            .create(
                {
                    "name": "Welcome",
                    "model_id": self.env["ir.model"]._get("res.partner").id,
                    "editable_domain": f"[('category_id', 'in', [{self.tag.id}])]",
                    **vals,
                }
            )
        )

    @contextmanager
    def other_company(self, site="https://www.other.example.com"):
        """A second company with a website of its own. Without Odoo's Website app the
        part that app plays is stood in for: the address of a record in its context."""
        company = self.env["res.company"].create({"name": "Other Company"})
        self.user_marketing.company_ids += company
        if "website" in self.env:
            self.env["website"].create(
                {"name": "Other", "domain": site, "company_id": company.id}
            )
            yield company
            return
        Campaign = self.env.registry["automation.configuration"]
        standard = BaseModel.get_base_url

        def context(campaign):
            return {"website_id": 1} if campaign.company_id == company else {}

        def get_base_url(record):
            return site if record.env.context.get("website_id") else standard(record)

        with (
            patch.object(Campaign, "_pan_website_context", context),
            patch.object(BaseModel, "get_base_url", get_base_url),
        ):
            yield company

    def make_members(self, lists, count=3, start=0, opt_out=False, **vals):
        return self.env["mailing.contact"].create(
            [
                {
                    "name": f"Member {i}",
                    "email": f"member{i}@test.example.com",
                    "subscription_ids": [
                        Command.create({"list_id": mlist.id, "opt_out": opt_out})
                        for mlist in lists
                    ],
                    **vals,
                }
                for i in range(start, start + count)
            ]
        )

    def on_lists(self, lists=None, **vals):
        """A campaign on mailing contacts, for the members of these lists."""
        return self.make_campaign(
            **{
                "model_id": self.env["ir.model"]._get("mailing.contact").id,
                "editable_domain": "[]",
                "pan_mailing_list_ids": [Command.set(lists.ids if lists else [])],
                **vals,
            }
        )

    def set_date(self, records, **delta):
        """When these were made, counted from the start of the test."""
        records.flush_recordset()
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET create_date = %s WHERE id IN %s",
                SQL.identifier(records._table),
                self.start_time + timedelta(minutes=5) + timedelta(**delta),
                tuple(records.ids),
            )
        )
        records.invalidate_recordset(["create_date"])

    def add_tag(self, campaign, name, parent=None, trigger=None, **vals):
        tag = self.env["res.partner.category"].create({"name": name})
        return self.add_step(
            campaign,
            name,
            parent,
            trigger,
            step_type="tag",
            pan_tag_ref=f"{tag._name},{tag.id}",
            **vals,
        )

    def add_step(self, campaign, name, parent=None, trigger=None, **vals):
        return (
            self.env[campaign.automation_step_ids._name]
            .with_env(campaign.env)
            .create(
                {
                    "name": name,
                    "configuration_id": campaign.id,
                    "parent_id": parent.id if parent else False,
                    "trigger_type": trigger or ("after_step" if parent else "start"),
                    "trigger_interval": 0,
                    **vals,
                }
            )
        )

    def add_mailing(
        self, campaign, name, parent=None, trigger=None, mailing=None, **vals
    ):
        step = self.add_step(
            campaign, name, parent, trigger, step_type="mailing", **vals
        )
        self.env["mailing.mailing"].with_env(campaign.env).create(
            {
                "subject": f"{name} for {{{{ object.name }}}}",
                "body_html": BODY,
                "body_arch": BODY,
                "email_from": "marketing@test.example.com",
                "pan_automation_step_id": step.id,
                "mailing_model_id": campaign.model_id.id,
                **(mailing or {}),
            }
        )
        return step

    def add_activity(self, campaign, name, parent=None, trigger=None, **vals):
        return self.add_step(
            campaign,
            name,
            parent,
            trigger,
            step_type="activity",
            activity_type_id=self.env.ref("mail.mail_activity_data_todo").id,
            activity_summary=name,
            **vals,
        )

    def add_action(self, campaign, name, code, parent=None, trigger=None, **vals):
        action = (
            self.env["ir.actions.server"]
            .sudo()
            .create(
                {
                    "name": name,
                    "model_id": campaign.model_id.id,
                    "state": "code",
                    "code": code,
                    "pan_in_campaigns": True,
                }
            )
        )
        return self.add_step(
            campaign,
            name,
            parent,
            trigger,
            step_type="action",
            server_action_id=action.id,
            **vals,
        )

    def break_filter(self, record, domain):
        """A filter that worked when it was saved and does not any more. Our write refuses
        to make one in a running campaign, so by SQL."""
        name = (
            "domain" if "editable_domain" not in record._fields else "editable_domain"
        )
        record.flush_recordset()
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET %s = %s WHERE id = %s",
                SQL.identifier(record._table),
                SQL.identifier(name),
                domain,
                record.id,
            )
        )
        record.invalidate_model()

    def intake(self):
        self.env["automation.configuration"].cron_automation()

    def job(self):
        self.env["automation.record.step"]._cron_automation_steps()

    def activities(self, step, records=None):
        """The participants' activities of a campaign's activity, by participant."""
        found = (
            self.env["automation.record.step"]
            .sudo()
            .search(
                [("configuration_step_id", "=", step.id), ("is_test", "=", False)],
                order="id",
            )
        )
        if records is not None:
            found = found.filtered(lambda s: s.record_id.res_id in records.ids)
        return found


class CampaignCommon(CampaignTools, MassMailCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = "Europe/Amsterdam"
        demo = cls.env["automation.configuration"].search([])
        demo.state = "done"
        cls.tag = cls.make_tag(cls)
        cls.contacts = cls.make_contacts(cls, 3)
        cls.start_time = fields.Datetime.now().replace(
            minute=0, second=0, microsecond=0
        )

    @contextmanager
    def after(self, **delta):
        """That long after the test began."""
        with freeze_time(self.start_time + timedelta(minutes=5) + timedelta(**delta)):
            yield

    @contextmanager
    def outbox(self):
        with self.mock_mail_gateway(mail_unlink_sent=True):
            yield

    def make_website(self, company):
        """With Odoo's Website app a page has the logo of a website: one for this company,
        at the address of the test."""
        if "website" in self.env:
            self.env["website"].create(
                {
                    "name": company.name,
                    "domain": self.base_url(),
                    "company_id": company.id,
                }
            )

    def assert_page_of(self, company, page):
        if "website" in self.env:
            self.assertIn(f'data-website-id="{company.website_id.id}"', page)
        else:
            self.assertIn(f"company_logo?company={company.id}", page)

    def sent_to(self):
        return sorted(mail["email_to"][0] for mail in self._mails)

    def go(self, campaign, **delta):
        """Start, take in and run what is due."""
        with self.after(**delta), self.outbox():
            campaign.start_automation()
            self.intake()
            self.job()

    def work(self, **delta):
        """The two jobs, that long after the start. Then self._mails is what went out."""
        with self.after(**delta), self.outbox():
            self.intake()
            self.job()

    def trace(self, step, record):
        return self.activities(step, record).pan_trace_ids

    def click(self, step, record, **delta):
        trace = self.trace(step, record)
        code = (
            self.env["link.tracker.code"]
            .sudo()
            .search([("link_id.mass_mailing_id", "=", step.pan_mailing_id.id)], limit=1)
        )
        self.assertTrue(code)
        with self.after(**delta):
            return (
                self.env["link.tracker.click"]
                .sudo()
                .add_click(
                    code.code,
                    ip="192.0.2.1",
                    country_code="NL",
                    mailing_trace_id=trace.id,
                )
            )
