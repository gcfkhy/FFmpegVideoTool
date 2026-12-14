"""实际 PDF 读写、故障保护和后台 Office 调用。"""
import os
import sys
from types import ModuleType, SimpleNamespace

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

import pdf_tools as pdf


def make_pdf(file):
    doc = canvas.Canvas(str(file), pagesize=(360, 480))
    doc.setTitle("source")
    for i in range(2):
        doc.drawString(60, 100, f"Hello {i}")
        doc.showPage()
    doc.save()
    return str(file)


@pytest.fixture
def font():
    for path in (pdf.font_path(), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.isfile(path):
            return path
    pytest.skip("缺少测试字体")


def test_image_pdf_matches_original_page_sizes_in_place(tmp_path, font):
    path = make_pdf(tmp_path / "image.pdf")
    assert pdf.convert_to_image_pdf([path], text="test", font=font, zoom=1.5) == 1
    with pdf.fitz.open(path) as doc:
        assert doc.page_count == 2
        for page in doc:
            assert (page.rect.width, page.rect.height) == (360, 480)
            assert page.get_images() and not page.get_text()
    assert not list(tmp_path.glob(".mediakit_*"))


def test_vector_pdf_and_permissions(tmp_path, font):
    path = make_pdf(tmp_path / "words.pdf")
    assert pdf.add_text_watermark([path], font=font, text="test") == 1
    reader = PdfReader(path)
    assert reader.metadata.title == "source" and len(reader.pages) == 2
    text = reader.pages[0].extract_text()
    assert "test" in text and "Hello 0" in text
    assert pdf.set_pdf_permissions([path], password="test-owner") == 1
    reader = PdfReader(path)
    assert reader.is_encrypted and reader.decrypt("") and len(reader.pages) == 2
    assert reader.metadata.title == "source"


def test_pdf_write_failure_keeps_original(tmp_path, monkeypatch):
    original = tmp_path / "safe.pdf"
    path = make_pdf(original)
    data = original.read_bytes()

    def fail(self, handle):
        handle.write(b"partial")
        raise OSError("full")

    monkeypatch.setattr(pdf.PdfWriter, "write", fail)
    assert pdf.set_pdf_permissions([path], password="test-owner") == 0
    assert original.read_bytes() == data and not list(tmp_path.glob(".mediakit_*"))


def test_colliding_pdf_outputs_blocked_before_writing(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    sources = [make_pdf(folder / "same.pdf") for folder in (tmp_path, other)]
    with pytest.raises(ValueError, match="同一位置"):
        pdf.set_pdf_permissions(sources, out_dir=str(tmp_path / "out"), password="test-owner")
    assert not (tmp_path / "out" / "same.pdf").exists()


def test_empty_owner_password_is_rejected(tmp_path):
    path = make_pdf(tmp_path / "a.pdf")
    with pytest.raises(ValueError, match="权限密码"):
        pdf.set_pdf_permissions([path])
    assert not PdfReader(path).is_encrypted


def test_cancelling_rasterization_closes_files(tmp_path, font):
    file = tmp_path / "input.pdf"
    src = make_pdf(file)
    data = file.read_bytes()
    events = iter([False, False, True])
    with pytest.raises(pdf.OperationCancelled):
        pdf.convert_to_image_pdf([src], font=font, should_cancel=lambda: next(events))
    assert file.read_bytes() == data
    file.rename(tmp_path / "moved.pdf")
    assert not list(tmp_path.glob(".mediakit_*"))


def test_word_com_lifetime_and_lock_file(tmp_path, monkeypatch):
    events = []
    pythoncom = ModuleType("pythoncom")
    pythoncom.CoInitialize = lambda: events.append("init")
    pythoncom.CoUninitialize = lambda: events.append("release")
    monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    client = ModuleType("win32com.client")
    word = SimpleNamespace(Quit=lambda: events.append("quit"))
    doc = SimpleNamespace(Comments=SimpleNamespace(Count=0),
                          Close=lambda SaveChanges: events.append(("close", SaveChanges)),
                          AcceptAllRevisions=lambda: None,
                          ExportAsFixedFormat=lambda **kw: make_pdf(kw["OutputFileName"]))
    word.Documents = SimpleNamespace(Open=lambda *a, **kw: doc)
    client.DispatchEx = lambda _: word
    package = ModuleType("win32com")
    package.client = client
    monkeypatch.setitem(sys.modules, "win32com", package)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    src = tmp_path / "doc.docx"
    src.write_bytes(b"original")
    assert pdf.word_to_pdf([str(src), "~$skip.docx"], str(tmp_path)) == 1
    assert events == ["init", ("close", False), "quit", "release"]
    assert src.read_bytes() == b"original" and (tmp_path / "doc.pdf").is_file()


@pytest.mark.parametrize("processed", [0, 1])
def test_partial_batch_is_not_success(processed):
    worker = pdf.PdfWorker(lambda **_: processed, "PDF", total=2)
    results = []
    worker.finished_signal.connect(lambda ok, msg: results.append(ok))
    worker.run()
    assert results == [False]
