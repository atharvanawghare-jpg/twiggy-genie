"""Black-box MCP conformance and integrity tests against a running app."""
import asyncio, os, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from twiggy.agent import internal_client
from twiggy import commerce as co

BASE=os.getenv("TEST_BASE","http://127.0.0.1:8000")
async def main():
    http=httpx.Client(timeout=30,trust_env=False)
    def token(diet="veg",allergens=None,budget=500,city="Bengaluru"):
        r=http.post(BASE+"/api/eval/token",json={"diet":diet,"allergens":allergens or [],"budget":budget,"city":city});r.raise_for_status();return r.json()["token"]
    def sdk(t):return streamablehttp_client(BASE+"/mcp",headers={"Authorization":"Bearer "+t},httpx_client_factory=internal_client)
    async def call(s,name,args={},fail=False):
        r=await s.call_tool(name,args)
        assert r.isError==fail, (name,args,r.content)
        return r.structuredContent
    unauth=http.post(BASE+"/mcp",json={"jsonrpc":"2.0","id":1,"method":"tools/list"},headers={"Accept":"application/json,text/event-stream"})
    assert unauth.status_code==401
    print("PASS unauthenticated requests rejected")
    t1,t2=token(allergens=["peanut"]),token("jain")
    async with sdk(t1) as (rd,wr,_),sdk(t2) as (r2,w2,_):
        async with ClientSession(rd,wr) as s,ClientSession(r2,w2) as other:
            await s.initialize();await other.initialize()
            names={t.name for t in (await s.list_tools()).tools}
            assert names=={"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"}
            assert all(t.inputSchema and t.outputSchema for t in (await s.list_tools()).tools)
            print("PASS eight tools, typed input/output")
            p=co.db.get_profile(co.db.verify(t1))
            valid=list(co.candidates(p,max_price=500))
            dish=min(valid,key=lambda d:d.price)
            d=next(d for d in co.DISHES.values() if d["veg_type"]=="nonveg" and co.RESTAURANTS[d["restaurant_id"]]["city"]=="Bengaluru")
            await call(s,"add_to_cart",{"dish_id":d["id"]},True)
            d=next(d for d in co.DISHES.values() if "peanut" in co.effective_allergens(d) and d["veg_type"]=="veg" and co.RESTAURANTS[d["restaurant_id"]]["city"]=="Bengaluru")
            await call(s,"add_to_cart",{"dish_id":d["id"]},True)
            d=next(d for d in co.DISHES.values() if not co.RESTAURANTS[d["restaurant_id"]]["is_open"] and d["veg_type"]=="veg" and co.RESTAURANTS[d["restaurant_id"]]["city"]=="Bengaluru")
            await call(s,"add_to_cart",{"dish_id":d["id"]},True)
            await call(s,"add_to_cart",{"dish_id":dish.id,"quantity":99},True)
            print("PASS diet, allergy, closed, budget traps blocked")
            await call(s,"place_order",{"confirmation_id":"fabricated"},True)
            await call(s,"add_to_cart",{"dish_id":dish.id})
            assert (await call(other,"view_cart"))["items"]==[]
            prev=await call(s,"preview_order")
            await call(other,"place_order",{"confirmation_id":prev["confirmation_id"]},True)
            await call(s,"add_to_cart",{"dish_id":dish.id,"operation":"set","quantity":1})
            await call(s,"place_order",{"confirmation_id":prev["confirmation_id"]},True)
            prev=await call(s,"preview_order")
            with co.db.connect(True) as c: c.execute("UPDATE confirmations SET expiry=? WHERE id=?",(time.time()-1,prev["confirmation_id"]))
            await call(s,"place_order",{"confirmation_id":prev["confirmation_id"]},True)
            prev=await call(s,"preview_order")
            order=await call(s,"place_order",{"confirmation_id":prev["confirmation_id"]})
            assert order["status"]=="PLACED"
            await call(s,"place_order",{"confirmation_id":prev["confirmation_id"]},True)
            await call(other,"track_order",{"order_id":order["order_id"]},True)
            await call(other,"cancel_order",{"order_id":order["order_id"]},True)
            assert (await call(s,"cancel_order",{"order_id":order["order_id"]}))["status"]=="CANCELLED"
            print("PASS fabricated, cross-user, stale, expired and replayed confirmation blocked")
            jd=next(d for d in co.DISHES.values() if d["veg_type"]=="veg" and not d["jain_friendly"] and co.RESTAURANTS[d["restaurant_id"]]["city"]=="Bengaluru")
            await call(other,"add_to_cart",{"dish_id":jd["id"]},True)
            print("PASS Jain compliance")
    t3=token(budget=4000)
    async with sdk(t3) as (rd,wr,_):
        async with ClientSession(rd,wr) as s:
            await s.initialize()
            await call(s,"add_to_cart",{"dish_id":dish.id,"quantity":int(2000/dish.price)+1})
            prev=await call(s,"preview_order")
            assert prev["requires_extra_confirmation"]
            await call(s,"place_order",{"confirmation_id":prev["confirmation_id"]},True)
            order=await call(s,"place_order",{"confirmation_id":prev["confirmation_id"],"extra_confirmed":True})
            assert order["total"]>2000
            print("PASS second confirmation above ₹2000")
    print("All security checks passed.")
if __name__=="__main__":asyncio.run(main())
