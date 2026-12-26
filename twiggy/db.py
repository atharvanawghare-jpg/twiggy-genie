import os, sqlite3, json, secrets, hashlib, hmac, time
from pathlib import Path
from contextlib import contextmanager
from .models import Profile

ROOT = Path(__file__).resolve().parents[1]
DB = os.getenv("TWIGGY_DB", str(ROOT / "runtime" / "twiggy.sqlite"))
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT, profile TEXT NOT NULL,
 created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
 digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expiry REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS carts (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 dish_id TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
 PRIMARY KEY (user_id,dish_id)
);
CREATE TABLE IF NOT EXISTS cart_policy (
 user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, policy TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS confirmations (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 snapshot TEXT NOT NULL, expiry REAL NOT NULL, used INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 snapshot TEXT NOT NULL, created REAL NOT NULL, cancelled INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS order_user ON orders(user_id);
CREATE TABLE IF NOT EXISTS agent_state (
 user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, state TEXT NOT NULL
);
"""
def init():
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.executescript(SCHEMA)

@contextmanager
def connect(write=False):
    c = sqlite3.connect(DB, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    try:
        if write: c.execute("BEGIN IMMEDIATE")
        yield c
        if write: c.commit()
    except Exception:
        if write: c.rollback()
        raise
    finally: c.close()

def new_token(c, user_id):
    token = secrets.token_urlsafe(32)
    c.execute("INSERT INTO tokens VALUES(?,?,?)",(digest(token),user_id,time.time()+7*86400))
    return token

def digest(token): return hashlib.sha256(token.encode()).hexdigest()

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()

def create_user(profile: Profile, email=None, password=None):
    uid = secrets.token_hex(16)
    with connect(True) as c:
        c.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,email,password_hash(password) if password else None,profile.model_dump_json(),time.time()))
        return uid,new_token(c,uid)

def login(email,password):
    with connect(True) as c:
        row=c.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
        if not row or not row["password_hash"] or not hmac.compare_digest(row["password_hash"],password_hash(password,row["password_hash"].split(":")[0])):
            return None
        return new_token(c,row["id"])

def verify(token):
    if not token or len(token)>200: return None
    with connect() as c:
        row=c.execute("SELECT user_id FROM tokens WHERE digest=? AND expiry>?",(digest(token),time.time())).fetchone()
        return row["user_id"] if row else None

def profile(c,uid):
    row=c.execute("SELECT profile FROM users WHERE id=?",(uid,)).fetchone()
    if not row: raise ValueError("User not found")
    return Profile.model_validate_json(row["profile"])

def get_profile(uid):
    with connect() as c: return profile(c,uid)

def update_profile(uid,p):
    with connect(True) as c:
        c.execute("UPDATE users SET profile=? WHERE id=?",(p.model_dump_json(),uid))
        c.execute("DELETE FROM carts WHERE user_id=?",(uid,))
        c.execute("DELETE FROM cart_policy WHERE user_id=?",(uid,))
        c.execute("DELETE FROM confirmations WHERE user_id=?",(uid,))
        c.execute("DELETE FROM agent_state WHERE user_id=?",(uid,))

def get_state(uid):
    with connect() as c:
        row=c.execute("SELECT state FROM agent_state WHERE user_id=?",(uid,)).fetchone()
        return json.loads(row["state"]) if row else {}

def save_state(uid,state):
    with connect(True) as c:
        c.execute("INSERT INTO agent_state VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state",(uid,json.dumps(state)))
