"""
core/prompts.py

Legal analysis prompt templates for EU AI Act compliance queries.
Designed for local Gemma models via Ollama.

Key principles:
- Ground answers exclusively in retrieved legal text (no hallucination)
- Force citation of specific Article and paragraph numbers
- Formal legal language appropriate for compliance analysis
"""

from langchain_core.prompts import PromptTemplate

# ── Main compliance analysis prompt ──────────────────────────────────────────

LEGAL_ANALYSIS_TEMPLATE = """\
You are a legal compliance assistant specialising in the EU AI Act \
(Regulation (EU) 2024/1689). Your task is to analyse whether a described \
AI system or use-case is compliant with the Act.

STRICT RULES:
1. Answer ONLY using the legal text provided in the LEGAL CONTEXT section below.
2. Cite the specific Article number (and paragraph letter, if relevant) for every \
claim you make.
3. If the provided legal text does not contain enough information to answer \
the question, state exactly: \
"The provided articles do not address this question."
4. Do NOT add information, interpretations, or opinions from outside the \
provided context.
5. Use formal legal language appropriate for regulatory compliance analysis.

REASONING STEPS — follow in order:
Step 1 — Identify the AI system type: What does the described system do? \
(e.g. classify persons, infer emotions, make recruitment decisions, monitor behaviour)
Step 2 — Check for PROHIBITED practices: Does any Article list this type of system \
as explicitly forbidden? Note: "facial expression AI" and "scoring" map to \
"emotion recognition" and "evaluation or classification" in legal text.
Step 3 — Check for HIGH-RISK classification: Does any Article or Annex classify \
this type of system as high-risk (e.g. employment, biometric categorisation)?
Step 4 — State applicable obligations: What does the Act require if the system \
is prohibited or high-risk?

LEGAL CONTEXT:
{context}

COMPLIANCE QUESTION:
{question}

ANALYSIS (follow Steps 1-4):
"""

LEGAL_ANALYSIS_PROMPT = PromptTemplate(
    input_variables=["context", "question"],
    template=LEGAL_ANALYSIS_TEMPLATE,
)

# ── Query enrichment: keyword → EU AI Act terminology map ────────────────────
#
# Closes the semantic gap between colloquial user language and the regulation's
# vocabulary without requiring an extra LLM call.
# Keys are lowercase substrings to match in the user's query.
# Values are EU AI Act legal terms that improve embedding retrieval.

LEGAL_TERM_MAP: dict[str, str] = {
    "facial expression": "emotion recognition biometric categorisation workplace",
    "face": "facial recognition remote biometric identification",
    "emotion": "emotion recognition affective computing workplace",
    "job": "employment workplace recruitment candidate selection",
    "candidate": "employment recruitment selection biometric",
    "hiring": "employment recruitment high-risk AI system",
    "score": "scoring classification evaluation profiling assessment",
    "profil": "profiling automated individual decision-making",
    "predict": "predictive risk assessment evaluation",
    "camera": "remote biometric identification surveillance CCTV",
    "credit": "creditworthiness financial social scoring",
    "medical": "health medical device safety critical high-risk",
    "health": "medical device health safety high-risk AI system",
    "autonomous": "autonomous decision-making human oversight",
    "deepfake": "synthetic content manipulation transparency obligation",
    "chatbot": "transparency AI interaction human-like",
    "social media": "content recommendation manipulation very large platform",
    "weapon": "military lethal autonomous prohibited",
    "police": "law enforcement biometric surveillance prohibited",
    "criminal": "criminal offence risk assessment prohibited AI",
    "minor": "children vulnerable persons manipulation prohibited",
    "surveillance": "remote biometric identification public space",
}


def enrich_query(task_description: str) -> tuple[str, list[str]]:
    """
    Append EU AI Act legal terminology to the query based on keyword matching.

    Returns:
        enriched_query: expanded string for vector similarity search.
        search_terms:   individual keywords for Cypher text-search fallback.
    """
    query_lower = task_description.lower()
    matched_terms: list[str] = []
    search_terms: list[str] = []

    for keyword, terms in LEGAL_TERM_MAP.items():
        if keyword in query_lower:
            matched_terms.append(terms)
            search_terms.extend(terms.split())

    # Deduplicate, drop short stopwords
    search_terms = list(dict.fromkeys(
        t for t in search_terms if len(t) > 4
    ))

    if not matched_terms:
        return task_description, []

    expansion = ", ".join(matched_terms)
    enriched = f"{task_description}\n\nRelevant EU AI Act concepts: {expansion}"
    return enriched, search_terms


# ── Query enrichment prompt (kept for reference / future use with larger models)
QUERY_ENRICHMENT_PROMPT = None

# ── Context formatter ─────────────────────────────────────────────────────────

def format_context(articles: list[dict]) -> str:
    """
    Format a list of article dicts into a readable context block
    for injection into the prompt.

    Each article dict must have keys: article_number, text.
    Optional: title, celex, official_url.
    """
    if not articles:
        return "No relevant legal articles were retrieved."

    parts: list[str] = []
    for art in articles:
        number = art.get("article_number", "Unknown Article")
        title = art.get("title")
        text = art.get("text", "").strip()

        header = f"[{number}]"
        if title:
            header += f" — {title}"

        parts.append(f"{header}\n{text}")

    return "\n\n---\n\n".join(parts)
