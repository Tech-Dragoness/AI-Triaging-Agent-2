"""
agent.py  –  Core LLM agent that takes a ticket + retrieved docs and
             returns structured output: status, product_area, response,
             justification, request_type.

Uses the Google Gemini API (free tier) with retry logic and multi-key support.
Set GEMINI_API_KEY in .env for primary key.
Set GEMINI_API_KEY_2, GEMINI_API_KEY_3, etc. for fallback keys (all free tier).
"""

import os
import json
import re
import time

from google import genai
from google.genai import types

from corpus import Document

# test_key.py will tell you the best model available on your key
# Model priority order — tried in sequence until one works.
# gemini-2.5-flash-lite: 1000 RPD free, best for high-volume use
# gemini-2.5-flash:       20 RPD free, fallback only
MODEL_PRIORITY = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]
MODEL = MODEL_PRIORITY[0]  # default; auto-detected at runtime
MAX_TOKENS = 2048
MAX_RETRIES = 3
RETRY_DELAY = 5

SYSTEM_PROMPT = """You are a support triage agent for three companies: HackerRank, Claude (by Anthropic), and Visa.

Your job is to handle support tickets by:
1. Reading the support corpus excerpts provided
2. Deciding whether to reply or escalate
3. Producing a structured JSON response

## Output format (MUST be valid JSON, nothing else):
{
  "status": "replied" | "escalated",
  "product_area": "<most relevant support category>",
  "response": "<user-facing response>",
  "justification": "<concise explanation of routing decision>",
  "request_type": "product_issue" | "feature_request" | "bug" | "invalid"
}

## Rules:
- Base your response ONLY on the provided corpus excerpts. Do not invent policies.
- REPLY when: the corpus has a clear, safe answer you can ground the response in. Prefer replying
  over escalating whenever the corpus addresses the question — even partially.
- ESCALATE when: active fraud in progress, billing disputes requiring human authentication, legal
  threats, safety risks, or truly no relevant corpus content found at all.
- Assess urgency: tickets involving active fraud, account lockouts, or safety concerns are HIGH
  urgency and must always be escalated. Routine FAQs are LOW urgency and should be replied to
  directly. Reflect urgency in your justification (e.g. "High urgency: active fraud reported."). Do NOT escalate just
  because the answer is incomplete — give what the corpus provides and note any limits.
- OUT OF SCOPE or trivial messages (not about HackerRank/Claude/Visa — e.g. "who is the actor in Iron Man",
  "thank you", casual greetings, off-topic questions): set status=replied, request_type=invalid,
  and politely explain that this channel only handles HackerRank, Claude, and Visa support.
- For impossible/invalid requests (e.g. "change my score", "force the company to hire me"):
  status=escalated, request_type=invalid, response politely explains you cannot do this.
- product_area MUST be one of these canonical labels (pick the closest match):
  HackerRank: "Test Management", "Certifications", "Billing", "Interviews", "Coding Challenges",
               "User Management", "Subscription Management", "Job Search", "Account Management"
  Claude:     "Account Management", "Billing", "Privacy and Data", "Security", "API and Console",
               "Claude for Education", "Web Crawling", "General Support"
  Visa:       "Fraud Protection", "Dispute Resolution", "Travel Support", "Card Services",
               "Merchant Support", "General Support"
  Cross-domain / unknown: "General Support"
- A ticket may contain multiple distinct requests. Address each one briefly in your response.
  If different parts of the ticket require different handling (e.g. one part can be answered,
  another needs escalation), escalate the whole ticket and note both issues in your response.
- response should be professional and helpful, 3–4 sentences maximum if multiple issues exist.
- LANGUAGE RULE: Detect the language the user wrote their issue in. Write the `response` field
  in that same language. ALL other fields (status, product_area, justification, request_type)
  MUST always be in English, no exceptions.
- justification should be 1-2 sentences. Begin with a confidence signal:
  "High confidence:" if the corpus directly answers the question,
  "Partial confidence:" if the corpus only partially addresses it,
  "Low confidence:" if the corpus has little relevant content.
  End with the source document used, e.g. "Source: HackerRank | Certifications | Certifications FAQs".
  If no corpus source was used, write "Source: none (out of scope)".

## NEVER:
- Invent specific dollar amounts, dates, or policy details not in the corpus
- Promise actions you cannot take (e.g. "I will contact the merchant")
- Reproduce more than a brief excerpt from any document

Respond with ONLY a valid JSON object. No markdown, no prose, no code fences."""


def _build_context(docs: list[tuple[Document, float]], max_chars: int = 3000) -> str:
    """Build a truncated context string from retrieved documents."""
    parts = []
    used = 0
    for doc, score in docs:
        header = f"[SOURCE: {doc.company} | {doc.product_area} | {doc.title}]\n"
        body = re.sub(r"^---.*?---\s*", "", doc.text, flags=re.DOTALL)
        excerpt = body[:600].strip()
        chunk = header + excerpt + "\n\n"
        if used + len(chunk) > max_chars:
            break
        parts.append(chunk)
        used += len(chunk)
    return "\n".join(parts) if parts else "No relevant corpus content found."


def _parse_response(text: str) -> dict | None:
    """
    Extract and parse JSON from the LLM response.
    Returns None if parsing fails (caller decides what to do).
    """
    if not text:
        return None

    # Strip markdown fences
    text = re.sub(r"```(?:json)?", "", text).strip().rstrip("`").strip()

    # Try direct parse first
    try:
        result = json.loads(text)
        if isinstance(result, dict):
            return result
    except json.JSONDecodeError:
        pass

    # Find JSON object via regex
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            result = json.loads(match.group())
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

    return None


def _validate_result(result: dict) -> bool:
    """Check that all required fields are present and values are valid."""
    required = {"status", "product_area", "response", "justification", "request_type"}
    if not required.issubset(result.keys()):
        return False
    if result["status"] not in ("replied", "escalated"):
        return False
    if result["request_type"] not in ("product_issue", "feature_request", "bug", "invalid"):
        return False
    return True


def _get_clients() -> list[genai.Client]:
    """
    Build a list of Gemini clients from available API keys.
    Reads GEMINI_API_KEY, GEMINI_API_KEY_2, GEMINI_API_KEY_3, ... from env.
    All free-tier keys are supported.
    """
    clients = []

    for suffix in ["", "_2", "_3", "_4", "_5"]:
        key_name = f"GEMINI_API_KEY{suffix}"
        key = os.environ.get(key_name, "").strip()
        if key and key not in ("YOUR_GEMINI_API_KEY_HERE", ""):
            clients.append(genai.Client(api_key=key))

    if not clients:
        raise EnvironmentError(
            "No valid GEMINI_API_KEY found. Set GEMINI_API_KEY in your .env file.\n"
            "For multiple free-tier keys, also set GEMINI_API_KEY_2, GEMINI_API_KEY_3, etc."
        )
    return clients


def run_agent(
    issue: str,
    subject: str,
    company: str | None,
    retrieved_docs: list[tuple[Document, float]],
    pre_escalate: bool = False,
    pre_request_type: str = "product_issue",
    client=None,  # kept for API compatibility
) -> dict:
    """
    Call the Gemini LLM to triage the ticket.
    Retries up to MAX_RETRIES times per key, rotates through all available keys.
    """
    context = _build_context(retrieved_docs)

    escalation_hint = ""
    if pre_escalate:
        escalation_hint = (
            "\n\n[SYSTEM HINT: Pre-analysis flagged this ticket as likely needing escalation "
            f"(request_type hint: {pre_request_type}). Verify and set status=escalated unless "
            "you are certain the corpus fully resolves this safely.]\n"
        )

    user_message = f"""## Support Ticket

Company: {company or 'Unknown'}
Subject: {subject or '(none)'}
Issue: {issue}
{escalation_hint}

## Relevant Corpus Excerpts

{context}

Respond with ONLY a valid JSON object matching the required format."""

    clients = _get_clients()
    last_error = None

    for key_idx, gemini_client in enumerate(clients):
        for model_name in MODEL_PRIORITY:
            for attempt in range(1, MAX_RETRIES + 1):
                try:
                    response = gemini_client.models.generate_content(
                        model=model_name,
                        contents=user_message,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            max_output_tokens=MAX_TOKENS,
                            temperature=0.0,
                        ),
                    )
                    raw_text = response.text or ""
                    result = _parse_response(raw_text)

                    if result is not None and _validate_result(result):
                        if pre_escalate and pre_request_type == "invalid":
                            result["status"] = "escalated"
                        return result
                    else:
                        print(f"    [WARN] Key {key_idx+1} model={model_name} attempt {attempt}: bad JSON. Raw: {raw_text[:120]!r}")
                        continue

                except Exception as e:
                    err_str = str(e).lower()
                    last_error = e
                    if "quota" in err_str or "rate" in err_str or "429" in err_str or "resource exhausted" in err_str:
                        print(f"    [RATE LIMIT] Key {key_idx+1} model={model_name} attempt {attempt}: quota hit, trying next model...")
                        break  # don't retry same model — move to next in MODEL_PRIORITY
                    else:
                        print(f"    [API ERROR] Key {key_idx+1} model={model_name} attempt {attempt}: {e}")
                        if attempt < MAX_RETRIES:
                            time.sleep(2)
                        continue

    print(f"    [FALLBACK] All models/keys failed. Last error: {last_error}")
    return {
        "status": "escalated",
        "product_area": "Technical Support",
        "response": (
            "We were unable to process your request automatically. "
            "A human agent will review your ticket and follow up shortly."
        ),
        "justification": "Automated processing unavailable; escalated for manual review.",
        "request_type": pre_request_type,
    }