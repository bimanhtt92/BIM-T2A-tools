# -*- coding: utf-8 -*-
"""Tô màu tab view theo từng file Revit.
Bấm 1 lần: BẬT chế độ tự động (mỗi file 1 màu, tự cập nhật khi mở view/file mới).
Bấm lần nữa: TẮT và trả tab về màu gốc."""

__title__ = "Tab\nColoring"
__author__ = "T2A"
__persistentengine__ = True   # giữ engine sống để event/timer tiếp tục chạy

import clr
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")
clr.AddReference("AdWindows")

import System
from System import AppDomain, EventHandler, TimeSpan, Action
from System.Windows import Thickness
from System.Windows.Controls import Control, TabItem
from System.Windows.Media import VisualTreeHelper, SolidColorBrush, Color, Brushes
from System.Windows.Interop import HwndSource
from System.Windows.Threading import DispatcherTimer, DispatcherPriority
from Autodesk.Windows import ComponentManager
from Autodesk.Revit.UI.Events import ViewActivatedEventArgs
from Autodesk.Revit.DB.Events import (DocumentOpenedEventArgs,
                                      DocumentClosedEventArgs,
                                      DocumentCreatedEventArgs)

STATE_KEY = "T2A.TabColoring.State"

# Bảng màu sáng, tương phản tốt với chữ đen. (nền tab, viền/tab đang chọn)
PALETTE = [
    ("#A0C4FF", "#3A6FD8"),  # xanh dương
    ("#FFD6A5", "#E08A1E"),  # cam
    ("#CAFFBF", "#3FA34D"),  # xanh lá
    ("#FFADAD", "#D64545"),  # đỏ hồng
    ("#BDB2FF", "#6A4FD8"),  # tím
    ("#9BF6FF", "#1A9DB0"),  # xanh ngọc
    ("#FDFFB6", "#B8A800"),  # vàng
    ("#FFC6FF", "#C048C0"),  # hồng
    ("#D0F4DE", "#2E8B6A"),  # bạc hà
    ("#E2C2A0", "#8B5A2B"),  # nâu nhạt
]


def _brush(hexstr):
    h = hexstr.lstrip("#")
    b = SolidColorBrush(Color.FromRgb(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
    b.Freeze()
    return b


BRUSHES = [(_brush(bg), _brush(bd)) for bg, bd in PALETTE]


def _norm(name):
    if not name:
        return u""
    n = u"{}".format(name).strip().lower()
    for ext in (".rvt", ".rfa", ".rte", ".rft"):
        if n.endswith(ext):
            n = n[:-len(ext)]
    return n


class TabColoring(object):
    def __init__(self, uiapp):
        self.uiapp = uiapp
        self.color_map = {}      # doc key -> palette index
        self.doc_titles = []     # [(normalized title, palette index)] dài -> ngắn
        self.colored_tabs = []   # các TabItem đã tô để reset khi tắt
        self.timer = None
        self.h_view = EventHandler[ViewActivatedEventArgs](self._on_api_event)
        self.h_open = EventHandler[DocumentOpenedEventArgs](self._on_api_event)
        self.h_close = EventHandler[DocumentClosedEventArgs](self._on_api_event)
        self.h_create = EventHandler[DocumentCreatedEventArgs](self._on_api_event)

    # ---------- dữ liệu document (chỉ gọi trong ngữ cảnh API) ----------
    def refresh_docs(self):
        titles = []
        for doc in self.uiapp.Application.Documents:
            try:
                if doc.IsLinked:
                    continue
                key = doc.PathName or doc.Title
                if key not in self.color_map:
                    used = set(self.color_map.values())
                    idx = next((i for i in range(len(BRUSHES)) if i not in used),
                               len(self.color_map) % len(BRUSHES))
                    self.color_map[key] = idx
                titles.append((_norm(doc.Title), self.color_map[key]))
            except Exception:
                pass
        titles.sort(key=lambda t: len(t[0]), reverse=True)
        self.doc_titles = titles

    # ---------- tìm tab trong giao diện WPF (AvalonDock) ----------
    def _docking_managers(self):
        root = HwndSource.FromHwnd(ComponentManager.ApplicationWindow)
        if root is None or root.RootVisual is None:
            return []
        found = []
        self._find_type(root.RootVisual, "DockingManager", found, stop_on_match=True)
        return found

    def _find_type(self, node, type_name, out, stop_on_match=False):
        if node is None:
            return
        if node.GetType().Name == type_name:
            out.append(node)
            if stop_on_match:
                return
        try:
            count = VisualTreeHelper.GetChildrenCount(node)
        except Exception:
            return
        for i in range(count):
            self._find_type(VisualTreeHelper.GetChild(node, i), type_name, out, stop_on_match)

    def _document_tabs(self):
        tabs = []
        for dm in self._docking_managers():
            roots = [dm]
            try:
                for fw in dm.FloatingWindows:   # tab kéo ra cửa sổ nổi
                    roots.append(fw)
            except Exception:
                pass
            for r in roots:
                items = []
                self._find_type_tabitems(r, items)
                tabs.extend(items)
        return tabs

    def _find_type_tabitems(self, node, out):
        if node is None:
            return
        if isinstance(node, TabItem):
            model = node.Content if node.Content is not None else node.DataContext
            if model is not None and model.GetType().Name == "LayoutDocument":
                out.append((node, model))
                return
        try:
            count = VisualTreeHelper.GetChildrenCount(node)
        except Exception:
            return
        for i in range(count):
            self._find_type_tabitems(VisualTreeHelper.GetChild(node, i), out)

    def _match_index(self, model):
        texts = []
        for attr in ("Title", "ToolTip", "Description"):
            try:
                v = getattr(model, attr)
                if v is not None:
                    texts.append(_norm(str(v)))
            except Exception:
                pass
        for title, idx in self.doc_titles:      # tiêu đề dài khớp trước
            if not title:
                continue
            for t in texts:
                if t == title or t.endswith(u" - " + title) \
                        or t.startswith(title + u" - ") or title in t:
                    return idx
        return None

    # ---------- tô màu ----------
    def apply(self):
        try:
            current = []
            for tab, model in self._document_tabs():
                idx = self._match_index(model)
                if idx is None:
                    continue
                bg, bd = BRUSHES[idx]
                selected = tab.IsSelected
                tab.Background = bd if selected else bg
                tab.Foreground = Brushes.White if selected else Brushes.Black
                tab.BorderBrush = bd
                tab.BorderThickness = Thickness(1, 1, 1, 3)
                current.append(tab)
            self.colored_tabs = current
        except Exception:
            pass

    def reset(self):
        for tab in self.colored_tabs:
            try:
                for dp in (Control.BackgroundProperty, Control.ForegroundProperty,
                           Control.BorderBrushProperty, Control.BorderThicknessProperty):
                    tab.ClearValue(dp)
            except Exception:
                pass
        self.colored_tabs = []

    def apply_later(self):
        # chờ AvalonDock tạo xong tab mới rồi mới tô
        try:
            dispatcher = System.Windows.Threading.Dispatcher.CurrentDispatcher
            dispatcher.BeginInvoke(DispatcherPriority.Background, Action(self.apply))
        except Exception:
            self.apply()

    # ---------- sự kiện ----------
    def _on_api_event(self, sender, args):
        try:
            self.refresh_docs()
        except Exception:
            pass
        self.apply_later()

    def _on_tick(self, sender, args):
        self.apply()   # bắt các trường hợp kéo/thả, chọn tab khác

    def start(self):
        self.refresh_docs()
        self.uiapp.ViewActivated += self.h_view
        app = self.uiapp.Application
        app.DocumentOpened += self.h_open
        app.DocumentClosed += self.h_close
        app.DocumentCreated += self.h_create
        self.timer = DispatcherTimer()
        self.timer.Interval = TimeSpan.FromMilliseconds(800)
        self.timer.Tick += self._on_tick
        self.timer.Start()
        self.apply()

    def stop(self):
        try:
            self.uiapp.ViewActivated -= self.h_view
            app = self.uiapp.Application
            app.DocumentOpened -= self.h_open
            app.DocumentClosed -= self.h_close
            app.DocumentCreated -= self.h_create
        except Exception:
            pass
        if self.timer is not None:
            self.timer.Stop()
            self.timer = None
        self.reset()


def _set_icon(on):
    try:
        from pyrevit import script
        script.toggle_icon(on)
    except Exception:
        pass


def _notify(msg):
    try:
        from pyrevit import forms
        forms.toast(msg, title="Tab Coloring", appid="pyRevit")
    except Exception:
        try:
            from pyrevit import forms
            forms.alert(msg, title="Tab Coloring")
        except Exception:
            print(msg)


# ================= MAIN =================
uiapp = __revit__  # noqa: F821
state = AppDomain.CurrentDomain.GetData(STATE_KEY)

if state is None:
    tc = TabColoring(uiapp)
    tc.start()
    AppDomain.CurrentDomain.SetData(STATE_KEY, tc)
    _set_icon(True)
    _notify(u"ĐÃ BẬT tô màu tab theo file.")
else:
    try:
        state.stop()
    except Exception:
        pass
    AppDomain.CurrentDomain.SetData(STATE_KEY, None)
    _set_icon(False)
    _notify(u"ĐÃ TẮT tô màu tab.")
