# NixOS Configuration

NixOS flake with Home Manager for my machines.

| Configuration | Machine |
|---------------|---------|
| `desktop` | Workstation |
| `server` | Home server |

`external/rigby/` holds the Ansible recovery for Rigby, the Ubuntu AI rig.

## Install

From the NixOS live installer:

```bash
echo "experimental-features = nix-command flakes" | sudo tee -a /etc/nix/nix.conf
nix run nixpkgs#git -- clone --recurse-submodules https://github.com/itme-brain/nixos.git
cd nixos
nix develop
just install desktop
```

Replace `system/machines/<machine>/hardware.nix` with the output of
`nixos-generate-config` for new hardware.

## Use

```bash
git clone --recurse-submodules git@github.com:itme-brain/nixos.git
cd nixos
nix develop
just            # list recipes
just switch     # rebuild and switch the current machine
just rollback   # return to the previous generation
```

## Layout

- `flake.nix`: one NixOS configuration per machine.
- `system/machines/<machine>/`: hardware, system settings and machine modules.
- `system/modules/`: shared system modules (Docker, SOPS, CA trust).
- `user/`: user options, keys and Home Manager modules. `bash`, `git`,
  `neovim` and `vim` are submodules.
- `secrets/`: SOPS-encrypted secrets. See [secrets/README.md](secrets/README.md).
- `external/rigby/`: Rigby recovery. See [its README](external/rigby/README.md).
