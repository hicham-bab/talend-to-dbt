"""SSE progress event helpers."""

from __future__ import annotations

import json
import time


def make_event(type: str, data: dict) -> dict:
    return {"event": type, "data": json.dumps({**data, "ts": time.time()})}


def progress_event(message: str, model: str | None = None) -> dict:
    payload: dict = {"message": message}
    if model:
        payload["model"] = model
    return make_event("progress", payload)


def model_done_event(model: str, layer: str, sql_preview: str) -> dict:
    return make_event(
        "model_done",
        {"model": model, "layer": layer, "sql_preview": sql_preview[:500]},
    )


def done_event(output_path: str, stats: dict) -> dict:
    return make_event("done", {"output_path": output_path, "stats": stats})


def error_event(message: str) -> dict:
    return make_event("error", {"message": message})
