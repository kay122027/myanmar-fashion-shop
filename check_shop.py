"""Run directly with Python. Only temporary copies are written. SMTP is simulated."""
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime, timedelta
from pathlib import Path
from shutil import copyfile
import flask
import re

temp = TemporaryDirectory(ignore_cleanup_errors=True)
source = Path(__file__).parent / 'instance/shop.db'
if source.exists():
    copyfile(source, Path(temp.name) / 'shop.db')
with patch.object(flask.Flask, 'auto_find_instance_path', return_value=temp.name):
    import app as a
import ml_engine as ml
a.app.config['TESTING'] = True
ctx = a.app.app_context()
ctx.push()
db = a.db
if Path(db.engine.url.database).parent != Path(temp.name):
    raise RuntimeError("Temporary database required")
a.initialize_database()
a.initialize_database()
c = a.app.test_client()
def get(path):
    response = c.get(path)
    assert response.status_code == 200, (path, response.status_code)
    return response.get_data(as_text=True)

def post(path, **data):
    r = c.post(path, data=data)
    assert r.status_code in (200,302), path
    return r

for path in ['/', '/shop','/auth','/auth?mode=register','/admin/login','/forgot-password']:
    get(path)
with c.session_transaction() as sess:
    sess['is_admin'] = True
    admin = a.User.query.filter_by(is_admin=True).first()
    if admin:
        sess['user_id'] = admin.id
if admin:
    assert 'Customer analysis' in get('/admin')
print("Migration twice and legacy pages OK")
db.session.remove()
db.drop_all()
db.create_all()
c = a.app.test_client()
email = "kaykay.fixture@gmail.com"
password = "Fixture!123"
with patch.object(a.smtplib, 'SMTP_SSL') as smtp:
    post('/auth', action='register', email=email, password=password, gender='Male', name='Test')
    msg = smtp.return_value.send_message.call_args.args[0]
    otp = re.search(r'OTP: (\d{6})', msg.get_payload()[0].get_payload(decode=True).decode()).group(1)
    post('/auth', action='register', sub_step='verify_otp', otp='000000')
    assert not a.User.query.count()
    post('/auth', action='register', sub_step='verify_otp', otp=otp)
    assert a.User.query.one().gender == 'Male'
    c = a.app.test_client()
    post('/forgot-password', email=email)
    get('/reset-password')
    msg = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
    code = re.search(r': ([0-9a-f]{10})', msg.get_content()).group(1)
    password += 'A'
    post('/reset-password', code=code, password=password)
    assert not a.PasswordReset.query.count()
post('/auth', action='login', email=email, password=password)
with c.session_transaction() as sess:
    assert sess['user_id'] == 1
print("Register, incorrect/correct OTP, reset and login OK (mock SMTP)")
db.session.add(a.Category(name="Shirts"))
db.session.add(a.User(name='Test', email='female@example.org', gender='Female'))
db.session.add(a.User(name='Admin', email='admin@example.org', is_admin=True, password=a.generate_password_hash(password)))
for n, g in enumerate(['Male','Female','Unisex','Unknown','Unisex','Male','Female']+['Male','Female']*6,1):
    p=a.Product(name=f'Piece {n}', category_id=1, price=10000, target_gender=g, confirmed_unisex=n==3,
                garment_type='dress' if n in (6,7) else None, image='homepage_reference_hero.webp')
    p.variants.append(a.ProductVariant(size='M',stock=5,bust='35'))
    db.session.add(p)
db.session.commit()
assert 'Selected for You' not in get('/shop')
get('/product/1')
post('/add_to_cart/1', size='M',quantity=1)
post('/cart/quantity/1',delta=1)
post('/add_to_cart/1',size='M',quantity=4)
assert a.CartItem.query.one().quantity == 2
get('/cart')
address=dict(phone='09123456789',region=next(iter(a.VALID_REGIONS)),township='Town',shipping_address='12 Sample Road')
post('/checkout',**address,payment_method='COD')
assert a.Order.query.one().total_amount == 19400
assert a.ProductVariant.query.first().stock == 3
get('/orders')
post('/add_to_cart/2',custom_size='1',**dict.fromkeys(['bust','waist','hip','length','shoulder','sleeve_length'],'32'))
assert not a.CartItem.query.count()
post('/add_to_cart/2',size='M',quantity=1)
assert a.CartItem.query.one().size == 'M'
post('/checkout',**address,payment_method='KPay',payment_ref='TEST')
assert a.Order.query.order_by(a.Order.id.desc()).first().payment_ref=='TEST'
print('Ready sizes, custom orders blocked, stock, cart, COD, payment reference, orders OK')
def order(uid, pid, days, status='Delivered'):
    o=a.Order(user_id=uid,created_at=datetime.now()-timedelta(days=days),total_amount=50000,status=status)
    o.items.append(a.OrderItem(product_id=pid,quantity=1,price=50000,size='M'))
    db.session.add(o)
    db.session.commit()
order(2,2,5)
order(2,7,1,'Cancelled')
order(1,6,1,' CANCELED ')
for uid in (1,2):
    ids, analysis=ml.get_recommendations_and_segments(db,a.User,a.Order,a.OrderItem,a.Product,uid)
    assert len(ids)==7 and 3 in ids and all(i==3 or (i>=8 and i%2==uid-1) for i in ids),ids
    with c.session_transaction() as sess:
        sess['user_id']=uid
    html=get('/shop')
    assert 'Selected for You' in html and 'Customers Also Love' not in html
assert analysis[2]['Frequency']==1 and analysis[1]['Monetary']==29100
assert db.session.get(a.User,1).gender=='Male'
for days,count in [(180,1),(2,9),(3,4),(1,1)]:
    u=a.User(name='Test',gender='Male')
    db.session.add(u)
    db.session.commit()
    for j in range(count):
        order(u.id,1,days+j)
rfm=ml.get_rfm_data(a.Order.query.all())
for backend in (ml._SklearnKMeans,None):
    with patch.object(ml,'_SklearnKMeans',backend):
        assert set(ml.perform_customer_clustering(rfm).Segment)==set(ml.SEGMENTS)
print('Hybrid, both genders, type exclusions, cancellations, both K-Means implementations OK')
c=a.app.test_client()
post('/auth',action='login',email='admin@example.org',password=password,role='admin')
assert 'K-Means' in get('/admin')
get('/admin/product/edit/1')
post('/admin/product',name='Sample',price='20000',category_id='1',target_gender='Unisex',garment_type='shirt',stock_M='2')
assert a.Product.query.filter_by(name='Sample').one().confirmed_unisex
post('/admin/stock/update/1',stock=4,shoulder='15')
assert db.session.get(a.ProductVariant,1).stock == 4
post('/admin/order_status/1',status='Shipped')
assert db.session.get(a.Order,1).status=='Shipped'
post('/admin/product/edit/1',name='New shirt',category_id='1',price='10000',target_gender='Male',garment_type='shirt')
assert db.session.get(a.Product,1).garment_type=='shirt'
assert ml.perform_customer_clustering(ml.get_rfm_data([])).empty
assert ml.get_rfm_data([a.Order(user_id=1,created_at=None,total_amount=None)]).empty
prior = ml.PRIORS['Loyal']
order(2,9,0)
weights=ml.calibrated_weights(2,'Female',a.Order.query.all(),a.OrderItem.query.all(),
    {p.id:p for p in a.Product.query.all()},a.Product.query.all(),prior)
assert weights!=prior and abs(sum(weights)-1)<1e-8, weights
print('Admin login, dashboard, stock, status, add/edit, missing data and weight adjustment OK')
# New accounts use real sales until their first usable purchase.
def recommend(uid):
    return ml.get_recommendations_and_segments(db,a.User,a.Order,a.OrderItem,a.Product,uid)[0]

new = a.User(name='New',gender='Male')
db.session.add(new)
db.session.commit()
uid = new.id
order(uid,6,1,'Cancelled')
assert recommend(uid)[0] == 1 and 6 not in recommend(uid)
c=a.app.test_client()
with c.session_transaction() as sess:
    sess['user_id']=uid
assert 'Popular Products' in get('/shop')
new.gender='Female'
db.session.commit()
assert 2 in recommend(uid) and 1 not in recommend(uid)
new.gender='Male'
for pid in (8,10):
    p=db.session.get(a.Product,pid)
    p.pattern='Floral'
    p.fabric='Silk'
for pid in (12,14):
    p=db.session.get(a.Product,pid)
    p.pattern='Check'
    p.fabric='Cotton'
db.session.commit()
order(uid,8,3)
assert recommend(uid)[0]==10, recommend(uid)
assert 'Popular Products' not in get('/shop') and 'Selected for You' in get('/shop')
order(uid,12,1)
assert set(recommend(uid)[:2])=={10,14},recommend(uid)
assert not set(recommend(uid)).intersection({2,4,5,6,7,8,12})
print('Popularity, cancelled-only, first and second purchase, pattern and fabric OK')
# Short lists can reuse only in-stock, gender-appropriate prior orders.
for pid in (16,18):
    db.session.get(a.Product,pid).variants[0].stock=0
db.session.commit()
order(uid,14,0,'Pending')
result=recommend(uid)
assert len(result)==7 and 14 in result and 6 not in result and len(set(result))==7,result
assert 'Pending · မှာထားဆဲ' in get('/shop')
available = ml.get_available_products(a.Product)
# Ignore a bulk purchase by one person, low counts, wrong type, unavailable stock,
# unknown gender and unconfirmed unisex, even if they would fill the row.
sales = [(1,13,6),(2,9,2),(3,6,3),(4,90,8),(5,90,8),(6,99,5),(8,4,3),
         (9,25,1),(16,90,9),(18,90,9)]
assert [p.id for p in ml.customers_also_love(available,sales)]==[1,2,3]
assert not ml.customers_also_love(available,[(1,4,4),(2,12,1)])
assert [p.id for p in ml.customers_also_love(available,sales+[(10,5,2),(12,5,3)])]==[1,2,3,12,10]
assert get('/shop').count('Customers Also Love') == 1
for path in ('/', '/shop?category=1', '/shop?q=Piece', '/shop?sort=newest', '/product/1'):
    assert 'Customers Also Love' not in get(path), path
# Pending dresses only fill a shortfall after confirmed shirts.
extra_shirt = db.session.get(a.Product,16).variants[0]
extra_shirt.stock = 2
db.session.commit()
order(uid,6,0,'Pending')
confirmed_only = recommend(uid)
assert len(confirmed_only) == 7 and not {6,14}.intersection(confirmed_only), confirmed_only
extra_shirt.stock = 0
db.session.commit()
filled = recommend(uid)
assert len(filled) == 7 and filled[-1] == 6 and 14 not in filled, filled
from types import SimpleNamespace
shirts=[SimpleNamespace(id=i,target_gender='Male',garment_type='shirt') for i in range(1,22)]
for n in (10,21):
    data=[(i,i+5,2) for i in range(1,n+1)]
    assert [p.id for p in ml.customers_also_love(shirts,data)] == list(range(n,n-8,-1))
sales = [SimpleNamespace(product_id=i,order_id=i,quantity=i) for i in range(1,11)]
stock = [SimpleNamespace(id=i,target_gender='Male') for i in range(1,11)]
assert ml.popular_for_new_customer('Male',stock,sales) == list(range(10,2,-1))
print('Top eight, pending orders, gender separation and mixed bestsellers OK')
db.session.remove()
db.engine.dispose()
ctx.pop()
temp.cleanup()

