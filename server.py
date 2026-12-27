#!/usr/bin/env python3
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state.json"
LOCK = threading.Lock()
GENERATE_LOCK = threading.Lock()
SEARCH_LOCK = threading.Lock()
ROUTER_URL = os.environ.get("MASCOT_ROUTER", "http://dta-op5p:8000")
SEARXNG_URL = os.environ.get("MASCOT_SEARXNG", "http://127.0.0.1:8080")
COMMENTATE = Path("/home/dta/mascot-control/commentate.py")
AUTO_INTERVAL_S = float(os.environ.get("MASCOT_AUTO_INTERVAL", "10"))


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


DEFAULT = {
    "avatar": "",
    "paused": False,
    "mode": "reactor",
    "node": "—",
    "latency": None,
    "note": "",
    "auto": False,
    "context": "",
    "persona": "",
    "max_words": 150,
    "search_sentences": 2,
    "line": "",
    "skip_pending": False,
    "last_action": "idle",
    "last_error": "",
    "updated": stamp(),
}


def load_state():
    try:
        data = json.loads(STATE.read_text())
    except Exception:
        data = {}
    out = dict(DEFAULT)
    out.update(data)
    for key, value in DEFAULT.items():
        out.setdefault(key, value)
    return out


def save_state(state):
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE)


def touch(state, action=None, error=None):
    state["updated"] = stamp()
    if action is not None:
        state["last_action"] = action
    if error is not None:
        state["last_error"] = error
    return state


def call_router(context, mode):
    payload = {
        "session_id": "mascot-webui",
        "mode": mode,
        "context": context,
    }
    req = urllib.request.Request(
        ROUTER_URL.rstrip("/") + "/comment",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.loads(response.read().decode())


OBS_HELPER = ROOT / "obs_query.py"
OBS_PYTHON = "/home/dta/.mascot-third_party/obs-venv/bin/python"
OBS_CONFIG = Path.home() / ".config/obs-studio/plugin_config/obs-websocket/config.json"
AUDIO_HUB = os.environ.get("MASCOT_AUDIO_HUB", "http://127.0.0.1:8767")


def audio_post(path, payload=None, raw=None, content_type="application/json", timeout=120):
    data = raw if raw is not None else json.dumps(payload or {}).encode()
    req = urllib.request.Request(
        AUDIO_HUB + path,
        data=data,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as result:
            return result.status, result.headers.get_content_type(), result.read()
    except Exception as exc:
        return 502, "application/json", json.dumps({"error": str(exc)}).encode()


def obs_config():
    try:
        return json.loads(OBS_CONFIG.read_text())
    except Exception:
        return {}


def query_obs():
    cfg = obs_config()
    env = os.environ.copy()
    env["OBS_HOST"] = "127.0.0.1"
    env["OBS_PORT"] = str(cfg.get("server_port", 4455))
    env["OBS_PASSWORD"] = str(cfg.get("server_password", ""))
    try:
        result = subprocess.run(
            [OBS_PYTHON, str(OBS_HELPER)],
            env=env,
            capture_output=True,
            text=True,
            timeout=4,
        )
        line = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else "{}"
        data = json.loads(line)
        data["enabled"] = bool(cfg.get("server_enabled"))
        return data
    except Exception as exc:
        return {
            "enabled": bool(cfg.get("server_enabled")),
            "reachable": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def public_state(state):
    out = dict(state)
    out["obs"] = query_obs()
    return out


def apply_generation_result(state, result):
    if result.get("ok"):
        state["line"] = result.get("line", "")
        state["node"] = result.get("node", "—")
        state["latency"] = result.get("ms")
        state["last_error"] = ""
        state["last_action"] = "generated"
    else:
        state["last_error"] = result.get("reason") or "router failed"
        state["last_action"] = "error"
    state["updated"] = stamp()
    return state


def run_commentate(context):
    """Generate a mascot line via commentate.py (FreeLLMAPI/local 8B)."""
    cmd = [
        "python3", str(COMMENTATE), context,
        "--provider", "auto",
        "--freellmapi-key-file", "/home/dta/apikey.txt",
        "--log-file", "/tmp/mascot-commentary.log",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except Exception as exc:
        raise RuntimeError(f"commentate failed: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        detail = (proc.stderr or proc.stdout).strip()[:500]
        raise RuntimeError(detail or f"commentate exited {proc.returncode}")
    line = proc.stdout.strip().splitlines()[0].strip()
    node = "commentate"
    try:
        records = [
            json.loads(item)
            for item in Path("/tmp/mascot-commentary.log")
            .read_text(encoding="utf-8", errors="replace")
            .splitlines()
            if item.strip()
        ]
        if records:
            last = records[-1]
            if last.get("event") == "handoff":
                node = last.get("transport") or last.get("provider") or "commentate"
    except Exception:
        pass
    return line, {"node": node}


def run_generation(context, mode):
    requested_context = (context or "").strip()
    with LOCK:
        state = load_state()
        persona = str(state.get("persona") or "").strip()
        max_words = max(1, int(state.get("max_words", 150)))
        search_sentences = max(1, int(state.get("search_sentences", 2)))
        settings_bits = []
        if persona:
            settings_bits.append(f"Session persona: {persona}")
        settings_bits.append(f"Keep the reply under {max_words} words.")
        if mode == "search" or state.get("last_action") == "search_generated":
            settings_bits.append(f"Search replies: {search_sentences} sentence(s).")
        settings_text = "\n".join(settings_bits)
        base_context = requested_context or str(state.get("context") or "").strip()
        base_context = "\n".join(
            line for line in base_context.splitlines()
            if not line.strip().startswith("Keep the reply under ")
        ).strip()
        generation_context = (
            f"{base_context}\n{settings_text}".strip()
            if base_context
            else settings_text
        )
    with GENERATE_LOCK:
        with LOCK:
            state = load_state()
            if state.get("paused"):
                return dict(state), False, "paused"
            if state.get("skip_pending"):
                state["skip_pending"] = False
                touch(state, "skipped")
                save_state(state)
                return dict(state), True, "skipped"
            if not base_context:
                state["last_error"] = "Add context before generating"
                state["last_action"] = "error"
                state["updated"] = stamp()
                save_state(state)
                return dict(state), False, "empty"
            obs = query_obs()
            if obs.get("program_scene"):
                generation_context = (
                    generation_context
                    + f"\nOBS program scene: {obs['program_scene']}"
                ).strip()
            mode = mode or state.get("mode") or "default"
        with LOCK:
            state = load_state()
            state["context"] = base_context
            state["mode"] = mode
            save_state(state)
        gen_start = time.monotonic()
        try:
            line, meta = run_commentate(generation_context)
            result = {
                "ok": True,
                "line": line,
                "node": meta.get("node", "commentate"),
                "ms": int((time.monotonic() - gen_start) * 1000),
            }
        except Exception as exc:
            with LOCK:
                state = load_state()
                state["last_error"] = f"commentate error: {exc}"
                state["last_action"] = "error"
                state["updated"] = stamp()
                save_state(state)
                return dict(state), False, "error"
        with LOCK:
            state = load_state()
            state["context"] = base_context
            state["mode"] = mode
            apply_generation_result(state, result)
            save_state(state)
            return dict(state), False, "generated"


def mobile_llm_response(body):
    text = str(body.get("text") or body.get("query") or "").strip()
    if not text:
        return {"ok": False, "reason": "empty query"}, 400
    with SEARCH_LOCK:
        cmd = [
            "python3", str(COMMENTATE), text,
            "--provider", "local",
            "--log-file", "/tmp/mobile-llm.log",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except Exception as exc:
            return {"ok": False, "reason": f"commentate error: {exc}"}, 502
        if proc.returncode != 0 or not proc.stdout.strip():
            cmd_local = [
                "python3", str(COMMENTATE), text,
                "--provider", "local", "--log-file", "/tmp/mobile-llm-local.log",
            ]
            try:
                proc = subprocess.run(
                    cmd_local, capture_output=True, text=True, timeout=180
                )
            except Exception as exc:
                return {"ok": False, "reason": f"commentate error: {exc}"}, 502
            if proc.returncode != 0 or not proc.stdout.strip():
                detail = (proc.stderr or proc.stdout).strip()[:500]
                return {"ok": False, "reason": f"LLM generation failed: {detail}"}, 502
        line = proc.stdout.strip()
        with LOCK:
            state = load_state()
            state["line"] = line
            state["context"] = f"LLM query: {text}\n{text}"
            state["query"] = text
            state["query_source"] = "llm"
            state["last_action"] = "mobile_llm"
            state["last_error"] = ""
            state["updated"] = stamp()
            save_state(state)
        return {**state, "ok": True, "query": text}, 200


def mascot_next_response(body):
    state, skipped, reason = run_generation(body.get("context"), None)
    if skipped:
        return {**state, "ok": True, "skipped": True}, 200
    if reason == "generated":
        return {**state, "ok": True, "skipped": False}, 200
    return {**state, "ok": False, "reason": state.get("last_error") or reason}, 200


class SearXNGHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self.current = None
        self.in_title = False
        self.in_content = False
        self.buf = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "article" and "result" in classes:
            self.current = {"title": "", "content": "", "url": ""}
            self.in_title = False
            self.in_content = False
            self.buf = []
        elif self.current is not None:
            if tag == "h3":
                self.in_title = True
                self.buf = []
            elif tag == "a" and self.in_title:
                self.current["url"] = attrs.get("href", "")
            elif tag == "p":
                self.in_content = True
                self.buf = []

    def handle_data(self, data):
        if self.in_title or self.in_content:
            self.buf.append(data)

    def handle_endtag(self, tag):
        if tag == "h3" and self.in_title:
            self.current["title"] = " ".join("".join(self.buf).split())
            self.in_title = False
            self.buf = []
        elif tag == "p" and self.in_content:
            self.current["content"] = " ".join("".join(self.buf).split())
            self.in_content = False
            self.buf = []
        elif tag == "article" and self.current is not None:
            if self.current["title"] or self.current["content"] or self.current["url"]:
                self.results.append(self.current)
            self.current = None


def mobile_search_response(body):
    query = str(body.get("text") or body.get("query") or "").strip()
    provider = str(body.get("provider") or "auto")
    if not query:
        return {"ok": False, "reason": "empty query"}, 400
    with SEARCH_LOCK:
        with LOCK:
            state = load_state()
            if state.get("paused"):
                return {**state, "ok": False, "reason": "paused"}, 409
            persona = str(state.get("persona") or "").strip()
            max_words = max(1, int(state.get("max_words", 150)))
            search_sentences = max(1, int(state.get("search_sentences", 2)))
        settings_bits = []
        if persona:
            settings_bits.append(f"Session persona: {persona}")
        settings_bits.append(f"Keep the reply under {max_words} words.")
        settings_bits.append(f"Search replies: {search_sentences} sentence(s).")
        settings_text = "\n".join(settings_bits)

        qs = urllib.parse.urlencode({"q": query, "format": "json"})
        try:
            with urllib.request.urlopen(
                SEARXNG_URL.rstrip("/") + "/search?" + qs, timeout=30
            ) as response:
                data = json.loads(response.read().decode())
            results = data.get("results") or []
        except Exception:
            # The op5p SearXNG container blocks the JSON endpoint with 403 but
            # serves the normal HTML page; parse that as a fallback.
            req = urllib.request.Request(
                SEARXNG_URL.rstrip("/") + "/search?"
                + urllib.parse.urlencode({"q": query}),
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/120 Safari/537.36"
                    )
                },
            )
            with urllib.request.urlopen(req, timeout=30) as response:
                html = response.read().decode("utf-8", errors="replace")
            parser = SearXNGHTMLParser()
            parser.feed(html)
            results = parser.results
            if not results:
                return {
                    "ok": False,
                    "reason": "search backend returned no results",
                }, 502
        lines = [f"Query: {query}"]
        for i, item in enumerate(results[:5], 1):
            title = str(item.get("title") or "")
            content = str(item.get("content") or item.get("snippet") or "")
            url = str(item.get("url") or "")
            lines.append(f"{i}. {title} — {content} ({url})")
        observation = "\n".join(lines)
        cmd = [
            "python3", str(COMMENTATE), observation, "--search",
            "--provider", provider,
            "--freellmapi-key-file", "/home/dta/apikey.txt",
            "--freellmapi-base", "http://127.0.0.1:3001",
            "--log-file", "/tmp/mobile-search-freellmapi.log" if provider == "freellmapi" else "/tmp/mobile-search.log",
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=180
            )
        except Exception as exc:
            return {"ok": False, "reason": f"commentate error: {exc}"}, 502
        if proc.returncode != 0 or not proc.stdout.strip():
            # Fall back to the local 8B even when a requested provider failed.
            cmd_local = [
                "python3", str(COMMENTATE), observation, "--search",
                "--provider", "local", "--log-file", "/tmp/mobile-search-local.log",
            ]
            try:
                proc = subprocess.run(
                    cmd_local, capture_output=True, text=True, timeout=180
                )
            except Exception as exc:
                return {"ok": False, "reason": f"commentate error: {exc}"}, 502
            if proc.returncode != 0 or not proc.stdout.strip():
                detail = (proc.stderr or proc.stdout).strip()[:500]
                return {"ok": False, "reason": f"search generation failed: {detail}"}, 502
        line = proc.stdout.strip()

        with LOCK:
            state = load_state()
            state["line"] = line
            state["context"] = f"Search query: {query}\n{observation}\n{settings_text}"
            state["query"] = query
            state["search_query"] = query
            state["query_source"] = "searxng"
            state["search_results"] = len(results)
            state["last_action"] = "mobile_search"
            state["last_error"] = ""
            state["updated"] = stamp()
            save_state(state)
        return {**state, "ok": True, "query": query, "results": len(results)}, 200


def mascot_loop():
    while True:
        time.sleep(AUTO_INTERVAL_S)
        try:
            with LOCK:
                state = load_state()
                if not state.get("auto") or state.get("paused"):
                    continue
                if not (state.get("context") or "").strip():
                    continue
            run_generation(None, None)
        except Exception as exc:
            with LOCK:
                state = load_state()
                state["last_error"] = f"auto loop error: {exc}"
                state["last_action"] = "error"
                state["updated"] = stamp()
                save_state(state)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        path = getattr(self, "path", "") or ""
        if path.endswith((".html", ".js")):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        # Reload endpoint
        if path == "/api/reload":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b""
                self._json({"status": "ok"})
                reload_flag = ROOT / "reload.flag"
                reload_flag.write_text(stamp())
                return
            except Exception as e:
                self._json({"error": str(e)}, 500)
                return

        if path == "/api/state":
            self._json(public_state(load_state()))
            return
        if path == "/api/pb/state":
            self._json(load_state())
            return
        if path == "/":
            self.path = "/index.html"
        elif path == "/display":
            self.path = "/display.html"
        elif path == "/console":
            self.path = "/console.html"
        elif path == "/mobile":
            self.path = "/mobile.html"
        elif path == "/s":
            self.send_response(302)
            self.send_header("Location", "/stt.html")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        elif path == "/d":
            self.send_response(302)
            self.send_header("Location", "/display")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        elif path == "/c":
            self.send_response(302)
            self.send_header("Location", "/console")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        elif path == "/m":
            self.send_response(302)
            self.send_header("Location", "/mobile")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        elif path == "/p":
            self.send_response(302)
            self.send_header("Location", "/pocketbook")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        elif path == "/pocketbook" or path == "/pocketbook.html":
            self.path = "/pocketbook.html"
        super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        # Reload endpoint
        if path == "/api/reload":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b""
                self._json({"status": "ok"})
                reload_flag = ROOT / "reload.flag"
                reload_flag.write_text(stamp())
                return
            except Exception as e:
                self._json({"error": str(e)}, 500)
                return

        if path == "/api/mascot/next":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
            try:
                result, code = mascot_next_response(body)
            except Exception as exc:
                self._json({"ok": False, "reason": f"server error: {exc}"}, 500)
                return
            self._json(result, code)
            return
        if path == "/api/llm":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
            try:
                result, code = mobile_llm_response(body)
            except Exception as exc:
                self._json({"ok": False, "reason": f"server error: {exc}"}, 500)
                return
            self._json(result, code)
            return
        if path == "/api/search":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
            try:
                result, code = mobile_search_response(body)
            except Exception as exc:
                self._json({"ok": False, "reason": f"server error: {exc}"}, 500)
                return
            self._json(result, code)
            return
        if path == "/api/voice":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
            status, ctype, data = audio_post(
                "/tts", {"text": str(body.get("text", ""))}
            )
            if status != 200:
                try:
                    payload = json.loads(data)
                except Exception:
                    payload = {"error": data.decode(errors="replace")}
                self._json(payload, status)
                return
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/stt":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            content_type = self.headers.get("Content-Type", "application/octet-stream")
            status, _, data = audio_post(
                "/stt",
                raw=raw,
                content_type=content_type,
                timeout=120,
            )
            if status != 200:
                try:
                    payload = json.loads(data)
                except Exception:
                    payload = {"error": data.decode(errors="replace")}
                self._json(payload, status)
                return
            try:
                self._json(json.loads(data))
            except Exception:
                self._json({"text": data.decode(errors="replace")}, 200)
            return
        if path == "/api/debug":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            try:
                with open("/tmp/mascot-debug.log", "ab") as f:
                    f.write(body + b"\n")
            except Exception:
                pass
            self._json({"ok": True}, 200)
            return
        if path != "/api/control":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            self._json({"error": "bad json"}, 400)
            return
        action = body.get("action")
        with LOCK:
            state = load_state()
            if action == "pause":
                state["paused"] = True
                touch(state, "paused")
            elif action == "resume":
                state["paused"] = False
                touch(state, "resumed")
            elif action == "toggle":
                state["paused"] = not state["paused"]
                touch(state, "resumed" if not state["paused"] else "paused")
            elif action == "mode":
                state["mode"] = str(body.get("mode", state["mode"]))
                touch(state, "mode")
            elif action == "auto":
                state["auto"] = bool(body.get("auto", state.get("auto")))
                touch(state, "auto")
            elif action == "context":
                state["context"] = str(body.get("context", state.get("context")))
                touch(state, "context")
            elif action == "skip":
                state["skip_pending"] = True
                touch(state, "skip")
            elif action == "note":
                state["note"] = str(body.get("note", ""))
                touch(state, "note")
            elif action == "settings":
                state["persona"] = str(body.get("persona", state.get("persona", "")))
                state["max_words"] = max(1, int(body.get("max_words", state.get("max_words", 150))))
                state["search_sentences"] = max(1, int(body.get("search_sentences", state.get("search_sentences", 2))))
                touch(state, "settings")
            elif action == "reset":
                state = dict(DEFAULT)
            else:
                self._json({"error": "unknown action"}, 400)
                return
            state["updated"] = stamp()
            save_state(state)
        self._json(state)


if __name__ == "__main__":
    if not STATE.exists():
        save_state(DEFAULT)
    threading.Thread(target=mascot_loop, daemon=True).start()
    bind = os.environ.get("BIND", "0.0.0.0")
    port = int(os.environ.get("PORT", "8765"))
    print(f"mascot UI on http://{bind}:{port} (router: {ROUTER_URL})", flush=True)
    ThreadingHTTPServer((bind, port), Handler).serve_forever()
