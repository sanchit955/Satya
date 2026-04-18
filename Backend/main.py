import re
import time
import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from auth   import router as auth_router
from models import init_db
from source_verifier import (
    search_sources,
    classify_domain,
    classify_snippet_stance,
    derive_source_verdict,
    build_source_context,
)



# ─────────────────────────────────────────────────────────────
#  APP SETUP
# ─────────────────────────────────────────────────────────────
app = FastAPI(title="SATYA API", version="4.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)

# ─────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────
OLLAMA_HOST  = "http://127.0.0.1:11434"
OLLAMA_MODEL = "llama3.2:latest"
TIMEOUT_SEC  = 180
MAX_RETRIES  = 3

_WORKING_ENDPOINT = None   # set at startup


class AnalysisRequest(BaseModel):
    text: str


# ─────────────────────────────────────────────────────────────
#  OLLAMA ENDPOINT PROBE
# ─────────────────────────────────────────────────────────────
def probe_ollama_endpoint():
    # type: () -> Optional[str]
    candidates = [
        "%s/api/generate" % OLLAMA_HOST,
        "%s/api/chat"     % OLLAMA_HOST,
    ]

    payloads = {
        "%s/api/generate" % OLLAMA_HOST: {
            "model":   OLLAMA_MODEL,
            "prompt":  "Say OK",
            "stream":  False,
            "options": {"num_predict": 3, "temperature": 0}
        },
        "%s/api/chat" % OLLAMA_HOST: {
            "model":    OLLAMA_MODEL,
            "messages": [{"role": "user", "content": "Say OK"}],
            "stream":   False,
            "options":  {"num_predict": 3, "temperature": 0}
        }
    }

    for url in candidates:
        try:
            print("[PROBE] Testing: %s" % url)
            resp = requests.post(url, json=payloads[url], timeout=30)

            if resp.status_code == 200:
                data = resp.json()
                text = (
                    data.get("response")
                    or (data.get("message") or {}).get("content")
                    or ""
                ).strip()

                if text:
                    print("[PROBE] SUCCESS: %s  →  '%s'" % (url, text[:40]))
                    return url
                else:
                    print("[PROBE] %s returned 200 but empty: %s" % (url, data))

            elif resp.status_code == 404:
                print("[PROBE] %s → 404 (not available on this Ollama version)" % url)
            else:
                print("[PROBE] %s → HTTP %s" % (url, resp.status_code))

        except requests.exceptions.ConnectionError:
            print("[PROBE] Cannot connect to %s — run: ollama serve" % OLLAMA_HOST)
            break
        except requests.exceptions.Timeout:
            print("[PROBE] %s timed out" % url)
        except Exception as exc:
            print("[PROBE] Error on %s: %s" % (url, exc))

    return None


def check_model_exists():
    # type: () -> bool
    try:
        resp = requests.get("%s/api/tags" % OLLAMA_HOST, timeout=10)
        if resp.status_code != 200:
            return False
        names = [m.get("name", "") for m in resp.json().get("models", [])]
        base  = OLLAMA_MODEL.split(":")[0]
        found = any(OLLAMA_MODEL in n or n.startswith(base) for n in names)
        if not found:
            print("[WARN] Model '%s' not found. Available: %s" % (OLLAMA_MODEL, names))
            print("[WARN] Fix: ollama pull %s" % OLLAMA_MODEL)
        return found
    except Exception as exc:
        print("[WARN] Cannot check model list: %s" % exc)
        return False


# ─────────────────────────────────────────────────────────────
#  FASTAPI STARTUP
# ─────────────────────────────────────────────────────────────
@app.on_event("startup")
def startup_event():
    init_db()
    global _WORKING_ENDPOINT
    print("\n" + "=" * 55)
    print("  SATYA v4.0 — Startup")
    print("  Host : %s" % OLLAMA_HOST)
    print("  Model: %s" % OLLAMA_MODEL)
    print("=" * 55)

    check_model_exists()
    _WORKING_ENDPOINT = probe_ollama_endpoint()

    if _WORKING_ENDPOINT:
        print("[STARTUP] Ready → %s\n" % _WORKING_ENDPOINT)
    else:
        print("[STARTUP] WARNING: Ollama not reachable. Fallbacks will be served.\n")


# ─────────────────────────────────────────────────────────────
#  SAFE DEFAULT
# ─────────────────────────────────────────────────────────────
def safe_default(reason="Analysis unavailable"):
    # type: (str) -> Dict[str, Any]
    return {
        "score":       50,
        "verdict":     "Uncertain",
        "explanation": "Analysis could not be completed. %s" % reason,
        "issues":      "- AI system temporarily unavailable.",
        "counter":     "Please verify this information at pib.gov.in or trusted news sources.",
        "raw":         "",
        "error":       reason
    }


# ─────────────────────────────────────────────────────────────
#  VERDICT — always derived from score, never from LLM text
# ─────────────────────────────────────────────────────────────
def derive_verdict(score):
    # type: (int) -> str
    if score <= 40:
        return "Fake"
    if score <= 70:
        return "Uncertain"
    return "Real"


# ─────────────────────────────────────────────────────────────
#  MARKDOWN STRIPPER
#  Removes **, *, __, _, ` before any regex parsing happens.
#  This is the PRIMARY fix for the score-always-50 bug.
# ─────────────────────────────────────────────────────────────
def strip_markdown(text):
    # type: (str) -> str
    """
    Remove common markdown that LLMs inject even when told not to.

    Examples fixed:
      **Truth Score: 32**   →   Truth Score: 32
      __Verdict__: Fake     →   Verdict: Fake
      `Counter Message:`    →   Counter Message:
      ### Key Issues        →   Key Issues
    """
    # Remove bold/italic markers: **, *, __, _
    text = re.sub(r"\*{1,3}", "", text)
    text = re.sub(r"_{1,3}",  "", text)

    # Remove inline code backticks
    text = re.sub(r"`", "", text)

    # Remove markdown headings (### Title → Title)
    text = re.sub(r"^#+\s+", "", text, flags=re.MULTILINE)

    # Remove HTML tags if any (<b>, <strong>, etc.)
    text = re.sub(r"<[^>]+>", "", text)

    # Normalise smart quotes to plain
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2018", "'").replace("\u2019", "'")

    return text


# ─────────────────────────────────────────────────────────────
#  SAFE REGEX EXTRACTOR
# ─────────────────────────────────────────────────────────────
def _extract(pattern, text, flags=re.IGNORECASE):
    # type: (str, str, int) -> Optional[str]
    try:
        m = re.search(pattern, text, flags)
        return m.group(1).strip() if m else None
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────
#  SCORE EXTRACTOR — maximum coverage of LLM format variations
# ─────────────────────────────────────────────────────────────
def extract_score(clean_text):
    # type: (str) -> int
    """
    Try every known format variation in priority order.
    Logs exactly which pattern matched (or none).

    Handles:
      Truth Score: 32
      Truth Score - 32
      Truth Score = 32
      Score: 32
      Score: 32/100
      32/100
      truthscore: 32
      Score (0-100): 32
      My analysis gives a score of 32
      The content scores 32 out of 100
    """
    patterns = [
        # Exact label matches — highest priority
        (r"truth\s*score\s*[:\-=]\s*(\d{1,3})",         "truth_score_labeled"),
        (r"truth\s*score\s*[:\-=]?\s*(\d{1,3})\s*/\s*100", "truth_score_slash100"),

        # Generic score label
        (r"\bscore\s*[:\-=\(].*?(\d{1,3})\s*/?\s*100?\b", "score_labeled"),
        (r"\bscore\s*[:\-=]\s*(\d{1,3})\b",              "score_simple"),

        # "X out of 100" phrasing
        (r"(\d{1,3})\s*(?:out\s*of|/)\s*100",            "x_out_of_100"),

        # "scores X" or "score of X"
        (r"score(?:s|d)?\s+(?:of\s+)?(\d{1,3})\b",      "scores_x"),

        # Standalone number on its own line (last resort)
        (r"^\s*(\d{1,3})\s*$",                           "standalone_number"),
    ]

    for pattern, label in patterns:
        result = _extract(pattern, clean_text, re.IGNORECASE | re.MULTILINE)
        if result is not None:
            try:
                score = max(0, min(100, int(result)))
                print("[SCORE] Matched pattern '%s' → raw='%s' → score=%d" % (label, result, score))
                return score
            except ValueError:
                continue

    print("[SCORE] No pattern matched. Full clean text for debugging:")
    print(clean_text[:500])
    print("[SCORE] Defaulting to 50")
    return 50


# ─────────────────────────────────────────────────────────────
#  SECTION EXTRACTOR — handles missing/reordered sections
# ─────────────────────────────────────────────────────────────
def extract_section(label_pattern, text, next_labels=None, fallback=""):
    # type: (str, str, Optional[list], str) -> str
    """
    Extract content after a section label until the next known label or end.

    label_pattern : regex that matches the section header
    next_labels   : list of label patterns that mark the END of this section
    fallback      : returned if section not found
    """
    if next_labels is None:
        next_labels = []

    # Build a lookahead from all known subsequent section headers
    # Each alternative strips optional markdown prefix
    if next_labels:
        lookahead_parts = [r"(?:\n\s*%s)" % p for p in next_labels]
        lookahead = "(?=%s)" % "|".join(lookahead_parts)
    else:
        lookahead = r"(?=\Z)"

    full_pattern = (
        r"%s\s*[:\-]?\s*([\s\S]+?)%s" % (label_pattern, lookahead)
    )

    result = _extract(full_pattern, text, re.IGNORECASE | re.DOTALL)

    if result:
        return result.strip()

    # Simpler single-line fallback (for very short responses)
    simple = _extract(r"%s\s*[:\-]\s*(.+)" % label_pattern, text, re.IGNORECASE)
    if simple:
        return simple.strip()

    return fallback


# ─────────────────────────────────────────────────────────────
#  MAIN PARSER
# ─────────────────────────────────────────────────────────────
def parse_llm_response(raw):
    # type: (str) -> Dict[str, Any]
    """
    1. Strip all markdown from raw text
    2. Extract score with maximum-coverage patterns
    3. Extract each section with boundary-aware patterns
    4. Override verdict from score — never trust LLM verdict
    """
    print("\n[PARSE] ── Raw output (%d chars) ──" % len(raw))
    print(raw[:400])
    print("[PARSE] ────────────────────────────")

    # ── Step 1: Strip markdown (THE KEY FIX) ─────────────────
    clean = strip_markdown(raw)

    print("[PARSE] ── After markdown strip ──")
    print(clean[:400])
    print("[PARSE] ────────────────────────────")

    # ── Step 2: Extract score ─────────────────────────────────
    score = extract_score(clean)

    # ── Step 3: Extract verdict (for logging only) ────────────
    raw_verdict = (
        _extract(r"verdict\s*[:\-]\s*(Fake|Likely\s*Fake|Uncertain|Real)", clean)
        or _extract(r"verdict\s*[:\-]\s*(.+?)(?:\n|$)", clean)
        or "unknown"
    )

    # ── Step 4: Always override verdict from score ────────────
    verdict = derive_verdict(score)
    print("[PARSE] LLM verdict='%s' | score=%d → derived verdict='%s'" % (raw_verdict, score, verdict))

    # Section boundary labels — order matters for lookaheads
    KEY_ISSUES_LABELS    = [r"key\s*issues?", r"issues?"]
    COUNTER_LABELS       = [r"counter\s*(?:message|response)?"]
    EXPLANATION_NEXTS    = KEY_ISSUES_LABELS + COUNTER_LABELS
    KEY_ISSUES_NEXTS     = COUNTER_LABELS

    # ── Step 5: Extract explanation ───────────────────────────
    explanation = extract_section(
        label_pattern = r"explanation",
        text          = clean,
        next_labels   = EXPLANATION_NEXTS,
        fallback      = "No detailed explanation was provided."
    )
    # Collapse 3+ newlines to 2
    explanation = re.sub(r"\n{3,}", "\n\n", explanation).strip()

    # ── Step 6: Extract key issues ────────────────────────────
    issues = extract_section(
        label_pattern = r"key\s*issues?",
        text          = clean,
        next_labels   = KEY_ISSUES_NEXTS,
        fallback      = ""
    )

    # Try plain "issues" label if "key issues" not found
    if not issues:
        issues = extract_section(
            label_pattern = r"issues?",
            text          = clean,
            next_labels   = COUNTER_LABELS,
            fallback      = "- No specific issues extracted."
        )

    issues = issues.strip()

    # ── Step 7: Extract counter message ───────────────────────
    counter = extract_section(
        label_pattern = r"counter\s*(?:message|response)?",
        text          = clean,
        next_labels   = [],   # last section — capture until end
        fallback      = "Please verify this claim at pib.gov.in or official government sources."
    )
    # Counter message should be a single paragraph — take first non-empty block
    counter_lines = [ln.strip() for ln in counter.split("\n") if ln.strip()]
    counter = counter_lines[0] if counter_lines else counter
    counter = counter.strip()

    return {
        "score":       score,
        "verdict":     verdict,
        "llm_verdict": raw_verdict,
        "explanation": explanation,
        "issues":      issues,
        "counter":     counter,
        "raw":         raw       # keep for debug; remove in production
    }


# ─────────────────────────────────────────────────────────────
#  OLLAMA CALLER
# ─────────────────────────────────────────────────────────────
def call_ollama(prompt):
    # type: (str) -> str
    global _WORKING_ENDPOINT

    if _WORKING_ENDPOINT is None:
        print("[CALL] No cached endpoint — re-probing...")
        _WORKING_ENDPOINT = probe_ollama_endpoint()
        if _WORKING_ENDPOINT is None:
            raise RuntimeError(
                "Ollama unreachable at %s. Run: ollama serve && ollama run llama3.2" % OLLAMA_HOST
            )

    # Build payload based on which endpoint is working
    if "chat" in _WORKING_ENDPOINT:
        payload = {
            "model":    OLLAMA_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream":   False,
            "options":  {"temperature": 0.1, "top_p": 0.9, "num_predict": 700}
        }
    else:
        payload = {
            "model":   OLLAMA_MODEL,
            "prompt":  prompt,
            "stream":  False,
            "options": {"temperature": 0.1, "top_p": 0.9, "num_predict": 700}
        }

    last_error = "Unknown error"

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            print("[CALL] Attempt %d/%d → %s" % (attempt, MAX_RETRIES, _WORKING_ENDPOINT))
            t0   = time.time()
            resp = requests.post(_WORKING_ENDPOINT, json=payload, timeout=TIMEOUT_SEC)
            elapsed = round(time.time() - t0, 2)
            print("[CALL] HTTP %d in %ss" % (resp.status_code, elapsed))

            if resp.status_code == 404:
                print("[CALL] 404 — re-probing...")
                _WORKING_ENDPOINT = probe_ollama_endpoint()
                if _WORKING_ENDPOINT is None:
                    raise RuntimeError("Re-probe failed after 404.")
                # Rebuild payload for potentially different endpoint type
                if "chat" in _WORKING_ENDPOINT:
                    payload = {
                        "model":    OLLAMA_MODEL,
                        "messages": [{"role": "user", "content": prompt}],
                        "stream":   False,
                        "options":  {"temperature": 0.1, "top_p": 0.9, "num_predict": 700}
                    }
                else:
                    payload = {
                        "model":   OLLAMA_MODEL,
                        "prompt":  prompt,
                        "stream":  False,
                        "options": {"temperature": 0.1, "top_p": 0.9, "num_predict": 700}
                    }
                last_error = "404 re-probed"
                continue

            resp.raise_for_status()
            data = resp.json()

            raw = (
                data.get("response")
                or (data.get("message") or {}).get("content")
                or ""
            ).strip()

            if not raw:
                raise ValueError("Ollama returned empty response body: %s" % data)

            print("[CALL] Received %d chars." % len(raw))
            return raw

        except requests.exceptions.Timeout:
            last_error = "Timeout after %ds on attempt %d" % (TIMEOUT_SEC, attempt)
            print("[WARN] %s" % last_error)

        except requests.exceptions.ConnectionError as exc:
            last_error = "Connection refused: %s" % exc
            print("[ERROR] %s" % last_error)
            break

        except ValueError as exc:
            last_error = str(exc)
            print("[WARN] Attempt %d: %s" % (attempt, last_error))

        except Exception as exc:
            last_error = str(exc)
            print("[ERROR] Attempt %d unexpected: %s" % (attempt, exc))

        if attempt < MAX_RETRIES:
            wait = attempt * 2
            print("[CALL] Waiting %ds before retry..." % wait)
            time.sleep(wait)

    raise RuntimeError("All %d attempts failed. Last: %s" % (MAX_RETRIES, last_error))


# ─────────────────────────────────────────────────────────────
#  RULE-BASED SCORING ENGINE
#  Runs independently of LLM — provides explainable penalties.
# ─────────────────────────────────────────────────────────────

# Urgency keywords
_URGENCY_WORDS = [
    r"\burgent\b", r"\bimmediately\b", r"\bright now\b", r"\bbefore it'?s? too late\b",
    r"\basap\b", r"\bhurry\b", r"\blast chance\b", r"\bact now\b",
    r"\bturant\b", r"\babhi\b", r"\bjaldi\b",  # Hindi
]

# Fear / panic keywords
_FEAR_WORDS = [
    r"\bdanger\w*\b", r"\bwarning\b", r"\bdeadly\b", r"\bshocking\b",
    r"\bscary\b", r"\bterribl[ey]\b", r"\bhorr(?:ible|ifying)\b",
    r"\bpanic\b", r"\bkhatarnak\b", r"\bsavdhan\b",  # Hindi
]

# Forward / share bait
_FORWARD_WORDS = [
    r"\bforward\s+(?:this|to)\b", r"\bshare\s+(?:this|with|to)\b",
    r"\bsend\s+to\s+everyone\b", r"\btell\s+everyone\b",
    r"\bwhatsapp\b", r"\bviral\b",
]

# Government impersonation patterns
_GOVT_IMPERSONATION = [
    r"\bgovernment\s+(?:has|will|announced|confirmed|passed)\b",
    r"\bRBI\s+(?:governor|announced|confirmed)\b",
    r"\bsarkar\s+ne\b",  # Hindi: "government has"
    r"\bPM\s+Modi\s+(?:announced|said|confirmed)\b",
]


def rule_based_scoring(text):
    # type: (str) -> Dict[str, Any]
    """
    Apply deterministic rule-based penalties to text.
    Returns score (starting from 100) and breakdown list.
    """
    score = 100
    breakdown = []  # type: List[Dict[str, Any]]

    # ── Urgency language ──────────────────────────────────────
    urgency_hits = sum(1 for p in _URGENCY_WORDS if re.search(p, text, re.IGNORECASE))
    if urgency_hits >= 3:
        penalty = -20
        breakdown.append({"reason": "Heavy urgency language detected (%d signals)" % urgency_hits, "penalty": penalty})
        score += penalty
    elif urgency_hits >= 1:
        penalty = -10
        breakdown.append({"reason": "Urgency language detected", "penalty": penalty})
        score += penalty

    # ── Fear / panic language ─────────────────────────────────
    fear_hits = sum(1 for p in _FEAR_WORDS if re.search(p, text, re.IGNORECASE))
    if fear_hits >= 2:
        penalty = -15
        breakdown.append({"reason": "Fear-based emotional language", "penalty": penalty})
        score += penalty
    elif fear_hits == 1:
        penalty = -8
        breakdown.append({"reason": "Mild fear language detected", "penalty": penalty})
        score += penalty

    # ── Forward / share bait ──────────────────────────────────
    fwd_hits = sum(1 for p in _FORWARD_WORDS if re.search(p, text, re.IGNORECASE))
    if fwd_hits >= 1:
        penalty = -10
        breakdown.append({"reason": "Forwarding / share-bait patterns detected", "penalty": penalty})
        score += penalty

    # ── ALL CAPS overuse ──────────────────────────────────────
    alpha_chars = [c for c in text if c.isalpha()]
    if alpha_chars:
        caps_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
        if caps_ratio > 0.5:
            penalty = -10
            breakdown.append({"reason": "Excessive ALL CAPS usage (%.0f%%)" % (caps_ratio * 100), "penalty": penalty})
            score += penalty
        elif caps_ratio > 0.3:
            penalty = -5
            breakdown.append({"reason": "Elevated CAPS usage (%.0f%%)" % (caps_ratio * 100), "penalty": penalty})
            score += penalty

    # ── Exclamation overuse ───────────────────────────────────
    excl_count = text.count("!")
    if excl_count >= 5:
        penalty = -10
        breakdown.append({"reason": "Excessive exclamation marks (%d found)" % excl_count, "penalty": penalty})
        score += penalty
    elif excl_count >= 3:
        penalty = -5
        breakdown.append({"reason": "Multiple exclamation marks (%d found)" % excl_count, "penalty": penalty})
        score += penalty

    # ── Government impersonation ──────────────────────────────
    govt_hits = sum(1 for p in _GOVT_IMPERSONATION if re.search(p, text, re.IGNORECASE))
    if govt_hits >= 1:
        # Check if any credible source URL is present
        has_source = bool(re.search(r"(?:pib\.gov|rbi\.org|gov\.in|official)", text, re.IGNORECASE))
        if not has_source:
            penalty = -15
            breakdown.append({"reason": "Claims government action without official source", "penalty": penalty})
            score += penalty

    # ── No source cited ───────────────────────────────────────
    has_url = bool(re.search(r"https?://\S+", text))
    has_org = bool(re.search(r"(?:according to|source:|reported by|confirmed by)\s", text, re.IGNORECASE))
    if not has_url and not has_org:
        penalty = -10
        breakdown.append({"reason": "No credible source or URL cited in text", "penalty": penalty})
        score += penalty

    # Clamp score
    score = max(0, min(100, score))

    print("[RULES] score=%d | %d penalties" % (score, len(breakdown)))
    for b in breakdown:
        print("  %s → %d" % (b["reason"], b["penalty"]))

    return {"score": score, "breakdown": breakdown}


# ─────────────────────────────────────────────────────────────
#  PROMPT BUILDER (upgraded with source context)
# ─────────────────────────────────────────────────────────────
def build_prompt(text, source_context=""):
    # type: (str, str) -> str
    source_block = ""
    if source_context:
        source_block = "\n\n" + source_context + "\n"

    return """You are SATYA, an AI fact-checker for Indian misinformation.

STRICT RULES:
- Use NO markdown. No asterisks. No bold. No bullet symbols other than "- ".
- Output ONLY the 5 fields below. Nothing before, nothing after.
- Truth Score must be a single integer 0-100.
- Verdict must be exactly one of: Fake / Uncertain / Real
- Score and Verdict MUST match: 0-40=Fake, 41-70=Uncertain, 71-100=Real
- Explanation: 2 sentences max.
- Key Issues: 2-3 lines, each starting with "- "
- Counter Message: 1-2 sentences, WhatsApp-ready, same language as input.
- If search results are provided, reference them in your explanation. Do NOT invent sources.

EXAMPLE OUTPUT (follow this format exactly):
Truth Score: 12
Verdict: Fake
Explanation: This claim has no basis in scientific fact and has been widely debunked. NASA has made no such announcement and the premise violates basic astronomy.
Key Issues:
- No credible source cited
- Contradicts established science
- Uses fear and urgency to drive sharing
Counter Message: This is false. NASA has not made any such announcement. Check nasa.gov for official updates.
%s
Now analyze this content:
%s""" % (source_block, text)


# ─────────────────────────────────────────────────────────────
#  EDGE-CASE DETECTION ENGINE (10 AUDIT ITEMS)
#  Classifies input BEFORE scoring to handle special cases.
# ─────────────────────────────────────────────────────────────

# ── Case 2: Subjective / Opinion keywords ─────────────────
_OPINION_WORDS = [
    r"\bbest\b", r"\bworst\b", r"\bgreatest\b", r"\bterrible\b",
    r"\bamazing\b", r"\bhorrible\b", r"\bfantastic\b", r"\bawful\b",
    r"\bi think\b", r"\bin my opinion\b", r"\bi believe\b", r"\bi feel\b",
    r"\bprobably\b", r"\bmaybe\b", r"\boverrated\b", r"\bunderrated\b",
    r"\bshould be\b", r"\bdeserves\b", r"\bsabse\s+(?:accha|bura)\b",  # Hindi
]

# ── Case 3: Exaggeration / Absolute claim words ──────────
_EXAGGERATION_WORDS = [
    r"\beveryone\b", r"\bnobody\b", r"\balways\b", r"\bnever\b",
    r"\ball\s+(?:people|indians|citizens)\b", r"\b100\s*%\b",
    r"\bguaranteed\b", r"\bproven\b", r"\bdefinitely\b",
    r"\bno one\b", r"\bnothing\b", r"\beverything\b",
    r"\bsab\s+log\b", r"\bkoi\s+nahi\b",  # Hindi: everyone / no one
]

# ── Case 4: Time-sensitive claim indicators ───────────────
_TIME_SENSITIVE_WORDS = [
    r"\bstarting\s+(?:from|next|this)\b", r"\bfrom\s+(?:tomorrow|next)\b",
    r"\bnew\s+(?:rule|law|policy|order)\b", r"\beffective\s+(?:from|immediately)\b",
    r"\bjust\s+(?:announced|passed|released)\b", r"\btoday\b",
    r"\byesterday\b", r"\bkal\s+se\b", r"\baaj\s+se\b",  # Hindi: from tomorrow / today
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}\b",
    r"\b20[2-3]\d\b",  # Year references 2020-2039
]

# ── Case 6: Adversarial / incoherent patterns ────────────
_ADVERSARIAL_PATTERNS = [
    r"(.)\1{5,}",                     # Repeated chars: "aaaaaaa"
    r"(?:[^a-zA-Z\s]{3,})",           # Long special char sequences
    r"(?:true.*false|false.*true)",    # Contradictory in same text
    r"(?:real.*fake|fake.*real)",
]

# ── Case 9: Helpful / PSA message patterns ────────────────
_HELPFUL_PATTERNS = [
    r"\bstay\s+safe\b", r"\bplease\s+(?:be\s+careful|take\s+care)\b",
    r"\bhealth\s+(?:tip|advisory|advisory)\b", r"\bPSA\b",
    r"\breminder\b", r"\bprecaution\b", r"\bsafety\s+(?:tip|measure)\b",
    r"\bwash\s+(?:your\s+)?hands\b", r"\bdrink\s+water\b",
    r"\bdhyan\s+(?:rakh|se)\b", r"\bsavdhani\b",  # Hindi
]


def classify_input(text):
    # type: (str) -> Dict[str, Any]
    """
    Classify input for edge cases BEFORE scoring.
    Returns flags that influence scoring behavior.
    """
    flags = {
        "is_opinion":          False,
        "has_exaggeration":    False,
        "is_time_sensitive":   False,
        "is_adversarial":      False,
        "is_hinglish":         False,
        "is_helpful":          False,
        "is_long_multi_claim": False,
        "tags":                [],   # human-readable tags
    }

    lower = text.lower()

    # ── Case 2: Opinion / subjective ──────────────────────
    opinion_hits = sum(1 for p in _OPINION_WORDS if re.search(p, text, re.IGNORECASE))
    if opinion_hits >= 1:
        flags["is_opinion"] = True
        flags["tags"].append("opinion_detected")
        print("[EDGE] Opinion/subjective language detected (%d hits)" % opinion_hits)

    # ── Case 3: Exaggeration ──────────────────────────────
    exag_hits = sum(1 for p in _EXAGGERATION_WORDS if re.search(p, text, re.IGNORECASE))
    if exag_hits >= 1:
        flags["has_exaggeration"] = True
        flags["tags"].append("exaggeration_detected")
        print("[EDGE] Exaggeration/absolute language detected (%d hits)" % exag_hits)

    # ── Case 4: Time-sensitive ────────────────────────────
    time_hits = sum(1 for p in _TIME_SENSITIVE_WORDS if re.search(p, text, re.IGNORECASE))
    if time_hits >= 1:
        flags["is_time_sensitive"] = True
        flags["tags"].append("time_sensitive")
        print("[EDGE] Time-sensitive claim detected (%d hits)" % time_hits)

    # ── Case 6: Adversarial / incoherent ──────────────────
    adv_hits = sum(1 for p in _ADVERSARIAL_PATTERNS if re.search(p, text, re.IGNORECASE))
    # Also check: very low word diversity (copy-paste spam)
    words = lower.split()
    unique_ratio = len(set(words)) / max(len(words), 1)
    if adv_hits >= 1 or (len(words) > 10 and unique_ratio < 0.3):
        flags["is_adversarial"] = True
        flags["tags"].append("adversarial_text")
        print("[EDGE] Adversarial/incoherent text detected (adv=%d, unique_ratio=%.2f)" % (adv_hits, unique_ratio))

    # ── Case 7: Hinglish detection ────────────────────────
    hindi_chars = len(re.findall(r"[\u0900-\u097F]", text))
    latin_chars = len(re.findall(r"[a-zA-Z]", text))
    hindi_transliterated = len(re.findall(
        r"\b(?:hai|nahi|kya|aur|hoga|tha|thi|abhi|karo|mat|sab|yeh|woh|mein|hum|tum|aap)\b",
        lower
    ))
    if (hindi_chars > 0 and latin_chars > 0) or hindi_transliterated >= 2:
        flags["is_hinglish"] = True
        flags["tags"].append("hinglish")
        print("[EDGE] Hinglish / mixed-language input detected")

    # ── Case 8: Long text / multi-claim ───────────────────
    sentence_count = len(re.split(r"[.!?।]+", text))
    if len(text) > 500 and sentence_count >= 4:
        flags["is_long_multi_claim"] = True
        flags["tags"].append("multi_claim")
        print("[EDGE] Long multi-claim text detected (%d sentences)" % sentence_count)

    # ── Case 9: Helpful / PSA message ─────────────────────
    helpful_hits = sum(1 for p in _HELPFUL_PATTERNS if re.search(p, text, re.IGNORECASE))
    # Also: no urgency/fear overlap
    urgency_present = any(re.search(p, text, re.IGNORECASE) for p in _URGENCY_WORDS)
    if helpful_hits >= 1 and not urgency_present:
        flags["is_helpful"] = True
        flags["tags"].append("helpful_message")
        print("[EDGE] Helpful/PSA message detected (%d hits)" % helpful_hits)

    print("[EDGE] Flags: %s" % flags["tags"])
    return flags


def apply_edge_case_penalties(rule_score, breakdown, flags):
    # type: (int, List[Dict[str, Any]], Dict[str, Any]) -> tuple
    """
    Apply scoring adjustments based on edge-case flags.
    Returns (adjusted_score, updated_breakdown).
    """
    score = rule_score

    # ── Case 3: Exaggeration penalty ──────────────────────
    if flags["has_exaggeration"]:
        penalty = -15
        breakdown.append({
            "reason": "Uses exaggerated/absolute language (ALWAYS, EVERYONE, NEVER, etc.)",
            "penalty": penalty,
            "type": "exaggeration"
        })
        score += penalty

    # ── Case 4: Time-sensitive uncertainty ────────────────
    if flags["is_time_sensitive"]:
        penalty = -10
        breakdown.append({
            "reason": "Contains time-sensitive claims that may be outdated",
            "penalty": penalty,
            "type": "time_sensitive"
        })
        score += penalty

    # ── Case 6: Adversarial text penalty ──────────────────
    if flags["is_adversarial"]:
        penalty = -15
        breakdown.append({
            "reason": "Text contains adversarial patterns (contradictions, spam, incoherence)",
            "penalty": penalty,
            "type": "adversarial"
        })
        score += penalty

    # ── Case 8: Multi-claim notice ────────────────────────
    if flags["is_long_multi_claim"]:
        breakdown.append({
            "reason": "Long text with multiple claims — accuracy may vary per claim",
            "penalty": 0,
            "type": "multi_claim_notice"
        })

    # ── Case 9: Helpful message bonus ─────────────────────
    if flags["is_helpful"]:
        bonus = 10
        breakdown.append({
            "reason": "Appears to be a helpful/safety message (not misinformation)",
            "penalty": bonus,
            "type": "helpful_bonus"
        })
        score += bonus

    score = max(0, min(100, score))
    return score, breakdown


def apply_safety_guardrails(final_score, flags, llm_score, rule_score, source_score):
    # type: (int, Dict[str, Any], int, int, int) -> int
    """
    Case 10: Safety guardrail — prevents extreme scores (0 or 100)
    unless we have HIGH confidence from multiple signals agreeing.

    Case 2: Forces opinion/subjective claims to 50.
    """
    # ── Case 2: Opinion override → always 50 ─────────────
    if flags.get("is_opinion"):
        print("[SAFETY] Opinion detected → forcing score to 50")
        return 50

    # ── Case 10: Extreme score guard ─────────────────────
    if final_score == 100:
        # Only allow 100 if rule AND llm both say it's very credible
        if rule_score < 80 or (llm_score is not None and llm_score < 70):
            adjusted = 85
            print("[SAFETY] Score=100 downgraded to %d (rule=%s, llm=%s — not enough confidence)" % (
                adjusted, rule_score, llm_score
            ))
            return adjusted

    if final_score == 0:
        # Only allow 0 if rule AND llm both say it's fake
        if rule_score > 30 or (llm_score is not None and llm_score > 30):
            adjusted = 15
            print("[SAFETY] Score=0 upgraded to %d (rule=%s, llm=%s — not enough confidence)" % (
                adjusted, rule_score, llm_score
            ))
            return adjusted

    # ── Case 4: Time-sensitive → cap away from extremes ──
    if flags.get("is_time_sensitive"):
        if final_score > 80:
            adjusted = 70
            print("[SAFETY] Time-sensitive claim → capping score from %d to %d" % (final_score, adjusted))
            return adjusted

    return final_score


# ─────────────────────────────────────────────────────────────
#  FACT VALIDATION LAYER
#  Detects simple factual statements and validates them
#  BEFORE the hybrid scoring pipeline runs.
#
#  TRUE  → score=100, verdict=Real   (short-circuit)
#  FALSE → score=0,   verdict=Fake   (short-circuit)
#  UNKNOWN → continue normal pipeline
# ─────────────────────────────────────────────────────────────

# Patterns that indicate a simple factual claim (not misinformation-style text)
_FACT_PATTERNS = [
    # "[Person] is [role] of [place]"
    r"^(.{2,40})\s+(?:is|was|are|were)\s+(?:the\s+)?(.{2,40})\s+of\s+(.{2,40})\.?$",
    # "[Entity] is [fact]" — short declarative
    r"^(.{2,50})\s+(?:is|was|are|were)\s+(.{3,60})\.?$",
    # "[Place] is in [Place]"
    r"^(.{2,40})\s+(?:is|was)\s+(?:in|located in|part of)\s+(.{2,50})\.?$",
    # "[Entity] is called/known as [name]"
    r"^(.{2,40})\s+(?:is|was)\s+(?:called|known as|named)\s+(.{2,50})\.?$",
]

# Max length for fact-check eligibility — long texts are NOT simple facts
_FACT_MAX_LENGTH = 150

# Signals that text is misinformation-style, NOT a factual query
_MISINFO_SIGNALS = [
    r"\burgent\b", r"\bforward\b", r"\bshare\b", r"\bbreaking\b",
    r"\bshocking\b", r"\bwarning\b", r"\!\!", r"\bwhatsapp\b",
    r"\bviral\b", r"\basap\b", r"\bhurry\b",
]


def _is_factual_claim(text):
    # type: (str) -> bool
    """
    Detect if input looks like a simple factual statement.
    Must be short, declarative, and free of misinformation signals.
    """
    # Too long → not a simple fact
    if len(text) > _FACT_MAX_LENGTH:
        return False

    # Contains misinformation signals → not a simple fact
    for pattern in _MISINFO_SIGNALS:
        if re.search(pattern, text, re.IGNORECASE):
            return False

    # Must match at least one factual pattern
    clean = text.strip().rstrip("?")
    for pattern in _FACT_PATTERNS:
        if re.match(pattern, clean, re.IGNORECASE):
            print("[FACT] Pattern matched: %s" % pattern[:60])
            return True

    return False


def _build_fact_check_prompt(text):
    # type: (str) -> str
    """
    Build a minimal, focused prompt for fact validation.
    The LLM must return ONLY: TRUE, FALSE, or UNKNOWN.
    """
    return """You are a fact verification system. Your ONLY job is to determine if the following statement is factually correct.

RULES:
- Reply with EXACTLY one word: TRUE, FALSE, or UNKNOWN
- TRUE = the statement is a well-known, verifiable fact
- FALSE = the statement is factually incorrect
- UNKNOWN = you cannot determine if it is true or false
- Do NOT explain. Do NOT add any other text. Just one word.

Statement: %s

Answer:""" % text


# ─────────────────────────────────────────────────────────────
#  DETERMINISTIC KNOWLEDGE BASE (ISSUE 2)
#  Known entity-role-context facts — no LLM needed.
#  Format: list of (regex_pattern, is_true)
# ─────────────────────────────────────────────────────────────
_KNOWLEDGE_BASE = [
    # ── Current leaders ──────────────────────────────────────
    (r"modi.+(?:prime\s*minister|pm)\s+(?:of\s+)?india", True),
    (r"droupadi\s+murmu.+president\s+(?:of\s+)?india", True),
    (r"trump.+president\s+(?:of\s+)?(?:the\s+)?(?:usa|us|united\s+states|america)", True),
    (r"trump.+(?:prime\s*minister|pm)\s+(?:of\s+)?india", False),
    (r"trump.+president\s+(?:of\s+)?india", False),
    (r"biden.+president\s+(?:of\s+)?(?:the\s+)?(?:usa|us|united\s+states|america)", False),
    (r"xi\s+jinping.+president\s+(?:of\s+)?china", True),
    (r"rishi\s+sunak.+(?:prime\s*minister|pm)\s+(?:of\s+)?(?:uk|britain|england)", False),
    (r"keir\s+starmer.+(?:prime\s*minister|pm)\s+(?:of\s+)?(?:uk|britain|england)", True),

    # ── Key organizations ────────────────────────────────────
    (r"who\s+(?:is|are)\s+(?:a\s+)?(?:world\s+health|health)\s+organi[sz]ation", True),
    (r"nasa\s+(?:is|are)\s+(?:a\s+)?(?:space|national\s+aeronautics)", True),
    (r"rbi\s+(?:is|are)\s+(?:the\s+)?reserve\s+bank\s+(?:of\s+)?india", True),
    (r"isro\s+(?:is|are)\s+(?:the\s+)?indian\s+space", True),

    # ── Capitals ─────────────────────────────────────────────
    (r"(?:new\s+)?delhi\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?india", True),
    (r"washington\s+(?:d\.?c\.?)?\s*(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?(?:the\s+)?(?:usa|us|united\s+states|america)", True),
    (r"london\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?(?:uk|britain|england)", True),
    (r"beijing\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?china", True),
    (r"tokyo\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?japan", True),
    (r"paris\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?france", True),
    (r"mumbai\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?india", False),
    (r"calcutta|kolkata\s+(?:is|are)\s+(?:the\s+)?capital\s+(?:of\s+)?india", False),

    # ── Common facts ─────────────────────────────────────────
    (r"earth\s+(?:is|are)\s+(?:a\s+)?(?:flat|disc)", False),
    (r"earth\s+(?:is|are)\s+(?:round|spheri|a\s+planet|a\s+globe)", True),
    (r"water\s+(?:is|are)\s+(?:made\s+(?:of|from)\s+)?h2o", True),
    (r"sun\s+(?:is|are)\s+(?:a\s+)?star", True),
    (r"moon\s+(?:is|are)\s+(?:a\s+)?(?:planet)", False),
    (r"moon\s+(?:is|are)\s+(?:a\s+)?(?:satellite|natural\s+satellite)", True),
]


def _check_knowledge_base(text):
    # type: (str) -> Optional[bool]
    """
    Check if the input matches any entry in the deterministic knowledge base.
    Returns True (fact is correct), False (fact is wrong), or None (not found).
    """
    lower = text.lower().strip()

    for pattern, is_true in _KNOWLEDGE_BASE:
        if re.search(pattern, lower, re.IGNORECASE):
            print("[KB] Matched: '%s' → %s" % (pattern[:50], is_true))
            return is_true

    print("[KB] No match in knowledge base — will use LLM fallback")
    return None


def detect_and_validate_fact(text):
    # type: (str) -> Dict[str, Any]
    """
    Detect if input is a simple factual statement and validate it.
    Uses DETERMINISTIC knowledge base first, LLM only as fallback.

    Returns:
        {
            "is_fact":    bool,   # whether this was detected as a factual claim
            "validation": str,    # "true" | "false" | "unknown"
            "claim":      str,    # the original text
            "method":     str,    # "knowledge_base" | "llm" | "none"
        }
    """
    result = {
        "is_fact":    False,
        "validation": "unknown",
        "claim":      text,
        "method":     "none",
    }

    # Step 1: Detect if it's a factual claim
    if not _is_factual_claim(text):
        print("[FACT] Not a factual claim — skipping fact validation")
        return result

    result["is_fact"] = True
    print("[FACT] Detected factual claim: '%s'" % text[:80])

    # Step 2: Check DETERMINISTIC knowledge base FIRST
    kb_result = _check_knowledge_base(text)
    if kb_result is not None:
        result["validation"] = "true" if kb_result else "false"
        result["method"] = "knowledge_base"
        print("[FACT] Knowledge base → %s" % result["validation"])
        return result

    # Step 3: LLM fallback for claims NOT in knowledge base
    try:
        prompt = _build_fact_check_prompt(text)
        raw = call_ollama(prompt)
        answer = raw.strip().upper().split()[0] if raw.strip() else "UNKNOWN"

        # Clean up — LLM sometimes adds punctuation
        answer = re.sub(r"[^A-Z]", "", answer)

        print("[FACT] LLM raw='%s' → parsed='%s'" % (raw.strip()[:50], answer))

        if answer == "TRUE":
            result["validation"] = "true"
        elif answer == "FALSE":
            result["validation"] = "false"
        else:
            result["validation"] = "unknown"

        result["method"] = "llm"

    except Exception as exc:
        print("[FACT] LLM fact-check failed: %s — falling back to unknown" % exc)
        result["validation"] = "unknown"

    print("[FACT] Result: is_fact=%s validation=%s method=%s" % (
        result["is_fact"], result["validation"], result["method"]
    ))
    return result


def _build_fact_response(text, validation, sources=None):
    # type: (str, str, Optional[List]) -> Dict[str, Any]
    """
    Build an early-return response for verified factual claims.
    """
    if validation == "true":
        score   = 100
        verdict = "Real"
        explanation = "This is a verified factual statement. The claim is accurate based on established knowledge."
        issues  = "- No issues detected — statement is factually correct."
        counter = "This is correct. You can verify this from official sources."
        breakdown = [
            {"reason": "Detected as simple factual claim", "penalty": 0, "type": "fact_detection"},
            {"reason": "Fact validated as TRUE by AI verification", "penalty": 0, "type": "fact_verified_true"},
        ]
    else:
        score   = 0
        verdict = "Fake"
        explanation = "This statement is factually incorrect. The claim does not match established facts."
        issues  = "- Statement is factually false."
        counter = "This is incorrect. Please check official sources for accurate information."
        breakdown = [
            {"reason": "Detected as simple factual claim", "penalty": 0, "type": "fact_detection"},
            {"reason": "Fact validated as FALSE by AI verification", "penalty": -100, "type": "fact_verified_false"},
        ]

    return {
        "score":          score,
        "verdict":        verdict,
        "explanation":    explanation,
        "issues":         issues,
        "counter":        counter,
        "raw":            "",
        "llm_score":      None,
        "rule_score":     None,
        "source_score":   0,
        "breakdown":      breakdown,
        "sources":        sources or [],
        "source_verdict": "unverified",
        "fact_check": {
            "is_fact":    True,
            "validation": validation,
            "claim":      text,
        }
    }


# ─────────────────────────────────────────────────────────────
#  HYBRID SCORE BLENDER
# ─────────────────────────────────────────────────────────────
RULE_WEIGHT   = 0.60   # PRIMARY signal — deterministic, explainable
LLM_WEIGHT    = 0.30   # SECONDARY signal — AI reasoning
SOURCE_WEIGHT = 0.10   # ADJUSTMENT — source verification

# Source score is now graduated (-20 to +15), normalized to 0-100 for blending:
#   -20 → 0, 0 → 57, +15 → 100  (linear)
SOURCE_MIN = -20
SOURCE_MAX = 15


def blend_scores(rule_score, llm_score, source_score):
    # type: (int, int, int) -> int
    """
    Strict weighted average of rule, LLM, and source scores.
    source_score: -20, 0, or +10 (from derive_source_verdict)

    Returns: int 0–100
    """
    # Normalize source_score to 0–100 scale (linear from SOURCE_MIN..SOURCE_MAX)
    clamped = max(SOURCE_MIN, min(SOURCE_MAX, source_score))
    source_component = int(round((clamped - SOURCE_MIN) / (SOURCE_MAX - SOURCE_MIN) * 100))

    # Strict weighted average — no magic adjustments
    raw = (
        rule_score       * RULE_WEIGHT
        + llm_score      * LLM_WEIGHT
        + source_component * SOURCE_WEIGHT
    )

    final = max(0, min(100, int(round(raw))))

    # ── DEBUG LOGGING (TASK 7) ─────────────────────────────
    print("\n" + "=" * 55)
    print("  SCORE BLENDING")
    print("=" * 55)
    print("  RULE:   %3d  × %.0f%% = %.1f" % (rule_score, RULE_WEIGHT * 100, rule_score * RULE_WEIGHT))
    print("  LLM:    %3d  × %.0f%% = %.1f" % (llm_score, LLM_WEIGHT * 100, llm_score * LLM_WEIGHT))
    print("  SOURCE: %3d  → normalized=%d × %.0f%% = %.1f" % (
        source_score, source_component, SOURCE_WEIGHT * 100, source_component * SOURCE_WEIGHT
    ))
    print("  RAW:    %.2f" % raw)
    print("  FINAL:  %d" % final)
    print("=" * 55 + "\n")

    return final


# ─────────────────────────────────────────────────────────────
#  CONFIDENCE CALCULATOR (ISSUE 4)
#  Measures how much the three signals agree.
# ─────────────────────────────────────────────────────────────
def compute_confidence(rule_score, llm_score, source_score, final_score, edge_flags=None):
    # type: (int, Optional[int], int, int, Optional[Dict]) -> int
    """
    Compute confidence percentage (0–100) based on signal agreement.
    Higher agreement between rule, LLM, and source → higher confidence.
    """
    signals = [rule_score]
    if llm_score is not None:
        signals.append(llm_score)

    # Normalize source to 0-100 scale for comparison
    src_normalized = int(round((max(SOURCE_MIN, min(SOURCE_MAX, source_score)) - SOURCE_MIN) / (SOURCE_MAX - SOURCE_MIN) * 100))
    signals.append(src_normalized)

    # Base confidence: inverse of standard deviation (more spread = less confident)
    mean = sum(signals) / len(signals)
    variance = sum((s - mean) ** 2 for s in signals) / len(signals)
    std_dev = variance ** 0.5

    # Map std_dev to confidence: 0 std_dev → 95%, 50 std_dev → 45%
    base_confidence = max(45, min(95, int(round(95 - std_dev))))

    # Bonus: if all signals agree on direction (all >60 or all <40)
    all_high = all(s >= 60 for s in signals)
    all_low  = all(s <= 40 for s in signals)
    if all_high or all_low:
        base_confidence = min(98, base_confidence + 5)

    # Penalty for edge-case flags that reduce certainty
    if edge_flags:
        if edge_flags.get("is_opinion"):
            base_confidence = min(base_confidence, 50)
        if edge_flags.get("is_time_sensitive"):
            base_confidence = min(base_confidence, 70)
        if edge_flags.get("is_adversarial"):
            base_confidence = min(base_confidence, 55)

    # Penalty if LLM was unavailable
    if llm_score is None:
        base_confidence = min(base_confidence, 65)

    return max(30, min(98, base_confidence))


# ─────────────────────────────────────────────────────────────
#  CONSISTENCY ENFORCER (ISSUE 5)
#  Ensures score, verdict, and explanation don't contradict.
# ─────────────────────────────────────────────────────────────
def ensure_consistency(result):
    # type: (Dict[str, Any]) -> Dict[str, Any]
    """
    Final check: ensure score matches verdict.
    If LLM returned contradictory explanation, fix it.
    """
    score   = result.get("score", 50)
    verdict = result.get("verdict", "Uncertain")
    explanation = result.get("explanation", "")

    # Force verdict to match score (derive_verdict should handle this, but double-check)
    expected_verdict = derive_verdict(score)
    if verdict != expected_verdict:
        print("[CONSISTENCY] Verdict mismatch: was '%s' but score=%d needs '%s'" % (
            verdict, score, expected_verdict
        ))
        result["verdict"] = expected_verdict

    # Check if explanation contradicts the score
    exp_lower = explanation.lower()
    if score >= 70:
        # Score says Real but explanation says fake/false
        if any(w in exp_lower for w in ["fake", "false", "fabricat", "hoax", "misleading", "not true"]):
            print("[CONSISTENCY] Explanation contradicts score=%d — appending correction" % score)
            result["explanation"] = (
                "Based on combined analysis, this claim appears credible. "
                "Rule-based and source checks support its validity."
            )
    elif score <= 30:
        # Score says Fake but explanation says true/verified
        if any(w in exp_lower for w in ["true", "verified", "accurate", "correct", "legitimate"]):
            print("[CONSISTENCY] Explanation contradicts score=%d — appending correction" % score)
            result["explanation"] = (
                "Based on combined analysis, this claim appears unreliable. "
                "Multiple signals indicate potential misinformation."
            )

    return result


# ─────────────────────────────────────────────────────────────
#  MAIN ENDPOINT
# ─────────────────────────────────────────────────────────────
@app.post("/analyze")
async def analyze(request: AnalysisRequest):
    # type: (AnalysisRequest) -> Dict[str, Any]
    text = (request.text or "").strip()

    if not text:
        return dict(list(safe_default("Empty input").items()) + [("error", "Please enter some text.")])

    if len(text) > 5000:
        text = text[:5000]
        print("[WARN] Input truncated to 5000 chars.")

    # ── Step 0: Fact validation (SHORT-CIRCUIT) ───────────────
    #    Simple factual claims get validated directly.
    #    TRUE → 100, FALSE → 0, UNKNOWN → continue pipeline.
    fact_result = detect_and_validate_fact(text)

    if fact_result["is_fact"] and fact_result["validation"] in ("true", "false"):
        print("[ANALYZE] Fact detected and validated as '%s' — short-circuiting pipeline" % fact_result["validation"])
        # Still run source search for enrichment (but don't let it override)
        sources = search_sources(text)
        response = _build_fact_response(text, fact_result["validation"], sources)
        return response

    # ── Step 0.5: Edge-case classification ──────────────────────
    #    Detect opinion, exaggeration, time-sensitivity, etc.
    edge_flags = classify_input(text)

    # ── Step 1: Source verification ───────────────────────────
    sources = search_sources(text)
    source_context = build_source_context(sources)
    source_result  = derive_source_verdict(sources)  # returns dict now
    source_verdict = source_result["verdict"]
    source_score   = source_result["source_score"]

    # ── Case 5: Search failure label ─────────────────────────
    if not sources:
        source_context = ""
        print("[EDGE] No sources found — falling back to rules + AI only")

    # ── Step 2: Rule-based scoring (PRIMARY) ──────────────────
    rule_result = rule_based_scoring(text)
    rule_score  = rule_result["score"]
    breakdown   = rule_result["breakdown"]

    # ── Step 2.5: Apply edge-case penalties ───────────────────
    rule_score, breakdown = apply_edge_case_penalties(rule_score, breakdown, edge_flags)

    # ── Add source-based entry to breakdown (TASK 4) ──────────
    if source_verdict == "supported":
        breakdown.append({
            "reason":  "Sources confirm this claim (trusted + supporting snippets)",
            "penalty": source_score,
            "type":    "source_support"
        })
    elif source_verdict == "contradicted":
        breakdown.append({
            "reason":  "Sources contradict/debunk this claim (fact-check articles found)",
            "penalty": source_score,
            "type":    "source_contradiction"
        })
    elif not sources:
        breakdown.append({
            "reason":  "No external sources could be verified",
            "penalty": 0,
            "type":    "no_sources"
        })
    else:
        breakdown.append({
            "reason":  "Sources found but inconclusive (neither confirming nor debunking)",
            "penalty": 0,
            "type":    "source_neutral"
        })

    # ── Step 3: LLM analysis (with source context) ────────────
    try:
        raw = call_ollama(build_prompt(text, source_context))
    except RuntimeError as exc:
        print("[FATAL] Ollama failed: %s" % exc)
        # LLM unavailable → use rule_score as sole driver
        final_score = max(0, min(100, rule_score + source_score))
        final_score = apply_safety_guardrails(final_score, edge_flags, None, rule_score, source_score)
        fallback = safe_default(str(exc))
        fallback["sources"]          = sources
        fallback["source_verdict"]   = source_verdict
        fallback["source_score"]     = source_score
        fallback["breakdown"]        = breakdown
        fallback["rule_score"]       = rule_score
        fallback["llm_score"]        = None
        fallback["score"]            = final_score
        fallback["verdict"]          = derive_verdict(final_score)
        fallback["fact_check"]       = None
        fallback["edge_case_flags"]  = edge_flags["tags"]
        return fallback
    except Exception as exc:
        print("[FATAL] Unexpected Ollama error: %s" % exc)
        final_score = max(0, min(100, rule_score + source_score))
        final_score = apply_safety_guardrails(final_score, edge_flags, None, rule_score, source_score)
        fallback = safe_default("Unexpected AI error: %s" % exc)
        fallback["sources"]          = sources
        fallback["source_verdict"]   = source_verdict
        fallback["source_score"]     = source_score
        fallback["breakdown"]        = breakdown
        fallback["rule_score"]       = rule_score
        fallback["llm_score"]        = None
        fallback["score"]            = final_score
        fallback["verdict"]          = derive_verdict(final_score)
        fallback["fact_check"]       = None
        fallback["edge_case_flags"]  = edge_flags["tags"]
        return fallback

    # ── Step 4: Parse LLM response ────────────────────────────
    try:
        result = parse_llm_response(raw)
    except Exception as exc:
        print("[FATAL] Parser crashed: %s\nRaw:\n%s" % (exc, raw[:500]))
        final_score = max(0, min(100, rule_score + source_score))
        final_score = apply_safety_guardrails(final_score, edge_flags, None, rule_score, source_score)
        fallback = safe_default("Parser error: %s" % exc)
        fallback["raw"]              = raw
        fallback["sources"]          = sources
        fallback["source_verdict"]   = source_verdict
        fallback["source_score"]     = source_score
        fallback["breakdown"]        = breakdown
        fallback["rule_score"]       = rule_score
        fallback["llm_score"]        = None
        fallback["score"]            = final_score
        fallback["verdict"]          = derive_verdict(final_score)
        fallback["fact_check"]       = None
        fallback["edge_case_flags"]  = edge_flags["tags"]
        return fallback

    # ── Step 5: Blend scores (STRICT FORMULA) ─────────────────
    llm_score    = result["score"]
    final_score  = blend_scores(rule_score, llm_score, source_score)

    # ── Step 6: Safety guardrails (Case 2 + 10) ───────────────
    final_score = apply_safety_guardrails(final_score, edge_flags, llm_score, rule_score, source_score)

    # ── Step 7: Compute confidence (ISSUE 4) ──────────────────
    confidence = compute_confidence(rule_score, llm_score, source_score, final_score, edge_flags)

    # ── Build complete response ───────────────────────────────
    result["llm_score"]        = llm_score
    result["rule_score"]       = rule_score
    result["source_score"]     = source_score
    result["score"]            = final_score
    result["verdict"]          = derive_verdict(final_score)
    result["breakdown"]        = breakdown
    result["sources"]          = sources
    result["source_verdict"]   = source_verdict
    result["fact_check"]       = None  # not a simple factual claim
    result["edge_case_flags"]  = edge_flags["tags"]
    result["confidence"]       = confidence

    # ── Step 8: Consistency check (ISSUE 5) ───────────────────
    result = ensure_consistency(result)

    print("\n[OK] final=%d conf=%d%% (rule=%d × 60%% + llm=%d × 30%% + src=%d × 10%%) | verdict=%s | sources=%d | src_verdict=%s | flags=%s" % (
        final_score, confidence, rule_score, llm_score, source_score,
        result["verdict"], len(sources), source_verdict,
        edge_flags["tags"]
    ))
    return result


# ─────────────────────────────────────────────────────────────
#  HEALTH CHECK
# ─────────────────────────────────────────────────────────────
@app.get("/health")
def health():
    # type: () -> Dict[str, Any]
    data = {
        "satya_api":        "ok",
        "ollama_reachable": False,
        "model_available":  False,
        "working_endpoint": _WORKING_ENDPOINT,
        "models":           [],
        "errors":           []
    }

    try:
        r = requests.get("%s/api/tags" % OLLAMA_HOST, timeout=5)
        if r.status_code == 200:
            data["ollama_reachable"] = True
            data["models"] = [m.get("name", "") for m in r.json().get("models", [])]
        else:
            data["errors"].append("Ollama /api/tags returned %d" % r.status_code)
    except Exception as exc:
        data["errors"].append("Ollama unreachable: %s" % exc)

    if data["ollama_reachable"]:
        base  = OLLAMA_MODEL.split(":")[0]
        data["model_available"] = any(
            OLLAMA_MODEL in n or n.startswith(base)
            for n in data["models"]
        )
        if not data["model_available"]:
            data["errors"].append("Model '%s' not found. Run: ollama pull %s" % (OLLAMA_MODEL, OLLAMA_MODEL))

    data["status"] = "ready" if (
        data["ollama_reachable"]
        and data["model_available"]
        and data["working_endpoint"] is not None
    ) else "degraded"

    return data


# ─────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)