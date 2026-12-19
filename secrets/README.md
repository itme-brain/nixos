# Secrets

SOPS-encrypted with age. Keys are listed in `.sops.yaml`.

- `system/`: system secrets (Wi-Fi, VPN, services)
- `user/`: user secrets

Each machine's age key is at `/var/lib/sops-nix/key.txt`. Use `sudo sops`
to edit system secrets.

## Use

```bash
sops secrets/system/example.yaml          # create or edit
sops -d secrets/system/example.yaml       # print decrypted
sops updatekeys secrets/system/example.yaml  # after changing keys in .sops.yaml
```

Reference a secret in NixOS:

```nix
sops.secrets."SECRET_NAME".sopsFile = path/to/secrets/system/example.yaml;
```

## Inference API key

- `just rotate check`: check the deployed key matches SOPS.
- `just rotate`: replace the key everywhere and commit it.

## Forgejo MCP

Pi and Open WebUI read Forgejo through `https://git.ramos.codes/mcp`, signed
in with Authentik. Their signing keys are `system/forgejo-mcp-pi.enc` and
`system/forgejo-mcp-webui.enc`.
