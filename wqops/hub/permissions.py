"""What each role may do (ADR-0005). The owner may do everything."""

from __future__ import annotations

from wqops import i18n as I18N

PERMISSIONS = {
    "dashboard:view": "See the dashboard and the ops hub",
    "inventory:view": "See items, stock and warehouses",
    "sales:view": "See customers and sales orders",
    "sales:quote": "Estimate and quote jobs, set the shop's rates (ADR-0037)",
    "production:draft": "Draft work orders for someone to confirm (ADR-0037)",
    "purchasing:view": "See suppliers and purchase orders",
    "purchasing:draft": "Draft purchase orders for someone to confirm",
    "finance:view": "See invoices, receivables and payables (ADR-0018)",
    "quality:view": "See inspections, nonconformances and CAPA",
    "quality:edit": "Record inspections, nonconformances, 8D and CAPA",
    "quality:report": "Report a problem from the floor: item, quantity, where, photo (ADR-0042)",
    "documents:view": "See the document library",
    "documents:edit": "Upload documents, confirm their classification and send them for approval",
    "workflows:configure": "Change quality workflows and enable versions others changed",
    "qms:configure": "Adopt quality standards, say what does not apply and link evidence",
    "data:import": "Import items, customers, suppliers, opening stock and open orders from another system (ADR-0020)",
    "ai:use": "Ask the AI assistant and receive drafts",
    "ai:configure": "Configure the AI assistant",
    "users:view": "See who has access",
    "users:manage": "Set other people's passwords (who has access comes from the company manifest)",
    "settings:edit": "Change platform settings",
    "integrations:manage": "Give machines and other systems access tokens, and revoke them (ADR-0020)",
    "plm:view": "See parts, their revisions and BOMs (ADR-0026)",
    "plm:edit": "Create parts, edit draft revisions and draft BOMs",
    "plm:release": "Release part and BOM revisions with a signature, and set part numbering",
}

_VIEW = {"dashboard:view", "inventory:view", "sales:view", "purchasing:view", "quality:view", "documents:view"}
_DOCS = {"documents:view", "documents:edit"}
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": frozenset(PERMISSIONS),
    "ops_manager": frozenset(_VIEW | _DOCS | {"purchasing:draft", "quality:edit", "ai:use", "users:view",
                                             "sales:quote", "production:draft",
                                             "data:import", "plm:view"}),
    "warehouse": frozenset({"dashboard:view", "inventory:view", "purchasing:view", "quality:view", "quality:report",
                            "ai:use", "documents:view"}),
    "purchasing": frozenset({"dashboard:view", "inventory:view", "purchasing:view", "purchasing:draft",
                             "quality:view", "ai:use", "documents:view"}),
    "sales": frozenset({"dashboard:view", "inventory:view", "sales:view", "sales:quote", "ai:use", "documents:view"}),
    "quality": frozenset({"dashboard:view", "inventory:view", "purchasing:view", "quality:view", "quality:edit",
                          "ai:use", "workflows:configure", "qms:configure", "plm:view"} | _DOCS),
    "ai_specialist": frozenset(_VIEW | _DOCS | {"ai:use", "ai:configure", "users:view"}),
    "engineering": frozenset({"dashboard:view", "inventory:view", "purchasing:view", "quality:view", "quality:report",
                              "ai:use", "documents:view", "plm:view", "plm:edit", "plm:release"}),
}


def of(roles) -> frozenset[str]:
    out: set[str] = set()
    for r in roles or ():
        out |= ROLE_PERMISSIONS.get(r, frozenset())
    return frozenset(out)


def allows(roles, permission: str) -> bool:
    if permission not in PERMISSIONS:
        raise KeyError(f"unknown permission {permission!r}")
    return permission in of(roles)


def describe(permission: str) -> str:
    """What a permission allows, in the reader's language (ADR-0023)."""
    return I18N.label(PERMISSIONS[permission])
