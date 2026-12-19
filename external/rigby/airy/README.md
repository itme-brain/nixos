# Clef Airy

Clef Airy is the d1 decision UI at https://ai.ramos.codes/systemone/run.

## Access

Airy and Open WebUI are limited to Authentik's `AI users` group. To add
someone, create a user in Authentik Admin > Directory > Users and add them to
`AI users`. To remove someone, take them out of the group and revoke their
sessions.

## Deployment

| | |
|---|---|
| Source | Clef Airy v1.2.1, `3decf6a8`, in `/home/llama/servers/clef-airy` |
| Unit | `clef-airy.service` (this directory) |
| Image | `clef-airy:3decf6a-php8.4.28-node24.22.1` |
| App key | `/etc/clef-airy/app.env` |
| Data | `/home/llama/systemone/data/database.sqlite`, `/home/llama/systemone/storage` |
| Backend | `127.0.0.1:3090`, through the gateway only |
| Model | `d1-3b` on Radiance |
| Logs | `journalctl -u clef-airy` |

`web-hosting.patch` serves it under `/systemone/`. `dark-mode.patch` adds a
light/dark toggle.

## Rebuild

```sh
mkdir -p BUILD_DIRECTORY/app
cp Dockerfile *.patch systemone.php BUILD_DIRECTORY/
git -C /home/llama/servers/clef-airy archive 3decf6a8b364c57335518ed6e236dfbe4edd0a7d | tar -x -C BUILD_DIRECTORY/app
docker build -t clef-airy:3decf6a-php8.4.28-node24.22.1 BUILD_DIRECTORY
sudo systemctl restart clef-airy
```
