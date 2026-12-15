"""Optional example for a locally installed, offline chat-completions model.

Run python examples/local_answer_page.py --model MODEL. Use the printed loopback
URL with the visibility browser command. No engine credentials or remote calls.
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets

import httpx

PAGE = """<!doctype html><meta charset="utf-8"><title>Offline model</title>
<textarea data-df-question></textarea><button data-df-submit>Ask</button>
<section data-df-status="idle"><p data-df-answer></p></section>
<script>
document.querySelector('button').onclick=async()=>{
  const panel=document.querySelector('section');
  try{
    const res=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({question:document.querySelector('textarea').value})});
    if(!res.ok)throw Error();
    document.querySelector('p').textContent=(await res.json()).answer;
    panel.dataset.dfStatus='complete';
  }catch{
    panel.textContent='Model unavailable or incomplete response.';
    panel.dataset.dfStatus='error';
  }
};
</script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _valid(self):
        return self.path == self.server.path and self.headers.get("Host") == self.server.host

    def do_GET(self):
        if not self._valid():
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def do_POST(self):
        if not self._valid() or self.headers.get("Origin") != "http://" + self.server.host:
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 4096:
                return self.send_error(400)
            question = json.loads(self.rfile.read(length))["question"]
            if not isinstance(question, str) or not 1 <= len(question) <= 400:
                return self.send_error(400)
            response = httpx.post(self.server.endpoint, json={
                "model": self.server.model, "messages": [{"role": "user", "content": question}],
                "temperature": 0, "max_tokens": 768, "stream": False,
            }, timeout=110, follow_redirects=False, trust_env=False)
            response.raise_for_status()
            choice = response.json()["choices"][0]
            answer = choice["message"]["content"]
            if (choice.get("finish_reason") not in (None, "stop") or choice["message"].get("refusal")
                    or not isinstance(answer, str) or not answer.strip()):
                return self.send_error(502)
        except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError, AttributeError):
            return self.send_error(502)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"answer": answer}).encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--port", type=int, default=8080, help="Port of the offline model server")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Use a port between 1 and 65535.")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.path = "/" + secrets.token_urlsafe(24)
        server.host = f"127.0.0.1:{server.server_port}"
        server.endpoint = f"http://127.0.0.1:{args.port}/v1/chat/completions"
        server.model = args.model
        print("http://" + server.host + server.path, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
