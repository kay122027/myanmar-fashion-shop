import smtplib
import threading
import os
import secrets
import hashlib
import hmac
import time
import uuid
import re
from datetime import datetime, date, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

from ml_engine import (get_recommendations_and_segments, _order_is_usable,
                       customers_also_love, get_customers_also_love, get_hybrid_customers_also_love, get_available_products)

app = Flask(__name__)

# Credentials intentionally remain in this source file, as requested.
ADMIN_EMAIL = "kayzinmyat631@gmail.com"
ADMIN_APP_PASSWORD = "zryrjmciakpiprcj"
app.secret_key =  'myanmar_boutique_secret_key'

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///shop.db'
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('HTTPS_ENABLED', '').strip() == '1'
app.config['PERMANENT_SESSION_LIFETIME'] = 60 * 60 * 24 * 7
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db = SQLAlchemy(app)


# ================= 1. DATABASE TABLES =================
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(225))
    is_admin = db.Column(db.Boolean, default=False)
    customer_group = db.Column(db.String(20), default='New')  # New, Normal, VIP, VVIP
    manual_group = db.Column(db.String(20), nullable=True, default=None)  # Admin manual override
    gender = db.Column(db.String(20), nullable=True)  # Male, Female; required for customer recommendations
    total_spent = db.Column(db.Integer, default=0)
    order_count = db.Column(db.Integer, default=0)


class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'))
    fabric = db.Column(db.String(50))
    color = db.Column(db.String(50))
    pattern = db.Column(db.String(50))
    occasion = db.Column(db.String(50))
    side_style = db.Column(db.String(100), nullable=True)

    price = db.Column(db.Integer)
    description = db.Column(db.Text)
    image = db.Column(db.String(200))
    is_hot = db.Column(db.Boolean, default=False)
    target_group = db.Column(db.String(20), default='All')  # All, VVIP, VIP, Normal, New
    confirmed_unisex = db.Column(db.Boolean, default=False)
    garment_type = db.Column(db.String(30))
    target_gender = db.Column(db.String(20), default='Unknown')  # Male, Female, Unisex
    discount_price = db.Column(db.Integer, nullable=True)
    category = db.relationship('Category', backref='products')
    variants = db.relationship('ProductVariant', backref='product', cascade="all, delete-orphan")


class ProductVariant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'))
    size = db.Column(db.String(10))
    stock = db.Column(db.Integer, default=0)
    # Ready-made size guide values entered by Admin; measurements are inches.
    weight_range = db.Column(db.String(40), nullable=True)
    bust = db.Column(db.String(20), nullable=True)
    waist = db.Column(db.String(20), nullable=True)
    hip = db.Column(db.String(20), nullable=True)
    left_cup = db.Column(db.String(20), nullable=True)
    right_cup = db.Column(db.String(20), nullable=True)
    shoulder = db.Column(db.String(20), nullable=True)  # Ready-made shoulder width in inches


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    phone = db.Column(db.String(30))
    shipping_address = db.Column(db.Text)
    payment_method = db.Column(db.String(50), default='COD')
    payment_ref = db.Column(db.String(120), nullable=True)
    subtotal_amount = db.Column(db.Integer, default=0)
    discount_percent = db.Column(db.Integer, default=0)
    discount_amount = db.Column(db.Integer, default=0)
    total_amount = db.Column(db.Integer)
    status = db.Column(db.String(20), default='Pending')
    created_at = db.Column(db.DateTime, default=datetime.now)
    user = db.relationship('User', backref='orders')
    items = db.relationship('OrderItem', backref='order', cascade="all, delete-orphan")


class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'))
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'))
    size = db.Column(db.String(10))
    bust = db.Column(db.String(20), nullable=True)
    left_bust = db.Column(db.String(20), nullable=True)
    right_bust = db.Column(db.String(20), nullable=True)
    waist = db.Column(db.String(20), nullable=True)
    hip = db.Column(db.String(20), nullable=True)
    length = db.Column(db.String(20), nullable=True)
    shoulder = db.Column(db.String(20), nullable=True)
    sleeve_length = db.Column(db.String(20), nullable=True)
    quantity = db.Column(db.Integer)
    price = db.Column(db.Integer)
    product = db.relationship('Product')


class CartItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    size = db.Column(db.String(10), nullable=False)
    bust = db.Column(db.String(20), nullable=True)
    left_bust = db.Column(db.String(20), nullable=True)
    right_bust = db.Column(db.String(20), nullable=True)
    waist = db.Column(db.String(20), nullable=True)
    hip = db.Column(db.String(20), nullable=True)
    length = db.Column(db.String(20), nullable=True)
    shoulder = db.Column(db.String(20), nullable=True)
    sleeve_length = db.Column(db.String(20), nullable=True)
    quantity = db.Column(db.Integer, default=1)
    added_at = db.Column(db.DateTime, default=datetime.now)

    user = db.relationship('User', backref='cart_items')
    product = db.relationship('Product')    


# ================= HELPER FUNCTIONS (GROUP & DISCOUNT LOGIC) =================
def active_order_filter():
    return db.func.lower(db.func.trim(db.func.coalesce(Order.status, ''))).notin_(['cancelled', 'canceled'])


def sync_customer_group(user):
    """
    ယခင် Order များ၏ စုစုပေါင်းသုံးစွဲငွေပေါ်မူတည်ပြီး Member Group ကို သတ်မှတ်သည်။
    - VVIP: 600,000 Ks (၆ သိန်း) နှင့်အထက်
    - VIP: 400,000 Ks (၄ သိန်း) နှင့်အထက်
    - Normal: 200,000 Ks (၂ သိန်း) နှင့်အထက်
    - New: 200,000 Ks မပြည့်သေးသူ
    """
    valid_orders = Order.query.filter(Order.user_id == user.id, active_order_filter()).all()
    order_cnt = len(valid_orders)
    spent_sum = sum(o.total_amount or 0 for o in valid_orders)

    user.order_count = order_cnt
    user.total_spent = spent_sum

    # Admin's saved manual group takes priority over automatic classification.
    if user.manual_group in ('VVIP', 'VIP', 'Normal', 'New'):
        user.customer_group = user.manual_group
    elif spent_sum >= 600000:
        user.customer_group = 'VVIP'
    elif spent_sum >= 400000:
        user.customer_group = 'VIP'
    elif spent_sum >= 200000:
        user.customer_group = 'Normal'
    else:
        user.customer_group = 'New'


def calculate_order_discount(customer_group, order_subtotal):
    """
    Customer Level ကို ယခင် Order များ၏ စုစုပေါင်းသုံးစွဲငွေဖြင့် သတ်မှတ်ထားပြီး၊
    Discount ကို လက်ရှိ Order တစ်ကြိမ်ချင်းစီ၏ subtotal ဖြင့်သာ စစ်ဆေးသည်။
    - New: ဝယ်ယူငွေမရွေး 3%
    - Normal: လက်ရှိ Order 200,000 Ks နှင့်အထက်မှ 5%
    - VIP: လက်ရှိ Order 400,000 Ks နှင့်အထက်မှ 10%
    - VVIP: လက်ရှိ Order 600,000 Ks နှင့်အထက်မှ 15%
    """
    group = (customer_group or 'New').strip().upper()
    subtotal = max(0, int(order_subtotal or 0))

    if group == 'VVIP':
        discount_pct = 15 if subtotal >= 600000 else 0
    elif group == 'VIP':
        discount_pct = 10 if subtotal >= 400000 else 0
    elif group == 'NORMAL':
        discount_pct = 5 if subtotal >= 200000 else 0
    else:
        # New Customer receives 3% on every order, regardless of subtotal.
        discount_pct = 3

    discount_amt = int(subtotal * discount_pct / 100)
    final_total = subtotal - discount_amt
    return discount_pct, discount_amt, final_total


def calculate_vvip_free_discount(customer_group, unit_prices):
    """Legacy compatibility helper; VVIP now receives the standard 15% discount only."""
    return 0, 0


def get_current_user():
    if 'user_id' in session:
        return db.session.get(User, session['user_id'])
    return None


@app.context_processor
def storefront_navigation():
    if 'user_id' in session:
        quantity = db.session.query(db.func.sum(CartItem.quantity)).filter(
            CartItem.user_id == session['user_id']
        ).scalar()
    else:
        quantity = sum(item['quantity'] for item in session.get('cart', []))
    return dict(bag_count=quantity or 0, nav_categories=Category.query.order_by(Category.id).all())


@app.route("/")
@app.route("/home")
def home():
    arrivals = Product.query.order_by(Product.id.desc()).limit(4).all()
    hot_since = datetime.now() - timedelta(days=30)
    recent_sales = (
        db.session.query(OrderItem.product_id, db.func.sum(OrderItem.quantity).label('units'))
        .join(Order, OrderItem.order_id == Order.id)
        .join(User, Order.user_id == User.id)
        .filter(
            Order.created_at >= hot_since,
            active_order_filter(),
            User.is_admin.is_(False),
            OrderItem.quantity > 0
        )
        .group_by(OrderItem.product_id)
        .order_by(db.func.sum(OrderItem.quantity).desc(), OrderItem.product_id.asc())
        .limit(5).all()
    )
    hot_ids = {pid for pid, units in recent_sales}
    for product in arrivals:
        product.is_hot = product.id in hot_ids
    return render_template("home.html", arrivals=arrivals)


# ================= 2. USER SIDE FLOW =================
@app.route("/enter-site")
def enter_site():
    session["entered_site"] = True
    return redirect(url_for("auth", mode="login"))


@app.route("/shop")
def index():
    if not session.get("entered_site"):
        session["entered_site"] = True

    current_user = get_current_user()

    cat_id = request.args.get('category')
    selected_gender = request.args.get('gender', '').strip()
    if selected_gender not in ('Men', 'Women', 'Child'):
        selected_gender = ''
    gender_value = {'Men': 'Male', 'Women': 'Female', 'Child': 'Child'}.get(selected_gender)
    search_q = request.args.get('q', '').strip()
    user_group = current_user.customer_group if current_user else 'New'

    query = Product.query
    if gender_value:
        query = query.filter(Product.target_gender == gender_value)
    category = db.session.get(Category, int(cat_id)) if cat_id and cat_id.isdecimal() and len(cat_id) < 10 else None
    collection = category.name if category else ''
    if cat_id:
        if collection in ('ကရင်ထည်', 'မွန်ထည်', 'ရှမ်းထည်', 'ကချင်ထည်'):
            query = query.filter(db.or_(Product.category_id == cat_id, Product.name.contains(collection)))
        elif collection == 'ပွဲတက်ဝတ်စုံ':
            query = query.filter(db.or_(Product.category_id == cat_id, Product.occasion.contains('ပွဲတက်'),
                                        Product.occasion.ilike('%formal%'), Product.occasion.ilike('%ceremony%')))
        else:
            query = query.filter_by(category_id=cat_id)

    if search_q:
        like_pattern = f"%{search_q}%"
        search_conditions = [Product.name.ilike(like_pattern)]

        for col_name in ['description', 'color', 'fabric', 'pattern', 'occasion', 'material']:
            if hasattr(Product, col_name):
                search_conditions.append(getattr(Product, col_name).ilike(like_pattern))

        if 'Category' in globals() and hasattr(Product, 'category_id'):
            query = query.outerjoin(Category, Product.category_id == Category.id)
            search_conditions.append(Category.name.ilike(like_pattern))

        query = query.filter(db.or_(*search_conditions)).distinct()

    sort_order = {
        'newest': Product.id.desc(),
        'price-low': db.func.coalesce(Product.discount_price, Product.price).asc(),
        'price-high': db.func.coalesce(Product.discount_price, Product.price).desc()
    }
    order_by = sort_order.get(request.args.get('sort'), Product.is_hot.desc())
    products = query.order_by(order_by, Product.id.asc()).all()

    # Automatic HOT products: top 5 by units sold in the rolling last 30 days.
    # Exclude cancelled orders and admin accounts. This is display-only and never
    # writes to Product.is_hot or modifies the database.
    hot_since = datetime.now() - timedelta(days=30)
    recent_sales = (
        db.session.query(OrderItem.product_id, db.func.sum(OrderItem.quantity).label('units'))
        .join(Order, OrderItem.order_id == Order.id)
        .join(User, Order.user_id == User.id)
        .filter(
            Order.created_at >= hot_since,
            active_order_filter(),
            User.is_admin.is_(False),
            OrderItem.quantity > 0
        )
        .group_by(OrderItem.product_id)
        .order_by(db.func.sum(OrderItem.quantity).desc(), OrderItem.product_id.asc())
        .limit(5).all()
    )
    auto_hot_ids = {pid for pid, units in recent_sales}
    for product in products:
        product.is_hot = product.id in auto_hot_ids

    # VIP နဲ့ Normal Customer များ Site ထဲ ဝင်လာချိန် သက်ဆိုင်ရာ ဝတ်စုံ လက်ကျန်နည်းနေမှု Notification
    low_stock_alerts = []
    if current_user and user_group in ['VIP', 'Normal']:
        past_items = (
            OrderItem.query.join(Order)
            .filter(Order.user_id == current_user.id, active_order_filter())
            .all()
        )
        preferred_cat_ids = list({
            it.product.category_id for it in past_items
            if it.product and it.product.category_id
        })

        candidate_products = Product.query.filter(
            Product.target_group.in_([user_group, 'All'])
        ).all()

        for p in candidate_products:
            if preferred_cat_ids and p.category_id not in preferred_cat_ids:
                continue

            total_left = sum(v.stock for v in p.variants if v.stock > 0)
            size_details = [f"{v.size}: {v.stock} ထည်" for v in p.variants if 0 < v.stock <= 5]

            if 0 < total_left <= 10 or size_details:
                low_stock_alerts.append({
                    'product_id': p.id,
                    'name': p.name,
                    'category': p.category.name if p.category else 'ဝတ်စုံ',
                    'total_left': total_left,
                    'size_summary': ', '.join(size_details) if size_details else f"စုစုပေါင်း {total_left} ထည်"
                })
        low_stock_alerts = low_stock_alerts[:4]

    group_matched_items, rec_items, popular_items = [], [], []
    ordered_ids, pending_ids = set(), set()
    browse_all = not (cat_id or selected_gender or search_q or request.args.get('sort'))
    if browse_all and current_user and not current_user.is_admin:
        rec_ids, _ = get_recommendations_and_segments(
            db, User, Order, OrderItem, Product, current_user.id
        )
        by_id = {p.id: p for p in products}
        ranked = [by_id[pid] for pid in rec_ids if pid in by_id]
        purchases = Order.query.filter(Order.user_id == current_user.id, active_order_filter()).all()
        if purchases:
            group_matched_items = ranked
            for order in purchases:
                ids = {item.product_id for item in order.items}
                ordered_ids.update(ids)
                if (order.status or '').strip().lower() == 'pending':
                    pending_ids.update(ids)
        # Popular Products is populated independently below from aggregate sales.
    shirt_units = {}
    if browse_all and not (current_user and current_user.is_admin):
        sales = (db.session.query(OrderItem.product_id, db.func.sum(OrderItem.quantity),
                                  db.func.count(db.distinct(Order.user_id)))
                 .select_from(OrderItem).join(Order).join(User, Order.user_id == User.id)
                 .filter(active_order_filter(), User.is_admin.is_(False), OrderItem.quantity > 0)
                 .group_by(OrderItem.product_id).all())
        available = [p for p in get_available_products(Product) if p.variants]
        shirt_units = {pid: units for pid, units, _ in sales}
        if current_user and not current_user.is_admin and current_user.gender in ('Male', 'Female'):
            all_orders = Order.query.filter(Order.user_id.in_(
                db.session.query(User.id).filter(User.is_admin.is_(False))
            )).all()
            rec_items = get_hybrid_customers_also_love(
                current_user.id, user_group or 'New', all_orders,
                OrderItem, Product, available, sales
            )
            # Customers Also Love blends all-customer collaborative purchase
            # patterns (65%) with overall popularity (35%). It intentionally
            # includes Male, Female and Unisex products in the same section.
        # Aggregate popularity is always shown as its own independent section.
        # Signed-in customers see products matching their gender; visitors see
        # the overall catalog's popular items.
        popularity_gender = (current_user.gender if current_user and not current_user.is_admin
                             and current_user.gender in ('Male', 'Female') else None)
        popular_items = customers_also_love(available, sales, gender=popularity_gender)
        if not popular_items and popularity_gender:
            popular_items = customers_also_love(available, sales)

    # Category dropdown follows the selected Shop By gender.
    # All shows every category; Men/Women/Child show categories that have
    # at least one product assigned to that audience.
    category_query = db.session.query(Category).join(
        Product, Product.category_id == Category.id
    )
    if gender_value:
        category_query = category_query.filter(Product.target_gender == gender_value)
    filter_categories = category_query.distinct().order_by(Category.name.asc()).all()

    # ================= CUSTOMER NOTIFICATIONS & TIER PROGRESS =================
    customer_notifications = []
    upgrade_progress = None

    if current_user and not current_user.is_admin:
        # 1. Order Status Notifications
        recent_orders = Order.query.filter_by(user_id=current_user.id).order_by(Order.id.desc()).limit(5).all()
        for o in recent_orders:
            if o.status and o.status != 'Pending':
                customer_notifications.append({
                    'type': 'order',
                    'badge': o.status,
                    'message': f"သင့် Order #{o.id} ရဲ့ အခြေအနေကို {o.status} သို့ ပြောင်းလဲပြီးပါပြီ။"
                })

        # 2. Group & Discount Notification
        grp = user_group or 'New'
        if grp == 'VVIP':
            disc_text = "စုစုပေါင်း ၆ သိန်း ပြည့်မီထားသဖြင့် VVIP အဆင့် 15% Discount ရရှိနေပါသည်။"
        elif grp == 'VIP':
            disc_text = "စုစုပေါင်း ၄ သိန်း ပြည့်မီထားသဖြင့် VIP အဆင့် 10% Discount ရရှိနေပါသည်။"
        elif grp == 'Normal':
            disc_text = "စုစုပေါင်း ၂ သိန်း ပြည့်မီထားသဖြင့် Normal အဆင့် 5% Discount ရရှိနေပါသည်။"
        else:
            disc_text = "New Member အဖြစ် ကြိုဆိုပါတယ်။ ဝယ်ယူမှုတိုင်း 3% Discount ရရှိပါမည်။"

        customer_notifications.append({
            'type': 'group',
            'badge': grp,
            'message': disc_text
        })

        # 3. ဝယ်နေကျ (အဝယ်အများဆုံး) Item များ Stock နည်းနေကြောင်း အသိပေးခြင်း
        purchased_counts = {}
        all_u_orders = Order.query.filter(
            Order.user_id == current_user.id,
            active_order_filter()
        ).all()

        for ord_obj in all_u_orders:
            for item in ord_obj.items:
                pid = getattr(item, 'product_id', None) or (item.variant.product_id if getattr(item, 'variant', None) else None)
                if pid:
                    purchased_counts[pid] = purchased_counts.get(pid, 0) + (item.quantity or 1)

        top_product_ids = sorted(purchased_counts, key=purchased_counts.get, reverse=True)
        for pid in top_product_ids:
            prod = db.session.get(Product, pid)
            if prod:
                low_vars = [v for v in prod.variants if (v.stock or 0) <= 5]
                if low_vars:
                    detail_text = ", ".join([f"{v.size} ({v.stock} ထည်)" for v in low_vars])
                    customer_notifications.append({
                        'type': 'low_stock',
                        'badge': 'Low Stock',
                        'message': f"သင်ဝယ်နေကျ '{prod.name}' မှာ instock နည်းနေပါပြီ — {detail_text} သာ ကျန်ပါတော့တယ်။"
                    })

        # 4. Tier Upgrade Progress (Normal -> VIP -> VVIP)
        current_spent = sum(o.total_amount or 0 for o in all_u_orders)
        normal_min = 200000
        vip_min = 400000
        vvip_min = 600000

        if current_spent < normal_min:
            target_label, target_amount = "Normal", normal_min
        elif current_spent < vip_min:
            target_label, target_amount = "VIP", vip_min
        elif current_spent < vvip_min:
            target_label, target_amount = "VVIP", vvip_min
        else:
            target_label, target_amount = "VVIP", vvip_min

        remaining = max(0, target_amount - current_spent)
        percent = min(100, int((current_spent / target_amount) * 100))

        upgrade_progress = {
            'current_spent': current_spent,
            'target_label': target_label,
            'target_amount': target_amount,
            'remaining': remaining,
            'percent': percent
        }

    return render_template('index.html',
                           products=products,
                           popular_items=popular_items,
                           ordered_ids=ordered_ids, pending_ids=pending_ids,
                           group_matched_items=group_matched_items,
                           low_stock_alerts=low_stock_alerts,
                           rec_items=rec_items, shirt_units=shirt_units,
                           current_user=current_user,
                           user_group=user_group,
                           customer_notifications=customer_notifications,
                           search_q=search_q,
                           upgrade_progress=upgrade_progress,
                           selected_gender=selected_gender,
                           filter_categories=filter_categories)


@app.route('/product/<int:id>')
def product_detail(id):
    product = Product.query.get_or_404(id)
    current_user = get_current_user()
    return render_template('product_detail.html', product=product, current_user=current_user)


@app.route('/add_to_cart/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    # Shopping actions require a signed-in customer account.
    if 'user_id' not in session or session.get('is_admin'):
        flash('ပစ္စည်းဝယ်ယူရန် Customer Account ဖြင့် Login ဝင်ပေးပါ။', 'warning')
        return redirect(url_for('auth'))

    size = request.form.get('size')
    if not size or size == 'Custom' or request.form.get('custom_size') == '1':
        flash('ဆိုင်မှ သတ်မှတ်ထားသော Size ကို ရွေးပေးပါ။', 'warning')
        return redirect(url_for('product_detail', id=product_id))
    try:
        qty = max(1, int(request.form.get('quantity', 1)))
    except (TypeError, ValueError):
        qty = 1
    side_style = (request.form.get('side_style') or '').strip()
    variant = ProductVariant.query.filter_by(product_id=product_id, size=size).first()
    if not variant or (variant.stock or 0) < qty:
        flash('ရွေးချယ်ထားသော Size အတွက် Stock မလုံလောက်ပါ။', 'danger')
        return redirect(url_for('product_detail', id=product_id))
    measurements = {
        'bust': variant.bust,
        'waist': variant.waist,
        'hip': variant.hip,
        'shoulder': variant.shoulder,
    }

    if 'user_id' in session:
        existing = CartItem.query.filter_by(
            user_id=session['user_id'], product_id=product_id, size=size
        ).first()
        if existing:
            if existing.quantity + qty > variant.stock:
                flash('Stock မလုံလောက်ပါ။', 'warning')
                return redirect(url_for('view_cart'))
            existing.quantity += qty
            existing.added_at = datetime.now()
        else:
            db.session.add(CartItem(
                user_id=session['user_id'], product_id=product_id, size=size,
                quantity=qty, added_at=datetime.now(), **measurements
            ))
        db.session.commit()
    else:
        cart = session.get('cart', [])
        cart.append({'product_id': product_id, 'size': size, 'side_style': side_style,
                     'quantity': qty, **measurements})
        session['cart'] = cart
        session.modified = True

    flash('Cart ထဲ ထည့်ပြီးပါပြီ။', 'success')
    next_url = request.form.get('next') or request.referrer
    if next_url and '/add_to_cart/' not in next_url:
        return redirect(next_url)
    return redirect(url_for('view_cart'))


@app.post('/cart/quantity/<int:item_id>')
def change_quantity(item_id):
    if not session.get('user_id') or session.get('is_admin'):
        return redirect(url_for('auth'))
    item = CartItem.query.filter_by(user_id=session['user_id'], id=item_id).first_or_404()
    delta = request.form.get('delta', type=int)
    variant = ProductVariant.query.filter_by(product_id=item.product_id, size=item.size).first()
    if delta in (-1, 1) and item.quantity + delta > 0 and (
            item.size == 'Custom' or (variant and item.quantity + delta <= (variant.stock or 0))):
        item.quantity += delta
        db.session.commit()
    else:
        flash('အရေအတွက်နှင့် လက်ကျန်ကို စစ်ဆေးပါ။', 'warning')
    return redirect(url_for('view_cart'))


@app.route('/cart/remove/<int:index>', methods=['POST'])
def remove_cart_item(index):
    if 'user_id' in session:
        db_items = CartItem.query.filter_by(user_id=session['user_id']).order_by(CartItem.id.asc()).all()
        if 0 <= index < len(db_items):
            db.session.delete(db_items[index])
            db.session.commit()
            flash('Cart ထဲမှ ပစ္စည်းဖယ်ရှားပြီးပါပြီ။', 'info')
    else:
        cart = session.get('cart', [])
        if 0 <= index < len(cart):
            cart.pop(index)
            session['cart'] = cart
            flash('Cart ထဲမှ ပစ္စည်းဖယ်ရှားပြီးပါပြီ။', 'info')
    return redirect(url_for('view_cart'))


@app.route('/cart')
def view_cart():
    # Cart and checkout are available only to signed-in customer accounts.
    if 'user_id' not in session or session.get('is_admin'):
        flash('Cart ကြည့်ရန်နှင့် ဝယ်ယူရန် Customer Account ဖြင့် Login ဝင်ပေးပါ။', 'warning')
        return redirect(url_for('auth'))
    if not session.get("entered_site"):
        session["entered_site"] = True

    cart_items = []
    subtotal = 0

    if 'user_id' in session:
        db_items = CartItem.query.filter_by(user_id=session['user_id']).order_by(CartItem.id.asc()).all()
        for ci in db_items:
            prod = ci.product
            if prod:
                unit_price = prod.discount_price if prod.discount_price else prod.price
                line_total = unit_price * ci.quantity
                subtotal += line_total
                cart_items.append({
                    'product': prod, 'cart_id': ci.id,
                    'size': ci.size,
                    'bust': ci.bust, 'waist': ci.waist, 'hip': ci.hip,
                    'length': ci.length, 'shoulder': ci.shoulder, 'sleeve_length': ci.sleeve_length,
                    'quantity': ci.quantity,
                    'price': unit_price,
                    'subtotal': line_total
                })
    else:
        cart = session.get('cart', [])
        for item in cart:
            prod = db.session.get(Product, item['product_id'])
            if prod:
                unit_price = prod.discount_price if prod.discount_price else prod.price
                line_total = unit_price * item['quantity']
                subtotal += line_total
                cart_items.append({
                    'product': prod,
                    'size': item['size'],
                    'bust': item.get('bust'), 'waist': item.get('waist'), 'hip': item.get('hip'),
                    'length': item.get('length'), 'shoulder': item.get('shoulder'), 'sleeve_length': item.get('sleeve_length'),
                    'quantity': item['quantity'],
                    'price': unit_price,
                    'subtotal': line_total
                })

    current_user = get_current_user()
    effective_group = current_user.customer_group if current_user and not current_user.is_admin else 'New'
    discount_pct, discount_amt, final_total = calculate_order_discount(effective_group, subtotal)

    unit_prices = []
    for c_item in cart_items:
        unit_prices.extend([c_item['price']] * c_item['quantity'])

    free_qty, free_amount = calculate_vvip_free_discount(effective_group, unit_prices)
    final_total = max(0, final_total - free_amount)

    return render_template('cart.html',
                           cart_items=cart_items,
                           subtotal=subtotal,
                           discount_pct=discount_pct,
                           discount_amt=discount_amt,
                           free_qty=free_qty,
                           free_amount=free_amount,
                           final_total=final_total,
                           current_user=current_user)
VALID_REGIONS = {
    "Yangon", "Mandalay", "Naypyidaw", "Ayeyarwady", "Bago",
    "Sagaing", "Magway", "Tanintharyi", "Shan", "Mon",
    "Kayin", "Kachin", "Kayah", "Chin", "Rakhine"
}

def validate_real_address(region, township, detail_address):
    region = (region or "").strip()
    township = (township or "").strip()
    detail = (detail_address or "").strip()

    # 1. တိုင်း/ပြည်နယ် မှန်မမှန် စစ်ခြင်း
    if region not in VALID_REGIONS:
        return False, "ကျေးဇူးပြု၍ စာရင်းထဲမှ တိုင်းဒေသကြီး/ပြည်နယ်ကို ရွေးချယ်ပါ။"

    # 2. မြို့/မြို့နယ် ရွေးထားမထား စစ်ခြင်း
    if not township:
        return False, "ကျေးဇူးပြု၍ မြို့/မြို့နယ်ကို ရွေးချယ်ပါ။"

    # 3. လိပ်စာအသေးစိတ် အနည်းဆုံး ၁၀ လုံး ရှိရမည်
    if len(detail) < 10:
        return False, "လိပ်စာအသေးစိတ်ကို အနည်းဆုံး စာလုံး ၁၀ လုံး ပြည့်စုံစွာ ထည့်သွင်းပါ။"

    # 4. ဂဏန်းချည်းပဲ မဖြစ်ရ
    if detail.isdigit():
        return False, "ဂဏန်းချည်းပဲ မထည့်ဘဲ လမ်းနာမည်နှင့် ရပ်ကွက်ပါ ထည့်သွင်းပါ။"

    # 5. asdf, xxxx, 1111 လို စာလုံးထပ်နေတာမျိုး လက်မခံခြင်း
    if len(set(detail.lower().replace(" ", ""))) <= 3:
        return False, "လိပ်စာ မမှန်ကန်ပါ။ တကယ်ရှိသော အိမ်အမှတ်၊ လမ်း၊ ရပ်ကွက်ကို ထည့်သွင်းပါ။"

    return True, f"{detail}, {township}, {region}"


@app.route('/checkout', methods=['POST'])
def checkout():
    if 'user_id' not in session or session.get('is_admin'):
        flash('ဝယ်ယူရန် Customer Account ဖြင့် Login အရင်ဝင်ပါ။', 'warning')
        return redirect(url_for('auth'))

    user = db.session.get(User, session['user_id'])
    if user is None or user.is_admin:
        session.pop('user_id', None)
        flash('Customer Account ဖြင့် Login ပြန်ဝင်ပေးပါ။', 'warning')
        return redirect(url_for('auth'))
    db_cart_items = CartItem.query.filter_by(user_id=user.id).order_by(CartItem.id.asc()).all()
    if not db_cart_items:
        return redirect(url_for('index'))

    phone = (request.form.get('phone') or '').strip()
    region = (request.form.get('region') or '').strip()
    township = (request.form.get('township') or '').strip()
    raw_address = (request.form.get('shipping_address') or '').strip()
    payment_method = (request.form.get('payment_method') or 'COD').strip()
    payment_ref = (request.form.get('payment_ref') or '').strip()

    if not phone:
        flash('ဖုန်းနံပါတ်ကို ထည့်သွင်းပေးပါ။', 'warning')
        return redirect(url_for('view_cart'))

    is_valid_addr, addr_result = validate_real_address(region, township, raw_address)
    if not is_valid_addr:
        flash(addr_result, 'danger')
        return redirect(url_for('view_cart'))

    shipping_address = addr_result

    subtotal = 0
    prepared_items = []

    for ci in db_cart_items:
        prod = ci.product
        variant = ProductVariant.query.filter_by(product_id=prod.id, size=ci.size).first() if prod and ci.size != 'Custom' else None
        if prod and ((ci.size == 'Custom') or (variant and variant.stock >= ci.quantity)):
            unit_price = prod.discount_price if prod.discount_price else prod.price
            subtotal += unit_price * ci.quantity
            prepared_items.append((prod, variant, ci.size, ci.quantity, unit_price, ci))

    if not prepared_items or len(prepared_items) != len(db_cart_items):
        flash('Stock မလုံလောက်သောကြောင့် ဝယ်ယူမှု မအောင်မြင်ပါ။', 'danger')
        return redirect(url_for('view_cart'))

    unit_prices = []
    for prod, variant, size, qty, unit_price, ci in prepared_items:
        unit_prices.extend([unit_price] * qty)

    discount_pct, discount_amt, final_total = calculate_order_discount(user.customer_group, subtotal)
    free_qty, free_amount = calculate_vvip_free_discount(user.customer_group, unit_prices)
    final_total = max(0, final_total - free_amount)

    if free_qty > 0:
        flash(f"VVIP Privilege အရ Free item {free_qty} ထည်အတွက် {free_amount:,} Ks လျှော့ပေးလိုက်ပါသည်။", 'success')

    order = Order(
        user_id=user.id,
        phone=phone,
        shipping_address=shipping_address,
        payment_method=payment_method,
        payment_ref=payment_ref,
        subtotal_amount=subtotal,
        discount_percent=discount_pct,
        discount_amount=discount_amt,
        total_amount=final_total,
    )
    db.session.add(order)
    db.session.flush()

    for prod, variant, size, qty, unit_price, ci in prepared_items:
        if variant:
            variant.stock -= qty
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=prod.id,
            size=size,
            bust=ci.bust, left_bust=ci.left_bust, right_bust=ci.right_bust, waist=ci.waist, hip=ci.hip, length=ci.length,
            shoulder=ci.shoulder, sleeve_length=ci.sleeve_length,
            quantity=qty,
            price=unit_price
        ))

    db.session.commit()
    sync_customer_group(user)
    db.session.commit()

    CartItem.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    session['cart'] = []
    flash(
        "ဝယ်ယူမှု အောင်မြင်ပါပြီ။ ၃ ရက်အတွင်း ပေးထားသော လိပ်စာသို့ Delivery ဖြင့် ပို့ဆောင်ပေးပါမည်။ "
        "Delivery ဖိုးကို ပစ္စည်းရောက်မှ ရှင်းပေးပါ။ "
        "ဝယ်ယူအားပေးမှုအတွက် အထူးကျေးဇူးတင်ပါသည်။ Kaykay Online Shop မှ ကြိုဆိုလျက်ပါ။",
        "success"
    )
    return redirect(url_for('index'))


@app.route('/orders')
def order_history():
    if session.get('is_admin'):
        return redirect(url_for('admin_dashboard'))
    if 'user_id' not in session:
        return redirect(url_for('auth'))
    current_user = get_current_user()
    orders = Order.query.filter_by(user_id=session['user_id']).order_by(Order.id.desc()).all()
    return render_template('orders.html', orders=orders, current_user=current_user)


def validate_strong_password(password):
    """
    Strong password rules:
    - At least 8 characters
    - At least 1 uppercase letter (A-Z)
    - At least 1 lowercase letter (a-z)
    - At least 1 digit (0-9)
    - At least 1 special character (!@#$%^&* etc.)
    """
    if len(password) < 8:
        return False, "Password သည် အနည်းဆုံး ၈ လုံး ရှိရပါမည်။"
    if not re.search(r"[A-Z]", password):
        return False, "Password တွင် အင်္ဂလိပ်စာလုံးအကြီး (A-Z) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    if not re.search(r"[a-z]", password):
        return False, "Password တွင် အင်္ဂလိပ်စာလုံးအသေး (a-z) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    if not re.search(r"\d", password):
        return False, "Password တွင် ဂဏန်း (0-9) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\;/~`]", password):
        return False, "Password တွင် Special Character (@, #, $, ! စသည်) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    return True, ""


class PasswordReset(db.Model):
    user_id = db.Column(db.Integer, primary_key=True)
    digest = db.Column(db.String(128), nullable=False)
    expires = db.Column(db.Float, nullable=False)
    attempts = db.Column(db.Integer, default=0)


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        user = User.query.filter_by(email=email, is_admin=False).first()
        session['recovery_email'] = email
        if user:
            old = db.session.get(PasswordReset, user.id)
            if not old or old.expires <= time.time() + 240:
                code = secrets.token_hex(5)
                challenge = PasswordReset(user_id=user.id, digest=hashlib.sha256(code.encode()).hexdigest(),
                                          expires=time.time() + 300, attempts=0)
                db.session.merge(challenge)
                db.session.commit()
                try:
                    from email.message import EmailMessage
                    message = EmailMessage()
                    message['From'], message['To'] = ADMIN_EMAIL, user.email
                    message['Subject'] = 'Kay Kay | Password reset'
                    message.set_content(f'Password reset code (5 minutes): {code}\nIf you did not request this, ignore this message.')
                    with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20) as server:
                        server.login(ADMIN_EMAIL, ADMIN_APP_PASSWORD)
                        server.send_message(message)
                except (OSError, ValueError):
                    app.logger.warning('Password recovery delivery failed')
        return redirect(url_for('reset_password'))
    return render_template('login.html', mode='forgot', current_user=get_current_user())


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    if not session.get('recovery_email'):
        return redirect(url_for('forgot_password'))
    if request.method == 'POST':
        password = request.form.get('password', '')
        valid, error = validate_strong_password(password)
        user = User.query.filter_by(email=session['recovery_email'], is_admin=False).first()
        code = request.form.get('code', '').strip().lower()
        digest = hashlib.sha256(code.encode()).hexdigest()
        if not valid:
            flash(error, 'warning')
        else:
            active = PasswordReset.query.filter(PasswordReset.user_id == (user.id if user else -1),
                                                PasswordReset.expires > time.time(), PasswordReset.attempts < 5)
            if user and active.filter_by(digest=digest).delete(synchronize_session=False):
                user.password = generate_password_hash(password)
                db.session.commit()
                session.clear()
                flash('Password အသစ်ဖြင့် ဝင်နိုင်ပါပြီ။', 'success')
                return redirect(url_for('auth'))
            active.update({PasswordReset.attempts: PasswordReset.attempts + 1}, synchronize_session=False)
            db.session.commit()
            flash('ကုဒ်မှားနေပါသည် သို့မဟုတ် သက်တမ်းကုန်ပါပြီ။', 'warning')
    return render_template('login.html', mode='reset', current_user=get_current_user())


# ================= 3. AUTH (LOGIN / REGISTER) =================
@app.route('/auth', methods=['GET', 'POST'])
def auth():
    mode = request.args.get('mode', 'login')
    if mode not in ['login', 'register', 'gender']:
        mode = 'login'

    if request.method == 'POST':
        action = request.form.get('action')
        email = request.form.get('email')
        password = request.form.get('password')

        if action == 'register':
            sub_step = request.form.get('sub_step', 'send_otp')

            if sub_step == 'verify_otp':
                entered_otp = (request.form.get('otp') or '').strip()
                pending = session.get('pending_register')

                if not pending or time.time() > pending.get('expires_at', 0):
                    session.pop('pending_register', None)
                    flash('OTP သက်တမ်းကုန်သွားပါပြီ။ Register ပြန်စတင်ပါ။', 'danger')
                    return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

                if pending.get('attempts', 0) >= 5:
                    session.pop('pending_register', None)
                    flash('OTP မှားယွင်းမှု ၅ ကြိမ်ရှိသွားပါပြီ။ Register ပြန်စတင်ပါ။', 'danger')
                    return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

                entered_otp_hash = hmac.new(app.secret_key.encode('utf-8'), entered_otp.encode('utf-8'), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(entered_otp_hash, pending.get('otp_hash', '')):
                    pending['attempts'] = pending.get('attempts', 0) + 1
                    session['pending_register'] = pending
                    flash('OTP မှားယွင်းနေပါသည်။ ထပ်မံစစ်ဆေးပါ။', 'danger')
                    return render_template(
                        'login.html',
                        mode='register',
                        otp_sent=True,
                        pending_email=pending.get('email'),
                        current_user=get_current_user()
                    )

                if User.query.filter_by(email=pending['email']).first():
                    session.pop('pending_register', None)
                    flash('Email ရှိပြီးသားဖြစ်ပါသည်။ Login ဝင်ပါ။', 'danger')
                    return render_template('login.html', mode='login', current_user=get_current_user())

                user = User(
                    name=pending['name'],
                    email=pending['email'],
                    password=pending['password'],
                    is_admin=False,
                    customer_group='New',
                    gender=pending.get('gender')
                )
                db.session.add(user)
                db.session.commit()
                session.pop('pending_register', None)

                flash('Register အောင်မြင်ပါသည်။ Login ဝင်နိုင်ပါပြီ။', 'success')
                return redirect(url_for('auth', mode='login'))

            name = (request.form.get('name') or '').strip()
            reg_email = (request.form.get('email') or '').strip().lower()
            reg_password = request.form.get('password') or ''
            reg_gender = (request.form.get('gender') or '').strip()

            if reg_gender not in ('Male', 'Female'):
                flash('ကျား / မ ကို ရွေးချယ်ပေးပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            if not reg_email.endswith('@gmail.com'):
                flash('Gmail အကောင့်အစစ် (@gmail.com) ကိုသာ ထည့်သွင်းပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            is_valid, err_msg = validate_strong_password(reg_password)
            if not is_valid:
                flash(err_msg, 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            if User.query.filter_by(email=reg_email).first():
                flash('Email ရှိပြီးသားဖြစ်ပါသည်။ Login ဝင်ပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            otp_code = f"{secrets.randbelow(900000) + 100000}"
            session['pending_register'] = {
                'name': name,
                'email': reg_email,
                'password': generate_password_hash(reg_password),
                'gender': reg_gender,
                'otp_hash': hmac.new(app.secret_key.encode('utf-8'), otp_code.encode('utf-8'), hashlib.sha256).hexdigest(),
                'created_at': time.time(),
                'expires_at': time.time() + 300,
                'attempts': 0,
            }

            try:
                send_register_otp_email(reg_email, otp_code)
            except  Exception as e:
                print (f"[ERROR] Register OTP send failed for  {reg_email}: {e}")
                session.pop('pending_register', None)
                flash('OTP ပို့မရပါ။ Gmail လိပ်စာ မှန်ကန်မှုရှိမရှိ စစ်ဆေးပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            flash(f'{reg_email} သို့ OTP ပို့ပြီးပါပြီ။ Gmail ထဲရှိ OTP ကို ထည့်သွင်းပါ။', 'info')
            return render_template(
                'login.html',
                mode='register',
                otp_sent=True,
                pending_email=reg_email,
                current_user=get_current_user()
            )

        elif action == 'set_gender':
            user = User.query.get(session.get('user_id')) if session.get('user_id') else None
            selected_gender = (request.form.get('gender') or '').strip()
            if user and not user.is_admin and selected_gender in ('Male', 'Female'):
                user.gender = selected_gender
                db.session.commit()
                flash('Gender ကို သိမ်းဆည်းပြီးပါပြီ။', 'success')
                return redirect(url_for('index'))
            flash('ကျား / မ ကို မှန်ကန်စွာ ရွေးချယ်ပါ။', 'danger')
            return render_template('login.html', mode='gender', current_user=get_current_user())

        elif action == 'login':
            selected_role = request.form.get('role', 'user')
            user = User.query.filter_by(email=email).first()

            password_ok = False
            if user and password:
                if (user.password or '').startswith(('pbkdf2:', 'scrypt:')):
                    password_ok = check_password_hash(user.password, password)
                else:
                    password_ok = secrets.compare_digest(user.password or '', password)
                    if password_ok:
                        user.password = generate_password_hash(password)
                        db.session.commit()

            if not user or not password_ok:
                flash('Email သို့မဟုတ် Password မှားယွင်းနေပါသည်။', 'danger')
                return render_template('login.html', mode='login', current_user=get_current_user())

            if selected_role == 'admin' and not user.is_admin:
                flash('ဤအကောင့်သည် Admin အကောင့် မဟုတ်ပါ။ User Login ကို ရွေးချယ်ပါ။', 'danger')
                return render_template('login.html', mode='login', current_user=get_current_user())

            if selected_role == 'user' and user.is_admin:
                flash('ဤအကောင့်သည် Admin အကောင့် ဖြစ်ပါသည်။ Admin Login ကို ရွေးချယ်ပါ။', 'warning')
                return render_template('login.html', mode='login', current_user=get_current_user())

            session.clear()
            session['user_id'] = user.id
            session['is_admin'] = user.is_admin
            session.permanent = True
            if not user.is_admin:
                sync_customer_group(user)
                db.session.commit()
                if user.gender not in ('Male', 'Female'):
                    return render_template('login.html', mode='gender', current_user=get_current_user())
                return redirect(url_for('index'))
            return redirect(url_for('admin_dashboard'))

    return render_template('login.html', mode=mode, current_user=get_current_user())


def send_abandoned_cart_email(to_email, customer_name, item_names):
    try:
        msg = MIMEMultipart()
        msg['From'] = f"kay kay online shop <{ADMIN_EMAIL}>"
        msg['To'] = to_email
        msg['Subject'] = "ဈေးဝယ်ဖို့ မေ့နေပြီလား?"

        body = (
            f"မင်္ဂလာပါ {customer_name}၊\n\n"
            "kay kay online shop Myanmar traditional dress fashion ဆိုင်ကပါ "
            "မင်းဝယ်ဖို့လုပ်ထားပြီ မေ့နေတဲ့ dressတွေရှိနေတယ်လေ\n\n"
            f"သင်ရွေးချယ်ထားသော ပစ္စည်းများ: {', '.join(item_names)}\n"
            "အခုပဲ Website သို့ ပြန်ဝင်ပြီး အော်ဒါတင်နိုင်ပါပြီရှင်။"
        )
        msg.attach(MIMEText(body, 'plain', 'utf-8'))

        server = smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20)
        server.login(ADMIN_EMAIL, ADMIN_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        print(f"[INFO] Abandoned cart email sent to {to_email}")
    except Exception as e:
        print(f"[ERROR] Failed to send email to {to_email}: {e}")


def send_register_otp_email(to_email, otp_code):
    try:
        msg = MIMEMultipart()
        msg['From'] = f"kay kay online shopping <{ADMIN_EMAIL}>"
        msg['To'] = to_email
        msg['Subject'] = "kay kay online shopping - Account Verification OTP"

        body = (
            f"မင်္ဂလာပါ\n\n"
            f"Customer အကောင့် Register လုပ်ရန် OTP ကုဒ်မှာ:\n"
            f"OTP: {otp_code}\n\n"
            f"ဤကုဒ်ကို ၅ မိနစ်အတွင်း ပြန်ထည့်သွင်းပေးပါ။"
        )
        msg.attach(MIMEText(body, 'plain', 'utf-8'))

        server = smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20)
        server.login(ADMIN_EMAIL, ADMIN_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        print(f"[INFO] Register OTP email sent to {to_email}")
    except Exception as e:
        print(f"[ERROR] Failed to send OTP email to {to_email}: {e}")
        raise


def schedule_cart_reminder(user_id, to_email, customer_name, item_names, logout_time):
    def check_and_send():
        with app.app_context():
            recent_order = Order.query.filter(
                Order.user_id == user_id,
                Order.created_at >= logout_time
            ).first()
            if not recent_order:
                send_abandoned_cart_email(to_email, customer_name, item_names)

    timer = threading.Timer(300, check_and_send)
    timer.daemon = True
    timer.start()


@app.route('/logout')
def logout():
    user_id = session.get('user_id')
    is_admin = session.get('is_admin')

    if user_id and not is_admin:
        db_cart_items = CartItem.query.filter_by(user_id=user_id).all()
        if db_cart_items:
            user = db.session.get(User, user_id)
            if user and user.email:
                item_names = [
                    ci.product.name if ci.product else 'Myanmar Traditional Dress'
                    for ci in db_cart_items
                ]
                schedule_cart_reminder(
                    user_id=user.id,
                    to_email=user.email,
                    customer_name=user.name,
                    item_names=item_names,
                    logout_time=datetime.now()
                )

    session.clear()
    flash('အကောင့်မှ ထွက်လိုက်ပါပြီ။', 'info')
    return redirect(url_for('home'))


# ================= 4. ADMIN SIDE FLOW =================
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""

        user = User.query.filter_by(email=email).first()
        is_admin = bool(user) and (
            getattr(user, "role", "") == "admin"
            or getattr(user, "is_admin", False) is True
        )

        password_ok = False
        if user and password:
            stored_password = user.password or ""
            if stored_password.startswith(("pbkdf2:", "scrypt:")):
                password_ok = check_password_hash(stored_password, password)
            else:
                password_ok = secrets.compare_digest(stored_password, password)
                if password_ok:
                    user.password = generate_password_hash(password)
                    db.session.commit()

        if user and is_admin and password_ok:
            session.clear()
            session["user_id"] = user.id
            session["is_admin"] = True
            session.permanent = True
            flash("Admin အကောင့်ဖြင့် ဝင်ရောက်ပြီးပါပြီ။", "success")
            return redirect("/admin")

        flash("Admin Email သို့မဟုတ် Password မှားယွင်းနေပါသည်။", "danger")

    return render_template("admin_login.html")


@app.route('/admin')
def admin_dashboard():
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    customers = User.query.filter_by(is_admin=False).all()
    for c in customers:
        sync_customer_group(c)
    db.session.commit()

    total_customers = len(customers)
    vvip_count = sum(1 for c in customers if c.customer_group == 'VVIP')
    vip_count = sum(1 for c in customers if c.customer_group == 'VIP')
    normal_count = sum(1 for c in customers if c.customer_group == 'Normal')
    new_count = sum(1 for c in customers if c.customer_group == 'New')

    total_products = Product.query.count()
    total_orders = Order.query.count()
    total_sales = sum(o.total_amount or 0 for o in Order.query.filter(active_order_filter()).all())

    categories = Category.query.all()
    products = Product.query.all()
    orders = Order.query.order_by(Order.id.desc()).all()

    # ================= VIEW REPORT & ANALYTICS SUMMARY =================
    valid_orders = [o for o in orders if _order_is_usable(o)]
    total_revenue = sum(o.total_amount or 0 for o in valid_orders)
    total_discount_given = sum(o.discount_amount or 0 for o in valid_orders)
    total_orders_count = len(valid_orders)

    group_stats = {}
    for g in ['VVIP', 'VIP', 'Normal', 'New']:
        g_users = [c for c in customers if c.customer_group == g]
        g_spent = sum(c.total_spent for c in g_users)
        group_stats[g] = {
            'count': len(g_users),
            'total_spent': g_spent,
            'avg_spent': int(g_spent / len(g_users)) if g_users else 0
        }

    low_stock_items = []
    for p in products:
        low_vars = [v for v in p.variants if (v.stock or 0) <= 5]
        if low_vars:
            low_stock_items.append({
                'id': p.id,
                'name': p.name,
                'image': p.image,
                'color': p.color or '',
                'fabric': p.fabric or '',
                'category': p.category.name if p.category else '-',
                'low_sizes': ', '.join(f"{v.size} ({v.stock})" for v in low_vars),
                'low_size_list': [{'size': v.size, 'stock': v.stock or 0} for v in low_vars]
            })

    _, customer_segments = get_recommendations_and_segments(db, User, Order, OrderItem, Product)

    # ================= DAILY SALES & CUSTOMER PURCHASE DATES =================
    today_obj = date.today()
    today_str = today_obj.strftime('%Y-%m-%d')

    all_active_orders = Order.query.filter(active_order_filter()).all()

    def _get_order_dt(o):
        for attr in ('created_at', 'order_date', 'date_created', 'timestamp'):
            val = getattr(o, attr, None)
            if isinstance(val, datetime):
                return val
            if isinstance(val, date):
                return datetime(val.year, val.month, val.day)
        return None

    daily_sales_today = 0
    weekly_sales = 0
    monthly_sales = 0
    week_start = today_obj - timedelta(days=today_obj.weekday())
    month_start = today_obj.replace(day=1)
    daily_sales_map = {}
    customer_last_purchase = {}

    for o in all_active_orders:
        dt = _get_order_dt(o)
        amt = o.total_amount or 0
        if dt:
            d_key = dt.strftime('%Y-%m-%d')
            daily_sales_map[d_key] = daily_sales_map.get(d_key, 0) + amt
            if dt.date() == today_obj:
                daily_sales_today += amt
            if week_start <= dt.date() <= today_obj:
                weekly_sales += amt
            if month_start <= dt.date() <= today_obj:
                monthly_sales += amt

            uid = getattr(o, 'user_id', None)
            if uid is not None:
                prev_dt = customer_last_purchase.get(uid)
                if prev_dt is None or dt > prev_dt:
                    customer_last_purchase[uid] = dt

    daily_sales_history = [
        {'date': k, 'total': v}
        for k, v in sorted(daily_sales_map.items(), reverse=True)
    ][:10]

    # Historical sales dashboards: aggregate every recorded day into ISO weeks and months.
    weekly_sales_map = {}
    monthly_sales_map = {}
    for day_key, amount in daily_sales_map.items():
        day_obj = datetime.strptime(day_key, '%Y-%m-%d').date()
        iso_year, iso_week, _ = day_obj.isocalendar()
        week_key = f'{iso_year}-W{iso_week:02d}'
        week_start_date = day_obj - timedelta(days=day_obj.weekday())
        week_end_date = week_start_date + timedelta(days=6)
        if week_key not in weekly_sales_map:
            weekly_sales_map[week_key] = {
                'period': week_key,
                'label': f'{week_start_date:%Y-%m-%d} – {week_end_date:%Y-%m-%d}',
                'total': 0
            }
        weekly_sales_map[week_key]['total'] += amount

        month_key = day_obj.strftime('%Y-%m')
        if month_key not in monthly_sales_map:
            monthly_sales_map[month_key] = {
                'period': month_key,
                'label': day_obj.strftime('%B %Y'),
                'total': 0
            }
        monthly_sales_map[month_key]['total'] += amount

    weekly_sales_history = sorted(
        weekly_sales_map.values(), key=lambda row: row['period'], reverse=True
    )
    monthly_sales_history = sorted(
        monthly_sales_map.values(), key=lambda row: row['period'], reverse=True
    )

    customer_visit_dates = []
    for u in User.query.filter_by(is_admin=False).all():
        last_dt = customer_last_purchase.get(u.id)
        u_orders = [o for o in all_active_orders if getattr(o, 'user_id', None) == u.id]
        customer_visit_dates.append({
            'user_id': u.id,
            'name': getattr(u, 'name', None) or getattr(u, 'email', f'User #{u.id}'),
            'group': getattr(u, 'customer_group', 'New') or 'New',
            'order_count': len(u_orders),
            'last_purchase_date': last_dt.strftime('%Y-%m-%d %I:%M %p') if last_dt else 'ဝယ်ယူမှု မရှိသေးပါ'
        })

    return render_template(
        'admin.html',
        customers=customers,
        total_customers=total_customers,
        vvip_count=vvip_count,
        vip_count=vip_count,
        normal_count=normal_count,
        new_count=new_count,
        total_products=total_products,
        total_orders=total_orders,
        total_sales=total_sales,
        categories=categories,
        products=products,
        orders=orders,
        customer_segments=customer_segments,
        total_revenue=total_revenue,
        total_discount_given=total_discount_given,
        total_orders_count=total_orders_count,
        group_stats=group_stats,
        low_stock_items=low_stock_items,
        daily_sales_today=daily_sales_today,
        daily_sales_history=daily_sales_history,
        weekly_sales_history=weekly_sales_history,
        monthly_sales_history=monthly_sales_history,
        customer_visit_dates=customer_visit_dates,
        today_str=today_str,
        weekly_sales=weekly_sales,
        monthly_sales=monthly_sales,
        week_range_label=f'{week_start:%Y-%m-%d} – {today_obj:%Y-%m-%d}',
        month_label=today_obj.strftime('%B %Y')
    )


@app.route('/admin/customer_group/<int:user_id>', methods=['POST'])
def update_customer_group_manual(user_id):
    if session.get('is_admin'):
        user = User.query.get_or_404(user_id)
        new_group = request.form.get('customer_group')
        if new_group in ['VVIP', 'VIP', 'Normal', 'New']:
            user.manual_group = new_group
            user.customer_group = new_group
            db.session.commit()
            flash(f"{user.name} ကို {new_group} Group အဖြစ် Manual ပြောင်းလဲသတ်မှတ်ပြီးပါပြီ။", 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/product/delete/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    product = Product.query.get_or_404(product_id)
    db.session.delete(product)
    db.session.commit()
    flash('Product ကို ဖျက်ပြီးပါပြီ။', 'warning')
    return redirect(url_for('admin_dashboard') + '#stock-section')


@app.route('/admin/category', methods=['POST'])
def add_category():
    if session.get('is_admin'):
        name = request.form.get('name')
        if name and not Category.query.filter_by(name=name).first():
            db.session.add(Category(name=name))
            db.session.commit()
            flash('Category ထည့်သွင်းပြီးပါပြီ။', 'success')
    return redirect(url_for('admin_dashboard') + '#stock-section')


@app.route('/admin/category/delete/<int:cat_id>', methods=['POST'])
def delete_category(cat_id):
    if session.get('is_admin'):
        cat = db.session.get(Category, cat_id)
        if cat:
            db.session.delete(cat)
            db.session.commit()
            flash('Category ဖျက်ပြီးပါပြီ။', 'warning')
    return redirect(url_for('admin_dashboard') + '#stock-section')


def product_labels():
    gender = request.form.get('target_gender')
    kind = request.form.get('garment_type')
    return dict(target_gender=gender if gender in ('Male', 'Female', 'Child', 'Unisex') else 'Unknown',
                confirmed_unisex=gender == 'Unisex',
                garment_type=kind if kind in ('shirt', 'htamein', 'longyi', 'dress', 'set', 'unknown') else None)


@app.route('/admin/product', methods=['POST'])
def add_product():
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    desc = (request.form.get('description') or '').strip()

    file = request.files.get('image')
    filename = 'default.jpg'
    if file and file.filename:
        ext = os.path.splitext(secure_filename(file.filename))[1] or '.jpg'
        filename = f"{uuid.uuid4().hex}{ext}"
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))

    discount = request.form.get('discount_price')
    prod = Product(
        name=request.form.get('name'),
        category_id=request.form.get('category_id'),
        fabric=request.form.get('fabric'),
        color=request.form.get('color'),
        pattern=request.form.get('pattern'),
        occasion=request.form.get('occasion'),
        side_style=None,
        price=int(request.form.get('price')),
        discount_price=int(discount) if discount else None,
        description=desc,
        image=filename,
        target_group=request.form.get('target_group', 'All'),
        **product_labels()
    )
    db.session.add(prod)
    db.session.flush()

    for size in ['S', 'M', 'L', 'XL']:
        stock = int(request.form.get(f'stock_{size}', 0))
        db.session.add(ProductVariant(product_id=prod.id, size=size, stock=stock))

    db.session.commit()
    flash('Product အသစ်ထည့်သွင်းပြီးပါပြီ။', 'success')
    return redirect(url_for('admin_dashboard') + '#add-product')


@app.route('/admin/product/edit/<int:prod_id>', methods=['GET', 'POST'])
def edit_product(prod_id):
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    prod = Product.query.get_or_404(prod_id)

    if request.method == 'POST':
        prod.name = request.form.get('name')
        prod.category_id = request.form.get('category_id')
        prod.price = int(request.form.get('price'))
        discount = request.form.get('discount_price')
        prod.discount_price = int(discount) if discount else None
        prod.fabric = request.form.get('fabric')
        prod.color = request.form.get('color')
        prod.pattern = request.form.get('pattern')
        prod.occasion = request.form.get('occasion')
        prod.description = request.form.get('description')
        prod.side_style = None
        prod.target_group = request.form.get('target_group', 'All')
        for key, value in product_labels().items():
            setattr(prod, key, value)

        file = request.files.get('image')
        if file and file.filename:
            ext = os.path.splitext(secure_filename(file.filename))[1] or '.jpg'
            filename = f"{uuid.uuid4().hex}{ext}"
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            prod.image = filename

        db.session.commit()
        flash('Product အချက်အလက် ပြင်ဆင်ပြီးပါပြီ။', 'success')
        return redirect(url_for('admin_dashboard') + '#stock-section')

    categories = Category.query.all()
    return render_template('edit_product.html',
                           product=prod,
                           categories=categories,
                           current_user=get_current_user())


@app.route('/admin/stock/update/<int:variant_id>', methods=['POST'])
def update_stock(variant_id):
    if session.get('is_admin'):
        variant = ProductVariant.query.get_or_404(variant_id)
        variant.stock = max(0, int(request.form.get('stock', 0)))
        variant.weight_range = (request.form.get('weight_range') or '').strip() or None
        for field in ('bust', 'waist', 'hip', 'shoulder'):
            setattr(variant, field, (request.form.get(field) or '').strip() or None)
        db.session.commit()
        flash(f"{variant.product.name} ({variant.size}) Stock နှင့် Size Information ပြင်ဆင်ပြီးပါပြီ။", 'success')
    return redirect(url_for('admin_dashboard') + '#stock-section')


@app.route('/admin/order_status/<int:order_id>', methods=['POST'])
def order_status(order_id):
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    order = Order.query.get_or_404(order_id)
    new_status = request.form.get('status')
    if new_status in ['Pending', 'Confirmed', 'Processing', 'Shipped', 'Delivered', 'Cancelled']:
        order.status = new_status
        db.session.commit()
        flash(f'Order #{order.id} status ကို {new_status} သို့ ပြောင်းလဲပြီးပါပြီ။', 'success')

    return redirect(url_for('admin_dashboard') + '#order-section')


def initialize_database():
    with app.app_context():
        db.create_all()
        # db.create_all() does not add columns to an existing SQLite table.
        user_columns = {column['name'] for column in db.inspect(db.engine).get_columns('user')}
        if 'manual_group' not in user_columns:
            db.session.execute(db.text('ALTER TABLE user ADD COLUMN manual_group VARCHAR(20)'))
            db.session.commit()
        # Additive, backward-compatible columns for gender-aware recommendations.
        from sqlalchemy import inspect, text
        inspector = inspect(db.engine)
        user_cols = {c['name'] for c in inspector.get_columns('user')}
        product_cols = {c['name'] for c in inspector.get_columns('product')}
        if 'gender' not in user_cols:
            db.session.execute(text("ALTER TABLE user ADD COLUMN gender VARCHAR(20)"))
        if 'target_gender' not in product_cols:
            db.session.execute(text("ALTER TABLE product ADD COLUMN target_gender VARCHAR(20) DEFAULT 'Unknown'"))
        db.session.commit()
        if 'confirmed_unisex' not in product_cols:
            db.session.execute(text("ALTER TABLE product ADD COLUMN confirmed_unisex BOOLEAN DEFAULT 0"))
        if 'garment_type' not in product_cols:
            db.session.execute(text("ALTER TABLE product ADD COLUMN garment_type VARCHAR(30)"))
        # Backward-compatible additive migration; existing data is preserved.
        from sqlalchemy import inspect, text
        inspector = inspect(db.engine)
        for table in ('cart_item', 'order_item'):
            existing = {col['name'] for col in inspector.get_columns(table)}
            for col in ('bust', 'left_bust', 'right_bust', 'waist', 'hip', 'length', 'shoulder', 'sleeve_length'):
                if col not in existing:
                    db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN {col} VARCHAR(20)'))
        variant_cols = {col['name'] for col in inspect(db.engine).get_columns('product_variant')}
        for col in ('weight_range', 'bust', 'waist', 'hip', 'left_cup', 'right_cup', 'shoulder'):
            if col not in variant_cols:
                db.session.execute(text(f'ALTER TABLE product_variant ADD COLUMN {col} VARCHAR(40)'))
        db.session.commit()


if __name__ == '__main__':
    initialize_database()
    app.run(debug=os.environ.get('FLASK_DEBUG', '').strip() == '1')
import smtplib
import threading
import os
import secrets
import hashlib
import hmac
import time
import uuid
import re
from datetime import datetime, date, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

from ml_engine import (get_recommendations_and_segments, _order_is_usable,
                       customers_also_love, get_customers_also_love, get_hybrid_customers_also_love, get_available_products)

app = Flask(__name__)

# Keep mail credentials and the Flask session secret outside source control.
ADMIN_EMAIL = os.getenv("MAIL_USERNAME", "").strip()
ADMIN_APP_PASSWORD = os.getenv("MAIL_APP_PASSWORD", "").replace(" ", "").strip()
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///shop.db'
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('HTTPS_ENABLED', '').strip() == '1'
app.config['PERMANENT_SESSION_LIFETIME'] = 60 * 60 * 24 * 7
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db = SQLAlchemy(app)


# ================= 1. DATABASE TABLES =================
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(225))
    is_admin = db.Column(db.Boolean, default=False)
    customer_group = db.Column(db.String(20), default='New')  # New, Normal, VIP, VVIP
    manual_group = db.Column(db.String(20), nullable=True, default=None)  # Admin manual override
    gender = db.Column(db.String(20), nullable=True)  # Male, Female; required for customer recommendations
    total_spent = db.Column(db.Integer, default=0)
    order_count = db.Column(db.Integer, default=0)


class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'))
    fabric = db.Column(db.String(50))
    color = db.Column(db.String(50))
    pattern = db.Column(db.String(50))
    occasion = db.Column(db.String(50))
    side_style = db.Column(db.String(100), nullable=True)

    price = db.Column(db.Integer)
    description = db.Column(db.Text)
    image = db.Column(db.String(200))
    is_hot = db.Column(db.Boolean, default=False)
    target_group = db.Column(db.String(20), default='All')  # All, VVIP, VIP, Normal, New
    confirmed_unisex = db.Column(db.Boolean, default=False)
    garment_type = db.Column(db.String(30))
    target_gender = db.Column(db.String(20), default='Unknown')  # Male, Female, Unisex
    discount_price = db.Column(db.Integer, nullable=True)
    category = db.relationship('Category', backref='products')
    variants = db.relationship('ProductVariant', backref='product', cascade="all, delete-orphan")


class ProductVariant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'))
    size = db.Column(db.String(10))
    stock = db.Column(db.Integer, default=0)
    # Ready-made size guide values entered by Admin; measurements are inches.
    weight_range = db.Column(db.String(40), nullable=True)
    bust = db.Column(db.String(20), nullable=True)
    waist = db.Column(db.String(20), nullable=True)
    hip = db.Column(db.String(20), nullable=True)
    left_cup = db.Column(db.String(20), nullable=True)
    right_cup = db.Column(db.String(20), nullable=True)
    shoulder = db.Column(db.String(20), nullable=True)  # Ready-made shoulder width in inches


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    phone = db.Column(db.String(30))
    shipping_address = db.Column(db.Text)
    payment_method = db.Column(db.String(50), default='COD')
    payment_ref = db.Column(db.String(120), nullable=True)
    subtotal_amount = db.Column(db.Integer, default=0)
    discount_percent = db.Column(db.Integer, default=0)
    discount_amount = db.Column(db.Integer, default=0)
    total_amount = db.Column(db.Integer)
    status = db.Column(db.String(20), default='Pending')
    created_at = db.Column(db.DateTime, default=datetime.now)
    user = db.relationship('User', backref='orders')
    items = db.relationship('OrderItem', backref='order', cascade="all, delete-orphan")


class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'))
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'))
    size = db.Column(db.String(10))
    bust = db.Column(db.String(20), nullable=True)
    left_bust = db.Column(db.String(20), nullable=True)
    right_bust = db.Column(db.String(20), nullable=True)
    waist = db.Column(db.String(20), nullable=True)
    hip = db.Column(db.String(20), nullable=True)
    length = db.Column(db.String(20), nullable=True)
    shoulder = db.Column(db.String(20), nullable=True)
    sleeve_length = db.Column(db.String(20), nullable=True)
    quantity = db.Column(db.Integer)
    price = db.Column(db.Integer)
    product = db.relationship('Product')


class CartItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    size = db.Column(db.String(10), nullable=False)
    bust = db.Column(db.String(20), nullable=True)
    left_bust = db.Column(db.String(20), nullable=True)
    right_bust = db.Column(db.String(20), nullable=True)
    waist = db.Column(db.String(20), nullable=True)
    hip = db.Column(db.String(20), nullable=True)
    length = db.Column(db.String(20), nullable=True)
    shoulder = db.Column(db.String(20), nullable=True)
    sleeve_length = db.Column(db.String(20), nullable=True)
    quantity = db.Column(db.Integer, default=1)
    added_at = db.Column(db.DateTime, default=datetime.now)

    user = db.relationship('User', backref='cart_items')
    product = db.relationship('Product')    


# ================= HELPER FUNCTIONS (GROUP & DISCOUNT LOGIC) =================
def active_order_filter():
    return db.func.lower(db.func.trim(db.func.coalesce(Order.status, ''))).notin_(['cancelled', 'canceled'])


def sync_customer_group(user):
    """
    ယခင် Order များ၏ စုစုပေါင်းသုံးစွဲငွေပေါ်မူတည်ပြီး Member Group ကို သတ်မှတ်သည်။
    - VVIP: 600,000 Ks (၆ သိန်း) နှင့်အထက်
    - VIP: 400,000 Ks (၄ သိန်း) နှင့်အထက်
    - Normal: 200,000 Ks (၂ သိန်း) နှင့်အထက်
    - New: 200,000 Ks မပြည့်သေးသူ
    """
    valid_orders = Order.query.filter(Order.user_id == user.id, active_order_filter()).all()
    order_cnt = len(valid_orders)
    spent_sum = sum(o.total_amount or 0 for o in valid_orders)

    user.order_count = order_cnt
    user.total_spent = spent_sum

    # Admin's saved manual group takes priority over automatic classification.
    if user.manual_group in ('VVIP', 'VIP', 'Normal', 'New'):
        user.customer_group = user.manual_group
    elif spent_sum >= 600000:
        user.customer_group = 'VVIP'
    elif spent_sum >= 400000:
        user.customer_group = 'VIP'
    elif spent_sum >= 200000:
        user.customer_group = 'Normal'
    else:
        user.customer_group = 'New'


def calculate_order_discount(customer_group, order_subtotal):
    """
    Customer Level ကို ယခင် Order များ၏ စုစုပေါင်းသုံးစွဲငွေဖြင့် သတ်မှတ်ထားပြီး၊
    Discount ကို လက်ရှိ Order တစ်ကြိမ်ချင်းစီ၏ subtotal ဖြင့်သာ စစ်ဆေးသည်။
    - New: ဝယ်ယူငွေမရွေး 3%
    - Normal: လက်ရှိ Order 200,000 Ks နှင့်အထက်မှ 5%
    - VIP: လက်ရှိ Order 400,000 Ks နှင့်အထက်မှ 10%
    - VVIP: လက်ရှိ Order 600,000 Ks နှင့်အထက်မှ 15%
    """
    group = (customer_group or 'New').strip().upper()
    subtotal = max(0, int(order_subtotal or 0))

    if group == 'VVIP':
        discount_pct = 15 if subtotal >= 600000 else 0
    elif group == 'VIP':
        discount_pct = 10 if subtotal >= 400000 else 0
    elif group == 'NORMAL':
        discount_pct = 5 if subtotal >= 200000 else 0
    else:
        # New Customer receives 3% on every order, regardless of subtotal.
        discount_pct = 3

    discount_amt = int(subtotal * discount_pct / 100)
    final_total = subtotal - discount_amt
    return discount_pct, discount_amt, final_total


def calculate_vvip_free_discount(customer_group, unit_prices):
    """Legacy compatibility helper; VVIP now receives the standard 15% discount only."""
    return 0, 0


def get_current_user():
    if 'user_id' in session:
        return db.session.get(User, session['user_id'])
    return None


@app.context_processor
def storefront_navigation():
    if 'user_id' in session:
        quantity = db.session.query(db.func.sum(CartItem.quantity)).filter(
            CartItem.user_id == session['user_id']
        ).scalar()
    else:
        quantity = sum(item['quantity'] for item in session.get('cart', []))
    return dict(bag_count=quantity or 0, nav_categories=Category.query.order_by(Category.id).all())


@app.route("/")
@app.route("/home")
def home():
    arrivals = Product.query.order_by(Product.id.desc()).limit(4).all()
    hot_since = datetime.now() - timedelta(days=30)
    recent_sales = (
        db.session.query(OrderItem.product_id, db.func.sum(OrderItem.quantity).label('units'))
        .join(Order, OrderItem.order_id == Order.id)
        .join(User, Order.user_id == User.id)
        .filter(
            Order.created_at >= hot_since,
            active_order_filter(),
            User.is_admin.is_(False),
            OrderItem.quantity > 0
        )
        .group_by(OrderItem.product_id)
        .order_by(db.func.sum(OrderItem.quantity).desc(), OrderItem.product_id.asc())
        .limit(5).all()
    )
    hot_ids = {pid for pid, units in recent_sales}
    for product in arrivals:
        product.is_hot = product.id in hot_ids
    return render_template("home.html", arrivals=arrivals)


# ================= 2. USER SIDE FLOW =================
@app.route("/enter-site")
def enter_site():
    session["entered_site"] = True
    return redirect(url_for("auth", mode="login"))


@app.route("/shop")
def index():
    if not session.get("entered_site"):
        session["entered_site"] = True

    current_user = get_current_user()

    cat_id = request.args.get('category')
    selected_gender = request.args.get('gender', '').strip()
    if selected_gender not in ('Men', 'Women', 'Child'):
        selected_gender = ''
    gender_value = {'Men': 'Male', 'Women': 'Female', 'Child': 'Child'}.get(selected_gender)
    search_q = request.args.get('q', '').strip()
    user_group = current_user.customer_group if current_user else 'New'

    query = Product.query
    if gender_value:
        query = query.filter(Product.target_gender == gender_value)
    category = db.session.get(Category, int(cat_id)) if cat_id and cat_id.isdecimal() and len(cat_id) < 10 else None
    collection = category.name if category else ''
    if cat_id:
        if collection in ('ကရင်ထည်', 'မွန်ထည်', 'ရှမ်းထည်', 'ကချင်ထည်'):
            query = query.filter(db.or_(Product.category_id == cat_id, Product.name.contains(collection)))
        elif collection == 'ပွဲတက်ဝတ်စုံ':
            query = query.filter(db.or_(Product.category_id == cat_id, Product.occasion.contains('ပွဲတက်'),
                                        Product.occasion.ilike('%formal%'), Product.occasion.ilike('%ceremony%')))
        else:
            query = query.filter_by(category_id=cat_id)

    if search_q:
        like_pattern = f"%{search_q}%"
        search_conditions = [Product.name.ilike(like_pattern)]

        for col_name in ['description', 'color', 'fabric', 'pattern', 'occasion', 'material']:
            if hasattr(Product, col_name):
                search_conditions.append(getattr(Product, col_name).ilike(like_pattern))

        if 'Category' in globals() and hasattr(Product, 'category_id'):
            query = query.outerjoin(Category, Product.category_id == Category.id)
            search_conditions.append(Category.name.ilike(like_pattern))

        query = query.filter(db.or_(*search_conditions)).distinct()

    sort_order = {
        'newest': Product.id.desc(),
        'price-low': db.func.coalesce(Product.discount_price, Product.price).asc(),
        'price-high': db.func.coalesce(Product.discount_price, Product.price).desc()
    }
    order_by = sort_order.get(request.args.get('sort'), Product.is_hot.desc())
    products = query.order_by(order_by, Product.id.asc()).all()

    # Automatic HOT products: top 5 by units sold in the rolling last 30 days.
    # Exclude cancelled orders and admin accounts. This is display-only and never
    # writes to Product.is_hot or modifies the database.
    hot_since = datetime.now() - timedelta(days=30)
    recent_sales = (
        db.session.query(OrderItem.product_id, db.func.sum(OrderItem.quantity).label('units'))
        .join(Order, OrderItem.order_id == Order.id)
        .join(User, Order.user_id == User.id)
        .filter(
            Order.created_at >= hot_since,
            active_order_filter(),
            User.is_admin.is_(False),
            OrderItem.quantity > 0
        )
        .group_by(OrderItem.product_id)
        .order_by(db.func.sum(OrderItem.quantity).desc(), OrderItem.product_id.asc())
        .limit(5).all()
    )
    auto_hot_ids = {pid for pid, units in recent_sales}
    for product in products:
        product.is_hot = product.id in auto_hot_ids

    # VIP နဲ့ Normal Customer များ Site ထဲ ဝင်လာချိန် သက်ဆိုင်ရာ ဝတ်စုံ လက်ကျန်နည်းနေမှု Notification
    low_stock_alerts = []
    if current_user and user_group in ['VIP', 'Normal']:
        past_items = (
            OrderItem.query.join(Order)
            .filter(Order.user_id == current_user.id, active_order_filter())
            .all()
        )
        preferred_cat_ids = list({
            it.product.category_id for it in past_items
            if it.product and it.product.category_id
        })

        candidate_products = Product.query.filter(
            Product.target_group.in_([user_group, 'All'])
        ).all()

        for p in candidate_products:
            if preferred_cat_ids and p.category_id not in preferred_cat_ids:
                continue

            total_left = sum(v.stock for v in p.variants if v.stock > 0)
            size_details = [f"{v.size}: {v.stock} ထည်" for v in p.variants if 0 < v.stock <= 5]

            if 0 < total_left <= 10 or size_details:
                low_stock_alerts.append({
                    'product_id': p.id,
                    'name': p.name,
                    'category': p.category.name if p.category else 'ဝတ်စုံ',
                    'total_left': total_left,
                    'size_summary': ', '.join(size_details) if size_details else f"စုစုပေါင်း {total_left} ထည်"
                })
        low_stock_alerts = low_stock_alerts[:4]

    group_matched_items, rec_items, popular_items = [], [], []
    ordered_ids, pending_ids = set(), set()
    browse_all = not (cat_id or selected_gender or search_q or request.args.get('sort'))
    if browse_all and current_user and not current_user.is_admin:
        rec_ids, _ = get_recommendations_and_segments(
            db, User, Order, OrderItem, Product, current_user.id
        )
        # Resolve recommendation IDs against the full catalog. Selected for You
        # is ranked by purchase history in ml_engine, not by account gender or
        # the current catalog display ordering.
        by_id = {p.id: p for p in Product.query.all()}
        ranked = [by_id[pid] for pid in rec_ids if pid in by_id]
        purchases = Order.query.filter(Order.user_id == current_user.id, active_order_filter()).all()
        if purchases:
            group_matched_items = ranked
            for order in purchases:
                ids = {item.product_id for item in order.items}
                ordered_ids.update(ids)
                if (order.status or '').strip().lower() == 'pending':
                    pending_ids.update(ids)
        # Popular Products is populated independently below from aggregate sales.
    shirt_units = {}
    if browse_all and not (current_user and current_user.is_admin):
        sales = (db.session.query(OrderItem.product_id, db.func.sum(OrderItem.quantity),
                                  db.func.count(db.distinct(Order.user_id)))
                 .select_from(OrderItem).join(Order).join(User, Order.user_id == User.id)
                 .filter(active_order_filter(), User.is_admin.is_(False), OrderItem.quantity > 0)
                 .group_by(OrderItem.product_id).all())
        available = [p for p in get_available_products(Product) if p.variants]
        shirt_units = {pid: units for pid, units, _ in sales}
        if current_user and not current_user.is_admin and current_user.gender in ('Male', 'Female'):
            all_orders = Order.query.filter(Order.user_id.in_(
                db.session.query(User.id).filter(User.is_admin.is_(False))
            )).all()
            rec_items = get_hybrid_customers_also_love(
                current_user.id, user_group or 'New', all_orders,
                OrderItem, Product, available, sales
            )
            # Customers Also Love blends all-customer collaborative purchase
            # patterns (65%) with overall popularity (35%). It intentionally
            # includes Male, Female and Unisex products in the same section.
        # Aggregate popularity is always shown as its own independent section.
        # Signed-in customers see products matching their gender; visitors see
        # the overall catalog's popular items.
        popularity_gender = (current_user.gender if current_user and not current_user.is_admin
                             and current_user.gender in ('Male', 'Female') else None)
        popular_items = customers_also_love(available, sales, gender=popularity_gender)
        if not popular_items and popularity_gender:
            popular_items = customers_also_love(available, sales)

    # Category dropdown follows the selected Shop By gender.
    # All shows every category; Men/Women/Child show categories that have
    # at least one product assigned to that audience.
    category_query = db.session.query(Category).join(
        Product, Product.category_id == Category.id
    )
    if gender_value:
        category_query = category_query.filter(Product.target_gender == gender_value)
    filter_categories = category_query.distinct().order_by(Category.name.asc()).all()

    # ================= CUSTOMER NOTIFICATIONS & TIER PROGRESS =================
    customer_notifications = []
    upgrade_progress = None

    if current_user and not current_user.is_admin:
        # 1. Order Status Notifications
        recent_orders = Order.query.filter_by(user_id=current_user.id).order_by(Order.id.desc()).limit(5).all()
        for o in recent_orders:
            if o.status and o.status != 'Pending':
                customer_notifications.append({
                    'type': 'order',
                    'badge': o.status,
                    'message': f"သင့် Order #{o.id} ရဲ့ အခြေအနေကို {o.status} သို့ ပြောင်းလဲပြီးပါပြီ။"
                })

        # 2. Group & Discount Notification
        grp = user_group or 'New'
        if grp == 'VVIP':
            disc_text = "စုစုပေါင်း ၆ သိန်း ပြည့်မီထားသဖြင့် VVIP အဆင့် 15% Discount ရရှိနေပါသည်။"
        elif grp == 'VIP':
            disc_text = "စုစုပေါင်း ၄ သိန်း ပြည့်မီထားသဖြင့် VIP အဆင့် 10% Discount ရရှိနေပါသည်။"
        elif grp == 'Normal':
            disc_text = "စုစုပေါင်း ၂ သိန်း ပြည့်မီထားသဖြင့် Normal အဆင့် 5% Discount ရရှိနေပါသည်။"
        else:
            disc_text = "New Member အဖြစ် ကြိုဆိုပါတယ်။ ဝယ်ယူမှုတိုင်း 3% Discount ရရှိပါမည်။"

        customer_notifications.append({
            'type': 'group',
            'badge': grp,
            'message': disc_text
        })

        # 3. ဝယ်နေကျ (အဝယ်အများဆုံး) Item များ Stock နည်းနေကြောင်း အသိပေးခြင်း
        purchased_counts = {}
        all_u_orders = Order.query.filter(
            Order.user_id == current_user.id,
            active_order_filter()
        ).all()

        for ord_obj in all_u_orders:
            for item in ord_obj.items:
                pid = getattr(item, 'product_id', None) or (item.variant.product_id if getattr(item, 'variant', None) else None)
                if pid:
                    purchased_counts[pid] = purchased_counts.get(pid, 0) + (item.quantity or 1)

        top_product_ids = sorted(purchased_counts, key=purchased_counts.get, reverse=True)
        for pid in top_product_ids:
            prod = db.session.get(Product, pid)
            if prod:
                low_vars = [v for v in prod.variants if (v.stock or 0) <= 5]
                if low_vars:
                    detail_text = ", ".join([f"{v.size} ({v.stock} ထည်)" for v in low_vars])
                    customer_notifications.append({
                        'type': 'low_stock',
                        'badge': 'Low Stock',
                        'message': f"သင်ဝယ်နေကျ '{prod.name}' မှာ instock နည်းနေပါပြီ — {detail_text} သာ ကျန်ပါတော့တယ်။"
                    })

        # 4. Tier Upgrade Progress (Normal -> VIP -> VVIP)
        current_spent = sum(o.total_amount or 0 for o in all_u_orders)
        normal_min = 200000
        vip_min = 400000
        vvip_min = 600000

        if current_spent < normal_min:
            target_label, target_amount = "Normal", normal_min
        elif current_spent < vip_min:
            target_label, target_amount = "VIP", vip_min
        elif current_spent < vvip_min:
            target_label, target_amount = "VVIP", vvip_min
        else:
            target_label, target_amount = "VVIP", vvip_min

        remaining = max(0, target_amount - current_spent)
        percent = min(100, int((current_spent / target_amount) * 100))

        upgrade_progress = {
            'current_spent': current_spent,
            'target_label': target_label,
            'target_amount': target_amount,
            'remaining': remaining,
            'percent': percent
        }

    return render_template('index.html',
                           products=products,
                           popular_items=popular_items,
                           ordered_ids=ordered_ids, pending_ids=pending_ids,
                           group_matched_items=group_matched_items,
                           low_stock_alerts=low_stock_alerts,
                           rec_items=rec_items, shirt_units=shirt_units,
                           current_user=current_user,
                           user_group=user_group,
                           customer_notifications=customer_notifications,
                           search_q=search_q,
                           upgrade_progress=upgrade_progress,
                           selected_gender=selected_gender,
                           filter_categories=filter_categories)


@app.route('/product/<int:id>')
def product_detail(id):
    product = Product.query.get_or_404(id)
    current_user = get_current_user()
    return render_template('product_detail.html', product=product, current_user=current_user)


@app.route('/add_to_cart/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    # Shopping actions require a signed-in customer account.
    if 'user_id' not in session or session.get('is_admin'):
        flash('ပစ္စည်းဝယ်ယူရန် Customer Account ဖြင့် Login ဝင်ပေးပါ။', 'warning')
        return redirect(url_for('auth'))

    size = request.form.get('size')
    if not size or size == 'Custom' or request.form.get('custom_size') == '1':
        flash('ဆိုင်မှ သတ်မှတ်ထားသော Size ကို ရွေးပေးပါ။', 'warning')
        return redirect(url_for('product_detail', id=product_id))
    try:
        qty = max(1, int(request.form.get('quantity', 1)))
    except (TypeError, ValueError):
        qty = 1
    side_style = (request.form.get('side_style') or '').strip()
    variant = ProductVariant.query.filter_by(product_id=product_id, size=size).first()
    if not variant or (variant.stock or 0) < qty:
        flash('ရွေးချယ်ထားသော Size အတွက် Stock မလုံလောက်ပါ။', 'danger')
        return redirect(url_for('product_detail', id=product_id))
    measurements = {
        'bust': variant.bust,
        'waist': variant.waist,
        'hip': variant.hip,
        'shoulder': variant.shoulder,
    }

    if 'user_id' in session:
        existing = CartItem.query.filter_by(
            user_id=session['user_id'], product_id=product_id, size=size
        ).first()
        if existing:
            if existing.quantity + qty > variant.stock:
                flash('Stock မလုံလောက်ပါ။', 'warning')
                return redirect(url_for('view_cart'))
            existing.quantity += qty
            existing.added_at = datetime.now()
        else:
            db.session.add(CartItem(
                user_id=session['user_id'], product_id=product_id, size=size,
                quantity=qty, added_at=datetime.now(), **measurements
            ))
        db.session.commit()
    else:
        cart = session.get('cart', [])
        cart.append({'product_id': product_id, 'size': size, 'side_style': side_style,
                     'quantity': qty, **measurements})
        session['cart'] = cart
        session.modified = True

    flash('Cart ထဲ ထည့်ပြီးပါပြီ။', 'success')
    next_url = request.form.get('next') or request.referrer
    if next_url and '/add_to_cart/' not in next_url:
        return redirect(next_url)
    return redirect(url_for('view_cart'))


@app.post('/cart/quantity/<int:item_id>')
def change_quantity(item_id):
    if not session.get('user_id') or session.get('is_admin'):
        return redirect(url_for('auth'))
    item = CartItem.query.filter_by(user_id=session['user_id'], id=item_id).first_or_404()
    delta = request.form.get('delta', type=int)
    variant = ProductVariant.query.filter_by(product_id=item.product_id, size=item.size).first()
    if delta in (-1, 1) and item.quantity + delta > 0 and (
            item.size == 'Custom' or (variant and item.quantity + delta <= (variant.stock or 0))):
        item.quantity += delta
        db.session.commit()
    else:
        flash('အရေအတွက်နှင့် လက်ကျန်ကို စစ်ဆေးပါ။', 'warning')
    return redirect(url_for('view_cart'))


@app.route('/cart/remove/<int:index>', methods=['POST'])
def remove_cart_item(index):
    if 'user_id' in session:
        db_items = CartItem.query.filter_by(user_id=session['user_id']).order_by(CartItem.id.asc()).all()
        if 0 <= index < len(db_items):
            db.session.delete(db_items[index])
            db.session.commit()
            flash('Cart ထဲမှ ပစ္စည်းဖယ်ရှားပြီးပါပြီ။', 'info')
    else:
        cart = session.get('cart', [])
        if 0 <= index < len(cart):
            cart.pop(index)
            session['cart'] = cart
            flash('Cart ထဲမှ ပစ္စည်းဖယ်ရှားပြီးပါပြီ။', 'info')
    return redirect(url_for('view_cart'))


@app.route('/cart')
def view_cart():
    # Cart and checkout are available only to signed-in customer accounts.
    if 'user_id' not in session or session.get('is_admin'):
        flash('Cart ကြည့်ရန်နှင့် ဝယ်ယူရန် Customer Account ဖြင့် Login ဝင်ပေးပါ။', 'warning')
        return redirect(url_for('auth'))
    if not session.get("entered_site"):
        session["entered_site"] = True

    cart_items = []
    subtotal = 0

    if 'user_id' in session:
        db_items = CartItem.query.filter_by(user_id=session['user_id']).order_by(CartItem.id.asc()).all()
        for ci in db_items:
            prod = ci.product
            if prod:
                unit_price = prod.discount_price if prod.discount_price else prod.price
                line_total = unit_price * ci.quantity
                subtotal += line_total
                cart_items.append({
                    'product': prod, 'cart_id': ci.id,
                    'size': ci.size,
                    'bust': ci.bust, 'waist': ci.waist, 'hip': ci.hip,
                    'length': ci.length, 'shoulder': ci.shoulder, 'sleeve_length': ci.sleeve_length,
                    'quantity': ci.quantity,
                    'price': unit_price,
                    'subtotal': line_total
                })
    else:
        cart = session.get('cart', [])
        for item in cart:
            prod = db.session.get(Product, item['product_id'])
            if prod:
                unit_price = prod.discount_price if prod.discount_price else prod.price
                line_total = unit_price * item['quantity']
                subtotal += line_total
                cart_items.append({
                    'product': prod,
                    'size': item['size'],
                    'bust': item.get('bust'), 'waist': item.get('waist'), 'hip': item.get('hip'),
                    'length': item.get('length'), 'shoulder': item.get('shoulder'), 'sleeve_length': item.get('sleeve_length'),
                    'quantity': item['quantity'],
                    'price': unit_price,
                    'subtotal': line_total
                })

    current_user = get_current_user()
    effective_group = current_user.customer_group if current_user and not current_user.is_admin else 'New'
    discount_pct, discount_amt, final_total = calculate_order_discount(effective_group, subtotal)

    unit_prices = []
    for c_item in cart_items:
        unit_prices.extend([c_item['price']] * c_item['quantity'])

    free_qty, free_amount = calculate_vvip_free_discount(effective_group, unit_prices)
    final_total = max(0, final_total - free_amount)

    return render_template('cart.html',
                           cart_items=cart_items,
                           subtotal=subtotal,
                           discount_pct=discount_pct,
                           discount_amt=discount_amt,
                           free_qty=free_qty,
                           free_amount=free_amount,
                           final_total=final_total,
                           current_user=current_user)
VALID_REGIONS = {
    "Yangon", "Mandalay", "Naypyidaw", "Ayeyarwady", "Bago",
    "Sagaing", "Magway", "Tanintharyi", "Shan", "Mon",
    "Kayin", "Kachin", "Kayah", "Chin", "Rakhine"
}

def validate_real_address(region, township, detail_address):
    region = (region or "").strip()
    township = (township or "").strip()
    detail = (detail_address or "").strip()

    # 1. တိုင်း/ပြည်နယ် မှန်မမှန် စစ်ခြင်း
    if region not in VALID_REGIONS:
        return False, "ကျေးဇူးပြု၍ စာရင်းထဲမှ တိုင်းဒေသကြီး/ပြည်နယ်ကို ရွေးချယ်ပါ။"

    # 2. မြို့/မြို့နယ် ရွေးထားမထား စစ်ခြင်း
    if not township:
        return False, "ကျေးဇူးပြု၍ မြို့/မြို့နယ်ကို ရွေးချယ်ပါ။"

    # 3. လိပ်စာအသေးစိတ် အနည်းဆုံး ၁၀ လုံး ရှိရမည်
    if len(detail) < 10:
        return False, "လိပ်စာအသေးစိတ်ကို အနည်းဆုံး စာလုံး ၁၀ လုံး ပြည့်စုံစွာ ထည့်သွင်းပါ။"

    # 4. ဂဏန်းချည်းပဲ မဖြစ်ရ
    if detail.isdigit():
        return False, "ဂဏန်းချည်းပဲ မထည့်ဘဲ လမ်းနာမည်နှင့် ရပ်ကွက်ပါ ထည့်သွင်းပါ။"

    # 5. asdf, xxxx, 1111 လို စာလုံးထပ်နေတာမျိုး လက်မခံခြင်း
    if len(set(detail.lower().replace(" ", ""))) <= 3:
        return False, "လိပ်စာ မမှန်ကန်ပါ။ တကယ်ရှိသော အိမ်အမှတ်၊ လမ်း၊ ရပ်ကွက်ကို ထည့်သွင်းပါ။"

    return True, f"{detail}, {township}, {region}"


@app.route('/checkout', methods=['POST'])
def checkout():
    if 'user_id' not in session or session.get('is_admin'):
        flash('ဝယ်ယူရန် Customer Account ဖြင့် Login အရင်ဝင်ပါ။', 'warning')
        return redirect(url_for('auth'))

    user = db.session.get(User, session['user_id'])
    if user is None or user.is_admin:
        session.pop('user_id', None)
        flash('Customer Account ဖြင့် Login ပြန်ဝင်ပေးပါ။', 'warning')
        return redirect(url_for('auth'))
    db_cart_items = CartItem.query.filter_by(user_id=user.id).order_by(CartItem.id.asc()).all()
    if not db_cart_items:
        return redirect(url_for('index'))

    phone = (request.form.get('phone') or '').strip()
    region = (request.form.get('region') or '').strip()
    township = (request.form.get('township') or '').strip()
    raw_address = (request.form.get('shipping_address') or '').strip()
    payment_method = (request.form.get('payment_method') or 'COD').strip()
    payment_ref = (request.form.get('payment_ref') or '').strip()

    if not phone:
        flash('ဖုန်းနံပါတ်ကို ထည့်သွင်းပေးပါ။', 'warning')
        return redirect(url_for('view_cart'))

    is_valid_addr, addr_result = validate_real_address(region, township, raw_address)
    if not is_valid_addr:
        flash(addr_result, 'danger')
        return redirect(url_for('view_cart'))

    shipping_address = addr_result

    subtotal = 0
    prepared_items = []

    for ci in db_cart_items:
        prod = ci.product
        variant = ProductVariant.query.filter_by(product_id=prod.id, size=ci.size).first() if prod and ci.size != 'Custom' else None
        if prod and ((ci.size == 'Custom') or (variant and variant.stock >= ci.quantity)):
            unit_price = prod.discount_price if prod.discount_price else prod.price
            subtotal += unit_price * ci.quantity
            prepared_items.append((prod, variant, ci.size, ci.quantity, unit_price, ci))

    if not prepared_items or len(prepared_items) != len(db_cart_items):
        flash('Stock မလုံလောက်သောကြောင့် ဝယ်ယူမှု မအောင်မြင်ပါ။', 'danger')
        return redirect(url_for('view_cart'))

    unit_prices = []
    for prod, variant, size, qty, unit_price, ci in prepared_items:
        unit_prices.extend([unit_price] * qty)

    discount_pct, discount_amt, final_total = calculate_order_discount(user.customer_group, subtotal)
    free_qty, free_amount = calculate_vvip_free_discount(user.customer_group, unit_prices)
    final_total = max(0, final_total - free_amount)

    if free_qty > 0:
        flash(f"VVIP Privilege အရ Free item {free_qty} ထည်အတွက် {free_amount:,} Ks လျှော့ပေးလိုက်ပါသည်။", 'success')

    order = Order(
        user_id=user.id,
        phone=phone,
        shipping_address=shipping_address,
        payment_method=payment_method,
        payment_ref=payment_ref,
        subtotal_amount=subtotal,
        discount_percent=discount_pct,
        discount_amount=discount_amt,
        total_amount=final_total,
    )
    db.session.add(order)
    db.session.flush()

    for prod, variant, size, qty, unit_price, ci in prepared_items:
        if variant:
            variant.stock -= qty
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=prod.id,
            size=size,
            bust=ci.bust, left_bust=ci.left_bust, right_bust=ci.right_bust, waist=ci.waist, hip=ci.hip, length=ci.length,
            shoulder=ci.shoulder, sleeve_length=ci.sleeve_length,
            quantity=qty,
            price=unit_price
        ))

    db.session.commit()
    sync_customer_group(user)
    db.session.commit()

    CartItem.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    session['cart'] = []
    flash(
        "ဝယ်ယူမှု အောင်မြင်ပါပြီ။ ၃ ရက်အတွင်း ပေးထားသော လိပ်စာသို့ Delivery ဖြင့် ပို့ဆောင်ပေးပါမည်။ "
        "Delivery ဖိုးကို ပစ္စည်းရောက်မှ ရှင်းပေးပါ။ "
        "ဝယ်ယူအားပေးမှုအတွက် အထူးကျေးဇူးတင်ပါသည်။ Kaykay Online Shop မှ ကြိုဆိုလျက်ပါ။",
        "success"
    )
    return redirect(url_for('index'))


@app.route('/orders')
def order_history():
    if session.get('is_admin'):
        return redirect(url_for('admin_dashboard'))
    if 'user_id' not in session:
        return redirect(url_for('auth'))
    current_user = get_current_user()
    orders = Order.query.filter_by(user_id=session['user_id']).order_by(Order.id.desc()).all()
    return render_template('orders.html', orders=orders, current_user=current_user)


def validate_strong_password(password):
    """
    Strong password rules:
    - At least 8 characters
    - At least 1 uppercase letter (A-Z)
    - At least 1 lowercase letter (a-z)
    - At least 1 digit (0-9)
    - At least 1 special character (!@#$%^&* etc.)
    """
    if len(password) < 8:
        return False, "Password သည် အနည်းဆုံး ၈ လုံး ရှိရပါမည်။"
    if not re.search(r"[A-Z]", password):
        return False, "Password တွင် အင်္ဂလိပ်စာလုံးအကြီး (A-Z) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    if not re.search(r"[a-z]", password):
        return False, "Password တွင် အင်္ဂလိပ်စာလုံးအသေး (a-z) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    if not re.search(r"\d", password):
        return False, "Password တွင် ဂဏန်း (0-9) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\;/~`]", password):
        return False, "Password တွင် Special Character (@, #, $, ! စသည်) အနည်းဆုံး ၁ လုံး ပါရပါမည်။"
    return True, ""


class PasswordReset(db.Model):
    user_id = db.Column(db.Integer, primary_key=True)
    digest = db.Column(db.String(128), nullable=False)
    expires = db.Column(db.Float, nullable=False)
    attempts = db.Column(db.Integer, default=0)


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        user = User.query.filter_by(email=email, is_admin=False).first()
        session['recovery_email'] = email
        if user:
            old = db.session.get(PasswordReset, user.id)
            if not old or old.expires <= time.time() + 240:
                code = secrets.token_hex(5)
                challenge = PasswordReset(user_id=user.id, digest=hashlib.sha256(code.encode()).hexdigest(),
                                          expires=time.time() + 300, attempts=0)
                db.session.merge(challenge)
                db.session.commit()
                try:
                    from email.message import EmailMessage
                    message = EmailMessage()
                    message['From'], message['To'] = ADMIN_EMAIL, user.email
                    message['Subject'] = 'Kay Kay | Password reset'
                    message.set_content(f'Password reset code (5 minutes): {code}\nIf you did not request this, ignore this message.')
                    with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20) as server:
                        server.login(ADMIN_EMAIL, ADMIN_APP_PASSWORD)
                        server.send_message(message)
                except (OSError, ValueError):
                    app.logger.warning('Password recovery delivery failed')
        return redirect(url_for('reset_password'))
    return render_template('login.html', mode='forgot', current_user=get_current_user())


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    if not session.get('recovery_email'):
        return redirect(url_for('forgot_password'))
    if request.method == 'POST':
        password = request.form.get('password', '')
        valid, error = validate_strong_password(password)
        user = User.query.filter_by(email=session['recovery_email'], is_admin=False).first()
        code = request.form.get('code', '').strip().lower()
        digest = hashlib.sha256(code.encode()).hexdigest()
        if not valid:
            flash(error, 'warning')
        else:
            active = PasswordReset.query.filter(PasswordReset.user_id == (user.id if user else -1),
                                                PasswordReset.expires > time.time(), PasswordReset.attempts < 5)
            if user and active.filter_by(digest=digest).delete(synchronize_session=False):
                user.password = generate_password_hash(password)
                db.session.commit()
                session.clear()
                flash('Password အသစ်ဖြင့် ဝင်နိုင်ပါပြီ။', 'success')
                return redirect(url_for('auth'))
            active.update({PasswordReset.attempts: PasswordReset.attempts + 1}, synchronize_session=False)
            db.session.commit()
            flash('ကုဒ်မှားနေပါသည် သို့မဟုတ် သက်တမ်းကုန်ပါပြီ။', 'warning')
    return render_template('login.html', mode='reset', current_user=get_current_user())


# ================= 3. AUTH (LOGIN / REGISTER) =================
@app.route('/auth', methods=['GET', 'POST'])
def auth():
    mode = request.args.get('mode', 'login')
    if mode not in ['login', 'register', 'gender']:
        mode = 'login'

    if request.method == 'POST':
        action = request.form.get('action')
        email = request.form.get('email')
        password = request.form.get('password')

        if action == 'register':
            sub_step = request.form.get('sub_step', 'send_otp')

            if sub_step == 'verify_otp':
                entered_otp = (request.form.get('otp') or '').strip()
                pending = session.get('pending_register')

                if not pending or time.time() > pending.get('expires_at', 0):
                    session.pop('pending_register', None)
                    flash('OTP သက်တမ်းကုန်သွားပါပြီ။ Register ပြန်စတင်ပါ။', 'danger')
                    return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

                if pending.get('attempts', 0) >= 5:
                    session.pop('pending_register', None)
                    flash('OTP မှားယွင်းမှု ၅ ကြိမ်ရှိသွားပါပြီ။ Register ပြန်စတင်ပါ။', 'danger')
                    return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

                entered_otp_hash = hmac.new(app.secret_key.encode('utf-8'), entered_otp.encode('utf-8'), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(entered_otp_hash, pending.get('otp_hash', '')):
                    pending['attempts'] = pending.get('attempts', 0) + 1
                    session['pending_register'] = pending
                    flash('OTP မှားယွင်းနေပါသည်။ ထပ်မံစစ်ဆေးပါ။', 'danger')
                    return render_template(
                        'login.html',
                        mode='register',
                        otp_sent=True,
                        pending_email=pending.get('email'),
                        current_user=get_current_user()
                    )

                if User.query.filter_by(email=pending['email']).first():
                    session.pop('pending_register', None)
                    flash('Email ရှိပြီးသားဖြစ်ပါသည်။ Login ဝင်ပါ။', 'danger')
                    return render_template('login.html', mode='login', current_user=get_current_user())

                user = User(
                    name=pending['name'],
                    email=pending['email'],
                    password=pending['password'],
                    is_admin=False,
                    customer_group='New',
                    gender=pending.get('gender')
                )
                db.session.add(user)
                db.session.commit()
                session.pop('pending_register', None)

                flash('Register အောင်မြင်ပါသည်။ Login ဝင်နိုင်ပါပြီ။', 'success')
                return redirect(url_for('auth', mode='login'))

            name = (request.form.get('name') or '').strip()
            reg_email = (request.form.get('email') or '').strip().lower()
            reg_password = request.form.get('password') or ''
            reg_gender = (request.form.get('gender') or '').strip()

            if reg_gender not in ('Male', 'Female'):
                flash('ကျား / မ ကို ရွေးချယ်ပေးပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            if not reg_email.endswith('@gmail.com'):
                flash('Gmail အကောင့်အစစ် (@gmail.com) ကိုသာ ထည့်သွင်းပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            is_valid, err_msg = validate_strong_password(reg_password)
            if not is_valid:
                flash(err_msg, 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            if User.query.filter_by(email=reg_email).first():
                flash('Email ရှိပြီးသားဖြစ်ပါသည်။ Login ဝင်ပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            otp_code = f"{secrets.randbelow(900000) + 100000}"
            session['pending_register'] = {
                'name': name,
                'email': reg_email,
                'password': generate_password_hash(reg_password),
                'gender': reg_gender,
                'otp_hash': hmac.new(app.secret_key.encode('utf-8'), otp_code.encode('utf-8'), hashlib.sha256).hexdigest(),
                'created_at': time.time(),
                'expires_at': time.time() + 300,
                'attempts': 0,
            }

            try:
                send_register_otp_email(reg_email, otp_code)
            except  Exception as e:
                print (f"[ERROR] Register OTP send failed for  {reg_email}: {e}")
                session.pop('pending_register', None)
                flash('OTP ပို့မရပါ။ Gmail လိပ်စာ မှန်ကန်မှုရှိမရှိ စစ်ဆေးပါ။', 'danger')
                return render_template('login.html', mode='register', otp_sent=False, current_user=get_current_user())

            flash(f'{reg_email} သို့ OTP ပို့ပြီးပါပြီ။ Gmail ထဲရှိ OTP ကို ထည့်သွင်းပါ။', 'info')
            return render_template(
                'login.html',
                mode='register',
                otp_sent=True,
                pending_email=reg_email,
                current_user=get_current_user()
            )

        elif action == 'set_gender':
            user = User.query.get(session.get('user_id')) if session.get('user_id') else None
            selected_gender = (request.form.get('gender') or '').strip()
            if user and not user.is_admin and selected_gender in ('Male', 'Female'):
                user.gender = selected_gender
                db.session.commit()
                flash('Gender ကို သိမ်းဆည်းပြီးပါပြီ။', 'success')
                return redirect(url_for('index'))
            flash('ကျား / မ ကို မှန်ကန်စွာ ရွေးချယ်ပါ။', 'danger')
            return render_template('login.html', mode='gender', current_user=get_current_user())

        elif action == 'login':
            selected_role = request.form.get('role', 'user')
            user = User.query.filter_by(email=email).first()

            password_ok = False
            if user and password:
                if (user.password or '').startswith(('pbkdf2:', 'scrypt:')):
                    password_ok = check_password_hash(user.password, password)
                else:
                    password_ok = secrets.compare_digest(user.password or '', password)
                    if password_ok:
                        user.password = generate_password_hash(password)
                        db.session.commit()

            if not user or not password_ok:
                flash('Email သို့မဟုတ် Password မှားယွင်းနေပါသည်။', 'danger')
                return render_template('login.html', mode='login', current_user=get_current_user())

            if selected_role == 'admin' and not user.is_admin:
                flash('ဤအကောင့်သည် Admin အကောင့် မဟုတ်ပါ။ User Login ကို ရွေးချယ်ပါ။', 'danger')
                return render_template('login.html', mode='login', current_user=get_current_user())

            if selected_role == 'user' and user.is_admin:
                flash('ဤအကောင့်သည် Admin အကောင့် ဖြစ်ပါသည်။ Admin Login ကို ရွေးချယ်ပါ။', 'warning')
                return render_template('login.html', mode='login', current_user=get_current_user())

            session.clear()
            session['user_id'] = user.id
            session['is_admin'] = user.is_admin
            session.permanent = True
            if not user.is_admin:
                sync_customer_group(user)
                db.session.commit()
                if user.gender not in ('Male', 'Female'):
                    return render_template('login.html', mode='gender', current_user=get_current_user())
                return redirect(url_for('index'))
            return redirect(url_for('admin_dashboard'))

    return render_template('login.html', mode=mode, current_user=get_current_user())


def send_abandoned_cart_email(to_email, customer_name, item_names):
    try:
        msg = MIMEMultipart()
        msg['From'] = f"kay kay online shop <{ADMIN_EMAIL}>"
        msg['To'] = to_email
        msg['Subject'] = "ဈေးဝယ်ဖို့ မေ့နေပြီလား?"

        body = (
            f"မင်္ဂလာပါ {customer_name}၊\n\n"
            "kay kay online shop Myanmar traditional dress fashion ဆိုင်ကပါ "
            "မင်းဝယ်ဖို့လုပ်ထားပြီ မေ့နေတဲ့ dressတွေရှိနေတယ်လေ\n\n"
            f"သင်ရွေးချယ်ထားသော ပစ္စည်းများ: {', '.join(item_names)}\n"
            "အခုပဲ Website သို့ ပြန်ဝင်ပြီး အော်ဒါတင်နိုင်ပါပြီရှင်။"
        )
        msg.attach(MIMEText(body, 'plain', 'utf-8'))

        server = smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20)
        server.login(ADMIN_EMAIL, ADMIN_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        print(f"[INFO] Abandoned cart email sent to {to_email}")
    except Exception as e:
        print(f"[ERROR] Failed to send email to {to_email}: {e}")


def send_register_otp_email(to_email, otp_code):
    try:
        msg = MIMEMultipart()
        msg['From'] = f"kay kay online shopping <{ADMIN_EMAIL}>"
        msg['To'] = to_email
        msg['Subject'] = "kay kay online shopping - Account Verification OTP"

        body = (
            f"မင်္ဂလာပါ\n\n"
            f"Customer အကောင့် Register လုပ်ရန် OTP ကုဒ်မှာ:\n"
            f"OTP: {otp_code}\n\n"
            f"ဤကုဒ်ကို ၅ မိနစ်အတွင်း ပြန်ထည့်သွင်းပေးပါ။"
        )
        msg.attach(MIMEText(body, 'plain', 'utf-8'))

        server = smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20)
        server.login(ADMIN_EMAIL, ADMIN_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        print(f"[INFO] Register OTP email sent to {to_email}")
    except Exception as e:
        print(f"[ERROR] Failed to send OTP email to {to_email}: {e}")
        raise


def schedule_cart_reminder(user_id, to_email, customer_name, item_names, logout_time):
    def check_and_send():
        with app.app_context():
            recent_order = Order.query.filter(
                Order.user_id == user_id,
                Order.created_at >= logout_time
            ).first()
            if not recent_order:
                send_abandoned_cart_email(to_email, customer_name, item_names)

    timer = threading.Timer(300, check_and_send)
    timer.daemon = True
    timer.start()


@app.route('/logout')
def logout():
    user_id = session.get('user_id')
    is_admin = session.get('is_admin')

    if user_id and not is_admin:
        db_cart_items = CartItem.query.filter_by(user_id=user_id).all()
        if db_cart_items:
            user = db.session.get(User, user_id)
            if user and user.email:
                item_names = [
                    ci.product.name if ci.product else 'Myanmar Traditional Dress'
                    for ci in db_cart_items
                ]
                schedule_cart_reminder(
                    user_id=user.id,
                    to_email=user.email,
                    customer_name=user.name,
                    item_names=item_names,
                    logout_time=datetime.now()
                )

    session.clear()
    flash('အကောင့်မှ ထွက်လိုက်ပါပြီ။', 'info')
    return redirect(url_for('home'))


# ================= 4. ADMIN SIDE FLOW =================
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""

        user = User.query.filter_by(email=email).first()
        is_admin = bool(user) and (
            getattr(user, "role", "") == "admin"
            or getattr(user, "is_admin", False) is True
        )

        password_ok = False
        if user and password:
            stored_password = user.password or ""
            if stored_password.startswith(("pbkdf2:", "scrypt:")):
                password_ok = check_password_hash(stored_password, password)
            else:
                password_ok = secrets.compare_digest(stored_password, password)
                if password_ok:
                    user.password = generate_password_hash(password)
                    db.session.commit()

        if user and is_admin and password_ok:
            session.clear()
            session["user_id"] = user.id
            session["is_admin"] = True
            session.permanent = True
            flash("Admin အကောင့်ဖြင့် ဝင်ရောက်ပြီးပါပြီ။", "success")
            return redirect("/admin")

        flash("Admin Email သို့မဟုတ် Password မှားယွင်းနေပါသည်။", "danger")

    return render_template("admin_login.html")


@app.route('/admin')
def admin_dashboard():
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    customers = User.query.filter_by(is_admin=False).all()
    for c in customers:
        sync_customer_group(c)
    db.session.commit()

    total_customers = len(customers)
    vvip_count = sum(1 for c in customers if c.customer_group == 'VVIP')
    vip_count = sum(1 for c in customers if c.customer_group == 'VIP')
    normal_count = sum(1 for c in customers if c.customer_group == 'Normal')
    new_count = sum(1 for c in customers if c.customer_group == 'New')

    total_products = Product.query.count()
    total_orders = Order.query.count()
    total_sales = sum(o.total_amount or 0 for o in Order.query.filter(active_order_filter()).all())

    categories = Category.query.all()
    products = Product.query.all()
    orders = Order.query.order_by(Order.id.desc()).all()

    # ================= VIEW REPORT & ANALYTICS SUMMARY =================
    valid_orders = [o for o in orders if _order_is_usable(o)]
    total_revenue = sum(o.total_amount or 0 for o in valid_orders)
    total_discount_given = sum(o.discount_amount or 0 for o in valid_orders)
    total_orders_count = len(valid_orders)

    group_stats = {}
    for g in ['VVIP', 'VIP', 'Normal', 'New']:
        g_users = [c for c in customers if c.customer_group == g]
        g_spent = sum(c.total_spent for c in g_users)
        group_stats[g] = {
            'count': len(g_users),
            'total_spent': g_spent,
            'avg_spent': int(g_spent / len(g_users)) if g_users else 0
        }

    low_stock_items = []
    for p in products:
        low_vars = [v for v in p.variants if (v.stock or 0) <= 5]
        if low_vars:
            low_stock_items.append({
                'id': p.id,
                'name': p.name,
                'image': p.image,
                'color': p.color or '',
                'fabric': p.fabric or '',
                'category': p.category.name if p.category else '-',
                'low_sizes': ', '.join(f"{v.size} ({v.stock})" for v in low_vars),
                'low_size_list': [{'size': v.size, 'stock': v.stock or 0} for v in low_vars]
            })

    _, customer_segments = get_recommendations_and_segments(db, User, Order, OrderItem, Product)

    # ================= DAILY SALES & CUSTOMER PURCHASE DATES =================
    today_obj = date.today()
    today_str = today_obj.strftime('%Y-%m-%d')

    all_active_orders = Order.query.filter(active_order_filter()).all()

    def _get_order_dt(o):
        for attr in ('created_at', 'order_date', 'date_created', 'timestamp'):
            val = getattr(o, attr, None)
            if isinstance(val, datetime):
                return val
            if isinstance(val, date):
                return datetime(val.year, val.month, val.day)
        return None

    daily_sales_today = 0
    weekly_sales = 0
    monthly_sales = 0
    week_start = today_obj - timedelta(days=today_obj.weekday())
    month_start = today_obj.replace(day=1)
    daily_sales_map = {}
    customer_last_purchase = {}

    for o in all_active_orders:
        dt = _get_order_dt(o)
        amt = o.total_amount or 0
        if dt:
            d_key = dt.strftime('%Y-%m-%d')
            daily_sales_map[d_key] = daily_sales_map.get(d_key, 0) + amt
            if dt.date() == today_obj:
                daily_sales_today += amt
            if week_start <= dt.date() <= today_obj:
                weekly_sales += amt
            if month_start <= dt.date() <= today_obj:
                monthly_sales += amt

            uid = getattr(o, 'user_id', None)
            if uid is not None:
                prev_dt = customer_last_purchase.get(uid)
                if prev_dt is None or dt > prev_dt:
                    customer_last_purchase[uid] = dt

    daily_sales_history = [
        {'date': k, 'total': v}
        for k, v in sorted(daily_sales_map.items(), reverse=True)
    ][:10]

    # Historical sales dashboards: aggregate every recorded day into ISO weeks and months.
    weekly_sales_map = {}
    monthly_sales_map = {}
    for day_key, amount in daily_sales_map.items():
        day_obj = datetime.strptime(day_key, '%Y-%m-%d').date()
        iso_year, iso_week, _ = day_obj.isocalendar()
        week_key = f'{iso_year}-W{iso_week:02d}'
        week_start_date = day_obj - timedelta(days=day_obj.weekday())
        week_end_date = week_start_date + timedelta(days=6)
        if week_key not in weekly_sales_map:
            weekly_sales_map[week_key] = {
                'period': week_key,
                'label': f'{week_start_date:%Y-%m-%d} – {week_end_date:%Y-%m-%d}',
                'total': 0
            }
        weekly_sales_map[week_key]['total'] += amount

        month_key = day_obj.strftime('%Y-%m')
        if month_key not in monthly_sales_map:
            monthly_sales_map[month_key] = {
                'period': month_key,
                'label': day_obj.strftime('%B %Y'),
                'total': 0
            }
        monthly_sales_map[month_key]['total'] += amount

    weekly_sales_history = sorted(
        weekly_sales_map.values(), key=lambda row: row['period'], reverse=True
    )
    monthly_sales_history = sorted(
        monthly_sales_map.values(), key=lambda row: row['period'], reverse=True
    )

    customer_visit_dates = []
    for u in User.query.filter_by(is_admin=False).all():
        last_dt = customer_last_purchase.get(u.id)
        u_orders = [o for o in all_active_orders if getattr(o, 'user_id', None) == u.id]
        customer_visit_dates.append({
            'user_id': u.id,
            'name': getattr(u, 'name', None) or getattr(u, 'email', f'User #{u.id}'),
            'group': getattr(u, 'customer_group', 'New') or 'New',
            'order_count': len(u_orders),
            'last_purchase_date': last_dt.strftime('%Y-%m-%d %I:%M %p') if last_dt else 'ဝယ်ယူမှု မရှိသေးပါ'
        })

    return render_template(
        'admin.html',
        customers=customers,
        total_customers=total_customers,
        vvip_count=vvip_count,
        vip_count=vip_count,
        normal_count=normal_count,
        new_count=new_count,
        total_products=total_products,
        total_orders=total_orders,
        total_sales=total_sales,
        categories=categories,
        products=products,
        orders=orders,
        customer_segments=customer_segments,
        total_revenue=total_revenue,
        total_discount_given=total_discount_given,
        total_orders_count=total_orders_count,
        group_stats=group_stats,
        low_stock_items=low_stock_items,
        daily_sales_today=daily_sales_today,
        daily_sales_history=daily_sales_history,
        weekly_sales_history=weekly_sales_history,
        monthly_sales_history=monthly_sales_history,
        customer_visit_dates=customer_visit_dates,
        today_str=today_str,
        weekly_sales=weekly_sales,
        monthly_sales=monthly_sales,
        week_range_label=f'{week_start:%Y-%m-%d} – {today_obj:%Y-%m-%d}',
        month_label=today_obj.strftime('%B %Y')
    )


@app.route('/admin/customer_group/<int:user_id>', methods=['POST'])
def update_customer_group_manual(user_id):
    if session.get('is_admin'):
        user = User.query.get_or_404(user_id)
        new_group = request.form.get('customer_group')
        if new_group in ['VVIP', 'VIP', 'Normal', 'New']:
            user.manual_group = new_group
            user.customer_group = new_group
            db.session.commit()
            flash(f"{user.name} ကို {new_group} Group အဖြစ် Manual ပြောင်းလဲသတ်မှတ်ပြီးပါပြီ။", 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/product/delete/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    product = Product.query.get_or_404(product_id)
    db.session.delete(product)
    db.session.commit()
    flash('Product ကို ဖျက်ပြီးပါပြီ။', 'warning')
    return redirect(url_for('admin_dashboard') + '#stock-section')


@app.route('/admin/category', methods=['POST'])
def add_category():
    if session.get('is_admin'):
        name = request.form.get('name')
        if name and not Category.query.filter_by(name=name).first():
            db.session.add(Category(name=name))
            db.session.commit()
            flash('Category ထည့်သွင်းပြီးပါပြီ။', 'success')
    return redirect(url_for('admin_dashboard') + '#stock-section')


@app.route('/admin/category/delete/<int:cat_id>', methods=['POST'])
def delete_category(cat_id):
    if session.get('is_admin'):
        cat = db.session.get(Category, cat_id)
        if cat:
            db.session.delete(cat)
            db.session.commit()
            flash('Category ဖျက်ပြီးပါပြီ။', 'warning')
    return redirect(url_for('admin_dashboard') + '#stock-section')


def product_labels():
    gender = request.form.get('target_gender')
    kind = request.form.get('garment_type')
    return dict(target_gender=gender if gender in ('Male', 'Female', 'Child', 'Unisex') else 'Unknown',
                confirmed_unisex=gender == 'Unisex',
                garment_type=kind if kind in ('shirt', 'htamein', 'longyi', 'dress', 'set', 'unknown') else None)


@app.route('/admin/product', methods=['POST'])
def add_product():
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    desc = (request.form.get('description') or '').strip()

    file = request.files.get('image')
    filename = 'default.jpg'
    if file and file.filename:
        ext = os.path.splitext(secure_filename(file.filename))[1] or '.jpg'
        filename = f"{uuid.uuid4().hex}{ext}"
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))

    discount = request.form.get('discount_price')
    prod = Product(
        name=request.form.get('name'),
        category_id=request.form.get('category_id'),
        fabric=request.form.get('fabric'),
        color=request.form.get('color'),
        pattern=request.form.get('pattern'),
        occasion=request.form.get('occasion'),
        side_style=None,
        price=int(request.form.get('price')),
        discount_price=int(discount) if discount else None,
        description=desc,
        image=filename,
        target_group=request.form.get('target_group', 'All'),
        **product_labels()
    )
    db.session.add(prod)
    db.session.flush()

    for size in ['S', 'M', 'L', 'XL']:
        stock = int(request.form.get(f'stock_{size}', 0))
        db.session.add(ProductVariant(product_id=prod.id, size=size, stock=stock))

    db.session.commit()
    flash('Product အသစ်ထည့်သွင်းပြီးပါပြီ။', 'success')
    return redirect(url_for('admin_dashboard') + '#add-product')


@app.route('/admin/product/edit/<int:prod_id>', methods=['GET', 'POST'])
def edit_product(prod_id):
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    prod = Product.query.get_or_404(prod_id)

    if request.method == 'POST':
        prod.name = request.form.get('name')
        prod.category_id = request.form.get('category_id')
        prod.price = int(request.form.get('price'))
        discount = request.form.get('discount_price')
        prod.discount_price = int(discount) if discount else None
        prod.fabric = request.form.get('fabric')
        prod.color = request.form.get('color')
        prod.pattern = request.form.get('pattern')
        prod.occasion = request.form.get('occasion')
        prod.description = request.form.get('description')
        prod.side_style = None
        prod.target_group = request.form.get('target_group', 'All')
        for key, value in product_labels().items():
            setattr(prod, key, value)

        file = request.files.get('image')
        if file and file.filename:
            ext = os.path.splitext(secure_filename(file.filename))[1] or '.jpg'
            filename = f"{uuid.uuid4().hex}{ext}"
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            prod.image = filename

        db.session.commit()
        flash('Product အချက်အလက် ပြင်ဆင်ပြီးပါပြီ။', 'success')
        return redirect(url_for('admin_dashboard') + '#stock-section')

    categories = Category.query.all()
    return render_template('edit_product.html',
                           product=prod,
                           categories=categories,
                           current_user=get_current_user())


@app.route('/admin/stock/update/<int:variant_id>', methods=['POST'])
def update_stock(variant_id):
    if session.get('is_admin'):
        variant = ProductVariant.query.get_or_404(variant_id)
        variant.stock = max(0, int(request.form.get('stock', 0)))
        variant.weight_range = (request.form.get('weight_range') or '').strip() or None
        for field in ('bust', 'waist', 'hip', 'shoulder'):
            setattr(variant, field, (request.form.get(field) or '').strip() or None)
        db.session.commit()
        flash(f"{variant.product.name} ({variant.size}) Stock နှင့် Size Information ပြင်ဆင်ပြီးပါပြီ။", 'success')
    return redirect(url_for('admin_dashboard') + '#stock-section')


@app.route('/admin/order_status/<int:order_id>', methods=['POST'])
def order_status(order_id):
    if not session.get('is_admin'):
        return redirect(url_for('auth'))

    order = Order.query.get_or_404(order_id)
    new_status = request.form.get('status')
    if new_status in ['Pending', 'Confirmed', 'Processing', 'Shipped', 'Delivered', 'Cancelled']:
        order.status = new_status
        db.session.commit()
        flash(f'Order #{order.id} status ကို {new_status} သို့ ပြောင်းလဲပြီးပါပြီ။', 'success')

    return redirect(url_for('admin_dashboard') + '#order-section')


def initialize_database():
    with app.app_context():
        db.create_all()
        # db.create_all() does not add columns to an existing SQLite table.
        user_columns = {column['name'] for column in db.inspect(db.engine).get_columns('user')}
        if 'manual_group' not in user_columns:
            db.session.execute(db.text('ALTER TABLE user ADD COLUMN manual_group VARCHAR(20)'))
            db.session.commit()
        # Additive, backward-compatible columns for gender-aware recommendations.
        from sqlalchemy import inspect, text
        inspector = inspect(db.engine)
        user_cols = {c['name'] for c in inspector.get_columns('user')}
        product_cols = {c['name'] for c in inspector.get_columns('product')}
        if 'gender' not in user_cols:
            db.session.execute(text("ALTER TABLE user ADD COLUMN gender VARCHAR(20)"))
        if 'target_gender' not in product_cols:
            db.session.execute(text("ALTER TABLE product ADD COLUMN target_gender VARCHAR(20) DEFAULT 'Unknown'"))
        db.session.commit()
        if 'confirmed_unisex' not in product_cols:
            db.session.execute(text("ALTER TABLE product ADD COLUMN confirmed_unisex BOOLEAN DEFAULT 0"))
        if 'garment_type' not in product_cols:
            db.session.execute(text("ALTER TABLE product ADD COLUMN garment_type VARCHAR(30)"))
        # Backward-compatible additive migration; existing data is preserved.
        from sqlalchemy import inspect, text
        inspector = inspect(db.engine)
        for table in ('cart_item', 'order_item'):
            existing = {col['name'] for col in inspector.get_columns(table)}
            for col in ('bust', 'left_bust', 'right_bust', 'waist', 'hip', 'length', 'shoulder', 'sleeve_length'):
                if col not in existing:
                    db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN {col} VARCHAR(20)'))
        variant_cols = {col['name'] for col in inspect(db.engine).get_columns('product_variant')}
        for col in ('weight_range', 'bust', 'waist', 'hip', 'left_cup', 'right_cup', 'shoulder'):
            if col not in variant_cols:
                db.session.execute(text(f'ALTER TABLE product_variant ADD COLUMN {col} VARCHAR(40)'))
        db.session.commit()


if __name__ == '__main__':
    initialize_database()
    app.run(debug=os.environ.get('FLASK_DEBUG', '').strip() == '1')
