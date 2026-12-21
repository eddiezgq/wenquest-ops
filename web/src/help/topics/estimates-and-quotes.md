---
title: Estimates and quotes
group: Daily work
order: 6
summary: Cost a part from your own shop rates and history, let AI draft the lines, confirm, and draft the ERPNext quotation and work order.
video: estimates-and-quotes
needs: sales:quote
try:
- id: rates
  text: 'Sign in as **Alex** (Sales). Open *Estimates and quotes* and fill *Shop rates*: an hourly rate per work centre and your markups.'
  to: /quotes
  expect: the rates kept with who set them; a missing rate leaves prices unknown, never 0.
  tour:
  - target: '[data-help="quote-rates"]'
    text: 'There are no default rates: the shop''s own numbers only.'
- id: estimate
  text: Make a new estimate for a part and quantities, attach the drawing, and press *Draft the lines with AI*. Change any line marked *AI estimate, no basis*.
  to: /quotes
  expect: prices per quantity worked out by code from the lines and your rates.
  tour:
  - target: '[data-help="quote-new"]'
    text: Part, quantities and customer; the lines come next.
- id: confirm
  text: Confirm the estimate, then draft the ERPNext quotation (and, when won, the work order).
  expect: drafts waiting under *Drafts* for a person to confirm in ERPNext's terms.
  tour:
  - target: '[data-help="quote-prices"]'
    text: Price per quantity, and what is missing if one cannot be worked out.
blocks:
- text: Costs and prices are worked out by code; a missing rate or time leaves the price unknown.
  test: tests/test_quotes.py::test_costing_by_hand
- text: Lines the AI drafted without a basis must be changed before the estimate is confirmed; the ERPNext quotation is only a draft a person confirms.
  test: tests/test_quotes.py::test_estimate_ai_confirm_and_drafts
questions:
- q: Where do the minutes per piece come from?
  a: From your own work reports for the item when there are any (*Shop history*), otherwise from what you or the AI wrote, marked as such.
- q: Does a quote go to the customer from here?
  a: No. The quotation is drafted in ERPNext; sending it is your step there.
---

An estimate is made from the part, the quantities and the shop's own rates. Each line is a cost: material, an operation at a work centre with its minutes, an outside process. AI may draft the lines from the drawing; every line it could not base on something is marked for you to change. The price is worked out by code for each quantity.
