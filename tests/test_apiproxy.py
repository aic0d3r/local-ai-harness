"""setup/apiproxy.py: Anthropic Messages and Responses requests through the bridge to a mock chat-completions-only engine."""
import json, os, sys, threading, time, urllib.error, urllib.request, http.client, http.server

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import apiproxy as p

SEEN = []  # chat requests the engine got
TOOL = {"on": False}  # the engine answers with a tool call instead of text
BUSY = {"delta": None}  # the engine keeps streaming this delta for 5 s
BLIND = {"on": False, "why": "image input is not supported"}  # the engine takes no images
HUNGUP = threading.Event()  # set when the bridge drops such a stream


class Engine(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = b'{"data":[{"id":"served-model"}]}'
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        assert self.headers.get("Authorization") == "Bearer k", self.headers
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(req)
        if BLIND["on"] and "image_url" in json.dumps(req["messages"]):  # a text-only llama.cpp
            b = json.dumps({"error": {"message": BLIND["why"]}}).encode()
            self.send_response(500); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        usage = {"prompt_tokens": 11, "completion_tokens": 3}
        if not req["stream"]:
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "Bash", "arguments": '{"command":"ls"}'}}]} \
                if TOOL["on"] else {"role": "assistant", "content": "hi"}
            b = json.dumps({"choices": [{"message": msg, "finish_reason": "tool_calls" if TOOL["on"] else "stop"}], "usage": usage}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        self.send_response(200); self.end_headers()
        if BUSY["delta"]:
            chunk = f"data: {json.dumps({'choices': [{'delta': BUSY['delta']}]})}\n\n".encode()
            try:
                for _ in range(500):
                    self.wfile.write(chunk); time.sleep(0.01)
            except OSError:
                HUNGUP.set()
            return
        if TOOL["on"]:  # name and id first, arguments in pieces, as llama.cpp streams them
            chunks = [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "apply_patch", "arguments": ""}}]}}]},
                      {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '{"input": "*** Begin'}}]}}]},
                      {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ' Patch"}'}}]}, "finish_reason": "tool_calls"}]}]
        else:
            chunks = [{"choices": [{"delta": {"content": "he"}}]}, {"choices": [{"delta": {"content": "llo"}, "finish_reason": "stop"}]}]
        for c in chunks + [{"choices": [], "usage": usage}]:
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


eng = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Engine)
threading.Thread(target=eng.serve_forever, daemon=True).start()
br = p.server(f"http://127.0.0.1:{eng.server_port}", "k", "served-model", 0)
threading.Thread(target=br.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{br.server_port}"


def post(path, body, auth=("x-api-key", "k")):
    r = urllib.request.urlopen(urllib.request.Request(B + path, json.dumps(body).encode(), {"Content-Type": "application/json", auth[0]: auth[1]}))
    return r.read().decode()


def sse(text):
    return [(e.split("\n")[0][len("event: "):], json.loads(e.split("\n")[1][len("data: "):])) for e in text.strip().split("\n\n")]


# translation alone: Anthropic history with a tool round trip and an image
c = p.anthropic_to_chat({"system": [{"type": "text", "text": "S", "cache_control": {"type": "ephemeral"}}], "max_tokens": 9, "tool_choice": {"type": "any"},
                         "tools": [{"name": "Bash", "input_schema": {"type": "object"}}, {"type": "web_search_20250305", "name": "web_search"}],
                         "messages": [{"role": "user", "content": "q"},
                                      {"role": "assistant", "content": [{"type": "thinking", "thinking": "t"}, {"type": "text", "text": "run"},
                                                                        {"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command": "ls"}}]},
                                      {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "u1", "content": [{"type": "text", "text": "a.txt"}]},
                                                                   {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}}]}]}, "m")
assert [m["role"] for m in c["messages"]] == ["system", "user", "assistant", "tool", "user"], c
assert c["messages"][0]["content"] == "S" and c["messages"][2]["content"] == "run" and c["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"command": "ls"}'
assert c["messages"][3] == {"role": "tool", "tool_call_id": "u1", "content": "a.txt"} and c["messages"][4]["content"][0]["image_url"]["url"] == "data:image/png;base64,AAA"
assert [t["function"]["name"] for t in c["tools"]] == ["Bash"] and c["tool_choice"] == "required" and c["max_tokens"] == 9 and c["model"] == "m"

# Responses history: developer -> system, a call and its output, a custom (freeform) tool as a one-string function
r = p.responses_to_chat({"instructions": "I", "max_output_tokens": 5, "tools": [{"type": "custom", "name": "apply_patch"}, {"type": "web_search"}],
                         "input": [{"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "D"}]},
                                   {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "U"}]},
                                   {"type": "reasoning", "summary": []},
                                   {"type": "custom_tool_call", "call_id": "x1", "name": "apply_patch", "input": "*** Begin Patch"},
                                   {"type": "custom_tool_call_output", "call_id": "x1", "output": "Done"}]}, "m")
assert [m["role"] for m in r["messages"]] == ["system", "system", "user", "assistant", "tool"], r
assert json.loads(r["messages"][3]["tool_calls"][0]["function"]["arguments"]) == {"input": "*** Begin Patch"} and r["max_tokens"] == 5
assert r["tools"][0]["function"]["parameters"]["required"] == ["input"] and len(r["tools"]) == 1

# images a tool returned: chat takes none in a tool message, so they follow in a user message, after the whole run of tool messages
PNG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}}
URL = "data:image/png;base64,AAA"
use = [{"type": "tool_use", "id": i, "name": "Read", "input": {}} for i in ("u1", "u2")]
res = [{"type": "tool_result", "tool_use_id": "u1", "content": [PNG]}, {"type": "tool_result", "tool_use_id": "u2", "content": [{"type": "text", "text": "b"}]}]
for turns in ([{"role": "user", "content": res + [{"type": "text", "text": "look"}]}],
              [{"role": "user", "content": res[:1]}, {"role": "user", "content": res[1:]}, {"role": "user", "content": "look"}]):
    m = p.anthropic_to_chat({"messages": [{"role": "assistant", "content": use}] + turns}, "m")["messages"]
    assert [x["role"] for x in m] == ["assistant", "tool", "tool", "user"], m
    assert m[1] == {"role": "tool", "tool_call_id": "u1", "content": ""} and m[2]["content"] == "b", m
    assert m[3]["content"] == [{"type": "image_url", "image_url": {"url": URL}}, {"type": "text", "text": "look"}], m
calls = [{"type": "function_call", "call_id": i, "name": "view_image", "arguments": "{}"} for i in ("c1", "c2")]
outs = [{"type": "function_call_output", "call_id": "c1", "output": [{"type": "input_image", "image_url": URL}]},
        {"type": "reasoning", "summary": []},
        {"type": "custom_tool_call_output", "call_id": "c2", "output": "b"}]
for tail in ([], [{"type": "function_call", "call_id": "c3", "name": "f"}]):
    m = p.responses_to_chat({"input": calls + outs + tail}, "m")["messages"]
    assert [x["role"] for x in m] == ["assistant", "tool", "tool", "user"] + ["assistant"] * len(tail), m
    assert set(m[1]) == {"role", "tool_call_id", "content"} and m[3]["content"] == [{"type": "image_url", "image_url": {"url": URL}}], m

# Anthropic over HTTP: ?beta=true, any model name goes to the served model, plain and streamed
a = json.loads(post("/v1/messages?beta=true", {"model": "claude-sonnet-4-5", "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}))
assert a["content"] == [{"type": "text", "text": "hi"}] and a["stop_reason"] == "end_turn" and a["usage"] == {"input_tokens": 11, "output_tokens": 3}, a
assert SEEN[-1]["model"] == "served-model"
ev = sse(post("/v1/messages", {"model": "x", "max_tokens": 50, "stream": True, "messages": [{"role": "user", "content": "hi"}]}))
assert [e for e, _ in ev] == ["message_start", "content_block_start", "content_block_delta", "content_block_delta", "content_block_stop", "message_delta", "message_stop"], ev
assert "".join(d["delta"]["text"] for e, d in ev if e == "content_block_delta") == "hello" and ev[5][1]["usage"]["output_tokens"] == 3
assert SEEN[-1]["stream_options"] == {"include_usage": True}
TOOL["on"] = True
ev = sse(post("/v1/messages", {"model": "x", "max_tokens": 50, "stream": True, "messages": [{"role": "user", "content": "go"}]}))
start = next(d for e, d in ev if e == "content_block_start")["content_block"]
assert start == {"type": "tool_use", "id": "c1", "name": "apply_patch", "input": {}}, start
assert json.loads("".join(d["delta"]["partial_json"] for e, d in ev if e == "content_block_delta")) == {"input": "*** Begin Patch"}
assert ev[-2][1]["delta"]["stop_reason"] == "tool_use"
a = json.loads(post("/v1/messages", {"model": "x", "max_tokens": 50, "messages": [{"role": "user", "content": "go"}]}))
assert a["content"][0] == {"type": "tool_use", "id": "c1", "name": "Bash", "input": {"command": "ls"}} and a["stop_reason"] == "tool_use", a

# Responses over HTTP: streamed custom tool call comes back as custom_tool_call; usage has every nested field Codex needs
ev = sse(post("/v1/responses", {"model": "gpt-5", "stream": True, "tools": [{"type": "custom", "name": "apply_patch"}], "input": "go"}, ("Authorization", "Bearer k")))
done = [d["item"] for e, d in ev if e == "response.output_item.done"]
assert done[0]["type"] == "custom_tool_call" and done[0]["input"] == "*** Begin Patch" and done[0]["call_id"] == "c1", done
u = ev[-1][1]["response"]["usage"]
assert ev[-1][0] == "response.completed" and u["input_tokens_details"]["cached_tokens"] == 0 and u["output_tokens_details"]["reasoning_tokens"] == 0 and u["total_tokens"] == 14, u
TOOL["on"] = False
ev = sse(post("/v1/responses", {"model": "gpt-5", "stream": True, "input": "hi"}, ("Authorization", "Bearer k")))
assert [e for e, _ in ev] == ["response.created", "response.output_item.added", "response.output_text.delta", "response.output_text.delta", "response.output_item.done", "response.completed"], ev
assert ev[-2][1]["item"]["content"][0]["text"] == "hello"
nr = json.loads(post("/v1/responses", {"model": "gpt-5", "input": "hi"}, ("Authorization", "Bearer k")))
assert nr["output"][0]["content"][0]["text"] == "hi" and nr["status"] == "completed", nr

# a client that hangs up (Esc) while the engine only reasons, or only writes tool arguments, is noticed: the engine stream is dropped
for path, delta in (("/v1/messages", {"reasoning_content": "hm"}), ("/v1/responses", {"reasoning": "hm"}),
                    ("/v1/responses", {"tool_calls": [{"index": 0, "function": {"arguments": "x"}}]})):
    BUSY["delta"] = delta
    HUNGUP.clear()
    conn = http.client.HTTPConnection("127.0.0.1", br.server_port)
    conn.request("POST", path, json.dumps({"stream": True, "messages": [], "input": "hi"}), {"x-api-key": "k"})
    resp = conn.getresponse()
    resp.readline()
    resp.close()
    assert HUNGUP.wait(3), (path, delta)
BUSY["delta"] = None

# pass-through, the count estimate, and the engine's key guarding the bridge
assert json.loads(urllib.request.urlopen(urllib.request.Request(B + "/v1/models", headers={"Authorization": "Bearer k"})).read())["data"][0]["id"] == "served-model"
assert json.loads(post("/v1/messages/count_tokens", {"messages": [{"role": "user", "content": "x" * 400}]}))["input_tokens"] > 50
try:
    post("/v1/messages", {"messages": []}, ("x-api-key", "wrong")); raise AssertionError("a wrong key must be refused")
except urllib.error.HTTPError as e:
    assert e.code == 401 and json.load(e)["type"] == "error"
# a web page is refused even with no key upstream: browsers send Origin, a DNS-rebinding page sends its own Host
for hdr in ({"Origin": "https://evil.example"}, {"Host": f"evil.example:{br.server_port}"}):
    try:
        urllib.request.urlopen(urllib.request.Request(B + "/api/pull", b'{"model": "x"}', {"Authorization": "Bearer k", **hdr})); raise AssertionError(hdr)
    except urllib.error.HTTPError as e:
        assert e.code == 403, (hdr, e.code)
assert json.loads(urllib.request.urlopen(urllib.request.Request(f"http://localhost:{br.server_port}/v1/models", headers={"Authorization": "Bearer k"})).read())["data"]
# events(): a torn or empty data: line from the engine is skipped, the rest of the stream and the end event still come through
assert list(p.events(iter([b'data: {"choices":[{"delta":{"content":"hi"}}]}\n', b'data: {"choices": [{"delta":{"con\n',
                                b"data: \n", b'data: {"choices":[{"delta":{"content":"!"},"finish_reason":"stop"}]}\n', b"data: [DONE]\n"]))) \
    == [("text", "hi"), ("text", "!"), ("end", "stop", {})]

# half a reply is never reported as a whole one: an engine that dies, reports an error, or hits the output limit
def reply(kind, *chunks):  # what each client is told at the end of that engine stream
    lines = [f"data: {json.dumps(c)}\n".encode() for c in chunks]
    out = []
    (lambda s: p.anthropic_stream(p.events(iter(lines)), "m", s) if kind == "claude" else p.responses_stream(p.events(iter(lines)), "m", set(), s))(lambda ev, d: out.append((ev, d)))
    return out
half = {"choices": [{"delta": {"content": "I will now"}}]}
oops = {"error": {"code": 500, "message": "KV cache is full"}}
cut = {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "Write", "arguments": '{"path": "a.py", "content": "imp'}}]}}]}
whole = {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "b", "function": {"name": "Bash", "arguments": '{"command": "ls"}'}}]}}]}
length = {"choices": [{"delta": {}, "finish_reason": "length"}]}
for chunks, why in (((half,), "stopped before"), ((half, oops), "KV cache is full")):
    ev, d = reply("claude", *chunks)[-1]
    assert ev == "error" and d["type"] == "error" and why in d["error"]["message"], (ev, d)
    ev, d = reply("codex", *chunks)[-1]
    assert ev == "response.failed" and d["response"]["status"] == "failed" and why in d["response"]["error"]["message"], (ev, d)
def broken():
    yield f"data: {json.dumps(half)}\n".encode()
    raise ConnectionResetError("engine gone")
assert list(p.events(broken()))[-1][0] == "error"
think = {"choices": [{"delta": {"reasoning_content": "hm"}}]}
assert ("ping", {"type": "ping"}) in reply("claude", think, length)
assert [ev for ev, _ in reply("codex", think, length)][:2] == ["response.created", "response.in_progress"]
assert next(d for ev, d in reply("claude", cut, length) if ev == "message_delta")["delta"]["stop_reason"] == "max_tokens"
out = reply("codex", cut, whole, length)
assert out[-1][0] == "response.incomplete" and out[-1][1]["response"]["incomplete_details"] == {"reason": "max_output_tokens"}, out[-1]
assert [d["item"]["name"] for ev, d in out if ev == "response.output_item.done"] == ["Bash"]  # Codex runs what it gets: not the cut call
nr = {"choices": [{"message": {"content": "x", "tool_calls": [{"id": "a", "function": {"name": "Write", "arguments": '{"path": "a'}}]}, "finish_reason": "length"}]}
assert p.chat_to_anthropic(nr, "m")["stop_reason"] == "max_tokens"
r = p.chat_to_response(nr, "m", set())
assert r["status"] == "incomplete" and [i["type"] for i in r["output"]] == ["message"], r

# a text-only engine: the turn goes through with a note in the image's place, not an error on this and every later turn
BLIND["on"] = True
r = json.loads(post("/v1/messages", {"max_tokens": 50, "messages": [{"role": "user", "content": [PNG, {"type": "text", "text": "what is it"}]}]}))
assert r["content"] == [{"type": "text", "text": "hi"}], r
assert SEEN[-1]["messages"][0]["content"] == "[image left out: the engine refused it]\nwhat is it", SEEN[-1]
BLIND["why"], sent = "failed to find a memory slot", len(SEEN)  # any other error reaches the client, image and all
try:
    post("/v1/messages", {"max_tokens": 50, "messages": [{"role": "user", "content": [PNG]}]})
    raise AssertionError("an unrelated 500 was retried without the image")
except urllib.error.HTTPError as e:
    assert e.code == 500 and b"memory slot" in e.read()
assert len(SEEN) == sent + 1
BLIND["on"] = False

# _pass() swallows client disconnect and still closes the upstream response
closed = []
class FakeUp:
    status = 200
    headers = {"Content-Type": "application/json"}
    def read(self, n=-1): return b'{"ok":true}'
    def __enter__(self): return self
    def __exit__(self, *a): closed.append(True)
class FakeWFile:
    def write(self, _): raise BrokenPipeError()
h = object.__new__(p.Bridge)
h.path, h.headers, h.wfile = "/v1/models", {}, FakeWFile()
h._up = lambda *a, **k: FakeUp()
h.send_response = lambda code: None
h.send_header = lambda k, v: None
h.end_headers = lambda: None
h._pass("GET")
assert closed == [True]
print("ok")
