# -*- coding: utf-8 -*-
"""T2A MCP - xu ly yeu cau tu Claude trong Revit.

Moi ham o day duoc goi tu startup.py (pyRevit Routes) va chay trong
API context cua Revit (qua ExternalEvent), nen duoc phep mo Transaction.
Viet theo cu phap tuong thich IronPython 2.7 va 3.4 (khong dung f-string).
"""
import os
import sys
import time
import json

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
import System
from System.Collections.Generic import List
from Autodesk.Revit import DB, UI

from t2a_mcp import config

try:
    string_types = (str, unicode)  # noqa: F821 (IronPython 2)
except NameError:
    string_types = (str,)

try:
    from StringIO import StringIO  # IronPython 2: print ghi str
except ImportError:
    from io import StringIO


class BridgeError(Exception):
    pass


# ---------------------------------------------------------------- helpers
def eid_int(eid):
    """ElementId -> int (Revit 2024+ dung .Value, ban cu dung .IntegerValue)."""
    if eid is None:
        return None
    try:
        return int(eid.Value)
    except AttributeError:
        return int(eid.IntegerValue)


def to_eid(value):
    value = int(value)
    try:
        return DB.ElementId(System.Int64(value))
    except Exception:
        return DB.ElementId(System.Int32(value))


def eid_list(values):
    return List[DB.ElementId]([to_eid(v) for v in values])


def el_name(el):
    try:
        return el.Name
    except Exception:
        try:
            return DB.Element.Name.__get__(el)
        except Exception:
            return None


def require_doc(doc):
    if doc is None:
        raise BridgeError("Revit chua mo file nao (khong co ActiveUIDocument).")
    return doc


def param_value(p):
    if p is None:
        return None
    try:
        if not p.HasValue:
            return None
    except Exception:
        pass
    st = p.StorageType
    if st == DB.StorageType.String:
        return p.AsString()
    vs = p.AsValueString()
    if vs is not None:
        return vs
    if st == DB.StorageType.Double:
        return p.AsDouble()
    if st == DB.StorageType.Integer:
        return p.AsInteger()
    if st == DB.StorageType.ElementId:
        return eid_int(p.AsElementId())
    return None


def lookup_param(doc, el, name):
    p = el.LookupParameter(name)
    if p is None:
        tid = el.GetTypeId()
        if tid is not None and tid != DB.ElementId.InvalidElementId:
            t = doc.GetElement(tid)
            if t is not None:
                p = t.LookupParameter(name)
    return p


def element_summary(doc, el, param_names=None):
    d = {
        "id": eid_int(el.Id),
        "category": el.Category.Name if el.Category else None,
        "name": el_name(el),
    }
    try:
        tid = el.GetTypeId()
        if tid is not None and tid != DB.ElementId.InvalidElementId:
            t = doc.GetElement(tid)
            if t is not None:
                d["family"] = getattr(t, "FamilyName", None)
                d["type"] = el_name(t)
    except Exception:
        pass
    try:
        lid = el.LevelId
        if lid is not None and lid != DB.ElementId.InvalidElementId:
            d["level"] = el_name(doc.GetElement(lid))
    except Exception:
        pass
    if param_names:
        d["params"] = dict(
            (n, param_value(lookup_param(doc, el, n))) for n in param_names)
    return d


def to_jsonable(obj, depth=0):
    if depth > 6:
        return str(obj)
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, string_types):
        return obj
    if isinstance(obj, DB.ElementId):
        return eid_int(obj)
    if isinstance(obj, DB.Element):
        try:
            return element_summary(obj.Document, obj)
        except Exception:
            return str(obj)
    if isinstance(obj, DB.XYZ):
        return [obj.X, obj.Y, obj.Z]
    if isinstance(obj, dict):
        return dict((str(k), to_jsonable(v, depth + 1)) for k, v in obj.items())
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v, depth + 1) for v in obj]
    try:
        if hasattr(obj, "__iter__") and not isinstance(obj, string_types):
            return [to_jsonable(v, depth + 1) for v in obj]
    except Exception:
        pass
    try:
        json.dumps(obj)
        return obj
    except Exception:
        return str(obj)


def find_category(doc, name):
    n = (name or "").strip()
    if n.startswith("OST_"):
        bic = getattr(DB.BuiltInCategory, n, None)
        if bic is not None:
            cat = DB.Category.GetCategory(doc, bic)
            if cat is not None:
                return cat
    for c in doc.Settings.Categories:
        if c.Name.lower() == n.lower():
            return c
    raise BridgeError("Khong tim thay category: %s (dung ten hien thi nhu 'Walls' "
                      "hoac ten BuiltInCategory nhu 'OST_Walls')" % name)


def view_info(v):
    d = {"id": eid_int(v.Id), "name": v.Name, "view_type": str(v.ViewType)}
    if isinstance(v, DB.ViewSheet):
        d["sheet_number"] = v.SheetNumber
    try:
        if v.GenLevel is not None:
            d["level"] = v.GenLevel.Name
    except Exception:
        pass
    return d


# ---------------------------------------------------------------- handlers
def status(uiapp):
    app = uiapp.Application
    uidoc = uiapp.ActiveUIDocument
    res = {
        "revit": app.VersionName,
        "build": app.VersionBuild,
        "allow_exec": bool(config.load().get("allow_exec")),
        "python": sys.version,
    }
    if uidoc is not None:
        doc = uidoc.Document
        res["document"] = {
            "title": doc.Title,
            "path": doc.PathName,
            "is_workshared": doc.IsWorkshared,
            "is_family": doc.IsFamilyDocument,
        }
        av = uidoc.ActiveView
        if av is not None:
            res["active_view"] = view_info(av)
        units = doc.GetUnits()
        try:
            res["length_unit"] = str(units.GetFormatOptions(DB.SpecTypeId.Length).GetUnitTypeId().TypeId)
        except Exception:
            pass
    res["open_documents"] = [d.Title for d in app.Documents]
    return res


def get_selection(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    ids = list(uidoc.Selection.GetElementIds())
    names = body.get("params") or []
    limit = int(body.get("limit", 300))
    items = [element_summary(doc, doc.GetElement(i), names) for i in ids[:limit]]
    return {"count": len(ids), "returned": len(items), "elements": items}


def query_elements(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    category = body.get("category")
    view_only = bool(body.get("view_only", False))
    if not category and not view_only:
        raise BridgeError("Can 'category' hoac 'view_only': true.")
    if view_only:
        col = DB.FilteredElementCollector(doc, uidoc.ActiveView.Id)
    else:
        col = DB.FilteredElementCollector(doc)
    if category:
        col = col.OfCategoryId(find_category(doc, category).Id)
    col = col.WhereElementIsNotElementType()
    elements = list(col.ToElements())

    text = (body.get("name_contains") or "").lower()
    if text:
        def match(e):
            s = element_summary(doc, e)
            joined = " ".join([str(s.get(k) or "") for k in ("name", "family", "type")])
            return text in joined.lower()
        elements = [e for e in elements if match(e)]

    level = (body.get("level") or "").lower()
    if level:
        elements = [e for e in elements
                    if (element_summary(doc, e).get("level") or "").lower() == level]

    limit = int(body.get("limit", 200))
    names = body.get("params") or []
    items = [element_summary(doc, e, names) for e in elements[:limit]]
    return {"total": len(elements), "returned": len(items), "elements": items}


def element_params(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    el = doc.GetElement(to_eid(body["element_id"]))
    if el is None:
        raise BridgeError("Khong tim thay element id %s" % body["element_id"])

    def dump(e):
        out = []
        for p in e.Parameters:
            out.append({
                "name": p.Definition.Name,
                "value": param_value(p),
                "storage": str(p.StorageType),
                "read_only": p.IsReadOnly,
            })
        out.sort(key=lambda x: x["name"])
        return out

    res = {"element": element_summary(doc, el), "instance": dump(el)}
    tid = el.GetTypeId()
    if tid is not None and tid != DB.ElementId.InvalidElementId:
        res["type"] = dump(doc.GetElement(tid))
    return res


def _set_one(p, value, internal_units):
    if p.IsReadOnly:
        raise BridgeError("Parameter chi doc")
    st = p.StorageType
    if st == DB.StorageType.String:
        return p.Set(u"%s" % value)
    if st == DB.StorageType.Double:
        if internal_units and isinstance(value, (int, float)):
            return p.Set(float(value))
        if p.SetValueString(u"%s" % value):
            return True
        return p.Set(float(value))
    if st == DB.StorageType.Integer:
        if isinstance(value, string_types) and value.lower() in ("yes", "true", "co"):
            value = 1
        elif isinstance(value, string_types) and value.lower() in ("no", "false", "khong"):
            value = 0
        return p.Set(int(value))
    if st == DB.StorageType.ElementId:
        return p.Set(to_eid(value))
    raise BridgeError("Kieu parameter khong ho tro")


def set_params(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    name = body["name"]
    value = body["value"]
    internal = bool(body.get("internal_units", False))
    on_type = bool(body.get("on_type", False))
    results = []
    t = DB.Transaction(doc, "Claude: set %s" % name)
    t.Start()
    try:
        for i in body["element_ids"]:
            el = doc.GetElement(to_eid(i))
            r = {"id": int(i)}
            try:
                if el is None:
                    raise BridgeError("Khong tim thay element")
                target = el
                if on_type:
                    target = doc.GetElement(el.GetTypeId())
                p = target.LookupParameter(name)
                if p is None and not on_type:
                    p = lookup_param(doc, el, name)
                if p is None:
                    raise BridgeError("Khong co parameter '%s'" % name)
                _set_one(p, value, internal)
                r["ok"] = True
                r["new_value"] = param_value(p)
            except Exception as e:
                r["ok"] = False
                r["error"] = str(e)
            results.append(r)
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise
    return {"results": results,
            "ok": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"])}


def select_elements(uidoc, body):
    require_doc(uidoc.Document if uidoc else None)
    ids = eid_list(body.get("element_ids") or [])
    uidoc.Selection.SetElementIds(ids)
    if body.get("zoom", True) and ids.Count > 0:
        try:
            uidoc.ShowElements(ids)
        except Exception:
            pass
    return {"selected": ids.Count}


def list_views(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    kind = (body.get("view_type") or "").lower()
    text = (body.get("name_contains") or "").lower()
    limit = int(body.get("limit", 500))
    out = []
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        if v.IsTemplate:
            continue
        if kind and str(v.ViewType).lower() != kind:
            continue
        if text and text not in (v.Name or "").lower() and not (
                isinstance(v, DB.ViewSheet) and text in (v.SheetNumber or "").lower()):
            continue
        out.append(view_info(v))
    out.sort(key=lambda x: (x["view_type"], x.get("sheet_number") or "", x["name"]))
    return {"total": len(out), "views": out[:limit]}


def export_dwg(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    ids = body.get("view_ids") or [eid_int(uidoc.ActiveView.Id)]
    folder = body.get("folder") or config.default_export_folder()
    if not os.path.isdir(folder):
        os.makedirs(folder)
    prefix = body.get("file_name") or "Revit"

    opts = None
    setup = body.get("export_setup")
    if setup:
        try:
            opts = DB.DWGExportOptions.GetPredefinedOptions(doc, setup)
        except Exception:
            opts = None
        if opts is None:
            raise BridgeError("Khong tim thay DWG export setup '%s'" % setup)
    else:
        opts = DB.DWGExportOptions()
    opts.MergedViews = True  # moi view 1 file, khong tach xref

    start = time.time() - 2
    ok = doc.Export(folder, prefix, eid_list(ids), opts)
    files = []
    for f in os.listdir(folder):
        full = os.path.join(folder, f)
        if f.lower().endswith(".dwg") and os.path.getmtime(full) >= start:
            files.append(full)
    files.sort()
    return {"ok": bool(ok), "folder": folder, "files": files}


def link_dwg(uidoc, body):
    doc = require_doc(uidoc.Document if uidoc else None)
    path = body["path"]
    if not os.path.isfile(path):
        raise BridgeError("Khong thay file: %s" % path)
    view = uidoc.ActiveView
    if body.get("view_id"):
        view = doc.GetElement(to_eid(body["view_id"]))

    opts = DB.DWGImportOptions()
    opts.ThisViewOnly = bool(body.get("this_view_only", False))
    opts.Placement = DB.ImportPlacement.Origin
    mode = (body.get("mode") or "link").lower()

    new_id = clr.Reference[DB.ElementId]()
    t = DB.Transaction(doc, "Claude: %s DWG" % mode)
    t.Start()
    try:
        if mode == "import":
            ok = doc.Import(path, opts, view, new_id)
        else:
            ok = doc.Link(path, opts, view, new_id)
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise
    return {"ok": bool(ok), "mode": mode, "element_id": eid_int(new_id.Value),
            "view": view_info(view)}


def run_python(uiapp, body):
    if not config.load().get("allow_exec"):
        raise BridgeError(
            "Chay code dang bi TAT. Bat bang nut 'Allow Code' tren tab T2A MCP trong Revit.")
    uidoc = uiapp.ActiveUIDocument
    doc = uidoc.Document if uidoc else None
    code = body["code"]
    use_tx = bool(body.get("transaction", True)) and doc is not None

    ns = {
        "__name__": "__claude__",
        "doc": doc, "uidoc": uidoc, "uiapp": uiapp,
        "DB": DB, "UI": UI, "List": List, "System": System,
        "to_eid": to_eid, "eid_int": eid_int,
        "result": None,
    }
    buf = StringIO()
    old_out = sys.stdout
    sys.stdout = buf
    t = None
    try:
        if use_tx:
            t = DB.Transaction(doc, body.get("transaction_name") or "Claude: run code")
            t.Start()
        exec(code, ns)
        if t is not None:
            t.Commit()
    except Exception:
        if t is not None and t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise
    finally:
        sys.stdout = old_out
    return {"result": to_jsonable(ns.get("result")), "output": buf.getvalue()}
