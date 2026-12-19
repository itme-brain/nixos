# Crawl4AI

Trawlr's crawler, built locally from the pinned 0.9.5 image. Recovery copies
these files to `/home/llama/deployment/crawl4ai`.

Build:

```sh
docker build -t crawl4ai-local:0.9.5-node24.22.1-brotli1.2.1 /home/llama/deployment/crawl4ai
```

Replace the running crawler, from `/home/llama/trawlr`:

```sh
docker compose -f docker-compose.yml -f docker-compose.override.yml \
  -f /home/llama/deployment/crawl4ai/compose.security.yaml \
  up -d --no-deps --no-build --pull never crawl4ai
```

Check TLS handling (needs outbound HTTPS):

```sh
docker exec -i crawl4ai python -u - < verify-tls.py
```
