"""Product-type matching shared by the storefront and recommendation engine.

Products are grouped by garment type. Different colors, fabrics and patterns
remain eligible within the same type. Other category collections stay separate.
"""

from ml_engine import get_product_type_key


def filter_by_product_types(products, allowed_types=None):
    """Filter products to purchased garment types; None/empty means no restriction."""
    if not allowed_types:
        return list(products)
    allowed = set(allowed_types)
    return [product for product in products if get_product_type_key(product) in allowed]


def is_same_product_type(product, reference_products):
    """True when product matches at least one previously purchased product type."""
    allowed = {get_product_type_key(item) for item in reference_products}
    return not allowed or get_product_type_key(product) in allowed
