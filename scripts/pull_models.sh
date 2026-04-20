#!/bin/sh
# scripts/pull_models.sh
#
# Pull the required Ollama models into the shared volume.
# Runs inside the `ollama-models` init container which connects to the
# main `ollama` service via OLLAMA_HOST.
#
# Models pulled:
#   gemma3:4b         — text generation (legal analysis, 4.3B Q4_K_M, 128K context, vision)
#   nomic-embed-text  — embeddings (vector similarity search)

set -e

OLLAMA_HOST="${OLLAMA_HOST:-http://ollama:11434}"
LLM_MODEL="${OLLAMA_LLM_MODEL:-gemma3:4b}"
EMBED_MODEL="${OLLAMA_EMBED_MODEL:-nomic-embed-text}"

echo "═══════════════════════════════════════"
echo " EthicFlow — Ollama Model Bootstrap"
echo " Host  : $OLLAMA_HOST"
echo " LLM   : $LLM_MODEL"
echo " Embed : $EMBED_MODEL"
echo "═══════════════════════════════════════"

# Wait for Ollama API to be ready (health check in Compose should cover this,
# but an extra check prevents races on slow hosts)
MAX_WAIT=120
WAITED=0
until ollama list > /dev/null 2>&1; do
  if [ "$WAITED" -ge "$MAX_WAIT" ]; then
    echo "ERROR: Ollama not reachable after ${MAX_WAIT}s. Aborting."
    exit 1
  fi
  echo "Waiting for Ollama… (${WAITED}s)"
  sleep 5
  WAITED=$((WAITED + 5))
done

echo "Ollama API is ready."

# Pull models (idempotent — Ollama skips if already present in the volume)
echo ""
echo "Pulling $LLM_MODEL …"
ollama pull "$LLM_MODEL"

echo ""
echo "Pulling $EMBED_MODEL …"
ollama pull "$EMBED_MODEL"

echo ""
echo "All models ready. Bootstrap complete."
