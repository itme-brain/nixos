# Rigby

Rigby is an Ubuntu 26.04 AI rig with four Radeon AI PRO R9700 cards. The
Ansible playbooks here rebuild it from a fresh install. Pinned revisions and
model checksums are in `playbooks/vars/main.yml`.

## What runs

| Service | Details |
|---|---|
| Radiance 2.10.1 | Model server on `127.0.0.1:9332`, config in `radiance/fleet.yaml` |
| Open WebUI | Chat frontend at `ai.ramos.codes`, signed in through Authentik |
| Clef Airy | Decision UI at `ai.ramos.codes/systemone/run`, see [airy/](airy/README.md) |
| Brave MCP, Firecrawl | Web search and page retrieval |
| NGINX gateway | Frontend, inference and MCP on port 9331 |

The NixOS server (`192.168.0.154`) runs the public reverse proxy and Authentik.

Models (card numbers in ROCm order):

| Model | Cards | Notes |
|---|---|---|
| Qwen4 35B-A3B | 0, 3 | Default chat model. Swaps with Glimmer. Needs `radiance/patches/` until the next Radiance release. |
| Muse Glimmer 1.5 | 0, 3 | Swaps with Qwen4. |
| d1-3b | 0 | Clef Airy decisions |
| NoctQ-V4 | 1 | Images. Swaps with FastH3. |
| FastH3 | 1, 2 | Video, 8-step MiniMax-H3 (alias `MiniMax-H3`). Open WebUI default is 1024×576, 6 s. |
| DeepSeek V4.1 Flash 1214 | 0–3 | Loads on demand and unloads everything else. |

## Recover

1. Install Ubuntu 26.04 with the `bryan` account, SSH access and passwordless
   sudo.
2. On the controller, clone this repo with submodules. You need Ansible, SOPS
   and an age key that can decrypt `secrets/system/`.
3. Stage the backup and the unpinned model weights on Rigby (see Backups).
4. From the repo root:

   ```sh
   just rigby-recover-dry-run HOST=<rigby-ip>   # preview
   just rigby-recover HOST=<rigby-ip>
   ```

Rigby ends up at `192.168.0.23`. Allow about 400 GiB for models.

For replacement GPUs, set `radiance_gpu_ids` to their UUIDs in device order.
Pass other overrides with `-e @recovery-overrides.yml`.

## Change the model fleet

Edit `radiance/fleet.yaml`, then validate, install and reload it on Rigby:

```sh
sudo -u llama RADIANCE_API_KEY=check \
  /home/llama/servers/radiance/src-v2.10.1/build-release/bin/radiance \
  --config /path/to/fleet.yaml --check
sudo install -o llama -g llama -m 0640 fleet.yaml \
  /home/llama/servers/radiance/configs/fleet-v2.10.1.yaml
sudo systemctl kill -s HUP --kill-whom=main radiance
```

Logs: `journalctl -u radiance`.

## Use from Pi

Pi lists the chat models under the `radiance` provider:

```sh
pi --provider radiance --model Qwen4-35B-A3B
pi --provider radiance --model Muse-Glimmer-1.5
pi --provider radiance --model DeepSeek-V4.1-Flash-1214
```

## Secrets

Edit with `sudo sops edit <file>` from the repo root.

| File | Holds |
|---|---|
| `secrets/system/llama.yaml` | Inference and web search API key |
| `secrets/system/authentik.env` | Open WebUI OIDC secret (`LIBRECHAT_OIDC_SECRET`) |
| `secrets/system/rigby.yaml` | `BRAVE_SEARCH_API_KEY`, `FIRECRAWL_LOCAL_TOKEN` |
| `secrets/system/rigby-huggingface.yaml` | `HF_TOKEN` for gated downloads |
| `secrets/system/rigby-openwebui-config.json` | Open WebUI settings export |

To store a new Open WebUI export:

```sh
sops encrypt --input-type binary --output-type json \
  --filename-override secrets/system/rigby-openwebui-config.json \
  --output secrets/system/rigby-openwebui-config.json \
  ~/Downloads/openwebui.config.json
```

- Rotate the inference key: `just rotate check`, then `just rotate`.
- Refresh CA trust only: `just rigby-pki`.
- Deploy only the Hugging Face token:

  ```sh
  ansible-playbook -i external/rigby/inventory.ini external/rigby/playbooks/huggingface.yml
  ```

## Backups

Back up these and restore them before recovery:

- `/var/lib/openwebui/data` and `/etc/openwebui/runtime-secrets.json`
- Model weights that aren't downloaded, under `/home/llama/models/radiance/`:
  - `text/muse-glimmer-1.5-30b-abliterated-iq8r.rad`
  - `text/deepseek-v4.1-flash-1214-benthecarman-uncensored-iq2xxs-vision-dspark.rad`
  - `decisions/d1-3b-iq8r.rad`

To restore a tar archive with paths relative to `/`, set `rigby_data_archive`
to its path on Rigby.

## GPU hangs

To capture a crash dump of a hang, run
`sudo sh -c 'echo c > /proc/sysrq-trigger'`. Rigby reboots and the dump is in
`/var/crash`.

## Files

- `radiance/`: fleet config, chat templates, GPU tuning
- `open-webui/`: image build, model overrides, settings restore
- `airy/`, `brave-mcp/`, `firecrawl/`: services
- `gateway/`: NGINX gateway
- `security/`: CA trust policy
- `templates/`: systemd units, environments, apt sources, networking
- `scripts/rotate-inference-key`: key rotation
