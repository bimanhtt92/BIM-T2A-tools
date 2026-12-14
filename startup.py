# -*- coding: utf-8 -*-
"""
T2A ribbon: chi to mau thanh tieu de panel, xen ke theo thu tu panel.
Khong thay doi nut nao (bo tri nut do cac thu muc .stack cua pyRevit lo).

Chinh sua nhanh:
  TAB_NAME     : ten tab
  TITLE_COLORS : mau thanh tieu de panel (hex), lap lai theo vong
"""
import clr
clr.AddReference('AdWindows')
clr.AddReference('PresentationCore')
clr.AddReference('WindowsBase')

from Autodesk.Windows import ComponentManager
from System.Windows.Media import SolidColorBrush, ColorConverter

from pyrevit import HOST_APP

TAB_NAME = 'T2A'

TITLE_COLORS = [
    '#CFE5C4',   # xanh la nhat
    '#C8DCF0',   # xanh duong nhat
    '#EDD0D0',   # hong nhat
    '#D9D0EE',   # tim nhat
    '#C6E6DF',   # xanh ngoc nhat
    '#EEDFBF',   # vang cat nhat
]


def _brush(hex_color):
    b = SolidColorBrush(ColorConverter.ConvertFromString(hex_color))
    b.Freeze()
    return b


def color_panels():
    ribbon = ComponentManager.Ribbon
    if ribbon is None:
        return False
    for tab in ribbon.Tabs:
        if tab.Id == TAB_NAME or tab.Title == TAB_NAME:
            idx = 0
            for panel in tab.Panels:
                if panel.Source is None or panel.Source.Items.Count == 0:
                    continue
                panel.CustomPanelTitleBarBackground = _brush(
                    TITLE_COLORS[idx % len(TITLE_COLORS)])
                idx += 1
            return True
    return False


_state = {'tries': 0}


def _on_idling(sender, args):
    _state['tries'] += 1
    done = True
    try:
        done = color_panels()
    except Exception as ex:
        print('T2A ribbon color error: {}'.format(ex))
    if done or _state['tries'] > 20:
        try:
            sender.Idling -= _on_idling
        except Exception:
            pass


try:
    HOST_APP.uiapp.Idling += _on_idling
except Exception:
    color_panels()
