import os
import json
import time
from urllib.parse import quote_plus
import feedparser
from dotenv import load_dotenv
from urllib.parse import quote_plus, urlparse
from datetime import datetime, timezone
import os
import json
import time
import re
from dotenv import load_dotenv
from google import genai
try:
    from ddgs import DDGS
except ImportError:
    from duckduckgo_search import DDGS

load_dotenv()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
MODELS = ["gemini-3.5-flash-lite", "gemini-3-flash-preview"]

def _ask_gemini_json(prompt: str, system_instruction: str = "") -> dict:
    last_err = None
    for attempt in range(3):
        for model_id in MODELS:
            try:
                time.sleep(1.5)
                cfg = {"response_mime_type": "application/json"}
                if system_instruction:
                    cfg["system_instruction"] = system_instruction
                response = client.models.generate_content(
                    model=model_id,
                    contents=prompt,
                    config=cfg,
                )
                raw = (response.text or "{}").strip()
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
                return json.loads(raw)
            except Exception as err:
                last_err = err
                if "429" in str(err) or "RESOURCE_EXHAUSTED" in str(err):
                    time.sleep(15)
    raise last_err

def _ask_gemini_text(prompt: str, system_instruction: str = "") -> str:
    last_err = None
    for attempt in range(3):
        for model_id in MODELS:
            try:
                time.sleep(1.5)
                cfg = {"system_instruction": system_instruction} if system_instruction else None
                response = client.models.generate_content(
                    model=model_id,
                    contents=prompt,
                    config=cfg,
                )
                return (response.text or "").strip()
            except Exception as err:
                last_err = err
                if "429" in str(err) or "RESOURCE_EXHAUSTED" in str(err):
                    time.sleep(15)
    raise last_err

def research_company(name: str, website: str, scraped_text: str) -> dict:
    web_snippets = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(f"{name} {website}", max_results=5):
                web_snippets.append(f"{r['title']}: {r['body']}")
    except Exception:
        pass

    system = (
        "You are a business intelligence analyst. Analyze the company using its website text and public search snippets. "
        "Strictly distinguish VERIFIED FACTS (explicitly stated on their site/public records) from ASSUMPTIONS (strategic inferences). "
        'Return JSON: {"summary": "...", "industry": "...", "verified_facts": ["..."], "assumptions": ["..."]}'
    )
    prompt = f"Company: {name}\nWebsite: {website}\nWebsite Text:\n{scraped_text}\n\nPublic Search Snippets:\n{web_snippets}"
    return _ask_gemini_json(prompt, system)

def generate_interview_question(company_data: dict, history: list) -> dict:
    q_num = len(history) + 1
    system = (
        "You are conducting a 10-question adaptive founder interview to build a company intelligence profile. "
        "Ask ONE specific, high-impact question tailored to the company's industry, verified facts, and previous answers. "
        "Explore revenue streams, high-value customer segments, unmet needs, competitors/substitutes, regulatory/market shifts, "
        "6-12 month growth priorities, and internal blind spots. Never repeat a previous topic. "
        'Return JSON: {"question": "...", "focus_area": "...", "rationale": "..."}'
    )
    prompt = f"Company Profile:\n{json.dumps(company_data)}\n\nInterview So Far ({len(history)}/10):\n{json.dumps(history)}\n\nGenerate Question #{q_num}."
    return _ask_gemini_json(prompt, system)

def discover_sources(name: str, website: str, profile_context: dict) -> list:
    query_plan = _ask_gemini_json(
        prompt=f"Company: {name} ({website})\nContext: {json.dumps(profile_context)}",
        system_instruction=(
            "Create targeted search queries for business intelligence discovery. Return JSON: "
            '{"customer_problem_queries": ["q1", "q2"], "competitor_queries": ["q1", "q2"], "market_keywords": ["kw1", "kw2", "kw3"]}'
        )
    )

    candidates = []
    try:
        with DDGS() as ddgs:
            for q in query_plan.get("customer_problem_queries", [])[:2]:
                for r in ddgs.text(f"{q} site:reddit.com OR site:quora.com", max_results=5):
                    candidates.append({"category": "Customers", "name": r["title"], "url": r["href"], "snippet": r["body"]})

            for q in query_plan.get("competitor_queries", [])[:2]:
                for r in ddgs.text(q, max_results=6):
                    candidates.append({"category": "Competitors", "name": r["title"], "url": r["href"], "snippet": r["body"]})
    except Exception:
        pass

    for kw in query_plan.get("market_keywords", [])[:3]:
        rss_url = f"https://news.google.com/rss/search?q={quote_plus(kw)}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(rss_url)
        for entry in feed.entries[:4]:
            candidates.append({"category": "Market", "name": entry.title, "url": entry.link, "snippet": entry.get("summary", "")})

    curated = _ask_gemini_json(
        prompt=f"Company: {name} ({website})\nProfile: {json.dumps(profile_context)}\nRaw Candidates:\n{json.dumps(candidates)}",
        system_instruction=(
            "Select at least 20 high-value, non-duplicate intelligence sources across Customers, Competitors (5-10 competitors/substitutes), "
            "and Market. Do NOT include the company's own homepage. For EVERY source, write a specific justification explaining why "
            "monitoring it matters for this company's decisions. "
            'Return JSON: {"sources": [{"category": "Customers|Competitors|Market", "name": "...", "url": "...", "justification": "..."}]}'
        )
    )
    return curated.get("sources", [])

def reassess_sources_on_context_change(company_name: str, updated_context: dict, existing_sources: list) -> dict:
    system = (
        "The founder updated their business context. Evaluate existing sources against the new context. "
        "Identify which existing source IDs now have 'low_relevance' and recommend 3-5 new sources to add. "
        'Return JSON: {"explanation": "...", "low_relevance_ids": [1, 2], "recommended_new_sources": [{"category": "...", "name": "...", "url": "...", "justification": "..."}]}'
    )
    prompt = f"Company: {company_name}\nNew Context: {json.dumps(updated_context)}\nExisting Sources: {json.dumps(existing_sources)}"
    return _ask_gemini_json(prompt, system)

def analyze_signal(company_name: str, profile_context: dict, source: dict, raw_text: str) -> dict:
    system = (
        "Analyze this crawled document for business intelligence. Strictly separate VERIFIED EVIDENCE (verbatim facts/quotes from text) "
        "from STRATEGIC INTERPRETATION (what it means for the company). Score each dimension from 0 to 10. "
        'Return JSON: {"is_relevant": true, "title": "...", "evidence_snippet": "...", "interpretation": "...", '
        '"signal_type": "Opportunity|Threat|Neutral", "business_area": "...", '
        '"relevance_score": 0, "impact_score": 0, "urgency_score": 0, "credibility_score": 0, "recency_score": 0, "novelty_score": 0}'
    )
    prompt = f"Company: {company_name}\nContext: {json.dumps(profile_context)}\nSource: {json.dumps(source)}\nContent:\n{raw_text[:6000]}"
    res = _ask_gemini_json(prompt, system)
    weights = (
        res.get("relevance_score", 0) * 0.25 +
        res.get("impact_score", 0) * 0.25 +
        res.get("urgency_score", 0) * 0.15 +
        res.get("credibility_score", 0) * 0.15 +
        res.get("recency_score", 0) * 0.10 +
        res.get("novelty_score", 0) * 0.10
    )
    res["total_rank_score"] = round(weights, 2)
    return res

def generate_monday_brief(company_name: str, profile_context: dict, signals: list) -> str:
    system = (
        "You are an elite Chief of Staff writing a Monday Morning Executive Intelligence Brief. "
        "Use ONLY the verified signals provided—NEVER invent news, events, or URLs. "
        "If any section has zero signals, explicitly write: 'No material developments detected in this period.' "
        "Follow this exact 10-section Markdown structure:\n"
        "## 1. Executive Summary (Top 5 Developments)\n"
        "## 2. Customer Signals\n"
        "## 3. Competitor Intelligence\n"
        "## 4. Market Intelligence\n"
        "## 5. Internal Business Intelligence\n"
        "## 6. Opportunities Identified (Min 3 actionable opportunities with Evidence, Impact, Next Step, Priority)\n"
        "## 7. Risks & Threats\n"
        "## 8. Recommended Actions for This Week (Prioritized with Reason & Suggested Owner)\n"
        "## 9. What We Should Watch\n"
        "## 10. Source Appendix (Source, Direct Link, Discovery Date, Evidence Snippet, Verification Status)"
    )
    prompt = f"Company: {company_name}\nCompany Context: {json.dumps(profile_context)}\n\nRanked Signals:\n{json.dumps(signals)}"
    return _ask_gemini_text(prompt, system)

def generate_competitor_battlecard(company_name: str, company_context: dict, competitors: list) -> str:
    system = (
        "You are a competitive strategy director. Build a crisp, executive Competitor Battlecard in Markdown comparing "
        "the active company against its discovered competitors/substitutes. Include:\n"
        "1. Strategic Positioning Matrix (Markdown table: Competitor, Core Focus, Perceived Strength, Key Vulnerability, How We Win)\n"
        "2. Top 3 Defensive Moats to Build Immediately\n"
        "3. Objection-Handling Soundbites for Sales/Admissions Teams"
    )
    prompt = f"Active Company: {company_name}\nContext: {json.dumps(company_context)}\nDiscovered Competitors:\n{json.dumps(competitors)}"
    return _ask_gemini_text(prompt, system)

def ask_intelligence_copilot(company_name: str, company_context: dict, signals: list, question: str) -> str:
    system = (
        "You are Signal Stack's Executive Intelligence Copilot. Answer the founder's question using ONLY the verified "
        "company profile, interview insights, and ranked signals provided. Cite exact signal titles/URLs for every claim. "
        "Keep the answer structured, boardroom-ready, and concise enough to be read aloud clearly."
    )
    prompt = (
        f"Company: {company_name}\nProfile & Interview: {json.dumps(company_context)}\n"
        f"Top Ranked Signals: {json.dumps(signals)}\n\nFounder Question: {question}"
    )
    return _ask_gemini_text(prompt, system)