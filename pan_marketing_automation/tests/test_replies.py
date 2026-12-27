# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.tests import tagged

from .common import CampaignCommon

# As the servers of these send them, with the names taken out.
AUTOMATIC = {
    "Exchange": """Subject: Automatic reply: First
Auto-Submitted: auto-generated
X-Auto-Response-Suppress: All
X-MS-Exchange-Generated-Message-Source: Mailbox Rules Agent
""",
    "Gmail": """Subject: Out of office Re: First
Precedence: bulk
X-Autoreply: yes
Auto-Submitted: auto-replied
""",
    "vacation program": """Subject: Away
Auto-Submitted: auto-replied (vacation)
""",
    "with a parameter": """Subject: Away
Auto-Submitted: Auto-Replied; owner-email="away@test.example.com"
""",
    "only X-Autoreply": "Subject: Away\nX-Autoreply: yes\n",
    "only X-Autorespond": "Subject: Away\nX-Autorespond: Re: First\n",
    "only Precedence": "Subject: Away\nPrecedence: auto_reply\n",
}
BY_HAND = {
    "Outlook": """Subject: RE: First
Thread-Topic: First
X-Auto-Response-Suppress: DR, OOF, AutoReply
X-MS-Has-Attach:
""",
    "Gmail": "Subject: Re: First\nMIME-Version: 1.0\n",
    "said to be": "Subject: Re: First\nAuto-Submitted: No\n",
    "a list's": "Subject: Re: First\nPrecedence: list\n",
}


@tagged("post_install", "-at_install", "pan_marketing_automation")
class TestReplies(CampaignCommon):
    def answer(self, contact, message_id, headers, number=1):
        """A mail that comes in at the Reply-To, as the mail server hands it over."""
        raw = f"""Return-Path: <>
From: {contact.email_formatted}
To: answers@test.example.com
Date: Mon, 04 Jan 2027 10:00:00 +0100
Message-Id: <answer-{number}-{contact.id}@test.example.com>
In-Reply-To: {message_id}
References: {message_id}
{headers}Content-Type: text/plain; charset="utf-8"

I am back on Monday."""
        with self.outbox():
            return self.env["mail.thread"].message_process("mailing.contact", raw)

    def campaign_with_replies(self, step_type="mailing"):
        campaign = self.make_campaign()
        if step_type == "mailing":
            first = self.add_mailing(campaign, "First")
        else:
            template = self.env["mail.template"].create(
                {
                    "name": "First",
                    "model_id": campaign.model_id.id,
                    "subject": "First",
                    "body_html": "<p>Hello</p>",
                    "email_to": "{{ object.email }}",
                }
            )
            first = self.add_step(
                campaign, "First", step_type="mail", mail_template_id=template.id
            )
        steps = {
            name: self.add_tag(campaign, name, first, name, **vals)
            for name, vals in {
                "mail_reply": {},
                "mail_not_reply": {"trigger_interval": 1},
                "mail_not_open": {"trigger_interval": 1},
            }.items()
        }
        self.go(campaign)
        return first, steps

    def message_id(self, first, contact):
        activity = self.activities(first, contact)
        return activity.pan_trace_ids.message_id or activity.message_id

    def check(self, step_type):
        contacts = self.contacts + self.make_contacts(
            len(AUTOMATIC) + len(BY_HAND) - 3, start=10
        )
        first, steps = self.campaign_with_replies(step_type)
        answers = [
            *((name, headers, True) for name, headers in AUTOMATIC.items()),
            *((name, headers, False) for name, headers in BY_HAND.items()),
        ]
        for contact, (name, headers, _automatic) in zip(contacts, answers):
            with self.after(minutes=20):
                landed = self.answer(contact, self.message_id(first, contact), headers)
            with self.subTest(name):
                self.assertTrue(landed, "It is in Odoo all the same")
        self.work(hours=2)
        for contact, (name, _headers, automatic) in zip(contacts, answers):
            activity = self.activities(first, contact)
            states = {
                trigger: self.activities(step, contact).state
                for trigger, step in steps.items()
            }
            with self.subTest(name, automatic=automatic):
                self.assertEqual(bool(activity.mail_replied_on), not automatic)
                self.assertEqual(bool(activity.mail_opened_on), not automatic)
                self.assertEqual("reply" in activity._pan_happened(), not automatic)
                self.assertEqual(
                    states,
                    {
                        "mail_reply": "scheduled" if automatic else "done",
                        "mail_not_reply": "done" if automatic else "rejected",
                        "mail_not_open": "done" if automatic else "rejected",
                    },
                )
        return first

    def test_mailing(self):
        first = self.check("mailing")
        self.assertEqual(first.pan_replied_count, len(BY_HAND))

    def test_email_template(self):
        self.check("mail")

    def test_out_of_office_and_then_an_answer(self):
        first, steps = self.campaign_with_replies()
        contact = self.contacts[0]
        message_id = self.message_id(first, contact)
        with self.after(minutes=10):
            self.answer(contact, message_id, AUTOMATIC["Exchange"])
        with self.after(minutes=20):
            self.answer(contact, message_id, BY_HAND["Outlook"], number=2)
        self.work(hours=2)
        self.assertEqual(self.activities(steps["mail_reply"], contact).state, "done")
        self.assertEqual(
            self.activities(steps["mail_not_reply"], contact).state, "rejected"
        )

    def test_email_marketing_stays_as_odoo_does_it(self):
        contact = self.contacts[0]
        mailing = self.env["mailing.mailing"].create(
            {
                "subject": "Plain",
                "body_html": "<p>Hello</p>",
                "mailing_model_id": self.env.ref("base.model_res_partner").id,
                "mailing_domain": f"[('id', '=', {contact.id})]",
            }
        )
        with self.outbox():
            mailing.action_send_mail()
        trace = mailing.mailing_trace_ids
        self.answer(contact, trace.message_id, AUTOMATIC["Exchange"])
        self.assertEqual(trace.trace_status, "reply")
