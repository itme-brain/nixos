# Clef Airy on rigby

Public UI: https://ai.ramos.codes/systemone/run

Airy's `/systemone/` routes are protected by server's Nginx and Authentik
forward authentication. Open WebUI manages its own sessions through Authentik
OIDC. Both applications require membership in Authentik's
`AI users` group. GitHub self-enrollment is disabled, and all enrollment flows
are denied by the `Self-enrollment disabled` policy. Existing linked GitHub
accounts can still sign in; new accounts must be created by an administrator.

To grant access, open Authentik's Admin interface, go to Directory > Users,
create an internal user, set their password, and add them to `AI users`.
Do not add ordinary users to `authentik Admins`. Users can optionally link
GitHub from their Authentik user settings after signing in to their manually
created account; identifier matching prevents automatic email-based linking.
The owner `itme-brain` is an internal user in both groups.

The dashboard has separate launchers for chat and Clef Airy. The Airy
proxy application (`ai-browser`, named `AI website authentication`) is hidden
from the dashboard using `meta_hide`; it protects the `/systemone/` routes.
The `clef-airy` application is a providerless launcher to
`https://ai.ramos.codes/systemone/run` and also requires `AI users` membership.

Login branding matches `ramos.codes`: the original favicon, an icon extracted
from it, serif type, and plain light/dark backgrounds. Assets and the CSS source
are in `system/machines/server/modules/authentik/branding/`; Nginx serves the
assets at `https://auth.ramos.codes/branding/`. The default Authentik brand stores
the CSS in `branding_custom_css`, with absolute HTTPS logo/favicon URLs so
Authentik does not treat them as uploaded-media paths. Authentication flow
titles are `sign in`. These database settings are included in the normal dump.

The Airy gateway's access tokens expire after five minutes. When withdrawing
access, remove `AI users` membership and revoke the user's existing Authentik
and Open WebUI sessions. The temporary
Authentik bootstrap administrator API token was revoked after provisioning;
new automation must use a separately created temporary administrator token.

The rigby gateway configuration is tracked in `external/rigby/gateway/nginx.conf`
and deployed to `/home/llama/gateway/nginx.conf`. Frontend routes accept only
server's LAN address. Direct access to rigby's LAN port cannot bypass this
restriction. Inference and MCP still use the separately managed Bearer API key.

The public `/oauth/` route forwards the public Host, HTTPS scheme, and client IP
as configured in the Authentik NixOS module.

The Authentik NixOS module is in
`system/machines/server/modules/authentik/default.nix`. Its service secrets,
including GitHub OAuth credentials, are SOPS-encrypted in
`secrets/system/authentik.env`. Authentik's application/provider configuration
is stored in its PostgreSQL database. The normal encrypted server backup
first makes a consistent database dump with `authentik-dump.service`.

## Airy deployment

- Upstream source comes from Clef Airy v1.2.1, commit
  `3decf6a8b364c57335518ed6e236dfbe4edd0a7d`, in `/home/llama/servers/clef-airy`.
- Unit: `/etc/systemd/system/clef-airy.service`, installed from this directory.
  All runtime flags are in the unit; no launch wrapper.
- Image: `clef-airy:3decf6a-php8.4.28-node24.22.1`, with PHP 8.4.28 and Laravel 13.45.0.
- Private encryption key: `/etc/clef-airy/app.env`, root:llama, mode 0640.
- SQLite database: `/home/llama/systemone/data/database.sqlite`.
- Laravel storage: `/home/llama/systemone/storage`.
- Backend: `127.0.0.1:3090`, reachable only through the local gateway.
- Inference uses the fleet's `d1-3b` model on `127.0.0.1:9332`, on card 0
  beside Qwen4. DeepSeek TP4 can unload it, and the next decision request
  loads it again. During recovery, restore the locally built artifact at
  `/home/llama/models/radiance/decisions/d1-3b-iq8r.rad` before starting the fleet.
  The saved key is encrypted in SQLite by Laravel's application key.
- Logs: `journalctl -u clef-airy` / `docker logs clef-airy`.

The gateway's `/systemone/` route accepts only server's LAN address,
`192.168.0.154`. Server performs authentication before forwarding requests.
Native inference clients continue using their existing Bearer key on `/v1/*`.

## Rebuild

Create a temporary build directory containing these deployment files and an
`app/` directory populated with `git archive` of the pinned upstream commit.
Create `BUILD_DIRECTORY/app` explicitly and extract the archive into that
subdirectory, preserving the upstream `app/Services` directory beneath it:

```sh
mkdir -p BUILD_DIRECTORY/app
git -C /home/llama/servers/clef-airy archive 3decf6a8b364c57335518ed6e236dfbe4edd0a7d | tar -x -C BUILD_DIRECTORY/app
docker build -t clef-airy:3decf6a-php8.4.28-node24.22.1 BUILD_DIRECTORY
```

The canonical Dockerfile includes Debian's corrected Brotli library; a separate
incremental security image is unnecessary.
Restart `clef-airy.service` after building. Keep SQLite, storage, and the
application encryption key when replacing the image.

`web-hosting.patch` trusts forwarded URL information from the local proxy,
allows an explicitly configured model/vision capability, and supports data-URL
images. `systemone.php` defines those environment settings. This is client
compatibility and subpath hosting; Radiance still receives native System One
requests without a translation gateway.

`dark-mode.patch` adds a header light/dark toggle, semantic colors for panels,
navigation, errors and buttons, and both light/dark JSON syntax palettes.
The preference defaults to the system theme and is saved per browser under
`clef-theme` in local storage. It is applied before rendering to avoid a bright
flash and follows system changes until a manual choice is made. The Dockerfile
applies the patch in both the asset build and runtime stages; no edits to the
upstream source checkout or manual changes inside the running container are
needed to preserve the feature.

## Recovery

Authentik uses pinned 2026.8.4 server/worker images, a dedicated PostgreSQL 16
container, and localhost-only ports on server. Services start on boot through
NixOS OCI units. Its emergency administrator credentials are in the encrypted
environment file; they are separate from GitHub sign-in.
