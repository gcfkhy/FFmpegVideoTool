# -*- coding: utf-8 -*-
"""PPT 转 PDF：输出路径、不改原文件、批量与界面接线。不启动真实 PowerPoint。"""
import os
import sys
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pytest
from PySide6.QtWidgets import QApplication, QLabel

_APP = QApplication.instance() or QApplication([])

from pdf_tools import (  # noqa: E402
    PPT_EXTS, OperationCancelled, collect_files, ppt_to_pdf,
)


class _Pres:
    def __init__(self, app, path, export_error=None, save_error=None):
        self.app = app
        self.path = path
        self.export_error = export_error
        self.save_error = save_error
        self.closed = False

    def ExportAsFixedFormat(self, out, fmt):
        self.app.exports.append((self.path, out, fmt))
        if self.export_error:
            raise self.export_error
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(b"%PDF-1.4 fake")

    def SaveAs(self, out, fmt):
        self.app.saves.append((self.path, out, fmt))
        if self.save_error:
            raise self.save_error
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(b"%PDF-1.4 saveas")

    def Close(self):
        self.closed = True
        self.app.closed.append(self.path)


class _Presentations:
    def __init__(self, app):
        self.app = app

    def Open(self, path, read_only, untitled, with_window):
        self.app.opens.append((path, read_only, untitled, with_window))
        name = os.path.basename(path).lower()
        if name.startswith("open-fail"):
            raise RuntimeError("打不开")
        export_error = None
        save_error = None
        if "save-fail" in name:
            export_error = RuntimeError("导出失败")
            save_error = RuntimeError("另存失败")
        elif "export-fail" in name:
            export_error = RuntimeError("导出失败")
        pres = _Pres(self.app, path, export_error, save_error)
        self.app.presentations.append(pres)
        return pres


class _App:
    def __init__(self):
        self.Presentations = _Presentations(self)
        self.DisplayAlerts = None
        self.opens = []
        self.exports = []
        self.saves = []
        self.closed = []
        self.presentations = []
        self.quit = False

    def Quit(self):
        self.quit = True


class _Com:
    def __init__(self, fail=False):
        self.fail = fail
        self.apps = []
        self.inited = 0
        self.uninited = 0

    def DispatchEx(self, progid):
        assert progid == "PowerPoint.Application"
        if self.fail:
            raise OSError("未注册")
        app = _App()
        self.apps.append(app)
        return app

    def CoInitialize(self):
        self.inited += 1

    def CoUninitialize(self):
        self.uninited += 1


def _install_com(monkeypatch, com):
    try:
        import win32com.client as client
        import pythoncom
    except ImportError:
        client = types.ModuleType("win32com.client")
        win32 = types.ModuleType("win32com")
        pythoncom = types.ModuleType("pythoncom")
        win32.client = client
        monkeypatch.setitem(sys.modules, "win32com", win32)
        monkeypatch.setitem(sys.modules, "win32com.client", client)
        monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    monkeypatch.setattr(client, "DispatchEx", com.DispatchEx, raising=False)
    monkeypatch.setattr(pythoncom, "CoInitialize", com.CoInitialize, raising=False)
    monkeypatch.setattr(pythoncom, "CoUninitialize", com.CoUninitialize, raising=False)


def _touch(path, data=b"ppt-bytes"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def test_collect_ppt_recursive(tmp_path):
    nested = tmp_path / "decks" / "sub"
    nested.mkdir(parents=True)
    keep = [
        _touch(str(nested / "a.pptx")),
        _touch(str(tmp_path / "decks" / "b.ppt")),
        _touch(str(tmp_path / "decks" / "c.pptm")),
    ]
    _touch(str(tmp_path / "decks" / "note.pdf"), b"%PDF")
    _touch(str(tmp_path / "decks" / "d.docx"), b"doc")
    found = collect_files([str(tmp_path / "decks")], PPT_EXTS)
    assert {os.path.normcase(os.path.abspath(p)) for p in found} == {
        os.path.normcase(os.path.abspath(p)) for p in keep
    }
    # 同一目录内按文件名排序
    in_root = [os.path.basename(p) for p in found if os.path.dirname(p) == str(tmp_path / "decks")]
    assert in_root == ["b.ppt", "c.pptm"]


def test_batch_writes_sibling_pdf_and_leaves_source(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    src_dir = tmp_path / "slides"
    src_dir.mkdir()
    a = _touch(str(src_dir / "季度.pptx"), b"original-a")
    b = _touch(str(src_dir / "sub" / "备份.ppt"), b"original-b")
    _touch(str(src_dir / "~$季度.pptx"), b"lock")
    logs = []
    ok = ppt_to_pdf([a, b, str(src_dir / "~$季度.pptx")], log=logs.append)
    assert ok == 2
    assert (src_dir / "季度.pptx").read_bytes() == b"original-a"
    assert (src_dir / "sub" / "备份.ppt").read_bytes() == b"original-b"
    assert (src_dir.parent / "slides_PDF" / "季度.pdf").read_bytes().startswith(b"%PDF")
    assert (src_dir / "sub_PDF" / "备份.pdf").read_bytes().startswith(b"%PDF")
    assert not list((src_dir.parent / "slides_PDF").glob("~$*"))
    app = com.apps[0]
    assert app.quit
    assert len(app.opens) == 2
    assert all(item[1:] == (-1, 0, 0) for item in app.opens)
    assert [fmt for _, _, fmt in app.exports] == [2, 2]
    assert app.closed == [item[0] for item in app.opens]
    assert com.inited == 1 and com.uninited == 1
    assert any(line.startswith("✓") for line in logs)


def test_explicit_output_dir(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    src = _touch(str(tmp_path / "in" / "a.pptx"))
    out = tmp_path / "out"
    ok = ppt_to_pdf([src], str(out))
    assert ok == 1
    assert (out / "a.pdf").is_file()
    assert not (tmp_path / "in_PDF").exists()


def test_empty_and_lock_files_do_not_start_powerpoint(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    lock = _touch(str(tmp_path / "~$a.pptx"))
    assert ppt_to_pdf([]) == 0
    assert ppt_to_pdf([lock]) == 0
    assert com.apps == []
    assert com.inited == 0


def test_missing_powerpoint_raises(monkeypatch):
    _install_com(monkeypatch, _Com(fail=True))
    with pytest.raises(RuntimeError, match="PowerPoint"):
        ppt_to_pdf([r"C:\missing.pptx"])


def test_one_failure_does_not_stop_the_batch(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    bad = _touch(str(tmp_path / "open-fail.pptx"), b"bad")
    good = _touch(str(tmp_path / "ok.pptx"), b"good")
    logs = []
    ok = ppt_to_pdf([bad, good], log=logs.append)
    assert ok == 1
    assert (tmp_path / "ok.pptx").read_bytes() == b"good"
    assert (tmp_path / "open-fail.pptx").read_bytes() == b"bad"
    assert any("转换失败" in line for line in logs)
    assert com.apps[0].quit
    assert com.apps[0].closed == [os.path.abspath(good)]


def test_export_falls_back_to_save_as(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    src = _touch(str(tmp_path / "export-fail.pptx"), b"src")
    ok = ppt_to_pdf([src])
    assert ok == 1
    app = com.apps[0]
    assert len(app.exports) == 1
    assert app.saves[0][2] == 32
    assert (tmp_path.parent / (tmp_path.name + "_PDF") / "export-fail.pdf").read_bytes().startswith(b"%PDF")
    assert (tmp_path / "export-fail.pptx").read_bytes() == b"src"


def test_both_export_methods_fail(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    src = _touch(str(tmp_path / "save-fail.pptx"))
    logs = []
    assert ppt_to_pdf([src], log=logs.append) == 0
    assert "导出失败" in logs[0]
    assert com.apps[0].quit
    assert com.apps[0].closed


def test_cancel_closes_powerpoint(tmp_path, monkeypatch):
    com = _Com()
    _install_com(monkeypatch, com)
    first = _touch(str(tmp_path / "a.pptx"))
    second = _touch(str(tmp_path / "b.pptx"))
    state = {"n": 0}

    def should_cancel():
        state["n"] += 1
        return state["n"] > 1

    with pytest.raises(OperationCancelled):
        ppt_to_pdf([first, second], should_cancel=should_cancel)
    assert com.apps[0].quit
    assert len(com.apps[0].opens) == 1
    assert com.apps[0].closed == [os.path.abspath(first)]


def test_pdf_tab_ppt_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from config import Config
    from ui.tabs.pdf_tab import PdfTab
    import ui.tabs.pdf_tab as pdf_tab

    tab = PdfTab(Config(), None)
    tab.show()
    assert [b.text() for b in tab.mode_btns] == [
        "Word 转 PDF", "PPT 转 PDF", "PDF 权限限制",
        "PDF 文字水印", "PDF 转图片并加水印",
    ]
    tab.mode_btns[tab.MODE_PPT].setChecked(True)
    tab._on_mode_changed(tab.MODE_PPT)
    assert tab.stack.currentIndex() == tab.MODE_PPT
    assert "*_PDF" in tab.lbl_out_hint.text()
    hint = tab.stack.widget(tab.MODE_PPT).findChild(QLabel).text()
    assert "PowerPoint" in hint
    assert "不会被修改" in hint
    assert "批量" in hint

    captured = {}

    def fake_collect(paths, exts):
        captured["paths"] = paths
        captured["exts"] = exts
        return []

    monkeypatch.setattr(pdf_tab, "collect_files", fake_collect)
    monkeypatch.setattr(pdf_tab, "msg_warn", lambda *a, **k: captured.setdefault("warn", a))
    tab.txt_input.setText(str(tmp_path))
    tab._start()
    assert captured["exts"] == PPT_EXTS
    assert captured["warn"][1] == "提示"

    src = _touch(str(tmp_path / "deck.pptx"))
    monkeypatch.setattr(pdf_tab, "collect_files", lambda paths, exts: [src])
    monkeypatch.setattr(pdf_tab.PdfWorker, "start", lambda self: captured.setdefault("started", self))
    tab.txt_output.setText(str(tmp_path / "pdfs"))
    tab._start()
    worker = captured["started"]
    assert worker.label == "PPT 转 PDF"
    assert worker.task.func is ppt_to_pdf
    assert worker.task.args[0] == [src]
    assert worker.task.args[1] == str(tmp_path / "pdfs")
    assert not tab.btn_start.isEnabled()
    assert tab.log.toPlainText().startswith("PPT 转 PDF，共 1 个文件")
