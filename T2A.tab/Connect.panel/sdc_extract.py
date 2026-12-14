# -*- coding: utf-8 -*-
"""Trích dữ liệu và xuất ảnh sheet Revit cho Shopdrawing Checker."""
import os
import glob
import shutil
import json

import clr
def _addref(*names):
    """Nạp assembly .NET, bỏ qua nếu không có (Revit 2023-2024 dùng .NET Framework, 2025+ dùng .NET 8)."""
    for n in names:
        try:
            clr.AddReference(n)
        except Exception:
            pass

_addref("System.Drawing", "System.Drawing.Common", "System.Drawing.Primitives")
from System.Collections.Generic import List
from System.Drawing import Bitmap, Rectangle as DRect, Size
from System.Drawing.Imaging import ImageFormat

from Autodesk.Revit.DB import (
    FilteredElementCollector, BuiltInCategory, BuiltInParameter, ElementId,
    TextNote, IndependentTag, Dimension, ScheduleSheetInstance, StorageType,
    ImageExportOptions, ExportRange, ImageFileType, ImageResolution,
    ZoomFitType, FitDirectionType, SectionType, CategoryType, ViewType)

MAX_LIST = 120          # số mục tối đa cho mỗi danh sách
MAX_JSON_CHARS = 60000  # giới hạn kích thước dữ liệu gửi AI cho mỗi sheet
MAX_IMG_SIDE = 2000     # cạnh dài tối đa của ảnh gửi AI


# ----------------------------------------------------------------- helpers
def eid_int(eid):
    """ElementId -> int, chạy được Revit 2023 (IntegerValue) và 2024+ (Value)."""
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def _clean(s):
    if not s:
        return u""
    return u" ".join(s.replace(u"\r", u" ").replace(u"\n", u" ").split())


def _cap(items, n=MAX_LIST):
    items = list(items)
    if len(items) > n:
        return items[:n] + [u"... (+%d mục)" % (len(items) - n)]
    return items


def _pstr(p):
    try:
        if p is None or not p.HasValue:
            return None
        st = p.StorageType
        if st == StorageType.String:
            v = p.AsString()
        else:
            v = p.AsValueString()
            if v is None and st == StorageType.Integer:
                v = str(p.AsInteger())
        v = _clean(v)
        return v or None
    except Exception:
        return None


def _bip(el, bip):
    try:
        return _pstr(el.get_Parameter(bip))
    except Exception:
        return None


def params_dict(el):
    d = {}
    try:
        for p in el.Parameters:
            v = _pstr(p)
            if v is not None:
                d[p.Definition.Name] = v
    except Exception:
        pass
    return d


def _safe_name(s):
    keep = []
    for ch in s:
        keep.append(ch if (ch.isalnum() or ch in u"-_.") else u"_")
    return u"".join(keep)[:60]


# ------------------------------------------------------------ annotations
def _texts_in(doc, owner_id):
    out = []
    for t in FilteredElementCollector(doc, owner_id).OfClass(TextNote):
        s = _clean(t.Text)
        if s:
            out.append(s)
    return _cap(out)


def _tags_in(doc, vid):
    out = []
    try:
        for t in FilteredElementCollector(doc, vid).OfClass(IndependentTag):
            try:
                s = _clean(t.TagText)
            except Exception:
                s = u""
            if s:
                out.append(s)
    except Exception:
        pass
    for bic in (BuiltInCategory.OST_RoomTags, BuiltInCategory.OST_AreaTags):
        try:
            col = FilteredElementCollector(doc, vid).OfCategory(bic).WhereElementIsNotElementType()
            for t in col:
                s = _clean(getattr(t, "TagText", u""))
                if s:
                    out.append(s)
        except Exception:
            pass
    return _cap(out)


def _dims_in(doc, vid):
    out = []
    try:
        for d in FilteredElementCollector(doc, vid).OfClass(Dimension):
            try:
                if d.NumberOfSegments > 1:
                    vals = [(s.ValueOverride or s.ValueString or u"") for s in d.Segments]
                else:
                    vals = [d.ValueOverride or d.ValueString or u""]
                s = u" + ".join(v for v in vals if v)
                if s:
                    out.append(s)
            except Exception:
                pass
    except Exception:
        pass
    return _cap(out)


def _model_counts(doc, vid):
    counts = {}
    try:
        col = (FilteredElementCollector(doc, vid)
               .WhereElementIsNotElementType()
               .WhereElementIsViewIndependent())
        for e in col:
            c = e.Category
            if c is None or c.CategoryType != CategoryType.Model:
                continue
            counts[c.Name] = counts.get(c.Name, 0) + 1
    except Exception:
        pass
    return counts


def _schedule_rows(vs, max_rows=60):
    rows = []
    try:
        body = vs.GetTableData().GetSectionData(SectionType.Body)
        nr, nc = body.NumberOfRows, body.NumberOfColumns
        for r in range(min(nr, max_rows)):
            cells = [_clean(vs.GetCellText(SectionType.Body, r, c)) for c in range(nc)]
            line = u" | ".join(cells)
            if line.strip(u" |"):
                rows.append(line)
        if nr > max_rows:
            rows.append(u"... (+%d dòng)" % (nr - max_rows))
    except Exception:
        pass
    return rows


def _sheet_frame(doc, sheet):
    """Khung (minX, minY, W, H) của sheet: ưu tiên khung tên, dự phòng Outline."""
    try:
        tbs = FilteredElementCollector(doc, sheet.Id).OfCategory(
            BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType().ToElements()
        if tbs.Count:
            bb = tbs[0].get_BoundingBox(sheet)
            if bb:
                return bb.Min.X, bb.Min.Y, bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y
    except Exception:
        pass
    try:
        o = sheet.Outline
        return o.Min.U, o.Min.V, o.Max.U - o.Min.U, o.Max.V - o.Min.V
    except Exception:
        return None


# ------------------------------------------------------------------ data
def extract_sheet_data(doc, sheet, model_counts=True):
    data = {
        "sheet": {"number": sheet.SheetNumber, "name": sheet.Name,
                  "params": params_dict(sheet)},
        "titleblocks": [], "revisions": [], "sheet_text_notes": [],
        "schedules": [], "viewports": []}

    for tb in FilteredElementCollector(doc, sheet.Id).OfCategory(
            BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType():
        try:
            fam = tb.Symbol.FamilyName
        except Exception:
            fam = u""
        data["titleblocks"].append({"family": fam, "type": tb.Name,
                                    "params": params_dict(tb)})

    try:
        for rid in sheet.GetAllRevisionIds():
            r = doc.GetElement(rid)
            data["revisions"].append({
                "so": sheet.GetRevisionNumberOnSheet(rid),
                "ngay": r.RevisionDate, "mo_ta": r.Description,
                "da_phat_hanh": bool(r.Issued)})
    except Exception:
        pass

    data["sheet_text_notes"] = _texts_in(doc, sheet.Id)

    for ssi in FilteredElementCollector(doc, sheet.Id).OfClass(ScheduleSheetInstance):
        try:
            if ssi.IsTitleblockRevisionSchedule:
                continue
            vs = doc.GetElement(ssi.ScheduleId)
            data["schedules"].append({"name": vs.Name, "rows": _schedule_rows(vs)})
        except Exception:
            pass

    frame = _sheet_frame(doc, sheet)
    for vpid in sheet.GetAllViewports():
        vp = doc.GetElement(vpid)
        v = doc.GetElement(vp.ViewId)
        info = {
            "view_name": v.Name,
            "view_type": str(v.ViewType),
            "title_on_sheet": _bip(v, BuiltInParameter.VIEW_DESCRIPTION),
            "detail_number": _bip(vp, BuiltInParameter.VIEWPORT_DETAIL_NUMBER),
        }
        try:
            if v.Scale and v.ViewType != ViewType.Legend:
                info["scale"] = u"1:%d" % v.Scale
        except Exception:
            pass
        if frame:
            try:
                ol = vp.GetBoxOutline()
                fx, fy, fw, fh = frame
                x = (ol.MinimumPoint.X - fx) / fw
                y = 1.0 - (ol.MaximumPoint.Y - fy) / fh
                w = (ol.MaximumPoint.X - ol.MinimumPoint.X) / fw
                h = (ol.MaximumPoint.Y - ol.MinimumPoint.Y) / fh
                info["approx_bbox_on_sheet"] = [round(x, 3), round(y, 3),
                                                round(w, 3), round(h, 3)]
            except Exception:
                pass
        info["text_notes"] = _texts_in(doc, v.Id)
        info["tags"] = _tags_in(doc, v.Id)
        info["dimensions"] = _dims_in(doc, v.Id)
        if model_counts and v.ViewType not in (ViewType.Legend, ViewType.DraftingView):
            info["model_element_counts"] = _model_counts(doc, v.Id)
        data["viewports"].append(info)

    _shrink(data)
    return data


def _shrink(data):
    """Cắt bớt danh sách nếu dữ liệu quá lớn."""
    for n in (60, 30, 15):
        if len(json.dumps(data, ensure_ascii=False)) <= MAX_JSON_CHARS:
            return
        for vp in data["viewports"]:
            for k in ("dimensions", "tags", "text_notes"):
                vp[k] = _cap(vp.get(k, []), n)
        for sc in data["schedules"]:
            sc["rows"] = _cap(sc["rows"], n)


# ---------------------------------------------------------------- images
def export_sheet_image(doc, sheet, folder, pixel=4000, prefix="chk"):
    """Xuất sheet ra PNG, trả về đường dẫn file."""
    sub = os.path.join(folder, "_exp_%s_%s" % (prefix, eid_int(sheet.Id)))
    if os.path.isdir(sub):
        shutil.rmtree(sub, ignore_errors=True)
    os.makedirs(sub)

    opt = ImageExportOptions()
    opt.ExportRange = ExportRange.SetOfViews
    ids = List[ElementId]()
    ids.Add(sheet.Id)
    opt.SetViewsAndSheets(ids)
    opt.FilePath = os.path.join(sub, "sheet")
    opt.HLRandWFViewsFileType = ImageFileType.PNG
    opt.ShadowViewsFileType = ImageFileType.PNG
    opt.ImageResolution = ImageResolution.DPI_300
    opt.ZoomType = ZoomFitType.FitToPage
    opt.FitDirection = FitDirectionType.Horizontal
    opt.PixelSize = int(pixel)
    doc.ExportImage(opt)

    pngs = glob.glob(os.path.join(sub, "*.png"))
    if not pngs:
        raise Exception(u"Revit không xuất được ảnh cho sheet %s" % sheet.SheetNumber)
    src = max(pngs, key=os.path.getsize)
    dst = os.path.join(folder, u"%s_%s.png" % (prefix, _safe_name(sheet.SheetNumber)))
    shutil.copyfile(src, dst)
    shutil.rmtree(sub, ignore_errors=True)
    return dst


def _save_limited(bmp, path, max_side=MAX_IMG_SIDE):
    """Lưu ảnh, thu nhỏ nếu cạnh dài > max_side; ảnh > 4.5MB thì lưu JPEG."""
    w, h = bmp.Width, bmp.Height
    scale = min(1.0, float(max_side) / max(w, h))
    out = bmp
    if scale < 1.0:
        out = Bitmap(bmp, Size(int(w * scale), int(h * scale)))
    out.Save(path, ImageFormat.Png)
    if os.path.getsize(path) > 4500000:
        os.remove(path)
        path = os.path.splitext(path)[0] + ".jpg"
        out.Save(path, ImageFormat.Jpeg)
    if out is not bmp:
        out.Dispose()
    return path


def make_overview(png, max_side=1600):
    bmp = Bitmap(png)
    try:
        return _save_limited(bmp, os.path.splitext(png)[0] + "_overview.png", max_side)
    finally:
        bmp.Dispose()


def make_tiles(png, pixel=4000, overlap=0.06):
    """Chia ảnh sheet thành lưới ô (2x2, hoặc 3x2 khi ảnh lớn) có chồng mép.
    Trả về [{path, x0, y0, x1, y1}] toạ độ chuẩn hoá 0..1 trên sheet."""
    cols = 3 if pixel >= 6000 else 2
    rows = 2
    bmp = Bitmap(png)
    tiles = []
    try:
        W, H = bmp.Width, bmp.Height
        cw, ch = float(W) / cols, float(H) / rows
        ox, oy = W * overlap / 2.0, H * overlap / 2.0
        base = os.path.splitext(png)[0]
        for r in range(rows):
            for c in range(cols):
                x0 = int(max(0, c * cw - ox))
                y0 = int(max(0, r * ch - oy))
                x1 = int(min(W, (c + 1) * cw + ox))
                y1 = int(min(H, (r + 1) * ch + oy))
                tile = bmp.Clone(DRect(x0, y0, x1 - x0, y1 - y0), bmp.PixelFormat)
                try:
                    p = _save_limited(tile, u"%s_tile_r%dc%d.png" % (base, r + 1, c + 1))
                finally:
                    tile.Dispose()
                tiles.append({"path": p, "row": r + 1, "col": c + 1,
                              "x0": float(x0) / W, "y0": float(y0) / H,
                              "x1": float(x1) / W, "y1": float(y1) / H})
    finally:
        bmp.Dispose()
    return tiles
