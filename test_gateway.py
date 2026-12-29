import asyncio
import json
import secrets
import unittest
from unittest.mock import patch

import httpx

from gateway import COMPLETIONS, Gateway, MAX_OUTPUT
import policy

REQUEST = {"messages": [{"role": "user", "content": "Translate to Hindi"}]}
RESULT = {"choices": [{"message": {"content": "Hello"}}]}


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.token = secrets.token_hex(32)
        self.env = {"CORTEX_TOKENS": self.token}
        self.upstream = dict(self.env, CORTEX_ENDPOINT="https://provider.invalid/completions",
                             CORTEX_FAST="small", CORTEX_DEEP="large", CORTEX_KEY="test-provider")
        self.app = Gateway(self.env)

    async def request(self, path="/route", data=REQUEST, token=None, **extra):
        headers = {"authorization": "Bearer " + (token or self.token), **extra}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                     base_url="http://localhost") as client:
            if path in ("/healthz", "/metrics"):
                return await client.get(path, headers=headers)
            return await client.post(path, json=data, headers=headers)

    def test_policy(self):
        self.assertEqual(policy.score("zebra"), .5)
        self.assertEqual(policy.benchmark()["correct"], 18)
        self.assertEqual(policy.route("Design distributed systems"), "deep")

    def test_configuration(self):
        for env in ({}, dict(self.env, CORTEX_KEY="x"),
                    dict(self.upstream, CORTEX_ENDPOINT="http://example.org")):
            with self.assertRaises(ValueError):
                Gateway(env)

    async def test_access(self):
        self.assertEqual((await self.request("/healthz", token="bad")).status_code, 200)
        self.assertEqual((await self.request("/metrics", token="bad")).status_code, 401)
        self.assertEqual((await self.request(token="bad")).status_code, 401)
        self.assertEqual((await self.request(COMPLETIONS)).status_code, 503)
        self.assertEqual((await self.request()).json()["tier"], "fast")
        self.assertEqual((await self.request("/metrics")).json()["requests"]["401"], 2)

    async def test_validation(self):
        for data in ({}, dict(REQUEST, stream=True), dict(REQUEST, model="unknown"),
                     {"messages": [{"role": "assistant", "content": "x"}]}):
            self.assertEqual((await self.request(data=data)).status_code, 400)
        self.assertEqual((await self.request(data="a" * 65536)).status_code, 413)
        self.assertEqual((await self.request(origin="https://example.org")).status_code, 415)

    async def test_rpm_windows(self):
        other = secrets.token_hex(32)
        self.app = Gateway(dict(CORTEX_RPM="1", CORTEX_TOKENS=self.token + "," + other))
        self.assertEqual((await self.request()).status_code, 200)
        self.assertEqual((await self.request()).status_code, 429)
        self.assertEqual((await self.request(token=other)).status_code, 200)
        self.app.windows[0][0] -= 61
        self.assertEqual((await self.request()).status_code, 200)

    async def test_routing_and_redaction(self):
        def provider(req):
            self.assertEqual(json.loads(req.content)["model"], "small")
            self.assertEqual(req.headers["authorization"], "Bearer test-provider")
            return httpx.Response(200, stream=httpx.ByteStream(json.dumps(RESULT).encode()))
        self.app = Gateway(self.upstream, httpx.MockTransport(provider))
        with patch("builtins.print") as log:
            response = await self.request(COMPLETIONS)
            self.assertEqual(response.json(), RESULT)
            self.assertEqual(response.headers["x-cortex-tier"], "fast")
            self.assertEqual(json.loads(log.call_args.args[0])["request_id"], response.headers["x-request-id"])
            for secret in (self.token, "Translate", "test-provider", "Hello"):
                self.assertNotIn(secret, str(log.call_args))

    async def test_failures(self):
        def timeout(_):
            raise httpx.ReadTimeout("timeout")
        for code, provider in [
            (504, timeout), (503, lambda _: httpx.Response(429)),
            (502, lambda _: httpx.Response(302, headers={"location": "https://other.invalid"})),
            (502, lambda _: httpx.Response(200, stream=httpx.ByteStream(b"{}"))),
            (502, lambda _: httpx.Response(200, stream=httpx.ByteStream(b"x" * (MAX_OUTPUT + 1))))
        ]:
            self.app = Gateway(self.upstream, httpx.MockTransport(provider))
            self.assertEqual((await self.request(COMPLETIONS)).status_code, code)
            self.assertEqual(self.app.inflight, 0)

    async def test_backpressure_and_cancellation(self):
        full = asyncio.Event()
        async def wait(_):
            if self.app.inflight == 4:
                full.set()
            await asyncio.Event().wait()
        self.app = Gateway(self.upstream, httpx.MockTransport(wait))
        pending = [asyncio.create_task(self.request(COMPLETIONS)) for _ in range(4)]
        await asyncio.wait_for(full.wait(), 2)
        self.assertEqual((await self.request(COMPLETIONS)).status_code, 503)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self.assertEqual(self.app.inflight, 0)
