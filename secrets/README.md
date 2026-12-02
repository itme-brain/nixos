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

Run `just rotate check` to compare the current SOPS key with Rigby,
the NixOS gateway, and desktop. Run `just rotate` to generate and deploy a
replacement. The command builds and activates the `server` NixOS
configuration and briefly restarts Radiance and both Rigby gateways.
It uses SSH to reach desktop when run from another host. Set
`NIXOS_DESKTOP_SSH_HOST` if you use a different SSH alias.

The rotation script replaces desktop's `/etc/inference/api-key` atomically,
with read access for group `ai`. Pi reads the file for inference and web search.
NixOS manages group membership. `just switch` leaves the file in place.
Run `just rotate sync-desktop` to deploy the existing key to desktop.
Open WebUI and LibreChat use the private gateway and need no credential updates.
Update the key file on other clients from `secrets/system/llama.yaml`
after the cutover.

After verifying all targets, `just rotate` commits only the updated encrypted
file. The commit stays local. If deployment or the commit fails, rerun
`just rotate` to finish with the same key. To add a consumer, add it to the
`consumers` list in `external/rigby/scripts/rotate-inference-key` and define
its read, apply, and verify functions.
