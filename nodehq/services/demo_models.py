"""Synthetic model configurations shared by the demo snapshot and benchmark."""

from typing import Any

DEMO_MODELS: list[dict[str, Any]] = [
    {
        "id": "demo-model-a",
        "name": "demo-model-a-Q4_K_M.gguf",
        "label": "Demo Model A · Draft",
        "quant": "Q4_K_M · Speculative Draft",
        "ctx_total": 32768,
        "est_tps": 40.4,
    },
    {
        "id": "demo-model-b",
        "name": "demo-model-b-Q4_K_M.gguf",
        "label": "Demo Model B (Fast)",
        "quant": "Q4_K_M · Low Latency",
        "ctx_total": 32768,
        "est_tps": 31.2,
    },
    {
        "id": "demo-model-c",
        "name": "demo-model-c-Q4_K_M.gguf",
        "label": "Demo Model C (Code)",
        "quant": "Q4_K_M · Deep Code",
        "ctx_total": 16384,
        "est_tps": 24.8,
    },
]
