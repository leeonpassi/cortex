# Cortex · model routing gateway

## In plain words

Not every question needs an expensive AI model. Cortex reads a request and picks a fast (cheap) or deep (stronger) model. The web page lets you try the routing rule; the Python server does the same for real clients, with access tokens and rate limits.

## Start here

Open `index.html` to try the routing rule without installing anything. To run the server, follow Quick start below.

## What is in this folder

| File | What it does |
|---|---|
| `index.html` | The try-it page |
| `tradeoff.js` | Compares thresholds on the page |
| `policy.py` | Training examples and the routing model |
| `policy.js` | Generated from policy.py; do not edit by hand |
| `gateway.py` | The server: tokens, limits, validation, provider call |
| `test_gateway.py, test-tradeoff.cjs` | Tests |
| `smoke.py` | Load check against a running container |
| `Dockerfile` | Container build |
| `pyproject.toml, uv.lock` | Python dependencies |

## Details

[Try the routing lab](https://leeonpassi.github.io/cortex/) · [Run the server](#quick-start)

Move the threshold to compare Deep traffic with routing agreement. Click a point to replay the evaluation set or isolate incorrect decisions. The public page runs entirely in your browser and never calls a provider.

```mermaid
flowchart LR
  A[Server client] --> B[TLS ingress]
  B --> C[Bearer token and quota]
  C --> D[Text validation]
  D --> E[Naive Bayes router]
  E --> F[Route score]
  E --> G[4 concurrent slots]
  G --> H[HTTPS provider]
  C --> I[Status counters and request IDs]
```

## Quick start

Requires Python 3.11+ and uv. Run in the repository root. The default mode scores requests locally without enabling paid inference.

```sh
uv sync --locked
uv run --frozen python -m unittest discover -v
uv run --frozen python policy.py
git diff --exit-code policy.js
export CORTEX_TOKENS="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
.venv/bin/python gateway.py &
server=$!
sleep 2
curl --fail -H "Authorization: Bearer $CORTEX_TOKENS" -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"Translate to Hindi"}]}' http://127.0.0.1:8765/route
kill "$server"
```

For deployment run the executable directly, using `.venv/bin/python gateway.py`. One event loop owns the quota windows. Set CORTEX_TOKENS to at most 128 distinct random tokens separated by commas, no spaces, 32–256 characters each. Use one token per trusted server client. CORTEX_RPM defaults to 60 POST requests per rolling minute per token, including failed validations. Rolling counters reset at restart. GET endpoints are outside that quota. All authorized clients can see aggregate metrics.

| Endpoint | Contract |
|---|---|
| GET /healthz | Public process liveness only |
| GET /metrics | Authenticated JSON with aggregate status counts, active provider slots and configuration state |
| POST /route | Authenticated routing decision for the last user message |
| POST /v1/chat/completions | Authenticated server-selected model, returns provider chat JSON |

Send JSON with 1–64 text messages using role and content only. Roles are user, system or assistant. The last turn must be user. Optional stream must be false. No browser origins, user-selected models, tools or additional options. Max 64 KiB input in five seconds. Each handled request returns X-Request-ID and logs only the ID, status, elapsed milliseconds and selected tier if applicable.

## Optional provider

Configure all four values together via a secret manager. CORTEX_ENDPOINT must be the full HTTPS chat completions URL without query parameters or credentials. CORTEX_FAST and CORTEX_DEEP specify model IDs. CORTEX_KEY is an independent provider credential. Enabling inference sends **all** messages to that endpoint and can incur costs. Use an approved endpoint and configure provider-side spending caps. No prompt cache, automatic retries, redirects or environment proxies. The provider must accept max_tokens=1024 and return uncompressed JSON with choices[0].message.content as text.

| Result | Action |
|---|---|
| 400, 408, 413, 415 | Check JSON contract, body deadline and size |
| 401, 429 | Check client token or respect Retry-After |
| 502 | Check upstream compatibility and credentials, 2 MB response cap |
| 503 | Check provider configuration, throttling and capacity |
| 504 | Check provider timing against 3 s connect and 20 s overall deadline |

Avoid replaying uncertain completions. A disconnected client can leave an upstream request running until its deadline.

## Deployment checklist

```sh
docker build -t cortex:0.2 .
docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges \
  --memory 256m --cpus 1 --pids-limit 64 -e CORTEX_TOKENS \
  -p 127.0.0.1:8765:8765 cortex:0.2
```

The image runs as UID 10001. Keep the container network private. Terminate TLS in front, limit ingress request rates and header/body timeouts, suppress sensitive headers and bodies from ingress logs, and restrict egress to the provider. The server allows 64 concurrent connections and four active upstream calls. Use a shared rate limiter for multiple replicas. Rotate tokens by deploying both old and new temporarily then removing the old. Monitor 429 and 5xx counts, tail latency and saturation. Roll back to the previous tested image and matching policy when error or routing targets regress.

## Evidence and limits

Multinomial naive Bayes with equal priors and add-one smoothing trains on 32 synthetic English prompts in policy.py. At threshold 0.5 the policy matches 18 of 20 separate hand-labelled cases with 10 Deep selections and one missed Deep. Always Fast and always Deep each match 10 of 20. Unknown terms add no weight. Scores are uncalibrated. The small set overlaps training themes and measures routing agreement only.

The automated suite covers ASGI requests, mock provider failures, token isolation, cancellation and saturation. Validate real provider responses, cost, p95 latency, container sizing and routing quality on representative traffic before promoting a deployment. No production SLO or savings claim.

CI also builds the container and runs smoke.py against a fresh read-only instance with 8 clients and 200 local routing requests. The logged p95 covers HTTP routing only. Inference and network latency to a provider are excluded.

## Routing trade-offs

Vary the penalty of missing a Deep request relative to sending a simple request to Deep. The browser enumerates 99 thresholds, breaking ties by distance to the selected threshold. This is in-sample sensitivity analysis with artificial penalties. Use a validation set to tune and an independent test set to evaluate, following [cost-sensitive threshold guidance](https://scikit-learn.org/stable/auto_examples/model_selection/plot_cost_sensitive_learning.html). The gateway default stays fixed. Run `node test-tradeoff.cjs`.
