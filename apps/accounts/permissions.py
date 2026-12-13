"""Role → module → actions matrix. Mirror of the frontend matrix."""

from __future__ import annotations

ALL_ACTIONS = ["view", "create", "edit", "delete", "export", "print", "approve", "refund"]
READ = ["view", "export", "print"]

MODULES = [
    "dashboard", "pos", "products", "inventory", "sales", "purchases",
    "customers", "suppliers", "expenses", "register", "employees",
    "reports", "notifications", "audit", "settings",
]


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

from rest_framework.permissions import BasePermission

class HasModulePermission(BasePermission):
    """Enforce the same role/module/action matrix at the API boundary."""
    message = "Your role does not allow this action."
    def has_permission(self, request, view):
        module = getattr(view, "permission_module", None)
        if not module:
            return True
        permission_module = getattr(view, "permission_create_module", module) if request.method == "POST" else module
        actions = permissions_for(getattr(request.user, "role", "" )).get(permission_module, [])
        method_action = {
            "GET": "view", "HEAD": "view", "OPTIONS": "view",
            "POST": "create", "PUT": "edit", "PATCH": "edit", "DELETE": "delete",
        }.get(request.method, "view")
        if getattr(view, "action", None) == "read_all":
            method_action = "edit"
        return method_action in actions
