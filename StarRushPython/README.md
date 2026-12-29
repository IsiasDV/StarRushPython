# Project Cubed Party (Python Remake)

A faithful Python (**Ursina + panda3d-gltf**) remake of the GDevelop project `Party Project Cubed.json` (`StarRushProject.zip`), including all original 3D models (`.glb`), UI textures (`.png`), fonts (`.ttf`), and audio (`.wav`, `.ogg`).

## Setup & Run

```bash
pip install -r requirements.txt
python main.py
```

## Controls

| Action | Gamepad (P1) | Keyboard / Mouse Fallback |
| --- | --- | --- |
| Confirm / A Button | `A` (Button 0) | `Enter` or `Space` |
| Lobby Move Left / Right | Left Stick Left / Right | `A`/`D` or `Left`/`Right` Arrow |
| Select Character / Minigame | — | Mouse hover + Left Click |
| Hide Debug Markers | Left Stick Click | `F1` or `Q` |
| Show Debug Markers / Roster | Right Stick Click | `F2` or `E` |

## GDevelop → Python Structure Map

| GDevelop Item | Python File |
| --- | --- |
| Global Variables (`StoredValues`, `PlayerIdentification`) | `state.py` |
| TweenBehavior & Easing Curves | `tweens.py` |
| Gamepads Extension | `input_handler.py` |
| Coordinate Conversion (800×480 UI & Z-up 3D) | `coords.py` |
| External Layouts (`TitleLobbyLayout`, `CharacterSelectMenu`, `ScrambleMap01`, `ChancePointsMinigameTest`, `MinigameMenu`) | `data/layouts.py` |
| External Event: `CharacterInstruction` | `external_events/character_instruction.py` |
| External Event: `DiceRolling` (empty placeholder) | `external_events/dice_rolling.py` |
| Layout: `TitletoGame` | `scenes/title_to_game.py` |
| Layout: `MenuSelect2D` | `scenes/menu_select_2d.py` |
| Layout: `ScrambledGames` | `scenes/scrambled_games.py` |
| Layout: `LinearGames` (empty placeholder) | `scenes/linear_games.py` |
| Layout: `MiniGames` | `scenes/mini_games.py` |

## Preserved Original Prototype Quirks

Because this recreates the project as-is for future iteration:
- **`DebugNoCharSet` (`external_events/character_instruction.py`)**: All four human-player fallback branches write to `CharacterP1`, matching the original GDevelop event sheet.
- **Minigame Lock Rule (`scenes/menu_select_2d.py`)**: Any minigame whose `GameID` contains `"0"` displays `LockedMiniDemo.png`; only `"You win some.."` is unlocked and launches `TestPointsGame01` (`ChancePointsMinigameTest`).
- **Placeholder Scenes/Events**: `LinearGames` and `DiceRolling` are empty stubs ready to expand, and `ScrambledGames` contains the `EventInstruction` / `GameRanking` structures and `ScrambleMap01` layout.
