"""
test_key.py  –  Quick smoke test. Run from inside code/
Usage: python test_key.py
"""
import os
from pathlib import Path

# Load .env
env_path = Path(__file__).parent / ".env"
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())

api_key = os.environ.get("GEMINI_API_KEY", "")
if not api_key or api_key == "YOUR_GEMINI_API_KEY_HERE":
    print("ERROR: GEMINI_API_KEY is not set or still has the placeholder value.")
    print("       Open code/.env and replace YOUR_GEMINI_API_KEY_HERE with your real key.")
    raise SystemExit(1)

print(f"Key loaded: {api_key[:8]}...{api_key[-4:]}  (first 8 + last 4 chars)")

from google import genai
from google.genai import types

client = genai.Client(api_key=api_key)

# ── Step 1: list all available models ────────────────────────────────────────
print("\nFetching available models...")
available = []
for m in client.models.list():
    name = m.name  # e.g. "models/gemini-2.5-flash"
    # Only show generative text models
    if "gemini" in name.lower():
        available.append(name)
        print(f"  {name}")

if not available:
    print("No Gemini models found — check your API key.")
    raise SystemExit(1)

# ── Step 2: pick the best available model ────────────────────────────────────
PREFERRED = [
    "models/gemini-2.5-flash",
    "models/gemini-2.5-flash-lite",
    "models/gemini-2.5-flash-preview-05-20",
    "models/gemini-2.0-flash",
    "models/gemini-2.0-flash-lite",
    "models/gemini-1.5-flash",
    "models/gemini-1.5-flash-latest",
]
chosen = None
for pref in PREFERRED:
    if pref in available:
        chosen = pref
        break
if chosen is None:
    # fallback: just use the first one listed
    chosen = available[0]

# Strip the "models/" prefix for the API call
model_id = chosen.replace("models/", "")
print(f"\nChosen model: {model_id}")

# ── Step 3: smoke test call ───────────────────────────────────────────────────
print("Calling Gemini...")
response = client.models.generate_content(
    model=model_id,
    contents="Reply with exactly the word: OK",
    config=types.GenerateContentConfig(max_output_tokens=10, temperature=0.0),
)
print(f"Response: {response.text.strip()}")
print(f"\nSmoke test PASSED — use model: {model_id}")
print(f"\n>>> Update MODEL = \"{model_id}\" in agent.py <<<")