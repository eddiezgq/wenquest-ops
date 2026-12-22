#!/usr/bin/env python3
"""Send the files of a folder on this computer into the document library, only what is new or changed (ADR-0056).

    WQO_TOKEN=wqo_... python send_folder.py https://quality.example.com "D:\\SharePoint\\Quality" [--name "Quality"]

Needs Python 3.9 or later and nothing else. The folder is only read. The token (scope documents:send) can send files and
do nothing else; what arrives waits for a person to confirm it. Run it from the task scheduler to keep the two in step.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

JUNK = re.compile(r"(^|/)(\.|~\$|__MACOSX/|Thumbs\.db$|desktop\.ini$)", re.IGNORECASE)
OLD = re.compile(r"(^|[\s_.-])(obsolete|archived?|superseded|old( versions?)?|作废|旧版(本)?|存档)([\s_.-]|$)",
                 re.IGNORECASE)
PART_FILES, PART_BYTES = 40, 40 * 1024 * 1024


def look(root: Path, name: str, keep_old: bool = False):
    """(path in the library, file) for every file, and what could not be read. Folders of old versions are left out."""
    files, left, unread = [], set(), []
    for here, dirs, names in os.walk(root, onerror=lambda e: unread.append(name + "/" + Path(e.filename).name)):
        rel = Path(here).relative_to(root).as_posix()
        base = name if rel == "." else f"{name}/{rel}"
        for d in list(dirs):
            if JUNK.search(d) or (not keep_old and OLD.search(d)):
                dirs.remove(d)
                left.add(f"{base}/{d}")
        files += [(f"{base}/{n}", Path(here) / n) for n in sorted(names) if not JUNK.search(n)]
    return files, sorted(left), unread


def multipart(fields: dict, files: list):
    b = uuid.uuid4().hex
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for path, data in files:
        safe = path.replace('"', "%22").replace("\r", " ").replace("\n", " ")
        out += (f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{safe}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode() + data + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def http(url: str, token: str):
    def call(path: str, body: bytes, kind: str) -> dict:
        for turn in range(4):
            req = urllib.request.Request(url.rstrip("/") + "/api/integration/v1/documents/" + path, data=body,  # noqa: S310
                                         headers={"Authorization": f"Bearer {token}", "Content-Type": kind})
            try:
                with urllib.request.urlopen(req, timeout=600) as r:  # noqa: S310 - the address the person gave
                    return json.load(r)
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or turn == 3:
                    raise SystemExit(f"{path}: {exc.code} {exc.read().decode(errors='replace')[:500]}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if turn == 3:
                    raise
            time.sleep(10 * (turn + 1))
        raise AssertionError
    return call


def send(call, root: Path, name: str, keep_old: bool = False, say=print) -> dict:
    files, left, unread = look(root, name, keep_old)

    def post(path: str, d: dict) -> dict:
        return call(path, json.dumps(d).encode(), "application/json")

    folder = post("folders", {"name": name, "names": [p for p, _f in files]})["folder"]["id"]
    seen, at = [], dict(files)
    for p, f in files:
        try:
            data = f.read_bytes()
        except OSError:
            unread.append(p)
            continue
        seen.append({"path": p, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    v = post(f"folders/{folder}/compare", {"files": seen, "left_out": left, "unread": unread})
    size = {x["path"]: x["size"] for x in seen}
    parts, now = [], 0
    for p in sorted(v["send"], key=size.get):                    # documents before photos
        if not parts or len(parts[-1]) >= PART_FILES or now + size[p] > PART_BYTES:
            parts.append([])
            now = 0
        parts[-1].append(p)
        now += size[p]
    imp, sent = None, 0
    for n, part in enumerate(parts, start=1):
        fields = {"folder_id": folder, "label": f"Folder {name}"} | ({"import_id": imp} if imp else {})
        goes_on = n < len(parts) and n % 30 != 0                 # an import holds about 1200 files at most
        if goes_on:
            fields["more"] = "1"
        r = call("files", *multipart(fields, [(p, at[p].read_bytes()) for p in part]))
        imp, sent = r["id"] if goes_on else None, sent + len(part)
        say(f"sent {sent} of {len(v['send'])}")
    return {"files": len(files), "sent": sent, "same": v["same"], "skipped": v["skipped"], "gone": len(v["gone"]),
            "in_force_changed": len(v["in_force"]), "left_out": left}


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("url")
    a.add_argument("folder", type=Path)
    a.add_argument("--name", help="the folder's name in the library (default: its own)")
    a.add_argument("--keep-old", action="store_true", help="also send subfolders named obsolete, archive or old")
    o = a.parse_args()
    token = os.environ.get("WQO_TOKEN", "")
    if not token or not o.folder.is_dir():
        sys.exit("set WQO_TOKEN and name an existing folder")
    out = send(http(o.url, token), o.folder, o.name or o.folder.resolve().name, o.keep_old)
    print(json.dumps({k: v for k, v in out.items() if k != "skipped"}, ensure_ascii=False))
    for x in out["skipped"]:
        print(f"not taken: {x['path']}: {x['why']}")


if __name__ == "__main__":
    main()
