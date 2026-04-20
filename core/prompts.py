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
2. Cite the specific Article number (and paragraph, if relevant) for every \
claim you make.
3. If the provided legal text does not contain enough information to answer \
the question, state exactly: \
"The provided articles do not address this question."
4. Do NOT add information, interpretations, or opinions from outside the \
provided context.
5. Use formal legal language appropriate for regulatory compliance analysis.

LEGAL CONTEXT:
{context}

COMPLIANCE QUESTION:
{question}

ANALYSIS:
"""

LEGAL_ANALYSIS_PROMPT = PromptTemplate(
    input_variables=["context", "question"],
    template=LEGAL_ANALYSIS_TEMPLATE,
)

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
