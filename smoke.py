"""Exercise a fresh local container, without provider credentials."""
import concurrent.futures
import json
import os
import time
import urllib.request

URL = 'http://127.0.0.1:8765'
client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(30):
    try:
        with client.open(URL+'/healthz', timeout=2) as response:
            assert json.load(response)['status'] == 'ok'
        break
    except OSError:
        if attempt == 29:
            raise
        time.sleep(.5)


def request(index):
    started = time.monotonic()
    payload = {'messages': [{'role': 'user', 'content': 'Translate to Hindi'}]}
    req = urllib.request.Request(URL+'/route', json.dumps(payload).encode(),
        {'Authorization': 'Bearer '+os.environ['CORTEX_TOKENS'], 'Content-Type': 'application/json'})
    with client.open(req, timeout=5) as response:
        assert response.status == 200 and json.load(response)['tier'] in ('fast', 'deep')
    return (time.monotonic()-started)*1000


with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    times = sorted(pool.map(request, range(200)))
print(f'200 / 200 routes, 8 clients, p95 {times[189]:.2f} ms')
