---
title: QuickBooks
group: Documents
order: 5
summary: 'Connect QuickBooks Online: import customers, vendors and items, send invoices and bills when you choose, and read back whether they are paid.'
video: quickbooks
needs: integrations:manage
try:
- id: connect
  text: Sign in as **Dana** (Owner). Open the *Integration centre* and press *Connect QuickBooks*; sign in to Intuit and allow the company.
  to: /integrations
  expect: “QuickBooks is connected” with the company name.
  tour:
  - target: '[data-help="quickbooks"]'
    text: Connect, import, send and check payments; differences are kept below.
    elsewhere: Only the owner manages QuickBooks.
- id: sync
  text: Press *Import customers, vendors and items*, tick invoices or bills under *To send to QuickBooks* and send them, then *Check payments now*.
  to: /integrations
  expect: each sent document with its QuickBooks number; payment status read back.
blocks:
- text: The QuickBooks tokens are kept sealed and refreshed; disconnecting revokes them.
  test: tests/test_quickbooks.py::test_connect_tokens_sealed_and_refreshed
- text: Nothing goes to QuickBooks unless the owner sends it; when the two differ, QuickBooks wins and the difference is kept.
  test: tests/test_quickbooks.py::test_import_without_erpnext_and_quickbooks_wins
questions:
- q: What does the company need to set up?
  a: 'Its own Intuit app: the keys go in WQO_QBO_CLIENT_ID and WQO_QBO_CLIENT_SECRET on the server. Until then the page says it is not set up.'
- q: Can we use it without ERPNext?
  a: Yes. Imported customers, vendors and items are kept here for quality and the other modules.
---

QuickBooks Online keeps the books; WenQuest Ops keeps operations and quality. Customers, vendors and items come in when the owner imports them; invoices and bills go out only when the owner sends them; whether they are paid comes back every hour. A difference between the two is kept, and QuickBooks wins.
