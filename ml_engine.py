"""RFM and garment-aware hybrid recommendations."""
from collections import Counter, defaultdict
from datetime import datetime
from math import sqrt, isfinite
import random

import pandas as pd

# scikit-learn can be blocked by some Windows Application Control policies.
# Keep the normal sklearn implementation when available, with a pure-Python
# K-Means fallback so importing the Flask app does not fail on that DLL issue.
try:
    from sklearn.cluster import KMeans as _SklearnKMeans
except (ImportError, OSError):  # pragma: no cover - depends on the user's Windows policy
    _SklearnKMeans = None


def _clean(value):
    """Normalize a product attribute for safe comparisons."""
    if value is None:
        return ""
    return " ".join(str(value).strip().lower().split())


def _safe_float(value, default=0.0):
    try:
        number = float(value or 0)
        return number if isfinite(number) else default
    except (TypeError, ValueError):
        return default


# Explicit admin choices take precedence over recognized garment names.
_PRODUCT_TYPE_ALIASES = {
    "htamein": ("ထမီ", "htamein"),
    "longyi": ("လုံချည်", "longyi", "sarong"),
    "shirt": ("အင်္ကျီ", "အင်္က ျီ", "shirt", "blouse"),
    "set": ("ဝမ်းဆက်", "set"),
    "dress": ("ဝတ်စုံ", "dress", "gown"),
}


# Reviewed original catalog photos in the mixed "For male" collection.
# Replacing a photo invalidates the hint. Explicit admin choices always win.
LEGACY_TYPES = {
    "6d9f796dec6c4af18bbd318ec361969a.jpg": "longyi",
    "870d3e40d3df417aa71feebc6c12e38e.jfif": "longyi",
    "784386251a9b4089aadb8811f3d681dc.jfif": "longyi",
    "1a584c043871427580004163a8470313.jfif": "longyi",
    "7a41346c1dd04ebca8226640056b974b.jfif": "shirt",
    "6.jfif": "shirt",
    "7.jfif": "shirt",
}


def get_product_type_key(product):
    """Return a normalized garment type without trusting generic product names.

    Admin-entered garment_type is authoritative. Category names are checked
    next; legacy image hints are used only for the old mixed "For male"
    category. A product name is the final fallback for informative names.
    """
    import re

    def find_type(value):
        label = _clean(value)
        if not label:
            return None
        # Normalize explicit values such as "Shirt", " shirt ", or "Longyi".
        compact = label.replace("_", " ").replace("-", " ")
        for key, aliases in _PRODUCT_TYPE_ALIASES.items():
            for alias in aliases:
                alias_clean = _clean(alias)
                if alias_clean.isascii():
                    if re.search(r"(?<![a-z0-9])" + re.escape(alias_clean) + r"s?(?![a-z0-9])", compact):
                        return key
                elif alias_clean in compact:
                    return key
        return None

    explicit = find_type(getattr(product, "garment_type", None))
    if explicit:
        return explicit
    if _clean(getattr(product, "garment_type", None)):
        return None

    category = getattr(product, "category", None)
    category_name = _clean(getattr(category, "name", ""))
    category_type = find_type(category_name)
    if category_type:
        return category_type

    if category_name == "for male":
        hint = LEGACY_TYPES.get(getattr(product, "image", None))
        if hint:
            return hint
        # "For male" is an audience label, not a garment type. Do not let a
        # generic name such as "Myanmar dress" misclassify these legacy rows.
        return None

    return find_type(getattr(product, "name", ""))


def get_customer_product_types(target_user_id, orders, OrderItem, Product):
    """Garment type keys purchased by this customer in non-cancelled orders."""
    order_ids = [
        order.id for order in orders
        if _order_is_usable(order) and order.user_id == target_user_id
    ]
    if not order_ids:
        return set()
    items = OrderItem.query.filter(OrderItem.order_id.in_(order_ids)).all()
    bought_ids = {item.product_id for item in items if item.product_id is not None}
    bought_products = Product.query.filter(Product.id.in_(bought_ids)).all() if bought_ids else []
    return {get_product_type_key(product) for product in bought_products}


def _order_is_usable(order):
    return _clean(getattr(order, "status", "")) not in ("cancelled", "canceled")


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
        if not isinstance(created_at, datetime) or user_id is None or getattr(order, "id", None) is None:
            continue

        try:
            days_ago = max((now - created_at).days, 0)
        except TypeError:
            try:
                days_ago = max((now - created_at.replace(tzinfo=None)).days, 0)
            except (TypeError, AttributeError, ValueError):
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


SEGMENTS = ("VIP", "Loyal", "New/Occasional", "At-Risk")


def perform_customer_clustering(rfm):
    result = rfm.copy()
    result["Segment"] = "New/Occasional"
    result["Method"] = "RFM"
    if result.empty:
        return result
    features = result[["Recency", "Frequency", "Monetary"]].fillna(0)
    if len(features.drop_duplicates()) < 4:
        result.loc[features.Frequency >= 2, "Segment"] = "Loyal"
        result.loc[(features.Frequency >= 3) & (features.Monetary >= 2000000), "Segment"] = "VIP"
        result.loc[features.Recency >= 90, "Segment"] = "At-Risk"
        return result

    scaled = (features - features.mean()) / features.std(ddof=0).replace(0, 1)
    points = scaled.values.tolist()
    if _SklearnKMeans:
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=1):
            labels = _SklearnKMeans(n_clusters=4, n_init=10, random_state=42).fit_predict(points)
    else:
        labels = _python_kmeans(points, k=4)
    centers = scaled.groupby(list(labels)).mean()
    risk = (centers.Recency - .15 * centers.Frequency).idxmax()
    active = centers.drop(risk)
    vip = (active.Monetary + .6 * active.Frequency - .25 * active.Recency).idxmax()
    remaining = active.drop(vip)
    loyal = (remaining.Frequency + .1 * remaining.Monetary).idxmax()
    names = {risk: "At-Risk", vip: "VIP", loyal: "Loyal"}
    result["Segment"] = [names.get(i, "New/Occasional") for i in labels]
    result["Method"] = "K-Means"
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
    """Compare catalog attributes, including product gender (not account gender)."""
    weights = {
        "category_id": 0.10,
        "fabric": 0.25,
        "color": 0.12,
        "pattern": 0.25,
        "occasion": 0.07,
        "side_style": 0.04,
    }
    total_weight = sum(weights.values()) + 0.10 + 0.07
    score = 0.0
    for field, weight in weights.items():
        candidate_value = _clean(getattr(candidate, field, None))
        purchased_value = _clean(getattr(purchased, field, None))
        if candidate_value and purchased_value and candidate_value == purchased_value:
            score += weight

    candidate_gender = _clean(getattr(candidate, "target_gender", None))
    purchased_gender = _clean(getattr(purchased, "target_gender", None))
    if candidate_gender and purchased_gender:
        if candidate_gender == purchased_gender:
            score += 0.10
        elif candidate_gender == "unisex" and getattr(candidate, "confirmed_unisex", False):
            score += 0.05
        elif purchased_gender == "unisex" and getattr(purchased, "confirmed_unisex", False):
            score += 0.05

    candidate_price = _safe_float(getattr(candidate, "discount_price", None) or getattr(candidate, "price", 0))
    purchased_price = _safe_float(getattr(purchased, "discount_price", None) or getattr(purchased, "price", 0))
    if candidate_price > 0 and purchased_price > 0:
        price_similarity = max(0.0, 1.0 - abs(candidate_price - purchased_price) / max(candidate_price, purchased_price))
        score += 0.10 * price_similarity
    return min(score / total_weight, 1.0)


def _content_score(candidate, purchased_products):
    if not purchased_products:
        return 0.0
    similarities = [_attribute_similarity(candidate, bought) for bought in purchased_products]
    return .75 * max(similarities) + .25 * sum(similarities) / len(similarities)


# Relative preferences in collaborative, content and popularity order.
PRIORS = {"VIP": (.35, .55, .10), "Loyal": (.50, .40, .10),
          "New/Occasional": (.20, .55, .25), "At-Risk": (.30, .40, .30)}


def matches_gender(p, gender):
    target = _clean(p.target_gender)
    return gender in ("Male", "Female") and (
        target == gender.lower() or (target == "unisex" and getattr(p, "confirmed_unisex", False)))


def matches_any_gender(p):
    """Allow recommendation learning across Male, Female and Unisex catalog items."""
    return _clean(getattr(p, "target_gender", "")) in ("male", "female", "unisex", "all", "")


def _same_purchased_gender(candidate, purchased):
    """Match a recommendation to the gender of an actually purchased item.

    The account's profile gender is intentionally not consulted. A confirmed
    Unisex item may match either a Male or Female purchase, but a Male item
    must not be recommended from Female purchase history (or vice versa).
    """
    candidate_gender = _clean(getattr(candidate, "target_gender", ""))
    purchased_gender = _clean(getattr(purchased, "target_gender", ""))
    if candidate_gender == purchased_gender and candidate_gender in ("male", "female", "unisex"):
        return True
    return (candidate_gender == "unisex"
            and bool(getattr(candidate, "confirmed_unisex", False))
            and purchased_gender in ("male", "female"))


def signals(uid, gender, matrix, catalog, available, segments):
    history = matrix.get(uid, {})
    references = defaultdict(list)
    for pid in history:
        p = catalog.get(pid)
        if p and matches_any_gender(p) and get_product_type_key(p):
            references[get_product_type_key(p)].append(p)
    peers, popular = Counter(), Counter()
    for other, basket in matrix.items():
        if other == uid:
            continue
        similarity = _cosine_similarity(history, basket)
        if uid in segments and segments.get(other) == segments[uid]:
            similarity += .15
        popular.update(basket)
        for pid, qty in basket.items():
            peers[pid] += similarity * qty
    scores = {}
    for p in available:
        kind = get_product_type_key(p)
        if p.id in history or not matches_any_gender(p) or kind not in references:
            continue
        # Match both garment type and the gender(s) present in purchase history.
        # This preserves recommendations for customers who bought both Men's
        # and Women's items, without using the account profile gender.
        matching_references = [bought for bought in references[kind]
                               if _same_purchased_gender(p, bought)]
        if not matching_references:
            continue
        scores[p.id] = (peers[p.id], _content_score(p, matching_references), popular[p.id])
    # A customer may have bought only unknown/unclassified product types, or
    # there may be no in-stock unseen products of the matching type. In either
    # case return an empty recommendation set instead of raising max() on an
    # empty sequence and breaking the shop page.
    if not scores:
        return {}
    peaks = [max(col) or 1 for col in zip(*scores.values())]
    return {pid: tuple(x/y for x, y in zip(row, peaks)) for pid, row in scores.items()}


def calibrated_weights(uid, gender, orders, items, catalog, available, prior):
    """Replay the latest dated basket against earlier transactions only."""
    dated = [o for o in orders if isinstance(o.created_at, datetime)]
    last = max((o.created_at for o in dated if o.user_id == uid), default=None)
    if not last:
        return prior
    earlier = {o.id: o for o in dated if o.created_at < last}
    held_out = {o.id for o in dated if o.user_id == uid and o.created_at == last}
    train, actual = defaultdict(Counter), set()
    for item in items:
        if item.order_id in held_out:
            actual.add(item.product_id)
        elif item.order_id in earlier:
            train[earlier[item.order_id].user_id][item.product_id] += max(1, item.quantity or 1)
    if uid not in train:
        return prior
    past = perform_customer_clustering(get_rfm_data(earlier.values()))
    rows = signals(uid, gender, train, catalog, available, dict(zip(past.user_id, past.Segment)))
    if not actual.intersection(rows):
        return prior
    adjusted = []
    for i, weight in enumerate(prior):
        # Half credit for ties. Cap the impact of one basket.
        best = max(rows[pid][i] for pid in actual.intersection(rows))
        rank = 1 + sum(row[i] > best for row in rows.values()) + .5 * (sum(row[i] == best for row in rows.values()) - 1)
        adjusted.append(weight * (1 + .5 / rank if best else 1))
    return tuple(w / sum(adjusted) for w in adjusted)


POPULAR_LIMIT = 8
SELECTED_LIMIT = 8
ALSO_LOVE_LIMIT = 8
SELECTED_MIN = 7
CONFIRMED_STATES = {"confirmed", "processing", "shipped", "delivered"}
MIN_SHIRT_UNITS = 5
MIN_SHIRT_BUYERS = 2


def customers_also_love(available, sales, gender=None):
    """Popularity-based ranking by total units, then distinct customers.

    This is intentionally independent from user-user collaborative filtering.
    When gender is supplied, only matching-gender products are included; when
    omitted (visitor/admin view), products from the overall catalog are eligible.
    """
    counts = {pid: (units, buyers) for pid, units, buyers in sales
              if units > 0 and buyers > 0}
    ranked = []
    for product in available:
        if product.id not in counts:
            continue
        if gender in ('Male', 'Female'):
            if not matches_gender(product, gender):
                continue
        elif _clean(getattr(product, 'target_gender', '')) not in ('male', 'female', 'unisex', 'all', ''):
            continue
        units, buyers = counts[product.id]
        ranked.append((product, units, buyers))
    ranked.sort(key=lambda row: (-row[1], -row[2], row[0].id))
    return [row[0] for row in ranked[:ALSO_LOVE_LIMIT]]


def get_customers_also_love(target_user_id, target_gender, customer_group,
                           orders, OrderItem, Product, available, limit=ALSO_LOVE_LIMIT):
    """Personalized user-user collaborative filtering from all customers' purchases.

    Customers are compared by cosine similarity of their product-quantity vectors.
    Products bought by similar customers, but not yet bought by the target customer,
    receive higher scores. Cancelled orders and unavailable products are ignored.
    """
    usable_orders = [o for o in orders if _clean(getattr(o, "status", "")) in CONFIRMED_STATES]
    order_by_id = {o.id: o for o in usable_orders}
    if not order_by_id:
        return []

    matrix = defaultdict(Counter)
    for item in OrderItem.query.filter(OrderItem.order_id.in_(order_by_id)).all():
        order = order_by_id.get(item.order_id)
        if order is None or item.product_id is None:
            continue
        quantity = max(int(_safe_float(getattr(item, "quantity", 1), 1)), 1)
        matrix[order.user_id][item.product_id] += quantity

    target_history = matrix.get(target_user_id, Counter())
    catalog = {p.id: p for p in Product.query.all()}
    # Customers Also Love is a store-wide discovery shelf: do not restrict
    # candidates to the signed-in customer's gender. Male, Female and Unisex
    # products can all be recommended from the combined customer purchase data.
    eligible = {
        p.id for p in available
        if _clean(getattr(p, "target_gender", "")) in ("male", "female", "unisex", "all", "")
        and getattr(p, "target_group", "All") in ("All", customer_group)
    }
    # A customer with no confirmed purchase history has no personal similarity yet.
    if not target_history:
        return []

    candidate_scores = Counter()
    candidate_buyers = defaultdict(set)
    for other_user_id, basket in matrix.items():
        if other_user_id == target_user_id:
            continue
        similarity = _cosine_similarity(target_history, basket)
        if similarity <= 0:
            continue
        for product_id, quantity in basket.items():
            if product_id in target_history or product_id not in eligible:
                continue
            candidate_scores[product_id] += similarity * quantity
            candidate_buyers[product_id].add(other_user_id)

    ranked_ids = sorted(
        candidate_scores,
        key=lambda pid: (candidate_scores[pid], len(candidate_buyers[pid]), pid),
        reverse=True,
    )[:limit]
    return [catalog[pid] for pid in ranked_ids if pid in catalog]



def get_hybrid_customers_also_love(target_user_id, customer_group, orders, OrderItem, Product,
                                  available, sales, limit=ALSO_LOVE_LIMIT):
    """Blend all-customer collaborative patterns with store-wide popularity.

    Collaborative filtering contributes 65% and popularity contributes 35%.
    If the customer has no usable purchase history, popularity provides a
    sensible cold-start ranking. Products already bought are excluded.
    Gender is deliberately not used as a candidate filter so the shelf can
    contain Women's, Men's and Unisex garments together.
    """
    if not available:
        return []

    collaborative = get_customers_also_love(
        target_user_id, None, customer_group, orders, OrderItem, Product,
        available, limit=len(available)
    )
    collaborative_rank = {p.id: i + 1 for i, p in enumerate(collaborative)}

    counts = {pid: (units, buyers) for pid, units, buyers in sales
              if units and buyers and units > 0 and buyers > 0}
    popularity = [p for p in available
                  if p.id in counts
                  and _clean(getattr(p, "target_gender", "")) in ("male", "female", "unisex", "all", "")
                  and getattr(p, "target_group", "All") in ("All", customer_group)]
    popularity.sort(key=lambda p: (-counts[p.id][0], -counts[p.id][1], p.id))
    popularity_rank = {p.id: i + 1 for i, p in enumerate(popularity)}

    # Exclude every product already purchased by this customer.
    usable_ids = {o.id for o in orders
                  if o.user_id == target_user_id
                  and _clean(getattr(o, "status", "")) in CONFIRMED_STATES}
    bought_ids = {item.product_id for item in OrderItem.query.filter(
        OrderItem.order_id.in_(usable_ids)
    ).all()} if usable_ids else set()

    candidate_ids = (set(collaborative_rank) | set(popularity_rank)) - bought_ids
    if not candidate_ids:
        return []

    has_collaborative = bool(collaborative_rank)
    collab_weight, popularity_weight = ((0.65, 0.35) if has_collaborative else (0.0, 1.0))

    def hybrid_score(pid):
        collab_score = (1.0 / collaborative_rank[pid]) if pid in collaborative_rank else 0.0
        popular_score = (1.0 / popularity_rank[pid]) if pid in popularity_rank else 0.0
        return collab_weight * collab_score + popularity_weight * popular_score

    catalog = {p.id: p for p in available}
    ranked_ids = sorted(candidate_ids,
                        key=lambda pid: (hybrid_score(pid), counts.get(pid, (0, 0))[0],
                                         counts.get(pid, (0, 0))[1], -pid),
                        reverse=True)
    return [catalog[pid] for pid in ranked_ids[:limit] if pid in catalog]

def popular_for_new_customer(gender, available, items):
    """Rank eligible products by non-cancelled units sold, then order count."""
    sold = Counter()
    baskets = defaultdict(set)
    for item in items:
        quantity = int(_safe_float(item.quantity))
        if quantity > 0 and item.product_id is not None:
            sold[item.product_id] += quantity
            baskets[item.product_id].add(item.order_id)
    eligible = [p for p in available if matches_any_gender(p)]
    ranked = [p for p in eligible if sold[p.id]]
    if not ranked:
        ranked = [p for p in eligible if p.is_hot]
    ranked.sort(key=lambda p: (-sold[p.id], -len(baskets[p.id]), p.id))
    return [p.id for p in ranked[:POPULAR_LIMIT]]


def get_recommendations_and_segments(db, User, Order, OrderItem, Product, target_user_id=None, target_gender=None):
    users = {u.id: u for u in User.query.filter_by(is_admin=False)}
    orders = [o for o in Order.query.all() if o.user_id in users and _order_is_usable(o)]
    rfm = perform_customer_clustering(get_rfm_data(orders))
    analysis = rfm.set_index("user_id").to_dict("index")
    user = users.get(target_user_id)
    if not user:
        return [], analysis
    items = _get_order_items(orders, OrderItem)
    matrix = _build_user_item_matrix(orders, OrderItem)
    catalog = {p.id: p for p in Product.query.all()}
    available = [p for p in get_available_products(Product) if p.variants]
    segments = dict(zip(rfm.user_id, rfm.Segment))
    uid = user.id
    purchases = sum(o.user_id == uid for o in orders)
    if purchases == 0:
        return popular_for_new_customer(user.gender, available, items), analysis
    # Separate preference sources. Pending must not outrank a confirmed type.
    own = {o.id: o for o in orders if o.user_id == uid}
    confirmed, pending = Counter(), Counter()
    confirmed_recent, pending_recent = {}, {}
    for item in items:
        order = own.get(item.order_id)
        p = catalog.get(item.product_id)
        if not order or not p or not matches_any_gender(p) or not get_product_type_key(p):
            continue
        status = _clean(order.status)
        if status in CONFIRMED_STATES:
            history, recent = confirmed, confirmed_recent
        elif status == 'pending':
            history, recent = pending, pending_recent
        else:
            continue
        history[p.id] += max(1, item.quantity or 1)
        key = (order.created_at or datetime.min, order.id)
        recent[p.id] = max(key, recent.get(p.id, key))

    # Customer tier controls eligibility only. Do not filter this list by the
    # account's Male/Female value: a customer who bought products for multiple
    # genders should receive recommendations learned from all those purchases.
    customer_group = _clean(getattr(user, "customer_group", "new"))
    eligible = {
        p.id for p in available
        if _clean(getattr(p, "target_group", "all")) in ("all", customer_group)
        and matches_any_gender(p)
        and get_product_type_key(p)
    }
    selected = []
    for history, recent, is_pending in ((confirmed, confirmed_recent, False),
                                       (pending, pending_recent, True)):
        if not history or len(selected) >= SELECTED_MIN:
            continue
        matrix[uid] = history
        rows = signals(uid, user.gender, matrix, catalog, available, segments)
        source = [o for o in orders if o.user_id != uid or
                  (_clean(o.status) == 'pending' if is_pending else _clean(o.status) in CONFIRMED_STATES)]
        prior = PRIORS[segments.get(uid, "New/Occasional")]
        if sum(o.user_id == uid for o in source) <= 2:
            prior = (.4 * prior[0], .6 + .4 * prior[1], .4 * prior[2])
        weights = calibrated_weights(uid, user.gender, source, items, catalog, available, prior)

        def score(pid):
            return sum(a*b for a, b in zip(rows[pid], weights)), rows[pid][2], pid

        unseen = eligible.intersection(rows).difference(confirmed, pending, selected)
        selected.extend(sorted(unseen, key=score, reverse=True)[:SELECTED_LIMIT - len(selected)])
        # Do not backfill with previously purchased products. If fewer than
        # SELECTED_MIN eligible unseen matches exist, show fewer cards.
    return selected, analysis
