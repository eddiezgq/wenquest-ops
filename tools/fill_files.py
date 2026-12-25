"""Made-up PDF files for the rehearsal of a move (docs/ops, "Move to another server"): as many and as large as the
library of a real company, each a readable page with a random stream behind it, so nothing compresses away.

    python tools/fill_files.py FOLDER COUNT MEGABYTES"""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path


def pdf(n: int, size: int) -> bytes:
    """One page that says which file it is, and a stream of `size` random bytes that no page uses."""
    text = f"BT /F1 24 Tf 72 700 Td (EXAMPLE file {n} for the move) Tj ET".encode()
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
             b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>",
             b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
             b"<< /Length %d >>\nstream\n%s\nendstream" % (size, os.urandom(size))]
    out, at = bytearray(b"%PDF-1.4\n"), []
    for i, p in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, p)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1)
    out += b"".join(b"%010d 00000 n \n" % a for a in at)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, start))


def sizes(count: int, total: int) -> list[int]:
    """Many small files and a few large ones, as in a real library; together `total` bytes, the same every time."""
    rng = random.Random(7)  # noqa: S311 - sizes, not secrets
    w = [rng.lognormvariate(0, 1.2) for _ in range(count)]
    whole = sum(w)
    return [max(1000, int(total * x / whole)) for x in w]


if __name__ == "__main__":
    folder, n, mb = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    folder.mkdir(parents=True, exist_ok=True)
    for k, s in enumerate(sizes(n, mb * 1_000_000), 1):
        (folder / f"EXAMPLE-{k:04d} move test.pdf").write_bytes(pdf(k, s))
    print(n, "files", sum(f.stat().st_size for f in folder.iterdir()) // 1_000_000, "MB")
