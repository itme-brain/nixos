# Rigby Recovery

The recovery playbook configures Rigby's AI services on Ubuntu 26.04 LTS
(amd64). Source revisions and model checksums are recorded in
`playbooks/vars/main.yml`. The fleet and application settings were compared
with Rigby on 2026-12-16.

## Managed configuration

- Ubuntu generic kernel and headers from the current 26.04 repositories.
- Kernel crash dumps via Ubuntu's `kdump-tools`, stored locally in `/var/crash`.
- AMD 31.60 DKMS driver, 26.14 graphics libraries, and ROCm 10.1 for gfx1201.
- GPU overdrive enabled, runtime suspend disabled, and all R9700s capped at
  210 W with a −75 mV voltage offset.
- Radiance 2.10.1, built with ROCm clang and FFmpeg under
  `/home/llama/servers/radiance/src-v2.10.1`.
  Muse Glimmer 1.5 runs at TP2 on GPUs 0 and 3 with a
  1,048,576-token context. Qwen4 35B-A3B swaps with it on the same GPUs,
  also at TP2. GPU 0 also serves d1.
  NoctQ-V4 runs at TP1 on GPU 1 and swaps with MiniMax-H3, which runs at
  TP2 on GPUs 1 and 2 with a 921,600-pixel limit and its text encoder in
  host RAM.
  DeepSeek V4.1 Flash 1214 loads on demand at TP4
  with 256K context and unloads the other models.
- Open WebUI 0.14.0 serves Glimmer, Qwen4, and DeepSeek behind Authentik OIDC
  at `ai.ramos.codes`. Glimmer is the chat default. NoctQ images and
  MiniMax-H3 video use the existing media connections.
- Brave MCP for search and Firecrawl Local and MCP for page retrieval.
- The NGINX gateway serves the frontend, inference, and authenticated MCP on
  port 9331. The private Docker bridge gives Open WebUI access on port 9333,
  where the gateway supplies the upstream bearer key. Open WebUI discovers
  chat models on `/open-webui/v1/models`. The catalog uses the public chat IDs
  declared in Radiance's `metadata.pi.id` and marks resident models as Loaded.
- Host/container CA policy, Docker CE, application users, permissions,
  systemd startup, and static networking.

The existing NixOS server at `192.168.0.154` supplies the public reverse proxy
and Authentik. Its database, OIDC application, certificates and whitelist are
separate from Rigby recovery. Open WebUI uses the existing Authentik OIDC
provider with the `librechat` slug and the
`https://ai.ramos.codes/oauth/oidc/callback` redirect URI.

## Secrets

The controller reads the existing SOPS files with `sudo -n sops`:

- `secrets/system/llama.yaml`: the internal inference and web search API key.
- `secrets/system/authentik.env` contains Open WebUI's OIDC client secret
  under `LIBRECHAT_OIDC_SECRET`.
- `secrets/system/rigby.yaml` contains `BRAVE_SEARCH_API_KEY` and
  `FIRECRAWL_LOCAL_TOKEN`. From the repo root, edit it with
  `sudo sops edit secrets/system/rigby.yaml` and replace the two placeholders.
- `secrets/system/rigby-openwebui-config.json` contains the entire Open WebUI
  JSON export encrypted as one SOPS payload. To replace it with a fresh
  export, run this from the repo root.

  ```sh
  sops encrypt --input-type binary --output-type json \
    --filename-override secrets/system/rigby-openwebui-config.json \
    --output secrets/system/rigby-openwebui-config.json \
    ~/Downloads/openwebui.config.json
  ```

  Recovery decrypts the export in memory and takes the active Brave and
  Firecrawl credentials from `rigby.yaml`.

Recovery renders the inference key into `/etc/rigby/ai.env`. The gateway
generates the NGINX authentication include from that file at startup.
Open WebUI uses the private gateway without a copy of the inference key. Use
`just rotate check` to verify the deployed key against SOPS.

Open WebUI runs as `openwebui` from `/var/lib/openwebui`. Its OIDC credentials
and active session key are in `/etc/openwebui/secrets.env`, readable by the
`openwebui` group. Recovery preserves the session key in the root-only
`/etc/openwebui/runtime-secrets.json`.

Brave MCP, Firecrawl Local, and Firecrawl MCP run as `web-search`. Their
deployment files are under `/var/lib/web-search`. The Brave API key is stored
in `/etc/web-search/brave-api-key`, and the Firecrawl token is stored in
`/etc/web-search/firecrawl.env`. Recovery writes both files from SOPS with
read access for the `web-search` group.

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
and builds the application images and Radiance. It verifies the staged DeepSeek
and d1 weights, downloads the other fleet weights as needed, restores Open
WebUI settings, and verifies the authenticated fleet and private gateway. Allow
about 400 GiB for model files, plus space for builds, container images,
and staged downloads or restore files.
Static networking is applied last and may move the SSH endpoint to
`192.168.0.23`.

GPU UUIDs default to the four installed cards. For replacement cards, override
`radiance_gpu_ids` with their comma-separated UUIDs in the intended device order.
Other deployment overrides
can be passed through `ansible-playbook -e @recovery-overrides.yml` from this
directory. The default reboot behavior is controlled by
`rigby_reboot_after_kernel_install`.

The playbook applies the encrypted Open WebUI configuration and the
[chat model overrides](open-webui/models.json) to new and restored databases.
Recovery configures live chat discovery and retains the saved private image
and video connections and web search and loader settings. It selects MiniMax-H3
for new videos, with a 1024×576 six-second default. Store other updates to
those saved settings in the encrypted export.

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

Open WebUI conversations and uploaded files live in the service's data
directory. Back up these paths separately from the repo.

- `/var/lib/openwebui/data` for Open WebUI conversations, files and settings.
  Preserve `/etc/openwebui/runtime-secrets.json` with the database so recovery
  can restore the session key.

To restore a staged tar archive with paths relative to `/`, set
`rigby_data_archive` to its absolute path on Rigby. The playbook stops Open
WebUI before extraction and restores its data ownership. It maps Open WebUI
data and keys from older archives under `/home/openwebui` to their current paths.

## Model artifacts

For gated Hugging Face downloads, edit `secrets/system/rigby-huggingface.yaml`
with SOPS and set `HF_TOKEN`. Recovery installs the token when configured.
To deploy only the credential, run this from the repository root:

```sh
ansible-playbook -i external/rigby/inventory.ini external/rigby/playbooks/huggingface.yml
```

The playbook installs `/etc/rigby/huggingface.token` for `llama` with mode
`0600`. Set `HF_TOKEN_PATH=/etc/rigby/huggingface.token` when running Hugging
Face download commands as `llama`.

The playbook downloads the pinned Qwen4, NoctQ, and MiniMax-H3
`.rad` files under `/home/llama/models/radiance` and verifies them with SHA-256.
Keep the following files in the backup and stage them at their paths under
`/home/llama/models/radiance` before recovery, either through the restore
archive or directly on disk.

- `text/muse-glimmer-1.5-30b-abliterated-iq8r.rad`
- `text/deepseek-v4.1-flash-1214-benthecarman-uncensored-iq2xxs-vision-dspark.rad`
- `decisions/d1-3b-iq8r.rad`

Pi lists the chat models under the `radiance` provider after Home Manager
activation. Select a model with `/model`, or launch it by ID.

```sh
pi --provider radiance --model Muse-Glimmer-1.5
pi --provider radiance --model Qwen4-35B-A3B
pi --provider radiance --model DeepSeek-V4.1-Flash-1214
```

## Deployment files

- `radiance/` and `templates/radiance.service.j2`: fleet settings, chat
  templates, GPU tuning, and the recovery unit.
- `open-webui/`: frontend configuration and runtime image build.
- `brave-mcp/` and `firecrawl/`: web search and page retrieval services.
- `gateway/`: private inference and frontend gateway configuration and unit.
- `templates/`: application environments and host repository/network definitions.
- `security/`: host CA policy and shared container trust bundle.
