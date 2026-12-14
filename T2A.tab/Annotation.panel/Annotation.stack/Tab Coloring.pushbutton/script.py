# -*- coding: utf-8 -*-
"""Tô màu tab view theo từng file Revit.
Bấm 1 lần: BẬT chế độ tự động (mỗi file 1 màu, tô cả tab, tự cập nhật).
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
from System.Windows import FontWeights, DependencyProperty
from System.Windows.Controls import (Control, TabItem, Border, Panel,
                                     TextBlock, Button)
from System.Windows.Controls.Primitives import ButtonBase
from System.Windows.Media import VisualTreeHelper, SolidColorBrush, Color
from System.Windows.Interop import HwndSource
from System.Windows.Threading import DispatcherTimer, DispatcherPriority, Dispatcher
from Autodesk.Windows import ComponentManager
from Autodesk.Revit.UI import UIDocument
from Autodesk.Revit.UI.Events import ViewActivatedEventArgs, IdlingEventArgs
from Autodesk.Revit.DB.Events import (DocumentOpenedEventArgs,
                                      DocumentClosedEventArgs,
                                      DocumentCreatedEventArgs)

STATE_KEY = "T2A.TabColoring.State"

# (màu tab thường - nhạt, màu tab đang chọn - đậm)
PALETTE = [
    ("#BBD4FF", "#2F6FDB"),  # xanh dương
    ("#FFD9AE", "#E07B00"),  # cam
    ("#C9F2C0", "#2E9E44"),  # xanh lá
    ("#FFC2C2", "#D23A3A"),  # đỏ
    ("#D6CCFF", "#6B4FD8"),  # tím
    ("#B5F0F7", "#138FA3"),  # xanh ngọc
    ("#F7F0A8", "#A88F00"),  # vàng
    ("#F8C8F2", "#B23AA8"),  # hồng
    ("#CDEFE0", "#23835F"),  # bạc hà
    ("#E8D2BC", "#8B5A2B"),  # nâu
]


def _brush(hexstr):
    h = hexstr.lstrip("#")
    b = SolidColorBrush(Color.FromRgb(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
    b.Freeze()
    return b


BRUSHES = [(_brush(a), _brush(b)) for a, b in PALETTE]
TEXT_DARK = _brush("#1A1A1A")
TEXT_LIGHT = _brush("#FFFFFF")


def _norm(name):
    if not name:
        return u""
    n = u"{}".format(name).strip().lower()
    for ext in (".rvt", ".rfa", ".rte", ".rft"):
        if n.endswith(ext):
            n = n[:-len(ext)]
    return n


def _children(node):
    try:
        cnt = VisualTreeHelper.GetChildrenCount(node)
    except Exception:
        return []
    return [VisualTreeHelper.GetChild(node, i) for i in range(cnt)]


class TabColoring(object):
    def __init__(self, uiapp):
        self.uiapp = uiapp
        self.color_map = {}      # doc key -> palette index
        self.doc_titles = []     # [(tên file chuẩn hoá, idx)] dài -> ngắn
        self.view_names = {}     # tên view chuẩn hoá -> set(idx)
        self.learned = {}        # LayoutDocument -> idx (học khi view được kích hoạt)
        self.saved = {}          # (element, dp) -> giá trị gốc, để khôi phục
        self.dm = None
        self.timer = None
        self.last_refresh = 0.0
        self.last_apply = 0.0
        self.h_view = EventHandler[ViewActivatedEventArgs](self._on_view_activated)
        self.h_idle = EventHandler[IdlingEventArgs](self._on_idling)
        self.h_open = EventHandler[DocumentOpenedEventArgs](self._on_doc_event)
        self.h_close = EventHandler[DocumentClosedEventArgs](self._on_doc_event)
        self.h_create = EventHandler[DocumentCreatedEventArgs](self._on_doc_event)

    # ================= dữ liệu từ Revit API =================
    @staticmethod
    def _key(doc):
        return doc.PathName or doc.Title

    def _idx_for(self, doc):
        key = self._key(doc)
        if key not in self.color_map:
            used = set(self.color_map.values())
            free = [i for i in range(len(BRUSHES)) if i not in used]
            self.color_map[key] = free[0] if free else len(self.color_map) % len(BRUSHES)
        return self.color_map[key]

    def refresh_docs(self):
        titles, vnames, open_keys = [], {}, set()
        for doc in self.uiapp.Application.Documents:
            try:
                if doc.IsLinked:
                    continue
                idx = self._idx_for(doc)
                open_keys.add(self._key(doc))
                titles.append((_norm(doc.Title), idx))
                for uiv in UIDocument(doc).GetOpenUIViews():
                    v = doc.GetElement(uiv.ViewId)
                    if v is None:
                        continue
                    for n in (v.Name, u"{}: {}".format(v.ViewType, v.Name)):
                        vnames.setdefault(_norm(n), set()).add(idx)
            except Exception:
                pass
        # giải phóng màu của file đã đóng
        for k in list(self.color_map.keys()):
            if k not in open_keys:
                del self.color_map[k]
        titles.sort(key=lambda t: len(t[0]), reverse=True)
        self.doc_titles = titles
        self.view_names = vnames

    # ================= tìm tab (AvalonDock) =================
    def _docking_manager(self):
        if self.dm is not None and self.dm.IsLoaded:
            return self.dm
        self.dm = None
        src = HwndSource.FromHwnd(ComponentManager.ApplicationWindow)
        if src is None or src.RootVisual is None:
            return None
        stack = [src.RootVisual]
        while stack:
            n = stack.pop()
            if n.GetType().Name == "DockingManager":
                self.dm = n
                return n
            stack.extend(_children(n))
        return None

    def _document_tabs(self):
        dm = self._docking_manager()
        if dm is None:
            return []
        roots = [dm]
        try:
            roots.extend(list(dm.FloatingWindows))
        except Exception:
            pass
        found = []
        for r in roots:
            stack = [r]
            while stack:
                n = stack.pop()
                if isinstance(n, TabItem):
                    m = n.Content if n.Content is not None else n.DataContext
                    if m is not None and m.GetType().Name == "LayoutDocument":
                        found.append((n, m))
                        continue
                stack.extend(_children(n))
        return found

    def _active_model(self):
        dm = self._docking_manager()
        try:
            m = dm.Layout.ActiveContent
            if m is not None and m.GetType().Name == "LayoutDocument":
                return m
        except Exception:
            pass
        for tab, m in self._document_tabs():
            try:
                if m.IsActive:
                    return m
            except Exception:
                pass
        return None

    def learn_active(self):
        """Gọi trong ngữ cảnh API: gán tab đang active cho file đang active."""
        uidoc = self.uiapp.ActiveUIDocument
        if uidoc is None:
            return
        doc = uidoc.Document
        view = uidoc.ActiveView
        m = self._active_model()
        if m is None or view is None:
            return
        idx = self._idx_for(doc)
        try:
            t = _norm(m.Title)
        except Exception:
            t = u""
        names = [_norm(view.Name)]
        try:
            names.append(_norm(view.Title))
        except Exception:
            pass
        matches = any(n and (t == n or n in t or t in n) for n in names) if t else True
        if m not in self.learned:
            if matches:
                self.learned[m] = idx
        elif self.learned[m] != idx and matches:
            self.learned[m] = idx   # tự sửa nếu trước đó gán nhầm

    # ================= xác định tab thuộc file nào =================
    def _match_index(self, model):
        if model in self.learned:
            return self.learned[model]
        texts = []
        for attr in ("Title", "ToolTip", "Description"):
            try:
                v = getattr(model, attr)
                if v is not None:
                    texts.append(_norm(v))
            except Exception:
                pass
        # 1) tab có chứa tên file (Revit đời cũ / tooltip)
        for title, idx in self.doc_titles:
            if not title:
                continue
            for t in texts:
                if t == title or t.endswith(u" - " + title) or \
                        t.startswith(title + u" - ") or (u" - " + title + u" - ") in t:
                    return idx
        # 2) tên view chỉ có ở đúng 1 file
        for t in texts:
            ids = self.view_names.get(t)
            if ids and len(ids) == 1:
                return list(ids)[0]
        return None

    # ================= tô màu cả tab =================
    def _set(self, el, dp, value):
        k = (el, dp)
        if k not in self.saved:
            self.saved[k] = el.ReadLocalValue(dp)
        el.SetValue(dp, value)

    def _paint(self, tab, bg, fg, selected):
        self._set(tab, Control.BackgroundProperty, bg)
        self._set(tab, Control.BorderBrushProperty, bg)
        self._set(tab, Control.ForegroundProperty, fg)
        stack = _children(tab)
        while stack:
            n = stack.pop()
            if isinstance(n, ButtonBase):      # nút đóng (x): giữ nguyên nền, đổi màu chữ
                self._set(n, Control.ForegroundProperty, fg)
                continue
            if isinstance(n, Border):
                self._set(n, Border.BackgroundProperty, bg)
                self._set(n, Border.BorderBrushProperty, bg)
            elif isinstance(n, Panel):
                self._set(n, Panel.BackgroundProperty, bg)
            elif isinstance(n, Control):
                self._set(n, Control.BackgroundProperty, bg)
                self._set(n, Control.ForegroundProperty, fg)
            elif isinstance(n, TextBlock):
                self._set(n, TextBlock.ForegroundProperty, fg)
                self._set(n, TextBlock.FontWeightProperty,
                          FontWeights.Bold if selected else FontWeights.Normal)
            stack.extend(_children(n))

    def apply(self):
        try:
            tabs = self._document_tabs()
            alive = set()
            for tab, model in tabs:
                alive.add(model)
                idx = self._match_index(model)
                if idx is None:
                    continue
                light, dark = BRUSHES[idx]
                sel = bool(tab.IsSelected)
                self._paint(tab, dark if sel else light,
                            TEXT_LIGHT if sel else TEXT_DARK, sel)
            # dọn dữ liệu của tab đã đóng
            for m in list(self.learned.keys()):
                if m not in alive:
                    del self.learned[m]
            if len(self.saved) > 5000:
                self.saved = dict((k, v) for k, v in self.saved.items()
                                  if k[0].IsLoaded)
        except Exception:
            pass

    def reset(self):
        for (el, dp), old in self.saved.items():
            try:
                if old is DependencyProperty.UnsetValue:
                    el.ClearValue(dp)
                else:
                    el.SetValue(dp, old)
            except Exception:
                pass
        self.saved = {}

    def _later(self, func):
        try:
            Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.Background, Action(func))
        except Exception:
            func()

    # ================= sự kiện =================
    def _on_view_activated(self, sender, args):
        try:
            self.refresh_docs()
        except Exception:
            pass
        self.last_refresh = 0.0     # ép lần Idling kế tiếp học lại tab mới
        self._later(self.apply)

    def _on_idling(self, sender, args):
        # Idling chạy khi Revit rảnh -> tab mới đã được tạo xong
        now = System.DateTime.Now.Ticks / 10000000.0
        try:
            if now - self.last_refresh > 1.5:
                self.refresh_docs()
                self.last_refresh = now
            self.learn_active()
        except Exception:
            pass
        if now - self.last_apply > 0.3:
            self.last_apply = now
            self.apply()

    def _on_doc_event(self, sender, args):
        try:
            self.refresh_docs()
        except Exception:
            pass
        self._later(self.apply)

    def _on_tick(self, sender, args):
        self.apply()

    def start(self):
        self.refresh_docs()
        # tab đang active lúc bấm nút
        try:
            self.learn_active()
        except Exception:
            pass
        self.uiapp.ViewActivated += self.h_view
        self.uiapp.Idling += self.h_idle
        app = self.uiapp.Application
        app.DocumentOpened += self.h_open
        app.DocumentClosed += self.h_close
        app.DocumentCreated += self.h_create
        self.timer = DispatcherTimer()
        self.timer.Interval = TimeSpan.FromMilliseconds(700)
        self.timer.Tick += self._on_tick
        self.timer.Start()
        self.apply()

    def stop(self):
        try:
            self.uiapp.ViewActivated -= self.h_view
            self.uiapp.Idling -= self.h_idle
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
