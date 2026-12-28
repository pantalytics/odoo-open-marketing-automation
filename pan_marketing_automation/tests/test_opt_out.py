# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo import Command
from odoo.tests import HttpCase, tagged

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestOptOut(CampaignCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.news, cls.offers = cls.env["mailing.list"].create(
            [{"name": "News", "is_public": True}, {"name": "Offers", "is_public": True}]
        )

    def series(self, lists=None):
        """Two mails and something else, on contacts or on the members of these lists."""
        campaign = self.on_lists(lists) if lists else self.make_campaign()
        first = self.add_mailing(campaign, "First")
        second = self.add_mailing(campaign, "Second", first, trigger_interval=1)
        tag = self.add_tag(campaign, "Tag", second)
        return campaign, first, second, tag

    def one_click(self, record):
        mail = next(m for m in self._mails if record.email in m["email_to"][0])
        url = mail["headers"]["List-Unsubscribe"].strip("<>")
        return self.url_open(re.sub(r"^https?://[^/]+", "", url), method="POST")

    def test_one_click_from_a_list(self):
        members = self.make_members(self.news | self.offers)
        member, others = members[0], members[1:]
        campaign, _first, second, tag = self.series(self.news)
        self.go(campaign)
        self.assertEqual(self.one_click(member).status_code, 200)
        self.env.invalidate_all()
        opted = {s.list_id: s.opt_out for s in member.subscription_ids}
        self.assertEqual(opted, {self.news: True, self.offers: False})
        self.assertFalse(
            self.env["mail.blacklist"].search([("email", "=", member.email)])
        )
        planned = self.activities(second, member)
        self.assertEqual((planned.state, planned.pan_reason), ("cancel", "Opted Out"))
        self.assertTrue(planned.record_id.pan_unsubscribed)
        self.work(hours=2)
        self.assertEqual(self.sent_to(), sorted(others.mapped("email")))
        self.assertEqual(
            self.activities(tag, member).state, "done", "No mail, so it goes on"
        )

    def test_unsubscribe_who_is_on_no_list(self):
        """Taken off the list after the mail: remembered, for when somebody adds them."""
        member = self.make_members(self.news)[0]
        campaign, _first, _second, _tag = self.series(self.news)
        self.go(campaign)
        member.subscription_ids.unlink()
        self.one_click(member)
        self.env.invalidate_all()
        self.assertEqual(member.subscription_ids.list_id, self.news)
        self.assertTrue(member.subscription_ids.opt_out)

    def test_without_a_list_it_is_the_blacklist(self):
        campaign, first, second, _tag = self.series()
        contact = self.contacts[0]
        reward = self.add_activity(campaign, "Reward", first, "mail_click")
        self.go(campaign)
        self.one_click(contact)
        self.env.invalidate_all()
        self.assertTrue(
            self.env["mail.blacklist"].search([("email", "=", contact.email)])
        )
        self.assertEqual(self.activities(second, contact).state, "cancel")
        trace = self.trace(first, contact)
        self.assertFalse(trace.links_click_datetime, "Unsubscribing is no click")
        self.assertEqual(self.activities(reward, contact).state, "scheduled")
        self.assertFalse(self.activities(reward, contact).scheduled_date)

    def test_link_in_an_archived_campaign(self):
        contact = self.make_members(self.news, 1)
        campaign, _first, _second, _tag = self.series(self.news)
        self.go(campaign)
        campaign.done_automation()
        campaign.action_archive()
        body = next(m["body"] for m in self._mails if contact.email in m["email_to"][0])
        url = re.search(
            r'href="https?://[^/]+(/mailing/\d+/confirm_unsubscribe[^"]+)"', body
        )
        path = url.group(1).replace("&amp;", "&")
        self.assertEqual(self.url_open(path).status_code, 200)
        self.assertEqual(
            self.url_open(
                path.replace("confirm_unsubscribe", "unsubscribe")
            ).status_code,
            200,
        )
        self.env.invalidate_all()
        self.assertTrue(self.news.subscription_ids.opt_out)

    def test_links_after_the_target_is_uninstalled(self):
        """No record to show the mail for; opting out and saying why still work."""
        contact = self.contacts[0]
        campaign, first, _second, _tag = self.series()
        self.go(campaign)
        mailing = first.pan_mailing_id
        self.env.cr.execute(
            """WITH gone AS (INSERT INTO ir_model (model, name, "order", state)
                    VALUES ('gone.app', '{"en_US": "Gone"}', 'id', 'base') RETURNING id)
               UPDATE mailing_mailing SET mailing_model_id = gone.id
                 FROM gone WHERE mailing_mailing.id = %s""",
            [mailing.id],
        )
        self.env.invalidate_all()
        email, sudo = contact.email, mailing.sudo()
        token = sudo._generate_mailing_recipient_token(contact.id, email)
        query = f"?document_id={contact.id}&email={email}&hash_token={token}"
        path = f"/mailing/{mailing.id}"
        self.assertEqual(self.url_open(f"{path}/view{query}").status_code, 404)
        page = self.url_open(f"{path}/confirm_unsubscribe{query}")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.one_click(contact).status_code, 200)
        blocked = self.env["mail.blacklist"].sudo().search([("email", "=", email)])
        self.assertTrue(blocked)
        reason = self.env["mailing.subscription.optout"].sudo().search([], limit=1)
        for action in ("blocklist_add", "feedback_sent"):
            answer = {
                "mailing_id": mailing.id,
                "document_id": contact.id,
                "email": email,
                "hash_token": token,
                "last_action": action,
                "opt_out_reason_id": reason.id,
                "feedback": f"Why: {action}",
            }
            self.assertTrue(self.make_jsonrpc_request("/mailing/feedback", answer))
            self.env.invalidate_all()
            said = "".join(blocked.message_ids.mapped("body"))
            self.assertEqual(said.count(f"Why: {action}"), 1)
        self.assertEqual(blocked.opt_out_reason_id, reason)

    def test_guessed_link(self):
        campaign, first, _second, _tag = self.series()
        contact = self.contacts[0]
        self.go(campaign)
        path = f"/mailing/{first.pan_mailing_id.id}/unsubscribe_oneclick"
        query = f"?document_id={contact.id}&email={contact.email}&hash_token=guess"
        self.assertEqual(self.url_open(path + query, method="POST").status_code, 401)
        self.env.invalidate_all()
        self.assertFalse(
            self.env["mail.blacklist"].search([("email", "=", contact.email)])
        )

    def test_opted_out_before(self):
        """Not in, as in a mailing of Odoo: somebody still on one of the lists stays."""
        out, half, member = self.make_members(self.news)
        out.subscription_ids.opt_out = True
        half.subscription_ids.opt_out = True
        half.subscription_ids = [Command.create({"list_id": self.offers.id})]
        campaign, first, _second, _tag = self.series(self.news | self.offers)
        self.assertEqual(campaign.pan_audience_count, 2)
        self.go(campaign)
        self.assertEqual(self.sent_to(), sorted((half | member).mapped("email")))
        self.assertFalse(self.activities(first, out))

    def test_opted_out_while_waiting(self):
        """Not through the link of this campaign, and at another record of the address."""
        member, twin = self.make_members(self.news, 2)
        campaign, _first, second, _tag = self.series(self.news)
        self.go(campaign)
        member.subscription_ids.opt_out = True
        self.work(hours=2)
        self.assertEqual(self.sent_to(), sorted(twin.mapped("email")))
        activity = self.activities(second, member)
        self.assertEqual((activity.state, activity.pan_reason), ("cancel", "Opted Out"))

    def test_blacklist_and_not_opened(self):
        campaign = self.make_campaign()
        first = self.add_mailing(campaign, "First")
        reminder = self.add_mailing(
            campaign, "Reminder", first, "mail_not_open", trigger_interval=1
        )
        call = self.add_activity(campaign, "Call", first)
        self.env["mail.blacklist"]._add(self.contacts[0].email)
        self.go(campaign)
        activity = self.activities(first, self.contacts[0])
        self.assertEqual(
            (activity.state, activity.pan_reason), ("cancel", "Blacklisted Address")
        )
        self.assertFalse(self.activities(reminder, self.contacts[0]))
        self.assertEqual(self.activities(call, self.contacts[0]).state, "done")
        self.env["mail.blacklist"]._add(self.contacts[1].email)
        self.work(hours=2)
        self.assertEqual(self.sent_to(), [self.contacts[2].email_formatted])

    def test_template_step_too(self):
        out, blocked, member = self.make_members(self.news)
        campaign = self.on_lists(self.news)
        template = self.env["mail.template"].create(
            {
                "name": "Follow up",
                "model_id": campaign.model_id.id,
                "subject": "Hello",
                "body_html": "<p>Hello</p>",
                "email_to": "{{ object.email }}",
                "use_default_to": False,
            }
        )
        step = self.add_step(
            campaign,
            "Follow up",
            step_type="mail",
            mail_template_id=template.id,
            trigger_interval=1,
        )
        self.go(campaign)
        out.subscription_ids.opt_out = True
        self.env["mail.blacklist"]._add(blocked.email)
        self.work(hours=2)
        self.assertEqual(len(self._mails), 1)
        self.assertEqual(
            self.activities(step).mapped("pan_reason"),
            ["Opted Out", "Blacklisted Address", False],
        )
        done = self.activities(step, member)
        self.assertEqual((done.state, done.mail_status), ("done", "sent"))

    def test_list_in_the_filter_only(self):
        """Its opt-outs count as well, by its id, its name or a field of it."""
        out, member = self.make_members(self.news, 2)
        out.subscription_ids.opt_out = True
        self.news.name = "Gazette of the Test"
        for domain in (
            f"[('list_ids', 'in', [{self.news.id}])]",
            "[('list_ids', 'ilike', 'Gazette of the Test')]",
            f"[('list_ids', 'any', [('id', '=', {self.news.id})])]",
            f"['|', ('id', '=', 0), ('subscription_ids.list_id', '=', {self.news.id})]",
        ):
            with self.subTest(domain):
                campaign = self.on_lists(editable_domain=domain, pan_all_contacts=True)
                self.assertEqual(campaign._pan_lists(), self.news)
                step = self.add_mailing(campaign, "First")
                self.go(campaign)
                self.assertEqual(self.sent_to(), member.mapped("email"))
                self.assertEqual(self.activities(step, out).pan_reason, "Opted Out")
                campaign.done_automation()

    def test_pages_of_another_company(self):
        other = self.env["res.company"].create({"name": "Other Company"})
        self.user_marketing.company_ids += other
        campaign, _first, _second, _tag = self.series()
        campaign.company_id = other
        self.make_website(other)
        self.go(campaign)
        body = self._mails[0]["body"]
        url = re.search(
            r'href="https?://[^/]+(/mailing/\d+/confirm_unsubscribe[^"]+)"', body
        )
        path = url.group(1).replace("&amp;", "&")
        for page in (path, path.replace("confirm_unsubscribe", "unsubscribe")):
            self.assert_page_of(other, self.url_open(page).text)

    def test_opted_out_during_a_batch(self):
        """The batch plans its mail again; the next one leaves it out."""
        campaign, first, _second, _tag = self.series()
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            activity = self.activities(first, self.contacts[0])
            activity.record_id.pan_unsubscribed = True
            self.job()
        self.assertEqual(len(self._mails), 2)
        self.assertEqual((activity.state, activity.pan_reason), ("cancel", "Opted Out"))
