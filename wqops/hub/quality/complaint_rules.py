"""Complaint checks, step 17e (ADR-0017; dee-qms PLAN-COMPLAINT): what is still needed at each step, and how a
reporting decision stands against the three questions. The decision itself is a person's; nothing here makes it.

Plain code: no AI, no network, no database (tests/test_isolation.py).
"""

from __future__ import annotations

from wqops.i18n import say

QUESTIONS = {
    "q_harm": "Did the device cause or contribute to a death or serious injury, or may it have?",
    "q_malfunction": "Did the device malfunction, and could the malfunction cause or contribute to a death or serious "
                     "injury if it happened again?",
    "q_recall": "Does it concern a recall, correction or removal?",
}


DEVICE = "Is this product legally a medical device?"
RULES = ("capa", "reason", "none")          # a corrective action is required; or a reason for none; or neither


def check_risk(r) -> list[str]:
    """What is wrong with a risk table: named rows, columns and levels, and a level in every cell."""
    if not isinstance(r, dict):
        return [say("the risk table has severities, likelihoods, levels and cells")]
    size = {"severity": (2, 6), "likelihood": (2, 6), "levels": (2, 5)}
    for k, (low, high) in size.items():
        rows = r.get(k)
        if not isinstance(rows, list) or not low <= len(rows) <= high or not all(
                isinstance(x, dict) and str(x.get("name") or "").strip() for x in rows):
            return [say("the risk table needs 2 to 6 severities, 2 to 6 likelihoods and 2 to 5 levels, "
                        "each with a name")]
        if len({str(x["name"]).strip().lower() for x in rows}) != len(rows):
            return [say("a name is in the risk table twice")]
    if any(x.get("rule") not in RULES for x in r["levels"]):
        return [say("say for each level what it needs: a corrective action, a reason for none, or neither")]
    cells, n = r.get("cells"), len(r["levels"])
    if not isinstance(cells, list) or len(cells) != len(r["severity"]) or not all(
            isinstance(row, list) and len(row) == len(r["likelihood"])
            and all(type(x) is int and 1 <= x <= n for x in row) for row in cells):
        return [say("every cell of the risk table has a level")]
    return []


def risk(table: dict | None, severity, likelihood) -> dict | None:
    """The level in the company's table; None when there is no table or a side is missing: unknown, never low."""
    if not table or type(severity) is not int or type(likelihood) is not int:
        return None
    if not 1 <= severity <= len(table["severity"]) or not 1 <= likelihood <= len(table["likelihood"]):
        return None
    lv = table["levels"][table["cells"][severity - 1][likelihood - 1] - 1]
    return {"level": lv["name"], "rule": lv["rule"]}


def questions() -> dict[str, str]:
    """The questions in the reader's language (the keys are what the answers are stored under)."""
    return {k: say(q) for k, q in QUESTIONS.items()}


def to_investigate(c: dict) -> list[str]:
    """What a complaint needs before its investigation starts."""
    out = []
    if not c.get("owner"):
        out.append(say("an owner"))
    if not c.get("item_code"):
        out.append(say("the product"))
    if not str(c.get("description") or "").strip():
        out.append(say("what happened"))
    if c.get("injury") not in ("yes", "no"):
        out.append(say("whether anyone was hurt (yes or no)"))
    return out


def assessment(answers: dict, reportable, reason: str, *, ask_device: bool = False) -> dict:
    """The person's decision against the questions: every question answered, a decision and its reason. A yes with
    a decision not to report is allowed, and counted as an exception. A product that is legally no medical device
    needs none of the three answers and is not reported as one (ADR-0067)."""
    errs = []
    if ask_device and answers.get("q_device") not in ("yes", "no"):
        errs.append(say("answer: {question}", question=say(DEVICE)))
    not_device = ask_device and answers.get("q_device") == "no"
    if not_device:
        answers = {}
        if reportable is True:
            errs.append(say("a product that is legally no medical device is not reported as one"))
    missing = [] if not_device else [k for k in QUESTIONS if answers.get(k) not in ("yes", "no")]
    errs += [say("answer: {question}", question=say(QUESTIONS[k])) for k in missing]
    if type(reportable) is not bool:
        errs.append(say("decide whether it must be reported"))
    if not str(reason or "").strip():
        errs.append(say("give the reason for the decision"))
    any_yes = any(answers.get(k) == "yes" for k in QUESTIONS)
    return {"errors": errs, "any_yes": any_yes, "suggest": "report" if any_yes else None,
            "exception": any_yes and reportable is False}


def reported(c: dict, who: str) -> bool:
    r = (c.get("reports") or {}).get(who) or {}
    return bool(str(r.get("ref") or "").strip() and r.get("on"))


def to_close(c: dict) -> list[str]:
    """Everything still needed to close, listed at once."""
    out = []
    if c.get("status") != "assessed":
        out.append(say("the reporting decision, signed"))
    if c.get("investigate", True) and not str(c.get("investigation") or "").strip():
        out.append(say("the investigation's conclusion (or the reason, approved, for not investigating)"))
    if not c.get("investigate", True) and not str(c.get("no_investigation_reason") or "").strip():
        out.append(say("the reason for not investigating"))
    if c.get("risk_rule") == "capa" and (not c.get("capa_id") or c.get("capa_status") == "cancelled"):
        out.append(say("a corrective action (the risk is {level})", level=c.get("risk_level")))
    if c.get("risk_rule") == "reason" and (not c.get("capa_id") or c.get("capa_status") == "cancelled") \
            and not str(c.get("no_capa_reason") or "").strip():
        out.append(say("a corrective action, or the reason for none (the risk is {level})", level=c.get("risk_level")))
    left = [r for r in c.get("report_to") or [] if not reported(c, r)]
    if c.get("reportable") and left:
        out += [say("the report to {who}: its reference and the day it was made", who=r) for r in left]
    elif c.get("reportable") and (not str(c.get("report_ref") or "").strip() or not c.get("reported_on")):
        out.append(say("the report's reference and the day it was made"))
    if not str(c.get("response") or "").strip():
        out.append(say("the reply to the customer"))
    return out
