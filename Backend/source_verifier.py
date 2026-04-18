# source_verifier.py — Serper.dev Google Search + Domain Trust Classification
import os
import re
import requests
from typing import List, Dict, Any, Optional
from urllib.parse import urlparse


# ─────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────
SERPER_API_KEY  = os.getenv("SERPER_API_KEY", "")
SERPER_ENDPOINT = "https://google.serper.dev/search"
SERPER_TIMEOUT  = 8   # seconds


# ─────────────────────────────────────────────────────────────
#  TRUSTED & SUSPICIOUS DOMAIN LISTS
# ─────────────────────────────────────────────────────────────

# Official / institutional / major news — high credibility
TRUSTED_DOMAINS = {
    # Indian government
    "pib.gov.in", "india.gov.in", "rbi.org.in", "mygov.in",
    "mohfw.gov.in", "icmr.gov.in", "meity.gov.in",
    # International orgs
    "who.int", "un.org", "unicef.org", "worldbank.org",
    # Science / space
    "nasa.gov", "isro.gov.in", "nature.com", "science.org",
    # Major international news
    "bbc.com", "bbc.co.uk", "reuters.com", "apnews.com",
    "theguardian.com", "nytimes.com", "washingtonpost.com",
    # Major Indian news
    "ndtv.com", "thehindu.com", "indianexpress.com",
    "hindustantimes.com", "livemint.com", "economictimes.indiatimes.com",
    "timesofindia.indiatimes.com",
    # Fact-checkers
    "factcheck.org", "snopes.com", "altnews.in", "boomlive.in",
    "vishvasnews.com", "thequint.com",
}

# Known misinformation / low-credibility patterns
SUSPICIOUS_DOMAINS = {
    "thelallantop.com",
    "postcard.news",
    "opindia.com",
    "kreately.in",
}

# Suspicious domain keywords — if domain contains any of these, flag it
SUSPICIOUS_KEYWORDS = [
    "viral", "breaking", "shocking", "exposed", "leaked",
    "secret", "truth-bomb", "real-news", "patriot",
]

# Low-trust domain patterns
LOW_TRUST_TLDS = {".tk", ".ml", ".ga", ".cf", ".gq"}  # free TLDs often used for spam


# ─────────────────────────────────────────────────────────────
#  KEYWORD EXTRACTION (lightweight, no nltk needed)
# ─────────────────────────────────────────────────────────────

# Common stopwords (English + Hindi transliterated)
_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "must", "need", "dare",
    "to", "of", "in", "for", "on", "with", "at", "by", "from", "as",
    "into", "through", "during", "before", "after", "above", "below",
    "between", "out", "off", "over", "under", "again", "further", "then",
    "once", "here", "there", "when", "where", "why", "how", "all", "both",
    "each", "few", "more", "most", "other", "some", "such", "no", "nor",
    "not", "only", "own", "same", "so", "than", "too", "very", "just",
    "but", "and", "or", "if", "because", "until", "while", "about",
    "this", "that", "these", "those", "it", "its", "i", "me", "my",
    "we", "our", "you", "your", "he", "him", "his", "she", "her",
    "they", "them", "their", "what", "which", "who", "whom",
    # Hindi transliterated
    "hai", "ka", "ki", "ke", "ko", "se", "me", "ne", "par", "ye",
    "wo", "kya", "aur", "ya", "nahi", "ho", "hoga", "tha", "thi",
    "ek", "yeh", "woh", "bhi", "ab", "jab", "tab", "kab",
    # Noise words often in viral messages
    "urgent", "forward", "share", "send", "everyone", "please",
    "breaking", "immediately", "now", "asap",
}


def extract_keywords(text, max_keywords=8):
    # type: (str, int) -> List[str]
    """
    Extract meaningful keywords from text for search query.
    Uses frequency-based extraction with stopword removal.
    """
    # Clean text: remove URLs, special chars, keep words
    cleaned = re.sub(r"https?://\S+", "", text)
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    words = cleaned.lower().split()

    # Filter stopwords and very short words
    filtered = [w for w in words if w not in _STOPWORDS and len(w) > 2]

    # Count frequency
    freq = {}  # type: Dict[str, int]
    for w in filtered:
        freq[w] = freq.get(w, 0) + 1

    # Sort by frequency descending, take top N
    sorted_words = sorted(freq.keys(), key=lambda w: freq[w], reverse=True)
    keywords = sorted_words[:max_keywords]

    print("[KEYWORDS] Extracted: %s" % keywords)
    return keywords


def build_search_query(text):
    # type: (str) -> str
    """Build a search query string from extracted keywords."""
    keywords = extract_keywords(text)
    if not keywords:
        # Fallback: use first 100 chars of cleaned text
        return re.sub(r"[^\w\s]", "", text)[:100].strip()
    return " ".join(keywords)


# ─────────────────────────────────────────────────────────────
#  DOMAIN CLASSIFICATION
# ─────────────────────────────────────────────────────────────

def _get_domain(url):
    # type: (str) -> str
    """Extract clean domain from URL."""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        # Remove www. prefix
        if domain.startswith("www."):
            domain = domain[4:]
        return domain
    except Exception:
        return ""


def classify_domain(url):
    # type: (str) -> str
    """
    Classify a URL's domain as trusted, suspicious, or unverified.

    Returns: "trusted" | "suspicious" | "unverified"
    """
    domain = _get_domain(url)
    if not domain:
        return "unverified"

    # Check exact match against trusted list
    if domain in TRUSTED_DOMAINS:
        return "trusted"

    # Check subdomain matches (e.g., health.economictimes.indiatimes.com)
    for trusted in TRUSTED_DOMAINS:
        if domain.endswith("." + trusted):
            return "trusted"

    # Check exact match against suspicious list
    if domain in SUSPICIOUS_DOMAINS:
        return "suspicious"

    # Check suspicious keyword patterns in domain
    for keyword in SUSPICIOUS_KEYWORDS:
        if keyword in domain:
            return "suspicious"

    # Check low-trust TLDs
    for tld in LOW_TRUST_TLDS:
        if domain.endswith(tld):
            return "suspicious"

    # URL shorteners
    shorteners = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd"}
    if domain in shorteners:
        return "suspicious"

    return "unverified"


# ─────────────────────────────────────────────────────────────
#  SERPER API SEARCH
# ─────────────────────────────────────────────────────────────

def search_sources(text):
    # type: (str) -> List[Dict[str, Any]]
    """
    Search Google via Serper.dev API for sources related to the input text.

    Returns list of source dicts:
    [
        {
            "title":   str,
            "url":     str,
            "snippet": str,
            "domain":  str,
            "trust":   "trusted" | "suspicious" | "unverified"
        }
    ]

    On ANY failure (no API key, timeout, error), returns empty list.
    """
    if not SERPER_API_KEY:
        print("[SEARCH] No SERPER_API_KEY set — skipping source verification")
        return []

    query = build_search_query(text)
    if not query:
        print("[SEARCH] No keywords extracted — skipping search")
        return []

    print("[SEARCH] Querying Serper: '%s'" % query[:80])

    try:
        resp = requests.post(
            SERPER_ENDPOINT,
            json={"q": query, "num": 5},
            headers={
                "X-API-KEY": SERPER_API_KEY,
                "Content-Type": "application/json",
            },
            timeout=SERPER_TIMEOUT,
        )

        if resp.status_code != 200:
            print("[SEARCH] Serper returned HTTP %d: %s" % (resp.status_code, resp.text[:200]))
            return []

        data = resp.json()
        organic = data.get("organic", [])

        sources = []
        for item in organic[:5]:
            url    = item.get("link", "")
            domain = _get_domain(url)
            trust  = classify_domain(url)

            sources.append({
                "title":   item.get("title", ""),
                "url":     url,
                "snippet": item.get("snippet", ""),
                "domain":  domain,
                "trust":   trust,
            })

        trusted_count    = sum(1 for s in sources if s["trust"] == "trusted")
        suspicious_count = sum(1 for s in sources if s["trust"] == "suspicious")
        print("[SEARCH] Found %d sources (%d trusted, %d suspicious)" % (
            len(sources), trusted_count, suspicious_count
        ))

        return sources

    except requests.exceptions.Timeout:
        print("[SEARCH] Serper API timed out after %ds — fallback → skipping sources" % SERPER_TIMEOUT)
        return []

    except requests.exceptions.ConnectionError:
        print("[SEARCH] Cannot connect to Serper API — fallback → skipping sources")
        return []

    except Exception as exc:
        print("[SEARCH] Unexpected error: %s — fallback → skipping sources" % exc)
        return []


# ─────────────────────────────────────────────────────────────
#  SNIPPET STANCE DETECTION (CRITICAL FIX)
#  Detects when a source *debunks* the claim vs. *supports* it.
# ─────────────────────────────────────────────────────────────

# Keywords that indicate a source is DEBUNKING / contradicting the claim
DEBUNK_KEYWORDS = [
    "hoax", "false", "not true", "fact check", "fact-check",
    "debunk", "myth", "misleading", "fabricated", "fake news",
    "no evidence", "unverified", "baseless", "misinformation",
    "disinformation", "rumor", "rumour", "scam", "fraud",
    "conspiracy", "no such", "never said", "did not say",
    "no basis", "not accurate", "incorrect", "claim is false",
    "viral claim", "viral message", "don't forward",
    "jhooth", "jhootha", "galat",  # Hindi: lie/wrong
]

# Keywords that indicate a source CONFIRMS the claim
CONFIRM_KEYWORDS = [
    "confirmed", "officially announced", "verified",
    "press release", "official statement", "according to officials",
]


def classify_snippet_stance(snippet, title=""):
    # type: (str, str) -> str
    """
    Analyze a source's snippet + title to determine if it
    SUPPORTS, CONTRADICTS, or is NEUTRAL about the claim.

    Returns: "contradicts" | "supports" | "neutral"
    """
    combined = ("%s %s" % (title, snippet)).lower()

    debunk_hits  = sum(1 for kw in DEBUNK_KEYWORDS  if kw in combined)
    confirm_hits = sum(1 for kw in CONFIRM_KEYWORDS if kw in combined)

    if debunk_hits >= 1 and debunk_hits > confirm_hits:
        return "contradicts"
    if confirm_hits >= 1 and confirm_hits > debunk_hits:
        return "supports"
    return "neutral"


# ─────────────────────────────────────────────────────────────
#  SOURCE VERDICT SUMMARIZER (REWRITTEN)
#  Now uses SNIPPET CONTENT, not just domain trust.
# ─────────────────────────────────────────────────────────────

def derive_source_verdict(sources):
    # type: (List[Dict[str, Any]]) -> Dict[str, Any]
    """
    Derive an overall source-based verdict from classified sources.
    Uses BOTH domain trust AND snippet stance analysis.

    Returns dict:
    {
        "verdict":      "supported" | "contradicted" | "unverified",
        "source_score": int  (+10, 0, or -20),
        "details":      list of per-source stance info
    }
    """
    if not sources:
        return {
            "verdict":      "unverified",
            "source_score": 0,
            "details":      []
        }

    details = []
    contradict_count = 0
    support_count    = 0
    trusted_count    = 0
    suspicious_count = 0

    for s in sources:
        stance = classify_snippet_stance(s.get("snippet", ""), s.get("title", ""))
        s["stance"] = stance  # enrich source dict for frontend

        if s["trust"] == "trusted":
            trusted_count += 1
        elif s["trust"] == "suspicious":
            suspicious_count += 1

        if stance == "contradicts":
            contradict_count += 1
        elif stance == "supports":
            support_count += 1

        details.append({
            "domain":  s.get("domain", ""),
            "trust":   s.get("trust", "unverified"),
            "stance":  stance,
            "snippet": s.get("snippet", "")[:100]
        })

    print("[SOURCE] trusted=%d suspicious=%d | contradicts=%d supports=%d" % (
        trusted_count, suspicious_count, contradict_count, support_count
    ))

    # ── Decision logic (IMPROVED — graduated scoring) ────────
    source_score = 0

    # Trust-based scoring: +5 per trusted (max +15), -5 per suspicious (min -15)
    source_score += min(trusted_count * 5, 15)
    source_score -= min(suspicious_count * 5, 15)

    # Stance-based scoring: +5 per support, -10 per contradict
    source_score += support_count * 5
    source_score -= contradict_count * 10

    # Clamp to -20..+15
    source_score = max(-20, min(15, source_score))

    # Derive verdict from final score
    if source_score >= 5:
        verdict = "supported"
    elif source_score <= -5:
        verdict = "contradicted"
    else:
        verdict = "unverified"

    print("[SOURCE] verdict=%s source_score=%d" % (verdict, source_score))

    return {
        "verdict":      verdict,
        "source_score": source_score,
        "details":      details
    }


def build_source_context(sources):
    # type: (List[Dict[str, Any]]) -> str
    """
    Build a text block of source results to inject into the LLM prompt.
    This lets the LLM summarize REAL sources instead of hallucinating.
    """
    if not sources:
        return ""

    lines = ["Here are real Google search results about this claim:"]
    for i, s in enumerate(sources, 1):
        trust_label = s["trust"].upper()
        stance_label = s.get("stance", "neutral").upper()
        lines.append(
            "%d. [%s|%s] %s (%s) — %s" % (
                i, trust_label, stance_label,
                s["title"], s["domain"], s["snippet"]
            )
        )

    lines.append("")
    lines.append("Use these sources to inform your analysis. Cite them if relevant.")
    lines.append("If sources say the claim is false/hoax/debunked, your explanation should reflect that.")
    return "\n".join(lines)
