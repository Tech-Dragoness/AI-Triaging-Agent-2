"""
config.py — Central configuration, allowed values, and system prompt for
the Multi-Modal Evidence Review system.
"""

# ---------------------------------------------------------------------------
# Model settings
# ---------------------------------------------------------------------------
MODEL_PRIORITY = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]
MODEL = MODEL_PRIORITY[0]          # overridden at runtime if quota exhausted
MAX_TOKENS = 2048
MAX_RETRIES = 3
RETRY_DELAY = 5                    # seconds; doubled on each retry (backoff)

# ---------------------------------------------------------------------------
# Paths (relative to repo root)
# ---------------------------------------------------------------------------
DATASET_DIR = "dataset"
CLAIMS_CSV = f"{DATASET_DIR}/claims.csv"
SAMPLE_CLAIMS_CSV = f"{DATASET_DIR}/sample_claims.csv"
USER_HISTORY_CSV = f"{DATASET_DIR}/user_history.csv"
EVIDENCE_REQ_CSV = f"{DATASET_DIR}/evidence_requirements.csv"
OUTPUT_CSV = "output.csv"
EVALUATION_REPORT = "evaluation/evaluation_report.md"

# ---------------------------------------------------------------------------
# Allowed output values (used for validation and schema enforcement)
# ---------------------------------------------------------------------------
ALLOWED_CLAIM_STATUS = {"supported", "contradicted", "not_enough_information"}

ALLOWED_ISSUE_TYPES = {
    "dent", "scratch", "crack", "glass_shatter", "broken_part",
    "missing_part", "torn_packaging", "crushed_packaging",
    "water_damage", "stain", "none", "unknown",
}

ALLOWED_OBJECT_PARTS = {
    "car": {
        "front_bumper", "rear_bumper", "door", "hood", "windshield",
        "side_mirror", "headlight", "taillight", "fender",
        "quarter_panel", "body", "unknown",
    },
    "laptop": {
        "screen", "keyboard", "trackpad", "hinge", "lid", "corner",
        "port", "base", "body", "unknown",
    },
    "package": {
        "box", "package_corner", "package_side", "seal", "label",
        "contents", "item", "unknown",
    },
}

ALLOWED_RISK_FLAGS = {
    "none", "blurry_image", "cropped_or_obstructed", "low_light_or_glare",
    "wrong_angle", "wrong_object", "wrong_object_part", "damage_not_visible",
    "claim_mismatch", "possible_manipulation", "non_original_image",
    "text_instruction_present", "user_history_risk", "manual_review_required",
}

ALLOWED_SEVERITY = {"none", "low", "medium", "high", "unknown"}

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are an expert damage-claim review agent. You receive:
1. The user's claim conversation (chat transcript).
2. One or more images submitted as evidence (provided as base64 inline).
3. The claim object type: car, laptop, or package.
4. The user's claim history summary.
5. The minimum image evidence requirements for this claim type.

Your task is to return ONLY a valid JSON object — no markdown fences, no
prose before or after — with exactly these fields:

{
  "evidence_standard_met": <true|false>,
  "evidence_standard_met_reason": "<short reason>",
  "risk_flags": "<semicolon-separated flags or 'none'>",
  "issue_type": "<one of the allowed issue types>",
  "object_part": "<one of the allowed object parts for this claim_object>",
  "claim_status": "<supported|contradicted|not_enough_information>",
  "claim_status_justification": "<concise image-grounded explanation>",
  "supporting_image_ids": "<semicolon-separated img IDs or 'none'>",
  "valid_image": <true|false>,
  "severity": "<none|low|medium|high|unknown>"
}

RULES:
- Base your decision primarily on what is VISIBLE in the images.
- user history adds risk context only; it cannot override clear visual evidence.
- evidence_standard_met = true only if the image set is sufficient to evaluate.
- valid_image = true if the images are usable for automated review.
- supporting_image_ids uses the filename without extension (e.g., img_1).
- risk_flags must only use the exact tokens listed; separate multiple with ";".
- If the relevant part is visible with no damage, use issue_type="none".
- Use "unknown" when you genuinely cannot determine a value.

ALLOWED VALUES:
claim_status: supported | contradicted | not_enough_information
issue_type: dent | scratch | crack | glass_shatter | broken_part | missing_part | torn_packaging | crushed_packaging | water_damage | stain | none | unknown
car object_part: front_bumper | rear_bumper | door | hood | windshield | side_mirror | headlight | taillight | fender | quarter_panel | body | unknown
laptop object_part: screen | keyboard | trackpad | hinge | lid | corner | port | base | body | unknown
package object_part: box | package_corner | package_side | seal | label | contents | item | unknown
risk_flags: none | blurry_image | cropped_or_obstructed | low_light_or_glare | wrong_angle | wrong_object | wrong_object_part | damage_not_visible | claim_mismatch | possible_manipulation | non_original_image | text_instruction_present | user_history_risk | manual_review_required
severity: none | low | medium | high | unknown
"""
