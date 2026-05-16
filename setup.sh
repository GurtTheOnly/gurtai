#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_DIR"

echo "╭─────────────────────────────╮"
echo "│  GurtAi — Local Linux AI   │"
echo "╰─────────────────────────────╯"
echo ""

# ── Check Python ────────────────────────────────────────────────────────────
PYTHON=""
for cmd in python3 python; do
    if command -v "$cmd" &>/dev/null; then
        PYTHON="$cmd"
        break
    fi
done

if [ -z "$PYTHON" ]; then
    echo "ERROR: Python 3 not found. Install it first."
    exit 1
fi

echo "Using: $($PYTHON --version)"

# ── Virtual environment ──────────────────────────────────────────────────────
if [ ! -d venv ]; then
    echo "Creating virtual environment..."
    $PYTHON -m venv venv
fi

source venv/bin/activate

# ── Install Python dependencies ──────────────────────────────────────────────
echo "Installing Python packages..."
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

# llama-cpp-python often needs a platform-specific build
if ! python -c "import llama_cpp" 2>/dev/null; then
    echo "Building llama-cpp-python (this may take a few minutes)..."
    CMAKE_ARGS="-DLLAMA_BLAS=OFF" pip install llama-cpp-python --force-reinstall --no-cache-dir --quiet
fi

# ── Download default model ────────────────────────────────────────────────────
MODEL_FILE="gurtai.gguf"
if [ ! -f "$MODEL_FILE" ]; then
    echo "Downloading default model (Qwen2.5-7B Q4_K_M, ~4.5 GB)..."
    ./download-model.sh "$MODEL_FILE"
else
    echo "Model $MODEL_FILE already present."
fi

# ── Done ──────────────────────────────────────────────────────────────────────
echo ""
echo "╭─────────────────────────────────────────────────────╮"
echo "│  Setup complete!                                     │"
echo "│                                                     │"
echo "│  Start the server:                                   │"
echo "│    source venv/bin/activate                          │"
echo "│    uvicorn server:app --host 0.0.0.0 --port 8080    │"
echo "│                                                     │"
echo "│  Or use Docker:                                      │"
echo "│    docker compose up                                 │"
echo "╰─────────────────────────────────────────────────────╯"
