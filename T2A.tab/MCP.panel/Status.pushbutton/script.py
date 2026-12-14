# -*- coding: utf-8 -*-
"""Kiem tra nhanh trang thai T2A MCP trong Revit.

Nut nay con co __selfinit__: pyRevit goi ham nay khi nap giao dien, dung de
dang ky Routes API cua T2A MCP (thay cho startup.py cua extension cu).
"""
__title__ = "Status"
__doc__ = "Kiem tra pyRevit Routes, bridge T2A MCP va quyen chay code."

import os
import sys


def _add_panel_lib(button_dir):
    lib = os.path.join(os.path.dirname(button_dir), "lib")
    if os.path.isdir(lib) and lib not in sys.path:
        sys.path.insert(0, lib)


try:
    _add_panel_lib(os.path.dirname(os.path.abspath(__file__)))
except Exception:
    pass


def __selfinit__(script_cmp, ui_button_cmp, __rvt__):
    try:
        d = getattr(script_cmp, "directory", None)
        if not d:
            d = os.path.dirname(os.path.abspath(__file__))
        _add_panel_lib(d)
        from t2a_mcp import bridge
        bridge.register()
    except Exception as e:
        try:
            from pyrevit import script as _s
            _s.get_logger().error("T2A MCP: khong dang ky duoc Routes: %s" % e)
        except Exception:
            pass
    return True  # luon hien nut


if __name__ == "__main__":
    from pyrevit import script
    from t2a_mcp import config, winutil, __version__

    output = script.get_output()
    cfg = config.load()
    port = 48884
    try:
        from pyrevit.userconfig import user_config
        port = int(user_config.routes_port or 48884)
    except Exception:
        pass

    ok, msg = winutil.http_get("http://127.0.0.1:%s/%s/ping" % (port, config.ROUTES_API))
    output.print_md("## T2A MCP %s - Status" % __version__)
    if ok:
        output.print_md("**Bridge:** :white_heavy_check_mark: dang hoat dong tren cong %s" % port)
    else:
        output.print_md("**Bridge:** :cross_mark: khong phan hoi tren cong %s" % port)
        output.print_md("> Bat *pyRevit Settings > Routes > Routes Server* roi Reload. Loi: `%s`" % msg)
    output.print_md("**Allow Code:** %s" % ("BAT" if cfg.get("allow_exec") else "TAT"))
    output.print_md("**Thu muc xuat DWG:** `%s`" % config.default_export_folder())
    output.print_md("**Du lieu:** `%s`" % config.data_dir())
    output.print_md("**Panel:** `%s`" % os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
