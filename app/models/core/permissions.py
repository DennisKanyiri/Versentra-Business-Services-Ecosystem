"""
Stores the permissions available in UOMS.
"""

from .. import db


class Permission(db.Model):
    __tablename__ = "permissions"

    id = db.Column(db.Integer, primary_key=True)

    # Machine-readable identifier
    # Example: "finance.view", "property.rent.collect"
    code = db.Column(db.String(100), unique=True, nullable=False, index=True)

    # Human-readable name
    # Example: "View Finance"
    name = db.Column(db.String(120), nullable=False)

    description = db.Column(db.Text, nullable=True)

    # Permission grouping
    # Example: "Finance", "People", "Operations", "Reports"
    category = db.Column(db.String(50), nullable=False, index=True)

    # Optional module association.
    # NULL means the permission is system-wide.
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("modules.id"),
        nullable=True,
        index=True
    )

    # Action represented by this permission
    # Example: view, create, edit, delete, approve, export, manage
    action = db.Column(db.String(30), nullable=False)

    # Relationships
    module = db.relationship("Module", back_populates="permissions")
    roles = db.relationship("Role", secondary="role_permissions", back_populates="permissions")
    permission_overrides = db.relationship("PermissionOverride", back_populates="permission", cascade="all, delete-orphan",)

    def __repr__(self):
        return f"<Permission(id={self.id}, code='{self.code}')>"