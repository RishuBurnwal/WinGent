"""Mock API server for live-testing AutoCua's "Other API" custom provider.

Run:  venv/Scripts/python.exe memory/evidence/mock_custom_api.py [port]
Routes (prefix ok|fail, then protocol paths):
  /<prefix>/v1/models            -> model list (fail: 500)
  /<prefix>/v1/chat/completions  -> OpenAI Chat Completions reply
  /<prefix>/v1/messages          -> Anthropic Messages reply
  /<prefix>/v1/responses         -> OpenAI Responses reply
  /__log                         -> every request seen (JSON)
  /__reset                       -> clear the log
The reply echoes the first offered tool as a tool call (done/summary) when
tools are sent, else plain text. Every request's path, headers and body are
recorded so the test can check max tokens, thinking effort, protocol fields
and that no image was sent.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 28199
LOG = []
LOCK = threading.Lock()


def _first_tool_name(body):
    tools = body.get("tools") or []
    if not tools:
        return None
    t = tools[0] or {}
    if isinstance(t.get("function"), dict):
        return t["function"].get("name")
    return t.get("name")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, data):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/__log":
            with LOCK:
                return self._send(200, list(LOG))
        if self.path == "/__reset":
            with LOCK:
                LOG.clear()
            return self._send(200, {"ok": True})
        if self.path.startswith("/fail/"):
            return self._send(500, {"error": {"message": "mock failure"}})
        if self.path.endswith("/v1/models"):
            return self._send(200, {"data": [{"id": "mock-model"}, {"id": "mock-model-2"}]})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        headers = {k.lower(): v for k, v in self.headers.items()}
        with LOCK:
            LOG.append({"method": "POST", "path": self.path,
                        "headers": {k: headers.get(k) for k in
                                    ("authorization", "x-api-key", "anthropic-version", "content-type")},
                        "body": body})
        if self.path.startswith("/fail/"):
            return self._send(500, {"error": {"message": "mock failure"}})
        tool = _first_tool_name(body)
        if self.path.endswith("/v1/chat/completions"):
            msg = {"role": "assistant", "content": "hello from mock openai"}
            if tool:
                msg["tool_calls"] = [{"id": "call_1", "type": "function",
                                      "function": {"name": tool, "arguments": json.dumps({"summary": "ok"})}}]
            return self._send(200, {"id": "chatcmpl_1", "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
        if self.path.endswith("/v1/messages"):
            content = [{"type": "thinking", "thinking": "mock thinking", "signature": "sig-mock"},
                       {"type": "text", "text": "hello from mock anthropic"}]
            stop = "end_turn"
            if tool:
                content.append({"type": "tool_use", "id": "toolu_1", "name": tool, "input": {"summary": "ok"}})
                stop = "tool_use"
            return self._send(200, {"id": "msg_1", "type": "message", "role": "assistant",
                                    "stop_reason": stop, "content": content,
                                    "usage": {"input_tokens": 12, "output_tokens": 8}})
        if self.path.endswith("/v1/responses"):
            output = [{"type": "message", "role": "assistant",
                       "content": [{"type": "output_text", "text": "hello from mock responses"}]}]
            if tool:
                output.append({"type": "function_call", "call_id": "call_r1", "name": tool,
                               "arguments": json.dumps({"summary": "ok"}), "status": "completed"})
            return self._send(200, {"id": "resp_1", "status": "completed", "output": output,
                                    "usage": {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}})
        return self._send(404, {"error": "not found"})


def serve(port=PORT):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    print(f"mock custom API listening on http://127.0.0.1:{PORT}", flush=True)
    serve(PORT)
