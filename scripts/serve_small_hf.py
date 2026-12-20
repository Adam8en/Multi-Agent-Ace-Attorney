#!/usr/bin/env python3
"""Lightweight OpenAI-compatible FastAPI server for local Qwen3.5-4B on a single RTX 5090."""
from __future__ import annotations

import argparse
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

import torch
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
from transformers import AutoModelForImageTextToText, AutoTokenizer


class ChatRequest(BaseModel):
    model: str = "qwen3.5-4b"
    messages: List[Dict[str, Any]]
    temperature: float = 0.0
    max_tokens: int = 1536
    chat_template_kwargs: Optional[Dict[str, Any]] = None


def create_app(model_dir: str, served_name: str, device: str) -> FastAPI:
    app = FastAPI(title="CourtMem-MAS Local Small Model Server")
    t0 = time.time()
    print(f"[SERVER] Loading {model_dir} onto {device} in bfloat16...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(model_dir)
    model = AutoModelForImageTextToText.from_pretrained(model_dir, dtype=torch.bfloat16).to(device).eval()
    print(f"[SERVER] Loaded {served_name} in {time.time() - t0:.1f}s", flush=True)
    gen_lock = threading.Lock()

    @app.get("/v1/models")
    def list_models() -> Dict[str, Any]:
        return {
            "object": "list",
            "data": [{"id": served_name, "object": "model", "root": model_dir}],
        }

    @app.post("/v1/chat/completions")
    def chat_completions(req: ChatRequest) -> Dict[str, Any]:
        tpl_kwargs = dict(req.chat_template_kwargs or {})
        if "enable_thinking" not in tpl_kwargs:
            tpl_kwargs["enable_thinking"] = False
        prompt_text = tokenizer.apply_chat_template(
            req.messages,
            tokenize=False,
            add_generation_prompt=True,
            **tpl_kwargs,
        )
        inputs = tokenizer(prompt_text, return_tensors="pt").to(device)
        prompt_len = int(inputs["input_ids"].shape[1])

        gen_kwargs: Dict[str, Any] = {
            "max_new_tokens": max(1, int(req.max_tokens)),
            "pad_token_id": tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id,
        }
        if req.temperature and req.temperature > 0.0:
            gen_kwargs["do_sample"] = True
            gen_kwargs["temperature"] = float(req.temperature)
        else:
            gen_kwargs["do_sample"] = False

        with gen_lock, torch.inference_mode():
            out_ids = model.generate(**inputs, **gen_kwargs)

        new_ids = out_ids[0][prompt_len:]
        completion_len = int(new_ids.shape[0])
        text = tokenizer.decode(new_ids, skip_special_tokens=True)

        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": served_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_len,
                "completion_tokens": completion_len,
                "total_tokens": prompt_len + completion_len,
            },
        }

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", default="Qwen/Qwen3.5-4B")
    parser.add_argument("--served-name", default="qwen3.5-4b")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8108)
    parser.add_argument("--device", default="cuda:0")
    args = parser.parse_args()

    app = create_app(args.model_dir, args.served_name, args.device)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
