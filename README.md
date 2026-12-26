# Open Marketing Automation for Odoo Community

Campaigns that run by themselves, on Odoo 19 Community: who fits a filter gets
in, and then one step follows another. A mail, a reminder three days later to
who did not open it, a call for a colleague when somebody clicked.

**In development.** Nothing here is released yet. What the app has to do is in
[docs/DESIGN.md](docs/DESIGN.md). What was tried, and what came out, is in
[docs/SCENARIOS.md](docs/SCENARIOS.md): a line that says `todo` there is not
proven, so do not count on it.

## Modules

| Module | What | State | Licence |
|---|---|---|---|
| `automation_oca` | The engine and its screens, from the OCA | Ported to 19.0, its own tests run in CI | AGPL-3 |
| `pan_marketing_automation` | The app: mailings from Email Marketing as a step, opt-out, large numbers, results | Being built | LGPL-3 |
| `pan_marketing_automation_sms` | A text message as a step; installs itself with SMS Marketing | Being built | LGPL-3 |

A module that is not in this repository yet has no folder here.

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

Its menu is Automation, for users with the Automation rights User or Manager.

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
| `tools/ci_test.sh` | Installs every module here in a fresh database and runs its tests, the JavaScript ones in Chrome too. Docker by default; `ODOO_SRC=` for a local Odoo |
| `tools/ci_version_bump.sh` | Fails when a module changed and its version did not go up |
| `tools/e2e/run.cjs` | Opens the app and each of its screens in a browser (Node, Playwright) and fails on any error |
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
