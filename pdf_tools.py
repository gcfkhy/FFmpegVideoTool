# -*- coding: utf-8 -*-
"""PDF/Word/PPT 批量处理核心逻辑。

移植自 D:\\word转pdf 旧脚本（保持原功能不变），并做以下优化：
- 面向 GUI：进度回调、取消支持、日志回调
- Word 转 PDF 不再修改/保存用户的 Word 原文件（旧脚本会 Save 覆盖原文件），
  修订/批注仅在内存中处理后直接导出 PDF；同一 Word 实例复用，速度更快
- PDF 文字水印画布改用页面实际尺寸（旧脚本固定 letter 尺寸，非 Letter 页面会错位）
- 合并旧"PDF转图片+水印"两个重复实现为一个，全部在内存中处理，不再写临时图片文件
- 移除 eval()、python-docx、docx2pdf、pikepdf 等依赖
"""
import os
import io
import sys

from PySide6.QtCore import QThread, Signal

from app_log import logger
from paths import staged_output

try:  # 新版 PyMuPDF
    import pymupdf as fitz
except ImportError:
    import fitz
from pypdf import PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from PIL import Image, ImageDraw, ImageFont

DOC_EXTS = (".docx", ".doc")
PPT_EXTS = (".pptx", ".ppt", ".pptm")
PDF_EXTS = (".pdf",)


class OperationCancelled(Exception):
    """用户取消操作"""


def app_dir():
    """exe 所在目录；开发模式下为源码目录"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def font_path():
    """内置的 msyh.ttc 字体绝对路径（随包分发）"""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or app_dir()
    else:
        base = app_dir()
    bundled = os.path.join(base, "msyh.ttc")
    if os.path.isfile(bundled):
        return bundled
    return os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "msyh.ttc")


def _ensure_pywin32():
    """开发模式下补齐 pywin32 的 --target 安装布局，打包后无需处理"""
    if getattr(sys, "frozen", False):
        return
    root = app_dir()
    for sub, add_to_path in (
        (os.path.join(root, "pip_tmp", "pywin32_system32"), True),
        (os.path.join(root, "pip_tmp", "win32"), False),
        (os.path.join(root, "pip_tmp", "win32", "lib"), False),
    ):
        if not os.path.isdir(sub):
            continue
        if add_to_path:
            os.environ["PATH"] = sub + os.pathsep + os.environ.get("PATH", "")
            try:
                os.add_dll_directory(sub)
            except Exception:
                logger.debug("添加 pywin32 DLL 目录失败", exc_info=True)
        if sub not in sys.path:
            sys.path.insert(0, sub)


def collect_files(paths, exts):
    """收集文件：paths 中的目录会递归扫描，文件直接保留"""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                for name in sorted(names):
                    if name.lower().endswith(exts):
                        files.append(os.path.join(root, name))
        elif os.path.isfile(p) and p.lower().endswith(exts):
            files.append(p)
    # 去重并保持顺序
    seen = set()
    unique = []
    for f in files:
        key = os.path.normcase(os.path.abspath(f))
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def compute_output(file, base_dir, out_dir, dir_suffix="", ext=None, in_place=True):
    """计算输出路径。

    - 指定 out_dir 时：保持相对 base_dir 的目录结构（无 base_dir 则直接放 out_dir 下）
    - 未指定 out_dir 时：dir_suffix 非空则输出到 源目录+dir_suffix，
      否则按 in_place 覆盖原文件
    """
    stem = os.path.splitext(os.path.basename(file))[0]
    ext = ext or os.path.splitext(file)[1]
    if out_dir:
        if base_dir:
            rel_dir = os.path.relpath(os.path.dirname(file), base_dir)
            target_dir = os.path.join(out_dir, rel_dir)
        else:
            target_dir = out_dir
        return os.path.join(target_dir, stem + ext)
    if dir_suffix:
        return os.path.join(os.path.dirname(file) + dir_suffix, stem + ext)
    if in_place:
        return file
    return os.path.join(os.path.dirname(file), stem + ext)


def _batch_outputs(files, out_dir, office=False):
    """批量输入来自多个子目录时，提前发现同名目标，防止相互覆盖。"""
    outputs = []
    seen = set()
    for src in files:
        out = compute_output(src, None, out_dir, dir_suffix="_PDF" if office else "",
                             ext=".pdf" if office else None)
        key = os.path.normcase(os.path.realpath(out))
        if key in seen:
            raise ValueError(f"多个文件将写入同一位置，请分开处理或更改文件名。\n{out}")
        seen.add(key)
        outputs.append(out)
    return outputs


def _write_pdf(writer, out, should_cancel):
    with staged_output(out) as temp:
        with open(temp, "wb") as handle:
            writer.write(handle)
        if should_cancel and should_cancel():
            raise OperationCancelled()


# ==================== Word 转 PDF ====================
def word_to_pdf(files, out_dir="", report=None, should_cancel=None, log=None):
    """将 Word 文档批量导出为 PDF（接受修订、删除批注，但不修改原文件）。

    需要本机安装 Microsoft Word。out_dir 为空时输出到 源目录+"_PDF"。
    返回成功数量。
    """
    _ensure_pywin32()
    try:
        import pythoncom  # noqa: F401
        import win32com.client
    except ImportError as e:
        raise RuntimeError(f"pywin32 组件加载失败: {e}")

    files = [f for f in files if not _is_office_lock(f)]
    total = len(files)
    if total == 0:
        return 0

    outputs = _batch_outputs(files, out_dir, office=True)
    pythoncom.CoInitialize()
    word = None
    try:
        try:
            word = win32com.client.DispatchEx("Word.Application")
        except Exception as e:
            raise RuntimeError(
                f"无法启动 Microsoft Word（{e}）。请确认本机已安装 Word。"
            )
        word.Visible = False
        word.DisplayAlerts = 0

        ok = 0
        for idx, src in enumerate(files):
            if should_cancel and should_cancel():
                raise OperationCancelled()
            if report:
                report(idx / total, f"({idx + 1}/{total}) {os.path.basename(src)}")

            out = outputs[idx]
            try:
                doc = word.Documents.Open(
                    os.path.abspath(src),
                    ConfirmConversions=False,
                    ReadOnly=False,
                    AddToRecentFiles=False,
                    Visible=False,
                )
                try:
                    # 接受修订、删除批注（仅内存中处理，不保存回原文件）
                    try:
                        doc.AcceptAllRevisions()
                    except Exception:
                        logger.debug("接受 Word 修订失败", exc_info=True)
                    for i in range(doc.Comments.Count, 0, -1):
                        doc.Comments(i).Delete()
                    with staged_output(out) as temp:
                        doc.ExportAsFixedFormat(
                            OutputFileName=os.path.abspath(temp),
                            ExportFormat=17,  # wdExportFormatPDF
                            OpenAfterExport=False,
                            OptimizeFor=0,
                            Range=0,
                            Item=0,  # 仅文档内容，不带修订标记
                            CreateBookmarks=0,
                        )
                finally:
                    doc.Close(SaveChanges=False)
                ok += 1
                if log:
                    log(f"✓ {src} → {out}")
            except OperationCancelled:
                raise
            except Exception as e:
                if log:
                    log(f"✗ 转换失败 {os.path.basename(src)}: {e}")
        return ok
    finally:
        if word is not None:
            try:
                word.Quit()
            except Exception:
                logger.debug("退出 Word 失败", exc_info=True)
        pythoncom.CoUninitialize()


def _is_office_lock(path):
    """Office 打开文件时产生的 ~$ 锁文件，不能拿去转换。"""
    return os.path.basename(path).startswith("~$")


# ==================== PPT 转 PDF ====================
def ppt_to_pdf(files, out_dir="", report=None, should_cancel=None, log=None):
    """将 PowerPoint 演示文稿批量导出为 PDF，不修改原文件。

    需要本机安装 Microsoft PowerPoint。files 可以是单个文件，也可以是
    文件夹递归收集后的列表。out_dir 为空时输出到 源目录+"_PDF"。
    返回成功数量。
    """
    _ensure_pywin32()
    try:
        import pythoncom
        import win32com.client
    except ImportError as e:
        raise RuntimeError(f"pywin32 组件加载失败: {e}")

    files = [f for f in files if not _is_office_lock(f)]
    total = len(files)
    if total == 0:
        return 0

    outputs = _batch_outputs(files, out_dir, office=True)
    # 后台线程调用 COM 需要先进入 STA
    pythoncom.CoInitialize()
    app = None
    try:
        try:
            app = win32com.client.DispatchEx("PowerPoint.Application")
        except Exception as e:
            raise RuntimeError(
                f"无法启动 Microsoft PowerPoint（{e}）。请确认本机已安装 PowerPoint。"
            )
        # 未打开文稿时不能把窗口设为不可见；用 Open 的 WithWindow=False
        try:
            app.DisplayAlerts = 1  # ppAlertsNone
        except Exception:
            logger.debug("设置 PowerPoint 提示级别失败", exc_info=True)

        ok = 0
        for idx, src in enumerate(files):
            if should_cancel and should_cancel():
                raise OperationCancelled()
            if report:
                report(idx / total, f"({idx + 1}/{total}) {os.path.basename(src)}")

            out = outputs[idx]
            pres = None
            try:
                # msoTrue=-1, msoFalse=0：只读、不新建副本、不显示窗口
                pres = app.Presentations.Open(
                    os.path.abspath(src), -1, 0, 0)
                with staged_output(out) as temp:
                    _export_ppt_pdf(pres, temp)
                ok += 1
                if log:
                    log(f"✓ {src} → {out}")
            except OperationCancelled:
                raise
            except Exception as e:
                if log:
                    log(f"✗ 转换失败 {os.path.basename(src)}: {e}")
            finally:
                if pres is not None:
                    try:
                        pres.Close()
                    except Exception:
                        logger.debug("关闭演示文稿失败", exc_info=True)
        return ok
    finally:
        if app is not None:
            try:
                app.Quit()
            except Exception:
                logger.debug("退出 PowerPoint 失败", exc_info=True)
            app = None
        try:
            pythoncom.CoUninitialize()
        except Exception:
            logger.debug("释放 COM 失败", exc_info=True)


def _export_ppt_pdf(pres, out_path):
    """导出为 PDF。导出失败时改用另存为 PDF，两种方式都不写回原文件。"""
    try:
        pres.ExportAsFixedFormat(out_path, 2)  # ppFixedFormatTypePDF
        return
    except Exception as export_err:
        logger.debug("ExportAsFixedFormat 失败，改用 SaveAs PDF", exc_info=True)
        try:
            pres.SaveAs(out_path, 32)  # ppSaveAsPDF
        except Exception:
            raise export_err


# ==================== PDF 权限限制 ====================
def set_pdf_permissions(files, out_dir="", password="", allow_print=False,
                        allow_copy=False, allow_modify=False,
                        allow_annotate=False, report=None,
                        should_cancel=None, log=None):
    """为 PDF 设置权限限制，打开始终无需密码。

    未勾选（False）的操作将被禁止：
    - allow_print: 打印（含高质量打印）
    - allow_copy: 复制文字/图片
    - allow_modify: 修改文档（含页面重组）
    - allow_annotate: 批注与填写表单
    无障碍读屏（辅助提取）始终保持可用。
    """
    if not password.strip():
        raise ValueError("请设置 PDF 权限密码")
    flag = int(UserAccessPermissions.EXTRACT_TEXT_AND_GRAPHICS)
    if allow_print:
        flag |= int(UserAccessPermissions.PRINT
                    | UserAccessPermissions.PRINT_TO_REPRESENTATION)
    if allow_copy:
        flag |= int(UserAccessPermissions.EXTRACT)
    if allow_modify:
        flag |= int(UserAccessPermissions.MODIFY
                    | UserAccessPermissions.ASSEMBLE_DOC)
    if allow_annotate:
        flag |= int(UserAccessPermissions.ADD_OR_MODIFY
                    | UserAccessPermissions.FILL_FORM_FIELDS)

    outputs = _batch_outputs(files, out_dir)
    total = len(files)
    ok = 0
    for idx, src in enumerate(files):
        if should_cancel and should_cancel():
            raise OperationCancelled()
        if report:
            report(idx / total, f"({idx + 1}/{total}) {os.path.basename(src)}")
        out = outputs[idx]
        try:
            reader = PdfReader(src)
            if reader.is_encrypted:
                if log:
                    log(f"✗ 已加密，跳过: {os.path.basename(src)}")
                continue
            writer = PdfWriter()
            # 某些 PDF 的 /ID 会被解析成文本，直接克隆会使加密哈希失败。
            # 保留目录、页面和元数据，由 encrypt 为新文件生成二进制 ID。
            writer.clone_reader_document_root(reader)
            if reader.metadata:
                writer.add_metadata(reader.metadata)
            writer.encrypt(
                user_password="",
                owner_password=password,
                permissions_flag=flag,
            )
            _write_pdf(writer, out, should_cancel)
            ok += 1
            if log:
                log(f"✓ {src} → {out}")
        except OperationCancelled:
            raise
        except Exception as e:
            if log:
                log(f"✗ 处理失败 {os.path.basename(src)}: {e}")
    return ok


# ==================== PDF 文字水印（矢量平铺） ====================
def _draw_watermark_pdf(text, font, page_w, page_h, rows, cols, font_size,
                        opacity, angle):
    """生成单页水印 PDF（内存中），画布使用页面实际尺寸"""
    packet = io.BytesIO()
    can = canvas.Canvas(packet, pagesize=(page_w, page_h))
    pdfmetrics.registerFont(TTFont("MSYH", font, subfontIndex=0))
    can.setFont("MSYH", font_size)
    can.setFillColorRGB(0, 0, 0)
    can.setFillAlpha(opacity)
    for row in range(rows):
        for col in range(cols):
            x = col * (page_w / cols) + (page_w / cols) / 2
            y = row * (page_h / rows) + (page_h / rows) / 2
            can.saveState()
            can.translate(x, y)
            can.rotate(angle)
            can.drawString(-can.stringWidth(text) / 2, 0, text)
            can.restoreState()
    can.save()
    packet.seek(0)
    return PdfReader(packet)


def add_text_watermark(files, out_dir="", text="示例水印文字", font=None,
                       rows=5, cols=3, font_size=18, opacity=0.2, angle=35,
                       report=None, should_cancel=None, log=None):
    """为 PDF 添加平铺文字水印（保留文字可选中等特性）"""
    font = font or font_path()
    outputs = _batch_outputs(files, out_dir)
    total = len(files)
    ok = 0
    for idx, src in enumerate(files):
        if should_cancel and should_cancel():
            raise OperationCancelled()
        if report:
            report(idx / total, f"({idx + 1}/{total}) {os.path.basename(src)}")
        out = outputs[idx]
        try:
            reader = PdfReader(src)
            writer = PdfWriter()
            writer.clone_document_from_reader(reader)
            for page in writer.pages:
                if should_cancel and should_cancel():
                    raise OperationCancelled()
                box = page.mediabox
                wm = _draw_watermark_pdf(text, font, float(box.width),
                                         float(box.height), rows, cols,
                                         font_size, opacity, angle)
                page.merge_page(wm.pages[0])
            _write_pdf(writer, out, should_cancel)
            ok += 1
            if log:
                log(f"✓ {src} → {out}")
        except OperationCancelled:
            raise
        except Exception as e:
            if log:
                log(f"✗ 处理失败 {os.path.basename(src)}: {e}")
    return ok


# ==================== PDF 转图片 + 水印（防提取编辑） ====================
def _tile_watermark_on_image(img, text, font, rows, cols, font_size,
                             opacity, angle):
    """在图片上平铺旋转文字水印（内存中完成）"""
    watermark = Image.new("RGBA", img.size, (0, 0, 0, 0))
    padding = 4
    text_img = Image.new("RGBA", (font_size * len(text) + padding * 2,
                                  font_size + padding * 2), (0, 0, 0, 0))
    ImageDraw.Draw(text_img).text((padding, padding), text, font=font,
                                  fill=(0, 0, 0, int(255 * opacity)))
    rotated = text_img.rotate(angle, expand=True)
    w, h = img.size
    for i in range(rows):
        for j in range(cols):
            x = int((j + 0.5) * w / cols - rotated.width / 2)
            y = int((i + 0.5) * h / rows - rotated.height / 2)
            watermark.alpha_composite(rotated, dest=(x, y))
    return Image.alpha_composite(img.convert("RGBA"), watermark).convert("RGB")


def convert_to_image_pdf(files, out_dir="", text="示例水印文字", font=None,
                         rows=5, cols=2, font_size=36, opacity=0.3, angle=35,
                         zoom=1.5, quality=85,
                         report=None, should_cancel=None, log=None):
    """将 PDF 每页渲染为图片并平铺文字水印后重组（文字不可选中提取）"""
    font = font or font_path()
    truetype = ImageFont.truetype(font, font_size)
    outputs = _batch_outputs(files, out_dir)
    total = len(files)
    ok = 0
    for idx, src in enumerate(files):
        if should_cancel and should_cancel():
            raise OperationCancelled()
        if report:
            report(idx / total, f"({idx + 1}/{total}) {os.path.basename(src)}")
        out = outputs[idx]
        try:
            with staged_output(out) as temp, fitz.open(src) as doc, fitz.open() as output:
                page_total = doc.page_count
                for page_num in range(page_total):
                    if should_cancel and should_cancel():
                        raise OperationCancelled()
                    if report:
                        # 文件级进度 + 页级细分
                        report(
                            (idx + page_num / max(page_total, 1)) / total,
                            f"({idx + 1}/{total}) {os.path.basename(src)} "
                            f"第{page_num + 1}/{page_total}页",
                        )
                    page = doc[page_num]
                    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    img = _tile_watermark_on_image(
                        img, text, truetype, rows, cols, font_size, opacity, angle
                    )
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=min(quality, 100),
                             optimize=True)
                    buf.seek(0)
                    # 缩放只影响栅格精度，PDF 的物理页面尺寸保持原样。
                    rect = page.rect
                    new_page = output.new_page(width=rect.width, height=rect.height)
                    new_page.insert_image(rect, stream=buf.getvalue())
                output.save(temp, deflate=True, garbage=3)
                if should_cancel and should_cancel():
                    raise OperationCancelled()
            ok += 1
            if log:
                log(f"✓ {src} → {out}")
        except OperationCancelled:
            raise
        except Exception as e:
            if log:
                log(f"✗ 处理失败 {os.path.basename(src)}: {e}")
    return ok


# ==================== 通用 GUI 工作线程 ====================
class PdfWorker(QThread):
    """在后台线程执行 pdf_tools 的批处理任务"""

    progress = Signal(int)
    log = Signal(str)
    finished_signal = Signal(bool, str)

    def __init__(self, task, label, parent=None, total=None):
        super().__init__(parent)
        self.total = total
        self.task = task          # 无参可调用（已用 lambda/functools.partial 绑定参数）
        self.label = label        # 任务名，用于完成提示
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        def report(frac, msg):
            self.progress.emit(min(int(frac * 100), 99))
            if msg:
                self.log.emit(msg)

        def should_cancel():
            return self._cancelled

        try:
            result = self.task(report=report, should_cancel=should_cancel,
                               log=self.log.emit)
            if self._cancelled:
                raise OperationCancelled()
            if not result or (self.total is not None and result < self.total):
                count = f"{result}/{self.total}" if self.total is not None else str(result)
                self.finished_signal.emit(False, f"{self.label}成功处理 {count} 个文件，请查看日志")
                return
            self.progress.emit(100)
            self.finished_signal.emit(True, f"{self.label}完成，共处理 {result} 个文件")
        except OperationCancelled:
            self.finished_signal.emit(False, "已取消")
        except Exception as e:
            self.finished_signal.emit(False, str(e))
