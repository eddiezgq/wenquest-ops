"""Pointing at a folder (ADR-0049): formats read from file names, only new and changed files sent, documents in force
never replaced, sending that breaks off, and what follows an import by itself. Every file is written here."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from tests.test_ai import Scripted
from tests.test_doc_control import DANA, JORDAN, LEE, files_dir, world  # noqa: F401 - fixtures
from tests.test_documents import DEMO, PW, classified
from tests.test_documents_in_force import cover, take
from wqops.hub.app import create_app
from wqops.hub.docs import folders as FO
from wqops.hub.docs import library as LIB

ROOT = "Quality documents"
ONE, TWO, SPEC = f"{ROOT}/0100.08 Document Control.txt", f"{ROOT}/sub/0150.02 Good Records.txt", \
    f"{ROOT}/RS-TU-C04.01 Tubes.txt"


@pytest.fixture(autouse=True)
def enough_room(monkeypatch):
    monkeypatch.setattr(FO, "room", lambda: 10 ** 12)            # not what this machine happens to have free


def disk():
    return {ONE: cover("0100", "08", "Document control", "Apr 3, 2025"),
            TWO: cover("0150", "02", "Good records", "May 5, 2025"),
            SPEC: b"Title: Tubes\nDocument Number: RS-TU-C04\n",                    # no version: a person looks at it
            f"{ROOT}/0200-F01.03 Log.txt": cover("0200-F01", "03", "Log"),
            f"{ROOT}/shortcut.lnk": b"x"}


def seen(files):
    return [{"path": p, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in files.items()]


@pytest.mark.parametrize(("names", "want"), [
    (["0100.08 Control.pdf", "0150.02 Records.pdf"], [("####", ".##", "procedure", True)]),
    (["0100-F01.07 a.dotx", "0100-F02.02 b.xltx"], [("####-F##", ".##", "form", True)]),
    (["1300-F-AB-V01.xltx", "1300-F-CD-V02.xltx"], [("####-F-@@", "-V##", "form", True)]),
    (["RS-ET-TF-C02.01_Ch 2.pdf", "RS_0007.01 Labels.pdf"], [("RS-*", ".##", "spec", True)]),
    (["QP-05 Receiving Rev C.docx", "QP-01 Records.docx"], [("QP-##", "", "procedure", True)]),
    (["F-QA-012 Report.docx"], [("F-*", "", "form", False)]),
    (["2026-04-01 minutes.docx", "20260401 scan.pdf", "Report 2026-03.docx", "0100.08 x.lnk", "photo.png"], []),
])
def test_formats_are_read_from_the_names(names, want):
    assert [(s["shape"], s["version"], s["doc_type"], s["sure"]) for s in FO.suggest(names)] == want


def client(db_url, who=DANA, ai=None):
    c = TestClient(create_app({}, lambda: (DEMO, "ok"), db_url=db_url, **({"ai": ai} if ai else {})))
    login(c, who)
    return c


def login(c, who):
    assert c.post("/api/login", json={"email": who, "password": PW}).status_code == 200


def send(c, fid, files, paths, **form):
    return c.post("/api/docs/imports", data={"folder_id": fid} | form,
                  files=[("files", (p, files[p])) for p in paths])


def start(c, files, then_do="confirm"):
    """Point at the folder, agree to the formats, send what is asked for."""
    r = c.post("/api/docs/folders", json={"name": ROOT, "names": list(files)}).json()
    c.put("/api/docs/number-formats", json={"formats": r["formats"] + r["suggestions"]})
    fid = r["folder"]["id"]
    v = c.post(f"/api/docs/folders/{fid}/compare", json={"files": seen(files)}).json()
    return fid, r, v, send(c, fid, files, v["send"], then_do=then_do).json()


def test_one_step_from_a_folder_to_the_list_to_sign(world, db_url):  # noqa: F811
    c, files = client(db_url), disk()
    fid, r, v, imp = start(c, files)
    assert {s["shape"] for s in r["suggestions"]} == {"####", "RS-*", "####-F##"}
    assert len(v["send"]) == 4 and v["skipped"][0]["path"].endswith(".lnk")
    done = c.get(f"/api/docs/imports/{imp['id']}").json()
    assert done["status"] == "done" and done["counts"] == {"draft": 3, "to_review": 1}
    rows = c.get("/api/docs-in-force").json()["rows"]
    assert [x["number"] for x in rows] == ["0100", "0150", "0200-F01"] and all(x["mine"] for x in rows)
    assert LIB.history(world, rows[0]["id"])[-1]["note"] == "file name and title block agree"
    again = c.post(f"/api/docs/folders/{fid}/compare", json={"files": seen(files)}).json()
    assert again["send"] == [] and again["same"] == 4
    f = c.get("/api/docs/folders").json()["folders"][0]
    assert (f["documents"], f["synced_by"], f["result"]["same"]) == (4, DANA, 4)


def test_the_model_reads_what_the_rules_are_not_sure_of(world, db_url):  # noqa: F811
    s = Scripted(classified("spec", "receiving", "Tubes", "Title: Tubes", conf="high"))
    c, files = client(db_url, ai=s.model()), disk()
    *_, imp = start(c, files, then_do="auto")
    done = c.get(f"/api/docs/imports/{imp['id']}").json()
    assert done["status"] == "done" and done["counts"] == {"draft": 3, "to_review": 1}   # its proposal waits
    (d,) = c.get("/api/docs?status=to_review").json()
    assert d["engine"] == "ai" and d["title"] == "Tubes" and len(s.requests) == 1        # the three sure ones: not sent
    assert world.execute("select count(*) as n from ai_runs").fetchone()["n"] == 1


def test_without_a_model_the_rules_do_it(world, db_url):  # noqa: F811
    c = client(db_url)
    *_, imp = start(c, disk(), then_do="auto")
    assert c.get(f"/api/docs/imports/{imp['id']}").json()["counts"] == {"draft": 3, "to_review": 1}
    assert world.execute("select count(*) as n from ai_runs").fetchone()["n"] == 0


def test_what_changed_in_the_folder(world, db_url):  # noqa: F811
    c, files = client(db_url), disk()
    fid, *_ = start(c, files)
    ids = {r["number"]: r["id"] for r in c.get("/api/docs-in-force").json()["rows"]}
    take(world, [ids["0100"]])
    files[ONE] += b"edited"                                                 # in force: told, not taken
    files[TWO] += b"edited"                                                 # a confirmed draft: the same
    files[SPEC] = cover("RS-TU-C04", "01", "Tubes")                         # still in review: the newer one counts
    files[f"{ROOT}/0300.01 New.txt"] = cover("0300", "01", "New")
    del files[f"{ROOT}/0200-F01.03 Log.txt"]
    v = c.post(f"/api/docs/folders/{fid}/compare", json={"files": seen(files)}).json()
    assert v["send"] == [SPEC, f"{ROOT}/0300.01 New.txt"]
    assert [x["path"] for x in v["in_force"]] == [ONE, TWO] and v["in_force"][0]["id"] == ids["0100"]
    assert [x["id"] for x in v["gone"]] == [ids["0200-F01"]]
    old = world.execute("select id from documents where number = 'RS-TU-C04'").fetchone()["id"]
    send(c, fid, files, v["send"], then_do="confirm")
    assert LIB.get(world, old)["status"] == "rejected"
    assert LIB.get(world, ids["0100"])["status"] == "effective" and LIB.get(world, ids["0200-F01"])["status"] == "draft"
    v = c.post(f"/api/docs/folders/{fid}/compare", json={"files": seen(files)}).json()
    assert v["send"] == [] and len(v["in_force"]) == 2


def test_what_a_person_did_not_keep_stays_out(world, db_url):  # noqa: F811
    c, files = client(db_url), disk()
    fid, _r, _v, _i = start(c, files, then_do="classify")
    assert c.get("/api/docs-in-force").json()["rows"] == []                 # classified only: nothing confirmed
    d = world.execute("select id from documents where number = '0100'").fetchone()["id"]
    LIB.reject(world, DANA, d, "not ours")
    assert c.post(f"/api/docs/folders/{fid}/compare", json={"files": seen(files)}).json()["send"] == []


def test_sending_in_parts_and_breaking_off(world, db_url):  # noqa: F811
    c, files = client(db_url), disk()
    r = c.post("/api/docs/folders", json={"name": ROOT, "names": list(files)}).json()
    c.put("/api/docs/number-formats", json={"formats": r["suggestions"]})
    fid = r["folder"]["id"]
    first = send(c, fid, files, [ONE], more="1", then_do="confirm").json()
    assert first["status"] == "extracting" and LIB.recover(world) == []
    v = c.post(f"/api/docs/folders/{fid}/compare", json={"files": seen(files)}).json()     # the page was closed
    assert ONE not in v["send"] and len(v["send"]) == 3
    assert c.get(f"/api/docs/imports/{first['id']}").json()["counts"] == {"draft": 1}
    assert send(c, fid, files, [TWO], import_id=first["id"]).status_code == 409
    second = send(c, fid, files, [TWO], more="1").json()
    last = send(c, fid, files, [SPEC], import_id=second["id"]).json()
    assert last["id"] == second["id"] and last["files"] == 2
    assert c.get(f"/api/docs/imports/{second['id']}").json()["counts"] == {"to_classify": 2}      # as before: a person


def test_subfolders_left_out_are_remembered(world, db_url, monkeypatch):  # noqa: F811
    c, files = client(db_url), disk()
    fid, *_ = start(c, files)
    url = f"/api/docs/folders/{fid}/compare"
    rest = {p: b for p, b in files.items() if not p.startswith(f"{ROOT}/sub/")}
    v = c.post(url, json={"files": seen(rest), "left_out": [f"{ROOT}/sub/"]}).json()
    assert v["gone"] == [] and v["send"] == []                      # left out is not gone
    assert c.get("/api/docs/folders").json()["folders"][0]["left_out"] == [f"{ROOT}/sub"]
    assert c.post(url, json={"files": seen(rest)}).json()["gone"] == []          # the next synchronisation knows
    assert len(c.post(url, json={"files": seen(rest), "left_out": []}).json()["gone"]) == 1
    assert c.post(url, json={"files": [], "left_out": "sub"}).status_code == 409
    monkeypatch.setattr(FO, "room", lambda: 150)
    rest[f"{ROOT}/0900.01 Photos.pdf"] = b"x" * 100                  # and one more in the backups
    rest[f"{ROOT}/0901.01 Small.txt"] = b"y" * 50                    # the small one goes, the other is named
    v = c.post(url, json={"files": seen(rest)}).json()
    assert v["send"] == [f"{ROOT}/0901.01 Small.txt"]
    assert [x["path"] for x in v["skipped"] if "no room" in x["why"]] == [f"{ROOT}/0900.01 Photos.pdf"]


def test_what_the_browser_could_not_open_is_named_and_not_gone(world, db_url):  # noqa: F811
    c, files = client(db_url), disk()
    fid, *_ = start(c, files)
    url = f"/api/docs/folders/{fid}/compare"
    rest = seen({p: b for p, b in files.items() if p not in (ONE, TWO)})
    v = c.post(url, json={"files": rest, "unread": [ONE, f"{ROOT}/sub"]}).json()     # a file and a whole subfolder
    assert v["gone"] == [] and [x["path"] for x in v["skipped"]][:2] == [ONE, f"{ROOT}/sub"]
    assert len(c.post(url, json={"files": rest}).json()["gone"]) == 2
    assert c.post(url, json={"files": [], "unread": "x"}).status_code == 409


def test_bad_requests(world, db_url):  # noqa: F811
    c = client(db_url, LEE)
    assert c.post("/api/docs/folders", json={"name": ROOT, "names": []}).status_code == 403
    login(c, DANA)
    assert c.post("/api/docs/folders", json={"name": ROOT, "names": "x"}).status_code == 400
    assert c.post("/api/docs/folders", json={"name": " ", "names": []}).status_code == 409
    fid = c.post("/api/docs/folders", json={"name": ROOT, "names": []}).json()["folder"]["id"]
    assert c.post("/api/docs/folders", json={"name": ROOT, "names": []}).json()["folder"]["id"] == fid
    url = f"/api/docs/folders/{fid}/compare"
    for bad in ("x", [{"path": "a.txt"}], [{"path": "a.txt", "size": 1, "sha256": "zz"}]):
        assert c.post(url, json={"files": bad}).status_code == 409
    assert c.post("/api/docs/folders/999/compare", json={"files": []}).status_code == 404
    files = {"a.txt": b"x"}
    assert send(c, 999, files, ["a.txt"]).status_code == 404
    assert send(c, "x", files, ["a.txt"]).status_code == 400
    assert send(c, fid, files, ["a.txt"], then_do="approve").status_code == 400
