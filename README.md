# Cortex

Open index.html offline for the interactive routing benchmark. Publish index.html and policy.js together on GitHub Pages. The slider affects the browser experiment only. No prompts leave the page.

## Reproduce locally

Python 3.10+, standard library. Run in this folder.

```sh
python3 policy.py
python3 -B -m unittest -v
python3 gateway.py
```

The first command retrains and exports policy.js. The second uses an ephemeral loopback port and mock upstream. With the server running, in another terminal use

```sh
curl -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"Translate to Hindi"}]}' http://127.0.0.1:8765/route
```

For optional real inference, set CORTEX_ENDPOINT to the full HTTPS chat completions URL, CORTEX_FAST and CORTEX_DEEP to provider model IDs and CORTEX_KEY via a private environment or secret manager before starting the server. POST the same body to /v1/chat/completions. This sends the entire conversation to the configured service and may incur charges. Only text messages are forwarded. Model selection uses the last user message. Streaming is rejected. Other top-level options are ignored. Inspect X-Cortex-Tier in response headers. No configuration returns 503.

## Evidence and limits

A bag-of-words multinomial naive Bayes model uses equal priors and add-one smoothing on 32 English prompts. At threshold 0.5 it matches 18 of 20 separate hand-labeled prompts (10 deep routes, one missed deep). Routing everything to Deep matches 10 of 20. Unknown words add zero weight and ties favor Deep. The small vocabulary and overlap between training and evaluation themes limit generalization. Scores are uncalibrated. This does not establish model answer quality, cost savings or production performance.

Local prototype only. Requests are capped at 64 KiB, responses at 2 MB and upstream concurrency at four. Logs include tier, status and elapsed milliseconds. No client authentication, tenant budgets, durable metrics or production HTTP server. Do not expose this endpoint publicly.
