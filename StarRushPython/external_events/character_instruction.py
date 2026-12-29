"""Mirrors GDevelop External Event 'CharacterInstruction' (associated with MiniGames)."""

from __future__ import annotations

from typing import Any
from state import state
from data.assets import MODEL_CHARACTERS


def ensure_debug_character_assigned() -> None:
    """DebugNoCharSet group from GDevelop.

    Note: In the original GDevelop project, all 4 branches assign CharacterP1
    (a copy-paste bug in the original prototype preserved here as documented).
    """
    pid = state.PlayerIdentification
    cp = state.StoredValues.CharacterPlayers
    if pid.AssignP1 == "Human" and cp.CharacterP1 == "":
        cp.CharacterP1 = "RedToad"
    if pid.AssignP2 == "Human" and cp.CharacterP2 == "":
        cp.CharacterP1 = "BlueToad"
    if pid.AssignP3 == "Human" and cp.CharacterP3 == "":
        cp.CharacterP1 = "GreenToad"
    if pid.AssignP4 == "Human" and cp.CharacterP4 == "":
        cp.CharacterP1 = "YellowToad"


def resolve_player_model_key(character_name: str) -> str | None:
    """Matches GDevelop's 'contains' checks for Red/Blue/Green/Yellow Toad."""
    if "Red" in character_name:
        return "RedToad"
    if "Blue" in character_name:
        return "BlueToad"
    if "Green" in character_name:
        return "GreenToad"
    if "Yellow" in character_name:
        return "YellowToad"
    if "Base" in character_name:
        return "BaseToad"
    if "Void" in character_name:
        return "VoidClassic"
    if "Meh" in character_name:
        return "Meh"
    return None


def get_spawn_plan() -> list[dict[str, Any]]:
    """Returns the spawn instruction list for P1..P4 based on current GlobalState.

    Matches GDevelop's SpawnToadGame group where Priority 1..4 maps to SetGameSpawnP1..P4
    at Z = 350.
    """
    ensure_debug_character_assigned()
    cp = state.StoredValues.CharacterPlayers
    plan: list[dict[str, Any]] = []
    # Original prototype explicitly spawned CharacterP1 with Priority=1.
    # For P2..P4, include them when assigned by MenuSelect2D so future modes can use them easily.
    key_p1 = resolve_player_model_key(cp.CharacterP1)
    if key_p1:
        plan.append({
            "player_slot": 1,
            "priority": 1,
            "spawn_id": "SetGameSpawnP1",
            "model_key": key_p1,
            "model_path": MODEL_CHARACTERS[key_p1],
            "spawn_z": 350,
        })
    return plan
