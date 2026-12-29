"""Loopback-only HTTP router. With no upstream, completions fail closed."""
import json
import os
import threading
import time
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from policy import route, score

slots = threading.BoundedSemaphore(4)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def complete(messages, tier):
    url = os.getenv('CORTEX_ENDPOINT', '')
    model = os.getenv('CORTEX_'+tier.upper())
    key = os.getenv('CORTEX_KEY')
    if urlparse(url).scheme != 'https' or not model or not key:
        return 503, {'error': 'Configure HTTPS endpoint, model and key first'}
    body = json.dumps(dict(model=model, messages=messages, stream=False)).encode()
    request = urllib.request.Request(url, body, {
        'Content-Type':'application/json','Authorization':'Bearer '+key})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as r:
            data = r.read(2_000_001)
            if len(data) <= 2_000_000:
                result = json.loads(data)
                if isinstance(result, dict) and result.get('choices'):
                    return 200, result
    except (OSError, ValueError, RecursionError):
        pass
    return 502, {'error':'Upstream failed or returned invalid data'}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass

    def send(self, status, result, tier=None):
        payload = json.dumps(result).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)))
        self.send_header('Cache-Control','no-store')
        if tier:
            self.send_header('X-Cortex-Tier',tier)
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if self.path not in ('/route','/v1/chat/completions'):
            return self.send(404, {'error':'Unknown endpoint'})
        if self.headers.get('Origin') or self.headers.get_content_type()!='application/json':
            return self.send(403, {'error':'Only local JSON clients supported'})
        try:
            n = int(self.headers.get('Content-Length','0'))
            if not 0<n<=65536:
                return self.send(413, {'error':'Expected 1–65536 bytes'})
            obj = json.loads(self.rfile.read(n))
            messages = obj['messages']
            if not isinstance(messages,list) or not messages or obj.get('stream',False):
                raise ValueError()
            for m in messages:
                if set(m)!= {'role','content'} or m['role'] not in ('system','user','assistant') or not isinstance(m['content'],str) or not m['content'].strip():
                    raise ValueError()
            prompt = messages[-1]['content']
            if messages[-1]['role']!='user':
                raise ValueError()
        except (TypeError, KeyError, ValueError, RecursionError):
            return self.send(400, {'error':'Expected text messages ending in a user turn, no streaming'})
        tier = route(prompt)
        if self.path=='/route':
            return self.send(200, dict(tier=tier, score=score(prompt)), tier)
        if not slots.acquire(False):
            return self.send(429, {'error':'All upstream slots busy'})
        start = time.monotonic()
        try:
            status, result = complete(messages, tier)
        finally:
            slots.release()
        print(json.dumps(dict(tier=tier, status=status, elapsed_ms=round(1000*(time.monotonic()-start)))), flush=True)
        self.send(status, result, tier)


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1',8765), Handler).serve_forever()
