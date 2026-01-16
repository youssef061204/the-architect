import os, json, re, traceback
from typing import Dict, Any, Optional, List

import boto3
import requests
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()

AWS_REGION = os.getenv("AWS_REGION", "ca-central-1")
MODEL_ID = os.getenv("BEDROCK_MODEL_ID")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
BB_KEY = os.getenv("BACKBOARD_API_KEY")
BB_BASE = (os.getenv("BACKBOARD_BASE_URL") or "").rstrip("/")

bedrock = boto3.client("bedrock-runtime", region_name=AWS_REGION)

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BAD_PATTERNS = [
    r"\btop\b", r"\bbest\b", r"\blist\b", r"\breview\b", r"\bblog\b", r"\bagency\b",
    r"clutch\.co", r"upcity\.com", r"yelp\.com", r"tripadvisor", r"facebook\.com",
    r"instagram\.com", r"linkedin\.com",
]

def missing_config() -> List[str]:
    miss = []
    if not MODEL_ID: miss.append("BEDROCK_MODEL_ID")
    if not TAVILY_API_KEY: miss.append("TAVILY_API_KEY")
    if not BB_KEY: miss.append("BACKBOARD_API_KEY")
    if not BB_BASE: miss.append("BACKBOARD_BASE_URL")
    return miss

@app.get("/health")
def health():
    return {"ok": True, "missing_env": missing_config()}

def bb_headers():
    return {"X-API-Key": BB_KEY} if BB_KEY else {}

def llm(prompt: str, max_tokens=900, temperature=0.35) -> str:
    resp = bedrock.converse(
        modelId=MODEL_ID,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    return resp["output"]["message"]["content"][0]["text"]

def tavily_search(query: str, n: int = 10) -> List[Dict[str, str]]:
    r = requests.post(
        "https://api.tavily.com/search",
        json={"api_key": TAVILY_API_KEY, "query": query, "max_results": n},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    out = []
    for x in data.get("results", []):
        out.append({
            "title": x.get("title", ""),
            "url": x.get("url", ""),
            "snippet": x.get("content", "")
        })
    return out

def looks_bad(title: str, url: str) -> bool:
    s = (title + " " + url).lower()
    return any(re.search(p, s) for p in BAD_PATTERNS)

def safe_json_obj(s: str) -> Any:
    a = s.find("{")
    b = s.rfind("}")
    if a == -1 or b == -1:
        raise ValueError("No JSON object found in model output")
    return json.loads(s[a:b+1])

def safe_json_list(s: str) -> Any:
    a = s.find("[")
    b = s.rfind("]")
    if a == -1 or b == -1:
        raise ValueError("No JSON list found in model output")
    return json.loads(s[a:b+1])

def to_float(x, default=0.0):
    try:
        return float(x)
    except Exception:
        return default

def flatten_context(ctx: Optional[list]) -> Optional[str]:
    if not ctx:
        return None
    lines = []
    for m in ctx:
        if isinstance(m, dict):
            role = m.get("role", "user")
            text = m.get("text", "")
            if isinstance(text, str) and text.strip():
                lines.append(f"{role}: {text.strip()}")
    if not lines:
        return None
    return "\n".join(lines[-14:])

# -----------------------------
# Backboard thread management
# -----------------------------
ASSISTANT_ID: Optional[str] = None
THREADS: Dict[str, str] = {}

def ensure_assistant() -> Optional[str]:
    if not (BB_BASE and BB_KEY):
        return None
    payload = {
        "name": "the architect",
        "system_prompt": (
            "You are the architect: an autonomous business-launch agent. "
            "You ask a few setup questions, then generate an offer, a landing page draft, "
            "find prospects, score them, and draft outreach. "
            "Obey guardrails: no CAPTCHA bypass, no mass-spam. Drafts only."
        ),
    }
    r = requests.post(f"{BB_BASE}/assistants", json=payload, headers=bb_headers(), timeout=20)
    r.raise_for_status()
    return r.json().get("assistant_id")

def get_thread(user_id: str) -> Optional[str]:
    global ASSISTANT_ID
    if user_id in THREADS:
        return THREADS[user_id]
    if ASSISTANT_ID is None:
        ASSISTANT_ID = ensure_assistant()
    if ASSISTANT_ID is None:
        return None
    r = requests.post(f"{BB_BASE}/assistants/{ASSISTANT_ID}/threads", json={}, headers=bb_headers(), timeout=20)
    r.raise_for_status()
    thread_id = r.json().get("thread_id")
    if not thread_id:
        return None
    THREADS[user_id] = thread_id
    return thread_id

def backboard_message(user_id: str, content: str) -> str:
    thread_id = get_thread(user_id)
    if not thread_id:
        return "Tell me what you want to launch, and end with RUN when ready."
    r = requests.post(
        f"{BB_BASE}/threads/{thread_id}/messages",
        headers=bb_headers(),
        data={"content": content, "stream": "false", "memory": "Auto"},
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("content", "") or ""

# -----------------------------
# API
# -----------------------------
class ChatReq(BaseModel):
    user_id: str
    message: str
    context: Optional[list] = None

class ChatResp(BaseModel):
    reply: str
    data: Optional[dict] = None

@app.post("/chat", response_model=ChatResp)
def chat(req: ChatReq):
    try:
        miss = missing_config()
        if miss:
            return ChatResp(
                reply="Backend missing environment variables. Check /health.",
                data={"status": "missing_env", "missing_env": miss},
            )

        bb_reply = backboard_message(req.user_id, req.message)

        trigger = any(x in req.message.lower() for x in ["run", "go", "do it", "launch"])
        if not trigger:
            return ChatResp(reply=bb_reply, data={"status": "collecting"})

        ctx_text = flatten_context(req.context)
        goal = ctx_text or req.message

        # -------- Offer --------
        offer_prompt = f"""
You are the architect. Create a tight local-services automation offer.

Return STRICT JSON:
{{
 "niche":"...",
 "city":"Kingston, Ontario",
 "offer_name":"...",
 "offer_value":"...",
 "offer_bullets":["...","...","..."],
 "lead_query":"... (must include -top -best -list -blog -review -agency)"
}}

Use the user context below:
{goal}
"""
        offer_text = llm(offer_prompt, max_tokens=600, temperature=0.25)
        try:
            offer = safe_json_obj(offer_text)
        except Exception:
            repair_offer = f"""
Output ONLY valid JSON object for the offer. No prose.

Schema:
{{
 "niche":"string",
 "city":"string",
 "offer_name":"string",
 "offer_value":"string",
 "offer_bullets":["string","string","string"],
 "lead_query":"string"
}}

Rules:
- valid JSON only (double quotes)
- lead_query must include: -top -best -list -blog -review -agency
- City must remain: Kingston, Ontario

Previous output:
{offer_text}
"""
            offer = safe_json_obj(llm(repair_offer, max_tokens=450, temperature=0.0))

        # -------- Leads --------
        leads = tavily_search(offer["lead_query"], n=18)
        leads = [l for l in leads if l["url"] and not looks_bad(l["title"], l["url"])][:10]

        # -------- Scoring --------
        score_prompt = f"""
Score each lead 1-10 for fit to niche {offer["niche"]} in {offer["city"]}.
Return STRICT JSON list:
[
  {{"url":"...","score":8.4,"reasons":["...","..."]}}
]
Leads:
{json.dumps(leads, indent=2)}
"""
        scored_text = llm(score_prompt, max_tokens=650, temperature=0.2)
        try:
            scores = safe_json_list(scored_text)
        except Exception:
            repair_scores = f"""
Output ONLY a valid JSON array. No prose.

Rules:
- valid JSON only (double quotes, commas correct)
- Output ONLY the JSON array

Previous output:
{scored_text}
"""
            scores = safe_json_list(llm(repair_scores, max_tokens=650, temperature=0.0))

        score_by_url = {
            x.get("url"): x
            for x in scores
            if isinstance(x, dict) and x.get("url")
        }

        scored_leads = []
        for l in leads:
            s = score_by_url.get(l["url"], {"score": 5.0, "reasons": ["unknown"]})
            scored_leads.append({**l, **s})
        scored_leads.sort(key=lambda x: to_float(x.get("score", 0.0), 0.0), reverse=True)

        # -------- Landing page copy (demo-safe “website creator”) --------
        landing_prompt = f"""
You are writing landing-page copy for this offer.

Return plain text with EXACT headings:

HERO HEADLINE:
SUBHEADLINE:
WHO IT'S FOR:
WHAT YOU GET (3 bullets):
WHY NOW:
PROOF / TRUST (2 bullets):
CALL TO ACTION:
FAQ (2 Q/A):

Offer JSON:
{json.dumps(offer, indent=2)}
"""
        landing = llm(landing_prompt, max_tokens=750, temperature=0.35)

        # -------- Outreach --------
        outreach_prompt = f"""
Write 5 outreach drafts (90-130 words). Professional, not spammy.
Include placeholder {{LANDING_URL}}.
Personalize using title/snippet only.
Leads:
{json.dumps(scored_leads[:5], indent=2)}
Offer:
{json.dumps(offer, indent=2)}
Return plain text.
"""
        outreach = llm(outreach_prompt, max_tokens=900, temperature=0.45)

        return ChatResp(
            reply=(
                f"{bb_reply}\n\n"
                f"✅ I’m running the launch pipeline now.\n"
                f"- Niche: {offer['niche']}\n"
                f"- Offer: {offer['offer_name']} — {offer['offer_value']}\n"
                f"- Found & scored {len(scored_leads)} prospects\n\n"
                f"Generated: landing-page copy + outreach drafts.\n"
                f"Next: paste the landing copy into Framer/Webflow/Durable, publish, then replace {{LANDING_URL}} in outreach."
            ),
            data={"offer": offer, "leads": scored_leads[:10], "outreach": outreach, "landing": landing},
        )

    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        tb = traceback.format_exc()
        return ChatResp(
            reply=(
                "Backend error during RUN pipeline.\n\n"
                f"{err}\n\n"
                "Check backend terminal for the full traceback."
            ),
            data={"status": "error", "error": err, "traceback": tb},
        )
