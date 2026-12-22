"""A company's own document numbers (ADR-0045): formats, the three places a number stands, what the readers now read.
Every file is generated here; nothing is real."""

import io
import zipfile

import pytest

from tests.test_documents import AS_OF, DANA, JORDAN, OCR, files_dir, world  # noqa: F401 - fixtures
from wqops.hub.docs import ai_classify as AIC
from wqops.hub.docs import checks as CK
from wqops.hub.docs import classify as K
from wqops.hub.docs import extract as X
from wqops.hub.docs import formats as NF
from wqops.hub.docs import library as LIB

FM = [{"shape": "####", "version": ".##", "doc_type": "procedure"},
      {"shape": "####-F##", "version": ".##", "doc_type": "form"},
      {"shape": "####-F-@@", "version": "-V##", "doc_type": "form"},
      {"shape": "RS-*", "version": ".##", "doc_type": "spec"}]


@pytest.mark.parametrize(("name", "number", "rev", "kind"), [
    ("0100.08 Document Control.pdf", "0100", "08", "procedure"),
    ("0100-F02.03 Periodic Review Log (TEMPLATE).xltx", "0100-F02", "03", "form"),
    ("1300-F-AB-V12.xltx", "1300-F-AB", "12", "form"),
    ("RS-TU-AC-C04.02 Specification for tubes_Ch 4_Packaging.pdf", "RS-TU-AC-C04", "02", "spec"),
    ("RS_0007.01 Labels.pdf", "RS-0007", "01", "spec"),
    ("0100 Document Control.docx", "0100", None, "procedure"),
])
def test_a_file_name_is_read_by_the_formats(name, number, rev, kind):
    got = NF.read(name, FM)
    assert (got["number"], got["revision"], got["doc_type"]) == (number, rev, kind)


def test_other_names_are_left_alone():
    assert NF.read("Minutes 2026-04-01.docx", FM) is None
    assert NF.read("20260401 scan.pdf", FM) is None
    assert NF.read("QP-05 Receiving.docx", FM) is None


def test_a_format_must_say_something():
    assert NF.problem("####-F##", ".##") is None and NF.problem("RS-*", "") is None
    for shape, version in (("", ""), ("*", ""), ("QP-05", ""), ("####", "rev"), ("####", "a b")):
        assert NF.problem(shape, version), (shape, version)


def test_the_number_is_compared_in_three_places():
    body = ("Title: Tubes\nDocument Number: | RS-TU-AC-C01 | Version Number: | 01\n\n"
            "Page 1 of 2 RS-XX-AC-C04\n\nPage 2 of 2 RS-XX-AC-C04")
    seen = NF.marks("RS-TU-AC-C04.01 Packaging.pdf", body, FM)
    assert seen == {"file": "RS-TU-AC-C04", "cover": "RS-TU-AC-C01", "footer": {"RS-XX-AC-C04": 2}}
    wrong = NF.clashes("RS-TU-AC-C04", seen)
    assert len(wrong) == 2 and "RS-TU-AC-C01" in wrong[0] and "2 pages" in wrong[1]


def test_forms_behind_their_procedure_and_scan_errors_are_no_clash():
    seen = NF.marks("0100.08 Document Control.pdf",
                    "Document Number: 0100\nPage 1 of 17 0100\nPage 1 of 3 0100-F01", FM)
    assert NF.clashes("0100", seen) == []
    for read in ("RS-TU-AC-C0L", "RS-TU-AC-CO1", "RS-TU-A"):           # C01 misread, or cut short
        assert NF.clashes("RS-TU-AC-C01", {"footer": {read: 1}}) == [], read
    assert NF.clashes("RS-TU-AC-C01", {"footer": {"RS-TU-AC-C02": 1}})


def test_rules_use_the_formats_and_every_quote_holds():
    name = "0100-F02.03 Periodic Review Log (TEMPLATE).dotx"
    text = ("Title: | Periodic Review\nLog\nDocument Number: | 0100-F02 | Version Number: | 03\n"
            "Effective Date: | Aug 4, 2026")
    folder = "0100 Document Control"
    p = K.verify(K.rules(name, folder, text, None, FM), name, folder, text)
    assert (p["number"], p["revision"], p["doc_type"], p["effective_date"]) == ("0100-F02", "03", "form", "2026-08-04")
    assert p["title"] == "Periodic Review Log (TEMPLATE)"
    assert all(e["verified"] for e in p["evidence"].values())
    q = K.rules("0100.08 Control.pdf", "", "Records: 0100-F02 and 0200-F01, since 2024-05-01", None, FM)
    assert q["refs"] == ["0100-F02", "0200-F01"]


def test_version_labels_without_formats():
    p = K.rules("control.pdf", "", "Title: Control of\nrecords\nDocument Number: QP-12\nVersion Number: 06\n"
                                   "E\u01afective Date: Apr 3, 2026")
    assert (p["number"], p["revision"]) == ("QP-12", "06")
    assert (p["effective_date"], p["title"]) == ("2026-04-03", "Control of records")


def test_a_wrong_number_is_a_problem_until_corrected():
    d = {"id": 1, "sha256": "a", "status": "draft", "doc_type": "spec", "process": "other", "number": "RS-TU-C04",
         "title": "Tubes", "revision": "01", "effective_date": None, "refs": [], "original_name": "x.pdf", "path": "",
         "supersedes": None, "number_marks": {"cover": "RS-TU-C01"}}
    kinds = [i["kind"] for i in CK.issues([d], {}, CK.conventions([d], {}), {}, FM)]
    assert "number_marks" in kinds and "odd_number" not in kinds
    fixed = d | {"number_marks": {"cover": "RS-TU-C04"}}
    kinds = [i["kind"] for i in CK.issues([fixed], {}, {"spec": {"source": "default"}}, {}, FM)]
    assert "number_marks" not in kinds


# ---------------------------------------------------------------- readers

def _template() -> bytes:
    import docx

    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Document Number:", "0100-F02"
    d.add_paragraph("Instructions come after the title block")
    b = io.BytesIO()
    d.save(b)
    out = io.BytesIO()
    with zipfile.ZipFile(b) as src, zipfile.ZipFile(out, "w") as z:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "[Content_Types].xml":
                data = data.replace(b"wordprocessingml.document.main+xml", b"wordprocessingml.template.main+xml")
            z.writestr(i, data)
    return out.getvalue()


def test_a_word_template_is_read_in_reading_order():
    t = X.text_of("0100-F02.03 Log.dotx", _template())
    assert t.status == "ok"
    assert t.body.index("0100-F02") < t.body.index("Instructions")
    assert X.accepted("a.xltx") and X.accepted("b.dotm")


def _pdf(boxes: bool, outlines: bool = False) -> bytes:
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    if boxes:                                            # a signing tool draws the date over the finished page
        c.beginForm("Fill1", 0, 0, 120, 14)
        c.drawString(2, 3, "Apr 3, 2026")
        c.endForm()
    c.drawString(60, 700, "Effective Date:")
    c.drawString(300, 700, "Annual Review Date:")
    c.drawString(60, 670, "The purpose of this procedure is to say how things are done here.")
    if boxes:
        c.translate(160, 697)
        c.doForm("Fill1")
    c.showPage()
    c.save()
    return b.getvalue()


def test_a_filled_in_box_goes_back_to_its_line():
    body = X.text_of("x.pdf", _pdf(True)).body
    assert "Effective Date: Apr 3, 2026" in body.replace("\n", " ")
    assert "Annual Review Date: Apr" not in body


@pytest.mark.skipif(not OCR, reason="needs Tesseract")
def test_a_page_without_letters_is_read_as_a_picture():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("L", (1200, 500), 255)
    ImageDraw.Draw(img).text((60, 180), "FACILITY LICENSING", fill=0, font=ImageFont.load_default(90))
    b = io.BytesIO()
    img.save(b, "PDF")
    t = X.text_of("scan.pdf", b.getvalue())
    assert t.status == "ocr" and "LICENSING" in t.body.upper()


# ---------------------------------------------------------------- in the library

def test_the_library_keeps_the_formats_and_stops_a_wrong_number(world):  # noqa: F811
    with pytest.raises(LIB.DocError, match="a digit"):
        LIB.set_number_formats(world, JORDAN, [{"shape": "QP-05", "version": "", "doc_type": "procedure"}])
    LIB.set_number_formats(world, JORDAN, FM)
    imp = LIB.new_import(world, DANA, "folder")
    good = LIB.add_file(world, imp["id"], "0100.08 Document Control.txt",
                        b"Title: Document control\nDocument Number: 0100\nPage 1 of 1 0100")
    bad = LIB.add_file(world, imp["id"], "0150.02 Good Records.txt",
                       b"Title: Good records\nDocument Number: 0100\nPage 1 of 1 0100")
    LIB.extract_import(world, imp["id"])
    AIC.run(world, {"email": DANA, "roles": ["owner"]}, imp["id"], None, today=AS_OF)
    assert [LIB.get(world, d["id"])["number"] for d in (good, bad)] == ["0100", "0150"]
    found = [i for i in LIB.check(world)["issues"] if i["kind"] == "number_marks"]
    assert [i["docs"] for i in found] == [[bad["id"]]] and found[0]["severity"] == "high"
    for d in (good, bad):
        LIB.confirm(world, JORDAN, d["id"])
    assert LIB.submit(world, JORDAN, good["id"])["status"] == "in_review"
    with pytest.raises(LIB.DocError, match="title block says 0100"):
        LIB.submit(world, JORDAN, bad["id"])
    LIB.set_number_formats(world, JORDAN, [])                    # without formats nothing is compared
    assert LIB.get(world, bad["id"])["number_marks"] == {}


def test_spaces_around_dashes_and_cut_or_misread_numbers():
    """What a rehearsal with a real library showed (12-22): none of these is another number."""
    f = [{"shape": "SP-*", "version": ".##", "doc_type": "spec"}]
    cover = "Page 1 of 9 {n}\nTitle: Clamps\nDocument Number: {c}\nVersion Number: 02\nEffective Date: Jan 12, 2026\n"
    name = "SP-CL-HT-C01.02 PRS for Dog Clamps - Large (Harbor)_Ch 1.pdf"
    assert NF.read(name, f)["rest"] == "PRS for Dog Clamps - Large (Harbor)_Ch 1"
    assert NF.read("SP_0004.01 Labels.pdf", f)["rest"] == "Labels"
    for number, on_cover in (("SP-CL-HT-C01", "SP-CL- HT -C01"), ("SP-CL-HT-C01", "SP-CL-HT-CO1"),
                             ("SP-CL-HT-C01", "SP-CL-HT \n-C01")):
        m = NF.marks(name, cover.format(n=number, c=on_cover), f)
        assert NF.agrees(number, m) and NF.clashes(number, m, "02") == [], on_cover
    m = NF.marks(name, cover.format(n="SP-CL-HT-C02", c="SP-CL-HT-C02"), f)
    assert not NF.agrees("SP-CL-HT-C01", m) and len(NF.clashes("SP-CL-HT-C01", m, "02")) == 2
    for x in (name, "SP_0004.01 Labels for small clamps.pdf"):
        n = NF.read(x, f)["number"]
        p = K.rules(x, "", cover.format(n=n, c=n) + "Purpose: receiving inspection of clamps\n", None, f)
        v = K.verify(p, x, "", cover.format(n=n, c=n) + "Purpose: receiving inspection of clamps\n")
        assert v["evidence"]["title"]["verified"] and v["evidence"]["number"]["verified"], x
