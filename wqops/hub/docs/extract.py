"""Text from imported files (ADR-0014 item 2): local code only, no network. PDF, Word, Excel, CSV and text are read
directly; scanned pages and images go through local OCR (Tesseract: Chinese and English when the Chinese language
data is installed, else English). A file that yields no text is marked
``no_text`` and can still be classified by a person.
"""

from __future__ import annotations

import csv
import io
import mimetypes
import re
import zipfile
from dataclasses import dataclass
from functools import cache
from pathlib import PurePosixPath

from wqops.i18n import say

TEXT = {".txt", ".md", ".csv"}
IMAGES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
OLD = {".doc", ".xls"}                                  # kept, but their text cannot be read here
WORD = {".docx", ".docm", ".dotx", ".dotm"}             # documents and templates
EXCEL = {".xlsx", ".xlsm", ".xltx", ".xltm"}
ACCEPTED = {".pdf"} | WORD | EXCEL | TEXT | IMAGES | OLD
MAX_CHARS = 2_000_000
MAX_ROWS = 5000
MAX_OCR_PIXELS = 25_000_000                             # about 25 MB in grayscale
MAX_OCR_PAGES = 200
MAX_BOX_HEIGHT = 40                                     # points: a filled-in line, not a figure
MIN_PDF_CHARS = 40                                      # fewer per page than this: treat the PDF as scanned


@dataclass
class Text:
    body: str
    status: str                                         # ok | ocr | no_text | error
    note: str = ""


def suffix(name: str) -> str:
    return PurePosixPath(name.lower()).suffix


def accepted(name: str) -> bool:
    return suffix(name) in ACCEPTED


def mime(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def clean(s: str) -> str:
    s = s.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t ]+", " ", s)
    s = re.sub(r"\n[ ]+", "\n", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()[:MAX_CHARS]


_HAN = re.compile(r"[\u3400-\u9fff]")


def looks_chinese(text: str) -> bool:
    """Text decoded as GB18030 that is really Chinese: Western Windows-1252 bytes also decode as GB18030 ("Müller"
    becomes a rare character), but then the characters are lone and outside the common GB2312 set. Real Chinese has
    characters side by side, nearly all of them common."""
    han = _HAN.findall(text)
    if not han or not re.search(r"[\u3400-\u9fff]{2}", text):
        return False
    common = 0
    for ch in han:
        try:
            ch.encode("gb2312")
            common += 1
        except UnicodeEncodeError:
            pass
    return common >= 0.9 * len(han)


def _decode(data: bytes) -> str:
    """UTF-16 with its mark, UTF-8 (with or without the mark Excel writes), Chinese GBK/GB18030 (what Excel in China
    saves as CSV) when the bytes read cleanly as Chinese, else Windows-1252 and finally Latin-1."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("gb18030")
        if looks_chinese(text):
            return text
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        return data.decode("latin-1")


@cache
def ocr_lang() -> str:
    """Tesseract's languages: Chinese and English when the simplified-Chinese data (chi_sim) is installed."""
    try:
        import pytesseract  # noqa: PLC0415

        return "chi_sim+eng" if "chi_sim" in pytesseract.get_languages(config="") else "eng"
    except Exception:
        return "eng"


def ocr_image(img) -> str:
    import pytesseract  # noqa: PLC0415 - only needed for scans

    w, h = img.size
    if min(w, h) < 20 or max(w, h) > 40 * min(w, h):     # rules, lines and slivers hold no text
        return ""
    img = img.convert("L")
    k = min(1000 / min(w, h), (MAX_OCR_PIXELS / (w * h)) ** 0.5, 4.0)
    if k > 1:                                           # small scans read better enlarged, within a memory cap
        img = img.resize((int(w * k), int(h * k)))
    lang = ocr_lang()
    out = pytesseract.image_to_string(img, lang=lang)
    if "chi_sim" in lang:                               # Tesseract puts spaces between Chinese characters
        out = re.sub(r"(?<=[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]) +(?=[\u3400-\u9fff\u3000-\u303f\uff00-\uffef])",
                     "", out)
    return out


def _ocr_ready() -> bool:
    try:
        import pytesseract  # noqa: PLC0415

        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _image(data: bytes) -> Text:
    from PIL import Image  # noqa: PLC0415

    if not _ocr_ready():
        return Text("", "no_text", say("OCR (Tesseract) is not installed on this server"))
    with Image.open(io.BytesIO(data)) as img:
        pages = []
        for i in range(getattr(img, "n_frames", 1)):
            img.seek(i)
            pages.append(ocr_image(img.copy()))
    body = clean("\n\n".join(pages))
    return Text(body, "ocr" if body else "no_text", "" if body else say("OCR found no text"))


def _filled_boxes(page) -> list[tuple[float, float, str]]:
    """What a signing or form-filling tool drew over the page: small form objects with a few words, and where."""
    from pypdf.generic import ContentStream  # noqa: PLC0415

    res = page.get("/Resources")
    objs = (res.get_object() if res else {}).get("/XObject")
    objs = objs.get_object() if objs else {}
    small = {}
    for k in objs:
        o = objs[k].get_object()
        box = o.get("/BBox")
        if o.get("/Subtype") == "/Form" and box and abs(float(box[3]) - float(box[1])) <= MAX_BOX_HEIGHT:
            text = re.sub(r"\s+", " ", page.extract_xform_text(o)).strip()
            if 0 < len(text) <= 120:
                small[k] = text
    if not small:
        return []
    out, at, stack = [], (0.0, 0.0), []
    for args, op in ContentStream(page.get_contents(), page.pdf).operations:
        if op == b"q":
            stack.append(at)
        elif op == b"Q" and stack:
            at = stack.pop()
        elif op == b"cm" and [float(a) for a in args[:4]] == [1.0, 0.0, 0.0, 1.0]:
            at = (at[0] + float(args[4]), at[1] + float(args[5]))
        elif op == b"Do" and args and args[0] in small:
            out.append((*at, small[args[0]]))
    return out


def _page_text(page) -> str:
    """The text of a page. A filled-in box is put after the words left of it on its line ("Effective Date: Apr 3,
    2026"): in the file it only comes at the end of the page, away from its label."""
    chunks: list[tuple[float, float, str]] = []

    def seen(text, cm, tm, _font, _size):
        if text.strip():
            chunks.append((tm[4] * cm[0] + tm[5] * cm[2] + cm[4], tm[4] * cm[1] + tm[5] * cm[3] + cm[5],
                           text.strip("\n")))

    body = page.extract_text(visitor_text=seen) or ""
    try:
        boxes = _filled_boxes(page)
    except Exception:                                    # an odd file: its plain text still counts
        return body
    left_edge: dict[int, float] = {}                     # the box before on the same line
    for x, y, value in sorted(boxes, key=lambda b: (-b[1], b[0])):
        row = round(y / 10)
        near = sorted(c for c in chunks if abs(c[1] - y) <= 9 and left_edge.get(row, -1.0) < c[0] < x)
        left_edge[row] = x
        label = re.sub(r"\s+", " ", "".join(c[2] for c in near)).strip()
        if len(label) < 3:
            continue
        m = re.search(r"\s+".join(re.escape(w) for w in label.split(" ")), body)
        if m and value not in body[m.end():m.end() + len(value) + 4]:
            body = f"{body[:m.end()]} {value} {body[m.end():]}"
    return body


def _pdf(data: bytes) -> Text:
    import pypdf  # noqa: PLC0415

    reader = pypdf.PdfReader(io.BytesIO(data))
    pages = [_page_text(p) for p in reader.pages]
    blank = [i for i, t in enumerate(pages) if len(clean(t)) < MIN_PDF_CHARS and _drawn(reader.pages[i])]
    body = clean("\n\n".join(pages))
    if not blank:
        return Text(body, "ok" if body else "no_text", "" if body else say("no text found in the PDF"))
    if not _ocr_ready():
        return Text(body, "ok" if body else "no_text", "" if body else say("scanned PDF; OCR is not installed"))
    ocr = 0                                              # scanned pages, or letters drawn as shapes: read each picture
    for i, img in _pictures(data, blank):
        text = ocr_image(img)
        if len(clean(text)) > len(clean(pages[i])):
            pages[i] = text
            ocr += 1
    body = clean("\n\n".join(pages))
    return Text(body, ("ocr" if ocr else "ok") if body else "no_text", "" if body else say("no text found in the PDF"))


def _drawn(page) -> bool:
    """Something is on the page (an empty last page of a file is not a scan)."""
    try:
        return len(page.get_contents().get_data()) > 20 if page.get_contents() is not None else False
    except Exception:
        return True


def _pictures(data: bytes, pages: list[int]):
    """The given pages as pictures, about 200 dots per inch, one at a time."""
    import pypdfium2 as pdfium  # noqa: PLC0415 - only needed for scans

    pdf = pdfium.PdfDocument(data)
    try:
        for i in pages[:MAX_OCR_PAGES]:
            page = pdf[i]
            w, h = page.get_size()
            scale = min(200 / 72, (MAX_OCR_PIXELS / max(1.0, w * h)) ** 0.5)
            yield i, page.render(scale=scale).to_pil()
    finally:
        pdf.close()


_WORD_MAIN = re.compile(rb"application/vnd\.(?:openxmlformats-officedocument\.wordprocessingml\.template|"
                        rb"ms-word\.(?:document|template)\.macroEnabled(?:Template)?)\.main\+xml")


def _as_document(data: bytes) -> bytes:
    """A Word template (.dotx, .dotm) or a document with macros read as a plain document: only the declared type of
    the main part differs. The stored file stays as it is."""
    src = zipfile.ZipFile(io.BytesIO(data))
    types = src.read("[Content_Types].xml")
    if not _WORD_MAIN.search(types):
        return data
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            z.writestr(i, _WORD_MAIN.sub(b"application/vnd.openxmlformats-officedocument.wordprocessingml.document."
                                         b"main+xml", types) if i.filename == "[Content_Types].xml" else src.read(i))
    return out.getvalue()


def _docx(data: bytes) -> Text:
    import docx  # noqa: PLC0415

    d = docx.Document(io.BytesIO(_as_document(data)))
    parts, seen = [], set()
    for s in d.sections:                                # "Doc No." and "Rev" often live in the header
        block = _word_lines(s.header._element)
        if tuple(block) not in seen:
            seen.add(tuple(block))
            parts += block
    parts += _word_lines(d.element.body)
    for s in d.sections:
        block = _word_lines(s.footer._element)
        if tuple(block) not in seen:
            seen.add(tuple(block))
            parts += block
    body = clean("\n".join(parts))
    return Text(body, "ok" if body else "no_text")


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _run_text(el) -> str:
    """The visible words under an element: field codes (TOC, HYPERLINK, TA ...) and deleted text are not words."""
    out = []
    for x in el.iter(f"{_W}t", f"{_W}tab", f"{_W}br", f"{_W}cr"):
        out.append((x.text or "") if x.tag == f"{_W}t" else " ")
    return "".join(out)


def _word_lines(el) -> list[str]:
    """Paragraphs and table rows in the order they are read, also inside content controls (the boxes of a template).
    A table row is one line, its cells separated by |; a merged cell is read once."""
    out: list[str] = []
    for x in el:
        if x.tag == f"{_W}p":
            out.append(_run_text(x))
        elif x.tag == f"{_W}tbl":
            for row in x.iter(f"{_W}tr"):
                if next(row.iterancestors(f"{_W}tbl")) is x:       # rows of a table inside a cell come with the cell
                    cells = [re.sub(r"\s+", " ", " ".join(_word_lines(c))).strip() for c in row.iter(f"{_W}tc")
                             if next(c.iterancestors(f"{_W}tr")) is row]
                    out.append(" | ".join(cells))
        elif x.tag in (f"{_W}sdt", f"{_W}sdtContent", f"{_W}ins", f"{_W}smartTag", f"{_W}customXml"):
            out += _word_lines(x)
    return out


def _xlsx(data: bytes) -> Text:
    import openpyxl  # noqa: PLC0415

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(f"Sheet: {ws.title}")
        for n, row in enumerate(ws.iter_rows(values_only=True)):
            if n >= MAX_ROWS:
                parts.append(f"(more rows not read; first {MAX_ROWS} kept)")
                break
            cells = ["" if v is None else str(v) for v in row]
            if any(cells):
                parts.append(" | ".join(cells).rstrip(" |"))
    wb.close()
    body = clean("\n".join(parts))
    return Text(body, "ok" if body else "no_text")


def _csv(data: bytes) -> Text:
    rows = list(csv.reader(io.StringIO(_decode(data))))[:MAX_ROWS]
    body = clean("\n".join(" | ".join(r) for r in rows))
    return Text(body, "ok" if body else "no_text")


def _plain(data: bytes) -> Text:
    body = clean(_decode(data))
    return Text(body, "ok" if body else "no_text")


READERS = {".pdf": _pdf, ".csv": _csv, ".txt": _plain, ".md": _plain} | dict.fromkeys(WORD, _docx) \
    | dict.fromkeys(EXCEL, _xlsx)


def text_of(name: str, data: bytes) -> Text:
    """The text of one file, by its extension. Never raises: a broken file is ``error`` with a note."""
    ext = suffix(name)
    if ext in OLD:
        return Text("", "no_text", say("old {ext} format: save it as {ext}x to get its text", ext=ext))
    reader = READERS.get(ext) or (_image if ext in IMAGES else None)
    if reader is None:
        return Text("", "no_text", say("format not read"))
    try:
        return reader(data)
    except Exception as exc:  # a damaged or unusual file must not stop the import
        return Text("", "error", say("could not read the file: {error}", error=type(exc).__name__))
