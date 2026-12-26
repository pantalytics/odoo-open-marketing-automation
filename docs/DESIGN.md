# Open Marketing Automation: design

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

## Goal

A small company on Odoo 19 Community sends a series of emails, texts and internal actions to
contacts, leads or mailing list members by itself: a welcome series, a follow up after a quote,
a reminder to who did not open. It also takes over the campaigns of an Odoo that comes from
Enterprise.

**Done:**
1. A marketer builds a three step campaign (mail, reminder when not opened, activity when
   clicked) without developer mode, tests it on one record, starts it, and reads per step how many
   were sent, opened, clicked, replied and bounced.
2. Nobody gets a mail twice from one step, nobody on the blacklist or unsubscribed gets one, and
   stopping a campaign stops it at once.
3. A campaign of 10,000 participants runs in batches; one failing record does not stop the others,
   and a cron that dies half way goes on without sending again.
4. Migrate puts an Enterprise backup's campaigns, activities, participants and their history here.

## Parts

| Module | What | Licence |
|---|---|---|
| `automation_oca` | OCA's module (OCA/automation 18.0), ported to 19.0. The OCA has no 19.0 yet. Only what the port needs changes here, so it can go to the OCA as it is and be dropped from here when theirs is out. Bugs found on the way: own commit each, for the OCA too | AGPL-3 |
| `pan_marketing_automation` | Ours: the app. Mailings as a step, opt-out, batches, results, screens, starter campaigns | LGPL-3 |
| `pan_marketing_automation_sms` | Ours, installs itself with `mass_mailing_sms`: a text message as a step | LGPL-3 |

`pan_marketing_automation` depends on `automation_oca` and `mass_mailing`.

## Decisions

1. **A mail step is a mailing** (`mailing.mailing`), made and designed in Odoo's own Email
   Marketing editor. New `step_type` `mailing`. It gives us the editor, the unsubscribe link, the
   blacklist, traces, UTM and link tracking that Odoo keeps up to date. OCA's `mail` step (a
   `mail.template`) stays for messages that are not marketing, such as an order follow up.
   A mailing that belongs to a step (`pan_automation_step_id`) is not in Email Marketing's own
   lists and its queue never sends it: only the step does.
2. **One record of what happened.** Odoo's `mailing.trace` is the truth for sent, opened, clicked,
   replied and bounced. A trace has the participant's step (`pan_record_step_id`); its `set_*`
   methods tell the step, which starts or rejects the next ones.
3. **Exactly once.** The step is marked and committed before its mail goes out in a batch; a step
   that was running when the server stopped is shown as an error to look at, never sent again by itself.
4. **Batches.** The crons take a limited number of steps, commit per batch and trigger themselves
   again (Odoo 19's `_commit_progress`). One mailing step sends all its due participants of the batch in one go,
   not one composer per person.
5. **Stopping stops.** Done or archived: scheduled steps do not run. Starting again goes on
   where it was. Changing a running campaign: a new step applies to who gets there after, and "Update
   participants" adds it for who is past that point, asked for by the user.
6. **Words** are Odoo's standard ones: Campaign, Activity, Participant, Trigger, Test, Start, Stop.
   No explaining sentences on the screen. Brand and icon as the other Open apps.
7. Rights: a user of Email Marketing builds and runs campaigns. A server action in a campaign needs
   the rights Odoo asks for server actions. No new way for a user to read or write records they
   may not.
8. Nothing is sent by a test except the test mail to the tester's own address.

## Rules

Our fields on others' models carry `pan_`. Odoo Enterprise's code is never opened, copied or quoted:
work from this page, the public user documentation and Community's code. Public repository: no
customer names. English, no em-dashes. A Python file stays under 500 lines (OCA's own excepted).
