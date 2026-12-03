# The upstream Pillow wheel still bundles the affected Brotli 1.2.0 decoder.
FROM crawl4ai-local:0.9.5-node24.22.1-brotli1.2.1 AS fixed_pillow
FROM ghcr.io/open-webui/open-webui:v0.13.5-slim@sha256:f5c36d2d6c39fa6dac100ef6907d741b9571ab3d7be2368a06fa6fc13c35e25f
COPY --from=fixed_pillow /usr/local/lib/python3.12/site-packages/pillow.libs/libbrotlicommon-53534446.so.1.2.0 /usr/local/lib/python3.12/site-packages/pillow.libs/
COPY --from=fixed_pillow /usr/local/lib/python3.12/site-packages/pillow.libs/libbrotlidec-7e5462ba.so.1.2.0 /usr/local/lib/python3.12/site-packages/pillow.libs/
RUN python -c 'import ctypes, pathlib, PIL; p=next(pathlib.Path(PIL.__file__).parent.parent.glob("pillow.libs/libbrotlidec-*.so*")); lib=ctypes.CDLL(str(p)); lib.BrotliDecoderErrorString.restype=ctypes.c_char_p; assert lib.BrotliDecoderErrorString(-17).endswith(b"BLOCK_SWITCH")'

# Use a valid MiniMax size example and adapt first-frame uploads to Radiance.
RUN python - <<'PY'
from pathlib import Path

path = Path("/app/backend/open_webui/tools/builtin.py")
source = path.read_text()
example = '(e.g. "1280x720"), supported by the configured video model.'
assert source.count(example) == 1, "Open WebUI video size example changed upstream"
path.write_text(source.replace(example, '(e.g. "1024x576"), supported by the configured video model.'))

path = Path("/app/backend/open_webui/routers/videos.py")
source = path.read_text()
upload = "name, (filename, file, content_type) = get_image_file_item(image, 'input_reference')"
assert source.count(upload) == 1, "Open WebUI video image upload changed upstream"
patched = source.replace(upload, """image_field = 'input_reference'
                if connection['id'] == 'rigby-radiance-video' and model == 'MiniMax-H3':
                    image_field = 'first_frame'
                name, (filename, file, content_type) = get_image_file_item(image, image_field)""")
compile(patched, str(path), "exec")
path.write_text(patched)
PY
