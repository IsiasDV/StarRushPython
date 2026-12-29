"""Reusable, multiplayer-synced minigame templates for Star Rush Python."""

from scenes.minigame_templates.base_template import BaseMinigameTemplate, TemplateRacer
from scenes.minigame_templates.collection_template import CollectibleItem, CollectionTemplate
from scenes.minigame_templates.elimination_template import EliminationTemplate
from scenes.minigame_templates.race_template import RaceTemplate

__all__ = [
    "BaseMinigameTemplate",
    "TemplateRacer",
    "EliminationTemplate",
    "RaceTemplate",
    "CollectionTemplate",
    "CollectibleItem",
]
