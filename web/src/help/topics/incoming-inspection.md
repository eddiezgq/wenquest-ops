---
title: Incoming inspection
group: Quality
order: 3
summary: Sampling table, inspection plans, inspecting a lot and deciding.
video: incoming-inspection
needs: quality:view
try:
  - id: open
    text: Sign in as **Jordan** (Quality). Open *Incoming inspection* in the sidebar.
    to: /quality/iqc
    expect: under *Lots waiting*, the CBL-12-50 receipt with "no plan"; under *Inspections*, a BOX-12 lot "signed, to decide" and an OUTLET-DUP lot "in progress".
    tour:
      - target: '[data-help="iqc-tabs"]'
        text: Inspections, plans, the company's sampling table and the inspection levels.
      - target: '[data-help="iqc-waiting"]'
        text: Receipt lines of items to inspect on receipt. Items with a plan in use can be sampled here.
      - target: '[data-help="iqc-inspections"]'
        text: The inspections, with the level and n, Ac and Re they were sampled with.
  - id: table
    text: Choose the *Sampling table* tab.
    to: /quality/iqc?tab=table
    expect: three rows for AQL 1 at normal inspection, each checked against the demo company's own table.
    tour:
      - target: '[data-help="iqc-table"]'
        text: The company's own rows. WenQuest Ops does not supply these numbers. A row an inspection used cannot change.
        elsewhere: Choose the Sampling table tab first.
  - id: plan
    text: Choose the *Plans* tab and open the **BOX-12** plan.
    to: /quality/iqc?tab=plans
    expect: the status "enabled", a fingerprint, and two characteristics, board thickness (3.5 to 4.5 mm) and print legible.
    tour:
      - target: '[data-help="iqc-plans"]'
        text: Every plan and version. A plan in use is frozen; a change is a new version.
        elsewhere: Choose the Plans tab first.
  - id: decide-own
    demo: /quality/iqc/3
    text: Go back to *Inspections* and open the BOX-12 lot that is *signed, to decide*. You signed it. Enter your password and choose *Release (sign)*.
    expect: '"someone other than the inspector who signed releases or rejects the lot". The lot stays undecided.'
    tour:
      - target: '[data-help="iqc-summary"]'
        text: The lot, the plan version and the sampling used. The result was judged by code from the readings.
        elsewhere: Open the BOX-12 lot that is signed, to decide (Incoming inspection, Inspections).
      - target: '[data-help="iqc-decide"]'
        text: Someone other than the inspector releases or rejects the lot here.
  - id: release
    text: Sign out and sign in as **Dana** (Owner). Open the same inspection, write a note, enter your password and choose *Release (sign)*.
    expect: the status "released" and a link to an ERPNext draft waiting on the Drafts page.
  - id: finish
    demo: /quality/iqc/4
    text: Sign in as **Jordan** again and open the OUTLET-DUP lot *in progress*. Choose **pass** for every reading, choose *Save the readings*, then enter your password and choose *Sign (judge the lot)*.
    expect: the status "signed, to decide" with the result "accept".
    tour:
      - target: '[data-help="iqc-readings"]'
        text: One row per sample unit, one column per characteristic. A unit fails if any of its readings fails.
        elsewhere: Open the OUTLET-DUP inspection first.
  - id: levels
    text: Choose the *Inspection levels* tab and read the lots decided for each supplier and item, and the switching rules.
    to: /quality/iqc?tab=levels
    expect: each lot shown as A (accepted) or R (rejected), and the default switching rules.
    tour:
      - target: '[data-help="iqc-levels"]'
        text: The level each supplier's item is inspected at. The rules suggest a switch; a person switches, with a reason.
        elsewhere: Choose the Inspection levels tab first.
      - target: '[data-help="iqc-rules"]'
        text: The starting rules are defaults. Set them to what your procedure says.
  - id: erpnext-draft
    text: Open *Quality* and choose the *Incoming inspection* tab. Enter a sample size of **5** for the CBL-12-50 receipt and choose *Draft inspection*.
    to: /quality?tab=incoming
    expect: the Drafts page with the ERPNext quality inspection waiting for Quality to confirm.
    tour:
      - target: '[data-help="incoming-receipts"]'
        text: Receipts of items marked for inspection in ERPNext that have no inspection yet.
        elsewhere: Choose the Incoming inspection tab on the Quality page first.
blocks:
  - text: A plan is enabled by someone other than the person who drafted it, with a password, and only when the sampling table has rows for its AQL. Once enabled it cannot change.
    test: tests/test_iqc.py::test_plans_frozen_once_enabled
  - text: Sampling table rows that overlap are refused, and marking a row as checked needs the source it was compared with.
    test: tests/test_iqc.py::test_sampling_table_is_company_data
  - text: A lot cannot be inspected without a plan in use, and a lot on a receipt keeps the receipt's supplier and quantity.
    test: tests/test_iqc.py::test_inspection_from_receipt_to_erpnext
  - text: An inspection is signed only when every reading is entered; after signing the readings cannot change and the inspection cannot be voided.
    test: tests/test_iqc.py::test_inspection_from_receipt_to_erpnext
  - text: The inspector does not release or reject their own lot. A lot sampled with a row not yet checked is released only with a reason.
    test: tests/test_iqc.py::test_inspection_from_receipt_to_erpnext
  - text: A switch of inspection level needs a reason, and reduced cannot go straight to tightened.
    test: tests/test_iqc.py::test_switching_is_suggested_and_confirmed
  - text: In a plan with layers, a layer nobody says is fully checked stops the signature; one critical or major defect rejects the lot unless the plan allows it.
    test: tests/test_iqc_layers.py::test_only_what_is_wrong_is_entered_and_nothing_unchecked_passes
  - text: Another sample than the plan asks for needs a reason. With fewer units than the sampling table says, its Ac no longer counts.
    test: tests/test_iqc_layers.py::test_another_sample_than_planned_says_why
  - text: A limit is filled in only when the specification's own words hold it; a missing tolerance or severity is left open, and the plan cannot be enabled until a person fills it.
    test: tests/test_iqc_spec.py::test_what_the_words_do_not_hold_is_left_open
  - text: Old log rows come in as they were written; the log only says what looks wrong, it corrects nothing.
    test: tests/test_quality_logs.py::test_the_old_log_comes_in_as_it_is
  - text: A retained sample is not disposed of before its day, while that day is not known, or while a complaint or a nonconformance report about its lot is open.
    test: tests/test_samples.py::test_disposal_waits_for_its_time_and_for_open_matters
  - text: Pieces of a retained sample are taken out only after someone other than the one who asked has approved it with a password.
    test: tests/test_samples.py::test_taking_pieces_out
  - text: A first article is not approved while one of its inspections failed, and nobody who inspected any of it gives the verdict.
    test: tests/test_first_lot.py::test_a_failed_inspection_is_not_approved
questions:
  - q: Where do the sample size, Ac and Re come from?
    a: From the company's sampling table, for the plan's AQL, the lot size and the supplier's inspection level. WenQuest Ops does not supply these numbers.
  - q: What happens to a rejected lot?
    a: The result goes to Drafts as a rejected ERPNext quality inspection to confirm, and a nonconformance report is opened. Once the inspection is submitted in ERPNext the report is linked to it.
  - q: Why can I not start an inspection for a lot?
    a: The item has no plan in use, the lot is already being inspected, or the supplier is not approved for the item on *Approved suppliers*. The message says which.
---

Items marked *inspection required before purchase* in ERPNext are listed on *Quality*, tab *Incoming inspection*,
when received. Draft an inspection there with your sample size; Quality confirms it on the Drafts page; enter the
readings in ERPNext.

To inspect by plan and sampling table instead, use **Incoming inspection** in the sidebar:

- **Sampling table**: the owner or Quality enters the rows of the company's sampling table (AQL, inspection level,
  lot size range, sample size n and acceptance number Ac; Re is Ac + 1) from the company's own controlled copy of the
  standard it uses. WenQuest Ops does not supply these numbers. Mark a row as checked, naming the source, once someone
  has compared it with that copy. A row an inspection used cannot change: archive it and add a new one.
- **Plans**: a plan for an item gives its AQL and the characteristics to check: measured ones with a lower and/or upper
  limit, or pass/fail ones. A plan is enabled with a password by someone other than the person who drafted it, and is
  then frozen; a change is a new version.
- **Inspections**: start one from a waiting receipt line (or for a lot not on a receipt). The sampling table gives n,
  Ac and Re for the lot size and the supplier's inspection level; a lot smaller than the sample is inspected piece by
  piece. Enter the readings and sign: the lot is judged by code (a sample unit fails if any reading fails; the lot is
  accepted with Ac or fewer failing units). Someone other than the inspector then releases or rejects the lot with a
  password. The result goes to Drafts as an ERPNext quality inspection to confirm; a rejected lot gets a
  nonconformance report, which is linked to that inspection once it is submitted in ERPNext. A lot sampled with a row
  not yet checked is flagged, and releasing it needs a reason.
- **Inspection levels**: the switching rules suggest moving a supplier's item between normal, tightened and reduced
  inspection from the lots decided at its current level. A person switches, with a reason. The starting rules are
  defaults: set them to what your procedure says. Who may do what (the "someone other" rules) can be switched off
  there too.

- **In layers.** Where cartons, inner bags and pieces each have their own sample, choose *Inspect in layers* in the
  plan. Give each layer its sample (from the sampling table, always the same number, or set when the lot arrives), and
  each characteristic its layer, how bad failing it is, and its known defects. In the inspection you enter only what
  is wrong, such as units *1-15, 20*, and then say that the whole layer was checked. Measured characteristics are still
  read piece by piece. The share of units with each defect goes into the nonconformance report.
- **Several items in one delivery.** *Inspect a delivery of several items at once* starts an inspection for each line.
  Copy a plan to the other sizes of a product on the plan's page.

- **A plan from the specification.** On *Plans*, choose the item and an AQL, then *Draft from the specification*. The
  AI reads the chapters you choose and drafts the layers, checks, limits and defects, with the words each stands on. A
  value those words do not hold is left open. The other items of the product take their numbers from their own row of
  the same table, by code. When the specification gets a new revision, the plan says so.

- **Logs.** The inspection log and the nonconformance log are made from the records when you download them, with a
  column saying what looks wrong in a row. Bring in the old spreadsheets under *Documents*: open the file and import it
  as *Register: Incoming inspections before this system*, *Retained samples* or *Scrapped pieces*. Rows are taken as
  they are; rows without an item or a quantity are listed and left out. From an inspection you can record what was kept
  or scrapped, with the item and lot filled in.

- **Retained samples.** *Record retained samples* on an inspection, or *Retained samples* at the top of *Incoming
  inspection*, puts pieces of a lot away with their place. Quality enters the company's own periods and how many pieces
  of each product are kept; the day a sample is kept until follows from them and from its expiry date. To use or
  dispose of pieces, ask on the page of the sample; Quality approves with a password, and you write what was seen and
  how many came back. Samples past their time and samples due to be looked at are listed, and the log is an Excel file.

- **First article of a delivery.** The page of an inspection says when the records hold no earlier lot of the item from
  this supplier, or when the last one is long ago. Choose *This is a first article* and why; it covers every inspection
  of the purchase order. Someone in Quality who inspected none of it approves it, approves it with conditions or rejects
  it, with a password. Each lot is still released or rejected on its own inspection. The report is a PDF.
