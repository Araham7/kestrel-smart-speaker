"""Fake OpenAI-compatible LLM servers for tests (no model needed)."""
import http.server, json, threading, time


class StreamLLM(http.server.BaseHTTPRequestHandler):
    """SSE answer, one text piece every `delay` seconds (like a slow local model)"""
    pieces = ["Suniye, aaj ka ek mazedaar tathya. ", "Shahad kabhi kharab nahi hota, ",
              "hazaaron saal purana shahad bhi khaane layak milta hai. ", "Hai na kamaal?"]
    delay = 0.6
    requests = []

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        StreamLLM.requests.append(req)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for p in self.pieces:
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": p}}]}).encode() + b"\n\n")
            self.wfile.flush(); time.sleep(self.delay)
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()

    def log_message(self, *a): pass


def serve(handler=StreamLLM, port=0):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
