"""A computer that sends a folder with a token that can do only that (ADR-0056). Fictional data only."""

import importlib.util
import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.test_ai import Scripted
from tests.test_doc_control import DANA, JORDAN, PW, files_dir, world  # noqa: F401
from tests.test_document_folders import ONE, ROOT, SPEC, disk, enough_room  # noqa: F401
from tests.test_documents import DEMO, classified
from wqops.hub import integration as IG
from wqops.hub.app import create_app

spec = importlib.util.spec_from_file_location("send_folder", Path(__file__).parents[1] / "deploy" / "send_folder.py")
SF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SF)


def test_a_folder_is_sent_and_waits_for_a_person(world, db_url, tmp_path):  # noqa: F811
    root = tmp_path / "docs"
    for p, data in (disk() | {f"{ROOT}/Obsolete/0100.07 Old.txt": b"old", f"{ROOT}/~$x.docx": b"x"}).items():
        f = root / p.split("/", 1)[1]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    # two formats stand on one file each, so they are not taken by themselves and the model reads those two files
    s = Scripted(*[classified("other", "receiving", "Something", "Title: Something")] * 2)
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url, ai=s.model()))
    row, token = IG.new_token(world, DANA, "office PC", ["documents:send"])

    def call(path, body, kind):
        r = c.post("/api/integration/v1/documents/" + path, content=body,
                   headers={"Authorization": f"Bearer {token}", "Content-Type": kind})
        assert r.status_code == 200, r.text
        return r.json()

    SF.PART_FILES = 3                                                       # two parts
    out = SF.send(call, root, ROOT, say=lambda _x: None)
    assert (out["files"], out["sent"], out["left_out"]) == (5, 4, [f"{ROOT}/Obsolete"])
    assert [x["path"] for x in out["skipped"]] == [f"{ROOT}/shortcut.lnk"]
    docs = {d["original_name"]: d for d in world.execute("select * from documents")}
    assert {d["status"] for d in docs.values()} == {"to_review"} and len(docs) == 4          # nothing confirmed
    assert docs[ONE.rsplit("/", 1)[1]]["confidence"] == "high" and docs[ONE.rsplit("/", 1)[1]]["engine"] == "rules"
    assert docs[SPEC.rsplit("/", 1)[1]]["engine"] == "ai" and len(s.requests) == 2
    assert world.execute("select distinct created_by from doc_imports").fetchall() == [
        {"created_by": "computer: office PC"}]
    again = SF.send(call, root, ROOT, say=lambda _x: None)
    assert (again["sent"], again["same"]) == (0, 4)
    # a person confirms, in one go, and only then are they drafts
    c.post("/api/login", json={"email": JORDAN, "password": PW})
    ids = [d["id"] for d in c.get("/api/docs?status=to_review").json() if d["batch_ok"]]
    assert len(c.post("/api/docs/confirm-batch", json={"ids": ids}).json()["confirmed"]) == 2
    assert len(IG.calls(world, row["id"])) >= 6


def test_the_token_can_do_nothing_else_and_ends(world, db_url):  # noqa: F811
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url))
    row, token = IG.new_token(world, DANA, "office PC", ["documents:send"])
    _r, other = IG.new_token(world, DANA, "bench", ["measurements:send"])
    h = {"Authorization": f"Bearer {token}"}
    for path in ("/api/docs", "/api/docs/1/file", "/api/users", "/api/docs/folders"):
        assert c.get(path, headers=h).status_code == 401, path
    assert c.get("/api/integration/v1/events", headers=h).status_code == 403
    go = {"content": json.dumps({"name": "x", "names": []}), "headers": h}
    assert c.post("/api/integration/v1/documents/folders", **go).status_code == 200
    assert c.post("/api/integration/v1/documents/folders", content="{}",
                  headers={"Authorization": f"Bearer {other}"}).status_code == 403
    assert c.post("/api/integration/v1/documents/files").status_code == 401
    world.execute("update integration_tokens set expires_at = now() - interval '1 second' where id = %s", (row["id"],))
    assert c.post("/api/integration/v1/documents/folders", **go).status_code == 401
