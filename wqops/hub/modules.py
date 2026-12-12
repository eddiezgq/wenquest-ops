"""What this installation has (ADR-0034, ADR-0039; issue #145).

The installer asks which package to install and keeps the answer in WQO_INSTALL:

- ``quality``       问渠质量 (with PLM) on its own: no ERPNext; items, suppliers and customers are kept in the hub
                    itself (wqops.hub.masterdata) and the ERPNext sync is off.
- ``erp``           问渠 ERP (with PLM): ERPNext and the ops hub; the quality pages are not shown.
- ``quality,erp``   both, on one server (the default, and what every installation before #145 was).

PLM comes with either. Which pages a company turns on inside what is installed stays in the company manifest
(``modules``); this only says what software is there.
"""

from __future__ import annotations

import os

PACKAGES = ("quality", "erp")
DEFAULT = "quality,erp"


class ModulesError(ValueError):
    pass


def parse(value: str | None) -> frozenset[str]:
    """``"quality"``, ``"erp"`` or ``"quality,erp"`` (any order, spaces allowed; "both" means both)."""
    raw = (value or "").strip().lower() or DEFAULT
    if raw == "both":
        raw = DEFAULT
    got = {x.strip() for x in raw.replace("+", ",").split(",") if x.strip()}
    bad = sorted(got - set(PACKAGES))
    if bad:
        raise ModulesError(f"unknown module(s) {', '.join(bad)}: use quality, erp or quality,erp")
    if not got:
        raise ModulesError("choose at least one module: quality, erp or quality,erp")
    return frozenset(got | {"plm"})


def installed() -> frozenset[str]:
    return parse(os.environ.get("WQO_INSTALL"))


def has(name: str) -> bool:
    return name in installed()
