# Rigby Recovery

The recovery playbook configures Rigby's AI services on Ubuntu 26.04 LTS
(amd64). Source revisions and model checksums are recorded in
`playbooks/vars/main.yml`. The fleet and service settings were compared with
Rigby on 2026-11-27.

## Managed configuration

- Ubuntu generic kernel and headers from the current 26.04 repositories.
  Rigby was running `7.0.0-44-generic` at the time of comparison.
- Kernel crash dumps via Ubuntu's `kdump-tools`, stored locally in `/var/crash`.
- AMD 31.60 DKMS driver, 26.14 graphics libraries, and ROCm 10.1 for gfx1201.
- GPU overdrive enabled, runtime suspend disabled, and all R9700s capped at
  210 W with a −75 mV voltage offset.
- Radiance 2.3.0, built with ROCm clang and FFmpeg under
  `/home/llama/servers/radiance/src`. The configuration in
  `/home/llama/servers/radiance/configs/fleet.yaml` registers Inkling 2 Mini
  (TP2, 1,048,576 context tokens), DeepSeek V4.1 Flash (TP4, 262,144 tokens),
  and Qwen3.8 Flash Next (TP4, 262,144 tokens) on `127.0.0.1:9332`. The fleet
  loads models on demand and keeps one resident at a time. Inkling reserves
  KV cache for two full context windows. Qwen can use disk for its n-gram
  table under RAM pressure.
- LibreChat, MongoDB, Authentik OIDC login, file uploads, MCP integration, and
  the configured Radiance endpoint. Artifact generation is disabled.
- Web-search MCP, its CPU LFM sidecar, SearXNG, Crawl4AI, Valkey, and the
  five-minute Valkey snapshot timer.
- The authenticated MCP proxy on port 8002 and LibreChat/inference gateway on
  port 9331, including the existing restrictions on direct browser access.
- Host/container CA policy, Docker CE, application users, permissions,
  systemd startup, and static networking.

The existing NixOS server at `192.168.0.154` supplies the public reverse proxy
and Authentik. Its database, OIDC application, certificates and whitelist are
separate from Rigby recovery and must remain available.

## Secrets

The controller reads the existing SOPS files with `sudo -n sops`:

- `secrets/system/llama.yaml`: the shared inference and MCP API key.
- `secrets/system/authentik.env`: `LIBRECHAT_OIDC_SECRET`.

Application environments and the gateway authentication map are rendered from
these values with Ansible logging disabled. There is no host-secret snapshot
or second copy of the shared secrets.

LibreChat session/encryption keys and the search stack's internal tokens are
generated on the recovered host. They persist in owner-only
`/home/librechat/deployment/runtime-secrets.json` and
`/home/llama/deployment/runtime-secrets.json`. Subsequent playbook runs reuse
them. A fresh install starts with fresh sessions.

## Install and recover

1. Install Ubuntu 26.04 LTS, using the usual `bryan` account. Set up SSH access
   and passwordless sudo. BIOS/UEFI configuration remains a manual prerequisite.
2. Clone this repository, including submodules, on the controller. The controller
   needs Ansible and SOPS plus an age identity authorized for both SOPS files.
3. Stage the assembled DeepSeek artifact as described below. If recovering
   application data, stage a consistent backup on Rigby before
   running recovery; see the next section.
4. From the repository root, run:

   ```sh
   just rigby-recover HOST=<initial-rigby-ip>
   ```

The playbook installs the kernel and driver, reboots if those settings change,
and builds the application images and Radiance. It verifies the model artifacts,
downloads Inkling and Qwen as needed, starts the services, and checks their
health endpoints and the authenticated model catalog. The three models occupy
about 379 GiB, plus space for builds, container images, and staged restore
files. Static networking is applied last and may move the SSH endpoint to
`192.168.0.23`.

GPU UUIDs default to the four installed cards. For replacement cards, override
`radiance_gpu_ids` with their comma-separated UUIDs in the intended device order.
Inkling uses the first two cards. Other deployment overrides
can be passed through `ansible-playbook -e @recovery-overrides.yml` from this
directory. The default reboot behavior is controlled by
`rigby_reboot_after_kernel_install`.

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

- `/home/librechat/LibreChat/data-node`: MongoDB data, including accounts,
  conversations, agents and settings.
- `/home/librechat/LibreChat/uploads`, `images`, `data`, and `skill`.
- `/home/librechat/deployment/runtime-secrets.json` if retaining encrypted
  credentials stored in the LibreChat database.

Take filesystem backups of MongoDB only while its container is stopped, or use
MongoDB's dump/restore tools. A staged tar archive with paths relative to `/`
can be restored by setting `rigby_data_archive` to its absolute target path.
The playbook stops the LibreChat containers before extracting it and restores
application ownership. Only restore archives you created and trust.

## Model artifacts

Restore existing `.rad` files to `/home/llama/models/radiance`. The playbook
verifies their SHA-256 checksums. It can fetch Inkling and Qwen from their pinned
Hugging Face revisions. It installs the shared Qwen chat template from this
repository at `/home/llama/config/chat-templates/qwen3.8-flash-next.jinja`.

For DeepSeek, restore
`/home/llama/models/radiance/deepseek-v4.1-flash-1017-uncensored.rad` or assemble
it from the six parts in the
[pinned publisher release](https://huggingface.co/bakon3/DeepSeek-V4.1-Flash-1017-uncensored-rad/tree/38eae5a026f31f5c14d18732f2d7f5d746628934).
The assembled file must be readable by `llama`.

The current DeepSeek container is text-only and depends on Rigby's locally
patched plugin. Recovery builds the upstream release, so a clean recovery can
list DeepSeek in the catalog while DeepSeek inference remains unavailable.
When switching to the vision checkpoint, update the DeepSeek path in
`radiance/fleet.yaml` and the matching artifact in `playbooks/vars/main.yml`.
The recovery health check verifies model registration without loading weights.

Search caches and the CPU sidecar's model volume can be recreated automatically.

## Deployment files

- `radiance/` and `templates/radiance.service.j2`: fleet settings, shared Qwen
  template, GPU tuning, and the recovery unit. The recovery unit incorporates
  the settings from the live fleet drop-in and replaces the two older Radiance
  drop-ins if present.
- `librechat/`: Compose configuration, application config and runtime image builds.
- `web-search/`: Compose overrides, service unit and snapshot timer.
- `gateway/`: both authentication proxies and their gateway unit.
- `templates/`: application environments and host repository/network definitions.
- `security/` and `crawl4ai/`: CA policy and container runtime build inputs.

The MongoDB build includes the exact Brotli package used by the running image,
so recovery does not depend on an artifact remaining in Rigby's apt cache.
