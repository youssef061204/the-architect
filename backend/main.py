import os, json, time, re
from typing import Dict, Any, Optional, List
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware
import boto3
import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

load_dotenv()

AWS_REGION = os.getenv("AWS_REGION", "ca-central-1")
MODEL_ID = os.getenv("BEDROCK_MODEL_ID")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")

BB_KEY = os.getenv("BACKBOARD_API_KEY")
BB_BASE = (os.getenv("BACKBOARD_BASE_URL") or "").rstrip("/")

assert MODEL_ID and TAVILY_API_KEY and BB_KEY and BB_BASE

bedrock = boto3.client("bedrock-runtime", region_name=AWS_REGION)

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
BAD_PATTERNS = [
    r"\btop\b", r"\bbest\b", r"\blist\b", r"\breview\b", r"\bblog\b", r"\bagency\b",
    r"clutch\.co", r"upcity\.com", r"yelp\.com", r"tripadvisor", r"facebook\.com", r"instagram\.com", r"linkedin\.com",
]

def bb_headers():
    return {"X-API-Key": BB_KEY}

def llm(prompt: str, max_tokens=900, temperature=0.35) -> str:
    resp = bedrock.converse(
        modelId=MODEL_ID,
        messages=[{"role":"user","content":[{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    return resp["output"]["message"]["content"][0]["text"]

def tavily_search(query: str, n: int = 10) -> List[Dict[str,str]]:
    r = requests.post(
        "https://api.tavily.com/search",
        json={"api_key": TAVILY_API_KEY, "query": query, "max_results": n},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    out=[]
    for x in data.get("results", []):
        out.append({"title": x.get("title",""), "url": x.get("url",""), "snippet": x.get("content","")})
    return out

def looks_bad(title: str, url: str) -> bool:
    s = (title + " " + url).lower()
    return any(re.search(p, s) for p in BAD_PATTERNS)

def safe_json(s: str) -> Any:
    a = s.find("{"); b = s.rfind("}")
    if a == -1 or b == -1: raise ValueError("No JSON object")
    return json.loads(s[a:b+1])

# -----------------------------
# Backboard thread management
# -----------------------------
def ensure_assistant() -> str:
    # create once per server start; you can persist this in a file later
    payload = {
        "name": "the architect",
        "system_prompt": (
            "You are the architect: an autonomous business-launch agent. "
            "You ask a few setup questions, then generate an offer, a landing page draft, "
            "find prospects, score them, and draft outreach. "
            "Obey guardrails: no CAPTCHA bypass, no mass-spam. Drafts only."
        )
    }
    r = requests.post(f"{BB_BASE}/assistants", json=payload, headers=bb_headers(), timeout=20)
    r.raise_for_status()
    return r.json()["assistant_id"]

ASSISTANT_ID = ensure_assistant()
THREADS: Dict[str, str] = {}  # user_id -> thread_id

def get_thread(user_id: str) -> str:
    if user_id in THREADS:
        return THREADS[user_id]
    r = requests.post(f"{BB_BASE}/assistants/{ASSISTANT_ID}/threads", json={}, headers=bb_headers(), timeout=20)
    r.raise_for_status()
    thread_id = r.json()["thread_id"]
    THREADS[user_id] = thread_id
    return thread_id

def backboard_message(user_id: str, content: str) -> str:
    thread_id = get_thread(user_id)
    r = requests.post(
        f"{BB_BASE}/threads/{thread_id}/messages",
        headers=bb_headers(),
        data={"content": content, "stream": "false", "memory": "Auto"},
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("content", "")

# -----------------------------
# API
# -----------------------------
class ChatReq(BaseModel):
    user_id: str
    message: str

class ChatResp(BaseModel):
    reply: str
    data: Optional[dict] = None

@app.post("/chat", response_model=ChatResp)
def chat(req: ChatReq):
    # Step 0: send to Backboard for persistent memory + response style
    # (Backboard becomes the "conversational memory layer")
    bb_reply = backboard_message(req.user_id, req.message)

    # Step 1: when user provides enough info, we run the "magic pipeline"
    # Simple trigger: if user says "run" or "go" or after 2 messages you can switch.
    trigger = any(x in req.message.lower() for x in ["run", "go", "do it", "launch"])
    if not trigger:
        return ChatResp(reply=bb_reply, data={"status":"collecting"})

    # Pipeline: offer -> leads -> score -> outreach
    # We use Bedrock here for structured outputs + controllability.
    goal = req.message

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
User goal: {goal}
"""
    offer = safe_json(llm(offer_prompt, max_tokens=600, temperature=0.25))

    leads = tavily_search(offer["lead_query"], n=18)
    leads = [l for l in leads if l["url"] and not looks_bad(l["title"], l["url"])][:10]

    score_prompt = f"""
Score each lead 1-10 for fit to niche {offer["niche"]}. No hallucinations.
Return STRICT JSON list:
[
  {{"url":"...","score":8.4,"reasons":["...","..."]}}
]
Leads:
{json.dumps(leads, indent=2)}
"""
    scored_text = llm(score_prompt, max_tokens=650, temperature=0.2)
    a=scored_text.find("["); b=scored_text.rfind("]")
    scores = json.loads(scored_text[a:b+1])
    score_by_url = {x["url"]: x for x in scores}
    scored_leads=[]
    for l in leads:
        s = score_by_url.get(l["url"], {"score":5.0,"reasons":["unknown"]})
        scored_leads.append({**l, **s})
    scored_leads.sort(key=lambda x: float(x.get("score",0)), reverse=True)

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
            f"Next: I can generate your landing page content and you publish it (Netlify/Vercel), "
            f"then I’ll rewrite outreach to include the live URL."
        ),
        data={"offer": offer, "leads": scored_leads[:10], "outreach": outreach}
    )
