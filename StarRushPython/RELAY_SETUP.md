# Online Multiplayer Relay Setup (No VPN / No Port Forwarding)

`StarRushPython` now supports 5-character room codes over the internet using `relay_server.py`.

## 1. Host the Relay Server
Run `relay_server.py` anywhere with a public address (zero extra packages needed — pure Python 3 stdlib):

- **VPS / Home server with one open TCP port:**
  ```bash
  python3 relay_server.py --host 0.0.0.0 --port 50507
  ```
- **Cloud host (Railway / Render / Fly.io):**
  Deploy `relay_server.py` as a TCP service. It automatically reads the `PORT` environment variable (default `50507`).

## 2. Point Both Players at Your Relay
Edit `relay_config.json` in both copies of `StarRushPython`:

```json
{
  "enabled": true,
  "host": "your-relay-address.example.com",
  "port": 50507
}
```

Alternatively, set environment variables without editing any file:
- `STARRUSH_RELAY_HOST=your-relay-address.example.com`
- `STARRUSH_RELAY_PORT=50507`

## 3. Play!
- One player clicks **Create Room** — the game registers a unique 5-character code on the relay.
- Friends see the room in the Server Browser or type the 5-character code to join from anywhere (e.g., LA ↔ NC).
- When `enabled` is `false` (or the relay isn't reachable), the game automatically falls back to LAN discovery.
