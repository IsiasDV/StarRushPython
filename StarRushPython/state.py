"""Global variables mirrored from GDevelop 'Party Project Cubed.json'."""

from dataclasses import dataclass, field


@dataclass
class CharacterPlayersState:
    CharacterP1: str = ""
    CharacterP2: str = ""
    CharacterP3: str = ""
    CharacterP4: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "CharacterP1": self.CharacterP1,
            "CharacterP2": self.CharacterP2,
            "CharacterP3": self.CharacterP3,
            "CharacterP4": self.CharacterP4,
        }


@dataclass
class GameValuesState:
    IsBashGamestyle: bool = False
    IsCarGamestyle: bool = False
    IsScrambleGamestyle: bool = False
    Location: str = ""


@dataclass
class StoredValuesState:
    BossesReached: int = 0
    CharacterPlayers: CharacterPlayersState = field(default_factory=CharacterPlayersState)
    GameValues: GameValuesState = field(default_factory=GameValuesState)
    ItemsUsed: int = 0
    MinigameSelect: str = ""
    MinigamesWon: int = 0
    SpacesTraveled: int = 0
    StarCount: int = 0


@dataclass
class PlayerIdentificationState:
    AssignP1: str = "Human"
    AssignP2: str = "Computer"
    AssignP3: str = "Computer"
    AssignP4: str = "Computer"


class GlobalState:
    """Singleton-style container for GDevelop global variables."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.StoredValues = StoredValuesState()
        self.PlayerIdentification = PlayerIdentificationState()
        self.scramble_bosses_total: int = 3
        self.scramble_mg_shuffle: str = "structured"
        self.scramble_bosses_defeated: int = 0
        self.scramble_final_results: list[dict] = []
        self.scramble_result_timers: list[float] = []
        self.mg_1v3_solo_slot: int = 1
        self.mg_2v2_team_a: list[int] = [1, 2]


state = GlobalState()
