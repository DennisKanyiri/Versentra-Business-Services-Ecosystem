from flask import Blueprint, render_template, url_for, request, session, redirect, flash

from ..models.core import users
from ..models.core import organizations
from ..models.core import roles
from ..models.core import employees
from ..models.core.employee_roles import EmployeeRole, EmployeeRoleStatus
from .. import db


setup_bp = Blueprint(
    "setup",
    __name__,
    template_folder="../templates/home",
    static_folder="../static/setup"
)


@setup_bp.route("/config", methods=["GET", "POST"])
def reg_config():

    business_types = list(organizations.BUSINESS_TYPES)

    if request.method == "POST":
        # ---------------------------------------------------------
        # Registration session
        # ---------------------------------------------------------
        registration_data = session.get("registration_data")
        if not registration_data:
            return redirect(url_for("home.home"))

        # ---------------------------------------------------------
        # Workspace details
        # ---------------------------------------------------------

        organization_name = request.form.get(
            "organization_name",
            ""
        ).strip()

        business_type = request.form.get("business_type", "").strip()
        if not organization_name:
            flash("Please provide a workspace name.")
            return redirect(url_for("setup.reg_config"))

        if not business_type:
            flash("Please select a business type.")
            return redirect(url_for("setup.reg_config"))

        # ---------------------------------------------------------
        # Role
        # ---------------------------------------------------------

        role = roles.Role.query.filter_by(
            code="owner",
            module_id=None,
            organization_id=None,
            is_system=True
        ).first()

        """if role is None:
            flash(
                "Workspace setup is not ready yet. Please contact the administrator "
                "to finish system setup, then try again.",
                "error",
            )
            return redirect(url_for("setup.reg_config"))"""

        # ---------------------------------------------------------
        # Create Organization
        # ---------------------------------------------------------

        organization = organizations.Organization(
            name=organization_name,
            business_type=business_type,

            management_scope=organizations.ManagementScope.MULTI_DOMAIN,

            registration_number=(
                request.form.get("registration_number") or None
            ),

            tax_number=(
                request.form.get("tax_number") or None
            ),

            website=(
                request.form.get("website") or None
            ),

            country=(
                request.form.get("country") or None
            ),

            county=(
                request.form.get("county") or None
            ),

            city=(
                request.form.get("city") or None
            ),

            postal_address=(
                request.form.get("postal_address") or None
            ),

            logo=None,

            status=organizations.OrganizationStatus.ACTIVE
        )

        db.session.add(organization)
        db.session.flush()

        # ---------------------------------------------------------
        # Create User
        # ---------------------------------------------------------

        user = users.User(
            name=request.form.get("name"),
            email=registration_data["email"],
            phone=request.form.get("phone"),
            password_hash=registration_data["password_hash"],

            profile_photo=None,

            email_verified=True,
            phone_verified=False,
            two_factor_enabled=False,

            account_status=users.AccountStatus.ACTIVE,
            organization_id=organization.id,
        )

        db.session.add(user)
        db.session.flush()

        # ---------------------------------------------------------
        # Create Employee
        # ---------------------------------------------------------

        employee = employees.Employee(
            organization_id=organization.id,
            user_id=user.id,
            full_name=user.name,
            email=user.email,
            phone=user.phone,
            employment_status="Active",
            can_login=True,
        )

        db.session.add(employee)
        db.session.flush()

        # ---------------------------------------------------------
        # Assign initial role
        # ---------------------------------------------------------

        employee_role = EmployeeRole(
            organization_id=organization.id,
            employee_id=employee.id,
            role_id=role.id,
            assigned_by_id=user.id,
            status=EmployeeRoleStatus.ACTIVE,
        )

        db.session.add(employee_role)

        # ---------------------------------------------------------
        # Commit everything together
        # ---------------------------------------------------------

        db.session.commit()

        # ---------------------------------------------------------
        # Login session
        # ---------------------------------------------------------

        session["email"] = registration_data["email"]

        session.pop(
            "registration_data",
            None
        )

        return redirect(
            url_for("dashboard.dashboard")
        )

    return render_template(
        "regconfig.html",
        business_types=business_types
    )
