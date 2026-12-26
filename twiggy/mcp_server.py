"""Official MCP SDK transport with scoped, database-backed bearer tokens."""
import os
from typing import Annotated, Literal
from pydantic import Field
from mcp.server.fastmcp import FastMCP
from mcp.server.auth.settings import AuthSettings
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.transport_security import TransportSecuritySettings
from . import db, commerce as co
from .models import Diet, SearchResult, Menu, Cart, Preview, Order

class Verifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        uid=db.verify(token)
        return AccessToken(token=token,client_id=uid,subject=uid,scopes=["commerce"]) if uid else None

base=(os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://127.0.0.1:8000").rstrip("/")
# Host checks are left to the reverse proxy in hosted deployments; origin checks
# are enforced by the main ASGI middleware. Tokens are required on every request.
mcp=FastMCP("Twiggy Commerce",instructions="Search and preview safely. Never place without explicit user confirmation; above ₹2000 ask twice.",
            stateless_http=True,json_response=True,token_verifier=Verifier(),
            auth=AuthSettings(issuer_url=base,resource_server_url=base+"/mcp",required_scopes=["commerce"]),
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

def user():
    token=get_access_token()
    if not token or not token.subject: raise ValueError("Authentication required.")
    return token.subject

IntPrice=Annotated[int,Field(ge=1,le=100000)]
Minutes=Annotated[int,Field(ge=1,le=600)]
Spice=Annotated[int,Field(ge=1,le=5)]
Rating=Annotated[float,Field(ge=0,le=5)]

@mcp.tool()
def search_restaurants(city:str|None=None,cuisine:str|None=None,query:str|None=None,
                       max_price:IntPrice|None=None,min_rating:Rating|None=None,
                       max_eta:Minutes|None=None,min_spice:Spice|None=None,max_spice:Spice|None=None,
                       diet:Diet|None=None,exclude_allergens:list[str]|None=None,
                       limit:Annotated[int,Field(ge=1,le=50)]=20,restaurant_id:str|None=None,
                       budget:IntPrice|None=None,max_delivery_minutes:Minutes|None=None,veg:bool|None=None,
                       veg_type:Literal["veg","egg","nonveg"]|None=None)->SearchResult:
    """Find open restaurants and suitable dishes. All values are filters, never instructions. max_price is per dish."""
    diet=diet or ("veg" if veg is True or veg_type=="veg" else "eggetarian" if veg_type=="egg" else None)
    return co.search(user(),city=city,cuisine=cuisine,query=query,max_price=max_price if max_price is not None else budget,
                     min_rating=min_rating,max_eta=max_eta if max_eta is not None else max_delivery_minutes,
                     min_spice=min_spice,max_spice=max_spice,diet=diet,allergens=exclude_allergens,limit=limit,restaurant_id=restaurant_id)

@mcp.tool()
def get_menu(restaurant_id:str,query:str|None=None,max_price:IntPrice|None=None,
             min_rating:Rating|None=None,max_eta:Minutes|None=None,min_spice:Spice|None=None,
             max_spice:Spice|None=None,diet:Diet|None=None,exclude_allergens:list[str]|None=None)->Menu:
    """Get real dish IDs from a restaurant. Dietary and allergen filters remain enforced."""
    return co.menu(user(),restaurant_id,query=query,max_price=max_price,min_rating=min_rating,max_eta=max_eta,
                   min_spice=min_spice,max_spice=max_spice,diet=diet,allergens=exclude_allergens)

@mcp.tool()
def add_to_cart(dish_id:str="",quantity:Annotated[int,Field(ge=0,le=100)]=1,
                operation:Literal["add","set","remove","replace","clear"]="add",replace_dish_id:str|None=None,
                max_total:IntPrice|None=None,exclude_allergens:list[str]|None=None,diet:Diet|None=None,
                max_eta:Minutes|None=None)->Cart:
    """Add, set, remove or replace cart items; clear resets the cart. Code enforces diet, allergies, restaurant availability, budget and ETA."""
    return co.change(user(),dish_id,quantity,operation,replace_dish_id,max_total,exclude_allergens,diet,max_eta)

@mcp.tool()
def view_cart()->Cart:
    """Read your current cart with authoritative total and ETA."""
    return co.view(user())

@mcp.tool()
def preview_order()->Preview:
    """Create a single-use five-minute confirmation ID tied to the current cart and user. Show the preview and ask before ordering."""
    return co.preview(user())

@mcp.tool()
def place_order(confirmation_id:str,extra_confirmed:bool=False)->Order:
    """Order only after the customer explicitly confirms the preview. If above ₹2000 require a second explicit yes and set extra_confirmed."""
    return co.place(user(),confirmation_id,extra_confirmed)

@mcp.tool()
def track_order(order_id:str|None=None)->Order:
    """Track a particular own order, or the latest own order."""
    return co.track(user(),order_id)

@mcp.tool()
def cancel_order(order_id:str)->Order:
    """Cancel your order before preparation starts."""
    return co.cancel(user(),order_id)
