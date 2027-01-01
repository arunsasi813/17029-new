# The steps in a sidebar (version 2027.1.4)

**Reconciliation > In steps** shows the form and the result in the full width. The steps are in a slim bar at the right.

- The bar has the number of steps that run. A click on it, or **Change the steps**, opens the list beside the work: ticks, order, rules, and the buttons to save an order for oneself or for everyone. **Hide** or Esc closes it. It is closed whenever the screen is opened.
- **Steps that run, in this order** stands under the form as one line. After a check it says how many matches each step takes, so the list is not needed for a usual run.
- An order that was changed and not saved is marked there and on the bar. A change closes the figures that were checked before.
- In a narrow window the list opens over the screen.

Nothing changed in what the steps do.


# An entry speaks only to the subnominals chosen in it (version 2027.1.3)

**Corrected.** M103 took documents to another nominal. M164 had the same documents open and was told *Entry ... taken*, in its Exception Pool and in its To do, although it was not chosen in the entry.

- An entry is shown only to the subnominals that were chosen on its lines, and only for the documents they receive. They have it under **Entries > Allocation**, as before.
- This goes document by document: when one entry takes a document to M164 and another to a nominal, M164 is told about the first only.
- Tags that earlier versions showed to the wrong subnominals **disappear by themselves**. Nothing has to be taken back, and no line, amount or entry changes.
- The tick on a new entry is now called **Also tell subnominals this entry does not go to**, and it is **off**. Who ticks it shows the others *Entry ... taken (for information)*. They have nothing to allocate.
- Tags that somebody shares on purpose with **Share a tag** are as before.

A PC that still runs an earlier version on the same shared folder shows the old tags until it is updated.


# Reconciliation in steps, entries found by code and amount (version 2027.1.2)

## Reconciliation in steps

The reconciliation as it was is the tab **Standard**. Beside it, **In steps** matches the open lines of each document by one rule after another. What one step takes is gone for the next, so the order decides.

| # | Step | At first |
|---|---|---|
| 1 | Sale with Sale | on, within the tolerance |
| 2 | Refund with Refund | on, within the tolerance |
| 3 | Sale with Others | on, within the tolerance |
| 4 | Refund with Others | on, within the tolerance |
| 5 | Others with Others | on, within the tolerance |
| 6 | The whole document, also a Sale with a Refund | off, only at 0.00 |
| 7-11 | The first five again with a part of the lines; the others stay open | off, only at 0.00 |

- Tick what should run, move it with the arrows or by dragging, and choose *Within the tolerance* or *Only at 0.00* for each step.
- **Check what would be reconciled** shows what each step takes, the totals, every document and what stays open with the reason, also as Excel. Only then it is offset. There are no proposals: what was shown is done, and nothing when a line changed in between.
- **Save as my order** keeps it for you. **Set for everyone** makes it the order of all who have none of their own.
- A part of the lines: two lines first, then the fewest lines that net, the oldest first. Up to 26 open lines of a document every combination is tried. Above that the largest lines are tried against the largest of the other sign, and the check says for how many documents.
- A line without a type (its CCD file was never loaded) is matched only by *The whole document*.

**Features** has three new ticks: run it, change one's own order, and set the order for everyone. The last one belongs to administrators until they give it to everyone, a group or a person.

## Entries

- The **OF document number** comes from the OF file by itself: a *Spreadsheet* posting with the same reconciliation code and the same amount is the posting of the entry. This is looked for when an OF file is loaded, and when the subnominal is reconciled, for months that are in the pool already.
- Only files that were loaded after the entry was generated count. One posting belongs to one entry; with two entries of the same code and amount the earlier entry gets the first one.
- The amount can be one line or several lines of one OF document. Tickets match with and without the airline code.
- The **entry ID is no longer put into the descriptions** by itself. Who wants it writes `<ENTRY>` in the description under *Accounts & final remarks*; it stands there in a new workspace and can be taken out.
- A **transfer to another subnominal** is looked for on both sides, also when OF gave them different document numbers.
- The preview names documents that are **open in another subnominal with exactly the opposite amount** although the entry does not take them there.

## Exception Pool, Excel layouts

**Add a fixed text** puts a column with your own heading and the same text on every line into a layout, up to 20. Without a text it is an empty column to fill in by hand. It can stand anywhere between the other columns.

**Corrected from 2027.1.1:** the list of columns in the window of a layout had lost its formatting. It worked, but looked plain.


# User manual inside the app (version 2027.1.1)

- **The i beside the title of every screen** (or **F1**) opens the guide of that screen at the right. It stays open while you work and follows you from screen to screen. Esc closes it.
- **User Manual** in the menu under Setup, and the book at the top right, have the whole manual: what the app does, a first day, the words it uses, the month step by step, a table *How do I ... ?*, what can be undone, what to do when something does not work, and a guide for every screen. It has a search.
- **Download as PDF** saves all of it, 28 pages with contents, links and pictures, in the colours of the reports. Everybody can read and save it, viewers too.
- The text is one file, [USER_MANUAL.md](USER_MANUAL.md). The screen, the guides and the PDF are made from it, so a change there changes all three. A test stops the build when a screen has no guide, or when the manual names a button that is not in the app.

**Corrected from 2026.12.18:**

- The columns of the **entry file** (Accounts & final remarks) could not be saved: the screen answered with an error. Nothing that was saved before was changed.
- Only administrators could save a **layout** of the Exception Pool. Everybody can again keep their own.


# Manual invoice file, layouts, limits, activity log and a new Overview (version 2026.12.18)

## Receivables Pending

**Split.** Enter only the entered value (FC) of each part. The AED follows at the rate the line itself has, and the FC decides whether the breakup is complete. The largest part takes the rounding, so the AED always ties. An AED amount can still be typed; it then stays as typed. A part can go to a document that is **not in the pool yet**: on the screen, and in the Excel or pasted list, where the new number is written under *Part document* or as the document of the row.

**Manual invoice file** (new tab). Load the file and choose the sheet; `17029` and `17029-WP R` are offered first.

| Column | What it is used for |
|---|---|
| Invoice/Credit Note | Finds the pending receivables with this invoice number |
| Billed Amount, Billing Currency | The FC of each part |
| Document Number, Order code | The breakup |
| Sale/Refund | *Invoice* is a sale and *Credit Memo* a refund. A word that is not known yet is listed once, and you say whether it means Sale, Refund or Other |
| All others | Optional. The subnominal of the file is shown but nothing is decided by it |

- When the billed amounts tie to the pending line, the invoice can be taken. When they do not, choose the lines yourself, or accept a **partial** load; the rest stays pending.
- A **small difference** (up to the maximum of Manual Reco, in AED) can become a line of its own or be shared among all or the chosen lines.
- Lines that were taken are **remembered**. When the updated file is loaded they are not offered again.
- Comments, notes and final remarks can be given to the lines before they are loaded.
- Load them **directly to the Exception Pool**, or keep the invoice **in cleaning**: it stays in Receivables Pending, its lines can be changed and split, and it goes to the pool when you are done.

**Total and Excel.** The amount and the number of invoices stand below the list. The Excel file has the invoices that are fully pending and those with a part of their breakup on separate sheets.

## Overview

- **To do** is an entry of its own in the menu, with the number of things that wait.
- The first card shows the subtitle and the **last released month** with the months of the year; the name of the project is gone from it.
- **OF minus open pool** is a card, with the difference still to be posted as a line in it.
- Open Exceptions shows AED, the number of documents in brackets, and the lines below.
- **Open balance by month**: columns, line, bars or table, for all or chosen subnominals.
- The steps of the monthly close come after the cards of the registers.
- **Three styles**: Cards, Board and Focus. An administrator chooses one for everyone under Settings, *Names and Overview*, where the **app name, title and subtitle** are changed too.

## Dashboard and ageing

- Ages are counted **as on the end of the previous month**. The Dashboard and the ageing report can also show them as on today or any date.
- **Comments under the final remarks**: each final remark opens to its comments. It is off until an administrator ticks it under Features.
- **Exchange Impact lines** have no document, so lists show their Line ID. A click opens Document 360 with what is behind the line: the reconciliations with their lines, the released month, the case it takes back, or the difference with OF, and the reconciliation that cleared it since. The Branch in the Exception Pool leads there too, and Document 360 takes any Line ID.

## Input Centre and Generate Exceptions

- Loading the monthly files is the highlighted part of the screen. When a file was loaded more than once, the **active version** is chosen at the top. *Register a source by hand* is highlighted and open.
- *To accounting period* follows *From* until you change it.

## Limits by the number of lines

Under Administration, Limits, an administrator can add steps, for example AED 1.00 as usual, 5.00 from 50 lines and 20.00 from 500 lines, for Manual Reco and for the difference at release. A step can only raise a limit.

When a case is above its limit, **Ask an administrator** sends exactly this selection, or this draft, with a reason. It appears in To do; once allowed it can be saved **once**. When a line of it changes, the permission no longer fits. An administrator can allow their own at once.

## New lines that total zero

Exception Pool, **New lines**: add two or more lines to a subnominal that net to 0.00, for example to move an amount between documents. The balance with OF does not change. The set can be taken back while its lines are open and unchanged.

## Activity Log

A new screen with who did what and when, with the ID of each action: months, reconciliations, splits, reopened cases, comments, entries, groups, files, limits, layouts and settings. Search by person, kind, subnominal, date or ID, and save it as Excel. A click on an ID opens it.

- An opened reconciliation shows **who offset it** and who reopened it.
- **Who did what** at a line lists everything done with it.
- The log reads what was recorded before too. Reconciliations of earlier versions have a date without a time, and months released before have no name.

## Issue groups

- **Lock**: keep the lines of a group from automatic reconciliation, or from manual matching outside the group as well. An entry still clears its own lines.
- **Reconcile within the group**: match the lines of the group among themselves, by document or as you choose.
- **Comment on all open lines**: one comment, final remark and notes for all open lines of the group, or for those that are ticked.

## Layouts of the Exception Pool

**Every Excel file of the Exception Pool begins with a highlighted line: *Registers are for information purposes only and should not be used for tagging without review.*** The headings are in the second row. Files loaded back into the app are read as before.

- **Download**: a window asks which lines (any column can be a filter) and which **layout**. A layout has its columns, their order and your own headings, and says where the values of the registers and conjunction tickets go: beside the columns, on a **sheet of their own**, or nowhere.
- **Columns and filters** does the same for the list on the screen: which columns, in which order, under which heading, and which filters stand above it.
- A layout is yours. Tick *Everyone can see and use it* to share it. An administrator can make one the **default for everyone**; what you choose yourself counts for you only.

**For everyone who shares a workspace:** the previous version keeps working beside this one, but it does not know locks and layouts. Update all PCs before you rely on locked groups.


# OF GL Date: MM/DD/YY, and a date for every line (version 2026.12.17)

**Format.** The OF GL Date is shown as `MM/DD/YY`, for example `09/18/26`, on every screen and in every Excel file: Exception Pool, Offset Pool, Manual Reco, Receivables Pending, drafts, reports (with the age basis date beside it), custom reports, Bulk Lookup and Document 360. In Excel it is a real date in that format, so it sorts and filters by year and month. In lists you fill in (opening, exceptions of a month) it is text, and `09/18/26`, `09/18/2026`, `2026-09-18` and dates of Excel are all read.

**Every line has a date now:**

| Line | OF GL Date |
|---|---|
| Exch docs-IT, from the next draft on | The GL Date of the OF line whose **Feeder Ref No.** is EXCFTNNUM and EXCFINYER of the Exchange IT file: `415119` and `26-27` find `4151192627`. When OF has the reference on several days, the last of them |
| Any line OF gives no date for, also those loaded before | The last day of the accounting month it belongs to |
| Exchange Impact from a release | The last day of the released month |
| Exchange Impact from a reconciliation | The date of the reconciliation. For several manual ones posted as one line, the date of the last of them |
| Exchange Impact from the screen Difference with OF | The last day of the month, or for differences of reconciliations the date of the last of them |

- Leading zeros of EXCFTNNUM do not matter (Excel shortens `010109` to `10109`), and the year can be `26-27`, `26/27`, `2026-27` or `2026-2027`. A file without EXCFINYER is matched by the reference alone.
- Lines that are in the Exception Pool already need nothing: the last day of their month shows at once, also for closed lines in files and in the archive. Nothing is changed in the stored data.
- A draft that was generated before this version has to be generated again to get the dates of OF for its Exch docs-IT lines.
- **Ages stay the same** for lines without a date: they were counted from the end of the month before as well. The report still says *Period end* beside them, and *GL date* where the date comes from OF.
- An invoice of CCD that OF booked on several days still shows all of them.
- In Manual Reco the column OF GL Date can be searched by a part (`09/18`, `/26`) or a whole date in any of the forms above. In custom reports and Bulk Lookup, *from* and *to* now go by the calendar.


# Issue Groups, attachments, and split lines in Manual Reco (version 2026.12.16)

## A split line in Manual Reco

The parts of a split line get Line IDs of their own. Manual Reco kept showing the list it had loaded before the split, with the old line in it, so the parts seemed to be missing while the Exception Pool showed them. Now:

- Manual Reco reads its list again whenever you come back to it. If lines were split, released or offset meanwhile, what you had ticked is cleared and the screen says so.
- The filter by Line ID finds the parts by the **old Line ID** too, also when a part was split again.
- After a split there is a button **Match them in Manual Reco**. It opens the list with exactly these parts.

## Issue Groups

A new screen under **Pools & matching**. When several lines or documents have the same issue, put them in a group and follow them together. Nothing else changes through a group: no amount, no match, no entry and no month depends on it, and a line can be in several groups.

**What can be linked**

| You link | What the group follows |
|---|---|
| A line | The line wherever it goes. When it is split, or a receivable gets its breakup, its parts take its place |
| A document | All its lines, with and without the airline code, in every subnominal or in one, and also those of later months |

- **From the Exception Pool:** tick lines, on as many pages and in as many subnominals as you like, and choose **Add to an issue group**. The new column **Issue group** shows which group a line is in, and it is in the download as well.
- **From the group:** **Add lines** takes a pasted list of documents, invoices, Line IDs or reconciliation codes such as `000004/G002`. Lines that are cleared already are found too.
- **From the Offset Pool** (Reopen offset cases), **Document 360** and the page of one line.

**What a group shows**

- What is open and what is cleared, the documents, the subnominals and the oldest open month.
- **Lines**: open, waiting for documents, and cleared, each with its reconciliation. This includes lines that are packed into files or are in the archive.
- **Movement & ageing**: a line comes in with its accounting month and goes out in the month it was offset. Below it, what is open by subnominal and age.
- **Offset cases**: the reconciliations that cleared lines of the group, with how many lines each has in all.
- **Comments**: with who and when, together with what was done (lines added, files attached, closed). You can take your own comments back, an administrator any.
- **Files** of the group, and **Linked**: what was linked, by whom, to take out again.
- **Match in Manual Reco** opens Manual Reco with only the lines of the group.
- **Excel** saves the group with a sheet for each of these; **Save the list to Excel** does it for all groups of the list.

A group is open until somebody closes it, and can be opened again. The list can be searched by title, number, document or Line ID.

## Attachments

Files can be attached to a group, a line or a document: **Attach files**, drop them on the box, or paste a screenshot with Ctrl V.

- A line is found in the Exception Pool: tick it and choose **Files**, or click its Line ID. A document is found in Document 360. The column **Files** in the Exception Pool appears as soon as a line on the page has one.
- A file of a document is seen on all its lines, in every subnominal. A part of a split line shows the files of the line it came from.
- Every file is kept as it is and only once, however often it is attached. In a shared workspace it is on the shared folder only, in `attachments`. It is part of the backup, and Settings > Storage shows the space it takes.
- **Open** opens a copy; the attached file stays as it is. Programs and scripts are refused. You can take out your own files, an administrator any. The file is deleted once nothing is attached to it any more.
- A file you choose can have any size; one that is dropped or pasted at most 40 MB.

## Who may use it

Two new features in the Admin Panel: **Issue groups** (see, edit, save to Excel) and **Attachments** (see, attach). They are on for everybody at first. Viewers can look, open and save, but not change.

PCs with version 2026.12.15 can work on the same shared folder; they do not show the groups.

With 100,000 open lines and 100 groups, a page of the Exception Pool opens as fast as before, a usual group in 0.1 seconds, and a group with 15,000 lines in 1.4 seconds.


# Manual Reco lists every line of the Exception Pool (version 2026.12.15)

Manual Reco left out some lines that the Exception Pool shows. Now both list the same lines of a subnominal. A mark below the Line ID says what is special about one:

| Mark | What it is | When you match it by hand |
|---|---|---|
| In entry E4K7P, Kept for E4K7P | The line waits for the posting of an entry. A click opens the entry | It is cleared now, and the check names the entry. When its posting arrives, that finds no line for this document any more |
| Waits for its documents | A receivable or manual item without its breakup, as under Receivables Pending | It is offset as a whole, without documents |
| Exchange Impact | A small difference an earlier reconciliation left | It is offset like any other line, for example +0.01 against -0.01 |

- The buttons above the list say how many there are of each: **All lines, Open lines, In an entry, Waiting for documents, Exchange Impact**. Each shows only its lines.
- **Select all filtered lines** leaves out the lines of an entry, because their posting will clear them. Tick them one by one, or choose **In an entry** first.
- A line without a document shows its invoice in the column Document, and is found by it there.
- **Reopening** such a case puts every line back where it was: a line that waited for its documents waits again, under Receivables Pending as well. A case with an Exchange Impact line can be reopened now; before, it could not.
- The reconciliation and the suggested matches work as before: they leave these lines alone.

With 330,000 open lines, the list opens in 0.3 seconds, half of what it took before.


# Document numbers as numbers in Excel (version 2026.12.14)

Excel files the app saves have document numbers as **numbers**, without separators and decimals: `1762858000001`, not text and not `1.76E+12`. So they can be looked up, matched and sorted against other files.

**Each line is looked at by itself.** A document number that is not only digits stays text as it is, and nothing stops the export:

| Document number | In Excel |
|---|---|
| `2858000001`, `1762858000001` | Number |
| `395090/26-27`, `176-2858000001`, `2858 000001`, `3950992627R`, `USD122926692` | Text, unchanged |
| `0002858001` | Text: as a number it would lose its zeros |
| More than 15 digits | Text: Excel would change the last digits |

- It applies to the columns Document, Document Number, Ticket, Original ticket, Reissued ticket, Linked ticket, Conjunction ticket, EMD number, OF DOC, OF document, OF reference and DOCNUM, in every download, list to fill in, custom report and Bulk Lookup. In the file of an entry it also applies to the reconciliation code, under whatever heading your layout gives it.
- Reconciliation IDs (`000001`), Line IDs and columns with several documents in one cell stay text.
- **Settings > Appearance > Document numbers in Excel exports** has three choices, for this PC: **As numbers** (at first), **As numbers, invoices too**, and **As text**, as in earlier versions.
- A list the app saved can be filled in, saved in Excel and loaded again: the document numbers are the same ones, however Excel stored them.

A download of 300,000 lines takes as long as before (3.5 seconds) and is 1% larger.


# Entries that keep their lines, Allocation, Exchange by currency, and page styles (version 2026.12.13)

**Update every PC of a shared workspace.** An earlier version works on the same folder, but its reconciliation does not know the lines that are kept for the entry of another subnominal, and matches them.

## The lines of an entry are kept for it

The lines an entry was generated from stay in the Exception Pool until its posting arrives from OF. Until then the reconciliation, its proposals and the suggested matches leave them alone, and no other entry takes them. **Manual Reco** lists them with a mark, so that you can match one by hand all the same.

## Follow an entry

**Entries:** click the entry ID. It opens with **Exception lines**, the lines the entry was generated from:

| Column | What it shows |
|---|---|
| Reconciliation code | What OF has as Reconciliation Code of the posting: the document, or for Exchange the currency code below |
| Document, Line ID, Account, Entry AED | The line as it went into the entry |
| Line now | Open, or the reconciliation that cleared it |
| Posted in OF AED | What OF posted for the code. It is there as soon as the OF file is loaded, also before the month is released |
| Open now AED | What is open for the document now, also of lines that are not in the entry |
| State | Not posted yet; Posted, agrees; or Differs by an amount |

Amounts that belong to a code are on its first line. The cards above count the lines that are cleared and the codes that are posted. Anything else OF has under the entry is named.

**Accounting** has the reconciliation code of every line, and so has the Excel file. **To other subnominals** shows how each transfer stands there.

The app knows a posting by the entry ID in its description. An OF file that was loaded with an earlier version is read again for its codes with **Look in the loaded OF files**.

## Exchange by currency

An account that has **one line for the whole entry**, such as Exchange, is not posted by document any more. Its lines are added up by currency, with one line for each currency on the 17029 side and one on the side of the account. Their reconciliation code is **currency, day (MMDDYY) and subnominal**: `USD122926692` is USD, 29 December 2026, M692. The posting comes back with that code and clears all lines behind it.

In the columns of the entry file, `<RECO>` is the reconciliation code. `<DOC>` gives the same on these lines, so a file layout of your own needs no change.

## Allocation: transfers from other subnominals

When M692 generates an entry that takes AED 100.00 of a document to M164, its posting will bring +100.00 to M164 and clear a line of -100.00 there. That line is now **kept for the entry**.

- **Without asking,** when one open line of the document has the amount, or all its open lines together have it, up to AED 0.10. The document is found with and without its airline code.
- **You choose,** when several lines could be it, when the amount differs, or when the line already has an account. **Entries > Allocation** counts what waits, and so do the menu and the Overview.

In the **Exception Pool** of M164 the lines are marked: green and **Kept for E4K7P**, or amber and **E4K7P takes 100.00**. A click on the mark opens the choice. The download has it in the column "Entry of another subnominal".

| The ticked lines | What you can do |
|---|---|
| have the amount, up to AED 0.10 | Keep them |
| are more | **Split the difference off as a new open line.** You choose which line it comes off. A line of -150.00 becomes -100.00, kept, and -50.00, open |
| are less | **Keep them all the same.** What the posting has more stays open when it arrives |
| are not the right ones | **Look for other lines** of the subnominal, by document or invoice |

**Nothing here is for it** takes a transfer off the list. **Take them out** makes kept lines free again; the app then does not choose by itself for that transfer any more.

A kept line cannot be split, given an account or taken into another entry. Comments can be written on it. When the entry is cancelled, its lines are free.

**When the posting arrives,** the reconciliation of the receiving subnominal clears it against the kept lines before anything else. **Allocation > Clear what arrived** does it at once. A difference of up to AED 0.10 becomes an Exchange Impact line.

## Options of the entries

**Entries > Options** has a switch for each of these. They count for everyone in the workspace; all four are on at first.

| Switch | Off |
|---|---|
| Keep the lines of an entry for its posting | They can be matched like any other line |
| Post Exchange by currency | A 17029 line for each document, and one line for the account |
| Allocation | Transfers are only listed, as before |
| Keep an exact line without asking | Somebody chooses the lines of every transfer |

Under **Admin panel > Features** an administrator says who may choose lines and who may change the options.

## Reviewed and cleared in a month

"Reviewed and cleared in" and a month is never in the list of final remarks and can always be given. Every drop-down of final remarks ends with **Reviewed and cleared in … (enter the month)**. Texts that open lines already have are offered as well. In the Excel lists you type it into the cell; Excel does not object any more. Its review comment stays "Reviewed and cleared in Subsequent month".

## Comments by Common Line ID

- **Comments and notes > Download the template > One row for each: Common Line ID** gives one row for all Sale, Refund or other lines of a document in a subnominal, in every month. What you write goes to all of them.
- In a list that has both a Line ID and a Common Line ID, **Each row is for** says which one counts.
- The list of **Accounts for entries** can have a Common Line ID in place of the Line ID too, when a row gives an account to whole lines.

## Themes, page styles and motion

**Settings > Appearance**, or the palette at the top right:

- **Themes:** Pearl, Sea Mist, Warm Sand, Midnight, Frosted Glass, Aurora Glass, Plum Night, Forest, High contrast, or Follow Windows. The three metal themes are gone; a PC that used one opens in Sea Mist, Warm Sand or Plum Night.
- **Page style,** for any theme: Soft, Crisp (thin lines, no shadows), Floating (large round cards) or Ledger (ruled tables).
- **Motion:** Rise, Slide, Zoom, Fade or Still. Windows, lists and messages move in as well. The tick **Glass blur and motion** turns all of it off, and it is off when Windows is set to show no animations.

## Document 360 in advance: folders by subnominal

The prepared answers are now in a folder for each subnominal: `prepared-360\3\docs\M164\…`. A ticket that several subnominals have open is in the first of them, and its answer covers all. **What was prepared before is moved, not made again:** each app sorts a part while its person does nothing. 60,000 files took 5 seconds on a local disk. Searches find the files in both places meanwhile. The screen shows how many files each subnominal has.

**JSON or Parquet?** One small file for each ticket stays the better choice. Measured with 20,000 answers:

| | A JSON file for each ticket | One Parquet file for each subnominal |
|---|---|---|
| Read one answer | 0.03 ms | 4 to 17 ms |
| Accesses to the file, which count on a shared folder | 7 | 53 |
| One ticket changed | writes under 1 KB | writes the whole file again: 8.6 MB, 0.2 s |
| Space | 0.8 KB, 4 KB on disk | 0.4 KB |

Parquet needs less space, and is what the app uses for the registers and the closed lines, which are read by the million and never change one by one.

## Financial years

The app does not close financial years any more. A workspace goes on for as long as it is used, no month waits for a closing, and the year is no longer at the top. See [Workspaces with a closed financial year](#workspaces-with-a-closed-financial-year) for the ones where a year was closed.


# Suggested matches, review comments, shared tags and two more columns (version 2026.12.12)

## Suggested matches in Manual Reco

Enter the subnominal, a tolerance, and press **Suggest matches**. The app lists open lines that probably clear each other and that the reconciliation cannot take:

| Kind | What it finds |
|---|---|
| Whole document | All open lines of a document net together: a Sale against a Refund, a line without a type, or one type with a difference within the tolerance |
| Part of a document | Two lines with the same amount and the opposite sign, or one line against all lines of the opposite sign. The other lines stay open |
| Linked tickets | Tickets of one reissue chain net together |
| Same invoice | Lines of one invoice with different documents net together |
| Similar ticket number | Exactly the opposite amount, and a number with one digit that differs, two digits that changed places, or the next number |

- The tolerance is at most the one an administrator set under **Admin panel > Limits**. Blank means AED 0.01.
- **Lines** shows the lines of a suggestion. Tick those you accept, or take all of the list as it is filtered. The list can be saved to Excel first.
- Nothing is offset until you confirm with a reason. Suggestions at 0.00 go into one reconciliation, each as its own group. One with a difference gets a reconciliation of its own, and its difference waits in the manual reco impact pool as before.
- When a line changed since the search, its suggestion is left out and the app says how many.
- What a Sale or a Refund clears by itself at 0.00 is left to the Reconciliation. Lines in an entry and Exchange Impact lines are not suggested. A line is in one suggestion only.
- When two tickets with a similar number have the same amount, neither is suggested, because there is no telling which one it is.
- The table **Ready to be reconciled** on the Reconciliation screen has a button **Suggest** for each subnominal with documents that only Manual Reco can clear.

## Manual Reco: columns and filters

- **Columns** chooses what the list shows, among 24 columns. The choice is kept on this PC.
- The box above each column finds **a part** of the text, in capitals or not. `58123` finds every document with these digits. A whole ticket is found with and without its airline code. `%` and `*` work as before, and then the pattern counts from the start of the text.

## Additional comments and Additional notes

Two more free texts for each line, beside Comment, Final remarks and Notes. They are on the form of one line and of a Common Line ID, in the template and the upload lists, in the Exception Pool, in Manual Reco, in custom reports and in the Bulk Lookup. In downloads they are the last columns, so that the columns before them keep their place. They stay with a line when it is split, offset, reopened or carried into the next year, and their changes are in its history.

## Review comment

Every open line has one of five review comments. Nobody can type it: it follows from the final remark.

1. Open exceptions - Details / action required from GPS / CRT / EKRS
2. Sales-Invoice accounted in subsequent month
3. Refunds-Credit note accounted in subsequent month
4. Under review
5. Reviewed and cleared in Subsequent month

- A final remark that is one of these texts is its own review comment. The five are in the list of final remarks from now on.
- Another final remark is **linked** to one of them. "Reviewed entry to be generated", "Entry generated, waiting for OF", "Entry posted in OF and cleared" and every text that starts with "Reviewed and cleared in" are linked to the fifth.
- A line without a final remark, or with one that is not linked, is **Under review**.
- **Accounts & final remarks > Review comments** shows which final remarks belong to each, with the number of open lines. An administrator changes the links there, and links all texts that start alike in one go. Such a text can then be written on a line without adding each one to the list.
- It is shown in the Exception Pool, as a filter there, on the form of a line, in Manual Reco and on the Dashboard. **It is in no download:** these have the final remark.

**Dashboard:** the slides Ageing by final remarks and Final remarks have the choice **Show by**: Review comment or Final remark. A review comment opens to the final remarks that belong to it, one by one or all with **Show the final remarks**. Excel files of these slides list the final remarks.

## A new final remark while a list is loaded

When a list of comments has a final remark that is not in the list, the check names it. Tick the ones to add, choose the review comment each belongs to, and the check runs again. Everyone who may load lists can do this; an administrator can take it away under **Admin panel > Features** (Comments from Excel: add a new final remark to the list).

## Final remarks from the next month tag

An option for administrators, under **Accounts & final remarks > Options**. It is **off** at first. Switched on, it runs after every next month tagging:

- Lines with "Sales-Invoice accounted in subsequent month" or "Refunds-Credit note accounted in subsequent month" that have **no next month tag** become "Under review".
- Lines of the **current month**, the last one released, **with** the tag get "Refunds-Credit note accounted in subsequent month" when they are a Refund and "Sales-Invoice accounted in subsequent month" otherwise. When the document has an open line in an earlier month, they are left as they are.

Another final remark that somebody wrote stays; only blank ones and the four texts above are changed. Lines in an entry are left alone, and lines that came into the pool after the tagging wait for the next one. A tick decides whether a linked ticket in the next month counts as a tag too.

While it is off, **Computations > Final remarks from the next month tag** does the same by hand: check the ticked subnominals, see each line with its remark now and after, and save.

## Tags for other subnominals

When a document is open in several subnominals, one can tell the others what is done about it.

- Tick lines in the Exception Pool and press **Share a tag**, or open **Exception Pool > Shared tags** and choose lines by subnominal, final remark or document. What is shared is the final remark, the account with its entry, or a text of your own.
- The others see it in the column **Tag of other subnominals**, for example `M164: Entry taken`. It is information: no amount and no match depends on it.
- The entry generator has a tick for it: the other subnominals of the documents see `Entry E4K7P taken`. Cancelling the entry takes it back.
- New tags are under **To do** on the Overview until somebody marks them as seen. **Shared by us** lists your own, to take them back.
- A subnominal has one tag for a document; sharing again takes its place. The tag keeps the text as it was shared, also when the final remark changes later.
- An administrator can switch it off for everyone under **Accounts & final remarks > Options**. It is **on** at first.

# A new Dashboard, balance movement, a clearer Opening & Subnominals, and a logo on the reports

## The Dashboard

- **The last released month is on every slide**, at the top left, with how many subnominals are released to it. Click it for each subnominal: its month, when it was added, its balance in OF, and whether the OF balance of the next month is loaded. In a small window it is a button in the bar above the slide.
- **The slides are a list at the left**, in three groups: Overview, Ageing and Open balance. The arrows and the arrow keys go through them as before. In a small window the list becomes a drop-down.
- **What is asked for is one row of small buttons** above the slide: subnominals, values, count by and ages. **Slides** chooses which slides and cards are shown.
- **At a glance** starts with three cards: the last released month in its financial year, how far it is reconciled, and the open balance beside the balance in OF. The other cards are small. The room below has two charts: the balance in OF, and the open balance by subnominal. In a low window the charts are left out, so that nothing scrolls.
- The charts have their totals above them.
- **Motion:** cards, bars and lines move in when a slide opens, and figures count up, in less than a second. **Settings > Appearance > Glass blur and motion** turns it off, and it is off when Windows is set to show no animations.

## Balance movement

The slide **Balance movement** shows how the balance in OF went from month to month, for all subnominals or those you choose.

- **Chart:** the balance at the end of each month, and below it how much it moved. **Table:** each subnominal with the months side by side, as movement or as balance. **Tiles:** one tile for each subnominal.
- The balances are the independent OF balances the months were released with, and before the first month the balance of the opening. Opening balance plus movement is always the closing balance.
- A month whose OF balance is loaded but that is not released yet is there with a dashed line. When only some subnominals have it, the total has their movement only.
- The latest 24 months at most. The table shows as many as have room; what moved before them is in the first column.
- Every figure opens the months behind it. **Excel** saves the movement, the balances and the totals by month.

## Opening & Subnominals

The list at the left has every subnominal with its balance and the month it is released to. Search in it, or show only debit, credit or inactive ones. Beside it is what you choose:

- **All subnominals:** balances with a small line of the last months, where they take part, a check of the openings, and who changed what.
- **One subnominal,** on tabs:
  - **Balance movement:** the chart and the months of this subnominal.
  - **Opening:** upload the documents of an opening that was entered as one amount, correct its lines, or replace or delete it.
  - **Settings:** debit or credit and what it goes with, where it takes part, active or inactive.
  - **Delete or start again,** for administrators.
- **Register a subnominal** is the button above the list.

All forms are the ones of before. They know the subnominal, so its code is not typed again. The opening of a credit subnominal is worked on in the Credit tab, as before; a button leads there.

## A logo on the reports

**Settings > Logo on the reports:** no logo, the logo of the app, or a picture (PNG, JPG, GIF, BMP, WebP or SVG). Only administrators can choose it, and it counts for everybody.

- It is on the page **Report** of the Excel files and on the first page of the Document 360 PDF.
- Lists to fill in and files in the style **Plain** have no such page, so they stay without it.
- The app makes the picture small, at most 640 by 200 pixels, so it adds little to a file.

# Month by month: reconcile first, closing day, lines by month

## Which month is reconciled, and reconcile first

When the exceptions of a month are released to the Exception Pool, the reconciliation **by document** comes first. Other runs would otherwise work on lines that clear each other.

- **Dashboard, card Reconciliation month:** the latest month in the pool, and how many of its subnominals are reconciled. Click it for each subnominal: its latest month and when it was added, the month it is reconciled to, the last run and by whom, and how many documents net to 0.00 now. The slide **Close** has the same in its last two columns.
- **A bar on every screen** names the subnominals that have to be reconciled, with a button to the Reconciliation screen. **Later** hides it until another month is added or the app is started again. It stays under **To do** on the Overview.
- **A question before other runs:** computations, next month tagging, reissues, registers, generation, entries, accounts, manual reconciliation, and reconciliation by another basis ask first when their subnominal is not reconciled. **Go on without** is remembered for that subnominal and month until the app is closed.

A subnominal has to be reconciled when a month was added after its last run by document **and** at least one document nets to 0.00. So nobody is asked where a run would find nothing. Only people who may run the reconciliation are asked. A check alone, without offsetting, does not count as a run.

Runs from before this version count when they were on or after the day the month was added.

## CCD and SLP before the closing day

The files of a month are final from the **5th of the next month**, when the rapid closing is done. A CCD4009 or SLP3209 file loaded before that day is registered as **interim**, whatever type is chosen. The app says so when the file is picked and again when it is loaded.

- An interim file is used for the next month tagging, and for a generation only when that is ticked there.
- A newer interim file of the same month and subnominals takes the place of the one before. If a generation has used the older CCD, the newer one is loaded as a CCD difference on it.
- From the closing day on, load the file again as the official one, also when it is the same file.
- On the closing day itself a file is official. The date is that of the PC.
- A month that has its official file already is not touched by this: changes to it are loaded as a CCD difference. That is also so for files loaded with an earlier version of the app: they keep their type, even when their month is not closed yet.

**Change the day:** **Admin panel > Limits > Closing day of a month**. Administrators set the day for all months (1 to 28), or a date for one month only, with a reason. The changes are listed there. It counts for files that are loaded from then on.

## All lines of a range of months

**Reports > Lines by upload month.** Choose the months, the subnominals and the lines: exceptions and offsets together, or one of them. The screen shows what they add up to by subnominal, and the lines page by page. The Excel file has all lines, and the totals by subnominal and by month.

The month can be:

- **Accounting month of the lines:** the month the lines belong to, for example those of the September files.
- **Month they were added to the pool:** when that month was released, or when the opening was registered. A September released on 7 October is October here.

Lines that were split or deleted are not listed, so nothing is counted twice. Exceptions include receivables that are pending.

## Receivables Pending Clearing

The list shows the **OF GL Date** beside the OF document number, and so does the split of a line. **Download to Excel** saves all lines that fit the filters, not only the page, for receivables and for manual items.

## Measured

Made-up data, 420,000 lines in four subnominals, on a computer with 4 cores:

| | |
|---|---|
| Which subnominals have to be reconciled | 0.2 seconds, the first time after a start 2 seconds. Nothing is read when every month is reconciled |
| Lines of nine months, one page with its totals | 0.3 seconds, by the month they were added 0.5 seconds |
| Excel file of all 420,000 lines | 7.4 seconds, 29 MB |

# Document 360 in advance

An option prepares the answer of Document 360 for every open ticket of the Exception Pool and keeps each as a file on the shared folder. A search then only reads that file.

**Switch it on or off:** at the bottom of **Document 360**, under **Answers prepared in advance**. Only administrators can, and it counts for everyone. It is off at first.

- **Off means off.** Nothing of it runs, no app reads or makes a file, and searches work as before. The files that are there stay. Switched on again, they are used and brought up to date.
- **Remove the files:** **Settings > Storage > Check storage**, then **Remove … prepared answers of Document 360**. This only works while the option is off.

## Which searches it answers

- **Tickets that are open in the Exception Pool**, with 10 digits, or with their airline code when the pool has it so. Also typed as a Common Line ID.
- **Not those that are tagged as next month.** A ticket whose open lines all have the tag is left out: the next month clears it, so it is hardly looked up. If only one of its open lines has no tag, it is prepared. When a ticket gets the tag later, its file is removed. The line under **How many are ready** says how many are left out.
- Everything else is searched as before: other document numbers, invoices, Line IDs, numbers with *, tickets that are not open, and searches in the archive, in earlier years or inside the uploaded files.
- An answer from a file has the mark **Prepared**. Parts that are switched off for a person are left out, as always.

## An answer is never old

Each file says what it depends on: the rows of the ticket, of its original and reissued tickets and of the numbers just beside them, and the register uploads in use. A search compares both with the data of this moment. If anything differs, it does not use the file and searches as before.

So a change counts at once, whatever it is: a new month, a comment or final remark, a split, an entry, a reconciliation, a computation, a reissue file, or a register file that is loaded, removed, moved to another month or archived. The file is made again later, in the background.

When a ticket has left the Exception Pool completely, its file is removed.

## Who prepares them

Every open app does a part, so nobody has to start anything.

- It starts when its person has done nothing for 4 seconds, and only while no job runs in that app. As soon as they go on, or start a job such as a generation, a reconciliation or a computation, it stops after the batch it is at.
- A batch has 4 tickets and takes a few hundredths of a second, with rests between them. Tickets that belong together by a reissue are made together, because one search finds all of them.
- The tickets are spread over 256 folders. An app claims a folder while it works on it, so that the apps do different ones. When an app is closed in the middle, another goes on after two and a half minutes.
- After a change, an open app looks through all folders again, each at most every 5 minutes, and only makes what is new or changed.
- During maintenance, and while the shared folder cannot be reached, nothing is prepared.

**How many are ready** shows how far it is. The register files are needed to prepare answers, so a PC that does not have them yet copies them from the shared folder first, as for any search.

## Measured

On a computer with 4 cores, made-up data:

| | |
|---|---|
| A search in 20,000 open tickets with all registers | 42 ms, with a prepared answer 8 ms. On screen about 250 and 100 ms |
| Preparing one ticket | about 5 ms, plus the rests |
| 6,000 tickets, three PCs on one shared folder, one of them unused | ready in one minute, none made twice |
| Work on the other two PCs meanwhile | lists in 17 to 22 ms |
| Looking through 20,000 tickets when nothing changed | 1.7 seconds |
| Size | about 1 KB for each ticket. A file system needs at least 4 KB for each file, so count with 4 MB for 1,000 tickets |

The gain is larger on a PC without copies of the register files: a search has to fetch them, a prepared answer does not.

**On the shared folder** the files are in `prepared-360`, since version 2026.12.13 in a folder for each subnominal. Earlier versions of the app do not know them and go on as before.

# The Dashboard as slides, Impact, and linked tickets in the next month

## The Dashboard as slides

The Dashboard shows one kind of information at a time, as a slide in the size of the window. **Nothing scrolls.**

- **Go through them** with the arrows ‹ and ›, the arrow keys, or the names at the top. In a narrow window the names are a drop-down.
- **What does not fit** goes to the next page of the same slide. The arrows go through the pages first. Rows become higher or closer with the room there is. Only in a very small window, less than 700 by 440, does the page scroll.
- **Every figure opens the list behind it**: amounts, counts, percentages, bars, tiles, totals and cards. The list shows the 200 largest and saves all of them to Excel. A document in it opens Document 360. Lists of open items also lead to the Exception Pool, and cards to their screen.
- **Table, Chart, Tiles** at the top right of a slide choose how it is shown.
- **Slides** chooses which slides the arrows go through, and which cards **At a glance** has. All of it is remembered on this PC.

| Slide | What it shows |
|---|---|
| At a glance | The cards, and the ages of the open documents |
| **Ageing by impact** | How long the open balance stands, by what probably clears it |
| Impact by subnominal | The same classes for each subnominal |
| Ageing by final remarks | How long the open items of each final remark stand |
| By accounting month, By subnominal, Ageing, Final remarks, Accounts, Sources | The open balance by each of them |
| Largest open items | The 25 largest net amounts |
| Debit with credit, Monthly close, Reconciled by month | As before |

## Ageing by impact

It is the ageing table by final remarks, with these rows instead of the remarks: **Next month, RAF, LG, Other subnominals, Short / Over, Paid Seat and Possible P&L impact**. It covers the subnominals you choose: all, debit, credit or selected ones.

**This is not based on actual tagging.** The app works it out from what **Computations** found: next month, registers and other subnominals. No line is tagged, posted or moved. The same warning is on the slide and in the Excel file. **Details** beside it says when each part was computed, what is missing or out of date, and the rules.

Each open document of a subnominal is in **one class only**, with its net amount:

| Class | When a document is in it |
|---|---|
| Next month | It is in the CCD or SLP of the next month |
| RAF, LG, Short / Over | The amount in that register matches within the variance |
| Registers combined | The amounts of several registers together match best, for example RAF 60 and LG 38 for an open 100 |
| Other subnominals | Another subnominal has it open with the opposite sign, within the variance |
| Paid Seat | The EMD value matches within the variance. Or the document is not in EMD and has an accepted refund in the Paid Seat file, whatever the amount |
| Nets to 0.00 | Its lines cancel out, so it has no balance |
| Not computed yet | The registers were not computed for it |
| Possible P&L impact | All the rest, also what has no ticket number |

- **Variance %:** the difference as a % of the open amount, 10 at first. Change it for all, or for one register under **By register**. The figures follow at once.
- **In several registers:** the match with the smallest difference wins, alone or together. At the same difference fewer registers win. So no document is counted twice.
- **Sign:** the sign of a register does not matter. For other subnominals it does, because only the opposite sign can be cleared by a transfer.
- **EMD** is in FC. It is compared with the open FC of the document. With another currency it is converted with the latest exchange rate loaded under **Exchange Rates**, or else with the usual rate of the open lines. Without any rate it does not match.
- **Linked tickets count as Next month** also takes documents of which only an original or reissued ticket is there.
- **Paid Seat also where EMD has another amount** also takes documents that are in the Paid Seat file while EMD has them outside the variance. Without the tick they are a possible P&L impact.
- **Values and count:** amount, how many, or both; documents or lines.
- **Chart** shows what each class is made of. The list behind a figure has what each document was compared with and the variance.
- **Save to Excel** has the classes, both tables, and every document with the amounts of all registers.

An administrator can switch these slides off in the Admin panel (**Reports > Dashboard, Impact**). A register that is switched off for a person is not used for that person, and the page says so.

Measured with 200,000 open documents in four subnominals: 0.9 seconds after each change, 2.2 the first time.

## Linked tickets in the next month

Until now only the document itself was looked for in the CCD and SLP of the next month. Now the tickets linked to it in the Reissue Pool are looked for too: its original ticket and the others of the same chain.

- **Next month** stays as it was: the document itself.
- **Next month linked ticket** is a new column in the Exception Pool, its download, custom reports and Bulk Lookup. It names the tickets and where they are, for example 1762858000009 in CCD.
- **Computations > Next month tagging** works out both. It shows a subnominal as not up to date until this was done once, and when the Reissue Pool has changed since.
- **On a shared folder, update every PC.** When an earlier version tags a subnominal again, the new column is empty until this version does it.

# Files of any size

There is no limit any more to the size of a file that is loaded: OF, SLP3209, CCD4009 and its difference, Exchange IT, LG, RAF, EMD, Paid Seat, Reissue, Short / Over, receivables, openings and exchange rates. Lists for Bulk Lookup, comments and notes, accounts, splits and a manual month can have any number of rows, and any number of files can be picked at once. An Excel sheet itself ends at 1,048,576 rows; more than that needs a text or CSV file.

What a load needs instead:

- **Room on the drive.** The app keeps every uploaded file untouched and writes a work copy while it loads. Before it starts, it checks that the drive has room for both, and says how much is missing. **Settings > Storage** clears the kept originals by month of upload.
- **If the drive or the memory gets full all the same**, the app says so in plain words. Nothing of that file is saved, and the next file of the same pick is still loaded.
- **Time.** A large file can be stopped in **Insights > Jobs**. What was not finished is not saved. Other screens can be used meanwhile.

**Measured** with made-up files on a computer with 4 cores:

| File | Lines | Time | Memory |
|---|---|---|---|
| OF, 351 MB | 1,060,000 | 30 s | 61 MB |
| OF, SLP and CCD picked together, 351 MB each | 3,805,000 | 77 s | 277 MB |
| Generate one subnominal from these three | | 38 s | 277 MB |
| Input File Review of the three | | 29 s | 767 MB |
| LG, 351 MB | 1,125,000 | 28 s | 270 MB |
| EMD, CSV of 300 MB | 1,865,000 | 39 s | 348 MB |
| EMD, Excel of 168 MB | 300,000 | 36 s | 333 MB |
| Paid Seat, CSV of 300 MB | 1,530,000 | 31 s | 295 MB |
| Short / Over, CSV of 301 MB | 1,500,000 | 54 s | 141 MB |
| List for Bulk Lookup, 25 MB | 1,355,000 | 14 s | 853 MB |

Your PC and the shared drive will differ. On a shared folder the untouched original and its compressed copy go to that folder, so a slow connection adds time.

Limits that stay are not about uploads: a custom report export has 250,000 single lines, and a list downloaded for accounts has 100,000 lines and one for splits 50,000.

# The EMD file and the Paid Seat file

Both are loaded in **Input Centre > Load files** or on their own screens. Columns are found by their headings, in any order and on any sheet. Other columns do not matter.

## EMD

| Column of the file | What it is in the app |
|---|---|
| Document | EMD number, which is the document number of the exception |
| Coupon No | Coupon 1 to 4. An EMD has a row for each coupon |
| Prorate currency | Currency |
| Gross prorate value | Amount FC |
| RFIC, RFIS | Stored and shown |
| Month of Uplift | Month of the row |

- No linked ticket and no AED amount are needed. Files that have them can still be loaded.
- The month is not asked for when the file has it. It can be written as 2026-09, 202609, SEP-26, 09/2026 or a date. A file can hold several months: each row is found under its own one. The file itself stands under the last one, also in the archive. A row without a month gets the last month of the file.
- A coupon that an earlier file has too, with the same amount, month, RFIC and RFIS, is not added twice.
- Rows without a document number, for example a total, are left out and counted. An 11- or 12-digit number is taken as one that lost its leading zeros in Excel. If most numbers are not 10 or 13 digits long, the file is refused.
- If a heading is not recognised, choose the column when you load the file. The choice is remembered for files with the same headings.
- A coupon can also stand behind the number (176-8200000001-2), or there can be a column with the amount of each coupon (Coupon 1 to Coupon 4).

**EMD files loaded with an earlier version** have no RFIC, RFIS and month of uplift, some also no coupon. The next computation of the registers reads them again from their stored originals, once. Until then the screens say so. A file whose original is no longer there keeps its rows without them.

## Paid Seat

| Column of the file | What it is in the app |
|---|---|
| Requested Refund Document | Document |
| Refund currency | Currency |
| OST Amount | Amount FC for the reconciliation |
| Refund status | Only Accepted counts in the values beside the exceptions |
| OCH, Tax, CRE, POS, HO CCD, Local CCD and CSH Amount, Total Refund in LCL | Stored and shown, for later use |

- The first four columns are needed. The others are taken when they are there.
- The month is chosen when the file is loaded, or taken from its name.
- Every request is stored with its status. The message after loading says how many are accepted and which others there are.
- All amounts are in the register, its Excel file, Document 360, Bulk Lookup and custom reports.
- **On a shared folder, update every PC.** Version 2026.12.4 and earlier do not know the refund status: registers computed there count all requests.

# Reconciliation confirmed first, the Jobs screen, and one subnominal by itself

## The figures before a reconciliation

**Reconciliation** offsets nothing at once any more. **Check what would be reconciled** works everything out and shows it:

- documents and lines, debit, credit and difference in AED, the Exchange Impact that would be posted, and the open balance before and after;
- the same by treatment and type, and the documents with the largest differences;
- **What stays open, and why**: all lines of the same sign, above the tolerance, only a Sale against a Refund, a line without a type, or waiting in an entry.

**Download the details (.xlsx)** has the statistics, every document and every line. Then **Offset … documents** does exactly what was shown. When a line or a choice changed in the meantime nothing is offset, and you check again. The approval of proposals and **Manual Reco** show the same figures and give the same file.

The table **Ready to be reconciled** on this screen and the card of that name on the Dashboard count what a run really takes: documents that net to 0.00 in one type or among Others. What nets only between a Sale and a Refund is counted apart, for Manual Reco. A ticket is the same document with and without its airline code, unless the subnominal has it open of two airlines.

## Generation and the Input File Review agree

Both now read an invoice of CCD the same way: the invoice number in either form (395099/26-27 or 3950992627R), a tolerance of 0.01 for rounding, and payments that look alike counted one by one.

- **Use the interim CCD of a month without its official file** stays ticked on this PC until you take the tick away.
- An invoice that does not agree with CCD is left out of the draft as a whole, so the draft can miss much more than the difference in the review. **Take the CCD lines of an invoice that does not agree; only the difference waits** changes that: its CCD lines come in, and only the difference is one line in Receivables Pending.
- **Invoices not matched with CCD** shows for each invoice the OF value, the CCD value and the difference, entered and in AED. **CCD lines of these invoices** shows each line beside the OF value of its invoice. **Download the issues and CCD details (.xlsx)** has all of them, also CCD invoices that OF does not have.

## Uploads: other columns do not matter

Every file is read by the names of the columns the app needs. Other columns, columns without a name, the same name twice among those not needed, another order and capitals do not matter. In a workbook the sheet is found by its columns, whatever it is called; this also holds for **Exchange IT**. A file is refused only when a needed column is missing or is there twice, and the message names it.

## Jobs

**Insights > Jobs** lists what this window works on, with its progress, and what it finished since the app was opened. **Stop** ends a job at once, there or in the bar at the top. What it had not saved is not saved, and what it had saved before stays. Closing a year, restoring a backup, deleting and similar jobs cannot be stopped half way. The jobs of other PCs are not listed; **Users & locks** says who is changing what.

## Smaller cards on the Dashboard

The cards are one flat row. The button **Cards** chooses which ones are shown, or none. The choice is kept for this PC.

## Leave a subnominal out

**Opening & Subnominals > All subnominals > Where they take part** has a tick for each subnominal and for **Reconciliation**, **Dashboard**, **Overview** and **Reports**. Without the tick the subnominal is left out there, for everybody. Nothing is deleted, and everything else goes on. Only administrators change it.

## Delete a subnominal, or start it again

**Opening & Subnominals**, choose the subnominal, tab **Delete or start again**. It is for administrators.

| Choice | What goes |
|---|---|
| **Start it again** | Opening, Exception Pool, Offset Pool, released months, entries, drafts and computed values. Its files and OF balances stay, so the months can be generated again after a new opening |
| **Delete it completely** | All of that, and its OF balances, saved reports, name, link and switches, and the uploaded files that are for it alone |
| **Only the Offset Pool** | Completed reconciliations with their lines. Those that explain a difference with OF stay |
| **Only its uploaded files** | OF, SLP and Exchange IT files with lines of this subnominal only, its opening and breakup workbooks |
| **Choose the parts** | What you tick |

**Check what would be deleted** lists it with numbers and sizes, and what stays. Then give a reason and type the subnominal. Only what belongs to this subnominal alone goes: a file with lines of others stays, and so do CCD files, registers and rates. A closed year is not touched. It cannot be undone; **Save a backup first** makes a backup.

On a shared workspace the change files and full copies on the shared folder are written again without the deleted lines, so they take no space there either. Other PCs notice nothing but the missing subnominal. This can take some minutes when there are many change files.

# Maintenance, updates from the shared folder, and the Common Line ID

**Hand out version 2026.12.1 or later by hand once.** Copy the EXE to every PC. An administrator starts it first: it marks the shared folder, and an earlier version is refused from then on, because it knows neither maintenance nor updates. Where 2026.12.1 is in use already, publish the next version as described under **Updates of the app**. The versions 2026.12.1, 2026.12.2 and 2026.12.3 can work on the same shared folder; 2026.12.1 does not show the original ticket that 2026.12.2 computed for the other subnominals, and cannot approve a proposal of Others among themselves.

## Maintenance

**Admin panel > Maintenance & updates.** Use it before you change or replace something in the shared folder.

1. Enter the start, how long it takes and what is done, and select **Plan it**. **Start now** begins at once.
2. Everyone who has the app open, or opens it, is told in a window and by a bar at the top that counts down. 15 and 5 minutes before the start they are reminded to save.
3. While it runs, every other app is disconnected from the shared folder within some seconds. A job that is running is finished first. These apps read nothing from the folder except the notice itself, save nothing and hold no lock. Everyone else sees the **maintenance screen** in place of the app: what is done, how far it is, and until when. **Look at the data (read only)** leads to the copy on their own PC, and **Maintenance screen** in the bar at the top back again. Your screen shows you who is still connected.
4. **Tell everyone** writes how far it is into their bar. **15 min longer** and **1 hour longer** move the end.
5. **End maintenance** connects everyone again by itself. With **Ends by itself at that time** it also ends at the planned time.

- Who opens the app during maintenance is told and not connected. A PC without a copy of the data yet waits, and opens when it is over.
- You stay connected on every PC where you use your account. **Show what the others see** shows you their screen.
- Another administrator has two more buttons on the maintenance screen: **Take part in the maintenance** connects their app and opens **Maintenance & updates**, **End maintenance** ends it for everyone after a question.
- When the workspace was replaced or converted meanwhile, the apps ask to be started again.

## Updates of the app

Each EXE has a version, for example 2026.12.1, and the list of its improvements. Windows shows both under Properties > Details, **Settings** shows the version you use.

**To hand out a new version:** open **Admin panel > Maintenance & updates**, select **Choose the new EXE**, check the improvements (they come from the EXE and can be changed), choose **Optional** or **Mandatory**, and select **Publish**. If you started the new EXE already, use **Publish the version I am using**.

| | What the others see |
|---|---|
| **Optional** | A window with what is new, once, with **Update now** and **Later**. The bar at the top offers it until it is installed |
| **Mandatory** | The window cannot be closed, and the older version does nothing else until it is updated. At its next start it shows only this window |

**Update now** does the rest: the app copies the new version from the shared folder into its own folder, compares it with what was published, starts it, and closes. The new version takes the place and the name of the old one, so shortcuts keep working, and shows what is new. Data and settings stay.

- If the new version does not start, for example because a virus scanner stops it, it is removed again and the old one goes on.
- The update needs the right to write in the folder of the app. Without it the app offers **Save it in another folder**.
- **Take it back** stops offering a version. Only the latest published version is kept on the shared folder (about 30 MB).
- The apps trust the shared folder: whoever may write in it can also replace the published program. Give write access only to people who use the app, or ask IT to let only administrators write in its folder `app`.
- Copied from a network folder of your company, the EXE usually does not get the warning Windows shows for downloads.

## Common Line ID

A document can have several Sale, Refund or other lines in different months. The **Common Line ID** is the same for all of them:

| ID | Lines |
|---|---|
| `S2858123456` | All Sale lines of document 2858123456 |
| `R2858123456` | Its Refund lines |
| `O2858123456` | All its other lines: receivables, spreadsheet, exchange, manual |

- It stands beside the Line ID in the Exception Pool, in the lines of an offset case, in both Excel files, in Document 360, in Bulk Lookup and in reports. Lines of earlier months have it too. A ticket is the same with and without its airline code. A line without a document has none.
- **Search with it** in the Exception Pool, the Offset Pool and Document 360. `S&2858123456` is understood as well.
- **Write for all its lines:** select the ID in the Exception Pool, or open **Comments and notes > All lines of a Common Line ID**. Comment, final remarks and notes go to every open line with this ID, in every month. A subnominal narrows it down.
- **By Excel or paste:** a column **Common Line ID** in place of the Line ID. The downloaded template has it; clear the Line ID and the Revision of a row to write for all lines of its Common Line ID.
- Lines in the Offset Pool are closed. They keep the texts they had, and get no new ones.

# Computations in the background, openings as one line, what is offset without approval

**Update every PC of a shared workspace.** An administrator starts this version first. It marks the shared folder, and a PC with an earlier version is refused from then on: that version knows neither an opening as one line nor the values of other subnominals.

## Computations

**Pools & matching > Computations** works out what stands beside the open lines, one subnominal after another. Tick the subnominals and the computations and select **Run**, or select **Run** in the row of one subnominal.

| Computation | What it finds | What it needs |
|---|---|---|
| **Reissues** | The original ticket of each open document | The Reissue Pool |
| **Next month tagging** | Whether a document, or a ticket linked to it, is in the files of the next month | CCD and SLP of that month, official or interim, and the Reissue Pool |
| **Registers** | What LG, RAF, Short / Over, Paid Seat and EMD hold for a document and for its related ones | The registers |
| **Other subnominals** | What other subnominals have open for a document, for its original ticket and for its related tickets | The Reissue Pool, for the original and the related tickets |

- The table shows how each computation of each subnominal stands: **Up to date** with the day and the time, **Out of date** with the reason (12 open lines came later, LG changed, M205 changed), **Not yet**, and during a run **Waiting**, **Running** and **Done**.
- **Only what is not up to date** is ticked at the start. It leaves out what has not changed since, so a run after a small change is short.
- You see and run the subnominals you are assigned, and the computations your part in the Admin panel allows. No line is changed, matched or given an account.
- Each step saves by itself. A step that cannot be done says why, and the run goes on. A subnominal that somebody else is working on is tried again at the end, for a minute. **Stop after this step** ends the run and keeps what is done.
- **More options:** another coverage month for the tagging, the lines of one accounting month only, and only documents without register values. The calendar icon adds months of earlier years for one run.

## The bar at the top

Long jobs run beside the other screens: computations, generation, uploads, reconciliation, exports and searches. The bar under the tabs shows the job, its progress and what it is doing, on every screen and on the Dashboard, Debit and Credit tabs. A click on it leads back to the job, and **Stop** ends it. When it is finished, **Show** opens its result. An open Exception Pool list shows the new values by itself.

One computation run and one other large job can run at the same moment. A second large job is refused with the name of the one that is running, so that the PC is not overloaded. Restoring a backup, closing a year, compacting the data and the archive need the app for themselves: they are refused until the other jobs are finished.

## Other subnominals in the Exception Pool

Scrolled to the right, after the registers, the pool list shows for each document:

- **Document AED, Open in:** the open amount of the same document in other subnominals, and which ones.
- **Original AED, Open in:** the same for its original ticket, the first one of its reissue chain, with the ticket number: `2857990001 in M692`. Empty when the document is the original itself.
- **Related AED, Open in:** the same for the other tickets of the chain, each with its number and where it is open: `2858000900 in M205 120.00, M692 4,023.21; 2858000901 in M900 75.50`. Up to six tickets are named, then how many more there are. The amount always covers all of them.

The original and the related tickets come from the Reissue Pool, so load it first. A ticket is found with and without its airline code. A conjunction ticket is not part of the chain; it stands in its own columns, with the subnominal when it is open in another one.

Values that an earlier version computed show the original ticket among the related ones. **Computations** marks them as out of date: run **Other subnominals** again.

These columns are only in the Exception Pool and its Excel files, also in the Excel list of Accounts for entries. They appear when somebody has computed them, and stay as computed until the next computation, as the values of the registers do.

## An opening balance without its breakup

When the open items of a subnominal are not at hand yet, enter the balance as one line: **Setup > Opening & Subnominals > Register a subnominal**, fill in the subnominal, the month and the OF closing, and tick **I do not have the breakup yet**. When a file is there but does not add up, **Take the difference as one opening line** registers its documents and one line for what they lack.

Later, under **Documents of an opening** on the same screen:

1. **Download the list to fill in**, or paste cells from Excel. The columns are those of the opening file, with the subnominal in front.
2. **Load the filled list.** The app shows for each subnominal the documents, their total, the opening line and what stays on it. Nothing is saved yet.
3. **Add the documents** with a reason. They go into the pool with the month of the opening, and their total comes off the opening line. The balance of the subnominal does not change.

- Upload everything at once or in as many parts as you like. What has no documents yet stays on the line. When everything is there, the line is gone.
- **Take back** undoes an upload while nothing was done with its lines.
- The opening line can be reconciled in Manual Reco and carried into the next year. It cannot be split; its documents take that place. It gets one account as a whole.

## What reconciliation offsets without approval

**Reconciliation** handles the documents of a subnominal in two ways:

1. **Without approval:** all Sale lines of a document net within the tolerance, or all Refund lines do. Nothing else can be meant.
2. **As a proposal:** a Sale or Refund nets only together with a receivable, spreadsheet or manual line. The app cannot be sure that they belong together, so you approve it.

**Also clear Others among themselves** is a tick. Others are all lines that are neither Sale nor Refund: receivables, spreadsheet, manual and SLP lines of type Others. In a credit subnominal every line is one, so there the tick is what makes a reconciliation by document possible.

- With the tick, the Others of a document that net within the tolerance are handled like lines of one type: way 1.
- Without it they stay open, as before, and the result says how many documents would net within Others.
- A line without any type could be a Sale or a Refund. When a document nets only together with such a line, the match is proposed and never offset at once.
- The tick is set at first. It also works with **Match by: Original ticket**. The choice is kept for this PC.

The tolerance and the treatment of the difference apply to both. So with **Create Exchange Impact line** the first way posts one too, for the differences inside the tolerance. **Offset without approval** says how far that goes:

| Choice | Offset at once | Waits for you |
|---|---|---|
| **Lines of one type within the tolerance** | Way 1, as before | Way 2 |
| **Only documents that net to 0.00** | Way 1 without any difference, so nothing is posted | Way 1 with a difference, and way 2 |
| **Nothing** | Nothing | Everything |

The choice is kept for this PC. Whatever it is, the figures are shown first and nothing is offset before you confirm them (see [the figures before a reconciliation](#the-figures-before-a-reconciliation)).

## Measured

150,000 open lines in two subnominals: all four computations take 4 seconds and 210 MB of memory. Other screens answered within 0.1 seconds meanwhile. The values of the other subnominals add about 2 MB. Your PC and the shared drive will differ.

# Manual items: SLP lines with JV Source PAX Manual

These lines are like receivables: one amount, and the documents behind it have to be found. Those that name no ticket wait under **Pools & matching > Receivables Pending > Manual items**, with their SLP reference (`0201/26-27`) in place of an invoice and the text of Other Reference beside it.

- **Generation:** they do not block a month any more as a missing document. No placeholder is needed for them. Other SLP lines without a ticket still do.
- **Give them their documents:** select **Split** in a line, for all of the amount or only a part; what is left waits on. Or open **Clear manual items from an Excel list**: the template has every manual item with its reference, enter Part document and Part AED for each document and load it. One document can take the whole line. A split can be undone, as with receivables.
- The documents become open lines of the Exception Pool. The total of the subnominal never changes.
- A document that is in the SLP lines already with the same amount is named first, and only saved with a reason.
- **Months released before this version:** select **Look in released months** once. It finds the PAX Manual lines of the loaded SLP files among the open lines, and those without a ticket wait here from then on. Lines in an entry are left as they are.
- **Also show those with a ticket** lists the other PAX Manual lines too. They are open lines like any other, of type Others.
- Like receivables, waiting manual items are not part of Reconciliation and Manual Reco until they have their documents.

# Workspaces with a closed financial year

Versions 2026.11 to 2026.12.12 could close a financial year. **The app does not do that any more:** a workspace goes on for as long as it is used, no month waits for a closing, and old months go to the archive when an administrator puts them there. Nothing about years is on the screens then.

Where a year was closed, everything stays as it is:

```
17029data\                the first year, where it always was
17029data\FY2027-28\      the next year: its databases, uploaded files, registers and reports
17029data\17029-years.json   the list of the years
```

- The app opens in the latest year. **Year** in the bar at the top opens a closed one, where everything can be looked at, searched and downloaded but not changed.
- **Computations** has a small calendar icon beside **Run** that adds months of the earlier years for one run. **Document 360** has a button for each closed year.
- Do not move or rename the folders of closed years: the next year reads register files in them.
- **Admin panel > Financial Year** is there only in such a workspace. It takes the latest closing back: type `DELETE 2027-28`. The closed year is open again as it was, with the staff as it is now. What was done in the new year is lost for the app; a ZIP file of it is kept in `backups`.

# OF Balances in one place

**Monthly close > OF Balances** holds the balance of each subnominal as OF shows it, for debit and credit together.

- **Download the list to fill in** has every subnominal with the month that comes next. **Load the filled list**, paste two or three columns, or type into the table. A list can have all subnominals or only some.
- Beside each balance the screen shows what OF moved in the month, the balance expected from it, and the difference.
- A later value replaces an earlier one. **What was loaded** keeps all of them with user and time.

**A month goes into the Exception Pool only when its balance is here.** The app no longer asks for it at that moment. **Generate Exceptions > Add to Exception Pool** lists the months with their balance, ticks those that agree, and adds several at once. A month whose balance differs, or is missing, cannot be ticked.

OF files loaded with an earlier version are read once with **Read them now**, so that their movements are known.

# Credit subnominals from OF

A credit subnominal is part of nominal 17029, with a code of its own. All its postings are receivables and spreadsheets, so **the OF file of the month is all it needs**:

- Load OF in the **Credit** tab, or once for both sides when one file holds them. No SLP, CCD or Exchange IT is asked for.
- **Generate Exceptions** turns the Receivables postings into pending invoices and the Spreadsheet postings into open lines. Other postings become a line as OF has them.
- **Receivables Pending** gives the invoices their documents, as for debit.
- Declare a subnominal as credit and link it with its debit one under **Setup > Opening & Subnominals**: choose it in the list, tab **Settings**. Every subnominal is a debit one until then. The link can be left open and set later, side and link can be changed with a reason, and several credit subnominals can go with one debit subnominal.

Lists, figures and reports of "all subnominals" hold those of their tab only. A subnominal of the other side is refused with the tab to use. **Document 360** and **Bulk Lookup** search both sides.

# Order code of receivables

The Receivables breakup file can have one more column, **Order code**.

- The file loads without it too. The app says how many documents have no code yet.
- **Later:** fill the column and load the same file again. Documents that are broken up already get their code, nothing else changes.
- A code can also be entered on a line (**View details**), in **Split**, in the bulk split list, and in the list for comments, final remarks and notes.
- The Exception Pool and Receivables Pending have a filter for it. It is in their downloads, in custom reports, Bulk Lookup and Document 360, and stays with the line when it is split or goes into the next year.

# Dashboard, Debit and Credit

The bar at the top has three tabs. The app opens on the **Dashboard**.

| Tab | What it is |
|---|---|
| **Dashboard** | Figures of debit and credit, without the menu |
| **Debit** | Everything for the debit subnominals. It opens on the Overview |
| **Credit** | The same for the credit subnominals, without the screens they do not need |

- The magnifier opens the search for screens and actions in the bar (also **Ctrl K**), the palette opens the themes.
- Going from one tab to the other opens the page anew, so that nothing of the one can stand on a screen of the other. While a job runs, the app asks you to wait.

## Dashboard

**The cards at the top** use the whole width in one flat row. **Cards** chooses which ones are shown, or none. Open balance, items older than 3 and than 6 months, items without a final remark and receivables pending are always there. Manual items, documents ready to be reconciled, subnominals that differ from OF, entries waiting for OF and missing OF balances appear only when there are any. A mark says whether something is to be done. Select a card to get to it.

**At a glance** comes first. It shows the **ageing by final remarks**, the open balance by month and by subnominal, and the largest open items.

**Ageing by final remarks:** one row for each final remark, one column for each age from 0-1 month to over 1 year. **Ages up to 3 months** shows them as 0-1, 1-2 and 2-3 months, as 0-1 and 1-3 months, or as one column. A stronger colour is a larger figure. Select a figure, a remark or an age to see its items, with a way to Document 360, to the Exception Pool and to Excel.

| Choice | What it does |
|---|---|
| **Information** | At a glance, ageing by final remarks, by subnominal, by accounting month, ageing, final remarks, accounts, sources, largest open items, debit with credit, monthly close, reconciled by month |
| **Style** | Chart, table, tiles, or chart and table. **Show the figures** below a chart opens its table |
| **Values** | The amount in AED, how many, or both: the amount and, small below it, how many |
| **Count by** | **Documents**: the lines of one document number in a subnominal count as one, with their net amount and the month of the oldest. **Lines**: every line by itself |
| **Ages up to 3 months** | Three columns, two, or one |
| **Subnominals** | All, debit only, credit only, selected ones, or one selected **with its credit** |

- A ticket is the same document with and without its airline code. A line without a document goes by its invoice.
- **Debit with credit** shows each debit subnominal beside its credit ones, both together, and the documents that are open on both sides with their net amount.
- **Save to Excel** saves what is shown. The choices are kept for this PC, except the selected subnominals.
- What is switched off for a person in the Admin panel is not offered. Without **Overview: figures** there is no Dashboard, and the app opens on Debit.
- With 150,000 open lines the first figures after a change of the pool take 0.7 seconds, and every other choice 0.1. For this the app keeps the open lines and documents in two small files on the PC and makes them again when the pool has changed.

# The uploaded files, untouched

Every file that is uploaded and saved leaves a copy exactly as it came, with its own name: monthly files, registers, exchange rates, opening pools, Receivables breakups, the workbook of a month loaded by hand, and lists of comments, splits and accounts. The app keeps these copies for downloading and uses them for nothing else.

- They are in the folder `uploaded-files` of the data folder (on a shared workspace, of the shared folder), one folder for each month of upload.
- **Input Centre > Registered files > Download** gives back the file of a row. **Uploaded originals** below lists all of them by month of upload, with a search.
- A download is checked against the upload. A copy that somebody changed in the folder is refused.
- **Settings > Storage > Uploaded originals by month of upload** shows how many files each month has and their size, and clears a month (administrators). Registers, pools and generation are not affected.
- Files loaded with an earlier version, or cleared since, can still be downloaded while the app has its own copy (OF, SLP, CCD, Exchange IT, LG, RAF, EMD, Paid Seat). It unpacks to the same bytes.
- Downloading can be switched off in the Admin panel (**Input files: Download the files as they were uploaded**).

# Backup and restore

**Settings > Backup and restore** (administrators).

- **Create workspace backup** saves everything in one ZIP file, with or without the uploaded originals.
- **Restore from a backup** first checks the ZIP and shows, for each subnominal, the released month, open lines and AED now and in the backup. Nothing is changed until you enter a reason and type `RESTORE`.
- The present state is saved before, as `backups\before-restore-….zip` in the data folder of this PC. Restoring that file brings it back. **Storage** removes these files when they are old.
- The app stays open. On a shared workspace the restore is one save that every PC picks up.
- Staff, groups and features stay as they are unless you tick them, and only if you are an administrator in the backup too.
- Files of the backup that are missing are put back. No file is removed. Backups of all earlier versions can be restored.
- With 526,000 lines a backup took 6 seconds and a restore 9.

# Receivables split on the screen

**Receivables Pending > Split** gives an invoice its documents without a workbook.

- Enter the documents with their AED, paste them from Excel, or select **Fill in from the CCD files**.
- **You need not know all of them.** What is not given to a document stays pending as the rest of the invoice. Split the rest later, on the screen, with a breakup workbook or from CCD. These two leave out what was split off before.
- **Duplicates:** a document that is a receivable of the same sign already (open or reconciled, in any subnominal), or that is typed twice, is listed with where it is. Correct it, or enter a **reason to accept the duplicates**. The reason stays with the split and in the comment of the line.
- **Undo the split before** takes back the last step while its lines are open.
- An invoice in a foreign currency shares the entered value like the AED when you leave it empty.

# Which files are there, who loaded them and when

**Monthly close > Input Centre** shows two things below the buttons for loading.

**Files by month.** A row for each month, the subnominals across the top, and under each of them OF, SLP3209, CCD4009 and Exchange IT:

| Mark | Meaning |
|---|---|
| Green ✓ | The official file is loaded |
| Orange ! | Only an interim file is loaded |
| Red ✕ | The file is missing |
| Striped ✓ | The file is in the archive |
| – | Nothing to load: the month is before the first one of the subnominal, or not over yet, or the Exchange IT file of the month says it is not for this subnominal |

- The registers (LG, RAF, Paid Seat, EMD, Reissue) stand at the right end, once for all subnominals. A register is expected from the first month it was loaded for.
- Select a mark to see its files with who loaded them and when, to load the missing file, or to go to the list below.
- The months say how many files are missing. An OF, CCD or Exchange IT file counts once, because one file is for all subnominals.
- A new subnominal appears as soon as a file is loaded for it, or it is declared under **Opening & Subnominals**, also before its opening is registered. An inactive one is left out.
- Choose one subnominal, the ones assigned to you, a year, or all months above the grid.

**Registered files.** One section for each month, the newest one open. The line of a section names the kinds of files and the last upload; open it for every file with the subnominals it is for, its lines, **the date and time it was loaded, by whom**, and whether it was processed. Register files are listed too.

- **Search** finds file names, users, subnominals, months (`2026-09`, `Sept 2026`), upload dates and IDs. Several words narrow it down: `M164 2026-09`. A subnominal finds the files for all subnominals as well.
- **Remove** takes a file out that was not processed yet, with a reason. **Removed files too** shows what was taken out or replaced, when, by whom and why.
- Times are those of your PC's clock. Input File Review shows the upload date and user of each file as well.

**Files loaded with an earlier version** have a date but no user. **Look it up in the history of the locks** finds it: only the person who held the inputs at that moment can have loaded the file. What is not in that history stays without a name. This is asked once, by anybody who may load files.

# Input File Review with formulas

**Monthly close > Input File Review** compares amounts of the OF, SLP3209, CCD4009 and Exchange IT files of a subnominal and month with each other. Nothing is posted or marked as processed.

**1. Tick the files.** The files in use are ticked at first. Tick as many as the items are spread over: several CCD files, also of one month (an interim file beside the official one), of the month before or after, several SLP parts, several Exchange IT files. A line that is in more than one of them counts once. CCD differences loaded on a file come with it. Only one OF file can be ticked, because each holds all postings of its month.

**2. Compare.** Each comparison has a left and a right side:

| Comparison | Left | Right |
|---|---|---|
| SLP vs OF RAPID | SLP without PGE Exchange Rate JV | OF RAPID |
| SLP vs OF Receivables | SLP PGE Exchange Rate JV | OF Receivables, without CCe |
| **Exchange vs SLP** | The Exchange IT breakup, R negative | SLP with JV Source PGE Invoice |
| CCD vs SLP FX JV | CCD at the rate OF used | SLP PGE Exchange Rate JV |
| OF vs CCD invoices | OF Receivables | CCD at the rate OF used, invoice by invoice, in AED and in the currency of the invoice |
| OF excluded and other | OF CCe, Spreadsheet and other | Nothing |

**Exchange vs SLP goes reference by reference:** EXCFTNNUM of the Exchange IT file is the Reference No of SLP. Leading zeros do not matter (Excel shortens `010109` to `10109`). Totals can agree while references do not; the comparison then says how many differ. A file without EXCFTNNUM is compared by its totals only, and the result says so.

**Lines** shows what is behind a comparison: what was matched, and the lines of each file with the amount they count with. **Save to Excel** writes all of it, with the formulas.

**3. Change them, or add your own.** Select **Change**, or **New comparison**. Each side is an amount you choose from the list or a formula as in Excel:

```text
=SUMIFS(SLP[Amount in Default Currency], SLP[JV Source], "PGE Invoice")
=SUM(Exchange[Signed amount]) - SUMIFS(OF[Accounted Value], OF[Batch Source], "RAPID", OF[Document Seq Name], "RAP*")
```

- **Insert a column** lists the columns of every file. Once the files were compared, the values of a column with few different ones are offered to click into the formula. **Files, columns and functions** below the formulas lists the functions, and what the app works out for each line: the invoice key, the signed amount, the OF rate, the AED at that rate.
- What is wrong with a formula is said while you type. **Try it with the ticked files** shows the amounts before you save.
- **Match line by line:** name the columns that belong together on both sides, for example `OF[Invoice key], OF[Currency]` and `CCD[Invoice key], CCD[Billing Currency]`. The lines are then added up and compared for each value. A second amount can be compared too.
- **Tolerance:** a difference up to this amount counts as tied. It is 0.00 when empty, and 0.01 for OF vs CCD invoices.
- The comparisons are the same for everybody. **What was changed** lists who changed what. A comparison of the app is hidden, not removed, and **Restore the original** brings back its formulas. Yours can be removed. **Copy as a new one** starts from an existing comparison.
- Changing them can be switched off in the Admin panel (**Input files > Input File Review: change and add comparisons**). Operators and reviewers can change them, viewers can only look.

Which lines the formulas see is fixed: those of the subnominal and month, and of CCD those whose invoice OF booked for the subnominal in the month.

**Measured** with 3 CCD files of 750,000 lines, 400,000 SLP lines, 200,000 OF lines and 50,000 exchange lines: 12.5 s the first time, with 0.4 GB of memory; 0.3 s when the same files are compared again; a changed formula 0.1 s; the Excel file 5 s. The version before took 10 s for one CCD file. The lines stay in temporary files (126 MB) until the app closes.

**Generate Exceptions** uses the same rule. When the difference is taken from OF, the exchange lines stay if they agree with what OF has for the PGE Invoice references of SLP. The difference list has one line for the Exchange IT file, instead of one for each of these references.

# What the registers hold for each exception

**Pools & matching > Computations > Registers** finds for every open document what LG, RAF, Short / Over, Paid Seat and EMD hold for it. It is information, as the original ticket is: no line is matched, given an account or changed because of it.

| Columns | | Amounts |
|---|---|---|
| LG, RAF, Short / Over | Document, Related | AED |
| Paid Seat | Document, Related | FC |
| EMD, this document | Coupon 1, 2, 3, 4, Total | FC |
| EMD, related documents | Coupon 1, 2, 3, 4, Total | FC |
| Conjunction ticket | Ticket, AED, FC | Both |

- **Document** is the total of the ticket itself, over all months that are loaded. **Related** is the total of its original and reissued tickets together, without the ticket itself. The Reissue Pool says which tickets belong together, always as it is now.
- The amounts have the sign they have in the register. An empty cell means that the register does not have the ticket; 0.00 that its lines net to zero. A document without its airline code also stays empty when the register has the same ten digits for two airlines: a click on it opens **Document 360**, which shows both.
- FC is in the currency of the exception. An EMD in another currency shows it: USD 120.00. Two currencies are never added up: EUR 10.00 + USD 20.00.
- **Paid Seat** is the OST amount of the refund requests with the refund status **Accepted**. Requests with another status are stored and shown in the register, but do not count here. A request that stands in several files with the same amounts counts once. Older files with only Tickets and Paid Seat (FC) have no status and no currency: all their rows count.
- **EMD** is the gross prorate value. The EMD number is the document number of the exception.
- An EMD row without a coupon, or with another one than 1 to 4, counts in the total only.
- **Conjunction ticket** is the previous or the next number when it is open too and has the opposite sign, with its open AED and FC. When it is open in another subnominal, that one is named.
- Months in the archive are not in the amounts, and the list says so. A register nothing is loaded for has no columns.

**The values stay as they were computed.** A register file that is loaded, a new original ticket or a cleared line changes nothing until the next computation. The app says when they were computed and by whom, what was loaded since, and how many documents have no values yet, for example those of a month released since. These show **Not computed**.

They are in four places:

1. **The Exception Pool list**, to the right of the usual columns. Scroll the table to the right to see them, or select **Registers**. The subnominal and the document stay in view. Nothing is read for them before you scroll.
2. **Download Exception Pool**, always, at the right end.
3. **The Excel list of Accounts for entries**, always: to see the amounts while you share a line out. These columns are not read when the list comes back.
4. **Exception Pool > Register values**, for all documents at once.

**Accounts for entries**, **Split lines** and **Comments and notes** say the same in words when they show a single line.

## Register values

Compute the registers under **Computations**, after the reissues: the app does them in this order. **Exception Pool > Register values** then shows every open document with its values.

- The buttons above the list show the documents that are in a register, in LG, in RAF and so on, those with a conjunction ticket, and those in no register.
- **Compute them again** opens **Computations** with the subnominal and the registers ticked.
- **Save to Excel** writes what is listed, with every column.

Open lines without a ticket number are counted, not listed.

## Measured

| | 480,000 open lines, 13 million register lines | 1.36 million open lines, 47 million register lines |
|---|---|---|
| Compute all of them and keep the values | 11 s, 0.7 GB of memory | 22 s, 1.4 GB |
| The same, first time after a start of the PC | 23 s | 50 s |
| Compute one subnominal | 3 s | 7 s |
| Values beside a page of the pool list | 0.1 s | 0.2 s |
| Download the whole pool with them | 12 s | 28 s |
| Files with the values | 9 MB | 15 MB |

The version before worked them out for every page, 0.3 to 0.9 s, and needed 21 to 26 s and 44 s for the download. It can stay in use on other PCs of a shared workspace: it does not see the kept values and works them out as before.

# Admin panel: staff, features and the archive

**Update every PC of a shared workspace** when this part is new to you. A PC with an earlier version is refused: that version does not know which features are switched off and which months are in the archive. Data of the previous version stays as it is. Older data is converted once, as described in the next section.

**Settings** now holds your name, appearance, connection, data folder, storage and backup. What administrators decide for others is in the **Admin panel**, a group of the menu that only administrators see: **Staff**, **Features**, **Archive** and **Limits** (the Manual Reco tolerance and the largest difference with OF).

## Staff

- **People:** name, Windows account, group, access level and what is switched off for each person. **Add several people** takes lines copied from Excel: account, name, group. Nothing is saved when a line is wrong.
- **Remove** takes a person off the list. What they did keeps their name. Untick **Enabled** to stop someone for a while.
- **Groups:** access level, assigned subnominals, and whether the group may release a month or load files. A group can be renamed. It can be removed once nobody is in it.
- **Changes** lists every change to people, groups and features, with who made it.
- You cannot take away your own administrator access, so there is always an administrator.

## Features

**Everything is allowed until an administrator unticks it.** Untick a feature at the top to switch off all of it, or untick one of its parts:

| Feature | Parts |
|---|---|
| Overview | Figures, charts, close status and what is waiting |
| Input files | See, load, take out or choose the version, CCD difference, Input File Review, change and add its comparisons |
| Exchange rates | See, load, correct, export |
| Generate exceptions | Drafts, upload from Excel, release a month |
| Exception Pool | See, download, comments of a line, comments of many lines, split a line, split many lines, next month tagging, recalculate reissues, see the register values, compute them, inter-subnominal check, conjunction check, see the difference with OF, add a line for it |
| Reconciliation | By document number, by original ticket, by conjunction tickets, approve proposals |
| Manual Reco | Offset lines, post the waiting differences |
| Entries | Accounts of open lines, see, generate, OF references, clear, cancel, transfers from other subnominals, download |
| Offset Pool | See, download, reopen |
| Receivables pending | See, clear with a workbook, break up from the CCD files |
| LG, RAF, Paid Seat, EMD, Reissue Pool | See, load, correct, export (each register by itself) |
| Short / Over | See, load, export |
| Document 360 | Search, look inside the uploaded files, look in the archive, save the report |
| Reports | Summary, by Final remarks, ageing, period transactions, saved as on a date (open; save), custom reports, relationships, download |
| Bulk Lookup | Look up, save |
| Setup | Opening & Subnominals, Accounts & final remarks |
| Downloads | Every Excel, PDF and ZIP file of the app in one tick |

**Who it counts for:**

1. **Everyone.** What is unticked here nobody can use, administrators included, even when it is allowed for a group or a person.
2. **A group.** What is unticked here is off for everybody in the group.
3. **A person.** The tick of a person goes before the one of the group, in both directions: one person of a group can be allowed what the others are not.

- A tick never gives more than the access level of the group. A Viewer still cannot load files, and the screen says so beside the part.
- A part goes off with the screen it belongs to. Without **See the open lines** nobody can split one.
- What is off disappears from the menu, the screens, the Overview and Ctrl K. The program itself refuses it as well, with the reason. Document 360, Bulk Lookup and custom reports leave its data out.
- A change reaches an app that is already open within seconds, on every PC of the workspace.
- The table under the features lists where something is switched off.
- The Admin panel cannot be switched off.

## Archive

**Put old months away so that every search and report has less to read.** Tick the months in the table, or choose a month and **Tick them** for everything up to it, then **Put in the archive** with a reason. The month proposed there keeps the last twelve months in use.

| Can be archived | By |
|---|---|
| LG, RAF, Paid Seat, EMD, Reissue Pool | Month of the file |
| Offset Pool | Month in which the lines were offset |
| OF, SLP, CCD4009 and Exchange IT files | Month of the file |

Exchange rates and Short / Over are small and always stay in use.

- **Nothing uses an archived month** until an administrator brings it back: no list, search, export, Bulk Lookup, report, match or reissue link. Each screen says what it did not search, for example `Not searched: LG of 2025-07 to 2025-12, in the archive.`
- **Document 360 is the exception.** Tick **Look in the archive too** and it searches the archive as well. Lines from there are marked `(archive)`.
- **Check the open lines** shows, before you archive, how many open lines name a document of these months.
- **Nothing is deleted, and no balance changes.** The reconciliation summary still counts archived reconciliations, a backup contains everything, and a line that is loaded again is still recognised as already registered.
- No file can be loaded into an archived month, and a file in the archive cannot be corrected or taken out. Bring the month back first.
- A case of the Offset Pool cannot be reopened while it is in the archive. Lines with an account, an entry, a split or an Exchange Impact line always stay in use.
- A line that is repeated in several files belongs to the first one, and goes to the archive with it.
- On a shared workspace every PC removes its copies of archived line files after a day. They stay on the shared folder and are fetched again when somebody looks there.

### What archiving saves

Test data of a year: 15,000,000 lines each in LG, RAF, EMD and Reissue, 2,000,000 in Paid Seat, 14,000,000 in the Offset Pool, 1,360,000 open lines. Then every register month but the last three went to the archive, with three months of the Offset Pool:

| | Everything in use | Old months in the archive |
|---|---|---|
| Put 12,000,000 lines of a register in the archive, or bring them back | | less than 0.1 s |
| The same for 3,000,000 lines of the Offset Pool | | 0.2 s, 0.5 s |
| Document 360 | 0.9 s | 0.2 s |
| LG, EMD, Reissue: a search with `%` | 0.8, 1.0, 1.0 s | 0.2, 0.3, 0.3 s |
| Bulk Lookup of 3,000 documents: LG, RAF, EMD, Reissue | 1.1, 1.1, 1.1, 0.8 s | 0.3, 0.4, 0.3, 0.2 s |
| Bulk Lookup in the Offset Pool | 0.9 s | 0.4 s |
| Reissue Pool, first page | 0.8 s | 0.2 s |
| Custom report: EMD by month | 1.0 s | 0.3 s |
| Custom report: open lines with their original ticket | 5.8 s | 4.1 s |
| Overview; one ticket in a register | 0.3 s; less than 0.1 s | the same |

Document 360 with the archive ticked takes as long as before. After the months were brought back, every answer was the same as before.

# Speed, memory and storage for a large workspace

**Update every PC of a shared workspace.** An administrator starts this version first. The data is converted once and the shared folder is marked for this version. A PC with an earlier version is then refused with a message.

The architecture is the same: one app per PC, small databases for what people work on, Parquet files for lines that no longer change, and the shared folder. What changed is where the many lines are kept and how they are read.

| Lines | Before | Now |
|---|---|---|
| LG, RAF, EMD, Paid Seat, Reissue, CCD | Database tables with indexes, about 160 bytes a line | Files in `lines\<table>`, sorted by ticket, about 12 bytes a line |
| Closed lines of the Offset Pool, with their groups | Pool database, about 550 bytes a line | Files in `lines\closed`, about 20 bytes a line |
| Open lines of the Exception Pool, Short / Over, settings, users | Database | Database, as before |

- **Nothing is lost.** Each file is read back and compared before its lines leave the database. An amount that was stored as `-0.00` is now `0.00`; every other value is the same.
- **A closed line can still be reopened.** Its lines go back into the database with the same Line IDs. Lines with an account, an entry, a split or an Exchange Impact always stay in the database.
- **When lines move.** A reconciliation that offsets 20,000 lines or more writes them straight to files. Smaller ones wait in the database until 50,000 have gathered, and move together during the next reconciliation or entry. At its start the app gives back space the databases no longer need.
- **On the shared folder** the same files serve every PC. A PC copies a file when a screen first needs it, so a new PC starts with the small databases only: about 40 MB for the test data below, where the earlier version downloaded 2.4 GB.
- **Searches stay quick as the data grows.** A search with `%` or `*`, a Bulk Lookup, a check of the open pool or a report joined with the Reissue Pool compares ticket numbers first, and the text only of the few lines that are left.
- **Excel files** are compressed while they are written. Before, the rows of a long sheet first went to the disk twice as plain text, 1.4 GB for a month of the LG register.

## What was measured

Test data: 3,000,000 lines each in LG, RAF, EMD, Reissue and the Offset Pool, 800,000 in Paid Seat, 400,000 open exceptions and 400,000 Short / Over lines. Then one month with 1,000,000 new lines in each of the four registers, 100,000 in Paid Seat and 1,000,000 new exception lines in 12 subnominals, of which 920,000 were offset. Both versions ran one after the other on the same computer (4 cores, 16 GB of memory, local disk) and gave the same pool lines, screens, lookups and Excel rows.

| | Earlier version | This version |
|---|---|---|
| Data on a PC (databases and line files), before the month | 3.9 GB | 0.41 GB |
| Data on a PC, after the month | 5.2 GB | 0.52 GB |
| Shared folder, after the month | 3.1 GB | 0.47 GB |
| Load 1,000,000 lines: LG, RAF, EMD, Reissue | 44, 48, 47, 25 s | 15, 14, 12, 5 s |
| Generate 12 subnominals | 211 s | 12 s |
| Release them, 1,000,000 lines | 77 s | 32 s |
| Reconcile them, 920,000 lines offset | 147 s | 45 s |
| All steps of the month | 10.5 minutes | 2.5 minutes |
| Overview | 3.4 s | 0.1 s |
| Exception Pool, one document | 1.6 s | less than 0.1 s |
| Offset Pool, first page | 7.9 s | less than 0.1 s |
| EMD register, first page | 12 s | 0.1 s |
| EMD register, a search with `%` | 8.3 s | 0.3 s |
| Details of a reconciliation | 25 s | 0.3 s |
| Document 360 | 21 s | 0.5 s |
| Bulk Lookup of 3,000 documents: LG, RAF, Offset Pool | 1.2, 3.2, 2.4 s | 0.3, 0.4, 0.5 s |
| Inter-subnominal check | 20 s, 840 MB of memory | 0.9 s, 220 MB |
| Conjunction check | 7.5 s, 530 MB | 1.7 s, 170 MB |
| Custom report: open lines with their original ticket | 19 s | 2 s |
| Custom report: all closed lines by subnominal and month | refused, too many lines | 0.2 s |
| Comments for 60,000 lines from a list | over 5 minutes | 5 s |
| Excel: open pool, 480,000 lines | 28 s | 9 s |
| Excel: Offset Pool of a subnominal, 506,000 lines | 37 s | 6 s |
| Excel: exception report | 20 s | 6 s |
| Excel: a month of the LG register, 1,000,000 lines | 30 s | 5 s |

**After a full year of such months** the registers held 15,000,000 lines each, the Offset Pool 14,000,000 and the open pool 1,360,000 (the test data leaves 80,000 more lines open every month):

| | After the first month | After a year |
|---|---|---|
| All steps of a month | 2.5 minutes | 2.8 minutes |
| Overview | 0.1 s | 0.2 s |
| Document 360 | 0.5 s | 0.9 s |
| A search with `%` in a register | 0.3 s | 1.0 s |
| Bulk Lookup of 3,000 documents | 0.3 to 0.5 s | 0.8 to 1.2 s |
| Inter-subnominal check | 0.9 s | 1.8 s |
| Conjunction check | 1.7 s | 9 s |
| Reports: summary and ageing | 1.3 s | 2.1 s |
| Excel: open pool | 9 s for 480,000 lines | 23 s for 1,360,000 |
| Excel: a month of the LG register | 5 s | 5 s |
| Data on a PC that has every file | 0.52 GB | 1.5 GB |

- **After starting the PC** the difference is larger, because the earlier version first read gigabytes from the disk: the Overview took 30 s instead of 1, the EMD register 34 s instead of 0.1, Document 360 52 s instead of 3.
- **Growth.** A month of this size adds about 180 MB to the shared folder: 72 MB for the uploaded files themselves (compressed), 65 MB line files, 27 MB changes and 17 MB generated runs. Before, it added about 320 MB, and each full copy of the data was 2.4 GB instead of 40 MB. The data on a PC grows by about 85 MB a month instead of 1.3 GB.
- **What is slower.** The first page of LG or RAF, or one ticket in a register, takes 0.1 s where an index gave it at once, and the first page of the Reissue Pool 0.25 s instead of 0.2.
- **Memory.** After the first month no step took more than about 330 MB, where the largest took 840 before; the one-time conversion takes up to 400. After a year two custom reports that join every line with the Reissue Pool took 510 and 580 MB, and the other steps up to 400. Most steps take more than before while they run, because they read files: a page of a register 80 MB instead of 30, loading a register or reconciling 200 to 270 MB instead of 30. A few seconds after a step the app gives this memory back to Windows. At rest it holds 80 to 130 MB; the earlier version held 30 to 135. The window itself (WebView2) comes on top, as before.
- **Your PC and network differ.** Times on the network drive also depend on its speed.

## The first start with this version

1. Close the app on every PC.
2. An administrator starts this version, best on the PC that was used last: it already has a copy of the data. A window shows the progress. For the test data above it took 4.5 minutes on a PC with a copy, 5.5 on one without (plus the download), and 6.5 for a local data folder with its backup.
3. The conversion checks the free space first. It needs a little more than the size of the databases for a while, for example 4.3 GB for 3.9 GB.
4. Start the other PCs. They download the small databases, and line files when a screen needs them.

Nothing is thrown away: a local folder keeps a compressed copy of its databases in `backups\before-compact-<time>` (1.5 GB for 3.9 GB), and on a shared folder the earlier files are moved to `.previous-version-<time>`. Delete these once everything works. An interrupted conversion leaves the data as it was and starts again at the next start.

**Do not start an earlier EXE on a converted local folder.** It shows some registers as empty. No data is lost: this version shows everything again, with what was loaded in between.

**What looks different.**
- The Offset Pool has a **Period** filter. The list then shows the reconciliations that have a line of that accounting month, and the Excel export holds every group with such a line, with all its lines. Without a period both hold everything, as before.
- The Offset Pool export lists lines by reconciliation and group.
- An opening amendment workbook downloaded with an earlier version must be downloaded again.
- The internal ID of a group that is offset automatically is built from its reconciliation, for example `AUTO-00002LG001`, instead of a random code. It is the first column of the sheet Offset Groups, and a field in Bulk Lookup and custom reports. Earlier groups keep theirs. The common code and Group ID (`00002L/G001`) work as before.
- Sums and counts in custom reports are no longer refused above 3,000,000 lines. An export of single lines is still limited to 250,000 rows, and a calculation to 3,000,000 lines.

# Accounts, entries, CCD difference and saved reports

**Update every PC of a shared workspace.** A PC that still has an earlier version is refused with a message: it would count CCD lines that a difference has replaced, and it does not know accounts and entries.

How a reviewed line leaves 17029:

1. Give the line an **account**, on the screen or in the Excel list. It gets the remark "Reviewed entry to be generated".
2. **Entries > New entry:** preview the accounting of a subnominal and generate it. The entry gets a short ID, for example `E4K7P`.
3. Post the Excel file in OF and enter the **OF document number** under the entry.
4. The lines stay in the Exception Pool. When the posting comes in with a later month, the reconciliation clears both sides to the Offset Pool.

## Set up first: Accounts & final remarks

An administrator keeps these lists under **Setup > Accounts & final remarks**; everybody can see them. **The nominals of RAF, LG, Revenue and Exchange are empty and must be entered before the first entry.**

- **Accounts:** RAF, LG, Revenue, Exchange and Other subnominal are there. Add others, or change their nominal, subnominal, cost centre and description. **In the entry** says whether an account gets a line for each document or, like Exchange, one line for the whole entry (one for each currency when its code holds the currency).
- **Final remarks:** the texts of every Final remarks drop-down. No other text can be given to a line. Texts that open lines already carry stay on them, and are listed so that they can be added.
- **Subnominals:** the subnominals an amount can be transferred to, whether this app works on them or not. Type them, or take them from the loaded OF files.
- **Entry file:** the columns of the Excel file of an entry, their order and their headings. Set them once to what the OF upload needs.
- **Changes:** who changed what, and when.

Codes, descriptions, file columns and comments can hold variables:

| Variable | Stands for |
|---|---|
| `<CUR>` | currency of the document; AED when its lines have different currencies or none |
| `<SUB>`, `<SUBNO>` | subnominal of the entry: M692, 692 |
| `<TO>`, `<TONO>` | subnominal that receives a transfer |
| `<DOC>`, `<ACCOUNT>`, `<ENTRY>` | document, name of the account, entry ID |
| `<RECO>` | only in the columns of the file: the reconciliation code of the line |
| `<MONTH>`, `<PERIOD>`, `<DATE>` | Dec 2026, 2026-12, the day the entry is generated |

The Exchange account starts with the subnominal `Z<CUR>`, so a USD document goes to ZUSD.

## Accounts for entries

**Exception Pool > Accounts for entries** says what each line is taken to. In the pool, the Account filter and column show it.

**On the screen.** Tick lines in the pool and select **Give them an account**, take every line of the filter (up to 20,000), or enter Line IDs. For one line, **Share AED … over several accounts** takes an amount for each account.

**In Excel.** Under **Many lines by Excel**, choose the lines and tick the accounts that need an amount column, then **Download the Excel list** (up to 100,000 lines). In the list:

| Column | What to enter |
|---|---|
| Entry | The account, from the drop-down, when the whole line goes to it |
| RAF, LG, Revenue … | The AED for each account, when the line goes to several: RAF 30, LG 20, Revenue 60 |
| Transfer to, Transfer amount | Another subnominal, from the drop-down, and its AED. Without an amount the whole line is transferred. For several subnominals, copy the row below |
| Final remarks | From the drop-down. Empty gives "Reviewed entry to be generated" |
| Comment, Notes | Empty leaves the text as it is; `[CLEAR]` removes it |

A line with several amounts is split into one line for each account. **What the amounts leave over becomes a new open line**, or goes to the account chosen under Entry. The list turns amber where the amounts do not add up. The computed values of LG, RAF and the other registers are at the right end of the list, for information. **Load the filled list**, or paste its cells: the check shows every line and split before anything is saved, and the rows it cannot use with the reason. A line that somebody changed after the download is not overwritten.

`[CLEAR]` under Entry takes an account off a line. A line in an entry cannot be changed until the entry is cancelled.

## Entries

**New entry.** Choose the subnominal and the remark, for example "Reviewed entry to be generated". Optional: the month of the entry, one period, some of the accounts, the remark afterwards, and a comment such as `Reviewed and cleared in <MONTH>`. **Preview the entry** shows the accounting and each document; untick a document to leave it out. **Generate the entry** saves exactly what was previewed.

- Each document has one line on the 17029 side and one for each account. Exchange has one line for each currency on both sides.
- A positive amount is a debit, as in OF. An open line of AED 100.00 is credited on 17029 and debited to its account.
- **Save the entry to Excel** can be used as often as needed. The workbook has the entry, its totals and the lines behind it.

**The entry ID** has five characters, for example `E4K7P`, and is in every description of the entry. It has no letters or digits that are easily mixed up, and a check character, so that no other word is taken for one. Entries of earlier versions keep theirs (`E000012`).

**OF document number.** You need not enter it. When an OF file is uploaded, the app looks for entry IDs in its descriptions and gives each entry the OF document number of its posting. The upload says which entries were found. **Look in the loaded OF files** does the same for files that were loaded before. OF needs to have the description in the file: columns such as Description, Narration, Particulars, Remarks or Comments are read first, otherwise all text columns.

**By hand,** where OF does not show the ID: type the number in the list, or several at once under **Enter OF references by hand**. A number that was typed is not changed by a file. An entry posted as several documents takes all their numbers. If the postings are already in the pool, the app proposes the number.

| State | Meaning |
|---|---|
| Not seen in OF yet | No loaded OF file has the entry ID. It comes with the OF file of the posting |
| Waiting for Dec 2026 | That month is not released yet |
| Posting found in OF | It can be cleared: select **Clear**, or run the reconciliation |
| Posted in OF with other amounts | **Compared with OF** shows each document beside its posting |
| Not found in OF up to Dec 2026 | The month is released and has no posting with this number |
| Cleared | Every line is in the Offset Pool |

**Reconciliation** clears the entries of its subnominal first, each document against its posting, under one reconciliation ID. **Cancel this entry** gives the lines that are not cleared their earlier comment and remark back; they keep their account.

**Allocation.** A transfer is shown to the subnominal that receives it as soon as the entry is generated, and the lines it is for are kept there: see [Allocation](#allocation-transfers-from-other-subnominals). When the posting arrives, its comment says which entry it comes from. The number beside **Entries** in the menu, and the list on the Overview, show what needs somebody.

## Difference with OF

**Exception Pool > Difference with OF** lists the subnominals whose open lines do not total the closing balance in OF, and what the difference is made of: accepted when a month was released, reconciliations saved without a line, manual reconciliations waiting to be posted, lines counted twice, and what nothing explains. Tick the parts, give a reason and add an **Exchange Impact** line for each. It is a normal open line, and it can be taken back while it is open. If a reconciliation it stands for is reopened, its share is taken back.

**Lines counted twice** come from the previous version. When a split was undone after one of its parts had been split as well, it left that part, or its lines, in the pool. They are listed with their Line IDs; tick them and they are taken out, without an Exchange Impact line. This version undoes such a split only from the bottom up.

A month whose draft differs from OF can be released with such a line, up to the limit in **Admin panel > Limits** (AED 10.00 at the start). An operator can clear an unexplained difference up to the same limit, an administrator above it.

## CCD difference: a CCD file that was issued again

**Input Centre > CCD difference.** Choose the month and the newer CCD4009 file. It is compared line by line with what the month holds, for every subnominal, also when a run has already used the loaded file. You see the new, changed and missing lines, each invoice before and after, and which invoices of your last draft would then agree with OF. **Only the new and changed lines are loaded**, as a separate upload of the month.

- A changed line takes the place of the loaded one, which stays in its file as evidence. No line counts twice.
- Lines that the newer file does not have stay, unless you tick to take them out.
- Afterwards, generate the month again. Receivables that already wait in the pool are broken up in **Receivables Pending**.
- **Loaded differences** lists them with an Excel file each. A difference that no run has used can be removed; the lines it replaced then count again.
- **Interim files:** for a month without its official CCD file, **Generate Exceptions** offers **Use the interim CCD as well** when an interim one is loaded. A newer interim file is compared in the same way. Once the official file is loaded, only that one counts.

When the CCD file may be the cause, **Generate Exceptions** offers this screen for the month under **What can be done**.

## Reports saved as on a date

**Reports > Saved as on a date** keeps the summary, the ageing, the totals by final remarks and every open line with its final remarks, comment, notes, account and entry, as they are now. The ageing is counted to the date you enter. A saved report never changes.

- **Open** shows it on the screen; **Excel** saves the whole report.
- **Compare** sets two saved reports, or one and the pool of today, side by side: new lines, cleared lines with their offset, and lines with another amount, remark, comment or account.
- An administrator can remove one with a reason. 150,000 open lines take about 4 MB.

## Who can do what

Everybody can see entries, transfers, differences and saved reports, and save them to Excel. Accounts, entries and Exchange Impact lines are for operators on their assigned subnominals, reviewers and administrators. The lists under Accounts & final remarks, and the limits in the Admin panel, are for administrators. An administrator can also switch off any of this for everyone, a group or a person (see **Features**).

# Exception cases, Document 360 and names

## Your name

On first use the app asks for your name. Screens, exports and **Users & locks** then show it with the Windows account, for example `Priya Nair (s600111)`, to everyone in the workspace. Change it in **Settings > Your name**. Records keep the account itself, so a new name also shows on older entries.

## When a month cannot be generated

**Generate Exceptions** lists what is wrong under **What can be done**: what it means, how many lines and how much AED it touches, how to correct it at the source, and a solution that can be used now. Tick solutions and select **Generate again**. The draft and its export say which ones were used.

| Issue | Solution that can be used now |
|---|---|
| Lines without a document | Show them as 123456789 with their own amounts |
| Invoices not matched with CCD | Take the CCD lines that are there; only the difference waits in **Receivables Pending** |
| Invoices without any CCD line, or without a rate | Take each invoice as OF booked it. It waits in **Receivables Pending**; when the CCD file is loaded, **Break up from CCD** there turns it into tickets |
| SLP and OF differ | Take the difference by SLP reference from OF, one line per reference with its OF DOC |
| Lines repeated in two SLP files | Leave the repeated lines out |
| No OF posting in the month | Take the month as no movement |

No solution changes an amount: what is missing comes from what OF booked, so the draft ties to OF. **Differences** shows the references that do not agree.

**Upload the exceptions of a month from Excel** is the way for every other case: a generation that stops with an error, a missing file, a difference with OF above the limit in the Admin panel, or lines entered by hand. Download the template, or select **Edit in Excel** on a draft to start from its lines. The upload is checked against OF and becomes a draft that you release as usual. If the OF file is not loaded, enter the net OF movement in the Setup sheet; the draft says that it was typed. For a month that is already released, lines are only accepted when they total 0.00, because the pool must keep agreeing with OF.

When the Exchange IT file does not agree with OF, its lines are compared with SLP reference by reference (EXCFTNNUM is the Reference No). The list of differences names each reference, and **the difference taken from OF by SLP reference** keeps the lines of the file for every reference that agrees. Without EXCFTNNUM the file counts as a whole.

## Exception Pool and its options

**Exception Pool** shows only the pool, with filters for subnominal, period and document or invoice. Its options are separate screens, opened from the buttons above the filters: **Computations**, **Register values**, **Accounts for entries**, **Split lines**, **Comments and notes**, **Checks** and **Difference with OF**. Scrolled to the right, the list shows what LG, RAF, Short / Over, Paid Seat and EMD hold for each document. The screens start with the subnominal and period of the filters. **Back to Exception Pool** returns to the same filters, page and place in the list. A click on a Line ID opens **Comments and notes** with that line. Ctrl K also finds each screen.

## Search with % and *

`%` stands for any text and `*` for one character, wherever a document is searched: Exception Pool, Offset Pool, Receivables Pending, the column filters of Manual Reco (which also find a part of a text without it), LG, RAF, Paid Seat, EMD, Reissue, Short / Over, and an Equals filter on a document in custom reports.

| Search | Finds |
|---|---|
| `28582%` | everything that starts with 28582 |
| `%345` | everything that ends with 345 |
| `%8212%` | everything that contains 8212 |
| `285821234*` | ten characters, the last one unknown |
| `%` | everything |

A ticket is found with and without its airline code. The Excel download of a screen holds what the search shows. In the Offset Pool the list shows the groups that hold the document, also when they were reopened. The original and reissued tickets of a match are added only when the whole number is entered.

**Document 360 does not take `%`**, because it reads every pool and register for what it finds. Write `*` for a character you do not know, at most two: `28582123*5` or `28582123**`. If several documents fit, they are listed with their open balance; click one to open it. This list covers the pools and registers, not the uploaded files. Bulk Lookup compares whole values, as before; use its "ends with" or "contains" there.

## Split an open line

In **Exception Pool > Split lines**, enter the Line ID, or click a Line ID in the pool and select **Split this line…**. Enter the parts or paste them from Excel (document and AED, or more columns). The parts must total the line exactly; **Put the rest in the last part** does the arithmetic. Up to 2,000 parts, each with its own Line ID. While every part is still open, **Undo the split** brings the line back: enter the Line ID of the line or of any part. **Latest splits** lists the last ones.

### Many lines from Excel

**Exception Pool > Split lines > Many lines from Excel** splits any number of rows at once (a list downloaded from the app has up to 50,000):

1. **Download the template**, with the open lines of a subnominal, month and account, or empty. Each line has its Line ID, document and AED, beside the cells for a part: document, invoice, entered value, **Part AED**, Sale / Refund and comment. Choose how many rows each line gets, one for each part; more can be copied below. **Left to allot** counts what is still missing.
2. **Fill it in.** The parts of a line must add up to it, or leave one part without an amount: it gets the rest. The parts of a negative line can be typed without the minus.
3. **Load the filled template**, or paste its cells with their headings. The check shows every split, and the rows it cannot use with the reason. What the parts of a line leave over can stay as an open line. Nothing is split before you confirm.

A list is split as one step. **Undo the splits of this list**, under **Latest splits**, brings back every line whose parts are all still open.

## Comments, final remarks and notes for many lines

**Exception Pool > Comments and notes > Many lines from Excel** works in the same three steps. **Download the template** gives every open line with its present texts, and yellow cells beside them for the new comment, final remark and notes; final remarks have a drop-down. An empty template can be downloaded too.

Any other Excel or CSV file, or cells pasted from Excel, can be loaded as well. It needs a Line ID, document or invoice, and one or more of Comment, Final remarks and Notes; the columns are recognised by their headings and can be changed. Files with the earlier heading **Remarks** still load. Choose whether to replace a text, add after it, or fill only empty ones. An empty cell changes nothing and `[CLEAR]` removes the text. Final remarks takes only the texts of its list. The check shows every change, and the rows it cannot use with the reason; nothing is saved before you confirm.

## Reopen offset cases

In **Offset Pool**, tick groups or enter their codes (`000001, 000004/G002`; a code without a group means all its groups), select **Check**, enter a reason and confirm. The lines are open again and an Exchange Impact line of the group is reversed. The list shows what was reopened, and the history keeps the offset, the reason and who did it.

## Document 360

**Document 360** (also a click on any document number) shows everything the system holds about a ticket, document, invoice, OF DOC, Line ID, EMD or reconciliation group:

- its original and reissued tickets, and the previous and next number when they have data too;
- open, offset and split lines in every subnominal, reconciliations, reopenings and changes of the notes;
- LG, RAF, Paid Seat, EMD, Reissue, Short / Over and CCD lines, with the totals of each ticket: EMD and Paid Seat in FC (of Paid Seat only the accepted refunds), the others in AED;
- the lines of the uploaded OF, SLP, CCD and Exchange IT files, when **Also look inside the uploaded files** is ticked;
- the months in the archive, when **Look in the archive too** is ticked.

A ticket is found with or without its three-digit airline code. **PDF report** and **Excel report** save the result. The PDF shows Western characters only; use Excel for other scripts.

## Conjunction tickets and tickets in several subnominals

**Exception Pool > Checks** has two checks. Both read open lines only:

- **Open in more than one subnominal**: a ticket, together with its original and reissued tickets, has open lines in two or more subnominals. Tickets that net to zero come first: one side was probably booked to the wrong subnominal. The app does not offset across subnominals; correct it in OF.
- **Conjunction tickets**: a ticket and the next number are both open, with opposite signs. They may share one exception. The AED and the FC of each ticket and of both are shown; when their currencies differ, each amount says its own.

**Reconciliation > Match by: Conjunction tickets** proposes the pairs of one subnominal that are within the tolerance together and not alone. They are never matched automatically, because consecutive numbers can also be two travellers. As with one document, a Sale is not proposed with a Refund; use **Manual Reco** for that, filter by the document and tick the option to show its conjunction tickets.

## One AED amount

Exports and screens have one AED column. It is the accounted AED with its sign, called "signed AED" before. The gross AED column and totals are gone.

# Look, uploads, exchange rates, exports and storage

## Themes

The palette at the top right, or **Settings > Appearance**, changes the theme and the page style (see [the newest section](#themes-page-styles-and-motion)). The choice is saved for this PC only. On a slow or remote connection, untick **Glass blur and motion**.

In a window that is too narrow for a list, its less important columns move into **View details**, so that amounts and dates stay in one piece.

The menu is grouped by task and can be reduced to icons. The magnifier in the top bar, or **Ctrl K**, opens a search that goes to any screen or starts an upload.

## Overview

- The totals at the top show the open exceptions and what is waiting for you.
- **Open balance by month** is a chart of the open AED by accounting month, the latest 12 months one by one. Point at a month for its figures, select it to see its lines, or open **Show the figures** for the table.
- **Subnominals** has one row for each: last month closed, open lines and AED, the oldest open month, receivables pending, proposals to review and differences to post. **Behind** means that its last month is earlier than the latest month closed for any active subnominal. Select a subnominal to see its lines.

## Load the files of a month together

**Input Centre > Load files** (also in **Ctrl K**) takes any files at once: OF, SLP, CCD4009, Exchange IT, LG, RAF, Paid Seat, EMD, Reissue and exchange rates. Each file is recognised by its headings, not by its name. An SLP3209 file is taken as SLP, LG or RAF by the accounts in its lines. The next window lists every file with its type, its month and, for a source, its subnominal. Correct what is wrong, untick what you do not want, then select **Load**.

- The month comes from the file's content or its name (`LG_SEP-26.txt`, `RAF 2026-09.txt`). When neither says it, the month of the other files is proposed. Always check it.
- Each file is loaded on its own: one that is refused shows its reason and does not stop the others. Any number of files can be picked at once.
- A file whose headings are not known can still be loaded: choose its type.
- The register screens have their own **Load** button for one kind of file. The earlier form, with All, Include and Exclude, is under **Register a source by hand** in Input Centre.

**EMD and Paid Seat.** What the files look like and what is kept of them is described under "The EMD file and the Paid Seat file". Both are for information: they are shown in Document 360, Bulk Lookup, custom reports and the register values, and nothing is posted from them.

## Correct a loaded file, export a register

LG Pool, RAF Pool, Paid Seat, EMD, Reissue Pool and Exchange Rates each list their **Loaded files**. Users with the upload right can:

- **Month:** move a file and all its rows to the right month.
- **Remove:** take a file out of the register. LG, RAF and EMD keep a line that several files repeat only once, with the first file. If that file is removed, the later files are read again from their stored originals, so nothing they hold is lost.

Both ask for a reason and are listed under **Corrections made** with the user and time. The original file is always kept. A file in the archive has to be brought back first. **Export to Excel** saves the rows for the ticket, month or currency on the screen, or the whole register.

## Exchange rates

Load a workbook or CSV with **Currency**, **Rate** (AED for one unit) and **Month**; without a Month column, choose the month in the upload window. Loading a rate again replaces the earlier one for later generations.

### Which rate a generation uses

CCD invoices in a foreign currency are converted to AED. What the result differs from the AED booked in OF is the exchange difference. Two ticks under **Generate Exceptions** say which rate is used:

| Tick | Rate |
|---|---|
| **Use the uploaded exchange rates for every invoice** | The uploaded rate of the month of the invoice, or else of the accounting month. The OF rate only where no rate is uploaded; Issues says for how many invoices |
| **Use the uploaded exchange rates only where there is an exchange difference** (ticked at the start) | The OF rate. Where it does not give the AED booked in OF, or is missing, invalid or conflicting, the uploaded rates of both months are tried, and the nearest one is used if it comes nearer than the OF rate |
| None | The OF rate for every invoice, also where a difference is left |

The choice is kept for this PC.

**Exchange difference** in the result compares the three: the AED each one gives for the whole run, how many invoices differ, and which is the lowest. **Generate again with this** makes the draft the other way. Below it are the same figures by currency and the invoices with their OF rate, uploaded rate and both differences, the largest first. It also names the currencies and months without an uploaded rate. The Excel export has two sheets for it, **Exchange by currency** and **Exchange differences**, with every invoice.

- Each line of a draft has its rate and a **Rate source**. Notes about rates in Issues do not block a release.
- A cent here and there is rounding: each document is rounded on its own. It counts in the difference, but not as an invoice that differs.
- What is left can be released as Exchange Impact, within the limit an administrator sets under **Admin panel > Limits**.

A draft that used a rate from the file cannot be released after that rate was corrected or removed: the app names the currency and month and asks you to generate again.

## Excel exports

Every workbook opens on a **Report** page: what it covers, when and by whom it was saved, and each sheet with its rows and AED total. **Settings > Appearance** has seven styles, saved for this PC: Executive Navy, Pearl Indigo, Titanium, Graphite & Gold, Emerald, Rose Copper and Plain (no colours or Report page). The ageing report has a chart of the gross open AED by age. Data sheets still have their headings in row 1 with the same names as before, so filters, pivots and the annotation and opening templates work as they did.

## Storage

The first start upgrades the data folder once, after a backup. Only the columns a screen, report or match uses are kept:

| Stored data | How it is kept |
|---|---|
| LG, RAF, EMD, Paid Seat, Reissue and CCD lines | Once, in compact files in `lines` (see the first section); without the copy of all source columns, File Name and per-line file details of earlier versions |
| Closed lines of the Offset Pool | In compact files in `lines\closed` when there are many |
| Computed register values | In compact files in `lines\register_value`, one set for each subnominal: 9 MB for 480,000 documents |
| Exception Pool, Short / Over, and what users enter | In the databases, without unused columns and duplicate indexes |
| Opening changes | One compressed copy of the earlier lines per change |
| Uploaded originals, generated runs | Complete, compressed |

The original files stay archived, so a removed column can be read again from its file. For a local folder, `17029-storage-<time>.txt` beside the databases says what the upgrade changed.

**Settings > Storage** (administrators) shows what takes space and how much of it is in the archive, compresses files left over from earlier versions, removes drafts that were never released, and removes the copies the app made before a one-time upgrade once they are old enough. A released month always keeps its run.

**All PCs must use this version.** Earlier versions cannot read a folder once it is upgraded. For a shared folder, close the app on every PC, start this version on one of them, wait for it to finish, then update the others.

# Bulk Lookup

**What it does.** Check thousands of documents, tickets, amounts or any other values against a table in one go, then export the result to Excel. Open **Bulk Lookup** from the Overview (it sits next to Reports). Nothing in the workspace is changed: the databases are opened read-only.

**1. Values to look up.** Choose an Excel workbook (.xlsx, first sheet, or pick another sheet) or a CSV / text file whose first row holds the column names. Or paste cells copied from Excel; a single column without a heading also works (untick "First row holds the column names"). A list can have any number of rows, and up to 250 columns. Long document numbers that Excel keeps as numbers are read back as whole numbers, so 1762858263650 stays 1762858263650.

**2. Table to look in.**
- Pools: Exception Pool, Offset Pool, pool lines in any state, Opening breakup.
- Registers: LG Pool lines, RAF Pool lines, Reissue register, Paid Seat reference rows, Short / Over open lines, Paid Seat files.
- Inputs: CCD indexed invoice lines, registered source files.
- Reconciliation groups, group reversals and reversed members; subnominals, monthly releases and opening controls.

**3. Match rules.** A value is found when **any** rule matches (OR). Inside a rule, **all** conditions must match (AND). Each condition compares a field of the table with a column of your list, or with a typed value:

| Comparison | Matches when |
|---|---|
| is the same as | the text is equal, ignoring upper/lower case and spaces at either end |
| is the same document or ticket as | equal after removing spaces, dashes, slashes and leading zeros (176-1234567890 = 1761234567890 = 0001761234567890) |
| ends with the same last characters as | the last 10 characters (or the number you set) are equal, after removing spaces, dashes and slashes |
| is exactly | equal character for character |
| is the same amount as / either sign | equal to 2 decimals; 1,250.5 = 1250.50 and (100) = -100; "either sign" also matches 100 with -100 |
| is within the tolerance of | the amounts differ by at most the tolerance |
| contains | the field contains the value anywhere |
| is different from, is at least, is at most | compared as amounts when both are numbers, otherwise as text (2026-01 is before 2026-02) |
| is blank | the field is empty |

Each rule needs at least one of the first five comparisons with a column of your list; those are indexed, which is what makes thousands of values quick (20,000 values against 800,000 pool lines take about 2 seconds). The other comparisons, and comparisons with a typed value (for example Currency is the same as USD), narrow the matches. Example: Rule 1 "Document is the same document or ticket as column Doc no"; OR Rule 2 "Accounted AED is the same amount, either sign, as column Amount AND State is the same as offset".

**4. Columns to show.** Tick the table's columns to return and the columns of your list to keep. Choose **Show every matching line** (one row per match) or **Show the first match and the number of matches** (one row per value), and whether values that were not found are included.

**Result and export.** Every result row starts with the row number in your list, your columns, **Result** (Found, Not found, or Blank value when the compared columns were empty) and **Matching lines**; with several rules, **Matched by** names the first rule that found the line. The screen shows the first 200 rows; **Export to Excel** writes all of them (up to 500,000 matching lines) with three sheets: Lookup result, Not found, and Lookup basis (the table, the rules in words, who ran it and when, and the counts). Values from your list stay text in the export, so document numbers keep their digits.

**Saved setups.** Give a setup a name and choose **Save setup** to keep the table, rules and columns for your Windows account; choose it again from **Saved setups** with the next list. A rule that names a column your new list does not have says so when you run it.

# Shared data in small files, input lines loaded when needed

**What changes.** No file the app writes to the shared folder is larger than 32 MB, and a PC no longer downloads every CCD and LG/RAF line when it joins.
- **Full copies** (`snap`) are cut into parts of at most 32 MB, each named by its checksum. A download checks every part, fetches a part again when the connection drops (up to 3 times) and keeps the parts it already has if it is interrupted, so the next start continues where it stopped. A new full copy does not copy parts that did not change. A change file over 32 MB (a very large save) is cut into parts the same way.
- **Register lines** (LG, RAF, EMD, Paid Seat, Reissue and CCD) are Parquet files in `lines\<table>`, on each PC and on the share: one or more files per upload, sorted by ticket, named by their checksum and never changed. The table `line_file` lists which files hold the lines of which upload. The files are written once by the PC that loaded the upload; they are not in change files or full copies. Closed lines of the Offset Pool are kept the same way in `lines\closed`, written by the PC that reconciled them.
- **Each PC** keeps the Exception Pool and the other small tables. Line files are copied the first time a screen needs them, only those of the uploads it needs. Files not used for 30 days, or beyond 1 GB, are dropped again in the background (never ones used in the last day) and copied again when needed, so the local copy does not keep growing.
- Joining is now quick: the first start downloads the pool and the other small tables, not the lines.
- The generation index of CCD files (`gen_ccd`) is no longer copied between PCs: each PC builds it from the CCD original when it generates, as it did before sharing.
- A backup of a shared workspace still holds every line: lines this PC has not loaded are added to the backup from the shared folder.
- Users & locks shows how many line files this PC holds and their size.

**From the previous build.** A shared folder set up with the previous build (whole database copies, such as the 762 MB file in `snap\inputs`) is converted the first time an administrator starts this build: close the app on every other PC first. The app brings its copy of the shared data up to date (or downloads it), shares it again in the new format with every change made since sharing, and moves the old `log`, `snap` and `17029-shared.json` into a folder named `.previous-version-<date>` in the shared folder. Uploaded originals and generation runs stay where they are. Delete the `.previous-version-...` folder once everything works. If another PC still has the app open, or the user is not an administrator, nothing is changed and the app says why. Every PC then needs this build.

# Shared data on the network drive (phase 4)

**What changes.** Several PCs can now work on one workspace. Everyone who uses the same shared folder sees the same uploads, generation runs, Exception Pool, reconciliations, settings, users and reports. A save on one PC reaches the others within a few seconds.

**How it works.** SQLite files are still never opened on the network drive, because they can be damaged there when the connection drops or two PCs write at once. Instead:
- The shared folder holds the uploaded originals (`objects`), generation runs (`exception-runs`), receivables files (`receivables-input`), the lock files (`coord`) and the data itself, as numbered change files (`log`), full copies (`snap`) and input lines (`lines`). Files in `log`, `snap` and `lines` are written once and never changed, and none is larger than 32 MB (uploads themselves are limited to 150 MB).
- The shared folder always holds the complete, current data: every save is written there first, and nothing is kept only on a PC.
- Each PC keeps one working copy of the databases in `%LOCALAPPDATA%\Project17029\shared\<id>`. Screens read this copy, so they stay as fast as before. It is a cache: input lines are only in it while they are used (see above), other PCs' changes are applied to it in the background every few seconds, and if it is deleted the next start downloads it again. At each start the app removes working copies of other shared workspaces (for example from a test) and unfinished downloads, and the log file is capped at about 4 MB.
- Each save is written to the shared folder as the next numbered change file before it is kept on the PC. The file server refuses a second file with the same number, so if another PC saved first, nothing of this save is kept: the app catches up and repeats the operation by itself. Users do not see this unless other PCs keep saving for 90 seconds.
- Every PC applies the change files in number order, so all copies stay identical, row for row and ID for ID.
- A background job that saves several times (generation, uploads) takes the **Saving shared data** lock at its first save, so no other PC can save in between. Users & locks shows who holds it. A save on another PC waits up to 30 seconds, then says who is saving and what.

**Set it up.**
1. On the PC whose data you want to keep, an administrator opens **Settings > Data folder**, chooses **Browse for folder**, picks the network folder (for example `\\DXBDCFS02V1\groups$\Review\17029data`) and saves. The app tests the folder, then copies this PC's data there as the shared workspace. If the folder already holds other files (for example database files copied there by hand), the shared data goes into a new subfolder `Project17029-shared` and the other files are not touched. This PC's own data folder is left unchanged. Reopen the app.
2. On every other PC, choose the same network folder in **Settings > Data folder** and save, then reopen the app. The app finds the shared workspace (in the folder or its `Project17029-shared` subfolder). The first start downloads the small databases once (about 40 MB for the large test data in the first section), with a waiting page; line files follow when a screen needs them. Later starts only fetch new changes.
3. In **Admin panel > Staff**, add each person's Windows account to a group. The list is shared too.

The same can be done in two steps from **Users & locks**: set the shared folder there (Test folder, Save for this PC, reopen), then **Share this PC's data in the shared folder**. Both ways save the same setting. The databases are never opened on the network drive: a network folder chosen as the data folder always becomes the shared folder, and `--data-dir` still needs a local folder.

**Day to day.**
- **Users & locks > Shared data** shows the shared folder, this PC's version of each database and the last change from another PC. A screen shows other PCs' changes when it is opened or refreshed.
- If the shared folder cannot be reached, the app opens this PC's copy and shows a notice. You can view everything, but changes are paused until the folder is back. The app reconnects by itself.
- Every PC must run the same version of the app. The first start of a new version by an administrator marks the shared folder for it. A PC with an earlier version is then refused with a message, and an app that is still open there stops saving. An operator who starts the new version before that is asked to wait for an administrator.
- Every 300 versions, a PC saves full copies to `snap` so new PCs download less. An administrator can also choose **Save full copies now**.
- **Settings > Backup and restore** includes the files from the shared folder. A backup can be restored on a shared or a local workspace.
- To make a PC download its copy again, close the app and delete its folder under `%LOCALAPPDATA%\Project17029\shared`.
- The PC that shared its data keeps its old local data folder unchanged, as it was at the moment of sharing. It is no longer used; once the shared data has worked for a few days you can archive or delete it.
- **Test folder** (and saving a network folder in Settings > Data folder) waits up to 10 seconds for a test file that antivirus or backup software on the file server holds for a moment, as the app does in normal use. If a step stays refused, the message names the step and the Windows error, so IT can see exactly which right is missing.
- To stop using the shared data on a PC, choose **Use the data folder** in Users & locks and reopen the app. The PC goes back to its old local folder, which does not have the shared changes.

**Test the real share first.** Run this on two or three PCs at the same time:
`Project_17029_Desktop.exe --share-test "\\DXBDCFS02V1\groups$\Review\17029-sharetest" --clients 4 --seconds 120`
It checks that the folder refuses to overwrite a file on rename, then lets each client save as fast as it can. It prints PASS when no save was lost or doubled and every copy agrees. When all PCs have finished, run it once more on each PC with `--seconds 0`: every PC must print the same fingerprint. Delete the `share-test` folder afterwards.

**Phase gate: scenarios on three PCs.** Run these with the shared data, in addition to the lock scenarios below:

| # | Do this | Expect |
|---|---|---|
| 1 | A releases M164, B reconciles M692, C views both | All succeed; C sees both after refreshing, within 10 seconds |
| 7 | A (M164) and B (M692) save at the same moment | Both land, as consecutive versions |
| 8 | A and B clear the same line | Exactly one succeeds; the other is refused with the reason |
| 9 | A and B edit the same line's comment | The second save is refused and shows the newer text |
| 13 | End the app in Task Manager during a large upload | Nothing half-saved appears; leftover temporary files are removed after an hour |
| 15 | Delete a PC's folder under `%LOCALAPPDATA%\Project17029\shared` | The next start downloads the copy again |
| 16 | After the share test and a day of use, compare Reports on all three PCs | The totals by subnominal match |

**Design note.** The plan proposed Parquet files with a catalog for the shared data. This build keeps the same safety rules (no database on the share, files written once, an exclusive version number per save, refused late saves). It stores the shared data as change files replayed into each PC's private SQLite copy, so every screen and report works unchanged. The Parquet input lines of phase 2 stay a per-PC cache.

# Amounts with 2 decimals, Manual Reco tolerance and impact pool

**Two decimals everywhere.** Every amount is stored and shown with 2 decimals, rounded half up (2.345 becomes 2.35, -2.345 becomes -2.35).
- Uploads: OF, SLP, CCD, opening pools, Short / Over, Paid Seat and RAF/LG amounts are rounded as they are read. The uploaded files themselves are kept as supplied.
- Conversion: each converted CCD line is rounded after multiplying by the OF rate. Exchange rates are never rounded.
- Typed amounts (closing balance, tolerance) with more than 2 decimals are refused rather than rounded, so nothing typed changes silently.
- Screens and Excel exports show 2 decimals. Exchange rate columns and the Input File Review "Raw amount" column (the text as it appears in the source file) are the exceptions.
- Generation runs made before this version are refused at release (profile `shared-append-v5`): generate them again.

**One-time rounding of stored amounts.** The first time this version opens a data folder that holds amounts with more than 2 decimals, it shows "Updating amounts to 2 decimals" and:
1. saves a copy of each database it will change in `backups\before-2-decimals-<date-time>\`;
2. rounds every stored amount (rates are untouched); recomputes each offset group's and batch's difference from its rounded lines, and sets each open Exchange Impact line to the difference it represents; supersedes pending automatic proposals (generate them again);
3. writes `17029-two-decimals-<date-time>.txt` in the data folder, which lists what changed and each subnominal's open pool and unexplained difference before and after.
A data folder with nothing to round is only marked as done. The rounding runs once per data folder; restore the backup only if the result is not acceptable.

**Any number of lines.** A manual reconciliation has no limit of lines: **Select all … filtered lines** takes all that fit the filters. 300,000 lines are selected in 3 seconds, checked in 3 and offset in 13.

**Manual Reco tolerance.** Manual Reco has a **Tolerance AED** box: the largest net difference allowed for the selection, at most 2 decimals. Blank means AED 0.01. The maximum a user can enter is set by an administrator in **Admin panel > Limits** (default AED 1.00). Each change is kept with the account and reason. The Reconciliation screen is unchanged.

**Manual reco impact pool.** A manual reconciliation no longer posts an Exchange Impact line by itself. Its difference waits in the **Manual reco impact pool** on the Manual Reco screen. From there a user posts all waiting differences of the subnominal, or the selected ones, as **one** Exchange Impact line in the Exception Pool, with a reason (this takes the subnominal's write lock). If they net to zero, no line is needed.
- The Reports summary has a column **Manual reco impact waiting**, and the unexplained difference excludes it. The Exception Pool screen also shows the amount still waiting.
- Reversing a manual reconciliation whose difference is still waiting removes that difference from the pool. Once it has been posted, the reversal posts its own reversing line, as before.

**Data folder on a local drive.** The data folder (the databases) must be on a fixed local drive such as C:. A network, mapped (for example S:) or removable drive is refused: database files there can be damaged when the connection drops or two PCs write at once. To share data between PCs, choose the network folder in Settings > Data folder (see "Shared data on the network drive" above).
- The message now names the folder and the kind of drive found, and where a mapped drive letter or link leads.
- If the saved data folder cannot be used at launch (network or removable drive, missing folder, unreadable setting), the app no longer stops with an error box. It opens the default local folder (`%LOCALAPPDATA%\Project17029\data`) and shows a red notice explaining why; an administrator can then choose a local folder in Settings > Data folder. With an explicit `--data-dir`, the app shows the reason in a window instead.

Also fixed: Manual Reco preview always answered "Select 2 to 500 distinct lines" in the desktop app, because the page sends the selected lines as one comma-separated value. The bridge now turns it back into a list.

# Multi-user write locks (coordination phase)

This build adds the coordination part of the multi-user architecture plan: write locks per subnominal, heartbeats, takeover from a PC that stopped responding, requests for access and an audit of lock events. Data storage is unchanged: the workspace still uses its SQLite files, and the data folder must still be on a fixed local drive. Until data moves to the shared drive, the locks coordinate the apps that open the same workspace folder, for example several users signed in to one terminal server, or one user with two windows open. Moving data to the shared drive as Parquet with a catalog is a later phase. The lock test below checks your share for that phase now.

**What users see**
- **Users & locks** in the sidebar shows who has the app open, on which PC and screen, and which subnominals are locked. A red dot means a request is waiting or the lock folder cannot be reached.
- A write on a subnominal another app is using is refused with the holder's name, PC, activity and start time, for example "M164 is in use by corp\alice on PC-23 since 10:42 (Manual reconciliation)". Viewing, reports and exports are never blocked.
- **Request access** asks the holder, who can release now, in 5 minutes, or decline.
- Administrators can **force release** a lock, with a reason. The reason is shown to the holder and recorded.
- Manual Reco and Reconciliation previews keep their subnominal held while the screen is open. The hold ends on leaving the screen, after 20 minutes without input, or when the user agrees to a request.

**Which activities take which lock** (from the plan)
| Lock | Operations |
|---|---|
| One subnominal | Monthly release, receivables clearing, opening register, amend, reverse and delete, reconciliation proposals and approval, manual reconciliation, next month tagging, reissue recalculation, comments for many lines, splitting a line, reopening offsets, adding lines to a released month, break-up from CCD, subnominal status |
| Inputs | Upload, activate and remove inputs, Paid Seat, original tickets, LG/RAF references, archive |
| Short / Over | Short / Over preview and replacement |
| Configuration | Report relationships, Short / Over and LG/RAF settings |
| Settings | Staff, groups, features, data folder |
| None | Viewing, reports, exports, period pack, backup, exception generation drafts, CCD lookup, single-line comments (their revision check still applies) |

An activity that needs several subnominals takes them in name order, all or none.

**How it works.** Lock files live in `coord\` inside the data folder. Each lock number is a file created only if absent, so exactly one app can create it. The number never repeats and serves as the fencing number. Each running app rewrites `coord\presence\<session>.json` every 5 seconds. Another app treats it as stopped only when that heartbeat counter has not changed for 30 seconds on its own clock, so PC clock differences do not matter. A PC that returns after being taken over is told its lock is gone, and its next change there is refused while someone else holds the lock. A job that was already running finishes locally; refusing a late publish outright needs the shared catalog of a later phase. Lock events are written to `coord\audit\<month>\`.

**Test your shared drive before relying on it.** This is phase 0 of the plan. Create an empty folder on the share, then run this on two or three PCs at the same time:

```
Project_17029_Desktop.exe --coord-test \\server\share\17029-lock-test
```

Options: `--clients 12` sets the simulated users per PC; `--seconds 60` sets how long it runs. Each PC shows a PASSED or FAILED box and writes a report to `reports\` in that folder. The gate is no two holders at once, no lost or repeated update, and a crashed holder taken over within 60 seconds. Do not point the test at a live workspace.

**Not in this phase:** the data folder on a network path, Parquet storage, the shared catalog with publish-time fencing, and ID reservation. Those are phases 2 and 4 of the plan.

# Coordination finished (phase 3)

**Read-only banners.** A banner names the holder when a write screen's subnominal is locked by someone else. The same applies when Inputs, Short / Over, configuration or settings are locked. For example: "M164 is being changed by corp\alice on PC-23 since 10:42 (Manual reconciliation)." The banner follows the subnominal typed on the screen and offers **Request access**. It disappears when the lock is released.

**Fencing at every commit.** While a call or job holds locks, each database commit first checks that the locks are still held. The check runs in the data-access layer (`datastore.fenced`). If a lock was taken over or force-released, that change is rolled back and refused: "You no longer hold the lock on M164, so this change was not saved." This includes a job that was already running. If the lock folder cannot be reached, the lock cannot be confirmed, so the change is also refused. The check runs just before each commit; full publish-time fencing in shared storage comes with the catalog in phase 4.

**Shared folder for locks (network path allowed).** The data folder stays on a local drive and SQLite never moves to the share. Only the lock files can live in a shared folder, under `<shared folder>\coord`. To set it:
1. Open **Users & locks**. An administrator enters the folder, for example `\\server\share\Project17029`, and chooses **Test folder**.
2. The test proves what locks need: the folder refuses a second create of the same file, and it can replace a file in one step and read it back. It also reports the slowest step.
3. Choose **Save for this PC** and reopen the app. Set the same folder on every PC that should share locks.

For one launch, `--shared-folder FOLDER` overrides the setting, and **Use the data folder** goes back. OneDrive folders are refused. Lock files that stay busy for 10 seconds, or a folder that cannot be reached, give a plain message instead of a Windows error.

**What sharing locks means today.** Until phase 4 moves the pool to shared storage, each PC still has its own data. A shared lock folder lets you test the multi-user lock behaviour on real PCs, which is this phase's gate. It also keeps two people from changing the same subnominal at the same time.

**Phase gate: lease scenarios on three PCs.** Point three PCs at the same test share, then run these:

| # | Do this | Expect |
|---|---|---|
| 2 | A previews Manual Reco for M164; B opens Manual Reco and types M164 | B sees the banner naming A; B's commit is refused |
| 3 | B clicks Request access; A chooses Release now | B can continue within 10 seconds |
| 4 | Unplug A's network cable while A holds M164 | After 30 seconds B can take M164; when A reconnects, A's commit is refused and A is told |
| 5 | End A's app in Task Manager while it holds M164 | Same as 4 |
| 6 | Put A's laptop to sleep for 5 minutes mid-preview, B takes M164 | On waking, A's commit is refused |
| 10 | A leaves Manual Reco open for 20 minutes without input | The lock is released and appears in the lock events |
| 11 | Set B's clock 10 minutes fast | No false takeover |
| 12 | Open a lock file under `coord\leases` in another program that keeps it open | Retries for 10 seconds, then a clear message |

Also run `Project_17029_Desktop.exe --coord-test "\\server\share\Project17029-locktest"` on all three PCs at once (scenario 14 for locks). Scenarios 1, 7, 8, 9, 13, 15 and 16 need shared data and belong to phase 4.

# One data-access layer (phase 1)

Every workspace database is now opened through `datastore.py`. It owns the file names (`pilot.sqlite` for inputs, `exception_pool.sqlite` for the pool, `workspace-access.sqlite` for access), connection settings (busy-file wait, foreign keys, write-ahead log), attaching one database to another, read-only opening, backup snapshots and private scratch databases. Storage is still SQLite in the local data folder, and behaviour is unchanged. `test_datastore.py` fails if any other module opens or attaches a database itself, so later phases can change a dataset's storage in one place. The phase gate, all existing tests passing through the layer, is met.

**Measure your workspace (phase 0).** Close the app, copy the data folder, then run:

```
Project_17029_Desktop.exe --measure "D:\Copy of Project17029 data"
```

Every database is opened read-only. The report lists the following:
- file sizes, including write-ahead logs and unused space inside each file;
- rows and size per table, largest first;
- exception pool lines per subnominal;
- the precision of every amount column, checked against the planned DECIMAL(38, 10).

It is saved as `17029-measure-<time>.txt`, with a `.json` copy, in the measured folder. Share the text report to size the Parquet files and confirm the decimal format.

# Input lines in Parquet (phase 2)

Generation can now read OF, SLP and CCD lines from Parquet files through DuckDB, instead of re-reading every original file for every scope. **This route is off by default.** The app keeps using the SQLite route until the comparison below passes on your real data.

**How it works.** The first time a file is used, its lines are converted once into `inputs\of_lines`, `inputs\slp_lines` or `inputs\ccd_lines` in the data folder. Each file is named by its original's SHA-256. The conversion follows these rules:
- **Same lines, same text.** Lines come from the same parser, and amounts keep their exact source text.
- **Checked before use.** Every Parquet file is read back and compared line by line with the parse before it is used.
- **Fallback to the original.** A file that cannot be converted or checked is read from its original, as before.
- **Saved CCD index reused.** A CCD file already in the SQLite index (`gen_ccd`) is copied from that index, so generation matches exactly the lines it matched before.
- **Filters only narrow.** Generation still applies its own checks to every line it receives.

Originals in `objects\` are kept and still required. The CCD index table used by CCD lookup and reports (`ccd`) is unchanged in this phase.

**Phase gate: compare on your data.** Run this on the live folder or a copy. It does not change the workspace.

```
Project_17029_Desktop.exe --compare-generation "D:\Project17029 data" --subs M692,M164 --periods 2026-10
```

It copies `pilot.sqlite` to a temporary folder and generates the scopes through both routes. It then compares every summary, detail, issue and unmatched CCD row in order, plus AED totals per scope. The report says IDENTICAL or DIFFERENT, shows the first differences and gives the time each route took. It is saved as `17029-compare-<time>.txt` in the folder. Add `--allow-missing-slp-doc` to compare with that option on. The gate is IDENTICAL for a full month of M692 and M164.

**Use the Parquet route** only after the gate passes. Start the app with `--inputs parquet`, or set the environment variable `PROJECT17029_INPUTS=parquet`. Remove it to go back. The SQLite route and its index are kept as the fallback.

On a synthetic month, `test_inputs.py` checks that both routes write identical run files and identical source-use records. It covers these cases:
- cumulative CCD matches across months, and invoices paid in several lines;
- ambiguous owners, conflicting rates and repeated payments;
- SLP overlap, files from older versions, and a CCD file whose original was deleted after indexing.

The EXE is about 13 MB larger because it now includes DuckDB.

# Manual Reco selection

Use header filters and select all filtered lines across pages. Selected count, positive and negative Accounted AED, and net difference update above the table. Individual lines can still be deselected. A different subnominal or filter clears the selection. More than 500 matches are not selected; narrow the filters first. Existing Preview, reason, tolerance and confirmation checks still apply.

# Opening import update

Opening Currency cells may be blank. Entered Value may also be blank when not known. Accounted Value (AED) is required, and the signed opening total must tie exactly to the Independent OF Closing (AED). Do not fill a guessed currency. Use the editable opening amendment workbook to complete uncleared lines later. Currency-dependent Receivables splits still require verified currency and Entered Value.

The opening importer accepts up to 16 decimal places and 20 digits after redundant fractional zeros are removed, without rounding. The row-level error identifies the amount column. If workbook formulas contain precision residue, reconcile the actual values to the independent control; formatting the cells alone does not change stored values. Enter particularly precise amounts as text to preserve their exact digits. Existing OF feed precision and accounting controls are unchanged.

# Group references, Reissue Pool and report menu

- **Offset Pool:** click a reconciliation code to view all member lines. Enter the code plus the shown Group ID, for example `000001/G002`, to view or export only that group. Group IDs are local to the code; existing codes and line IDs stay valid. Old batches get stable group IDs when first accessed. A batch-level Exchange Impact is still one line, not one per group.
- **Reissue Pool:** browse or search the existing register by original or reissued ticket and optionally filter by coverage month. Upload monthly CSV/XLSX links using the existing template. Under **Computations** tick **Reissues** and your subnominals, and choose one accounting month if you want only that one. This writes only the Original Ticket display field for open or pending lines with a document. It uses the current register and clears a stale value if a match becomes ambiguous or cannot be resolved. It does not offset anything. Existing original-document exports and the original-ticket matching basis still resolve against the current register.
- **Reports:** open Period transactions and files, Reconciliation summary, Monthly by Final remarks or Open-item ageing separately. Document 360 replaces the document search. Offset history remains available in Offset Pool.
- **Verification:** 53 automated tests passed, plus the desktop self-test and JavaScript syntax check. Live Windows WebView2 rendering and the compiled EXE were not tested. The included PostgreSQL foundation remains separate, not a shared deployment. Back up the existing local workspace and run `Run_From_Source.cmd` from the extracted app folder.

## Supplied interface update

This release uses the supplied Project 17029 HTML layout and themes with the current desktop JavaScript and Python backend. It keeps the desktop connection guard, 10-character alphanumeric Line IDs and 6-character reconciliation codes; legacy IDs remain valid. CCD conversion uses the matched OF Currency Conv Rate.

On Windows, close the older app, back up the local data folder, extract this package into a new app folder, and start `Run_From_Source.cmd`. Do not open `index.html` directly. This update does not move or change existing data.

The sibling `Shared_Workspace_Staging` folder is the existing PostgreSQL foundation, not connected to this desktop app. Do not point the desktop SQLite workspace at a shared or sync-managed folder. In shared deployment the file archive can be shared; releases, pools, audit history and ID counters must use the central service/database. The deployment gate includes separate-PC tests: release M164, reconcile M692, and view both concurrently; reject a second attempt to clear one line. Windows WebView2 rendering and live PostgreSQL workflows were not tested in this update.

# Short serial IDs

New pool rows receive a ten-character alphanumeric Line ID: L plus nine base-36 characters (for example L000000001, then L000000002). Numeric and older UUID-style IDs already issued remain valid. Existing counters continue without resetting. IDs are stored and exported as text. New posted reconciliations receive one six-character uppercase base-36 code per batch, shared by its member lines and any net impact. Existing IDs and internal traceability records do not change. Existing annotation sheets remain valid subject to the normal revision checks. Enter either a new code or a full legacy code in the detail report.

The registry is a table in exception_pool.sqlite, not a separate file. SQLite serializes writers to the same local database (up to 15 seconds busy wait). Each counter advances in the same transaction as the posted records. A failed transaction does not issue an ID. The all-zero value is reserved for each format. Exhaustion fails safely and does not wrap. These IDs are unique within one workspace, not across independent copies. Do not put the live SQLite database on a network share or synced folder. For multi-machine production, put the single authoritative registry in the same central transactional database as the pool. Treat restored backups as read-only copies unless a controlled cutover preserves the last-issued values; otherwise a restored earlier counter can overlap with IDs issued after the backup.

# Desktop connection hotfix

Launch Run_From_Source.cmd from the extracted folder or rebuild and launch the Windows EXE. Opening index.html directly cannot connect to the Python workspace. The UI now waits briefly for the desktop bridge and shows launch guidance if unavailable. Use the same data folder and close the prior instance before upgrading. If the message persists in the desktop window, note which launcher you used and check desktop.log in the workspace.

# Release, Reports and Workspace update

- **Generate Exceptions:** choose inclusive From and To accounting months. For one month, use the same value in both. After generation, Add to Exception Pool lists the months that can be added with their OF balance (see **OF Balances in one place**). Tick one or several, and select a treatment where a month has a variance within the limit. The existing release gates remain; this posts locally, not to OF.
- **Opening & Subnominals:** a separate Home and sidebar module for opening template, registration, replacement, deletion, and Active/Inactive status. Existing dependency and role checks remain.
- **Reports > Period transactions and files:** original accounting month, optional subnominal (blank = all), and current state. View or export all matching pool transactions. Actual offset date is separate. This is a current-state view, not a historical as-of snapshot or a complete raw GL extract. The administrator's Download all period files ZIP includes the transaction workbook, registered native source files for the declared coverage, retained versions, and selected-month generation outputs. The manifest lists scope, status and any missing archived objects. Original multi-period sources are not cut into smaller files. Treat them as confidential.
- **Offset Pool > Document details by reconciliation code:** enter the six-character code or full legacy code from the Offset Pool. View or export member document lines plus reconciliation metadata. Pool workbooks and document detail include Original Document if resolvable via Original Tickets; the actual Document Number is not replaced.
- **Settings > Appearance:** System, Light, Dark and High Contrast persist locally. **Settings > Backup:** the administrator can save a workspace ZIP outside the active data folder. The ZIP is not encrypted. To restore, see **Backup and restore** at the top.
- **Short / Over Collection** joins RAF and LG as an icon-marked placeholder. No upload, processing, or accounting action is enabled there.

# Project 17029: Scoped inputs, manual reconciliation and reports

## Select all proposals

In Reconciliation, enter one active subnominal and use **Select all proposals** under Pending proposals. This previews the count and signed AED difference across every page. Select the residual treatment, enter one approval reason and choose **Accept and move to Offset Pool**. Clear selection to cancel. The app validates permissions, proposal state and member lines before the whole batch commits. A changed queue or a stale proposal blocks the entire batch. Approval uses one MAN reconciliation code, with one net nonzero Exchange Impact line if requested. No live records were changed by this source update. The regression suite passed 42 tests, including a 105-proposal approval and stale queue rejection.

## Start here

1. Close the old app and back up the entire workspace folder. Extract this source kit to a new application folder and run `Run_From_Source.cmd`. In Settings, select your existing local data folder if needed and restart.
2. **Opening & Subnominals:** enter a code, choose Active or Inactive, and give a reason. A newly defined subnominal still needs an opening pool before its first release. Inactive subnominals remain read-only.
3. **Input Centre:** select a role, choose coverage and scope, then pick one or more same-role files. For OF and Exchange IT, enter comma-separated periods (e.g. `2026-09,2026-10`) and choose All, Include or Exclude. For example, Exchange IT with Exclude `M164` is skipped for M164 but eligible for other subnominals. OF and Exchange IT generation selects source rows for the requested period and subnominal. CCD is shared: use the native `.dlt`, one official coverage month per file, independent of Process Date. Register each SLP file against one subnominal and one period.
4. **Remove or replace:** use the file ID and a reason. A file used by exception generation is protected. Removal keeps the archive and audit entry. To replace an unused file, select its ID and upload a valid file of identical role, scope and periods. For a CCD file that was issued again, use **CCD difference**: it also works for a file that a run has used. The old input remains active if validation fails. Byte duplicates and overlapping official versions cannot be forced through. Allow a distinct SLP part only when justified; generation blocks exact repeated rows across those parts.
5. **Manual Reconciliation:** specify one active, permitted subnominal. Use the column-header filters, select 2 to 500 open lines, preview the signed difference, then enter the reason and confirm. The current absolute manual tolerance is AED 0.01 inclusive, not the AED 10 monthly release limit. A nonzero difference produces one local Exchange Impact line under the MAN code; a zero difference produces none. Nothing posts to OF.
6. **Reports:** choose standard or detailed calendar ageing. Detailed splits the first three months into up to 1, over 1 to 2, and over 2 to 3 months. Monthly by Final remarks groups current open and pending lines by subnominal, accounting period and Final remarks; it is included in Excel export. To keep it as on a date, use **Saved as on a date**.
7. **Overview** shows the monthly steps, the open balance and the state of each subnominal. The menu on the left lists every screen.

Validation: 40 Python tests passed, along with the desktop source self-test and JavaScript syntax check. This is a local source release; the Windows EXE, live WebView2 layout and production concurrency were not validated.

## Previous operating notes

# Project 17029 | Exception generation desktop

Use the first workflow: **Input Centre > Generate Exceptions > Export to Excel**. The former prepared-query Append page has been removed. Diagnostics are separate sidebar pages, not required steps. The embedded HTML uses Windows WebView2 via pywebview, not Chrome. Window size and rows per page are remembered. No UAT module is included.

## Start on Windows

Extract the ZIP. Install Python 3.12 x64 and ensure Microsoft Edge WebView2 Runtime is available. Double-click `Run_From_Source.cmd`, or use `Build_Windows_EXE.cmd` to build `dist\Project_17029_Desktop.exe`. This ZIP contains source and build scripts, not a compiled Windows executable. The EXE defaults to `%LOCALAPPDATA%\Project17029\data`; the source launcher uses `uat-data` inside the project folder (an existing data-folder name, not a UAT screen). To reuse your uploads, back up the previous data folder and use the same data directory; do not copy only the manifest. Finance data is not bundled.

## Generate from originals

1. In **Input Centre**, select a role, choose its declared accounting coverage month, and store the original file. Upload the monthly files for each selected month. Register historical CCD in its own coverage month, independently of the month to be generated.

   | Role | Original | Coverage and mapping |
   | --- | --- | --- |
   | OF | Tab-delimited `.tsv` or `.txt` | GL dump with financial period, `Nominal`, `Sub Nominal`, `Invoice Number`, `Invoice Date`, `Document Seq Name`, `Document Number`, `Reconciliation Code`, `Accounted Value`, and `Entered Value`. Upload a combined 17029 OF extract if running multiple subnominals together. |
   | SLP | Pipe-delimited SLP3209 `.txt` or `.dlt` | Register each monthly extract. Multiple intended files are combined. Account Code isolates each subnominal. Avoid uploading overlapping SLP extracts. |
   | CCD | Native pipe-delimited CCD4009 `.dlt` | **Official** for generation, together with the CCD differences loaded on it. Interim takes part only when you tick that solution under **What can be done**. Out-of-month Process Date is audited, not used to reassign coverage. No rename or CSV is required. |
   | Exchange IT | `.xlsx` | Any sheet with `PROTYP`, `DOCNUM`, `EXCAMT`, `ACCCOD`, `FTNDAT`. The draft profile uses exact account and selected `FTNDAT` month, not the historical hard-coded date range. |

2. If a role other than SLP has revised files for a period, choose the intended official version by file ID in the **Registered files** section. Archive copies are retained. The diagnostic pages are separate and do not use this generation-only selection.
3. Open **Generate Exceptions**. Enter one or more subnominals and months separated by commas, e.g. `M692` and `2026-09, 2026-10`. Each selected subnominal runs separately for each selected month. Run scopes do not update the latest released period. Check **Run Summary**, **Issues** and document detail.
4. Click **Export to Excel** after generation. The workbook includes all generated rows, not just the preview, plus the OF control and issues. A blocked scope can be exported **for investigation only**. The workbook preserves identifiers as text and splits large result sets into additional sheets rather than truncating at Excel's 1,048,576-row limit. Decimal values are used for the in-app tie-out; Excel amount cells are numeric and subject to Excel precision.

## Shared generation rules

All subnominals use `shared-append-v4`; any old `exception-profiles.json` is ignored. The common procedure derives SLP, CCD, Exchange IT, Manual invoice and Spreadsheet rows, plus a separately preserved OF Receivables branch. Spreadsheet rows are not duplicated in Manual invoice. SLP excludes PGE Invoice and PGE Exchange Rate JV. CCD invoice candidates retain the official CCD lookup order: current, previous, next, then older, and finally any additional registered subsequent months in chronological order. The file of a month counts together with the differences loaded on it. A draft run is blocked on unresolved required inputs, unsafe allocations or OF tie-out differences.

OF Receivables with Document Seq Name beginning RAP are routed to official CCD. CCD Invoice/Credit Note is normalized to the OF Invoice Number format (e.g. 395099/26-27 to 3950992627R); match in the same billing currency and require the signed billed total to tie to OF Entered Value. Other Receivables postings are retained exactly once. The Document Number in generated detail is blank; Invoice Number and OF DOC are separate. Original signed Entered and Accounted Values are preserved. No Receivables workbook is read or required during generation. Rerun older drafts with this version before release.

## Exception Pool: opening and release

Use the Exception Pool sidebar. First register the independently verified opening pool for each subnominal, with its cutover month and OF closing balance. The **Download Excel template** button copies any details already typed in the form into the Setup sheet; unknown values stay blank. Complete the subnominal, cutover month and independent OF closing there. Put one still-open exception per row in Opening Items, keeping identifiers as text. Available columns are Document Number, Invoice Number, OF DOC, Currency, Entered Value, Accounted Value (AED), Branch and optional OF GL Date. Paste values, not formulas. Choose **Upload and preview opening file** to populate the app form and see the row count, total and variance. If anything differs, correct the workbook and upload again. Only **Register opening pool** writes to the local pool; the opening must tie exactly, even though monthly release has a separate AED 10 variance rule. For example, a 2026-08 opening makes 2026-09 the first release period.

The legacy UTF-8 CSV is also accepted with manual setup entry and these columns, in any order:

```csv
Document Number,Invoice Number,OF DOC,Currency,Entered Value,Accounted Value (AED),Branch
```

Only a genuinely zero opening can use a header-only CSV. Opening invoice-level Receivables are marked with `Receivables` in Branch and a blank Document Number. To release, load the OF balance of the month under **OF Balances** and tick the month (see above). Only the next consecutive scope can release and the independent closing check still applies. Exact tie is the default. If the only issue is an OF variance up to the limit in **Admin panel > Limits** (AED 10.00 at the start), choose to accept with a signed balancing Exchange Impact line or without a line and enter a reason. Both decisions save the run, signed difference, treatment, reason, local account and timestamp. No-line acceptance retains the variance in the pool view; it is not an exact tie. No posting is made to OF. Draft Excel exports remain unchanged by release or splitting.

## Receivables Pending Clearing

Filter released invoice-level lines by subnominal and period. The page shows the invoice/credit note, OF DOC, billing currency, entered and AED values, the source and why the posting remains pending. Choose the breakup workbook and click **Run Receivables Clearing**. Blank filters apply to all released pending lines. The app archives the selected file and attempts the split only when run explicitly.

Use `.xlsx`, first row headers in `Sheet1`, or the active sheet if there is no `Sheet1`: `Invoice/Credit Note`, `Billing Currency`, `Document Number`, `Billed Amount` and, for non-AED invoices, `Accounted Value (AED)`. Use the exact invoice reference (case and surrounding spaces are ignored); preserve identifiers as text. Supply one row per document. A column **Order code** is optional (see above). Accepted document forms are 10 digits, 13 digits, or 3 digits followed by a hyphen and 10 digits; the pool uses the 10-digit ticket. For AED, signed billed amounts serve as AED when no separate amount is supplied. Do not assume that a grouped list of several documents against one amount is a usable breakup.

An invoice must have one unambiguous pool posting and its signed billed and accounted totals must each match the original exactly. The workbook makes no partial split, guessed sign, assumed FX rate, or pro rata allocation; **Split** on the screen can give an invoice only some of its documents. Unsplit invoices retain the whole original amount. On success the original is superseded (not deleted); the resulting open lines link back to it and to the archived workbook. This changes document detail only, not the pool balance. No offset, Exchange Impact or OF posting is created.

## Verification and limits

Run `python -m unittest -v` and `python desktop.py --self-test` from the project folder. Synthetic tests cover common rules across subnominals, Excel export, unapportioned Receivables release, rejection of partial/combined/missing-AED allocations, exact split and repeat protection. The desktop package is local only; it does not yet implement shared permissions, concurrent multiuser operation or production-scale validation. A real-month OF/Append comparison and a Windows WebView2 run are required before operational use. The supplied ZIP is source plus build scripts, not a compiled EXE.

OF GL Date is carried into draft detail, Excel export and released rows when linked to OF. For CCD with more than one contributing OF GL date, all distinct dates are retained; SLP dates are shown on a unique feeder/date match. Exch docs-IT lines take the date by their Feeder Ref No., and a line OF gives no date for shows the last day of its month (version 2026.12.17).

## CCD conversion and unresolved OF lines

For a complete invoice match, calculate AED as the signed CCD Billed Amount multiplied by OF Currency Conv Rate for that invoice and billing currency. The consolidated rate workbook is no longer required or used. Use Decimal and retain the source precision. Missing or nonpositive foreign rates or conflicting rates across contributing OF rows block the affected invoice; no fallback or averaging. If AED is already the billing currency, an omitted rate is treated as 1, and any supplied non-unit rate is flagged. The generated Excel export separates CCD charge currency from billing currency and shows the rate applied. Posted OF Accounted Value is still the control; rate use does not guarantee a zero difference.

**Generate Exceptions > Unmatched CCD** shows the OF file and line, OF DOC and GL date, invoice, entered/AED amount, raw rate, invoice expected amount, unique signed CCD billed evidence and remaining amount, plus which coverage months were available and checked. Invoice totals repeat for each contributing OF row and should not be summed across repeated rows. The Excel export contains the full list; the in-app preview shows the first 200. Add the original official CCD4009 .dlt under its own coverage month, or load a **CCD difference** when the file of that month was issued again, then rerun the original OF month. Interim CCD is used only when you tick it. An invoice that does not agree is left out as a whole unless you tick **Take the CCD lines of an invoice that does not agree**; its difference then waits as one line and is never taken for an exchange difference. Released periods are not silently modified by these reruns.

## Change an existing opening pool

Open **Setup > Opening & Subnominals**, choose the subnominal, tab **Opening**, and open **Replace or delete it**. **Edit opening in Excel** downloads the saved opening rows and loads the replacement form. Edit the workbook, upload and preview it, enter a reason, then choose **Replace opening pool**. It replaces the complete opening, not just changed rows; the subnominal must remain the same and the signed rows must tie exactly to the independent OF closing balance.

**Delete opening** requires a reason and the subnominal typed exactly. It removes the active local opening so you can register it again. Before either action, the app checks for downstream monthly releases, reconciliation activity, or an inactive scope. The database retains the previous opening rows and records the reason, local OS account and timestamp. This is an audit record, not an in-app restore control. No OF posting or upstream input is altered. Back up the existing data folder before upgrading.

## Reconciliation and Offset Pool

1. Back up and reuse the same complete data directory when upgrading. In **Exception Pool**, select the subnominal and/or period, then select **Download Exception Pool (.xlsx)**. Blank filters export all matching open and pending lines. Export includes separate tabs for monthly no-line variances (by period) and offset no-line differences (by subnominal and actual offset date, not source period). Original references retain their leading zeros. Exports include all matches, not just the current screen page.
2. In **Reconciliation**, enter one active subnominal, an absolute AED tolerance (default AED 0.01, inclusive), and an automatic residual treatment. The run automatically offsets eligible groups within one document and one subnominal: Sale with Sale or Refund with Refund. The rule uses the signed sum of Accounted AED and requires both a positive and a negative row. It looks at complete same-type groups, not a combinatorial subset, and does not match a Sale to a Refund. Blank document references, pending Receivables and unclassified records do not auto-offset. This tolerance is separate from the monthly release variance of AED 10.
3. After same-type groups are handled, the app lists qualifying same-document Sale-or-Refund groups involving Others, Spreadsheet, Receivables or Manual. It keeps these lines open until acceptance; it does not choose between competing Sale and Refund components. Review the member lines and signed difference, choose a treatment, enter the reason, and select **Accept and move to Offset Pool**. A rerun replaces the pending list; completed groups remain. If the members are no longer open, approval is blocked. This update does not introduce a cross-document manual workflow.
4. In **Offset Pool**, view the reconciliation ID, original signed residual, actual local offset date, tolerance, treatment and unrepresented amount. `AUTO-` IDs identify automatic groups; `MAN-` IDs identify accepted proposals. Filter by subnominal, accounting month (**Period**), and document or invoice. Download the workbook for both the group and original item details; with a period it holds the groups that have a line of that month. Nothing posts to OF.

### Residual example

If the group contains +AED 100.00 and -AED 99.99, the signed difference is +AED 0.01. **With Exchange Impact** leaves a linked +AED 0.01 line in the Exception Pool so the balance is preserved. **Without Exchange Impact** records +AED 0.01 not represented in the pool; the visible open pool decreases by AED 0.01. An exact-zero offset creates no Exchange Impact line. The monthly OF control and opening exact-tie rule are unchanged.

New monthly releases retain the source Sale / Refund tag. For existing releases the app recovers a tag only from an exact, unambiguous match in the retained generation detail. Older opening workbooks remain valid; the new workbook has a Sale / Refund column for future opening loads or edits. Do not infer the tag from the sign of a posting. If no reliable tag exists, the row stays open for review. Shared user-group authorization and production concurrency/load testing are not part of this local update.

## Line annotations and Reports

Upgrade with the existing complete local data directory after taking a backup. The first pool access adds permanent Line IDs to existing rows; new lines get IDs on insert. Moving a row to the Offset Pool preserves its ID and annotations. A replacement or split that creates new rows assigns new IDs; old annotations are not copied automatically to new rows.

**Exception Pool > Comments and notes:** Click a Line ID in the pool, or enter it here, and save the three text fields. For many lines, see **Comments, final remarks and notes for many lines** at the top of this file. Closed/offset records and inactive subnominals are read-only. The app stores before/after annotations, the local account and timestamp.

**Reports:** View counts, signed open AED, recorded OF closing balance, cleared lines/groups, known no-line differences and the remaining unexplained balance. Monthly and offset no-line amounts are shown with an OF-minus-pool sign. Ageing uses a valid single OF GL date or explicitly flagged accounting period-end, measured in calendar months against the local current date. Exact 3, 6 and 12 month boundaries are assigned to the younger bucket. Future and unavailable dates are separate. Ageing includes currently open and pending lines, not closed rows. Download the summary, ageing and complete open-item detail for the chosen subnominal (or all). These show the pool as it is now; **Saved as on a date** keeps them.

The update is a local source build. No data is included in the package. Windows build/UI runtime and production concurrent volume were not executed here.


## Windows users, access levels, and data folder

Before upgrading, shut down all instances and back up the complete current Project 17029 data folder. Run the updated app first under the Windows account intended to administer the workspace. On a fresh or legacy workspace with no user registry, the first account to initialize it is enrolled as Administrator. The app uses the Windows process identity (shown in Settings, in `DOMAIN\username` or `COMPUTER\username` form); it does not create Windows accounts or passwords. Under **Admin panel > Staff**, enter a colleague's exact Windows account and choose a group. To stop someone, open the person and clear **Enabled**. You cannot take away your own administrator access. **Changes** lists every change to people, groups and features. What a group may use within its access level is under **Admin panel > Features**.

| Access level | Access in the application |
|---|---|
| Viewer | View and export across subnominals; no financial or annotation changes. |
| Operator | View across subnominals; generate, annotate, reconcile and clear Receivables only for assigned subnominals. Select an assigned subnominal to download a bulk edit template. |
| Reviewer | Work across active subnominals. Workspace-wide input upload/activation is an optional group permission. |
| Administrator | Full application permissions, including opening-pool management, administration and data-folder controls. |

**Allow monthly release** is independent of reconciliation and is off for newly configured Operator/Reviewer groups unless enabled. Administrators have release permission. Existing financial gates remain in place; inactive scopes cannot be generated, released, offset or edited. Official source files can span many subnominals, so archive upload/activation is controlled at workspace level, not by an Operator's posting scope. Permissions are checked by the Python desktop bridge, and bulk row scope is checked inside the write transaction.

### Switch or open the workspace folder

**Settings > Data folder** shows the current path. Use **Open in File Explorer** to access it or **Browse for folder** to select a different fixed local folder. Choose **Use an existing Project 17029 workspace** if it contains your data, or **Set up a new workspace in an empty folder** to begin separately. Save and restart. Files are not copied, moved, merged or overwritten by switching. Selecting the current folder again cancels a pending switch. To move your data, close every application instance and copy the entire backed-up workspace folder yourself, including the access registry, databases, input archives and generation outputs, before selecting that copied folder as an existing workspace. Do not copy only the uploads or database. If the new source ZIP was extracted into a different project directory, point Settings at the original complete `uat-data` directory to retain prior work.

The saved selection is per Windows profile, shared by the normal source launcher and EXE. The existing default is still `uat-data` for the source launcher and `%LOCALAPPDATA%\Project17029\data` for the EXE, until a folder is chosen. An explicit `--data-dir` launch overrides that preference and disables folder switching in that session. A saved but missing path does not silently create a blank workspace. To recover, restore the selected path or reset the per-profile `workspace-location.json` while the app is closed and start from a known valid workspace.

This is the **local SQLite build**, not shared production access control. Do not place its live databases in a network share, OneDrive, or another synced folder. Windows file permissions must protect the workspace separately; direct filesystem or database access is outside these in-app controls. A centrally hosted service/database and managed identity are needed for production multiuser access. Local backend tests cover group permissions, cross-subnominal safeguards, account disabling and non-destructive folder switching. The Windows picker/Explorer and compiled EXE have not been run here.

#

# Original tickets and batch offsets

See [Original tickets and batch reconciliation](docs/ORIGINAL_TICKETS_AND_OFFSETS.md). The `docs/Original_Tickets_Template.csv` file contains the required import headers.


### Related files and Next Month Tagging
- The **Registers** group of the menu contains LG, RAF, Paid Seat, EMD, Reissue and Short / Over. Paid Seat is upload and search only. Original bytes and row numbers are retained, and no amounts flow to accounting pools. Duplicate workbook bytes are rejected across months; distinct rows are kept as supplied.
- Register interim CCD as shared (All) and interim SLP with Include and exactly one subnominal for the intended next coverage month. Then tick **Next month tagging** and that subnominal under **Computations** and select **Run**. The month is the one after the released month unless you choose another one. Both feeds are required; for either feed use registered official data instead of interim when available. Rerun to refresh after a source change; existing tags reflect the last successful run, not a live file query. Official exception generation remains separate.
- A document in CCD, SLP or both gives `Next month = Yes` on earlier open/pending lines only. An unmatched line is blank. Evidence includes source, coverage and file IDs; the latest run replaces tags in that scope atomically and preserves amounts, posting state and reconciliation history. A newer coverage run cannot be overwritten by an older one. Export the Exception Pool to include Next month, coverage and source.
- In Reports > Ageing select **Use Next month for tagged lines** if you want those lines in their own report bucket rather than the GL date/period-end buckets. This includes the Excel ageing summary and detail. The setting is report-only.
- Shared grid details expand beneath the row in full-width sections. Windows WebView2 rendering and production concurrency are not yet verified. This is a local source update; use a backup of the existing local workspace and do not place live SQLite databases on a network share.

## Opening controls and custom reports

- In Opening & Subnominals, refresh the opening register for controls, exact differences, editable rows and cleared group counts. Download the editable workbook and use Comment, Final remarks and Notes. Retain existing Line IDs; leave new IDs blank. Omitted editable lines are retired. Cleared and split opening rows remain protected. After release, amend only an equal-total breakup.
- To reopen a group containing opening lines, use **Offset Pool > Reopen offset cases** with the full code (e.g. 000001/G002). This reopens the lines of that group, not of its siblings, and records the history and any compensating Exchange Impact. Download a fresh amendment workbook after reversal.
- Reports > Custom reports: choose a base table and optionally one approved many-to-one lookup; use Rows, Values and Filters. For example: Opening breakup, Rows = Subnominal / Final remarks, Values = Sum(Accounted AED), Filter = Subnominal Equals M164. Use `aed / 1000` as a calculated measure if needed. Save your layout or export to Excel. Opening history contains multiple versions, so use Opening breakup for current-line totals.
- Reports > Relationships explains source lineage. Administrators can edit approved report lookup keys and transformations, not posting rules. Raw OF, SLP and Exchange IT are catalogued but not queryable as detail tables here.
- Reissue upload uses ORIGINAL TICKET and Document, formatted as text. Legacy REISSUED TICKET files are still accepted.

Use a backup of a local workspace. Do not put the live SQLite database on the shared folder.
# Project 17029 desktop update: Short / Over Collection

This is the full existing desktop source app rebuilt from the supplied modules. No patch, Parquet Pilot, live database or input extracts are included. No server is required. This is source, not a compiled EXE.

1. Close the old app and back up its data folder. Unzip to a new local folder. Double-click `Run_From_Source.cmd` inside `Project_17029`. On first launch use a local copy of your workspace under Settings, not the live database on a mapped drive.
2. Go to **Registers > Short / Over**. In Eligible account settings, an administrator adds or activates the exact Nominal and Sub Nom pair, with a reason. Preserve leading zeros such as `00000`.
3. Enter the extract date and preview the CSV. Required headers: Nominal, Sub Nom, System Ref No, Primary Reco Code, Base Amount. Only the selected account is updated, even for a multi-account CSV. Use the full unfiltered extract and confirm that Base Amount is AED. Review the retained, new and missing counts, enter a reason and confirm. For zero open items, use a header-only extract and explicitly acknowledge zero.
4. Review Open lines, Inferred-cleared archive or Snapshot history. Missing lines are inferred cleared as of the replacement extract, not assigned an actual clearing date. Active accounts' latest open lines are used in Ticket 360 via Primary Reco Code, not a separate Document No column. The Exception and Offset Pools are not changed by this feature.

Validated: Python regressions, desktop source self-test, inline JavaScript syntax. Windows WebView2 rendering and mapped-drive concurrent operation are not verified. Existing local SQLite storage is retained; this package does not migrate it to shared Parquet. Use your approved Windows environment for the bundled EXE build script if needed.

# Project 17029 | Full functional and technical specification

**Deliverable:** Implementation reference for the Python reconciliation module and HTML application. No application was created.  
**Baseline:** Finance requirements provided in this project and the M692 Power Query export.  
**Rule hierarchy:** Confirmed Finance decisions take precedence over legacy query behavior. Legacy rules apply only to their approved subnominal and source profile. Proposed interfaces and design controls below are not accounting approvals. Never silently activate a rule marked open.  
**Suggested readers:** Finance owners: Parts I, II and IV. Developers: Parts II and III. QA and deployment: Parts III and IV.

## Contents

- [Part I — Functional baseline](#part-i--functional-baseline)
- [Part II — Processing and source contracts](#part-ii--processing-and-source-contracts)
- [Part III — Application and data contracts](#part-iii--application-and-data-contracts)
- [Part IV — Verification and rollout](#part-iv--verification-and-rollout)

## Part I — Functional baseline


**Status:** Design baseline for Finance review. No application, database, or live process has been built.  
**First business validation:** Subnominal M692, using the supplied Power Query export as the legacy reference.  
**Labels used below:** **Confirmed** = stated business rule; **Proposed** = implementable design for review; **Open** = decision required before the affected rule is enabled.

## 1. Objective and scope

Build a shared Python application with an HTML interface for nominal **17029**, with drill-down by **subnominal → source file or business batch → document → source line**. Users upload required monthly inputs, compute document-level exceptions, tie the result to OF, and release the result for reconciliation. The system must support **millions of source rows each month** and **multiple concurrent users**, including users working in the same subnominal.

| Dimension | Design |
|---|---|
| Subnominal type | **Exception** or **Credit**, independently of activation status. This specification defines the Exception workflow. Credit calculation, clearing and reporting rules are not yet defined; do not route Credit through the Exception engine by default. |
| Activation | **Active** can be processed subject to permissions. **Inactive** is read-only: no uploads for that subnominal and no clearing, including by reviewers. Preserve existing history and reports. |
| Generation vs reconciliation | Generating a document-level list explains the OF movement. Clearing and tagging are separate operations. Finding a document in supporting data does not by itself clear it. |
| Evidence baseline | M692 Power Query `Append` defines the legacy document-list preparation. The supplied M164 samples illustrate source structure; do not treat them as a same-period M692 test pack. |

## 2. Monthly operating cycle and financial controls

1. **Establish opening position.** Import opening items in Exception Pool format with a cutover period per subnominal. Reconcile opening AED total to the agreed OF closing control at cutover. Keep that baseline and the original rows. Proposed opening columns: subnominal, cutover period, document ID or exception reference, signed AED balance, transaction class, source, OF reference where available, original period/date, and optional RC, currency and notes. Define required columns with Finance before import.
2. **Create a monthly run.** Select the OF financial period and active Exception subnominal(s). Supply the required official monthly inputs; each selected subnominal gets its own validation and release state. Record the file coverage period separately from upload time, OF posting period, billing month and processing date.
3. **Enforce sequential periods.** If M692 is released through July, August must be released before September. A bulk request may queue August, September and October in order, but a failed August stops subsequent releases for M692, not for unrelated subnominals. A failed or draft run does not advance the release watermark.
4. **Compute a draft.** Build the document list using the applicable, versioned subnominal rules. Keep unsupported amounts and ambiguous joins visible; do not fabricate tickets, silently discard them, or make unexplained differences disappear.
5. **Tie out to OF.** For each subnominal and period, compare the signed AED total of the generated list **before offsetting** with the selected month's net OF `Accounted Value`. Show the contribution of each source, the raw and reportable variance, and unresolved breakdown. The AED 0.01 offset rule is **not** a permission to release an OF generation variance. Do not assume a separate release tolerance without approval.
6. **Release the tied batch.** An authorised group member releases it. On successful release, commit eligible automatic offsets, their Exchange Impact, and the remaining open lines. Proposed approval-needed candidates should appear in the work queue as open and unposted until approval. A repeat release must be idempotent. Reserve a single active release per subnominal and period and preserve version history for corrected runs.
7. **Check the running balance.** Opening balance plus released net OF movements should explain the current book position. Open Exception Pool amounts, including open Exchange Impact carry lines, should tie to the latest released OF closing balance. Show any variance against the independent closing control; its precise source and import format are open. Do not use a computed roll-forward as the only evidence that it agrees to OF.

**Control equations**

- Monthly generation variance = net OF `Accounted Value` − signed AED generated detail.
- Running expected position = agreed opening AED balance + cumulative net OF movement of released periods.
- For each committed offset: change in open balance = −signed sum of cleared lines + signed Exchange Impact. When the full signed residual is retained, that change is zero.
- Closing variance = latest independent OF closing balance − signed open pool balance, including open impact entries.

## 3. Inputs and relationship map

All applicable official inputs are collected for the monthly run. A file may cover a different date window from the OF period if the rule explicitly calls for it. Use **source header/content and declared coverage**, not the filename alone, for validation. Preserve the file hash, original name, source type, uploader, upload time, coverage, version, and row lineage. Stage files with both upload batch and business batch identifiers where available.

| Input | Format and key fields | Role and checks |
|---|---|---|
| **OF dump** (`OF.tsv` sample) | Tab-delimited ledger export. Nominal, Sub Nominal, Financial Period/Year, GL Date, Invoice Number, Invoice Date, Book/Document Number, Document Seq Name, Feeder Ref No., Category, Batch Source, Cost Center, Reconciliation Code, Currency, Entered Value, Accounted Value. `Book/Document Number` here refers to the OF field named `Document Number`. | Financial control and source of OF-derived manual and spreadsheet lines. Trim headers, preserve identifiers and leading zeros, read signed amounts as decimals, retain original rows. OF `Document Number` and feeder reference are not unique line IDs. |
| **Official SLP3209** (`SLP3209_31621336.TXT` sample) | One or more pipe-delimited audit trail files under the SLP3209 input. Report header identifies account and coverage. Fields include `Reference No`, `Fin. Year`, `JV Source`, `Other Reference`, `Account Code`, `Cost Centre`, `Reco. Code`, `Currency Code`, `Amount`, `Amount in Default Currency`. | For legacy M692, the middle segment of `Other Reference` supplies the document number; preserve carrier and original reference. For PAX Level2, positive default-currency values are Sale and negative values Refund; other rows are Others. Exclude `PGE Exchange Rate JV` and `PGE Invoice` from the legacy Append. OF feeder-to-SLP reference joins are evidenced in M164 examples, but are not an explicit join in the M692 Append. |
| **Official CCD4009** (`CCD4009_OCT26.csv` sample) | Pipe-delimited despite `.csv` extension. Carrier, document number, payment reference, order reference, payment method, transaction date, Sale/Refund, charge currency/amount, billing currency/amount, internal File Name, Process Date, Acquirer Account, Invoice/Credit Note. | Consolidated, indexed archive of official files. Allows historical backfills outside the current run period. Separate invoice-level entered-currency control and AED valuation; see §4. Keep physical filename and internal business file name. |
| **IT exchange details** (`exchange.xlsx` sample; legacy `exch doc details-IT.xlsx`) | Excel. `CARNUMCOD`, `PROTYP`, `DOCNUM`, `EXCFTNNUM`, `EXCFINYER`, `EXCAMT`, `ACCCOD`, `FTNNUM`, `FINYER`, `FTNDAT`, `FILSEQNUM`. | Append document adjustments as a distinct source. Legacy M692 negates `EXCAMT` for `PROTYP = R`, leaves other signs unchanged and labels S/R Sale/Refund. Keep both reference pairs and file sequence for audit. Replace legacy hard-coded Jan–Sep 2026 window and substring account filter with configured coverage and an exact account mapping. Do not require an IT-to-CCD join for legacy generation. |
| **Consolidated FX rates** (legacy `Consolidated exch rate data.xlsx`) | Excel reference input containing Currency, Month, Helper, Rate. Separate from IT exchange details. | Join CCD on billing currency and billing month derived from the matched OF `Invoice Date`. Required rate keys must be unique; missing or ambiguous rates are exceptions in computation, not zero or guessed rates. Preserve applied rate and source version. |
| **Manual Invoice** (OF-derived in legacy M692) | OF subset with `Document Seq Name` not RAPPSC or RAPPSI and `Batch Source` not RAPID, per pasted query. | Keeps OF amounts, invoice reference, and `OF DOC`. Ticket allocation is not supplied by this legacy query. Treat unallocated amounts explicitly; do not infer a ticket. Check overlap with Spreadsheet before adopting totals. |
| **Spreadsheet** (OF-derived in legacy M692) | OF rows with `Batch Source = Spreadsheet`; document candidate from `Reconciliation Code`, original OF `Document Number` retained as `OF DOC`. | Preserve RC as raw text; validate whether it is a usable document identifier. Do not create both a Manual Invoice and Spreadsheet contribution for the same OF amount unless a documented rule justifies it. Test overlap before release. |
| **Receivables** (`receivables.xlsx` sample) | Excel. Acquirer Account, Billing Currency, Invoice/Credit Note, Document Number, Billed Amount, Invoice/Credit Note Amount and Month; may list multiple tickets or no tickets. | Not referenced in the supplied M692 Append. Candidate link is OF Invoice Number ↔ Invoice/Credit Note with billing currency/acquirer context. Enable only after scope, signs, and allocation are validated. A single amount covering multiple tickets must not be repeated on every ticket. |
| **Opening data and closing control** | Proposed structured imports in pool format and a period/subnominal AED control respectively. | Establish and verify the running position, not substitutes for monthly OF movement. Exact closing source and opening template require Finance confirmation. |
| **Half-month SLP and CCD** | Current-dated reports with explicit coverage and lookup target month. | Tagging only. Interim SLP is temporary and does not create permanent source transaction records. Interim CCD, if retained, stays in a separate provisional data pool. Neither is eligible for monthly generation or normal Exception Pool ingestion. |

**Legacy handling:** Preserve both the original `Sale/Refund` value and a normalized offset classification. The legacy Append overloads `Sale/Refund` with source labels for some OF-derived items. Keep normalized class, source type and raw label as separate fields. An IT exchange row mapped to Sale/Refund is not the same as an unclassified Manual, Spreadsheet or Receivables row. Rule routing must preserve this distinction and never auto-clear approval-required source classes.

## 4. CCD invoice-level matching

1. Normalize the CCD reference as in the legacy query: `395099/26-27` → `3950992627R`; join to the OF `Invoice Number`. Retain the raw reference and validate the shape rather than broadly stripping characters from all invoice IDs.
2. For CCD Sale, negate charge and billed amounts per the legacy rule; otherwise retain the reported sign unless Finance approves a source-specific exception. Use signed **Billed Amount**, not Charge Amount, versus OF **Entered Value** in the same currency for the invoice check.
3. Index the official archive by normalized invoice reference, billing currency and source month. Check **current month → immediate previous month → immediate next month → older official files**. Search unresolved invoice keys only; stop when an invoice ties. Older-month precedence is proposed newest-to-oldest. If a relevant official file is not available, show which coverage is missing rather than substituting a half-month file.
4. Where current CCD is partial, allow verified non-duplicate lines across periods under the working interpretation of the CCD decision. For example, EUR 60 current plus a distinct EUR 40 previous may explain EUR 100 in OF. Log accepted lines and source months. Do not use amount-only matching, sum repeated snapshots, or choose arbitrarily between ambiguous sets. Define and test the source transaction identity used for deduplication before enabling this path.
5. Prevent OF join fan-out. The legacy group/expand uses invoice number alone and can repeat CCD rows when multiple OF rows match. Build a controlled invoice lookup by eligible subnominal/period and currency, retain parent OF IDs, and block conflicting invoice date, currency or mapping. Never count one source amount twice.
6. Calculate document AED as signed CCD billed amount × the consolidated rate for **billing currency and OF invoice month**. Preserve the raw amount and source precision. Confirm rounding and at which level to apply it. A foreign-currency invoice tie does not replace the monthly OF AED tie-out.
7. A historical official CCD backfill should make unresolved draft invoices eligible for targeted recompute, not silently alter a released month. A release correction needs an authorised, auditable workflow.

## 5. Offset rules, approval and Exchange Impact

**Confirmed auto scope:** Same document and same subnominal. Sale cannot auto-offset Refund. Auto-clearing is possible within Sale or within Refund. Do not carry over a mandatory same-RC or same-currency filter from a different reconciliation process; this control is on signed AED amounts. Preserve RC and currency for review and reporting.

| Lines in proposed group | Handling |
|---|---|
| Sale + Sale (or more Sale lines), same document and subnominal | System may commit without showing for approval once the AED rule passes and signed lines truly offset. |
| Refund + Refund (or more Refund lines), same document and subnominal | Same, within Refund only. |
| Sale + Refund | Never auto-clear, even when residual is exactly zero. Whether manual clearing is allowed for this combination should be explicit in the manual policy. |
| Others, Spreadsheet, Receivables, Manual involved | Show a proposal for authorised approval before moving any rows. Display document, subnominal, class, sources, signed amounts, residue, reason and applied limit. If not approved, leave rows open. No mixed group can bypass approval or clear automatically. Whether an approval-route group may include both Sale and Refund is an open Finance policy. |
| Different documents | No system auto-clear. An authorised user can manually reconcile them within the same subnominal, subject to the effective manual limit and a recorded reason. No cross-subnominal offset rule is defined. |

- **Open threshold detail:** AED 0.01 is the stated generation offset level. Proposed interpretation is `abs(sum of signed AED lines) <= 0.01`, inclusive of zero, calculated at the agreed precision per group. Confirm inclusive vs exactly one cent and rounding before auto-clear. Proposed eligibility includes both positive and negative lines; do not clear a lone small balance merely because it falls inside tolerance.
- **Manual threshold:** Use the defined limit effective at the time of clearing; store value, currency and version on the reconciliation event. Manual limit amounts, who administers them, and any additional approval tiers are open.
- **Identifiers:** Distinct starts for system and manual IDs, for example `AUTO-` and `MAN-`. Proposed convention: system-generated but human-approved proposals get `MAN-` plus a `System proposal` origin flag; confirm whether Finance wants a third prefix or reports them with system offsets.
- **Offset Pool:** Store original lines, group membership, amount, rule, actual timestamp, actor and approval event. One amount-bearing line cannot be cleared in two active groups. An offset moves the line out of the open view without deleting its history.
- **Exchange Impact:** Sum signed residual contributions by **subnominal and actual offset date**, not OF month-end. Keep per-group contributions and reconciliation IDs beneath that daily figure, with offset origin available as a report filter. Use the local business date with the timestamp retained; proposed timezone `Asia/Dubai`. No impact is recorded for a pending proposal. Proposed: a zero-group contribution remains auditable without a separate financial line, and a daily net zero does not require a nonzero carry item. Keep open nonzero impacts represented in the Exception Pool so removing the offset lines does not change the OF position; confirm later clearance and GL-posting policy. No automatic GL posting is in scope.
- **Atomic commit:** Lock or version-check the selected items, revalidate eligibility and permissions, then commit the group, offset lines and impact together. If another reviewer cleared a line first, reject the stale selection and show the reason. At scale, avoid unbounded subset search. Test unambiguous groups first and route conflicting candidates to review rather than reusing rows or choosing arbitrarily.

**Worked offset:** Two Sale lines for the same document and subnominal, AED +100.00 and −99.99, leave +0.01. If the inclusive rule is approved, the lines move to the Offset Pool and +0.01 remains open as Exchange Impact on the actual offset date. The same numbers with Sale and Refund labels do not auto-clear. Two accepted residuals of +0.01 and +0.01 create +0.02 of daily impact for that subnominal, not zero.

## 6. Next month tagging

- User selects the current lookup month and one active subnominal or all eligible active subnominals. **Presence of the document in either relevant half-month CCD or SLP is sufficient.** The tag is evidence only; it changes no amount, no offset status and no monthly release watermark.
- Replace the `Next month` tag for the selected scope on each successful run. Calculate into staging first, then publish the replacement atomically so a failed run cannot leave half the tags blank. Items outside the scope retain their existing tags. A June open item found in July but not in December's half-month data must lose its old tag when the December lookup is run.
- Display the lookup month in or alongside `Next month` as proposed; store source hit(s), coverage, lookup batch and timestamp for audit. Canonical document identity and any carrier disambiguation must be tested. Do not populate the tag using a stale month or by default for every carried-forward item.
- Official monthly CCD supersedes the matching interim CCD for coverage and future lookups. Do not union provisional and official CCD into the official archive. Keep interim CCD clearly marked as superseded and exclude it from active lookup; apply the approved retention schedule. Interim SLP is temporary, with audit metadata retained rather than durable imported source rows.

## 7. HTML application layout

| Screen | Main controls and states |
|---|---|
| **Home / Portfolio** | Active/inactive and Exception/Credit filters; last released month, next eligible month, OF closing control, open balance, variance, and pending approvals by subnominal. Show stale or failed runs without blocking navigation. |
| **Input Centre** | Monthly run selector, file-role upload slots, multiple SLP inputs, file coverage, duplicates, header checks, missing inputs and import status. Separate tabs for Official Monthly, Official CCD Archive/Backfill, and Interim Tagging. |
| **Compute & Tie-out** | Per-subnominal period selection, queue progress and stage results. Show OF period net and source contributions, invoice matches by CCD priority, missing inputs and unmatched references, AED difference, auto-offset preview and approval-required totals. No release button when a blocking control fails. |
| **Release Review** | Input and rule versions, opening/latest close reference, period sequence, pre-offset generated total, estimated auto-offset residual, retained total, and sign-off. Only groups with release access can commit. Handle retries without duplicate releases. |
| **Exception Pool** | Filter by subnominal, period, document, class, source, amount, RC, currency, status and `Next month`; server-side pagination. Show signed AED, charge/billed currencies, OF link, source rows, notes and user actions. Allow eligible users to select manual matches and view real-time group net and limit. |
| **Approval Queue** | System-proposed groups involving approval-required items, evidence, final net, justification and approve/reject. Recalculate and check row versions at commit. |
| **Offset Pool** | Reconciliation ID, system/manual origin, actual offset date, subnominal, group lines, approver, signed residual and linked impact. Read-only history except separately authorised corrections. |
| **Next Month Lookup** | Lookup month, scoped selection, interim-file validation, source hits, refreshed or removed tags and run history. No generation or release actions here. |
| **Reports / Exports** | Monthly OF tie-out, closing roll-forward, unreconciled ageing, FX/Exchange Impact, offset audit, missing or ambiguous CCD links, input quality and tagging history. Queue bulk exports; restrict their access to the same permissions as the screen. |
| **Administration** | Subnominal mapping and activation, user groups and members, release toggle, rule and threshold versions, opening load controls, job and audit logs. Credit configuration is separate and not executable until defined. |

## 8. Permissions and operating safeguards

- **Read access:** Users may view other subnominals under authorised app access without gaining the right to clear them. Keep access checks on the server for direct links, API calls, downloads and exports.
- **Assigned groups:** Assign users through reusable groups mapped to subnominals, including shared assignments. Clearing and approval require effective permissions for that active subnominal. Reviewers can work and review across active subnominals. Do not infer release rights merely from reviewer status; make **Release Monthly Batch** independently toggled by group. Proposed separate capabilities: View, Upload, Compute, Reconcile, Approve Proposed Offset, Release, Run Tagging, Manage Configuration.
- **Inactive:** No upload for that subnominal, clear or generation/release. Proposed: exclude inactive items from tag refresh as part of read-only enforcement. Shared global CCD ingestion may continue for active use but cannot be used to change an inactive subnominal. Confirm whether wider read access should omit sensitive columns.
- Record who uploaded, computed, released, tagged, approved, cleared or changed a rule. Do not expose server paths, credentials, or raw customer/payment data in error messages. Use approved corporate identity and storage in deployment; preserve file permissions and retention requirements.

## 9. Data layout and performance design

**Proposed:** Python web application serving HTML templates (for example Flask/Jinja), separate Python job workers, and **PostgreSQL** for shared workflow and concurrent edits. Store immutable raw files plus partitioned Parquet in a controlled data location; DuckDB may be used inside batch workers, not as the shared write store. A shared folder is for files, not row locking or workflow state.

- `data/raw/official/<source>/<coverage-period>/` for preserved uploads. `data/raw/interim/ccd/<coverage>/` for provisional CCD only; stage interim SLP separately with expiry. Keep processed files and exports in separate protected locations; store paths and hashes in the file manifest. Use equivalent storage prefixes when hosted rather than assuming a particular server path.
- Primary records: `subnominal`, `user_group`, `group_permission`, `source_file`, `source_row_ref`, `processing_run`, `period_release`, `of_posting`, `ccd_archive_index`, `invoice_match`, `document_line`, `offset_proposal`, `reconciliation`, `reconciliation_line`, `exchange_impact_contribution`, `tag_run`, `document_tag`, and `audit_event`. Link financial output to source file ID, sheet/line, run ID and rule version. Keep data hashes and business identifiers distinct.
- Partition large data by source coverage or accounting period as appropriate; index official CCD invoice keys and open items by active status, subnominal and document. Avoid loading entire files or whole result sets into memory. Validate schemas and grouping in batches, retain detailed materialized rows as needed, and provide server-side filters plus stable pagination. Export asynchronously.
- Allow parallel compute across independent subnominals and keep reviewers working throughout. Serialize competing releases for the same subnominal, and protect offset writes at line level. Use fixed-point decimal amounts with original precision retained; never use binary floating point for accounting decisions.
- Make input, compute, tie-out, release, tag refresh and offset commits reproducible. Recompute into a versioned draft. For an already released month, surface an authorised correction proposal with deltas and affected reconciliations; do not overwrite completed work. Maintain backup/restore and recoverable job checkpoints. Measure ingestion throughput, query latency, concurrent updates and report timings on representative production-shaped data before setting service targets.

## 10. Validation and acceptance

| Scenario | Expected result |
|---|---|
| M692 source-by-source replay | Compare OF, SLP, CCD, IT Exchange, Manual and Spreadsheet against the known legacy month, explaining differences rather than assuming legacy totals are correct. |
| July cutover; request September first | September cannot release until August releases. If August fails, September stays blocked for M692. |
| Duplicate OF invoice lookup record, repeated CCD import, or Manual/Spreadsheet overlap | Detect and surface potential multiplication; no duplicate amount is silently released. |
| Invoice found in current CCD | Exact same-currency billed tie stops fallback. Previous/next/older input is not consumed for that invoice. |
| Partial invoice across official months | Only verified distinct lines can complete the tie; ambiguity stays unresolved. A provisional file never fills a monthly gap. |
| FX rate missing or nonunique | Do not derive eligible AED from a guessed rate. Show impact on OF tie-out. |
| Same-document Sale/Sale and Refund/Refund | Test residuals at zero, +0.01, −0.01 and ±0.02 at approved precision. Only eligible groups clear under the approved threshold. |
| Sale/Refund or special source | Sale/Refund never auto-clears; Others/Spreadsheet/Receivables/Manual proposals remain open until approved. |
| Manual cross-document offset | Enforce same subnominal, effective manual limit, note and permissions; verify manual identifier and actual offset date. |
| Daily impact and closing tie | Multiple offset residuals retain signed lineage, sum by subnominal/date, and do not change the aggregate open position. |
| Two concurrent clear attempts or repeated release | Only one commit consumes the same line or releases a given run. Second caller receives a conflict or existing result. |
| Tag refresh across months | An old July hit disappears after a December lookup if absent in both new inputs; outside scope and previous tags after a failed run remain unchanged. |
| Inactive subnominal | Visible in history, blocked for uploads and clearing, including reviewer attempts. |
| Volume/concurrency | Use production-shaped, approved data at millions of rows per month, while users filter, approve, offset and export concurrently. Measure correctness, throughput, latency, recovery and memory before rollout. |

## 11. Decisions to close before implementation

1. Confirm the inclusive AED 0.01 interpretation, rounding mode and whether to round per detail line, group or control total. Approve separate monthly tie-out tolerance only if one is required.
2. Confirm whether release may proceed when the AED total ties but some ticket detail is unresolved; define blockers versus warnings. Identify the independent OF closing balance source and supply the opening pool template and a signed-off M692 month.
3. Confirm CCD stable line identity, multi-month partial matching policy and precedence for older files, including multiple official corrections covering the same month.
4. Confirm special-source proposal approvals, manual Sale/Refund policy, system-proposed/manual-approved ID convention, manual limits and impact carry-line clearance policy.
5. Confirm the tagging field display, official replacement behaviour, interim retention and whether lookup runs should exclude opening rows with no ticket ID.
6. Define default user-group release settings and correction/reopen authority; define Credit separately. Confirm data hosting, retention, deployment and load-test targets.

**Build sequence:** First prove the M692 monthly source map, duplicate checks and OF tie-out from a period-aligned pack. Then validate offsets and Exchange Impact against worked accounting examples. Next build the shared release and Exception Pool workflow with concurrency tests, then interim tagging and reports. Keep Credit out of processing until its rules are approved.

## Source basis

- Project 17029 requirements and decisions supplied in this conversation.
- User-supplied `PQ-Nov.xlsx` Power Query export, including `SLP3209`, `OF dump`, `CCD4009-master`, `Exch docs-IT`, consolidated rates, `Manual invoice`, `Spreadsheet`, and final `Append` query. The supplied export is a generation reference, not proof of release or clearing policy.
- Base examples: `OF.tsv`, `SLP3209_31621336.TXT`, `CCD4009_OCT26.csv`, `exchange.xlsx`, `receivables.xlsx`. The inspected base samples are not a complete same-period M692 validation pack; no production run or capacity test has been performed.


## Part II — Processing and source contracts

### 12. Rule register and scope boundaries

| ID | Status | Rule | Enforcement |
|---|---|---|---|
| GEN-01 | Confirmed | Nominal 17029, selected active Exception subnominal and OF financial period. | Scope from approved mapping; refuse out-of-scope compute and release. |
| GEN-02 | Confirmed | First unreleased period only; opening data sets baseline. | Check next period inside the release transaction, not just in the UI. |
| GEN-03 | Confirmed | Compare generated AED detail to signed **net OF Accounted Value** for that period. | Freeze source totals and difference with release evidence. Keep the closing balance check independent. |
| GEN-04 | Confirmed | When a batch is tied and released, add its transactions once. | Unique released subnominal/period record; new jobs cannot overwrite that release. |
| CCD-01 | Confirmed | Current, previous, next, then older official CCD; unresolved invoices only. | Record lookup stages and freeze the official archive versions used. |
| CCD-02 | Confirmed | Signed CCD billed amount compared to same-currency OF entered value. | Never compare charge amount to entered amount or sum mixed currencies. |
| CCD-03 | Working interpretation | Combine distinct official rows across months if the complete invoice ties. | Confirm stable transaction identity and selection rules before automatic cross-month acceptance. |
| OFF-01 | Confirmed | System matching uses same document and subnominal. Same-class Sale or Refund can auto-clear; Sale and Refund cannot auto-clear each other. | Partition before candidate selection. Keep source classifications intact. |
| OFF-02 | Confirmed | Others, Spreadsheet, Receivables and Manual require preview and approval before system-proposed clearing. | Approver permission and fresh row-version check at commit. |
| OFF-03 | Confirmed with open detail | AED 0.01 is the generation offset level; manual uses the effective defined limit. | Do not enable automatic clearing until boundary and precision are approved. |
| FXI-01 | Confirmed | Signed Exchange Impact by subnominal and actual offset date with source reconciliation identifiers. | Offset and residual commit together; retain origin and principal links. |
| TAG-01 | Confirmed | Tag presence in either target-month interim CCD or SLP; replace old tags in selected scope. | Publish complete replacement, not incremental append of hits. |
| SEC-01 | Confirmed | Users may view other subnominals; assigned groups can work their scope; reviewers can work across active subnominals. Release controlled by group option. | Server applies scope and action permission to every request. Inactive cannot be uploaded to or cleared. |
| CRD-01 | Confirmed boundary | Credit is a distinct type, rules not yet supplied. | List and configure only; no implicit Exception calculation or auto-offset. |

### 13. File intake and source-specific parser contracts

**Common intake contract.** Input registration takes `source_type`, declared coverage start/end and timezone where relevant, original filename, input generation (`Official` or `Interim`), optional target subnominal, and uploader. Validate the role before parsing. Stream the input, calculate SHA-256, retain row/sheet positions, and distinguish an identical upload from a new version for the same period. Duplicate content should not create duplicate financial rows. Different content for the same coverage may be a correction, replacement, or additional business batch; never decide from the filename alone. Capture declared and observed row counts, clean rows, rejects, file checksum and traceable validation errors. Keep missing distinct from zero and do not guess locale, period, or account.

**Parsing controls.** OF uses tab; SLP and CCD use pipe. Detect the canonical header after supported blank/preamble lines instead of blindly promoting the first two records. Capture preamble date/account metadata and compare it with declared scope. Use schema profiles, preserve raw strings, and parse identifiers as text. Map identifiers such as carrier, account suffix, reconciliation code and financial reference without converting them to floats. Parse date-only fields under explicit format rules; keep posting, invoice, transaction, CCD process, extract coverage, and upload dates distinct. Convert amount text to fixed-point decimal using a validated source format; mixed or malformed numbers get a rejection reason. Do not classify a missing numeric value as zero. Treat unknown additional columns as warnings only when all required fields are intact; duplicate canonical headers and unreadable extraction formats block the affected file.

| Parser | Required business fields for initial profile | Normalized record and validation |
|---|---|---|
| OF | `Nominal`, `Sub Nominal`, `Financial Period`, `Financial Year`, `Accounted Value`, `Entered Value`, `Currency`, `Source Module`, `Category`, `Batch Source`, `Document Number`; invoice fields when applicable | `of_line_id`, `nominal`, `subnominal_id`, `period_id`, `entered_amount`, `entered_currency`, `accounted_aed`, `invoice_id_raw`, `invoice_date`, `journal_doc`, `seq_name`, `feeder_ref`, `rc`, `cost_centre`, `source_file_id`, `source_row`. Validate on posting period, not invoice date. Preserve pre-group OF rows for control. |
| SLP3209 | `Reference No`, `Fin. Year`, `JV Source`, `Other Reference`, `Account Code`, `Cost Centre`, `Reco. Code`, `Currency Code`, `Amount`, `Amount in Default Currency` | `slp_line_id`, `jv_ref`, `fiscal_year_raw`, `jv_source_raw`, `other_ref_raw`, `carrier`, `document`, `account_raw`, `transaction_currency`, `charged_amount`, `default_amount`, `rc`. An invalid or blank middle segment gets a reason rather than a made-up ticket. Extract coverage from header where available. Do not turn a blank RC into a different business code. |
| CCD4009 | `Carrier Numeric Code`, `Document Number`, `Invoice/Credit Note`, `Billing Currency`, `Billed Amount`, `Sale/Refund`, `Process Date`, `File Name`; preserve payment, order and charge fields | `ccd_line_id`, `carrier`, `document`, `invoice_ref_raw`, `invoice_ref_of_format`, `billing_currency`, `billed_raw`, `billed_signed`, `charge_raw`, `charge_signed`, `charge_currency`, `sale_refund_raw`, `process_date`, `coverage_month`, `payment_ref`, `order_ref`, `business_file`, `acquirer_account`. Separate file-level duplicate detection from business-row identity. Validate coverage and version eligibility before putting a file in the official index. |
| IT Exchange | `CARNUMCOD`, `PROTYP`, `DOCNUM`, `EXCAMT`, `ACCCOD`, `FTNDAT`; preserve `EXCFTNNUM`, `EXCFINYER`, `FTNNUM`, `FINYER`, `FILSEQNUM` | `carrier`, `document`, `procedure_type`, `exchange_raw`, `exchange_signed`, `account_raw`, `ftn_date`, `exchange_ref`, `origin_ref`, `file_seq`. Legacy M692 sheet is `Select slpmoptrn`; sample workbook sheet differs. Use configured or validated sheet mapping, not arbitrary first-sheet selection. |
| Monthly FX rate reference | Currency, Month, Rate; preserve `Helper` if provided | `rate_currency`, `rate_month`, `rate_to_aed`, `rate_record_id`. Unique active currency/month for frozen input set; positive rates required. No unapproved latest-rate fallback or silent rate assumption. |
| Receivables | `Invoice/Credit Note`, `Invoice/Credit Note - Amount`, `Invoice/Credit Note - Month`, `Document Number`, `Billing Currency`, `Acquirer Account`, `Billed Amount` | `invoice_ref`, `source_record_id`, `ticket_candidates`, `billed_amount`, `invoice_amount`, `acquirer_account`, `currency`, `reason`. Preserve a separate relation for candidate tickets so the row's money stays on one row pending supported allocation. Not enabled just because the workbook was uploaded. |
| Opening pool | Proposed: subnominal, cutover financial period, document or external open-item ID, original period/date, signed AED, class, source | Store original amount and outstanding balance as separate fields if opening carries partially cleared items. Detect duplicate open IDs and reject ambiguous cutover values. Record opening audit and signature against the cutover control. |
| Closing balance control | Proposed: nominal, subnominal, financial period, signed closing AED, source reference/version | Distinguish explicitly reported zero from no control record. Use an independently supplied OF close; roll-forward is not a substitute. |

**Legacy query conversion checklist.** Group OF for lookup as in `OF dump` only after keeping raw rows; preserve `Invoice Date`, `Sub Nominal`, `Financial Period`, `Batch Source`, `Category`, `Document Number`, `Document Seq Name`, `Currency`, and summed amounts. Concatenate files for `SLP3209 (2)` and `CCD4009-master (3)` by role/coverage rather than hard-coded network paths; use per-file row provenance. Rebuild `SLP3209`, `CCD4009-master` and `Exch docs-IT` as explicit branches; do not copy duplicate connection-only queries or workbook credential paths. `Append` excludes `PGE Invoice` and `PGE Exchange Rate JV` in its SLP branch, labels branches (`SLP`, `CCD`, `Exch docs-IT`), and then adds OF-derived Manual Invoice and Spreadsheet. Keep the legacy projection (`Document Number`, `Charged amount-final`, `Amount in Default Currency`, `Sale/Refund`, `Type`) available for side-by-side validation, but never discard original financial keys in the production model. Manual Invoice lacks a ticket allocation in the supplied M; Spreadsheet substitutes RC as a candidate document. Do not count overlapping contributions while trying to reproduce the legacy totals. Report parity differences and get sign-off.

### 14. Detailed compute sequence and accounting gates

| Stage | Inputs → outputs | Failure behavior |
|---|---|---|
| 1. Freeze | Subnominal + period + versioned rule profile + source manifest → immutable computation snapshot. | Block missing required inputs, revoked permissions, inactive status or unsupported Credit profile. |
| 2. Validate and stage | Parse, normalize accounts and monetary fields, emit eligible and rejected rows with counters. | Flag invalid amount or unknown account mapping; retain raw evidence and block where financial integrity cannot be guaranteed. |
| 3. Establish OF control | Sum eligible OF period postings before joining anything. Create unique run/control anchor. | No OF rows is not proof of a zero month. A true zero-movement month's release evidence needs approved policy. |
| 4. Build source contributions | SLP eligible detail, CCD billed lines valued in AED, IT adjustments, OF-derived Manual/Spreadsheet, and separately approved sources. | Preserve rejected/unallocated amounts and non-value links separately. Do not create artificial balancing lines. |
| 5. Check coverage and duplicates | Compare source amounts, OF linkage status, repeated rows, currency and key ambiguity. | Identify both unmatched OF-side and unsupported/source-side records. No join fan-out or collateral subnominal leakage. |
| 6. Independent control | Generate exact-decimal signed AED sums, raw and presented differences, and qualifying blocks/warnings. | `TieOutFailed` if a required control fails. No Offset or Exception Pool movements from draft. |
| 7. Prepare offsets | Derive eligible unambiguous system groups and review proposals without committing. | Leave missing-ticket, ineligible, competing or unsupported items open or blocked according to policy; no financial event on proposal. |
| 8. Publish | Recheck active status, permission, expected run version, period continuity and valid tie-out; atomically publish run plus system offsets and open items. | Roll back or publish nothing on failure. A retry of the same command returns existing result only if already committed. |
| 9. Operate | Review proposals, manual offsets, Next month tags, ageing and control reports. | Unrelated users and periods remain available during worker failure or heavy processing. |

**Required separation of measures.** `entered_currency_amount` is comparable only with like-currency `billed_signed` on a CCD invoice. `charged_amount` is preserved as a separate operational attribute and never substituted into that check. `generated_aed` is the signed accounting basis for monthly control. `residual_aed` for an offset is the signed sum of group lines. The manual residual limit does not affect the release control. Store a raw high-precision value and a reportable AED value per approved rounding policy; never round each subtotal just to eliminate variance.

**End-of-period vs actual-date reporting.** A January exception worked in March retains its January origin period. If cleared in March, its reconciliation and Exchange Impact use the March actual offset date. Provide a latest current open view and, as proposed, an as-of view derived from event effective timestamps that can reproduce month-end reports. Later working activity should not rewrite an archived sign-off. If AED +0.01 remained from an offset, represent it once as an open carry impact, not as both a standalone carry amount and an additional summed report contribution.

**Illustrative roll-forward, not sample-file results.** M692 opens at AED +1,000.00 after July. August OF net movement is −200.00 and the August generated pre-offset detail ties at −200.00. An eligible group within that detail nets to +0.01. The remaining August detail is −200.01; the signed +0.01 impact restores the released August component to −200.00. The running open position is +800.00. If the independent OF August close is +800.00, closing variance is zero; if it is +799.95, show −0.05 closing variance separately although the monthly movement tied. If the group was offset on a later date, show that actual date on its impact while keeping its originating lines traceable.

### 15. CCD candidate selection contract

- **Search anchor:** Proposed association uses the selected OF period for the CCD priority sequence, and the OF invoice date for FX billing month. If Finance uses invoice month rather than run period for first lookup, document and configure that explicitly; never conflate the two implicitly.
- **Candidates:** Eligible official source versions only. Build pools at each priority by normalized invoice reference and billing currency. Retain carrier/acquirer context where it is available and reliable; don't reject or allocate on an unverified mapping.
- **Acceptance:** Test the current month's eligible group first. For an unresolved invoice, use the next priority only. Permit cross-period accumulation of demonstrably distinct business lines under the approved rule; do not select arbitrary subsets solely because their amounts sum to the invoice. If both an independently complete month and a cross-month set look valid while earlier rows remain unexplained, report the ambiguity rather than using a potentially duplicated set. Require sign/type consistency rules to be established for invoice vs credit notes.
- **Identity layers:** A file hash flags byte-identical reuploads; file ID plus row number gives lineage; an approved business key distinguishes duplicate versions or mirrored extracts from separate payment rows. A repeated ticket number or repeated amount alone is not a duplicate key. Same invoice plus two genuine tickets or two valid transaction events must not collapse by accident.
- **Result record:** Include OF invoice fingerprint, expected entered amount/currency, CCD candidate amount, variance, accepted source months, line IDs, chosen strategy, rule version, blocked stage and reason. Preserve alternative candidates for review without allocating their amounts.
- **Late input:** Upload a delayed next-month official file to the archive without converting provisional CCD into official rows. Flag impacted unresolved drafts by invoice reference, compare run versions, and let a permitted user recompute. If the month has already released, ordinary compute cannot replace that release or re-consume rows.

### 16. Operational exception and approval states

| Entity | Proposed states | Transition safeguards |
|---|---|---|
| Source version | Uploaded → Validating → Accepted / Rejected → Superseded | Only approved official versions enter generation. Superseding affects new runs and never rewrites frozen manifests. |
| Generation run | Draft → Queued → Computing → Tie-out Failed / Ready to Release → Released | Permit corrected version after failure. Serialize final release. `Cancelled` is terminal only if not published. |
| Reconciliation line | Open → Offset; reversal if authorised creates linked event | Pending proposal is not a cleared line. Prevent reuse in a second committed group. Preserve original signed value. |
| Offset proposal | Proposed → Approved and Committed / Rejected / Stale | Approval and offset commit must revalidate lines and rules; do not allow approval to succeed while financial commit fails. |
| Tag run | Queued → Validating → Calculated → Published / Failed | Publish by scope/version. Overlapping runs require ordering or conflict handling so an older lookup cannot overwrite a newer one. |

**Reason codes for UI and reports** (proposed): `FILE_REQUIRED`, `INVALID_SCHEMA`, `INVALID_AMOUNT`, `SCOPE_UNKNOWN`, `PERIOD_GAP`, `DUPLICATE_FILE`, `DUPLICATE_BUSINESS_ROW`, `OF_INVOICE_AMBIGUOUS`, `CCD_NO_MATCH`, `CCD_PARTIAL`, `CCD_AMBIGUOUS`, `NEXT_CCD_NOT_AVAILABLE`, `FX_RATE_MISSING`, `FX_RATE_NONUNIQUE`, `DOCUMENT_MISSING`, `MANUAL_SPREADSHEET_OVERLAP`, `OF_VARIANCE`, `CLOSING_VARIANCE`, `APPROVAL_REQUIRED`, `STALE_LINE`, `INACTIVE_SUBNOMINAL`, `NOT_AUTHORISED`. Store affected file/line or business key, signed exposure where known, status and next action. Severity is configurable with safe defaults: financial-control failures block release; informational tags do not.

## Part III — Application and data contracts

### 17. Page-by-page interaction design

**Navigation:** Portfolio | Inputs | Compute and Release | Exception Pool | Approvals | Offset Pool | Next Month Lookup | Reports | Administration. Global subnominal selection is a filter, not implicit permission. Keep the current period/subnominal visible above financial actions; a reviewer working across all subnominals must explicitly select the scope for release, offsets or tagging.

| Page | Defaults, columns and actions | Required behavior |
|---|---|---|
| Portfolio | Subnominal, type, status, latest released period, next expected, period OF movement, open AED, closing OF AED, variance, outstanding approvals. Defaults to active Exception; inactive/Credit accessible by filters. | Missing control displays `Not supplied`, not AED 0.00. Selecting a balance drills to exact filters and keeps a return path. |
| Inputs | Tab per Official Monthly / Official CCD Archive / Interim Tagging / Opening & Closing Controls. Role, file, coverage, official/provisional, uploader, validation, accepted/rejected rows, version. | Upload action has explicit acknowledgement of scope and data usage. Permit historic official CCD coverage even outside current run. Interim marked in title and badges, unavailable in monthly source selector. |
| Compute and Release | Period, active subnominals, expected next period, missing files, immutable manifest ID, stage status, source subtotals, entered-currency invoice variances, generated AED, OF AED, residual, blockers. Preview then release by selected subnominal. | Show queued progress with polling or refresh, not a blocked web request. Permission plus tie-out status gates button and server route. Signed-off output remains available after a later import. |
| Exception Pool | Default open, permitted portfolio view; filters for period, scope, canonical/raw document, invoice, RC, source, class, amount range, age and Next month. Columns also include balance, note indicator, row status, group ID if present and evidence. | Manual selection shows distinct documents, signed amounts, row versions, exact net and effective limit. Never auto-change selection after page refresh. For cross-document clearing request reason before commit. |
| Approvals | Pending proposals: source mix, group line count, signed values, residual, originating run, conflict indicator. Inspect rows, approve/reject with notes. | Reject does not clear. Stale proposal displays which line is unavailable. Closed proposal is searchable by audit trail. |
| Offset Pool | Actual offset date, subnominal, ID and prefix, origin, operator/approver, group amount, linked Exchange Impact, full document lines. | Do not allow money edits or erasing history. Reopen/reverse only by an approved correction workflow; until defined, disable. |
| Next Month Lookup | Target lookup month, selected/all active subnominals, CCD/SLP coverage, prior run, current job, coverage-warning banner, hits, blanks and overlaps. | Confirm scope before writing; prevent older result overriding newer successful version. A matched document carries the target-month tag. No money impact. |
| Reports | Period & subnominal filters, basis/currency, totals, counts, source/audit drillback, export jobs and result expiry. | Exports use the frozen report criteria and authorised projection; show a consistent as-of boundary. Do not send millions of rows to the browser. |
| Administration | Subnominal type/status, approved account mapping, group membership and scopes, release toggle, rate/rule versions, thresholds, opening cutover. | Log changes with effective date and actor. A status change while a job is queued must be rechecked before write. Threshold edits do not rewrite past events. |

**Report data sets and columns.** Monthly Tie-out: run, period, subnominal, OF net, source AED totals (SLP/CCD/IT/Manual/Spreadsheet/approved others), detail total, variance, flags, release actor and timestamp. Closing Roll-forward: baseline period/amount, each released movement, signed impact held open, book closing, actual open AED and variance. Unreconciled Items: open identity, originating month, age basis (proposed originating posting period with unknown labelled), signed AED and optional currency/RC, source/journal, Next month, notes and inquiry status. Offset Detail: ID, type, offset timestamp/date, signed original lines and balance transferred. Exchange Impact Daily: signed net per date and subnominal with contributions drill-down by ID; do not sum daily and detail rows together. CCD Exceptions: expected vs candidate billed amount/currency, periods searched, missing archive period, duplicate or ambiguous candidates. Upload and Tag Audit: file role/version, coverage, run scope, replacement counts and exceptions. Report totals must define included statuses; open amounts are not counted using invoice candidate links.

### 18. Persistent entities, keys and integrity

Physical types and exact names below are proposed. Production data should live in an approved shared service, not one copy per reviewer.

| Entity | Minimum fields and key | Integrity |
|---|---|---|
| Subnominal & account map | `subnominal_id`; nominal, display code, source account code, type, active flag, effective dates, rule profile. | Unique within nominal. Map values like OF `M692` and support `17029-692` only through explicit mapping. |
| Access group & grant | `group_id`, identity/provider ID, scope, permission, enabled, effective timestamp. | Apply action grant plus scope; reviewer scope does not automatically grant release. Explicit deny precedence is proposed and must be enforced consistently. |
| Source file/version | `file_id`, logical source key, coverage, official/provisional, SHA-256, version, state, row counts, object path, uploaded by/at. | Preserve originals; quarantine invalid versions. Byte-identical uploads don't cause a new effective import. |
| Run & release | `run_id`, nominal, subnominal, period, manifest, status, OF net, generated sum, variance, rule set, created by/at; `release_id`, active release version and publish actor/time. | Unique current release per subnominal and period. Snapshot all financial inputs. Lock scope for final re-check. |
| Invoice decision & candidate | `invoice_match_id`, OF anchor, reference/currency, expected/matched, search stages, outcome; links to CCD lines and source versions. | A candidate link is not a monetary allocation; accepted links must not duplicate amount-bearing rows. |
| Exception line | `line_id`, `release_id` or opening ID, `subnominal_id`, origin period, carrier, document ID nullable, source, raw class, normalized class, charge/billed/entered basis where relevant, signed AED, RC, lineage, state/version. | Retain immutable financial fields; mutable status/tag/note recorded as lifecycle data. No orphan operational records. |
| Offset and membership | `reco_id`, prefix/type, status, actual timestamp/date, policy version, user/approval, residual, `reco_id` + `line_id` membership. | One committed active offset membership per line; transaction locks members in stable ID order. |
| Exchange Impact | `impact_contribution_id`, `reco_id`, subnominal, actual date, signed contribution, linked open carry record or financial event. | One committed residual contribution per reconciliation; daily total derived from contributions; single financial representation in open balance. |
| Tag run/result | Run, selected scopes, month, source references, status; scoped line/document hit and source(s), matched month, published version. | Absence is blank in the current view. A scoped snapshot replaces the prior snapshot after validation. |
| Audit and notes | Event ID, actor/service, action, target, timestamp, result, correlation ID, reason; append-only note versions. | No sensitive payment identifiers in general logs. Define protected evidence access separately from broad viewing. |

**Amount representation:** Proposed PostgreSQL `NUMERIC` and Python `Decimal`; choose precision/scale after profiling real histories and aggregated volumes, preserving all source fractional digits. Use native date values and timestamp with timezone; derive actual business date in configured timezone (proposed `Asia/Dubai`). Explicitly retain currency basis even when an amount field is blank. The identity registry must separate OF journal document from operational ticket; a relationship is evidence, never a silent identity substitution.

### 19. Service boundaries, concurrency and security

| Operation | Request and response contract (proposed) | Commit rule |
|---|---|---|
| Register upload | Role, coverage, batch/scope metadata, upload identity → file/version and validation-job ID. | Idempotent for exact repeated content under same source scope; do not infer approval for conflicting archives. |
| Start compute | Period, selected subnominal IDs, chosen/available version IDs → one job per subnominal and a parent batch. | Freeze version choices before generation; report same-run duplicate attempts distinctly. |
| Release | Run ID, expected version, idempotency key → release ID, signed totals, counts and warnings. | Lock release scope, validate sequence and current permission, commit once. Retry after timeout using the same key. |
| Manual reconcile / approve | Subnominal, selected line IDs and versions, action/reason, proposal where applicable → reconciliation ID and signed residual. | Check active scope, callable action grant, policy snapshot and ownership of every line before committing all-or-nothing. |
| Publish tagging | Requested month, scope, interim source manifest → job result with replaced and cleared tag counters. | Publish new snapshot only for eligible scope and only after successful input validation; no cross-scope deletion. |
| Request report/export | Report name, authorised filters, as-of time/snapshot and output format → report job ID. | Validate permissions on request and again on download. Use bounded previews and expiring protected download locations. |

Use job-level staging distinct from released data. Queue workers can retry parse/profile steps using checkpoints but should not duplicate side effects; write financial operations in transactions with unique guards. Keep competing operations short, lock rows in stable order to reduce deadlocks, and return a useful conflict when stale conditions change. On worker restart, classify in-progress jobs by committed metadata. Provide dry compute/recompute without pool mutation. Protect uploads against untrusted formats, path traversal, unsafe archives/macros, and oversized or malformed input, with configured limits and isolation. Enforce server-side scope even when a browser submits arbitrary identifiers. Keep encrypted transfers/storage, controlled retention, backups, restricted audit data and corporate identity as deployment requirements to be reviewed with IT. Dev/test data should use approved representative extracts or explicitly approved test fixtures, not unrestricted production copies.

**Performance and diagnostics.** Build CCD invoice lookups on normalized reference/currency/coverage; prune by period before reaching old years. Use bulk staged writes and set-based validation instead of one request per invoice or ticket. Store active open-item search indexes (subnominal/status/document/period) without forcing full history scans. Give worker jobs stage duration, read/write counters, reject counts, retry category and resource usage; log IDs rather than raw financial evidence. Use report snapshots or explicit as-of filters for long exports. Set concurrency targets with Finance and IT from measured peak analysts, row distribution and acceptable response windows, not an invented service commitment.

## Part IV — Verification and rollout

### 20. Detailed acceptance scenarios

Each test should store input fixture IDs/versions, expected numeric results, actual result, rule revision and reviewer. Illustrative numbers below are test cases, not claims about live balances.

| Test | Setup and action | Pass criteria |
|---|---|---|
| T01 Opening | Import M692 cutover at July with known signed open rows; try mismatching control. | Accepted baseline ties, unmatched baseline cannot be signed off; original rows remain auditable. |
| T02 Sequence and scope | Queue September first with July released, then process a failing August; in parallel another subnominal is ready. | M692 September cannot commit; unrelated subnominal release proceeds. |
| T03 Monthly vs close | August generated −200.00 and OF −200.00; independent close differs by AED 0.05. | Monthly tie is separate from reported closing variance. No artificial balancing line or claim that close agrees. |
| T04 Missing controls | OF file missing, invalid or entirely no applicable rows; compare with a valid approved zero month. | Values and states distinguish missing from genuine zero. Never publish a fabricated zero. |
| T05 Fan-out | Single CCD line joins two OF lookup rows with conflicting invoice dates. | Block or explicitly resolve; no doubled billed or AED amount. |
| T06 Cross-month | OF invoice EUR 100, CCD EUR 60 current and EUR 40 previous, with a duplicate EUR 40 in older data. | Only distinct verified lines count and acceptance logs two months if policy enabled. Ambiguous identity stays open. |
| T07 Search order | Some invoices tie in current month, one only next month, one only older; defer next official upload then backfill. | Search only unresolved invoices through each stage. Missing-next message until official file exists; archive backfill does not rewrite released results. |
| T08 FX | CCD billed tie is exact but approved rate missing, duplicated, or differs by billing month; charge currency differs. | Charge not used for billed tie; missing/duplicate rate blocks AED path; the correct OF invoice month is used for approved FX. |
| T09 Manual/Spreadsheet overlap | OF row satisfies legacy Manual and Spreadsheet filters; another RC cannot parse as a document. | No double contribution. Invalid document flagged; amount not silently discarded. |
| T10 Class rules | Same document/subnominal with offset candidates from Sale, Refund and special sources. | Same-class only for auto, no Sale–Refund auto-offset, approval for special-source proposal. Different document never auto-clears. |
| T11 Tolerance | Compare two opposite signed lines leaving −0.02, −0.01, 0.00, +0.01 and +0.02, and lone +0.01. | Verified behavior at every boundary of the approved rounding/tolerance rule; lone line does not clear if opposite-sign safeguard approved. |
| T12 Approval race | Two reviewers select overlapping items for simultaneous approval/manual offset. | One financial commit per line; stale proposal cannot produce an impact or consume remaining members partially. |
| T13 Signed daily impact | Two groups +0.01 and +0.01; next subnominal −0.01; compare actual offset date to OF period end. | M692 daily +0.02, other subnominal separate. Evidence links to both groups. No backdating of impact into OF month-end. |
| T14 Release retry | Kill client after database commit and retry identical release. | Stable existing release ID, no doubled exceptions, Offset Pool lines or impact. |
| T15 Tags | July interim tags an open June item; December CCD/SLP lack it. Run December in M692 only, then simulate invalid source. | M692 old hit clears after successful replacement, out-of-scope tags unchanged, failed run preserves previous snapshot. Official/import replacement creates no new exception on its own. |
| T16 Authorization | Unassigned viewer attempts direct manual offset, reviewer attempts inactive action, assigned group lacks release toggle. | View allowed where scoped; all prohibited writes fail at server regardless of UI. |
| T17 Recovery | Stop worker mid-import/release/export, restart, and restore from approved backup in test. | Unreleased staging stays invisible; release either fully exists or does not; restart resumes or restarts without monetary duplication. |
| T18 Scale | Run production-shaped monthly millions alongside historical archive, users in same and different subnominals, and reports/exports. | No financial inconsistency, bounded worker/browser memory, acceptable latency and no double-clearing. Record rates and queue pressure against agreed targets. |

### 21. First M692 validation pack and sign-off

Request a complete aligned OF month and latest preceding opening pool reference; official SLP folder for the intended coverage; official CCD current/prior/next plus older lookup examples; separate IT exchange details and consolidated FX rate table; applicable OF-derived manual and spreadsheet examples; and the independent closing figure. Include a known valid invoice in the current file, a confirmed multi-month partial example, one failure with missing data, an approval-required offset, and a manual cross-document offset. Receivables is a separate test if enabled; do not silently pull October 2025 rows into a September 2026 check.

Finance signs off source contribution totals, opening cutover, monthly OF movement, closing check, rounding and grouping policy, and whether unresolved tickets can release. Technical acceptance separately verifies parser contracts, reruns and concurrency; do not interpret Power Query output parity alone as proof of accounting control or performance. Rollout order: read-only data profiling → audited M692 dry runs → restricted pilot release/offset/tagging → measured concurrent use → additional Exception subnominals after mapping approval → independent Credit design.

### 22. Open decision register with safe default

| Decision | Why it matters | Safe design until decided |
|---|---|---|
| AED 0.01 inclusive vs exactly AED 0.01; decimal rounding stage and mode | Changes auto-offset eligibility and accumulated impact. | Show proposed candidates; disable production auto-offset until signed off. Never borrow tolerance for OF release. |
| Can missing-ticket detail release when AED ties? How are zero-activity months proven? | A valid amount alone does not prove document coverage. | Mark unresolved and require explicit Finance approval policy; absence of entries is not a valid close. |
| OF closing control source and opening schema | Running total needs independent check and initial lineage. | Report missing control distinctly; no claim of close agreement. |
| CCD priority anchor, stable key, multi-month selection and corrected official version policy | Avoid two months counting the same underlying transaction. | Detect ambiguity; no unsupported automatic combination or silent release replacement. |
| Auto candidate horizon | Whether a generation run can use open lines from prior released periods or only the new batch was not specified. | Proposed first release auto-clear applies to newly generated lines only; historical open work stays untouched unless a separately approved rule includes it. |
| Manual limits, manual Sale–Refund policy and approved-proposal ID | Affects access, group restrictions and reporting. | Block unconfigured paths; keep automatic, user-created and system-proposed origins distinct. |
| Exchange Impact settlement/reversal, correction authority and reviewer segregation | Controls balance preservation and audit trail after sign-off. | No GL posting, correction overwrite or implicit re-clearing; require explicit approval workflow. |
| Interim retention, overlap and trade-off when one source is absent | Clearing previous tags against incomplete input can erase evidence incorrectly. | Validate required coverage for the requested scope; preserve previous snapshot on input failure. |
| Production sizing and Credit workflow | Neither capability has been validated. | Measure at realistic volumes before rollout; keep Credit out of Exception processing. |

# Build notes and CCD coverage

Source and Windows build kit, not a prebuilt executable. Python hosts the bundled HTML in pywebview with a JS/Python bridge, without launching a browser or listening on an HTTP port. On Windows the rendering dependency is Microsoft Edge WebView2 Runtime.

## Build

Extract on Windows x64 with Python 3.12 x64 and the `py` launcher, then double-click `Build_Windows_EXE.cmd`. The target is `dist/Project_17029_Desktop.exe`. Or commit the source (not finance data) with `.github/workflows/build-windows.yml` into an approved GitHub.com repository and choose Actions > Build Project 17029 Windows EXE > Run workflow. Download the successful artifact. The recipient does not need Python, but needs WebView2 Runtime. The EXE is unsigned. This is a local pilot that keeps its diagnostic inventory in `%LOCALAPPDATA%\Project17029\data`; not a shared deployment.

## Native CCD4009 .dlt upload

In Input Centre, select CCD and choose the original `.dlt` file. Select Official or Interim as appropriate and enter the source file's declared coverage month. Do not rename or convert the file. The app validates the file by its pipe-delimited CCD header and content, not its extension, and retains the original bytes. The current parser reads UTF-8 (with or without a BOM). Mixed valid Process Dates are reported without changing the file's coverage month.

## v2 scope and coverage

CCD coverage means the official source-file month you declare. Valid Process Dates may differ and are reported, not rejected. Keep the correct official coverage month: the lookup searches that month, not the row dates. Invalid dates still reject the upload with the row number. An identical official file cannot be registered under two months; older records remain in the database. Interim remains excluded from official lookups. A deliberately consolidated multi-period extract with no single official month still needs its separate official source-month exports for this pilot.

CCD rows with blank Sale/Refund retain the supplied Billed Amount sign, matching the legacy Power Query else branch. They are flagged in the upload audit, not relabelled as Refund. Nonblank unrecognized classes still fail validation. This diagnostic does not use rows to auto-offset.
# Original tickets and batch reconciliation

1. Back up the full data folder. Extract this source package and launch `Run_From_Source.cmd`. Use Settings to retain the existing local workspace. The schema changes are additive and old offsets are not regrouped.
2. In **Reissue Pool**, select **Load reissue files**, check the coverage month and choose an Excel workbook (`.xlsx`, active sheet) or UTF-8 CSV. Use the first row for `ORIGINAL TICKET` and `REISSUED TICKET`. Format both columns as text; keep leading zeros. Supply a consistent ticket format in source files. Repeating the same pair in a later upload does not add a duplicate. Conflicting mappings or circular links reject the complete upload. One original may have multiple descendants.
3. In **Exception Pool**, use **Show original ticket**, then refresh the view. The document number remains unchanged. A 10-digit number only links to a prefixed 13-digit number if the register identifies it uniquely. In **Reconciliation**, choose **Match by: Original ticket** to opt in; unmapped or ambiguous items stay open in this mode. Document number remains the default. Reconciliation never crosses subnominals. Only eligible Sale/Sale or Refund/Refund groups auto-clear; mixed-source matches remain proposals.
4. One automatic run or one approved selection creates one common reconciliation code per subnominal. The batch sums signed residuals using Decimal after validating tolerance separately for each match. If the selected treatment is with impact and the net is nonzero, one linked Exchange Impact line uses the actual offset date. For net zero or without impact, no line is created; the batch still records the signed difference. No changes to OF or monthly release thresholds. The **Offset Pool** gives the batch summary; its Excel export links each match and moved item to the common code.
5. **Document 360** shows any original or reissued ticket with its related lines from the Exception Pool and Offset Pool across subnominals.

Displayed monetary amounts in the tables use two decimals. This does not alter source amounts or the tolerance calculation. Wide tables show key columns and a Details control; the full identifiers remain in the detail view and exports.
