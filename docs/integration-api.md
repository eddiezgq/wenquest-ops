# Integration centre (ADR-0041)

Every connection of WenQuest Ops is managed on one page, *Integration centre*: the access tokens of machines and other
systems with their calls and errors, the event receivers (webhooks), the ERPNext link and the sign-in providers.
The rules are the same for all of them:

- What another system writes waits in an inbox until a person accepts it, signed, or rejects it with a reason.
  Reading changes nothing and needs no one.
- Only three things go out: events that the other system reads in order (`GET /events`), events pushed to a
  receiver the owner registered (webhooks, below), notice emails and chat-group bot messages
  (chapter 6) once the owner turns them on or registers a bot.
  Nothing is pushed unless the owner registered a receiver or turned email on.
- One token per connection, limited to what it may do, kept only as a hash, revocable; every call is logged.
- Everything stays on the company's machine: no call passes through our servers.
- The interface is described in OpenAPI at `GET /api/integration/v1/openapi.json` (no token needed).

## Chapter 1. Machine and system interface (ADR-0020, 20d)

WenQuest Ops answers calls from machines and other systems (an MES, a test bench, a gauge station, an ERP bridge).
Every call carries the access token the owner made in the *Integration centre*:

    Authorization: Bearer wqo_...

A token is allowed only what was ticked when it was made (`measurements:send`, `production:send`, `events:read`),
can be revoked at any time, and is stored only as a SHA-256 hash. Every call is logged with its status. Bodies are JSON,
at most 1 MB.

### Status codes

| Code | Meaning |
|------|---------|
| 200 / 202 | Done / received and waiting for a person |
| 400 | The request is not JSON, or a parameter is out of range |
| 401 | No token, a wrong one or a revoked one |
| 403 | The token may not do this |
| 413 | Larger than 1 MB |
| 422 | Checked and refused; `detail` says why (nothing is kept) |

### GET /api/integration/v1/whoami

`{"name": "Line 1 MES", "scopes": ["events:read"]}`

### POST /api/integration/v1/measurements (`measurements:send`)

```json
{"inspection": "IQC-00005",
 "readings": [{"sample": 1, "characteristic": "Board thickness", "value": 4.02}],
 "equipment": "CAL-01",
 "note": "optional"}
```

- The inspection must be in progress; samples are 1 to its sample size; characteristics are the measured ones of its
  plan, named exactly; each sample and characteristic once; at most 2000 readings.
- `equipment` is the code of registered measuring equipment; it must be in calibration when the reading is accepted.
- Answer 202: `{"id": 12, "status": "pending", ...}`. A person accepts it (signed) or rejects it with a reason under
  *From machines*. Accepted readings replace what was entered before for the same sample and characteristic.

### POST /api/integration/v1/production-steps (`production:send`)

```json
{"record": "DHR-00002", "step": 2, "value": 10.01, "equipment": "CAL-01"}
```

`value` for a measurement, `"result": "pass" | "fail"` for a check, `"text"` for a record step. Steps are recorded in
order, by the person who accepts them (their training is checked), and judged by WenQuest Ops against the template.

### GET /api/integration/v1/events?after=0&limit=100 (`events:read`)

```json
{"events": [{"id": 41, "kind": "production_lot.released", "ref_kind": "production_record", "ref_id": 3,
             "ref_name": "DHR-00003", "data": {"item_code": "HX-BOLT-M8", "lot_no": "KIT-2610-03", ...},
             "at": "2026-10-17T14:02:11+00:00"}],
 "next": 41, "more": false}
```

Kinds: `incoming_lot.released`, `incoming_lot.rejected`, `production_lot.released`, `production_lot.rejected`,
`ncr.opened`. Keep `next` and pass it as `after` on the next call; events never change and are never deleted.

An example client with the Python standard library is in `docs/examples/mes_client.py`.

## Chapter 2. Event receivers (webhooks, ADR-0041 41a)

The owner registers a receiver in the *Integration centre*: a name, an address (`https://`, or `http://` inside the
company's network) and the event kinds it wants (an exact kind such as `incoming_lot.released`, or a prefix ending in
a dot such as `ncr.`; empty for all). A secret (`whsec_...`) is shown once; the receiver uses it to check each call.
Events are sent from the moment of registration, not the history before; for older ones use *Send again* or
`GET /events`.

Each event is a `POST` with the same JSON as in `GET /events`:

```json
{"id": 41, "kind": "production_lot.released", "ref": {"kind": "production_record", "id": 3, "name": "DHR-00003"},
 "data": {"item_code": "HX-BOLT-M8", "lot_no": "KIT-2610-03", "good_qty": 120, "scrap_qty": 0},
 "at": "2026-10-17T14:02:11+00:00"}
```

Headers: `X-WQO-Signature: t=<unix seconds>,v1=<hex>`, `X-WQO-Event-Id`, `X-WQO-Event-Kind`, `X-WQO-Delivery`.
`v1` is the HMAC-SHA256 of `"<t>."` followed by the body bytes, keyed by the secret. Check it with a constant-time
comparison and refuse a `t` more than 5 minutes away from your clock (a replayed capture). Answer any 2xx when done.

- Events go to one receiver in order: while an event waits to be retried, later events wait too.
- A failed call (not 2xx, or no answer in 10 s) is retried after 1 min, 5 min, 30 min, 2 h and 6 h; after the sixth
  failure the event is given up and the next one goes. Each attempt is kept and shown under *Attempts*.
- *Send again* from an event id queues that event and every later one the receiver wants; the receiver should treat
  `X-WQO-Event-Id` as the key, so an event that arrives twice is taken once.
- *Pause* stops sending and keeps the queue; *Revoke* stops for good (the receiver stays in the list).

An example receiver with the Python standard library is in `docs/examples/webhook_receiver.py`.

## Chapter 3. AI agents (MCP server, ADR-0041 41b)

WenQuest Ops is an MCP server (Model Context Protocol) at `POST /api/mcp` (Streamable HTTP; each request gets one
JSON answer). In the *Integration centre*, make a token with `mcp:read` and / or `mcp:draft` and choose the person it
acts for. The agent then sees only the tools its scopes allow **and** that person may use:

| Tool | Scope | The person needs |
|------|-------|------------------|
| `list_nonconformances`, `get_nonconformance` | mcp:read | quality:view |
| `list_incoming_inspections`, `trace_lot` (with `recall`), `lot_checks`, `read_events` | mcp:read | quality:view |
| `find_items` | mcp:read | dashboard:view |
| `draft_nonconformance` | mcp:draft | quality:edit and ai:use |
| `draft_purchase_order`, `draft_material_request` (ERP installed) | mcp:draft | purchasing:draft and ai:use |

Read tools only read. Draft tools put a draft, marked as from AI, in that person's *Drafts*; nothing is written until
a person confirms it there. No tool writes records, signs or sends anything. Every call is logged under the token.

Connect Claude Code:

    claude mcp add --transport http wenquest-ops https://ops.example.com/api/mcp \
        --header "Authorization: Bearer wqo_..."

Any client that speaks MCP over HTTP with a bearer token works the same way; one that only speaks stdio can use a
bridge such as `mcp-remote`.

## Chapter 4. Our other systems (ADR-0041 41d)

Both use a token from the *Integration centre* and wait under *From machines* until a person accepts them with
their password. Answer 202 as for measurements; 422 says what is wrong.

### POST /api/integration/v1/training (`training:send`) — the learning platform

```json
{"person": "lee@demo.example", "name": "Lee Warehouse", "course": "Receiving inspection basics",
 "course_id": "WQ-QA-101", "completed_on": "2026-12-10", "grade": 92, "valid_until": "2028-12-10",
 "certificate": "https://learn.example.com/cert/123"}
```

`person`, `course` and `completed_on` are required. Accepted, it becomes a training register entry (person, course
as the topic, date, competent, the learning platform as trainer, valid until).

### POST /api/integration/v1/parts (`parts:send`) — the parts library

One component record as freecad-ai-parts keeps it (`schema/component.schema.json`): `id`, `category`, `vendor`,
`model`, and `params` (each with `value`, optional `condition` and `source.doc` / `source.page`). Accepted with the
item code and unit the person chooses, it becomes an item named "vendor model", its description listing the
parameters with their sources, and the vendor a supplier when new. With ERPNext installed both are drafts a buyer
confirms on *Drafts*. A part whose item already exists is stopped.

### 问渠 CAD: characteristic lists (ADR-0038 38c)

A token with the scope `chars:send` (make it in the *Integration centre* for the person who checks lists) lets 问渠 CAD:

- `POST /api/integration/v1/characteristics` with `{"doc": {...}}` in the `wqo-characteristics/1` format
  (`docs/characteristics.md`): the list becomes a **draft** under *Characteristic lists*, recorded as imported by the
  token's owner "from <token name>"; a quality engineer checks and accepts it as any import. Answer: `list_id`,
  `status`, `characteristics`. A list that fails the checks is refused with 422 and the reasons.
- `GET /api/integration/v1/characteristics/results?drawing_no=...&drawing_rev=...`: the latest first article report
  of that drawing (signed first, else the newest draft): `report`, `status`, `outcome` and `results` —
  `{balloon number: "pass" | "fail" | "unknown"}`, judged here; 问渠 CAD colours its balloons with it. No report:
  `{"report": null, "results": {}}`.

### 问渠 CAM: controlled programs and the check at the machine (ADR-0043 43a)

A token with the scope `cam:send` lets 问渠 CAM (or a DNC system) send released programs and check a program before
running. A program's identity is the SHA-256 of its canonical text, computed as in freecad-ai-parts ADR-0163 §5:
UTF-8, line breaks `\n`, trailing blanks of each line removed, empty lines at the end removed, one `\n` added.

- `POST /api/integration/v1/programs` with

  ```json
  {"format": "wqo-cam-program/1", "item_code": "HSG-LS-U", "program_no": "O1001", "operation": "30",
   "drawing_no": "WQ-LS-U", "drawing_rev": "G5", "cam_version": "929fd1e2", "post": "fanuc-0i",
   "fingerprint": "...", "program_sha256": "<optional, checked>", "text": "%\nO1001 ...", "note": "..."}
  ```

  `item_code`, `program_no` and `text` are required; the text is the controlled copy (up to 8 000 000 characters).
  When `program_sha256` is given it must equal the hash computed here, else 422. The program waits under *CAM
  programs* until a person approves it with their password; approving supersedes the version approved before for the
  same item and program number. The same text sent again is not added twice (`duplicate: true`). Answer (201):
  `program_id`, `status`, `program_sha256`, `duplicate`.
- `POST /api/integration/v1/programs/check` with `item_code`, `program_no` and the program as read from the control
  (`text`) or its hash (`read_sha256`), optionally `machine` and `lot_no`. Answer: `result` — `pass` (same as the
  approved version), `fail` (different: do not run) or `unknown` (no approved version, or nothing read; never pass) —
  with `reason`, the `approved` version and, when the text was sent and differs, the first `differences` by line.
  Every check is kept.

A work report may name the program a lot ran with (`program`: a program number or a hash); only an approved program
of the item is taken, kept as its hash. Without it, which program the lot ran with is unknown.

### 问渠 CAM: operations, tools and the characteristics they make (ADR-0043 43b)

`POST /api/integration/v1/operations` (scope `cam:send`) with

```json
{"format": "wqo-cam-operations/1", "item_code": "HSG-LS-U", "drawing_no": "WQLS-HSG-U", "drawing_rev": "G5",
 "cam_version": "929fd1e2",
 "operations": [{"operation": "1050", "name": "铣结合面", "machine": "VMC-01", "program_no": "O1050",
                 "steps": [{"step": "S1/W3", "tool": "T15", "content": "铰 Ø12 H7", "features": ["needle_lo"]}]}],
 "characteristics": [{"no": "3", "features": ["needle_lo"]}]}
```

Feature names are the item's own (the same names in `operations` and `characteristics`); `no` is the balloon number
on the characteristic list. The hub works out, per characteristic, every step that machines one of its features and
the operation that finishes it (the last by number) with its tools on those features. A characteristic with no
features, or whose features no step machines, stays *not tied* — never guessed. The numbers are compared with the
item's accepted characteristic list. Answer (201): `table_id`, `duplicate`, the tie per characteristic, `counts`,
`list_check`. The latest table of an item is the one used (characteristic list page, SPC charts); every table is kept.

### 问渠 CAM: offset proposals and first pieces after a change (ADR-0043 43c)

All with the scope `cam:send`.

- `GET /api/integration/v1/measurements?item=HSG-LS-U&characteristic=3` — the recorded production measurements
  of a characteristic (`values`: record, date, value, min, max) for CAM to base a proposal on.
- `POST /api/integration/v1/offsets` with

  ```json
  {"format": "wqo-cam-offset/1", "item_code": "HSG-LS-U", "operation": "1050", "machine": "VMC-01", "tool": "T15",
   "register": "D15", "axis": "radius", "delta_mm": -0.004, "characteristic": "3",
   "basis": ["vmc01-000231", "vmc01-000232"], "drafted_by": "rule", "reason": "...",
   "checks": [{"no": 1, "result": "pass", "text": "..."}, ...]}
  ```

  `checks` are the six checks of freecad-ai-parts ADR-0163 §6, each `pass`, `fail` or `unknown`; a check not sent
  is unknown. The proposal waits for a person: a failed check cannot be approved; with an unknown one the approver
  says why. `drafted_by` is `rule`, `ai` or `person`.
- `GET /api/integration/v1/offsets?machine_id=VMC-01` — approved proposals not yet put on the machine. A pending
  proposal is never listed.
- `POST /api/integration/v1/offsets/{id}/applied` with `{"record_id": "vmc01-000240"}` — CAM put it on the machine and
  names the `cam-record/1` it wrote; only an approved proposal, once (409 otherwise).
- `POST /api/integration/v1/first-piece` with `item_code`, `operation`, `machine`, `kind` (`tool_change`,
  `program_change`, `fixture_change`), `detail`. Until quality records a passing first piece, work reports with good
  parts for that item and operation on that machine (or with no machine given) are refused. A work report naming a
  different approved program than the last one for the same item, operation and machine opens a `program_change` by
  itself.

### On-machine probe results (ADR-0043 43d)

`POST /api/integration/v1/probe-results` (scope `cam:send`) with

```json
{"format": "wqo-probe-results/1", "item_code": "HSG-LS-U", "operation": "1050", "machine": "VMC-01", "lot_no": "P-8",
 "part_serial": "", "program_sha256": "<optional>", "measured_at": "2026-12-14T10:00:00+00:00",
 "results": [{"characteristic": "3", "value": 12.009, "unit": "mm", "U_mm": 0.002}],
 "raw": "#100=12.0090\n"}
```

`characteristic` is the balloon number on the accepted characteristic list; values in mm; `U_mm` is the probe's
expanded uncertainty (optional); `raw` is what the control wrote, kept as sent. Each value is judged by code: with
`U_mm`, per ISO 14253-1 (pass only inside the limits by U, fail only outside by U, in between unknown); without it,
on the limits (said so); not on the list or no limits → unknown. The results wait under *CAM programs → on-machine
probe results to confirm*; only confirmed ones count — on SPC charts (source `machine`) and in the values
`GET /api/integration/v1/measurements` gives CAM.

## Chapter 5. Curves and process parameters (ADR-0042 42e)

### POST /api/integration/v1/process-data (`process:send`)

```json
{"item_code": "HSG-LS-U", "lot_no": "P-7", "serial": "S2", "operation": "40", "machine": "Press 3",
 "tool": "Nut runner 2", "measured_at": "2026-12-14T08:31:00Z",
 "curves": [{"kind": "tightening", "x_name": "angle_deg", "y_name": "torque_nm",
             "points": [[0, 0], [10, 2], [20, 5], [30, 9], [40, 14], [45, 16], [50, 18]]}],
 "params": [{"name": "spindle_temp", "value": 60.7, "unit": "°C"}]}
```

Answer 201 with the judgement of each curve and any signals:

```json
{"curves": [{"id": 12, "kind": "tightening", "result": "pass", "windows": [...], "why": []}],
 "signals": [{"id": 3, "name": "spindle_temp", "rule": 1, "text": "point 27 is beyond the 3-sigma limits"}]}
```

This is raw data: it is kept and never edited, and it changes no record (unlike measurements and step results, it
does not wait in the inbox). Curves are judged by the windows Quality set for the item, operation and kind of curve
(*Process data* page): `through` a box in across one side and out across another, `end` inside a box, or `avoid` a box;
no windows means `unknown`. Each parameter series is checked with the Western Electric rules against its baseline -
the first 25 values unless Quality sets centre and sigma; before that nothing is judged. A signal is also an event
`spc.signal` (so a registered receiver gets it at once) naming the machine and tool; whether the line stops is a
person's decision on the *Process data* page.

## Chapter 6. Notice emails (ADR-0040 40b)

People see their notices in the workspace (*To do*): a task to approve, a copy, their form approved, rejected or
sent back, a reminder when an approval is overdue, and — to the approver's manager (`reports_to` in the company
file) — a notice when it is twice as late. Reminders go once each and never move the task.

The same notices can go by email through the company's own mail server. It is off until the owner turns it on in the
*Integration centre*; each change is recorded, and each person can turn their own emails off on *To do*. An email
holds only the form name, its number and a link — never the content of the form; the reader signs in to see it and
to decide (signed steps ask for the password as always). Each email is recorded as sent or failed (three tries).

The mail server is set in the environment of the hub, never in the database:

| Variable | Meaning |
| --- | --- |
| `WQO_SMTP_HOST` | the mail server; without it nothing is sent and emails wait |
| `WQO_SMTP_PORT` | default 587 |
| `WQO_SMTP_USER`, `WQO_SMTP_PASSWORD` | sign-in to the mail server, if it needs one |
| `WQO_SMTP_FROM` | the sender address (default the user) |
| `WQO_SMTP_TLS` | `starttls` (default), `ssl` or `none` |
| `WQO_PUBLIC_URL` | the address people open the workspace at, for the link in the email |

### Chat group bots

The owner can also register the incoming-webhook address of a group in Microsoft Teams, Slack, WeCom, DingTalk or
Feishu (*Integration centre*, `https://` only; the page shows only the host and the last four characters of the
address). A bot gets the notice kinds it asks for — by default to approve, overdue, escalated and the results — as one
plain-text message: the kind, the form name and number, who it waits on and the link. Never the content of the form.
Messages are sent by the hub, retried three times, and each is recorded; a revoked bot gets nothing more.

| Service | Message sent |
| --- | --- |
| Teams, Slack | `{"text": "..."}` |
| WeCom, DingTalk | `{"msgtype": "text", "text": {"content": "..."}}` |
| Feishu | `{"msg_type": "text", "content": {"text": "..."}}` |

## Chapter 7. QuickBooks Online (ADR-0035)

The company connects its own QuickBooks Online company from the *Integration centre* (owner only), through Intuit's
OAuth 2.0 with the scope `com.intuit.quickbooks.accounting`. It needs an Intuit developer app of the company; its keys
are set in the environment of the hub, never in the database:

| Variable | Meaning |
| --- | --- |
| `WQO_QBO_CLIENT_ID`, `WQO_QBO_CLIENT_SECRET` | the company's Intuit app |
| `WQO_QBO_ENV` | `sandbox` (default) or `production` |
| `WQO_PUBLIC_URL` | the redirect URI registered with Intuit is `<WQO_PUBLIC_URL>/auth/quickbooks/callback` |

The tokens Intuit gives are kept in the hub's database encrypted with a key derived from the client secret; the
refresh token is written back each time Intuit rotates it. *Disconnect* revokes it at Intuit and forgets it here.

- **In** (the owner clicks *Import*): active customers, vendors and items. Without ERPNext they go into the hub's own
  master data; with ERPNext, records ERPNext does not have become drafts that a person confirms in *Drafts*. A record
  changed both here and in QuickBooks takes the QuickBooks value, and the difference is recorded.
- **Out** (the owner ticks and sends): submitted ERPNext sales invoices (QuickBooks `Invoice`) and purchase invoices
  (`Bill`), numbered as in ERPNext. One whose customer, vendor or item is not matched with QuickBooks is not sent, and
  the page says what is missing. A failed send is recorded and can be sent again; nothing is resent on its own.
- **Back** (every hour, read-only): the balance of what was sent — paid, partly paid or unpaid. A total changed in
  QuickBooks is shown as QuickBooks has it and recorded as a difference. Nothing in ERPNext is changed.

Every call is in the log on the same page.

