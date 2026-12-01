"""
Construction module — Flask blueprint.

Mounted at /construction. Site projects and site-scoped operational records
are persisted in the SQLAlchemy database and scoped to the signed-in user's
organization. Uploaded files are kept under the application's construction
upload directory.

Register in your app factory:

    from construction_routes import construction_bp
    app.register_blueprint(construction_bp)

The blueprint requires a signed-in organization user. Fine-grained role and
site-assignment permission checks still need to be wired to the UOMS RBAC
tables before this module is suitable for deployment.
"""
from __future__ import annotations
import os
import shutil
import uuid
import math
from datetime import datetime, date, timedelta, timezone 

from sqlalchemy.orm.attributes import flag_modified

from flask import Blueprint, g, jsonify, render_template, request, current_app, session, url_for, send_from_directory
from werkzeug.utils import secure_filename
from ..models import db
from ..models.core.users import AccountStatus, User
from ..models.core.employees import Employee
from ..models.core.modules import Module
from ..models.core.organization_modules import (
    ModuleSubscriptionStatus,
    OrganizationModule,
)
from ..models.modules.construction.projects import ConstructionSite, ConstructionRecord, ConstructionActivityState
from ..models.core.suppliers import Supplier
from ..models.core.permission_overrides import PermissionOverride
from ..models.modules.construction.procurement import ConstructionMaterial, ConstructionProcurementRecord
from ..models.modules.construction.materials import SUGGESTED_MATERIALS
from ..models.modules.construction.material_transactions import ConstructionResourceTransaction
from ..security.workspace_permissions import has_workspace_permission

# template_folder + static_folder make this a fully self-contained module:
#   construction/
#     construction_routes.py
#     templates/construction.html
#     static/construction.css
#     static/construction.js
# Drop the whole folder into your app and register the blueprint — no
# app-wide template or static path config needed.
#
# static_url_path="/static" (combined with url_prefix="/construction")
# means assets are served at /construction/static/<filename>, under the
# endpoint name "construction.static" — distinct from any other module's
# own "<module>.static" endpoint (e.g. "dashboard.static"), so there's no
# collision between modules that each ship their own CSS/JS.
construction_bp = Blueprint("construction", __name__, url_prefix="/construction", template_folder="../templates/construction", static_folder="../static/Construction", static_url_path="/static")


@construction_bp.before_request
def load_construction_identity():
    if request.endpoint == "construction.static":
        return None
    email = session.get("email")
    if not email:
        return err("Sign in to access Construction.", status=401)
    user = User.query.filter_by(email=email).first()
    if (
        user is None
        or user.organization_id is None
        or user.account_status != AccountStatus.ACTIVE
    ):
        session.clear()
        return err("An active organization user is required.", status=403)
    construction_module = Module.query.filter_by(name="Construction").first()
    if construction_module is None:
        return err("Construction is not available.", status=404)
    enrollment = OrganizationModule.query.filter_by(
        organization_id=user.organization_id,
        module_id=construction_module.id,
    ).first()
    if (
        enrollment is None
        or enrollment.status
        not in (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
        or (
            enrollment.expires_at is not None
            and enrollment.expires_at <= datetime.utcnow()
        )
    ):
        return err("Construction is not enabled for this organization.", status=403)
    g.construction_user = user
    g.construction_organization_id = user.organization_id
    g.construction_module_id = construction_module.id

    endpoint = (request.endpoint or "").rsplit(".", 1)[-1]
    view_args = request.view_args or {}
    site_id = view_args.get("site_id")
    site = _site_query(site_id).first() if site_id else None
    if site_id and site is None:
        try:
            numeric_site_id = int(site_id)
        except (TypeError, ValueError):
            numeric_site_id = None
        if numeric_site_id is not None:
            site_query = ConstructionSite.query.filter_by(
                id=numeric_site_id,
                organization_id=user.organization_id,
            )
            if endpoint not in {"api_restore_site", "api_permanently_delete_site"}:
                site_query = site_query.filter_by(archived_at=None)
            site = site_query.first()
        if site is None and endpoint in {
            "api_restore_site",
            "api_permanently_delete_site",
        }:
            site = ConstructionSite.query.filter_by(
                public_id=site_id,
                organization_id=user.organization_id,
            ).first()
    if site_id and site is None and endpoint not in {
        "api_restore_site",
        "api_permanently_delete_site",
    }:
        return err("Site not found.", status=404)

    site_view_codes = ("construction.projects.view", "construction.sites.view")
    site_edit_codes = ("construction.projects.edit", "construction.sites.manage")
    required_codes = None
    if endpoint in {
        "module_overview",
        "api_overview",
        "api_role_hierarchy",
        "api_list_sites",
        "api_activities",
        "api_alerts",
    }:
        sites = ConstructionSite.query.filter_by(
            organization_id=user.organization_id,
        ).all()
        has_module_view = any(
            has_workspace_permission(
                user,
                code,
                module_id=construction_module.id,
            )
            for code in site_view_codes
        )
        has_module_create = any(
            has_workspace_permission(
                user,
                code,
                module_id=construction_module.id,
            )
            for code in ("construction.projects.create", "construction.sites.create")
        )
        if not has_module_view and not has_module_create and not any(
            _construction_site_permission(user, row, site_view_codes)
            for row in sites
        ):
            return err("You do not have permission to access Construction sites.", status=403)
    elif endpoint in {"site_detail_page", "api_get_site", "api_site_workers",
                      "api_site_progress", "api_site_activities", "api_site_alerts",
                      "api_list_documents", "api_download_document"}:
        required_codes = site_view_codes
    elif endpoint == "api_site_finance":
        required_codes = ("finance.view",)
    elif endpoint == "api_site_materials":
        required_codes = ("construction.materials.view",)
    elif endpoint == "api_create_site":
        required_codes = ("construction.projects.create", "construction.sites.create")
    elif endpoint in {"api_configure_site", "api_update_site", "api_update_project_profile",
                      "api_restore_site", "api_add_progress_entry",
                      "api_delete_document", "api_upload_documents"}:
        required_codes = site_edit_codes
    elif endpoint == "api_site_planning":
        required_codes = site_view_codes if request.method == "GET" else site_edit_codes
    elif endpoint in {"api_delete_site", "api_permanently_delete_site"}:
        required_codes = ("construction.projects.delete",)
    elif endpoint == "api_site_records":
        record_type = view_args.get("record_type")
        if request.method == "GET":
            required_codes = (
                ("construction.tasks.view",)
                if record_type == "tasks"
                else ("finance.view",)
                if record_type in {"expenses", "purchase-orders"}
                else ("construction.materials.view",)
                if record_type in {"materials", "material-requests", "resource-requests"}
                else site_view_codes
            )
        elif record_type in {"material-requests", "resource-requests"}:
            required_codes = ("construction.resources.request",)
        elif record_type in {"expenses", "purchase-orders"}:
            required_codes = ("finance.create",)
        elif record_type == "tasks":
            required_codes = ("construction.tasks.create",)
        else:
            required_codes = site_edit_codes
    elif endpoint == "api_site_record":
        record_type = view_args.get("record_type")
        if record_type == "tasks":
            required_codes = (
                ("construction.tasks.delete",)
                if request.method == "DELETE"
                else ("construction.tasks.edit",)
            )
        elif record_type == "resource-requests":
            required_codes = None
        elif record_type in {"expenses", "purchase-orders"}:
            required_codes = (
                ("finance.delete",)
                if request.method == "DELETE"
                else ("finance.edit",)
            )
        elif record_type == "material-requests":
            required_codes = ("construction.resources.request",)
        elif record_type == "materials":
            required_codes = ("construction.materials.view",)
        else:
            required_codes = site_edit_codes
    elif endpoint.startswith("procurement_"):
        required_codes = site_view_codes if request.method == "GET" else site_edit_codes
    elif endpoint == "api_clear_activities":
        required_codes = site_edit_codes

    if endpoint in {
        "construction_resources",
        "construction_resource_material_create",
        "construction_resource_request_create",
        "construction_resource_request_update",
        "construction_resource_transaction_create",
        "construction_resource_equipment_create",
        "construction_resource_equipment_assignment",
    }:
        required_codes = None

    if required_codes:
        module_id = construction_module.id
        allowed = any(
            has_workspace_permission(
                user,
                code,
                module_id=module_id,
                resource_type="site" if site is not None else None,
                resource_id=site.id if site is not None else None,
            )
            for code in required_codes
        )
        if not allowed:
            return err("You do not have permission to access this Construction resource.", status=403)

    if request.path.startswith("/construction/api/sites/") and "/procurement" in request.path:
        site_id = request.path.split("/")[4]
        site = _site_query(site_id).first()
        if site is None:
            try:
                numeric_site_id = int(site_id)
            except (TypeError, ValueError):
                numeric_site_id = None
            if numeric_site_id is not None:
                site = ConstructionSite.query.filter_by(
                    id=numeric_site_id, organization_id=user.organization_id, archived_at=None
                ).first()
        if not site:
            return err("Site not found.", status=404)
    return None

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

ALLOWED_EXTENSIONS = {
    "pdf", "doc", "docx", "xls", "xlsx", "png", "jpg", "jpeg", "webp", "gif", "bmp",
    "dwg", "dxf", "txt", "csv",
}
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25MB per file
UPLOAD_SUBDIR = os.path.join("uploads", "construction")

STATUS_LABELS = {
    "planning": "Planning",
    "active": "Active",
    "suspended": "Suspended",
    "completed": "Completed",
    "cancelled": "Cancelled",
}

STATUS_LABELS["archived"] = "Archived"

RECORD_TYPES = {
    "phases", "tasks", "daily-logs", "material-requests", "purchase-orders",
    "deliveries", "contractors", "workers", "materials", "equipment", "maintenance", "expenses",
    "change-orders", "issues", "risks", "safety-incidents", "inspections",
    "defects", "documents", "photos", "progress", "handover-items", "milestones", "annotations", "resource-requests",
}
FLOOR_WORK_TEMPLATE = (
    ("Walling and enclosure", ("External walling", "Internal partitions", "Lintels and ring beam")),
    ("Building services", ("Electrical first fix", "Plumbing first fix", "Mechanical and other services")),
    ("Finishes", (
        "Plastering", "Screeding", "Flooring and tiling", "Ceiling",
        "Doors and windows", "Electrical and plumbing second fix", "Painting",
    )),
)
RECORD_STATUSES = {
    "open", "draft", "planned", "not_started", "in_progress", "blocked", "submitted",
    "approved", "rejected", "ordered", "partially_delivered", "delivered", "completed",
    "cancelled", "resolved", "closed", "uploaded", "pending", "paid", "overdue",
    "accepted", "under_review", "deferred", "recorded", "available", "assigned", "at_risk",
}

ROLE_HIERARCHY_EXAMPLE = [
    # Configurable per organization — this is sample data only, exactly as
    # the brief describes: "The role hierarchy should be configurable
    # rather than hard-coded." Real config would live in its own table.
    {"id": "owner", "label": "Owner / Contractor", "level": 0},
    {"id": "engineer", "label": "Engineer", "level": 1},
    {"id": "site_manager", "label": "Site Manager", "level": 2},
    {"id": "foreman", "label": "Foreman", "level": 3},
    {"id": "storekeeper", "label": "Storekeeper", "level": 3},
    {"id": "worker", "label": "Worker", "level": 4},
]


# ---------------------------------------------------------------------------
# Operational records and uploaded document metadata are stored in SQLAlchemy.


# DATA ACCESS
# ---------------------------------------------------------------------------

def _site_dict(row):
    worker_count = ConstructionRecord.query.filter_by(
        organization_id=row.organization_id,
        site_id=row.id,
        record_type="workers",
    ).count()
    return {
        "id": row.public_id,
        "project_code": row.project_code,
        "name": row.name,
        "client": row.client or "",
        "project_type": row.project_type,
        "description": row.description or "",
        "status": row.status,
        "manager": row.manager or "",
        "location": row.location,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "start_date": row.start_date.isoformat() if row.start_date else "",
        "expected_completion": row.expected_completion.isoformat() if row.expected_completion else "",
        "actual_start_date": row.actual_start_date.isoformat() if row.actual_start_date else "",
        "actual_completion": row.actual_completion.isoformat() if row.actual_completion else "",
        "progress": row.progress,
        "current_phase": row.current_phase or "Not set",
        "workers": worker_count,
        "contract_value": row.contract_value,
        "budget": row.budget,
        "contingency": row.contingency,
        "budget_currency": row.budget_currency,
        "payment_terms": row.payment_terms or "",
        "client_contact": row.client_contact or "",
        "supervisor": row.supervisor or "",
        "foreman_employee_id": row.foreman_employee_id,
        "is_configured": bool(row.is_configured),
        "archived": row.archived_at is not None,
        "notes": row.notes or "",
        "activities_progress": [],
        "created_at": row.created_at.isoformat() + "Z",
    }


def _site_query(site_id=None):
    query = ConstructionSite.query.filter_by(
        organization_id=g.construction_organization_id,
        archived_at=None,
    )
    return query.filter_by(public_id=site_id) if site_id else query


def _sync_generated_structural_activities(site_row, setup):
    """Keep baseline structural activities aligned with the configured floor count.

    Only tasks still carrying the baseline-generated description are adjusted;
    manually created or rewritten activities are left intact.
    """
    if setup.get("floors") in (None, ""):
        return
    try:
        floors = int(setup.get("floors") or 1)
    except (TypeError, ValueError):
        return
    if not 1 <= floors <= 40 or str(setup.get("project_type") or site_row.project_type).lower() == "infrastructure":
        return
    phase = ConstructionRecord.query.filter_by(
        organization_id=site_row.organization_id, site_id=site_row.id,
        record_type="phases", title="Structural works",
    ).first()
    if not phase:
        return

    structural_tasks = ConstructionRecord.query.filter_by(
        organization_id=site_row.organization_id, site_id=site_row.id,
        record_type="tasks",
    ).all()
    structural_tasks = [
        task for task in structural_tasks
        if (task.payload or {}).get("phase_id") == phase.public_id
    ]
    generated_tasks = [
        task for task in structural_tasks
        if (task.payload or {}).get("description") == "Baseline activity for Structural works."
    ]
    floor_groups = [
        task for task in structural_tasks
        if (task.payload or {}).get("template_node") == "floor"
    ]
    if floor_groups:
        rows_by_id = {task.public_id: task for task in structural_tasks}
        deleted_task_ids = set()
        groups_by_floor = {
            int((task.payload or {}).get("floor_number")): task
            for task in floor_groups
            if str((task.payload or {}).get("floor_number", "")).isdigit()
        }
        for floor_number, group in groups_by_floor.items():
            payload = dict(group.payload or {})
            if group.title == _floor_label(floor_number) or payload.get("template_title") == group.title:
                group.title = _floor_label(floor_number)
            payload["order"] = floor_number - 1
            payload["template_title"] = _floor_label(floor_number)
            group.payload = payload
        for floor_number, group in groups_by_floor.items():
            if floor_number <= floors:
                continue
            pending = [group.public_id]
            deleted = set()
            while pending:
                parent_id = pending.pop()
                if parent_id in deleted:
                    continue
                deleted.add(parent_id)
                pending.extend(
                    task.public_id for task in structural_tasks
                    if (task.payload or {}).get("parent_id") == parent_id
                )
            for task_id in deleted:
                if task_id in rows_by_id:
                    db.session.delete(rows_by_id[task_id])
                    deleted_task_ids.add(task_id)

        floor_activity_rows = [
            task for task in structural_tasks
            if task.public_id not in deleted_task_ids
            and (task.payload or {}).get("template_node") == "activity"
        ]
        removed_phase_ids = set()
        if floor_activity_rows:
            legacy_phase_titles = {
                category: {activity for activity in activities}
                for category, activities in FLOOR_WORK_TEMPLATE
            }
            repeated_phases = ConstructionRecord.query.filter(
                ConstructionRecord.organization_id == site_row.organization_id,
                ConstructionRecord.site_id == site_row.id,
                ConstructionRecord.record_type == "phases",
                ConstructionRecord.title.in_(legacy_phase_titles),
            ).all()
            for repeated_phase in repeated_phases:
                phase_payload = repeated_phase.payload or {}
                if set(phase_payload) - {"order", "progress"}:
                    continue
                phase_tasks = [
                    task for task in ConstructionRecord.query.filter_by(
                        organization_id=site_row.organization_id,
                        site_id=site_row.id,
                        record_type="tasks",
                    ).all()
                    if (task.payload or {}).get("phase_id") == repeated_phase.public_id
                ]
                if not phase_tasks or any(
                    (task.payload or {}).get("description")
                    != "Baseline activity for {}.".format(repeated_phase.title)
                    or task.title not in legacy_phase_titles[repeated_phase.title]
                    for task in phase_tasks
                ):
                    continue
                for task in phase_tasks:
                    db.session.delete(task)
                    deleted_task_ids.add(task.public_id)
                removed_phase_ids.add(repeated_phase.public_id)
                db.session.delete(repeated_phase)

            if removed_phase_ids:
                for milestone in ConstructionRecord.query.filter_by(
                    organization_id=site_row.organization_id,
                    site_id=site_row.id,
                    record_type="milestones",
                ).all():
                    payload = dict(milestone.payload or {})
                    if payload.get("phase_id") in removed_phase_ids:
                        payload.pop("phase_id", None)
                        milestone.payload = payload
                        flag_modified(milestone, "payload")

        start = site_row.start_date or date.today()
        db.session.flush()
        current_structural_tasks = ConstructionRecord.query.filter_by(
            organization_id=site_row.organization_id, site_id=site_row.id,
            record_type="tasks",
        ).all()
        current_structural_tasks = [
            task for task in current_structural_tasks
            if (task.payload or {}).get("phase_id") == phase.public_id
            and task.public_id not in deleted_task_ids
        ]
        due_dates = [
            date.fromisoformat((task.payload or {}).get("due_date"))
            for task in current_structural_tasks if (task.payload or {}).get("due_date")
        ]
        cursor = max(due_dates, default=start - timedelta(days=1)) + timedelta(days=1)
        total_baseline_tasks = ConstructionRecord.query.filter_by(
            organization_id=site_row.organization_id, site_id=site_row.id,
            record_type="tasks",
        ).count()
        available_days = max(30, (site_row.expected_completion - start).days) if site_row.expected_completion else 180
        duration = max(1, available_days // max(1, total_baseline_tasks))
        predecessor = max(
            (task for task in current_structural_tasks if (task.payload or {}).get("due_date")),
            key=lambda task: (task.payload or {}).get("due_date", ""),
            default=None,
        )
        predecessor_id = predecessor.public_id if predecessor else None
        for floor_number in range(1, floors + 1):
            if floor_number in groups_by_floor:
                continue
            cursor, predecessor_id = _create_floor_template(
                site_row, phase, floor_number, cursor, duration, predecessor_id
            )
        if deleted_task_ids:
            floor_activities = [
                task for task in ConstructionRecord.query.filter_by(
                    organization_id=site_row.organization_id,
                    site_id=site_row.id,
                    record_type="tasks",
                ).all()
                if (task.payload or {}).get("phase_id") == phase.public_id
                and (task.payload or {}).get("template_node") == "activity"
            ]
            if floor_activities:
                final_floor_activity = max(
                    floor_activities,
                    key=lambda task: (task.payload or {}).get("due_date", ""),
                )
                for task in ConstructionRecord.query.filter_by(
                    organization_id=site_row.organization_id,
                    site_id=site_row.id,
                    record_type="tasks",
                ).all():
                    payload = dict(task.payload or {})
                    dependencies = payload.get("dependencies") or []
                    if any(dependency_id in deleted_task_ids for dependency_id in dependencies):
                        payload["dependencies"] = [
                            final_floor_activity.public_id if dependency_id in deleted_task_ids else dependency_id
                            for dependency_id in dependencies
                        ]
                        task.payload = payload
                        flag_modified(task, "payload")
        phase_payload = dict(phase.payload or {})
        phase_payload["configured_floors"] = floors
        phase_payload["base_settings"] = {
            "structural_system": str(setup.get("structural_system") or ""),
            "building_type": str(setup.get("building_type") or ""),
            "floor_area": str(setup.get("floor_area") or ""),
        }
        phase.payload = phase_payload
        flag_modified(phase, "payload")
        if removed_phase_ids:
            _refresh_site_progress(site_row)
        roof_phase = ConstructionRecord.query.filter_by(
            organization_id=site_row.organization_id, site_id=site_row.id,
            record_type="phases", title="Roofing",
        ).first()
        roof_type = str(setup.get("roof_type") or "")
        if roof_phase and roof_type:
            for task in ConstructionRecord.query.filter_by(
                organization_id=site_row.organization_id, site_id=site_row.id,
                record_type="tasks",
            ).all():
                task_payload = dict(task.payload or {})
                if task_payload.get("phase_id") == roof_phase.public_id and task.title.startswith("Roof structure ("):
                    task.title = "Roof structure ({})".format(roof_type)
            roof_payload = dict(roof_phase.payload or {})
            roof_payload["base_settings"] = {"roof_type": roof_type}
            roof_phase.payload = roof_payload
            flag_modified(roof_phase, "payload")
        return
    generated_tasks.sort(key=lambda task: (task.payload or {}).get("order", 0))
    desired = []
    for floor in range(1, floors + 1):
        label = "Ground floor" if floor == 1 else "Floor {}".format(floor)
        desired.extend(["{} columns / structure".format(label), "{} beams and slab".format(label)])

    existing_by_title = {task.title: task for task in generated_tasks}
    start = site_row.start_date or date.today()
    end = site_row.expected_completion
    available_days = max(30, (end - start).days) if end else 180
    all_baseline_tasks = ConstructionRecord.query.filter_by(
        organization_id=site_row.organization_id, site_id=site_row.id, record_type="tasks",
    ).count()
    duration = max(1, available_days // max(1, all_baseline_tasks))
    cursor = max(
        [date.fromisoformat((task.payload or {}).get("due_date")) for task in generated_tasks
         if (task.payload or {}).get("due_date")],
        default=start - timedelta(days=1),
    ) + timedelta(days=1)
    structural_system = str(setup.get("structural_system") or "")
    building_type = str(setup.get("building_type") or "")
    roof_type = str(setup.get("roof_type") or "")
    for task in ConstructionRecord.query.filter_by(
        organization_id=site_row.organization_id, site_id=site_row.id, record_type="tasks",
    ).all():
        payload = dict(task.payload or {})
        if not str(payload.get("description") or "").startswith("Baseline activity for "):
            continue
        changed = False
        if building_type and payload.get("building_type") != building_type:
            payload["building_type"] = building_type
            changed = True
        if payload.get("phase_id") == phase.public_id and structural_system and payload.get("structural_system") != structural_system:
            payload["structural_system"] = structural_system
            changed = True
        if roof_type and payload.get("phase_id") != phase.public_id:
            roof_phase = ConstructionRecord.query.filter_by(
                organization_id=site_row.organization_id, site_id=site_row.id,
                record_type="phases", title="Roofing",
            ).first()
            if roof_phase and payload.get("phase_id") == roof_phase.public_id and task.title.startswith("Roof structure ("):
                desired_roof_title = "Roof structure ({})".format(roof_type)
                if task.title != desired_roof_title:
                    task.title = desired_roof_title
                    changed = True
        if changed:
            task.payload = payload
            flag_modified(task, "payload")
    for order, title in enumerate(desired):
        task = existing_by_title.pop(title, None)
        if task:
            task.payload = dict(task.payload or {})
            task.payload["order"] = order
            flag_modified(task, "payload")
            continue
        finish = cursor + timedelta(days=duration - 1)
        task = ConstructionRecord(
            public_id="task_" + uuid.uuid4().hex[:12],
            organization_id=site_row.organization_id, site_id=site_row.id,
            record_type="tasks", title=title, status="planned",
            payload={
                "order": order, "phase_id": phase.public_id, "parent_id": None,
                "description": "Baseline activity for Structural works.",
                "start_date": cursor.isoformat(), "due_date": finish.isoformat(),
                "duration": duration, "progress": 0, "dependencies": [],
                "structural_system": structural_system, "building_type": building_type,
                "floor_area": (setup.get("floor_area") or ""),
            },
            created_by_id=g.construction_user.id,
        )
        db.session.add(task)
        cursor = finish + timedelta(days=1)
    for stale_task in existing_by_title.values():
        title = stale_task.title or ""
        parts = title.split(" ", 2)
        floor_number = 1 if title.startswith("Ground floor ") else None
        if len(parts) >= 3 and parts[0] == "Floor" and parts[1].isdigit():
            floor_number = int(parts[1])
        if floor_number and floor_number > floors and title.endswith(("columns / structure", "beams and slab")):
            db.session.delete(stale_task)
    phase.payload = dict(phase.payload or {})
    phase.payload["configured_floors"] = floors
    flag_modified(phase, "payload")


def get_all_sites():
    return [_site_dict(row) for row in _site_query().order_by(ConstructionSite.created_at.desc()).all()]


def get_site(site_id):
    row = _site_query(site_id).first()
    return _site_dict(row) if row else None


def create_site(payload):
    site_id = "site_" + uuid.uuid4().hex[:8]
    def parse_date(field):
        value = payload.get(field)
        return date.fromisoformat(value) if value else None

    row = ConstructionSite(
        public_id=site_id,
        organization_id=g.construction_organization_id,
        project_code=payload.get("project_code") or None,
        name=payload["name"],
        client=payload.get("client") or "",
        project_type=payload.get("project_type") or "residential",
        description=payload.get("description") or "",
        status=payload.get("status") or "planning",
        manager=payload.get("manager") or "",
        location=payload["location"],
        latitude=float(payload["latitude"]),
        longitude=float(payload["longitude"]),
        start_date=parse_date("start_date"),
        expected_completion=parse_date("expected_completion"),
        actual_start_date=parse_date("actual_start_date"),
        actual_completion=parse_date("actual_completion"),
        contract_value=float(payload.get("contract_value") or 0),
        budget=float(payload.get("budget") or 0),
        contingency=float(payload.get("contingency") or 0),
        budget_currency=payload.get("budget_currency") or "KSh",
        payment_terms=payload.get("payment_terms") or "",
        client_contact=payload.get("client_contact") or "",
        supervisor=payload.get("supervisor") or "",
        notes=payload.get("notes") or "",
        current_phase="Pre-construction",
    )
    db.session.add(row)
    db.session.commit()
    return _site_dict(row)


def update_site(site_id, payload):
    row = _site_query(site_id).first()
    if not row:
        return None
    date_fields = {"start_date", "expected_completion", "actual_start_date", "actual_completion"}
    for field in (
        "project_code", "name", "client", "project_type", "description", "status",
        "manager", "location", "progress", "current_phase", "contract_value",
        "budget", "contingency", "budget_currency", "payment_terms", "client_contact",
        "supervisor", "notes",
    ):
        if field in payload:
            value = payload[field]
            if field in ("progress", "contract_value", "budget", "contingency"):
                value = float(value or 0)
            setattr(row, field, value)
    for field in date_fields:
        if field in payload:
            setattr(row, field, date.fromisoformat(payload[field]) if payload[field] else None)
    if "latitude" in payload:
        row.latitude = float(payload["latitude"])
    if "longitude" in payload:
        row.longitude = float(payload["longitude"])
    db.session.commit()
    return _site_dict(row)


def delete_site(site_id):
    row = _site_query(site_id).first()
    if not row:
        return False
    db.session.delete(row)
    db.session.commit()
    return True


def get_materials(site_id):
    # get_site() intentionally returns a presentation dictionary, which does
    # not expose the internal organization_id. Resolve the scoped ORM row here
    # so catalogue access remains tenant-scoped without leaking that field.
    site = _site_query(site_id).first()
    if not site:
        return []
    return [
        {"id": item.id, "public_id": item.public_id, "name": item.name, "category": item.category,
         "unit": item.unit, "available": float(item.stock_on_hand or 0), "stock_on_hand": float(item.stock_on_hand or 0),
         "reorder_level": item.reorder_level, "daily_consumption": 0, "phase": ""}
        for item in ConstructionMaterial.query.filter_by(organization_id=site.organization_id, active=True).order_by(ConstructionMaterial.name).all()
    ]


def get_workers(site_id):
    return get_records(site_id, "workers")


def get_progress(site_id):
    return get_records(site_id, "progress")


def _refresh_site_progress(site_row):
    tasks = ConstructionRecord.query.filter_by(
        organization_id=site_row.organization_id,
        site_id=site_row.id,
        record_type="tasks",
    ).all()
    children = {str((task.payload or {}).get("parent_id")) for task in tasks if (task.payload or {}).get("parent_id")}
    leaf_tasks = [task for task in tasks if task.public_id not in children]
    children_by_parent = {}
    for task in tasks:
        parent_id = (task.payload or {}).get("parent_id")
        if parent_id:
            children_by_parent.setdefault(parent_id, []).append(task)
    progress_cache = {}

    def complete_descendants(task):
        for child in children_by_parent.get(task.public_id, []):
            child_payload = dict(child.payload or {})
            child_payload["progress"] = 100
            child.payload = child_payload
            child.status = "completed"
            progress_cache[child.public_id] = 100
            complete_descendants(child)

    def task_progress(task, visiting=None):
        if task.public_id in progress_cache:
            return progress_cache[task.public_id]
        visiting = set() if visiting is None else visiting
        if task.public_id in visiting:
            return 0
        visiting.add(task.public_id)
        child_tasks = children_by_parent.get(task.public_id, [])
        if task.status == "completed":
            complete_descendants(task)
            value = 100
        elif child_tasks:
            value = round(sum(task_progress(child, visiting.copy()) for child in child_tasks) / len(child_tasks), 1)
            payload = dict(task.payload or {})
            payload["progress"] = value
            task.payload = payload
            task.status = "completed" if value == 100 else "in_progress" if value > 0 else "planned"
        else:
            try:
                value = max(0, min(100, float((task.payload or {}).get("progress", 0) or 0)))
            except (TypeError, ValueError):
                value = 0
        progress_cache[task.public_id] = value
        return value

    for task in tasks:
        task_progress(task)
    values = [task_progress(task) for task in leaf_tasks]
    site_row.progress = round(sum(values) / len(values), 1) if values else 0

    phases = ConstructionRecord.query.filter_by(
        organization_id=site_row.organization_id,
        site_id=site_row.id,
        record_type="phases",
    ).all()
    first_incomplete = None
    for phase in phases:
        phase_tasks = [task for task in tasks if (task.payload or {}).get("phase_id") == phase.public_id]
        phase_leaves = [task for task in phase_tasks if task.public_id not in {
            str((candidate.payload or {}).get("parent_id"))
            for candidate in phase_tasks if (candidate.payload or {}).get("parent_id")
        }]
        phase_values = [task_progress(task) for task in phase_leaves]
        phase_progress = round(sum(phase_values) / len(phase_values), 1) if phase_values else 0
        phase_payload = dict(phase.payload or {})
        phase_payload["progress"] = phase_progress
        phase.status = "completed" if phase_progress == 100 else "in_progress" if phase_progress else "planned"
        phase.payload = phase_payload
        if phase_progress < 100 and first_incomplete is None:
            first_incomplete = phase.title
        for milestone in ConstructionRecord.query.filter_by(
            organization_id=site_row.organization_id,
            site_id=site_row.id,
            record_type="milestones",
        ).all():
            milestone_payload = dict(milestone.payload or {})
            if milestone_payload.get("phase_id") == phase.public_id:
                milestone_payload["progress"] = phase_progress
                if not milestone_payload.get("manual"):
                    phase_due_dates = [
                        (task.payload or {}).get("due_date") for task in phase_tasks
                        if (task.payload or {}).get("due_date")
                    ]
                    if phase_due_dates:
                        milestone_payload["target_date"] = max(phase_due_dates)
                milestone.status = "completed" if phase_progress == 100 else "at_risk" if milestone_payload.get("target_date") and milestone_payload["target_date"] < date.today().isoformat() else "planned"
                milestone.payload = milestone_payload
    if first_incomplete:
        site_row.current_phase = first_incomplete
    elif phases:
        site_row.current_phase = "Completed"


def get_finance(site_id):
    site = get_site(site_id)
    if not site:
        return {"budget": 0, "committed": 0, "actual_spent": 0,
                "outstanding_client_billing": 0, "currency": "KSh"}
    expenses = get_records(site_id, "expenses")
    orders = get_records(site_id, "purchase-orders")
    return {
        "budget": site.get("budget", 0),
        "committed": sum(float(item.get("amount", item.get("total", 0)) or 0) for item in orders),
        "actual_spent": sum(float(item.get("amount", 0) or 0) for item in expenses),
        "outstanding_client_billing": 0,
        "currency": site.get("budget_currency", "KSh"),
    }


def get_activities(site_id=None, limit=20):
    query = ConstructionRecord.query.filter_by(organization_id=g.construction_organization_id)
    if site_id:
        site = _site_query(site_id).first()
        if not site:
            return []
        query = query.filter_by(site_id=site.id)
    else:
        activity_state = ConstructionActivityState.query.filter_by(
            organization_id=g.construction_organization_id
        ).first()
        if activity_state:
            query = query.filter(ConstructionRecord.created_at > activity_state.cleared_at)
    rows = query.order_by(ConstructionRecord.created_at.desc()).limit(max(0, min(limit, 100))).all()
    rows = [
        row for row in rows
        if _construction_site_permission(
            g.construction_user,
            row.site,
            ("construction.projects.view", "construction.sites.view"),
        )
    ]
    return [{
        "id": row.public_id,
        "site_id": row.site.public_id,
        "site_name": row.site.name,
        "title": row.title,
        "when": row.created_at.strftime("%d %b %Y, %H:%M"),
        "created_at": row.created_at.isoformat(),
        "type": row.record_type,
    } for row in rows]


def get_alerts(site_id=None):
    query = ConstructionRecord.query.filter(
        ConstructionRecord.organization_id == g.construction_organization_id,
        ConstructionRecord.record_type.in_(("issues", "risks", "safety-incidents", "defects")),
        ConstructionRecord.status.notin_(("completed", "closed", "resolved", "cancelled")),
    )
    if site_id:
        site = _site_query(site_id).first()
        if not site:
            return []
        query = query.filter_by(site_id=site.id)
    rows = query.order_by(ConstructionRecord.created_at.desc()).all()
    rows = [
        row for row in rows
        if _construction_site_permission(
            g.construction_user,
            row.site,
            ("construction.projects.view", "construction.sites.view"),
        )
    ]
    return [{
        "id": row.public_id,
        "site_id": row.site.public_id,
        "site_name": row.site.name,
        "severity": (row.payload or {}).get("priority", "medium").lower(),
        "title": row.title,
        "detail": (row.payload or {}).get("description") or (row.payload or {}).get("notes") or row.status.replace("_", " ").title(),
        "type": row.record_type,
        "when": row.created_at.strftime("%d %b %Y, %H:%M"),
        "created_at": row.created_at.isoformat(),
    } for row in rows]


def get_documents(site_id):
    site = _site_query(site_id).first()
    if not site:
        return []
    rows = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site.id,
        record_type="documents",
    ).order_by(ConstructionRecord.created_at.desc()).all()
    return [_record_dict(row) for row in rows]


def get_records(site_id, record_type):
    site = _site_query(site_id).first()
    if not site:
        return []
    rows = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site.id,
        record_type=record_type,
    ).order_by(ConstructionRecord.created_at.desc()).all()
    return [_record_dict(row) for row in rows]


def add_document(site_id, doc):
    site = _site_query(site_id).first()
    if not site:
        return None
    row = ConstructionRecord(
        public_id=doc["id"],
        organization_id=g.construction_organization_id,
        site_id=site.id,
        record_type="documents",
        title=doc["original_name"],
        status="uploaded",
        payload=doc,
        created_by_id=g.construction_user.id,
    )
    db.session.add(row)
    db.session.commit()
    return row


# JSON response helpers — one consistent envelope for every endpoint
# ---------------------------------------------------------------------------

def ok(data=None, status=200, meta=None):
    body = {"success": True, "data": data}
    if meta is not None:
        body["meta"] = meta
    return jsonify(body), status


def err(message, status=400, code=None, details=None):
    body = {
        "success": False,
        "error": {
            "message": message,
            "code": code or _default_code(status),
        },
    }
    if details:
        body["error"]["details"] = details
    return jsonify(body), status


def _default_code(status):
    return {
        400: "bad_request",
        404: "not_found",
        413: "file_too_large",
        422: "validation_error",
    }.get(status, "error")


def serialize_site(site, detailed=False):
    out = dict(site)
    out["status_label"] = STATUS_LABELS.get(site["status"], site["status"].title())
    out["budget_display"] = format_currency(site["budget"], site["budget_currency"])
    out["contract_value_display"] = format_currency(site.get("contract_value", 0), site["budget_currency"])
    if not detailed:
        out.pop("activities_progress", None)
    return out


def validate_site_payload(payload, creating=False):
    errors = []
    for key in ("name", "location", "client", "project_code", "project_type", "description", "manager", "budget_currency", "payment_terms", "client_contact", "supervisor", "notes"):
        if key in payload and payload[key] is not None and not isinstance(payload[key], str):
            errors.append("{} must be text.".format(key.replace("_", " ").title()))
    if any("must be text" in error for error in errors):
        return errors
    if (creating or "name" in payload) and not (payload.get("name") or "").strip():
        errors.append("Project name is required.")
    if (creating or "location" in payload) and not (payload.get("location") or "").strip():
        errors.append("Capture the project location before saving.")
    for key in ("latitude", "longitude"):
        if creating or key in payload:
            try:
                value = float(payload[key])
                if not math.isfinite(value):
                    raise ValueError()
                limit = 90 if key == "latitude" else 180
                if not -limit <= value <= limit:
                    raise ValueError()
            except (KeyError, TypeError, ValueError):
                errors.append("A valid captured latitude and longitude are required." if creating else "Coordinates must be valid latitude and longitude values.")
                break
    for key in ("budget", "contract_value", "contingency"):
        if key in payload:
            try:
                value = float(payload[key] or 0)
                if not math.isfinite(value) or value < 0:
                    raise ValueError()
            except (TypeError, ValueError):
                errors.append("{} must be a non-negative number.".format(key.replace("_", " ").title()))
    if "progress" in payload:
        try:
            value = float(payload["progress"])
            if not math.isfinite(value) or not 0 <= value <= 100:
                raise ValueError()
        except (TypeError, ValueError):
            errors.append("Progress must be between 0 and 100.")
    if "status" in payload and (not isinstance(payload["status"], str) or payload["status"] not in STATUS_LABELS or payload["status"] == "archived"):
        errors.append("Choose a valid project status.")
    date_values = {}
    for key in ("start_date", "expected_completion", "actual_start_date", "actual_completion"):
        if payload.get(key):
            try:
                date_values[key] = date.fromisoformat(str(payload[key]))
            except (TypeError, ValueError):
                errors.append("{} must be a valid date.".format(key.replace("_", " ").title()))
    start = date_values.get("start_date")
    due = date_values.get("expected_completion")
    if start and due and due < start:
        errors.append("Expected completion cannot be before the planned start date.")
    return errors


def format_currency(amount, currency="KSh"):
    if amount >= 1_000_000:
        return "{} {:.1f}M".format(currency, amount / 1_000_000)
    if amount >= 1_000:
        return "{} {:.0f}K".format(currency, amount / 1_000)
    return "{} {:.0f}".format(currency, amount)


# ---------------------------------------------------------------------------
# Overview aggregation
# ---------------------------------------------------------------------------

def build_overview():
    sites = [
        site for site in get_all_sites()
        if _construction_site_permission_for_public_id(
            site["id"], ("construction.projects.view", "construction.sites.view")
        )
    ]
    return {
        "sites": [serialize_site(s) for s in sorted(
            sites, key=lambda s: s["created_at"], reverse=True
        )],
        "alerts": get_alerts(),
        "recent_activity": get_activities(limit=50),
        "role_hierarchy_example": ROLE_HIERARCHY_EXAMPLE,
    }


# ===========================================================================
# ROUTES
# ===========================================================================

# ---- Module overview -------------------------------------------------------

@construction_bp.route("", methods=["GET"])
@construction_bp.route("/", methods=["GET"])
def module_overview():
    """
    GET /construction

    Renders the construction.html Jinja2 section (templates/construction.html)
    server-side with a real `construction` context object, and returns it as
    an HTML fragment — this is what the host app's client-side router should
    fetch and inject into #mainContent, then call initializeConstruction()
    on. It is NOT a full HTML document: no <html>/<head>/<body>, matching
    the "must not assume it owns the document" requirement.

    """
    # css_url/js_url are computed here (server-side, via url_for) and
    # handed to the template as data-* attributes rather than as <link>/
    # <script> tags. This fragment doesn't own <head> — it may be dropped
    # anywhere in the DOM by the host app's router — so the asset URLs
    # travel with the markup and construction.js injects the stylesheet
    # itself on init (see ensureStylesheet() in construction.js). That also
    # sidesteps any collision with another module's own "<module>.static"
    # endpoint, since each module resolves its own URL.
    return render_template(
        "construction.html",
        construction=build_overview(),
        construction_css_url=url_for("construction.static", filename="construction.css", v="resource-history-14"),
    )


@construction_bp.route("/api/overview", methods=["GET"])
def api_overview():
    """
    GET /construction/api/overview

    JSON twin of GET /construction — same data, no HTML. Used for
    client-side refreshes (e.g. re-polling tile numbers or the alerts feed
    after an action) where re-fetching and re-injecting the whole HTML
    fragment would be wasteful.

    The response contains workflow counts and site records needed to manage
    active work. Organization-wide performance analytics are served by the
    Analytics subsystem.
    """
    return ok(build_overview())


@construction_bp.route("/api/role-hierarchy", methods=["GET"])
def api_role_hierarchy():
    """GET /construction/api/role-hierarchy — the configurable example
    hierarchy described in the brief. A real implementation stores this
    per-organization and lets an owner edit it."""
    return ok(ROLE_HIERARCHY_EXAMPLE)


# ---- Sites ------------------------------------------------------------------

@construction_bp.route("/site/<site_id>", methods=["GET"])
def site_detail_page(site_id):
    """Render an organization-scoped site dashboard with its saved records."""
    site = get_site(site_id)
    if not site:
        return render_template(
            "construction_site.html",
            site=None,
            site_id=site_id,
            construction_css_url=url_for("construction.static", filename="construction.css", v="resource-history-14"),
        ), 404

    site_records = {
        record_type: get_records(site_id, record_type)
        for record_type in (
            "project-setup", "phases", "tasks", "daily-logs", "material-requests", "purchase-orders",
            "deliveries", "contractors", "workers", "materials", "equipment", "expenses", "issues",
            "risks", "safety-incidents", "inspections", "defects", "handover-items",
        )
    }
    return render_template(
        "construction_site.html",
        site=serialize_site(site, detailed=True),
        materials=get_materials(site_id),
        workers=get_workers(site_id),
        documents=get_documents(site_id),
        records=site_records,
        project_setup=site_records["project-setup"][0] if site_records["project-setup"] else {},
        finance=get_finance(site_id),
        alerts=get_alerts(site_id=site_id),
        activities=get_activities(site_id=site_id, limit=10),
        construction_css_url=url_for("construction.static", filename="construction.css", v="resource-history-14"),
    )



@construction_bp.route("/api/sites", methods=["GET"])
def api_list_sites():
    """
    GET /construction/api/sites?status=active

    Sample response:
    { "success": true, "data": [ { "id": "site_001", "name": "...", ... } ] }
    """
    status_filter = request.args.get("status")
    query = (request.args.get("q") or "").strip().casefold()
    include_archived = status_filter == "archived"
    if include_archived:
        rows = ConstructionSite.query.filter_by(
            organization_id=g.construction_organization_id,
        ).filter(ConstructionSite.archived_at.isnot(None)).order_by(ConstructionSite.created_at.desc()).all()
        sites = [_site_dict(row) for row in rows]
        for site in sites:
            site["status"] = "archived"
    else:
        sites = get_all_sites()
    sites = [
        site for site in sites
        if _construction_site_permission_for_public_id(
            site["id"], ("construction.projects.view", "construction.sites.view")
        )
    ]
    if status_filter and status_filter not in ("all", "archived"):
        sites = [s for s in sites if s["status"] == status_filter]
    if query:
        sites = [s for s in sites if query in " ".join((s.get("name", ""), s.get("client", ""), s.get("location", ""), s.get("project_code", ""))).casefold()]
    sites = sorted(sites, key=lambda s: s["created_at"], reverse=True)
    return ok([serialize_site(s) for s in sites])


@construction_bp.route("/api/sites/<site_id>/configuration", methods=["PATCH"])
def api_configure_site(site_id):
    payload = request.get_json(silent=True) or {}
    setup = payload.get("setup") if isinstance(payload, dict) else None
    if not isinstance(setup, dict):
        return err("Site configuration details are required.", status=422, code="validation_error")
    required = ("project_type", "building_type", "floors", "basement", "roof_type", "structural_system")
    missing = [field.replace("_", " ") for field in required if setup.get(field) in (None, "")]
    if missing:
        return err("Complete these required details: " + ", ".join(missing) + ".", status=422, code="validation_error")
    if setup.get("basement") not in ("yes", "no"):
        return err("Choose whether the site has a basement.", status=422, code="validation_error")
    if setup.get("project_type") not in ("residential", "commercial", "industrial", "infrastructure", "renovation"):
        return err("Choose a valid project type.", status=422, code="validation_error")
    for field in ("building_type", "roof_type", "structural_system"):
        value = setup.get(field)
        if not isinstance(value, str) or len(value.strip()) > 100:
            return err("Choose a valid {}.".format(field.replace("_", " ")), status=422, code="validation_error")
    try:
        floors = int(setup.get("floors"))
        if not 1 <= floors <= 40:
            raise ValueError()
    except (TypeError, ValueError):
        return err("Number of floors must be between 1 and 40.", status=422, code="validation_error")
    row = _site_query(site_id).first()
    if not row:
        return err("Site not found.", status=404)
    foreman_id = setup.get("foreman_employee_id") or None
    foreman = None
    if foreman_id:
        try:
            foreman_id = int(foreman_id)
        except (TypeError, ValueError):
            return err("Choose a valid employee as foreman.", status=422, code="validation_error")
        foreman = Employee.query.filter_by(
            id=foreman_id, organization_id=g.construction_organization_id,
            employment_status="Active",
        ).first()
        if not foreman:
            return err("The selected foreman is not an active employee in this organization.", status=422, code="validation_error")
    setup_row = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id, site_id=row.id, record_type="project-setup",
    ).order_by(ConstructionRecord.created_at.desc()).first()
    values = dict((setup_row.payload or {}) if setup_row else {})
    values.update({field: str(setup.get(field) or "").strip() for field in required if field not in ("floors", "basement")})
    values["basement"] = setup["basement"]
    values["floors"] = floors
    values["foreman_employee_id"] = foreman_id
    if setup_row:
        setup_row.payload = values
        setup_row.status = "completed"
        flag_modified(setup_row, "payload")
    else:
        setup_row = ConstructionRecord(
            public_id="setup_" + uuid.uuid4().hex[:12], organization_id=row.organization_id,
            site_id=row.id, record_type="project-setup", title="Project setup", status="completed",
            payload=values, created_by_id=g.construction_user.id,
        )
        db.session.add(setup_row)
    row.project_type = str(setup["project_type"]).strip()
    row.foreman_employee_id = foreman_id
    row.supervisor = foreman.full_name if foreman else ""
    row.is_configured = True
    _sync_generated_structural_activities(row, values)
    db.session.commit()
    return ok({"site": serialize_site(_site_dict(row), detailed=True), "setup": _record_dict(setup_row)})


@construction_bp.route("/api/sites", methods=["POST"])
def api_create_site():
    """
    POST /construction/api/sites
    Content-Type: application/json

    Sample request:
    {
      "name": "Riverside Apartments",
      "client": "Kentaro Holdings",
      "location": "Nairobi",
      "project_type": "residential",
      "status": "planning",
      "start_date": "2026-09-01",
      "expected_completion": "2027-10-01",
      "manager": "Wanjiru Kamau"
    }

    Sample response (201):
    { "success": true, "data": { "id": "site_a1b2c3d4", "name": "Riverside Apartments", ... } }
    """
    payload = request.get_json(silent=True) or {}
    validation_errors = validate_site_payload(payload, creating=True)
    if validation_errors:
        return err(" ".join(validation_errors), status=422, code="validation_error", details={"errors": validation_errors})
    # AUTH: only owner/engineer roles should be able to create sites.
    site = create_site(payload)
    return ok(serialize_site(site), status=201)


@construction_bp.route("/api/sites/<site_id>", methods=["GET"])
def api_get_site(site_id):
    """GET /construction/api/sites/<site_id> — full site detail, including
    per-activity progress breakdown."""
    site = get_site(site_id)
    if not site:
        return err("Site not found.", status=404)
    return ok(serialize_site(site, detailed=True))


@construction_bp.route("/api/sites/<site_id>", methods=["PUT", "PATCH"])
def api_update_site(site_id):
    """
    PUT/PATCH /construction/api/sites/<site_id>
    Content-Type: application/json

    Sample request: { "status": "active", "progress": 70 }
    Sample response: { "success": true, "data": { "id": "site_001", "status": "active", "progress": 70, ... } }
    """
    payload = request.get_json(silent=True) or {}
    validation_errors = validate_site_payload(payload)
    if validation_errors:
        return err(" ".join(validation_errors), status=422, code="validation_error", details={"errors": validation_errors})
    site = update_site(site_id, payload)
    if not site:
        return err("Site not found.", status=404)
    # AUTH: owner/engineer, or the site's own manager, only.
    return ok(serialize_site(site, detailed=True))


@construction_bp.route("/api/sites/<site_id>/project-profile", methods=["PATCH"])
def api_update_project_profile(site_id):
    """Update the site profile and its original project-setup record atomically."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return err("A project profile object is required.", status=422, code="validation_error")
    site_payload = payload.get("site")
    setup_payload = payload.get("setup")
    if not isinstance(site_payload, dict) or not isinstance(setup_payload, dict):
        return err("Project and building setup details are required.", status=422, code="validation_error")

    errors = validate_site_payload(site_payload)
    if "name" not in site_payload or "location" not in site_payload:
        errors.append("Project name and location are required.")
    if site_payload.get("location") is not None and not str(site_payload["location"]).strip():
        errors.append("Location is required.")
    for field in ("building_type", "roof_type", "structural_system", "basement"):
        value = setup_payload.get(field, "")
        if value is not None and not isinstance(value, str):
            errors.append("{} must be text.".format(field.replace("_", " ").title()))
        elif isinstance(value, str) and len(value) > 100:
            errors.append("{} must be 100 characters or fewer.".format(field.replace("_", " ").title()))
    floors = setup_payload.get("floors")
    if floors not in (None, ""):
        try:
            floors = int(floors)
            if not 1 <= floors <= 40:
                raise ValueError()
        except (TypeError, ValueError):
            errors.append("Number of floors must be between 1 and 40.")
    floor_area = setup_payload.get("floor_area")
    if floor_area not in (None, ""):
        try:
            floor_area = float(floor_area)
            if not math.isfinite(floor_area) or floor_area < 0:
                raise ValueError()
        except (TypeError, ValueError):
            errors.append("Approximate floor area must be a non-negative number.")
    basement = setup_payload.get("basement", "no")
    if basement not in ("yes", "no"):
        errors.append("Choose whether the project includes a basement.")
    if errors:
        return err(" ".join(errors), status=422, code="validation_error", details={"errors": errors})

    row = _site_query(site_id).first()
    if not row:
        return err("Site not found.", status=404)
    foreman_id = site_payload.get("foreman_employee_id") or None
    foreman = None
    if foreman_id:
        try:
            foreman_id = int(foreman_id)
        except (TypeError, ValueError):
            return err("Choose a valid employee as foreman.", status=422, code="validation_error")
        foreman = Employee.query.filter_by(
            id=foreman_id, organization_id=g.construction_organization_id,
            employment_status="Active",
        ).first()
        if not foreman:
            return err("The selected foreman is not an active employee in this organization.", status=422, code="validation_error")
    try:
        date_fields = {"start_date", "expected_completion"}
        numeric_fields = {"contract_value", "budget"}
        for field in ("name", "project_code", "client", "project_type", "status", "manager", "location", "description", "start_date", "expected_completion", "contract_value", "budget", "latitude", "longitude"):
            if field not in site_payload:
                continue
            value = site_payload[field]
            if field in date_fields:
                value = date.fromisoformat(value) if value else None
            elif field in numeric_fields or field in ("latitude", "longitude"):
                value = float(value or 0)
            elif field == "project_code":
                value = value.strip() or None if value is not None else None
            elif isinstance(value, str):
                value = value.strip()
            setattr(row, field, value)
        if "foreman_employee_id" in site_payload:
            row.foreman_employee_id = foreman_id
            row.supervisor = foreman.full_name if foreman else ""

        setup_row = ConstructionRecord.query.filter_by(
            organization_id=g.construction_organization_id,
            site_id=row.id,
            record_type="project-setup",
        ).order_by(ConstructionRecord.created_at.desc()).first()
        setup_values = dict((setup_row.payload or {}) if setup_row else {})
        setup_values.update({
            "project_type": row.project_type,
            "building_type": (setup_payload.get("building_type") or "").strip(),
            "floors": floors if floors not in (None, "") else None,
            "basement": basement,
            "roof_type": (setup_payload.get("roof_type") or "").strip(),
            "structural_system": (setup_payload.get("structural_system") or "").strip(),
        })
        if "floor_area" in setup_payload:
            setup_values["floor_area"] = floor_area if floor_area not in (None, "") else None
        if setup_row:
            setup_row.title = "Project setup"
            setup_row.status = "completed"
            setup_row.payload = setup_values
            flag_modified(setup_row, "payload")
        else:
            setup_row = ConstructionRecord(
                public_id="setup_" + uuid.uuid4().hex[:12],
                organization_id=row.organization_id,
                site_id=row.id,
                record_type="project-setup",
                title="Project setup",
                status="completed",
                payload=setup_values,
                created_by_id=g.construction_user.id,
            )
            db.session.add(setup_row)
        _sync_generated_structural_activities(row, setup_values)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not update construction project profile")
        return err("Project details could not be saved. Please try again.", status=500)

    return ok({
        "site": serialize_site(_site_dict(row), detailed=True),
        "setup": _record_dict(setup_row),
    })


@construction_bp.route("/api/sites/<site_id>", methods=["DELETE"])
def api_delete_site(site_id):
    """Archive a project while retaining its operational history."""
    row = _site_query(site_id).first()
    if not row:
        return err("Site not found.", status=404)
    row.archived_at = datetime.utcnow()
    db.session.commit()
    return ok({"id": site_id, "archived": True})


@construction_bp.post("/api/sites/<site_id>/restore")
def api_restore_site(site_id):
    row = ConstructionSite.query.filter_by(
        organization_id=g.construction_organization_id, public_id=site_id,
    ).filter(ConstructionSite.archived_at.isnot(None)).first()
    if not row:
        return err("Archived site not found.", status=404)
    row.archived_at = None
    db.session.commit()
    return ok({"id": site_id, "archived": False})


@construction_bp.route("/api/sites/<site_id>/permanent", methods=["DELETE"])
def api_permanently_delete_site(site_id):
    row = ConstructionSite.query.filter_by(
        organization_id=g.construction_organization_id, public_id=site_id,
    ).filter(ConstructionSite.archived_at.isnot(None)).first()
    if not row:
        return err("Only archived sites can be permanently deleted.", status=409)
    site_directory = os.path.realpath(os.path.join(_upload_dir(), row.public_id))
    upload_root = os.path.realpath(_upload_dir())
    db.session.delete(row)
    db.session.commit()
    try:
        if os.path.commonpath([upload_root, site_directory]) == upload_root and os.path.isdir(site_directory):
            shutil.rmtree(site_directory)
    except OSError:
        current_app.logger.exception("Could not remove archived site uploads for %s", site_id)
    return ok({"id": site_id, "deleted": True})


# ---- Site sub-resources -----------------------------------------------------

@construction_bp.route("/api/sites/<site_id>/materials", methods=["GET"])
def api_site_materials(site_id):
    """Return persisted organization catalogue balances for a site context."""
    if not get_site(site_id):
        return err("Site not found.", status=404)
    return ok(get_materials(site_id))


def _resource_tx_dict(row):
    return {
        "id": row.public_id, "type": row.transaction_type, "resource_type": row.resource_type,
        "resource_id": row.resource_id, "material_id": row.material_id,
        "material_name": row.material.name if row.material else row.resource_id or "Equipment",
        "quantity": row.quantity, "unit": row.unit, "activity_id": row.activity_id or "",
        "recipient": row.recipient or "", "request_id": row.request_id or "",
        "issue_id": row.issue_id or "", "source_type": row.source_type or "",
        "source_id": row.source_id or "", "notes": row.notes or "",
        "created_at": row.created_at.isoformat() + "Z",
    }


def _resource_record_dict(row):
    return {**(row.payload or {}), "id": row.public_id, "title": row.title,
            "status": row.status, "created_at": row.created_at.isoformat() + "Z"}


def _activity_for_site(site, activity_id):
    if not activity_id:
        return None
    activity = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, public_id=str(activity_id), record_type="tasks"
    ).first()
    if not activity:
        _fail("Choose an activity from this site.", 422, {"activity_id": "invalid"})
    return activity


@construction_bp.get("/api/sites/<site_id>/resources")
def construction_resources(site_id):
    site = _site_or_404(site_id)
    material_view = any(_resource_can(code, site) for code in ("construction.materials.view", "construction.materials.issue", "construction.materials.receive", "construction.materials.create", "construction.resources.request"))
    equipment_view = any(_resource_can(code, site) for code in ("construction.equipment.view", "construction.equipment.manage"))
    request_view = _resource_can("construction.resources.request", site) or _resource_can("construction.materials.issue", site) or _resource_can("construction.equipment.manage", site)
    supplier_view = (_resource_can("construction.suppliers.view", site)
                     or _resource_can("construction.suppliers.manage", site)
                     or _resource_can("people.view", site))
    # People managers and construction task viewers both need the scoped
    # Employees view from this site workspace.
    people_view = _resource_can("construction.tasks.view", site) or _resource_can("people.view", site)
    if not (material_view or equipment_view or request_view or supplier_view or people_view):
        _fail("You do not have permission to view these site resources.", 403)
    materials = ConstructionMaterial.query.filter_by(organization_id=_org_id(), active=True).order_by(ConstructionMaterial.name).all() if material_view else []
    equipment = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, record_type="equipment"
    ).order_by(ConstructionRecord.created_at.desc()).all() if equipment_view else []
    requests = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, record_type="resource-requests"
    ).order_by(ConstructionRecord.created_at.desc()).all() if request_view else []
    activities = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, record_type="tasks"
    ).order_by(ConstructionRecord.id).all()
    transactions = ConstructionResourceTransaction.query.filter_by(
        organization_id=_org_id(), site_id=site.id
    ).order_by(ConstructionResourceTransaction.created_at.desc()).all() if material_view else []
    assignments = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, record_type="tasks"
    ).all()
    employee_ids = {int((row.payload or {}).get("assigned_employee_id")) for row in assignments
                    if str((row.payload or {}).get("assigned_employee_id", "")).isdigit()}
    if site.foreman_employee_id:
        employee_ids.add(site.foreman_employee_id)
    supplier_rows = _construction_suppliers() if supplier_view else []
    return jsonify({
        "site": {"id": site.public_id, "name": site.name},
        "materials": [{"id": item.id, "public_id": item.public_id, "name": item.name,
                       "category": item.category, "unit": item.unit,
                       "stock": float(item.stock_on_hand or 0), "reorder_level": item.reorder_level,
                       "item_type": item.item_type or "material"} for item in materials],
        "equipment": [_resource_record_dict(item) for item in equipment],
        "requests": [_resource_record_dict(item) for item in requests],
        "transactions": [_resource_tx_dict(item) for item in transactions],
        "activities": [{"id": item.public_id, "title": item.title, "status": item.status}
                       for item in activities],
        "employees": [{"id": item.id, "name": item.full_name} for item in
                      Employee.query.filter(Employee.organization_id == _org_id(), Employee.id.in_(employee_ids)).order_by(Employee.full_name).all()] if employee_ids and people_view else [],
        "suppliers": [{"id": item.id, "name": item.business_name, "phone": item.phone or "",
                       "email": item.email or "", "preferred": bool(item.preferred)} for item in supplier_rows],
        "permissions": {
            "view": True,
            "material_view": material_view,
            "equipment_view": equipment_view,
            "request_view": request_view,
            "request": _resource_can("construction.resources.request", site),
            "fulfill": _resource_can("construction.materials.issue", site) or _resource_can("construction.equipment.manage", site),
            "register": _resource_can("construction.materials.create", site),
            "receive": _resource_can("construction.materials.receive", site),
            "issue": _resource_can("construction.materials.issue", site),
            "equipment": _resource_can("construction.equipment.manage", site),
            "report_usage": _resource_can("construction.resources.report_usage", site),
            "suppliers": supplier_view,
            "supplier_manage": _resource_can("construction.suppliers.manage", site),
            "people": people_view,
        },
    })


@construction_bp.post("/api/sites/<site_id>/resources/materials")
def construction_resource_material_create(site_id):
    site = _site_or_404(site_id)
    _resource_require("construction.materials.create", site)
    data = request.get_json(silent=True) or {}
    name, unit = str(data.get("name") or "").strip(), str(data.get("unit") or "").strip()
    if not name or not unit:
        _fail("Enter a material name and unit.", 422, {"name": "required", "unit": "required"})
    existing = ConstructionMaterial.query.filter_by(organization_id=_org_id()).all()
    match = next((item for item in existing if item.name.casefold() == name.casefold()), None)
    if match:
        if match.active:
            _fail("This material is already registered. Use the existing catalogue record.", 409)
        match.active = True
        match.category = str(data.get("category") or match.category or "General")[:80]
        match.unit = unit[:30]
        match.reorder_level = _num(data.get("reorder_level"), "reorder_level", required=False)
        db.session.commit()
        return jsonify({"material": {"id": match.id, "name": match.name}})
    item = ConstructionMaterial(
        public_id="cm_" + uuid.uuid4().hex[:14], organization_id=_org_id(), name=name[:160],
        category=str(data.get("category") or "General")[:80], unit=unit[:30], item_type="material",
        activity_tags=[], structural_systems=[], stock_on_hand=0,
        reorder_level=_num(data.get("reorder_level"), "reorder_level", required=False), active=True,
    )
    db.session.add(item)
    db.session.commit()
    return jsonify({"material": {"id": item.id, "name": item.name}}), 201


@construction_bp.post("/api/sites/<site_id>/resources/requests")
def construction_resource_request_create(site_id):
    site = _site_or_404(site_id)
    _resource_require("construction.resources.request", site)
    data = request.get_json(silent=True) or {}
    activity = _activity_for_site(site, data.get("activity_id"))
    items = data.get("items") or []
    if not items:
        _fail("Add at least one requested resource.", 422, {"items": "required"})
    clean_items = []
    for index, item in enumerate(items):
        kind = str(item.get("resource_type") or "material").lower()
        if kind not in {"material", "equipment"}:
            _fail("Choose a material or equipment item.", 422, {f"items[{index}]": "invalid type"})
        quantity = _num(item.get("quantity"), f"items[{index}].quantity", minimum=0.000001)
        unit = str(item.get("unit") or "unit").strip()[:30]
        resource_id = str(item.get("resource_id") or "").strip()
        resource_name = str(item.get("name") or "").strip()[:160]
        if kind == "material":
            material = None
            if resource_id:
                try:
                    material = ConstructionMaterial.query.filter_by(id=int(resource_id), organization_id=_org_id(), active=True).first()
                except (TypeError, ValueError):
                    material = None
            elif resource_name:
                material = next((candidate for candidate in ConstructionMaterial.query.filter_by(organization_id=_org_id()).all()
                                 if candidate.name.casefold() == resource_name.casefold() and candidate.active), None)
                if material is None:
                    if not unit:
                        _fail("Enter a unit for the new material requirement.", 422, {f"items[{index}].unit": "required"})
                    material = ConstructionMaterial(
                        public_id="cm_" + uuid.uuid4().hex[:14], organization_id=_org_id(), name=resource_name,
                        category="Requested", unit=unit, item_type="material", activity_tags=[], structural_systems=[],
                        stock_on_hand=0, reorder_level=0, active=True,
                    )
                    db.session.add(material)
                    db.session.flush()
            if not material:
                _fail("Choose a catalogue material or enter a new material name.", 422, {f"items[{index}].resource_id": "invalid"})
            resource_id, resource_name, unit = str(material.id), material.name, unit or material.unit
        elif not resource_name:
            _fail("Enter the requested equipment name.", 422, {f"items[{index}].name": "required"})
        clean_items.append({"resource_type": kind, "resource_id": resource_id, "name": resource_name,
                            "quantity": quantity, "unit": unit, "specifications": str(item.get("specifications") or "")[:1000],
                            "issued_quantity": 0.0, "returned_quantity": 0.0, "consumed_quantity": 0.0, "wasted_quantity": 0.0})
    title = "Resource request" + (f" for {activity.title}" if activity else "")
    row = ConstructionRecord(
        public_id="rr_" + uuid.uuid4().hex[:14], organization_id=_org_id(), site_id=site.id,
        record_type="resource-requests", title=title, status="submitted",
        payload={"activity_id": activity.public_id if activity else "", "activity_title": activity.title if activity else "",
                 "remarks": str(data.get("remarks") or "")[:1200], "items": clean_items,
                 "requested_by": _actor(), "foreman_completion": "", "shortage_note": ""},
        created_by_id=g.construction_user.id,
    )
    db.session.add(row)
    db.session.commit()
    return jsonify({"request": _resource_record_dict(row)}), 201


@construction_bp.patch("/api/sites/<site_id>/resources/requests/<request_id>")
def construction_resource_request_update(site_id, request_id):
    site = _site_or_404(site_id)
    row = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, public_id=request_id, record_type="resource-requests"
    ).with_for_update().first()
    if not row:
        _fail("The resource request was not found.", 404)
    data = request.get_json(silent=True) or {}
    action = str(data.get("action") or "").lower()
    if action == "completion":
        _resource_require("construction.resources.request", site)
    elif action == "shortage":
        if not (_resource_can("construction.materials.issue", site) or _resource_can("construction.equipment.manage", site)):
            _resource_require("construction.resources.request", site)
    payload = dict(row.payload or {})
    if action == "completion":
        payload["foreman_completion"] = str(data.get("note") or "Work completed")[:1200]
        row.status = "work_completed"
    elif action == "shortage":
        note = str(data.get("note") or "").strip()
        if not note:
            _fail("Describe the additional requirement or shortage.", 422, {"note": "required"})
        payload["shortage_note"] = note[:1200]
        row.status = "shortage_reported"
    else:
        _fail("Choose completion or shortage reporting.", 422)
    row.payload = payload
    flag_modified(row, "payload")
    db.session.commit()
    return jsonify({"request": _resource_record_dict(row)})


@construction_bp.post("/api/sites/<site_id>/resources/transactions")
def construction_resource_transaction_create(site_id):
    site = _site_or_404(site_id)
    data = request.get_json(silent=True) or {}
    tx_type = str(data.get("type") or "").lower()
    if tx_type in {"issue", "return", "receive"}:
        _resource_require("construction.materials.issue" if tx_type == "issue" else "construction.materials.receive", site)
    elif tx_type in {"consume", "waste"}:
        _resource_require("construction.resources.report_usage", site)
    else:
        _fail("Choose a valid material transaction type.", 422)
    try:
        material = ConstructionMaterial.query.filter_by(id=int(data.get("material_id")), organization_id=_org_id(), active=True).with_for_update().first()
    except (TypeError, ValueError):
        material = None
    if not material:
        _fail("Material not found in this organization.", 404)
    quantity = _num(data.get("quantity"), "quantity", minimum=0.000001)
    idempotency_key = str(data.get("idempotency_key") or "").strip()[:100]
    if idempotency_key:
        duplicate = ConstructionResourceTransaction.query.filter_by(
            organization_id=_org_id(), source_type="resource_action", source_id=idempotency_key,
            resource_id=str(material.id),
        ).first()
        if duplicate:
            return jsonify({"transaction": _resource_tx_dict(duplicate), "stock": float(material.stock_on_hand or 0), "duplicate": True})
    activity = _activity_for_site(site, data.get("activity_id"))
    issue = None
    if tx_type == "issue":
        if quantity > float(material.stock_on_hand or 0) + 1e-9:
            _fail("There is not enough available stock for this issue.", 409, {"quantity": "exceeds available stock"})
    elif tx_type in {"return", "consume", "waste"}:
        issue = ConstructionResourceTransaction.query.filter_by(
            organization_id=_org_id(), site_id=site.id, public_id=str(data.get("issue_id") or ""),
            material_id=material.id, transaction_type="issue",
        ).with_for_update().first()
        if not issue:
            _fail("Select an original issue for reconciliation.", 422, {"issue_id": "required"})
        related = ConstructionResourceTransaction.query.filter_by(
            organization_id=_org_id(), site_id=site.id, issue_id=issue.public_id,
        ).all()
        reconciled = sum(float(row.quantity or 0) for row in related if row.transaction_type in {"return", "consume", "waste"})
        if quantity > float(issue.quantity) - reconciled + 1e-9:
            _fail("The quantity exceeds the unreconciled issued amount.", 422, {"quantity": "exceeds remaining issue"})
    request_row = None
    if data.get("request_id"):
        request_row = ConstructionRecord.query.filter_by(
            organization_id=_org_id(), site_id=site.id, public_id=str(data["request_id"]), record_type="resource-requests"
        ).with_for_update().first()
        if not request_row:
            _fail("The linked resource request was not found.", 404)
    request_line = None
    request_payload = dict(request_row.payload or {}) if request_row else {}
    if request_row and tx_type == "issue":
        request_line = next((line for line in request_payload.get("items", [])
                             if line.get("resource_type") == "material" and str(line.get("resource_id")) == str(material.id)), None)
        if not request_line:
            _fail("The selected material is not part of this resource request.", 422)
        remaining = max(0, float(request_line.get("quantity") or 0) - float(request_line.get("issued_quantity") or 0))
        if quantity > remaining + 1e-9:
            _fail("The issue exceeds the remaining requested quantity.", 422, {"quantity": "exceeds request balance"})
    if tx_type == "return":
        material.stock_on_hand = float(material.stock_on_hand or 0) + quantity
    elif tx_type == "issue":
        material.stock_on_hand = float(material.stock_on_hand or 0) - quantity
    elif tx_type == "receive":
        material.stock_on_hand = float(material.stock_on_hand or 0) + quantity
    row = ConstructionResourceTransaction(
        public_id="rt_" + uuid.uuid4().hex[:14], organization_id=_org_id(), site_id=site.id,
        material_id=material.id, resource_type="material", resource_id=str(material.id),
        transaction_type=tx_type, quantity=quantity, unit=material.unit,
        activity_id=activity.public_id if activity else (issue.activity_id if issue else ""),
        recipient=str(data.get("recipient") or "")[:160], request_id=request_row.public_id if request_row else (issue.request_id if issue else ""),
        issue_id=issue.public_id if issue else None, notes=str(data.get("notes") or "")[:1200],
        source_type="resource_action" if idempotency_key else None, source_id=idempotency_key or None,
        created_by_id=g.construction_user.id,
    )
    db.session.add(row)
    if request_row and tx_type == "issue":
        request_line["issued_quantity"] = float(request_line.get("issued_quantity") or 0) + quantity
    elif request_row and tx_type in {"consume", "waste", "return"}:
        request_line = next((line for line in request_payload.get("items", [])
                             if line.get("resource_type") == "material" and str(line.get("resource_id")) == str(material.id)), None)
        if request_line:
            field = {"consume": "consumed_quantity", "waste": "wasted_quantity", "return": "returned_quantity"}[tx_type]
            request_line[field] = float(request_line.get(field) or 0) + quantity
    if request_row:
        request_row.payload = request_payload
        flag_modified(request_row, "payload")
        lines = request_payload.get("items") or []
        request_row.status = "fulfilled" if lines and all(float(x.get("issued_quantity") or 0) >= float(x.get("quantity") or 0)
                                                           for x in lines) else ("partially_fulfilled" if any(float(x.get("issued_quantity") or 0) > 0 for x in lines) else request_row.status)
    db.session.commit()
    return jsonify({"transaction": _resource_tx_dict(row), "stock": material.stock_on_hand,
                    "request": _resource_record_dict(request_row) if request_row else None}), 201


@construction_bp.post("/api/sites/<site_id>/resources/equipment")
def construction_resource_equipment_create(site_id):
    site = _site_or_404(site_id)
    _resource_require("construction.equipment.manage", site)
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if not name:
        _fail("Enter an equipment name.", 422, {"name": "required"})
    row = ConstructionRecord(
        public_id="eq_" + uuid.uuid4().hex[:14], organization_id=_org_id(), site_id=site.id,
        record_type="equipment", title=name[:180], status=("under_maintenance" if str(data.get("condition") or "").lower() in {"under maintenance", "maintenance"} else "unavailable" if str(data.get("condition") or "").lower() == "unavailable" else "available"),
        payload={"category": str(data.get("category") or "")[:80], "identifier": str(data.get("identifier") or "")[:80],
                 "condition": str(data.get("condition") or "serviceable")[:40], "notes": str(data.get("notes") or "")[:1000],
                 "assigned_to": "", "activity_id": ""}, created_by_id=g.construction_user.id,
    )
    db.session.add(row)
    db.session.commit()
    return jsonify({"equipment": _resource_record_dict(row)}), 201


@construction_bp.post("/api/sites/<site_id>/resources/equipment/<equipment_id>/assignment")
def construction_resource_equipment_assignment(site_id, equipment_id):
    site = _site_or_404(site_id)
    _resource_require("construction.equipment.manage", site)
    row = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, public_id=equipment_id, record_type="equipment"
    ).with_for_update().first()
    if not row:
        _fail("Equipment not found for this site.", 404)
    data = request.get_json(silent=True) or {}
    action = str(data.get("action") or "").lower()
    payload = dict(row.payload or {})
    request_row = None
    request_payload = {}
    request_line = None
    if data.get("request_id"):
        request_row = ConstructionRecord.query.filter_by(
            organization_id=_org_id(), site_id=site.id, public_id=str(data["request_id"]), record_type="resource-requests"
        ).with_for_update().first()
        if not request_row:
            _fail("The linked resource request was not found.", 404)
        request_payload = dict(request_row.payload or {})
        request_line = next((line for line in request_payload.get("items", [])
                             if line.get("resource_type") == "equipment" and line.get("name", "").casefold() == row.title.casefold()), None)
        if not request_line:
            _fail("This equipment is not part of the selected resource request.", 422)
    if action == "issue":
        if row.status != "available":
            _fail("Only available equipment can be assigned.", 409)
        activity = _activity_for_site(site, data.get("activity_id"))
        if request_line and float(request_line.get("issued_quantity") or 0) + 1 > float(request_line.get("quantity") or 0) + 1e-9:
            _fail("The request quantity is already fulfilled.", 409)
        payload.update(assigned_to=str(data.get("recipient") or "")[:160], activity_id=activity.public_id if activity else "")
        row.status = "assigned"
        issue_tx = ConstructionResourceTransaction(
            public_id="rt_" + uuid.uuid4().hex[:14], organization_id=_org_id(), site_id=site.id,
            resource_type="equipment", resource_id=row.public_id, transaction_type="issue", quantity=1, unit="asset",
            activity_id=activity.public_id if activity else "", recipient=payload["assigned_to"],
            request_id=request_row.public_id if request_row else "", notes="Equipment assigned", created_by_id=g.construction_user.id,
        )
        db.session.add(issue_tx)
        if request_line:
            request_line["issued_quantity"] = float(request_line.get("issued_quantity") or 0) + 1
    elif action == "return":
        if row.status != "assigned":
            _fail("Only assigned equipment can be returned.", 409)
        payload.update(assigned_to="", activity_id="")
        row.status = "available"
        issue_tx = ConstructionResourceTransaction.query.filter_by(
            organization_id=_org_id(), site_id=site.id, resource_type="equipment", resource_id=row.public_id,
            transaction_type="issue",
        ).order_by(ConstructionResourceTransaction.created_at.desc()).with_for_update().first()
        if issue_tx:
            db.session.add(ConstructionResourceTransaction(
                public_id="rt_" + uuid.uuid4().hex[:14], organization_id=_org_id(), site_id=site.id,
                resource_type="equipment", resource_id=row.public_id, transaction_type="return", quantity=1, unit="asset",
                activity_id=issue_tx.activity_id, recipient=payload.get("assigned_to", ""), request_id=issue_tx.request_id or "",
                issue_id=issue_tx.public_id, notes="Equipment returned", created_by_id=g.construction_user.id,
            ))
    elif action == "status":
        next_status = str(data.get("status") or "").lower()
        if next_status not in {"available", "under_maintenance", "unavailable"}:
            _fail("Choose available, under maintenance or unavailable.", 422)
        if row.status == "assigned":
            _fail("Return assigned equipment before changing its status.", 409)
        row.status = next_status
    else:
        _fail("Choose issue or return equipment.", 422)
    row.payload = payload
    flag_modified(row, "payload")
    if request_row:
        request_row.payload = request_payload
        flag_modified(request_row, "payload")
        lines = request_payload.get("items") or []
        request_row.status = "fulfilled" if lines and all(float(line.get("issued_quantity") or 0) >= float(line.get("quantity") or 0) for line in lines) else "partially_fulfilled"
    db.session.commit()
    return jsonify({"equipment": _resource_record_dict(row)})


def _record_dict(row):
    return {
        **(row.payload or {}),
        "id": row.public_id,
        "site_id": row.site.public_id,
        "type": row.record_type,
        "title": row.title,
        "status": row.status,
        "created_at": row.created_at.isoformat() + "Z",
        "updated_at": row.updated_at.isoformat() + "Z",
    }


def _floor_label(floor_number):
    if floor_number == 1:
        return "Ground floor"
    ordinal = floor_number - 1
    suffix = "th"
    if ordinal % 100 not in (11, 12, 13):
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(ordinal % 10, "th")
    superscript = {"st": "ˢᵗ", "nd": "ⁿᵈ", "rd": "ʳᵈ", "th": "ᵗʰ"}[suffix]
    return "{}{} floor".format(ordinal, superscript)


def _create_floor_template(site_row, phase_row, floor_number, cursor, duration, predecessor_id):
    floor_title = _floor_label(floor_number)
    floor_group = ConstructionRecord(
        public_id="task_" + uuid.uuid4().hex[:12],
        organization_id=site_row.organization_id,
        site_id=site_row.id,
        record_type="tasks",
        title=floor_title,
        status="planned",
        payload={
            "order": floor_number - 1, "phase_id": phase_row.public_id,
            "parent_id": None, "is_group": True, "template_node": "floor",
            "template_title": floor_title, "floor_number": floor_number,
            "settings": {}, "inherit_settings": True,
            "description": "Baseline floor template for Structural works.",
        },
        created_by_id=g.construction_user.id,
    )
    db.session.add(floor_group)
    db.session.flush()
    activity_order = 0
    for title in ("Columns and structure", "Beams and slab"):
        finish = cursor + timedelta(days=duration - 1)
        task = ConstructionRecord(
            public_id="task_" + uuid.uuid4().hex[:12],
            organization_id=site_row.organization_id,
            site_id=site_row.id,
            record_type="tasks",
            title=title,
            status="planned",
            payload={
                "order": activity_order, "phase_id": phase_row.public_id,
                "parent_id": floor_group.public_id, "template_node": "activity",
                "floor_number": floor_number,
                "description": "Baseline activity for Structural works.",
                "start_date": cursor.isoformat(), "due_date": finish.isoformat(),
                "duration": duration, "progress": 0,
                "dependencies": [predecessor_id] if predecessor_id else [],
                "settings": {}, "inherit_settings": True,
            },
            created_by_id=g.construction_user.id,
        )
        db.session.add(task)
        db.session.flush()
        predecessor_id = task.public_id
        cursor = finish + timedelta(days=1)
        activity_order += 1
    for category_order, (category, activities) in enumerate(FLOOR_WORK_TEMPLATE):
        category_group = ConstructionRecord(
            public_id="task_" + uuid.uuid4().hex[:12],
            organization_id=site_row.organization_id,
            site_id=site_row.id,
            record_type="tasks",
            title=category,
            status="planned",
            payload={
                "order": category_order + 2, "phase_id": phase_row.public_id,
                "parent_id": floor_group.public_id, "is_group": True,
                "template_node": "work-category", "floor_number": floor_number,
                "settings": {}, "inherit_settings": True,
                "description": "Baseline work category for Structural works.",
            },
            created_by_id=g.construction_user.id,
        )
        db.session.add(category_group)
        db.session.flush()
        for category_activity_order, title in enumerate(activities):
            finish = cursor + timedelta(days=duration - 1)
            task = ConstructionRecord(
                public_id="task_" + uuid.uuid4().hex[:12],
                organization_id=site_row.organization_id,
                site_id=site_row.id,
                record_type="tasks",
                title=title,
                status="planned",
                payload={
                    "order": category_activity_order, "phase_id": phase_row.public_id,
                    "parent_id": category_group.public_id,
                    "template_node": "activity", "floor_number": floor_number,
                    "description": "Baseline activity for Structural works.",
                    "start_date": cursor.isoformat(), "due_date": finish.isoformat(),
                    "duration": duration, "progress": 0,
                    "dependencies": [predecessor_id] if predecessor_id else [],
                    "settings": {}, "inherit_settings": True,
                },
                created_by_id=g.construction_user.id,
            )
            db.session.add(task)
            db.session.flush()
            predecessor_id = task.public_id
            cursor = finish + timedelta(days=1)
    return cursor, predecessor_id


def _validate_record(payload):
    errors = []
    title = payload.get("title") or payload.get("name") or payload.get("activity") or payload.get("material")
    if not isinstance(title, str) or not title.strip():
        errors.append("A title or name is required.")
    for field in ("quantity", "amount", "budget", "estimated_cost", "actual_cost", "hours", "percent", "progress", "duration"):
        if field in payload and payload[field] not in (None, ""):
            try:
                value = float(payload[field])
                if not math.isfinite(value) or value < 0 or (field in ("percent", "progress") and value > 100):
                    raise ValueError()
            except (TypeError, ValueError):
                errors.append("{} must be a valid non-negative number{}.".format(
                    field.replace("_", " ").title(), " between 0 and 100" if field in ("percent", "progress") else ""
                ))
    for field, value in payload.items():
        if field.endswith("_date") or field in ("date", "due_date", "required_date"):
            if value:
                try:
                    date.fromisoformat(str(value)[:10])
                except (TypeError, ValueError):
                    errors.append("{} must be a valid date.".format(field.replace("_", " ").title()))
    if payload.get("priority") and payload["priority"] not in ("Low", "Medium", "High", "Urgent"):
        errors.append("Priority must be Low, Medium, High, or Urgent.")
    if "status" in payload and (not isinstance(payload["status"], str) or payload["status"] not in RECORD_STATUSES):
        errors.append("Choose a valid construction record status.")
    if "settings" in payload:
        settings = payload["settings"]
        if not isinstance(settings, dict) or len(settings) > 50:
            errors.append("Template settings must be an object with no more than 50 entries.")
        elif any(
            not isinstance(key, str) or not key.strip() or len(key) > 80
            or not isinstance(value, (str, int, float, bool, type(None)))
            or isinstance(value, float) and not math.isfinite(value)
            or len(str(value)) > 500
            for key, value in settings.items()
        ):
            errors.append("Template setting names and values must be valid text.")
    if "inherit_settings" in payload and not isinstance(payload["inherit_settings"], bool):
        errors.append("Inherit settings must be true or false.")
    return errors


def _plan_records(site_row):
    rows = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site_row.id,
    ).filter(ConstructionRecord.record_type.in_(
        ("project-setup", "phases", "tasks", "milestones")
    )).all()
    records = [_record_dict(row) for row in rows]
    records.sort(key=lambda item: (item.get("order", 0), item.get("created_at", "")))
    phases = [item for item in records if item["type"] == "phases"]
    activities = [item for item in records if item["type"] == "tasks"]
    phase_by_id = {item["id"]: item for item in phases}
    activity_by_id = {item["id"]: item for item in activities}
    for phase in phases:
        effective = phase.get("base_settings") if isinstance(phase.get("base_settings"), dict) else {}
        effective = dict(effective)
        if isinstance(phase.get("settings"), dict):
            effective.update(phase["settings"])
        phase["effective_settings"] = effective

    def effective_settings(activity, visiting=None):
        if "effective_settings" in activity:
            return activity["effective_settings"]
        visiting = set() if visiting is None else visiting
        if activity["id"] in visiting:
            return {}
        visiting.add(activity["id"])
        payload = activity
        inherited = {}
        if payload.get("inherit_settings", True):
            parent_id = payload.get("parent_id")
            if parent_id and parent_id in activity_by_id:
                inherited.update(effective_settings(activity_by_id[parent_id], visiting))
            else:
                phase = phase_by_id.get(payload.get("phase_id"))
                if phase:
                    inherited.update(phase.get("effective_settings") or {})
        inherited.update(payload.get("settings") if isinstance(payload.get("settings"), dict) else {})
        activity["effective_settings"] = inherited
        return inherited

    for activity in activities:
        effective_settings(activity)
    return {
        "setup": next((item for item in records if item["type"] == "project-setup"), None),
        "phases": phases,
        "activities": activities,
        "milestones": [item for item in records if item["type"] == "milestones"],
        "progress": site_row.progress,
        "current_phase": site_row.current_phase or "Not set",
    }


def _phase_position_index(value, count):
    """Return a zero-based phase position, accepting a number, first, or last."""
    normalized = str(value if value is not None else "last").strip().lower()
    if normalized == "first":
        return 0
    if normalized == "last":
        return max(0, count - 1)
    if not normalized.isdigit():
        return None
    position = int(normalized)
    if position < 1 or position > count:
        return None
    return position - 1


def _reorder_phase_records(site_row, phase_row, requested_position):
    rows = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site_row.id,
        record_type="phases",
    ).all()

    def order_key(row):
        payload = row.payload or {}
        try:
            order = float(payload.get("order", 0))
        except (TypeError, ValueError):
            order = 0
        return order, row.created_at.isoformat() if row.created_at else ""

    rows.sort(key=order_key)
    rows = [row for row in rows if row.id != phase_row.id]
    count = len(rows) + 1
    index = _phase_position_index(requested_position, count)
    if index is None:
        return "Enter a phase position from 1 to {}, or use first or last.".format(count)
    rows.insert(index, phase_row)
    for order, row in enumerate(rows):
        payload = dict(row.payload or {})
        payload.pop("position", None)
        payload["order"] = order
        row.payload = payload
    return None


def _validate_plan_links(site_row, record_type, payload, record=None):
    """Keep activity hierarchy and dependency references inside this site."""
    if record_type == "tasks":
        phase_id = payload.get("phase_id")
        phase = ConstructionRecord.query.filter_by(
            organization_id=g.construction_organization_id, site_id=site_row.id,
            public_id=phase_id, record_type="phases",
        ).first() if phase_id else None
        if phase_id and not phase:
            return "Choose a phase from this project."
        parent_id = payload.get("parent_id")
        if parent_id:
            parent = ConstructionRecord.query.filter_by(
                organization_id=g.construction_organization_id, site_id=site_row.id,
                public_id=parent_id, record_type="tasks",
            ).first()
            if not parent:
                return "Choose a parent activity from this project."
            if parent.public_id == (record.public_id if record else None):
                return "An activity cannot be its own parent."
            if ((parent.payload or {}).get("phase_id") or None) != (phase_id or None):
                return "A parent activity must be in the same phase."
            ancestor_id = (parent.payload or {}).get("parent_id")
            while ancestor_id:
                if record and ancestor_id == record.public_id:
                    return "An activity cannot be nested inside its own subtask."
                ancestor = ConstructionRecord.query.filter_by(
                    organization_id=g.construction_organization_id, site_id=site_row.id,
                    public_id=ancestor_id, record_type="tasks",
                ).first()
                ancestor_id = (ancestor.payload or {}).get("parent_id") if ancestor else None
        dependencies = payload.get("dependencies") or []
        if not isinstance(dependencies, list):
            return "Choose dependencies from the project activity list."
        for dependency_id in dependencies:
            if dependency_id == (record.public_id if record else None):
                return "An activity cannot depend on itself."
            dependency = ConstructionRecord.query.filter_by(
                organization_id=g.construction_organization_id, site_id=site_row.id,
                public_id=dependency_id, record_type="tasks",
            ).first()
            if not dependency:
                return "A dependency must be an activity from this project."
            if record:
                pending = [dependency]
                visited = set()
                while pending:
                    dependency_row = pending.pop()
                    if dependency_row.public_id == record.public_id:
                        return "This dependency would create a circular schedule."
                    if dependency_row.public_id in visited:
                        continue
                    visited.add(dependency_row.public_id)
                    dependency_ids = (dependency_row.payload or {}).get("dependencies") or []
                    if isinstance(dependency_ids, list):
                        pending.extend(ConstructionRecord.query.filter(
                            ConstructionRecord.organization_id == g.construction_organization_id,
                            ConstructionRecord.site_id == site_row.id,
                            ConstructionRecord.record_type == "tasks",
                            ConstructionRecord.public_id.in_(dependency_ids),
                        ).all())
    if record_type == "milestones" and payload.get("phase_id"):
        phase = ConstructionRecord.query.filter_by(
            organization_id=g.construction_organization_id, site_id=site_row.id,
            public_id=payload["phase_id"], record_type="phases",
        ).first()
        if not phase:
            return "Choose a phase from this project."
    if record_type == "annotations" and payload.get("activity_id"):
        activity = ConstructionRecord.query.filter_by(
            organization_id=g.construction_organization_id, site_id=site_row.id,
            public_id=payload["activity_id"], record_type="tasks",
        ).first()
        if not activity:
            return "Choose an activity from this project."
    return None


def _generate_baseline(site_row, setup):
    existing = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site_row.id,
        record_type="tasks",
    ).first()
    if existing:
        return None

    try:
        floors = int(setup.get("floors") or 1)
        if not 1 <= floors <= 40:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError("Number of floors must be between 1 and 40.")
    project_type = str(setup.get("project_type") or site_row.project_type).lower()
    basement = str(setup.get("basement") or "no").lower() in ("yes", "true", "1")
    roof_type = str(setup.get("roof_type") or "Pitched roof")
    structural_system = str(setup.get("structural_system") or "Reinforced concrete")
    building_type = str(setup.get("building_type") or "Other")
    floor_area = setup.get("floor_area") or ""
    start = site_row.start_date or date.today()
    end = site_row.expected_completion

    phases = [
        ("Pre-construction", ["Approvals and permits", "Site survey", "Site setting out", "Site preparation"]),
        ("Foundation", (["Basement excavation", "Basement structure"] if basement else []) + [
            "Excavation", "Foundation preparation", "Reinforcement and formwork", "Foundation concrete", "Backfilling", "Ground floor slab"
        ]),
    ]
    floor_work = FLOOR_WORK_TEMPLATE
    if project_type != "infrastructure":
        phases.append(("Structural works", []))
        phases.extend([
            ("Roofing", ["Roof structure ({})".format(roof_type), "Roof covering", "Gutters and rainwater goods"]),
        ])
    else:
        phases.append(("Infrastructure works", ["Earthworks", "Drainage", "Structures", "Surfacing", "Road furniture and safety works"]))
    phases.extend([
        ("External works", ["Drainage and utilities", "Paving", "Boundary works", "Landscaping"]),
        ("Inspection and handover", ["Inspections", "Snagging and defect correction", "Final inspection", "Handover"]),
    ])

    # Distribute the baseline across the project window (or a simple 180-day
    # planning window) so schedule dates are useful from the first view.
    total_activities = sum(len(items) for _, items in phases)
    if project_type != "infrastructure":
        total_activities += floors * sum(len(items) for _, items in floor_work)
    available_days = max(30, (end - start).days) if end else 180
    per_activity = max(1, available_days // max(1, total_activities))
    cursor = start
    predecessor_id = None
    phase_rows = []
    for phase_order, (phase_name, activities) in enumerate(phases):
        phase_row = ConstructionRecord(
            public_id="phase_" + uuid.uuid4().hex[:12],
            organization_id=site_row.organization_id,
            site_id=site_row.id,
            record_type="phases",
            title=phase_name,
            status="planned",
            payload={"order": phase_order, "progress": 0},
            created_by_id=g.construction_user.id,
        )
        db.session.add(phase_row)
        db.session.flush()
        phase_rows.append(phase_row)
        if phase_name == "Structural works" and project_type != "infrastructure":
            phase_row.payload = {
                "order": phase_order,
                "progress": 0,
                "base_settings": {
                    "structural_system": structural_system,
                    "building_type": building_type,
                    "floor_area": str(floor_area),
                },
            }
            for floor_number in range(1, floors + 1):
                cursor, predecessor_id = _create_floor_template(
                    site_row, phase_row, floor_number, cursor, per_activity, predecessor_id
                )
            milestone = ConstructionRecord(
                public_id="mile_" + uuid.uuid4().hex[:12],
                organization_id=site_row.organization_id,
                site_id=site_row.id,
                record_type="milestones",
                title="{} complete".format(phase_name),
                status="planned",
                payload={"order": phase_order, "phase_id": phase_row.public_id,
                         "target_date": (cursor - timedelta(days=1)).isoformat(),
                         "manual": False},
                created_by_id=g.construction_user.id,
            )
            db.session.add(milestone)
            continue
        if phase_name == "Roofing":
            phase_row.payload = {
                "order": phase_order, "progress": 0,
                "base_settings": {"roof_type": roof_type},
            }
        for activity_order, title in enumerate(activities):
            duration = max(1, per_activity)
            finish = cursor + timedelta(days=duration - 1)
            task = ConstructionRecord(
                public_id="task_" + uuid.uuid4().hex[:12],
                organization_id=site_row.organization_id,
                site_id=site_row.id,
                record_type="tasks",
                title=title,
                status="planned",
                payload={
                    "order": activity_order,
                    "phase_id": phase_row.public_id,
                    "parent_id": None,
                    "description": "Baseline activity for {}.".format(phase_name),
                    "start_date": cursor.isoformat(),
                    "due_date": finish.isoformat(),
                    "duration": duration,
                    "progress": 0,
                    "dependencies": [predecessor_id] if predecessor_id else [],
                    "structural_system": structural_system if phase_name == "Structural works" else "",
                    "building_type": building_type,
                    "floor_area": floor_area,
                    "settings": {},
                    "inherit_settings": True,
                },
                created_by_id=g.construction_user.id,
            )
            db.session.add(task)
            db.session.flush()
            predecessor_id = task.public_id
            cursor = finish + timedelta(days=1)
        milestone = ConstructionRecord(
            public_id="mile_" + uuid.uuid4().hex[:12],
            organization_id=site_row.organization_id,
            site_id=site_row.id,
            record_type="milestones",
            title="{} complete".format(phase_name),
            status="planned",
            payload={"order": phase_order, "phase_id": phase_row.public_id,
                     "target_date": (cursor - timedelta(days=1)).isoformat(),
                     "manual": False},
            created_by_id=g.construction_user.id,
        )
        db.session.add(milestone)

    setup_row = ConstructionRecord(
        public_id="setup_" + uuid.uuid4().hex[:12],
        organization_id=site_row.organization_id,
        site_id=site_row.id,
        record_type="project-setup",
        title="Project setup",
        status="completed",
        payload={
            "project_type": project_type, "building_type": building_type,
            "floors": floors, "basement": "yes" if basement else "no",
            "roof_type": roof_type, "structural_system": structural_system,
            "floor_area": floor_area,
        },
        created_by_id=g.construction_user.id,
    )
    db.session.add(setup_row)
    site_row.current_phase = phase_rows[0].title if phase_rows else "Pre-construction"
    _refresh_site_progress(site_row)
    return True


@construction_bp.route("/api/sites/<site_id>/planning", methods=["GET", "POST"])
def api_site_planning(site_id):
    site_row = _site_query(site_id).first()
    if not site_row:
        return err("Site not found.", status=404)
    if request.method == "GET":
        return ok(_plan_records(site_row))
    setup = request.get_json(silent=True) or {}
    try:
        generated = _generate_baseline(site_row, setup)
    except ValueError as exc:
        db.session.rollback()
        return err(str(exc), status=422)
    if not generated:
        return err("A baseline already exists. Edit the plan or remove its activities before generating another.", status=409)
    db.session.commit()
    return ok(_plan_records(site_row), status=201)


def _validate_task_assignee(payload):
    """Keep task assignments scoped to active employees in this organization."""
    if "assigned_employee_id" not in payload:
        return None
    raw_id = payload.get("assigned_employee_id")
    if raw_id in (None, ""):
        payload["assigned_employee_id"] = ""
        payload["assigned_to"] = ""
        payload["assigned_employment_type"] = ""
        payload.pop("contract_amount", None)
        return None
    try:
        employee_id = int(raw_id)
    except (TypeError, ValueError):
        return "Choose a valid employee."
    employee = Employee.query.filter_by(
        id=employee_id,
        organization_id=g.construction_organization_id,
    ).first()
    if not employee or str(employee.employment_status or "").lower() != "active":
        return "The selected employee is not active in this organization."
    profile = employee.profile
    module = Module.query.filter_by(id=profile.module_id).first() if profile and profile.module_id else None
    if not profile or str(profile.status or "").lower() != "active":
        return "The selected employee is not active in this organization."
    if not module or module.name.strip().lower() != "construction":
        return "Choose an employee assigned to the Construction module."
    payload["assigned_employee_id"] = employee.id
    payload["assigned_to"] = employee.full_name
    payload["assigned_employment_type"] = profile.employment_type or ""
    if str(profile.employment_type or "").lower() == "contract":
        raw_amount = payload.get("contract_amount")
        if raw_amount in (None, ""):
            raw_amount = profile.payment_amount
        try:
            contract_amount = float(raw_amount or 0)
        except (TypeError, ValueError):
            return "Enter a valid contract amount for this activity."
        if not math.isfinite(contract_amount) or contract_amount <= 0:
            return "Enter a contract amount greater than zero for this activity."
        payload["contract_amount"] = contract_amount
    else:
        payload.pop("contract_amount", None)
    return None

"""
UOMS Construction · Procurement routes
======================================

Paste into the module that already defines ``construction_bp`` (or import the existing
blueprint here). This file does NOT create a Blueprint and does NOT add a database.

Storage: everything lives in the existing ``ConstructionProcurementRecord`` table, one row per
request / quotation / order / delivery, distinguished by ``kind``.

ASSUMED COLUMNS on ConstructionProcurementRecord (adapt the ADJUST-marked lines if yours differ):
    id, organization_id, site_id, kind ('request'|'quotation'|'order'|'delivery'),
    reference (str, nullable), status (str), data (JSON dict), history (JSON list),
    created_by (str, nullable), created_at, updated_at

Conventions used by the frontend (construction_procurement.js):
  * success bodies:  {"request": {...}} / {"order": {...}} / {"quotations": [...]} / {"requests": [...]} ...
  * error bodies:    {"error": "Human readable message", "fields": {"field": "problem"}}
  * materials are referenced by ID ({"item_type": "material", "item_id": 101, ...}); names are resolved
    on the client from /procurement/materials.
Authorization stays authoritative here: see _allow().
"""


# ---- ADJUST: imports from your project -----------------------------------------------------------
# from .extensions import db
# from .models import (ConstructionMaterial, ConstructionSupplier,
#                      ConstructionProcurementRecord, ConstructionRecord)
# from .blueprint import construction_bp, _site_query, get_records
# ---------------------------------------------------------------------------------------------------

REQUEST_STATUSES = {"submitted", "approved", "rejected", "postponed", "cancelled", "abandoned"}
ORDER_STATUSES = {"draft", "sent", "committed", "partially_delivered", "completed", "cancelled"}
ACTIVE_ORDER = {"draft", "sent", "committed", "partially_delivered"}
RECEIVING_ORDER = {"sent", "committed", "partially_delivered"}
OPEN_QUOTE = {"requested", "received", "selected"}
CHANNELS = {"sms", "whatsapp", "email"}
REF_PREFIX = {"request": "MR", "quotation": "RFQ", "order": "PO", "delivery": "DN"}


# ======================================================================================================
# helpers
# ======================================================================================================
class ProcError(Exception):
    def __init__(self, message, status=400, fields=None):
        super().__init__(message)
        self.message, self.status, self.fields = message, status, fields or {}


def _fail(message, status=400, fields=None):
    raise ProcError(message, status, fields)


@construction_bp.errorhandler(ProcError)  # noqa: F821  (existing blueprint)
def _handle_proc_error(err):
    return jsonify({"error": err.message, "fields": err.fields}), err.status


def _org_id():
    return g.construction_organization_id


def _actor():
    u = getattr(g, "construction_user", None)
    return getattr(u, "name", None) or getattr(u, "full_name", None) or getattr(u, "email", None) or "User"


def _allow(action):
    """Backend authority. Map to your RBAC (e.g. g.construction_user.can('procurement.approve'))."""
    check = getattr(getattr(g, "construction_user", None), "can", None)  # ADJUST
    if check and not check(f"procurement.{action}"):
        _fail("You do not have permission to do that.", 403)


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat() if dt else ""


def _num(v, field, minimum=0.0, required=True):
    if v is None or v == "":
        if required:
            _fail("Please check the details and try again.", 422, {field: "required"})
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        _fail("Please check the details and try again.", 422, {field: "must be a number"})
    if not math.isfinite(n) or n < minimum:
        _fail("Please check the details and try again.", 422, {field: f"must be at least {minimum:g}"})
    return n


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        _fail("The request body must be JSON.", 400)
    return data


def _q(kind, site_id):
    site = _site_or_404(site_id)
    return ConstructionProcurementRecord.query.filter_by(  # noqa: F821
        organization_id=_org_id(), site_id=site.id, record_type=kind
    )


def _get(kind, site_id, rid):
    rec = _q(kind, site_id).filter_by(id=rid).first()
    if not rec:
        _fail(f"{kind.capitalize()} not found.", 404)
    return rec


def _history(rec, event):
    rec.history = list(rec.history or []) + [{"at": _iso(_now()), "event": event, "by": _actor()}]
    flag_modified(rec, "history")


def _save(rec, **changes):
    rec.payload = {**(rec.payload or {}), **changes}
    flag_modified(rec, "payload")
    rec.updated_at = _now()


def _commit():
    db.session.commit()  # noqa: F821


def _next_ref(kind, site_id):
    count = _q(kind, site_id).count() + 1
    return f"{REF_PREFIX[kind]}-{date.today().year}-{count:04d}"


def _ser(rec):
    out = dict(rec.data or {})
    out.update(
        id=rec.id, reference=rec.reference, status=rec.status, history=list(rec.history or []),
        created_at=_iso(rec.created_at), created_by=rec.created_by,
    )
    return out


def _new(kind, site_id, status, data, event):
    site = _site_or_404(site_id)
    rec = ConstructionProcurementRecord(  # noqa: F821
        public_id="cpr_" + uuid.uuid4().hex[:16],
        organization_id=_org_id(), site_id=site.id, record_type=kind, status=status, payload=data,
        history=[], created_by=_actor(), created_at=_now(), updated_at=_now(),
        reference=_next_ref(kind, site_id) if kind in REF_PREFIX else None,
    )
    _history(rec, event)
    db.session.add(rec)  # noqa: F821
    db.session.flush()
    return rec


def _material_ids():
    return {m.id for m in ConstructionMaterial.query.filter_by(organization_id=_org_id())}  # noqa: F821


def _clean_items(raw, allowed_ids=None, with_price=False):
    if not isinstance(raw, list) or not raw:
        _fail("Add at least one material.", 422, {"items": "required"})
    out, seen = [], set()
    valid = allowed_ids if allowed_ids is not None else _material_ids()
    for i, it in enumerate(raw):
        item_id = it.get("item_id")
        if item_id not in valid:
            _fail("One of the selected materials is not available.", 422, {f"items[{i}]": "unknown material"})
        if item_id in seen:
            _fail("A material appears more than once.", 422, {f"items[{i}]": "duplicate"})
        seen.add(item_id)
        row = {
            "item_type": "material", "item_id": item_id,
            "quantity": _num(it.get("quantity"), f"items[{i}].quantity", 0.0000001),
            "unit": (it.get("unit") or "")[:20],
        }
        if with_price:
            row["unit_price"] = _num(it.get("unit_price"), f"items[{i}].unit_price", 0, required=False)
        out.append(row)
    return out


def _site_or_404(site_id):
    # Workspace markup and public site routes use the public id. Accept the
    # numeric key as a compatibility fallback for older links.
    site = _site_query(str(site_id)).first()
    if site is None:
        try:
            numeric_site_id = int(site_id)
        except (TypeError, ValueError):
            numeric_site_id = None
        if numeric_site_id is not None:
            site = ConstructionSite.query.filter_by(
                organization_id=_org_id(), id=numeric_site_id, archived_at=None
            ).first()
    if not site:
        _fail("Site not found.", 404)
    return site


def _construction_module_id():
    row = Module.query.filter_by(name="Construction").first()
    return row.id if row else None


def _construction_site_permission(user, site, permission_codes):
    module_id = getattr(g, "construction_module_id", None) or _construction_module_id()
    return bool(
        module_id
        and any(
            has_workspace_permission(
                user,
                code,
                module_id=module_id,
                resource_type="site",
                resource_id=site.id,
            )
            for code in permission_codes
        )
    )


def _construction_site_permission_for_public_id(site_id, permission_codes):
    site = ConstructionSite.query.filter_by(
        public_id=site_id,
        organization_id=_org_id(),
    ).first()
    return bool(
        site
        and _construction_site_permission(
            getattr(g, "construction_user", None),
            site,
            permission_codes,
        )
    )


def _resource_can(code, site):
    """Check the permission against the active construction site scope."""
    return has_workspace_permission(
        getattr(g, "construction_user", None),
        code,
        module_id=_construction_module_id(),
        resource_type="site",
        resource_id=site.id,
    )


def _resource_require(code, site):
    if not _resource_can(code, site):
        _fail("You do not have permission to manage these site resources.", 403)


# ======================================================================================================
# overview + reference data
# ======================================================================================================
@construction_bp.get("/api/sites/<site_id>/procurement")
def procurement_overview(site_id):
    site = _site_or_404(site_id)
    tasks = ConstructionRecord.query.filter_by(
        organization_id=_org_id(), site_id=site.id, record_type="tasks"
    ).order_by(ConstructionRecord.id).all()
    activities = [
        {"id": row.public_id, "name": row.title, "phase": (row.payload or {}).get("phase_name", ""),
         "status": row.status}
        for row in tasks
    ]
    current = next((a for a in activities if str(a.get("status", "")).lower() in {"in_progress", "active", "current"}), None)
    return jsonify({
        "site": {"id": site.id, "name": site.name},
        "organization": {"name": getattr(getattr(site, "organization", None), "name", "")},
        "project": {"structural_system": "", "project_type": site.project_type or ""},
        "current_phase": (current or {}).get("phase", ""),
        "current_activity_id": (current or {}).get("id"),
        "activities": activities,
    })


@construction_bp.get("/api/sites/<site_id>/procurement/materials")
def procurement_materials(site_id):
    _site_or_404(site_id)
    existing = ConstructionMaterial.query.filter_by(organization_id=_org_id(), active=True).all()
    if not existing:
        # Seed the organization catalog from the module's suggestion list once;
        # inventory counts and reorder levels remain owned by Resources.
        for item in SUGGESTED_MATERIALS:
            db.session.add(ConstructionMaterial(
                public_id="cm_" + uuid.uuid4().hex[:14], organization_id=_org_id(),
                name=item["name"], category=item["category"], unit=item["unit"],
                item_type="material", activity_tags=[], structural_systems=[], active=True,
            ))
        db.session.commit()
    rows = ConstructionMaterial.query.filter_by(organization_id=_org_id(), active=True).order_by(ConstructionMaterial.name)  # noqa: F821
    return jsonify({"materials": [
        {"id": m.id, "name": m.name, "unit": getattr(m, "unit", ""), "category": getattr(m, "category", ""),
         "tags": getattr(m, "activity_tags", None) or [], "default_quantity": m.default_quantity,
         "stock_on_hand": m.stock_on_hand, "reorder_level": m.reorder_level}
        for m in rows]})


@construction_bp.get("/api/sites/<site_id>/procurement/suppliers")
def procurement_suppliers(site_id):
    _site_or_404(site_id)
    rows = _construction_suppliers()
    return jsonify({"suppliers": [
        {"id": s.id, "name": s.business_name, "phone": s.phone or "", "email": s.email or "",
         "payment_terms": s.payment_terms or "", "preferred": bool(s.preferred),
         "materials": s.materials or []}
        for s in rows]})


@construction_bp.post("/api/sites/<site_id>/procurement/materials")
def procurement_material_create(site_id):
    _site_or_404(site_id)
    b = _body()
    name = (b.get("name") or "").strip()
    category = (b.get("category") or "General").strip()
    unit = (b.get("unit") or "unit").strip()
    if not name or not unit:
        _fail("Enter a material name and unit.", 422)
    match = next((m for m in ConstructionMaterial.query.filter_by(organization_id=_org_id()).all()
                  if m.name.casefold() == name.casefold()), None)
    if match:
        return jsonify({"material": {"id": match.id, "name": match.name, "category": match.category, "unit": match.unit}})
    row = ConstructionMaterial(
        public_id="cm_" + uuid.uuid4().hex[:14], organization_id=_org_id(), name=name[:160],
        category=category[:80], unit=unit[:30], item_type="material", activity_tags=[],
        structural_systems=[], active=True,
    )
    db.session.add(row)
    db.session.commit()
    return jsonify({"material": {"id": row.id, "name": row.name, "category": row.category, "unit": row.unit}}), 201


def _construction_suppliers():
    """Return active organization suppliers associated with Construction.

    Suppliers without a module association are legacy organization-wide records
    and remain available to this module.
    """
    rows = Supplier.query.filter_by(organization_id=_org_id()).order_by(Supplier.business_name).all()
    construction = Module.query.filter_by(name="Construction").first()
    if not construction:
        return []
    result = []
    for supplier in rows:
        if (supplier.status or "Active").lower() != "active":
            continue
        module_ids = supplier.module_ids or ([supplier.module_id] if supplier.module_id else [])
        if module_ids and construction.id not in module_ids:
            continue
        result.append(supplier)
    return result


# ======================================================================================================
# requests
# ======================================================================================================
@construction_bp.get("/api/sites/<site_id>/procurement/requests")
def procurement_requests(site_id):
    _site_or_404(site_id)
    return jsonify({"requests": [_ser(r) for r in _q("request", site_id).order_by(ConstructionProcurementRecord.id)]})  # noqa: F821


@construction_bp.post("/api/sites/<site_id>/procurement/requests")
def procurement_request_create(site_id):
    _site_or_404(site_id); _allow("request.create")
    b = _body()
    items = _clean_items(b.get("items"))
    data = {
        "items": items, "activity_id": b.get("activity_id"), "note": (b.get("note") or "")[:2000],
        "requested_by": _actor(), "urgent": bool(b.get("urgent", False)), "required_by": b.get("required_by") or "",
    }
    rec = _new("request", site_id, "submitted", data, "Request created")
    _commit()
    return jsonify({"request": _ser(rec)}), 201


@construction_bp.get("/api/sites/<site_id>/procurement/requests/<int:request_id>")
def procurement_request_get(site_id, request_id):
    return jsonify({"request": _ser(_get("request", site_id, request_id))})


@construction_bp.post("/api/sites/<site_id>/procurement/requests/<int:request_id>/approve")
def procurement_request_approve(site_id, request_id):
    _allow("request.approve")
    rec = _get("request", site_id, request_id)
    if rec.status != "submitted":
        _fail("Only submitted requests can be approved.", 409)
    rec.status = "approved"
    _history(rec, "Request approved")
    _commit()
    return jsonify({"request": _ser(rec)})


@construction_bp.post("/api/sites/<site_id>/procurement/requests/<int:request_id>/reject")
def procurement_request_reject(site_id, request_id):
    _allow("request.approve")
    rec = _get("request", site_id, request_id)
    if rec.status != "submitted":
        _fail("Only submitted requests can be rejected.", 409)
    reason = ((request.get_json(silent=True) or {}).get("reason") or "").strip()[:500]
    rec.status = "rejected"
    _history(rec, "Request rejected" + (f": {reason}" if reason else ""))
    _commit()
    return jsonify({"request": _ser(rec)})


def _active_order_for(site_id, request_id):
    return next((o for o in _q("order", site_id) if (o.data or {}).get("request_id") == request_id and o.status != "cancelled"), None)


@construction_bp.patch("/api/sites/<site_id>/procurement/requests/<int:request_id>")
def procurement_request_update(site_id, request_id):
    _allow("request.edit")
    rec = _get("request", site_id, request_id)
    b = _body()
    has_order = _active_order_for(site_id, rec.id) is not None
    if "items" in b:
        if has_order or rec.status not in {"submitted", "approved", "postponed"}:
            _fail("Items can no longer be changed on this request.", 409)
        _save(rec, items=_clean_items(b["items"]))
        _history(rec, "Request edited" + (f": {b['change_summary'][:300]}" if b.get("change_summary") else ""))
    if "note" in b:
        _save(rec, note=(b["note"] or "")[:2000])
    if "urgent" in b:
        _save(rec, urgent=bool(b["urgent"]))
        _history(rec, "Marked urgent" if b["urgent"] else "Urgent flag removed")
    if b.get("status"):
        new = b["status"]
        allowed = {  # current -> allowed next
            "submitted": {"postponed", "cancelled"}, "approved": {"postponed", "cancelled", "abandoned"},
            "postponed": {"submitted", "cancelled"},
        }
        if new not in allowed.get(rec.status, set()) or (has_order and new != rec.status):
            _fail(f"A {rec.status} request cannot be changed to {new}.", 409)
        reason = (b.get("reason") or "").strip()[:500]
        rec.status = new
        _history(rec, ("Request resumed" if new == "submitted" else f"Request {new}") + (f": {reason}" if reason else ""))
    _commit()
    return jsonify({"request": _ser(rec)})


# ======================================================================================================
# quotations
# ======================================================================================================
@construction_bp.get("/api/sites/<site_id>/procurement/quotations")
def procurement_quotations(site_id):
    _site_or_404(site_id)
    return jsonify({"quotations": [_ser(r) for r in _q("quotation", site_id).order_by(ConstructionProcurementRecord.id)]})  # noqa: F821


@construction_bp.post("/api/sites/<site_id>/procurement/quotations")
def procurement_quotation_create(site_id):
    """Creates one 'requested' quotation per supplier. Delivery of the message itself is a separate
    integration (see sendSupplierMessage in the JS); b['delivery'] == 'simulated' is recorded in history."""
    _allow("quotation.request")
    b = _body()
    req = _get("request", site_id, b.get("request_id"))
    if req.status != "approved":
        _fail("Quotations can only be requested for approved requests.", 409)
    if _active_order_for(site_id, req.id):
        _fail("This request already has a purchase order.", 409)
    channel = b.get("channel")
    record_only = bool(b.get("record_only")) and channel == "phone"
    if channel not in CHANNELS and not record_only:
        _fail("Choose how the quotation request will be sent.", 422, {"channel": "invalid"})
    plan = b.get("suppliers") or [{"supplier_id": s} for s in b.get("supplier_ids", [])]
    if not plan:
        _fail("Select at least one supplier.", 422, {"suppliers": "required"})
    valid = {s.id for s in _construction_suppliers()}
    already = {(q.data or {}).get("supplier_id") for q in _q("quotation", site_id)
               if (q.data or {}).get("request_id") == req.id and q.status in OPEN_QUOTE}
    created = []
    for p in plan:
        sid = p.get("supplier_id")
        if sid not in valid:
            _fail("One of the selected suppliers is not available.", 422, {"suppliers": "unknown supplier"})
        if sid in already:
            continue
        label = {"sms": "SMS", "whatsapp": "WhatsApp", "email": "Email", "phone": "phone"}[channel]
        sim = " (simulated)" if b.get("delivery") == "simulated" else ""
        rec = _new("quotation", site_id, "received" if record_only else "requested", {
            "request_id": req.id, "supplier_id": sid, "channel": channel, "message": (p.get("message") or "")[:4000],
            "required_by": b.get("required_by") or "", "requested_at": _iso(_now()), "line_prices": [],
        }, "Quotation recorded from supplier" if record_only else f"Quotation requested via {label}{sim}")
        created.append(rec)
    if not created:
        _fail("Those suppliers have already been asked to quote.", 409)
    _commit()
    return jsonify({"quotations": [_ser(r) for r in created]}), 201


@construction_bp.get("/api/sites/<site_id>/procurement/quotations/<int:quotation_id>")
def procurement_quotation_get(site_id, quotation_id):
    return jsonify({"quotation": _ser(_get("quotation", site_id, quotation_id))})


@construction_bp.patch("/api/sites/<site_id>/procurement/quotations/<int:quotation_id>")
def procurement_quotation_update(site_id, quotation_id):
    _allow("quotation.record")
    rec = _get("quotation", site_id, quotation_id)
    b = _body()
    status = b.get("status")
    request_id = (rec.data or {}).get("request_id")
    if status == "received":
        if rec.status not in {"requested", "received"}:
            _fail("This quotation can no longer be edited.", 409)
        total = _num(b.get("total"), "total", 0.01)
        if not b.get("delivery_date"):
            _fail("Enter the supplier's expected delivery date.", 422, {"delivery_date": "required"})
        prices = [{"item_id": p["item_id"], "unit_price": _num(p.get("unit_price"), "line_prices", 0)}
                  for p in (b.get("line_prices") or [])]
        _save(rec, total=total, delivery_date=b["delivery_date"], payment_terms=(b.get("payment_terms") or "")[:120],
              availability=(b.get("availability") or "")[:40], note=(b.get("note") or "")[:1000], line_prices=prices)
        rec.status = "received"
        _history(rec, f"Quotation received: KES {total:,.0f}")
    elif status == "selected":
        _allow("order.create")
        if rec.status not in {"received", "selected"}:
            _fail("Only a received quotation can be selected.", 409)
        if _active_order_for(site_id, request_id):
            _fail("A purchase order already exists for this request.", 409)
        for other in _q("quotation", site_id):
            if (other.data or {}).get("request_id") == request_id and other.id != rec.id and other.status == "selected":
                other.status = "received"
                _history(other, "Selection changed to another supplier")
        rec.status = "selected"
        _history(rec, "Selected")
    elif status:
        _fail("That status change is not allowed.", 409)
    _commit()
    return jsonify({"quotation": _ser(rec)})


# ======================================================================================================
# orders
# ======================================================================================================
@construction_bp.get("/api/sites/<site_id>/procurement/orders")
def procurement_orders(site_id):
    _site_or_404(site_id)
    return jsonify({"orders": [_ser(r) for r in _q("order", site_id).order_by(ConstructionProcurementRecord.id)]})  # noqa: F821


@construction_bp.post("/api/sites/<site_id>/procurement/orders")
def procurement_order_create(site_id):
    _allow("order.create")
    b = _body()
    req = _get("request", site_id, b.get("request_id"))
    quote = _get("quotation", site_id, b.get("quotation_id")) if b.get("quotation_id") else None
    direct = bool(b.get("direct_order"))
    if req.status != "approved" or (not direct and (not quote or quote.status != "selected" or (quote.data or {}).get("request_id") != req.id)):
        _fail("Select a supplier quotation for this approved request first.", 409)
    if _active_order_for(site_id, req.id):
        _fail("This request already has a purchase order.", 409)
    if not b.get("expected_date"):
        _fail("Set the expected delivery date.", 422, {"expected_date": "required"})
    status = b.get("status", "draft")
    if status not in {"draft", "sent"}:
        _fail("A new order must start as draft or sent.", 422, {"status": "invalid"})
    supplier_id = b.get("supplier_id") if direct else (quote.data or {}).get("supplier_id")
    supplier = next((s for s in _construction_suppliers() if str(s.id) == str(supplier_id)), None)
    if supplier is None:
        _fail("Select an active supplier for this organization.", 422, {"supplier_id": "invalid"})
    supplier_id = supplier.id
    allowed = {i["item_id"] for i in req.data["items"]}
    items = _clean_items(b.get("items"), allowed_ids=allowed, with_price=True)
    data = {
        "request_id": req.id, "quotation_id": quote.id if quote else None, "supplier_id": supplier_id,
        "direct_order": direct,
        "items": items, "expected_date": b["expected_date"], "payment_terms": (b.get("payment_terms") or "")[:120],
        "note": (b.get("note") or "")[:1000], "total": b.get("total"),
        "activity_id": (req.data or {}).get("activity_id"),
    }
    rec = _new("order", site_id, status, data, "Purchase order created")
    if status == "sent":
        _history(rec, "Order sent to supplier (simulated)")
    _commit()
    return jsonify({"order": _ser(rec)}), 201


@construction_bp.get("/api/sites/<site_id>/procurement/orders/<int:order_id>")
def procurement_order_get(site_id, order_id):
    return jsonify({"order": _ser(_get("order", site_id, order_id))})


def _deliveries_of(site_id, order_id):
    return [d for d in _q("delivery", site_id) if (d.data or {}).get("order_id") == order_id]


@construction_bp.patch("/api/sites/<site_id>/procurement/orders/<int:order_id>")
def procurement_order_update(site_id, order_id):
    rec = _get("order", site_id, order_id)
    b = _body()
    new = b.get("status")
    if new:
        transitions = {
            "draft": {"sent", "cancelled"}, "sent": {"committed", "cancelled"},
            "committed": {"cancelled"}, "partially_delivered": {"completed"},
        }
        if new not in transitions.get(rec.status, set()):
            _fail(f"A {rec.status.replace('_', ' ')} order cannot be changed to {new.replace('_', ' ')}.", 409)
        if new == "cancelled" and _deliveries_of(site_id, rec.id):
            _fail("An order with deliveries cannot be cancelled.", 409)
        if new == "committed":
            _save(rec, committed_delivery_date=b.get("committed_delivery_date") or rec.data.get("expected_date"),
                  commitment_note=(b.get("commitment_note") or "")[:300], committed_at=_iso(_now()))
        reason = (b.get("reason") or "").strip()[:500]
        label = {"sent": "Order sent to supplier", "committed": "Supplier committed to deliver", "cancelled": "Order cancelled",
                 "completed": "Order closed" + (" with shortage" if b.get("closed_short") else "")}[new]
        rec.status = new
        _history(rec, b.get("event") or (label + (f": {reason}" if reason else "")))
    elif b.get("event"):
        _history(rec, str(b["event"])[:300])      # e.g. "Balance requested from supplier"
    _commit()
    return jsonify({"order": _ser(rec)})


# ======================================================================================================
# deliveries
# ======================================================================================================
@construction_bp.get("/api/sites/<site_id>/procurement/deliveries")
def procurement_deliveries(site_id):
    _site_or_404(site_id)
    return jsonify({"deliveries": [_ser(r) for r in _q("delivery", site_id).order_by(ConstructionProcurementRecord.id)]})  # noqa: F821


@construction_bp.post("/api/sites/<site_id>/procurement/deliveries")
def procurement_delivery_create(site_id):
    _allow("delivery.receive")
    b = _body()
    order = _get("order", site_id, b.get("order_id"))
    if order.status not in RECEIVING_ORDER:
        _fail("Deliveries can only be recorded against a sent, committed or partially delivered order.", 409)
    if any(d.status == "inspection" for d in _deliveries_of(site_id, order.id)):
        _fail("Inspect the previous delivery before recording another.", 409)
    ordered = {i["item_id"] for i in order.data["items"]}
    rows = []
    for i, it in enumerate(b.get("items") or []):
        if it.get("item_id") not in ordered:
            _fail("A delivered item is not on this order.", 422, {f"items[{i}]": "not on order"})
        received = _num(it.get("received"), f"items[{i}].received")
        damaged = _num(it.get("damaged", 0), f"items[{i}].damaged", required=False) or 0.0
        if damaged > received:
            _fail("Damaged quantity cannot be more than received.", 422, {f"items[{i}].damaged": "exceeds received"})
        if received > 0:
            rows.append({"item_id": it["item_id"], "received": received, "damaged": damaged, "accepted": 0.0,
                         "rejected": 0.0, "over_delivery_action": it.get("over_delivery_action", "")})
    if not rows:
        _fail("Enter the received quantity for at least one item.", 422, {"items": "required"})
    rec = _new("delivery", site_id, "inspection", {
        "order_id": order.id, "items": rows, "received_at": b.get("received_at") or _iso(_now()),
        "delivery_note_ref": (b.get("delivery_note_ref") or "")[:80], "notes": (b.get("notes") or "")[:1000],
    }, "Delivery recorded")
    _commit()
    return jsonify({"delivery": _ser(rec)}), 201


@construction_bp.get("/api/sites/<site_id>/procurement/deliveries/<int:delivery_id>")
def procurement_delivery_get(site_id, delivery_id):
    return jsonify({"delivery": _ser(_get("delivery", site_id, delivery_id))})


def _recalculate_order(site_id, order):
    accepted = {}
    for d in _deliveries_of(site_id, order.id):
        if d.status in {"accepted", "partial"}:
            for it in d.data["items"]:
                accepted[it["item_id"]] = accepted.get(it["item_id"], 0.0) + it["accepted"]
    ordered = {i["item_id"]: i["quantity"] for i in order.data["items"]}
    if all(accepted.get(k, 0) + 1e-9 >= q for k, q in ordered.items()):
        order.status = "completed"
    elif any(v > 0 for v in accepted.values()):
        order.status = "partially_delivered"


@construction_bp.post("/api/sites/<site_id>/procurement/deliveries/<int:delivery_id>/accept")
def procurement_delivery_accept(site_id, delivery_id):
    _allow("delivery.inspect")
    site = _site_or_404(site_id)
    _resource_require("construction.materials.receive", site)
    rec = _get("delivery", site_id, delivery_id)
    if rec.status != "inspection":
        _fail("This delivery has already been inspected.", 409)
    b = _body()
    decision = b.get("decision")
    if decision not in {"accept", "partial", "reject"}:
        _fail("Choose accept, partially accept or reject.", 422, {"decision": "invalid"})
    if decision == "reject":
        _allow("delivery.reject")
    posted = {str(i.get("item_id")): i for i in b.get("items") or []}
    items, tot_rec, tot_acc = [], 0.0, 0.0
    for it in rec.data["items"]:
        p = posted.get(str(it["item_id"]), {})
        acc = _num(p.get("accepted", 0), "accepted", required=False) or 0.0
        rej = _num(p.get("rejected", 0), "rejected", required=False) or 0.0
        if acc + rej > it["received"] + 1e-9:
            _fail("Accepted plus rejected cannot be more than received.", 422, {"items": "exceeds received"})
        items.append({**it, "accepted": acc, "rejected": rej, "damaged_action": p.get("damaged_action", ""),
                      "over_delivery_action": p.get("over_delivery_action") or it.get("over_delivery_action", "")})
        tot_rec += it["received"]; tot_acc += acc
    if decision == "accept" and abs(tot_acc - tot_rec) > 1e-9:
        _fail("To accept, every received unit must be accepted. Use partial acceptance instead.", 422)
    if decision == "reject" and tot_acc > 0:
        _fail("A rejected delivery cannot have accepted quantities.", 422)
    if decision == "partial" and not (0 < tot_acc < tot_rec):
        _fail("Partial acceptance needs some quantities accepted and some not.", 422)
    label = {"accept": "accepted", "partial": "partially accepted", "reject": "rejected"}[decision]
    _save(rec, items=items, condition=(b.get("condition") or "")[:40], quality=(b.get("quality") or "")[:60],
          notes=(b.get("notes") or rec.data.get("notes", ""))[:1000])
    rec.status = {"accept": "accepted", "partial": "partial", "reject": "rejected"}[decision]
    _history(rec, f"Inspection: {label}")
    if decision in {"accept", "partial"}:
        for item_index, item in enumerate(items):
            accepted_quantity = float(item.get("accepted") or 0)
            if accepted_quantity <= 0:
                continue
            try:
                material_id = int(item["item_id"])
            except (TypeError, ValueError):
                _fail("A delivered material no longer exists in the catalogue.", 409)
            material = ConstructionMaterial.query.filter_by(
                id=material_id, organization_id=_org_id(), active=True
            ).with_for_update().first()
            if not material:
                _fail("A delivered material no longer exists in the catalogue.", 409)
            source_id = f"{rec.public_id}:{item_index}:{material.id}"
            already_recorded = ConstructionResourceTransaction.query.filter_by(
                organization_id=_org_id(), source_type="procurement_delivery",
                source_id=source_id, resource_id=str(material.id),
            ).first()
            if not already_recorded:
                material.stock_on_hand = float(material.stock_on_hand or 0) + accepted_quantity
                db.session.add(ConstructionResourceTransaction(
                    public_id="rt_" + uuid.uuid4().hex[:14], organization_id=_org_id(),
                    site_id=site.id, material_id=material.id, resource_type="material",
                    resource_id=str(material.id), transaction_type="receive", quantity=accepted_quantity,
                    unit=material.unit, source_type="procurement_delivery", source_id=source_id,
                    notes=f"Accepted from {rec.reference}", created_by_id=g.construction_user.id,
                ))
    order = _get("order", site_id, rec.data["order_id"])
    _recalculate_order(site_id, order)
    _history(order, f"{rec.reference} {label}")
    _commit()
    return jsonify({"delivery": _ser(rec), "order": _ser(order)})



@construction_bp.route("/api/sites/<site_id>/records/<record_type>", methods=["GET", "POST"])
def api_site_records(site_id, record_type):
    if record_type not in RECORD_TYPES:
        return err("Unknown construction record type.", status=404)
    site_row = _site_query(site_id).first()
    if not site_row:
        return err("Site not found.", status=404)
    if record_type == "resource-requests":
        _resource_require("construction.materials.view" if request.method == "GET" else "construction.resources.request", site_row)
    if request.method == "GET":
        rows = ConstructionRecord.query.filter_by(
            organization_id=g.construction_organization_id,
            site_id=site_row.id,
            record_type=record_type,
        ).all()
        records = [_record_dict(row) for row in rows]
        if record_type in ("tasks", "phases", "milestones"):
            records.sort(key=lambda item: (item.get("order", 0), item.get("created_at", "")))
        else:
            records.sort(key=lambda item: item.get("created_at", ""), reverse=True)
        return ok(records)

    payload = request.get_json(silent=True) or {}
    validation_errors = _validate_record(payload)
    if validation_errors:
        return err(" ".join(validation_errors), status=422, code="validation_error", details={"errors": validation_errors})
    link_error = _validate_plan_links(site_row, record_type, payload)
    if link_error:
        return err(link_error, status=422, code="validation_error")
    title = (payload.get("title") or payload.get("name") or payload.get("activity") or payload.get("material")).strip()
    status = str(payload.get("status") or "open").strip().lower()
    if len(status) > 40 or len(title) > 180:
        return err("Title or status is too long.", status=422, code="validation_error")
    record_payload = dict(payload)
    record_payload.pop("title", None)
    record_payload.pop("status", None)
    record_payload.pop("effective_settings", None)
    phase_position = None
    if record_type == "phases":
        phase_position = record_payload.pop("position", None)
        if phase_position is None:
            legacy_order = record_payload.get("order")
            try:
                phase_position = int(legacy_order) + 1 if legacy_order is not None else "last"
            except (TypeError, ValueError):
                phase_position = "last"
        record_payload.pop("order", None)
    if record_type == "tasks":
        assignment_error = _validate_task_assignee(record_payload)
        if assignment_error:
            return err(assignment_error, status=422, code="validation_error")
    row = ConstructionRecord(
        public_id="cr_" + uuid.uuid4().hex[:12],
        organization_id=g.construction_organization_id,
        site_id=site_row.id,
        record_type=record_type,
        title=title,
        status=status,
        payload=({**record_payload, "manual": True} if record_type == "milestones" else record_payload),
        created_by_id=g.construction_user.id,
    )
    db.session.add(row)
    db.session.flush()
    if record_type == "phases":
        position_error = _reorder_phase_records(site_row, row, phase_position)
        if position_error:
            db.session.rollback()
            return err(position_error, status=422, code="validation_error")
    if record_type == "progress":
        if "percent" not in payload:
            db.session.rollback()
            return err("A progress percentage is required.", status=422, code="validation_error")
        site_row.progress = float(payload["percent"])
    elif record_type == "phases" and (status == "in_progress" or not site_row.current_phase):
        site_row.current_phase = title
    if record_type in ("tasks", "phases", "milestones"):
        _refresh_site_progress(site_row)
    db.session.commit()
    return ok(_record_dict(row), status=201)


@construction_bp.route("/api/sites/<site_id>/records/<record_type>/<record_id>", methods=["PUT", "PATCH", "DELETE"])
def api_site_record(site_id, record_type, record_id):
    if record_type not in RECORD_TYPES:
        return err("Unknown construction record type.", status=404)
    site_row = _site_query(site_id).first()
    if not site_row:
        return err("Site not found.", status=404)
    if record_type == "resource-requests":
        _resource_require("construction.materials.view" if request.method == "GET" else "construction.resources.request", site_row)
    row = ConstructionRecord.query.filter_by(
        public_id=record_id,
        organization_id=g.construction_organization_id,
        site_id=site_row.id,
        record_type=record_type,
    ).first()
    if not row:
        return err("Construction record not found.", status=404)
    if request.method == "DELETE":
        if record_type in ("tasks", "phases"):
            task_rows = ConstructionRecord.query.filter_by(
                organization_id=g.construction_organization_id,
                site_id=site_row.id,
                record_type="tasks",
            ).all()
            deleted_task_ids = {record_id} if record_type == "tasks" else {
                task.public_id for task in task_rows
                if str((task.payload or {}).get("phase_id") or "") == str(record_id)
            }
            pending = list(deleted_task_ids)
            while pending:
                parent_id = pending.pop()
                for child in task_rows:
                    if (child.payload or {}).get("parent_id") == parent_id and child.public_id not in deleted_task_ids:
                        deleted_task_ids.add(child.public_id)
                        pending.append(child.public_id)
            for task in task_rows:
                if task.public_id in deleted_task_ids and task.public_id != record_id:
                    db.session.delete(task)
            annotations = ConstructionRecord.query.filter_by(
                organization_id=g.construction_organization_id,
                site_id=site_row.id,
                record_type="annotations",
            ).all()
            for annotation in annotations:
                annotation_payload = dict(annotation.payload or {})
                if annotation_payload.get("activity_id") in deleted_task_ids:
                    annotation_payload.pop("activity_id", None)
                    annotation.payload = annotation_payload
        if record_type == "phases":
            milestones = ConstructionRecord.query.filter_by(
                organization_id=g.construction_organization_id,
                site_id=site_row.id,
                record_type="milestones",
            ).all()
            for milestone in milestones:
                milestone_payload = dict(milestone.payload or {})
                if str(milestone_payload.get("phase_id") or "") == str(record_id):
                    milestone_payload.pop("phase_id", None)
                    milestone.payload = milestone_payload
            if site_row.current_phase == row.title:
                remaining_phases = ConstructionRecord.query.filter_by(
                    organization_id=g.construction_organization_id,
                    site_id=site_row.id,
                    record_type="phases",
                ).all()
                site_row.current_phase = next((phase.title for phase in remaining_phases if phase.id != row.id), None)
        db.session.delete(row)
        if record_type in ("tasks", "phases", "milestones"):
            _refresh_site_progress(site_row)
        db.session.commit()
        return ok({"id": record_id, "deleted": True})

    changes = request.get_json(silent=True) or {}
    phase_position = changes.get("position") if record_type == "phases" else None
    payload = {"title": row.title, **(row.payload or {}), **changes}
    payload.pop("position", None)
    payload.pop("effective_settings", None)
    if record_type == "tasks" and "assigned_employee_id" in changes:
        assignment_error = _validate_task_assignee(payload)
        if assignment_error:
            return err(assignment_error, status=422, code="validation_error")
    if record_type == "milestones" and "target_date" in changes:
        payload["manual"] = True
    validation_errors = _validate_record(payload)
    if validation_errors:
        return err(" ".join(validation_errors), status=422, code="validation_error", details={"errors": validation_errors})
    if record_type == "tasks" and ("start_date" in changes or "due_date" in changes or "duration" in changes):
        start_value = payload.get("start_date")
        finish_value = payload.get("due_date")
        if "duration" in changes and start_value and payload.get("duration") not in (None, ""):
            try:
                duration = int(payload["duration"])
                if duration < 1:
                    raise ValueError()
            except (TypeError, ValueError):
                return err("Duration must be a whole number of at least one day.", status=422)
            payload["duration"] = duration
            payload["due_date"] = (date.fromisoformat(str(start_value)[:10]) + timedelta(days=duration - 1)).isoformat()
        elif start_value and finish_value:
            duration = (date.fromisoformat(str(finish_value)[:10]) - date.fromisoformat(str(start_value)[:10])).days + 1
            if duration < 1:
                return err("Finish date cannot be before start date.", status=422)
            payload["duration"] = duration
    validation_errors = _validate_record(payload)
    if validation_errors:
        return err(" ".join(validation_errors), status=422, code="validation_error", details={"errors": validation_errors})
    link_error = _validate_plan_links(site_row, record_type, payload, row)
    if link_error:
        return err(link_error, status=422, code="validation_error")
    previous_title = row.title
    previous_phase_id = (row.payload or {}).get("phase_id")
    row.title = (payload.get("title") or payload.get("name") or payload.get("activity") or payload.get("material")).strip()
    row.status = str(changes.get("status") or row.status).strip().lower()
    payload.pop("status", None)
    payload.pop("title", None)
    row.payload = payload
    if record_type == "phases" and phase_position is not None:
        position_error = _reorder_phase_records(site_row, row, phase_position)
        if position_error:
            db.session.rollback()
            return err(position_error, status=422, code="validation_error")
    if record_type == "tasks" and previous_phase_id != payload.get("phase_id"):
        parent_ids = [row.public_id]
        descendants = ConstructionRecord.query.filter_by(
            organization_id=g.construction_organization_id,
            site_id=site_row.id,
            record_type="tasks",
        ).all()
        while parent_ids:
            parent_id = parent_ids.pop()
            for child in descendants:
                child_payload = dict(child.payload or {})
                if child_payload.get("parent_id") == parent_id and child.public_id not in parent_ids:
                    child_payload["phase_id"] = payload.get("phase_id")
                    child.payload = child_payload
                    parent_ids.append(child.public_id)
    if record_type == "phases" and site_row.current_phase == previous_title:
        site_row.current_phase = row.title
    if record_type in ("tasks", "phases", "milestones"):
        _refresh_site_progress(site_row)
    db.session.commit()
    return ok(_record_dict(row))


@construction_bp.route("/api/sites/<site_id>/workers", methods=["GET"])
def api_site_workers(site_id):
    """GET /construction/api/sites/<site_id>/workers — the site's crew.
    (Full worker profiles live in the People module; this returns the
    subset relevant to this site's roster.)"""
    if not get_site(site_id):
        return err("Site not found.", status=404)
    return ok(get_workers(site_id))


@construction_bp.route("/api/sites/<site_id>/progress", methods=["GET"])
def api_site_progress(site_id):
    """GET /construction/api/sites/<site_id>/progress — dated progress log
    entries per activity, plus the site's current activity breakdown."""
    site = get_site(site_id)
    if not site:
        return err("Site not found.", status=404)
    return ok({
        "current": site.get("activities_progress", []),
        "log": get_progress(site_id),
    })


@construction_bp.route("/api/sites/<site_id>/progress", methods=["POST"])
def api_add_progress_entry(site_id):
    """
    POST /construction/api/sites/<site_id>/progress
    Sample request: { "activity": "Blockwork", "percent": 65, "note": "Block B walls started" }
    """
    if not get_site(site_id):
        return err("Site not found.", status=404)
    payload = request.get_json(silent=True) or {}
    if "activity" not in payload or "percent" not in payload:
        return err("activity and percent are required.", status=422)
    try:
        percent = float(payload["percent"])
        if not 0 <= percent <= 100:
            raise ValueError()
    except (TypeError, ValueError):
        return err("percent must be between 0 and 100.", status=422)
    site = _site_query(site_id).first()
    entry = ConstructionRecord(
        public_id="progress_" + uuid.uuid4().hex[:10],
        organization_id=g.construction_organization_id,
        site_id=site.id,
        record_type="progress",
        title=payload["activity"].strip(),
        status="recorded",
        payload={"activity": payload["activity"].strip(), "percent": percent,
                 "date": date.today().isoformat(), "note": payload.get("note", "")},
        created_by_id=g.construction_user.id,
    )
    site.progress = percent
    db.session.add(entry)
    db.session.commit()
    return ok(_record_dict(entry), status=201)


@construction_bp.route("/api/sites/<site_id>/finance", methods=["GET"])
def api_site_finance(site_id):
    """GET /construction/api/sites/<site_id>/finance — high-level financial
    snapshot only (budget/committed/spent/outstanding). Detailed ledgers,
    invoices and payments belong to a fuller Finance sub-module, not this
    endpoint."""
    if not get_site(site_id):
        return err("Site not found.", status=404)
    return ok(get_finance(site_id))


@construction_bp.route("/api/sites/<site_id>/activities", methods=["GET"])
def api_site_activities(site_id):
    """GET /construction/api/sites/<site_id>/activities — recent activity
    feed scoped to one site."""
    if not get_site(site_id):
        return err("Site not found.", status=404)
    return ok(get_activities(site_id=site_id, limit=int(request.args.get("limit", 20))))


@construction_bp.route("/api/sites/<site_id>/alerts", methods=["GET"])
def api_site_alerts(site_id):
    """GET /construction/api/sites/<site_id>/alerts — alerts scoped to one
    site."""
    if not get_site(site_id):
        return err("Site not found.", status=404)
    return ok(get_alerts(site_id=site_id))


# ---- Module-wide activity / alerts ------------------------------------------

@construction_bp.route("/api/activities", methods=["GET"])
def api_activities():
    """GET /construction/api/activities?limit=8 — module-wide recent
    activity feed shown in the overview's side column."""
    limit = int(request.args.get("limit", 20))
    return ok(get_activities(limit=limit))


@construction_bp.route("/api/activities/clear", methods=["POST"])
def api_clear_activities():
    """Hide current organization activity from the overview feed without deleting records."""
    activity_state = ConstructionActivityState.query.filter_by(
        organization_id=g.construction_organization_id
    ).first()
    cleared_at = datetime.utcnow()
    if activity_state:
        activity_state.cleared_at = cleared_at
    else:
        activity_state = ConstructionActivityState(
            organization_id=g.construction_organization_id,
            cleared_at=cleared_at,
        )
        db.session.add(activity_state)
    db.session.commit()
    return ok({"cleared_at": cleared_at.isoformat()})


@construction_bp.route("/api/alerts", methods=["GET"])
def api_alerts():
    """GET /construction/api/alerts — module-wide "needs attention" feed."""
    return ok(get_alerts())


# ---- Documents (real file uploads) ------------------------------------------

def _upload_dir():
    configured_root = current_app.config.get("UOMS_UPLOAD_ROOT") if current_app else None
    if configured_root:
        path = os.path.join(configured_root, "construction")
    else:
        base = current_app.instance_path if current_app else os.getcwd()
        path = os.path.join(base, UPLOAD_SUBDIR)
    os.makedirs(path, exist_ok=True)
    return path


def _allowed_file(filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in ALLOWED_EXTENSIONS


@construction_bp.route("/api/sites/<site_id>/documents", methods=["GET"])
def api_list_documents(site_id):
    """GET /construction/api/sites/<site_id>/documents — files already
    uploaded for this site."""
    if not get_site(site_id):
        return err("Site not found.", status=404)
    return ok(get_documents(site_id))


@construction_bp.route("/api/sites/<site_id>/documents/<document_id>/download", methods=["GET"])
def api_download_document(site_id, document_id):
    if not _site_query(site_id).first():
        return err("Site not found.", status=404)
    document = next((item for item in get_documents(site_id) if item["id"] == document_id), None)
    if not document:
        return err("Document not found.", status=404)
    stored_name = os.path.basename(document.get("stored_name", ""))
    if not stored_name:
        return err("Document file is unavailable.", status=404)
    content_type = document.get("content_type") or "application/octet-stream"
    return send_from_directory(
        os.path.join(_upload_dir(), site_id),
        stored_name,
        # Browsers must receive images inline when this endpoint is used by
        # the drawing canvas. Keep normal documents as downloads.
        as_attachment=not content_type.startswith("image/"),
        download_name=document.get("original_name") or stored_name,
        mimetype=content_type,
    )


@construction_bp.route("/api/sites/<site_id>/documents/<document_id>", methods=["DELETE"])
def api_delete_document(site_id, document_id):
    """Delete an uploaded site document and annotations attached to it."""
    site = _site_query(site_id).first()
    if not site:
        return err("Site not found.", status=404)
    document = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site.id,
        record_type="documents",
        public_id=document_id,
    ).first()
    if not document:
        return err("Document not found.", status=404)
    stored_name = os.path.basename((document.payload or {}).get("stored_name", ""))
    if stored_name:
        file_path = os.path.join(_upload_dir(), site_id, stored_name)
        if os.path.isfile(file_path):
            os.remove(file_path)
    linked_annotations = ConstructionRecord.query.filter_by(
        organization_id=g.construction_organization_id,
        site_id=site.id,
        record_type="annotations",
    ).all()
    for annotation in linked_annotations:
        if (annotation.payload or {}).get("document_id") == document_id:
            db.session.delete(annotation)
    db.session.delete(document)
    db.session.commit()
    return ok({"id": document_id, "deleted": True})


@construction_bp.route("/api/sites/<site_id>/documents", methods=["POST"])
def api_upload_documents(site_id):
    """
    POST /construction/api/sites/<site_id>/documents
    Content-Type: multipart/form-data, field name "documents" (repeatable
    for multiple files).

    This performs a real filesystem write — files land under
    <instance_path>/uploads/construction/<site_id>/ with a UUID-prefixed,
    sanitized filename to avoid collisions and path traversal. Swap
    _upload_dir() for S3/GCS storage later without changing the route
    contract.

    Sample response (201):
    {
      "success": true,
      "data": [
        { "id": "doc_...", "original_name": "site-plan.pdf",
          "stored_name": "6f2c...-site-plan.pdf", "size_bytes": 482391,
          "content_type": "application/pdf",
          "uploaded_at": "2026-08-19T10:02:00Z" }
      ]
    }
    """
    site = get_site(site_id)
    if not site:
        return err("Site not found.", status=404)

    files = request.files.getlist("documents")
    if not files or all(f.filename == "" for f in files):
        return err("No files were provided.", status=422)

    site_dir = os.path.join(_upload_dir(), site_id)
    os.makedirs(site_dir, exist_ok=True)

    saved = []
    rejected = []

    for f in files:
        if not f or f.filename == "":
            continue

        original_name = f.filename
        safe_name = secure_filename(original_name)
        if not safe_name:
            rejected.append({"name": original_name, "reason": "Invalid filename."})
            continue

        if not _allowed_file(safe_name):
            rejected.append({"name": original_name, "reason": "File type not allowed."})
            continue

        # Enforce a size cap by streaming length (Flask buffers to a temp
        # file/spooled memory already; this checks after read via seek).
        f.stream.seek(0, os.SEEK_END)
        size_bytes = f.stream.tell()
        f.stream.seek(0)
        if size_bytes > MAX_FILE_SIZE_BYTES:
            rejected.append({"name": original_name, "reason": "File exceeds 25MB limit."})
            continue

        stored_name = "{}-{}".format(uuid.uuid4().hex[:12], safe_name)
        dest_path = os.path.join(site_dir, stored_name)
        f.save(dest_path)

        doc = {
            "id": "doc_" + uuid.uuid4().hex[:10],
            "site_id": site_id,
            "original_name": original_name,
            "stored_name": stored_name,
            "size_bytes": size_bytes,
            "content_type": f.mimetype,
            "uploaded_at": datetime.utcnow().isoformat() + "Z",
            # relative path a real app would turn into a signed/served URL
            "path": os.path.join(UPLOAD_SUBDIR, site_id, stored_name),
        }
        add_document(site_id, doc)
        saved.append(doc)

    if not saved:
        return err(
            "No files were saved.", status=422, code="upload_failed",
            details={"rejected": rejected},
        )

    status = 201 if not rejected else 207  # 207: partial success
    body = saved if not rejected else {"saved": saved, "rejected": rejected}
    return ok(body, status=status)


# Error handlers scoped to this blueprint — keep the JSON envelope
# consistent even for framework-level errors on /construction/* routes.
# ---------------------------------------------------------------------------

@construction_bp.errorhandler(404)
def _handle_404(_e):
    return err("Resource not found.", status=404)


@construction_bp.errorhandler(405)
def _handle_405(_e):
    return err("Method not allowed.", status=405, code="method_not_allowed")


@construction_bp.errorhandler(413)
def _handle_413(_e):
    return err("Uploaded file is too large.", status=413)
