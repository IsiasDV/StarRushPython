#!/usr/bin/env python3
"""Zero-dependency Python TCP relay server for StarRushPython online lobbies.

Allows 2-4 players anywhere on the internet (e.g., LA <-> NC) to create and join
5-character room codes without port forwarding or a VPN.

Usage:
    python relay_server.py
    python relay_server.py --host 0.0.0.0 --port 50507

Environment variables (for cloud hosts like Render, Railway, Fly.io):
    PORT=50507
"""

from __future__ import annotations

import argparse
import json
import os
import random
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any

_LOG_LOCK = threading.Lock()
_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "relay_server.log")


def relay_log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [RELAY] {msg}"
    print(line, flush=True)
    try:
        with _LOG_LOCK:
            with open(_LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception:
        pass


_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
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


def _gen_code(existing: set[str], length: int = 5) -> str:
    for _ in range(100):
        code = "".join(random.choice(_CODE_ALPHABET) for _ in range(length))
        if code not in existing:
            return code
    return "".join(random.choice(_CODE_ALPHABET) for _ in range(length + 1))


def _send_json(sock: socket.socket, payload: dict[str, Any], lock: threading.Lock | None = None) -> bool:
    data = (json.dumps(payload) + "\n").encode("utf-8")
    try:
        if lock is not None:
            with lock:
                sock.sendall(data)
        else:
            sock.sendall(data)
        return True
    except OSError:
        return False


@dataclass
class RelayPeer:
    conn: socket.socket
    slot: int
    send_lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class RelayRoom:
    code: str
    name: str
    host_peer: RelayPeer
    status: str = "Waiting"
    clients: dict[int, RelayPeer] = field(default_factory=dict)  # slot (2..4) -> RelayPeer
    created_at: float = field(default_factory=time.monotonic)


class RelayServer:
    def __init__(self, host: str = "0.0.0.0", port: int = 50507) -> None:
        self.host = host
        self.port = port
        self._lock = threading.Lock()
        self._rooms: dict[str, RelayRoom] = {}
        self._sock: socket.socket | None = None
        self._running = False

    def start(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.listen(64)
        self._sock.settimeout(1.0)
        self._running = True
        relay_log(f"StarRushPython Relay listening on {self.host}:{self.port} (log: {_LOG_PATH})")
        try:
            while self._running:
                try:
                    conn, addr = self._sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                threading.Thread(target=self._handle_conn, args=(conn, addr), daemon=True).start()
        except KeyboardInterrupt:
            print("\n[RELAY] Shutting down...", flush=True)
        finally:
            self.stop()

    def stop(self) -> None:
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _list_rooms_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            out: list[dict[str, Any]] = []
            for room in self._rooms.values():
                out.append({
                    "code": room.code,
                    "name": room.name,
                    "players": 1 + len(room.clients),
                    "max": 4,
                    "status": room.status,
                })
        out.sort(key=lambda r: r["code"])
        return out

    def _close_room(self, room: RelayRoom) -> None:
        with self._lock:
            if self._rooms.get(room.code) is not room:
                return
            self._rooms.pop(room.code, None)
            peers = list(room.clients.values())
            room.clients.clear()
        relay_log(f"Closed room {room.code} ({room.name})")
        for p in peers:
            _send_json(p.conn, {"type": "exit_lobby"}, p.send_lock)
            try:
                p.conn.close()
            except OSError:
                pass

    def _remove_client(self, room: RelayRoom, slot: int, peer: RelayPeer) -> None:
        with self._lock:
            if room.clients.get(slot) is not peer:
                return
            room.clients.pop(slot, None)
            host_peer = room.host_peer
        relay_log(f"Room {room.code}: P{slot} left")
        _send_json(host_peer.conn, {"type": "relay_peer_left", "slot": slot}, host_peer.send_lock)

    def _handle_conn(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        peer = RelayPeer(conn=conn, slot=0)
        role: str = ""
        room: RelayRoom | None = None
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
                    except json.JSONDecodeError:
                        continue
                    mtype = str(msg.get("type", ""))

                    if not role:
                        if mtype == "relay_list":
                            _send_json(conn, {"type": "relay_rooms", "rooms": self._list_rooms_snapshot()}, peer.send_lock)
                            return

                        if mtype == "relay_create":
                            req_code = str(msg.get("code", "")).strip().upper()
                            rname = str(msg.get("room_name", "Party Room")).strip()[:40] or "Party Room"
                            with self._lock:
                                if not req_code or len(req_code) != 5 or req_code in self._rooms:
                                    code = _gen_code(set(self._rooms.keys()))
                                else:
                                    code = req_code
                                peer.slot = 1
                                room = RelayRoom(code=code, name=rname, host_peer=peer)
                                self._rooms[code] = room
                            role = "host"
                            relay_log(f"Created room {code} ({rname}) from {addr[0]} (active rooms: {len(self._rooms)})")
                            _send_json(conn, {"type": "relay_created", "code": code}, peer.send_lock)
                            continue

                        if mtype == "relay_join":
                            code = str(msg.get("code", "")).strip().upper()
                            with self._lock:
                                target_room = self._rooms.get(code)
                                if target_room is None:
                                    err = f"Room '{code}' wasn't found on the relay."
                                    free_slot = None
                                    active = sorted(self._rooms.keys())
                                    relay_log(f"JOIN MISS: '{code}' from {addr[0]} (active rooms: {active})")
                                else:
                                    free_slot = next((s for s in (2, 3, 4) if s not in target_room.clients), None)
                                    err = "Lobby is full (4/4)" if free_slot is None else ""
                                    if free_slot is not None:
                                        peer.slot = free_slot
                                        target_room.clients[free_slot] = peer
                                        room = target_room
                            if free_slot is None or room is None:
                                _send_json(conn, {"type": "error", "msg": err}, peer.send_lock)
                                return
                            role = "client"
                            relay_log(f"Room {room.code}: P{free_slot} joined from {addr[0]}")
                            _send_json(conn, {"type": "assign_slot", "slot": free_slot, "room_code": room.code}, peer.send_lock)
                            _send_json(room.host_peer.conn, {"type": "relay_peer_joined", "slot": free_slot}, room.host_peer.send_lock)
                            continue

                        _send_json(conn, {"type": "error", "msg": "Expected relay_create, relay_join, or relay_list"}, peer.send_lock)
                        return

                    # Active host connection
                    if role == "host" and room is not None:
                        if mtype == "relay_status":
                            room.status = str(msg.get("status", "Waiting"))[:24]
                            continue
                        if mtype == "relay_send":
                            payload = msg.get("payload")
                            if not isinstance(payload, dict):
                                continue
                            target_slot = msg.get("target")
                            excl = msg.get("exclude_slot")
                            with self._lock:
                                if target_slot is not None:
                                    tp = room.clients.get(int(target_slot))
                                    targets = [(int(target_slot), tp)] if tp is not None else []
                                else:
                                    targets = [(s, p) for s, p in room.clients.items() if s != excl]
                            for s, tp in targets:
                                if not _send_json(tp.conn, payload, tp.send_lock):
                                    self._remove_client(room, s, tp)
                            continue
                        # Fallback: treat plain JSON from host as broadcast to all clients
                        with self._lock:
                            targets = list(room.clients.items())
                        for s, tp in targets:
                            if not _send_json(tp.conn, msg, tp.send_lock):
                                self._remove_client(room, s, tp)

                    # Active client connection
                    elif role == "client" and room is not None:
                        msg["slot"] = peer.slot
                        _send_json(room.host_peer.conn, msg, room.host_peer.send_lock)
                        if mtype in _AUTO_RELAY_TYPES:
                            with self._lock:
                                others = [(s, p) for s, p in room.clients.items() if s != peer.slot]
                            for s, tp in others:
                                if not _send_json(tp.conn, msg, tp.send_lock):
                                    self._remove_client(room, s, tp)
        except OSError:
            pass
        finally:
            if role == "host" and room is not None:
                self._close_room(room)
            elif role == "client" and room is not None:
                self._remove_client(room, peer.slot, peer)
            try:
                conn.close()
            except OSError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="StarRushPython TCP Relay Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "50507")),
        help="Listen port (default: $PORT or 50507)",
    )
    args = parser.parse_args()
    RelayServer(host=args.host, port=args.port).start()


if __name__ == "__main__":
    main()
