"""Default settings shape for a new company."""

from __future__ import annotations


def empty_settings(company_name: str) -> dict:
    return {
        "business": {
            "name": company_name,
            "logoText": "",
            "address": "",
            "phone": "",
            "email": "",
            "website": "",
        },
        "locale": {
            "currency": "PKR",
            "currencySymbol": "Rs.",
            "timezone": "Asia/Karachi",
            "clock": "12h",
        },
        "pos": {
            "defaultCustomerId": None,
            "defaultTaxRate": 0,
            "taxInclusive": False,
            "gridSize": "comfortable",
            "invoicePrefix": "INV-",
            "nextInvoiceNumber": 1,
            "autoPrintReceipt": False,
            "allowPriceOverride": True,
            "shortcuts": {
                "help": "F1",
                "searchProduct": "F2",
                "searchCustomer": "F3",
                "customerPanel": "F4",
                "holdSale": "F6",
                "discount": "F7",
                "payment": "F8",
                "quantity": "F9",
                "complete": "F10",
                "fullscreen": "F11",
                "cancel": "Escape",
                "globalSearch": "Ctrl+K",
                "newSale": "Ctrl+N",
                "print": "Ctrl+P",
            },
        },
        "receipt": {
            "paperSize": "80mm",
            "showLogo": False,
            "header": "",
            "footer": "",
            "terms": "",
            "showTaxInfo": False,
            "showCustomer": False,
        },
        "tax": {"rates": [], "inclusiveByDefault": False},
        "payments": {
            "cash": True,
            "card": True,
            "bank": True,
            "jazzcash": False,
            "easypaisa": False,
            "credit": False,
            "other": False,
        },
        "notifications": {"email": False, "system": True, "lowStockThreshold": 0},
        "printer": {
            "receiptPrinter": "",
            "reportPrinter": "",
            "barcodePrinter": "",
            "copies": 1,
            "autoPrint": False,
        },
    }