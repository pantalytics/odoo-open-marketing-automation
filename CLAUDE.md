# Open Marketing Automation

Marketing automation for Odoo 19 Community. [docs/DESIGN.md](docs/DESIGN.md)
is the goal and the decisions; read it first. One of the open apps, next to
Helpdesk, Documents and others.

## Layout

| Path | What |
|---|---|
| `automation_oca/` | OCA's module (OCA/automation 18.0), ported to 19.0. AGPL-3 |
| `pan_marketing_automation/` | Ours: the app. LGPL-3 |
| `pan_marketing_automation_sms/` | Ours: a text message as a step, installs itself with `mass_mailing_sms`. LGPL-3 |
| `docs/SCENARIOS.md` | One line per expectation, with how it was run |
| `docs/GAPS.md` | What the design left open, and what was decided |
| `tools/` | The checks below |

A module is a folder at the root with a `__manifest__.py`; the scripts find
them that way.

## Checks

```bash
tools/ci_test.sh                                  # Docker: official odoo:19.0 image, with Chrome added
MODULES=pan_marketing_automation tools/ci_test.sh # one module; DEMO=1 for demo data
ODOO_SRC=/path/to/odoo ODOO_PYTHON=/path/to/python tools/ci_test.sh   # no Docker
BASE_REF=origin/main tools/ci_version_bump.sh
ruff check . && ruff format --check .             # the version in .github/workflows/ci.yml
BASE=http://127.0.0.1:8069 DB=marketing node tools/e2e/run.cjs   # a running Odoo, admin/admin
```

`ci_test.sh` fails on a skipped test, on a module without tests, and when the
JavaScript tests of a module did not run in Chrome. CI does not run the e2e
script: run it by hand.

## Rules

- `automation_oca` changes only for the port and for bugs: one commit per bug,
  in the OCA's style (`[FIX] automation_oca: ...`), so the OCA can take it.
  Features go in our modules. Ruff leaves it alone, except for syntax errors.
- Fields we add to OCA or Odoo models carry the `pan_` prefix.
- Nobody gets a mail twice, and nobody who opted out gets one. A change to
  sending, the jobs or the audience has a test for that.
- Bump `version` in a module's `__manifest__.py` on every change to it, also
  `automation_oca`. A new stored field with a default on a table a job writes
  (`automation_record`, `automation_record_step`, `mailing_trace`): create the
  column in a pre-migrate first.
- A scenario in docs/SCENARIOS.md stays `todo` until it ran. README.md
  promises nothing that is not proven there.
- A test proves behaviour: it fails without the change. Never weaken or skip
  one to get green.
- Nothing in a test or a lab sends real mail or text messages.
- A Python file of ours stays under 500 lines.
- English for code, commits and docs. Short, standard Odoo words on the
  screen. No em-dashes in user-facing text. Public repository: no customer
  names, hosts, personal data or secrets.

## Odoo Enterprise's code

Odoo Enterprise's code is confidential: never open, search, copy, quote or
summarize it, even if you can reach it. That covers `odoo/enterprise`, `+e`
source archives, the files of an Enterprise database or container, and pieces
of it in a chat, issue or search result. The same goes for another vendor's
app for the same job.

Work from Odoo's public documentation (note the page and the date in
`docs/PARITY.md`), Community's code, OCA code within its licence and with
credit, and what users say they need. Names and types of fields in a database
that is migrated are for the migration only.

If you did see some of it: stop, change nothing in this repository, and report
what you saw. Never remove a `Claude-Session` line from a commit.
