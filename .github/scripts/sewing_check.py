"""CI, the sewing machine demo company (ADR-0026 26f), inside the hub container after the demo load: the story's
numbers come out of the impact analysis of a design change to the rotary hook, from what ERPNext holds."""
import os

from wqops.erp_setup import client_from_env
from wqops.hub import accounts as Acc
from wqops.hub import db as DB
from wqops.hub.plm import ecn as ECN
from wqops.hub.plm import parts as PT
from wqops.hub.quality import change_control as CH

conn = DB.connect(os.environ["WQO_DB"])
eng = Acc.get(conn, "caiming@demo.example")
class Undo(Exception):
    pass


try:
    with conn.transaction():          # looked at, then undone: the demo stays as loaded
        ch = CH.create(conn, eng["email"], {"title": "CI", "kind": "product", "owner": eng["email"],
                                            "description": "CI", "reason": "CI"})
        ECN.add_item(conn, eng, ch["id"], {"part_id": PT.by_code(conn, "WQ88-1711")["id"], "scope": "part"})
        row = ECN.analyse(conn, eng, ch["id"], client_from_env())["impact"]["data"]["parts"][0]
        print({k: row[k] for k in ("stock", "purchase_orders", "work_orders", "sales_orders")})
        tops = sorted(a["code"] for a in row["used_in"] if a["top"])
        print(tops)
        if row["stock"] != "120":         # issue #155: is ERPNext short, or the sync? say both before failing
            erp = client_from_env()
            bins = erp.list("Bin", filters=[["item_code", "=", "WQ88-1711"]], fields=["warehouse", "actual_qty"])
            sle = erp.list("Stock Ledger Entry", filters=[["item_code", "=", "WQ88-1711"], ["is_cancelled", "=", 0]],
                           fields=["name", "voucher_type", "actual_qty", "modified", "creation"], limit=1000)
            hub = {r["name"]: r["data"] for r in conn.execute(
                "select name, data from erp_docs where doctype = 'Stock Ledger Entry' and not deleted and "
                "data->>'item_code' = 'WQ88-1711'")}
            print("ERPNext bins:", bins)
            print("ERPNext SLE:", len(sle), "sum", sum(float(x["actual_qty"]) for x in sle), "hub SLE:", len(hub))
            for x in sle:
                if x["name"] not in hub:
                    print("  missing in hub:", x)
            for name, d in hub.items():
                if name not in {x["name"] for x in sle}:
                    print("  in hub, not live in ERPNext:", name, d.get("voucher_type"), d.get("actual_qty"),
                          d.get("is_cancelled"), d.get("docstatus"), d.get("modified"))
        assert row["stock"] == "120", row["stock"]
        assert [p["open"] for p in row["purchase_orders"]] == ["60", "60"], row["purchase_orders"]
        assert len(row["work_orders"]) == 2 and len(row["sales_orders"]) == 3, row
        # WenQuest round 138: models are T/E/D of WQ-LS; the low-oil ones (…D) use the coated hook WQ88-1721
        assert tops == ["WQ88-0000", "WQ88-0000-NES", "WQ88-0000-NMS", "WQ88-0000-TES", "WQ88-0000-TMS"], tops
        assert not any(t.startswith("WQ73") for t in tops)         # the overlock machine has no rotary hook
        raise Undo
except Undo:
    pass
n = conn.execute("select count(*) as n from plm_parts where status = 'released'").fetchone()["n"]
capa = conn.execute("select status, root_cause from capas").fetchone()
print(n, "parts released;", capa["status"])
assert n >= 450 and capa["status"] == "investigation" and "梭尖硬度" in capa["root_cause"]
# the ready parts manual (rounds 124, 138): names in English; exploded views made by the FreeCAD add-on (33b)
m = conn.execute("select m.edition, m.pages, m.names_open, p.item_code from plm_manuals m join plm_parts p on "
                 "p.id = m.part_id").fetchone()
ex = [(r["state"], r["source"]) for r in conn.execute("select e.state, e.source from plm_explodes e")]
pics = sum(1 for p in m["pages"] if p["picture"])
print(m["item_code"], "manual edition", m["edition"], len(m["pages"]), "pages,", pics, "with an exploded view;",
      ex.count(("confirmed", "freecad")), "from FreeCAD confirmed,", ex.count(("pending", "freecad")), "waiting")
assert m["item_code"] == "WQ88-0000-TED" and m["edition"] == 1 and m["names_open"] == 0
assert pics >= 8 and ex.count(("pending", "freecad")) == 1
print("sewing demo: OK")
