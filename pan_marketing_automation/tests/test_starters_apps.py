# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import CampaignCommon


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestStartersApps(CampaignCommon):
    """The starter campaigns on contacts, leads and orders."""

    def starter(self, key):
        campaigns = self.env["automation.configuration"].with_user(self.user_marketing)
        return campaigns.browse(campaigns.pan_create_starter(key)["res_id"])

    def with_app(self, model, *keys):
        """Offered with that app only, and with its rights. Without it there is nothing
        more to run: False."""
        campaigns = self.env["automation.configuration"].with_user(self.user_marketing)

        def offered():
            return {starter["key"] for starter in campaigns.pan_get_starters()}

        self.assertFalse(offered() & {*keys})
        if model not in self.env:
            everything = campaigns.sudo().pan_get_starters()
            self.assertFalse({starter["key"] for starter in everything} & {*keys})
            return False
        self.user_marketing.group_ids += self.env.ref(
            "sales_team.group_sale_salesman_all_leads"
        )
        self.assertLessEqual({*keys}, offered())
        return True

    def step(self, campaign, name, parent=None):
        return campaign.automation_step_ids.filtered(
            lambda s: s.name == name and (not parent or s.parent_id == parent)
        )

    def ours(self):
        """Who got a mail, besides the demo data."""
        return [email for email in self.sent_to() if "@test.example.com" in email]

    def assert_refused(self, campaign, message):
        with self.assertRaisesRegex(UserError, message):
            campaign.start_automation()
        self.assertEqual(campaign.state, "draft")

    # ------------------------------------------------------------
    # Contacts
    # ------------------------------------------------------------

    def put(self, step, old, new):
        mailing = step.pan_mailing_id
        for name in ("body_arch", "body_html"):
            self.assertIn(old, mailing[name])
            mailing[name] = mailing[name].replace(old, new)

    def test_prospect(self):
        seller = new_test_user(self.env, "seller", groups="base.group_user")
        clicks, replies, opens, sleeps, blocked = people = self.make_contacts(5, 10)
        clicks.user_id = seller
        self.env["mail.blacklist"]._add(blocked.email)
        campaign = self.starter("prospect")
        self.assertEqual(campaign.pan_audience_count, 0, "Never everybody")
        self.assert_refused(campaign, 'Fill in "Tags" in the filter')
        tag = self.env["res.partner.category"].create({"name": "Prospect"})
        people.category_id = [Command.link(tag.id)]
        campaign.editable_domain = f"[('category_id', 'in', [{tag.id}])]"
        self.assertEqual(campaign.pan_audience_count, 5)
        first = self.step(campaign, "Catalog")
        again = self.step(campaign, "Reminder")
        link = "https://www.example.com/your-catalog"
        self.assert_refused(campaign, f'Catalog: Replace "{link}" in the mail')
        self.put(first, link, "https://shop.test.example.com/catalog.pdf")
        self.assert_refused(campaign, f'Reminder: Replace "{link}" in the mail')
        self.put(again, link, "https://shop.test.example.com/catalog.pdf")
        self.go(campaign)
        everybody = [p.email_formatted for p in people - blocked]
        self.assertEqual(self.ours(), sorted(everybody))
        self.click(first, clicks, hours=1)
        with self.after(hours=1):
            self.trace(first, replies | opens).set_opened()
            self.trace(first, replies).set_replied()  # as Odoo does for a reply
        self.work(hours=2)
        call = self.env.ref("mail.mail_activity_data_call")
        self.assertEqual(clicks.activity_ids.activity_type_id, call)
        self.assertEqual(clicks.activity_ids.user_id, seller)
        self.assertEqual(replies.activity_ids.summary, "Replied to our catalog")
        self.assertEqual(
            replies.activity_ids.user_id, self.user_marketing, "Nobody's: whose it is"
        )
        self.assertFalse((opens | sleeps | blocked).activity_ids)
        self.work(days=6)
        self.assertEqual(self.ours(), [sleeps.email_formatted])
        self.assertEqual(self._mails[0]["subject"], "Did you see our catalog?")
        self.click(again, sleeps, days=6, hours=1)
        self.work(days=6, hours=2)
        self.assertEqual(sleeps.activity_ids.summary, "Looked at our catalog")

    def test_anniversary(self):
        almost, long_ago, new, blocked = people = self.make_contacts(4, 20)
        self.set_date(almost | blocked, days=-360)
        self.set_date(long_ago, days=-800)
        self.set_date(new, days=0)
        colleague = self.user_marketing.partner_id
        self.set_date(colleague, days=-360)
        self.env["mail.blacklist"]._add(blocked.email)
        campaign = self.starter("anniversary")
        self.assert_refused(campaign, r'Replace "\[DISCOUNT CODE\]" in the mail')
        mail = self.step(campaign, "One Year")
        self.assertIn("DISCOUNT CODE", mail._pan_flow_row(0)["problem"])
        self.put(mail, "[DISCOUNT CODE]", "THANKS")
        self.go(campaign)
        self.assertEqual(self._mails, [])
        self.work(days=4)
        self.assertEqual(self._mails, [])
        self.work(days=7)
        self.assertEqual(self.ours(), [almost.email_formatted])
        self.assertIn("THANKS", self._mails[0]["body"])
        self.assertEqual(
            self.activities(mail, long_ago).pan_reason, "The date has passed"
        )
        self.assertFalse(self.activities(mail, colleague), "No colleagues")
        self.work(days=367)
        self.assertIn(new.email_formatted, self.ours())
        self.assertNotIn(almost.email_formatted, self.ours(), "Not each year")
        self.assertEqual(len(self.activities(mail, people)), 4)

    def test_an_unfinished_mail_never_goes_out(self):
        """However the code was edited, and also when it comes back while it runs."""
        campaign = self.make_campaign()
        mailing = self.add_mailing(campaign, "First").pan_mailing_id
        for unfinished in (
            "<p>Use [DISCOUNT CODE] now</p>",
            "<p>Use [<b>DISCOUNT</b>&nbsp;code]</p>",
            '<a href="https://www.example.com/your-catalog">Catalog</a>',
        ):
            mailing.body_html = unfinished
            with self.subTest(unfinished), self.assertRaises(ValidationError):
                campaign.start_automation()
        mailing.body_html = "<p>Hello</p>"
        mailing.subject = "[DISCOUNT CODE] for you"
        with self.assertRaises(ValidationError):
            campaign.start_automation()
        mailing.subject = "Hello"
        with self.after(), self.outbox():
            campaign.start_automation()
            self.intake()
            mailing.body_html = "<p>Use [DISCOUNT CODE]</p>"
            self.job()
        self.assertEqual(self._mails, [])

    def test_a_filter_without_a_value(self):
        """Refused when it makes the audience empty for sure, not next to an OR."""
        campaign = self.make_campaign(editable_domain="[('category_id', 'in', [])]")
        self.add_mailing(campaign, "First")
        self.assert_refused(campaign, 'Fill in "Tags"')
        campaign.editable_domain = (
            f"['|', ('category_id', 'in', []), ('category_id', 'in', [{self.tag.id}])]"
        )
        self.go(campaign)
        self.assertEqual(len(self._mails), 3)

    def test_an_empty_value_is_never_everybody(self):
        campaign = self.make_campaign()
        self.add_mailing(campaign, "First")
        tag = self.tag.id
        for domain in (
            "[('name', 'ilike', '')]",
            "[('name', 'ilike', ' ')]",
            "[('name', '=ilike', False)]",
            "[('name', '=ilike', '%')]",
            "[('country_id', '=?', False)]",
            "['!', ('create_date', '>=', False)]",
            "['!', ('id', 'child_of', [])]",
            "[('country_id', 'ilike', '')]",
            "[('category_id', 'not in', [])]",
            "['!', ('category_id', 'in', [])]",
            "[('category_id', 'any', [])]",
            "[('category_id', 'any', [('name', 'ilike', '')])]",
            f"['|', ('category_id', 'in', [{tag}]), ('name', 'ilike', '')]",
            f"['!', '&', ('category_id', 'in', [{tag}]), ('id', 'in', [])]",
        ):
            with self.subTest(domain=domain):
                campaign.editable_domain = domain
                self.assert_refused(campaign, "Fill in")
        for domain in (
            f"['!', '|', ('category_id', 'not in', [{tag}]), ('email', '=', False)]",
            "[('email', '!=', False), ('color', '>=', 0), ('color', '!=', 0)]",
            "[('name', '=ilike', 'Contact%')]",
            "[('phone', '!=', '')]",
            "['!', ('phone', '=', '')]",
            "[('phone', '=', '')]",
        ):
            with self.subTest(domain=domain):
                campaign.editable_domain = domain
                self.assertFalse(campaign._pan_unfilled(campaign._pan_filter))

    def test_an_empty_value_later(self):
        """On an activity, and on a campaign that runs."""
        campaign = self.make_campaign()
        step = self.add_mailing(campaign, "First")
        standard, step.domain = step.domain, "[('category_id', 'not in', [])]"
        self.assert_refused(campaign, 'Fill in "Tags"')
        step.domain = standard
        campaign.start_automation()
        with self.assertRaisesRegex(UserError, "Fill in"):
            campaign.editable_domain = "[('name', 'ilike', '')]"

    # ------------------------------------------------------------
    # CRM
    # ------------------------------------------------------------

    def make_lead(self, name, **vals):
        return self.env["crm.lead"].create(
            {
                "name": name,
                "contact_name": name,
                "email_from": f"{name.lower()}@test.example.com",
                "user_id": self.user_marketing.id,
                **vals,
            }
        )

    def test_calls(self):
        if not self.with_app("crm.lead", "calls"):
            return
        seller = new_test_user(
            self.env, "seller", groups="sales_team.group_sale_salesman"
        )
        known, later, busy = self.contacts
        self.set_date(known | busy, days=-3)
        campaign = self.starter("calls")
        call = campaign.automation_step_ids
        old = self.make_lead("Old", partner_id=known.id)
        self.set_date(old, hours=-2)
        self.go(campaign)
        self.assertFalse(old.activity_ids, "It was there before Start")

        lead = self.make_lead("Known", partner_id=known.id, user_id=seller.id)
        nobodys = self.make_lead("Nobody", partner_id=known.id, user_id=False)
        stranger = self.make_lead("Stranger")
        won = self.make_lead("Won", partner_id=busy.id)
        made = self.make_lead("Made", partner_id=later.id)
        leads = lead | nobodys | stranger | won | made
        self.set_date(leads, days=1)
        self.set_date(later, days=1, minutes=1)
        won.action_set_won()
        self.assertEqual((campaign.pan_audience_count, call.pan_matching_count), (2, 2))
        self.work(days=1, hours=1)
        self.assertEqual(lead.activity_ids.user_id, seller)
        self.assertEqual(
            lead.activity_ids.activity_type_id,
            self.env.ref("mail.mail_activity_data_call"),
        )
        self.assertEqual(nobodys.activity_ids.user_id, self.user_marketing)
        self.assertEqual(self.ours(), [], "Nothing to the customer")
        for hours in (2, 23, 25, 50):  # nor when the contact is there for a day
            self.work(days=1, hours=hours)
        self.assertFalse((stranger | made | won).activity_ids)
        self.assertEqual(len((lead | nobodys).activity_ids), 2, "Once")

        # The new customer comes back.
        returns = self.make_lead("Returns", partner_id=later.id)
        self.set_date(returns, days=5)
        self.work(days=5, hours=1)
        self.assertEqual(len(returns.activity_ids), 1)
        self.assertFalse(made.activity_ids)

        # With a delay of a week it still comes, unless the lead was won.
        call.write({"trigger_interval": 7, "trigger_interval_type": "days"})
        slow, soon_won = (
            self.make_lead(name, partner_id=known.id) for name in ("Slow", "Soon")
        )
        self.set_date(slow | soon_won, days=8)
        self.work(days=8, hours=1)
        soon_won.action_set_won()
        self.work(days=16)
        self.assertEqual(len(slow.activity_ids), 1)
        self.assertFalse(soon_won.activity_ids)
        data = campaign.with_env(self.env)._export_configuration()
        values = campaign._create_document_from_data_vals(data)
        self.assertTrue(values["pan_known_contact"])

    def test_hot_lead(self):
        if not self.with_app("crm.lead", "hot_lead"):
            return
        campaign = self.starter("hot_lead")
        action = campaign.automation_step_ids.server_action_id
        self.assertTrue(action.sudo().pan_in_campaigns)
        for right in ("write", "create", "unlink"):
            self.assertFalse(action.has_access(right), "No new rights")
        again = self.starter("hot_lead").automation_step_ids.server_action_id
        self.assertEqual(again, action)
        leads = [self.make_lead(name) for name in ("Old", "Hot", "Cold", "Top", "Won")]
        old, hot, cold, top, won = leads
        blocked = self.make_lead("Blocked")
        self.env["mail.blacklist"]._add(blocked.email_from)
        top.priority = "3"
        self.set_date(old, days=-1)
        # Not the clock of the machine: in the first minutes of an hour it is before Start.
        self.set_date(hot + cold + top + won + blocked)
        self.go(campaign)
        self.assertEqual(
            self.sent_to(),
            [f"{name}@test.example.com" for name in ("cold", "hot", "top", "won")],
        )
        self.assertIn("Hot", "".join(mail["body"] for mail in self._mails))
        self.assertEqual({lead.priority for lead in (hot, cold, won)}, {"0"})
        mail = self.step(campaign, "Thank You")
        with self.after(hours=1):
            for lead in (hot, top, won):
                self.trace(mail, lead).set_opened()
        won.action_set_won()
        self.work(hours=2)
        self.env.invalidate_all()
        self.assertEqual(
            [lead.priority for lead in (hot, cold, top, won, blocked)],
            ["2", "0", "3", "0", "0"],
        )
        self.assertEqual(self._mails, [])

    @mute_logger("odoo.addons.base.models.ir_actions")
    def test_hot_lead_with_the_rights_of_the_responsible(self):
        """The action is for every marketing user, not every lead."""
        if not self.with_app("crm.lead", "hot_lead"):
            return
        campaign = self.starter("hot_lead")
        action = campaign.automation_step_ids.server_action_id
        lead = self.make_lead("Secret", user_id=self.env.ref("base.user_admin").id)
        other = new_test_user(
            self.env,
            "own_leads",
            groups="mass_mailing.group_mass_mailing_user,sales_team.group_sale_salesman",
        )
        run = action.with_user(other).with_context(
            active_model="crm.lead", active_id=lead.id, active_ids=lead.ids
        )
        with self.assertRaises(AccessError):
            run.run()
        self.assertEqual(lead.priority, "0")
        with self.assertRaises(AccessError):
            action.with_user(other).value = "3"

    # ------------------------------------------------------------
    # Sales
    # ------------------------------------------------------------

    def make_order(self, partner, product, confirm=True, **delta):
        with self.after(**delta):
            order = self.env["sale.order"].create(
                {
                    "partner_id": partner.id,
                    "order_line": [Command.create({"product_id": product.id})],
                }
            )
            if confirm:
                order.action_confirm()
        return order

    def make_products(self):
        return self.env["product.product"].create(
            [{"name": "Lamp", "list_price": 10}, {"name": "Chair", "list_price": 20}]
        )

    def test_purchase(self):
        if not self.with_app("sale.order", "purchase"):
            return
        lamp, chair = self.make_products()
        anna, other, slow, cancels, blocked, past, left = self.make_contacts(7, 30)
        self.env["mail.blacklist"]._add(blocked.email)
        self.make_order(past, lamp, days=-30)
        self.make_order(anna, lamp)
        self.make_order(anna, lamp, hours=2)
        self.make_order(other, chair)
        self.make_order(blocked, lamp)
        self.make_order(left, lamp)
        quotation = self.make_order(slow, lamp, confirm=False)
        cancelled = self.make_order(cancels, lamp)
        campaign = self.starter("purchase")
        self.assertEqual(campaign.pan_audience_count, 0, "Never everybody")
        self.assert_refused(campaign, 'Fill in "Product" in the filter')
        campaign.editable_domain = campaign.editable_domain.replace(
            "[])", f"[{lamp.id}])"
        )
        self.go(campaign)
        self.assertEqual(self._mails, [])
        with self.after(days=3):
            quotation.action_confirm()
            cancelled._action_cancel()
            left.active = False
        self.work(days=3, hours=1)
        self.work(days=6)
        self.assertEqual(self._mails, [])
        self.work(days=7, hours=3)
        self.assertEqual(self.ours(), [anna.email_formatted], "Once for two orders")
        self.assertIn(anna.name, self._mails[0]["body"])
        self.assertEqual(self._mails[0]["subject"], "How do you like it?")
        self.work(days=10, hours=1)
        self.assertEqual(self.ours(), [slow.email_formatted])
        self.work(days=40)
        self.assertEqual(self.ours(), [])

    def test_repeat(self):
        if not self.with_app("sale.order", "repeat"):
            return
        lamp, chair = self.make_products()
        once, again, guest, regular, blocked, left, boss, clerk = people = (
            self.make_contacts(8, 40)
        )
        clerk.parent_id = boss
        boss.is_company = True
        self.env["mail.blacklist"]._add(blocked.email)
        self.make_order(regular, lamp, days=-200)
        for partner in people - clerk:
            self.make_order(partner, lamp)
        self.make_order(once, chair, confirm=False)
        campaign = self.starter("repeat")
        self.go(campaign)
        self.assertEqual(self._mails, [])
        self.make_order(again, chair, days=14)
        left.active = False
        # A guest of the webshop is a new contact each time; a colleague orders too.
        twin = self.make_contacts(1, 50, email=guest.email.upper())
        self.make_order(twin, chair, days=14)
        self.make_order(clerk, chair, days=20)
        self.work(days=14, hours=1)
        self.work(days=27)
        self.assertEqual(self.ours(), [])
        self.work(days=28, hours=1)
        self.assertEqual(self.ours(), [once.email_formatted])
        mine = [mail for mail in self._mails if mail["email_to"] == self.ours()]
        self.assertIn(once.name, mine[0]["body"])
        self.work(days=60)
        self.assertEqual(self.ours(), [], "Who came back is no first order again")

    def test_order_count(self):
        Partner = self.env["res.partner"]
        known = "pan_order_count" in Partner.fields_get()
        self.assertEqual(known, "sale.order" in self.env)
        zero = [("id", "in", self.contacts.ids), ("pan_order_count", "=", 0)]
        if not self.with_app("sale.order", "repeat"):
            # Sales was uninstalled: an error on the campaign, never everybody.
            with self.assertRaisesRegex(UserError, "Sales"):
                Partner.search(zero)
            return
        self.assertEqual(Partner.search(zero), self.contacts)
        lamp, _chair = self.make_products()
        none, one, two = self.contacts
        self.make_order(one, lamp)
        self.make_order(two, lamp)
        self.make_order(two, lamp)
        self.make_order(none, lamp, confirm=False)
        self.assertEqual(self.contacts.mapped("pan_order_count"), [0, 1, 2])
        for operator, value, expected in (
            ("=", 1, one),
            ("!=", 1, none | two),
            ("in", [0, 2], none | two),
            (">", 0, one | two),
            ("<", 2, none | one),
            (">=", 2, two),
            ("<=", 0, none),
        ):
            domain = [
                ("id", "in", self.contacts.ids),
                ("pan_order_count", operator, value),
            ]
            with self.subTest(operator=operator, value=value):
                self.assertEqual(Partner.search(domain), expected)

    def test_repeat_needs_to_see_all_orders(self):
        """Who sees only their own would mail a colleague's regular customer."""
        if not self.with_app("sale.order", "repeat"):
            return
        own = new_test_user(
            self.env,
            "own_orders",
            groups="mass_mailing.group_mass_mailing_user,sales_team.group_sale_salesman",
        )
        campaigns = self.env["automation.configuration"].with_user(own)
        offered = [starter["key"] for starter in campaigns.pan_get_starters()]
        self.assertIn("purchase", offered)
        self.assertNotIn("repeat", offered)
        copy = self.starter("repeat").with_user(own).copy()
        self.assertEqual(copy.pan_user_id, own)
        self.assert_refused(copy, "right to see all orders")
        self.assertEqual(self.contacts.with_user(own)[0].pan_order_count, 0)
