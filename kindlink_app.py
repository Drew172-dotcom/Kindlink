# kindlink_app.py
import os, shutil, time, uuid
from typing import Optional, List
from datetime import datetime, timedelta

from fastapi import FastAPI, Request, Form, UploadFile, File
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from sqlalchemy import Column, String, Boolean, Integer, Float, Table, ForeignKey, create_engine
from sqlalchemy.orm import sessionmaker, relationship, declarative_base

from passlib.hash import bcrypt
import jwt

# --- CONFIG ---
SECRET = "ChangeMeToSomethingSecure"
ALGORITHM = "HS256"
ACCESS_EXPIRE_MINUTES = 30

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key=SECRET)

templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

engine = create_engine("sqlite:///kindlink.db", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

# --- Models ---
user_interest = Table(
    'user_interest', Base.metadata,
    Column('user_id', ForeignKey('users.id')),
    Column('interest', ForeignKey('interests.interest'))
)

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String, unique=True)
    password_hash = Column(String)
    alias = Column(String)
    age = Column(Integer)
    status = Column(String, default="available")
    blur_photo = Column(Boolean, default=True)
    anonymous = Column(Boolean, default=True)
    avatar_filename = Column(String, default="default.png")
    interests = relationship("Interest", secondary=user_interest, back_populates="users")
    dislikes = Column(String, default="")

class Interest(Base):
    __tablename__ = "interests"
    interest = Column(String, primary_key=True)
    users = relationship("User", secondary=user_interest, back_populates="interests")

class Message(Base):
    __tablename__ = "messages"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    sender_id = Column(String, ForeignKey("users.id"))
    receiver_id = Column(String)
    content = Column(String)
    timestamp = Column(Float, default=lambda: time.time())

Base.metadata.create_all(engine)

# --- Utilities ---
def create_token(user_id: str) -> str:
    payload = {"sub": user_id, "exp": datetime.utcnow() + timedelta(minutes=ACCESS_EXPIRE_MINUTES)}
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)

def verify_token(token: str) -> Optional[str]:
    try:
        decoded = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        return decoded["sub"]
    except Exception:
        return None

def get_user_from_session(request: Request):
    token = request.session.get("token")
    if not token:
        return None
    user_id = verify_token(token)
    db = SessionLocal()
    return db.query(User).filter_by(id=user_id).first()

def age_diff(a: int, b: int) -> int:
    return abs(a - b)


def get_jumpshot_recommendations(release_ms: int, cue_timing: str, shot_type: str):
    jumpshot_library = [
        {
            "name": "Quick Guard Creator",
            "base": "Curry-Style Quick Base",
            "releases": "Release 1: Kyrie • Release 2: Garland",
            "blend": "65/35",
            "ideal_range": (430, 520),
            "strengths": "Fast green window and high separation for small guards.",
        },
        {
            "name": "Balanced Wing Pro",
            "base": "Kobe-Style Wing Base",
            "releases": "Release 1: Tatum • Release 2: Booker",
            "blend": "55/45",
            "ideal_range": (520, 620),
            "strengths": "Stable timing cue with balanced contest resistance.",
        },
        {
            "name": "Smooth Big Tempo",
            "base": "Dirk-Style Stretch Base",
            "releases": "Release 1: Bosh • Release 2: Aldridge",
            "blend": "50/50",
            "ideal_range": (620, 760),
            "strengths": "Easy visual cue and forgiving timing on pop and fades.",
        },
        {
            "name": "Hybrid Shot Hunter",
            "base": "Paul George-Style Hybrid Base",
            "releases": "Release 1: Korver • Release 2: Durant",
            "blend": "40/60",
            "ideal_range": (500, 590),
            "strengths": "Strong for rhythm shooting and pull-up consistency.",
        },
    ]

    cue_adjustment = {
        "push": -20,
        "set-point": 0,
        "release": 20,
    }.get(cue_timing, 0)

    type_adjustment = {
        "spot-up": 10,
        "off-dribble": -10,
        "catch-and-shoot": 0,
    }.get(shot_type, 0)

    adjusted_release = release_ms + cue_adjustment + type_adjustment

    ranked = []
    for build in jumpshot_library:
        low, high = build["ideal_range"]
        midpoint = (low + high) / 2
        distance = abs(adjusted_release - midpoint)
        confidence = max(55, 100 - int(distance / 3))
        ranked.append({**build, "confidence": confidence, "distance": distance})

    ranked.sort(key=lambda item: item["distance"])
    return ranked[:3], adjusted_release

# --- Routes ---

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    user = get_user_from_session(request)
    return templates.TemplateResponse("home.html", {"request": request, "user": user})


@app.get("/jumpshot", response_class=HTMLResponse)
def jumpshot_page(request: Request):
    return templates.TemplateResponse(
        "jumpshot.html",
        {
            "request": request,
            "recommendations": [],
            "release_ms": 560,
            "cue_timing": "set-point",
            "shot_type": "catch-and-shoot",
            "adjusted_release": None,
        },
    )


@app.post("/jumpshot", response_class=HTMLResponse)
def jumpshot_recommend(
    request: Request,
    release_ms: int = Form(...),
    cue_timing: str = Form(...),
    shot_type: str = Form(...),
):
    recommendations, adjusted_release = get_jumpshot_recommendations(release_ms, cue_timing, shot_type)
    return templates.TemplateResponse(
        "jumpshot.html",
        {
            "request": request,
            "recommendations": recommendations,
            "release_ms": release_ms,
            "cue_timing": cue_timing,
            "shot_type": shot_type,
            "adjusted_release": adjusted_release,
        },
    )

@app.get("/signup")
def signup_page(request: Request):
    return templates.TemplateResponse("signup.html", {"request": request})

@app.post("/signup")
def signup_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    avatar: UploadFile = File(None)
):
    db = SessionLocal()
    if db.query(User).filter_by(username=username).first():
        return HTMLResponse("Username taken.", status_code=400)

    hashed = bcrypt.hash(password)
    filename = "default.png"

    if avatar and avatar.filename:
        ext = os.path.splitext(avatar.filename)[1]
        filename = f"{uuid.uuid4()}{ext}"
        with open(f"static/avatars/{filename}", "wb") as f:
            shutil.copyfileobj(avatar.file, f)

    user = User(username=username, password_hash=hashed, alias=username, avatar_filename=filename)
    db.add(user)
    db.commit()
    return RedirectResponse("/login", status_code=303)

@app.get("/login")
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    db = SessionLocal()
    user = db.query(User).filter_by(username=username).first()
    if not user or not bcrypt.verify(password, user.password_hash):
        return HTMLResponse("Invalid credentials", status_code=401)
    token = create_token(user.id)
    request.session["token"] = token
    return RedirectResponse("/survey", status_code=303)

@app.get("/survey")
def survey_form(request: Request):
    user = get_user_from_session(request)
    if not user:
        return RedirectResponse("/login", 303)
    return templates.TemplateResponse("survey.html", {"request": request, "user": user})

@app.post("/survey")
def survey_submit(request: Request, age: int = Form(...), interests: List[str] = Form(...)):
    db = SessionLocal()
    user = get_user_from_session(request)
    if not user:
        return RedirectResponse("/login", 303)
    user.age = age
    user.interests = [db.get(Interest, i) or Interest(interest=i) for i in interests]
    db.commit()
    return RedirectResponse("/matches", status_code=303)

@app.get("/matches")
def view_matches(request: Request):
    db = SessionLocal()
    user = get_user_from_session(request)
    if not user:
        return RedirectResponse("/login", 303)
    candidates = db.query(User).filter(User.id != user.id).all()
    results = []
    disliked = user.dislikes.split(",") if user.dislikes else []
    for u in candidates:
        if u.status != "available" or u.id in disliked:
            continue
        shared = set(i.interest for i in user.interests) & set(i.interest for i in u.interests)
        score = len(shared)*2 + (3 if age_diff(user.age, u.age) <= 3 else 1)
        results.append({"user": u, "shared": list(shared), "score": score})
    top = sorted(results, key=lambda x: x["score"], reverse=True)[:5]
    return templates.TemplateResponse("matches.html", {"request": request, "matches": top, "user": user})

@app.post("/like")
def like_user(request: Request, target_id: str = Form(...)):
    db = SessionLocal()
    user = get_user_from_session(request)
    if not user:
        return RedirectResponse("/login", 303)
    likeset = user.dislikes.split(",") if user.dislikes else []
    if target_id in likeset:
        likeset.remove(target_id)
    else:
        likeset.append(target_id)
    user.dislikes = ",".join(filter(None, likeset))
    db.commit()
    return RedirectResponse("/chat/" + target_id, 303)

@app.get("/chat/{peer_id}")
def chat_room(request: Request, peer_id: str):
    db = SessionLocal()
    user = get_user_from_session(request)
    if not user:
        return RedirectResponse("/login", 303)
    messages = db.query(Message).filter(
        ((Message.sender_id == user.id) & (Message.receiver_id == peer_id)) |
        ((Message.sender_id == peer_id) & (Message.receiver_id == user.id))
    ).order_by(Message.timestamp).all()
    peer = db.get(User, peer_id)
    return templates.TemplateResponse("chat.html", {"request": request, "messages": messages, "peer": peer, "user": user})

@app.post("/chat/{peer_id}")
def post_chat(request: Request, peer_id: str, content: str = Form(...)):
    db = SessionLocal()
    user = get_user_from_session(request)
    if not user:
        return RedirectResponse("/login", 303)
    m = Message(sender_id=user.id, receiver_id=peer_id, content=content)
    db.add(m)
    db.commit()
    return RedirectResponse(f"/chat/{peer_id}", 303)
