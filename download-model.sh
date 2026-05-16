#!/usr/bin/env bash
set -euo pipefail

MODEL="${1:-gurtai.gguf}"
URL="${2:-https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m.gguf}"

if [ -f "$MODEL" ]; then
    echo "Model '$MODEL' already exists."
    exit 0
fi

echo "Downloading model to '$MODEL' (~4.5 GB) ..."
echo "URL: $URL"

if command -v wget &>/dev/null; then
    wget -O "$MODEL" "$URL"
elif command -v curl &>/dev/null; then
    curl -L -o "$MODEL" "$URL"
else
    echo "ERROR: Neither wget nor curl found. Install one and re-run."
    exit 1
fi

echo "Downloaded: $(ls -lh "$MODEL" | awk '{print $5}')"
