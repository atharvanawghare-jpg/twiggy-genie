import asyncio, json, os, re, sqlite3
from contextlib import asynccontextmanager
from collections import defaultdict
from dotenv import load_dotenv
load_dotenv()
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from . import db, commerce as co
from .models import Profile
from .mcp_server import mcp
from .agent import run_agent

@asynccontextmanager
async def lifespan(app):
    db.init()
    async with mcp.session_manager.run():
        yield

app=FastAPI(title="Twiggy Genie",version="1.0.0",lifespan=lifespan)
bearer=HTTPBearer(auto_error=False)
locks=defaultdict(asyncio.Lock)

def token_auth(creds: HTTPAuthorizationCredentials|None=Depends(bearer)):
    token=creds.credentials if creds else ""
    uid=db.verify(token)
    if not uid: raise HTTPException(401,"Invalid or expired bearer token",headers={"WWW-Authenticate":"Bearer"})
    return uid,token

@app.middleware("http")
async def boundary(request:Request,call_next):
    # No cookies, no cross-origin writes; only same-origin browser requests.
    origin=request.headers.get("origin")
    if origin:
        host=request.headers.get("host","")
        known={f"http://{host}",f"https://{host}",os.getenv("PUBLIC_BASE_URL","").rstrip("/")}
        if origin not in known: return JSONResponse({"detail":"Origin not allowed"},403)
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    if request.url.path.startswith("/api") or request.url.path=="/mcp": response.headers["Cache-Control"]="no-store"
    return response

@app.exception_handler(co.CommerceError)
async def commerce_error(request,exc): return JSONResponse({"detail":str(exc)},400)

class Credentials(BaseModel):
    email:str=Field(min_length=3,max_length=254)
    password:str=Field(min_length=8,max_length=128)

class Signup(Credentials):
    profile:Profile=Field(default_factory=Profile)

class ChatRequest(BaseModel):
    message:str=Field(min_length=1,max_length=1500)

@app.get("/health")
def health(): return {"status":"ok","restaurants":len(co.RESTAURANTS),"dishes":len(co.DISHES)}

@app.post("/api/eval/token")
def eval_token(profile:Profile):
    if os.getenv("ENABLE_EVAL_TOKEN","true").lower()!="true": raise HTTPException(404)
    _,token=db.create_user(profile)
    return {"token":token}

@app.post("/api/signup")
def signup(body:Signup):
    email=body.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email): raise HTTPException(422,"Invalid email")
    try: _,token=db.create_user(body.profile,email,body.password)
    except sqlite3.IntegrityError: raise HTTPException(409,"Email already registered")
    return {"token":token}

@app.post("/api/login")
def login(body:Credentials):
    token=db.login(body.email.strip().lower(),body.password)
    if not token: raise HTTPException(401,"Invalid login")
    return {"token":token}

@app.post("/api/logout")
def logout(auth=Depends(token_auth)):
    with db.connect(True) as c: c.execute("DELETE FROM tokens WHERE digest=?",(db.digest(auth[1]),))
    return {"ok":True}

@app.get("/api/profile")
def profile(auth=Depends(token_auth)): return db.get_profile(auth[0])

@app.put("/api/profile")
def profile_update(body:Profile,auth=Depends(token_auth)):
    db.update_profile(auth[0],body)
    return body

@app.get("/api/restaurants")
def restaurants(city:str|None=None,cuisine:str|None=None,query:str|None=None,max_price:int|None=None,
                min_rating:float|None=None,max_eta:int|None=None,auth=Depends(token_auth)):
    return co.search(auth[0],city=city,cuisine=cuisine,query=query,max_price=max_price,min_rating=min_rating,max_eta=max_eta)

@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id:str,auth=Depends(token_auth)): return co.menu(auth[0],restaurant_id)

@app.get("/api/cart")
def cart(auth=Depends(token_auth)): return co.view(auth[0])

@app.get("/api/orders")
def orders(auth=Depends(token_auth)): return co.history(auth[0])

@app.get("/api/orders/{order_id}")
def order(order_id:str,auth=Depends(token_auth)): return co.track(auth[0],order_id)

@app.post("/api/chat")
async def chat(body:ChatRequest,auth=Depends(token_auth)):
    uid,token=auth
    queue=asyncio.Queue()
    async def emit(event): await queue.put(event)
    async def worker():
        try:
            async with locks[uid]:
                await run_agent(uid,token,body.message,emit)
        except Exception:
            await emit({"type":"done","reply":"The ordering service is temporarily unavailable. No further action was taken. Check your cart and orders before retrying.","kind":"error","tool_calls":0})
        finally: await queue.put(None)
    async def events():
        task=asyncio.create_task(worker())
        try:
            while True:
                event=await queue.get()
                if event is None: break
                yield "data: "+json.dumps(event,ensure_ascii=False)+"\n\n"
        finally:
            if not task.done(): task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    return StreamingResponse(events(),media_type="text/event-stream",headers={"X-Accel-Buffering":"no"})

@app.get("/api/orders/{order_id}/events")
async def order_events(order_id:str,auth=Depends(token_auth)):
    co.track(auth[0],order_id)
    async def events():
        old=None
        for _ in range(90):
            order=co.track(auth[0],order_id)
            if order.status!=old:
                yield "data: "+order.model_dump_json()+"\n\n";old=order.status
            if old in ("DELIVERED","CANCELLED"):break
            await asyncio.sleep(2)
    return StreamingResponse(events(),media_type="text/event-stream")

@app.get("/")
def homepage(): return FileResponse(db.ROOT/"web/index.html")

@app.get("/app.js")
def js(): return FileResponse(db.ROOT/"web/app.js",media_type="application/javascript")

@app.get("/styles.css")
def css(): return FileResponse(db.ROOT/"web/styles.css",media_type="text/css")

app.mount("/",mcp.streamable_http_app())
