#!/usr/bin/env bash
set -Eeuo pipefail

# Launch local Qwen3.5-4B vLLM OpenAI-compatible server.
GPU_ID=${GPU_ID:-0}
PORT=${PORT:-8108}
MODEL_DIR=${MODEL_DIR:-Qwen/Qwen3.5-4B}
SERVED_NAME=${SERVED_NAME:-qwen3.5-4b}
VLLM_BIN=${VLLM_BIN:-vllm}
LOG_FILE=${LOG_FILE:-"runs/vllm_qwen35_4b.log"}

mkdir -p "$(dirname "$LOG_FILE")"
export CUDA_VISIBLE_DEVICES="$GPU_ID"
export CUDA_DEVICE_ORDER=PCI_BUS_ID
export VLLM_USE_FLASHINFER_SAMPLER=0
export OMP_NUM_THREADS=4

exec "$VLLM_BIN" serve "$MODEL_DIR" \
  --served-model-name "$SERVED_NAME" \
  --host 127.0.0.1 \
  --port "$PORT" \
  --tensor-parallel-size 1 \
  --dtype bfloat16 \
  --max-model-len 32768 \
  --max-num-seqs 8 \
  --gpu-memory-utilization 0.75 \
  --language-model-only \
  --enforce-eager \
  --attention-backend TRITON_ATTN \
  >"$LOG_FILE" 2>&1
