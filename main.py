"""
main.py  –  Entry point for the HackerRank Orchestrate support triage agent.

Usage:
    python main.py [--input PATH] [--output PATH] [--data-dir PATH] [--top-k N]

Defaults:
    --input    ../support_tickets/support_tickets.csv
    --output   ../support_tickets/output.csv
    --data-dir ../data
"""

import os
import sys
import argparse
import time
import csv
import shutil
from pathlib import Path
from datetime import datetime

# ── Terminal helpers ──────────────────────────────────────────────────────────

def _tw() -> int:
    """Current terminal width, clamped to sane range."""
    return max(60, min(shutil.get_terminal_size(fallback=(80, 24)).columns, 120))

def _hr(char="─"):
    print(char * _tw())

def _hr_thin():
    _hr("─")

def _center(text: str):
    print(text.center(_tw()))

# ANSI colours – fall back gracefully on Windows without colorama

def _supports_color() -> bool:
    """Return True if the terminal likely supports ANSI color codes."""
    # Explicitly opted out
    if os.environ.get("NO_COLOR"):
        return False
    # Not a real TTY (e.g. piped to a file)
    if not hasattr(sys.stdout, "isatty") or not sys.stdout.isatty():
        return False
    # Windows: enable ANSI via kernel if possible
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
            return True
        except Exception:
            return False
    return True

_NO_COLOR = not _supports_color()

def _c(code: str, text: str) -> str:
    if _NO_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"

def green(t):  return _c("32", t)
def yellow(t): return _c("33", t)
def red(t):    return _c("31", t)
def cyan(t):   return _c("36", t)
def bold(t):   return _c("1",  t)
def dim(t):    return _c("2",  t)
def blue(t):   return _c("34", t)
def magenta(t):return _c("35", t)

STATUS_ICON  = {"replied": green("✓ replied "), "escalated": yellow("↑ escalated")}
TYPE_COLOUR  = {
    "product_issue":   cyan,
    "feature_request": blue,
    "bug":             red,
    "invalid":         dim,
}

COMPANY_COLOUR = {
    "HackerRank": lambda t: _c("92", t),   # bright green
    "Claude":     lambda t: _c("96", t),   # bright cyan
    "Visa":       lambda t: _c("93", t),   # bright yellow
    None:         lambda t: _c("95", t),   # bright magenta (unknown)
}

def _spinner_frames():
    return ["⠋","⠙","⠹","⠸","⠼","⠴","⠦","⠧","⠇","⠏"]

def _progress_bar(done: int, total: int, width: int = 30) -> str:
    frac = done / max(total, 1)
    filled = int(frac * width)
    bar = "█" * filled + "░" * (width - filled)
    pct = int(frac * 100)
    return f"[{cyan(bar)}] {pct:3d}%"


# ── Startup banner ────────────────────────────────────────────────────────────

# Wide logo (≥100 cols)
_LOGO_WIDE = r"""

    ██████╗ ██████╗  ██████╗██╗  ██╗███████╗███████╗████████╗██████╗  █████╗ ████████╗███████╗
    ██╔═══██╗██╔══██╗██╔════╝██║  ██║██╔════╝██╔════╝╚══██╔══╝██╔══██╗██╔══██╗╚══██╔══╝██╔════╝
    ██║   ██║██████╔╝██║     ███████║█████╗  ███████╗   ██║   ██████╔╝███████║   ██║   █████╗
    ██║   ██║██╔══██╗██║     ██╔══██║██╔══╝  ╚════██║   ██║   ██╔══██╗██╔══██║   ██║   ██╔══╝
    ╚██████╔╝██║  ██║╚██████╗██║  ██║███████╗███████║   ██║   ██║  ██║██║  ██║   ██║   ███████╗
     ╚═════╝ ╚═╝  ╚═╝ ╚═════╝╚═╝  ╚═╝╚══════╝╚══════╝   ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝   ╚══════╝
"""

# Medium logo (≥70 cols)
_LOGO_MEDIUM = r"""
   ___  ____  ____ _  _ ____ ____ ___ ____ ____ ___  ____
   |  \ |__/ |    |__| |___ [__   |  |__/ |__| |__] |___
   |__/ |  \ |___ |  | |___ ___]  |  |  \ |  | |__] |___
"""

# Small logo (<70 cols)
_LOGO_SMALL = r"""

   [ ORCHESTRATE ]
"""

def _print_banner():
    tw = _tw()
    _hr("═")
    print()
    _center(bold("  HackerRank Orchestrate – Support Triage Agent  "))
    print()
    _center(_c("2", f"LLM: Google Gemini (free tier)  •  {datetime.now():%Y-%m-%d %H:%M}"))
    print()

    # Pick logo tier based on terminal width
    if tw >= 100:
        logo_lines = [l for l in _LOGO_WIDE.splitlines() if l.strip()]
    elif tw >= 70:
        logo_lines = [l for l in _LOGO_MEDIUM.splitlines() if l.strip()]
    else:
        logo_lines = [l for l in _LOGO_SMALL.splitlines() if l.strip()]

    for line in logo_lines:
        print(_c("92", line))

    print()
    _hr("═")
    print()

# ── Step headers ─────────────────────────────────────────────────────────────

def _step(n: int, total: int, label: str):
    print(f"\n{bold(cyan(f'[{n}/{total}]'))} {bold(label)}")

# ── Per-ticket display ────────────────────────────────────────────────────────

def _print_ticket_header(idx: int, total: int, issue: str, subject: str, company: str | None):
    tw = _tw()
    num_str = bold(f"Ticket {idx:02d}/{total}")
    def _company_str(company: str | None) -> str:
        colour_fn = COMPANY_COLOUR.get(company, lambda t: _c("95", t))
        label = company if company else "unknown company"
        return colour_fn(f"[{label}]")
    co_str = _company_str(company)
    subj_str = dim(f'"{subject}"') if subject and subject != "nan" else ""
    print(f"\n  {num_str}  {co_str}  {subj_str}")

    # Issue preview — wrap to terminal width
    preview = issue.replace("\n", " ").strip()
    max_len = tw - 6
    if len(preview) > max_len:
        preview = preview[:max_len - 1] + "…"
    print(f"  {dim('Issue:')} {preview}")

def _print_ticket_result(result: dict, used_llm: bool, elapsed: float):
    status      = result.get("status", "?")
    area        = result.get("product_area", "?")
    rtype       = result.get("request_type", "?")
    response    = result.get("response", "")
    just        = result.get("justification", "")

    icon   = STATUS_ICON.get(status, status)
    colour = TYPE_COLOUR.get(rtype, lambda x: x)
    src = yellow("rule") if not used_llm else cyan("LLM")
    time_s = dim(f"{elapsed:.1f}s")

    # Status line
    print(f"  {icon}  {bold(area)}  {dim('·')}  {colour(rtype)}  {dim('·')}  {src}  {dim('·')}  {time_s}")

    # Response snippet (first 120 chars)
    snippet = response.replace("\n", " ").strip()
    tw = _tw() - 6
    if len(snippet) > tw:
        snippet = snippet[:tw - 1] + "…"
    if snippet:
        print(f"  {dim('↳')} {dim(snippet)}")

    # Justification (dimmed, truncated)
    just_short = just.replace("\n", " ").strip()
    if len(just_short) > tw:
        just_short = just_short[:tw - 1] + "…"
    if just_short:
        print(f"  {dim('  ' + just_short)}")


# ── Summary table ─────────────────────────────────────────────────────────────

def _print_summary(results: list[dict], total_time: float, output_path: str, llm_calls: int):
    tw = _tw()
    replied   = sum(1 for r in results if r.get("status") == "replied")
    escalated = sum(1 for r in results if r.get("status") == "escalated")
    by_type   = {}
    for r in results:
        t = r.get("request_type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1

    print()
    _hr("═")
    _center(bold("  Run Complete  "))
    _hr("─")

    # Two-column stats
    col = tw // 2
    stats_left = [
        ("Tickets processed", str(len(results))),
        ("  ✓  Replied",      green(str(replied))),
        ("  ↑  Escalated",    yellow(str(escalated))),
    ]
    stats_right = [
        ("LLM calls made",    cyan(str(llm_calls))),
        ("Rule short-circuits", yellow(str(len(results) - llm_calls))),
        ("Total time",        f"{total_time:.1f}s"),
    ]
    for (lk, lv), (rk, rv) in zip(stats_left, stats_right):
        left  = f"  {lk:<28} {bold(lv)}"
        right = f"  {rk:<28} {bold(rv)}"
        print(f"{left:<{col}}{right}")

    _hr("─")

    # Request-type breakdown bar
    type_order = ["product_issue", "feature_request", "bug", "invalid"]
    print(f"  {'Request types':<20}", end="")
    for t in type_order:
        c = by_type.get(t, 0)
        if c:
            colour = TYPE_COLOUR.get(t, lambda x: x)
            print(f"  {colour(t)}: {bold(str(c))}", end="")
    print()

    _hr("─")
    print(f"  {bold('Output written to:')}  {green(output_path)}")
    _hr("═")
    print()


# ── Dotenv loader (unchanged) ─────────────────────────────────────────────────

def _load_dotenv():
    env_path = Path(__file__).parent / ".env"
    if not env_path.exists():
        return
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key   = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_load_dotenv()

import pandas as pd

from corpus import load_corpus
from retriever import Retriever
from classifier import (
    detect_company, has_escalation_signal, detect_request_type,
    is_out_of_scope, is_trivial, is_hard_escalation,
)
from agent import run_agent

OUTPUT_COLS = ["Issue", "Subject", "Company", "status", "product_area", "response", "justification", "request_type"]

_COMPANY_DEFAULT_AREA = {
    "HackerRank": "General Support",
    "Claude":     "General Support",
    "Visa":       "General Support",
}

INTER_TICKET_DELAY = 4.0


# ── Arg parsing (unchanged) ───────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="Support Triage Agent")
    p.add_argument("--input",    default="../support_tickets/support_tickets.csv")
    p.add_argument("--output",   default="../support_tickets/output.csv")
    p.add_argument("--data-dir", default="../data")
    p.add_argument("--top-k",    type=int, default=5)
    return p.parse_args()


# ── Env validation (enhanced messages, same logic) ───────────────────────────

def validate_env():
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key or key == "YOUR_GEMINI_API_KEY_HERE":
        print()
        print(red("  ✗  GEMINI_API_KEY is not set or still has the placeholder value."))
        print()
        print(bold("  How to fix:"))
        print()
        print(cyan("  Option 1 – .env file (recommended):"))
        print("    Create  code/.env  and add:")
        print(dim("      GEMINI_API_KEY=AIza..."))
        print(dim("      GEMINI_API_KEY_2=AIza...   ← optional extra free-tier key"))
        print()
        print(cyan("  Option 2 – environment variable:"))
        print(dim("    macOS/Linux :  export GEMINI_API_KEY=AIza..."))
        print(dim("    Windows CMD :  set    GEMINI_API_KEY=AIza..."))
        print(dim("    PowerShell  :  $env:GEMINI_API_KEY='AIza...'"))
        print()
        sys.exit(1)
    # Mask key in display
    masked = key[:8] + "..." + key[-4:]
    print(f"  {green('✓')} API key loaded  {dim(masked)}")


# ── process_ticket (100% unchanged logic) ────────────────────────────────────

def process_ticket(row: pd.Series, retriever: Retriever, top_k: int) -> tuple[dict, bool]:
    """
    Run the full pipeline for one ticket row.
    Returns (result_dict, llm_was_called).
    llm_was_called=False means we short-circuited; no API quota used.
    """
    issue            = str(row.get("Issue", "")).strip()
    subject          = str(row.get("Subject", "")).strip()
    declared_company = str(row.get("Company", "")).strip()

    if declared_company.lower() in ("nan", "none", ""):
        declared_company = None

    # ── Step 1: Rule-based pre-classification ────────────────────────────────
    company          = detect_company(issue, subject, declared_company)
    pre_escalate     = has_escalation_signal(issue, subject)
    hard_escalate    = is_hard_escalation(issue, subject)
    pre_request_type = detect_request_type(issue, subject)
    trivial          = is_trivial(issue)
    out_of_scope     = is_out_of_scope(issue, company)

    # ── Short-circuit: trivial messages ──────────────────────────────────────
    if trivial:
        return {
            "status":        "replied",
            "product_area":  "General Support",
            "response": (
                "Thank you for reaching out! This support channel is here to help with "
                "HackerRank, Claude (by Anthropic), and Visa queries. Feel free to ask "
                "if you have any questions about these services."
            ),
            "justification": "Message is trivial/conversational with no actionable support request.",
            "request_type":  "invalid",
        }, False

    # ── Step 2: Retrieval ────────────────────────────────────────────────────
    query      = f"{subject} {issue}"
    retrieved  = retriever.retrieve(query, company_hint=company, top_k=top_k)
    top_score  = retrieved[0][1] if retrieved else 0.0

    # ── Short-circuit: out of scope with no corpus match ─────────────────────
    if out_of_scope and top_score < 0.01:
        return {
            "status":        "replied",
            "product_area":  "General Support",
            "response": (
                "Thank you for reaching out! This support channel covers HackerRank, "
                "Claude (by Anthropic), and Visa only. Your inquiry doesn't appear to fall "
                "within these areas. Please contact the appropriate support team for assistance."
            ),
            "justification": "Issue is outside the scope of the three supported companies; no relevant corpus content found.",
            "request_type":  "invalid",
        }, False

    # ── Step 2b: Retrieval confidence gate ───────────────────────────────────
    if top_score < 0.05 and not pre_escalate and not hard_escalate:
        default_area = _COMPANY_DEFAULT_AREA.get(company or "", "General Support")
        return {
            "status":        "escalated",
            "product_area":  default_area,
            "response": (
                "We don't have enough information in our knowledge base to address "
                "this safely. A human agent will review your ticket and follow up shortly."
            ),
            "justification": (
                "Low confidence: retrieval score below threshold; escalating to avoid "
                "an unsupported or hallucinated response. Source: none (no corpus match)."
            ),
            "request_type": pre_request_type,
        }, False

    # ── Step 3: LLM agent (Gemini free tier) ─────────────────────────────────
    result = run_agent(
        issue=issue,
        subject=subject,
        company=company,
        retrieved_docs=retrieved,
        pre_escalate=pre_escalate,
        pre_request_type=pre_request_type,
    )

    # Hard-escalation override: LLM cannot un-escalate these cases
    if hard_escalate:
        result["status"] = "escalated"
        if "prompt injection" not in result.get("justification", "").lower():
            result["justification"] = (
                result.get("justification", "") +
                " [Hard-escalated: sensitive or injection-risk pattern detected.]"
            ).strip()

    return result, True


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    args = parse_args()

    _print_banner()

    # ── Env / API key ─────────────────────────────────────────────────────────
    validate_env()

    # ── Step 1: Load corpus ───────────────────────────────────────────────────
    _step(1, 4, f"Loading corpus from  {dim(args.data_dir)}")
    t0   = time.time()
    docs = load_corpus(args.data_dir)
    print(f"  {green('✓')} {bold(str(len(docs)))} documents loaded  {dim(f'({time.time()-t0:.1f}s)')}")

    # ── Step 2: Build index ───────────────────────────────────────────────────
    _step(2, 4, "Building TF-IDF index")
    t0        = time.time()
    retriever = Retriever(docs)
    print(f"  {green('✓')} Index ready  {dim(f'({time.time()-t0:.1f}s)')}")

    # ── Step 3: Read tickets ──────────────────────────────────────────────────
    _step(3, 4, f"Reading tickets from  {dim(args.input)}")
    try:
        try:
            df = pd.read_csv(args.input, encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(args.input, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        print(f"\n  {red('✗')} Input file not found: {args.input}")
        sys.exit(1)

    total = len(df)
    print(f"  {green('✓')} {bold(str(total))} tickets found")

    # Estimate time
    # (rule-only tickets take ~0s; assume ~60% will hit LLM as a rough guide)
    est_llm   = int(total * 0.60)
    est_secs  = est_llm * INTER_TICKET_DELAY
    est_str   = f"~{int(est_secs // 60)}m {int(est_secs % 60)}s" if est_secs >= 60 else f"~{int(est_secs)}s"
    print(f"  {dim('Est. time (60% LLM assumed):')} {est_str}  {dim(f'(delay: {INTER_TICKET_DELAY}s/LLM call)')}")

    # ── Step 4: Process ───────────────────────────────────────────────────────
    _step(4, 4, "Processing tickets")
    _hr_thin()

    results    : list[dict] = []
    llm_calls  : int        = 0
    run_start  = time.time()

    for idx, row in df.iterrows():
        issue   = str(row.get("Issue",   "")).strip()
        subject = str(row.get("Subject", "")).strip()
        company = detect_company(issue, subject, str(row.get("Company", "")))

        _print_ticket_header(idx + 1, total, issue, subject, company)

        t_start = time.time()
        try:
            result, used_llm = process_ticket(row, retriever, args.top_k)
        except Exception as e:
            print(f"  {red('✗ ERROR:')} {e}")
            result = {
                "status":        "escalated",
                "product_area":  "Error",
                "response":      "An internal error occurred. Escalating to human agent.",
                "justification": f"Processing error: {str(e)[:100]}",
                "request_type":  "product_issue",
            }
            used_llm = False

        elapsed = time.time() - t_start
        _print_ticket_result(result, used_llm, elapsed)
        results.append(result)

        if used_llm:
            llm_calls += 1

        # Progress bar
        done_pct = _progress_bar(idx + 1, total)
        elapsed_total = time.time() - run_start
        if llm_calls > 0:
            avg_llm = (elapsed_total - (len(results) - llm_calls) * 0.05) / llm_calls
            remaining_llm = max(0, int((total - (idx + 1)) * 0.60))
            eta = remaining_llm * INTER_TICKET_DELAY
            eta_str = f"ETA {int(eta//60)}m{int(eta%60):02d}s" if eta >= 60 else f"ETA {int(eta)}s"
        else:
            eta_str = ""
        print(f"  {done_pct}  {dim(eta_str)}")

        if used_llm:
            # Show a brief "waiting" indicator during the rate-limit sleep
            for i in range(int(INTER_TICKET_DELAY)):
                frames = _spinner_frames()
                sys.stdout.write(f"\r  {cyan(frames[i % len(frames)])} {dim(f'Rate-limit pause… {int(INTER_TICKET_DELAY)-i}s')}")
                sys.stdout.flush()
                time.sleep(1)
            # Sleep remaining fraction
            time.sleep(INTER_TICKET_DELAY - int(INTER_TICKET_DELAY))
            sys.stdout.write("\r" + " " * 40 + "\r")
            sys.stdout.flush()

    # ── Write output ──────────────────────────────────────────────────────────
    _hr_thin()
    print(f"\n  {cyan('↓')} Writing output to  {bold(args.output)} …")
    output_rows = []
    for idx, (_, row) in enumerate(df.iterrows()):
        r = results[idx]
        output_rows.append({
            "Issue":         row.get("Issue", ""),
            "Subject":       row.get("Subject", ""),
            "Company":       row.get("Company", ""),
            "status":        r.get("status",        "escalated"),
            "product_area":  r.get("product_area",  "Unknown"),
            "response":      r.get("response",       ""),
            "justification": r.get("justification",  ""),
            "request_type":  r.get("request_type",   "product_issue"),
        })

    out_df = pd.DataFrame(output_rows)
    # utf-8-sig: writes UTF-8 BOM so Excel opens with correct encoding automatically
    out_df.to_csv(args.output, index=False, quoting=csv.QUOTE_ALL, encoding="utf-8-sig")
    print(f"  {green('✓')} Saved.")

    # ── Summary ───────────────────────────────────────────────────────────────
    _print_summary(results, time.time() - run_start, args.output, llm_calls)


if __name__ == "__main__":
    main()