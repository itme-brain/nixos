# Crawl4AI runtime image on rigby

The pinned Crawl4AI 0.9.5 image includes the upstream certificate-verification
and untrusted-config fixes. Insecure TLS is explicitly disabled in Compose.
Its Playwright and Patchright driver executables both use Node 24.22.1 from
the digest-pinned official Debian Bookworm image.

Python Brotli is pinned to 1.2.1 and the system library uses Debian's fixed
1.0.9-2+deb12u1. Pillow's private decoder/common libraries are replaced with
ABI-compatible upstream 1.2.1, preserving its existing image/font features.
The build verifies the fix in all three decoder copies. The final image
continues to run as appuser.

Recovery installs the build inputs and `compose.security.yaml` in
`/home/llama/deployment/crawl4ai`. Build the local image with:

```sh
docker build -t crawl4ai-local:0.9.5-node24.22.1-brotli1.2.1 /home/llama/deployment/crawl4ai
```

The [Trawlr unit](../trawlr/trawlr.service) loads the runtime override after
the deployment's other Compose files. To replace the crawler, run the following
from `/home/llama/web-search-mcp` after building the image:

```sh
docker compose -f docker-compose.yml -f docker-compose.override.yml \
  -f /home/llama/deployment/crawl4ai/compose.security.yaml \
  up -d --no-deps --no-build --pull never crawl4ai
```

Verify both browser drivers, container health, and an authenticated crawl
after replacement.

Run `verify-tls.py` inside the container using `docker exec -i crawl4ai python
-u - < verify-tls.py`. It checks actual authenticated API behavior against
valid, self-signed and expired certificate sites, and confirms an API caller
cannot enable insecure TLS against the deployment policy. It prints no tokens
or page contents. The script requires outbound HTTPS access to example.com
and the badssl.com certificate-test hosts.
