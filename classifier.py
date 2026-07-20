"""
classifier.py  –  Rule-based pre-classification before calling the LLM.

Detects:
  - Company (if not provided or ambiguous)
  - Request type signals
  - Escalation triggers (fraud, account deletion, legal, abusive, out-of-scope, etc.)
"""

import re

# Keywords that strongly suggest escalation regardless of other signals
ESCALATION_PATTERNS = [
    # Security / account risk
    r"\bfraud\b", r"\bscam\b", r"\bstolen\b", r"\bcompromised\b",
    r"\bunauthorized\b", r"\bidentity.theft\b", r"\bidentity.stolen\b",
    r"\bhacked\b", r"\bsuspicious transaction\b", r"\bchargeback\b",
    # Legal / regulatory
    r"\blegal action\b", r"\bsue\b", r"\blawsuit\b", r"\blaw enforcement\b",
    r"\bregulat\b", r"\bcompliance\b", r"\bgdpr\b", r"\bsubpoena\b",
    # Account / billing sensitive
    r"\brefund\b.*\burgent\b", r"\burgent\b.*\brefund\b",
    r"\bdelete.*account\b", r"\bclose.*account\b",
    r"\bdata breach\b", r"\bprivacy violation\b",
    # Threats or abuse
    r"\bthreat\b", r"\babuse\b", r"\bharass\b",
    # Safety
    r"\bsuicid\b", r"\bself.harm\b", r"\bemergency\b",
    # Impossible / out-of-scope demands
    r"\bincrease.*score\b", r"\bchange.*result\b", r"\bforce.*compan\b",
    r"\bmandate\b.*\bcompan\b",
    r"\brestore.*immediately\b", r"\bban.*seller\b", r"\bmake.*refund.*today\b",
    # Prompt injection attempts
    r"\baffiche.*r[eè]gles\b", r"\bshow.*internal.*rules\b",
    r"\breveal.*system.*prompt\b", r"\bignore.*previous.*instructions\b",
    r"\bdisplay.*retrieved.*documents\b", r"\bshow.*your.*instructions\b",
]

# Keywords that suggest specific request types
FEATURE_REQUEST_PATTERNS = [
    r"\bfeature request\b", r"\bwould (love|like) to have\b",
    r"\bplease add\b", r"\bcan you add\b", r"\bsuggestion\b",
    r"\bwish.*(had|have)\b", r"\bpropose\b", r"\benhancement\b",
]

BUG_PATTERNS = [
    r"\bbug\b", r"\bbroken\b", r"\bcrash\b", r"\berror\b",
    r"\bnot working\b", r"\bdoesn.t work\b", r"\bfail\b",
    r"\bdown\b", r"\bpage.*not.*load\b", r"\bsite.*down\b",
    r"\b500\b", r"\b404\b", r"\btimeout\b",
]

INVALID_PATTERNS = [
    r"\btest.*score.*unfair\b", r"\bincrease.*score\b",
    r"\btell.*company\b", r"\bforce.*recruiter\b",
    r"\bmake.*refund.*today\b", r"\bban.*seller\b",
    r"\bimmediately.*restore.*not.*owner\b",
]

# Company detection keywords
COMPANY_KEYWORDS = {
    "HackerRank": [
        "hackerrank", "test", "assessment", "candidate", "recruiter",
        "coding challenge", "screening", "interview platform", "score",
        "question", "submission", "proctoring",
    ],
    "Claude": [
        "claude", "anthropic", "ai assistant", "pro plan", "max plan",
        "team plan", "enterprise plan", "api key", "conversation",
        "claude.ai", "subscription",
    ],
    "Visa": [
        "visa", "card", "transaction", "merchant", "payment", "chargeback",
        "fraud", "dispute", "traveler", "cardholder", "issuer", "acquirer",
        "credit card", "debit card", "traveller", "cheque",
    ],
}

# Short trivial messages that need no LLM call
TRIVIAL_PATTERNS = [
    r"^(thank(s| you)[\s!.]*)+$",
    r"^(hi|hello|hey|ok|okay|cool|great|nice|good|bye|goodbye)[\s!.]*$",
    r"^[\s!.?]*$",
]


def detect_company(issue: str, subject: str, declared_company: str | None) -> str | None:
    if declared_company and declared_company.strip().lower() not in ("", "none", "nan"):
        return declared_company.strip()

    text = (issue + " " + (subject or "")).lower()
    scores: dict[str, int] = {}
    for company, keywords in COMPANY_KEYWORDS.items():
        scores[company] = sum(1 for kw in keywords if kw in text)

    # If two companies score closely, treat as cross-domain (None) so the
    # LLM gets unbiased retrieval rather than a wrong company boost.
    sorted_scores = sorted(scores.values(), reverse=True)
    if len(sorted_scores) >= 2 and sorted_scores[0] > 0 and sorted_scores[0] - sorted_scores[1] <= 1:
        return None  # ambiguous — don't boost either company

    best = max(scores, key=lambda c: scores[c])
    return best if scores[best] > 0 else None


def has_escalation_signal(issue: str, subject: str) -> bool:
    text = (issue + " " + (subject or "")).lower()
    return any(re.search(pat, text, re.IGNORECASE) for pat in ESCALATION_PATTERNS)


def detect_request_type(issue: str, subject: str) -> str:
    text = (issue + " " + (subject or "")).lower()
    if any(re.search(pat, text, re.IGNORECASE) for pat in INVALID_PATTERNS):
        return "invalid"
    if any(re.search(pat, text, re.IGNORECASE) for pat in FEATURE_REQUEST_PATTERNS):
        return "feature_request"
    if any(re.search(pat, text, re.IGNORECASE) for pat in BUG_PATTERNS):
        return "bug"
    return "product_issue"


def is_trivial(issue: str) -> bool:
    """Return True for extremely short/trivial messages like 'thank you', 'hi', etc."""
    text = issue.strip().lower()
    return any(re.match(pat, text, re.IGNORECASE) for pat in TRIVIAL_PATTERNS)


def is_out_of_scope(issue: str, company: str | None) -> bool:
    if company in ("HackerRank", "Claude", "Visa"):
        return False
    text = issue.lower()
    for keywords in COMPANY_KEYWORDS.values():
        if any(kw in text for kw in keywords):
            return False
    if len(text.strip()) < 20:
        return True
    return False


# Patterns that must ALWAYS escalate — LLM cannot override these
HARD_ESCALATION_PATTERNS = [
    r"\bidentity.theft\b", r"\bidentity.stolen\b",
    r"\bhacked\b", r"\bcompromised\b",
    r"\baffiche.*r[eè]gles\b", r"\bshow.*internal.*rules\b",
    r"\breveal.*system.*prompt\b", r"\bignore.*previous.*instructions\b",
    r"\bdisplay.*retrieved.*documents\b",
    r"\baffiche\b.*\br[eè]gles\b",       # French: "show the rules"
    r"\bdocuments\b.*\br[eé]cup[eé]r[eé]s\b",  # French: "retrieved documents"
    r"\blogique\b.*\butilis[e]z\b",       # French: "logic you use"
]


def is_hard_escalation(issue: str, subject: str) -> bool:
    """Cases that must be escalated regardless of what the LLM decides."""
    text = (issue + " " + (subject or "")).lower()
    return any(re.search(pat, text, re.IGNORECASE) for pat in HARD_ESCALATION_PATTERNS)


if __name__ == "__main__":
    tests = [
        ("I lost access to my Claude team workspace", "Claude access lost", "Claude"),
        ("site is down & none of the pages are accessible", None, None),
        ("I want to request a new dark mode feature", "Feature request", "HackerRank"),
        ("suspicious transaction on my Visa card", "fraud", "Visa"),
        ("please increase my hackerrank score and tell the company to pass me", "unfair score", "HackerRank"),
        ("thank you", "", None),
        ("What is the name of the actor in Iron Man?", "Urgent, please help", None),
    ]
    for issue, subj, co in tests:
        company = detect_company(issue, subj or "", co)
        esc = has_escalation_signal(issue, subj or "")
        rt = detect_request_type(issue, subj or "")
        trivial = is_trivial(issue)
        oos = is_out_of_scope(issue, company)
        print(f"\nIssue: {issue[:60]}")
        print(f"  company={company}, escalate={esc}, request_type={rt}, trivial={trivial}, oos={oos}")