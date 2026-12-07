# LibreChat on Rigby

`compose.radiance.yaml` runs LibreChat and MongoDB under UID/GID 1004. The
application configuration in `librechat.radiance.yaml` connects Radiance and
Trawlr through the private Rigby gateway. The default Main agent is
stored in MongoDB and comes back with its data backup.

The recovery playbook installs the files under `/home/librechat/LibreChat`,
renders `.env` from the existing OIDC secret and local session keys, and
installs `librechat.service` as the disabled alternate to Open WebUI. The native image
tool uses the local gateway placeholder and NoctQ-V4.

`Dockerfile` builds the patched Node base from pinned upstream images.
`Dockerfile.radiance-image` adds the local image queue for NoctQ.
`Dockerfile.mongodb` builds `mongo-local:8.0.20-brotli-fixed` using the
included `libbrotli1_1.1.0-2build2+infra1_amd64.deb`. These image selections are
applied by `compose.security.yaml`. The build context and service unit live in
`/home/librechat/deployment`.

Application state is stored in the bind-mounted `data-node`, `uploads`, `logs`,
`images`, `data` and `skill` directories. The recovery README describes which
paths need a separate data backup. The container CA store is mounted from
`/etc/infra-pki/certs`.
