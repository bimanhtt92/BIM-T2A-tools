# -*- coding: utf-8 -*-
"""T2A MCP - dang ky HTTP API cho Revit qua pyRevit Routes.

Truoc day nam trong startup.py cua T2AMCP.extension. Nay la mot module trong
MCP.panel\\lib de panel co the dat vao bat ky tool pyRevit nao: nut Status goi
register() qua __selfinit__ khi pyRevit nap giao dien.

URL goc: http://127.0.0.1:<cong Routes, mac dinh 48884>/t2a-mcp/...
Yeu cau: bat "Routes Server" trong pyRevit Settings.
"""
import json
import traceback

from t2a_mcp import config

try:
    string_types = (str, unicode)  # noqa: F821
except NameError:
    string_types = (str,)

_REGISTERED = [False]


def _body(request):
    data = getattr(request, "data", None)
    if data is None:
        return {}
    if isinstance(data, string_types):
        data = data.strip()
        return json.loads(data) if data else {}
    return dict(data)


def register():
    """Dang ky cac route 't2a-mcp'. Goi nhieu lan cung chi dang ky mot lan."""
    if _REGISTERED[0]:
        return False

    from pyrevit import routes
    from t2a_mcp import revit_handlers as H

    api = routes.API(config.ROUTES_API)

    def _resp(data, status=200):
        try:
            return routes.make_response(data=data, status=status)
        except Exception:
            return data

    def _err(e):
        return _resp({"error": str(e), "trace": traceback.format_exc()}, status=500)

    @api.route("/ping", methods=["GET"])
    def r_ping():
        # Khong dung API context: tra loi ngay ca khi Revit dang ban.
        info = {"bridge": "T2A MCP", "version": __import__("t2a_mcp").__version__,
                "layout": "panel"}
        try:
            from pyrevit import HOST_APP
            info["revit"] = HOST_APP.version
        except Exception:
            pass
        try:
            from t2a_mcp import winutil
            info["pid"] = winutil.current_pid()
        except Exception:
            pass
        return _resp(info)

    @api.route("/status", methods=["GET"])
    def r_status(uiapp):
        try:
            return _resp(H.status(uiapp))
        except Exception as e:
            return _err(e)

    @api.route("/selection", methods=["POST"])
    def r_selection(request, uidoc):
        try:
            return _resp(H.get_selection(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/elements", methods=["POST"])
    def r_elements(request, uidoc):
        try:
            return _resp(H.query_elements(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/element_params", methods=["POST"])
    def r_element_params(request, uidoc):
        try:
            return _resp(H.element_params(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/set_params", methods=["POST"])
    def r_set_params(request, uidoc):
        try:
            return _resp(H.set_params(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/select", methods=["POST"])
    def r_select(request, uidoc):
        try:
            return _resp(H.select_elements(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/views", methods=["POST"])
    def r_views(request, uidoc):
        try:
            return _resp(H.list_views(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/export_dwg", methods=["POST"])
    def r_export_dwg(request, uidoc):
        try:
            return _resp(H.export_dwg(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/link_dwg", methods=["POST"])
    def r_link_dwg(request, uidoc):
        try:
            return _resp(H.link_dwg(uidoc, _body(request)))
        except Exception as e:
            return _err(e)

    @api.route("/run_python", methods=["POST"])
    def r_run_python(request, uiapp):
        try:
            return _resp(H.run_python(uiapp, _body(request)))
        except Exception as e:
            return _err(e)

    _REGISTERED[0] = True
    return True
