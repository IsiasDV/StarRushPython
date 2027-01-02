"""Built-in TCP + UDP LAN discovery + optional Internet Relay networking for 2-4 player lobbies.

Players join via the Server Browser or a 5-character Room Code — no IP addresses are ever shown in the UI.
When relay_config.json (or STARRUSH_RELAY_HOST) is configured, 5-character room codes work over the
internet without port forwarding or a VPN; otherwise the game falls back seamlessly to LAN discovery.
"""

from __future__ import annotations

import json
import os as _os
import queue
import random
import socket
import threading
import time
from typing import Any

DEFAULT_PORT = 50505
DISCOVERY_PORT = 50506
DEFAULT_RELAY_HOST = "mp.riseoflyric.com"
DEFAULT_RELAY_PORT = 50507
_DISCOVERY_APP = "StarRushParty"

_BASE_DIR = _os.path.dirname(_os.path.abspath(__file__))
_MP_LOG_LOCK = threading.Lock()
_MP_LOG_PATH = _os.path.join(_BASE_DIR, "mp_debug.log")
_RELAY_CONFIG_PATH = _os.path.join(_BASE_DIR, "relay_config.json")

_AUTO_RELAY_TYPES = frozenset({
    "beh_attack", "beh_attack_fx", "beh_caught", "beh_input", "beh_phase", "beh_sfx",
    "beh_state", "bs_action", "bs_boss_hit", "bs_finish", "bs_finisher", "bs_init",
    "bs_jump", "bs_move", "bs_pvp_hit", "bs_ready", "bs_state", "bs_stomp",
    "bs_stomp_req", "chat_msg", "desert_attack", "desert_dash", "desert_hit", "desert_input",
    "desert_phase", "desert_punch", "desert_state", "dt_finish", "dt_init", "dt_input",
    "dt_phase", "dt_state", "dt_tag", "exit_lobby", "goto_mode_select", "hcs_phase",
    "hcs_pick", "hcs_state", "item_action", "lobby_jump", "lobby_punch", "lobby_sfx",
    "lobby_state", "lobby_sync", "mp_boss_count", "mp_cpu_count", "mp_cursor", "mp_launch",
    "mp_mg_shuffle", "mp_mg_submenu", "mp_mg_teams", "mp_phase", "mp_pick", "mp_replay",
    "mp_sfx", "mp_sfx_req", "mp_slots", "phase", "placeholder_mg_phase", "player_elim",
    "player_state", "pre_mg_go", "pre_mg_ready", "punch_fx", "punch_hit", "race_action",
    "sa_finish", "sa_finish_banner", "sa_init", "sa_input", "sa_jump", "sa_next",
    "sa_ready", "sa_state", "scramble_game_over", "scramble_move", "scramble_phase", "scramble_pick_item",
    "scramble_roll", "scramble_state", "scramble_switch_dice", "winner_results_step", "world_state",
})


def mp_log(tag: str, msg: str) -> None:
    """Append a timestamped multiplayer diagnostic line to mp_debug.log (and echo relay/errors)."""
    ts = time.strftime("%H:%M:%S")
    line = f"[{ts}] [{tag}] {msg}\n"
    if tag in ("RELAY", "HOST", "CLIENT") and (tag == "RELAY" or "failed" in msg.lower() or "registered" in msg.lower() or "connected via relay" in msg.lower() or "started lobby" in msg.lower()):
        print(line, end="", flush=True)
    try:
        with _MP_LOG_LOCK:
            with open(_MP_LOG_PATH, "a", encoding="utf-8") as lf:
                lf.write(line)
    except Exception:
        pass


def _sanitize_relay_host(raw_host: str) -> str:
    """Strip accidental URL schemes, paths, or :port suffixes from a relay hostname."""
    host = raw_host.strip()
    for prefix in ("https://", "http://", "tcp://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix):]
    host = host.split("/", 1)[0].strip()
    if ":" in host and host.count(":") == 1:
        host = host.rsplit(":", 1)[0].strip()
    return host


def _write_default_relay_config() -> None:
    """Auto-create relay_config.json with the default online relay server."""
    payload = {
        "enabled": True,
        "host": DEFAULT_RELAY_HOST,
        "port": DEFAULT_RELAY_PORT,
    }
    try:
        with open(_RELAY_CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
            fh.write("\n")
    except Exception as exc:
        mp_log("RELAY", f"Failed to write default relay_config.json: {exc}")


def load_relay_config() -> tuple[str, int] | None:
    """Return (host, port) for the internet relay server, auto-filling defaults when needed."""
    env_host = _sanitize_relay_host(_os.environ.get("STARRUSH_RELAY_HOST", ""))
    if env_host:
        try:
            env_port = int(_os.environ.get("STARRUSH_RELAY_PORT", str(DEFAULT_RELAY_PORT)))
        except ValueError:
            env_port = DEFAULT_RELAY_PORT
        return env_host, env_port

    if not _os.path.isfile(_RELAY_CONFIG_PATH):
        _write_default_relay_config()
        return DEFAULT_RELAY_HOST, DEFAULT_RELAY_PORT

    try:
        with open(_RELAY_CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        if not bool(cfg.get("enabled", True)):
            return None
        host = _sanitize_relay_host(str(cfg.get("host", "")))
        port = int(cfg.get("port", DEFAULT_RELAY_PORT))
        if not host:
            host = DEFAULT_RELAY_HOST
        return host, port
    except Exception as exc:
        mp_log("RELAY", f"Failed to read relay_config.json: {exc} — falling back to default relay.")
        return DEFAULT_RELAY_HOST, DEFAULT_RELAY_PORT


_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_room_code(length: int = 5) -> str:
    return "".join(random.choice(_CODE_ALPHABET) for _ in range(length))


_HIGH_FREQ_TYPES = frozenset({
    "player_state", "world_state", "scramble_state",
    "bs_state", "bs_move", "desert_state", "desert_input",
    "sa_state", "sa_move", "mp_cursor", "beh_state", "beh_input",
})


def _send_json(sock: socket.socket, payload: dict[str, Any], lock: threading.Lock | None = None) -> None:
    data = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
    if lock is not None:
        with lock:
            sock.sendall(data)
    else:
        sock.sendall(data)


class LobbyServer:
    """Host server accepting up to 3 remote clients (4 total players with Host = P1).

    Supports LAN TCP+UDP discovery directly, and optional internet relay mode via relay_server.py.
    """

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = DEFAULT_PORT,
        room_name: str = "Party Room",
        relay_addr: tuple[str, int] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.room_code = generate_room_code()
        self.room_name = room_name
        self._status = "Waiting"
        self.relay_addr = relay_addr
        self.using_relay = False
        self.relay_error: str = ""
        self._relay_sock: socket.socket | None = None
        self._relay_lock = threading.Lock()
        self._relay_peers: set[int] = set()
        self._sock: socket.socket | None = None
        self._beacon_sock: socket.socket | None = None
        self._running = False
        self._lock = threading.Lock()
        self.clients: dict[int, socket.socket] = {}  # LAN slot (2..4) -> socket
        self.slots: dict[int, dict[str, Any]] = {
            1: {"type": "Human", "name": "Host", "char": "RedToad"},
            2: {"type": "CPU", "name": "CPU (Auto-fill)", "char": "BlueToad"},
            3: {"type": "CPU", "name": "CPU (Auto-fill)", "char": "GreenToad"},
            4: {"type": "CPU", "name": "CPU (Auto-fill)", "char": "YellowToad"},
        }
        self.incoming: queue.Queue[dict[str, Any]] = queue.Queue()
        self.chat_incoming: queue.Queue[dict[str, Any]] = queue.Queue()
        self._outgoing: queue.Queue[tuple[dict[str, Any], int | None] | None] = queue.Queue(maxsize=128)
        self._send_thread_started: bool = False

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str) -> None:
        self._status = str(value)
        if self.using_relay and self._relay_sock is not None:
            try:
                _send_json(self._relay_sock, {"type": "relay_status", "status": self._status}, self._relay_lock)
            except OSError:
                pass

    def _beacon_payload(self) -> bytes:
        with self._lock:
            human_count = sum(1 for v in self.slots.values() if v.get("type") == "Human")
        data = {
            "app": _DISCOVERY_APP,
            "kind": "beacon",
            "code": self.room_code,
            "name": self.room_name,
            "players": human_count,
            "max": 4,
            "status": self._status,
            "port": self.port,
        }
        return json.dumps(data).encode("utf-8")

    def _ensure_send_thread(self) -> None:
        if not self._send_thread_started:
            self._send_thread_started = True
            threading.Thread(target=self._send_loop, daemon=True).start()

    def _send_loop(self) -> None:
        while self._running:
            try:
                item = self._outgoing.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None:
                break
            payload, exclude_slot = item
            self._broadcast_now(payload, exclude_slot=exclude_slot)

    def start(self) -> None:
        self._running = True
        self._ensure_send_thread()
        self.relay_error = ""
        if self.relay_addr is not None:
            r_host, r_port = self.relay_addr
            try:
                self._connect_relay(r_host, r_port)
                self.using_relay = True
                mp_log("HOST", f"Registered room {self.room_code} on relay {r_host}:{r_port}")
                return
            except Exception as exc:
                self.relay_error = f"{r_host}:{r_port} — {exc}"
                mp_log("RELAY", f"Host relay failed ({self.relay_error}); falling back to LAN")
                self.using_relay = False
                self._relay_sock = None

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.listen(4)
        self._sock.settimeout(0.5)
        threading.Thread(target=self._accept_loop, daemon=True).start()
        self._start_discovery_beacon()

    def _connect_relay(self, relay_host: str, relay_port: int, timeout: float = 5.0) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((relay_host, relay_port))
        except Exception:
            sock.close()
            raise
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
        _send_json(sock, {
            "type": "relay_create",
            "room_name": self.room_name,
            "code": self.room_code,
        })
        buf = ""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("Relay closed connection before creating room.")
            buf += chunk.decode("utf-8", errors="ignore")
            if "\n" in buf:
                line, buf = buf.split("\n", 1)
                reply = json.loads(line)
                if reply.get("type") == "relay_created":
                    self.room_code = str(reply.get("code", self.room_code)).strip().upper()
                    sock.settimeout(None)
                    self._relay_sock = sock
                    threading.Thread(target=self._relay_recv_loop, args=(buf,), daemon=True).start()
                    return
                raise RuntimeError(str(reply.get("msg", "Relay rejected room creation.")))
        raise RuntimeError("Timed out waiting for relay confirmation.")

    def _relay_recv_loop(self, initial_buf: str = "") -> None:
        buf = initial_buf
        try:
            while self._running and self._relay_sock is not None:
                chunk = self._relay_sock.recv(4096)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    mtype = msg.get("type")
                    if mtype == "relay_peer_joined":
                        slot = int(msg.get("slot", 0))
                        if 2 <= slot <= 4:
                            with self._lock:
                                self._relay_peers.add(slot)
                                self.slots[slot]["type"] = "Human"
                                self.slots[slot]["name"] = f"Player {slot}"
                            mp_log("HOST", f"Relay client joined -> assigned slot P{slot}")
                            self.broadcast_lobby()
                    elif mtype == "relay_peer_left":
                        slot = int(msg.get("slot", 0))
                        if 2 <= slot <= 4:
                            self._remove_client(slot)
                    elif mtype == "chat_msg":
                        self.chat_incoming.put(msg)
                    else:
                        self.incoming.put(msg)
        except OSError as exc:
            mp_log("RELAY", f"Host relay socket closed: {exc}")
        finally:
            self.using_relay = False

    def _start_discovery_beacon(self) -> None:
        try:
            b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            b.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            b.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                b.bind(("0.0.0.0", DISCOVERY_PORT))
            except OSError:
                pass
            b.settimeout(0.5)
            self._beacon_sock = b
            threading.Thread(target=self._beacon_broadcast_loop, daemon=True).start()
            threading.Thread(target=self._beacon_reply_loop, daemon=True).start()
        except OSError:
            self._beacon_sock = None

    def _beacon_broadcast_loop(self) -> None:
        while self._running and self._beacon_sock is not None:
            payload = self._beacon_payload()
            for target in ("255.255.255.255", "127.0.0.1"):
                try:
                    self._beacon_sock.sendto(payload, (target, DISCOVERY_PORT))
                except OSError:
                    pass
            time.sleep(1.0)

    def _beacon_reply_loop(self) -> None:
        while self._running and self._beacon_sock is not None:
            try:
                raw, addr = self._beacon_sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(raw.decode("utf-8", errors="ignore"))
                if msg.get("app") == _DISCOVERY_APP and msg.get("kind") == "discover":
                    self._beacon_sock.sendto(self._beacon_payload(), addr)
            except Exception:
                pass

    def _accept_loop(self) -> None:
        while self._running and self._sock is not None:
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

            with self._lock:
                free_slot = next((s for s in (2, 3, 4) if s not in self.clients), None)
                if free_slot is None:
                    try:
                        _send_json(conn, {"type": "error", "msg": "Lobby is full (4/4)"})
                        conn.close()
                    except Exception:
                        pass
                    continue
                self.clients[free_slot] = conn
                self.slots[free_slot]["type"] = "Human"
                self.slots[free_slot]["name"] = f"Player {free_slot}"
                mp_log("HOST", f"Client joined -> assigned slot P{free_slot}")

            try:
                _send_json(conn, {"type": "assign_slot", "slot": free_slot, "room_code": self.room_code})
            except Exception:
                self._remove_client(free_slot)
                continue

            self.broadcast_lobby()
            threading.Thread(target=self._client_loop, args=(free_slot, conn), daemon=True).start()

    def _client_loop(self, slot: int, conn: socket.socket) -> None:
        buf = ""
        try:
            while self._running:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                        msg["slot"] = slot
                        if msg.get("type") == "chat_msg":
                            self.chat_incoming.put(msg)
                        else:
                            self.incoming.put(msg)
                        if msg.get("type") in _AUTO_RELAY_TYPES:
                            self.broadcast(msg, exclude_slot=slot)
                    except json.JSONDecodeError:
                        pass
        except OSError:
            pass
        finally:
            self._remove_client(slot)

    def _remove_client(self, slot: int) -> None:
        with self._lock:
            conn = self.clients.pop(slot, None)
            self._relay_peers.discard(slot)
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            default_chars = {2: "BlueToad", 3: "GreenToad", 4: "YellowToad"}
            self.slots[slot] = {"type": "CPU", "name": "CPU (Auto-fill)", "char": default_chars.get(slot, "BaseToad")}
        mp_log("HOST", f"Client P{slot} disconnected")
        self.broadcast_lobby()

    def broadcast_lobby(self) -> None:
        with self._lock:
            snapshot = {str(k): dict(v) for k, v in self.slots.items()}
        self.broadcast({"type": "lobby_state", "slots": snapshot, "room_code": self.room_code})

    def broadcast(self, payload: dict[str, Any], exclude_slot: int | None = None) -> None:
        if not self._running:
            return
        self._ensure_send_thread()
        mt = payload.get("type", "")
        if mt in _HIGH_FREQ_TYPES and self._outgoing.full():
            try:
                self._outgoing.get_nowait()
            except queue.Empty:
                pass
        try:
            self._outgoing.put_nowait((payload, exclude_slot))
        except queue.Full:
            pass

    def _broadcast_now(self, payload: dict[str, Any], exclude_slot: int | None = None) -> None:
        if self.using_relay and self._relay_sock is not None:
            try:
                _send_json(
                    self._relay_sock,
                    {"type": "relay_send", "exclude_slot": exclude_slot, "payload": payload},
                    self._relay_lock,
                )
            except Exception as exc:
                mp_log("RELAY", f"Relay broadcast failed: {exc}")
            return

        with self._lock:
            targets = [(s, c) for s, c in self.clients.items() if s != exclude_slot]
        for s, c in targets:
            try:
                _send_json(c, payload)
            except Exception:
                self._remove_client(s)

    def stop(self) -> None:
        self._running = False
        try:
            self._outgoing.put_nowait(None)
        except queue.Full:
            pass
        self.using_relay = False
        with self._lock:
            for c in list(self.clients.values()):
                try:
                    c.close()
                except Exception:
                    pass
            self.clients.clear()
            self._relay_peers.clear()
        for s in (self._sock, self._beacon_sock, self._relay_sock):
            if s is not None:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    s.close()
                except Exception:
                    pass
        self._sock = None
        self._beacon_sock = None
        self._relay_sock = None


class ServerBrowser:
    """Listens for nearby LAN rooms via UDP broadcasts and optionally queries the online relay."""

    def __init__(self) -> None:
        self._sock: socket.socket | None = None
        self._running = False
        self._lock = threading.Lock()
        self._rooms: dict[str, dict[str, Any]] = {}
        self._online_rooms: dict[str, dict[str, Any]] = {}
        self._relay_poll_active = False

    def start(self) -> None:
        if self._running:
            return
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", DISCOVERY_PORT))
            except OSError:
                s.bind(("0.0.0.0", 0))
            s.settimeout(0.5)
            self._sock = s
            self._running = True
            threading.Thread(target=self._listen_loop, daemon=True).start()
            self.refresh()
        except OSError:
            self._sock = None
            self._running = False

    def refresh(self) -> None:
        if self._sock is not None:
            ping = json.dumps({"app": _DISCOVERY_APP, "kind": "discover"}).encode("utf-8")
            for target in ("255.255.255.255", "127.0.0.1"):
                try:
                    self._sock.sendto(ping, (target, DISCOVERY_PORT))
                except OSError:
                    pass
        relay_cfg = load_relay_config()
        if relay_cfg is not None and not self._relay_poll_active:
            self._relay_poll_active = True
            threading.Thread(target=self._poll_relay_rooms, args=(relay_cfg,), daemon=True).start()

    def _poll_relay_rooms(self, relay_cfg: tuple[str, int]) -> None:
        r_host, r_port = relay_cfg
        sock: socket.socket | None = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2.5)
            sock.connect((r_host, r_port))
            _send_json(sock, {"type": "relay_list"})
            buf = ""
            while "\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="ignore")
            if "\n" in buf:
                line, _ = buf.split("\n", 1)
                msg = json.loads(line)
                if msg.get("type") == "relay_rooms":
                    now = time.monotonic()
                    fresh: dict[str, dict[str, Any]] = {}
                    for r in msg.get("rooms", []):
                        code = str(r.get("code", "")).strip().upper()
                        if not code:
                            continue
                        fresh[code] = {
                            "code": code,
                            "name": str(r.get("name", "Party Room")),
                            "players": int(r.get("players", 1)),
                            "max": int(r.get("max", 4)),
                            "status": str(r.get("status", "Waiting")),
                            "_seen": now,
                        }
                    with self._lock:
                        self._online_rooms = fresh
        except Exception:
            pass
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            self._relay_poll_active = False

    def _listen_loop(self) -> None:
        while self._running and self._sock is not None:
            try:
                raw, addr = self._sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(raw.decode("utf-8", errors="ignore"))
                if msg.get("app") != _DISCOVERY_APP or msg.get("kind") != "beacon":
                    continue
                code = str(msg.get("code", "")).strip().upper()
                if not code:
                    continue
                with self._lock:
                    self._rooms[code] = {
                        "code": code,
                        "name": str(msg.get("name", "Party Room")),
                        "players": int(msg.get("players", 1)),
                        "max": int(msg.get("max", 4)),
                        "status": str(msg.get("status", "Waiting")),
                        "_addr": addr[0],
                        "_port": int(msg.get("port", DEFAULT_PORT)),
                        "_seen": time.monotonic(),
                    }
            except Exception:
                pass

    def list_rooms(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        merged: dict[str, dict[str, Any]] = {}
        with self._lock:
            stale_lan = [k for k, v in self._rooms.items() if now - v["_seen"] > 4.5]
            for k in stale_lan:
                self._rooms.pop(k, None)
            stale_onl = [k for k, v in self._online_rooms.items() if now - v["_seen"] > 8.0]
            for k in stale_onl:
                self._online_rooms.pop(k, None)
            for code, v in self._online_rooms.items():
                merged[code] = {
                    "code": v["code"],
                    "name": v["name"],
                    "players": v["players"],
                    "max": v["max"],
                    "status": v["status"],
                }
            for code, v in self._rooms.items():
                merged[code] = {
                    "code": v["code"],
                    "name": v["name"],
                    "players": v["players"],
                    "max": v["max"],
                    "status": v["status"],
                }
        out = list(merged.values())
        out.sort(key=lambda r: r["code"])
        return out

    def resolve_room(self, code: str) -> tuple[str, int] | None:
        target = code.strip().upper()
        with self._lock:
            entry = self._rooms.get(target)
            if entry is not None:
                return entry["_addr"], entry["_port"]
        return None

    def stop(self) -> None:
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None


class LobbyClient:
    """Client connecting to a LobbyServer host directly over LAN or via the online relay."""

    def __init__(self) -> None:
        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._running = False
        self.slot: int = 0
        self.room_code: str = ""
        self.connected: bool = False
        self.slots: dict[int, dict[str, Any]] = {}
        self.incoming: queue.Queue[dict[str, Any]] = queue.Queue()
        self.chat_incoming: queue.Queue[dict[str, Any]] = queue.Queue()
        self._outgoing: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=128)
        self._send_thread_started: bool = False

    def connect(self, host_addr: str, port: int = DEFAULT_PORT, timeout: float = 4.0) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.settimeout(timeout)
        self._sock.connect((host_addr.strip(), port))
        try:
            self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._sock.settimeout(None)
        self._running = True
        self.connected = True
        mp_log("CLIENT", f"Connected to LAN host port={port}")
        threading.Thread(target=self._recv_loop, args=("",), daemon=True).start()

    def connect_relay(self, relay_host: str, relay_port: int, room_code: str, timeout: float = 5.0) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((relay_host.strip(), relay_port))
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
        clean = room_code.strip().upper()
        _send_json(sock, {"type": "relay_join", "code": clean})
        buf = ""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise RuntimeError("Relay closed connection before joining room.")
            buf += chunk.decode("utf-8", errors="ignore")
            if "\n" in buf:
                line, buf = buf.split("\n", 1)
                msg = json.loads(line)
                if msg.get("type") == "error":
                    sock.close()
                    raise RuntimeError(str(msg.get("msg", "Could not join room.")))
                if msg.get("type") == "assign_slot":
                    self.slot = int(msg["slot"])
                    self.room_code = str(msg.get("room_code", clean))
                    self.incoming.put(msg)
                    sock.settimeout(None)
                    self._sock = sock
                    self._running = True
                    self.connected = True
                    mp_log("CLIENT", f"Connected via relay {relay_host}:{relay_port} room={self.room_code} slot=P{self.slot}")
                    threading.Thread(target=self._recv_loop, args=(buf,), daemon=True).start()
                    return
        sock.close()
        raise RuntimeError(f"Timed out joining room '{clean}' on relay.")

    def _recv_loop(self, initial_buf: str = "") -> None:
        buf = initial_buf
        try:
            while self._running and self._sock is not None:
                chunk = self._sock.recv(4096)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                        if msg.get("type") == "assign_slot":
                            self.slot = int(msg["slot"])
                            if msg.get("room_code"):
                                self.room_code = str(msg["room_code"])
                        elif msg.get("type") == "lobby_state":
                            self.slots = {int(k): v for k, v in msg["slots"].items()}
                            if msg.get("room_code"):
                                self.room_code = str(msg["room_code"])
                        if msg.get("type") == "chat_msg":
                            self.chat_incoming.put(msg)
                        else:
                            self.incoming.put(msg)
                    except json.JSONDecodeError:
                        pass
        except OSError as exc:
            mp_log("CLIENT", f"Recv socket closed: {exc}")
        finally:
            self.connected = False

    def _ensure_send_thread(self) -> None:
        if not self._send_thread_started:
            self._send_thread_started = True
            threading.Thread(target=self._send_loop, daemon=True).start()

    def _send_loop(self) -> None:
        while self._running:
            try:
                payload = self._outgoing.get(timeout=0.25)
            except queue.Empty:
                continue
            if payload is None:
                break
            if self._sock is not None and self.connected:
                try:
                    _send_json(self._sock, payload, self._send_lock)
                except Exception:
                    self.connected = False
                    break

    def send(self, payload: dict[str, Any]) -> None:
        if self._sock is not None and self.connected:
            self._ensure_send_thread()
            mt = payload.get("type", "")
            if mt in _HIGH_FREQ_TYPES and self._outgoing.full():
                try:
                    self._outgoing.get_nowait()
                except queue.Empty:
                    pass
            try:
                self._outgoing.put_nowait(payload)
            except queue.Full:
                pass

    def disconnect(self) -> None:
        self._running = False
        try:
            self._outgoing.put_nowait(None)
        except queue.Full:
            pass
        self.connected = False
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None


class NetworkManager:
    """Tracks current mode: 'singleplayer', 'host', or 'client'."""

    def __init__(self) -> None:
        self.mode: str = "singleplayer"
        self.local_slot: int = 1
        self.room_code: str = ""
        self.using_relay: bool = False
        self.relay_error: str = ""
        self._chat_inbox: list[dict[str, Any]] = []
        self.server: LobbyServer | None = None
        self.client: LobbyClient | None = None
        self.browser: ServerBrowser = ServerBrowser()
        self.slots: dict[int, dict[str, Any]] = {}

    def start_browser(self) -> None:
        self.browser.start()

    def stop_browser(self) -> None:
        self.browser.stop()

    def refresh_rooms(self) -> None:
        self.browser.refresh()

    def list_rooms(self) -> list[dict[str, Any]]:
        return self.browser.list_rooms()

    def start_host(self, port: int = DEFAULT_PORT, room_name: str = "Party Room") -> str:
        """Start hosting a lobby (via relay if configured, else LAN) and return its 5-character code."""
        self.reset()
        self.mode = "host"
        self.local_slot = 1
        relay_cfg = load_relay_config()
        self.server = LobbyServer(port=port, room_name=room_name, relay_addr=relay_cfg)
        self.server.start()
        self.room_code = self.server.room_code
        self.using_relay = self.server.using_relay
        self.relay_error = self.server.relay_error
        mode_tag = "RELAY" if self.using_relay else "LAN"
        extra = f" relay_error={self.relay_error}" if self.relay_error else ""
        mp_log("HOST", f"Started lobby ({mode_tag}) room_code={self.room_code} port={port}{extra}")
        self.slots = self.server.slots
        return self.room_code

    def join_by_code(self, code: str) -> bool:
        """Find a room by its 5-character code via LAN discovery or the configured online relay."""
        clean = code.strip().upper()
        if not clean:
            raise ValueError("Please enter a room code.")

        resolved = self.browser.resolve_room(clean)
        if resolved is None:
            self.browser.start()
            self.browser.refresh()
            relay_cfg = load_relay_config()
            wait_secs = 0.55 if relay_cfg is not None else 1.2
            deadline = time.monotonic() + wait_secs
            while time.monotonic() < deadline and resolved is None:
                time.sleep(0.08)
                resolved = self.browser.resolve_room(clean)

        if resolved is not None:
            addr, port = resolved
            self.reset()
            self.mode = "client"
            self.room_code = clean
            self.client = LobbyClient()
            self.client.room_code = clean
            self.client.connect(addr, port)
            return True

        relay_cfg = load_relay_config()
        if relay_cfg is not None:
            r_host, r_port = relay_cfg
            self.reset()
            self.mode = "client"
            self.room_code = clean
            self.client = LobbyClient()
            self.client.room_code = clean
            try:
                self.client.connect_relay(r_host, r_port, clean)
            except Exception:
                self.reset()
                raise
            return True

        raise RuntimeError(f"Room '{clean}' wasn't found. Check the code or configure relay_config.json for online play.")

    def broadcast_or_send(self, payload: dict[str, Any]) -> None:
        mt = payload.get("type", "")
        if mt not in _HIGH_FREQ_TYPES:
            mp_log(f"{self.mode.upper()}:P{self.local_slot}", f"SEND {mt} {payload}")
        if self.mode == "host" and self.server is not None:
            self.server.broadcast(payload)
        elif self.mode == "client" and self.client is not None:
            self.client.send(payload)

    def poll_messages(self) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = []
        q = None
        if self.mode == "host" and self.server is not None:
            q = self.server.incoming
            self.slots = self.server.slots
        elif self.mode == "client" and self.client is not None:
            q = self.client.incoming
            if self.client.slot:
                self.local_slot = self.client.slot
            if self.client.room_code:
                self.room_code = self.client.room_code
            if self.client.slots:
                self.slots = self.client.slots
        if q is not None:
            while not q.empty():
                try:
                    _item = q.get_nowait()
                    if isinstance(_item, dict) and _item.get("type") == "chat_msg":
                        self._chat_inbox.append(_item)
                    else:
                        msgs.append(_item)
                except queue.Empty:
                    break
        return msgs

    def pop_chat_messages(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if self._chat_inbox:
            out.extend(self._chat_inbox)
            self._chat_inbox.clear()
        for peer in (self.server, self.client):
            cq = getattr(peer, "chat_incoming", None)
            if cq is None:
                continue
            while not cq.empty():
                try:
                    out.append(cq.get_nowait())
                except queue.Empty:
                    break
        return out

    def reset(self) -> None:
        if self.server is not None:
            self.server.stop()
            self.server = None
        if self.client is not None:
            self.client.disconnect()
            self.client = None
        self.mode = "singleplayer"
        self.local_slot = 1
        self.room_code = ""
        self._chat_inbox.clear()
        self.slots = {}


net_manager = NetworkManager()
