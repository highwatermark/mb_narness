#!/usr/bin/env bash
# End-to-end real-model runner: verifies offline tests, refreshes exports, and executes requested tier.
# Usage: bash scripts/run_all.sh [smoke|standard|deep|v1|v2]
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="src:${PYTHONPATH:-}"
TIER="${1:-standard}"

echo "=== Provider Environment Check ==="
for k in OPENAI_API_KEY ANTHROPIC_API_KEY GEMINI_API_KEY GOOGLE_API_KEY XAI_API_KEY LOCAL_LLM_BASE_URL OPENROUTER_API_KEY DATABASE_URL; do
  if [ -n "${!k:-}" ]; then echo "  $k: set"; else echo "  $k: unset"; fi
done

echo "=== Running Offline Verification Suite ==="
pytest -q

echo "=== Refreshing Frozen V3 Eval Bundle ==="
python3 -m md_harness export

echo "=== Running Behavioral Harness (tier=$TIER) ==="
python3 -m md_harness run --tier "$TIER" ${MD_HARNESS_EXTRA_ARGS:-}
