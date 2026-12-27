# Scenarios

What a small company's marketer does with this app, what the recipient does, and what goes
wrong. One line is one expectation somebody can check. `must`: a user leaves over it.
The last column says how each was run:

- `todo`: not run yet
- `unit`: an Odoo test
- `http`: an Odoo test that opens the pages
- `browser`: a browser script, with the number of the check
- `hand`: run once on a lab database, not kept as a script
- `✗`: does not do what is expected, with the reason

Where an expectation comes from: docs/DESIGN.md, the public Odoo 19 user documentation, what
the help pages of other mail tools describe, and what the code of `mass_mailing` and `mass_mailing_sms` in Odoo 19 Community does. Lines
marked `*` are a choice DESIGN.md does not make; they are listed in docs/GAPS.md.

## Building

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| B01 | Marketer | Builds mail, reminder when not opened, activity when clicked, without developer mode | Saved; every field needed is on the screen | must | browser E12, E14, E15 |
| B02 | Marketer | Starts from a starter campaign | A new campaign with texts to edit; nobody gets anything until Start | | browser E10 |
| B03 | Marketer | Adds an activity after a mail | Offered: opened, not opened, clicked, not clicked, replied, not replied, bounced, after this activity | must | unit |
| B04 | Marketer | Sets a delay of 0, or in hours, days, weeks or months * | Runs at that time, counted from the trigger; 0 at the next run | must | unit |
| B05 | Marketer | Sets a trigger on a date of the record, minus 7 days | Goes out 7 days before that date | must | unit |
| B06 | Marketer | Record's date is empty, or passed long ago | That activity does not run; no mail at once * | must | unit |
| B07 | Salesperson | Moves the record's date after the activity was planned | Goes out on the new date * | | unit |
| B08 | Marketer | Filters one activity on Country is Netherlands | Only who fits when it runs gets it; the others are rejected there, with their children | must | unit |
| B09 | Marketer | Sets an expiry on "clicked" of 2 days, recipient clicks on day 3 | Activity is expired, does not run | | unit |
| B10 | Marketer | Duplicates a campaign, edits a mail of the copy | The copy is not running and has all activities with mails of its own, no participants, no figures; the original's mail stays as it was | must | unit |
| B11 | Marketer | Deletes an activity with children half way | Asked first; the children go with it | must | browser E17 |
| B12 | Marketer | Starts with an activity without a mail, or a mail without a subject | Refused, and says which activity | | unit |
| B13 | Marketer | Adds activities in a row with Save & New | Each is saved, then an empty one at the same place | | browser E44 |
| B14 | Marketer | Opens the starter campaigns, on a phone too | In groups: Misc, Marketing, CRM, eCommerce; only those that work with the apps and rights of this user | | unit, by hand at 1440 and 390 wide |
| B15 | Marketer | Starts a starter campaign with the discount code, the catalog's link or the product not filled in | Refused, and says what is missing; put back while it runs, that mail does not go out | must | unit |
| B16 | Marketer | Leaves a value in the filter empty | Start is refused with the name of the field, also in the filter of an activity; a running campaign refuses such a filter; never everybody | must | unit |
| B17 | Marketer | Saves the filter as a favorite: twice, under a name they have, with a value left empty | Saved once; the other two are refused | | unit, browser E40 |
| B18 | Marketer | Writes a filter, also on a phone | The operator is read in full; Include Archived is there once, and a filter with that condition keeps it | | browser E47 |
| B19 | Marketer | Chooses a target, or Server Action without the right to make one | No target they may not read; the field says who makes one | | unit, hand |
| B20 | Marketer | Filters on Phone is not equal to, and leaves the value empty | That is "is set", as in Odoo: allowed at Start and in a running campaign | | unit |

## Testing

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| T01 | Marketer | Tests the campaign on one contact | Goes through the activities, the contact gets nothing | must | unit |
| T02 | Marketer | Reads the test mail | Sent to the tester's own address, with that contact's personal fields filled in | must | unit |
| T03 | Marketer | Tests a campaign with delays of days | Can run each activity now, without waiting | must | unit |
| T04 | Marketer | Tests a server action, activity, tag or list step | Told beforehand that it runs on the real record * | | browser E21 |
| T05 | Marketer | Looks at the figures after a test | The test is in none of them | | unit |
| T06 | Marketer | Has nobody to test on | Makes a new contact in the test dialog; not offered without the right to create one | | unit, browser E45 |

## Starting, stopping, restarting

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| S01 | Marketer | Looks before Start | Who gets in, from which list, and how many get which activity at once | must | unit, browser E22 |
| S02 | Marketer | Starts, double click | Running once; each record one participant | must | unit |
| S03 | Marketer | Stops or archives with mails due in an hour | None of them goes out | must | unit |
| S04 | Marketer | Stops while a batch of 5000 is going out | The rest does not go out; what went is counted as sent | must | unit |
| S05 | Marketer | Starts again a week later | Everybody goes on where they were; nobody gets a mail they had | must | unit |
| S06 | Marketer | Starts again after a long stop | Before it sends, sees how many overdue mails will go out at once * | | browser E25 |
| S07 | Recipient | Clicks a link while the campaign is stopped | The link works, the click counts, the next activity waits until it runs again | | unit |
| S08 | Marketer | Deletes a campaign that ran | Refused in words; it can be archived * | | unit |
| S09 | Marketer | Presses Update Participants | Sees how many get what at once, then confirms |  | unit, browser E25 |
| S10 | Marketer | Stops a running campaign on a phone | Stop is on the screen, not behind a menu | | unit, browser E26 |
| S11 | Marketer | Archives a running campaign and gets it back later | It is stopped; what is overdue waits for Start |  | unit |

## Changing a running campaign

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| C01 | Marketer | Changes text or subject of a mail | Who has not had it gets the new text; nobody gets it again | must | unit |
| C02 | Marketer | Adds an activity after one that already ran | Only who gets there from now on gets it | must | unit |
| C03 | Marketer | Then chooses Update participants, twice | Who was past that point gets it, once | must | unit |
| C04 | Marketer | Adds "not opened" and updates participants | Counted from when that mail was sent, not from the update; who opened it does not get it | | unit |
| C05 | Marketer | Changes a delay from 3 to 5 days | Who gets there after waits 5 days; who was waiting keeps the date it had * | | unit |
| C06 | Marketer | Deletes an activity with participants waiting in it | They do not get it, the campaign goes on, history of who had it stays | must | unit |
| C07 | Marketer | Widens the audience filter | New ones get in, the ones inside are untouched | | unit |
| C08 | Marketer | Narrows the filter | Who no longer fits gets no next activity | | unit |
| C09 | Marketer | Updates participants with an activity that is not filled in | Refused as at Start, with the same words | | unit |
| C10 | Marketer | Deletes a list or a tag that a running campaign adds, or the tag above it | Refused with the name of the campaign, until it is stopped; an archived list still takes people | must | unit |
| C11 | Marketer | Empties a value in a saved filter that a running campaign uses | Refused with the name of the field; when it is empty anyway nobody gets in and the campaign says why | must | unit |
| C12 | Marketer | Gives a campaign that had participants another target, or a saved filter of another one, also over RPC | Refused, also when it is stopped; tests do not count | must | unit |
| C13 | Marketer | Writes a filter that does not work in a running campaign, or in the saved filter it uses | Refused with what is wrong; the planned mails go on | must | unit |
| C14 | Marketer | Moves an activity to another campaign | Refused: its participants would go with it | must | unit |
| C15 | Marketer | Makes a mail of an activity that people wait for | Who opted out does not get it | must | unit |
| C16 | Marketer | Gives an activity that people wait for another trigger, or puts it after another one | They get the plan that belongs to that, once: who did not open gets nothing after Opened. Put back before it is due, nobody is missing | must | unit |
| C17 | Administrator | Deletes an email template, server action or date field that a running campaign needs | Refused with the name of the campaign, until it is stopped | must | unit |

## Who gets in

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| A01 | Marketer | Contact added after the start that fits | Gets in by itself, with nobody pressing a button | must | unit |
| A02 | Marketer | How soon after signing up | Within the hour, not at the next quarter of a day: a welcome mail has to be prompt * | must | unit |
| A03 | Marketer | Two contacts with one address, unique by email | One participant, one mail | must | unit |
| A04 | Marketer | `Jan@x.nl` and `jan@x.nl `, unique by email | One participant | | unit |
| A05 | Marketer | Two contacts with one address, no unique field | One mail to that address all the same | must | unit |
| A06 | Marketer | Unique by email, ten contacts without one | They do not count as one person with an address; none gets a mail, none is an error | | unit |
| A07 | Marketer | Chooses a mailing list | Members of that list get in, also those added later; the filter narrows it | must | unit |
| A08 | Marketer | Member taken off the list half way | Gets no next mail of the campaign | must | unit |
| A09 | Salesperson | Archives the contact half way | Gets no next mail * | must | unit |
| A10 | Salesperson | Deletes the record half way | Its participant ends, the others go on, screens and reports open | must | unit |
| A11 | Salesperson | Corrects the email half way | The next mail goes to the new address | | unit |
| A12 | Marketer | Contact without an email | Mail activity cancelled with the reason; server actions and activities still run | | unit |
| A13 | Marketer | Contact left the filter and fits again | Does not start again | | unit |
| A14 | Marketer | Filter on a field that is gone after removing a module | That campaign shows an error; the others run | | unit |
| A15 | Marketer | Only New on a list | Who joins the list after the first Start gets in, also a contact that was there for long; a stop or a copy does not move that date | must | unit |
| A16 | Marketer | No list, no All Contacts, target Mailing Contact | Nobody; Start asks for a list | must | unit |
| A17 | Marketer | Empties the lists of a running campaign, or somebody deletes the list | Both are refused until it is stopped; never everybody | must | unit |
| A18 | Marketer | Adds a list to a running campaign | Asked first, with how many more get in | must | unit, browser E30 |
| A19 | Marketer | Adds a tag or a list as an activity | The tag is there, the contact is on the list; who opted out of it stays out; without the right to change the record Start refuses | must | unit |
| A20 | Marketer | Deletes a saved filter that a campaign uses | Refused; never everybody | must | unit |
| A21 | Salesperson | Merges two contacts, one or both in the campaign | The one that stays goes on once, and does not get the first mail again |  | unit |
| A22 | Marketer | Chooses a favorite filter, and somebody changes that favorite later | The filter is copied; the campaign mails who it mailed | must | unit, browser E40 |
| A23 | Marketer | Chooses a wider favorite on a running campaign | Asked first, with how many more get in | must | unit, browser E41 |
| A24 | Marketer | Ticks Include Archived | Archived records count, get in, stay in and get their mails and texts; on a running campaign asked first | must | unit, browser E42 |
| A25 | Marketer | Takes Include Archived off again while it runs | Archived ones get no next activity | must | unit |
| A26 | Marketer | Include Archived, unique by email, one of two is archived | The one that is not archived gets in, once | | unit |
| A27 | Marketer | Clicks on Records to Add or Matching Records | The list of those records, without those this user may not read | | unit, browser E42, E43 |
| A28 | Marketer | Looks at an activity's Applied Filter | Its own filter, those of the activities before it, the campaign's and its lists; not there when nothing comes on top | | unit, browser E43 |
| A29 | Marketer | Welcome: the address bounces | It leaves the campaign's list and gets no reminder; its other lists stay | must | unit |
| A30 | Marketer | Removes contacts from a list as an activity | By address; who opted out stays known as opted out; from the campaign's own list: they leave the campaign; without the right Start refuses | must | unit |
| A31 | Marketer | Commercial Prospection | Only the chosen tags; who clicks or replies gets a call or to-do for their salesperson, who did not open a second mail | | unit |
| A32 | Salesperson | A known contact has a new lead | A call for the lead's salesperson within the hour; none for a contact made in the hour before the lead or after it | | unit, with CRM |
| A33 | Marketer | Prioritize Hot Leads | High priority when the mail is opened; a won lead and a higher priority stay as they are; only leads the responsible may change | must | unit, with CRM |
| A34 | Marketer | Anniversary Discount | One mail a year after the contact was made, not each year, not to colleagues | | unit |
| A35 | Marketer | Purchase Follow-up | A week after the order was confirmed, once for two orders; nobody for a quotation, another product, a cancelled order or an archived customer | must | unit, with Sales |
| A36 | Marketer | Create Repeat Customers | Four weeks after a first and only order; nothing for who ordered again, also as a guest with the same address or by a colleague; refused for who may not see all orders | must | unit, with Sales |
| A37 | Marketer | Exports a campaign that removes contacts from a list, imports it where that list is not | Start is refused and names the list; never the campaign's own list instead | must | unit |
| A38 | Administrator | Uninstalls Sales while a campaign filters on Confirmed Orders | The campaign shows an error and sends nothing | must | unit for the filter |
| A39 | Marketer | Compares Matching Records with Records to Add | Who opted out of the campaign's lists before getting in is in neither | | unit |
| A40 | Marketer | Compares them with Only New or Known Contacts on, before and after Start | Matching Records has who can get in and who is in already, not who was there too long, nor who was taken out | | unit, with CRM for Known Contacts |
| A41 | Marketer | Compares them with a Unique Field, or at an activity without the filters before it | Matching Records has one of two with the same value, and only who is in or can get in | | unit |
| A42 | Salesperson | Merges a contact that confirmed into one that did not, both in the campaign | The one that stays counts as confirmed and gets nothing for who did not; no second welcome, and the first one when it had not gone yet | must | unit |

## Opt-out and blacklist

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| O01 | Recipient | Unsubscribes from the first mail | Gets no other mail of this campaign, also one that is already planned | must | unit |
| O02 | Recipient | Uses the unsubscribe button of Gmail or Outlook | The same, with one click | must | unit |
| O03 | Recipient | Unsubscribed from the list before the campaign started | Does not get in * | must | unit |
| O04 | Recipient | Unsubscribes in a campaign on one list, member of two | Off that list, still on the other * | | unit |
| O05 | Recipient | On the blacklist, or added to it half way | No mail; participant shows Blacklisted Address | must | unit |
| O06 | Recipient | Unsubscribes | Does not count as "clicked" and starts nothing | must | unit |
| O07 | Recipient | Is blacklisted; a "not opened" reminder is waiting | Mail that never went is not "not opened": nothing runs | | unit |
| O08 | Recipient | Opens an unsubscribe link a year old, campaign archived | Still works | | unit |
| O09 | Recipient | Gets the Double Opt-in mail; a mail filter opens its link | Nothing is confirmed until the button on the page is pressed | must | unit, browser E31 |
| O10 | Recipient | Opted out of a list that only the filter names | Gets no mail | must | unit |
| O11 | Recipient | Opens the confirm link again after confirming | The page says it is confirmed, without the button | | unit |
| O12 | Recipient | Confirms after the campaign was stopped | It counts; the next activity waits until it runs again | | unit |
| O13 | Recipient | Opens the confirm link on another company's website, with a Dutch browser, or after the contact was deleted | The page opens, in the language of the browser when the website has it | | hand |
| O14 | Recipient | Presses Confirm before the scripts of the page are there | It is confirmed | | hand, unit |
| O15 | Recipient | Opens an old mail to a lead in the browser, unsubscribes and says why, after CRM was uninstalled | Page not found; the opt-out counts, the reason is on the address in the blacklist | | unit |
| O16 | Recipient | Confirms with pictures off | Counts as opened and clicked: no reminder for not opened, not clicked or not confirmed | must | unit |
| O17 | Recipient | Does not confirm; a mail filter opens the link | Gets what comes after Not confirmed | must | unit |
| O18 | Recipient | Has two mails with the button, the reminder too, and confirms by the first, by the second or by both | One welcome, that of the mail the button was pressed in first; no other reminder, nothing for who did not confirm; also after Retry and Update Participants | must | unit |
| O19 | Recipient | Presses the button in two mails at the same moment | One of them counts | must | unit |
| O20 | Recipient | Confirms in the reminder, while only the first mail has a Confirmed activity | Gets what follows the first mail, once, also when more is added later or that one was sent again | must | unit |

## Mails

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| M01 | Marketer | Makes the mail of an activity | Odoo's own mail editor, with its templates, blocks and mobile preview | must | browser E13 |
| M02 | Marketer | Personal field in subject and text, "Dear Anna" | Filled per recipient; empty gives the fallback, never code | must | unit |
| M03 | Marketer | Personal field that does not exist | Told when saving or testing, not found out by 1000 recipients | | unit |
| M04 | Marketer | Two companies, campaign of company B | Only records of B or of no company; sender, logo and links of B | must | unit, with the Website app by hand |
| M05 | Marketer | Sets From and Reply-To, later leaves the company | On every mail as set, also when the job sends it: never OdooBot or the server's user | must | unit |
| M06 | Recipient | Clicks a link | Right page, on the company's own address; click is on that activity and person | must | unit |
| M07 | Recipient | Clicks the same link three times | The next activity runs once | | unit |
| M08 | Recipient | Clicks with images blocked | Counts as opened too; no "not opened" reminder | | unit |
| M09 | Recipient | Replies | Lands where Reply-To says, counts as replied; "not replied" does not run | must | unit |
| M10 | Recipient | Replies with an out-of-office | Does not count as opened or replied, "not replied" runs; it lands where Reply-To says. Email Marketing's own mailings count it, as Odoo does * | | unit |
| M11 | Mail server | Mail bounces | Bounced; "bounced" runs, "not opened", "not clicked" and "not replied" do not | must | unit |
| M12 | Recipient | Never opens; next is "not clicked after 3 days" or "not replied after 3 days" | It runs: not opened is not clicked * | | unit |
| M13 | Marketer | Opens Email Marketing | The campaign's mails are not between the mailings, and cannot be sent to everybody from there | must | unit |
| M14 | Marketer | Sends an SMS step: no number, opt-out, no credit | Cancelled or failed with the reason; the rest goes on | | unit |
| M15 | Marketer | Campaign of 6 mails runs a day | Does not get Odoo's "24 hours statistics" mail for each of them | | unit |

## Rights

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| R01 | Email Marketing user | Builds, tests, starts, stops, reads results | Can, without being Administrator | must | unit |
| R02 | Employee without Email Marketing | Opens the app or its records over the API | Refused | | unit |
| R03 | Email Marketing user | Makes or picks a server action with code | Only with the rights Odoo asks for that | | unit |
| R04 | Email Marketing user without CRM | Opens a campaign on leads | Sees no lead they may not see, also not by name of a participant | must | unit |
| R05 | User of company A | Opens the list with campaigns of company B | Not there | | unit |
| R07 | Email Marketing user | Changes a running campaign whose participants they cannot all read | Refused, with who can | | unit |
| R08 | Email Marketing user | Uses a filter | Plain values only: user id, company ids, dates | must | unit |
| R09 | Email Marketing user | Tries filters on somebody else's campaign, or names an administrator as responsible in the form | The number counts only what they may read themselves | must | unit |
| R10 | Administrator | Makes somebody responsible who cannot read all participants | Refused, with how many; who is through counts as well, a deleted record does not |  | unit |
| R11 | Marketer | Starts a campaign whose responsible may not read the records | Refused, with the name of the responsible | | unit |
| R12 | Marketer | Adds an activity on a date to a campaign with records they may not read, or may not read any more | Refused for who becomes responsible; else planned only for who they may read: no figure tells the date of another | must | unit |
| R13 | Marketer | Uses a date field that is closed to the responsible | Start and Update Participants say so; a campaign that runs waits and shows it, and goes on after the repair | must | unit |
| R06 | Stranger | Guesses a tracking or unsubscribe address | Changes nothing, page without details | | ✗ unsubscribing and confirming are safe; a click address can be guessed by who has one, as in Odoo itself |

## The job, errors and large numbers

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| J01 | Job | Server stops half way in a batch | Next run goes on; nobody gets a mail twice | must | unit |
| J02 | Marketer | Looks at who was in flight when it stopped | Shown as an error; Retry by hand runs it once and the children go on from there | | unit |
| J03 | Job | Two runs at the same time, or a user runs by hand meanwhile | One of them does each activity | must | unit |
| J04 | Job | One record fails: broken field, no rights, deleted | That one is an error with the reason, the others go on | must | unit |
| J05 | Job | Server action raises an error after it changed something | Nothing of it is kept, error on that participant, others go on | | unit |
| J06 | Mail server | Is down | Mail failed with the reason, not counted as sent; Retry sends it once | must | unit |
| J07 | Job | 10,000 participants due at once | Done in batches over several runs, other jobs get their turn; two jobs at once and one of them killed: nobody twice | must | unit, by hand with a local mail server |
| J08 | Job | One campaign has 10,000 due, another has 1 | The one does not wait until the 10,000 are done | | unit |
| J09 | Marketer | Opens a campaign with 10,000 participants and 6 activities | Within a few seconds | | browser E27 |
| J10 | Job | Job was off for three days | Overdue activities run once; an expired one does not | | unit |
| J11 | Marketer | Retries a selection of failed activities | The job sends them in batches; what may have gone out stays for a decision one by one | must | unit |
| J12 | Job | The filter of one activity does not work any more | That activity waits and the campaign says why, also when a value in it is empty; the others go on | | unit |
| J13 | Administrator | Uninstalls the app with mails planned | None of them goes out | must | unit, tools/ci_test.sh |
| J14 | Job | A value goes out of a filter above an activity, or the campaign's list is gone | Everybody waits and the campaign says why; after the repair they get it once | must | unit |

## Time

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| Z01 | Marketer in Amsterdam | "On the birthday", a date without a time | That day in the company's time zone, not the evening before | | unit |
| Z02 | Marketer | Contact signs up at 3 at night | With Sending Hours on: the mail or text goes out when they begin, once; tags, activities and server actions run at once * | | unit, browser by hand |
| Z03 | Marketer | Sending hours end while a large batch goes out | The batch that is going is finished, the rest goes at the next opening; other campaigns do not wait | | unit |
| Z04 | Marketer | Mail due at 22:00 expires after 2 hours; sending starts at 8:00 | It goes at 8:00 and expires at 10:00; due at 17:58 with hours until 18:00 it expires at 9:58 the next day * | | unit |
| Z05 | Marketer | Presses Start or Update Participants outside the sending hours | The dialog says what runs at once, what waits and when sending starts; the participant shows that time | | unit, browser by hand |
| Z06 | Marketer | Tests or retries at night, or changes the hours of a running campaign | A test and a retry go at once; other hours count from the next run | | unit |
| Z07 | Job | 10,000 mails wait for the sending hours | The job looks at them in well under a second, and is not called again before something is due | | hand: 38 ms for a whole run; unit |

## Results

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| V01 | Marketer | Reads an activity and clicks on "Opened" | Sent, opened, clicked, replied, bounced; the list behind each has as many people as the figure, for who may read them all | must | unit |
| V02 | Salesperson | Asks what one contact had | The participant: each activity, when, and why one was not done | | unit |
| V03 | Marketer | Asks why somebody did not get the mail | A reason in words: filter, opt-out, no address, expired, error | must | unit |
| V04 | Marketer | Mail is cleaned up by Odoo after months | Figures stay | | unit |
| V05 | Marketer | Asks why somebody ended without a mail | Ended Because gives the reason of the first mail |  | unit |
| V06 | Marketer | Looks at an activity that ran | A line per day for success and one for rejected; they add up to the figures below, in the user's time zone, without tests | | unit, browser E32 |
| V07 | Marketer | Looks at a campaign of more than 90 days | The last 90 days, with "Since" and the first of them | | unit |
| V08 | Marketer | Clicks on Filter at an activity | The conditions in words and how many records fit; the number opens them | | unit, browser E32 |
| V09 | Marketer who may not read all records | Does the same in somebody else's campaign | The number and the list have only what they may read | must | unit |
| V10 | Marketer | Opens Campaigns | Columns New, Running, Stopped, also when empty; nothing to drag; without campaigns the starters | | unit, browser E33 |
| V11 | Marketer | Opens Participants, Activities or Link Clicks under Reporting | A pie by status, bars by activity and status, bars by link and campaign; list and pivot one click away | | unit, browser E34 |
| V12 | Marketer | Looks at Link Clicks | Every click counts, also from an email template; tests and campaigns of another company do not | must | unit |
| V13 | Marketer | Clicks on Templates in a campaign | Its mails and texts only, each with its editor; none can be made, copied, archived or sent from that list | must | unit, browser E34 |
| V14 | Marketer without CRM | Opens somebody else's campaign on leads | The figures and the graph are of all participants; the lists behind them have only who they may read | must | unit, hand |

## Copy, install, removal, coming from Enterprise

| Id | Who | What | Expected | Must | How |
|---|---|---|---|---|---|
| I01 | Administrator | Makes a neutralized copy for testing | The copy sends no mail or text, also when its jobs are put on or a user presses Run | must | unit |
| I02 | Administrator | Uninstalls with a running campaign | Email Marketing does not send the campaign's mails to everybody afterwards; no planned mail or text goes out by another job | must | unit, `tools/uninstall_test.py` |
| I03 | Administrator | Uninstalls | Mailings with their figures, contacts, opt-outs and activities stay; unsubscribe links work. The mailings are under Archived; a link puts the address on the blacklist | | hand |
| I04 | Administrator | Uninstalls SMS Marketing only | Campaigns stay, a text message step does not stop the job | | unit |
| I05 | Administrator | Upgrades while campaigns run | Nobody gets a mail twice, no planned one lost | | hand: 3 campaigns of 700, updated while the jobs ran, then killed. One mail that was going out shows as an error to look at |
| I06 | Marketer | Opens a campaign that came from Enterprise | Name, audience, unique field, activities, order, delays and mails as they were | must | todo: needs a backup that Migrate took over |
| I07 | Marketer | That campaign was running | Comes in stopped; starts when the marketer says so | must | todo: as I06 |
| I08 | Marketer | Reads its results, then starts it | Sent, opened, clicked as in Enterprise; participants go on where they were, nobody gets a mail they had | must | todo: as I06 |
| I09 | Marketer | It has something this app does not have, such as WhatsApp | Named in the campaign or the migration report, not dropped in silence | | todo: as I06 |
| I10 | Administrator | Uninstalls CRM while a campaign on leads runs | The campaign stops and says why, its form opens with its figures; CRM can be installed again | | unit, `tools/uninstall_target_test.py` |
| I11 | Administrator | Installs and updates it next to Sales, Website, CRM, SMS Marketing and Events, with demo data | No error or warning of this app in the log | | hand |
| I12 | Administrator | Uninstalls CRM and this app in one go, or this app first | Nothing goes out; campaigns on leads are gone, as Odoo does with mailings; others stay; both can be installed again | | `tools/uninstall_target_test.py`; app first: hand |
