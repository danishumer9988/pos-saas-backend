"""Role → module → actions matrix. Mirror of the frontend matrix."""

from __future__ import annotations

ALL_ACTIONS = ["view", "create", "edit", "delete", "export", "print", "approve", "refund"]
READ = ["view", "export", "print"]

MODULES = [
    "dashboard", "pos", "products", "inventory", "sales", "purchases",
    "customers", "suppliers", "expenses", "register", "employees",
    "reports", "notifications", "audit", "settings",
]

# Roles that cannot be edited via the role-permissions API.
# Owner always retains the full matrix as a safety net.
LOCKED_ROLES = {"owner"}


def _all() -> dict[str, list[str]]:
    return {m: list(ALL_ACTIONS) for m in MODULES}


ROLE_PERMISSIONS: dict[str, dict[str, list[str]]] = {
    "owner": _all(),
    "admin": _all(),
    "manager": {
        "dashboard": READ,
        "pos": ["view", "create", "edit", "print", "refund"],
        "products": ["view", "create", "edit", "export", "print"],
        "inventory": ["view", "create", "edit", "approve", "export"],
        "sales": ["view", "create", "export", "print", "refund"],
        "purchases": ["view", "create", "edit", "approve", "export", "print"],
        "customers": ["view", "create", "edit", "export"],
        "suppliers": ["view", "create", "edit", "export"],
        "expenses": ["view", "create", "edit", "approve", "export"],
        "register": ["view", "create", "edit", "approve"],
        "employees": ["view", "export"],
        "reports": READ,
        "notifications": ["view", "edit"],
        "audit": ["view", "export"],
    },
    "cashier": {
        "pos": ["view", "create", "edit", "print"],
        "sales": ["view", "print"],
        "customers": ["view", "create"],
        "register": ["view", "create"],
        "notifications": ["view", "edit"],
    },
    "inventory_manager": {
        "dashboard": READ,
        "products": ["view", "create", "edit", "export", "print"],
        "inventory": ["view", "create", "edit", "delete", "approve", "export", "print"],
        "purchases": ["view", "create", "edit", "export"],
        "suppliers": ["view", "create", "edit"],
        "reports": READ,
        "notifications": ["view", "edit"],
    },
    "accountant": {
        "dashboard": READ,
        "sales": READ,
        "purchases": READ,
        "customers": READ,
        "suppliers": READ,
        "expenses": ["view", "create", "edit", "export"],
        "register": ["view", "export"],
        "reports": READ,
        "notifications": ["view", "edit"],
        "audit": ["view", "export"],
    },
    "supervisor": {
        "dashboard": READ,
        "pos": ["view", "create", "edit", "print", "refund"],
        "products": ["view", "edit"],
        "inventory": ["view", "edit", "approve"],
        "sales": ["view", "print", "refund"],
        "customers": ["view", "create", "edit"],
        "register": ["view", "create", "approve"],
        "reports": READ,
        "notifications": ["view", "edit"],
    },
}


def permissions_for(role: str) -> dict[str, list[str]]:
    return ROLE_PERMISSIONS.get(role, {})


def permissions_for_company(company, role: str) -> dict[str, list[str]]:
    """Return role permissions with company-level overrides applied.

    - Locked roles (owner) always get the full default matrix.
    - Per-company overrides live in CompanySettings.data["rolePermissions"].
    - Modules not present in overrides fall back to defaults so new modules
      added later work without requiring the company to re-save.
    """
    defaults = permissions_for(role)
    if role in LOCKED_ROLES:
        return {m: list(actions) for m, actions in defaults.items()}
    if company is None:
        return defaults

    try:
        settings_obj = company.settings
    except Exception:
        return defaults

    data = settings_obj.data or {}
    overrides = data.get("rolePermissions") if isinstance(data, dict) else None
    role_overrides = overrides.get(role) if isinstance(overrides, dict) else None
    if not isinstance(role_overrides, dict):
        return defaults

    merged: dict[str, list[str]] = {m: list(actions) for m, actions in defaults.items()}
    for module, actions in role_overrides.items():
        if module not in MODULES or not isinstance(actions, list):
            continue
        merged[module] = [a for a in actions if a in ALL_ACTIONS]
    return merged


from rest_framework.permissions import BasePermission


class HasModulePermission(BasePermission):
    """Enforce the same role/module/action matrix at the API boundary."""
    message = "Your role does not allow this action."

    def has_permission(self, request, view):
        module = getattr(view, "permission_module", None)
        if not module:
            return True

        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        if getattr(user, "is_superuser", False):
            return True

        company = getattr(user, "company", None)
        permission_module = (
            getattr(view, "permission_create_module", module)
            if request.method == "POST"
            else module
        )

        actions = permissions_for_company(company, getattr(user, "role", "")).get(
            permission_module, []
        )

        method_action = {
            "GET": "view", "HEAD": "view", "OPTIONS": "view",
            "POST": "create", "PUT": "edit", "PATCH": "edit", "DELETE": "delete",
        }.get(request.method, "view")
        if getattr(view, "action", None) == "read_all":
            method_action = "edit"
        return method_action in actions