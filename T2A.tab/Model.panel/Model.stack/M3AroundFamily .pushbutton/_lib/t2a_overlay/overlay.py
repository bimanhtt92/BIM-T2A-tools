# -*- coding: utf-8 -*-
"""Overlay the project model into the Family Editor.

Idea: read the project geometry around the instance of the family being edited, convert it to family coordinates
(inverse of the instance transform), then create "ghost solids" (FreeFormElement) in the
T2A_Overlay subcategory. Ghost solids can be snapped to / picked with Pick Lines / Pick Faces like normal geometry.
Then pick a ghost face to build an Extrusion or Model Lines as the profile.

Revit API only; the window lives in dialog.py.
"""
from System.Collections.Generic import List
from Autodesk.Revit.DB import (
    BoundingBoxIntersectsFilter, BooleanOperationsType, BooleanOperationsUtils,
    CategoryType, Color, CurveArray, CurveArrArray, CurveLoop, ElementId, FamilyInstance,
    FilteredElementCollector, FreeFormElement, GeometryCreationUtilities, GeometryElement,
    GeometryInstance, Line, Material, Options, Outline, PlanarFace, Plane, RevitLinkInstance,
    SketchPlane, Solid, SolidUtils, Transform, ViewDetailLevel, XYZ)
from Autodesk.Revit.UI import UIDocument
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from Autodesk.Revit.Exceptions import OperationCanceledException

from t2a_overlay.tx import run_tx

SUBCAT = u"T2A_Overlay"
MM = 304.8          # 1 ft = 304.8 mm
MIN_VOL = 1e-9


def eid_value(eid):
    try:
        return eid.Value          # Revit 2024+
    except AttributeError:
        return eid.IntegerValue   # Revit 2023 and earlier


# ---------------------------------------------------------------- find the instance in the project
def family_name(famdoc):
    try:
        return famdoc.OwnerFamily.Name
    except Exception:
        t = famdoc.Title
        return t[:-4] if t.lower().endswith(u".rfa") else t


def _norm(s):
    return (s or u"").strip().lower()


def project_docs(app):
    """Open projects (excluding families and links)."""
    out = []
    for d in app.Documents:
        try:
            if not d.IsFamilyDocument and not d.IsLinked:
                out.append(d)
        except Exception:
            pass
    return out


def _fi_family_name(fi):
    try:
        return fi.Symbol.Family.Name
    except Exception:
        try:
            return fi.Symbol.FamilyName
        except Exception:
            return u""


def find_candidates(app, famdoc):
    """All instances of the family being edited in the open projects. Returns [(project_doc, instance)]."""
    names = set([_norm(family_name(famdoc))])
    t = famdoc.Title or u""
    names.add(_norm(t[:-4] if t.lower().endswith(u".rfa") else t))
    out = []
    for d in project_docs(app):
        for fi in FilteredElementCollector(d).OfClass(FamilyInstance):
            if _norm(_fi_family_name(fi)) in names:
                out.append((d, fi))
    return out


def diagnose(app, famdoc):
    """Text explaining why no instance was found (so the user can cross-check)."""
    sought = family_name(famdoc)
    docs = project_docs(app)
    lines = [u"Family being edited: \"{}\"".format(sought)]
    if not docs:
        lines.append(u"No project is open in this Revit session — "
                     u"the family may have been opened directly from an .rfa file (not via Edit Family).")
        return u"\n".join(lines)
    key = _norm(sought)
    for d in docs:
        total, similar = 0, set()
        for fi in FilteredElementCollector(d).OfClass(FamilyInstance):
            total += 1
            n = _fi_family_name(fi)
            if key and (key in _norm(n) or _norm(n) in key):
                similar.add(n)
        lines.append(u"Project \"{}\": {} family instance".format(d.Title, total))
        if similar:
            lines.append(u"   similar names: {}".format(u", ".join(sorted(similar)[:5])))
    lines.append(u"The family is not placed in the project, or its name in the project differs from the file being edited.")
    return u"\n".join(lines)


def selected_element(d):
    """First element currently selected in project d (or None)."""
    try:
        ids = list(UIDocument(d).Selection.GetElementIds())
        if ids:
            return d.GetElement(ids[0])
    except Exception:
        pass
    return None


def list_instances(d, limit=800):
    """Family instances in the project to use as an anchor: [(label, instance)]."""
    out = []
    for fi in FilteredElementCollector(d).OfClass(FamilyInstance):
        if len(out) >= limit:
            break
        try:
            cat = fi.Category.Name if fi.Category is not None else u"?"
            out.append((u"{} · {} : {} · Id {}".format(cat, fi.Symbol.Family.Name,
                                                     fi.Symbol.Name, eid_value(fi.Id)), fi))
        except Exception:
            pass
    return out


class Anchor(object):
    """Family anchor: to_proj = family → project transform; bmin/bmax = bbox (project coordinates) for the region."""
    def __init__(self, doc, to_proj, bmin, bmax, label):
        self.doc = doc
        self.to_proj = to_proj
        self.bmin = bmin
        self.bmax = bmax
        self.label = label


def anchor_from_instance(d, fi):
    bb = fi.get_BoundingBox(None)
    o = fi.GetTotalTransform().Origin
    if bb is None:
        bmin = bmax = o
    else:
        bmin, bmax = bb.Min, bb.Max
    return Anchor(d, fi.GetTotalTransform(), bmin, bmax, describe(d, fi))


def anchor_from_element(d, e):
    """Unrotated anchor: origin = bottom centre of the element bbox."""
    bb = e.get_BoundingBox(None)
    if bb is None:
        return None
    o = XYZ((bb.Min.X + bb.Max.X) / 2.0, (bb.Min.Y + bb.Max.Y) / 2.0, bb.Min.Z)
    return Anchor(d, Transform.CreateTranslation(o), bb.Min, bb.Max,
                  u"Element Id {} (not rotated)".format(eid_value(e.Id)))


def anchor_from_origin(d):
    o = XYZ(0, 0, 0)
    return Anchor(d, Transform.Identity, o, o, u"Project origin (0,0,0)")


def selected_candidate(cands):
    """Instance currently selected in the project (if it is of this family), else None."""
    for d, fi in cands:
        try:
            ids = UIDocument(d).Selection.GetElementIds()
            for i in ids:
                if eid_value(i) == eid_value(fi.Id):
                    return d, fi
        except Exception:
            pass
    return None


def describe(d, fi):
    o = fi.GetTotalTransform().Origin
    lvl = u""
    try:
        lv = d.GetElement(fi.LevelId)
        if lv is not None:
            lvl = u" · {}".format(lv.Name)
    except Exception:
        pass
    return u"{} · Id {}{} · ({:.0f}, {:.0f}, {:.0f}) mm".format(
        d.Title, eid_value(fi.Id), lvl, o.X * MM, o.Y * MM, o.Z * MM)


# ---------------------------------------------------------------- read solids
def _geo_opts():
    o = Options()
    o.DetailLevel = ViewDetailLevel.Fine
    o.ComputeReferences = False
    o.IncludeNonVisibleObjects = False
    return o


def _walk(geom, depth=0):
    if geom is None or depth > 4:
        return
    for obj in geom:
        if isinstance(obj, Solid):
            if obj.Faces.Size > 0 and obj.Volume > MIN_VOL:
                yield obj
        elif isinstance(obj, GeometryInstance):
            for s in _walk(obj.GetInstanceGeometry(), depth + 1):
                yield s
        elif isinstance(obj, GeometryElement):
            for s in _walk(obj, depth + 1):
                yield s


def _solids_of(e):
    out = []
    if e.GetType().Name == 'Group':
        for mid in e.GetMemberIds():
            m = e.Document.GetElement(mid)
            if m is not None:
                out.extend(_walk(m.get_Geometry(_geo_opts())))
    else:
        out.extend(_walk(e.get_Geometry(_geo_opts())))
    return out


def _box(outline):
    mn, mx = outline.MinimumPoint, outline.MaximumPoint
    p0 = XYZ(mn.X, mn.Y, mn.Z)
    p1 = XYZ(mx.X, mn.Y, mn.Z)
    p2 = XYZ(mx.X, mx.Y, mn.Z)
    p3 = XYZ(mn.X, mx.Y, mn.Z)
    loop = CurveLoop()
    for a, b in ((p0, p1), (p1, p2), (p2, p3), (p3, p0)):
        loop.Append(Line.CreateBound(a, b))
    loops = List[CurveLoop]()
    loops.Add(loop)
    return GeometryCreationUtilities.CreateExtrusionGeometry(loops, XYZ.BasisZ, mx.Z - mn.Z)


def _crop(solid, box):
    """Crop the solid to the region around the instance to keep it light. Boolean fails → keep the solid."""
    try:
        r = BooleanOperationsUtils.ExecuteBooleanOperation(solid, box, BooleanOperationsType.Intersect)
        if r is not None and r.Volume > MIN_VOL:
            return r
        return None
    except Exception:
        return solid


def _outline_in(outline, t):
    """Outline (project coordinates) → axis-aligned outline in the coordinate system of t."""
    mn, mx = outline.MinimumPoint, outline.MaximumPoint
    pts = [t.OfPoint(XYZ(x, y, z)) for x in (mn.X, mx.X) for y in (mn.Y, mx.Y) for z in (mn.Z, mx.Z)]
    return Outline(XYZ(min(p.X for p in pts), min(p.Y for p in pts), min(p.Z for p in pts)),
                   XYZ(max(p.X for p in pts), max(p.Y for p in pts), max(p.Z for p in pts)))


class Collected(object):
    def __init__(self):
        self.solids = []        # Solids already in family coordinates
        self.elements = 0
        self.truncated = False
        self.links = 0


def collect(anchor, margin_mm, include_links, max_elems, skip_id=None):
    """Model solids around the anchor, converted to family coordinates."""
    pdoc = anchor.doc
    m = margin_mm / MM
    region = Outline(XYZ(anchor.bmin.X - m, anchor.bmin.Y - m, anchor.bmin.Z - m),
                     XYZ(anchor.bmax.X + m, anchor.bmax.Y + m, anchor.bmax.Z + m))
    inv = anchor.to_proj.Inverse
    res = Collected()

    def scan(doc_, outline, to_fam, skip_id):
        flt = BoundingBoxIntersectsFilter(outline)
        box = _box(outline)
        n = 0
        col = FilteredElementCollector(doc_).WhereElementIsNotElementType().WherePasses(flt)
        for e in col:
            if n >= max_elems:
                res.truncated = True
                break
            cat = e.Category
            if cat is None or cat.CategoryType != CategoryType.Model:
                continue
            if isinstance(e, RevitLinkInstance):
                continue
            if skip_id is not None and eid_value(e.Id) == skip_id:
                continue
            got = False
            try:
                for s in _solids_of(e):
                    cs = _crop(s, box)
                    if cs is None:
                        continue
                    res.solids.append(SolidUtils.CreateTransformed(cs, to_fam))
                    got = True
            except Exception:
                continue
            if got:
                n += 1
                res.elements += 1

    scan(pdoc, region, inv, skip_id)

    if include_links:
        for li in FilteredElementCollector(pdoc).OfClass(RevitLinkInstance):
            ldoc = li.GetLinkDocument()
            if ldoc is None:
                continue
            lt = li.GetTotalTransform()
            scan(ldoc, _outline_in(region, lt.Inverse), inv.Multiply(lt), None)
            res.links += 1
    return res


# ---------------------------------------------------------------- ghost trong family
def _ensure_subcat(famdoc):
    parent = famdoc.OwnerFamily.FamilyCategory
    subs = parent.SubCategories
    if subs.Contains(SUBCAT):
        return subs.get_Item(SUBCAT)
    sc = famdoc.Settings.Categories.NewSubcategory(parent, SUBCAT)
    try:
        sc.LineColor = Color(230, 90, 40)
    except Exception:
        pass
    try:
        mid = Material.Create(famdoc, SUBCAT)
        mat = famdoc.GetElement(mid)
        mat.Color = Color(230, 120, 60)
        mat.Transparency = 70
        sc.Material = mat
    except Exception:
        pass
    return sc


def _build(famdoc, solids):
    sc = _ensure_subcat(famdoc)
    made, failed = 0, 0
    for s in solids:
        try:
            ffe = FreeFormElement.Create(famdoc, s)
            try:
                ffe.Subcategory = sc
            except Exception:
                pass
            made += 1
        except Exception:
            failed += 1
    return made, failed


def _overlay_ids(famdoc):
    ids = []
    for ffe in FilteredElementCollector(famdoc).OfClass(FreeFormElement):
        try:
            if ffe.Subcategory is not None and ffe.Subcategory.Name == SUBCAT:
                ids.append(ffe.Id)
        except Exception:
            pass
    return ids


def _clear(famdoc):
    ids = _overlay_ids(famdoc)
    if ids:
        famdoc.Delete(List[ElementId](ids))
    # also remove the subcategory + material to leave the family clean
    try:
        parent = famdoc.OwnerFamily.FamilyCategory
        if parent.SubCategories.Contains(SUBCAT):
            sc = parent.SubCategories.get_Item(SUBCAT)
            mat = sc.Material
            famdoc.Delete(sc.Id)
            if mat is not None:
                famdoc.Delete(mat.Id)
    except Exception:
        pass
    return len(ids)


def has_overlay(famdoc):
    return len(_overlay_ids(famdoc)) > 0


def clear_overlay(famdoc):
    ok, n = run_tx(famdoc, u"T2A Clear overlay", _clear, famdoc)
    return ok, n


def build_overlay(famdoc, solids):
    """Clear the old overlay, then rebuild. Returns (ok, made, failed)."""
    def _do():
        _clear(famdoc)
        return _build(famdoc, solids)
    ok, res = run_tx(famdoc, u"T2A Create overlay", _do)
    return ok, res[0], res[1]


# ---------------------------------------------------------------- pick overlay face → profile
class _OverlayFilter(ISelectionFilter):
    def AllowElement(self, e):
        try:
            return e.Subcategory is not None and e.Subcategory.Name == SUBCAT
        except Exception:
            return False

    def AllowReference(self, ref, pt):
        return True


def pick_face(uidoc):
    """Pick one planar face of a ghost solid. Esc → None. Non-planar face → raises ValueError."""
    try:
        ref = uidoc.Selection.PickObject(ObjectType.Face, _OverlayFilter(),
                                         u"Pick an overlay face as the profile (Esc to stop)")
    except OperationCanceledException:
        return None
    face = uidoc.Document.GetElement(ref).GetGeometryObjectFromReference(ref)
    if not isinstance(face, PlanarFace):
        raise ValueError(u"The picked face is not planar — pick a planar face (e.g. the end face of a beam or wall).")
    return face


def _loops_of(face):
    return [loop for loop in face.GetEdgesAsCurveLoops()]


def face_to_extrusion(famdoc, face, depth_mm, is_solid, inward):
    """Extrusion from the face boundary (outer loop + holes). inward=True: extrude against the normal (into the solid)."""
    def _do():
        plane = Plane.CreateByNormalAndOrigin(face.FaceNormal, face.Origin)
        sp = SketchPlane.Create(famdoc, plane)
        arr = CurveArrArray()
        for loop in _loops_of(face):
            ca = CurveArray()
            for c in loop:
                ca.Append(c)
            arr.Append(ca)
        d = depth_mm / MM
        return famdoc.FamilyCreate.NewExtrusion(is_solid, arr, sp, -d if inward else d)
    return run_tx(famdoc, u"T2A Face → Extrusion", _do)


def face_to_model_lines(famdoc, face):
    """Model Lines along the face boundary, on a sketch plane coincident with the face."""
    def _do():
        plane = Plane.CreateByNormalAndOrigin(face.FaceNormal, face.Origin)
        sp = SketchPlane.Create(famdoc, plane)
        n = 0
        for loop in _loops_of(face):
            for c in loop:
                famdoc.FamilyCreate.NewModelCurve(c, sp)
                n += 1
        return n
    return run_tx(famdoc, u"T2A Face → Model Lines", _do)
