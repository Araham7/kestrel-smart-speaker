"""LLM client for any OpenAI-compatible chat API, with tool (function) calling.

Works with (all speak the same /v1/chat/completions JSON):
  llama.cpp   llama-server -m qwen2.5-3b-instruct-q4_k_m.gguf --jinja --port 8080   base_url http://127.0.0.1:8080/v1
  Ollama      ollama serve; ollama pull qwen2.5:3b                                  base_url http://127.0.0.1:11434/v1
  cloud       OpenAI / Groq / OpenRouter / ...  base_url + API key in an env variable

No SDK: plain urllib in a worker thread, so the asyncio server never blocks.
"""
import asyncio
import json
import os
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


class LLM:
    def __init__(self, base_url, model, api_key_env=None, timeout=40, temperature=0.3, max_tokens=180):
        self.base = base_url.rstrip("/")
        self.model, self.timeout, self.temp, self.max_tokens = model, timeout, temperature, max_tokens
        self.key = os.environ.get(api_key_env) if api_key_env else None

    def _post(self, payload):
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {self.key}"} if self.key else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise LLMError(f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise LLMError(repr(e))

    async def chat(self, messages, tools=None):
        """-> the assistant message dict ({"content":..., "tool_calls":[...]})"""
        payload = {"model": self.model, "messages": messages, "temperature": self.temp, "max_tokens": self.max_tokens}
        if tools:
            payload["tools"] = tools; payload["tool_choice"] = "auto"
        data = await asyncio.get_running_loop().run_in_executor(None, self._post, payload)
        try:
            return data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"bad response: {str(data)[:300]}")

    async def run(self, messages, tools, execute, max_rounds=3):
        """Tool loop: ask -> run requested tools -> give results back -> ... -> final text.
        `execute(name, args)` is async and returns a short string result."""
        msgs = list(messages)
        for _ in range(max_rounds):
            m = await self.chat(msgs, tools)
            calls = m.get("tool_calls") or []
            if not calls:
                return (m.get("content") or "").strip()
            msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
            for c in calls:
                fn = c.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                try:
                    result = await execute(fn.get("name", ""), args)
                except Exception as e:
                    result = f"error: {e!r}"
                msgs.append({"role": "tool", "tool_call_id": c.get("id", ""), "name": fn.get("name", ""),
                             "content": str(result)})
        m = await self.chat(msgs)                       # out of rounds: ask for plain text
        return (m.get("content") or "").strip()


# ----------------------------------------------------------------------------- streaming
import re as _re
import threading as _th

_SENT_END = _re.compile(r"[.!?।]+[\"')\]]*\s+")       # end mark + space (not "2." of "2.5")


class SentenceSplitter:
    """feed text pieces, get whole sentences out (so TTS can start on the first one)"""
    def __init__(self, min_chars=12, max_chars=160):
        self.buf, self.min, self.max = "", min_chars, max_chars

    @staticmethod
    def clean(t):
        return t.replace("*", "").replace("#", "").replace("`", "").strip()

    def feed(self, piece):
        self.buf += piece
        out = []
        while True:
            m = next((mm for mm in _SENT_END.finditer(self.buf) if mm.end() >= self.min), None)
            if m is None:
                if len(self.buf) > self.max:                     # very long sentence: cut at a comma/space
                    cut = max(self.buf.rfind(",", 0, self.max), self.buf.rfind(" ", 0, self.max))
                    if cut > self.min:
                        out.append(self.clean(self.buf[:cut + 1])); self.buf = self.buf[cut + 1:]; continue
                break
            sent = self.clean(self.buf[:m.end()])
            self.buf = self.buf[m.end():]
            if sent: out.append(sent)
        return out

    def flush(self):
        s, self.buf = self.clean(self.buf), ""
        return [s] if s else []


def _stream_post(self, payload, loop, q):
    """worker thread: POST with stream=true, push parsed SSE JSON objects into an asyncio queue"""
    put = lambda x: loop.call_soon_threadsafe(q.put_nowait, x)
    req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "text/event-stream",
                                          **({"Authorization": f"Bearer {self.key}"} if self.key else {})})
    try:
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            if "event-stream" not in (r.headers.get("Content-Type") or ""):
                put(("whole", json.loads(r.read().decode())))     # server ignored stream=true
                return
            for raw in r:
                line = raw.decode(errors="replace").strip()
                if not line.startswith("data:"): continue
                data = line[5:].strip()
                if data == "[DONE]": break
                try: put(("delta", json.loads(data)))
                except ValueError: pass
    except urllib.error.HTTPError as e:
        put(("error", f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"))
    except Exception as e:
        put(("error", repr(e)))
    finally:
        put(("end", None))


async def _chat_stream(self, messages, tools, on_text):
    """one streamed request. Text deltas go to on_text(piece) while no tool call has shown up.
    -> assistant message dict like chat()"""
    payload = {"model": self.model, "messages": messages, "temperature": self.temp,
               "max_tokens": self.max_tokens, "stream": True}
    if tools: payload["tools"] = tools; payload["tool_choice"] = "auto"
    loop = asyncio.get_running_loop()
    q = asyncio.Queue()
    _th.Thread(target=_stream_post, args=(self, payload, loop, q), daemon=True).start()
    content, calls = "", {}
    while True:
        kind, obj = await q.get()
        if kind == "end": break
        if kind == "error": raise LLMError(obj)
        if kind == "whole":
            m = obj["choices"][0]["message"]
            if m.get("content") and not m.get("tool_calls"): on_text(m["content"])
            return m
        for ch in obj.get("choices", []):
            d = ch.get("delta") or {}
            for tc in d.get("tool_calls") or []:                 # arguments arrive in pieces
                c = calls.setdefault(tc.get("index", 0), {"id": "", "type": "function",
                                                           "function": {"name": "", "arguments": ""}})
                if tc.get("id"): c["id"] = tc["id"]
                f = tc.get("function") or {}
                if f.get("name"): c["function"]["name"] += f["name"]
                if f.get("arguments"): c["function"]["arguments"] += f["arguments"]
            if d.get("content"):
                content += d["content"]
                if not calls: on_text(d["content"])
    msg = {"role": "assistant", "content": content}
    if calls: msg["tool_calls"] = [calls[i] for i in sorted(calls)]
    return msg


async def _run_stream(self, messages, tools, execute, on_text, max_rounds=3):
    """like run(), but the final answer is streamed into on_text(piece)"""
    msgs = list(messages)
    for _ in range(max_rounds):
        m = await self.chat_stream(msgs, tools, on_text)
        calls = m.get("tool_calls") or []
        if not calls:
            return (m.get("content") or "").strip()
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
        for c in calls:
            fn = c.get("function", {})
            try: args = json.loads(fn.get("arguments") or "{}")
            except ValueError: args = {}
            try: result = await execute(fn.get("name", ""), args)
            except Exception as e: result = f"error: {e!r}"
            msgs.append({"role": "tool", "tool_call_id": c.get("id", ""), "name": fn.get("name", ""), "content": str(result)})
    m = await self.chat_stream(msgs, None, on_text)
    return (m.get("content") or "").strip()


LLM.chat_stream = _chat_stream
LLM.run_stream = _run_stream
