# Frigate

## Cameras

| Camera | Model | MAC | IP |
|--------|-------|-----|-----|
| cam1 | B463AJ | 00:1f:54:a9:81:d1 | 192.168.1.167 |
| cam2 | W463AQ (ch1) | 00:1f:54:b2:9b:1d | 192.168.1.147 |
| cam3 | W463AQ (ch2) | 00:1f:54:b2:9b:1d | 192.168.1.147 |
| cam4 | W461ASC | 00:1f:54:c2:d1:b1 | 192.168.1.194 |
| cam5 | SL300 | | |

Stream URL: `rtsp://<user>:<password>@<IP>/cam/realmonitor?channel=<CH>&subtype=<0 main, 1 sub>`.
The W463AQ has two channels.

## Network

The cameras are on an isolated network with no internet:

- `192.168.1.0/24`, server NIC `enp2s0f1` at `192.168.1.1`
- Wi-Fi AP (TP-Link RE315) at `192.168.1.254`, SSID `cams`
- DHCP `192.168.1.100`–`200`

Recordings are in `/var/lib/frigate`, bind-mounted from `/data/frigate/lib`.

## Add a camera

Lorex cameras can only be set up through their cloud app.

1. Give the camera network internet for now:
   ```bash
   sudo iptables -t nat -A POSTROUTING -s 192.168.1.0/24 -o enp2s0f0 -j MASQUERADE
   sudo sysctl -w net.ipv4.ip_forward=1
   ```
2. Join the camera to `cams` and set it up in the Lorex app.
3. Find its MAC in `/var/lib/dnsmasq/dnsmasq.leases`.
4. In `system.nix`, add a `dhcp-host` reservation and a firewall rule that
   drops its traffic:
   ```nix
   dhcp-host = [ "aa:bb:cc:dd:ee:ff,192.168.1.XXX,camera_name" ];
   ```
   ```
   iptables -A FORWARD -m mac --mac-source aa:bb:cc:dd:ee:ff -j DROP
   ```
5. Add the camera to `frigate/default.nix`.
6. Deploy, then cut internet again:
   ```bash
   nixos-rebuild switch --flake .#server --target-host server
   sudo iptables -t nat -D POSTROUTING -s 192.168.1.0/24 -o enp2s0f0 -j MASQUERADE
   sudo sysctl -w net.ipv4.ip_forward=0
   ```

## Reset a camera

- **W461ASC (cam4):** hold the reset button on the back for 30–60 s, until it
  chimes.
- **B463AJ (cam1):** take it off the mount, hold the reset button on the back
  until it chimes, then add it in the Lorex app as a new device.
- **W463AQ (cam2/3):** rotate the lens up to reach the reset button and hold it
  until the audio prompt. Flashing green means it reset; solid green means try
  again.
- **SL300 (cam5):** tilt the lens up, remove the cover, hold reset until the
  audio prompt, then replace the cover. It confirms with a green flash and audio.
