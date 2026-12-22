"""Pointing at a folder (ADR-0049): the number formats its file names show, and what in it the library has not seen.

The browser reads the folder and sends names and fingerprints first; only files that are new or changed follow. The
folder is never written to. A file that changed there while its document is in force, or on its way to be, is listed
and not taken: it comes in as a new revision. A changed file still waiting for review takes the place of the older one.

Plain code: no AI, no network (tests/test_isolation.py).
"""

from __future__ import annotations

import re
import shutil
from collections import Counter, defaultdict

from psycopg.types.json import Jsonb

from wqops.hub.docs import classify as K
from wqops.hub.docs import extract as X
from wqops.hub.docs import formats as NF
from wqops.hub.docs import library as LIB
from wqops.hub.docs import store as F
from wqops.i18n import say

MAX_FILES = 5000
COPIES = 2                           # the file itself and one in the backups, which keep each file once
RESERVE = 2 * 10 ** 9                # left free for the database, ERPNext and their nightly backups
HELD = ("draft", "in_review", "approved", "effective", "confirmed", "obsolete")

# ---------------------------------------------------------------- the formats the names show

_HEAD = re.compile(r"([A-Za-z]{1,6}(?=[-_]\d|-[A-Za-z0-9])|\d{2,6})((?:-[A-Za-z0-9]+)*)(\.\d{1,3})?(?![A-Za-z0-9-])")
_VERSION_SEG = re.compile(r"(V|REV|R)(\d{1,3})")
_DATE = re.compile(r"(19|20)\d{2}(-?\d{2}(-?\d{2})?)?$")
_BY_PREFIX = {"RS": "spec", "IFU": "spec", "TP": "spec", "SPEC": "spec", "DWG": "spec", "WI": "work_instruction",
              "F": "form", "FM": "form", "FRM": "form", "FORM": "form", "QP": "procedure", "SOP": "procedure",
              "QM": "procedure", "P": "procedure", "CERT": "certificate"}


def _parts(name: str) -> tuple[list[str], str] | None:
    """(the pieces of the number, how the version follows it) of one file name, or None when it carries no number."""
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name.rsplit("/", 1)[-1]).strip()
    stem = re.sub(r"\s*-\s*(?=[A-Z0-9]+\b)", "-", re.sub(r"_(?=\d)", "-", stem, count=1))
    m = _HEAD.match(stem)
    if not m or _DATE.match(m.group(0)):
        return None
    segs = [m.group(1).upper(), *(s.upper() for s in m.group(2).split("-") if s)]
    if not any(ch.isdigit() for s in segs for ch in s):
        return None
    if m.group(3):
        return segs, "." + "#" * max(2, len(m.group(3)) - 1)
    v = _VERSION_SEG.fullmatch(segs[-1])
    if v and len(segs) > 1:
        return segs[:-1], f"-{v.group(1)}{'#' * len(v.group(2))}"
    return segs, ""


def _seg(s: str) -> str:
    if s.isdigit():
        return "#" * len(s)
    if m := re.fullmatch(r"([A-Z]{1,3})(\d+)", s):
        return m.group(1) + "#" * len(m.group(2))
    return s if len(s) == 1 else "@" * len(s) if s.isalpha() else "*"


def _type(segs: list[str], names: list[str]) -> str:
    if segs[0].isalpha() and segs[0] in _BY_PREFIX:
        return _BY_PREFIX[segs[0]]
    if segs[0].isdigit():
        tail = next((s[0] for s in segs[1:] if s[0].isalpha()), "")
        return "form" if tail == "F" else "procedure"
    said = Counter(t for n in names for t, rx in K._TYPE_RULES if re.search(rx, K.norm(n)))
    return said.most_common(1)[0][0] if said else "other"


def suggest(names: list[str]) -> list[dict]:
    """The number formats a set of file names shows: shape, version, type, how many files and a few of them."""
    groups: dict[str, list[tuple[list[str], str, str]]] = defaultdict(list)
    by_prefix: dict[str, set[str]] = defaultdict(set)
    read = [(n, p) for n in names if X.accepted(n) and (p := _parts(n))]
    for _n, (segs, _v) in read:
        if segs[0].isalpha():
            by_prefix[segs[0]].add("-".join([segs[0], *map(_seg, segs[1:])]))
    for n, (segs, version) in read:
        shape = "-".join([segs[0] if segs[0].isalpha() else _seg(segs[0]), *map(_seg, segs[1:])])
        if segs[0].isalpha() and (len(by_prefix[segs[0]]) > 1 or "*" in shape or "@" in shape):
            shape = f"{segs[0]}-*"                                     # its numbers are built in several ways
        groups[shape].append((segs, version, n))
    out = []
    for shape, rows in groups.items():
        version = Counter(v for _s, v, _n in rows if v).most_common(1)
        v = version[0][0] if version else ""
        if NF.problem(shape, v):
            continue
        files = [n.rsplit("/", 1)[-1] for _s, _v, n in rows]
        out.append({"shape": shape, "version": v, "doc_type": _type(rows[0][0], files), "files": len(rows),
                    "examples": sorted(set(files))[:3], "sure": len(rows) > 1})
    return sorted(out, key=lambda r: (-r["files"], r["shape"]))[:40]


# ---------------------------------------------------------------- the folder and the library

def get(conn, fid: int) -> dict:
    r = conn.execute("select * from doc_folders where id = %s", (fid,)).fetchone()
    if r is None:
        raise KeyError(fid)
    return r


def listing(conn) -> list[dict]:
    return conn.execute("select f.*, (select count(*) from documents d where d.folder_id = f.id and "
                        "d.status <> 'rejected') as documents from doc_folders f order by f.name").fetchall()


def point_at(conn, email: str, name: str) -> dict:
    """The folder's record; the same folder name is the same folder, whoever points at it."""
    name = re.sub(r"[\\/]+", " ", name or "").strip()[:200]
    if not name:
        raise LIB.DocError(say("the folder needs a name"))
    return conn.execute("insert into doc_folders (name, created_by) values (%s, %s) on conflict (name) do update set "
                        "name = excluded.name returning *", (name, email)).fetchone()


def room() -> int:
    """Free bytes where the files are kept."""
    root = F.root()
    while not root.exists():
        root = root.parent
    return max(0, shutil.disk_usage(root).free - RESERVE)


def _clean_left_out(raw, most: int = 2000) -> list[str]:
    if not isinstance(raw, list) or len(raw) > most or not all(isinstance(x, str) and x.strip("/") for x in raw):
        raise LIB.DocError(say("the subfolders left out are a list of paths"))
    return sorted({x.strip("/") for x in raw})


def _fitting(sizes: dict[str, int]) -> set[str]:
    """What there is room for with the nightly backups; small files, the documents, come first and the rest waits."""
    fits, left = set(), room() // COPIES
    for p in sorted(sizes, key=sizes.get):
        left -= sizes[p]
        if left < 0:
            break
        fits.add(p)
    return fits


def compare(conn, email: str, fid: int, files, left_out=None, *, unread=None) -> dict:
    """Which of the files the library needs: ``send`` (paths), and for people ``in_force`` (changed there while the
    document is under control here), ``gone`` (no longer in the folder) and ``skipped``.
    ``unread``: files and subfolders the browser could not open; they are skipped, not gone."""
    folder = get(conn, fid)
    out_of_it = folder["left_out"] if left_out is None else _clean_left_out(left_out)
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise LIB.DocError(say("a folder holds at most {n} files here", n=MAX_FILES))
    here: dict[str, dict] = {}
    shut = _clean_left_out(unread or [], MAX_FILES)
    skipped = [{"path": p, "why": say("the browser could not open it")} for p in shut]
    for f in files:
        if not isinstance(f, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256") or "")) or \
                type(f.get("size")) is not int:
            raise LIB.DocError(say("each file comes with its path, size and fingerprint"))
        path = "/".join(x for x in LIB.clean_path(str(f.get("path") or "")) if x)
        if not X.accepted(path):
            skipped.append({"path": path, "why": say("this kind of file is not taken")})
        elif f["size"] > F.MAX_BYTES or f["size"] == 0:
            skipped.append({"path": path, "why": say("too large") if f["size"] else say("the file is empty")})
        else:
            here[path] = f
    seen = {r["sha256"] for r in conn.execute("select distinct sha256 from documents where sha256 = any(%s)",
                                              ([f["sha256"] for f in here.values()],))}
    known: dict[str, dict] = {}                                       # the latest document of each path
    for d in conn.execute("select id, path, original_name, status, number, title, revision from documents where "
                          "folder_id = %s order by id", (fid,)):
        known[f"{d['path']}/{d['original_name']}".strip("/")] = d
    send, in_force = [], []
    for path, f in here.items():
        if f["sha256"] in seen:
            continue
        d = known.get(path)
        if d and d["status"] in HELD:
            in_force.append({"path": path, "id": d["id"], "name": LIB.name_of(d)})
        else:
            send.append(path)
    gone = [{"path": p, "id": d["id"]} for p, d in sorted(known.items()) if p not in here and
            d["status"] not in ("rejected", "obsolete") and not any(p.startswith(x + "/") for x in out_of_it) and
            not any(p == x or p.startswith(x + "/") for x in shut)]
    fits = _fitting({p: here[p]["size"] for p in send})
    skipped += [{"path": p, "why": say("no room on the server for now")} for p in send if p not in fits]
    same, send = len(here) - len(send) - len(in_force), [p for p in send if p in fits]
    out = {"send": send, "same": same, "in_force": in_force, "gone": gone,
           "skipped": skipped}
    kept = {**out, "send": len(send), "gone": gone[:200], "skipped": skipped[:200], "in_force": in_force[:200]}
    conn.execute("update doc_folders set synced_by = %s, synced_at = now(), result = %s, left_out = %s "
                 "where id = %s", (email, Jsonb(kept), Jsonb(out_of_it), fid))
    return out


def unfinished(conn, fid: int) -> list[int]:
    """Imports of this folder whose sending broke off: what has arrived is worked through now."""
    return [r["id"] for r in conn.execute("update doc_imports set complete = true where folder_id = %s and not "
                                          "complete returning id", (fid,))]


def took(conn, email: str, fid: int, doc: dict) -> None:
    """A file of the folder was stored: an older one at the same place that nobody has confirmed yet makes way."""
    conn.execute("update documents set folder_id = %s where id = %s", (fid, doc["id"]))
    for old in conn.execute("update documents set status = 'rejected', updated_at = now() where folder_id = %s and "
                            "path = %s and original_name = %s and id <> %s and status in ('to_classify', 'to_review') "
                            "returning id", (fid, doc["path"], doc["original_name"], doc["id"])).fetchall():
        LIB.log(conn, old["id"], email, "not kept", say("changed in the folder (document {id})", id=doc["id"]))


def confirm_sure(conn, email: str, import_id: int) -> int:
    """After an import whose sender asked for it: confirm, in their name, what the file name and the title block agree
    on. The rest waits for a person."""
    ids = [r["id"] for r in conn.execute("select id from documents where import_id = %s and status = 'to_review' and "
                                         "duplicate_of is null order by id", (import_id,))]
    done = LIB.confirm_batch(conn, email, ids)["confirmed"]
    for i in done:
        LIB.log(conn, i, email, "confirmed with the import", say("file name and title block agree"))
    return len(done)
