"""The made-up files for the rehearsal of a move are readable PDFs of the size asked for."""

import io

from pypdf import PdfReader

from tools import fill_files as F


def test_readable_and_the_size_asked_for():
    sizes = F.sizes(371, 695_000_000)
    assert len(sizes) == 371 and abs(sum(sizes) - 695_000_000) < 1000 and sizes == F.sizes(371, 695_000_000)
    assert max(sizes) < 50 * 1024 * 1024                    # the largest file the library takes
    data = F.pdf(3, 5000)
    assert "EXAMPLE file 3" in PdfReader(io.BytesIO(data)).pages[0].extract_text() and len(data) > 5000
