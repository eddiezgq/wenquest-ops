"""What a request to a supplier for corrective action needs at each step (ADR-0068). Pure functions: no database, no
AI, no network."""

from __future__ import annotations

import datetime as dt

from wqops.i18n import say

ANSWER = {"quality_rep": "Quality representative", "lead": "Investigation lead", "team": "Other team members",
          "problem": "Problem statement", "interim": "Interim containment", "at_risk": "Other products at risk",
          "sorted": "Quantity sorted", "rejected": "Quantity rejected", "root_cause": "Root cause",
          "corrective": "Permanent corrective action", "corrective_done": "Corrective action carried out, with dates",
          "preventive": "Preventive action", "preventive_done": "Preventive action carried out, with dates",
          "approver": "Approved at the supplier by", "approver_title": "Title of the approver",
          "on_behalf": "Entered for the supplier because"}


def working_days(start: dt.date, n: int) -> dt.date:
    """The day n working days after start. Saturdays and Sundays do not count; public holidays are not known here."""
    day = start
    while n > 0:
        day += dt.timedelta(days=1)
        n -= day.weekday() < 5
    return day


def to_send(s: dict, today: dt.date) -> list[str]:
    out = []
    if not str(s.get("supplier") or "").strip():
        out.append(say("the supplier"))
    if not str(s.get("issue") or "").strip():
        out.append(say("what is wrong"))
    if not s.get("due"):
        out.append(say("the day the answer is due"))
    elif s["due"] < today:
        out.append(say("a due day that is not past"))
    return out


def to_answer(data: dict) -> list[str]:
    return [say(ANSWER[k]) for k in ("root_cause", "corrective") if not str(data.get(k) or "").strip()]


def late(s: dict, first_answer: dt.date | None, today: dt.date) -> dict:
    """Against the days first asked for: a later return does not make a late answer on time."""
    out = {"answer": False, "containment": False}
    if s["status"] in ("draft", "cancelled"):
        return out
    if s["status"] == "sent" and s["due"] and s["due"] < today:
        out["answer"] = True
    if s["first_due"] and (first_answer or today) > s["first_due"]:
        out["answer"] = True
    if s["contain_due"] and (s["contained_on"] or today) > s["contain_due"]:
        out["containment"] = True
    return out
