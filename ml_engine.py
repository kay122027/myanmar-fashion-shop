from collections import Counter
import pandas as pd
from datetime import datetime
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

def get_recommendations_and_segments(db, User, Order, OrderItem, Product, target_user_id=None):
    orders = Order.query.filter(Order.status != 'Cancelled').all()
    if not orders:
        return [], {}

    # 1. Data Preprocessing & RFM Analysis
    now = datetime.now()
    data = []
    for o in orders:
        if not o.created_at or o.user_id is None:
            continue
        data.append({
            'user_id': o.user_id,
            'days_ago': max((now - o.created_at).days, 0),
            'order_id': o.id,
            'amount': o.total_amount or 0
        })

    if not data:
        return [], {}

    df = pd.DataFrame(data)
    rfm = df.groupby('user_id').agg({
        'days_ago': 'min',
        'order_id': 'count',
        'amount': 'sum'
    }).reset_index()
    rfm.columns = ['user_id', 'Recency', 'Frequency', 'Monetary']

    # 2. K-Means Clustering
    segments = {}
    if len(rfm) >= 3:
        scaler = StandardScaler()
        rfm_scaled = scaler.fit_transform(rfm[['Recency', 'Frequency', 'Monetary']])
        kmeans = KMeans(n_clusters=3, random_state=42, n_init=10)
        rfm['Cluster'] = kmeans.fit_predict(rfm_scaled)

        cluster_means = rfm.groupby('Cluster')['Monetary'].mean().sort_values()
        labels = {
            cluster_means.index[0]: 'New / Low Spender',
            cluster_means.index[1]: 'Regular Customer',
            cluster_means.index[2]: 'VIP / High Value'
        }
        rfm['Segment'] = rfm['Cluster'].map(labels)
    else:
        rfm['Segment'] = 'Regular Customer'

    for _, row in rfm.iterrows():
        user = User.query.get(int(row['user_id']))
        if user:
            segments[user.name] = row['Segment']

    # 3. Personalized Product Recommendation
    rec_product_ids = []
    if target_user_id and target_user_id in rfm['user_id'].values:
        user_order_ids = [o.id for o in orders if o.user_id == target_user_id]
        user_items = OrderItem.query.filter(OrderItem.order_id.in_(user_order_ids)).all()
        bought_product_ids = set(i.product_id for i in user_items if i.product_id is not None)

        bought_products = Product.query.filter(Product.id.in_(bought_product_ids)).all() if bought_product_ids else []
        bought_categories = set(p.category_id for p in bought_products if p.category_id is not None)
        bought_colors = set(p.color for p in bought_products if p.color)

        user_segment = rfm[rfm['user_id'] == target_user_id]['Segment'].values[0]
        similar_users = rfm[
            (rfm['Segment'] == user_segment) & (rfm['user_id'] != target_user_id)
        ]['user_id'].tolist()

        peer_order_ids = [
            o.id for o in orders
            if (o.user_id in similar_users if similar_users else True)
            and o.id not in user_order_ids
        ]
        peer_items = OrderItem.query.filter(OrderItem.order_id.in_(peer_order_ids)).all() if peer_order_ids else []
        peer_counts = Counter(
            i.product_id for i in peer_items
            if i.product_id is not None and i.product_id not in bought_product_ids
        )

        candidate_ids = set(peer_counts.keys())
        if bought_categories:
            cat_filter = Product.category_id.in_(bought_categories)
            if bought_product_ids:
                cat_filter = cat_filter & (~Product.id.in_(bought_product_ids))
            for p in Product.query.filter(cat_filter).all():
                candidate_ids.add(p.id)

        candidate_products = {
            p.id: p for p in (Product.query.filter(Product.id.in_(candidate_ids)).all() if candidate_ids else [])
        }

        scored = []
        for pid in candidate_ids:
            score = peer_counts.get(pid, 0) * 2
            prod = candidate_products.get(pid)
            if prod:
                if prod.category_id in bought_categories:
                    score += 6
                if prod.color and prod.color in bought_colors:
                    score += 3
        scored.append((score, pid))

        scored.sort(key=lambda x: (-x[0], x[1]))
        rec_product_ids = [pid for _, pid in scored[:4]]

        if len(rec_product_ids) < 4:
            exclude_ids = bought_product_ids | set(rec_product_ids)
            query = Product.query
            if exclude_ids:
                query = query.filter(~Product.id.in_(exclude_ids))
            filler_products = query.limit(4 - len(rec_product_ids)).all()
            rec_product_ids.extend([p.id for p in filler_products])
    print("DEBUG target_user_id:", target_user_id)
    print("DEBUG rec_product_ids:", rec_product_ids)
    return rec_product_ids, segments
