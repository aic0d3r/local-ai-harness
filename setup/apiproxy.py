#!/usr/bin/env python3
"""API bridge for ./harness serve: Anthropic Messages (Claude Code) and OpenAI Responses (Codex CLI) in front of an engine
that speaks only chat completions. Other paths pass through unchanged. Stdlib only; listens on 127.0.0.1.

Every request goes to the one model the engine serves, whatever model name the client asks for.
shortcut: text, images, function tools and streaming only; reasoning is not passed back and server-side tools (web search)
are dropped. Add them when a client needs them."""
import hmac, http.client, json, time, urllib.error, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TEXT = ("text", "input_text", "output_text")


def _id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:24]}"


def _text(c):
    """A content value as plain text: a string, or the text parts of a block list."""
    if isinstance(c, str):
        return c
    return "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict) and x.get("type") in TEXT)


def _user_content(blocks):
    """Anthropic / Responses user blocks -> chat content: a string when it is all text (some engines take no part lists)."""
    parts = []
    for x in blocks:
        t, src = x.get("type"), x.get("source") or {}
        if t in TEXT:
            parts.append({"type": "text", "text": x.get("text", "")})
        elif t == "image" and src.get("type") == "base64":
            parts.append({"type": "image_url", "image_url": {"url": f"data:{src.get('media_type')};base64,{src.get('data')}"}})
        elif t == "image" and src.get("type") == "url" or t == "input_image" and x.get("image_url"):
            parts.append({"type": "image_url", "image_url": {"url": src.get("url") or x.get("image_url")}})
    return "\n".join(p["text"] for p in parts) if all(p["type"] == "text" for p in parts) else parts


def _images(c):
    """The image parts of a tool result."""
    return (_user_content([x for x in c if x.get("type") in ("image", "input_image")]) or []) if isinstance(c, list) else []


def _hoist_images(msgs):
    """A chat tool message takes text only: the images on it ("images") go into a user message after the whole run of tool
    messages, which must stay together right after the assistant's tool_calls."""
    out, pics = [], []
    for m in msgs:
        pics += m.pop("images", [])
        if pics and m["role"] == "user":  # one user turn: some chat templates refuse two in a row
            c = m["content"]
            m["content"], pics = pics + ([{"type": "text", "text": c}] if isinstance(c, str) else c), []
        elif pics and m["role"] != "tool":
            out.append({"role": "user", "content": pics})
            pics = []
        out.append(m)
    return out + [{"role": "user", "content": pics}] if pics else out


def _drop_images(msgs):
    """Put a note where each image was, -> whether there was any. A text-only engine refuses them, and they stay in the history."""
    found = False
    for m in msgs:
        if isinstance(m["content"], list):
            for i, part in enumerate(m["content"]):
                if part["type"] == "image_url":
                    m["content"][i], found = {"type": "text", "text": "[image left out: the engine refused it]"}, True
            if all(part["type"] == "text" for part in m["content"]):  # such an engine may take no list at all
                m["content"] = "\n".join(part["text"] for part in m["content"])
    return found


def _args(s):
    try:
        v = json.loads(s or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _sampling(b, out):
    for k in ("temperature", "top_p"):
        if b.get(k) is not None:
            out[k] = b[k]
    return out


# ---------- Anthropic Messages ----------
def anthropic_to_chat(b, model):
    msgs = [{"role": "system", "content": _text(b["system"])}] if b.get("system") else []
    for m in b.get("messages") or []:
        c = m.get("content")
        if isinstance(c, str):
            msgs.append({"role": m["role"], "content": c})
        elif m["role"] == "assistant":  # thinking blocks are dropped: the engine never sees its old reasoning anyway
            calls = [{"id": x["id"], "type": "function", "function": {"name": x["name"], "arguments": json.dumps(x.get("input") or {})}}
                     for x in c if x.get("type") == "tool_use"]
            msgs.append({"role": "assistant", "content": _text(c) or (None if calls else ""), **({"tool_calls": calls} if calls else {})})
        else:  # tool results first: chat wants them right after the assistant turn that called the tools
            msgs += [{"role": "tool", "tool_call_id": x["tool_use_id"], "content": ("Error: " if x.get("is_error") else "") + _text(x.get("content")),
                      "images": _images(x.get("content"))}
                     for x in c if x.get("type") == "tool_result"]
            rest = _user_content([x for x in c if x.get("type") != "tool_result"])
            if rest:
                msgs.append({"role": "user", "content": rest})
    out = {"model": model, "messages": _hoist_images(msgs), "stream": bool(b.get("stream"))}
    if b.get("max_tokens"):
        out["max_tokens"] = b["max_tokens"]
    if b.get("stop_sequences"):
        out["stop"] = b["stop_sequences"]
    tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t["input_schema"]}}
             for t in b.get("tools") or [] if "input_schema" in t]  # server tools (web_search) have no schema: the engine cannot run them
    if tools:
        out["tools"] = tools
        tc = b.get("tool_choice") or {}
        choice = {"auto": "auto", "any": "required", "none": "none"}.get(tc.get("type")) or (
            {"type": "function", "function": {"name": tc["name"]}} if tc.get("type") == "tool" else None)
        if choice:
            out["tool_choice"] = choice
    return _sampling(b, out)


def _stop(tools, fin):  # length first: a tool call the output limit cut off is not a finished one
    return "max_tokens" if fin == "length" else "tool_use" if tools else "end_turn"


def chat_to_anthropic(r, model):
    ch = (r.get("choices") or [{}])[0]
    m, u = ch.get("message") or {}, r.get("usage") or {}
    calls = m.get("tool_calls") or []
    content = ([{"type": "text", "text": m["content"]}] if m.get("content") else []) + [
        {"type": "tool_use", "id": c.get("id") or _id("toolu"), "name": c["function"]["name"], "input": _args(c["function"].get("arguments"))} for c in calls]
    return {"id": _id("msg"), "type": "message", "role": "assistant", "model": model, "content": content,
            "stop_reason": _stop(calls, ch.get("finish_reason")), "stop_sequence": None,
            "usage": {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0)}}


def anthropic_stream(evts, model, send):
    send("message_start", {"type": "message_start", "message": {"id": _id("msg"), "type": "message", "role": "assistant", "model": model, "content": [],
                                                                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}}})
    st = {"idx": -1, "cur": None, "tools": False}

    def block(kind, cb):
        if st["cur"] is not None:
            send("content_block_stop", {"type": "content_block_stop", "index": st["idx"]})
        st["idx"] += 1
        st["cur"] = kind
        send("content_block_start", {"type": "content_block_start", "index": st["idx"], "content_block": cb})
    for e in evts:
        if e[0] == "text":
            if st["cur"] != "text":
                block("text", {"type": "text", "text": ""})
            send("content_block_delta", {"type": "content_block_delta", "index": st["idx"], "delta": {"type": "text_delta", "text": e[1]}})
        elif e[0] == "tool":
            _, i, tid, name, piece = e
            if st["cur"] != ("tool", i):
                block(("tool", i), {"type": "tool_use", "id": tid or _id("toolu"), "name": name or "", "input": {}})
                st["tools"] = True
            if piece:
                send("content_block_delta", {"type": "content_block_delta", "index": st["idx"], "delta": {"type": "input_json_delta", "partial_json": piece}})
        elif e[0] == "ping":
            send("ping", {"type": "ping"})
        elif e[0] == "error":
            send("error", {"type": "error", "error": {"type": "api_error", "message": e[1]}})
        else:
            _, fin, u = e
            if st["cur"] is not None:
                send("content_block_stop", {"type": "content_block_stop", "index": st["idx"]})
            send("message_delta", {"type": "message_delta", "delta": {"stop_reason": _stop(st["tools"], fin), "stop_sequence": None},
                                   "usage": {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0)}})
            send("message_stop", {"type": "message_stop"})


# ---------- OpenAI Responses ----------
def responses_to_chat(b, model):
    msgs = [{"role": "system", "content": b["instructions"]}] if b.get("instructions") else []
    items = [{"type": "message", "role": "user", "content": b["input"]}] if isinstance(b.get("input"), str) else b.get("input") or []
    for it in items:
        t = it.get("type", "message")
        if t == "message":
            role, c = {"developer": "system"}.get(it.get("role"), it.get("role")), it.get("content")
            msgs.append({"role": role, "content": c if isinstance(c, str) else _user_content(c) if role == "user" else _text(c)})
        elif t in ("function_call", "custom_tool_call"):  # a custom (freeform) call travels as a function with one `input` string
            args = it.get("arguments") or "{}" if t == "function_call" else json.dumps({"input": it.get("input", "")})
            call = {"id": it["call_id"], "type": "function", "function": {"name": it["name"], "arguments": args}}
            if msgs and msgs[-1]["role"] == "assistant":
                msgs[-1].setdefault("tool_calls", []).append(call)
            else:
                msgs.append({"role": "assistant", "content": None, "tool_calls": [call]})
        elif t in ("function_call_output", "custom_tool_call_output"):
            o = it.get("output")
            msgs.append({"role": "tool", "tool_call_id": it["call_id"], "content": o if isinstance(o, str) else _text(o), "images": _images(o)})
    out = {"model": model, "messages": _hoist_images(msgs), "stream": bool(b.get("stream"))}
    if b.get("max_output_tokens"):
        out["max_tokens"] = b["max_output_tokens"]
    tools = []
    for t in b.get("tools") or []:
        if t.get("type") == "function":
            tools.append({"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                           "parameters": t.get("parameters") or {"type": "object", "properties": {}}}})
        elif t.get("type") == "custom":
            tools.append({"type": "function", "function": {"name": t["name"], "description": (t.get("description") or "") + "\nPut the whole raw text in `input`.",
                                                           "parameters": {"type": "object", "properties": {"input": {"type": "string"}}, "required": ["input"]}}})
    if tools:
        out["tools"] = tools
        tc = b.get("tool_choice")
        if tc in ("auto", "required", "none"):
            out["tool_choice"] = tc
        elif isinstance(tc, dict) and tc.get("name"):
            out["tool_choice"] = {"type": "function", "function": {"name": tc["name"]}}
    return _sampling(b, out)


def custom_tools(b):
    return {t["name"] for t in b.get("tools") or [] if t.get("type") == "custom"}


def _whole(calls, fin):
    """The calls Codex may run: it starts each one it gets, so one the output limit cut off (arguments that no longer parse) is left out."""
    def ok(c):
        try:
            return isinstance(json.loads(c["arguments"] or "{}"), dict)
        except ValueError:
            return False
    return [c for c in calls if fin != "length" or ok(c)]


def response_items(text, calls, custom, mid=None):
    items = [{"type": "message", "id": mid or _id("msg"), "status": "completed", "role": "assistant",
              "content": [{"type": "output_text", "text": text, "annotations": []}]}] if text else []
    for c in calls:
        if c["name"] in custom:
            items.append({"type": "custom_tool_call", "id": _id("ctc"), "status": "completed", "call_id": c["id"], "name": c["name"],
                          "input": str(_args(c["arguments"]).get("input", ""))})
        else:
            items.append({"type": "function_call", "id": _id("fc"), "status": "completed", "call_id": c["id"], "name": c["name"], "arguments": c["arguments"] or "{}"})
    return items


def response_obj(items, u, model, rid=None, fin=None):
    """Codex rejects a usage object with any nested field missing (openai/codex#37141): send every one."""
    i, o = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    end = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}} if fin == "length" else {"status": "completed"}
    return {"id": rid or _id("resp"), "object": "response", "created_at": int(time.time()), **end, "model": model, "output": items,
            "usage": {"input_tokens": i, "input_tokens_details": {"cached_tokens": cached}, "output_tokens": o,
                      "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": i + o}}


def chat_to_response(r, model, custom):
    ch = (r.get("choices") or [{}])[0]
    m, fin = ch.get("message") or {}, ch.get("finish_reason")
    calls = [{"id": c.get("id") or _id("call"), "name": c["function"]["name"], "arguments": c["function"].get("arguments")} for c in m.get("tool_calls") or []]
    return response_obj(response_items(m.get("content") or "", _whole(calls, fin), custom), r.get("usage") or {}, model, fin=fin)


def responses_stream(evts, model, custom, send):
    rid, mid, text, calls = _id("resp"), _id("msg"), "", {}
    started = {"id": rid, "object": "response", "status": "in_progress", "model": model, "output": []}
    send("response.created", {"type": "response.created", "response": started})
    for e in evts:
        if e[0] == "text":
            if not text:
                send("response.output_item.added", {"type": "response.output_item.added", "output_index": 0,
                                                    "item": {"type": "message", "id": mid, "status": "in_progress", "role": "assistant", "content": []}})
            text += e[1]
            send("response.output_text.delta", {"type": "response.output_text.delta", "item_id": mid, "output_index": 0, "content_index": 0, "delta": e[1]})
        elif e[0] in ("tool", "ping"):  # nothing to show yet, but only a write notices a client that hung up
            if e[0] == "tool":
                _, i, tid, name, piece = e
                c = calls.setdefault(i, {"id": None, "name": "", "arguments": ""})
                c["id"], c["name"], c["arguments"] = c["id"] or tid, c["name"] or name or "", c["arguments"] + piece
            send("response.in_progress", {"type": "response.in_progress", "response": started})
        elif e[0] == "error":
            send("response.failed", {"type": "response.failed", "response": {"id": rid, "object": "response", "status": "failed", "model": model, "output": [],
                                                                             "error": {"code": "server_error", "message": e[1]}}})
        else:
            items = response_items(text, [{**c, "id": c["id"] or _id("call")} for c in _whole([c for _, c in sorted(calls.items())], e[1])], custom, mid)
            for n, it in enumerate(items):
                send("response.output_item.done", {"type": "response.output_item.done", "output_index": n, "item": it})
            r = response_obj(items, e[2], model, rid, e[1])
            send(f"response.{r['status']}", {"type": f"response.{r['status']}", "response": r})


# ---------- shared ----------
def events(resp):
    """Chat completion SSE -> ('text', s) / ('tool', index, id, name, args piece) / ('ping',) while it only reasons,
    then ('end', finish_reason, usage), or ('error', message)
    when the engine reports one or its stream stops with neither a finish_reason nor [DONE]: it died, and half a reply is not a whole one."""
    fin, usage, done = None, {}, False
    try:
        for line in resp:
            line = line.decode(errors="replace").strip()
            if not line.startswith("data:"):
                continue
            if line.endswith("[DONE]"):
                done = True
                continue
            try:
                d = json.loads(line[5:])
            except ValueError:
                continue  # a torn or malformed line from the engine: skip it, the stream goes on
            if not isinstance(d, dict):
                continue
            if err := d.get("error"):
                yield "error", str(err.get("message") or err) if isinstance(err, dict) else str(err)
                return
            usage = d.get("usage") or usage
            for c in d.get("choices") or []:
                dl = c.get("delta") or {}
                if dl.get("reasoning_content") or dl.get("reasoning"):
                    yield ("ping",)
                if dl.get("content"):
                    yield "text", dl["content"]
                for t in dl.get("tool_calls") or []:
                    f = t.get("function") or {}
                    yield "tool", t.get("index", 0), t.get("id"), f.get("name"), f.get("arguments") or ""
                fin = c.get("finish_reason") or fin
    except (OSError, http.client.HTTPException):
        pass  # the connection to the engine broke: whether the reply was done by then decides below
    if fin or done:
        yield "end", fin, usage
    else:
        yield "error", "the engine stopped before the reply was finished"


class Bridge(BaseHTTPRequestHandler):
    upstream, key, model = "", None, ""  # run() sets these on a subclass

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _err(self, anth, code, msg):
        self._json(code, {"type": "error", "error": {"type": "api_error", "message": msg}} if anth else {"error": {"message": msg, "type": "api_error"}})

    def _up(self, method, path, body=None):
        h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.key}"} if self.key else {})}
        return urllib.request.urlopen(urllib.request.Request(self.upstream + path, data=body, headers=h, method=method), timeout=3600)

    def _authorized(self):
        """The engine's own key guards the bridge too (Strata in Docker): no key upstream, no key here."""
        tok = self.headers.get("x-api-key") or (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        return not self.key or hmac.compare_digest(tok, self.key)

    def _from_browser(self):
        """A web page's request: browsers send Origin, and a DNS-rebinding page names its own host in Host. CLI clients do neither.
        The forward drops Origin, so a page could make a keyless engine (Ollama) pull models or burn the GPU unseen by its own check."""
        port = self.server.server_address[1]
        return bool(self.headers.get("Origin")) or self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _pass(self, method, body=None):
        try:
            r = self._up(method, self.path, body)
        except urllib.error.HTTPError as e:
            r = e
        except OSError as e:
            return self._err(False, 502, f"engine unreachable: {e}")
        with r:
            self.send_response(r.status)
            self.send_header("Content-Type", r.headers.get("Content-Type", "application/json"))
            self.end_headers()
            try:
                while chunk := r.read1(65536) if hasattr(r, "read1") else r.read(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # client hung up mid-response: with-block closes upstream socket right away

    def do_GET(self):
        if self._from_browser():
            return self._err(False, 403, "requests from a web page are refused")
        if not self._authorized():
            return self._err(False, 401, "wrong or missing API key")
        self._pass("GET")

    def do_POST(self):
        path = self.path.split("?")[0]  # Claude Code calls /v1/messages?beta=true
        anth = path.startswith("/v1/messages")
        if self._from_browser():
            return self._err(anth, 403, "requests from a web page are refused")
        if not self._authorized():
            return self._err(anth, 401, "wrong or missing API key")
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == "/v1/messages/count_tokens":
            return self._json(200, {"input_tokens": len(raw) // 4})  # shortcut: ~4 bytes a token, the engine has no count endpoint
        if path not in ("/v1/messages", "/v1/responses"):
            return self._pass("POST", raw)
        try:
            b = json.loads(raw)
            req = anthropic_to_chat(b, self.model) if anth else responses_to_chat(b, self.model)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return self._err(anth, 400, f"could not translate the request: {e!r}")
        if req["stream"]:
            req["stream_options"] = {"include_usage": True}
        def ask():
            return self._up("POST", "/v1/chat/completions", json.dumps(req).encode())
        try:
            try:
                up = ask()
            except urllib.error.HTTPError as e:
                with e:
                    why = e.read()
                # only a refusal of the image: after any other error a vision model must not answer without having seen it
                if e.code not in (400, 422, 500) or not any(w in why.lower() for w in (b"image", b"multimodal", b"vision", b"string")) \
                        or not _drop_images(req["messages"]):
                    return self._err(anth, e.code, why.decode(errors="replace")[:2000])
                up = ask()
        except urllib.error.HTTPError as e:
            with e:
                return self._err(anth, e.code, e.read().decode(errors="replace")[:2000])
        except OSError as e:
            return self._err(anth, 502, f"engine unreachable: {e}")
        name, custom = b.get("model") or self.model, custom_tools(b)
        with up:
            if not req["stream"]:
                r = json.load(up)
                if not r.get("choices"):  # an error sent with a 200
                    return self._err(anth, 502, json.dumps(r.get("error") or r)[:2000])
                return self._json(200, chat_to_anthropic(r, name) if anth else chat_to_response(r, name, custom))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            def send(ev, data):
                self.wfile.write(f"event: {ev}\ndata: {json.dumps(data)}\n\n".encode())
                self.wfile.flush()
            try:
                if anth:
                    anthropic_stream(events(up), name, send)
                else:
                    responses_stream(events(up), name, custom, send)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client hung up (Esc in Claude Code): with-block closes upstream socket right away


def server(upstream, key, model, port):
    """A bridge bound to 127.0.0.1:port (0 = any free port), not yet serving."""
    h = type("B", (Bridge,), {"upstream": upstream.rstrip("/"), "key": key, "model": model})
    s = ThreadingHTTPServer(("127.0.0.1", port), h)
    s.daemon_threads = True
    return s
