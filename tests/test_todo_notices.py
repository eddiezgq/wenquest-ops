"""To-do centre, process monitoring and notices, ADR-0040 step 40b. Hand-worked: Sam's list in due order with what is
overdue; two finished purchase requests that took 10 and 4 hours average 7.0; reminders once when due and once to the
manager when twice as late; emails only when the owner turned them on, through a mail server running in this test.
The demo company and its people are fictional.
"""

import datetime as dt
import socketserver
import threading
from typing import ClassVar

import pytest

from wqops import company as C
from wqops.hub import accounts as Acc
from wqops.hub import mailer as MAIL
from wqops.hub import notices as N
from wqops.hub.forms import center as CTR
from wqops.hub.forms import service as S
from wqops.hub.quality import records as Q

TODAY = dt.date(2026, 12, 14)
PW = "Pass word 2026x"
DANA, SAM, LEE, PAT, JORDAN = (f"{n}@demo.example" for n in ("dana", "sam", "lee", "pat", "jordan"))
PR = {"code": "purchase_request", "label": "Purchase request", "numbering": "PR",
      "fields": [{"key": "what", "label": "What", "type": "text", "required": True},
                 {"key": "amount", "label": "Amount", "type": "money", "required": True}],
      "steps": [{"id": "head", "label": "Department head", "approvers": [{"dept_head": True}], "due_hours": 1}]}


def _setup(conn):
    m = C.load(C.DEMO_FILE)
    Acc.sync(conn, m)
    for e in (DANA, SAM, LEE, PAT, JORDAN):
        Acc.set_password(conn, e, PW)
    t = S.type_create(conn, JORDAN, PR)
    S.type_enable(conn, Acc.get(conn, DANA), t["id"], PW, set(C.ROLES))
    return S.org(conn, m)


def _form(conn, o, what, amount=10):
    d = S.start(conn, LEE, "purchase_request", {"what": what, "amount": amount})
    S.submit(conn, LEE, d["id"], o, today=TODAY)
    return d


def test_todo_across_modules_in_due_order(conn):
    o = _setup(conn)
    _form(conn, o, "Gloves")                                     # due in an hour: today
    ncr = Q.create_ncr(conn, JORDAN, title="Burr on housing", description="found at packing", owner=SAM)
    conn.execute("insert into qms_todos (standard, control, title, owner, due, created_by) values "
                 "('iso9001', '7.5', 'Write the document control procedure', %s, '2026-12-01', %s), "
                 "('iso9001', '9.2', 'Plan the internal audit', %s, '2027-01-15', %s), "
                 "('iso9001', '9.3', 'Done already', %s, '2026-11-01', %s)", (SAM, DANA, SAM, DANA, SAM, DANA))
    conn.execute("update qms_todos set status = 'done', closed_by = %s, closed_at = now() where title = 'Done already'",
                 (DANA,))
    items = CTR.todo(conn, SAM, TODAY)
    assert [(i["source"], i["due"], i["overdue"]) for i in items] == [
        ("qms_todo", "2026-12-01", True), ("form", items[1]["due"], False), ("qms_todo", "2027-01-15", False),
        ("ncr", None, False)]
    assert items[1]["title"] == "Purchase request: Department head" and items[3]["ref"] == ncr["name"]
    assert CTR.todo(conn, PAT, TODAY) == []


def test_monitor_counts_by_hand(conn):
    o = _setup(conn)
    a, b, c = (_form(conn, o, w) for w in ("Tape", "Pens", "Chairs"))
    for d, hours in ((a, 10), (b, 4)):
        conn.execute("update form_docs set submitted_at = now() - make_interval(hours => %s) where id = %s",
                     (hours, d["id"]))
    tasks = {t["doc_id"]: t for t in S.mine(conn, SAM)["todo"]}
    S.decide(conn, Acc.get(conn, SAM), tasks[a["id"]]["id"], "approve", today=TODAY)
    S.decide(conn, Acc.get(conn, SAM), tasks[b["id"]]["id"], "reject", note="not needed", today=TODAY)
    conn.execute("update form_tasks set due_at = now() - interval '3 hours' where id = %s", (tasks[c["id"]]["id"],))
    m = CTR.monitor(conn, dt.datetime.now(dt.UTC))[0]
    assert (m["total"], m["states"], m["finished"]) == (3, {"approved": 1, "rejected": 1, "in_progress": 1}, 2)
    assert m["avg_hours"] == pytest.approx(7.0, abs=0.05)                 # (10 + 4) / 2
    assert m["waiting"] == [("Department head", 1)]
    assert [(x["name"], x["assignee"]) for x in m["overdue"]] == [(c["name"], SAM)]
    assert m["overdue"][0]["hours_late"] == pytest.approx(3.0, abs=0.05)


def test_notices_reminders_and_escalation(conn):
    o = _setup(conn)
    d = _form(conn, o, "Drill bits")
    assert [(n["kind"], n["ref_name"]) for n in N.mine(conn, SAM)["notices"]] == [("task", d["name"])]
    t = S.mine(conn, SAM)["todo"][0]
    made = conn.execute("select created_at, due_at from form_tasks where id = %s", (t["id"],)).fetchone()
    assert made["due_at"] - made["created_at"] == dt.timedelta(hours=1)
    assert N.reminders_due(conn, o, made["created_at"] + dt.timedelta(minutes=30)) == 0
    assert N.reminders_due(conn, o, made["created_at"] + dt.timedelta(minutes=90)) == 1     # due: Sam reminded
    assert N.reminders_due(conn, o, made["created_at"] + dt.timedelta(minutes=100)) == 0    # once only
    assert N.reminders_due(conn, o, made["created_at"] + dt.timedelta(hours=2)) == 1        # twice as late: Dana
    assert [n["kind"] for n in N.mine(conn, DANA)["notices"]] == ["escalated"]
    assert conn.execute("select state, assignee from form_tasks where id = %s", (t["id"],)).fetchone() == \
        {"state": "open", "assignee": SAM}                                                     # the task stays
    S.decide(conn, Acc.get(conn, SAM), t["id"], "approve", today=TODAY)
    assert N.mine(conn, LEE)["notices"][0]["kind"] == "approved"
    N.mark_read(conn, LEE)
    assert N.mine(conn, LEE)["unread"] == 0


class _Smtp(socketserver.StreamRequestHandler):
    got: ClassVar[list] = []

    def handle(self):
        def say(line):
            self.wfile.write(line.encode() + b"\r\n")
        say("220 test")
        data, rcpt = None, []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode().rstrip("\r\n")
            cmd = line.split(" ")[0].upper()
            if data is not None:
                if line == ".":
                    _Smtp.got.append({"to": rcpt, "data": "\n".join(data)})
                    data, rcpt = None, []
                    say("250 queued")
                else:
                    data.append(line)
            elif cmd == "EHLO":
                say("250 test")
            elif cmd == "RCPT":
                rcpt.append(line.split(":", 1)[1].strip(" <>"))
                say("250 ok")
            elif cmd == "DATA":
                data = []
                say("354 go")
            elif cmd == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")


def test_email_only_when_the_owner_turns_it_on(conn):
    o = _setup(conn)
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Smtp)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = MAIL.settings({"WQO_SMTP_HOST": "127.0.0.1", "WQO_SMTP_PORT": str(srv.server_address[1]),
                         "WQO_SMTP_FROM": "ops@demo.example", "WQO_SMTP_TLS": "none",
                         "WQO_PUBLIC_URL": "https://ops.demo.example"})
    try:
        _form(conn, o, "Gloves")
        assert conn.execute("select count(*) as n from notice_mail").fetchone()["n"] == 0    # off by default
        with pytest.raises(PermissionError):
            N.set_email(conn, Acc.get(conn, JORDAN), True)
        N.set_email(conn, Acc.get(conn, DANA), True)
        N.set_optout(conn, PAT, True)
        d = _form(conn, o, "Masks")
        assert MAIL.send_due(conn, cfg) == {"sent": 1, "failed": 0}
        mail = _Smtp.got[-1]
        assert mail["to"] == [SAM] and f"https://ops.demo.example/forms/{d['id']}" in mail["data"]
        assert "Masks" not in mail["data"]                       # a title, a number and a link, not the content
        assert N.mail_log(conn)[0]["status"] == "sent"
        assert MAIL.send_due(conn, cfg) == {"sent": 0, "failed": 0}           # nothing left queued
        assert MAIL.settings({}) is None                                       # no mail server: nothing is sent
    finally:
        srv.shutdown()
        srv.server_close()
