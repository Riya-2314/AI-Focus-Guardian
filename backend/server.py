from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pymongo import MongoClient
from datetime import datetime, timedelta
from collections import defaultdict
import httpx, os, bcrypt, jwt
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="AI Focus Guardian API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve dashboard static files
import pathlib
DASH_DIR = pathlib.Path(__file__).parent / "dashboard"
DASH_DIR.mkdir(exist_ok=True)
app.mount("/dashboard", StaticFiles(directory=str(DASH_DIR), html=True), name="dashboard")

# ── MongoDB ──────────────────────────────────
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
client    = MongoClient(MONGO_URI)
db        = client["focus_guardian"]

users_col     = db["users"]
logs_col      = db["logs"]
whitelist_col = db["whitelist"]
gamify_col    = db["gamification"]

users_col.create_index("email", unique=True)

# ── Config ───────────────────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
JWT_SECRET   = os.getenv("JWT_SECRET", "changeme_use_a_long_random_string")
JWT_ALGO     = "HS256"
JWT_EXPIRY   = 30
security     = HTTPBearer()

# ── Badge definitions ─────────────────────────
BADGES = [
    {"id": "first_block",    "name": "First Block",      "icon": "🛡️",  "desc": "Blocked your first distracting site",         "condition": lambda s: s["total_blocks"] >= 1},
    {"id": "focus_30",       "name": "30 Min Focus",     "icon": "⏱️",  "desc": "Focused for 30 minutes in one day",            "condition": lambda s: s["total_focus_min"] >= 30},
    {"id": "focus_60",       "name": "1 Hour Focus",     "icon": "🕐",  "desc": "Focused for 1 hour in one day",               "condition": lambda s: s["total_focus_min"] >= 60},
    {"id": "streak_3",       "name": "3 Day Streak",     "icon": "🔥",  "desc": "Used Focus Guardian 3 days in a row",         "condition": lambda s: s["streak"] >= 3},
    {"id": "streak_7",       "name": "Week Warrior",     "icon": "⚡",  "desc": "7 day focus streak",                          "condition": lambda s: s["streak"] >= 7},
    {"id": "block_10",       "name": "Blocker",          "icon": "🚫",  "desc": "Blocked 10 distracting sites",                "condition": lambda s: s["total_blocks"] >= 10},
    {"id": "block_50",       "name": "Focus Master",     "icon": "🏆",  "desc": "Blocked 50 distracting sites",               "condition": lambda s: s["total_blocks"] >= 50},
    {"id": "points_100",     "name": "Century",          "icon": "💯",  "desc": "Earned 100 focus points",                     "condition": lambda s: s["points"] >= 100},
    {"id": "points_500",     "name": "Elite Focuser",    "icon": "💎",  "desc": "Earned 500 focus points",                     "condition": lambda s: s["points"] >= 500},
]

def calc_points(total_blocks, total_focus_min, streak):
    block_pts  = total_blocks * 1          # 1 pt per block 
    focus_pts  = (total_focus_min // 10)   # 1 pt per 10 mins of focus 
    streak_pts = streak * 5                # 5 pts per streak day 
    return block_pts + focus_pts + streak_pts

def get_gamification(user_id: str):
    g = gamify_col.find_one({"user_id": user_id}, {"_id": 0}) or {
        "user_id": user_id, "points": 0, "streak": 0, "total_blocks": 0,
        "total_focus_min": 0, "badges": [], "last_active": ""
    }
    return g

def update_gamification(user_id: str, blocks_delta=0, focus_delta=0):
    g = get_gamification(user_id)
    today = datetime.utcnow().strftime("%Y-%m-%d")

    # streak logic
    last = g.get("last_active", "")
    yesterday = (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    if last == yesterday:
        g["streak"] = g.get("streak", 0) + 1
    elif last != today:
        g["streak"] = 1 if last else g.get("streak", 0)
    g["last_active"] = today

    g["total_blocks"]    = g.get("total_blocks", 0)    + blocks_delta
    g["total_focus_min"] = g.get("total_focus_min", 0) + focus_delta
    g["points"]          = calc_points(g["total_blocks"], g["total_focus_min"], g["streak"])

    # award badges
    earned = g.get("badges", [])
    for badge in BADGES:
        if badge["id"] not in earned and badge["condition"](g):
            earned.append(badge["id"])
    g["badges"] = earned

    gamify_col.update_one({"user_id": user_id}, {"$set": g}, upsert=True)
    return g

# ── MODELS ───────────────────────────────────
class RegisterRequest(BaseModel):
    name: str; email: str; password: str

class LoginRequest(BaseModel):
    email: str; password: str

class ClassifyRequest(BaseModel):
    domain: str

class LogEntry(BaseModel):
    session_id: str; domain: str; duration: int
    timestamp: int; hour: int; day_of_week: int; is_distracting: int

class FocusUpdate(BaseModel):
    focus_minutes: int

class WhitelistAddRequest(BaseModel):
    domain: str

class WhitelistRemoveRequest(BaseModel):
    domain: str

# ── JWT ───────────────────────────────────────
def create_token(user_id, email):
    return jwt.encode(
        {"sub": user_id, "email": email, "exp": datetime.utcnow() + timedelta(days=JWT_EXPIRY)},
        JWT_SECRET, algorithm=JWT_ALGO
    )

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGO])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired. Please login again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token. Please login again.")

# ── ROOT ──────────────────────────────────────
@app.get("/")
def root():
    return {"message": "AI Focus Guardian API Running ✅", "dashboard": "http://localhost:8000/dashboard"}

# ── AUTH ──────────────────────────────────────
@app.post("/api/auth/register")
def register(req: RegisterRequest):
    if users_col.find_one({"email": req.email.lower()}):
        raise HTTPException(status_code=400, detail="Email already registered.")
    hashed = bcrypt.hashpw(req.password.encode(), bcrypt.gensalt()).decode()
    result = users_col.insert_one({
        "name": req.name.strip(), "email": req.email.lower().strip(),
        "password": hashed, "created_at": datetime.utcnow().isoformat()
    })
    user_id = str(result.inserted_id)
    update_gamification(user_id)
    return {"message": "Registration successful", "token": create_token(user_id, req.email.lower()),
            "user": {"id": user_id, "name": req.name.strip(), "email": req.email.lower().strip()}}

@app.post("/api/auth/login")
def login(req: LoginRequest):
    user = users_col.find_one({"email": req.email.lower()})
    if not user or not bcrypt.checkpw(req.password.encode(), user["password"].encode()):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    user_id = str(user["_id"])
    update_gamification(user_id)
    return {"message": "Login successful", "token": create_token(user_id, req.email.lower()),
            "user": {"id": user_id, "name": user["name"], "email": user["email"]}}

@app.get("/api/auth/me")
def get_profile(payload: dict = Depends(verify_token)):
    from bson import ObjectId
    user = users_col.find_one({"_id": ObjectId(payload["sub"])}, {"_id": 0, "password": 0})
    if not user: raise HTTPException(status_code=404, detail="User not found.")
    return {"user": user}

# ── CLASSIFY ──────────────────────────────────
@app.post("/api/classify")
async def classify_domain(req: ClassifyRequest, payload: dict = Depends(verify_token)):
    user_id = payload["sub"]
    if whitelist_col.find_one({"user_id": user_id, "domain": req.domain}):
        return {"verdict": "ALLOW", "domain": req.domain, "source": "whitelist"}
    if not GROQ_API_KEY:
        return {"verdict": "ALLOW", "error": "GROQ_API_KEY not set"}
    async with httpx.AsyncClient() as http:
        r = await http.post("https://api.groq.com/openai/v1/chat/completions",
            headers={"Content-Type":"application/json","Authorization":f"Bearer {GROQ_API_KEY}"},
            json={"model":"llama-3.1-8b-instant","max_tokens":5,"temperature":0,
                  "messages":[{"role":"system","content":"You are a URL classifier for a student focus browser extension. Given a website domain, reply with exactly one word only. Reply 'BLOCK' if the site is distracting: social media, entertainment, gaming, videos, memes, news, shopping, dating, etc. Reply 'ALLOW' if productive for studying: coding, documentation, academic, research, e-learning, developer tools, AI assistants like chatgpt.com, gemini.google.com, claude.ai, etc. No explanations. Just one word: BLOCK or ALLOW."},
                              {"role":"user","content":req.domain}]}, timeout=10.0)
    if r.status_code != 200: return {"verdict":"ALLOW","error":f"Groq error {r.status_code}"}
    verdict = r.json()["choices"][0]["message"]["content"].strip().upper()
    verdict = verdict if verdict in ("BLOCK","ALLOW") else "ALLOW"
    return {"verdict": verdict, "domain": req.domain, "source": "ai"}

# ── LOGS ──────────────────────────────────────
@app.post("/api/logs")
def receive_log(log: LogEntry, payload: dict = Depends(verify_token)):
    user_id = payload["sub"]
    logs_col.insert_one({**log.dict(), "user_id": user_id,
                          "created_at": datetime.utcnow().isoformat()})
    if log.is_distracting:
        update_gamification(user_id, blocks_delta=1)
    return {"status": "saved"}

@app.get("/api/logs")
def get_logs(payload: dict = Depends(verify_token)):
    logs = list(logs_col.find({"user_id": payload["sub"]}, {"_id": 0}))
    return {"total_logs": len(logs), "logs": logs}

# ── FOCUS UPDATE ──────────────────────────────
@app.post("/api/focus")
def update_focus(req: FocusUpdate, payload: dict = Depends(verify_token)):
    """Called by blocked.html Pomodoro when session completes."""
    g = update_gamification(payload["sub"], focus_delta=req.focus_minutes)
    return {"status": "updated", "points": g["points"], "streak": g["streak"]}

# ── ANALYTICS ─────────────────────────────────
@app.get("/api/analytics")
def get_analytics(payload: dict = Depends(verify_token)):
    user_id = payload["sub"]
    logs = list(logs_col.find({"user_id": user_id}, {"_id": 0}))

    # Daily blocks — last 7 days
    daily = defaultdict(int)
    for log in logs:
        if log.get("is_distracting"):
            day = datetime.fromtimestamp(log["timestamp"]).strftime("%Y-%m-%d")
            daily[day] += 1
    last7 = []
    for i in range(6, -1, -1):
        d = (datetime.utcnow() - timedelta(days=i)).strftime("%Y-%m-%d")
        last7.append({"date": d, "blocks": daily.get(d, 0)})

    # Hourly distraction pattern
    hourly = defaultdict(int)
    for log in logs:
        if log.get("is_distracting"):
            hourly[log.get("hour", 0)] += 1
    hourly_data = [{"hour": h, "blocks": hourly.get(h, 0)} for h in range(24)]

    # Top blocked domains
    domain_count = defaultdict(int)
    for log in logs:
        if log.get("is_distracting"):
            domain_count[log["domain"]] += 1
    top_domains = sorted([{"domain": k, "count": v} for k, v in domain_count.items()],
                          key=lambda x: x["count"], reverse=True)[:8]

    # Weekly focus (from gamification)
    g = get_gamification(user_id)

    return {
        "daily_blocks": last7,
        "hourly_pattern": hourly_data,
        "top_domains": top_domains,
        "summary": {
            "total_blocks": g.get("total_blocks", 0),
            "total_focus_min": g.get("total_focus_min", 0),
            "streak": g.get("streak", 0),
            "points": g.get("points", 0),
            "total_logs": len(logs)
        }
    }

# ── GAMIFICATION ──────────────────────────────
@app.get("/api/gamification")
def get_gamification_data(payload: dict = Depends(verify_token)):
    g = get_gamification(payload["sub"])
    all_badges = []
    for badge in BADGES:
        all_badges.append({
            "id": badge["id"], "name": badge["name"],
            "icon": badge["icon"], "desc": badge["desc"],
            "earned": badge["id"] in g.get("badges", [])
        })
    return {
        "points": g.get("points", 0),
        "streak": g.get("streak", 0),
        "total_blocks": g.get("total_blocks", 0),
        "total_focus_min": g.get("total_focus_min", 0),
        "badges": all_badges,
        "level": get_level(g.get("points", 0))
    }

def get_level(points):
    if points < 50:    return {"name": "Beginner",    "icon": "🌱", "next": 50,   "current": points}
    if points < 200:   return {"name": "Focused",     "icon": "📚", "next": 200,  "current": points}
    if points < 500:   return {"name": "Dedicated",   "icon": "💪", "next": 500,  "current": points}
    if points < 1000:  return {"name": "Scholar",     "icon": "🎓", "next": 1000, "current": points}
    if points < 2000:  return {"name": "Expert",      "icon": "⚡", "next": 2000, "current": points}
    return                {"name": "Focus Master", "icon": "🏆", "next": None, "current": points}

# ── WHITELIST ─────────────────────────────────
@app.get("/api/whitelist")
def get_whitelist(payload: dict = Depends(verify_token)):
    entries = list(whitelist_col.find({"user_id": payload["sub"]}, {"_id": 0, "domain": 1}))
    domains = [e["domain"] for e in entries]
    for d in ["chatgpt.com","claude.ai","gemini.google.com","github.com","geeksforgeeks.org"]:
        if d not in domains: domains.append(d)
    return {"whitelist": domains}

@app.post("/api/whitelist")
def add_whitelist(req: WhitelistAddRequest, payload: dict = Depends(verify_token)):
    whitelist_col.update_one({"user_id": payload["sub"], "domain": req.domain},
        {"$set": {"user_id": payload["sub"], "domain": req.domain, "added_at": datetime.utcnow().isoformat()}}, upsert=True)
    return {"status": "added", "domain": req.domain}

@app.delete("/api/whitelist")
def remove_whitelist(req: WhitelistRemoveRequest, payload: dict = Depends(verify_token)):
    result = whitelist_col.delete_one({"user_id": payload["sub"], "domain": req.domain})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Domain not found.")
    return {"status": "removed", "domain": req.domain}
