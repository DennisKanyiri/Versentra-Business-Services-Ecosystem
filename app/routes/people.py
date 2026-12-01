"""
People Blueprint

Provides the organization-wide People section of UOMS.

The People landing page allows the organization administrator/user to
choose between:

    Users
    Employees
    Suppliers
    Customers

The customer access is shown only when Property Management is enabled.
"""

from flask import Blueprint, abort, g, render_template, url_for, redirect, session
from ..models.core.users import AccountStatus, User
from ..security.workspace_permissions import has_workspace_permission

from .customers import _organization_context, property_management_available


people_bp = Blueprint(
    "people",
    __name__,
    template_folder="../templates/dashboard",
    static_folder="../static/people",
)


@people_bp.before_request
def enforce_people_access():
    email = session.get("email")
    if not email:
        return redirect(url_for("home.home"))
    user = User.query.filter_by(email=email).first()
    if (
        user is None
        or user.organization_id is None
        or user.account_status != AccountStatus.ACTIVE
    ):
        session.clear()
        return redirect(url_for("home.home"))
    g.people_user = user
    if not has_workspace_permission(user, "people.view"):
        abort(403)


@people_bp.route("/people")
def people_home():
    """Render the People category-selection page."""
    return render_template(
        "partials/people.html",
        show_customers=property_management_available(_organization_context()),
    )


@people_bp.route("/people/users")
def users():
    """Users management page."""
    return redirect(url_for("users.users_page"))
    #return render_template("partials/users.html", active_category="users",)


@people_bp.route("/people/employees")
def employees():
    """Employees management page."""
    #return render_template("partials/employees.html")
    return redirect(url_for("employees.employees_page"))

@people_bp.route("/people/suppliers")
def suppliers():
    """Suppliers management page."""
    return redirect(url_for("suppliers.index"))
    #return render_template("partials/people.html", active_category="suppliers",)


@people_bp.route("/people/customers")
def customers():
    """Customers management page."""
    return redirect(url_for("customers.customers_page"))