"""Judging a curve against its windows, ADR-0042 step 42e. Plain geometry the person can redo on paper.

A curve is its sample points in order, [[x, y], ...] (e.g. angle in degrees and torque in N·m). A window is a box
x_min..x_max, y_min..y_max with a mode:

- ``through``: the curve must pass through the box, coming in across the ``enter`` side and going out across the
  ``exit`` side (left, right, top or bottom). Where it crosses a side is worked out on the straight line between the
  segment where it first comes into the box and the segment where it last leaves it.
- ``end``: the last point must lie in the box (the final torque and angle of a tightening).
- ``avoid``: no point may lie in the box, and no segment may cross it.

Where the curve crosses a side is worked out on the straight segments between its points, so a curve that cuts
through a corner between two points is caught. Points on a side count as inside. A curve with fewer than 2 points,
or no windows to judge it by, is unknown.
"""

from __future__ import annotations

from wqops.i18n import say

MODES = ("through", "end", "avoid")
SIDES = ("left", "right", "top", "bottom")
MAX_POINTS = 20000


class CurveError(ValueError):
    pass


def check_windows(windows) -> list[dict]:
    if not isinstance(windows, list) or not windows:
        raise CurveError(say("give at least one window"))
    out = []
    for i, w in enumerate(windows, 1):
        try:
            box = {k: float(w[k]) for k in ("x_min", "x_max", "y_min", "y_max")}
        except (KeyError, TypeError, ValueError) as exc:
            raise CurveError(say("window {i}: x_min, x_max, y_min and y_max are numbers", i=i)) from exc
        if box["x_min"] >= box["x_max"] or box["y_min"] >= box["y_max"]:
            raise CurveError(say("window {i}: the minimum must be below the maximum", i=i))
        mode = w.get("mode")
        if mode not in MODES:
            raise CurveError(say("window {i}: the mode is through, end or avoid", i=i))
        d = {"name": str(w.get("name") or f"W{i}")[:40], "mode": mode, **box}
        if mode == "through":
            if w.get("enter") not in SIDES or w.get("exit") not in SIDES or w["enter"] == w["exit"]:
                raise CurveError(say("window {i}: say the side the curve comes in and the other it goes out", i=i))
            d["enter"], d["exit"] = w["enter"], w["exit"]
        out.append(d)
    return out


def check_points(points) -> list[tuple[float, float]]:
    if not isinstance(points, list) or len(points) > MAX_POINTS:
        raise CurveError(say("the points are a list of [x, y], at most {n}", n=MAX_POINTS))
    try:
        return [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError, IndexError) as exc:
        raise CurveError(say("each point is [x, y], two numbers")) from exc


def _inside(w: dict, p) -> bool:
    return w["x_min"] <= p[0] <= w["x_max"] and w["y_min"] <= p[1] <= w["y_max"]


def _clip(w: dict, a, b):
    """Where the segment a-b is inside the box (Liang-Barsky): (t_in, side_in, t_out, side_out), or None.
    The side is the one crossed at that point; None when the segment starts (or ends) inside."""
    t0, t1, s0, s1 = 0.0, 1.0, None, None
    dx, dy = b[0] - a[0], b[1] - a[1]
    for side, p, q in (("left", -dx, a[0] - w["x_min"]), ("right", dx, w["x_max"] - a[0]),
                       ("bottom", -dy, a[1] - w["y_min"]), ("top", dy, w["y_max"] - a[1])):
        if p == 0:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0 and t > t0:
            t0, s0 = t, side
        elif p > 0 and t < t1:
            t1, s1 = t, side
        if t0 > t1:
            return None
    return t0, s0, t1, s1


def judge_window(w: dict, pts: list) -> dict:
    name = w["name"]
    if w["mode"] == "end":
        ok = _inside(w, pts[-1])
        return {"window": name, "ok": ok, "why": "" if ok else say(
            "{w}: the curve ends at ({x}, {y}), outside the window", w=name, x=f"{pts[-1][0]:g}", y=f"{pts[-1][1]:g}")}
    if w["mode"] == "avoid":
        for i, p in enumerate(pts):
            if _inside(w, p) or (i and _clip(w, pts[i - 1], p)):
                return {"window": name, "ok": False,
                        "why": say("{w}: the curve goes into a window it must avoid near point {n}", w=name, n=i + 1)}
        return {"window": name, "ok": True, "why": ""}
    hits = [(i, c) for i in range(1, len(pts)) if (c := _clip(w, pts[i - 1], pts[i]))]
    if not hits:
        return {"window": name, "ok": False, "why": say("{w}: the curve does not pass through the window", w=name)}
    enter = hits[0][1][1] or "start"                       # the side crossed coming in, None: the curve starts inside
    leave = hits[-1][1][3] or "end"                        # the side crossed going out, None: it ends inside
    why = []
    if enter != w["enter"]:
        why.append(say("{w}: comes in across {got}, not {want}", w=name, got=say(enter), want=say(w["enter"])))
    if leave != w["exit"]:
        why.append(say("{w}: goes out across {got}, not {want}", w=name, got=say(leave), want=say(w["exit"])))
    return {"window": name, "ok": not why, "why": "; ".join(why)}


def judge(points, windows) -> dict:
    """{"result": pass / fail / unknown, "windows": [{window, ok, why}], "why": [...]}"""
    if not windows:
        return {"result": "unknown", "windows": [], "why": [say("no windows are set for this curve")]}
    pts = check_points(points)
    if len(pts) < 2:
        return {"result": "unknown", "windows": [], "why": [say("fewer than 2 points")]}
    res = [judge_window(w, pts) for w in windows]
    return {"result": "pass" if all(r["ok"] for r in res) else "fail", "windows": res,
            "why": [r["why"] for r in res if not r["ok"]]}
