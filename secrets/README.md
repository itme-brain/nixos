# Secrets Management

```
secrets/
├── system/     # System-level secrets (WiFi, VPN, etc.)
└── user/       # User-level secrets (password-store, API keys, etc.)
```

## Prerequisites

Age identity files are stored in `src/user/config/keys/age/` and deployed automatically.

```bash
# For testing with a local key:
age-keygen > src/user/config/keys/age/local

# For Yubikey (see "Migrating to Yubikey" below):
age-plugin-yubikey --identity > src/user/config/keys/age/yubikey

# Add the public key to .sops.yaml in repo root
```

After rebuild, the identity is written to `~/.config/sops/age/keys.txt`.

## Adding Secrets

1. Create or edit a YAML file:
   ```bash
   vim secrets/system/example.yaml
   ```

2. Encrypt in place:
   ```bash
   sops -e -i secrets/system/example.yaml
   ```

3. Reference in NixOS config:
   ```nix
   sops.secrets."SECRET_NAME" = {
     sopsFile = path/to/example.yaml;
   };
   ```

## Editing Secrets

```bash
# Opens decrypted in $EDITOR, re-encrypts on save
sops secrets/system/wifi.yaml
```

## Viewing Secrets

```bash
# Decrypt to stdout
sops -d secrets/system/wifi.yaml
```

## Removing Secrets

1. Remove from NixOS config
2. Delete the encrypted file or remove the key from it via `sops`

## Re-keying (after adding/removing age keys)

```bash
# Update .sops.yaml with new keys, then:
sops updatekeys secrets/system/wifi.yaml
```

## Rotate the shared inference API key

Run `just rotate check` to compare the current SOPS key with Rigby and
the NixOS gateway. Run `just rotate` to deploy a replacement. This briefly
restarts Radiance, the Open WebUI catalog and the Rigby gateway. Pi uses Authentik OAuth for
inference and MCP. Open WebUI uses the private gateway. Keep the internal
key on the servers.

After verifying all targets, `just rotate` commits only the updated encrypted
file. The commit stays local. If deployment or the commit fails, rerun
`just rotate` to finish with the same key. To add a consumer, add it to the
`consumers` list in `external/rigby/scripts/rotate-inference-key` and define
its read, apply, and verify functions.

## Forgejo MCP

Pi and Open WebUI share `https://git.ramos.codes/mcp`. Nginx checks the
active Authentik access token and routes each client to its own resource
server. Forgejo sees the interactive user. The internal API proxy accepts
only GET and HEAD. Keep both Authorized Integrations read-only.

| Client | Authentik client ID | Issuer path | SOPS signing key |
|---|---|---|---|
| Pi | `ramos-pi` | `/mcp-issuer/pi` | `system/forgejo-mcp-pi.enc` |
| Open WebUI | `librechat` | `/mcp-issuer/webui` | `system/forgejo-mcp-webui.enc` |

Restore the matching Authentik and Forgejo data with the signing keys. If
recreating an integration under user settings, use Generic JWT with the
issuer URL on `https://git.ramos.codes`, the exact client-specific `sub`
rule from `radiance.js`, and read scopes for repositories, users, issues
and organizations. Set the generated audience in the corresponding
Authentik mapping named `Forgejo MCP for <client ID>`. It adds `forgejo_aud`
to the openid scope for the owner only. Refresh the client session.
Deleting a Forgejo integration revokes that client independently.
