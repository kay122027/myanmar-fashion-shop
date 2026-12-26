"""Customer clustering and hybrid product recommendation engine.

Keeps the public function signature used by app.py:
    get_recommendations_and_segments(db, User, Order, OrderItem, Product,
                                     target_user_id=None)

Hybrid recommendation components:
    User-based Collaborative Filtering : 45%
    Product Content-Based Filtering    : 40%
    Popularity-Based Filtering         : 15%

The engine uses the existing Product fields (category_id, fabric, color,
pattern, occasion, side_style, price) and ProductVariant stock/size relation.
"""

from collections import Counter, defaultdict
from datetime import datetime
from math import sqrt
import random

import pandas as pd

# scikit-learn can be blocked by some Windows Application Control policies.
# Keep the normal sklearn implementation when available, with a pure-Python
# K-Means fallback so importing the Flask app does not fail on that DLL issue.
try:
    from sklearn.cluster import KMeans as _SklearnKMeans
    from sklearn.preprocessing import StandardScaler as _SklearnStandardScaler
except (ImportError, OSError):  # pragma: no cover - depends on the user's Windows policy
    _SklearnKMeans = None
    _SklearnStandardScaler = None


RECOMMENDATION_LIMIT = 4
COLLABORATIVE_WEIGHT = 0.45
CONTENT_WEIGHT = 0.40
POPULARITY_WEIGHT = 0.15


def _clean(value):
    """Normalize a product attribute for safe comparisons."""
    if value is None:
        return ""
    return " ".join(str(value).strip().lower().split())


def _safe_float(value, default=0.0):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return default


def _order_is_usable(order):
    return _clean(getattr(order, "status", "")) != "cancelled"


def _variant_stock(product):
    """Return (has_variant_rows, total_stock) for the product."""
    variants = getattr(product, "variants", None)
    if variants is None:
        return False, None
    try:
        variants = list(variants)
    except TypeError:
        return False, None
    if not variants:
        return False, None
    return True, sum(max(int(_safe_float(getattr(v, "stock", 0))), 0) for v in variants)


def get_available_products(Product):
    """Return products with available variant stock.

    Products with variant records must have at least one unit in stock across
    their sizes. Legacy products without variant records are retained because
    their stock status cannot be determined from the current schema.
    """
    available = []
    for product in Product.query.all():
        has_variants, total_stock = _variant_stock(product)
        if has_variants and total_stock <= 0:
            continue
        # Support a legacy direct stock field if one exists.
        direct_stock = getattr(product, "stock", None)
        if direct_stock is not None and _safe_float(direct_stock, 1) <= 0:
            continue
        available.append(product)
    return available


def get_rfm_data(orders):
    """Calculate Recency, Frequency and Monetary from non-cancelled orders."""
    now = datetime.now()
    records = []

    for order in orders:
        if not _order_is_usable(order):
            continue
        created_at = getattr(order, "created_at", None)
        user_id = getattr(order, "user_id", None)
        if not created_at or user_id is None:
            continue

        try:
            days_ago = max((now - created_at).days, 0)
        except TypeError:
            try:
                days_ago = max((now - created_at.replace(tzinfo=None)).days, 0)
            except (TypeError, AttributeError):
                continue

        records.append({
            "user_id": user_id,
            "days_ago": days_ago,
            "order_id": order.id,
            "amount": _safe_float(getattr(order, "total_amount", 0)),
        })

    if not records:
        return pd.DataFrame(columns=["user_id", "Recency", "Frequency", "Monetary"])

    df = pd.DataFrame(records)
    return df.groupby("user_id").agg(
        Recency=("days_ago", "min"),
        Frequency=("order_id", "nunique"),
        Monetary=("amount", "sum"),
    ).reset_index()


def _python_kmeans(features, k=3, random_state=42, max_iter=100):
    """Small deterministic K-Means fallback; features must already be scaled."""
    if not features:
        return []
    rng = random.Random(random_state)
    k = min(k, len(features))
    first = rng.randrange(len(features))
    centers = [list(features[first])]

    # Farthest-first initialization avoids depending on external numeric DLLs.
    while len(centers) < k:
        next_index = max(
            range(len(features)),
            key=lambda i: min(
                sum((features[i][j] - c[j]) ** 2 for j in range(len(features[i])))
                for c in centers
            ),
        )
        centers.append(list(features[next_index]))

    labels = [0] * len(features)
    for _ in range(max_iter):
        new_labels = []
        for point in features:
            distances = [
                sum((point[j] - center[j]) ** 2 for j in range(len(point)))
                for center in centers
            ]
            new_labels.append(min(range(k), key=lambda idx: distances[idx]))

        new_centers = []
        for cluster_id in range(k):
            members = [features[i] for i, label in enumerate(new_labels) if label == cluster_id]
            if members:
                new_centers.append([
                    sum(point[j] for point in members) / len(members)
                    for j in range(len(features[0]))
                ])
            else:
                new_centers.append(list(centers[cluster_id]))

        if new_labels == labels and new_centers == centers:
            break
        labels, centers = new_labels, new_centers
    return labels


def perform_customer_clustering(rfm):
    """Cluster customers using RFM + K-Means and label clusters by value."""
    if rfm.empty:
        result = rfm.copy()
        result["Segment"] = pd.Series(dtype="object")
        return result

    result = rfm.copy()
    if len(result) < 3:
        result["Cluster"] = 0
        result["Segment"] = "Regular Customer"
        return result

    columns = ["Recency", "Frequency", "Monetary"]
    raw = result[columns].astype(float).values.tolist()

    if _SklearnKMeans is not None and _SklearnStandardScaler is not None:
        try:
            scaled = _SklearnStandardScaler().fit_transform(result[columns])
            labels = _SklearnKMeans(
                n_clusters=3, random_state=42, n_init=10
            ).fit_predict(scaled).tolist()
        except (ImportError, OSError):
            labels = None
    else:
        labels = None

    if labels is None:
        # Standardize columns without sklearn. Recency is later inverted in
        # the cluster-value ranking so fewer days since purchase is better.
        means = [sum(row[j] for row in raw) / len(raw) for j in range(3)]
        stds = []
        for j in range(3):
            variance = sum((row[j] - means[j]) ** 2 for row in raw) / len(raw)
            stds.append(sqrt(variance) or 1.0)
        scaled = [[(row[j] - means[j]) / stds[j] for j in range(3)] for row in raw]
        labels = _python_kmeans(scaled, k=3)

    result["Cluster"] = labels
    cluster_stats = result.groupby("Cluster").agg(
        Recency=("Recency", "mean"),
        Frequency=("Frequency", "mean"),
        Monetary=("Monetary", "mean"),
    )
    # Higher frequency and monetary, lower recency => higher-value cluster.
    cluster_stats["value_score"] = (
        -cluster_stats["Recency"].rank(pct=True)
        + cluster_stats["Frequency"].rank(pct=True)
        + cluster_stats["Monetary"].rank(pct=True)
    )
    ordered = cluster_stats["value_score"].sort_values().index.tolist()
    label_map = {ordered[0]: "Occasional Customer", ordered[1]: "Regular Customer", ordered[2]: "VIP Customer"}
    result["Segment"] = result["Cluster"].map(label_map)
    return result


def _get_order_items(orders, OrderItem):
    order_ids = [order.id for order in orders if _order_is_usable(order)]
    if not order_ids:
        return []
    return OrderItem.query.filter(OrderItem.order_id.in_(order_ids)).all()


def get_customer_purchase_data(target_user_id, orders, OrderItem, Product):
    """Keep the original return format for compatibility with existing callers."""
    order_ids = [
        order.id for order in orders
        if _order_is_usable(order) and order.user_id == target_user_id
    ]
    if not order_ids:
        return set(), set(), set()

    items = OrderItem.query.filter(OrderItem.order_id.in_(order_ids)).all()
    bought_ids = {item.product_id for item in items if item.product_id is not None}
    bought_products = Product.query.filter(Product.id.in_(bought_ids)).all() if bought_ids else []
    categories = {p.category_id for p in bought_products if getattr(p, "category_id", None) is not None}
    colors = {_clean(getattr(p, "color", None)) for p in bought_products if _clean(getattr(p, "color", None))}
    return bought_ids, categories, colors


def _build_user_item_matrix(orders, OrderItem):
    """Build user -> product interaction strengths using purchased quantities."""
    order_by_id = {order.id: order for order in orders if _order_is_usable(order)}
    matrix = defaultdict(Counter)
    for item in _get_order_items(orders, OrderItem):
        order = order_by_id.get(item.order_id)
        if order is None or item.product_id is None:
            continue
        quantity = max(int(_safe_float(getattr(item, "quantity", 1), 1)), 1)
        matrix[order.user_id][item.product_id] += quantity
    return matrix


def _cosine_similarity(left, right):
    common_keys = set(left) | set(right)
    if not common_keys:
        return 0.0
    dot = sum(left.get(key, 0) * right.get(key, 0) for key in common_keys)
    left_norm = sqrt(sum(value * value for value in left.values()))
    right_norm = sqrt(sum(value * value for value in right.values()))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def _get_popularity_counts(orders, OrderItem):
    """Return quantity-weighted popularity (not just number of order rows)."""
    counts = Counter()
    for item in _get_order_items(orders, OrderItem):
        if item.product_id is None:
            continue
        counts[item.product_id] += max(int(_safe_float(getattr(item, "quantity", 1), 1)), 1)
    return counts


def get_product_popularity(orders, OrderItem):
    """Public-compatible popularity helper."""
    return _get_popularity_counts(orders, OrderItem)


def _attribute_similarity(candidate, purchased):
    """Compare a candidate shirt with the customer's previously bought shirts."""
    weights = {
        "category_id": 0.10,
        "fabric": 0.20,
        "color": 0.15,
        "pattern": 0.20,
        "occasion": 0.15,
        "side_style": 0.10,
    }
    total_weight = sum(weights.values())
    score = 0.0
    for field, weight in weights.items():
        candidate_value = _clean(getattr(candidate, field, None))
        purchased_value = _clean(getattr(purchased, field, None))
        if candidate_value and purchased_value and candidate_value == purchased_value:
            score += weight

    candidate_price = _safe_float(getattr(candidate, "discount_price", None) or getattr(candidate, "price", 0))
    purchased_price = _safe_float(getattr(purchased, "discount_price", None) or getattr(purchased, "price", 0))
    if candidate_price > 0 and purchased_price > 0:
        # Price match fades smoothly as the price gap grows.
        price_similarity = max(0.0, 1.0 - abs(candidate_price - purchased_price) / max(candidate_price, purchased_price))
        score += 0.10 * price_similarity
    return min(score / total_weight, 1.0)


def _content_score(candidate, purchased_products):
    if not purchased_products:
        return 0.0
    return max(_attribute_similarity(candidate, bought) for bought in purchased_products)


def _diversify_ranked_products(ranked_ids, product_map, limit):
    """Prefer variety in shirt color/pattern while retaining score order."""
    selected = []
    remaining = list(ranked_ids)
    used_styles = Counter()

    original_positions = {pid: index for index, pid in enumerate(ranked_ids)}
    denominator = max(len(ranked_ids) - 1, 1)
    while remaining and len(selected) < limit:
        best_id = None
        best_adjusted = None
        for pid in remaining:
            product = product_map[pid]
            style_key = (_clean(getattr(product, "color", None)), _clean(getattr(product, "pattern", None)))
            base_rank_score = 1.0 - (original_positions[pid] / denominator)
            penalty = 0.20 * used_styles[style_key] if any(style_key) else 0.0
            adjusted = base_rank_score - penalty
            if best_adjusted is None or adjusted > best_adjusted:
                best_adjusted, best_id = adjusted, pid
        selected.append(best_id)
        product = product_map[best_id]
        style_key = (_clean(getattr(product, "color", None)), _clean(getattr(product, "pattern", None)))
        if any(style_key):
            used_styles[style_key] += 1
        remaining.remove(best_id)
    return selected


def generate_hybrid_recommendations(target_user_id, orders, rfm, OrderItem, Product):
    """Generate User-CF + Content-Based + Popularity hybrid recommendations."""
    available_products = get_available_products(Product)
    if not available_products:
        return []

    product_map = {product.id: product for product in available_products}
    available_ids = set(product_map)
    bought_ids, _, _ = get_customer_purchase_data(target_user_id, orders, OrderItem, Product)
    candidate_ids = available_ids - bought_ids
    if not candidate_ids:
        return []

    bought_products = Product.query.filter(Product.id.in_(bought_ids)).all() if bought_ids else []

    # True user-based Collaborative Filtering: compare purchase vectors with cosine similarity.
    user_item_matrix = _build_user_item_matrix(orders, OrderItem)
    target_vector = user_item_matrix.get(target_user_id, Counter())
    collaborative_raw = Counter()

    if target_vector:
        for other_user_id, other_vector in user_item_matrix.items():
            if other_user_id == target_user_id:
                continue
            similarity = _cosine_similarity(target_vector, other_vector)
            if similarity <= 0:
                continue
            for product_id, quantity in other_vector.items():
                if product_id in candidate_ids:
                    collaborative_raw[product_id] += similarity * quantity

    # If interaction overlap is sparse, use same-RFM-segment peers as a gentle fallback.
    if not collaborative_raw and not rfm.empty:
        target_rows = rfm[rfm["user_id"] == target_user_id]
        if not target_rows.empty:
            segment = target_rows["Segment"].iloc[0]
            peer_ids = set(rfm[(rfm["Segment"] == segment) & (rfm["user_id"] != target_user_id)]["user_id"].tolist())
            for other_user_id in peer_ids:
                for product_id, quantity in user_item_matrix.get(other_user_id, {}).items():
                    if product_id in candidate_ids:
                        collaborative_raw[product_id] += quantity

    popularity_counts = _get_popularity_counts(orders, OrderItem)
    max_collaborative = max((collaborative_raw.get(pid, 0) for pid in candidate_ids), default=0)
    max_popularity = max((popularity_counts.get(pid, 0) for pid in candidate_ids), default=0)

    scored = []
    for pid in candidate_ids:
        product = product_map[pid]
        collaborative_score = collaborative_raw.get(pid, 0) / max_collaborative if max_collaborative else 0.0
        content_score = _content_score(product, bought_products)
        popularity_score = popularity_counts.get(pid, 0) / max_popularity if max_popularity else 0.0
        hybrid_score = (
            COLLABORATIVE_WEIGHT * collaborative_score
            + CONTENT_WEIGHT * content_score
            + POPULARITY_WEIGHT * popularity_score
        )
        scored.append((hybrid_score, pid))

    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    ranked_ids = [pid for _, pid in scored]
    return _diversify_ranked_products(ranked_ids, product_map, RECOMMENDATION_LIMIT)


def get_popular_recommendations(orders, OrderItem, Product, exclude_ids=None, limit=4):
    """Popularity fallback for new customers and incomplete recommendation lists."""
    exclude_ids = exclude_ids or set()
    available_products = get_available_products(Product)
    popularity = _get_popularity_counts(orders, OrderItem)
    product_map = {p.id: p for p in available_products}
    candidate_ids = [pid for pid in product_map if pid not in exclude_ids]
    candidate_ids.sort(key=lambda pid: (-popularity.get(pid, 0), pid))
    return _diversify_ranked_products(candidate_ids, product_map, limit)


def get_recommendations_and_segments(db, User, Order, OrderItem, Product, target_user_id=None):
    """Main entry point; signature and (recommendations, segments) return are unchanged."""
    orders = Order.query.filter(Order.status != "Cancelled").all()
    rfm = get_rfm_data(orders)

    if rfm.empty:
        if target_user_id is not None:
            return get_popular_recommendations(orders, OrderItem, Product, limit=RECOMMENDATION_LIMIT), {}
        return [], {}

    rfm = perform_customer_clustering(rfm)
    segments = {}
    for _, row in rfm.iterrows():
        user = User.query.get(int(row["user_id"]))
        if user:
            segments[user.name] = row["Segment"]

    # Admin dashboard: return customer segments only, as before.
    if target_user_id is None:
        return [], segments

    if target_user_id in set(rfm["user_id"].tolist()):
        recommendations = generate_hybrid_recommendations(
            target_user_id, orders, rfm, OrderItem, Product
        )
        bought_ids, _, _ = get_customer_purchase_data(target_user_id, orders, OrderItem, Product)
    else:
        recommendations = []
        bought_ids = set()

    # Fill remaining slots using popular products without repeating purchases/recommendations.
    if len(recommendations) < RECOMMENDATION_LIMIT:
        excluded = bought_ids | set(recommendations)
        fallback = get_popular_recommendations(
            orders, OrderItem, Product,
            exclude_ids=excluded,
            limit=RECOMMENDATION_LIMIT - len(recommendations),
        )
        recommendations.extend(fallback)

    print("DEBUG target_user_id:", target_user_id)
    print("DEBUG Hybrid Recommendations:", recommendations)
    return recommendations[:RECOMMENDATION_LIMIT], segments
