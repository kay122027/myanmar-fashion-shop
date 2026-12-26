"""Storefront eligibility rules for Shwe Pyi Fashion.

This is deliberately non-destructive: excluded products remain in the database
and in the admin product manager, but are hidden from customer-facing listings,
cart actions and recommendations until their details are corrected.
"""

import re

# Clear non-shirt product terms. Add project-specific terms here when needed.
_NON_SHIRT_TERMS = (
    "dress", "gown", "skirt", "longyi", "sarong", "htamein",
    "ဂါဝန်", "ထမီ", "လုံချည်",
)


def is_traditional_shirt_product(product):
    """Return False only when product name/category clearly identifies non-shirts.

    This conservative deny-list avoids hiding products with generic names while
    excluding records such as Product 12 ("myanmar dress").
    """
    name = str(getattr(product, "name", "") or "").casefold()
    category_obj = getattr(product, "category", None)
    category_name = str(getattr(category_obj, "name", "") or "").casefold()
    text = f"{name} {category_name}"
    normalized = re.sub(r"\s+", " ", text).strip()
    return not any(term.casefold() in normalized for term in _NON_SHIRT_TERMS)


def filter_traditional_shirts(products):
    """Filter an iterable without changing the original database records."""
    return [product for product in products if is_traditional_shirt_product(product)]
