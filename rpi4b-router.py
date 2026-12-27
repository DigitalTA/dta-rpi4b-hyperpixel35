#!/usr/bin/env python3
"""Mascot Commentary router: picks dta-1000 (primary) or dta-3000 (registered secondary)."""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Literal

import httpx
import yaml
from fastapi import FastAPI
from pydantic import BaseModel

CONFIG_PATH = Path("/home/dta/mascot/config/nodes.yaml")
DB_PATH = Path("/home/dta/mascot/state.db")
LOG_PATH = Path("/home/dta/mascot/router.log")
MODEL_TTL_S = 60.0

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("mascot-router")

app = FastAPI(title="Mascot Commentary Router")


class Node(BaseModel):
    name: str
    role: Literal["primary", "secondary"]
    static: bool
    url: str = ""
    timeout_s: float = 10.0


class RegisterBody(BaseModel):
    node: str
    ip: str | None = None


class CommentBody(BaseModel):
    session_id: str
    mode: Literal["cohost", "friends", "reactor", "facts"]
    context: str


SYSTEM_PROMPTS = {
    "cohost": "You are a lively cohost for a live commentary stream. Reply with one short, natural line, max 25 words.",
    "friends": "You are a friend in a group chat reacting to live commentary. Reply with one short, playful line, max 25 words.",
    "reactor": "You are a reactor giving quick live commentary. Reply with one short reaction line, max 20 words.",
    "facts": "You are a factual assistant. Reply with one short, accurate line, max 25 words.",
}


def load_nodes() -> dict[str, dict]:
    raw = yaml.safe_load(CONFIG_PATH.read_text())
    nodes: dict[str, dict] = {}
    for name, spec in raw["nodes"].items():
        node = Node(name=name, **spec).model_dump()
        node["registered"] = False
        nodes[name] = node
    return nodes


RUNTIME = load_nodes()
MODEL_CACHE: dict[str, tuple[float, str]] = {}


def log_event(event: str, **fields) -> None:
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, **fields}
    log.info(json.dumps(record, default=str))


def record_pacing(decision: str, reason: str) -> None:
    try:
        con = sqlite3.connect(DB_PATH, timeout=5)
        try:
            con.execute(
                "INSERT INTO pacing(ts, decision, reason) VALUES (?, ?, ?)",
                (time.strftime("%Y-%m-%dT%H:%M:%S%z"), decision, reason),
            )
            con.commit()
        finally:
            con.close()
    except Exception as exc:
        log.warning("pacing write failed: %s", exc)


async def probe_health(node: dict) -> bool:
    if not node.get("url"):
        return False
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            response = await client.get(node["url"].rstrip("/") + "/health")
            if response.status_code != 200:
                return False
            payload = response.json()
            return payload.get("status") == "ok" or payload.get("ok") is True
    except Exception:
        return False


async def get_model(url: str) -> str:
    cached = MODEL_CACHE.get(url)
    if cached and time.time() - cached[0] < MODEL_TTL_S:
        return cached[1]
    async with httpx.AsyncClient(timeout=2.0) as client:
        response = await client.get(url.rstrip("/") + "/v1/models")
        response.raise_for_status()
        models = response.json().get("data") or []
    if not models:
        raise RuntimeError("no models advertised by node")
    model_id = models[0]["id"]
    MODEL_CACHE[url] = (time.time(), model_id)
    return model_id


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/nodes")
async def nodes() -> dict:
    result = []
    for name in ("dta-1000", "dta-3000"):
        node = RUNTIME.get(name)
        if node is None:
            continue
        registered = bool(node.get("registered"))
        healthy = await probe_health(node) if registered or node["role"] == "primary" else False
        if not registered and node["role"] == "secondary":
            health = "unregistered"
        elif healthy:
            health = "ok"
        else:
            health = "down"
        result.append(
            {
                "node": name,
                "role": node["role"],
                "static": node["static"],
                "registered": registered,
                "eligible": node["role"] == "primary"
                or (registered and bool(node.get("url"))),
                "url": node.get("url") or None,
                "health": health,
            }
        )
    return {"nodes": result}


@app.post("/nodes/register")
async def register(body: RegisterBody) -> dict:
    node = RUNTIME.get(body.node)
    if node is None:
        return {"ok": False, "reason": f"unknown node {body.node}"}
    if body.ip:
        node["url"] = f"http://{body.ip}:8080"
    node["registered"] = True
    log_event("node_register", node=body.node, ip=body.ip, url=node.get("url"))
    return {"ok": True, "node": body.node, "registered": True}


@app.post("/nodes/unregister")
async def unregister(body: RegisterBody) -> dict:
    node = RUNTIME.get(body.node)
    if node is None:
        return {"ok": False, "reason": f"unknown node {body.node}"}
    node["registered"] = False
    node["url"] = ""
    log_event("node_unregister", node=body.node, ip=body.ip)
    return {"ok": True, "node": body.node, "registered": False}


@app.post("/comment")
async def comment(body: CommentBody) -> dict:
    started = time.time()
    eligible = [
        RUNTIME["dta-1000"],
        RUNTIME.get("dta-3000"),
    ]
    eligible = [n for n in eligible if n is not None]
    eligible = [
        n
        for n in eligible
        if n["role"] == "primary" or (n.get("registered") and n.get("url"))
    ]

    errors: list[str] = []
    for node in eligible:
        node_started = time.time()
        try:
            if not await probe_health(node):
                errors.append(f"{node['name']}: unhealthy")
                continue
            model_id = await get_model(node["url"])
            payload = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPTS[body.mode]},
                    {"role": "user", "content": body.context},
                ],
                "max_tokens": 96,
                "temperature": 0.6,
                "top_p": 0.9,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            async with httpx.AsyncClient(timeout=node.get("timeout_s", 10.0)) as client:
                response = await client.post(
                    node["url"].rstrip("/") + "/v1/chat/completions", json=payload
                )
                response.raise_for_status()
                data = response.json()
            choice = data.get("choices", [{}])[0]
            message = choice.get("message", {})
            line = (message.get("content") or "").strip()
            if not line:
                line = (message.get("reasoning_content") or "").strip()
            if not line:
                errors.append(f"{node['name']}: empty response")
                continue
            elapsed_ms = int((time.time() - node_started) * 1000)
            log_event(
                "comment_ok",
                session_id=body.session_id,
                mode=body.mode,
                node=node["name"],
                ms=elapsed_ms,
                chars=len(line),
            )
            record_pacing(f"ok:{node['name']}", f"session={body.session_id} mode={body.mode}")
            return {"ok": True, "line": line, "node": node["name"], "ms": elapsed_ms}
        except Exception as exc:
            errors.append(f"{node['name']}: {type(exc).__name__}: {exc}")
            log_event(
                "comment_node_error",
                session_id=body.session_id,
                node=node["name"],
                error=str(exc),
            )

    reason = "no eligible node able to answer"
    if errors:
        reason += "; " + "; ".join(errors)
    log_event("comment_fail", session_id=body.session_id, mode=body.mode, reason=reason)
    record_pacing("fail", reason)
    return {"ok": False, "reason": reason}