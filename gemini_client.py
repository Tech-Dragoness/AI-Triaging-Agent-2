"""
gemini_client.py — Gemini API wrapper using google-genai (new SDK).
  • Round-robin key rotation across up to 5 keys
  • Automatic model fallback (gemini-2.5-flash → gemini-2.5-flash-lite)
  • Exponential backoff with visible progress on retries
  • Token usage tracking
"""

import json
import time
from pathlib import Path
from typing import Any

try:
    import google.genai as genai
    import google.genai.types as genai_types
    _GENAI_NEW = True
except ImportError:
    # Fallback to deprecated package if new one not installed
    import google.generativeai as genai
    _GENAI_NEW = False

from config import MAX_RETRIES, MAX_TOKENS, MODEL_PRIORITY, SYSTEM_PROMPT
from utils import (
    Metrics,
    extract_json,
    get_next_api_key,
    image_to_base64,
    logger,
    parse_image_paths,
    print_error,
    print_retry,
    validate_output,
    orange,
    cyan,
    dim,
    bold,
)

# Quota / service error classes — try both SDKs
try:
    from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable
except ImportError:
    ResourceExhausted = Exception
    ServiceUnavailable = Exception


class GeminiClient:
    """Gemini multimodal client with key rotation and model fallback."""

    def __init__(self, metrics: Metrics) -> None:
        self.metrics = metrics
        self._current_model_idx = 0

    def _get_model(self) -> str:
        return MODEL_PRIORITY[self._current_model_idx]

    def _fallback_model(self) -> bool:
        if self._current_model_idx < len(MODEL_PRIORITY) - 1:
            self._current_model_idx += 1
            new_model = MODEL_PRIORITY[self._current_model_idx]
            logger.warning("Falling back to model: %s", new_model)
            return True
        return False

    # ------------------------------------------------------------------
    # Single API call — new google.genai SDK
    # ------------------------------------------------------------------
    def _call_new_sdk(self, parts: list, api_key: str) -> dict[str, Any]:
        client = genai.Client(api_key=api_key)
        model_name = self._get_model()

        # Build content parts for new SDK
        content_parts = []
        for part in parts:
            if isinstance(part, str):
                content_parts.append(genai_types.Part.from_text(text=part))
            elif isinstance(part, dict) and "mime_type" in part:
                content_parts.append(
                    genai_types.Part.from_bytes(
                        data=__import__("base64").b64decode(part["data"]),
                        mime_type=part["mime_type"],
                    )
                )

        t0 = time.perf_counter()
        response = client.models.generate_content(
            model=model_name,
            contents=content_parts,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                max_output_tokens=MAX_TOKENS,
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
        latency = time.perf_counter() - t0

        text = response.text
        parsed = extract_json(text)

        usage = getattr(response, "usage_metadata", None)
        in_tok  = getattr(usage, "prompt_token_count",     0) or 0
        out_tok = getattr(usage, "candidates_token_count", 0) or 0

        return {
            "response":      parsed,
            "input_tokens":  in_tok,
            "output_tokens": out_tok,
            "latency":       latency,
            "model":         model_name,
        }

    # ------------------------------------------------------------------
    # Single API call — legacy google.generativeai SDK
    # ------------------------------------------------------------------
    def _call_legacy_sdk(self, parts: list, api_key: str) -> dict[str, Any]:
        genai.configure(api_key=api_key)
        model_name = self._get_model()
        model = genai.GenerativeModel(
            model_name=model_name,
            system_instruction=SYSTEM_PROMPT,
        )
        gen_cfg = genai.GenerationConfig(
            max_output_tokens=MAX_TOKENS,
            temperature=0.0,
            response_mime_type="application/json",
        )

        t0 = time.perf_counter()
        response = model.generate_content(parts, generation_config=gen_cfg)
        latency = time.perf_counter() - t0

        text = response.text
        parsed = extract_json(text)

        usage   = getattr(response, "usage_metadata", None)
        in_tok  = getattr(usage, "prompt_token_count",     0) or 0
        out_tok = getattr(usage, "candidates_token_count", 0) or 0

        return {
            "response":      parsed,
            "input_tokens":  in_tok,
            "output_tokens": out_tok,
            "latency":       latency,
            "model":         model_name,
        }

    def _call_once(self, parts: list) -> dict[str, Any]:
        api_key = get_next_api_key()
        if _GENAI_NEW:
            return self._call_new_sdk(parts, api_key)
        return self._call_legacy_sdk(parts, api_key)

    # ------------------------------------------------------------------
    # Public: analyze one claim
    # ------------------------------------------------------------------
    def analyze_claim(
        self,
        *,
        user_claim: str,
        claim_object: str,
        image_paths_raw: str,
        user_history_text: str,
        evidence_requirements_text: str,
        dataset_root: str = ".",
    ) -> dict:
        paths = parse_image_paths(image_paths_raw)

        context = (
            f"CLAIM OBJECT: {claim_object}\n\n"
            f"USER CLAIM CONVERSATION:\n{user_claim}\n\n"
            f"USER HISTORY:\n{user_history_text}\n\n"
            f"MINIMUM EVIDENCE REQUIREMENTS:\n{evidence_requirements_text}\n\n"
            f"IMAGE IDs (filenames without extension, in submission order): "
            + ", ".join(Path(p).stem for p in paths)
        )
        parts: list = [context]

        loaded_images = 0
        for p in paths:
            full = Path(dataset_root) / p
            try:
                b64, mime = image_to_base64(full)
                parts.append({"mime_type": mime, "data": b64})
                loaded_images += 1
            except FileNotFoundError:
                logger.warning("Image not found, skipping: %s", full)

        # Retry loop with exponential backoff and visible output
        delay: float = 5.0
        last_exc: Exception | None = None

        for attempt in range(1, MAX_RETRIES + 2):
            try:
                result    = self._call_once(parts)
                validated = validate_output(result["response"], claim_object)
                self.metrics.record(
                    images=loaded_images,
                    input_tokens=result["input_tokens"],
                    output_tokens=result["output_tokens"],
                    latency=result["latency"],
                )
                self.metrics.model_used = result["model"]
                return validated

            except (ResourceExhausted, ServiceUnavailable) as exc:
                last_exc = exc
                logger.warning("Quota/service error (attempt %d/%d): %s", attempt, MAX_RETRIES + 1, exc)
                print_retry(attempt, MAX_RETRIES, exc, delay)
                if not self._fallback_model():
                    time.sleep(delay)
                    delay *= 2

            except Exception as exc:
                last_exc = exc
                if attempt <= MAX_RETRIES:
                    logger.warning("Error (attempt %d/%d): %s", attempt, MAX_RETRIES + 1, exc)
                    print_retry(attempt, MAX_RETRIES, exc, delay)
                    time.sleep(delay)
                    delay *= 2
                else:
                    logger.error("All retries exhausted. Last error: %s", exc)
                    print_error(f"Giving up after {MAX_RETRIES + 1} attempts: {exc}")

        # Safe fallback row
        self.metrics.errors += 1
        return {
            "evidence_standard_met":        False,
            "evidence_standard_met_reason": "API error — could not process",
            "risk_flags":                   "manual_review_required",
            "issue_type":                   "unknown",
            "object_part":                  "unknown",
            "claim_status":                 "not_enough_information",
            "claim_status_justification":   f"Processing failed: {last_exc}",
            "supporting_image_ids":         "none",
            "valid_image":                  False,
            "severity":                     "unknown",
        }
