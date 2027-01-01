# Start here

## What this app does {#start}

The app explains the balance of account 17029, one **subnominal** at a time. Each month it compares what Oracle Financials (OF) has booked with the source files (SLP, CCD and Exchange IT). What has no counterpart becomes an **open line**, also called an exception. Open lines stay in the **Exception Pool** until something clears them.

The idea in five steps:

1. **Load** the files of the month.
2. **Generate** the exceptions. The app makes a draft and compares it with OF.
3. **Release** the draft. Its lines go into the Exception Pool.
4. **Reconcile.** Lines of a document that net to zero are cleared and go to the Offset Pool.
5. **Follow up** the rest: write remarks, give lines an account, and take them off with an entry.

One rule holds all the time: **the open lines of a subnominal total its closing balance in OF.** If they do not, the app shows the difference and its cause under [Difference with OF](#pool-gap).

> Nothing you do here posts anything in OF. Entries are saved as an Excel file, and somebody posts that file in OF.

## Your first day {#first-day}

1. Open the app. It knows you by your Windows account. If it says that your account is not enabled, ask an administrator to add you under [Staff](#staff).
2. Enter your name when the app asks for it. Others see it beside what you do. You can change it under [Settings](#settings).
3. Look at the three tabs at the top: **Dashboard**, **Debit** and **Credit**. Most of the work is under Debit.
4. Open [Overview](#home) to see where each subnominal stands, and [To do](#todo) for what waits.
5. Open [Exception Pool](#pool), enter a subnominal you know, and press **Refresh results**. Click a document number to see everything about it.
6. Press the **i** beside the title of any screen when you want to know what it is for. The guide stays open beside the screen while you work.

> Looking around is safe. The app always shows what will happen and asks before it changes lines.

## Find your way around {#around}

| Where | What it is |
|---|---|
| Tabs at the top | **Dashboard** has the figures. **Debit** and **Credit** each have the whole menu for their subnominals |
| Menu at the left | The screens, in the order of the work: Monthly close, Pools & matching, Registers, Insights, Setup. Administrators also have the Admin panel |
| Number beside a menu entry | How many things wait there |
| Magnifier, or **Ctrl K** | Jump to any screen or action by typing a part of its name |
| **Rows** | How many rows a list shows on a page |
| Palette | Colours and style of the app, for this PC only |
| **i** beside a title, or **F1** | The guide for the screen you are on |
| Bar under the tabs | A job that is running, with its progress. **Stop** ends it |
| **Users & locks**, bottom left | Who is working, and on which subnominal |

### Things that work the same everywhere

- **Lists** show one page. The Excel download always has every row that fits the filters.
- **View details** shows the columns that have no room in the list.
- **A document number** opens [Document 360](#doc360). **A Line ID** opens the comments of that line. **A Reconciliation ID** opens the reconciliation.
- **Dates** of OF are MM/DD/YY. Months are written YYYY-MM, for example 2026-09.
- **Amounts** have two decimals. AED amounts have their sign: a minus is a credit.
- **Searching a document:** `28582%` finds everything that starts with 28582, `%345` everything that ends with 345. `*` stands for one character. A ticket is found with and without its airline code.

## Words used in the app {#words}

| Word | Meaning |
|---|---|
| Subnominal | A part of account 17029, for example M164. Debit subnominals are reconciled with SLP and CCD, credit ones come from OF alone |
| OF | Oracle Financials, the ledger. Its closing balance is what the pool must agree with |
| SLP (SLP3209), CCD (CCD4009), Exchange IT | The source files of a month |
| Exception, open line | An amount that has no counterpart yet |
| Exception Pool | All open lines of the released months |
| Offset Pool | The lines that were cleared, with the reconciliation that cleared them |
| Receivables pending | Invoices that wait for the list of their documents, the breakup |
| Draft, run | The result of a generation, before it is released |
| Release | Adding a month of a draft to the Exception Pool |
| Line ID | The number of one line, for example `L000000001`. It never changes |
| Common Line ID | One ID for all Sale lines (S), Refund lines (R) or other lines (O) of a document, for example `S2858123456` |
| Reconciliation ID | The code of a reconciliation, for example `000004`. `000004/G002` is its second group |
| Exchange Impact | A line for a small difference, such as rounding or exchange rates |
| Final remark | What is concluded about a line, chosen from a list |
| Review comment | One of five headings. It follows from the final remark by itself |
| Registers | LG, RAF, Paid Seat, EMD, Reissue and Short / Over: files that help to explain a line. They are for information only |
| Original and reissued ticket | A ticket and the one that replaced it |
| Conjunction ticket | The next ticket number, issued together with the first |
| Entry | The accounting that takes reviewed lines off 17029 |
| Interim file | A CCD or SLP file that was loaded before the month was final |

## Who may do what {#rights}

Your group has one of four access levels. Your own level is at the top of [Settings](#settings).

| Level | What it allows |
|---|---|
| Viewer | Look at everything and export it. Change nothing |
| Operator | Work on the subnominals assigned to the group, and look at the others |
| Reviewer | Work on every active subnominal |
| Administrator | Work everywhere, and keep the setup, the openings and the Admin panel |

- Loading files and releasing a month need a permission of their own, given to a group.
- An administrator can switch off single features. What is off for you is not in your menu.
- Sections of this manual marked **Administrators** are for that level.

## Working together {#together}

Several people can work at the same time on one shared folder. What one saves, the others see within seconds.

- **Only one person at a time can change a subnominal.** Everybody can still look at it. If somebody is working on yours, a bar names them, and **Request access** asks them for it.
- Previews in Manual Reco and Reconciliation hold the subnominal while you have them open. Leave the screen when you are done. A hold also ends after 20 minutes without any input.
- **If the shared folder cannot be reached,** the app says so. You can look at everything, but nothing can be changed until it is back. The app connects again by itself.
- **Maintenance:** when an administrator plans it, you are told before it starts. Save your work; the app connects again when it is over.
- **Updates:** when a new version is offered, choose **Update now**. Your settings and the data stay.

# The month, step by step

## The monthly routine {#month}

This is the order for one month. Each step has its own guide.

1. **Load the files** in [Input Centre](#inputs): OF, SLP3209, CCD4009 and Exchange IT, together with LG, RAF, Paid Seat, EMD and Reissue. Check that no red mark is left for the month.
2. **Compare the files** in [Input File Review](#input-review), if you want to see differences before you generate.
3. **Enter the closing balances** in [OF Balances](#balances).
4. **Generate the exceptions** in [Generate Exceptions](#append). Work through **What can be done** if something does not agree.
5. **Release the month** on the same screen, under **Add to Exception Pool**.
6. **Reconcile by document number** in [Reconciliation](#reco). Do this before anything else: it clears what nets to zero.
7. **Run the computations** in [Computations](#compute): reissues, next month tagging, registers and other subnominals.
8. **Match by hand** what the reconciliation could not take, in [Manual Reco](#manual). Start with **Suggest matches**.
9. **Break up the receivables** in [Receivables Pending](#ar).
10. **Write final remarks** for what stays open, in the [Exception Pool](#pool) or [from Excel](#pool-notes).
11. **Generate the entries** for reviewed lines in [Entries](#entries), and post the file in OF.
12. **Check the result:** [Difference with OF](#pool-gap) should be zero. Save a copy of the month under [Reports](#reports).

> For a credit subnominal only the OF file is needed. Load it, enter the balance, generate, release, and break up the receivables.

## How do I ... ? {#howto}

| I want to | Go to |
|---|---|
| know everything about a ticket | [Document 360](#doc360) |
| decide in which order lines are matched | [Reconciliation](#reco), the tab **In steps** |
| see why a line has not been cleared | [Reconciliation](#reco), "What stays open, and why" after a check |
| clear a Sale against a Refund | [Manual Reco](#manual) |
| clear lines of two different documents | [Manual Reco](#manual) |
| divide a line over several documents | [Split lines](#pool-split) |
| move an amount from one document to another | [New lines](#pool-new) |
| write the same remark on many lines | [Comments and notes](#pool-notes) |
| give an invoice its tickets | [Receivables Pending](#ar) |
| undo a reconciliation | [Offset Pool](#offsets), "Reopen offset cases" |
| find out who did something | [Activity Log](#log) |
| check a long list of tickets in one go | [Bulk Lookup](#lookup) |
| follow a problem that has many documents | [Issue Groups](#issues) |
| choose the columns of my Excel file | [Exception Pool](#pool), "Your own layout" |
| go above a limit for one case | [Manual Reco](#manual) or [Generate Exceptions](#append), **Ask an administrator** |
| see what an Exchange Impact line is made of | Click its Line ID where it stands in place of a document, or its Branch in the [Exception Pool](#pool) |

## What can be undone {#undo}

| What was done | How to take it back |
|---|---|
| A reconciliation | [Offset Pool](#offsets): tick the group, **Check**, give a reason. The lines are open again |
| A split | [Split lines](#pool-split), while every part is still open |
| New lines that total zero | [New lines](#pool-new), while they are open and unchanged |
| A comment or final remark | Write it again. The [Activity Log](#log) shows who changed it and when |
| An entry | [Entries](#entries): **Cancel this entry**, before it is cleared |
| A line added for a difference with OF | [Difference with OF](#pool-gap), in the list of what was done before |
| A shared tag | [Shared tags](#pool-share): **Take the ticked back** |
| A wrong file | [Input Centre](#inputs): **Remove**, as long as no run has used it. Registers: **Remove** in the list of loaded files |
| A released month | It cannot be taken back. Correct its lines, or ask an administrator, who can restore a backup or start the subnominal again |

## When something does not work {#trouble}

| What you see | What to do |
|---|---|
| "... is in use by ..." | Somebody is changing this subnominal. Press **Request access**, or wait |
| The shared folder cannot be reached | Check your network. You can look, but not save. It comes back by itself |
| "Reconcile first" | A new month was added and documents already net to zero. Press the button in the bar. **Later** hides it for now |
| A file is refused | The message names the column that is missing or there twice. Other columns do not matter |
| A month cannot be ticked for release | Its OF balance is missing or differs ([OF Balances](#balances)), the month before is not released, or the difference is above the limit |
| "Selection or tolerance changed. Preview again." | Somebody changed one of the lines meanwhile. Preview again and confirm |
| A difference is above the limit | Press **Ask an administrator** and give a reason. The answer is under [To do](#todo) |
| A line is missing in the reconciliation | It may be in an entry, locked by an issue group, or waiting for documents. [Manual Reco](#manual) lists every line with a mark that says so |
| An Excel file cannot be replaced | It is open in Excel. Close it and save again |
| The app says it needs an update | Choose **Update now**. Without write access to its folder, use **Save it in another folder** |

If a message is not clear, note its exact words and what you were doing, and give both to your administrator.

# Dashboard and overview

## Dashboard {#dash}

The figures of debit and credit together. It shows one slide at a time, and nothing is changed here.

1. Choose a slide at the left, or go through them with the arrow keys.
2. Choose above the slide what it counts: **Subnominals**, **Values** (amount, how many, or both), **Count by** (documents or lines) and **Ages**.
3. Click any figure, bar or card to see the lines behind it. From there you can open a document or save the list to Excel.

- **Ages as on** starts with the end of the previous month. Choose today or any date instead.
- **Ageing by final remarks** is the slide for follow-up: who has to do what, and how old it is. When an administrator has switched it on, each remark opens to its comments.
- **Ageing by impact** sorts the open balance by what probably clears it. What no register explains is a possible effect on profit and loss.
- **Slides** chooses which slides and cards you see. Your choices stay on this PC.
- **Work the figures out again** reads everything anew.

## Overview {#home}

![The Overview](overview)

Where the work stands, for the tab you are in (debit or credit).

- **First card:** the last released month, and how many things wait.
- **Open exceptions:** the amount in AED, the number of documents in brackets, and the number of lines.
- **Receivables pending:** invoices without their breakup.
- **OF minus open pool:** should be 0.00. Click it to see the cause. Below it is what still has to be posted from Manual Reco.
- **Open balance by month:** choose **Columns**, **Line**, **Bars** or **Table**, and a subnominal. Click a month to see its lines.
- **Subnominals:** the state of each one. "Behind" means that others are released to a later month.
- **Registers** and **Monthly close:** the last files, and the steps of the month as buttons.

An administrator chooses the style of this page for everyone under [Settings](#settings).

## To do {#todo}

Everything that waits for you, in one list. The number in the menu says how many there are.

1. Read from the top. What is most urgent comes first.
2. Press the button of a line. It leads to the right screen with the filters already set.
3. When it is done, the line goes away by itself.

Typical lines: documents that are ready to be reconciled, months without their OF balance, entries that were found in OF, transfers from other subnominals, new shared tags, and cases above a limit.

# Monthly close

## Input Centre {#inputs}

![Input Centre](inputs)

Load the monthly files here, and see which are there and which are missing.

### Load the files of a month

1. Press **Load files** and pick all files of the month together. Any number, any kind.
2. The app recognises each file by its headings, not by its name. Check the type and the month it proposes for each one.
3. Load them. Each file is loaded on its own: one that is refused shows the reason and does not stop the others.

### Read the grid "Files by month"

| Mark | Meaning |
|---|---|
| Green tick | The official file is there |
| Orange mark | Only an interim file is there |
| Red cross | The file is missing |
| Dash | Nothing is needed |

Click a mark to see its files, or to load the missing one.

### Good to know

- **Interim files:** a CCD or SLP file loaded before the closing day (usually the 5th of the next month) is registered as interim. It is used for the next month tagging. Load the file again after the closing day.
- **A CCD file was issued again:** do not load it a second time. Use [CCD difference](#ccd-diff), which takes only what changed.
- **Active version:** when a file was loaded more than once for a month, choose at the top which one counts, then **Use this version**.
- **Register a source by hand** is for special cases: a file for some subnominals only, or one that replaces another.
- **Registered files** lists every file with who loaded it and when. **Download** gives back the original, **Remove** takes out a file that no run has used.

## CCD difference {#ccd-diff}

Use this when a CCD file was issued again after you had loaded the month.

1. Choose the month.
2. Press **Choose the newer CCD file**. The app compares it line by line with what is loaded.
3. Look at the new, changed and missing lines, and load the difference.
4. Generate the month again, if it is not released yet.

- A changed line takes the place of the old one, so nothing counts twice.
- Lines that the newer file does not have stay, unless you tick to take them out.

## Input File Review {#input-review}

Compares the files of a month with each other, before or after you generate. Nothing is saved or posted.

1. Enter the **Subnominal** and the **Accounting month**. The files of the month are listed.
2. Tick the files to use. If a source comes in several files, tick all of them.
3. Press **Compare**.
4. Open a comparison with a difference. It shows the items that do not agree.

- Each comparison has a left and a right side, both written as formulas like in Excel. **Change** and **New comparison** adapt them, for everybody.
- **Save to Excel** keeps the result.

## Exchange Rates {#rates}

Monthly rates to AED, used when the rate of OF does not give the amount OF booked.

1. Press **Load rate files**. The file needs the columns Currency and Rate (AED for one unit), and Month, unless the whole file is for one month.
2. Check with **Search rates**.

- A rate that is loaded again replaces the earlier one for generations from then on.
- A wrong file can be moved to another month or removed in the list **Loaded files**.
- Which rate is used is chosen under [Generate Exceptions](#append).

## OF Balances {#balances}

The closing balance of each subnominal as OF shows it. A month can only be released when its balance is here.

1. Press **Download the list to fill in**, enter the balances, and press **Load the filled list**. Or paste cells from Excel, or type into the table and press **Save what is typed**.
2. Compare **OF balance** with **Expected**, which the app works out from the movement in OF. The **Difference** should be zero.

- Entering a balance again replaces the earlier value. **What was loaded** keeps all of them.
- If a balance differs, check first whether the right OF file is loaded for the month.

## Generate Exceptions {#append}

![What to enter for a generation](append)

Makes the draft of a month from the files and compares it with OF. Nothing reaches the pool until you release it.

### Generate

1. Enter the subnominals, separated by commas, and the month. **To accounting period** follows **From accounting period**.
2. Leave the ticks as they are, unless you know that you need another choice (see below).
3. Press **Generate exceptions**. You can use other screens while it runs.
4. Look at the result. Each month should agree with OF.

### When it does not agree

**What can be done** lists each problem: what it means, how much it is, how to correct it at the source, and a solution that can be used now. Tick the solutions you accept and press **Generate again with the ticked solutions**. No solution changes an amount; what is missing comes from what OF booked.

### Release the month

1. Under **Add to Exception Pool** the months that agree are ticked already.
2. For a small difference, choose whether it becomes an Exchange Impact line, and give a reason.
3. Press the button to add the months.

If the difference is above the limit, press **Ask an administrator**. The permission counts for this draft only.

### The ticks

| Tick | When to use it |
|---|---|
| Use 123456789 for missing SLP documents | SLP lines have no document and the month has to go on |
| Use the interim CCD of a month without its official file | The official CCD file is not there yet |
| Take the CCD lines of an invoice that does not agree | The CCD lines come in, and only the difference waits under Receivables Pending |
| Use the uploaded exchange rates for every invoice | The rates of OF are not to be used at all |
| Use the uploaded exchange rates only where there is an exchange difference | The usual choice: OF first, the uploaded rate where it comes nearer |

### If a month cannot be generated at all

**Upload the exceptions of a month from Excel:** press **Download the template**, fill it, and press **Upload the filled template**. The upload is checked against OF and becomes a draft like any other. **Edit in Excel** on a draft starts from its lines.

# Pools and matching

## Exception Pool {#pool}

![The Exception Pool](pool)

All open lines of the released months. This is where most of the daily work starts.

### Find lines

1. Enter what you look for: subnominal, period, document or invoice, final remark, account or order code.
2. Press **Refresh results**. Amount and number of lines are shown above the list.
3. Click a document to see everything about it, or a Line ID to write its comments or split it.

### Work with several lines

Tick lines, on as many pages as you like. Buttons appear above the list: give them an account, share a tag, add them to an issue group, or attach files.

### The buttons above the filters

| Button | What it is for |
|---|---|
| [Computations](#compute) | Work out reissues, next month tags and register values |
| [Register values](#pool-registers) | What the registers hold for the open documents |
| [Accounts for entries](#pool-tags) | Say where a reviewed line goes |
| [Split lines](#pool-split) | Divide a line over documents |
| [New lines](#pool-new) | Add lines that total zero |
| [Comments and notes](#pool-notes) | Write texts, for one line or many |
| [Checks](#pool-checks) | Tickets in several subnominals, and conjunction tickets |
| [Shared tags](#pool-share) | Tell other subnominals what you did |
| [Difference with OF](#pool-gap) | Why the pool and OF differ |

### Your own layout

**Columns and filters** chooses which columns the list shows, in which order and with which headings, and which filters stand above it. Save it under a name. Tick **Everyone can see and use it** to share it. An administrator can make one the default for everyone; what you choose yourself counts only for you.

A layout of the Excel file can also have columns of your own: **Add a fixed text** makes a column with a heading and the same text on every line, for example your team. Leave the text empty for a column that is filled in by hand, such as "Checked by".

### Download

1. Press **Download Exception Pool (.xlsx)**.
2. Check the lines: the filters are those of the list, and you can change them for this file.
3. Choose a layout for the columns, or make one with **Make or change a layout**. The register values can stand beside the columns, on a sheet of their own, or be left out.
4. Press **Save the Excel file**.

> The first row of the file says it, and it is important: registers are for information purposes only and should not be used for tagging without review.

### Good to know

- Scroll the list to the right to see the register values of each document.
- **Next month** says that the document is in the files of the next month, so it will probably clear then.
- A green or amber mark under "From other subnominals" says that an entry of another subnominal will bring an amount here. Click it to choose the line it is for.
- An Exchange Impact line has no document. Click its Branch to see where it comes from.

## Computations {#compute}

Works out what stands beside the open lines. No line is changed.

1. Tick the subnominals and what to compute.
2. Press the button **Run for ... subnominals**. It runs in the background.
3. When it is done, open the [Exception Pool](#pool) or press **See the register values**.

| Computation | What you get |
|---|---|
| Reissues | The original ticket of each open document |
| Next month tagging | Whether the document, or a ticket linked to it, is in the files of the next month |
| Registers | What LG, RAF, Short / Over, Paid Seat and EMD hold for it |
| Other subnominals | Whether it is open in other subnominals too |

- Run it after a month was released, and again after new register files were loaded. The table says what is out of date.
- **Only what is not up to date** keeps a second run short.
- **Final remarks from the next month tag** proposes remarks from the tagging. You see every line before you save.

## Register values {#pool-registers}

What the registers hold for each open document, and for its original and reissued tickets.

1. Choose a subnominal and press **Show**.
2. Choose a register, for example the documents that are found in RAF, or **In none**.
3. Save the list to Excel if you want to work on it there.

- The values are as they were computed last. **Compute them again** brings them up to date.
- LG, RAF and Short / Over are in AED. Paid Seat and EMD are in the currency of their file.

> Use the values as a hint. Look at the document before you give a line an account because of them.

## Accounts for entries {#pool-tags}

Says what each reviewed line is taken to: RAF, LG, Revenue, Exchange or another subnominal. The line stays open until its entry is posted.

### A few lines

1. Tick the lines in the Exception Pool and press **Give them an account**.
2. Choose the account and a final remark, and press **Save**.

### Many lines

1. Under **Many lines by Excel**, choose the lines, and tick the accounts that need an amount column.
2. Press **Download the Excel list**. Choose an account in the column Entry, or enter an amount for each account if a line goes to several.
3. Press **Load the filled list**. The app checks it and shows the result before anything is saved.

- A line with several amounts is split into one line for each account. What is left over becomes a new open line.
- `[CLEAR]` under Entry takes an account off again.
- The next step is [Entries](#entries).

## Split lines {#pool-split}

Divides an open line into parts, for example over several tickets. The parts always total the line.

### One line

1. Enter the **Line ID** and press **Show the line**. Or click a Line ID in the pool and choose to split it there.
2. Enter the document and the amount of each part, or paste them from Excel.
3. Let the last part take the rest, check, and confirm with a reason.

### Many lines from Excel

1. Press **Download the template with these lines**. Each row is one part.
2. Enter the document and the amount of each part. One amount for each line may stay empty: it takes the rest.
3. Press **Load the filled file**, look at the check, and confirm.

- The document of a part can be new. It does not have to be in the pool.
- **Latest splits** undoes a split while all its parts are open.
- After a split, **Match them in Manual Reco** opens exactly the new parts.

## New lines {#pool-new}

Adds lines that total zero, for example to move an amount from one document to another.

1. Enter the **Subnominal** and the lines with their documents and amounts, or paste them from Excel.
2. **Add the opposite line** writes the counterpart for you.
3. Give a reason and press **Add the lines**. This works only when they total 0.00.

- The balance with OF does not change, because the lines total zero.
- **Added before** lists them. A set can be taken back while its lines are open and unchanged.

## Comments and notes {#pool-notes}

The texts of a line: comment, final remark, notes, and two more free texts.

### One line

Enter the **Line ID** and press **Load line**, or click a Line ID in the pool. Write and save. **Who did what...** shows everything that was done with the line.

### All lines of a document

Under **All lines of a Common Line ID**, enter for example `S2858123456`. The text goes to every open Sale line of that document, in every month.

### Many lines from Excel

1. Press **Download the template with these lines**.
2. Write in the yellow columns. An empty cell leaves the text as it is, and `[CLEAR]` removes it.
3. Press **Load the filled file**, look at the check, and confirm.

A list of your own works too, if it has a column with the Line ID, Common Line ID, document or invoice.

- **Final remark** is chosen from a list, which an administrator keeps. It decides where the line stands on the Dashboard. Everything else belongs in the comment.
- "Reviewed and cleared in" with a month can always be written.

## Checks on open lines {#pool-checks}

Two searches for mistakes and matches. Nothing is changed.

1. Choose the check and, if you like, a subnominal.
2. Press **Run the check**.

| Check | What it finds |
|---|---|
| Open in more than one subnominal | A ticket that is open in two subnominals. If both net to zero, one side was probably booked to the wrong one. Correct it in OF |
| Conjunction tickets | A ticket and the next number, both open with opposite signs. They may belong together |

## Shared tags {#pool-share}

When a document is open in several subnominals, tell the others what is done about it, for example that the entry is taken.

1. Tick the lines in the Exception Pool and press **Share a tag**, or open the tab with that name here.
2. Choose what the others see: the final remark, the account with its entry, or a text of your own.
3. Press **Check**, then share.

- The others see it beside the document in their Exception Pool. It is information only.
- **From others** lists what is new for you. **Mark all as seen** clears it from To do.
- **Shared by us** lists your own. **Take the ticked back** removes them.

## Difference with OF {#pool-gap}

The open lines of a subnominal should total its closing balance in OF. If not, this screen shows the difference and its parts.

1. Press **Open** beside the subnominal.
2. Read the parts: accepted at a release, reconciliations saved without a line, manual differences waiting to be posted, lines counted twice, or not explained.
3. If a part is correct as it is, tick it, give a reason, and add an Exchange Impact line for it.

> Find the cause of a part that is not explained before you add a line for it. Above the limit only an administrator can add it.

## Reconciliation {#reco}

![Reconciliation](reco)

Clears the open lines of a document that net to zero, or within a tolerance. Run it first after every release.

There are two kinds, as tabs at the top. **Standard** decides by itself what belongs together and asks for the rest. **In steps** works through rules in an order that you can see and change.

### Standard

1. Enter the **Subnominal**. Leave **Match by** on Document number for the first run.
2. Choose the tolerance, and what happens with a small difference that is left.
3. Press **Check what would be reconciled**. Nothing is changed yet.
4. Look at the figures: documents, lines, difference, and **What stays open, and why**. **Download the details (.xlsx)** has every line.
5. Press the button that offsets them. Exactly what was shown is done.
6. Look at **Pending proposals**. These are matches the app is not sure about. Tick and approve them, or leave them open.

### Which matches need your approval

- Sale lines that net among themselves, or Refund lines that do, are offset at once.
- A Sale or Refund that nets only together with a receivable, spreadsheet or manual line becomes a proposal.
- A Sale against a Refund is never taken by the standard run. Use [Manual Reco](#manual), or the step "The whole document" of **In steps**.
- **Offset without approval** says how far the app may go by itself.

### Match by

| Choice | What it does |
|---|---|
| Document number | The usual run. Always the first |
| Original ticket | Also matches a ticket with the one it was reissued from. Needs the reissues under [Computations](#compute) |
| Conjunction tickets | Proposes a ticket with the next number. Always for approval |

### In steps

1. Open the tab **In steps** and enter the **Subnominal**.
2. Look at **Steps that run, in this order**. They run from the left, and what one step takes is gone for the next.
3. Press **Check what would be reconciled**. Beside each step you see how many matches it finds. Nothing is offset yet.
4. Press the button that offsets them. Nothing waits as a proposal here: what was shown is done.

### Change the steps

![The steps, opened at the right](steps)

The steps are in a slim bar at the right of the screen. The number on it says how many run. A usual run does not need it.

1. Click the bar, or **Change the steps**. The list opens beside your work.
2. Tick what you want, and move a step with the arrows or by dragging it.
3. Choose the rule of each step: **Within the tolerance**, or **Only at 0.00**.
4. Check again. A change closes what was checked before, because it is not true any more.
5. **Hide** or Esc closes the list. An order that is not saved counts until the app is closed, and the screen says so.

| Step | What it takes of a document |
|---|---|
| Sale with Sale, Refund with Refund | All its open Sale lines, or all its Refund lines, when they net |
| Sale with Others, Refund with Others | These lines together with all its receivable, spreadsheet and manual lines |
| Others with Others | Its receivable, spreadsheet and manual lines among themselves |
| The whole document | Everything that is still open of it, also a Sale with a Refund |
| A part of the lines | The same five again, but only some of the lines have to net: two lines first, then the fewest that do, the oldest first. The others stay open |

- **Save as my order** keeps the order for you. **Back to the order of everyone** drops it again.
- **Set for everyone** is for administrators, and for those who were given it under [Features](#features).
- The steps for a part of the lines are off at first. Use them last, and look at the matches before you confirm: equal amounts can be a coincidence.

### Good to know

Lines that are kept for an entry or locked by an issue group are left alone. **Ready to be reconciled** lists the subnominals where a run would find something.

## Manual Reco {#manual}

![Manual Reco](manual)

Match lines yourself: a Sale with a Refund, lines of different documents, or parts of a document.

### With suggestions

1. Enter the **Subnominal** and press **Suggest matches**.
2. Look at the lines of a suggestion and tick the ones you accept.
3. Confirm with a reason.

### By hand

1. Enter the **Subnominal** and press **Find open lines**.
2. Write a part of the text above any column to filter. Tick the lines.
3. Press **Preview selection**. The net difference has to be within the tolerance.
4. Give a reason and press **Confirm and move to Offset Pool**.

### Small differences

A difference does not become a line at once. It waits in the **Manual reco impact pool** at the bottom of the screen. Post several together with **Post all waiting as one line**.

### Limits

The tolerance has a maximum. It can be higher when many lines are selected. Above it, **Ask an administrator** sends exactly this selection with your reason. When it is allowed, you can confirm it once.

### Good to know

- Every line of the Exception Pool is listed. A mark says when a line is in an entry, waits for documents, is locked by an issue group, or is an Exchange Impact line.
- **Columns** chooses what the list shows.

## Entries {#entries}

![Entries](entries)

Takes reviewed lines off 17029. The app writes the accounting, you post it in OF, and the app finds the posting and clears the lines.

### Before you start

The lines need an account ([Accounts for entries](#pool-tags)) and usually the final remark "Reviewed entry to be generated".

### Make an entry

1. Open the tab **New entry**, choose the subnominal and the remark.
2. Press **Preview the entry**. Untick a document to leave it out.
3. Press **Generate the entry**, and save it to Excel.
4. Post the file in OF as a spreadsheet. **Leave the reconciliation codes and the amounts as they are.** The app finds the posting by them.

### After the posting

1. When the next OF file is loaded, the app looks for spreadsheet postings with the same reconciliation code and the same amount, and takes the OF document number from there. The entry ID is not needed in the description.
2. When that month is released, the [Reconciliation](#reco) clears the lines against the posting. **Clear** does it from the list.

- Until then the lines stay in the pool and are kept for the entry.
- **If a posting is not found,** for example because it was posted with another amount: enter the number under **Enter OF references by hand**.
- The preview tells you when a document is open in another subnominal with exactly the opposite amount, although the entry does not take it there. Check first where it belongs.
- **Who is told about it:** only the subnominals you chose on the lines, and only about the documents they receive. They find them under Allocation. To tell others with the same documents too, tick **Also tell subnominals this entry does not go to**. They see it for information and have nothing to allocate.
- Click an entry to see its lines, what was posted, and whether both agree. **Cancel this entry** is there too.

### Allocation

Entries of other subnominals that bring an amount to yours. A document that was given to another nominal is not listed, also when you have the same document open. When exactly one line fits, it is kept for the entry without asking. For the others press **Choose the lines** to say which open lines it is for. When the posting arrives, it clears them.

## Offset Pool {#offsets}

What was cleared, by which reconciliation, when and with which difference.

1. Search by subnominal, period or document, and press **Refresh offsets**.
2. Click a **Reconciliation ID** to see its lines and who made it.

### Reopen a case

1. Tick the groups, or enter their codes under **Reopen offset cases**, for example `000004/G002`.
2. Press **Check** and read what will happen.
3. Give a reason and confirm. The lines are open again, and an Exchange Impact line of the group is taken back.

- A code without a group, such as `000004`, means every group of it.
- A case in the archive has to be brought back first.

## Issue Groups {#issues}

Follow a problem that has several lines or documents, also across subnominals. A group changes no amount.

1. Press **Open a group** and give it a title.
2. Add lines: tick them in the Exception Pool and press **Add to an issue group**, or paste documents, invoices or Line IDs into the group.
3. Follow it: open and cleared amounts, movement, ages, the cases that cleared lines, comments and files.

- A document in a group brings all its lines, also those of later months.
- **Lock** keeps the lines from the automatic reconciliation, or from any matching outside the group.
- **Reconcile within the group** matches only its own lines.
- **Comment on all open lines** writes one text on all of them, or on those you tick.
- Attach files, for example a mail or a screenshot. Close the group when the matter is solved.

## Receivables Pending {#ar}

![Receivables Pending, with the manual invoice file](ar)

Invoices that are released but wait for the list of their documents. Each part becomes an open line; the total stays the same.

| Way | When to use it |
|---|---|
| **Split** in the list | One invoice, or only some of its documents |
| **Manual invoice file** | You have the workbook with the billed documents |
| **Choose Receivables breakup file** | You have a complete breakup in the format of the app |
| **Break up from CCD** | The invoice is in the CCD files that are loaded |

### Split one invoice

1. Press **Split** in its row.
2. Enter the documents with their entered value (FC). The AED follows at the rate of the line.
3. What you do not enter stays pending as the rest of the invoice.

### With the manual invoice file

1. Open the tab **Manual invoice file** and press **Choose the manual invoice file**. Choose the sheet, usually 17029 or 17029-WP R.
2. If a word for Sale or Refund is not known, say once what it means.
3. The app lists the pending invoices it found in the file. Open one to see its lines.
4. Untick what does not belong. If the amounts agree, load it. If a small difference is left, add a line for it or spread it over the lines.
5. Load the lines to the Exception Pool, or keep the invoice for cleaning.

- The app remembers the lines it took. An updated file brings only what is new.
- **In cleaning** holds invoices whose lines you still want to correct or divide. Load them to the pool when they are right.

### Manual items

SLP lines that name no ticket. They wait here for their documents in the same way.

**Download to Excel (.xlsx)** has separate sheets for invoices that are fully pending and for those with a part of their breakup.

# Registers

## LG Pool and RAF Pool {#lg raf}

The monthly LG and RAF lines of SLP. They help to explain an open line and are for information only.

1. Load a file with **Load LG files** or **Load RAF files**, or with all others in the [Input Centre](#inputs).
2. Search by ticket or coverage month.
3. Run the registers under [Computations](#compute), so that the values stand beside the open lines.

- **Loaded files** moves a file to the right month or takes it out, with a reason.
- Administrators set which accounts belong to LG and to RAF.

## Paid Seat {#paid}

Refund requests of paid seats, with their amounts in the currency of the file.

- The file needs the columns Requested Refund Document, Refund currency, OST Amount and Refund status.
- The Exception Pool shows the OST Amount of requests with the status Accepted.
- Load with **Load Paid Seat files**. Correct a wrong month under **Loaded files**.

## EMD {#emd}

EMDs by coupon, with their gross prorate value.

- The file needs the columns Document (the EMD number), Coupon No, Prorate currency and Gross prorate value. The month comes from Month of Uplift.
- The number of an EMD is the document number of its exception.
- Load with **Load EMD files**. Correct a wrong month under **Loaded files**.

## Reissue Pool {#tickets}

Which ticket was reissued from which. The app uses it to find the original ticket, to match by original ticket, and to tag the next month.

- The file needs the columns ORIGINAL TICKET and Document. Keep the ticket numbers as text.
- Load with **Load reissue files**. Links that are there already are skipped. A link that contradicts another one stops its file.
- Run the reissues under [Computations](#compute) after loading.

## Short / Over {#short}

The short and over collection of an account, as a complete snapshot.

1. Enter the nominal, the sub nominal and the extract date.
2. Press **Choose CSV and preview**, check, and confirm.

The new snapshot replaces the earlier one of this account only. **View** also shows what was cleared since and the earlier snapshots.

# Insights

## Document 360 {#doc360}

![Document 360](doc360)

Everything the app holds about one ticket, document or invoice: open and cleared lines in every subnominal, original and reissued tickets, registers, source files, comments, groups and files.

1. Enter the number and press **Search**. Or click a document number on any screen.
2. Read **where it stands** at the top, then go to a part with the buttons.
3. Save the result with **PDF report** or **Excel report**.

- Write `*` for a character you do not know, at most two: `28582123*5`.
- **A Line ID** works too. For an Exchange Impact line it shows the reconciliations, the released month or the reopened case behind it.
- Tick **Also look inside the uploaded OF, SLP, CCD and Exchange IT files** to see the source lines. This takes longer.
- Old months may be in the archive. Tick **Look in the archive too** to search them as well.

## Reports {#reports}

| Report | What it shows |
|---|---|
| Reconciliation summary | Closing balance in OF, open and cleared lines, and differences, by subnominal |
| Monthly by Final remarks | Open lines by month and final remark |
| Open-item ageing | How old the open lines are. Choose the date: previous month, today, or any other |
| Lines by upload month | All lines of some months, open and cleared together |
| Period transactions and files | The lines and files of one accounting month |
| Saved as on a date | Keeps the state of today, so that you can open it later or compare two dates |
| Custom reports | Build your own table from fields, filters and totals |
| Relationships | The links between tables that custom reports use. Administrators can change them |

> Save a report as on a date at each month end. It is the easiest way to show later what the position was.

## Bulk Lookup {#lookup}

Checks a long list of documents, tickets or amounts against any table in one go. Nothing is changed.

1. **Choose Excel or CSV file**, or paste your values.
2. Choose the table to look in, for example the Exception Pool or the RAF Pool.
3. Say what has to match, for example "Document is the same document or ticket as" your column.
4. Choose the columns to show, run it, and save the result to Excel.

- The result says for each of your values whether it was found, and how often.
- Save a setup that you use often under a name.

## Activity Log {#log}

Who did what and when: months, reconciliations, splits, comments, entries, files, limits and settings.

1. Choose the kind, the person, the subnominal, the dates, or enter an ID.
2. Press **Show**. Click an ID to open what it stands for.

- For one line, use **Who did what...** under [Comments and notes](#pool-notes).
- Actions of earlier versions are there as far as they were recorded. Some have only a date, or no name.

## Jobs {#jobs}

What this window is working on, and what it has finished since it was opened.

- **Stop** ends a job. What it had already saved stays.
- Some jobs cannot be stopped half way, such as restoring a backup.
- Jobs of other PCs are not listed. See **Users & locks** at the bottom left.

# Setup

## Opening & Subnominals {#admin}

Every subnominal with its opening, its balance and its settings.

### Register a new subnominal

1. Press **Register a subnominal**.
2. Enter the subnominal, the last closed month and its closing balance in OF.
3. Press **Download Excel template**, enter the items that are open at that date, and upload it. The items have to total the balance.
4. Check and register. Its months can be generated from then on.

If you do not have the items yet, tick **I do not have the breakup yet**. The balance becomes one line, and its documents can be loaded later, all at once or in parts.

### Good to know

- Choose a subnominal in the list for its balance movement, its opening and its settings.
- **Debit or credit** and the link between both are in the settings of the subnominal.
- **Where they take part** leaves a subnominal out of the reconciliation, the Dashboard, the Overview or the reports. Nothing is deleted.
- **Delete or start again** is for administrators. It shows what would go. Save a backup first: it cannot be undone.

## Accounts & final remarks {#accounts}

The lists the others choose from. Everybody can see them, and administrators keep them.

| Tab | What it holds |
|---|---|
| Accounts | What a line can be taken to, with nominal, subnominal and description. **Enter the nominals before the first entry** |
| Final remarks | The texts of the drop-down for final remarks |
| Review comments | Which final remark belongs to which of the five review comments |
| Subnominals | Where an amount can be transferred to |
| Entry file | The columns of the Excel file of an entry. Set them once to what the upload in OF needs |
| Options | Final remarks from the next month tag, and shared tags |
| Changes | Who changed what |

Texts such as `<MONTH>` or `<DOC>` are replaced by their value. The list below the accounts says what each one stands for.

## Settings {#settings}

- **Your name:** how others see you.
- **Appearance:** theme, page style and motion, for this PC only. Turn off **Glass blur and motion** if the PC or the remote connection is slow.
- **Style of Excel exports** and **Document numbers in Excel exports:** how your downloads look.
- **Connection** and **Data folder:** where the data is. Change these only together with your administrator.
- **Storage:** how much space is used, and what can be cleared.

For administrators:

- **Names and Overview:** the title, the subtitle and the app name, and one of three styles of the Overview. They count for everyone.
- **Logo on the reports:** no logo, the one of the app, or your own.
- **Backup and restore:** **Create workspace backup (.zip)** saves everything in one file. Do it before large changes, and keep a copy in another place. **Restore from a backup** first shows the differences.

# Admin panel

## Staff {#staff administrators}

Who can use the app.

1. Create the groups first: **Add a group**, with an access level, the subnominals, and whether it may release a month and load files.
2. **Add a person** with their Windows account, as their Settings screen shows it, and put them in a group. **Add several people** takes a list from Excel.

- Untick "Enabled" to stop somebody for a while. What they did keeps their name.
- You cannot take away your own administrator access.

## Features {#features administrators}

Switch off what somebody does not need. Everything is allowed until you untick it.

1. Choose **Everyone**, **A group** or **A person**.
2. Untick a feature, or only a part of it. It counts within seconds on every PC.

- What is off for everyone stays off, also for administrators.
- A tick never gives more than the access level allows.
- A few rights belong to administrators until you give them to somebody, such as setting the order of the reconciliation steps for everyone. They are not ticked at first: tick them for everyone, a group or a person.
- **Options for everyone** at the top switches whole functions on or off, such as the comments under each final remark on the Dashboard.

## Limits {#limits administrators}

How large a difference may be before it needs you.

- **Manual Reco tolerance:** the maximum a user can enter, and the largest small difference in a manual invoice file.
- **Largest difference with OF:** what can be accepted when a month is released.
- **By the number of lines:** **Add a step** to allow more for many lines, for example AED 5.00 from 50 lines on. A step can only raise the limit.
- **Cases above a limit:** look at the lines of a case, then **Allow** or **Refuse** it. A permission counts once, for exactly these lines.
- **Closing day of a month:** from this day of the next month on, CCD and SLP files count as final.

## Archive {#archive administrators}

Puts old months away, so that searches and reports have less to read. Nothing is deleted and no balance changes.

1. Press **Check the open lines** to see whether open lines still name documents of these months.
2. Tick the months, and press **Put in the archive** with a reason.

An archived month is used nowhere, except in Document 360 when its tick says so. **Bring back** makes it usable again at once.

## Maintenance & updates {#maintenance administrators}

### Maintenance

Before you change anything in the shared folder, enter the start, the duration and the reason, and press **Plan it**. Everyone is warned and then disconnected while it runs. You stay connected. End it on the same screen.

### Hand out a new version

1. Press **Choose the new EXE**. Its list of improvements is filled in.
2. Choose whether it is optional or mandatory, and publish it.

Every other app then offers the update and installs it by itself.

> Update all PCs that share a folder within a short time. Start the new version yourself first.

## Financial Year {#year administrators}

Only for a workspace that closed a financial year with an earlier version. It shows the closed years, and can take the latest closing back. All other workspaces do not have this screen.
