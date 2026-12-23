"""The week's temperature and humidity report as a PDF (ADR-0050): the highest and lowest reading of each sensor and
day, as people file it today, then what stood out and who reviewed each day."""

from __future__ import annotations

import io

from wqops.hub.quality import env_rules as R
from wqops.hub.quality import environment as E
from wqops.i18n import say

TINT = {"warning": "#FDE9C8", "fail": "#F8C9C9", "incomplete": "#E3E6EA"}
INK = {"pass": "#1B7F4B", "warning": "#B45309", "fail": "#B91C1C", "incomplete": "#4B5563", "unknown": "#4B5563"}


def week(w: dict, company: str) -> bytes:
    from reportlab.lib import colors as C  # noqa: PLC0415
    from reportlab.lib.styles import ParagraphStyle  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table  # noqa: PLC0415

    from wqops.hub.plm import manual_print as MP  # noqa: PLC0415

    f, esc = MP.font(), MP._esc
    base = ParagraphStyle("b", fontName=f, fontSize=8.5, leading=11.5)
    title, head = ParagraphStyle("t", parent=base, fontSize=14, leading=19), \
        ParagraphStyle("h", parent=base, fontSize=10.5, leading=15, spaceBefore=8, spaceAfter=3)
    pad = [("FONT", (0, 0), (-1, -1), f, 7), ("BACKGROUND", (0, 0), (-1, 0), C.HexColor("#E8EDF3")),
           ("TOPPADDING", (0, 0), (-1, -1), 1.3), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.7),
           ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
           ("LINEBELOW", (0, 0), (-1, 0), .6, C.grey)]
    limits = {k["name"]: k for k in (w["config"] or {"kinds": []})["kinds"]}

    def side(kind: dict, key: str, words: str) -> Table:
        pick = max if key == "high" else min
        rows = [[f"{words} · {kind['name']} ({kind['unit']})", *(d.strftime("%m-%d") for d in w["days"]),
                 say("Week")]]
        style = [*pad, ("ALIGN", (1, 0), (-1, -1), "RIGHT")]
        body = [(s["sensor"], s[key]) for s in kind["sensors"]]
        cols = list(zip(*(v for _n, v in body), strict=True))
        body.append((say("All sensors"), [pick(x for x in c if x is not None) if any(x is not None for x in c) else None
                                          for c in cols]))
        for n, values in body:
            got = [x for x in values if x is not None]
            cells = [*values, pick(got) if got else None]
            rows.append([n, *("—" if x is None else f"{x:g}" for x in cells)])
            for i, x in enumerate(cells, 1):
                k = limits.get(kind["name"])
                j = "incomplete" if x is None else R.judge(x, k) if k else "pass"
                if j in TINT:
                    style.append(("BACKGROUND", (i, len(rows) - 1), (i, len(rows) - 1), C.HexColor(TINT[j])))
        style.append(("LINEABOVE", (0, -1), (-1, -1), .6, C.grey))
        return Table(rows, colWidths=[178] + [34] * 7 + [36], style=style, repeatRows=1)

    span = f"{w['start'].isoformat()} – {w['end'].isoformat()}"
    story = [Paragraph(f"{esc(company)} · {esc(say('Weekly temperature and humidity report'))} · {span} · "
                       f"<font color='{INK[w['result']]}'>{esc(say(E.WORD[w['result']]))}</font>", title)]
    for k in limits.values():
        story.append(Paragraph(esc(say("{kind}: limits {low} to {high} {unit}, warning at {warn} {unit}",
                                       kind=k["name"], unit=k["unit"], low=_n(k.get("min")), high=_n(k.get("max")),
                                       warn=", ".join(_n(k[x]) for x in ("warn_low", "warn_high")
                                                      if k.get(x) is not None) or "—")), base))
    for k in w["kinds"]:
        story += [Spacer(1, 7), Table([[side(k, "high", say("Highest")), side(k, "low", say("Lowest"))]],
                                      colWidths=[478, 478], style=[("VALIGN", (0, 0), (-1, -1), "TOP"),
                                                                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                                    ("RIGHTPADDING", (0, 0), (-1, -1), 0)])]
    story.append(Paragraph(esc(say("Readings at a warning level or out of limits")), head))
    mark = {"fail": esc(say("FAILED")), "warning": esc(say("Warning"))}
    story += [Paragraph(f"{mark[e['result']]} · {esc(E.line(e))}", base) for e in w["events"]] or \
        [Paragraph(esc(say("None.")), base)]
    if w["gaps"] or w["missing"]:
        story.append(Paragraph(esc(say("Without readings:")), head))
        story += [Paragraph(esc(f"{g['sensor']}: {E.clock(g['from'])} – {E.clock(g['to'])}"), base)
                  for g in w["gaps"][:60]]
        if w["missing"]:
            days = ", ".join(d.isoformat() for d in w["missing"])
            story.append(Paragraph(esc(say("No data for: {days}", days=days)), base))
    if w["slow"]:
        story.append(Paragraph(esc(say("Sensors that report less often than they should:")), head))
        story += [Paragraph(esc(E.slow_line(s)), base) for s in w["slow"]]
    story.append(Paragraph(esc(say("Review of each day")), head))
    rows = [[say("Day"), say("Result"), say("Reviewed by"), say("Reviewed on"), say("What was found and done")]]
    for r in w["reports"]:
        rows.append([r["day"].isoformat() + (f" ({r['revision']})" if r["revision"] > 1 else ""),
                     say(E.WORD[r["result"]]), r["signed_by"] or say("not reviewed yet"),
                     r["signed_at"].date().isoformat() if r["signed_at"] else "", Paragraph(esc(r["note"]), base)])
    story.append(Table(rows, colWidths=[80, 120, 190, 80, 480], style=[*pad, ("FONT", (0, 0), (-1, -1), f, 8)],
                       hAlign="LEFT", repeatRows=1))
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=(1008, 612), leftMargin=26, rightMargin=26, topMargin=24, bottomMargin=22,
                      title=f"Temperature and humidity {span}").build(story)
    return out.getvalue()


def _n(x) -> str:
    return "—" if x is None else f"{x:g}"
