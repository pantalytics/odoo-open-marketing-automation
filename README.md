# Open Marketing Automation for Odoo Community

Campaigns that run by themselves, on Odoo 19 Community: who fits a filter gets
in, and then one step follows another. A mail, a reminder three days later to
who did not open it, a call for a colleague when somebody clicked.

![A campaign](docs/screens/campaign.png)

**In development.** Nothing here is released yet. What the app has to do is in
[docs/DESIGN.md](docs/DESIGN.md). What was tried, and what came out, is in
[docs/SCENARIOS.md](docs/SCENARIOS.md): a line that says `todo` there is not
proven, so do not count on it.

## Modules

| Module | What | State | Licence |
|---|---|---|---|
| `automation_oca` | The engine and its screens, from the OCA | Ported to 19.0, its own tests run in CI | AGPL-3 |
| `pan_marketing_automation` | The app: mailings from Email Marketing as an activity, opt-out, large numbers, screens, results, starter campaigns | Works in tests and in a browser on demo data, not in use anywhere yet | LGPL-3 |
| `pan_marketing_automation_sms` | A text message as an activity; installs itself with SMS Marketing | Works in tests with a stand-in for the SMS provider, no real text was sent yet | LGPL-3 |

## What the app does

- **Marketing Automation** is a menu of its own, for users of Email Marketing. Starter
  campaigns are there to begin with: Tag Who Clicks, Commercial Prospection, Welcome,
  Double Opt-in and Anniversary Discount; with CRM Scheduled Calls, Prioritize Hot Leads
  and Follow Up a Lead; with Sales Purchase Follow-up and Create Repeat Customers. One
  with something to fill in, such as a discount code or a product, does not start before
  that is done.
- A campaign has a target, such as contacts, mailing contacts or leads, a filter, and a
  unique field so that one address gets in once. For mailing contacts you choose the
  mailing lists. **Only New** takes who joined the list, or was created, after the first
  start. The campaign shows how many records get in, and which. A filter can be kept as
  a favorite, shared with Email Marketing. Archived records get in when you say so.
- **Sending Hours** hold mails and texts until the hours you set, on working days only if you want.
  An out-of-office does not count as opened or replied.
- The activities stand under each other: an email made in Odoo's own mail editor, an
  email template, a tag, on or off a mailing list, a server action, a to-do for a colleague, or a
  text message with SMS Marketing. Under each you add what comes next: opened, not opened, clicked, not
  clicked, replied, not replied, bounced.
- **Test** takes one record through it, activity by activity, without waiting; the mail
  goes to you. It asks first when an activity works on the real record.
- **Start** says how many records get in, from which list, and how many get which
  activity at once; after a stop also what is overdue. **Stop** stops at once. A running
  campaign asks before a change lets more people in.
- Each activity shows how many were sent, opened, clicked, replied and bounced, and
  opens the list behind each figure. A participant shows what it had, when, and why
  something was left out. Failed activities are retried by selection.

Who tests a campaign or plans activities on contacts also needs the right to change
contacts (Contact, Creation), as everywhere in Odoo.

## What `automation_oca` does

- A campaign is for one kind of record, such as contacts, with a filter. New
  records that fit get in by a job, every 6 hours, or when somebody presses a
  button.
- A step sends a mail from a template, runs a server action or plans an
  activity for a colleague.
- A step comes at the start, after another step, or after what happened to a
  mail (opened, not opened, clicked, not clicked, replied, not replied,
  bounced) or to an activity (done, not done, cancelled). It can wait hours or
  days, or go by a date of the record. A job runs what is due every hour.
- A campaign can be tried on one record, and exported and imported.

Its menu is Automation, for users with the Automation rights User or Manager. With
`pan_marketing_automation` that menu is off: its own takes over.

## Installing

You need Odoo 19 Community, nothing from outside Odoo.

1. Get this repository on the server, branch `19.0` once there is a release,
   `main` until then.
2. Put its folder on `addons_path`, next to Odoo's own:
   `addons_path = /path/to/odoo/addons,/path/to/odoo-open-marketing-automation`
3. Restart Odoo, choose Update Apps List, and install the module.

| Module | Needs |
|---|---|
| `automation_oca` | `mail`, `link_tracker` |
| `pan_marketing_automation` | `automation_oca`, `mass_mailing` |
| `pan_marketing_automation_sms` | `pan_marketing_automation`, `mass_mailing_sms` |

Do not put another `automation_oca` on the addons path as well: Odoo takes the
first one it finds.

A started campaign sends real mail to real people. Try it on a copy of your
database that cannot send mail first.

## Where `automation_oca` comes from

From [OCA/automation](https://github.com/OCA/automation), branch 18.0, commit
`c2d94a957862a262142b6e6dd11fc565f057bc3a`, version 18.0.1.0.5, by Dixmit and
the OCA's contributors
([who](automation_oca/readme/CONTRIBUTORS.md)). The OCA had no version for
19.0 when we started. The first commit here is their module unchanged; after it
come the port to 19.0 and one commit per bug we found, so that the OCA can take
them. Our own additions are in our own modules. When the OCA has its own 19.0,
this copy goes.

## Layout

| Path | What it is |
|---|---|
| `automation_oca/`, `pan_*/` | The Odoo modules |
| `tools/ci_test.sh` | Installs every module here in a fresh database and runs its tests, the JavaScript ones in Chrome too. Then it uninstalls CRM under a running campaign, and the app itself, for real. Docker by default; `ODOO_SRC=` for a local Odoo |
| `tools/ci_version_bump.sh` | Fails when a module changed and its version did not go up |
| `tools/e2e/run.cjs` | Opens the app and each of its screens in a browser (Node, Playwright) and fails on any error, then does a marketer's day (`campaign.cjs`). Needs `SMTP_HOST` when Odoo runs in a container |
| `docs/screens/` | Screenshots, 1440 and 390 pixels wide, on demo data |
| `docs/DESIGN.md` | The goal and the decisions |
| `docs/SCENARIOS.md` | What people do with it and what goes wrong, and how each was run |
| `docs/GAPS.md` | What the design left open, and what was decided |

## Branches

`main` is the source. `19.0` is the release branch for Odoo 19 and is what
servers install from. A release is a PR from `main` into `19.0`.

## Licence

`automation_oca` is AGPL-3.0 or later, by its authors (`LICENSE.AGPL-3.0`).
Everything else here is LGPL-3.0 or later (`LICENSE`). Our modules need
`automation_oca`, so an installation that runs them together runs AGPL code:
who uses it over a network can ask for the source. There is no code from Odoo
Enterprise in this repository.

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.
