# Rigby application trust and runtime builds

The recovery playbook installs the CA policy from `configure-pki.py` and runs
it before building and starting applications. This provides a shared filtered
bundle under `/etc/infra-pki/certs` and maintains the host distrust policy.
Application units and Compose files mount the bundle.

Ubuntu 26.04 supplies host security updates through its normal repositories.
The kernel and driver installation is handled by `playbooks/tasks/host.yml`.

The Open WebUI image uses the base image's fixed Debian Brotli libraries
for its Pillow decoder. The build checks for the CVE-2026-111497 fix.

The parent recovery README covers application configuration, existing SOPS
secrets and separate persistent-data backups.
