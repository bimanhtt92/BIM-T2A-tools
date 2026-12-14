# -*- coding: utf-8 -*-
"""Shopdrawing Checker: dùng AI so sánh sheet Revit với PDF hoặc sheet mẫu,
liệt kê điểm Thiếu / Thừa / Sai và đánh dấu vị trí trên ảnh sheet."""
__title__ = "Shop\nChecker"
__author__ = "T2A"

import os
import sys
import json
import time
import datetime
import tempfile
import shutil
import traceback

sys.path.append(os.path.dirname(__file__))

import clr
def _addref(*names):
    """Nạp assembly .NET, bỏ qua nếu không có (Revit 2023-2024 dùng .NET Framework, 2025+ dùng .NET 8)."""
    for n in names:
        try:
            clr.AddReference(n)
        except Exception:
            pass

_addref("PresentationCore", "PresentationFramework", "WindowsBase", "System.Threading.Thread")
from System import Action, TimeSpan
from System.IO import File, MemoryStream
from System.Text import UTF8Encoding
from System.Threading import Thread, ThreadStart
from System.Windows import Visibility, Thickness, RoutedEventHandler, FontWeights, Clipboard
from System.Windows.Controls import Canvas, TextBlock
from System.Windows.Controls.Primitives import ButtonBase
from System.Windows.Shapes import Rectangle
from System.Windows.Media import SolidColorBrush, Color, Brushes
from System.Windows.Media.Imaging import BitmapImage, BitmapCacheOption
from System.Windows.Threading import DispatcherPriority, DispatcherTimer

from pyrevit import forms, revit
from Autodesk.Revit.DB import FilteredElementCollector, ViewSheet

import sdc_extract as ex
import sdc_ai as ai

doc = revit.doc
uidoc = revit.uidoc

# ------------------------------------------------------------------ config
CFG_DIR = os.path.join(os.environ.get("APPDATA", tempfile.gettempdir()),
                       "pyRevit", "ShopDrawingChecker")
CFG_PATH = os.path.join(CFG_DIR, "config.json")
PIXELS = [3000, 4000, 6000]


def load_cfg():
    cfg = {"provider": 0, "models": dict(ai.DEFAULT_MODELS), "keys": {},
           "base_url": "https://api.openai.com/v1", "pixel": 4000,
           "tiles": True, "send_data": True, "save_keys": True, "mode": 0,
           "desktop_dir": os.path.join(os.path.expanduser("~"), "Documents", "T2A_ShopCheck")}
    try:
        if os.path.exists(CFG_PATH):
            saved = json.loads(File.ReadAllText(CFG_PATH, UTF8Encoding(False)))
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        if not os.path.isdir(CFG_DIR):
            os.makedirs(CFG_DIR)
        data = dict(cfg)
        if not cfg.get("save_keys"):
            data["keys"] = {}
        File.WriteAllText(CFG_PATH, json.dumps(data, ensure_ascii=False, indent=2),
                          UTF8Encoding(False))
    except Exception:
        pass


def write_text(path, text, bom=False):
    File.WriteAllText(path, text, UTF8Encoding(bom))


# ------------------------------------------------------------------ prompts
SYSTEM_PROMPT = u"""Bạn là kỹ sư QA/QC hồ sơ bản vẽ shopdrawing kiến trúc, đọc bản vẽ rất kỹ.
Nhiệm vụ: so sánh BẢN VẼ KIỂM TRA (xuất từ Revit) với THAM CHIẾU và liệt kê các điểm THIẾU, THỪA hoặc SAI.

Định nghĩa:
- THIEU: thông tin có trong tham chiếu (hoặc bắt buộc theo yêu cầu) nhưng không có trên bản vẽ kiểm tra.
- THUA: thông tin có trên bản vẽ kiểm tra nhưng không có trong tham chiếu hoặc không nên có (trùng lặp, sót từ bản cũ, ghi chú nháp...).
- SAI: có ở cả hai nhưng khác nhau: kích thước, cao độ, trục, số hiệu, tên phòng, vật liệu, ghi chú, tỉ lệ, tên view, khung tên, revision, chính tả...

Quy tắc:
1. Chỉ báo điểm có căn cứ nhìn thấy được trong ảnh/PDF hoặc trong dữ liệu Revit. Không suy đoán. Không chắc thì confidence < 0.5.
2. Dữ liệu Revit (JSON) là chữ/số chính xác của bản vẽ kiểm tra: dùng nó để đọc giá trị, dùng ảnh để định vị.
3. Mỗi điểm một mục, cụ thể, ghi rõ vị trí (view, trục, phòng, ô khung tên...) trong "item".
4. "bbox" là vị trí trên ẢNH TOÀN SHEET của bản vẽ kiểm tra: [x, y, w, h] chuẩn hoá 0..1, gốc ở góc trên trái. Dùng toạ độ vùng của các ảnh chi tiết và "approx_bbox_on_sheet" của viewport để tính. Không xác định được thì null. Với điểm THIEU, bbox là chỗ lẽ ra phải có.
5. Viết tiếng Việt, ngắn gọn. Tối đa 60 điểm, ưu tiên điểm nghiêm trọng.
6. Chỉ trả về MỘT object JSON hợp lệ, không thêm chữ nào khác:
{"summary": "nhận xét chung 1-3 câu",
 "matched_reference": "trang/tên tham chiếu đã dùng để so",
 "issues": [{"type": "THIEU|THUA|SAI",
             "category": "Khung tên|Ghi chú|Kích thước|Cao độ|Trục|Tag/Ký hiệu|Tên phòng|Vật liệu|View/Tỉ lệ|Bảng thống kê|Revision|Trình bày|Khác",
             "item": "mô tả và vị trí",
             "expected": "giá trị theo tham chiếu",
             "actual": "giá trị trên bản vẽ kiểm tra",
             "severity": "Cao|Trung bình|Thấp",
             "confidence": 0.0,
             "bbox": [0.0, 0.0, 0.0, 0.0]}]}"""

MODE_TEXT = [
    u"KIỂU SO SÁNH: CÙNG BẢN VẼ. Tham chiếu là cùng một bản vẽ (bản đã duyệt, bản thiết kế "
    u"hoặc revision trước). So chi tiết nội dung: kích thước, cao độ, ghi chú, tag, tên phòng, "
    u"ký hiệu, trục, vật liệu, khung tên và revision phải khớp.",
    u"KIỂU SO SÁNH: SHEET MẪU CHUẨN. Tham chiếu là một sheet KHÁC đã làm đúng quy cách. KHÔNG so "
    u"nội dung hình vẽ (khác nhau là bình thường). Chỉ so quy cách: các ô khung tên điền đủ, đúng "
    u"định dạng (ngày, người vẽ/kiểm/duyệt, số hiệu, tên dự án); ghi chú chung bắt buộc; chú thích "
    u"ký hiệu; cách đặt tên, đánh số và ghi tỉ lệ ở view title; bảng revision; hướng bắc; kiểu "
    u"chữ, cỡ chữ, kiểu tag và kiểu kích thước nhất quán với mẫu.",
]


# ------------------------------------------------------------------ models
class SheetItem(forms.Reactive):
    def __init__(self, sheet):
        self.sheet_id = sheet.Id
        self.number = sheet.SheetNumber
        self.name = sheet.Name
        self.label = u"%s  -  %s" % (self.number, self.name)
        self._checked = False

    @forms.reactive
    def checked(self):
        return self._checked

    @checked.setter
    def checked(self, value):
        self._checked = bool(value)


class IssueRow(object):
    def __init__(self, idx, d):
        self.idx = idx
        t = (d.get("type") or u"").strip().upper()
        if t.startswith(u"SAI"):
            self.kind = u"Sai"
        elif t.startswith(u"THI"):
            self.kind = u"Thiếu"
        elif t.startswith(u"TH"):
            self.kind = u"Thừa"
        else:
            self.kind = d.get("type") or u"?"
        self.category = d.get("category") or u""
        self.item = d.get("item") or u""
        self.expected = d.get("expected") or u""
        self.actual = d.get("actual") or u""
        self.severity = d.get("severity") or u""
        try:
            c = float(d.get("confidence"))
            self.conf_val = c
            self.conf = u"%d%%" % int(round(c * 100))
        except Exception:
            self.conf_val = None
            self.conf = u""
        self.bbox = None
        b = d.get("bbox")
        try:
            if b and len(b) == 4:
                b = [max(0.0, min(1.0, float(v))) for v in b]
                if b[2] > 0 or b[3] > 0:
                    self.bbox = b
        except Exception:
            pass


class ResultItem(object):
    def __init__(self, res):
        self.res = res
        if res.get("error"):
            self.label = u"⚠  %s  (lỗi)" % res["label"]
        elif res.get("pending"):
            self.label = u"…  %s  (chờ Claude Desktop)" % res["label"]
        elif res.get("skipped"):
            self.label = u"–  %s  (bỏ qua)" % res["label"]
        else:
            self.label = u"%s   [%d]" % (res["label"], len(res.get("issues", [])))


KIND_COLORS = {u"Thiếu": (0xE6, 0x7E, 0x22), u"Thừa": (0x8E, 0x44, 0xAD),
               u"Sai": (0xE0, 0x31, 0x31)}


def brush(rgb, alpha=255):
    return SolidColorBrush(Color.FromArgb(alpha, rgb[0], rgb[1], rgb[2]))


def _norm(s):
    return u"".join(ch for ch in (s or u"").lower() if ch.isalnum())


# ------------------------------------------------------------------ window
class CheckerWindow(forms.WPFWindow):
    def __init__(self):
        self._ready = False
        forms.WPFWindow.__init__(self, os.path.join(os.path.dirname(__file__), "ui.xaml"))
        self.cfg = load_cfg()
        self.pdf_paths = []
        self._pdf_disp = []
        self.results = []
        self.work_dir = None
        self.open_sheet_id = None
        self._cancel = False
        self._running = False
        self._cur_res = None
        self._rows = []
        self._preview_path = None
        self._job_prompt = None
        self._timer = DispatcherTimer()
        self._timer.Interval = TimeSpan.FromSeconds(3)
        self._timer.Tick += self._on_tick

        sheets = [s for s in FilteredElementCollector(doc).OfClass(ViewSheet)
                  if not s.IsPlaceholder]
        sheets.sort(key=lambda s: s.SheetNumber)
        self.all_items = [SheetItem(s) for s in sheets]
        self.sheets_lb.ItemsSource = self.all_items
        self.ref_sheet_cb.ItemsSource = [SheetItem(s) for s in sheets]
        self.sheets_lb.AddHandler(ButtonBase.ClickEvent, RoutedEventHandler(self._on_item_click))
        self.preview_border.MouseLeftButtonDown += self._preview_dblclick
        self.Closing += self._on_closing

        self.provider_cb.ItemsSource = ai.PROVIDER_LABELS
        self._apply_cfg()
        self._ready = True
        self._check_sel(silent=True)
        self._update_count()

    # ---------------------------------------------------------- cfg <-> UI
    def _apply_cfg(self):
        c = self.cfg
        self.provider_cb.SelectedIndex = int(c.get("provider", 0))
        self._cur_provider = self.provider_cb.SelectedIndex
        self._load_provider_fields()
        px = int(c.get("pixel", 4000))
        self.res_cb.SelectedIndex = PIXELS.index(px) if px in PIXELS else 1
        self.tiles_cb.IsChecked = bool(c.get("tiles", True))
        self.data_cb.IsChecked = bool(c.get("send_data", True))
        self.savekey_cb.IsChecked = bool(c.get("save_keys", True))
        self.mode_cb.SelectedIndex = int(c.get("mode", 0))

    def _load_provider_fields(self):
        p = ai.PROVIDERS[self._cur_provider]
        desk = (p == "desktop")
        self.model_tb.Text = self.cfg["models"].get(p) or ai.DEFAULT_MODELS[p]
        self.key_pb.Password = self.cfg["keys"].get(p, "")
        self.model_tb.IsEnabled = not desk
        self.key_pb.IsEnabled = not desk
        if desk:
            self.baseurl_lbl.Text = u"Thư mục job"
            self.baseurl_tb.Text = self.cfg.get("desktop_dir", "")
            self.baseurl_tb.ToolTip = (u"Thư mục trao đổi với Claude Desktop. Cấp quyền thư mục này cho "
                                       u"extension Filesystem trong Claude Desktop để Claude đọc ảnh và ghi kết quả.")
        else:
            self.baseurl_lbl.Text = u"Base URL"
            self.baseurl_tb.Text = self.cfg.get("base_url", "")
            self.baseurl_tb.ToolTip = u"Chỉ dùng cho OpenAI hoặc server tương thích OpenAI"
        self.baseurl_tb.IsEnabled = p in ("openai", "desktop")

    def _stash_provider_fields(self):
        p = ai.PROVIDERS[self._cur_provider]
        if p == "desktop":
            self.cfg["desktop_dir"] = self.baseurl_tb.Text.strip()
            return
        self.cfg["models"][p] = self.model_tb.Text.strip()
        self.cfg["keys"][p] = self.key_pb.Password.strip()
        if p == "openai":
            self.cfg["base_url"] = self.baseurl_tb.Text.strip()

    def _collect_cfg(self):
        self._stash_provider_fields()
        self.cfg["provider"] = self._cur_provider
        self.cfg["pixel"] = PIXELS[max(0, self.res_cb.SelectedIndex)]
        self.cfg["tiles"] = bool(self.tiles_cb.IsChecked)
        self.cfg["send_data"] = bool(self.data_cb.IsChecked)
        self.cfg["save_keys"] = bool(self.savekey_cb.IsChecked)
        self.cfg["mode"] = self.mode_cb.SelectedIndex

    def provider_changed(self, sender, args):
        if not self._ready:
            return
        self._stash_provider_fields()
        self._cur_provider = self.provider_cb.SelectedIndex
        self._load_provider_fields()

    def save_settings(self, sender, args):
        self._collect_cfg()
        save_cfg(self.cfg)
        self._status(u"Đã lưu cấu hình vào %s" % CFG_PATH)

    # ---------------------------------------------------------- sheet list
    def _on_item_click(self, sender, args):
        self._update_count()

    def _update_count(self):
        n = len([i for i in self.all_items if i.checked])
        self.count_tb.Text = u"Đã chọn %d / %d sheet" % (n, len(self.all_items))

    def search_changed(self, sender, args):
        q = self.search_tb.Text.strip().lower()
        self.sheets_lb.ItemsSource = ([i for i in self.all_items if q in i.label.lower()]
                                      if q else self.all_items)

    def _visible_items(self):
        return list(self.sheets_lb.ItemsSource or [])

    def check_all(self, sender, args):
        for i in self._visible_items():
            i.checked = True
        self._update_count()

    def check_none(self, sender, args):
        for i in self._visible_items():
            i.checked = False
        self._update_count()

    def _check_sel(self, silent=False):
        ids = set(ex.eid_int(e) for e in uidoc.Selection.GetElementIds())
        n = 0
        for i in self.all_items:
            if ex.eid_int(i.sheet_id) in ids:
                i.checked = True
                n += 1
        if not n and not silent:
            forms.alert(u"Chưa có sheet nào được chọn trong Project Browser.")
        self._update_count()

    def check_from_selection(self, sender, args):
        self._check_sel()

    # ---------------------------------------------------------- reference
    def ref_mode_changed(self, sender, args):
        if not self._ready:
            return
        is_pdf = bool(self.rb_pdf.IsChecked)
        self.pdf_panel.Visibility = Visibility.Visible if is_pdf else Visibility.Collapsed
        self.sheet_panel.Visibility = Visibility.Collapsed if is_pdf else Visibility.Visible

    def _refresh_pdf(self):
        self._pdf_disp = [u"%s    (%.1f MB)" % (os.path.basename(p), os.path.getsize(p) / 1048576.0)
                          for p in self.pdf_paths]
        self.pdf_lb.ItemsSource = None
        self.pdf_lb.ItemsSource = self._pdf_disp

    def add_pdf(self, sender, args):
        files = forms.pick_file(file_ext="pdf", multi_file=True)
        if not files:
            return
        if not isinstance(files, (list, tuple)):
            files = [files]
        for f in files:
            if f not in self.pdf_paths:
                self.pdf_paths.append(f)
        self._refresh_pdf()

    def remove_pdf(self, sender, args):
        sel = set(list(self.pdf_lb.SelectedItems))
        self.pdf_paths = [p for p, d in zip(self.pdf_paths, self._pdf_disp) if d not in sel]
        self._refresh_pdf()

    def _match_pdf(self, item):
        key = _norm(item.number)
        hits = [p for p in self.pdf_paths if key and key in _norm(os.path.basename(p))]
        if hits:
            hits.sort(key=lambda p: len(os.path.basename(p)))
            return hits[0], False
        if len(self.pdf_paths) == 1:
            return self.pdf_paths[0], True
        return None, False

    # ---------------------------------------------------------- status/bg
    def _pump(self):
        self.Dispatcher.Invoke(Action(lambda: None), DispatcherPriority.Background)

    def _status(self, msg, pct=None):
        self.status_tb.Text = msg
        if pct is not None:
            self.progress.Value = pct
        self._pump()

    def _run_bg(self, fn, msg):
        """Gọi AI ở luồng nền để cửa sổ không bị treo."""
        box = {}

        def work():
            try:
                box["r"] = fn()
            except Exception as e:
                box["e"] = e

        th = Thread(ThreadStart(work))
        th.IsBackground = True
        th.Start()
        t0 = time.time()
        while th.IsAlive:
            self.status_tb.Text = u"%s  (%ds)" % (msg, int(time.time() - t0))
            self._pump()
            th.Join(150)
        if "e" in box:
            raise box["e"]
        return box.get("r")

    def _on_closing(self, sender, args):
        if not self._running:
            self._timer.Stop()
        if self._running:
            args.Cancel = True
            self._cancel = True
            self._status(u"Đang chạy: bấm Dừng và chờ sheet hiện tại xong rồi mới đóng.")

    def stop_check(self, sender, args):
        self._cancel = True
        self._status(u"Sẽ dừng sau sheet đang chạy...")

    # ---------------------------------------------------------- run
    def run_check(self, sender, args):
        targets = [i for i in self.all_items if i.checked]
        if not targets:
            forms.alert(u"Hãy tick chọn ít nhất 1 sheet cần kiểm tra.")
            return
        use_pdf = bool(self.rb_pdf.IsChecked)
        ref_item = self.ref_sheet_cb.SelectedItem
        if use_pdf and not self.pdf_paths:
            forms.alert(u"Hãy thêm file PDF tham chiếu.")
            return
        if not use_pdf and ref_item is None:
            forms.alert(u"Hãy chọn sheet mẫu.")
            return

        self._collect_cfg()
        save_cfg(self.cfg)
        prov = ai.PROVIDERS[self._cur_provider]
        key = self.cfg["keys"].get(prov) or os.environ.get(ai.ENV_KEYS[prov], "")
        desktop = (prov == "desktop")
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        if desktop:
            client = None
            root = self.cfg.get("desktop_dir") or ""
            try:
                if not os.path.isdir(root):
                    os.makedirs(root)
            except Exception:
                forms.alert(u"Không tạo được thư mục job: %s" % root)
                return
            self.work_dir = os.path.join(root, "ShopCheck_" + stamp)
        else:
            if not key and not (prov == "openai" and "api.openai.com" not in self.cfg["base_url"]):
                forms.alert(u"Chưa có API key cho %s." % ai.PROVIDER_LABELS[self._cur_provider])
                return
            client = ai.AIClient(prov, key, self.cfg["models"][prov], self.cfg.get("base_url"))
            self.work_dir = os.path.join(tempfile.gettempdir(), "ShopDrawingChecker", stamp)
        os.makedirs(self.work_dir)
        self._timer.Stop()
        job_sections = []
        pixel = self.cfg["pixel"]
        mode = self.cfg["mode"]
        extra = self.extra_tb.Text.strip()
        tiles_on = self.cfg["tiles"]
        send_data = self.cfg["send_data"]

        self.results = []
        self._cancel = False
        self._running = True
        self.run_btn.IsEnabled = False
        self.stop_btn.IsEnabled = True
        try:
            ref_ctx = None
            if not use_pdf:
                self._status(u"Đang xuất sheet mẫu %s..." % ref_item.label, 2)
                rs = doc.GetElement(ref_item.sheet_id)
                rpng = ex.export_sheet_image(doc, rs, self.work_dir, pixel, "ref")
                ref_ctx = {"label": ref_item.label, "png": rpng,
                           "overview": ex.make_overview(rpng),
                           "data": ex.extract_sheet_data(doc, rs, model_counts=(mode == 0))}

            n = len(targets)
            for k, item in enumerate(targets):
                if self._cancel:
                    break
                pct = 5 + 90.0 * k / n
                res = {"label": item.label, "number": item.number, "name": item.name,
                       "sheet_id": ex.eid_int(item.sheet_id), "_eid": item.sheet_id,
                       "issues": [], "summary": u"", "image": None,
                       "ref_image": ref_ctx["png"] if ref_ctx else None,
                       "reference": ref_ctx["label"] if ref_ctx else None}
                try:
                    if ref_ctx and item.sheet_id == ref_item.sheet_id:
                        res["skipped"] = True
                        res["summary"] = u"Đây là sheet mẫu, bỏ qua."
                        self.results.append(res)
                        continue
                    pdf, multi = (None, False)
                    if use_pdf:
                        pdf, multi = self._match_pdf(item)
                        if not pdf:
                            res["skipped"] = True
                            res["summary"] = u"Không tìm thấy file PDF có số hiệu %s trong tên." % item.number
                            self.results.append(res)
                            continue
                        if os.path.getsize(pdf) > 30 * 1048576:
                            raise Exception(u"File PDF %s lớn hơn 30 MB, hãy tách nhỏ." % os.path.basename(pdf))
                        res["reference"] = os.path.basename(pdf)

                    sheet = doc.GetElement(item.sheet_id)
                    self._status(u"[%d/%d] Xuất ảnh %s..." % (k + 1, n, item.label), pct)
                    png = ex.export_sheet_image(doc, sheet, self.work_dir, pixel, "chk")
                    res["image"] = png
                    data = None
                    if send_data:
                        self._status(u"[%d/%d] Đọc dữ liệu %s..." % (k + 1, n, item.label), pct)
                        data = ex.extract_sheet_data(doc, sheet, model_counts=(mode == 0))
                    parts = self._build_parts(item, png, data, pdf, multi, ref_ctx,
                                              mode, extra, tiles_on, pixel)
                    if desktop:
                        res["pending"] = True
                        res["result_file"] = os.path.join(
                            self.work_dir, "results", u"%s.json" % ex._safe_name(item.number))
                        job_sections.append(self._desktop_section(len(job_sections) + 1, item,
                                                                  parts, res["result_file"]))
                        self.results.append(res)
                        continue
                    raw = self._run_bg(lambda: client.ask(SYSTEM_PROMPT, parts),
                                       u"[%d/%d] AI đang kiểm tra %s" % (k + 1, n, item.label))
                    res["raw"] = raw
                    parsed = ai.parse_json(raw)
                    res["summary"] = parsed.get("summary", u"")
                    res["matched_reference"] = parsed.get("matched_reference", u"")
                    res["issues"] = parsed.get("issues", []) or []
                except Exception as e:
                    res["error"] = u"%s" % e
                    res["trace"] = traceback.format_exc()
                self.results.append(res)
        except Exception as e:
            forms.alert(u"Lỗi: %s" % e, expanded=traceback.format_exc())
        finally:
            self._running = False
            self.run_btn.IsEnabled = True
            self.stop_btn.IsEnabled = False

        if desktop:
            self._finish_desktop_job(job_sections)
            return
        self._save_report()
        total = sum(len(r.get("issues", [])) for r in self.results)
        errs = len([r for r in self.results if r.get("error")])
        self._status(u"Xong %d sheet: %d điểm cần xem, %d lỗi. Báo cáo: %s"
                     % (len(self.results), total, errs, self.work_dir), 100)
        self._show_results()

    def _build_parts(self, item, png, data, pdf, multi, ref_ctx, mode, extra, tiles_on, pixel):
        P = []
        # Tham chiếu đặt trước để dùng prompt cache khi kiểm tra nhiều sheet với cùng 1 PDF
        if pdf:
            P.append({"t": "text", "v": u"=== THAM CHIẾU: file PDF '%s' ===" % os.path.basename(pdf)})
            P.append({"t": "pdf", "v": pdf, "cache": True})
        else:
            P.append({"t": "text", "v": u"=== THAM CHIẾU: sheet mẫu %s (ảnh toàn sheet) ===" % ref_ctx["label"]})
            P.append({"t": "image", "v": ref_ctx["overview"]})
            P.append({"t": "text", "v": u"Dữ liệu Revit của sheet mẫu (JSON):\n" +
                      json.dumps(ref_ctx["data"], ensure_ascii=False), "cache": True})

        P.append({"t": "text", "v": u"=== BẢN VẼ KIỂM TRA: sheet %s ===\nẢnh toàn sheet:" % item.label})
        P.append({"t": "image", "v": ex.make_overview(png)})
        if tiles_on:
            for t in ex.make_tiles(png, pixel):
                P.append({"t": "text", "v": u"Ảnh chi tiết hàng %d cột %d: vùng x = %.2f..%.2f, y = %.2f..%.2f của ảnh toàn sheet."
                          % (t["row"], t["col"], t["x0"], t["x1"], t["y0"], t["y1"])})
                P.append({"t": "image", "v": t["path"]})
        if data:
            P.append({"t": "text", "v": u"Dữ liệu trích từ Revit của bản vẽ kiểm tra (JSON):\n" +
                      json.dumps(data, ensure_ascii=False)})

        task = [MODE_TEXT[mode]]
        if pdf and multi:
            task.append(u"File PDF có thể nhiều trang: hãy tìm trang có số hiệu bản vẽ '%s' (tên '%s') "
                        u"để so sánh. Nếu không có trang tương ứng, trả issues rỗng và nói rõ trong summary."
                        % (item.number, item.name))
        elif pdf:
            task.append(u"File PDF này tương ứng với sheet %s." % item.number)
        if extra:
            task.append(u"YÊU CẦU KIỂM TRA THÊM CỦA NGƯỜI DÙNG:\n" + extra)
        task.append(u"Hãy kiểm tra và trả về JSON đúng cấu trúc đã quy định.")
        P.append({"t": "text", "v": u"\n\n".join(task)})
        return P

    # ---------------------------------------------------------- Claude Desktop
    def _desktop_section(self, n, item, parts, result_file):
        """Đổi danh sách parts thành một mục trong JOB.md, trỏ tới file ảnh/dữ liệu."""
        lines = [u"## Sheet %d: %s" % (n, item.label), u""]
        for j, part in enumerate(parts):
            t, v = part["t"], part["v"]
            if t == "text":
                if len(v) > 2500:
                    if u"\n" in v:
                        head, body = v.split(u"\n", 1)
                    else:
                        head, body = u"Dữ liệu", v
                    fp = os.path.join(self.work_dir, u"data_%s_%d.json" % (ex._safe_name(item.number), j))
                    write_text(fp, body)
                    lines.append(u"%s Đọc file: `%s`" % (head.rstrip(u":"), fp))
                else:
                    lines.append(v)
            elif t == "image":
                lines.append(u"- Ảnh: `%s`" % v)
            else:
                dst = os.path.join(self.work_dir, os.path.basename(v))
                if not os.path.exists(dst):
                    shutil.copyfile(v, dst)
                v = dst
                lines.append(u"- File PDF tham chiếu: `%s` (nếu không đọc được, nhờ người dùng kéo file này vào khung chat)" % v)
            lines.append(u"")
        lines.append(u"**Ghi kết quả JSON vào:** `%s`" % result_file)
        return u"\n".join(lines)

    def _finish_desktop_job(self, sections):
        res_dir = os.path.join(self.work_dir, "results")
        if not os.path.isdir(res_dir):
            os.makedirs(res_dir)
        job_md = os.path.join(self.work_dir, "JOB.md")
        head = [u"# NHIỆM VỤ KIỂM TRA SHOPDRAWING (T2A Shop Checker)", u"",
                SYSTEM_PROMPT, u"",
                u"## Cách làm",
                u"- Dùng công cụ đọc file (Filesystem) để mở các ảnh và file dữ liệu theo đường dẫn ghi bên dưới.",
                u"- Làm lần lượt từng sheet. Xong mỗi sheet, ghi ngay JSON kết quả (đúng cấu trúc trên, thêm trường "
                u"\"sheet_number\") vào đúng đường dẫn \"Ghi kết quả JSON vào\", rồi mới sang sheet tiếp theo.",
                u"- Nếu không ghi được file, in JSON trong một khối ```json``` để người dùng copy.",
                u"- Cuối cùng báo ngắn gọn số điểm Thiếu/Thừa/Sai của từng sheet.", u""]
        write_text(job_md, u"\n".join(head + sections))
        self._job_prompt = (u"Hãy đọc và thực hiện nhiệm vụ kiểm tra bản vẽ trong file:\n%s\n"
                            u"Làm đúng hướng dẫn trong file và ghi kết quả JSON vào các đường dẫn đã ghi." % job_md)
        try:
            Clipboard.SetText(self._job_prompt)
        except Exception:
            pass
        self._save_report()
        self.desktop_panel.Visibility = Visibility.Visible
        self._status(u"Đã tạo job %d sheet cho Claude Desktop. Đang chờ kết quả..." % len(sections), 100)
        self._show_results()
        self._timer.Start()
        forms.alert(u"Đã tạo gói kiểm tra cho Claude Desktop và copy lời nhắn vào clipboard.\n\n"
                    u"1. Mở Claude Desktop, dán (Ctrl+V) vào khung chat rồi gửi.\n"
                    u"2. Claude đọc ảnh/dữ liệu trong thư mục job và ghi kết quả về.\n"
                    u"3. Tool tự nhận kết quả mỗi 3 giây (hoặc bấm 'Dán kết quả từ clipboard' "
                    u"nếu Claude chỉ in JSON ra khung chat).\n\n"
                    u"Lưu ý: Claude Desktop cần quyền đọc/ghi thư mục:\n%s" % self.cfg.get("desktop_dir"))

    def copy_prompt(self, sender, args):
        if self._job_prompt:
            Clipboard.SetText(self._job_prompt)
            self._status(u"Đã copy lời nhắn. Dán vào Claude Desktop.")

    def _apply_result(self, res, parsed):
        res["summary"] = parsed.get("summary", u"")
        res["matched_reference"] = parsed.get("matched_reference", u"")
        res["issues"] = parsed.get("issues", []) or []
        res["pending"] = False
        res.pop("error", None)

    def _refresh_result_list(self):
        idx = self.res_sheets_lb.SelectedIndex
        self.res_sheets_lb.ItemsSource = [ResultItem(r) for r in self.results]
        self.res_sheets_lb.SelectedIndex = idx if idx >= 0 else 0
        self._save_report()

    def _poll_results(self):
        changed = 0
        for r in self.results:
            fp = r.get("result_file")
            if not r.get("pending") or not fp or not os.path.exists(fp):
                continue
            try:
                self._apply_result(r, ai.parse_json(File.ReadAllText(fp, UTF8Encoding(False))))
                changed += 1
            except Exception as e:
                r["_bad"] = r.get("_bad", 0) + 1
                if r["_bad"] >= 3:
                    r["pending"] = False
                    r["error"] = u"File kết quả không đọc được: %s" % e
                    changed += 1
        if changed:
            self._refresh_result_list()
        left = len([r for r in self.results if r.get("pending")])
        if not left:
            self._timer.Stop()
        return changed, left

    def _on_tick(self, sender, args):
        changed, left = self._poll_results()
        if changed:
            self._status(u"Đã nhận thêm %d kết quả, còn chờ %d sheet." % (changed, left))

    def check_results(self, sender, args):
        changed, left = self._poll_results()
        self._status(u"Nhận %d kết quả mới, còn chờ %d sheet." % (changed, left))

    def paste_result(self, sender, args):
        try:
            parsed = ai.parse_json(Clipboard.GetText())
        except Exception as e:
            forms.alert(u"Clipboard không có JSON kết quả hợp lệ.\n%s" % e)
            return
        blocks = parsed.get("sheets") if isinstance(parsed.get("sheets"), list) else [parsed]
        cur = self.res_sheets_lb.SelectedItem
        n = 0
        for b in blocks:
            key = _norm(b.get("sheet_number") or u"")
            target = None
            if key:
                target = next((r for r in self.results if _norm(r["number"]) == key), None)
            if target is None and len(blocks) == 1 and cur is not None:
                target = cur.res
            if target is None:
                continue
            self._apply_result(target, b)
            if target.get("result_file"):
                try:
                    d = os.path.dirname(target["result_file"])
                    if not os.path.isdir(d):
                        os.makedirs(d)
                    write_text(target["result_file"], json.dumps(b, ensure_ascii=False, indent=2))
                except Exception:
                    pass
            n += 1
        self._refresh_result_list()
        self._status(u"Đã nhận %d kết quả từ clipboard." % n)

    def _save_report(self):
        try:
            out = []
            for r in self.results:
                d = dict((k, v) for k, v in r.items() if k != "_eid")
                out.append(d)
            write_text(os.path.join(self.work_dir, "report.json"),
                       json.dumps(out, ensure_ascii=False, indent=2))
        except Exception:
            pass

    # ---------------------------------------------------------- results UI
    def _show_results(self):
        items = [ResultItem(r) for r in self.results]
        self.res_sheets_lb.ItemsSource = items
        self.main_tabs.SelectedIndex = 1
        if items:
            self.res_sheets_lb.SelectedIndex = 0

    def result_sheet_changed(self, sender, args):
        it = self.res_sheets_lb.SelectedItem
        if it is None:
            return
        self._cur_res = it.res
        r = it.res
        self._rows = [IssueRow(i + 1, d) for i, d in enumerate(r.get("issues", []))]
        if r.get("error"):
            self.summary_tb.Text = u"Lỗi: " + r["error"]
        else:
            cnt = {}
            for row in self._rows:
                cnt[row.kind] = cnt.get(row.kind, 0) + 1
            head = u"Thiếu %d · Thừa %d · Sai %d" % (cnt.get(u"Thiếu", 0), cnt.get(u"Thừa", 0), cnt.get(u"Sai", 0))
            ref = r.get("matched_reference") or r.get("reference") or u""
            self.summary_tb.Text = u"%s   |   Tham chiếu: %s\n%s" % (head, ref, r.get("summary", u""))
        self._fill_rows()

    def _visible_rows(self):
        show = {u"Thiếu": self.f_thieu.IsChecked, u"Thừa": self.f_thua.IsChecked,
                u"Sai": self.f_sai.IsChecked}
        return [r for r in self._rows if show.get(r.kind, True)]

    def _fill_rows(self):
        self.issues_dg.ItemsSource = self._visible_rows()
        self._render_preview()

    def filter_issues(self, sender, args):
        self._fill_rows()

    def issue_selected(self, sender, args):
        self._render_preview()

    def preview_toggle(self, sender, args):
        self._render_preview()

    def _render_preview(self):
        r = self._cur_res
        canvas = self.preview_canvas
        canvas.Children.Clear()
        show_ref = bool(self.show_ref_cb.IsChecked)
        path = None
        if r:
            path = r.get("ref_image") if show_ref else r.get("image")
        if not path or not os.path.exists(path):
            self.preview_img.Source = None
            self._preview_path = None
            self.preview_msg.Visibility = Visibility.Visible
            self.preview_msg.Text = (u"Tham chiếu là PDF: mở file PDF để đối chiếu." if (r and show_ref)
                                     else u"Không có ảnh xem trước cho sheet này.")
            return
        self.preview_msg.Visibility = Visibility.Collapsed
        if path != self._preview_path:
            bmp = BitmapImage()
            bmp.BeginInit()
            bmp.CacheOption = BitmapCacheOption.OnLoad
            bmp.StreamSource = MemoryStream(File.ReadAllBytes(path))
            bmp.EndInit()
            self.preview_img.Source = bmp
            self._W, self._H = float(bmp.PixelWidth), float(bmp.PixelHeight)
            for el in (self.preview_grid, self.preview_img, canvas):
                el.Width, el.Height = self._W, self._H
            self._preview_path = path
        if show_ref:
            return

        W, H = self._W, self._H
        sel = self.issues_dg.SelectedItem
        th = max(2.0, W / 700.0)
        fs = max(14.0, W / 110.0)
        for row in self._visible_rows():
            if not row.bbox:
                continue
            x, y, w, h = row.bbox
            rgb = KIND_COLORS.get(row.kind, (0xE0, 0x31, 0x31))
            is_sel = (sel is row)
            rect = Rectangle()
            rect.Width = max(w * W, fs)
            rect.Height = max(h * H, fs)
            rect.Stroke = brush(rgb)
            rect.StrokeThickness = th * (2.5 if is_sel else 1.0)
            rect.Fill = brush(rgb, 70 if is_sel else 25)
            Canvas.SetLeft(rect, x * W)
            Canvas.SetTop(rect, y * H)
            canvas.Children.Add(rect)
            lb = TextBlock()
            lb.Text = str(row.idx)
            lb.FontSize = fs * (1.3 if is_sel else 1.0)
            lb.FontWeight = FontWeights.Bold
            lb.Foreground = Brushes.White
            lb.Background = brush(rgb)
            lb.Padding = Thickness(fs * 0.3, 0, fs * 0.3, 0)
            Canvas.SetLeft(lb, x * W)
            Canvas.SetTop(lb, max(0.0, y * H - lb.FontSize * 1.35))
            canvas.Children.Add(lb)

    def _preview_dblclick(self, sender, args):
        if args.ClickCount == 2 and self._preview_path and os.path.exists(self._preview_path):
            os.startfile(self._preview_path)

    # ---------------------------------------------------------- actions
    def open_sheet(self, sender, args):
        it = self.res_sheets_lb.SelectedItem
        if it is None:
            return
        self.open_sheet_id = it.res.get("_eid")
        self.Close()

    def open_folder(self, sender, args):
        if self.work_dir and os.path.isdir(self.work_dir):
            os.startfile(self.work_dir)

    def export_csv(self, sender, args):
        if not self.results:
            forms.alert(u"Chưa có kết quả.")
            return
        path = forms.save_file(file_ext="csv", default_name="ShopCheck_%s" %
                               datetime.datetime.now().strftime("%Y%m%d_%H%M"))
        if not path:
            return

        def esc(v):
            s = u"%s" % (v if v is not None else u"")
            return u'"%s"' % s.replace(u'"', u'""')

        lines = [u",".join(esc(h) for h in [u"Sheet", u"Tên sheet", u"#", u"Loại", u"Hạng mục",
                                             u"Nội dung / vị trí", u"Theo tham chiếu", u"Trên bản vẽ",
                                             u"Mức", u"Tin cậy", u"Tham chiếu", u"Ghi chú"])]
        for r in self.results:
            ref = r.get("matched_reference") or r.get("reference") or u""
            if r.get("error") or r.get("skipped") or not r.get("issues"):
                note = r.get("error") or r.get("summary") or u"Không phát hiện điểm nào"
                lines.append(u",".join(esc(v) for v in [r["number"], r["name"], u"", u"", u"", u"",
                                                        u"", u"", u"", u"", ref, note]))
                continue
            for i, d in enumerate(r["issues"]):
                row = IssueRow(i + 1, d)
                lines.append(u",".join(esc(v) for v in [r["number"], r["name"], row.idx, row.kind,
                                                        row.category, row.item, row.expected,
                                                        row.actual, row.severity, row.conf, ref, u""]))
        write_text(path, u"\r\n".join(lines), bom=True)
        self._status(u"Đã xuất %s" % path)


# ------------------------------------------------------------------ main
if doc is None:
    forms.alert(u"Hãy mở một project Revit.", exitscript=True)

win = CheckerWindow()
win.ShowDialog()
if win.open_sheet_id is not None:
    v = doc.GetElement(win.open_sheet_id)
    if v is not None:
        uidoc.ActiveView = v
