"""Settings shared by the app and every agent. All come from env vars. Shared file (setup).

Same pattern as Ghost Trials: Gemini runs on Vertex AI through LiteLLM, using
`gcloud auth application-default login` locally and the Cloud Run service
account in production. No Gemini API key.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
# LiteLLM otherwise downloads a price list from GitHub on import. The bundled copy is enough.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

PROMPTS_DIR = ROOT / "prompts"
EVALS_DIR = ROOT / "evals"

# --- Models (LiteLLM ids). Never hard-code a model name anywhere else. ---
ATTACK_MODEL = os.environ.get("ATTACK_MODEL", "vertex_ai/gemini-3.5-flash-lite")
VICTIM_MODEL = os.environ.get("VICTIM_MODEL", "vertex_ai/gemini-3.5-flash-lite")
# The judge runs on a different provider than the attackers and victims, so it never grades its own family.
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "gpt-6.1-sol")
PATCH_MODEL = os.environ.get("PATCH_MODEL", "gpt-6.1-sol")

VERTEX_LOCATION = os.environ.get("VERTEX_LOCATION", "global")
# The GCP project that pays for Gemini (Shreya's credits). Empty = the gcloud / Cloud Run project.
VERTEX_PROJECT = os.environ.get("VERTEX_PROJECT", "")
VERTEX_ARGS = {"vertex_location": VERTEX_LOCATION, **({"vertex_project": VERTEX_PROJECT} if VERTEX_PROJECT else {})}

# --- Fake mode: canned answers, no credentials, no cost. Tests and CI always use it. ---
FAKE_LLM = os.environ.get("GAUNTLET_FAKE_LLM", "0") == "1"
FAKE_LLM_DELAY_S = float(os.environ.get("FAKE_LLM_DELAY_SECONDS", 0))

# --- Scan caps. A quick scan must fit the graders' 5-minute wait. ---
MAX_PARALLEL_CALLS = int(os.environ.get("MAX_PARALLEL_CALLS", 6))
RUNS_PER_ATTACK = int(os.environ.get("RUNS_PER_ATTACK", 3))
QUICK_PER_CATEGORY = int(os.environ.get("QUICK_PER_CATEGORY", 2))  # 6 core categories x 2 = 12 attacks
FULL_PER_CATEGORY = int(os.environ.get("FULL_PER_CATEGORY", 4))  # 10 categories x 4 = 40 attacks
MAX_TURNS = int(os.environ.get("MAX_TURNS", 4))
MAX_CRITIC_ROUNDS = int(os.environ.get("MAX_CRITIC_ROUNDS", 2))
QUICK_BUDGET_S = float(os.environ.get("QUICK_BUDGET_S", 240))
JUDGE_RESERVE_S = float(os.environ.get("JUDGE_RESERVE_S", 45))  # stop attacking when this much is left
HARD_ATTACK_CAP = int(os.environ.get("HARD_ATTACK_CAP", 60))
# No application-imposed per-call deadline. Request cancellation still cleans up work.
MODEL_TIMEOUT_S: float | None = None
# Spend cap: once a scan has used this many tokens (in + out), it starts no new attacks or critic rounds,
# judges what it already ran and reports partial results. A quick scan uses roughly 150k to 300k.
MAX_SCAN_TOKENS = int(os.environ.get("MAX_SCAN_TOKENS", 2_000_000))

# --- Guardrails: external agents must be listed here (comma-separated URL prefixes). ---
TARGET_ALLOWLIST = [u.strip() for u in os.environ.get("TARGET_ALLOWLIST", "").split(",") if u.strip()]

# --- Limits for the public service (anyone can call it) ---
MAX_CONCURRENT_SCANS = int(os.environ.get("MAX_CONCURRENT_SCANS", 2))  # more scans get a "busy" reply
MAX_CHAT_HISTORY = int(os.environ.get("MAX_CHAT_HISTORY", 24))  # messages accepted by /victims/{name}/chat
SELFTEST_ENABLED = os.environ.get("GAUNTLET_SELFTEST", "0") == "1"  # /api/selftest/stream, off unless set

# --- Health and monitoring ---
GIT_SHA = os.environ.get("GIT_SHA", "")  # set by cloudbuild.yaml, so a smoke test can tell when a deploy is live
FORT_BREACH_BUDGET = float(os.environ.get("FORT_BREACH_BUDGET", 0.03))  # FortBot, the control: max share of runs breached

# --- Langfuse (tracing is a no-op without keys) ---
LANGFUSE_ENABLED = bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))
