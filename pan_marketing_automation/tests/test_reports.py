# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json
from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestReports(CampaignCommon):
    def hide(self, partner, user=None):
        """From everybody, or from one user only."""
        domain = f"[('id', '!=', {partner.id})]"
        if user:
            domain += f" if user.id == {user.id} else []"
        self.env["ir.rule"].create(
            {
                "name": "Hide one contact",
                "model_id": self.env["ir.model"]._get("res.partner").id,
                "domain_force": domain,
            }
        )
        self.env.invalidate_all()

    def move(self, activities, moment):
        activities.flush_recordset()
        activities.processed_on = moment
        activities.flush_recordset()

    def graph(self, campaign, tz="UTC", user=None):
        return (
            campaign.with_user(user or self.user_marketing)
            .with_context(tz=tz)
            .pan_get_flow_graph()
        )

    # ------------------------------------------------------------
    # The graph per activity
    # ------------------------------------------------------------

    def test_graph_agrees_with_the_figures(self):
        campaign = self.make_campaign()
        self.assertEqual(self.graph(campaign)["steps"], {})
        first = self.add_mailing(campaign, "First")
        failing = self.add_mailing(campaign, "Failing")
        tag = self.add_tag(campaign, "Tagged")
        later = self.add_mailing(campaign, "Later", first, trigger_interval=9)
        self.env["mail.blacklist"]._add(self.contacts[0].email)
        self.go(campaign)
        self.activities(failing, self.contacts[1]).write({"state": "error"})
        self.activities(failing, self.contacts[1]).pan_trace_ids.unlink()
        self.env.flush_all()
        graph = self.graph(campaign)
        self.assertNotIn(str(later.id), graph["steps"], "nothing happened there")
        for step in first + failing + tag:
            lines = graph["steps"][str(step.id)]
            self.assertEqual(sum(lines["success"]), step.pan_sent_count)
            self.assertEqual(
                sum(lines["rejected"]), step.pan_failed_count + step.pan_left_out_count
            )
            self.assertEqual({len(line) for line in lines.values()}, {2})
        self.assertEqual(first.pan_sent_count, 2)
        self.assertEqual(first.pan_left_out_count, 1)
        self.assertEqual(failing.pan_failed_count, 1)
        self.assertEqual(tag.pan_sent_count, 3)
        self.assertEqual(len(graph["days"]), 2)
        json.dumps(graph)

    def test_graph_days_of_the_user(self):
        campaign = self.make_campaign()
        tag = self.add_tag(campaign, "Tagged")
        self.go(campaign)
        self.move(self.activities(tag), datetime(2026, 3, 10, 23, 30))
        self.move(self.activities(tag, self.contacts[0]), datetime(2026, 3, 13, 12, 0))
        graph = self.graph(campaign)
        self.assertEqual(
            graph["days"], ["2026-03-10", "2026-03-11", "2026-03-12", "2026-03-13"]
        )
        self.assertEqual(graph["steps"][str(tag.id)]["success"], [2, 0, 0, 1])
        self.assertEqual(
            self.graph(campaign, "Europe/Amsterdam")["days"],
            ["2026-03-11", "2026-03-12", "2026-03-13"],
        )
        self.assertFalse(graph["since"])

    def test_graph_of_a_long_campaign(self):
        campaign = self.make_campaign()
        tag = self.add_tag(campaign, "Tagged")
        old = self.add_tag(campaign, "Old")
        self.go(campaign)
        last = datetime(2026, 6, 30, 12, 0)
        self.move(self.activities(tag), last)
        self.move(self.activities(old), last - timedelta(days=90))
        graph = self.graph(campaign)
        self.assertEqual(len(graph["days"]), 90)
        self.assertEqual(graph["days"][-1], "2026-06-30")
        self.assertEqual(graph["since"], graph["days"][0])
        self.assertEqual(list(graph["steps"]), [str(tag.id)])

    def test_graph_without_tests_with_hidden_records(self):
        campaign = self.make_campaign(user=self.env.ref("base.user_admin"))
        tag = self.add_tag(campaign, "Tagged")
        test = self.env["automation.record"].create(
            {
                "configuration_id": campaign.id,
                "model": "res.partner",
                "res_id": self.contacts[0].id,
                "is_test": True,
            }
        )
        self.env["automation.record.step"].create(
            {
                "record_id": test.id,
                "configuration_step_id": tag.id,
                "state": "done",
                "processed_on": fields.Datetime.now(),
            }
        )
        self.assertEqual(self.graph(campaign)["steps"], {})
        self.go(campaign)
        self.hide(self.contacts[0])
        graph = self.graph(campaign)
        # The figures and the graph are of the campaign, whoever looks.
        self.assertEqual(sum(graph["steps"][str(tag.id)]["success"]), 3)
        self.assertEqual(tag.with_user(self.user_marketing).pan_sent_count, 3)
        self.assertNotIn(self.contacts[0].name, str(graph))
        with self.assertRaises(AccessError):
            self.graph(campaign, user=self.user_employee)

    def test_graph_in_the_same_queries_for_more_activities(self):
        def queries(activities):
            campaign = self.make_campaign()
            for i in range(activities):
                self.add_tag(campaign, f"{activities} {i}")
            self.go(campaign)
            self.assertEqual(len(self.graph(campaign)["steps"]), activities)
            self.env.flush_all()
            self.env.invalidate_all()
            before = self.env.cr.sql_log_count
            self.graph(campaign)
            return self.env.cr.sql_log_count - before

        queries(1)  # what the first call puts in the cache
        self.assertEqual(queries(1), queries(6))

    # ------------------------------------------------------------
    # The filter of an activity
    # ------------------------------------------------------------

    def test_filter_and_who_fits(self):
        campaign = self.make_campaign()
        first = self.add_tag(campaign, "First", domain="[('name', 'ilike', 'Contact')]")
        second = self.add_tag(
            campaign,
            "Second",
            first,
            domain=f"[('id', 'in', {self.contacts[:2].ids}), ('create_uid', '!=', uid)]",
        )
        second = second.with_user(self.user_marketing)
        answer = second.pan_get_flow_filter()
        self.assertEqual(answer["filters"], [second.domain, first.domain])
        self.assertEqual((answer["model"], answer["count"]), ("res.partner", 2))
        action = json.loads(json.dumps(second.action_pan_view_flow_matching()))
        Partner = self.env["res.partner"].with_user(self.user_marketing)
        self.assertEqual(Partner.search(action["domain"]), self.contacts[:2])
        self.assertIs(action["context"]["create"], False)
        second.apply_parent_domain = False
        self.assertEqual(second.pan_get_flow_filter()["filters"], [second.domain])

    def test_filter_does_not_tell_of_hidden_records(self):
        """The campaign of somebody who reads more than who looks at it."""
        campaign = self.make_campaign(user=self.env.ref("base.user_admin"))
        step = self.add_tag(campaign, "First", domain="[('name', 'ilike', 'Contact')]")
        seen = step.with_user(self.user_marketing)
        self.assertEqual(seen.pan_get_flow_filter()["count"], 3)
        self.hide(self.contacts[0], self.user_marketing)
        self.assertEqual(seen.pan_get_flow_filter()["count"], 2)
        domain = seen.action_pan_view_flow_matching()["domain"]
        Partner = self.env["res.partner"].with_user(self.user_marketing)
        self.assertEqual(Partner.search(domain), self.contacts[1:])

    def test_filter_with_archived_records(self):
        """The same people as Matching Records in the dialog of the activity."""
        campaign = self.make_campaign(pan_include_archived=True)
        step = self.add_tag(campaign, "First", domain="[('name', 'ilike', 'Contact')]")
        self.contacts[0].active = False
        self.env.flush_all()
        self.assertEqual(step.pan_get_flow_filter()["count"], 3)
        self.assertEqual(step.pan_matching_count, 3)
        action = step.action_pan_view_flow_matching()
        Partner = self.env["res.partner"].with_context(**action["context"])
        domain = action["domain"]
        self.assertEqual(Partner.search_count(domain), 3)
        campaign.pan_include_archived = False
        self.assertEqual(step.pan_get_flow_filter()["count"], 2)

    def test_filter_is_checked_for_access(self):
        campaign = self.make_campaign()
        step = self.add_tag(campaign, "First", domain="[('name', 'ilike', 'Contact')]")
        stranger = step.with_user(self.user_employee)
        for method in ("pan_get_flow_filter", "action_pan_view_flow_matching"):
            with self.subTest(method), self.assertRaises(AccessError):
                getattr(stranger, method)()
        access = self.env["ir.model.access"].search(
            [("model_id.model", "=", "res.partner")]
        )
        access.perm_read = False
        self.env.invalidate_all()
        step = step.with_user(self.user_marketing)
        self.assertIs(step.pan_get_flow_filter()["count"], False)
        with self.assertRaises(AccessError):
            step.action_pan_view_flow_matching()

    def test_filter_that_does_not_work(self):
        campaign = self.make_campaign()
        step = self.add_tag(campaign, "First")
        step.flush_recordset()
        self.env.cr.execute(
            "UPDATE automation_configuration_step SET domain = %s WHERE id = %s",
            ["[('no_such_field', '=', 1)]", step.id],
        )
        step.invalidate_recordset()
        self.assertIs(step.pan_get_flow_filter()["count"], False)

    # ------------------------------------------------------------
    # The campaigns in columns
    # ------------------------------------------------------------

    def test_campaigns_in_three_columns(self):
        Campaign = self.env["automation.configuration"].with_user(self.user_marketing)

        def columns(domain):
            groups = Campaign.with_context(read_group_expand=True).web_read_group(
                domain, ["pan_stage"], ["__count"]
            )["groups"]
            return [(g["pan_stage"], g["__count"]) for g in groups]

        self.assertEqual(
            columns([("id", "=", 0)]), [("new", 0), ("running", 0), ("stopped", 0)]
        )
        campaigns = Campaign.browse()
        for state in ("draft", "periodic", "ondemand", "done"):
            campaign = self.make_campaign(name=state)
            campaign.sudo().state = state
            campaigns += campaign
        ours = [("id", "in", campaigns.ids)]
        self.assertEqual(columns(ours), [("new", 1), ("running", 2), ("stopped", 1)])
        self.assertEqual(
            campaigns.mapped("pan_stage"), ["new", "running", "running", "stopped"]
        )
        for stage, count in (("new", 1), ("running", 2), ("stopped", 1)):
            found = Campaign.search([*ours, ("pan_stage", "=", stage)])
            self.assertEqual(set(found.mapped("pan_stage")), {stage})
            self.assertEqual(len(found), count)
        self.assertEqual(
            Campaign.search_count([*ours, ("pan_stage", "!=", "running")]), 2
        )

    # ------------------------------------------------------------
    # The reports
    # ------------------------------------------------------------

    def test_reports_open_with_their_chart(self):
        for name, fields_shown in (
            ("automation_record_action", {"state"}),
            ("automation_record_step_action", {"configuration_step_id", "state"}),
            ("link_tracker_click_action", {"pan_url", "pan_configuration_id"}),
        ):
            with self.subTest(name):
                action = self.env.ref(f"pan_marketing_automation.{name}")
                views = dict((mode, view) for view, mode in action.views)
                self.assertEqual(action.views[0][1], "graph")
                self.assertLessEqual({"list", "pivot"}, set(views))
                view = self.env[action.res_model].get_view(views["graph"], "graph")
                for field in fields_shown:
                    self.assertIn(f'name="{field}"', view["arch"])

    def test_activity_named_with_its_campaign(self):
        campaign = self.make_campaign()
        step = self.add_tag(campaign, "First")
        self.assertEqual(step.display_name, "First")
        self.assertEqual(
            step.with_context(pan_name_campaign=True).display_name, "First (Welcome)"
        )

    def clicks(self, user=None):
        """The report: clicks per link and campaign."""
        action = self.env.ref("pan_marketing_automation.link_tracker_click_action")
        Click = self.env["link.tracker.click"].with_user(user or self.user_marketing)
        return {
            (url, campaign.id): count
            for url, campaign, count in Click._read_group(
                fields.Domain(eval(action.domain)),
                ["pan_url", "pan_configuration_id"],
                ["__count"],
            )
        }

    def test_link_clicks_counts_clicks(self):
        before = self.clicks()
        one, two = self.make_campaign(), self.make_campaign(name="Two")
        first, second = self.add_mailing(one, "First"), self.add_mailing(two, "First")
        self.go(one)
        self.go(two)
        for step, person in ((first, 0), (first, 0), (first, 1), (second, 0)):
            self.click(step, self.contacts[person], minutes=5)
        url = "https://www.example.com/offer"
        found = {key: n for key, n in self.clicks().items() if key not in before}
        self.assertEqual(found, {(url, one.id): 3, (url, two.id): 1})
        self.env.invalidate_all()
        self.assertEqual((one.click_count, two.click_count), (3, 1))
        action = one.action_pan_view_clicks()
        self.assertEqual(
            self.env[action["res_model"]].search_count(action["domain"]), 3
        )
        self.assertEqual({mode for _view, mode in action["views"]}, {"list"})
        # A test is in no figure.
        self.activities(first, self.contacts[0]).record_id.is_test = True
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(one.click_count, 1)
        self.assertEqual(self.clicks()[url, one.id], 1)

    def test_link_clicks_of_an_email_template(self):
        """OCA's kind of activity: its links have no UTM campaign."""
        campaign = self.make_campaign()
        template = self.env["mail.template"].create(
            {
                "name": "Template",
                "model_id": campaign.model_id.id,
                "subject": "Hello",
                "email_to": "{{ object.email }}",
                "body_html": '<a href="https://www.example.com/template">Go</a>',
            }
        )
        step = self.add_step(
            campaign, "Template", step_type="mail", mail_template_id=template.id
        )
        self.go(campaign)
        activity = self.activities(step, self.contacts[0])
        link = self.env["link.tracker"].search(
            [("url", "=", "https://www.example.com/template")], limit=1
        )
        self.env["link.tracker.click"].sudo().add_click(
            link.code, automation_record_step_id=activity.id, ip="192.0.2.1"
        )
        self.assertEqual(
            self.clicks()["https://www.example.com/template", campaign.id], 1
        )

    def test_reports_of_another_company(self):
        with self.other_company() as company:
            campaign = self.make_campaign(company_id=company.id)
            step = self.add_mailing(campaign, "First")
            self.go(campaign)
            self.click(step, self.contacts[0], minutes=5)
            user = self.user_marketing
            both = campaign.with_user(user).with_context(
                allowed_company_ids=(user.company_id + company).ids
            )
            action = self.env.ref("pan_marketing_automation.link_tracker_click_action")
            domain = eval(action.domain)
            for records, count in ((both, 1), (campaign.with_user(user), 0)):
                env = records.env(
                    context={
                        "allowed_company_ids": (user.company_id + company).ids
                        if count
                        else user.company_id.ids
                    }
                )
                clicks = env["link.tracker.click"].search(domain)
                self.assertEqual(
                    len(
                        clicks.filtered(
                            lambda c: c.sudo().pan_configuration_id == campaign
                        )
                    ),
                    count,
                )
                self.assertEqual(
                    bool(
                        env["automation.record.step"].search_count(
                            [("configuration_id", "=", campaign.id)]
                        )
                    ),
                    bool(count),
                )
            alone = campaign.with_user(user).with_context(
                allowed_company_ids=user.company_id.ids
            )
            self.env.invalidate_all()
            with self.assertRaises(AccessError):
                alone.pan_get_flow_graph()

    # ------------------------------------------------------------
    # The mails of a campaign
    # ------------------------------------------------------------

    def test_templates_of_this_campaign_only(self):
        campaign, other = self.make_campaign(), self.make_campaign(name="Other")
        self.assertEqual(campaign.pan_template_count, 0)
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first)
        self.add_tag(campaign, "Tagged")
        self.add_mailing(other, "Theirs")
        self.assertEqual(campaign.pan_template_count, 2)
        action = campaign.action_pan_view_templates()
        Mailing = self.env["mailing.mailing"].with_user(self.user_marketing)
        mails = Mailing.search(action["domain"])
        self.assertEqual(mails, (first + second).pan_mailing_id)
        self.assertIs(action["context"]["create"], False)
        arch = Mailing.get_view(action["views"][0][0], "list")["arch"]
        for attribute in ("create", "delete", "edit", "duplicate"):
            self.assertRegex(arch, f'{attribute}="(0|False)"')
        editor = first.pan_mailing_id.action_pan_edit_template()
        self.assertEqual(editor["res_id"], first.pan_mailing_id.id)
        self.assertIs(editor["context"]["create"], False)
        self.assertNotIn("create", first.action_pan_edit_mailing()["context"])
        second.unlink()
        self.env.invalidate_all()
        self.assertEqual(campaign.pan_template_count, 1)

    def test_copy_of_a_template_goes_to_nobody(self):
        """M13, from the campaign's own list as well."""
        campaign = self.make_campaign()
        mail = self.add_mailing(campaign, "First").pan_mailing_id
        copy = mail.copy()
        self.assertEqual(copy._get_recipients(), [])
        self.assertEqual(campaign.automation_step_ids.pan_mailing_id, mail)
        self.assertEqual(campaign.pan_template_count, 1)

    def test_a_mail_in_use_is_not_archived(self):
        """It would go out all the same. With its activity gone it is archived by itself."""
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "First")
        mailing = step.pan_mailing_id
        with self.assertRaisesRegex(UserError, "belongs to the campaign"):
            mailing.action_archive()
        self.go(campaign)
        campaign.back_to_draft()
        step.unlink()
        self.assertFalse(mailing.active)
