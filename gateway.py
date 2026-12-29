"""Single-worker ASGI gateway. Only the operator configures destinations."""
import asyncio
import hmac
import json
import os
import secrets
import time
from collections import Counter, deque
from urllib.parse import urlsplit

import httpx
import uvicorn

from policy import THRESHOLD, score

COMPLETIONS = "/v1/chat/completions"
MAX_INPUT = 65536
MAX_OUTPUT = 2_000_000


class Failure(Exception):
    def __init__(self, status, reason):
        self.status = status
        self.reason = reason


def validate(obj: dict) -> list[dict]:
    if not isinstance(obj, dict) or set(obj) - {"messages", "stream"} or obj.get("stream", False) is not False:
        raise ValueError
    messages = obj.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 64:
        raise ValueError
    for msg in messages:
        if not isinstance(msg, dict) or set(msg) != {"role", "content"}:
            raise ValueError
        if msg["role"] not in ("user", "assistant", "system"):
            raise ValueError
        if not isinstance(msg["content"], str) or not msg["content"].strip():
            raise ValueError
        msg["content"].encode("utf8")
    if messages[-1]["role"] != "user":
        raise ValueError
    return messages


async def read_messages(receive) -> list[dict]:
    data = bytearray()
    try:
        async with asyncio.timeout(5):
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    raise Failure(400, "Disconnected")
                if len(data) + len(event["body"]) > MAX_INPUT:
                    raise Failure(413, "Input exceeds 64 KiB")
                data.extend(event["body"])
                if not event.get("more_body"):
                    return validate(json.loads(data.decode("utf8")))
    except TimeoutError:
        raise Failure(408, "Input timeout") from None
    except (ValueError, RecursionError):
        raise Failure(400, "Expected text messages ending in a user turn, no streaming") from None


class Gateway:
    def __init__(self, env, transport=None):
        self.tokens = env.get("CORTEX_TOKENS", "").split(",")
        if not 1 <= len(self.tokens) <= 128 or len(set(self.tokens)) != len(self.tokens) or any(
            not 32 <= len(t) <= 256 or not t.isascii() or not t.isprintable() or " " in t
            for t in self.tokens
        ):
            raise ValueError("Set CORTEX_TOKENS to distinct, comma-separated 32–256 character tokens")
        self.windows = [deque() for _ in self.tokens]
        self.rpm = int(env.get("CORTEX_RPM", "60"))
        if not 1 <= self.rpm <= 10000:
            raise ValueError("Invalid requests per minute")
        self.endpoint = env.get("CORTEX_ENDPOINT", "")
        self.models = {t: env.get("CORTEX_" + t.upper()) for t in ("fast", "deep")}
        self.key = env.get("CORTEX_KEY")
        if self.endpoint or self.key or any(self.models.values()):
            parsed = urlsplit(self.endpoint)
            if (not self.key or not all(self.models.values()) or parsed.scheme != "https"
                    or not parsed.hostname or parsed.username is not None or parsed.fragment
                    or parsed.query or self.key in self.tokens):
                raise ValueError("Set a full HTTPS endpoint, both models and a separate provider key")
        self.transport = transport
        self.inflight = 0
        self.counts = Counter()

    def authorize(self, headers):
        supplied = headers.get_list("authorization")
        if len(supplied) == 1:
            for i, token in enumerate(self.tokens):
                if hmac.compare_digest(supplied[0].encode(), b"Bearer " + token.encode()):
                    return self.windows[i]
        raise Failure(401, "Bearer token required")

    def limit(self, window):
        now = time.monotonic()
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) >= self.rpm:
            raise Failure(429, "Request limit reached")
        window.append(now)

    async def complete(self, messages, tier):
        if not self.endpoint:
            raise Failure(503, "Provider disabled")
        if self.inflight >= 4:
            raise Failure(503, "Provider busy")
        self.inflight += 1
        try:
            async with asyncio.timeout(20), httpx.AsyncClient(
                timeout=httpx.Timeout(15, connect=3), trust_env=False,
                follow_redirects=False, transport=self.transport,
            ) as client:
                headers = {"Authorization": "Bearer " + self.key, "Accept-Encoding": "identity"}
                body = dict(messages=messages, model=self.models[tier], stream=False, max_tokens=1024)
                async with client.stream("POST", self.endpoint, headers=headers, json=body) as response:
                    if response.status_code == 429:
                        raise Failure(503, "Provider throttled")
                    if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
                        raise Failure(502, "Provider rejected request")
                    data = bytearray()
                    async for chunk in response.aiter_raw():
                        if len(data) + len(chunk) > MAX_OUTPUT:
                            raise Failure(502, "Provider response too large")
                        data.extend(chunk)
                    result = json.loads(data)
                    choices = result["choices"]
                    if not isinstance(choices, list) or not isinstance(choices[0]["message"]["content"], str):
                        raise ValueError
                    json.dumps(result, allow_nan=False)
                    return result
        except (TimeoutError, httpx.TimeoutException):
            raise Failure(504, "Provider timed out") from None
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, RecursionError):
            raise Failure(502, "Invalid provider response") from None
        finally:
            self.inflight -= 1

    async def dispatch(self, scope, receive, log):
        path, method = scope["path"], scope["method"]
        if (path, method) == ("/healthz", "GET"):
            return {"status": "ok"}
        headers = httpx.Headers(scope["headers"])
        window = self.authorize(headers)
        if (path, method) == ("/metrics", "GET"):
            return {"requests": dict(self.counts), "inflight": self.inflight,
                    "provider_enabled": bool(self.endpoint)}
        self.limit(window)
        if method != "POST" or path not in ("/route", COMPLETIONS):
            raise Failure(404, "Unknown endpoint")
        if "origin" in headers or headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise Failure(415, "Server-side JSON clients only")
        messages = await read_messages(receive)
        value = score(messages[-1]["content"])
        tier = log["tier"] = "deep" if value >= THRESHOLD else "fast"
        if path == "/route":
            return {"tier": tier, "score": value}
        return await self.complete(messages, tier)

    async def __call__(self, scope, receive, send):
        started = time.monotonic()
        log = {"request_id": secrets.token_hex(12)}
        status = 200
        try:
            result = await self.dispatch(scope, receive, log)
        except Failure as exc:
            status, result = exc.status, {"error": exc.reason}
        except Exception:
            status, result = 500, {"error": "Internal error"}
        self.counts[status] += 1
        log.update(status=status, elapsed_ms=round(1000 * (time.monotonic() - started), 2))
        print(json.dumps(log), flush=True)
        headers = [(b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                   (b"x-request-id", log["request_id"].encode())]
        if status == 401:
            headers.append((b"www-authenticate", b"Bearer"))
        if status == 429:
            headers.append((b"retry-after", b"60"))
        if "tier" in log:
            headers.append((b"x-cortex-tier", log["tier"].encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": json.dumps(result).encode()})


if __name__ == "__main__":
    uvicorn.run(Gateway(os.environ), host=os.getenv("CORTEX_BIND", "127.0.0.1"), port=8765,
                lifespan="off", ws="none", access_log=False, proxy_headers=False,
                limit_concurrency=64, timeout_keep_alive=5, timeout_graceful_shutdown=25)
