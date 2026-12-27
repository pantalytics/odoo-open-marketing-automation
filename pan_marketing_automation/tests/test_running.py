# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from contextlib import contextmanager

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import CampaignCommon

INTAKE_LOG = (
    "odoo.addons.pan_marketing_automation.models.automation_configuration_intake"
)


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestRunning(CampaignCommon):
    """What somebody can write on a campaign that runs, on the screen or over RPC: a
    stranger gets nothing by it, and nobody loses an activity."""

    @contextmanager
    def refused(self, error, words=""):
        with self.assertRaisesRegex(error, words), self.env.cr.savepoint():
            yield
        self.env.invalidate_all()

    def model(self, name):
        return self.env["ir.model"]._get(name)

    def saved_filter(self, model="res.partner", domain=None):
        return (
            self.env["automation.filter"]
            .with_user(self.user_marketing)
            .create(
                {
                    "name": "Saved",
                    "model_id": self.model(model).id,
                    "domain": domain or f"[('category_id', 'in', [{self.tag.id}])]",
                }
            )
        )

    def two_mails(self, **vals):
        campaign = self.make_campaign(**vals)
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        return campaign, first, second

    # The target

    def test_target_stays(self):
        """Its participants are ids of the target."""
        campaign, _first, _second = self.two_mails()
        contact = self.model("mailing.contact").id
        campaign._create_record(self.contacts[0], is_test=True)
        campaign.model_id = contact
        campaign.model_id = self.model("res.partner")
        self.go(campaign)
        vals = {"model_id": contact, "pan_all_contacts": True, "editable_domain": "[]"}
        with self.refused(UserError, "has had participants"):
            campaign.write(vals)
        campaign.done_automation()
        with self.refused(UserError, "has had participants"):
            campaign.write(vals)
        campaign.write({"model_id": campaign.model_id.id, "name": "The same one"})

    def test_filter_is_of_the_target(self):
        saved, other = self.saved_filter(), self.saved_filter("mailing.contact", "[]")
        campaign, _first, _second = self.two_mails(filter_id=saved.id)
        self.go(campaign)
        with self.refused(ValidationError, "is not for the target"):
            campaign.filter_id = other
        with self.refused(ValidationError, "is not for the target"):
            saved.model_id = self.model("mailing.contact")
        with self.refused(ValidationError, "is not for the target"):
            self.make_campaign(filter_id=other.id)
        self.work(hours=2)
        self.assertEqual(len(self._mails), 3)
        view = campaign.get_view(
            self.env.ref(
                "pan_marketing_automation.automation_configuration_view_form"
            ).id
        )
        self.assertIn(
            """name="filter_id" invisible="not filter_id" domain="[('model_id', '=', """
            """model_id)]""",
            view["arch"],
        )

    # Filters

    def test_filter_that_does_not_work(self):
        """Refused while it runs: after the repair everything overdue would go at once."""
        saved = self.saved_filter()
        by_filter, _first, _second = self.two_mails(filter_id=saved.id)
        own, _first, _second = self.two_mails()
        self.go(by_filter)
        self.go(own)
        broken = ("[('x_gone', '=', 1)]", "[(", "[('name', '=', gone)]")
        for domain in broken:
            with self.refused(UserError, "The audience does not work"):
                saved.domain = domain
            with self.refused(UserError, "The audience does not work"):
                own.editable_domain = domain
        self.work(hours=2)
        self.assertEqual(len(self._mails), 6)
        self.assertFalse(by_filter.pan_error or own.pan_error)
        by_filter.done_automation()
        saved.domain = broken[0]

    def test_a_value_that_went_out_of_a_filter(self):
        """Whichever filter it is, everybody waits and gets the mail once after it."""
        nobody = "[('category_id', 'in', [])]"
        saved = self.saved_filter()
        for case in ("campaign", "saved", "parent"):
            campaign, first, second = self.two_mails(
                name=case, **({"filter_id": saved.id} if case == "saved" else {})
            )
            broken = {"campaign": campaign, "saved": saved, "parent": first}[case]
            field = "editable_domain" if case == "campaign" else "domain"
            good = broken[field]
            third = self.add_mailing(
                campaign, "Third", second, trigger_interval=1, apply_parent_domain=False
            )
            with self.subTest(case):
                self.go(campaign)
                self.break_filter(broken, nobody)
                with mute_logger(INTAKE_LOG):
                    self.work(hours=2)
                self.assertEqual(self._mails, [])
                self.assertEqual(
                    set(self.activities(second).mapped("state")), {"scheduled"}
                )
                self.assertIn('Fill in "Tags" in the filter.', campaign.pan_error)
                broken[field] = good
                self.work(hours=3)
                self.assertEqual(len(self._mails), 3)
                self.assertFalse(campaign.pan_error)
                self.break_filter(broken, nobody)
                with mute_logger(INTAKE_LOG):
                    self.work(hours=5)
                self.assertEqual(
                    len(self._mails), 3, "The third has no filter above it"
                )
                self.assertEqual(set(self.activities(third).mapped("state")), {"done"})
                broken[field] = good
                self.work(hours=6)
                self.assertEqual(self._mails, [])
                campaign.done_automation()

    def test_a_list_that_is_gone(self):
        """Odoo does not delete the last one. When it is gone all the same they wait."""
        news = self.env["mailing.list"].create({"name": "News"})
        self.make_members(news)
        campaign = self.on_lists(news)
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        self.go(campaign)
        relation = campaign._fields["pan_mailing_list_ids"]
        self.env.flush_all()
        self.env.cr.execute(
            f"DELETE FROM {relation.relation} WHERE {relation.column1} = %s",
            [campaign.id],
        )
        self.env.invalidate_all()
        with mute_logger(INTAKE_LOG):
            self.work(hours=2)
        self.assertEqual(self._mails, [])
        self.assertEqual(set(self.activities(second).mapped("state")), {"scheduled"})
        self.assertIn("Choose a mailing list", campaign.pan_error)
        campaign.pan_mailing_list_ids = news
        self.work(hours=3)
        self.assertEqual(len(self._mails), 3)

    # Matching Records

    def test_matching_records_and_the_unique_field(self):
        """Of two with one address one gets in, and one is counted."""
        self.make_contacts(1, start=0, name="The same address")
        email = self.env["ir.model.fields"]._get("res.partner", "email")
        campaign, first, second = self.two_mails(field_id=email.id)
        self.assertEqual(campaign.pan_audience_count, 3)
        for step in (first, second):
            self.assertEqual(step.pan_matching_count, 3)
            self.assertEqual(step.pan_get_flow_filter()["count"], 3)
        self.go(campaign)
        campaign.automation_step_ids.invalidate_recordset()
        self.assertEqual(first.pan_matching_count, 3)

    def test_matching_records_without_the_campaigns_filter(self):
        """Not the whole database: who is in, or can get in."""
        campaign, first, second = self.two_mails()
        second.apply_parent_domain = first.apply_parent_domain = False
        for step in (first, second):
            self.assertEqual(step.pan_matching_count, 3)
        self.go(campaign)
        self.contacts[0].category_id = False
        campaign.automation_step_ids.invalidate_recordset()
        self.assertEqual(second.pan_matching_count, 3, "Who is in stays in for it")
        self.assertEqual(second.pan_get_flow_filter()["count"], 3)

    # Activities

    def test_activity_stays_in_its_campaign(self):
        """The participants of a stopped campaign would go on in the other one."""
        stopped, _first, second = self.two_mails()
        self.go(stopped)
        stopped.done_automation()
        other = self.make_campaign(name="Other")
        self.add_mailing(other, "Other")
        with self.refused(UserError, "stays in its campaign"):
            second.write({"configuration_id": other.id, "parent_id": False})
        second.write({"configuration_id": stopped.id})

    def test_activity_becomes_a_mail(self):
        """Who opted out gets the activity as it was, not the mail it is now."""
        campaign, first, second = self.two_mails()
        call = self.add_activity(campaign, "Call", first, trigger_interval=1)
        self.go(campaign)
        out = self.contacts[0]
        self.activities(first, out).record_id._pan_opt_out()
        self.assertEqual(self.activities(second, out).state, "cancel")
        self.assertEqual(self.activities(call, out).state, "scheduled")
        call.write(
            {
                "step_type": "mailing",
                "pan_mailing_id": second.pan_mailing_id.copy({"name": "Call"}).id,
            }
        )
        self.assertEqual(self.activities(call, out).step_type, "mailing")
        self.work(hours=2)
        self.assertEqual(len(self._mails), 4)
        self.assertNotIn(out.email_formatted, self.sent_to())
        self.assertEqual(self.activities(call, out).pan_reason, "Opted Out")

    def test_another_trigger(self):
        """Who waits gets the plan of the trigger it has now."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        step = self.add_mailing(
            campaign, "Second", first, "mail_not_open", trigger_interval=2
        )
        self.go(campaign)
        opened, later, _silent = self.contacts
        with self.after(hours=1):
            self.trace(first, opened).set_opened()
            step.trigger_type = "mail_open"
        self.assertEqual(self.activities(step, opened).state, "rejected", "It was that")
        self.assertFalse(self.activities(step, later).scheduled_date)
        self.work(hours=3)
        self.assertEqual(self._mails, [])
        with self.after(hours=3):
            self.trace(first, later).set_opened()
        self.work(hours=6)
        self.assertEqual(self.sent_to(), [later.email_formatted])

    def test_a_trigger_that_is_put_back(self):
        """Who opened is left out when it is due, not when somebody tries a trigger."""
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        step = self.add_mailing(campaign, "Second", first, trigger_interval=3)
        self.go(campaign)
        opened = self.contacts[0]
        with self.after(hours=1):
            self.trace(first, opened).set_opened()
            step.trigger_type = "mail_not_open"
            self.assertEqual(self.activities(step, opened).state, "scheduled")
            step.trigger_type = "after_step"
        self.work(hours=4)
        self.assertEqual(len(self._mails), 3)
        # Left as it is, it counts.
        third = self.add_mailing(campaign, "Third", first, trigger_interval=8)
        with self.after(hours=5):
            campaign.update_participants()
            third.trigger_type = "mail_not_open"
        self.work(hours=9)
        self.assertEqual(len(self._mails), 2)
        self.assertNotIn(opened.email_formatted, self.sent_to())
        self.assertEqual(self.activities(third, opened).state, "rejected")

    def test_another_activity_before_it(self):
        """Who is not there yet waits for that one. Nobody gets it twice."""
        campaign, first, second = self.two_mails()
        late = self.add_mailing(campaign, "Late", trigger_interval=1)
        self.go(campaign)
        second.trigger_interval = 4
        late.write({"parent_id": second.id, "trigger_type": "after_step"})
        self.assertFalse(self.activities(late))
        self.work(hours=1, minutes=30)
        self.assertEqual({m["subject"][:6] for m in self._mails}, {"Second"})
        late.write({"parent_id": first.id})
        self.assertEqual(self.activities(late).parent_id, self.activities(first))
        self.work(hours=3)
        self.assertEqual(len(self._mails), 3)
        late.write({"parent_id": second.id})
        self.work(hours=9)
        self.assertEqual(self._mails, [])

    def test_what_an_activity_needs_is_not_deleted(self):
        """Without it everybody would be left out."""
        campaign = self.make_campaign()
        self.add_action(campaign, "Action", "pass")
        template = (
            self.env["mail.template"]
            .sudo()
            .create({"name": "Hello", "model_id": campaign.model_id.id})
        )
        day = (
            self.env["ir.model.fields"]
            .sudo()
            .create(
                {
                    "name": "x_day",
                    "model_id": campaign.model_id.id,
                    "ttype": "date",
                    "field_description": "Day",
                }
            )
        )
        self.add_step(
            campaign,
            "Mail",
            step_type="mail",
            mail_template_id=template.id,
            trigger_date_kind="date",
            trigger_date_field_id=day.id,
        )
        needed = (template, day, campaign.sudo().automation_step_ids.server_action_id)
        campaign.state = "periodic"
        for record in needed:
            with self.refused(UserError, "The running campaign"):
                record.unlink()
        campaign.done_automation()
        template.unlink()
