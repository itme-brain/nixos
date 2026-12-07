# Rigby Recovery

The recovery playbook configures Rigby's AI services on Ubuntu 26.04 LTS
(amd64). Source revisions and model checksums are recorded in
`playbooks/vars/main.yml`. The fleet and application settings were compared
with Rigby on 2026-12-06.

## Managed configuration

- Ubuntu generic kernel and headers from the current 26.04 repositories.
- Kernel crash dumps via Ubuntu's `kdump-tools`, stored locally in `/var/crash`.
- AMD 31.60 DKMS driver, 26.14 graphics libraries, and ROCm 10.1 for gfx1201.
- GPU overdrive enabled, runtime suspend disabled, and all R9700s capped at
  210 W with a −75 mV voltage offset.
- Radiance 2.5.0, built with ROCm clang and FFmpeg under
  `/home/llama/servers/radiance/src-v2.5.0` with Rigby's runtime patch.
  Qwen4-35B-A3B is pinned at TP1 on GPU 0 with a 1,048,576-token context.
  NoctQ-V4 and FastH3 share GPUs 1 and 2 at TP2 in an exclusive group.
  FastH3 retains the `MiniMax-H3` API alias, keeps its encoder weights in RAM,
  and can park between jobs.
- Open WebUI is the default frontend at `ai.ramos.codes`, with Authentik
  OIDC, Qwen4 chat, NoctQ images, and built-in FastH3 video generation.
  LibreChat and MongoDB are available through the disabled `librechat.service`.
- Trawlr with federated discovery, five publisher RSS feeds, Crawl4AI, Valkey,
  and a five-minute Valkey snapshot timer. Calendar searches use America/New_York.
- NGINX gateways for the frontend and inference on port 9331 and authenticated
  MCP on port 8002. The private Docker bridge gives the two frontends access
  on port 9333. The gateway supplies the upstream bearer key.
- Host/container CA policy, Docker CE, application users, permissions,
  systemd startup, and static networking.

The existing NixOS server at `192.168.0.154` supplies the public reverse proxy
and Authentik. Its database, OIDC application, certificates and whitelist are
separate from Rigby recovery. The existing OIDC provider allows
`https://ai.ramos.codes/oauth/oidc/callback` for Open WebUI and
`https://ai.ramos.codes/oauth/openid/callback` for LibreChat.

## Secrets

The controller reads the existing SOPS files with `sudo -n sops`:

- `secrets/system/llama.yaml`: the shared inference and MCP API key.
- `secrets/system/authentik.env`: `LIBRECHAT_OIDC_SECRET`.

Recovery renders the inference key into `/etc/rigby/ai.env`. The gateway
generates the NGINX authentication include from that file at startup. Both
frontends use the private gateway with no copy of the inference key. Use
`just rotate check` to verify the deployed key against SOPS.

Frontend session keys and internal search tokens persist in owner-only
`deployment/runtime-secrets.json` files under each service user's home directory.
On the first run, recovery imports the session keys and Crawl4AI token from
the existing env files where available.

The recovery playbook preserves `DATA_GOV_API_KEY` and `SEARCH_CONTACT` from
`/home/llama/trawlr/.env`. On a fresh host, they can be set as
`trawlr_data_gov_api_key` and `trawlr_search_contact` in a private Ansible
variables file outside the repository. Both settings are optional.

## Install and recover

1. Install Ubuntu 26.04 LTS, using the usual `bryan` account. Set up SSH access
   and passwordless sudo. BIOS/UEFI configuration remains a manual prerequisite.
2. Clone this repository, including submodules, on the controller. The controller
   needs Ansible and SOPS plus an age identity authorized for both SOPS files.
3. To recover application data, stage a consistent backup on Rigby before
   running recovery.
4. From the repository root, run:

   ```sh
   just rigby-recover HOST=<initial-rigby-ip>
   ```

The playbook installs the kernel and driver, reboots if those settings change,
and builds the application images and Radiance. It downloads Qwen4, NoctQ,
and FastH3 as needed, starts Open WebUI, restores its settings, and verifies
the authenticated fleet and private gateway. The model files occupy about
121 GiB, plus space for builds, container images, and staged restore files.
Static networking is applied last and may move the SSH endpoint to
`192.168.0.23`.

GPU UUIDs default to the three installed cards. For replacement cards, override
`radiance_gpu_ids` with their comma-separated UUIDs in the intended device order.
Qwen4 uses the first card. Other deployment overrides
can be passed through `ansible-playbook -e @recovery-overrides.yml` from this
directory. The default reboot behavior is controlled by
`rigby_reboot_after_kernel_install`.

To switch to LibreChat, disable and stop `open-webui.service`, then enable and
start `librechat.service`. Reverse those steps to switch back. Both use the
same public URL.

The playbook applies [Open WebUI settings](open-webui/settings.json) to new and
restored databases. The snapshot includes the private image and video
connections and the Qwen4 model settings. It captures the non-secret settings
from the admin and model configuration. Update the snapshot when changing those
settings in the UI. Keep the full admin export private, as it can contain credentials.

## GPU hang diagnostics

Recovery uses Ubuntu's GRUB crash-memory reservation and verifies that the
capture kernel is loaded. If recovery skips a reboot and the running kernel has
no crash memory reserved, kdump arms on the next boot. Check it with
`sudo kdump-config status`. Ubuntu's kdump loader enables panic on a kernel
oops. Automatic panics on hung tasks and CPU lockups stay at Ubuntu defaults.

If the GPUs hang and SSH or a root console still responds, a deliberate
`sudo sh -c 'echo c > /proc/sysrq-trigger'` can capture the stuck kernel before
power cycling. This immediately crashes and reboots the host. After it returns,
check `/var/crash` for the dump and its kernel log.

## Persistent data

The playbook restores configuration, not conversation history or uploaded files
from Git. Without a data backup, MongoDB starts empty and users sign in again.
Back up the following separately:

- `/home/openwebui/OpenWebUI/data` for Open WebUI conversations, files and
  settings. Preserve its `deployment/runtime-secrets.json` under
  `/home/openwebui`, or `OpenWebUI/secrets.env` for backups taken before
  recovery managed the session key.
- `/home/librechat/LibreChat/data-node` for MongoDB data, including accounts,
  conversations, settings and the saved Main agent used by the model picker.
- `/home/librechat/LibreChat/uploads`, `images`, `data`, and `skill`.
- `/home/librechat/deployment/runtime-secrets.json` if retaining encrypted
  credentials stored in the LibreChat database. For backups taken before
  recovery managed these keys, preserve `/home/librechat/LibreChat/.env`.
- `/home/llama/trawlr/.env` for optional Trawlr provider credentials
  and the Crawl4AI token.

Take filesystem backups of MongoDB only while its container is stopped, or use
MongoDB's dump/restore tools. A staged tar archive with paths relative to `/`
can be restored by setting `rigby_data_archive` to its absolute target path.
The playbook stops both frontends before extracting it and restores
application ownership. Only restore archives you created and trust.

## Model artifacts

The playbook downloads the pinned Qwen4, NoctQ and FastH3 `.rad` files into
`text/`, `image/` and `video/` under `/home/llama/models/radiance`. It checks
existing copies against their SHA-256 checksums.

The Trawlr cache can be recreated automatically.

## Deployment files

- `radiance/` and `templates/radiance.service.j2`: fleet settings, runtime
  patch, GPU tuning, and the recovery unit. The recovery unit incorporates
  the active settings from the live Radiance drop-ins.
- `open-webui/` and `librechat/`: frontend configuration and runtime image builds.
- `trawlr/`: Compose override, environment template, MCP authentication
  proxy, service unit, and snapshot timer. Recovery uses the revision and
  installed checkout path in `playbooks/vars/main.yml`.
- `gateway/`: private inference and frontend gateway configuration and unit.
- `templates/`: application environments and host repository/network definitions.
- `security/` and `crawl4ai/`: CA policy and container runtime build inputs.

The MongoDB build includes the exact Brotli package used by the running image,
so recovery does not depend on an artifact remaining in Rigby's apt cache.
