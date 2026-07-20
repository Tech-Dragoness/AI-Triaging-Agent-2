"""
utils.py — Shared utilities: API key rotation, image encoding,
output validation, logging helpers, and colorized terminal output.
"""

import base64
import itertools
import json
import logging
import os
import re
import sys
import shutil
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Color / terminal helpers
# ---------------------------------------------------------------------------

def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if not hasattr(sys.stdout, "isatty") or not sys.stdout.isatty():
        return True   # still emit colors when redirected (user will see in terminal)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleMode(ctypes.windll.kernel32.GetStdHandle(-11), 7)
            return True
        except Exception:
            return False
    return True


_NO_COLOR = not _supports_color()


def _c(code: str, text: str) -> str:
    if _NO_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


# Semantic color palette — all clearly visible on black backgrounds
def green(t):       return _c("92", t)      # bright green  — success / supported
def yellow(t):      return _c("93", t)      # bright yellow — warning / not_enough_info
def red(t):         return _c("91", t)      # bright red    — error / contradicted
def cyan(t):        return _c("96", t)      # bright cyan   — info / processing
def blue(t):        return _c("94", t)      # bright blue   — section headers
def magenta(t):     return _c("95", t)      # bright magenta— metrics / special
def white(t):       return _c("97", t)      # bright white  — key labels
def dim(t):         return _c("2",  t)      # dim           — secondary text
def bold(t):        return _c("1",  t)      # bold          — emphasis
def orange(t):      return _c("33", t)      # orange/yellow — retries / caution

# Claim status → color mapping
CLAIM_STATUS_COLOR = {
    "supported":             green,
    "contradicted":          red,
    "not_enough_information": yellow,
}

CLAIM_STATUS_ICON = {
    "supported":             "✓",
    "contradicted":          "✗",
    "not_enough_information": "?",
}


def _tw() -> int:
    return max(60, min(shutil.get_terminal_size(fallback=(100, 24)).columns, 140))


def _hr(char="─"):
    print(char * _tw())


def _center(text: str):
    # strip ANSI for length calculation
    clean = re.sub(r"\033\[[0-9;]+m", "", text)
    pad = max(0, (_tw() - len(clean)) // 2)
    print(" " * pad + text)


# ---------------------------------------------------------------------------
# Banner / logo
# ---------------------------------------------------------------------------

_LOGO_WIDE = r"""
    ██████╗ ██████╗  ██████╗██╗  ██╗███████╗███████╗████████╗██████╗  █████╗ ████████╗███████╗
    ██╔═══██╗██╔══██╗██╔════╝██║  ██║██╔════╝██╔════╝╚══██╔══╝██╔══██╗██╔══██╗╚══██╔══╝██╔════╝
    ██║   ██║██████╔╝██║     ███████║█████╗  ███████╗   ██║   ██████╔╝███████║   ██║   █████╗
    ██║   ██║██╔══██╗██║     ██╔══██║██╔══╝  ╚════██║   ██║   ██╔══██╗██╔══██║   ██║   ██╔══╝
    ╚██████╔╝██║  ██║╚██████╗██║  ██║███████╗███████║   ██║   ██║  ██║██║  ██║   ██║   ███████╗
     ╚═════╝ ╚═╝  ╚═╝ ╚═════╝╚═╝  ╚═╝╚══════╝╚══════╝   ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝   ╚══════╝
"""

_LOGO_MEDIUM = r"""
   ___  ____  ____ _  _ ____ ____ ___ ____ ____ ___  ____
   |  \ |__/ |    |__| |___ [__   |  |__/ |__| |__] |___
   |__/ |  \ |___ |  | |___ ___]  |  |  \ |  | |__] |___
"""

_LOGO_SMALL = "\n   [ ORCHESTRATE ]\n"


def print_banner(subtitle: str = "Multi-Modal Evidence Review"):
    from datetime import datetime
    tw = _tw()
    _hr("═")
    print()
    _center(bold(f"  HackerRank Orchestrate — {subtitle}  "))
    print()
    _center(dim(f"Model: Gemini 2.5 Flash  •  {datetime.now():%Y-%m-%d %H:%M}"))
    print()

    if tw >= 100:
        logo_lines = [l for l in _LOGO_WIDE.splitlines() if l.strip()]
    elif tw >= 70:
        logo_lines = [l for l in _LOGO_MEDIUM.splitlines() if l.strip()]
    else:
        logo_lines = [l for l in _LOGO_SMALL.splitlines() if l.strip()]

    for line in logo_lines:
        print(_c("92", line))   # bright green logo

    print()
    _hr("═")
    print()


def _progress_bar(done: int, total: int, width: int = 28) -> str:
    frac = done / max(total, 1)
    filled = int(frac * width)
    bar = "█" * filled + "░" * (width - filled)
    pct = int(frac * 100)
    return f"[{cyan(bar)}] {pct:3d}%"


def print_claim_header(idx: int, total: int, user_id: str, claim_object: str, image_paths_raw: str):
    preview = image_paths_raw[:70] + ("…" if len(image_paths_raw) > 70 else "")
    print()
    _hr("─")
    print(
        f"  {bold(cyan(f'[{idx}/{total}]'))}  "
        f"{white('user=')+bold(user_id)}  "
        f"{dim('·')}  "
        f"{white('object=')+bold(magenta(claim_object))}  "
        f"{dim('·')}  "
        f"{dim('images=')+dim(preview)}"
    )


def print_claim_result(idx: int, total: int, claim_status: str, issue_type: str,
                       object_part: str, severity: str, risk_flags: str,
                       elapsed: float):
    status_color = CLAIM_STATUS_COLOR.get(claim_status, white)
    icon = CLAIM_STATUS_ICON.get(claim_status, "·")

    status_str  = bold(status_color(f"{icon} {claim_status.upper()}"))
    issue_str   = cyan(issue_type)
    part_str    = magenta(object_part)
    sev_color   = {"high": red, "medium": orange, "low": green, "none": dim}.get(severity, dim)
    sev_str     = sev_color(f"severity={severity}")
    time_str    = dim(f"{elapsed:.1f}s")

    # Risk flags summary
    flag_list = [f for f in risk_flags.split(";") if f and f != "none"]
    flags_str = ""
    if flag_list:
        flags_str = f"  {orange('⚑')} {orange('; '.join(flag_list))}"

    print(
        f"  {bold('→')} {status_str}  "
        f"{dim('issue=')+issue_str}  "
        f"{dim('part=')+part_str}  "
        f"{sev_str}  "
        f"{time_str}"
        f"{flags_str}"
    )


def print_retry(attempt: int, max_retries: int, exc: Exception, delay: float):
    print(
        f"  {orange('↻')} {orange(f'Retry {attempt}/{max_retries}')}  "
        f"{dim(str(exc)[:80])}  "
        f"{dim(f'→ waiting {delay:.0f}s…')}"
    )


def print_error(msg: str):
    print(f"  {red('✗')} {red(f'ERROR: {msg}')}")


def print_pipeline_summary(metrics_summary: dict, elapsed: float, output_path: str):
    tw = _tw()
    print()
    _hr("═")
    _center(bold("  Pipeline Complete  "))
    _hr("─")

    col = tw // 2
    left = [
        ("Claims processed",  bold(str(metrics_summary["total_calls"]))),
        ("Images analyzed",   bold(cyan(str(metrics_summary["total_images"])))),
        ("Errors",            bold(red(str(metrics_summary["errors"]))) if metrics_summary["errors"] else bold(green("0"))),
    ]
    right = [
        ("Input tokens",      magenta(str(metrics_summary["input_tokens"]))),
        ("Output tokens",     magenta(str(metrics_summary["output_tokens"]))),
        ("Avg latency",       dim(f"{metrics_summary['avg_latency_s']}s")),
    ]
    for (lk, lv), (rk, rv) in zip(left, right):
        l_str = f"  {white(lk):<30} {lv}"
        r_str = f"  {white(rk):<30} {rv}"
        print(f"{l_str:<{col}}{r_str}")

    _hr("─")
    print(f"  {bold('Total time:')}  {bold(green(f'{elapsed:.1f}s'))}")
    print(f"  {bold('Output written to:')}  {bold(green(output_path))}")
    _hr("═")
    print()


# ---------------------------------------------------------------------------
# Logging — colored console output
# ---------------------------------------------------------------------------

class ColorFormatter(logging.Formatter):
    COLORS = {
        logging.DEBUG:    dim,
        logging.INFO:     cyan,
        logging.WARNING:  orange,
        logging.ERROR:    red,
        logging.CRITICAL: lambda t: bold(red(t)),
    }

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelno, white)
        levelname = color(f"[{record.levelname}]")
        time_str = dim(self.formatTime(record, "%H:%M:%S"))
        msg = record.getMessage()
        return f"{time_str} {levelname} {msg}"


def _setup_logger() -> logging.Logger:
    log = logging.getLogger("evidence_review")
    log.setLevel(logging.INFO)
    if not log.handlers:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(ColorFormatter())
        log.addHandler(h)
    log.propagate = False
    return log


logger = _setup_logger()


# ---------------------------------------------------------------------------
# API key pool — round-robin across up to 5 keys
# ---------------------------------------------------------------------------
def _load_api_keys() -> list[str]:
    env_names = [
        "GEMINI_API_KEY",
        "GEMINI_API_KEY_2",
        "GEMINI_API_KEY_3",
        "GEMINI_API_KEY_4",
        "GEMINI_API_KEY_5",
    ]
    keys = [os.getenv(k, "").strip() for k in env_names]
    keys = [k for k in keys if k]
    if not keys:
        raise EnvironmentError(
            "No GEMINI_API_KEY found. Set at least GEMINI_API_KEY in your .env file."
        )
    logger.info("Loaded %d API key(s).", len(keys))
    return keys


_KEY_POOL: list[str] = []
_key_cycle: itertools.cycle | None = None


def get_next_api_key() -> str:
    global _KEY_POOL, _key_cycle
    if not _KEY_POOL:
        _KEY_POOL = _load_api_keys()
        _key_cycle = itertools.cycle(_KEY_POOL)
    return next(_key_cycle)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------
SUPPORTED_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def image_to_base64(image_path: str | Path) -> tuple[str, str]:
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Image not found: {path}")
    suffix = path.suffix.lower()
    mime = SUPPORTED_MIME.get(suffix, "image/jpeg")
    data = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    return data, mime


def extract_image_id(image_path: str) -> str:
    return Path(image_path).stem


def parse_image_paths(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(";") if p.strip()]


# ---------------------------------------------------------------------------
# JSON extraction
# ---------------------------------------------------------------------------
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def extract_json(text: str) -> dict:
    m = _JSON_FENCE_RE.search(text)
    candidate = m.group(1).strip() if m else text.strip()
    start = candidate.find("{")
    end = candidate.rfind("}") + 1
    if start == -1 or end == 0:
        raise ValueError(f"No JSON object found in response:\n{text[:400]}")
    return json.loads(candidate[start:end])


# ---------------------------------------------------------------------------
# Output schema validation & coercion
# ---------------------------------------------------------------------------
from config import (
    ALLOWED_CLAIM_STATUS,
    ALLOWED_ISSUE_TYPES,
    ALLOWED_OBJECT_PARTS,
    ALLOWED_RISK_FLAGS,
    ALLOWED_SEVERITY,
)


def _coerce(value: str, allowed: set[str], fallback: str) -> str:
    v = str(value).strip().lower()
    return v if v in allowed else fallback


def validate_output(raw: dict, claim_object: str) -> dict:
    obj = claim_object.lower()
    allowed_parts = ALLOWED_OBJECT_PARTS.get(obj, ALLOWED_OBJECT_PARTS["car"])

    evidence_met = bool(raw.get("evidence_standard_met", False))
    valid_image  = bool(raw.get("valid_image", False))

    issue_type   = _coerce(raw.get("issue_type",   "unknown"), ALLOWED_ISSUE_TYPES, "unknown")
    object_part  = _coerce(raw.get("object_part",  "unknown"), allowed_parts, "unknown")
    claim_status = _coerce(raw.get("claim_status", "not_enough_information"), ALLOWED_CLAIM_STATUS, "not_enough_information")
    severity     = _coerce(raw.get("severity",     "unknown"), ALLOWED_SEVERITY, "unknown")

    raw_flags   = str(raw.get("risk_flags", "none"))
    flags       = [f.strip().lower() for f in raw_flags.split(";") if f.strip()]
    clean_flags = [f for f in flags if f in ALLOWED_RISK_FLAGS]
    risk_flags  = ";".join(clean_flags) if clean_flags else "none"

    return {
        "evidence_standard_met":        evidence_met,
        "evidence_standard_met_reason": str(raw.get("evidence_standard_met_reason", "")).strip(),
        "risk_flags":                   risk_flags,
        "issue_type":                   issue_type,
        "object_part":                  object_part,
        "claim_status":                 claim_status,
        "claim_status_justification":   str(raw.get("claim_status_justification", "")).strip(),
        "supporting_image_ids":         str(raw.get("supporting_image_ids", "none")).strip(),
        "valid_image":                  valid_image,
        "severity":                     severity,
    }


# ---------------------------------------------------------------------------
# Exponential backoff
# ---------------------------------------------------------------------------
def retry_with_backoff(fn, max_retries: int = 3, base_delay: float = 5.0):
    delay = base_delay
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 2):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt <= max_retries:
                print_retry(attempt, max_retries, exc, delay)
                time.sleep(delay)
                delay *= 2
            else:
                print_error(f"All {max_retries + 1} attempts failed.")
    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Metrics collector
# ---------------------------------------------------------------------------
class Metrics:
    def __init__(self) -> None:
        self.total_calls:  int         = 0
        self.total_images: int         = 0
        self.input_tokens: int         = 0
        self.output_tokens: int        = 0
        self.latencies:    list[float] = []
        self.errors:       int         = 0
        self.model_used:   str         = ""

    def record(self, *, images=0, input_tokens=0, output_tokens=0, latency=0.0):
        self.total_calls  += 1
        self.total_images += images
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.latencies.append(latency)

    @property
    def avg_latency(self) -> float:
        return sum(self.latencies) / len(self.latencies) if self.latencies else 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "total_calls":   self.total_calls,
            "total_images":  self.total_images,
            "input_tokens":  self.input_tokens,
            "output_tokens": self.output_tokens,
            "avg_latency_s": round(self.avg_latency, 2),
            "errors":        self.errors,
            "model_used":    self.model_used,
        }
