"""All writes, including MCP writes, pass through this module."""
import json, math, time, secrets, re
from datetime import datetime, timezone
from . import db
from .models import *

RESTAURANTS={x["id"]:x for x in json.loads((db.ROOT/"data/restaurants.json").read_text())}
DISHES={x["id"]:x for x in json.loads((db.ROOT/"data/dishes.json").read_text())}
MENU={rid:[] for rid in RESTAURANTS}
for d in DISHES.values(): MENU[d["restaurant_id"]].append(d)
STAGES=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
class CommerceError(ValueError): pass

def now_iso(t): return datetime.fromtimestamp(t,timezone.utc).isoformat()

def effective_allergens(d):
    # The catalogue is synthetic; defend against obviously contradictory names too.
    names=d["name"].lower()
    result=set(d["allergens"])
    for pattern, item in [(r"peanut|groundnut","peanut"),(r"prawn|crab|shrimp","shellfish"),
                          (r"\begg\b","egg"),(r"paneer|butter|rasmalai|custard|makhani|gulab jamun","dairy"),
                          (r"paratha|bhature|noodles|roll|brownie|pav","gluten")]:
        if re.search(pattern,names): result.add(item)
    return sorted(result)

def allowed(d,p,extra=(),diet=None):
    def diet_ok(rule):
        return (rule=="nonveg" or (rule=="eggetarian" and d["veg_type"] in ("egg","veg")) or
                (rule=="veg" and d["veg_type"]=="veg") or
                (rule=="jain" and d["veg_type"]=="veg" and d["jain_friendly"]))
    return diet_ok(p.diet) and (not diet or diet_ok(diet)) and not set(effective_allergens(d)) & (set(p.allergens)|set(extra))

def eta(d,p):
    r=RESTAURANTS[d["restaurant_id"]]
    lat,lng=(p.lat,p.lng) if p.lat is not None and p.lng is not None else CITIES[p.city]
    a,b=map(math.radians,[lat,r["lat"]])
    x=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(r["lng"]-lng)/2)**2
    km=6371*2*math.asin(min(1,math.sqrt(x)))
    return d["prep_minutes"]+math.ceil(km*1.2/25*60)+3

def dish_out(d,p):
    r=RESTAURANTS[d["restaurant_id"]]
    return Dish(**(d | {"allergens":effective_allergens(d),"restaurant_name":r["name"],"cuisine":r["cuisine"],"delivery_eta":eta(d,p)}))

def candidates(p, restaurant_id=None, cuisine=None, query=None, max_price=None, min_rating=None,
               max_eta=None, min_spice=None, max_spice=None, diet=None, allergens=None, open_only=True):
    extra=[allergen(a) for a in (allergens or [])]
    if set(extra)-ALLERGENS: raise CommerceError("Unverified allergen.")
    for d in DISHES.values():
        r=RESTAURANTS[d["restaurant_id"]]
        if r["city"]!=p.city or (restaurant_id and r["id"]!=restaurant_id) or (open_only and not r["is_open"]): continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower(): continue
        if query and not any(all(t in field.lower() for t in query.lower().split()) for field in (d["name"],r["name"])): continue
        if not allowed(d,p,extra,diet): continue
        if max_price is not None and d["price"]>max_price: continue
        if min_rating is not None and min(r["rating"],d["rating"])<min_rating: continue
        if max_eta is not None and eta(d,p)>max_eta: continue
        if min_spice is not None and d["spice_level"]<min_spice: continue
        if max_spice is not None and d["spice_level"]>max_spice: continue
        yield dish_out(d,p)

def search(uid, *, city=None,cuisine=None,query=None,max_price=None,min_rating=None,max_eta=None,min_spice=None,max_spice=None,diet=None,allergens=None,limit=20,restaurant_id=None):
    p=db.get_profile(uid)
    if city and city.lower()!=p.city.lower(): raise CommerceError("Search city must match delivery profile.")
    found=list(candidates(p,restaurant_id,cuisine,query,max_price,min_rating,max_eta,min_spice,max_spice,diet,allergens))
    by={}
    for d in sorted(found,key=lambda d:(-d.rating,d.delivery_eta,d.price,d.id)): by.setdefault(d.restaurant_id,[]).append(d)
    results=[]
    for rid,ds in by.items():
        r=RESTAURANTS[rid]
        # description deliberately excluded: untrusted free text never reaches the agent.
        results.append(Restaurant(**{k:r[k] for k in ("id","name","city","cuisine","rating","is_open","open_hours","price_band")},
                     delivery_eta=min(d.delivery_eta for d in ds),min_price=min(d.price for d in ds),dishes=ds[:8]))
    results.sort(key=lambda r:(-r.rating,r.delivery_eta,r.min_price))
    return SearchResult(restaurants=results[:limit],count=len(results))

def menu(uid,rid,**filters):
    p=db.get_profile(uid)
    r=RESTAURANTS.get(rid)
    if not r or r["city"]!=p.city: raise CommerceError("Restaurant not found in your city.")
    return Menu(restaurant_id=rid,restaurant_name=r["name"],is_open=r["is_open"],
                dishes=list(candidates(p,restaurant_id=rid,open_only=False,**filters)))

def policy(c,uid):
    row=c.execute("SELECT policy FROM cart_policy WHERE user_id=?",(uid,)).fetchone()
    return json.loads(row["policy"]) if row else {}

def cart(c,uid,p=None,validate=False):
    p=p or db.profile(c,uid)
    pol=policy(c,uid)
    max_total=min(p.budget,pol.get("max_total",p.budget))
    items=[]
    for row in c.execute("SELECT dish_id,quantity FROM carts WHERE user_id=? ORDER BY dish_id",(uid,)):
        d=DISHES[row["dish_id"]]; r=RESTAURANTS[d["restaurant_id"]]
        if validate:
            if r["city"]!=p.city or not r["is_open"]: raise CommerceError("Restaurant is closed or outside delivery city.")
            if not allowed(d,p,pol.get("allergens",[]),pol.get("diet")): raise CommerceError("Dish conflicts with diet or allergies.")
            if pol.get("max_eta") is not None and eta(d,p)>pol["max_eta"]: raise CommerceError("Delivery ETA exceeds request.")
        items.append(CartItem(dish=dish_out(d,p),quantity=row["quantity"],line_total=d["price"]*row["quantity"]))
    total=sum(i.line_total for i in items)
    if validate and total>max_total: raise CommerceError(f"Cart total ₹{total} exceeds budget ₹{max_total}.")
    return Cart(items=items,total=total,budget=max_total,delivery_eta=max((i.dish.delivery_eta for i in items),default=0),
                requires_extra_confirmation=total>2000)

def view(uid):
    with db.connect() as c: return cart(c,uid)

def invalidate(c,uid):
    c.execute("DELETE FROM confirmations WHERE user_id=?",(uid,))

def change(uid,dish_id,quantity=1,operation="add",replace_dish_id=None,max_total=None,exclude_allergens=None,diet=None,max_eta=None):
    with db.connect(True) as c:
        p=db.profile(c,uid); pol=policy(c,uid)
        if operation=="clear":
            c.execute("DELETE FROM carts WHERE user_id=?",(uid,)); c.execute("DELETE FROM cart_policy WHERE user_id=?",(uid,)); invalidate(c,uid)
            return cart(c,uid)
        if max_total is not None: pol["max_total"]=min(max_total,pol.get("max_total",p.budget),p.budget)
        if max_eta is not None: pol["max_eta"]=min(max_eta,pol.get("max_eta",max_eta))
        if exclude_allergens:
            extra=set(map(allergen,exclude_allergens))
            if extra-ALLERGENS: raise CommerceError("Unverified allergen.")
            pol["allergens"]=sorted(extra|set(pol.get("allergens",[])))
        if diet:
            old=pol.get("diet")
            rank={"nonveg":0,"eggetarian":1,"veg":2,"jain":3}
            pol["diet"]=max([old or "nonveg",diet],key=rank.get)
        c.execute("INSERT INTO cart_policy VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET policy=excluded.policy",(uid,json.dumps(pol)))
        d=DISHES.get(dish_id)
        if not d: raise CommerceError("Unknown dish ID.")
        if operation=="remove" or quantity==0:
            c.execute("DELETE FROM carts WHERE user_id=? AND dish_id=?",(uid,dish_id))
        else:
            if not allowed(d,p,pol.get("allergens",[]),pol.get("diet")): raise CommerceError("Dish violates dietary or allergen constraints.")
            r=RESTAURANTS[d["restaurant_id"]]
            if not r["is_open"] or r["city"]!=p.city: raise CommerceError("Restaurant is closed or out of delivery area.")
            if operation=="replace":
                if not replace_dish_id: raise CommerceError("Specify the dish to replace.")
                c.execute("DELETE FROM carts WHERE user_id=? AND dish_id=?",(uid,replace_dish_id))
            row=c.execute("SELECT quantity FROM carts WHERE user_id=? AND dish_id=?",(uid,dish_id)).fetchone()
            qty=quantity+(row["quantity"] if row and operation=="add" else 0)
            if not 1<=qty<=100: raise CommerceError("Quantity must be 1–100.")
            c.execute("INSERT INTO carts VALUES(?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=excluded.quantity",(uid,dish_id,qty))
        result=cart(c,uid,p,validate=True)
        invalidate(c,uid)
        return result

def preview(uid):
    with db.connect(True) as c:
        result=cart(c,uid,validate=True)
        if not result.items: raise CommerceError("Cart is empty.")
        invalidate(c,uid)
        cid=secrets.token_urlsafe(24); expiry=time.time()+300
        c.execute("INSERT INTO confirmations(id,user_id,snapshot,expiry) VALUES(?,?,?,?)",(cid,uid,result.model_dump_json(),expiry))
        extra=result.requires_extra_confirmation
        return Preview(confirmation_id=cid,expires_at=now_iso(expiry),cart=result,requires_extra_confirmation=extra,
                       message="Get explicit user confirmation"+(" TWICE (total exceeds ₹2,000)." if extra else " before placing this order."))

def place(uid,confirmation_id,extra_confirmed=False):
    with db.connect(True) as c:
        row=c.execute("SELECT * FROM confirmations WHERE id=? AND user_id=?",(confirmation_id,uid)).fetchone()
        if not row or row["used"] or row["expiry"]<time.time(): raise CommerceError("Confirmation missing, expired, or already used. Preview again.")
        curr=cart(c,uid,validate=True)
        if row["snapshot"]!=curr.model_dump_json(): raise CommerceError("Cart changed. Preview again.")
        if curr.requires_extra_confirmation and not extra_confirmed: raise CommerceError("Order above ₹2,000 requires a second explicit confirmation.")
        oid=secrets.token_hex(8); created=time.time()
        c.execute("INSERT INTO orders(id,user_id,snapshot,created) VALUES(?,?,?,?)",(oid,uid,row["snapshot"],created))
        c.execute("UPDATE confirmations SET used=1 WHERE id=?",(confirmation_id,))
        c.execute("DELETE FROM carts WHERE user_id=?",(uid,)); c.execute("DELETE FROM cart_policy WHERE user_id=?",(uid,))
        return order_out(c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone())

def order_out(row):
    snap=Cart.model_validate_json(row["snapshot"])
    elapsed=time.time()-row["created"]; ix=min(int(elapsed//12),4)
    status="CANCELLED" if row["cancelled"] else STAGES[ix]
    return Order(order_id=row["id"],status=status,created_at=now_iso(row["created"]),items=snap.items,total=snap.total,
                 delivery_eta=snap.delivery_eta,timeline=STAGES[:ix+1]+(["CANCELLED"] if row["cancelled"] else []))

def track(uid,oid=None):
    with db.connect() as c:
        row=c.execute("SELECT * FROM orders WHERE user_id=? "+("AND id=?" if oid else "ORDER BY created DESC LIMIT 1"),(uid,oid) if oid else (uid,)).fetchone()
        if not row: raise CommerceError("Order not found.")
        return order_out(row)

def history(uid):
    with db.connect() as c: return [order_out(r) for r in c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created DESC LIMIT 20",(uid,))]

def cancel(uid,oid):
    with db.connect(True) as c:
        row=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(oid,uid)).fetchone()
        if not row: raise CommerceError("Order not found.")
        result=order_out(row)
        if result.status not in ("PLACED","ACCEPTED","CANCELLED"): raise CommerceError("Order can only be cancelled before preparation.")
        c.execute("UPDATE orders SET cancelled=1 WHERE id=? AND user_id=?",(oid,uid))
        return order_out(c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone())
