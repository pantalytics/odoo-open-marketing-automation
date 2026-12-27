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
| `automation_oca` | OCA's module (OCA/automation 18.0), ported to 19.0. The OCA has not released 19.0 yet. Only what the port needs changes here, so it can go to the OCA as it is and be dropped from here when theirs is out. Their open pull request 58 has the same fields and models, compared on 2026-12-26: switching needs no data step. Bugs found on the way: own commit each, for the OCA too | AGPL-3 |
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
5. **Stopping stops.** Done or archived: scheduled steps do not run. Archiving a running campaign
   stops it, and out of the archive it stays stopped until Start. Starting again goes on where it was. Changing a running campaign: a new step applies to who gets there after, and "Update
   participants" adds it for who is past that point, asked for by the user.
6. **Words** are Odoo's standard ones: Campaign, Activity, Participant, Trigger, Test, Start, Stop.
   No explaining sentences on the screen. Brand and icon as the other Open apps.
7. Rights: a user of Email Marketing builds and runs campaigns. A server action in a campaign needs
   the rights Odoo asks for server actions. No new way for a user to read or write records they
   may not. A filter gets plain values only (`uid`, company ids, dates), no records. Who changes what a running
   campaign does becomes its responsible; refused when they cannot read every participant,
   also when somebody is chosen as the responsible. A count of what is not saved yet has the rights of who is
   writing it, not of the responsible.
8. Nothing is sent by a test except the test mail to the tester's own address.

9. **Audience.** Target, Mailing Lists, Only New and Filter are conditions of their own and all count. The
   engine applies them; no field writes into another. Mailing Lists is for the target Mailing Contact only and
   chooses it: members of one of the lists, except who opted out of all of them.
   Only New: who joined one of the lists after the first Start, or without lists, whose record was made after it.
   That date is never copied.
   Nothing chosen is nobody, never everybody: a campaign on Mailing Contact needs a list, a list in its filter,
   or All Contacts. A saved filter that a campaign uses cannot be deleted. A running campaign keeps a list: its last one cannot be deleted. A change that lets more people in while it runs asks first,
   with how many.
   **Opt-out.** A mail step leaves out the blacklist and who opted out of the campaign's lists, those its filter
   names included. The unsubscribe link
   takes the person off those lists; a campaign without lists puts the address on the blacklist, as Odoo does.
   Unsubscribing also ends the mails still planned for that address in this campaign; its other activities go on.
10. **Dates.** An empty record date, or one more than a day past when the participant gets in, rejects the
    activity. The date is worked out again when the activity is due. A date without a time is that day
    in the company's time zone.
11. **"Not clicked", "not replied" and "not opened" count from sending**, and do not run after a bounce or
    when the mail never went out.
12. **An archived or deleted record** ends its participant, unless the campaign has Include Archived or its filter asks for archived ones. Of merged
    contacts the one that stays goes on where the other was; when both are in, its own participant goes on.
    What the other one confirmed counts for it, without what the other had by that already; what was planned for the other goes on, also when
    the mail before it never went out to the one that stays.
13. **New records get in within the hour.** Default once per record; no "again after a time": duplicate the campaign.
14. **Before Start and Update Participants** the dialog says who gets in and how many get which activity at once,
    overdue ones after a stop included. A changed delay counts for who gets there after. Another trigger, or another activity before it, counts for who waits as well.
    Whom that leaves out is left out when it is due, so a trigger can be put back.
15. **A campaign that ran cannot be deleted**, only archived: its unsubscribe links go on working.
16. **A test** goes activity by activity on one record; one that works on the record asks before it runs.
    Links in a campaign's mails and texts go to the website of its company, when that has one with a domain.
17. Delays in hours, days, weeks and months; an expiry on every activity; a responsible user per campaign, whose
    language, time zone and rights the job uses; a stop does not move an expiry; the number of matching records at the audience and at each activity.
18. **Add Tag and Add to Mailing List** are activities with a field, for a target that has tags or an email address.
    They need no server action. Who opted out of a list is never put back on it.
19. **Double Opt-in** has a link and a trigger of its own: `/campaign/confirm`, signed for one activity of one
    participant, and a button to press. Opened again it says that it is confirmed. Who has the link can confirm, also when the mail was forwarded. A click does not confirm: the links Odoo tracks can be guessed, and mail
    filters open links.
20. **An error stays with its cause.** An activity whose filter does not work, or has a value that is not filled in, waits; the others go on. That
    is any filter that counts for it: its own, those of the activities before it, the campaign's and its lists. So does one on a
    date that the responsible may not read at all. Each job and each activity clears its own error only. After the repair
    everything overdue goes at once, as after a server that was off.
21. **Companies.** With several, a campaign is for the one its maker works in; its pages show that one's logo.
22. **Uninstalling** ends what is planned: OCA's job would run it. When the app of a campaign's target goes, the campaign
    stops and stays, with its figures; its participants count as deleted. It keeps the name of the model only, so that the app can be installed again.
    Without this app (uninstalled before it or in one go) such a campaign goes with its model, as Odoo's own mailings do.
23. From docs/GAPS.md every "yes" is in, every "no" is out, but for favorite filters, archived records, sending hours
    (24 to 26) and the graph per activity (29). Proposals 1 to 13 there are decided as proposed, but for 8 and 9 (27 and 26).
24. **A favorite filter is copied** into the Filter, never linked: a favorite that changes later changes no campaign.
    The campaign shows the favorite that says the same as its filter, if there is one. Favorites are Odoo's own
    (`mailing.filter`), shared with Email Marketing. Of the OCA's saved filters, which are linked, campaigns keep what they have.
25. **Include Archived** is a condition on Active in the domain of the campaign and its activities, so that everything that
    decides who is in follows. Of two records with the same unique value the one that is not archived gets in.
    Matching Records is one number: who fits the Applied Filter now, by the rules of the engine, and is in the campaign or can get in
    (Only New, Known Contacts, opt-outs, the unique field, once), also for an activity without the filters before it. Who is in counts however they got in, as the engine goes on with them. The list behind a
    number has what the one who clicks may read, so it can be shorter.
26. **Sending hours** hold what goes to the recipient, by the clock of decision 10. An activity keeps the date it is due
    on and the job leaves it alone until the hours begin, so other hours count from the next run. An expiry counts from
    the first moment it could go out: due at 22:00 with 2 hours, sent from 8:00, is lost at 10:00. One that would end outside
    the hours goes on when they begin again, with what was left at closing time, for that day at most: due at 17:58 is lost at 9:58. What a person asks for, a test, Run or Retry, does not wait.
27. **An automatic answer** (RFC 3834 `Auto-Submitted`, `X-Autoreply`, `X-Autorespond`, `Precedence: auto_reply`) to a
    campaign's mail is neither opened nor replied. `X-Auto-Response-Suppress` alone is no proof: Outlook puts it on people's mails.
28. **Starter campaigns** are offered by the app of their target and the user's rights; Sales and CRM are no
    dependency. What only the marketer knows is a placeholder: a mail that has one (`[DISCOUNT CODE]`, the link to the
    catalog) does not start and does not go out, nor does a campaign start with a value in its filter that is not
    filled in, whether that leaves nobody or everybody. A customer whose contact is archived gets nothing. Counting orders
    without Sales is an error, never zero. The file of a campaign names the lists of its activities; one that is not here has to be chosen. An action a starter needs is made once, for everybody (`pan_in_campaigns`): it has a fixed
    effect and runs with the rights of the campaign's responsible.
    **Remove from Mailing List** deletes the subscription of the address, never one that says opted out. Without a
    list chosen it is about the campaign's own. An order counts for its contact, the contact's company and the same
    email address; counting takes the right to see all orders. **Known Contacts**, for leads: a contact made for
    its lead or at converting it is not a known one, and a filter cannot compare two fields.
29. **The graph per activity** shows 90 days up to the last one something happened on, so an ended campaign keeps
    its graph. When there is more before it, it says since when. Success is the figure Sent or Done, rejected is Failed
    plus Left Out, on the day it was processed. All graphs of a campaign come in one request, after the flow is on the screen.
30. **The columns of the campaigns** are a field that is not stored (`pan_stage`), read from the state: both ways of running
    are Running, and what writes the state in SQL (a copy for testing) cannot leave them behind.
31. **The number at a filter in the flow** is of who clicks, not of the campaign's responsible: it opens a list.
32. **The figures of a campaign** are of all its participants, also for who may not read their records: 0 would not be true.
    The list behind a figure has only what the user may read, so it can be shorter. A number that depends on a filter
    somebody can write stays with their own rights (31). A date is read with the rights of the campaign's responsible, also for
    planning: otherwise the number planned or left out would tell it. So the responsible has to read all participants whose
    record is there, also those who are through, and Update Participants is for records they may read.
33. **Confirming** is opening and clicking as well, as Odoo counts a click on a link. Not confirmed is a trigger only after
    a mail with the confirm link; without that link such a campaign does not start, because everybody would get what follows.
    A participant confirms once, whichever mail has the button: that ends every Not confirmed of the participant, and starts only
    what follows that mail. When nothing follows that one on a confirmation, what follows the earliest mail that has such
    activities starts. What started once stays the answer, whatever is added later: one welcome.
34. **A value that is not filled in** is refused wherever a running campaign gets its filter from, an OCA saved filter
    included. If it is there anyway nobody gets in. "Not equal to" nothing is a value: Odoo reads it as "is set".
35. **What a running campaign refuses.** Another target once it has had participants, running or not: they are ids of that
    target. A filter of another target, always. A filter of its audience that does not work. An activity never goes to another
    campaign. An email template, server action, tag or date field that an activity of a running campaign needs is not deleted.

## Coming from Enterprise

What Migrate finds here since 19.0.1.6.0. The columns of Enterprise's own tables are not in this table yet: this
repository does not have them. Nothing of it was tried with a backup.

| Field | Since 1.6.0, when nothing is loaded |
|---|---|
| `automation_configuration.pan_include_archived` | Empty: archived records stay out |
| `automation_configuration.pan_send_hours`, `pan_send_from`, `pan_send_to`, `pan_send_working_days` | Off, 8.0, 18.0, off |
| `automation_configuration.pan_known_contact` | Empty. For leads only |
| `automation_configuration_step.step_type` | Has `list_remove` as well: Remove from Mailing List |
| `automation_configuration_step.pan_missing_list` | Empty. The name of a list that could not be found; Start then asks for one |
| `automation_record_step.pan_by_hand` | Empty |
| `mailing_filter` | Community's own table: a favorite filter is loaded as it is. The campaign keeps a copy in `editable_domain`, no link |

A campaign with a value in a filter that is not filled in, its own or that of an activity, does not start.

## Rules

Our fields on others' models carry `pan_`. Odoo Enterprise's code is never opened, copied or quoted:
work from this page, the public user documentation and Community's code. Public repository: no
customer names. English, no em-dashes. A Python file stays under 500 lines (OCA's own excepted).
