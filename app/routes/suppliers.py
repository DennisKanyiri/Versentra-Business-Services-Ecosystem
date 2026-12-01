"""
UOMS · Suppliers module (Flask blueprint)
=========================================

Plug-and-play:
    from suppliers import suppliers_bp
    app.register_blueprint(suppliers_bp)          # serves /suppliers/ and /suppliers/api/...

Template:  templates/dashboard/partials/suppliers.html (injected into the dashboard shell)

Supplier rows are persisted in the core database and scoped to the signed-in organization.

Procurement integration: the Construction Procurement UI can link to ``/suppliers/<id>`` (set its
SUPPLIER_ROUTE to '/suppliers/:id'), and ``GET /suppliers/api/suppliers?per_page=100`` returns the fields
it needs (id, name, phone, email, payment_terms, preferred, materials[].material_id).
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone

from flask import Blueprint, Response, g, jsonify, redirect, render_template, request, session, url_for

from ..models.core.modules import Module
from ..models.core.organization_modules import OrganizationModule, ModuleSubscriptionStatus
from ..models.core.organizations import ManagementScope
from ..models.core.users import AccountStatus, User
from ..models import db
from ..security.workspace_permissions import has_workspace_permission
from ..models.core.suppliers import Supplier
from ..models.modules.construction.projects import ConstructionSite
from ..models.modules.construction.materials import SUGGESTED_MATERIALS
from ..models.modules.property.suggestions import PROPERTY_SUPPLIER_SUGGESTIONS

suppliers_bp = Blueprint("suppliers", __name__, url_prefix="/suppliers")


# ----------------------------------------------------------------------------------------------
# Reference data
# ----------------------------------------------------------------------------------------------
CATEGORIES = ["Materials", "Utilities", "Connectivity", "Maintenance services", "Property services",
              "Equipment hire", "Retail goods", "Professional services", "Other"]
STATUSES = {"active": "Active", "on_hold": "On hold", "inactive": "Inactive", "blacklisted": "Blacklisted"}
PAYMENT_TERMS = ["COD", "7 days", "14 days", "30 days", "60 days"]
UNITS = ["bag", "m³", "kg", "length", "piece", "sheet", "roll", "box", "bucket", "set", "unit", "day", "tonne", "litre"]
SORTABLE = {"name", "category", "status", "rating", "payment_terms", "total_spend", "city", "created_at", "module"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9 ()-]{7,20}$")


# ----------------------------------------------------------------------------------------------
# Access hooks - ADJUST to your UOMS auth / RBAC
# ----------------------------------------------------------------------------------------------
@suppliers_bp.before_request
def _guard():
    email = session.get("email")
    if not email:
        if "/api/" in request.path:
            return jsonify({"error": "Authentication is required."}), 401
        return redirect(url_for("home.home"))

    user = User.query.filter_by(email=email).first()
    if (
        not user
        or user.account_status != AccountStatus.ACTIVE
        or not user.organization_id
        or not user.organization
    ):
        session.clear()
        if "/api/" in request.path:
            return jsonify({"error": "An active organization account is required."}), 403
        return redirect(url_for("home.home"))

    links = OrganizationModule.query.filter_by(organization_id=user.organization_id).all()
    active_links = sorted(
        (link for link in links if link.status in (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)),
        key=lambda link: link.id,
    )
    active_ids = {link.module_id for link in active_links}
    if user.organization.management_scope == ManagementScope.SINGLE_DOMAIN:
        active_ids = {active_links[0].module_id} if active_links else set()
    modules = Module.query.filter(Module.id.in_(active_ids)).order_by(Module.name).all() if active_ids else []

    g.supplier_user = user
    g.supplier_organization_id = user.organization_id
    g.supplier_multi_domain = user.organization.management_scope == ManagementScope.MULTI_DOMAIN
    g.supplier_modules = [{"id": module.id, "name": module.name} for module in modules]
    g.supplier_module_ids = {module["id"] for module in g.supplier_modules}


def _permission_for_module(action: str, module_id: int) -> tuple[str, ...]:
    module = next(
        (item for item in getattr(g, "supplier_modules", ()) if item["id"] == module_id),
        None,
    )
    if module is None:
        return ()
    if "construction" in module["name"].casefold():
        return (
            ("construction.suppliers.view",)
            if action == "view"
            else ("construction.suppliers.manage",)
        )
    return {
        "view": ("people.view",),
        "create": ("people.create",),
        "edit": ("people.edit",),
        "delete": ("people.delete",),
        "status": ("people.edit",),
    }.get(action, ())


def _can(action: str, module_id: int | None = None) -> bool:
    user = getattr(g, "supplier_user", None)
    if user is None:
        return False
    modules = (
        [module_id]
        if module_id is not None
        else [module["id"] for module in getattr(g, "supplier_modules", ())]
    )
    if not modules and action == "view":
        return has_workspace_permission(user, "people.view")
    for candidate_module_id in modules:
        for code in _permission_for_module(action, candidate_module_id):
            if has_workspace_permission(
                user, code, module_id=candidate_module_id
            ):
                return True
    return False


def _require(action: str):
    if not _can(action):
        raise ApiError("You do not have permission to do that.", 403)


def _require_supplier(action: str, row: dict):
    associations = set(
        row.get("module_ids")
        or ([row.get("module_id")] if row.get("module_id") else [])
    )
    if not associations:
        organization_code = {
            "view": "people.view",
            "create": "people.create",
            "edit": "people.edit",
            "delete": "people.delete",
            "status": "people.edit",
        }.get(action)
        if organization_code and has_workspace_permission(
            g.supplier_user, organization_code
        ):
            return
        raise ApiError("You do not have permission to do that.", 403)
    if not all(_can(action, module_id) for module_id in associations):
        raise ApiError("You do not have permission to do that.", 403)


def _actor() -> str:
    user = getattr(g, "supplier_user", None)
    return getattr(user, "name", None) or getattr(user, "email", None) or "User"


# ----------------------------------------------------------------------------------------------
# Errors
# ----------------------------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, message, status=400, fields=None):
        super().__init__(message)
        self.message, self.status, self.fields = message, status, fields or {}


@suppliers_bp.errorhandler(ApiError)
def _api_error(err):
    return jsonify({"error": err.message, "fields": err.fields}), err.status


def _now():
    return datetime.now(timezone.utc)


def _iso(dt=None):
    return (dt or _now()).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------------------------
# Repository (swap this for the database)
# ----------------------------------------------------------------------------------------------
class SupplierRepo:
    """Repository interface for supplier records and their nested contacts/materials."""

    def all(self) -> list[dict]: raise NotImplementedError
    def get(self, sid: int) -> dict | None: raise NotImplementedError
    def insert(self, row: dict) -> dict: raise NotImplementedError   # must assign id + code
    def save(self, row: dict) -> dict: raise NotImplementedError
    def delete(self, sid: int) -> None: raise NotImplementedError
    def child_id(self) -> int: raise NotImplementedError              # id for new contacts/materials


def _copy(row):
    import copy
    return copy.deepcopy(row)


class SqlSupplierRepo(SupplierRepo):
    """SQL-backed repository. Every query is constrained to the active organization."""
    fields = ("name", "category", "status", "preferred", "email", "phone", "website", "address", "city", "country", "tax_pin", "payment_terms", "credit_limit", "currency", "rating", "on_time_rate", "orders_count", "total_spend", "monthly_spend", "notes", "contacts", "materials", "history", "module_id", "module_ids", "module_name")

    @staticmethod
    def _dict(s):
        return {"id": s.id, "organization_id": s.organization_id, "code": s.supplier_number,
                "name": s.business_name, "category": s.category, "status": (s.status or "Active").lower().replace(" ", "_"),
                "preferred": bool(s.preferred), "email": s.email or "", "phone": s.phone or "",
                "website": s.website or "", "address": s.address or "", "city": s.city or "",
                "country": s.country or "Kenya", "tax_pin": s.tax_pin or "", "payment_terms": s.payment_terms or "",
                "credit_limit": float(s.credit_limit or 0), "currency": s.currency or "KES", "rating": s.rating or 0,
                "on_time_rate": s.on_time_rate or 0, "orders_count": s.orders_count or 0,
                "total_spend": float(s.total_spend or 0), "monthly_spend": s.monthly_spend or [],
                "notes": s.notes or "", "contacts": s.contacts or [],
                "materials": s.materials or s.stocked_materials or [],
                "history": s.history or [], "module_id": s.module_id,
                "module_ids": s.module_ids or ([s.module_id] if s.module_id else []),
                "created_at": _iso(s.created_at.replace(tzinfo=timezone.utc)) if s.created_at else "",
                "updated_at": _iso(s.updated_at.replace(tzinfo=timezone.utc)) if s.updated_at else "",
                "module_name": ", ".join(m["name"] for m in g.supplier_modules if m["id"] in (s.module_ids or [s.module_id]))}

    def all(self):
        return [self._dict(s) for s in Supplier.query.filter_by(organization_id=g.supplier_organization_id).order_by(Supplier.business_name).all()]

    def get(self, sid):
        s = Supplier.query.filter_by(id=sid, organization_id=g.supplier_organization_id).first()
        return self._dict(s) if s else None

    def insert(self, row):
        s = Supplier(organization_id=g.supplier_organization_id, supplier_number="pending", business_name=row["name"])
        self._assign(s, row)
        db.session.add(s); db.session.flush()
        s.supplier_number = row.get("code") or f"SUP-{s.id:05d}"
        db.session.commit()
        return self._dict(s)

    def save(self, row):
        s = Supplier.query.filter_by(id=row["id"], organization_id=g.supplier_organization_id).first()
        if not s: raise ApiError("Supplier not found.", 404)
        self._assign(s, row)
        db.session.commit()
        return self._dict(s)

    def _assign(self, s, row):
        mapping = {"name": "business_name", "status": "status"}
        for key in self.fields:
            if key in row and key not in {"module_name", "history"}:
                setattr(s, mapping.get(key, key), row[key])
        if "materials" in row:
            s.stocked_materials = row["materials"] or []
        if "status" in row: s.status = {"on_hold": "On hold"}.get(row["status"], str(row["status"]).title())
        if "history" in row: s.history = row["history"]

    def delete(self, sid):
        s = Supplier.query.filter_by(id=sid, organization_id=g.supplier_organization_id).first()
        if s: db.session.delete(s); db.session.commit()

    def child_id(self):
        return int(datetime.utcnow().timestamp() * 1000)


repo: SupplierRepo = SqlSupplierRepo()


# ----------------------------------------------------------------------------------------------
# Validation helpers
# ----------------------------------------------------------------------------------------------
def _json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("The request body must be JSON.", 400)
    return data


def _s(v, n):
    return (v or "").strip()[:n] if isinstance(v, str) or v is None else str(v).strip()[:n]


def _num(v, field, lo=0, hi=None, integer=False, errors=None):
    try:
        n = float(v)
        if integer:
            n = int(n)
    except (TypeError, ValueError):
        errors[field] = "Enter a number."
        return None
    if n < lo or (hi is not None and n > hi):
        errors[field] = f"Must be between {lo} and {hi}." if hi is not None else f"Must be at least {lo}."
        return None
    return n


def _validate_supplier(d: dict, existing: dict | None = None) -> dict:
    """Returns the cleaned fields present in `d`. Raises ApiError with per-field messages."""
    err, out = {}, {}
    full = existing is None
    if full or "name" in d:
        name = _s(d.get("name"), 120)
        if len(name) < 2:
            err["name"] = "Enter the supplier name."
        elif any(r["name"].lower() == name.lower() and (not existing or r["id"] != existing["id"]) for r in repo.all()):
            err["name"] = "A supplier with this name already exists."
        out["name"] = name
    if "category" in d or full:
        out["category"] = d.get("category") or "Other"
        if out["category"] not in CATEGORIES:
            err["category"] = "Choose a category."
    if "status" in d and not existing:
        out["status"] = d["status"]
        if out["status"] not in STATUSES:
            err["status"] = "Choose a status."
    if full and "status" not in d:
        out["status"] = "active"
    if "email" in d:
        out["email"] = _s(d["email"], 160).lower()
        if out["email"] and not EMAIL_RE.match(out["email"]):
            err["email"] = "Enter a valid email address."
    if "phone" in d:
        out["phone"] = _s(d["phone"], 30)
        if out["phone"] and not PHONE_RE.match(out["phone"]):
            err["phone"] = "Enter a valid phone number."
    if full and not (out.get("email") or out.get("phone")):
        err["phone"] = "Provide at least a phone number or an email address."
    for k, n in (("website", 160), ("address", 200), ("city", 80), ("country", 60), ("notes", 2000), ("tax_pin", 20)):
        if k in d:
            out[k] = _s(d[k], n).upper() if k == "tax_pin" else _s(d[k], n)
    if "payment_terms" in d:
        out["payment_terms"] = d["payment_terms"]
        if out["payment_terms"] not in PAYMENT_TERMS:
            err["payment_terms"] = "Choose payment terms."
    if "credit_limit" in d:
        out["credit_limit"] = _num(d["credit_limit"] or 0, "credit_limit", 0, errors=err)
    if "rating" in d:
        out["rating"] = _num(d["rating"], "rating", 0, 5, errors=err)
    if "preferred" in d:
        out["preferred"] = bool(d["preferred"])
    if "module_id" in d or "module_ids" in d or full:
        modules = g.supplier_modules
        if not modules:
            err["module_id"] = "Your organization has no active modules for suppliers."
        elif not g.supplier_multi_domain:
            out["module_id"] = modules[0]["id"]
            out["module_ids"] = [modules[0]["id"]]
            out["module_name"] = modules[0]["name"]
        else:
            raw_ids = d.get("module_ids")
            if not isinstance(raw_ids, list):
                raw_ids = [d.get("module_id")]
            try:
                module_ids = list(dict.fromkeys(int(value) for value in raw_ids if value not in (None, "")))
            except (TypeError, ValueError):
                module_ids = []
            selected = [module for module in modules if module["id"] in module_ids]
            if not selected or len(selected) != len(module_ids):
                err["module_id"] = "Choose an enabled module."
            else:
                out["module_id"] = selected[0]["id"]
                out["module_ids"] = [module["id"] for module in selected]
                out["module_name"] = ", ".join(module["name"] for module in selected)
    if err:
        raise ApiError("Please correct the highlighted fields.", 422, err)
    return out


def _note(row, event):
    row.setdefault("history", []).append({"at": _iso(), "event": event, "by": _actor()})


def _get_or_404(sid):
    row = repo.get(sid)
    if not row or not _supplier_in_scope(row):
        raise ApiError("Supplier not found.", 404)
    return row


def _supplier_in_scope(row):
    associations = set(row.get("module_ids") or ([row.get("module_id")] if row.get("module_id") else []))
    if not associations:
        return has_workspace_permission(g.supplier_user, "people.view")
    return any(
        _can("view", module_id)
        for module_id in associations & g.supplier_module_ids
    )


def _list_view(row):
    """Lighter shape for tables."""
    primary = next((c for c in row["contacts"] if c.get("primary")), row["contacts"][0] if row["contacts"] else None)
    keep = ("id", "code", "name", "category", "status", "preferred", "email", "phone", "city", "payment_terms",
            "module_id", "module_name",
            "rating", "on_time_rate", "orders_count", "total_spend", "created_at")
    out = {k: row.get(k) for k in keep}
    out["primary_contact"] = primary["name"] if primary else ""
    out["material_count"] = len(row["materials"])
    return out


def _procurement_shape(row):
    """What the Procurement screen reads (kept alongside the table shape)."""
    return {"phone": row["phone"], "email": row["email"],
            "materials": [{"material_id": m.get("material_id"), "name": m["name"]} for m in row["materials"]]}


# ----------------------------------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------------------------------
def _construction_site_context():
    site_key = request.args.get("construction_site", "").strip()
    if not site_key:
        return None
    site = ConstructionSite.query.filter(
        ConstructionSite.organization_id == g.supplier_organization_id,
        ConstructionSite.archived_at.is_(None),
        (ConstructionSite.id == (int(site_key) if site_key.isdigit() else -1)) |
        (ConstructionSite.public_id == site_key),
    ).first()
    if not site:
        from flask import abort
        abort(404)
    module = Module.query.filter_by(name="Construction").first()
    if not module or module.id not in g.supplier_module_ids:
        from flask import abort
        abort(403)
    return {"id": site.public_id, "name": site.name, "module_id": module.id if module else ""}


@suppliers_bp.get("/")
def index():
    _require("view")
    construction_site = _construction_site_context()
    return render_template("dashboard/partials/suppliers.html", open_id=None,
                           perms={k: _can(k) for k in ("create", "edit", "delete", "status")},
                           modules=g.supplier_modules, multi_domain=g.supplier_multi_domain,
                           construction_site=construction_site,
                           user_handoff=request.args.get("user_handoff") == "1")


@suppliers_bp.get("/<int:supplier_id>")
def detail_page(supplier_id):
    """Deep link target (e.g. from Construction Procurement). Opens the same page with the detail panel."""
    _require("view")
    _get_or_404(supplier_id)
    construction_site = _construction_site_context()
    return render_template("dashboard/partials/suppliers.html", open_id=supplier_id,
                           perms={k: _can(k) for k in ("create", "edit", "delete", "status")},
                           modules=g.supplier_modules, multi_domain=g.supplier_multi_domain,
                           construction_site=construction_site, user_handoff=False)


# ----------------------------------------------------------------------------------------------
# API
# ----------------------------------------------------------------------------------------------
@suppliers_bp.get("/api/meta")
def api_meta():
    suggestions = {}
    for module in g.supplier_modules:
        name = module["name"].lower()
        if "construction" in name:
            suggestions[str(module["id"])] = {"kind": "materials", "items": list(SUGGESTED_MATERIALS)}
        elif "property" in name:
            suggestions[str(module["id"])] = {"kind": "services_and_supplies", "items": list(PROPERTY_SUPPLIER_SUGGESTIONS)}
        else:
            suggestions[str(module["id"])] = {"kind": "supplies", "items": []}
    return jsonify({"categories": CATEGORIES, "statuses": STATUSES, "payment_terms": PAYMENT_TERMS, "units": UNITS,
                    "modules": g.supplier_modules, "multi_domain": g.supplier_multi_domain,
                    "suggestions_by_module": suggestions})


def _filtered(args):
    rows = [row for row in repo.all() if _supplier_in_scope(row)]
    if args.get("module_id"):
        try:
            module_id = int(args["module_id"])
        except ValueError:
            raise ApiError("Choose a valid module filter.", 400)
        if module_id not in g.supplier_module_ids:
            raise ApiError("Choose an enabled module.", 400)
        rows = [row for row in rows if not (row.get("module_ids") or row.get("module_id")) or module_id in (row.get("module_ids") or [row.get("module_id")])]
    q = (args.get("q") or "").strip().lower()
    if q:
        def hit(r):
            hay = " ".join([r["name"], r["code"], r["city"], r["email"], r["phone"], r["category"], r["tax_pin"]] +
                           [c["name"] for c in r["contacts"]] + [m["name"] for m in r["materials"]]).lower()
            return q in hay
        rows = [r for r in rows if hit(r)]
    if args.get("status"):
        rows = [r for r in rows if r["status"] == args["status"]]
    if args.get("category"):
        rows = [r for r in rows if r["category"] == args["category"]]
    if args.get("preferred") in ("1", "true"):
        rows = [r for r in rows if r["preferred"]]
    sort = args.get("sort") if args.get("sort") in SORTABLE else "name"
    sort_field = "module_name" if sort == "module" else sort
    rows.sort(key=lambda r: (str(r.get(sort_field, "")).lower() if isinstance(r.get(sort_field), str) else (r.get(sort_field) or 0)),
              reverse=args.get("dir") == "desc")
    return rows


@suppliers_bp.get("/api/suppliers")
def api_list():
    _require("view")
    rows = _filtered(request.args)
    try:
        per = min(max(int(request.args.get("per_page", 10)), 1), 100)
        page = max(int(request.args.get("page", 1)), 1)
    except ValueError:
        raise ApiError("Invalid paging values.", 400)
    total = len(rows)
    pages = max((total + per - 1) // per, 1)
    page = min(page, pages)
    items = [{**_list_view(r), **_procurement_shape(r)} for r in rows[(page - 1) * per: page * per]]
    return jsonify({"items": items, "total": total, "page": page, "pages": pages, "per_page": per})


@suppliers_bp.get("/api/suppliers/export.csv")
def api_export():
    _require("view")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Code", "Name", "Module", "Category", "Status", "Preferred", "City", "Phone", "Email", "Payment terms",
                "Credit limit", "Rating", "On-time %", "Orders", "Total spend"])
    for r in _filtered(request.args):
        w.writerow([r["code"], r["name"], r["module_name"], r["category"], STATUSES[r["status"]], "Yes" if r["preferred"] else "No", r["city"],
                    r["phone"], r["email"], r["payment_terms"], r["credit_limit"], r["rating"], r["on_time_rate"],
                    r["orders_count"], r["total_spend"]])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=suppliers.csv"})


@suppliers_bp.post("/api/suppliers")
def api_create():
    _require("create")
    d = _json()
    clean = _validate_supplier(d)
    if not all(_can("create", module_id) for module_id in clean["module_ids"]):
        raise ApiError("You do not have permission to create suppliers in that module.", 403)
    now = _iso()
    row = {"organization_id": g.supplier_organization_id, "category": "Other", "preferred": False, "email": "", "phone": "", "website": "", "address": "", "city": "",
           "country": "Kenya", "tax_pin": "", "payment_terms": "30 days", "credit_limit": 0, "currency": "KES",
           "rating": 0, "on_time_rate": 0, "orders_count": 0, "total_spend": 0, "monthly_spend": [0] * 6, "notes": "",
           "contacts": [], "materials": [], "created_at": now, "updated_at": now, "history": [], **clean}
    _note(row, "Supplier created")
    return jsonify({"supplier": repo.insert(row)}), 201


@suppliers_bp.get("/api/suppliers/<int:sid>")
def api_get(sid):
    _require("view")
    return jsonify({"supplier": _get_or_404(sid)})


@suppliers_bp.route("/api/suppliers/<int:sid>", methods=["PUT", "PATCH"])
def api_update(sid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    clean = _validate_supplier(_json(), existing=row)
    target_module_ids = clean.get("module_ids")
    if target_module_ids is None:
        target_module_ids = row.get("module_ids") or (
            [row["module_id"]] if row.get("module_id") else []
        )
    if target_module_ids and not all(
        _can("edit", module_id) for module_id in target_module_ids
    ):
        raise ApiError("You do not have permission to assign this supplier to that module.", 403)
    changes = [k for k, v in clean.items() if row.get(k) != v]
    if not changes:
        return jsonify({"supplier": row})
    row.update(clean)
    labels = {"rating": f"Rating set to {row['rating']}", "preferred": "Marked as preferred" if row["preferred"] else "Removed from preferred"}
    _note(row, "; ".join(labels.get(k, f"{k.replace('_', ' ').capitalize()} updated") for k in changes))
    return jsonify({"supplier": repo.save(row)})


@suppliers_bp.post("/api/suppliers/<int:sid>/status")
def api_status(sid):
    row = _get_or_404(sid)
    _require_supplier("status", row)
    d = _json()
    new, reason = d.get("status"), _s(d.get("reason"), 500)
    if new not in STATUSES:
        raise ApiError("Choose a valid status.", 422, {"status": "Invalid status."})
    if new in ("on_hold", "blacklisted") and not reason:
        raise ApiError("A reason is required.", 422, {"reason": "Tell the team why."})
    if new == row["status"]:
        raise ApiError("The supplier already has that status.", 409)
    row["status"] = new
    _note(row, f"Status changed to {STATUSES[new]}" + (f": {reason}" if reason else ""))
    return jsonify({"supplier": repo.save(row)})


@suppliers_bp.delete("/api/suppliers/<int:sid>")
def api_delete(sid):
    row = _get_or_404(sid)
    _require_supplier("delete", row)
    if row["orders_count"] > 0:
        raise ApiError("This supplier has order history and cannot be deleted. Set it to inactive instead.", 409)
    repo.delete(sid)
    return jsonify({"deleted": sid})


# ---- contacts -------------------------------------------------------------------------------
def _clean_contact(d):
    err, out = {}, {"name": _s(d.get("name"), 100), "role": _s(d.get("role"), 80),
                    "email": _s(d.get("email"), 160).lower(), "phone": _s(d.get("phone"), 30), "primary": bool(d.get("primary"))}
    if len(out["name"]) < 2:
        err["name"] = "Enter the contact's name."
    if out["email"] and not EMAIL_RE.match(out["email"]):
        err["email"] = "Enter a valid email address."
    if out["phone"] and not PHONE_RE.match(out["phone"]):
        err["phone"] = "Enter a valid phone number."
    if not out["email"] and not out["phone"] and not err:
        err["phone"] = "Provide a phone number or an email address."
    if err:
        raise ApiError("Please correct the highlighted fields.", 422, err)
    return out


def _set_primary(row, cid):
    for c in row["contacts"]:
        c["primary"] = c["id"] == cid


@suppliers_bp.post("/api/suppliers/<int:sid>/contacts")
def api_contact_add(sid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    c = {"id": repo.child_id(), **_clean_contact(_json())}
    row["contacts"].append(c)
    if c["primary"] or len(row["contacts"]) == 1:
        _set_primary(row, c["id"])
    _note(row, f"Contact added: {c['name']}")
    return jsonify({"supplier": repo.save(row)}), 201


@suppliers_bp.route("/api/suppliers/<int:sid>/contacts/<int:cid>", methods=["PUT", "PATCH"])
def api_contact_update(sid, cid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    c = next((x for x in row["contacts"] if x["id"] == cid), None)
    if not c:
        raise ApiError("Contact not found.", 404)
    new = _clean_contact({**c, **_json()})
    c.update(new)
    if c["primary"]:
        _set_primary(row, cid)
    elif not any(x["primary"] for x in row["contacts"]):
        _set_primary(row, row["contacts"][0]["id"])
    _note(row, f"Contact updated: {c['name']}")
    return jsonify({"supplier": repo.save(row)})


@suppliers_bp.delete("/api/suppliers/<int:sid>/contacts/<int:cid>")
def api_contact_delete(sid, cid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    c = next((x for x in row["contacts"] if x["id"] == cid), None)
    if not c:
        raise ApiError("Contact not found.", 404)
    row["contacts"].remove(c)
    if row["contacts"] and not any(x["primary"] for x in row["contacts"]):
        row["contacts"][0]["primary"] = True
    _note(row, f"Contact removed: {c['name']}")
    return jsonify({"supplier": repo.save(row)})


# ---- materials supplied ----------------------------------------------------------------------
def _clean_material(d):
    err = {}
    out = {"name": _s(d.get("name"), 120), "unit": _s(d.get("unit"), 20) or "unit",
           "material_id": d.get("material_id") if isinstance(d.get("material_id"), int) else None}
    if len(out["name"]) < 2:
        err["name"] = "Enter the material name."
    out["unit_price"] = _num(d.get("unit_price", 0) if d.get("unit_price") not in ("", None) else 0, "unit_price", 0, errors=err)
    out["lead_time_days"] = _num(d.get("lead_time_days", 0) if d.get("lead_time_days") not in ("", None) else 0,
                                 "lead_time_days", 0, 365, integer=True, errors=err)
    if err:
        raise ApiError("Please correct the highlighted fields.", 422, err)
    return out


@suppliers_bp.post("/api/suppliers/<int:sid>/materials")
def api_material_add(sid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    m = {"id": repo.child_id(), **_clean_material(_json())}
    if any(x["name"].lower() == m["name"].lower() for x in row["materials"]):
        raise ApiError("This material is already on the supplier's list.", 422, {"name": "Already listed."})
    row["materials"].append(m)
    _note(row, f"Material added: {m['name']}")
    return jsonify({"supplier": repo.save(row)}), 201


@suppliers_bp.route("/api/suppliers/<int:sid>/materials/<int:mid>", methods=["PUT", "PATCH"])
def api_material_update(sid, mid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    m = next((x for x in row["materials"] if x["id"] == mid), None)
    if not m:
        raise ApiError("Material not found.", 404)
    m.update(_clean_material({**m, **_json()}))
    _note(row, f"Material updated: {m['name']}")
    return jsonify({"supplier": repo.save(row)})


@suppliers_bp.delete("/api/suppliers/<int:sid>/materials/<int:mid>")
def api_material_delete(sid, mid):
    row = _get_or_404(sid)
    _require_supplier("edit", row)
    m = next((x for x in row["materials"] if x["id"] == mid), None)
    if not m:
        raise ApiError("Material not found.", 404)
    row["materials"].remove(m)
    _note(row, f"Material removed: {m['name']}")
    return jsonify({"supplier": repo.save(row)})


# ----------------------------------------------------------------------------------------------
