# Parity with Enterprise

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.

Every feature the public Odoo 19 user documentation of Marketing Automation describes, against
this app. Source: the pages under
[Marketing Automation](https://www.odoo.com/documentation/19.0/applications/marketing/marketing_automation.html),
read on 2026-12-27. Not from Enterprise's code.

`there`: it does it. `partly`: what lacks is named. `missing`: being built. `not doing`: with the reason.

## Audience

| Feature | State | Here |
|---|---|---|
| Target: any kind of record with a chatter | there | Target |
| Unicity based on | there | Unique field, addresses compared without capitals and spaces |
| Filter with conditions | there | Filter |
| Number of matching records | there | Records to Add |
| Open the records behind that number | there | Only those the user may read |
| Save as Favorite Filter, and the menu Favorite Filters | there | Shared with Email Marketing; copied, so a later change of the favorite changes no campaign |
| Include archived | there | |
| Responsible | there | On the form, without developer mode |

## Activities

| Feature | State | Here |
|---|---|---|
| Email | there | Odoo's own mail editor |
| Server action, also a new one | there | With the rights Odoo asks for server actions |
| Text message | there | With SMS Marketing |
| WhatsApp message | not doing | Community has no WhatsApp to send with |
| Delay in hours, days, weeks, months | there | Also before or after a date of the record |
| Triggers for a mail: opened, replied, clicked, bounced, and the first three not | there | |
| Triggers for a text: clicked, not clicked, bounced | there | |
| After another activity | there | |
| Expiry | there | |
| Filter on an activity, with the number of records | there | |
| Applied Filter: the activity's and the campaign's together | there | Also those of the activities before it |
| Child activities under their parent | there | |
| Save & New | there | |

## Testing and running

| Feature | State | Here |
|---|---|---|
| Test on one record, activity by activity | there | The mail goes to who tests, not to the record |
| Create a new contact from the test window | there | With the right to create one |
| Stop a test half way | there | Cancel on an activity; a test runs nothing by itself |
| Start, Stop, start again with an Update | there | It says beforehand how many get what at once |
| Buttons: Templates, Clicks, Tests, Participants | partly | Templates is on the list of campaigns |

## Results

| Feature | State | Here |
|---|---|---|
| Campaigns staged by New, Running, Stopped | partly | The state is on the card, the cards are not in columns |
| Sent, opened, clicked, replied per activity, each opens its list | there | Also bounced, failed and left out |
| Line graph per activity: success and rejected | missing | |
| Filter tab on an activity, with its records | partly | It says that there is a filter, not which |
| Link Tracker: a bar chart of clicks per link | partly | A list, the chart is one click further |
| Traces: a bar chart per activity, by state | partly | A list, the chart is one click further |
| Participants: a pie chart by state | partly | A list and a pivot |

## Campaign templates

| Template | State | Here |
|---|---|---|
| Start from scratch | there | New |
| Tag Hot Contacts | there | Tag Who Clicks |
| Commercial prospection | there | |
| Welcome Flow: a welcome, and the address that bounced is removed | there | With a reminder as well |
| Double Opt-in | there | With a button to confirm, so that a mail filter that opens links confirms nothing |
| Scheduled Calls | there | With CRM |
| Prioritize Hot Leads | there | With CRM |
| Anniversary Discount | there | |
| Purchase Follow-up | there | With Sales |
| Create Repeat Customers | there | With Sales |

## Open lines of docs/SCENARIOS.md

| Line | State |
|---|---|
| M10 An out-of-office does not count as a reply | there |
| Z02 No mail at night | there: Sending Hours |
| R06 A click address can be guessed by who has one | not doing: as Email Marketing itself does, and a guess only adds a click |
