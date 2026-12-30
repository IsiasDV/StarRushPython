"""Exact asset paths matching the GDevelop StarRushProject archive + generated UI."""

WINDOW_WIDTH = 800
WINDOW_HEIGHT = 480
MAX_FPS = 60

# Fonts
FONT_PARTY_CONFETTI = "Localize/PartyConfettiRegular-eZOn3.ttf"
FONT_MOULDY_CHEESE = "Localize/MouldyCheeseRegular-WyMWG.ttf"

# Audio
MUSIC_GAME_START = "Audio/Music/GameStartAlt.ogg"
MUSIC_BOSS_BANJO = "Audio/Music/BossPhaseBanjoLoop.ogg"
MUSIC_EGG_JOKER = "Audio/Music/EggJoker.ogg"
MUSIC_SWIFT_ASCEND = "Audio/Music/SubwayChase.wav"
MUSIC_BOSS_STOMP = "Audio/Music/AnotherBattleWithMeAlternate.wav"
MUSIC_DESERT_DASH = "Audio/Music/GreedyEars.wav"
MUSIC_SCRAMBLE_ISLAND = "Audio/Music/World7Loop.wav"
MINIGAME_MUSIC_TRACKS = [MUSIC_GAME_START, MUSIC_BOSS_BANJO, MUSIC_EGG_JOKER]
SFX_TOAD_JUMP_1 = "Audio/SoundEffex/Toad/Jump.wav"
SFX_TOAD_JUMP_2 = "Audio/SoundEffex/Toad/Jump2.wav"
SFX_TOAD_JUMP_3 = "Audio/SoundEffex/Toad/Jump3.wav"
SFX_TOAD_JUMP_4 = "Audio/SoundEffex/Toad/Jump4.wav"
SFX_TOAD_FALL = "Audio/SoundEffex/Toad/Fall.wav"
SFX_TOAD_FALL_2 = "Audio/SoundEffex/Toad/Fall2.wav"
SFX_TOAD_NOOO = "Audio/SoundEffex/Toad/Nooo-Baaa.wav"
SFX_TOAD_LOSE_1 = "Audio/SoundEffex/Toad/Lose1.wav"
SFX_TOAD_LOSE_2 = "Audio/SoundEffex/Toad/Lose2.wav"
SFX_TOAD_LOSE_3 = "Audio/SoundEffex/Toad/Lose3.wav"
SFX_TOAD_LOSE_4 = "Audio/SoundEffex/Toad/Lose4.wav"
SFX_TOAD_HIT_1 = "Audio/SoundEffex/Toad/getHit1.wav"
SFX_TOAD_HIT_2 = "Audio/SoundEffex/Toad/getHit2.wav"
SFX_TOAD_SELECTED_1 = "Audio/SoundEffex/Toad/CharacterSelected1.wav"
SFX_TOAD_SELECTED_2 = "Audio/SoundEffex/Toad/CharacterSelected2.wav"
SFX_TOAD_SELECTED_3 = "Audio/SoundEffex/Toad/CharacterSelected3.wav"
SFX_TOAD_SELECTED_4 = "Audio/SoundEffex/Toad/CharacterSelected4.wav"
SFX_TOAD_WIN_1 = "Audio/SoundEffex/Toad/Win1.wav"
SFX_TOAD_WIN_2 = "Audio/SoundEffex/Toad/Win2.wav"
SFX_TOAD_WIN_3 = "Audio/SoundEffex/Toad/Win3.wav"
SFX_GAME_END = "Audio/SoundEffex/gameEnd.ogg"

SFX_TOAD_JUMP_POOL = [SFX_TOAD_JUMP_1, SFX_TOAD_JUMP_2, SFX_TOAD_JUMP_3, SFX_TOAD_JUMP_4]
SFX_TOAD_FALL_POOL = [SFX_TOAD_FALL, SFX_TOAD_FALL_2]
SFX_TOAD_LOSE_POOL = [SFX_TOAD_NOOO, SFX_TOAD_LOSE_1, SFX_TOAD_LOSE_2, SFX_TOAD_LOSE_3, SFX_TOAD_LOSE_4]
SFX_TOAD_HIT_POOL = [SFX_TOAD_HIT_1, SFX_TOAD_HIT_2]
SFX_TOAD_SELECTED_POOL = [SFX_TOAD_SELECTED_1, SFX_TOAD_SELECTED_2, SFX_TOAD_SELECTED_3, SFX_TOAD_SELECTED_4]
SFX_TOAD_WIN_POOL = [SFX_TOAD_WIN_1, SFX_TOAD_WIN_2, SFX_TOAD_WIN_3]

SFX_MEH_ATTACK = "Audio/SoundEffex/Meh/AggressionBehAttack.wav"
SFX_MEH_DIE = "Audio/SoundEffex/Meh/AggressionBehDie.wav"
SFX_MEH_JUMP = "Audio/SoundEffex/Meh/AggressionBehJump.wav"
SFX_MEH_SPAWN = "Audio/SoundEffex/Meh/AggressionBehSpawn.wav"
SFX_MEH_ATTACK_POOL = [SFX_MEH_ATTACK]
SFX_MEH_DIE_POOL = [SFX_MEH_DIE]
SFX_MEH_JUMP_POOL = [SFX_MEH_JUMP]
SFX_MEH_SPAWN_POOL = [SFX_MEH_SPAWN]

SFX_VOID_DOWN = "Audio/SoundEffex/Void/VoidDown2.wav"
SFX_VOID_ENTER = "Audio/SoundEffex/Void/VoidEnter1.wav"
SFX_VOID_JUMP = "Audio/SoundEffex/Void/VoidJump1.wav"
SFX_VOID_DOWN_POOL = [SFX_VOID_DOWN]
SFX_VOID_ENTER_POOL = [SFX_VOID_ENTER]
SFX_VOID_JUMP_POOL = [SFX_VOID_JUMP]


def get_char_sfx_pool(char_key: str, kind: str, fallback: list[str]) -> list[str]:
    """Return character-specific SFX pool when available (e.g. Meh, Void), else fallback."""
    low = str(char_key or "").lower()
    k = (kind or "").lower()
    if "meh" in low:
        if k in ("attack", "punch", "kick"):
            return SFX_MEH_ATTACK_POOL
        if k in ("die", "lose", "fall", "hit", "ko"):
            return SFX_MEH_DIE_POOL
        if k == "jump":
            return SFX_MEH_JUMP_POOL
        if k in ("spawn", "select", "selected", "win"):
            return SFX_MEH_SPAWN_POOL
    elif "void" in low:
        if k in ("die", "lose", "fall", "hit", "ko"):
            return SFX_VOID_DOWN_POOL
        if k == "jump":
            return SFX_VOID_JUMP_POOL
        if k in ("spawn", "select", "selected", "win", "attack", "punch", "kick"):
            return SFX_VOID_ENTER_POOL
    return fallback

# 2D UI Textures
TEX_LOGO_TITLE = "Texture/UI/LogoTitle.png"
TEX_VERSION = "Texture/UI/Version.png"
TEX_TITLE_BG_STRIPES = "Texture/UI/StarPatternBG.png"
TEX_TITLE_BG_STARS = "Texture/UI/StarPattern.png"
TEX_FADE_BLACK = "Texture/UI/ScreenFadeBlk.png"
TEX_FADE_WHITE = "Texture/UI/ScreenFadeWht.png"
TEX_RESULTS_BLUE_GRADIENT = "Texture/UI/ResultsBlueGradient.png"
TEX_SWIFT_ASCEND_SKY_GRADIENT = "Texture/UI/SwiftAscendSkyGradient.png"

# Generated matching Title & Settings UI
TEX_START_BUTTON = "Texture/UI/StartButtonUi.png"
TEX_MULTIPLAYER_BUTTON = "Texture/UI/MultiplayerButtonUi.png"
TEX_SETTINGS_BUTTON = "Texture/UI/SettingsButtonUi.png"
TEX_SETTINGS_PANEL = "Texture/UI/SettingsPanelUi.png"
TEX_REPLAY_BUTTON = "Texture/UI/ReplayButtonUi.png"
TEX_EXIT_BUTTON = "Texture/UI/ExitButtonUi.png"
TEX_RETURN_MG_SELECT_BUTTON = "Texture/UI/ReturnToMinigameSelectBtn.png"
TEX_NEXT_BUTTON = "Texture/UI/NextButtonUi.png"
TEX_BACK_BUTTON = "Texture/UI/BackButtonUi.png"
TEX_CONFIRM_BUTTON = "Texture/UI/ConfirmButtonUi.png"
TEX_LAVA_SKY_GRADIENT = "Texture/UI/LavaSkyGradient.png"
TEX_LAVA_SCROLL = "Texture/UI/LavaScroll.png"
TEX_FINISH_TEXT = "Texture/UI/gameFinishText.png"
TEX_FINISH_BONUS = {
    1: "Texture/UI/FinishBonusP1.png",
    2: "Texture/UI/FinishBonusP2.png",
    3: "Texture/UI/FinishBonusP3.png",
    4: "Texture/UI/FinishBonusP4.png",
}
TEX_LEADER_CROWN = "Texture/UI/LeadingPlayerIcon.png"
TEX_START_TEXT = "Texture/UI/gameStartText.png"

# Redesigned Multiplayer Menu glossy UI elements
TEX_MP_CREATE_BTN = "Texture/UI/MpCreateRoomBtn.png"
TEX_MP_JOIN_CODE_BTN = "Texture/UI/MpJoinCodeBtn.png"
TEX_MP_REFRESH_BTN = "Texture/UI/MpRefreshBtn.png"
TEX_MP_JOIN_ROW_BTN = "Texture/UI/MpJoinRowBtn.png"
TEX_MP_BROWSER_PANEL = "Texture/UI/MpBrowserPanel.png"
TEX_MP_ROW_CARD = "Texture/UI/MpRowCard.png"
TEX_MP_CODE_BOX = "Texture/UI/MpCodeBox.png"
TEX_MP_SLOT_CARD = "Texture/UI/MpSlotCard.png"
TEX_MP_CODE_BADGE = "Texture/UI/MpCodeBadge.png"
TEX_MP_EXIT_LOBBY_BTN = "Texture/UI/MpExitLobbyBtn.png"

# Musical Chairs Minigame NPC Sign Textures
TEX_SIGN_WAITING = "Texture/UI/SignWaiting.png"
TEX_SIGN_COLORS = {
    "Red": "Texture/UI/SignRed.png",
    "Blue": "Texture/UI/SignBlue.png",
    "Green": "Texture/UI/SignGreen.png",
    "Yellow": "Texture/UI/SignYellow.png",
}

TEX_MAP_SCRAMBLE_ISLAND = "Texture/UI/ScrambleIslandThumbnail.png"
TEX_ACTION_GAME_BOX = "Texture/UI/ActionMiniGameUi.png"
TEX_RANDOM_GAME_BOX = "Texture/UI/RandomMiniGameUi.png"
TEX_STAR_RUSH_GAME_BOX = "Texture/UI/StarRushMiniGameUi.png"

TEX_CHAR_PICK = {
    "ToadR": "Texture/UI/RedToadCharPick.png",
    "ToadB": "Texture/UI/BlueToadCharPick.png",
    "ToadG": "Texture/UI/GreenToadCharPick.png",
    "ToadY": "Texture/UI/YellowToadCharPick.png",
    "VoidClassic": "Texture/UI/VoidClassicCharPick.png",
    "Meh": "Texture/UI/MehCharPick.png",
}

CHAR_BORDER_COLORS = {
    "ToadR": (255, 84, 84),
    "ToadB": (84, 112, 255),
    "ToadG": (78, 212, 47),
    "ToadY": (224, 241, 34),
    "VoidClassic": (176, 68, 198),
    "Meh": (238, 198, 132),
}

TEX_SELECT_BORDER = "Texture/UI/BorderButtonUi.png"
TEX_MINIGAME_CHANCE = "Texture/UI/ChanceTestMiniDemo.png"
TEX_MINIGAME_LOCKED = "Texture/UI/LockedMiniDemo.png"
TEX_MG_BOSS_STOMP = "Texture/UI/BossStompThumbnail.png"
TEX_MG_SWIFT_ASCEND = "Texture/UI/SwiftAscendThumbnail.png"

TEX_PLACEHOLDER = "Texture/0_TexPlaceholder.png"
TEX_CAMERA = "Texture/0_TexCamera.png"

# 3D Models
MODEL_LOBBY = "Models/LocationMap/LobbySelectTest.glb"
MODEL_LOBBY_SKYBOX = "Models/LocationMap/BgSkySummerSun.glb"
MODEL_SCRAMBLE_SKYBOX = "Models/Scramble/ScrambleSkybox.glb"
MODEL_LOBBY_MINIGAME_PREVIEW = "Models/LocationMap/MinigameSelectionLobby.glb"
MODEL_LOBBY_SCRAMBLE_PREVIEW = "Models/LocationMap/ScrabledSelectionLobby.glb"
MODEL_SCRAMBLE_MAP_TEST = "Models/ScrambleMapTest.glb"
MODEL_SCRAMBLE_SPACE_BLANK = "Models/Scramble/BlankNoSpace.glb"
MODEL_SCRAMBLE_SPACE_ITEM = "Models/Scramble/QuestionItemSpace.glb"
MODEL_SCRAMBLE_SPACE_SHOP = "Models/Scramble/ShopBuySpace.glb"
MODEL_SCRAMBLE_PODIUM = "Models/Scramble/AbDestination.glb"
MODEL_SWIFT_ASCEND_MAP = "Models/SwiftAscend/JumpRaceMap.glb"
MODEL_SWIFT_ASCEND_PODIUM = "Models/SwiftAscend/Podium.glb"
MODEL_SWIFT_ASCEND_SPIKE = "Models/SwiftAscend/SpikeHazard.glb"
MODEL_BOSS_STOMP_MAP = "Models/BossStomp/BossGameMapStomp.glb"
MODEL_DESERT_RUINS = "Models/DesertRuins/SmallMap_DesertRuins.glb"
MODEL_SNOMBA = "Models/BossStomp/Snomba.glb"
MODEL_SCRAMBLE_COIN = "Models/Scramble/Coin.glb"
MODEL_SCRAMBLE_COIN_RED = "Models/Scramble/CoinRed.glb"
TEX_SCRAMBLE_BOSS_PANEL = "Texture/Scramble/BossPanelSpace.png"
TEX_SCRAMBLE_BLANK_PANEL = "Texture/Scramble/BlankBasePanel.png"
TEX_BLOB_SHADOW = "Texture/Scramble/BlobShadow.png"
TEX_SCRAMBLE_WATER = "Texture/Scramble/AnimeWaterScroll.png"
TEX_SCRAMBLE_WATER_FOG = "Texture/UI/ScrambleWaterFog.png"
TEX_SCRAMBLE_PLAYER_HUD = "Texture/Scramble/PlayerScrambleHud.png"
TEX_SCRAMBLE_TEXTBOX = "Texture/Scramble/Textbox.png"
TEX_SCRAMBLE_ROLL_BTN = "Texture/Scramble/ScrambleRollBtn.png"
TEX_SCRAMBLE_ITEM_BTN = "Texture/Scramble/ScrambleItemBtn.png"
TEX_DIE_FACES = [f"Texture/Scramble/DieFace{i}.png" for i in range(1, 7)]
TEX_BEH_DIE_FACES = [f"Texture/Scramble/BehDieFace{i}.png" for i in range(1, 7)]
TEX_BASE_TOAD_DIE_FACES = [f"Texture/Scramble/BaseToadDieFace{i}.png" for i in range(1, 7)]
TEX_ALLY_DIE_FACES = [f"Texture/Scramble/AllyDieFace{i}.png" for i in (1, 2)]

MODEL_DICE = "Models/DiceBlock/KinopioDice.glb"

MODEL_CHARACTERS = {
    "BaseToad": "Models/Characters/Toad/ToadBase.glb",
    "RedToad": "Models/Characters/RD_Toad/ToadRed.glb",
    "BlueToad": "Models/Characters/BL_Toad/ToadBlue.glb",
    "GreenToad": "Models/Characters/GN_Toad/ToadGreen.glb",
    "YellowToad": "Models/Characters/YL_Toad/ToadYellow.glb",
    "VoidClassic": "Models/Characters/VoidClassic/VoidClassic.glb",
    "Meh": "Models/Characters/Meh/Meh.glb",
}

# Pre-baked Meh morph variants for guaranteed cross-platform win/lose poses
MODEL_MEH_WIN = "Models/Characters/Meh/MehWin.glb"
MODEL_MEH_LOSE = "Models/Characters/Meh/MehLose.glb"

# NPC referee model (BEH.glb)
MODEL_NPC_REFEREE = "Models/Characters/BEH/BEH.glb"

MODEL_TEST_SCRAMBLE_MAP = "Models/TestMapTest.glb"
MODEL_WATER_DEMO = "Models/AnimeWaterTest.glb"

MODEL_MUSHROOM_R = "Models/RedMushrooomPlatform.glb"
MODEL_MUSHROOM_G = "Models/GreenMushrooomPlatform.glb"
MODEL_MUSHROOM_B = "Models/BlueMushrooomPlatform.glb"
MODEL_MUSHROOM_Y = "Models/YellowMushrooomPlatform.glb"
MODEL_CHECKERED_BOARD = "Models/CheckeredDemoBoard.glb"
MODEL_LAVA_KILL = "Models/LavaAnimeWaveKill.glb"
MODEL_HEAT_GUESS_MAP = "Models/HeatGuessMap.glb"
MODEL_FIRE_FENCE = "Models/FireFence.glb"
MODEL_PANEL_FENCE = "Models/PanelFence.glb"
MODEL_SIGNPOST = "Models/Signpost.glb"
MODEL_WALL_BOWSER = "Models/WallKoopaBrickCastle.glb"
MODEL_WALL_DESERT = "Models/WallBrickAncient.glb"
MODEL_WALL_NIGHT = "Models/WallBrickDark.glb"
MODEL_HEART_CONTAIN = "Models/DesertRuins/HeartContain.glb"

SFX_RESULTS_CHIME = "Audio/SoundEffex/ADMinigameEndChime.wav"
SFX_SNOMBA_ATTACK = "Audio/SoundEffex/Snomba/SneakBehAttacking.wav"
SFX_SNOMBA_HURT = "Audio/SoundEffex/Snomba/SneakBehHurt.wav"
SFX_SNOMBA_DEATH = "Audio/SoundEffex/Snomba/SneakBehDeathSound.wav"
SFX_SNOMBA_MINI_ATTACK = "Audio/SoundEffex/Snomba/SneakBehAttackingMini.wav"
SFX_SNOMBA_MINI_HURT = "Audio/SoundEffex/Snomba/SneakBehHurtMini.wav"
SFX_SNOMBA_MINI_DEATH = "Audio/SoundEffex/Snomba/SneakBehDeathSoundMini.wav"
MODEL_EERIE_HALLWAY = "Models/SilenceBehStreet/EerieHallway.glb"
SFX_BEH_DEHD = "Audio/SoundEffex/Beh/BehDehd.wav"
SFX_BEH_INTRO = "Audio/SoundEffex/Beh/BehIntro.wav"
SFX_BEH_KILLED = "Audio/SoundEffex/Beh/BehKilled.wav"
SFX_BEH_LAUGH = "Audio/SoundEffex/Beh/BehLaugh.wav"
MUSIC_SILENCE_BEH_STREET = "Audio/Music/SuperMarioDreamsBossOneLoop.wav"
MUSIC_MENU_LOBBY = "Audio/Music/SubaquaticAredome.wav"
MUSIC_HCS_HIDE = "Audio/Music/HitChaseRiff.wav"
MUSIC_HCS_SEEK = "Audio/Music/CabinCountryTune.wav"

# Announcer Party Voice Lines (44.1 kHz, 16-bit stereo PCM WAV)
VO_AP_START = "Audio/Voice/AnnounceParty-Start.wav"
VO_AP_FINISH = "Audio/Voice/AnnounceParty-Finish.wav"
VO_AP_WINNER = "Audio/Voice/AnnounceParty-Winner.wav"
VO_AP_NAME_P: dict[int, str] = {
    1: "Audio/Voice/AnnounceParty-NameP1.wav",
    2: "Audio/Voice/AnnounceParty-NameP2.wav",
    3: "Audio/Voice/AnnounceParty-NameP3.wav",
    4: "Audio/Voice/AnnounceParty-NameP4.wav",
}

# Pre-Minigame Rules & Controls Menu graphics
TEX_PREMG_BG = "Texture/UI/PreMinigameMenu_Background.png"
TEX_PREMG_CONTROLS = "Texture/UI/PreMinigameMenu_Controls.png"
TEX_PREMG_RULES = "Texture/UI/PreMinigameMenu_Rules.png"
TEX_PREMG_START_BTN = "Texture/UI/PreMinigameMenu_StartBtn.png"
