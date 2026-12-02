# The upstream Pillow wheel still bundles the affected Brotli 1.2.0 decoder.
FROM crawl4ai-local:0.9.5-node24.22.1-brotli1.2.1 AS fixed_pillow
FROM ghcr.io/open-webui/open-webui:v0.13.5-slim@sha256:f5c36d2d6c39fa6dac100ef6907d741b9571ab3d7be2368a06fa6fc13c35e25f
COPY --from=fixed_pillow /usr/local/lib/python3.12/site-packages/pillow.libs/libbrotlicommon-53534446.so.1.2.0 /usr/local/lib/python3.12/site-packages/pillow.libs/
COPY --from=fixed_pillow /usr/local/lib/python3.12/site-packages/pillow.libs/libbrotlidec-7e5462ba.so.1.2.0 /usr/local/lib/python3.12/site-packages/pillow.libs/
RUN python -c 'import ctypes, pathlib, PIL; p=next(pathlib.Path(PIL.__file__).parent.parent.glob("pillow.libs/libbrotlidec-*.so*")); lib=ctypes.CDLL(str(p)); lib.BrotliDecoderErrorString.restype=ctypes.c_char_p; assert lib.BrotliDecoderErrorString(-17).endswith(b"BLOCK_SWITCH")'
