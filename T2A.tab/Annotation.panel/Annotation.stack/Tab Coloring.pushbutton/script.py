# -*- coding: utf-8 -*-
"""Tô màu tab view theo từng file Revit (mỗi file 1 màu, tô kín cả tab).
Bấm 1 lần: BẬT - tab mới mở tự động có màu, lần sau mở Revit vẫn tự bật.
Bấm lần nữa: TẮT và trả tab về như cũ.

Dùng bộ theo dõi tab viết bằng C# có sẵn trong pyRevit (DocumentTabEventUtils),
nên chạy ổn định, không phụ thuộc engine Python còn sống hay không."""

__title__ = "Tab\nColoring"
__author__ = "T2A"

from System import AppDomain
from pyrevit import HOST_APP, forms, script
from pyrevit.runtime import types
from pyrevit.userconfig import user_config
from pyrevit.revit import tabs

# Bảng màu (dạng #AARRGGBB). Màu sáng vừa -> chữ đen dễ đọc;
# tab đang chọn được pyRevit làm sáng hơn một chút.
TAB_COLORS = [
    "#FF7FB2FF",  # xanh dương
    "#FFFFB86B",  # cam
    "#FF8EDB8E",  # xanh lá
    "#FFFF8A8A",  # đỏ
    "#FFB79CFF",  # tím
    "#FF6FD6E6",  # xanh ngọc
    "#FFF2D45C",  # vàng
    "#FFF59AD9",  # hồng
    "#FF7FD8B2",  # bạc hà
    "#FFD2A679",  # nâu
]
STYLE_NAME = "Background Fill"   # kiểu tô kín cả tab của pyRevit
OLD_STATE_KEY = "T2A.TabColoring.State"   # bản Python cũ


def _style_index(name):
    for i, st in enumerate(types.TabColoringTheme.AvailableStyles):
        if st.Name == name:
            return i
    return len(types.TabColoringTheme.AvailableStyles) - 1


def _stop_old_python_version():
    """Tắt bản tô màu Python cũ (nếu còn chạy) để không tranh nhau tô tab."""
    try:
        old = AppDomain.CurrentDomain.GetData(OLD_STATE_KEY)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
            AppDomain.CurrentDomain.SetData(OLD_STATE_KEY, None)
    except Exception:
        pass


def _save_config(enabled):
    if not user_config.has_section("tabcoloring"):
        user_config.add_section("tabcoloring")
    cfg = user_config.get_section("tabcoloring")
    if enabled:
        idx = _style_index(STYLE_NAME)
        cfg.tab_colors = TAB_COLORS
        cfg.tabstyle_index = idx
        cfg.family_tabstyle_index = idx
        cfg.sort_colorize_docs = False
    user_config.colorize_docs = enabled      # pyRevit tự bật lại khi mở Revit
    user_config.save_changes()


def turn_on():
    utils = types.DocumentTabEventUtils
    _save_config(True)
    theme = tabs.get_tabcoloring_theme(user_config)
    if utils.IsUpdatingDocumentTabs:
        utils.StopGroupingDocumentTabs()
    utils.TabColoringTheme = theme
    utils.ResetGroupingDocumentTabs()          # gán lại màu theo thứ tự file
    utils.StartGroupingDocumentTabs(HOST_APP.uiapp)


def turn_off():
    utils = types.DocumentTabEventUtils
    if utils.IsUpdatingDocumentTabs:
        utils.StopGroupingDocumentTabs()       # trả style gốc cho các tab
    _save_config(False)


def _notify(msg):
    try:
        forms.toast(msg, title="Tab Coloring", appid="pyRevit")
    except Exception:
        pass


def _icon(on):
    try:
        script.toggle_icon(on)
    except Exception:
        pass


# ================= MAIN =================
if not HOST_APP.is_newer_than(2018):
    forms.alert(u"Cần Revit 2019 trở lên.", exitscript=True)

_stop_old_python_version()

try:
    running = types.DocumentTabEventUtils.IsUpdatingDocumentTabs
    if running and user_config.colorize_docs:
        turn_off()
        _icon(False)
        _notify(u"ĐÃ TẮT tô màu tab.")
    else:
        turn_on()
        _icon(True)
        _notify(u"ĐÃ BẬT tô màu tab theo file.")
except Exception as ex:
    forms.alert(u"Không bật được tô màu tab.\n\n{}".format(ex),
                title="Tab Coloring",
                sub_msg=u"Có thể bản pyRevit đang dùng quá cũ. Hãy cập nhật pyRevit.")
