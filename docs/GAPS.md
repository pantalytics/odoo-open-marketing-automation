# Gaps

What the public Odoo 19 documentation of Marketing Automation describes and docs/DESIGN.md does
not cover, and choices docs/SCENARIOS.md ran into. A proposal: the lead decides.

"OCA has it" is about `automation_oca` as it is in this repository, read, not run.

## Features

| Feature in the documentation | Small company needs it | Why |
|---|---|---|
| Delay in weeks and months | yes | Every unit in the documentation has to come over from Enterprise, and "after 1 month" is not 30 days; OCA has hours and days only. |
| Expiry on every activity | yes | A campaign that stood still must not send old news; OCA has it on some triggers only, not on "after another activity" or "not opened". |
| Favorite filters | yes, later | At first no: a small company has few campaigns. In since DESIGN.md decision 24. |
| Include archived records in the audience | yes, later | At first no: nobody mails contacts they archived. In since DESIGN.md decision 25, off by default. |
| Responsible person on the campaign | yes | It decides whose sender, language and time zone are used when the job sends. |
| Warning with an Update button when a changed campaign starts again | yes | Without it the marketer does not know that who is past the change gets nothing; DESIGN.md has the button, not the warning. |
| Who completed the campaign is taken in again after a change | yes | It is what Update participants is for, but only for the new activity, never for one they had. |
| Run each activity of a test by hand, children shown after the parent | yes | Nobody waits three days to see whether the reminder works. |
| Make a new contact from the test window | no | Picking an existing one is enough. |
| Count of matching records at the audience and at each activity | yes | It is the last check before a mail goes to the wrong 5000 people. |
| Graph per activity over time | yes, later | At first no: the figures answer the question. In since, see DESIGN.md 29. |
| Report on activities over all campaigns, and one on participants | yes | "What did this customer get from us" goes over all campaigns; lists with filters first, since then with a chart as well. |
| Link clicks per campaign | yes | It says what people want; Odoo's link tracker has it once the campaign is on the link. |
| Double opt-in starter campaign | yes | Shows that somebody with access to that mailbox pressed the button, and when. Who signed up, and for what, it does not show. |
| Starters: welcome, commercial prospection, tag who clicks, hot leads, calls | yes | An empty screen is where a first campaign ends; three or four good ones are enough. |
| Starters for a webshop: anniversary, after a purchase, repeat customers | yes | The last two are offered when Sales is there, as those for CRM; no module of its own. |
| WhatsApp message as an activity | no | Community has no WhatsApp to send with; a migrated one is named in the report. |

## Not in that documentation, but expected from a mail flow

| Feature | Small company needs it | Why |
|---|---|---|
| Send on working days or between certain hours | no | Useful, HubSpot has it, but a first version works without; a delay can be chosen. |
| Take somebody out of the campaign by hand | yes | The customer who calls to complain has to be out at once. |
| Leave the campaign when a goal is reached, such as an order | yes | A reminder to buy after the order looks foolish; the audience filter does it, since it is checked at each activity, so an example will do. |
| The same record in again after a time | no | Default once is the safe one; birthday campaigns each year are the exception, a duplicate of the campaign serves for now. |
| A/B test of a mail in a campaign | no | Too few recipients per activity to conclude anything. |

## Choices the lead has to make

1. **Unsubscribing from a list (O03, O04).** A mailing with target Mailing Contact is not "on a
   mailing list" for Odoo: read in `mass_mailing`, its opt-out list is only looked at when the target is
   Mailing List, and its unsubscribe link puts the address on the blacklist, for every mailing. Decision 1
   therefore does not give goal 2 by itself. Proposal: a mail step leaves out who opted out of the
   lists named in the campaign, and its unsubscribe link takes the person off those lists; for other
   targets the blacklist, as Odoo does.
2. **A record date that is empty or long past (B06).** OCA counts an empty date as now and runs a past
   one at once: a birthday mail to everybody without a birthday. Proposal: reject the activity.
3. **A record date that moves (B07).** Proposal: work the date out again when the activity is due and
   when the audience is updated; earlier dates are then found at that run.
4. **"Not clicked" and "not replied" when the mail was never opened (M12).** OCA starts that clock at the
   opening, so it never runs for who did not open. The documentation reads as "did not click".
   Proposal: count from sending. A change in OCA's behaviour, so ours, or offered to the OCA.
5. **Archived records (A09).** OCA's check before an activity looks at the filter only, so an archived contact
   goes on. Proposal: stop, unless the filter asks for archived ones.
6. **How often new records get in (A02).** OCA looks every 6 hours. Proposal: every hour or less.
7. **A long stop (S06).** Proposal: show at Start how many are overdue; expiry does the rest.
8. **An out-of-office as a reply (M10).** Odoo counts it as replied. Proposal was: leave it, as Odoo. Later decided otherwise: DESIGN.md 27.
9. **Sending at night (Z02).** Proposal was: not in the first version. In since: DESIGN.md 26.
10. **The same people in again.** Proposal: duplicate the campaign, no setting.
11. **Changing a delay (C05).** Proposal: who is waiting keeps the date it had.
12. **Deleting a campaign that ran (S08).** Proposal: refuse, archive instead; its unsubscribe links have to
    go on working.
13. **Server actions in a test (T04).** Decision 8 says a test sends nothing but the test mail, but a server
    action can send. Proposal: ask before it runs on the real record.
