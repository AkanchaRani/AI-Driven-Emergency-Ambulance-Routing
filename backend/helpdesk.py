"""Role-filtered help, private tickets, and a privacy-preserving Gemini gateway."""
from datetime import datetime, timezone
import logging
import os
from collections import deque
from threading import Lock
from time import monotonic
import re
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
import httpx
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import auth, operations, public_portal, store
from .project_knowledge import GUIDES, SOURCES, FOLLOW_STEPS

logger = logging.getLogger("uvicorn.error")
router = APIRouter(prefix="/api/help")
ADMINS = {"administrator", "super_admin"}
ARTICLES = [
    ("start", "Getting Started", "How do I use my dashboard?",
     "Choose a workspace city, then open a section using the sidebar. Ambulance personnel see missions assigned to their unit. Use Incident history to open an available dispatch.",
     "City select karein aur sidebar se section kholein. Ambulance personnel ko apni unit ke assignments dikhte hain. Incident history se dispatch kholein.",
     ("dashboard", "start", "navigate", "शुरू", "kaise use", "sidebar"), None),
    ("dispatch", "Emergency Dispatch", "How do I create an incident or assign an ambulance?",
     "Open New incident, select a city and demo location, fill in the incident details, and choose Analyze incident. Review the suggested ambulance and hospital, then confirm the dispatch yourself.",
     "New incident kholein, city aur demo location chunein, details bharein aur Analyze incident karein. Ambulance aur hospital review karke khud dispatch confirm karein.",
     ("incident", "ambulance", "assign", "dispatch", "घटना", "एम्बुलेंस", "bhej"), {"dispatcher"}),
    ("maps", "Maps and Tracking", "What does ETA mean?",
     "ETA estimates remaining travel time for the current leg. Street geometry may come from OSRM. Position advances and traffic changes are simulated. Use the operations map to review the active route.",
     "ETA current route leg ka anumanit travel time hai. OSRM street route de sakta hai. Position aur traffic updates simulated hain.",
     ("eta", "map", "track", "route", "traffic", "समय", "नक्शा", "rasta"), None),
    ("fleet", "Fleet Management", "Where do I manage ambulances and hospitals?",
     "Select the workspace city. Open Ambulance fleet or Hospitals to review availability. Administrators can edit resources there. Finish active dispatches before editing reserved units.",
     "Workspace city chunein. Ambulance fleet aur Hospitals mein availability dekhein. Administrator wahan resources edit kar sakte hain.",
     ("fleet", "inventory", "beds", "hospital", "अस्पताल", "bed"), ADMINS | {"dispatcher"}),
    ("security", "Account Security", "Why is my account awaiting approval?",
     "An administrator reviews registrations in User Management → Pending Approvals. After approval, sign in with your original credentials. Change your password in Profile and settings.",
     "Registration ko administrator User Management → Pending Approvals mein review karta hai. Approval ke baad apne original credentials se login karein.",
     ("password", "approval", "login", "account", "security", "पासवर्ड", "khata"), None),
    ("troubleshoot", "Troubleshooting", "What should I do when a dispatch or map fails?",
     "Refresh the workspace and check session status. If resources changed, analyze the incident again. If street tiles are unavailable, use the simulation map. Submit a support ticket if the problem persists.",
     "Workspace refresh karein aur session check karein. Resource change hua ho to incident dobara analyze karein. Street map na chale to simulation map use karein ya ticket bhejein.",
     ("error", "fail", "trouble", "problem", "त्रुटि", "dikkat", "nahi"), None),
]


def guides_for(user):
    return [a for a in ARTICLES if a[6] is None or user["role"] in a[6]]


@router.get("/articles")
def articles(user: Annotated[dict, Depends(auth.staff)], q: str = ""):
    terms = q[:120].casefold().split()
    return [{"id": a[0], "category": a[1], "question": a[2], "answer": a[3]} for a in guides_for(user)
            if all(re.search(r"(?<!\w)" + re.escape(term), " ".join((*a[1:5], *a[5])).casefold())
                   for term in terms)]


def initialize():
    with store.connection() as (conn, _):
        conn.execute("CREATE TABLE IF NOT EXISTS support_tickets (id TEXT PRIMARY KEY, owner TEXT NOT NULL "
                     "REFERENCES accounts(username), category TEXT NOT NULL, subject TEXT NOT NULL, "
                     "description TEXT NOT NULL, status TEXT NOT NULL, reply TEXT NOT NULL, "
                     "updated_at TEXT NOT NULL, responder TEXT)")


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["Dispatch", "Maps and tracking", "Account", "Technical", "Other"]
    subject: Text = Field(max_length=120)
    description: Text = Field(max_length=2000)


class TicketReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["Open", "In progress", "Resolved"]
    reply: Text = Field(max_length=2000)


def now():
    return datetime.now(timezone.utc).isoformat()


@router.post("/tickets", status_code=201)
def ticket(payload: Ticket, user: Annotated[dict, Depends(auth.staff)]):
    key = uuid4().hex
    with store.connection() as (conn, p):
        marks = ", ".join([p] * 9)
        conn.execute(f"INSERT INTO support_tickets VALUES ({marks})",
                     (key, user["username"], payload.category, payload.subject, payload.description,
                      "Open", "", now(), None))
    return {"id": key, "status": "Open"}


@router.get("/tickets")
def tickets(user: Annotated[dict, Depends(auth.staff)]):
    fields = ("id", "owner", "category", "subject", "description", "status", "reply", "updated_at", "responder")
    with store.connection() as (conn, p):
        where, args = ("", ()) if user["role"] in ADMINS else (f"WHERE owner = {p}", (user["username"],))
        rows = conn.execute(f"SELECT {', '.join(fields)} FROM support_tickets {where} "
                            "ORDER BY updated_at DESC, id DESC", args).fetchall()
    return [dict(zip(fields, row)) for row in rows]


@router.patch("/tickets/{ticket_id}", status_code=204)
def reply(ticket_id: str, payload: TicketReply, user: Annotated[dict, Depends(auth.administrator)]):
    with store.connection() as (conn, p):
        result = conn.execute(f"UPDATE support_tickets SET status={p}, reply={p}, responder={p}, updated_at={p} WHERE id={p}",
                              (payload.status, payload.reply, user["username"], now(), ticket_id))
        if result.rowcount != 1:
            raise HTTPException(404, "Ticket not found.")


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Text = Field(max_length=500)
    incident_id: str | None = Field(default=None, pattern=r"^INC-[0-9A-F]{6}$")
    topic: str | None = Field(default=None, pattern=r"^[a-z-]{1,24}$")
    language: Literal["auto", "en", "hi"] = "auto"
    turn: int | None = Field(default=None, ge=0, le=3)
    previous_language: Literal["en", "hi"] | None = None
    context_incident_id: str | None = Field(default=None, pattern=r"^INC-[0-9A-F]{6}$")

    context_report_id: str | None = Field(default=None, pattern=r"^REP-[0-9A-F]{16}$")


def incident_explanation(incident_id, user, hindi, follow=False, recommendation=False):
    if user["role"] == "public":
        raise HTTPException(404, "Incident not found.")
    mission = next((m for m in operations.visible_missions(store.read()[1], user) if m["id"] == incident_id), None)
    if not mission:
        raise HTTPException(404, "Incident not found.")
    if recommendation:
        rules = {guide[0]: guide for guide in GUIDES}
        language_index = 4 if hindi else 3
        # Only offer verified project criteria, never reconstruct a past ranking.
        summary = ("Is incident ki original ranking aur operator ka reason available nahi hai."
                   if hindi else "The original rankings and the operator’s selection reasons are unavailable for this incident.")
        return " ".join((summary, rules["unit-choice"][language_index], rules["hospital-choice"][language_index]))
    if follow:
        status = mission["status"]
        steps = {
            "En route to scene": ("The simulated unit is heading to the scene. After pickup, tracking switches to the hospital leg.",
                                  "Unit scene ki taraf ja rahi hai. Pickup ke baad hospital leg ka status dikhega."),
            "En route to hospital": ("The hospital leg is active. The incident closes after the simulated hospital arrival.",
                                     "Hospital leg active hai. Simulated hospital arrival ke baad dispatch band ho jayega."),
        }
        options = steps.get(status, ("The simulated dispatch is closed. Its status stays in Incident history.",
                                     "Simulated dispatch band hai. Status Incident history mein milega."))
        return options[int(hindi)]
    leg = mission["leg"]
    eta = leg["eta"]
    if hindi:
        return f"Simulated incident {incident_id}: {mission['status']}. Current leg ETA {eta} min hai. Route source: {leg['source']}."
    return f"Simulated incident {incident_id}: {mission['status']}. Current leg ETA is {eta} minutes. Route source: {leg['source']}."


def gemini(article, role, hindi, guidance=None, previous=None, devanagari=False):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None, "disabled"
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
        return None, "unavailable"
    # The canonical article is the only source of content. Never forward a user's
    # text, history, identity, ticket, address, or any values from an incident.
    language = "Hindi in Devanagari" if devanagari else "Hinglish in Latin script" if hindi else "English"
    text = (f"Explain this PulseRoute help topic for the {role} role in "
            f"{language}. "
            "Use only the supplied instructions. Explain the simulation UI only, without medical or dispatch decisions. "
            f"Return concise plain text. Topic: {article[2]} Instructions: {article[3]} "
            f"Current facts: {guidance or article[3]} Previously explained: {previous or 'none'}. "
            "Focus on the current facts. Keep exact UI labels. Do not infer availability, times, locations or medical advice. Say when a fact is unavailable.")
    try:
        response = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key},
                              json={"contents": [{"parts": [{"text": text}]}],
                                    "generationConfig": {"maxOutputTokens": 700}},
                              timeout=httpx.Timeout(8.0, connect=3.0))
        logger.info("Gemini API response: HTTP %d", response.status_code)
        if response.status_code in (401, 403):
            return None, 'invalid_key'
        if response.status_code == 400 and any(
                isinstance(detail, dict) and detail.get("reason") == "API_KEY_INVALID"
                for detail in response.json().get("error", {}).get("details", [])):
            return None, "invalid_key"
        if response.status_code == 429:
            return None, "rate_limited"
        response.raise_for_status()
        parts = response.json()["candidates"][0]["content"]["parts"]
        answer = "\n".join(p["text"] for p in parts if isinstance(p.get("text"), str) and not p.get("thought")).strip()
        return (answer[:2400], None) if answer else (None, "unavailable")
    except httpx.TimeoutException:
        logger.warning("Gemini request timed out")
        return None, "timeout"
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        logger.warning("Gemini request failed (%s)", type(exc).__name__)
        return None, "unavailable"


FOLLOW_UP = re.compile(
    r"\b(and then|then what|what next|what is next|next step|explain more|tell me more|more detail|"
    r"can you elaborate|after that|what happens next|aur batao|aur samjhao|phir kya|fir kya|uske baad|aage kya|detail mein)\b"
    r"|और बताओ|और समझाओ|फिर क्या|आगे क्या|उसके बाद|विस्तार"
)
DETAILS = {
    "start": (
        ("Next, choose a city to load its simulated fleet and hospitals. Open Incident history to revisit a dispatch.",
         "Ab city chunein. Uski simulated fleet aur hospitals dikhenge. Purana dispatch dekhne ke liye Incident history kholein."),
        ("When switching cities, start a fresh recommendation. The displayed resources and road network belong to that city.",
         "City badalne ke baad nayi recommendation banayein. Map aur resources us city ke hain."),
    ),
    "dispatch": (
        ("After entering the incident, click Analyze incident. Check the pickup ETA, unit availability, and hospital suitability before selecting resources.",
         "Details bharne ke baad Analyze incident par click karein. Unit ki availability, pickup ETA aur hospital suitability check karein."),
        ("After reviewing both recommendations, an operator can confirm the dispatch. Use Track dispatch to follow the simulated trip or recalculate its route.",
         "Dono recommendations check karke operator dispatch confirm kar sakta hai. Simulated trip ke liye Track dispatch kholein."),
    ),
    "maps": (
        ("During pickup, the ETA counts remaining travel time to the scene. At the scene, the next leg starts with a new hospital ETA.",
         "Pickup ke dauran ETA scene tak ka samay hai. Scene par pahunchne ke baad hospital ke liye naya ETA dikhega."),
        ("After a traffic change, recalculate the route before comparing ETAs. The distance and ETA can change together, and position movement is simulated.",
         "Traffic badle to Recalculate route karein. Distance aur ETA dono badal sakte hain. Gaadi ki movement simulated hai."),
    ),
    "fleet": (
        ("Check the city and availability first. A unit on an active dispatch stays unavailable until it completes or cancels.",
         "Pehle city aur availability check karein. Active dispatch ki unit complete ya cancel hone tak available nahi hoti."),
        ("Hospital capacity and facilities affect recommendations. If the inventory changed, refresh the dashboard and analyze again.",
         "Hospital ki capacity aur facilities recommendation par asar karti hain. Inventory badli ho to refresh karke dobara analyze karein."),
    ),
    "security": (
        ("Once an administrator approves your staff request, sign in using the same username and password. Your assigned role opens the appropriate workspace.",
         "Administrator ki approval ke baad wahi username aur password use karein. Assigned role ke hisaab se workspace khulega."),
        ("If approval is still pending, contact your administrator. You can change your password in Profile and settings after signing in.",
         "Approval abhi pending ho to administrator se baat karein. Login ke baad Profile and settings mein password badal sakte hain."),
    ),
    "troubleshoot": (
        ("If the street map fails, switch to the simulation map and retry the street layer later. If dispatch fails because availability changed, refresh and analyze again.",
         "Street map fail ho to simulation map use karein. Availability change ki wajah se dispatch fail ho to refresh karke dobara analyze karein."),
        ("If the problem continues, submit a Help Center ticket with the city, screen and error text. Keep patient information out of the ticket.",
         "Problem rahe to Help Center ticket mein city, screen aur error likhein. Patient details ticket mein na daalein."),
    ),
}
quota = {}
quota_lock = Lock()


def allow_generation(username):
    now = monotonic()
    with quota_lock:
        for name in list(quota):
            if not quota[name] or now - quota[name][-1] >= 60:
                del quota[name]
        recent = quota.setdefault(username, deque())
        while recent and now - recent[0] >= 60:
            recent.popleft()
        if len(recent) >= 15:
            return False
        recent.append(now)
        return True


@router.get("/status")
def assistant_status(_: Annotated[dict, Depends(auth.current_user)]):
    return {"configured": bool(os.getenv("GEMINI_API_KEY"))}


def report_status(report_id, user, hindi):
    snapshot = store.read()[1]
    report = snapshot.get("public_reports", {}).get(report_id)
    if user["role"] != "public" or not report or report["owner"] != user["username"]:
        raise HTTPException(404, "Report not found.")
    status = public_portal.public_view(report, snapshot)["status"]
    return (f"Simulated report status: {status}. My reports mein ETA nahi dikhaya jata."
            if hindi else f"Simulated report status: {status}. My reports does not publish an ETA.")


def retrieve(question, choices):
    def score(guide):
        return sum(len(key.split()) ** 2 for key in guide[5]
                   if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", question))
    best = max(choices, key=lambda guide: (score(guide), guide[0] in SOURCES))
    return best if score(best) else None


@router.get("/public/status")
def public_assistant_status():
    return {"configured": bool(os.getenv("GEMINI_API_KEY"))}


@router.post("/public/chat")
def public_chat(payload: Chat, request: Request):
    # Always use public guidance, even with a staff cookie. Never fetch records.
    peer = request.client.host if request.client else "unknown"
    if not allow_generation("public-peer:" + peer):
        raise HTTPException(429, "Too many assistant requests. Try again in a minute.")
    return chat_answer(payload, {"role": "public", "username": "guest"}, guest=True)


@router.post("/chat")
def chat(payload: Chat, user: Annotated[dict, Depends(auth.current_user)]):
    return chat_answer(payload, user)


def chat_answer(payload: Chat, user: dict, guest=False):
    question = payload.question.casefold()
    devanagari = bool(re.search(r"[\u0900-\u097f]", question))
    follow = bool(FOLLOW_UP.search(question)) and payload.turn is not None
    hindi = payload.language == "hi" or (payload.language == "auto" and (
        bool(re.search(r"[\u0900-\u097f]|\b(kaise|kya|mera|batao|karun|hain?|karo|kahan|aur|phir|fir)\b", question))
        or (follow and payload.previous_language == "hi")))
    language = "hi" if hindi else "en"
    role = user["role"]
    choices = ([] if role == "public" else guides_for(user)) + [g for g in GUIDES if role in g[6]]
    recognized = retrieve(question, choices)

    if re.search(r"\b(real[- ]?(?:time|world)|right now|currently available|actual response time|live gps)\b", question):
        answer = ("PulseRoute has only simulated position, capacity and ETA data."
                  if not hindi else "PulseRoute mein position, capacity aur ETA sirf simulated hain.")
        return {"answer": answer, "source": "help", "language": language,
                "source_label": "Verified application configuration"}

    if role != "public" and re.search(r"\b(?:osrm|geocoder)\b", question) and re.search(
            r"\b(?:configured|enabled|configuration)\b", question):
        name, variable = ("OSRM", "OSRM_URL") if "osrm" in question else ("Geocoder", "GEOCODER_URL")
        configured = bool(os.getenv(variable))
        answer = (f"{name} is {'configured' if configured else 'not configured'} locally. This setting does not verify service availability."
                  if not hindi else f"{name} {'configure hai' if configured else 'configure nahi hai'}. Service availability verify nahi hui.")
        return {"answer": answer, "source": "help", "language": language,
                "source_label": "Verified application configuration"}

    incident_ref = re.search(r"\bINC-[0-9A-F]{6}\b", payload.question, re.I)
    report_ref = re.search(r"\bREP-[0-9A-F]{16}\b", payload.question, re.I)
    incident_id = payload.incident_id or (incident_ref.group().upper() if incident_ref else None)
    report_id = report_ref.group().upper() if report_ref else None
    if not (incident_id or report_id) and (follow or re.search(
            r"\b(its|remaining|current eta|this incident|this report|why was)\b", question)):
        incident_id, report_id = payload.context_incident_id, payload.context_report_id
    if guest and (incident_id or report_id or payload.context_incident_id or payload.context_report_id):
        raise HTTPException(404, "Private records are unavailable in public help. Use Track a report privately.")
    if incident_id:
        recommendation = bool(re.search(r"\b(recommend\w*|rank\w*|chosen|choose)\b", question))
        return {"answer": incident_explanation(incident_id, user, hindi, follow and not recommendation, recommendation),
                "source": "incident", "source_label": "Authorized incident data" + (" · Recommendation API" if recommendation else ""),
                "incident_id": incident_id, "turn": 0, "language": language}
    if report_id:
        return {"answer": report_status(report_id, user, hindi), "source": "report",
                "source_label": "Authorized public report data", "report_id": report_id, "turn": 0, "language": language}

    contextual = next((a for a in choices if a[0] == payload.topic), None)
    continuing = follow and contextual is not None and (not recognized or recognized[0] == contextual[0])
    article = contextual if continuing or (payload.turn is None and contextual is not None) else recognized
    if not article:
        answer = ("I don’t have verified PulseRoute information for that question. Try asking about your workspace."
                  if not hindi else "Is sawal ke liye verified PulseRoute jankari available nahi hai. Apne workspace ke baare mein poochein.")
        return {"answer": answer, "source": "help", "language": language}
    topic = article[0]
    label = SOURCES.get(topic, f"Help Center · {article[1]}")
    turn = min(payload.turn + 1, 3) if continuing else 0
    stages = ((article[3], article[4]),) + DETAILS.get(topic, (FOLLOW_STEPS.get(topic),))
    if turn >= len(stages):
        answer = ("You’ve reached the end of this guide. Ask about a specific step or choose a new topic."
                  if not hindi else "Is guide ke steps poore hue. Specific step ya naya topic poochein.")
        return {"answer": answer, "source": "help", "source_label": label,
                "language": language, "topic": topic, "turn": turn}
    guidance = stages[turn]
    if not guest and os.getenv("GEMINI_API_KEY") and not allow_generation(user["username"]):
        answer, reason = None, "rate_limited"
    else:
        answer, reason = gemini(article, role, hindi, guidance[0], " ".join(step[0] for step in stages[:turn]), hindi and devanagari)
    return {"answer": answer or guidance[int(hindi)], "source": "gemini" if answer else "help",
            "topic": topic, "source_label": label, "turn": turn, "language": language, "fallback_reason": reason}
