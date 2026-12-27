r"""The Elder Scrolls III: Morrowind GOTY Edition (Steam AppID 22320) dual-engine adapter.

Supports BOTH:
  1. Vanilla Steam Morrowind.exe / MGE XE / MWSE (.ess saves)
  2. OpenMW (.omwsave saves, format versions 0.39 - 0.50+)

Tracking architecture:
  - ALL 50 achievements pop LIVE mid-gameplay with ZERO manual setup:
      * Unmodded Vanilla Steam Morrowind.exe (1.6.1820): strictly read-only
        ReadProcessMemory poller (0x0410) reading verified MWSE/MWSE static
        1.6.1820 structs (level, 27 skills, factions, globals, journal quests,
        kills, inventory, cell, boots, Icarian Jump effect, falling/jumping).
      * OpenMW 0.48+ / 0.49+ / 0.50+ & MWSE 2.1+: zero-touch auto-deployed
        strictly read-only Lua telemetry bridges emitting [LA_EVENT] JSON lines
        for all 50 achievements.
      * Retroactive & Fallback: pure read-only .ess & .omwsave save-file parser
        plus save-diff tracker for instant unlocks on existing playthroughs.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path
from typing import Any

from .base import GameAdapter

APPID = 22320

SILT_STRIDER_PORTS: tuple[str, ...] = (
    "ald'ruhn",
    "balmora",
    "gnisis",
    "khuul",
    "maar gan",
    "molag mar",
    "seyda neen",
    "suran",
    "vivec",
)

CLIFF_RACER_IDS: tuple[str, ...] = (
    "cliff racer",
    "cliff racer_blighted",
    "cliff racer_diseased",
)

ACHIEVEMENTS_SPEC: list[dict[str, Any]] = json.loads(r"""[
  {
    "slug": "on-caiuss-business",
    "title": "On Caius's Business",
    "description": "Join the Blades",
    "points": 10,
    "category": "Factions",
    "order": 0,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "blades",
      "min_rank": 0
    }
  },
  {
    "slug": "guild-oath",
    "title": "Guild Oath",
    "description": "Join the Fighters Guild",
    "points": 10,
    "category": "Factions",
    "order": 1,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "fighters guild",
      "min_rank": 0
    }
  },
  {
    "slug": "apprentice-of-the-arcane",
    "title": "Apprentice of the Arcane",
    "description": "Join the Mages Guild",
    "points": 10,
    "category": "Factions",
    "order": 2,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "mages guild",
      "min_rank": 0
    }
  },
  {
    "slug": "a-thiefs-welcome",
    "title": "A Thief's Welcome",
    "description": "Join the Thieves Guild",
    "points": 10,
    "category": "Factions",
    "order": 3,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "thieves guild",
      "min_rank": 0
    }
  },
  {
    "slug": "seal-of-mephala",
    "title": "Seal of Mephala",
    "description": "Join the Morag Tong",
    "points": 10,
    "category": "Factions",
    "order": 4,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "morag tong",
      "min_rank": 0
    }
  },
  {
    "slug": "cult-oath",
    "title": "Cult Oath",
    "description": "Join the Imperial Cult",
    "points": 10,
    "category": "Factions",
    "order": 5,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "imperial cult",
      "min_rank": 0
    }
  },
  {
    "slug": "sworn-to-a-house",
    "title": "Sworn to a House",
    "description": "Join House Hlaalu, House Redoran or House Telvanni",
    "points": 15,
    "category": "Factions",
    "order": 6,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "any_faction_joined",
      "factions": [
        "hlaalu",
        "redoran",
        "telvanni"
      ],
      "min_rank": 0
    }
  },
  {
    "slug": "outlander-no-more",
    "title": "Outlander No More",
    "description": "Reach level 10",
    "points": 15,
    "category": "Progression",
    "order": 7,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "level_gte",
      "level": 10
    }
  },
  {
    "slug": "champion-of-vvardenfell",
    "title": "Champion of Vvardenfell",
    "description": "Reach level 25",
    "points": 20,
    "category": "Progression",
    "order": 8,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "level_gte",
      "level": 25
    }
  },
  {
    "slug": "caravan-circuit",
    "title": "Caravan Circuit",
    "description": "Use a silt strider at all nine ports in Vvardenfell",
    "points": 15,
    "category": "Exploration",
    "order": 9,
    "hidden": false,
    "tracking_mode": "live_or_save_diff",
    "rule": {
      "type": "live_event_or_save_diff",
      "event_id": "caravan_circuit",
      "ports": [
        "ald'ruhn",
        "balmora",
        "gnisis",
        "khuul",
        "maar gan",
        "molag mar",
        "seyda neen",
        "suran",
        "vivec"
      ]
    }
  },
  {
    "slug": "north-of-khuul",
    "title": "North of Khuul",
    "description": "Travel to Solstheim from Khuul",
    "points": 15,
    "category": "Expansions",
    "order": 10,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "solstheim_visited",
      "cell_prefix": "solstheim",
      "ext_x_range": [
        -27,
        -15
      ],
      "ext_y_range": [
        15,
        28
      ]
    }
  },
  {
    "slug": "ashkhan-of-deeds",
    "title": "Ashkhan of Deeds",
    "description": "Reach level 50",
    "points": 15,
    "category": "Progression",
    "order": 11,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "level_gte",
      "level": 50
    }
  },
  {
    "slug": "propylon-scholar",
    "title": "Propylon Scholar",
    "description": "Collect all 10 propylon indices",
    "points": 10,
    "category": "Exploration",
    "order": 12,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "inventory_all_or_any",
      "all_items": [
        "index_andra",
        "index_beran",
        "index_falas",
        "index_falen",
        "index_hlor",
        "index_indo",
        "index_maran",
        "index_roth",
        "index_telas",
        "index_valen"
      ],
      "alt_items": [
        "index_master"
      ]
    }
  },
  {
    "slug": "mastery-of-the-craft",
    "title": "Mastery of the Craft",
    "description": "Raise any skill to 100",
    "points": 10,
    "category": "Mastery",
    "order": 13,
    "hidden": false,
    "tracking_mode": "save",
    "rule": {
      "type": "max_skill_gte",
      "value": 100
    }
  },
  {
    "slug": "feathers-in-the-ash",
    "title": "Feathers in the Ash",
    "description": "Kill 10 Cliff Racers within five minutes",
    "points": 10,
    "category": "Combat",
    "order": 14,
    "hidden": false,
    "tracking_mode": "live_or_save_diff",
    "rule": {
      "type": "kill_window_or_live",
      "event_id": "feathers_in_the_ash",
      "actor_ids": [
        "cliff racer",
        "cliff racer_blighted",
        "cliff racer_diseased"
      ],
      "count": 10,
      "window_seconds": 300
    }
  },
  {
    "slug": "wizardfall",
    "title": "Wizardfall",
    "description": "Use a Scroll of Icarian Flight and survive the landing",
    "points": 10,
    "category": "Challenges",
    "order": 15,
    "hidden": false,
    "tracking_mode": "live_or_save_diff",
    "rule": {
      "type": "live_event_or_save_diff",
      "event_id": "wizardfall",
      "item_id": "sc_icarianflight"
    }
  },
  {
    "slug": "blind-courier",
    "title": "Blind Courier",
    "description": "Travel on foot from Caldera to Ald'ruhn without fast travel while wearing the Boots of Blinding Speed",
    "points": 10,
    "category": "Challenges",
    "order": 16,
    "hidden": false,
    "tracking_mode": "live_or_save_diff",
    "rule": {
      "type": "live_event_or_save_diff",
      "event_id": "blind_courier",
      "item_id": "boots of blinding speed[unique]",
      "origin_cell": "caldera",
      "dest_cell": "ald'ruhn"
    }
  },
  {
    "slug": "sleepers-awake",
    "title": "Sleepers Awake",
    "description": "Discover any Sixth House base",
    "points": 15,
    "category": "Exploration",
    "order": 17,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "any_cell_prefix_or_quest",
      "cell_prefixes": [
        "dagoth ur",
        "endusal",
        "kogoruhn",
        "mamaea",
        "odrosal",
        "tureynulal",
        "vemynal",
        "abinabi",
        "ainab",
        "assemanu",
        "bensamsi",
        "falasmaryon",
        "hassour",
        "ilunibi",
        "maran-adon",
        "missamsi",
        "piran",
        "rissun",
        "salmantu",
        "sanit",
        "sennananit",
        "sharapli",
        "subdun",
        "telasero",
        "yakin"
      ],
      "alt_quests": [
        {
          "quest": "a2_2_6thhouse",
          "min_stage": 50
        }
      ]
    }
  },
  {
    "slug": "cure-beyond-cure",
    "title": "Cure Beyond Cure",
    "description": "Receive the Corprus Cure",
    "points": 25,
    "category": "Progression",
    "order": 18,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "a2_3_corpruscure",
      "min_stage": 50
    }
  },
  {
    "slug": "path-of-the-incarnate",
    "title": "Path of the Incarnate",
    "description": "Complete the Path of the Incarnate",
    "points": 20,
    "category": "Progression",
    "order": 19,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "a2_6_incarnate",
      "min_stage": 50
    }
  },
  {
    "slug": "counsel-of-the-great-houses",
    "title": "Counsel of the Great Houses",
    "description": "Become Hortator of House Hlaalu, House Redoran and House Telvanni",
    "points": 25,
    "category": "Progression",
    "order": 20,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_or_all_quests",
      "any_quest": [
        {
          "quest": "b8_all_hortator",
          "min_stage": 50
        }
      ],
      "all_quests": [
        {
          "quest": "b5_redoranhort",
          "min_stage": 50
        },
        {
          "quest": "b6_hlaaluhort",
          "min_stage": 50
        },
        {
          "quest": "b7_telvannihort",
          "min_stage": 50
        }
      ]
    }
  },
  {
    "slug": "voice-of-the-ashkhan",
    "title": "Voice of the Ashkhan",
    "description": "Be named Nerevarine by all four Ashlander tribes",
    "points": 25,
    "category": "Progression",
    "order": 21,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_or_all_quests",
      "any_quest": [
        {
          "quest": "b8_all_nerevarine",
          "min_stage": 50
        }
      ],
      "all_quests": [
        {
          "quest": "b1_unifyurshilaku",
          "min_stage": 50
        },
        {
          "quest": "b2_ahemmusasafe",
          "min_stage": 50
        },
        {
          "quest": "b3_zainabbride",
          "min_stage": 50
        },
        {
          "quest": "b4_killwarlovers",
          "min_stage": 55
        }
      ]
    }
  },
  {
    "slug": "the-warrior-poet",
    "title": "The Warrior-Poet",
    "description": "Meet Vivec and receive Wraithguard",
    "points": 25,
    "category": "Progression",
    "order": 22,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "b8_meetvivec",
      "min_stage": 50
    }
  },
  {
    "slug": "clean-hands",
    "title": "Clean Hands",
    "description": "Complete \"Remove Sjoring's Supporters\" for Percius Mercius",
    "points": 20,
    "category": "Factions",
    "order": 23,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "fg_killcronies",
      "min_stage": 100
    }
  },
  {
    "slug": "master-of-the-fighters",
    "title": "Master of the Fighters",
    "description": "Become Master of the Fighters Guild",
    "points": 20,
    "category": "Factions",
    "order": 24,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "fighters guild",
      "min_rank": 9
    }
  },
  {
    "slug": "telvanni-counterplot",
    "title": "Telvanni Counterplot",
    "description": "Expose the Telvanni spy within the Mages Guild",
    "points": 20,
    "category": "Factions",
    "order": 25,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "mg_spycatch",
      "min_stage": 100
    }
  },
  {
    "slug": "trebonius-deposed",
    "title": "Trebonius Deposed",
    "description": "Become Arch-Mage of the Mages Guild",
    "points": 20,
    "category": "Factions",
    "order": 26,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "mages guild",
      "min_rank": 9
    }
  },
  {
    "slug": "bal-molagmers-charge",
    "title": "Bal Molagmer's Charge",
    "description": "Complete your first Bal Molagmer duty",
    "points": 15,
    "category": "Factions",
    "order": 27,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "any_quest_stage_gte",
      "quests": [
        {
          "quest": "tg_ss_generosity1",
          "min_stage": 100
        },
        {
          "quest": "tg_ss_generosity2",
          "min_stage": 100
        },
        {
          "quest": "tg_ss_yngling",
          "min_stage": 100
        },
        {
          "quest": "tg_ss_churchpolice",
          "min_stage": 100
        },
        {
          "quest": "tg_ss_greed",
          "min_stage": 100
        },
        {
          "quest": "tg_ss_enamor",
          "min_stage": 100
        },
        {
          "quest": "tg_ss_plutocrats",
          "min_stage": 100
        }
      ]
    }
  },
  {
    "slug": "king-of-the-thieves",
    "title": "King of the Thieves",
    "description": "Become Master Thief of the Thieves Guild",
    "points": 20,
    "category": "Factions",
    "order": 28,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "thieves guild",
      "min_rank": 9
    }
  },
  {
    "slug": "threads-of-the-webspinner",
    "title": "Threads of the Webspinner",
    "description": "Give Eno Hlaalu all 26 Sanguine items",
    "points": 20,
    "category": "Factions",
    "order": 29,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "all_quests_stage_gte",
      "quests": [
        {
          "quest": "mt_s_red",
          "min_stage": 100
        },
        {
          "quest": "mt_s_green",
          "min_stage": 100
        },
        {
          "quest": "mt_s_denial",
          "min_stage": 100
        },
        {
          "quest": "mt_s_golden",
          "min_stage": 100
        },
        {
          "quest": "mt_s_hewing",
          "min_stage": 100
        },
        {
          "quest": "mt_s_silver",
          "min_stage": 100
        },
        {
          "quest": "mt_s_unseen",
          "min_stage": 100
        },
        {
          "quest": "mt_s_leaping",
          "min_stage": 100
        },
        {
          "quest": "mt_s_smiting",
          "min_stage": 100
        },
        {
          "quest": "mt_s_impaling",
          "min_stage": 100
        },
        {
          "quest": "mt_s_stalking",
          "min_stage": 100
        },
        {
          "quest": "mt_s_hornyfist",
          "min_stage": 100
        },
        {
          "quest": "mt_s_deepbiting",
          "min_stage": 100
        },
        {
          "quest": "mt_s_glibspeech",
          "min_stage": 100
        },
        {
          "quest": "mt_s_sureflight",
          "min_stage": 100
        },
        {
          "quest": "mt_s_swiftblade",
          "min_stage": 100
        },
        {
          "quest": "mt_s_nimblearmor",
          "min_stage": 100
        },
        {
          "quest": "mt_s_safekeeping",
          "min_stage": 100
        },
        {
          "quest": "mt_s_stolidarmor",
          "min_stage": 100
        },
        {
          "quest": "mt_s_fluidevasion",
          "min_stage": 100
        },
        {
          "quest": "mt_s_martialcraft",
          "min_stage": 100
        },
        {
          "quest": "mt_s_transcendent",
          "min_stage": 100
        },
        {
          "quest": "mt_s_balancedarmor",
          "min_stage": 100
        },
        {
          "quest": "mt_s_transfiguring",
          "min_stage": 100
        },
        {
          "quest": "mt_s_fleetness",
          "min_stage": 100
        },
        {
          "quest": "mt_s_sublime",
          "min_stage": 100
        }
      ]
    }
  },
  {
    "slug": "mephalas-final-word",
    "title": "Mephala's Final Word",
    "description": "Complete the Morag Tong Grandmaster writs",
    "points": 20,
    "category": "Factions",
    "order": 30,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "all_quests_stage_gte",
      "quests": [
        {
          "quest": "mt_writvarro",
          "min_stage": 100
        },
        {
          "quest": "mt_writbaladas",
          "min_stage": 100
        },
        {
          "quest": "mt_writbero",
          "min_stage": 100
        },
        {
          "quest": "mt_writtherana",
          "min_stage": 100
        }
      ]
    }
  },
  {
    "slug": "apostles-gift",
    "title": "Apostle's Gift",
    "description": "Earn the Boots of the Apostle from the Imperial Cult",
    "points": 15,
    "category": "Factions",
    "order": 31,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "ic26_amanin",
      "min_stage": 50
    }
  },
  {
    "slug": "seven-graces",
    "title": "Seven Graces",
    "description": "Complete the Seven Graces Pilgrimage",
    "points": 20,
    "category": "Factions",
    "order": 32,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "tt_sevengraces",
      "min_stage": 100
    }
  },
  {
    "slug": "hearth-and-hall",
    "title": "Hearth and Hall",
    "description": "Build your Great House stronghold to its final stage",
    "points": 20,
    "category": "Factions",
    "order": 33,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "global_or_any_quest",
      "global": "stronghold",
      "min_value": 6,
      "quests": [
        {
          "quest": "hr_stronghold",
          "min_stage": 300
        },
        {
          "quest": "hh_stronghold",
          "min_stage": 300
        },
        {
          "quest": "ht_stronghold",
          "min_stage": 300
        }
      ]
    }
  },
  {
    "slug": "talos-conspiracy",
    "title": "Talos Conspiracy",
    "description": "Uncover the Talos Cult Conspiracy in the Imperial Legion",
    "points": 20,
    "category": "Factions",
    "order": 34,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "il_talostreason",
      "min_stage": 100
    }
  },
  {
    "slug": "lords-mail",
    "title": "Lord's Mail",
    "description": "Earn the Lord's Mail from the Imperial Legion",
    "points": 20,
    "category": "Factions",
    "order": 35,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "il_grandmaster",
      "min_stage": 100
    }
  },
  {
    "slug": "blood-of-the-clan",
    "title": "Blood of the Clan",
    "description": "Become a vampire of one of Vvardenfell's three clans",
    "points": 15,
    "category": "Exploration",
    "order": 36,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "any_global_gte",
      "globals": [
        {
          "name": "pcvampire",
          "min_value": 1
        },
        {
          "name": "vampclan",
          "min_value": 1
        }
      ]
    }
  },
  {
    "slug": "midnight-in-mournhold",
    "title": "Midnight in Mournhold",
    "description": "Reach Mournhold after the Dark Brotherhood attack",
    "points": 20,
    "category": "Expansions",
    "order": 37,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "any_cell_prefix_or_quest",
      "cell_prefixes": [
        "mournhold"
      ],
      "alt_quests": [
        {
          "quest": "tr_dbattack",
          "min_stage": 60
        }
      ]
    }
  },
  {
    "slug": "clockwork-witness",
    "title": "Clockwork Witness",
    "description": "Find Sotha Sil's corpse in the Clockwork City",
    "points": 20,
    "category": "Expansions",
    "order": 38,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "tr_sothasil",
      "min_stage": 50
    }
  },
  {
    "slug": "moonlit-curse",
    "title": "Moonlit Curse",
    "description": "Become a werewolf on Solstheim",
    "points": 20,
    "category": "Expansions",
    "order": 39,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "global_or_any_quest",
      "global": "pcwerewolf",
      "min_value": 1,
      "quests": [
        {
          "quest": "bm_lycanthropy",
          "min_stage": 10
        }
      ]
    }
  },
  {
    "slug": "factors-fortune",
    "title": "Factor's Fortune",
    "description": "Become Factor of the East Empire Company in Raven Rock",
    "points": 20,
    "category": "Expansions",
    "order": 40,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_joined",
      "faction": "east empire company",
      "min_rank": 8
    }
  },
  {
    "slug": "fire-on-red-mountain",
    "title": "Fire on Red Mountain",
    "description": "Defeat Dagoth Ur and destroy the Heart of Lorkhan",
    "points": 90,
    "category": "Progression",
    "order": 41,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "c3_destroydagoth",
      "min_stage": 20
    }
  },
  {
    "slug": "temple-patriarch",
    "title": "Temple Patriarch",
    "description": "Complete the Tribunal Temple questline",
    "points": 30,
    "category": "Factions",
    "order": 42,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "faction_or_quest",
      "faction": "temple",
      "min_rank": 9,
      "quest": "tt_assarnibibi",
      "min_stage": 110
    }
  },
  {
    "slug": "council-ascendant",
    "title": "Council Ascendant",
    "description": "Become the head of your Great House",
    "points": 30,
    "category": "Factions",
    "order": 43,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "any_faction_joined",
      "factions": [
        "hlaalu",
        "redoran",
        "telvanni"
      ],
      "min_rank": 9
    }
  },
  {
    "slug": "favors-of-oblivion",
    "title": "Favors of Oblivion",
    "description": "Complete all seven Daedric shrine quests in Vvardenfell",
    "points": 30,
    "category": "Daedric",
    "order": 44,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "all_quests_stage_gte",
      "quests": [
        {
          "quest": "da_azura",
          "min_stage": 30
        },
        {
          "quest": "da_boethiah",
          "min_stage": 70
        },
        {
          "quest": "da_malacath",
          "min_stage": 70
        },
        {
          "quest": "da_mehrunes",
          "min_stage": 40
        },
        {
          "quest": "da_mephala",
          "min_stage": 60
        },
        {
          "quest": "da_molagbal",
          "min_stage": 30
        },
        {
          "quest": "da_sheogorath",
          "min_stage": 70
        }
      ]
    }
  },
  {
    "slug": "tribunals-end",
    "title": "Tribunal's End",
    "description": "Defeat Almalexia and complete the Tribunal main quest",
    "points": 50,
    "category": "Expansions",
    "order": 45,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "tr_sothasil",
      "min_stage": 100
    }
  },
  {
    "slug": "hircines-game",
    "title": "Hircine's Game",
    "description": "Complete the Bloodmoon main quest",
    "points": 50,
    "category": "Expansions",
    "order": 46,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "quest_stage_gte",
      "quest": "bm_wildhunt",
      "min_stage": 100
    }
  },
  {
    "slug": "king-of-castle-karstaag",
    "title": "King of Castle Karstaag",
    "description": "Defeat Karstaag",
    "points": 15,
    "category": "Expansions",
    "order": 47,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "kill_gte",
      "actor_ids": [
        "bm_frost_giant"
      ],
      "min_count": 1
    }
  },
  {
    "slug": "gold-no-shelter",
    "title": "Gold No Shelter",
    "description": "Defeat Gaenor",
    "points": 10,
    "category": "Combat",
    "order": 48,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "kill_gte",
      "actor_ids": [
        "gaenor_b",
        "gaenor"
      ],
      "min_count": 1
    }
  },
  {
    "slug": "the-other-prophecy",
    "title": "The Other Prophecy",
    "description": "Kill Vivec",
    "points": 10,
    "category": "Combat",
    "order": 49,
    "hidden": true,
    "tracking_mode": "save",
    "rule": {
      "type": "kill_gte",
      "actor_ids": [
        "vivec_god"
      ],
      "min_count": 1
    }
  }
]""")

CATALOG: dict[str, dict[str, Any]] = {
    item["slug"]: {
        "title": item["title"],
        "description": item["description"],
        "points": item["points"],
        "category": item["category"],
        "order": item["order"],
        "hidden": item["hidden"],
        "tracking_mode": item["tracking_mode"],
        "rule": item["rule"],
    }
    for item in ACHIEVEMENTS_SPEC
}


# ---------------------------------------------------------------------------
# Binary TES3 (.ess / .omwsave) low-level iterators
# ---------------------------------------------------------------------------


def _iter_records(data: bytes):
    pos = 0
    n = len(data)
    while pos + 16 <= n:
        rec_type = data[pos : pos + 4].decode("ascii", errors="replace")
        size, _h1, _flags = struct.unpack_from("<III", data, pos + 4)
        body_start = pos + 16
        body_end = body_start + size
        if body_end > n:
            raise ValueError(f"Truncated record {rec_type} at {pos}: need {size}, have {n - body_start}")
        yield rec_type, data[body_start:body_end]
        pos = body_end


def _iter_subrecords(buf: bytes):
    pos = 0
    n = len(buf)
    while pos + 8 <= n:
        tag = buf[pos : pos + 4].decode("ascii", errors="replace")
        size = struct.unpack_from("<I", buf, pos + 4)[0]
        val_start = pos + 8
        val_end = val_start + size
        if val_end > n:
            raise ValueError(f"Truncated subrecord {tag} at {pos}: need {size}, have {n - val_start}")
        yield tag, buf[val_start:val_end]
        pos = val_end


def _decode_cstr(b: bytes) -> str:
    return b.split(b"\x00", 1)[0].decode("latin1", errors="replace").strip()


def detect_save_format(data: bytes) -> str | None:
    """Detect whether binary save bytes are vanilla '.ess' or OpenMW '.omwsave'."""
    if len(data) < 24 or data[:4] != b"TES3":
        return None
    try:
        size = struct.unpack_from("<I", data, 4)[0]
        if 16 + size > len(data):
            return None
        tes3_body = data[16 : 16 + size]
        tags = {tag for tag, _ in _iter_subrecords(tes3_body)}
    except (ValueError, struct.error):
        return None
    if "FORM" in tags:
        return "omwsave"
    if "GMDT" in tags or "HEDR" in tags:
        # Check if next record is SAVE (OpenMW) vs vanilla
        next_off = 16 + size
        if next_off + 4 <= len(data) and data[next_off : next_off + 4] == b"SAVE":
            return "omwsave"
        return "ess"
    return None


def parse_ess(data: bytes) -> dict[str, Any]:
    """Parse vanilla Steam Morrowind / MGE XE / MWSE .ess save file."""
    state: dict[str, Any] = {
        "format": "ess",
        "format_version": 0,
        "player_name": "",
        "player_level": 1,
        "player_health": 1.0,
        "current_cell": "",
        "skills": [],
        "max_skill": 0,
        "factions": {},
        "quests": {},
        "globals": {},
        "kills": {},
        "werewolf_kills": 0,
        "inventory": {},
        "equipped_items": set(),
        "visited_cells": set(),
        "visited_ext_coords": set(),
    }

    for rec_type, body in _iter_records(data):
        if rec_type == "TES3":
            for tag, val in _iter_subrecords(body):
                if tag == "GMDT" and len(val) >= 124:
                    # GMDT: float cur_health (0..4), float max_health (4..8), ...
                    cur_hp = struct.unpack_from("<f", val, 0)[0]
                    if cur_hp >= 0.0:
                        state["player_health"] = cur_hp
                    state["current_cell"] = _decode_cstr(val[24:88])
                    state["player_name"] = _decode_cstr(val[92:124])
                    if state["current_cell"]:
                        state["visited_cells"].add(state["current_cell"].lower())

        elif rec_type == "GLOB":
            gname = ""
            gval = 0.0
            for tag, val in _iter_subrecords(body):
                if tag == "NAME":
                    gname = _decode_cstr(val).lower()
                elif tag == "FLTV" and len(val) >= 4:
                    gval = struct.unpack_from("<f", val, 0)[0]
            if gname:
                state["globals"][gname] = gval

        elif rec_type == "DIAL":
            dname = ""
            xidx = None
            for tag, val in _iter_subrecords(body):
                if tag == "NAME":
                    dname = _decode_cstr(val).lower()
                elif tag == "XIDX" and len(val) >= 4:
                    xidx = struct.unpack_from("<i", val, 0)[0]
            if dname and xidx is not None:
                prev = state["quests"].get(dname, -1)
                if xidx > prev:
                    state["quests"][dname] = xidx

        elif rec_type == "NPC_":
            nname = ""
            npdt = None
            for tag, val in _iter_subrecords(body):
                if tag == "NAME":
                    nname = _decode_cstr(val).lower()
                elif tag == "NPDT":
                    npdt = val
            if nname == "player" and npdt is not None and len(npdt) >= 37:
                state["player_level"] = struct.unpack_from("<H", npdt, 0)[0]
                if not state["skills"]:
                    state["skills"] = list(npdt[10:37])

        elif rec_type == "REFR":
            # Player REFR holds CHRD (27 pairs of <int32 base, int32 current> = 216 bytes)
            # and optionally ACDT with live health.
            rname = ""
            chrd = None
            for tag, val in _iter_subrecords(body):
                if tag == "NAME":
                    rname = _decode_cstr(val).lower()
                elif tag == "CHRD" and len(val) >= 216:
                    chrd = val
            if rname == "playersavegame" and chrd is not None:
                skills = [struct.unpack_from("<i", chrd, i * 8)[0] for i in range(27)]
                state["skills"] = skills

        elif rec_type == "NPCC":
            cname = ""
            items: dict[str, int] = {}
            equipped: set[str] = set()
            for tag, val in _iter_subrecords(body):
                if tag == "NAME":
                    cname = _decode_cstr(val).lower()
                elif tag == "NPCO" and len(val) >= 36:
                    cnt = struct.unpack_from("<i", val, 0)[0]
                    item_id = _decode_cstr(val[4:36]).lower()
                    if item_id:
                        items[item_id] = items.get(item_id, 0) + abs(cnt)
                elif tag == "XEQP":
                    eq_id = _decode_cstr(val).lower()
                    if eq_id:
                        equipped.add(eq_id)
            if cname == "playersavegame":
                state["inventory"] = items
                state["equipped_items"].update(equipped)

        elif rec_type == "PCDT":
            for tag, val in _iter_subrecords(body):
                if tag == "FNAM" and len(val) >= 44:
                    rank = val[0]
                    rep = struct.unpack_from("<i", val, 4)[0]
                    flags = val[8]
                    fname = _decode_cstr(val[12:44]).lower()
                    if fname:
                        state["factions"][fname] = {
                            "rank": rank,
                            "reputation": rep,
                            "expelled": bool(flags & 0x2),
                        }

        elif rec_type == "KLST":
            cur_knam = None
            for tag, val in _iter_subrecords(body):
                if tag == "KNAM":
                    cur_knam = _decode_cstr(val).lower()
                elif tag == "CNAM" and len(val) >= 4 and cur_knam is not None:
                    cnt = struct.unpack_from("<i", val, 0)[0]
                    state["kills"][cur_knam] = cnt
                    cur_knam = None
                elif tag in ("INTV", "VTNI") and len(val) >= 4:
                    state["werewolf_kills"] = struct.unpack_from("<i", val, 0)[0]

        elif rec_type == "CELL":
            subs = list(_iter_subrecords(body))
            if not subs:
                continue
            cname = ""
            grid = None
            # Only count cells with local Fog of War (NAM8) to avoid script-initialized false positives.
            has_fog = any(t == "NAM8" for t, _ in subs)
            if subs[0][0] == "NAME":
                cname = _decode_cstr(subs[0][1]).lower()
            if len(subs) >= 2 and subs[1][0] == "DATA" and len(subs[1][1]) >= 12:
                flags, gx, gy = struct.unpack_from("<Iii", subs[1][1], 0)
                if not (flags & 0x1):
                    grid = (gx, gy)
            if has_fog:
                if cname:
                    state["visited_cells"].add(cname)
                if grid is not None:
                    state["visited_ext_coords"].add(grid)

    state["max_skill"] = max(state["skills"]) if state["skills"] else 0
    return state


def parse_omwsave(data: bytes) -> dict[str, Any]:
    """Parse OpenMW .omwsave save file (legacy v2/v5 through modern v21+ / 0.50+)."""
    state: dict[str, Any] = {
        "format": "omwsave",
        "format_version": 0,
        "player_name": "",
        "player_level": 1,
        "player_health": 1.0,
        "current_cell": "",
        "skills": [],
        "max_skill": 0,
        "factions": {},
        "quests": {},
        "globals": {},
        "kills": {},
        "werewolf_kills": 0,
        "inventory": {},
        "equipped_items": set(),
        "visited_cells": set(),
        "visited_ext_coords": set(),
    }

    for rec_type, body in _iter_records(data):
        if rec_type == "TES3":
            for tag, val in _iter_subrecords(body):
                if tag == "FORM" and len(val) >= 4:
                    state["format_version"] = struct.unpack_from("<I", val, 0)[0]

        elif rec_type == "SAVE":
            for tag, val in _iter_subrecords(body):
                if tag == "PLNA":
                    state["player_name"] = _decode_cstr(val)
                elif tag == "PLLE" and len(val) >= 4:
                    state["player_level"] = struct.unpack_from("<i", val, 0)[0]
                elif tag == "PLCE":
                    state["current_cell"] = _decode_cstr(val)
                    if state["current_cell"]:
                        state["visited_cells"].add(state["current_cell"].lower())
                elif tag == "CHLT" and len(val) >= 4:
                    state["player_health"] = struct.unpack_from("<f", val, 0)[0]

        elif rec_type == "GLOB":
            gname = ""
            gval = 0.0
            for tag, val in _iter_subrecords(body):
                if tag == "NAME":
                    gname = _decode_cstr(val).lower()
                elif tag == "FLTV" and len(val) >= 4:
                    gval = struct.unpack_from("<f", val, 0)[0]
            if gname:
                state["globals"][gname] = gval

        elif rec_type == "QUES":
            qname = ""
            qsta = 0
            for tag, val in _iter_subrecords(body):
                if tag == "YETO":
                    qname = _decode_cstr(val).lower()
                elif tag == "QSTA" and len(val) >= 4:
                    qsta = struct.unpack_from("<i", val, 0)[0]
            if qname:
                prev = state["quests"].get(qname, -1)
                if qsta > prev:
                    state["quests"][qname] = qsta

        elif rec_type == "DCOU":
            cur_id = None
            for tag, val in _iter_subrecords(body):
                if tag == "ID__":
                    cur_id = _decode_cstr(val).lower()
                elif tag == "COUN" and len(val) >= 4 and cur_id is not None:
                    state["kills"][cur_id] = struct.unpack_from("<i", val, 0)[0]
                    cur_id = None

        elif rec_type == "CSTA":
            subs = list(_iter_subrecords(body))
            cname = ""
            grid = None
            hfow = 0
            for tag, val in subs[:6]:
                if tag == "SPAC":
                    s = _decode_cstr(val).lower()
                    if s and s != "sys::default":
                        cname = s
                elif tag == "NAME" and not cname:
                    cname = _decode_cstr(val).lower()
                elif tag == "CIDX" and len(val) >= 8 and grid is None:
                    grid = struct.unpack_from("<ii", val, 0)
                elif tag == "HFOW" and len(val) >= 4:
                    hfow = struct.unpack_from("<i", val, 0)[0]
            if hfow:
                if cname:
                    state["visited_cells"].add(cname)
                if grid is not None:
                    state["visited_ext_coords"].add(grid)

        elif rec_type == "PLAY":
            subs = list(_iter_subrecords(body))
            # 1. Inventory: supports both modern ICNT and legacy IOBJ; track item order for EQIP indices.
            inv_order: list[str] = []
            in_inv = False
            cur_item: str | None = None
            cur_count = 1
            for tag, val in subs:
                if tag in ("ICNT", "IOBJ"):
                    if cur_item:
                        state["inventory"][cur_item] = state["inventory"].get(cur_item, 0) + cur_count
                        inv_order.append(cur_item)
                        cur_item = None
                    in_inv = True
                    cur_count = 1
                    continue
                if in_inv:
                    if tag in ("EQIP", "SELE", "FACT", "DISP", "LEVM", "MAGI", "EQUI"):
                        if cur_item:
                            state["inventory"][cur_item] = state["inventory"].get(cur_item, 0) + cur_count
                            inv_order.append(cur_item)
                            cur_item = None
                        in_inv = False
                        # fall through to check EQIP below
                    elif tag == "FRMR":
                        if cur_item:
                            state["inventory"][cur_item] = state["inventory"].get(cur_item, 0) + cur_count
                            inv_order.append(cur_item)
                            cur_item = None
                        cur_count = 1
                        continue
                    elif tag == "NAME" and cur_item is None:
                        cur_item = _decode_cstr(val).lower()
                        continue
                    elif tag == "COUN" and len(val) >= 4:
                        cur_count = struct.unpack_from("<i", val, 0)[0]
                        continue
                if tag == "EQIP" and len(val) >= 8:
                    # OpenMW EQIP: pair of <int32 inv_index, int32 slot>
                    inv_idx = struct.unpack_from("<i", val, 0)[0]
                    if 0 <= inv_idx < len(inv_order):
                        state["equipped_items"].add(inv_order[inv_idx])
            if cur_item:
                state["inventory"][cur_item] = state["inventory"].get(cur_item, 0) + cur_count
                inv_order.append(cur_item)

            # 2. Factions (only JOINED factions have FARA) + anchor on first DISP with len == 4
            i = 0
            n_subs = len(subs)
            skills_start = None
            while i < n_subs:
                tag, val = subs[i]
                if tag == "FACT":
                    fname = _decode_cstr(val).lower()
                    rank = None
                    rep = 0
                    expelled = False
                    j = i + 1
                    while j < n_subs and subs[j][0] in ("FARA", "FARE", "FAEX"):
                        t2, v2 = subs[j]
                        if t2 == "FARA" and len(v2) >= 4:
                            rank = struct.unpack_from("<i", v2, 0)[0]
                        elif t2 == "FARE" and len(v2) >= 4:
                            rep = struct.unpack_from("<i", v2, 0)[0]
                        elif t2 == "FAEX" and len(v2) >= 1:
                            expelled = bool(v2[0])
                        j += 1
                    if rank is not None and rank >= 0:
                        state["factions"][fname] = {
                            "rank": rank,
                            "reputation": rep,
                            "expelled": expelled,
                        }
                    i = j
                    continue
                if tag == "DISP" and len(val) == 4 and skills_start is None:
                    skills_start = i + 1
                if tag == "LEVL" and len(val) >= 4:
                    state["player_level"] = struct.unpack_from("<i", val, 0)[0]
                if tag == "DYNA" and len(val) >= 8 and state["player_health"] == 1.0:
                    # First dynamic stat in OpenMW is Health (base, current)
                    cur_hp = struct.unpack_from("<f", val, 4)[0]
                    if cur_hp >= 0.0:
                        state["player_health"] = cur_hp
                i += 1

            # 3. Skills: first 27 STBA subrecords immediately following player DISP (len == 4)
            if skills_start is not None:
                raw_stba = []
                for tag, val in subs[skills_start:]:
                    if tag == "REPU":
                        break
                    if tag == "STBA" and len(val) >= 4:
                        raw_stba.append(val)
                        if len(raw_stba) == 27:
                            break
                skills = []
                for val in raw_stba:
                    as_int = struct.unpack_from("<i", val, 0)[0]
                    as_flt = struct.unpack_from("<f", val, 0)[0]
                    if 0 <= as_int <= 500:
                        skills.append(as_int)
                    else:
                        skills.append(int(round(as_flt)))
                state["skills"] = skills

    state["max_skill"] = max(state["skills"]) if state["skills"] else 0
    return state


# ---------------------------------------------------------------------------
# Pure save-state rule evaluator (46 of 50 achievements)
# ---------------------------------------------------------------------------


def _eval_rule(rule: dict[str, Any], parsed: dict[str, Any]) -> tuple[bool, str]:
    rtype = rule.get("type", "")
    factions = parsed.get("factions", {})
    quests = parsed.get("quests", {})
    globs = parsed.get("globals", {})
    kills = parsed.get("kills", {})
    inv = parsed.get("inventory", {})
    visited_cells = parsed.get("visited_cells", set())
    visited_coords = parsed.get("visited_ext_coords", set())

    if rtype == "faction_joined":
        fname = rule["faction"].lower()
        min_rank = int(rule.get("min_rank", 0))
        info = factions.get(fname)
        if info is not None and int(info.get("rank", -1)) >= min_rank:
            return True, f"Faction '{fname}' rank {info['rank']} >= {min_rank}"
        return False, ""

    if rtype == "any_faction_joined":
        min_rank = int(rule.get("min_rank", 0))
        for fname in rule.get("factions", []):
            info = factions.get(fname.lower())
            if info is not None and int(info.get("rank", -1)) >= min_rank:
                return True, f"Faction '{fname}' rank {info['rank']} >= {min_rank}"
        return False, ""

    if rtype == "level_gte":
        lvl = int(parsed.get("player_level", 0))
        req = int(rule["level"])
        if lvl >= req:
            return True, f"Player level {lvl} >= {req}"
        return False, ""

    if rtype == "max_skill_gte":
        ms = int(parsed.get("max_skill", 0))
        req = int(rule["value"])
        if ms >= req:
            return True, f"Max base skill {ms} >= {req}"
        return False, ""

    if rtype == "quest_stage_gte":
        q = rule["quest"].lower()
        req = int(rule["min_stage"])
        st = int(quests.get(q, -1))
        if st >= req:
            return True, f"Quest '{q}' stage {st} >= {req}"
        return False, ""

    if rtype == "any_quest_stage_gte":
        for item in rule.get("quests", []):
            q = item["quest"].lower()
            req = int(item["min_stage"])
            st = int(quests.get(q, -1))
            if st >= req:
                return True, f"Quest '{q}' stage {st} >= {req}"
        return False, ""

    if rtype == "all_quests_stage_gte":
        items = rule.get("quests", [])
        if items and all(int(quests.get(it["quest"].lower(), -1)) >= int(it["min_stage"]) for it in items):
            return True, f"All {len(items)} required quests completed"
        return False, ""

    if rtype == "quest_or_all_quests":
        for item in rule.get("any_quest", []):
            q = item["quest"].lower()
            req = int(item["min_stage"])
            st = int(quests.get(q, -1))
            if st >= req:
                return True, f"Quest '{q}' stage {st} >= {req}"
        all_items = rule.get("all_quests", [])
        if all_items and all(int(quests.get(it["quest"].lower(), -1)) >= int(it["min_stage"]) for it in all_items):
            return True, f"All {len(all_items)} component quests completed"
        return False, ""

    if rtype == "global_or_any_quest":
        gname = rule["global"].lower()
        gmin = float(rule["min_value"])
        gval = float(globs.get(gname, 0.0))
        if gval >= gmin:
            return True, f"Global '{gname}'={gval:g} >= {gmin:g}"
        for item in rule.get("quests", []):
            q = item["quest"].lower()
            req = int(item["min_stage"])
            st = int(quests.get(q, -1))
            if st >= req:
                return True, f"Quest '{q}' stage {st} >= {req}"
        return False, ""

    if rtype == "any_global_gte":
        for item in rule.get("globals", []):
            gname = item["name"].lower()
            gmin = float(item["min_value"])
            gval = float(globs.get(gname, 0.0))
            if gval >= gmin:
                return True, f"Global '{gname}'={gval:g} >= {gmin:g}"
        return False, ""

    if rtype == "faction_or_quest":
        fname = rule["faction"].lower()
        min_rank = int(rule.get("min_rank", 0))
        info = factions.get(fname)
        if info is not None and int(info.get("rank", -1)) >= min_rank:
            return True, f"Faction '{fname}' rank {info['rank']} >= {min_rank}"
        q = rule["quest"].lower()
        req = int(rule["min_stage"])
        st = int(quests.get(q, -1))
        if st >= req:
            return True, f"Quest '{q}' stage {st} >= {req}"
        return False, ""

    if rtype == "kill_gte":
        req = int(rule.get("min_count", 1))
        total = sum(int(kills.get(aid.lower(), 0)) for aid in rule.get("actor_ids", []))
        if total >= req:
            return True, f"Kill count {total} >= {req} ({', '.join(rule.get('actor_ids', []))})"
        return False, ""

    if rtype == "inventory_all_or_any":
        for alt in rule.get("alt_items", []):
            if int(inv.get(alt.lower(), 0)) > 0:
                return True, f"Inventory contains '{alt}'"
        all_items = [it.lower() for it in rule.get("all_items", [])]
        if all_items and all(int(inv.get(it, 0)) > 0 for it in all_items):
            return True, f"All {len(all_items)} required items in inventory"
        return False, ""

    if rtype == "solstheim_visited":
        prefix = rule.get("cell_prefix", "solstheim").lower()
        for cname in visited_cells:
            if cname.startswith(prefix):
                return True, f"Visited Solstheim cell '{cname}'"
        x0, x1 = rule.get("ext_x_range", [-27, -15])
        y0, y1 = rule.get("ext_y_range", [15, 28])
        for gx, gy in visited_coords:
            if x0 <= gx <= x1 and y0 <= gy <= y1:
                return True, f"Visited Solstheim exterior ({gx}, {gy})"
        return False, ""

    if rtype == "any_cell_prefix_or_quest":
        prefixes = [p.lower() for p in rule.get("cell_prefixes", [])]
        for cname in visited_cells:
            for pref in prefixes:
                if cname.startswith(pref):
                    return True, f"Discovered cell '{cname}'"
        for item in rule.get("alt_quests", []):
            q = item["quest"].lower()
            req = int(item["min_stage"])
            st = int(quests.get(q, -1))
            if st >= req:
                return True, f"Quest '{q}' stage {st} >= {req}"
        return False, ""

    return False, ""


# ---------------------------------------------------------------------------
# Layer 1 (Save-Diff) + Layer 2 (Optional Lua Telemetry) Live Tracker
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Derived tracked ID sets (single source of truth from ACHIEVEMENTS_SPEC)
# ---------------------------------------------------------------------------


def _collect_tracked_ids() -> tuple[frozenset[str], frozenset[str], frozenset[str], frozenset[str]]:
    quests: set[str] = set()
    globs: set[str] = {"gamehour", "dayspassed", "chargenstate"}
    kills: set[str] = set(CLIFF_RACER_IDS)
    items: set[str] = {"boots of blinding speed[unique]"}
    for item in ACHIEVEMENTS_SPEC:
        r = item.get("rule", {})
        if r.get("quest"):
            quests.add(str(r["quest"]).lower())
        for key in ("quests", "all_quests", "alt_quests", "any_quest"):
            for q in r.get(key, []):
                if q.get("quest"):
                    quests.add(str(q["quest"]).lower())
        if r.get("global"):
            globs.add(str(r["global"]).lower())
        for g in r.get("globals", []):
            if g.get("name"):
                globs.add(str(g["name"]).lower())
        for aid in r.get("actor_ids", []):
            kills.add(str(aid).lower())
        for it in r.get("all_items", []):
            items.add(str(it).lower())
        for it in r.get("alt_items", []):
            items.add(str(it).lower())
    return frozenset(quests), frozenset(globs), frozenset(kills), frozenset(items)


TRACKED_QUESTS, TRACKED_GLOBALS, TRACKED_KILLS, TRACKED_ITEMS = _collect_tracked_ids()

# ---------------------------------------------------------------------------
# Verified Vanilla Steam Morrowind.exe (1.6.1820) static addresses & offsets
# Source: MWSE/MWSE C++ headers (static_assert-verified against 1.6.1820)
# ---------------------------------------------------------------------------

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
READ_ONLY_ACCESS = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION  # 0x0410
TH32CS_SNAPPROCESS = 0x00000002

# Fixed 32-bit singleton pointers in Steam GOTY Morrowind.exe (1.6.1820)
ADDR_WORLD_CONTROLLER = 0x007C67DC  # TES3::WorldController::get()
ADDR_DATA_HANDLER = 0x007C67E0      # TES3::DataHandler::get()

# TES3::WorldController
OFF_WC_MOB_MANAGER = 0x5C
OFF_WC_PLAYER_KILLS = 0x60
OFF_WC_GVAR_GAME_HOUR = 0xA8
OFF_WC_GVAR_DAYS_PASSED = 0xB8

# TES3::MobManager -> TES3::ProcessManager -> TES3::MobilePlayer
OFF_MOBMGR_PROC_MGR = 0x24
OFF_PROCMGR_MOBILE_PLAYER = 0x00

# TES3::MobilePlayer (inherits MobileNPC -> MobileActor -> MobileObject)
OFF_MP_OBJECT_TYPE = 0x04           # b"MACP"
OFF_MP_MOVEMENT_FLAGS = 0x08        # u16: Jumping=0x1000, Falling=0x4000
FLAG_JUMPING = 0x1000
FLAG_FALLING = 0x4000
OFF_MP_REFERENCE = 0x14             # TES3::Reference*
OFF_MP_CELL_X = 0x1C                # i16
OFF_MP_CELL_Y = 0x1E                # i16
OFF_MP_VELOCITY = 0x3C              # NI::Point3 (3x f32)
OFF_MP_HEALTH_CURRENT = 0x2BC       # Statistic health (0x2B4) + current (0x08)
OFF_MP_EFFECT_JUMP = 0x330          # int effectAttributes[24] (0x2F0) + Jump(16)*4
OFF_MP_SKILLS = 0x3B0               # SkillStatistic[27], stride 0x10, base at +0x04
SKILL_STAT_STRIDE = 0x10
SKILL_STAT_BASE_OFF = 0x04
OFF_MP_NPC_INSTANCE = 0x560         # TES3::NPCInstance*
OFF_MP_IS_TRAVELING = 0x5C1         # bool playerIsTraveling
MOBILE_PLAYER_READ_SIZE = 0x5C8

# TES3::Reference (sizeof 0x50)
OFF_REF_OBJECT_TYPE = 0x04          # b"REFR"
OFF_REF_OWNING_COLL = 0x14          # TES3::ReferenceList*
OFF_REF_BASE_OBJECT = 0x28          # TES3::PhysicalObject*
OFF_REF_POSITION = 0x38             # NI::Point3 (3x f32)
OFF_REFLIST_CELL = 0x0C             # TES3::Cell*

# TES3::Cell
OFF_CELL_OBJECT_TYPE = 0x04         # b"CELL"
OFF_CELL_NAME = 0x10                # char*
OFF_CELL_FLAGS = 0x18               # u32 (bit 0 = IsInterior)
OFF_CELL_EXT_GRID_X = 0x24          # variantData(0x1C) + gridX(0x08)
OFF_CELL_EXT_GRID_Y = 0x28          # variantData(0x1C) + gridY(0x0C)

# TES3::PhysicalObject / Actor / NPC / NPCInstance / Creature / Armor
OFF_OBJ_TYPE = 0x04
OFF_PHYS_OBJECT_ID = 0x2C           # char* objectID
OFF_ACTOR_INV_STACKS = 0x40         # Inventory(0x3C) + itemStacks(0x04) NI::IteratedList
OFF_ACTOR_EQUIPMENT = 0x58          # NI::IteratedList<EquipmentStack*>
OFF_NPCINST_BASE_NPC = 0x6C         # TES3::NPC*
OFF_NPC_NAME = 0x70                 # char*
OFF_NPC_LEVEL = 0x7C                # i16
OFF_CREAINST_BASE_CREA = 0x6C       # TES3::Creature*

# TES3::ItemStack & TES3::EquipmentStack
OFF_ITEMSTACK_COUNT = 0x00          # i32
OFF_ITEMSTACK_OBJECT = 0x04         # TES3::Object*
OFF_EQSTACK_OBJECT = 0x00           # TES3::Object*

# NI::IteratedList<T> (sizeof 0x14) & Node (sizeof 0x0C)
OFF_ILIST_COUNT = 0x04              # u32
OFF_ILIST_HEAD = 0x08               # Node*
OFF_INODE_NEXT = 0x04               # Node*
OFF_INODE_DATA = 0x08               # T (u32 ptr)

# TES3::KillCounter
OFF_KC_TOTAL_KILLS = 0x04           # i32
OFF_KC_KILLED_ACTORS = 0x08         # NI::IteratedList<KillCounter::Node*>*
OFF_KCNODE_COUNT = 0x00             # i32
OFF_KCNODE_ACTOR = 0x04             # TES3::Actor*

# TES3::DataHandler & TES3::NonDynamicData
OFF_DH_NON_DYNAMIC = 0x00           # TES3::NonDynamicData*
OFF_DH_CUR_INT_CELL = 0xAC          # TES3::Cell*
OFF_NDD_FACTIONS = 0x28             # NI::IteratedList<Faction*>*
OFF_NDD_GLOBALS = 0x38              # NI::IteratedList<GlobalVariable*>*
OFF_NDD_DIALOGUES = 0x3C            # NI::IteratedList<Dialogue*>*

# TES3::Faction / GlobalVariable / Dialogue
OFF_FACT_ID = 0x10                  # char[32]
OFF_FACT_PLAYER_RANK = 0x294        # i32
OFF_FACT_PLAYER_FLAGS = 0x29C       # u32 (0x1=Joined, 0x2=Expelled)
OFF_GLOB_NAME = 0x10                # char[32]
OFF_GLOB_VALUE = 0x34               # f32
OFF_DIAL_NAME = 0x10                # char*
OFF_DIAL_TYPE = 0x14                # u8 (4 = DialogueType::Journal)
OFF_DIAL_JOURNAL_INDEX = 0x2C       # i32

BOOTS_OF_BLINDING_SPEED_ID = "boots of blinding speed[unique]"


def _valid_ptr(addr: int) -> bool:
    return 0x00010000 <= addr < 0x7FFF0000


class MorrowindMemoryBackend:
    """Abstract read-only memory backend (implemented by Windows and mock test backends)."""

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    @property
    def attached(self) -> bool:
        return True


class WindowsMorrowindMemoryBackend(MorrowindMemoryBackend):
    """Strictly read-only Windows ReadProcessMemory backend (0x0410 access mask)."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self.handle: int | None = None
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int
        self._k32 = k32
        h = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        self.handle = int(h) if h else None

    @property
    def attached(self) -> bool:
        return bool(self.handle)

    def read_bytes(self, addr: int, size: int) -> bytes | None:
        if not self.handle or size <= 0 or not _valid_ptr(addr):
            return None
        buf = ctypes.create_string_buffer(size)
        nread = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(
            ctypes.c_void_p(self.handle),
            ctypes.c_void_p(addr),
            buf,
            ctypes.c_size_t(size),
            ctypes.byref(nread),
        )
        if not ok or nread.value != size:
            return None
        return buf.raw

    def close(self) -> None:
        if self.handle and sys.platform == "win32":
            try:
                self._k32.CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
            self.handle = None


def find_morrowind_pid() -> int | None:
    """Return the PID of a running vanilla Morrowind.exe on Windows, or None."""
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if str(pe.szExeFile).lower() == "morrowind.exe":
                return int(pe.th32ProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return None


class MorrowindMemoryPoller:
    """Read-only live memory poller for vanilla Steam Morrowind.exe (1.6.1820).

    Reads ALL 50 achievements' live state (46 milestone rules + 4 live-action
    state inputs) strictly read-only, with 4CC ObjectType validation on every
    dereferenced pointer and NonDynamicData pointer caching for <2ms polls.
    """

    def __init__(self, backend: MorrowindMemoryBackend | None = None) -> None:
        self._injected_backend = backend is not None
        self._backend: MorrowindMemoryBackend | None = backend
        self._pid: int | None = None
        self._cached_ndd_ptr: int = 0
        self._faction_ptrs: list[tuple[str, int]] = []
        self._global_ptrs: list[tuple[str, int]] = []
        self._quest_ptrs: list[tuple[str, int]] = []

    def close(self) -> None:
        if self._backend is not None and not self._injected_backend:
            self._backend.close()
            self._backend = None
        self._pid = None
        self._invalidate_cache()

    def _invalidate_cache(self) -> None:
        self._cached_ndd_ptr = 0
        self._faction_ptrs = []
        self._global_ptrs = []
        self._quest_ptrs = []

    def _ensure_backend(self) -> MorrowindMemoryBackend | None:
        if self._injected_backend:
            return self._backend
        pid = find_morrowind_pid()
        if pid is None:
            if self._backend is not None:
                self.close()
            return None
        if pid != self._pid or self._backend is None or not self._backend.attached:
            self.close()
            be = WindowsMorrowindMemoryBackend(pid)
            if not be.attached:
                return None
            self._backend = be
            self._pid = pid
        return self._backend

    def _u32(self, be: MorrowindMemoryBackend, addr: int) -> int | None:
        b = be.read_bytes(addr, 4)
        return struct.unpack("<I", b)[0] if b else None

    def _i32(self, be: MorrowindMemoryBackend, addr: int) -> int | None:
        b = be.read_bytes(addr, 4)
        return struct.unpack("<i", b)[0] if b else None

    def _i16(self, be: MorrowindMemoryBackend, addr: int) -> int | None:
        b = be.read_bytes(addr, 2)
        return struct.unpack("<h", b)[0] if b else None

    def _f32(self, be: MorrowindMemoryBackend, addr: int) -> float | None:
        b = be.read_bytes(addr, 4)
        if not b:
            return None
        val = struct.unpack("<f", b)[0]
        return val if math.isfinite(val) else None

    def _cstr(self, be: MorrowindMemoryBackend, addr: int, max_len: int = 128) -> str:
        if not _valid_ptr(addr):
            return ""
        for sz in (max_len, 32, 16):
            if sz <= max_len:
                b = be.read_bytes(addr, sz)
                if b and (b"\x00" in b or sz == max_len):
                    return _decode_cstr(b)
        out = bytearray()
        for off in range(max_len):
            ch = be.read_bytes(addr + off, 1)
            if not ch or ch == b"\x00":
                break
            out.append(ch[0])
        return out.decode("cp1252", errors="replace")

    def _cstr_ptr(self, be: MorrowindMemoryBackend, ptr_addr: int, max_len: int = 128) -> str:
        p = self._u32(be, ptr_addr)
        if p is None or not _valid_ptr(p):
            return ""
        return self._cstr(be, p, max_len=max_len)

    def _iter_list(self, be: MorrowindMemoryBackend, list_addr: int, *, max_nodes: int = 2048) -> list[int]:
        if not _valid_ptr(list_addr):
            return []
        hdr = be.read_bytes(list_addr, 0x10)
        if not hdr:
            return []
        count, head = struct.unpack_from("<II", hdr, OFF_ILIST_COUNT)
        if count == 0 or count > max_nodes or not _valid_ptr(head):
            return []
        out: list[int] = []
        seen: set[int] = set()
        node = head
        limit = min(count, max_nodes)
        while _valid_ptr(node) and len(out) < limit and node not in seen:
            seen.add(node)
            nb = be.read_bytes(node, 0x0C)
            if not nb:
                break
            nxt, data = struct.unpack_from("<II", nb, OFF_INODE_NEXT)
            if _valid_ptr(data):
                out.append(data)
            node = nxt
        return out

    def _refresh_ndd_cache(self, be: MorrowindMemoryBackend, ndd_ptr: int) -> None:
        self._invalidate_cache()
        self._cached_ndd_ptr = ndd_ptr

        # 1. Factions (~25 total)
        fac_list = self._u32(be, ndd_ptr + OFF_NDD_FACTIONS)
        if fac_list and _valid_ptr(fac_list):
            for fptr in self._iter_list(be, fac_list, max_nodes=256):
                tag = be.read_bytes(fptr + OFF_OBJ_TYPE, 4)
                if tag != b"FACT":
                    continue
                raw_id = be.read_bytes(fptr + OFF_FACT_ID, 32)
                if raw_id:
                    fid = _decode_cstr(raw_id).lower()
                    if fid:
                        self._faction_ptrs.append((fid, fptr))

        # 2. Globals (filter to TRACKED_GLOBALS)
        glob_list = self._u32(be, ndd_ptr + OFF_NDD_GLOBALS)
        if glob_list and _valid_ptr(glob_list):
            for gptr in self._iter_list(be, glob_list, max_nodes=4096):
                tag = be.read_bytes(gptr + OFF_OBJ_TYPE, 4)
                if tag != b"GLOB":
                    continue
                raw_name = be.read_bytes(gptr + OFF_GLOB_NAME, 32)
                if raw_name:
                    gname = _decode_cstr(raw_name).lower()
                    if gname in TRACKED_GLOBALS:
                        self._global_ptrs.append((gname, gptr))

        # 3. Journal Dialogues (filter to DialogueType::Journal == 4 and TRACKED_QUESTS)
        dial_list = self._u32(be, ndd_ptr + OFF_NDD_DIALOGUES)
        if dial_list and _valid_ptr(dial_list):
            for dptr in self._iter_list(be, dial_list, max_nodes=16384):
                hdr = be.read_bytes(dptr, 0x18)
                if not hdr or hdr[OFF_OBJ_TYPE : OFF_OBJ_TYPE + 4] != b"DIAL":
                    continue
                if hdr[OFF_DIAL_TYPE] != 4:  # DialogueType::Journal
                    continue
                name_ptr = struct.unpack_from("<I", hdr, OFF_DIAL_NAME)[0]
                if not _valid_ptr(name_ptr):
                    continue
                qname = self._cstr(be, name_ptr, max_len=64).lower()
                if qname in TRACKED_QUESTS:
                    self._quest_ptrs.append((qname, dptr))

    def read_snapshot(self) -> dict[str, Any] | None:
        """Read a complete validated live snapshot from Morrowind.exe, or None if unavailable."""
        be = self._ensure_backend()
        if be is None:
            return None

        wc_ptr = self._u32(be, ADDR_WORLD_CONTROLLER)
        dh_ptr = self._u32(be, ADDR_DATA_HANDLER)
        if not wc_ptr or not dh_ptr or not _valid_ptr(wc_ptr) or not _valid_ptr(dh_ptr):
            return None

        mob_mgr = self._u32(be, wc_ptr + OFF_WC_MOB_MANAGER)
        if not mob_mgr or not _valid_ptr(mob_mgr):
            return None
        proc_mgr = self._u32(be, mob_mgr + OFF_MOBMGR_PROC_MGR)
        if not proc_mgr or not _valid_ptr(proc_mgr):
            return None
        mp_ptr = self._u32(be, proc_mgr + OFF_PROCMGR_MOBILE_PLAYER)
        if not mp_ptr or not _valid_ptr(mp_ptr):
            return None

        mp_buf = be.read_bytes(mp_ptr, MOBILE_PLAYER_READ_SIZE)
        if not mp_buf or mp_buf[OFF_MP_OBJECT_TYPE : OFF_MP_OBJECT_TYPE + 4] != b"MACP":
            return None

        movement_flags = struct.unpack_from("<H", mp_buf, OFF_MP_MOVEMENT_FLAGS)[0]
        is_jumping = bool(movement_flags & FLAG_JUMPING)
        is_falling = bool(movement_flags & FLAG_FALLING)
        ref_ptr = struct.unpack_from("<I", mp_buf, OFF_MP_REFERENCE)[0]
        cell_x, cell_y = struct.unpack_from("<hh", mp_buf, OFF_MP_CELL_X)
        vel_x, vel_y, vel_z = struct.unpack_from("<fff", mp_buf, OFF_MP_VELOCITY)
        health_current = struct.unpack_from("<f", mp_buf, OFF_MP_HEALTH_CURRENT)[0]
        if not math.isfinite(health_current):
            health_current = 0.0
        jump_effect = struct.unpack_from("<i", mp_buf, OFF_MP_EFFECT_JUMP)[0]
        npc_inst_ptr = struct.unpack_from("<I", mp_buf, OFF_MP_NPC_INSTANCE)[0]
        player_is_traveling = bool(mp_buf[OFF_MP_IS_TRAVELING])

        # 27 player skills (base value at +0x04 inside each 0x10 SkillStatistic)
        max_skill = 0
        for i in range(27):
            sbase = struct.unpack_from("<f", mp_buf, OFF_MP_SKILLS + i * SKILL_STAT_STRIDE + SKILL_STAT_BASE_OFF)[0]
            if math.isfinite(sbase) and int(sbase) > max_skill:
                max_skill = int(sbase)

        # Reference -> position, current cell, base actor
        if not _valid_ptr(ref_ptr):
            return None
        ref_buf = be.read_bytes(ref_ptr, 0x50)
        if not ref_buf or ref_buf[OFF_REF_OBJECT_TYPE : OFF_REF_OBJECT_TYPE + 4] != b"REFR":
            return None
        ref_list_ptr = struct.unpack_from("<I", ref_buf, OFF_REF_OWNING_COLL)[0]
        ref_base_actor = struct.unpack_from("<I", ref_buf, OFF_REF_BASE_OBJECT)[0]
        pos_x, pos_y, pos_z = struct.unpack_from("<fff", ref_buf, OFF_REF_POSITION)

        # Current Cell
        cell_ptr = self._u32(be, ref_list_ptr + OFF_REFLIST_CELL) if _valid_ptr(ref_list_ptr) else None
        if not cell_ptr or not _valid_ptr(cell_ptr):
            cell_ptr = self._u32(be, dh_ptr + OFF_DH_CUR_INT_CELL)
        current_cell = ""
        is_interior = False
        grid_x, grid_y = int(cell_x), int(cell_y)
        if cell_ptr and _valid_ptr(cell_ptr):
            cbuf = be.read_bytes(cell_ptr, 0x2C)
            if cbuf and cbuf[OFF_CELL_OBJECT_TYPE : OFF_CELL_OBJECT_TYPE + 4] == b"CELL":
                cname_ptr = struct.unpack_from("<I", cbuf, OFF_CELL_NAME)[0]
                if _valid_ptr(cname_ptr):
                    current_cell = self._cstr(be, cname_ptr, max_len=96).strip().lower()
                cflags = struct.unpack_from("<I", cbuf, OFF_CELL_FLAGS)[0]
                is_interior = bool(cflags & 0x01)
                if not is_interior:
                    grid_x, grid_y = struct.unpack_from("<ii", cbuf, OFF_CELL_EXT_GRID_X)

        # Player Actor (NPCInstance -> NPC) for name, level, equipped items, inventory
        actor_ptr = npc_inst_ptr if _valid_ptr(npc_inst_ptr) else ref_base_actor
        player_name = ""
        player_level = 1
        equipped_items: set[str] = set()
        inventory: dict[str, int] = {}
        if _valid_ptr(actor_ptr):
            atag = be.read_bytes(actor_ptr + OFF_OBJ_TYPE, 4)
            if atag in (b"NPCC", b"NPC_"):
                base_npc = self._u32(be, actor_ptr + OFF_NPCINST_BASE_NPC) if atag == b"NPCC" else actor_ptr
                if base_npc and _valid_ptr(base_npc) and be.read_bytes(base_npc + OFF_OBJ_TYPE, 4) == b"NPC_":
                    player_name = self._cstr_ptr(be, base_npc + OFF_NPC_NAME, max_len=64)
                    lvl = self._i16(be, base_npc + OFF_NPC_LEVEL)
                    if lvl is not None and 1 <= lvl <= 1000:
                        player_level = int(lvl)

                # Equipped items (Boots of Blinding Speed)
                for eq_ptr in self._iter_list(be, actor_ptr + OFF_ACTOR_EQUIPMENT, max_nodes=64):
                    item_ptr = self._u32(be, eq_ptr + OFF_EQSTACK_OBJECT)
                    if not item_ptr or not _valid_ptr(item_ptr):
                        continue
                    itag = be.read_bytes(item_ptr + OFF_OBJ_TYPE, 4)
                    if itag in (b"ARMO", b"CLOT", b"WEAP"):
                        iid = self._cstr_ptr(be, item_ptr + OFF_PHYS_OBJECT_ID, max_len=64).lower()
                        if iid:
                            equipped_items.add(iid)

                # Inventory (10 Propylon Indices + Master Index)
                for st_ptr in self._iter_list(be, actor_ptr + OFF_ACTOR_INV_STACKS, max_nodes=2048):
                    sb = be.read_bytes(st_ptr, 8)
                    if not sb:
                        continue
                    cnt, item_ptr = struct.unpack("<iI", sb)
                    if cnt <= 0 or not _valid_ptr(item_ptr):
                        continue
                    iid = self._cstr_ptr(be, item_ptr + OFF_PHYS_OBJECT_ID, max_len=64).lower()
                    if iid in TRACKED_ITEMS:
                        inventory[iid] = inventory.get(iid, 0) + cnt

        # Game Time (GameHour & DaysPassed globals from WorldController)
        game_hour = 0.0
        days_passed = 0.0
        gh_ptr = self._u32(be, wc_ptr + OFF_WC_GVAR_GAME_HOUR)
        if gh_ptr and _valid_ptr(gh_ptr) and be.read_bytes(gh_ptr + OFF_OBJ_TYPE, 4) == b"GLOB":
            v = self._f32(be, gh_ptr + OFF_GLOB_VALUE)
            if v is not None:
                game_hour = v
        dp_ptr = self._u32(be, wc_ptr + OFF_WC_GVAR_DAYS_PASSED)
        if dp_ptr and _valid_ptr(dp_ptr) and be.read_bytes(dp_ptr + OFF_OBJ_TYPE, 4) == b"GLOB":
            v = self._f32(be, dp_ptr + OFF_GLOB_VALUE)
            if v is not None:
                days_passed = v
        total_game_hours = days_passed * 24.0 + game_hour

        # KillCounter (Cliff Racers + Vivec + Karstaag + Gaenor)
        kills: dict[str, int] = {}
        kc_ptr = self._u32(be, wc_ptr + OFF_WC_PLAYER_KILLS)
        if kc_ptr and _valid_ptr(kc_ptr):
            klist_ptr = self._u32(be, kc_ptr + OFF_KC_KILLED_ACTORS)
            if klist_ptr and _valid_ptr(klist_ptr):
                for kn_ptr in self._iter_list(be, klist_ptr, max_nodes=4096):
                    kb = be.read_bytes(kn_ptr, 8)
                    if not kb:
                        continue
                    kcnt, kact = struct.unpack("<iI", kb)
                    if kcnt <= 0 or kcnt > 1_000_000 or not _valid_ptr(kact):
                        continue
                    ktag = be.read_bytes(kact + OFF_OBJ_TYPE, 4)
                    if ktag == b"CREC":
                        kact = self._u32(be, kact + OFF_CREAINST_BASE_CREA) or 0
                        ktag = be.read_bytes(kact + OFF_OBJ_TYPE, 4) if _valid_ptr(kact) else None
                    elif ktag == b"NPCC":
                        kact = self._u32(be, kact + OFF_NPCINST_BASE_NPC) or 0
                        ktag = be.read_bytes(kact + OFF_OBJ_TYPE, 4) if _valid_ptr(kact) else None
                    if ktag not in (b"CREA", b"NPC_"):
                        continue
                    aid = self._cstr_ptr(be, kact + OFF_PHYS_OBJECT_ID, max_len=64).lower()
                    if aid in TRACKED_KILLS:
                        kills[aid] = kills.get(aid, 0) + kcnt

        # NonDynamicData: Factions, Globals, Journal Quests (cached pointers)
        factions: dict[str, dict[str, Any]] = {}
        globs: dict[str, float] = {"gamehour": game_hour, "dayspassed": days_passed}
        quests: dict[str, int] = {}
        ndd_ptr = self._u32(be, dh_ptr + OFF_DH_NON_DYNAMIC)
        if ndd_ptr and _valid_ptr(ndd_ptr):
            if ndd_ptr != self._cached_ndd_ptr:
                self._refresh_ndd_cache(be, ndd_ptr)
            for fid, fptr in self._faction_ptrs:
                fb = be.read_bytes(fptr + OFF_FACT_PLAYER_RANK, 12)
                if fb:
                    rank, _rep, flags = struct.unpack("<iiI", fb)
                    if flags & 0x1:  # PlayerJoined
                        factions[fid] = {"rank": int(rank), "expelled": bool(flags & 0x2)}
            for gname, gptr in self._global_ptrs:
                v = self._f32(be, gptr + OFF_GLOB_VALUE)
                if v is not None:
                    globs[gname] = float(v)
            for qname, dptr in self._quest_ptrs:
                jidx = self._i32(be, dptr + OFF_DIAL_JOURNAL_INDEX)
                if jidx is not None and jidx > 0:
                    quests[qname] = int(jidx)

        visited_cells: set[str] = {current_cell} if current_cell else set()
        visited_coords: set[tuple[int, int]] = set() if is_interior else {(grid_x, grid_y)}

        return {
            "format": "live_memory",
            "player_name": player_name or "default",
            "player_level": player_level,
            "max_skill": max_skill,
            "current_cell": current_cell,
            "is_interior": is_interior,
            "grid_x": grid_x,
            "grid_y": grid_y,
            "pos_x": pos_x,
            "pos_y": pos_y,
            "pos_z": pos_z,
            "vel_z": vel_z,
            "is_jumping": is_jumping,
            "is_falling": is_falling,
            "jump_effect": jump_effect,
            "player_health": health_current,
            "player_is_traveling": player_is_traveling,
            "total_game_hours": total_game_hours,
            "equipped_items": equipped_items,
            "inventory": inventory,
            "kills": kills,
            "factions": factions,
            "globals": globs,
            "quests": quests,
            "visited_cells": visited_cells,
            "visited_coords": visited_coords,
        }


# ---------------------------------------------------------------------------
# Zero-Touch Auto-Deployment for OpenMW & MWSE Lua Bridges
# ---------------------------------------------------------------------------


def _default_extras_dir() -> Path:
    # watcher/games/morrowind_22320.py -> ../../extras/morrowind
    return Path(__file__).resolve().parents[2] / "extras" / "morrowind"


def _default_openmw_bridge_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        return base / "LegacyAchievements" / "openmw-bridge"
    return Path.home() / ".local" / "share" / "LegacyAchievements" / "openmw-bridge"


def _default_openmw_cfg_paths() -> list[Path]:
    if sys.platform == "win32":
        up = Path(os.environ.get("USERPROFILE", str(Path.home())))
        return [
            up / "Documents" / "My Games" / "OpenMW" / "openmw.cfg",
            up / "OneDrive" / "Documents" / "My Games" / "OpenMW" / "openmw.cfg",
        ]
    home = Path.home()
    return [
        home / ".config" / "openmw" / "openmw.cfg",
        home / "Documents" / "My Games" / "OpenMW" / "openmw.cfg",
    ]


def _copy_if_changed(src: Path, dst: Path) -> bool:
    if not src.is_file():
        return False
    src_bytes = src.read_bytes()
    if dst.is_file():
        try:
            if dst.read_bytes() == src_bytes:
                return False
        except OSError:
            pass
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(src_bytes)
    return True


def ensure_openmw_bridge(
    *,
    openmw_cfg_paths: list[Path] | None = None,
    bridge_dest_dir: Path | None = None,
    extras_src_dir: Path | None = None,
) -> dict[str, Any]:
    """Auto-deploy OpenMW Lua bridge and idempotently register in openmw.cfg (with .bak backup)."""
    src_root = (extras_src_dir or _default_extras_dir()) / "openmw"
    dest_root = bridge_dest_dir or _default_openmw_bridge_dir()
    cfgs = [p for p in (openmw_cfg_paths if openmw_cfg_paths is not None else _default_openmw_cfg_paths()) if p.is_file()]
    result: dict[str, Any] = {"deployed_files": 0, "updated_cfgs": [], "backups": []}
    if not cfgs or not src_root.is_dir():
        return result

    rel_files = (
        Path("LegacyAchievementsBridge.omwscripts"),
        Path("scripts/LegacyAchievements/player.lua"),
        Path("scripts/LegacyAchievements/creature.lua"),
        Path("scripts/LegacyAchievements/npc.lua"),
        Path("scripts/LegacyAchievements/global.lua"),
    )
    for rel in rel_files:
        try:
            if _copy_if_changed(src_root / rel, dest_root / rel):
                result["deployed_files"] += 1
        except OSError:
            pass

    norm_dest = str(dest_root.resolve())
    data_line = f'data="{norm_dest}"'
    content_line = "content=LegacyAchievementsBridge.omwscripts"

    def _norm_data_val(line: str) -> str:
        val = line.split("=", 1)[1].strip()
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1]
        return val.replace("/", os.sep).replace("\\", os.sep).rstrip(os.sep).lower()

    target_norm_cmp = norm_dest.replace("/", os.sep).replace("\\", os.sep).rstrip(os.sep).lower()

    for cfg in cfgs:
        try:
            raw = cfg.read_text(encoding="utf-8", errors="ignore")
            existing_lines = raw.splitlines()
            has_data = any(
                ln.strip().lower().startswith("data=") and _norm_data_val(ln) == target_norm_cmp
                for ln in existing_lines
            )
            has_content = any(
                ln.strip().lower() == content_line.lower()
                for ln in existing_lines
            )
            if has_data and has_content:
                continue

            bak = cfg.with_suffix(cfg.suffix + ".bak")
            if not bak.exists():
                shutil.copy2(cfg, bak)
                result["backups"].append(str(bak))

            to_add: list[str] = []
            if not has_data:
                to_add.append(data_line)
            if not has_content:
                to_add.append(content_line)

            sep = "" if (not raw or raw.endswith("\n")) else "\n"
            updated = raw + sep + "\n".join(to_add) + "\n"
            tmp = cfg.with_suffix(cfg.suffix + ".tmp")
            tmp.write_text(updated, encoding="utf-8")
            tmp.replace(cfg)
            result["updated_cfgs"].append(str(cfg))
        except OSError:
            pass

    return result


def ensure_mwse_bridge(
    *,
    mwse_mods_dirs: list[Path] | None = None,
    extras_src_dir: Path | None = None,
) -> dict[str, Any]:
    r"""Auto-deploy MWSE Lua bridge when <Morrowind>\Data Files\MWSE\mods\ exists."""
    src_file = (extras_src_dir or _default_extras_dir()) / "mwse" / "MWSE" / "mods" / "LegacyAchievements" / "main.lua"
    result: dict[str, Any] = {"deployed_paths": []}
    if not src_file.is_file():
        return result

    if mwse_mods_dirs is None:
        mwse_mods_dirs = [
            lib / "steamapps" / "common" / "Morrowind" / "Data Files" / "MWSE" / "mods"
            for lib in _steam_library_roots()
        ]

    for mods_dir in mwse_mods_dirs:
        if not mods_dir.is_dir():
            continue
        dst = mods_dir / "LegacyAchievements" / "main.lua"
        try:
            if _copy_if_changed(src_file, dst):
                result["deployed_paths"].append(str(dst))
        except OSError:
            pass
    return result


# ---------------------------------------------------------------------------
# Live Tracker (All 50 Achievements via Memory + Lua Bridges + Save-Diff)
# ---------------------------------------------------------------------------


def _default_state_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        return base / "LegacyAchievements" / "morrowind_state.json"
    return Path.home() / ".local" / "share" / "LegacyAchievements" / "morrowind_state.json"


def _match_silt_strider_port(cell_name: str) -> str | None:
    low = (cell_name or "").strip().lower()
    if not low:
        return None
    for port in SILT_STRIDER_PORTS:
        if low == port or low.startswith(port + ",") or low.startswith(port + " "):
            return port
    return None


def _total_game_hours(parsed: dict[str, Any]) -> float:
    globs = parsed.get("globals", {})
    days = float(globs.get("dayspassed", 0.0))
    hour = float(globs.get("gamehour", 0.0))
    return days * 24.0 + hour


class MorrowindLiveTracker:
    """Tracks ALL 50 Morrowind achievements live mid-gameplay across:
      - Layer 3: Vanilla Steam Morrowind.exe (1.6.1820) read-only live memory snapshots
      - Layer 2: Auto-deployed OpenMW & MWSE read-only Lua telemetry bridges
      - Layer 1: Consecutive .ess/.omwsave save-diff fallback
    """

    def __init__(self, state_path: Path | None = None) -> None:
        self.state_path = state_path or _default_state_path()
        self.state: dict[str, Any] = self._load_state()
        self._log_offsets: dict[str, int] = {}
        self._live_emitted: set[str] = set()
        self._mem_rt: dict[str, dict[str, Any]] = {}
        self._lua_state: dict[str, dict[str, Any]] = {}

    def _load_state(self) -> dict[str, Any]:
        try:
            if self.state_path.is_file():
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    raw.setdefault("characters", {})
                    return raw
        except Exception:
            pass
        return {"characters": {}}

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError:
            pass

    def _char_bucket(self, char_name: str) -> dict[str, Any]:
        key = (char_name or "default").strip().lower() or "default"
        chars = self.state.setdefault("characters", {})
        bucket = chars.get(key)
        if not isinstance(bucket, dict):
            bucket = {
                "cliff_racer_history": [],
                "silt_strider_ports": [],
                "blind_courier_active": False,
                "blind_courier_steps": 0,
                "last_snapshot": None,
            }
            chars[key] = bucket
        return bucket

    def _rt_bucket(self, char_name: str) -> dict[str, Any]:
        key = (char_name or "default").strip().lower() or "default"
        rt = self._mem_rt.get(key)
        if rt is None:
            rt = {
                "icarian_active": False,
                "icarian_airborne": False,
                "icarian_armed_ts": 0.0,
                "blind_courier_active": False,
                "last_cell": "",
                "last_hours": None,
                "last_pos": None,
                "last_cr_kills": None,
                "cr_window": [],
                "visited_cells": set(),
                "visited_coords": set(),
            }
            self._mem_rt[key] = rt
        return rt

    def _lua_bucket(self, char_name: str) -> dict[str, Any]:
        key = (char_name or "default").strip().lower() or "default"
        st = self._lua_state.get(key)
        if st is None:
            st = {
                "player_level": 1,
                "max_skill": 0,
                "factions": {},
                "globals": {},
                "quests": {},
                "kills": {},
                "inventory": {},
                "visited_cells": set(),
                "visited_coords": set(),
            }
            self._lua_state[key] = st
        return st

    def _emit_once(self, unlocks: list[tuple[str, str]], slug: str, reason: str) -> None:
        if slug not in self._live_emitted:
            self._live_emitted.add(slug)
            unlocks.append((slug, reason))

    def _eval_all_milestone_rules(self, parsed: dict[str, Any], *, prefix: str = "") -> list[tuple[str, str]]:
        unlocks: list[tuple[str, str]] = []
        for item in ACHIEVEMENTS_SPEC:
            if item.get("tracking_mode") != "save":
                continue
            slug = item["slug"]
            if slug in self._live_emitted:
                continue
            ok, reason = _eval_rule(item["rule"], parsed)
            if ok:
                self._emit_once(unlocks, slug, f"{prefix}{reason}" if prefix else reason)
        return unlocks

    def observe_live_snapshot(self, snap: dict[str, Any], timestamp: float | None = None) -> list[tuple[str, str]]:
        """Layer 3: Evaluate ALL 50 achievements from a live Morrowind.exe memory snapshot."""
        now = float(timestamp if timestamp is not None else time.time())
        unlocks: list[tuple[str, str]] = []
        char_name = str(snap.get("player_name") or "default")
        bucket = self._char_bucket(char_name)
        rt = self._rt_bucket(char_name)
        dirty_state = False

        # Accumulate visited cells/coords across the live session for exploration rules
        cur_cell = str(snap.get("current_cell") or "").strip().lower()
        if cur_cell:
            rt["visited_cells"].add(cur_cell)
        for c in snap.get("visited_cells", ()):
            if c:
                rt["visited_cells"].add(str(c).lower())
        for xy in snap.get("visited_coords", ()):
            rt["visited_coords"].add((int(xy[0]), int(xy[1])))

        eval_view = dict(snap)
        eval_view["visited_cells"] = rt["visited_cells"]
        eval_view["visited_coords"] = rt["visited_coords"]
        unlocks.extend(self._eval_all_milestone_rules(eval_view, prefix="Live RAM: "))

        # --- Action 1: Feathers in the Ash (10 Cliff Racers in <= 300s) ---
        kills = snap.get("kills", {})
        cr_kills = sum(int(kills.get(cid, 0)) for cid in CLIFF_RACER_IDS)
        prev_cr = rt["last_cr_kills"]
        if prev_cr is not None and cr_kills < prev_cr:
            # Save reload decreased kill count -> reset rolling window cleanly
            rt["cr_window"] = [[now, cr_kills]]
        else:
            win: list[list[Any]] = rt["cr_window"]
            if not win or win[-1][1] != cr_kills:
                win.append([now, cr_kills])
            win = [e for e in win if now - float(e[0]) <= 300.0]
            rt["cr_window"] = win[-128:]
            if len(win) >= 2:
                delta_k = cr_kills - min(int(e[1]) for e in win)
                if delta_k >= 10:
                    self._emit_once(unlocks, "feathers-in-the-ash", f"Live RAM: killed {delta_k} Cliff Racers within 5 minutes")
        rt["last_cr_kills"] = cr_kills

        # --- Action 2: Wizardfall (Jump >= 900 -> airborne -> land alive with HP > 0) ---
        jump_eff = int(snap.get("jump_effect", 0))
        is_airborne = bool(snap.get("is_jumping")) or bool(snap.get("is_falling")) or float(snap.get("vel_z", 0.0)) > 200.0
        hp = float(snap.get("player_health", 0.0))
        if jump_eff >= 900:
            rt["icarian_active"] = True
            rt["icarian_armed_ts"] = now
        if rt["icarian_active"]:
            if is_airborne:
                rt["icarian_airborne"] = True
            elif rt["icarian_airborne"]:
                rt["icarian_active"] = False
                rt["icarian_airborne"] = False
                if hp > 0.0:
                    self._emit_once(unlocks, "wizardfall", "Live RAM: survived Scroll of Icarian Flight landing")
            elif now - float(rt["icarian_armed_ts"]) > 20.0:
                rt["icarian_active"] = False

        # --- Action 3: Blind Courier (Caldera -> Ald'ruhn on foot wearing Boots of Blinding Speed) ---
        equipped = {str(x).lower() for x in snap.get("equipped_items", ())}
        wearing_boots = BOOTS_OF_BLINDING_SPEED_ID in equipped
        total_hours = float(snap.get("total_game_hours", _total_game_hours(snap)))
        is_traveling = bool(snap.get("player_is_traveling", False))
        prev_cell = str(rt["last_cell"] or "")
        prev_hours = rt["last_hours"]
        delta_hours = (total_hours - float(prev_hours)) if prev_hours is not None else 0.0

        pos = (float(snap.get("pos_x", 0.0)), float(snap.get("pos_y", 0.0)), float(snap.get("pos_z", 0.0)))
        prev_pos = rt["last_pos"]
        teleported_far = False
        if prev_pos is not None and not snap.get("is_interior", False):
            dx = pos[0] - prev_pos[0]
            dy = pos[1] - prev_pos[1]
            if math.hypot(dx, dy) > 12000.0:
                teleported_far = True

        if not wearing_boots:
            rt["blind_courier_active"] = False
        else:
            if cur_cell.startswith("caldera"):
                rt["blind_courier_active"] = True
            elif rt["blind_courier_active"]:
                if is_traveling or teleported_far or delta_hours < 0.0 or delta_hours > 2.5:
                    rt["blind_courier_active"] = False
                elif cur_cell.startswith("ald'ruhn"):
                    self._emit_once(unlocks, "blind-courier", "Live RAM: walked Caldera to Ald'ruhn in Boots of Blinding Speed")
                    rt["blind_courier_active"] = False

        # --- Action 4: Caravan Circuit (Silt Strider departure from all 9 ports) ---
        if cur_cell and prev_cell and cur_cell != prev_cell:
            prev_port = _match_silt_strider_port(prev_cell)
            cur_port = _match_silt_strider_port(cur_cell)
            if prev_port and cur_port and prev_port != cur_port:
                if is_traveling or (1.0 <= delta_hours <= 14.0):
                    ports = set(bucket.get("silt_strider_ports", []))
                    if prev_port not in ports:
                        ports.add(prev_port)
                        bucket["silt_strider_ports"] = sorted(ports)
                        dirty_state = True
                    if len(ports) >= len(SILT_STRIDER_PORTS):
                        self._emit_once(unlocks, "caravan-circuit", "Live RAM: used a silt strider at all 9 Vvardenfell ports")

        if cur_cell:
            rt["last_cell"] = cur_cell
        rt["last_hours"] = total_hours
        rt["last_pos"] = pos
        if dirty_state:
            self._save_state()
        return unlocks

    def observe_save(self, parsed: dict[str, Any], timestamp: float | None = None) -> list[tuple[str, str]]:
        """Layer 1: Evaluate the 4 live-action achievements by diffing consecutive saves."""
        now = float(timestamp if timestamp is not None else time.time())
        unlocks: list[tuple[str, str]] = []
        char_name = parsed.get("player_name", "") or "default"
        bucket = self._char_bucket(char_name)

        kills = parsed.get("kills", {})
        cr_kills = sum(int(kills.get(cid, 0)) for cid in CLIFF_RACER_IDS)
        inv = parsed.get("inventory", {})
        icarian_cnt = int(inv.get("sc_icarianflight", 0))
        gold = int(inv.get("gold_001", 0))
        cur_cell = (parsed.get("current_cell") or "").strip().lower()
        health = float(parsed.get("player_health", 1.0))
        total_hours = _total_game_hours(parsed)
        has_boots = (BOOTS_OF_BLINDING_SPEED_ID in parsed.get("equipped_items", set())) or (int(inv.get(BOOTS_OF_BLINDING_SPEED_ID, 0)) > 0)

        # 1. Feathers in the Ash: 10 Cliff Racers within 300s rolling window
        hist: list[list[Any]] = bucket.setdefault("cliff_racer_history", [])
        hist.append([now, cr_kills])
        hist = [entry for entry in hist if now - float(entry[0]) <= 300.0]
        bucket["cliff_racer_history"] = hist[-64:]
        if len(hist) >= 2:
            min_kills_in_window = min(int(e[1]) for e in hist)
            if cr_kills - min_kills_in_window >= 10:
                unlocks.append(("feathers-in-the-ash", f"Killed {cr_kills - min_kills_in_window} Cliff Racers within 5 minutes"))

        prev = bucket.get("last_snapshot")
        if isinstance(prev, dict):
            prev_icarian = int(prev.get("icarian_cnt", 0))
            prev_cell = str(prev.get("cell", ""))
            prev_hours = float(prev.get("total_hours", 0.0))
            prev_gold = int(prev.get("gold", 0))
            delta_hours = total_hours - prev_hours

            # 2. Wizardfall: Scroll of Icarian Flight consumed + survived landing in a new cell/location
            if prev_icarian > icarian_cnt and health > 0.0 and cur_cell and cur_cell != prev_cell:
                unlocks.append(("wizardfall", f"Used Scroll of Icarian Flight and survived landing in '{cur_cell}'"))

            # 3. Blind Courier: On-foot journey Caldera -> Ald'ruhn with Boots of Blinding Speed
            if has_boots:
                if cur_cell.startswith("caldera"):
                    bucket["blind_courier_active"] = True
                    bucket["blind_courier_steps"] = 0
                elif bucket.get("blind_courier_active"):
                    if delta_hours < 0 or delta_hours > 4.0:
                        bucket["blind_courier_active"] = False
                        bucket["blind_courier_steps"] = 0
                    elif cur_cell.startswith("ald'ruhn"):
                        if bucket.get("blind_courier_steps", 0) >= 1 or (0.0 <= delta_hours <= 3.0 and gold >= prev_gold):
                            unlocks.append(("blind-courier", "Traveled on foot from Caldera to Ald'ruhn in Boots of Blinding Speed"))
                            bucket["blind_courier_active"] = False
                    elif cur_cell != prev_cell:
                        bucket["blind_courier_steps"] = int(bucket.get("blind_courier_steps", 0)) + 1
            else:
                bucket["blind_courier_active"] = False
                bucket["blind_courier_steps"] = 0

            # 4. Caravan Circuit: Silt Strider port-to-port transition across all 9 ports
            prev_port = _match_silt_strider_port(prev_cell)
            cur_port = _match_silt_strider_port(cur_cell)
            if prev_port and cur_port and prev_port != cur_port:
                gold_paid = prev_gold - gold
                if 1.0 <= delta_hours <= 14.0 and 1 <= gold_paid <= 120:
                    ports = set(bucket.get("silt_strider_ports", []))
                    ports.add(prev_port)
                    bucket["silt_strider_ports"] = sorted(ports)
                    if len(ports) >= len(SILT_STRIDER_PORTS):
                        unlocks.append(("caravan-circuit", "Used a silt strider at all 9 Vvardenfell ports"))
        else:
            if has_boots and cur_cell.startswith("caldera"):
                bucket["blind_courier_active"] = True
                bucket["blind_courier_steps"] = 0

        bucket["last_snapshot"] = {
            "timestamp": now,
            "cell": cur_cell,
            "icarian_cnt": icarian_cnt,
            "gold": gold,
            "total_hours": total_hours,
            "cr_kills": cr_kills,
        }
        self._save_state()
        return unlocks

    def process_telemetry_event(self, ev: dict[str, Any]) -> list[tuple[str, str]]:
        """Layer 2: Process a structured JSON event from the auto-deployed OpenMW or MWSE Lua bridge."""
        unlocks: list[tuple[str, str]] = []
        ev_type = str(ev.get("event", "")).strip().lower()
        char_name = str(ev.get("character", "") or "default")
        bucket = self._char_bucket(char_name)
        dirty = False

        if ev_type in ("feathers_in_the_ash", "feathers-in-the-ash"):
            self._emit_once(unlocks, "feathers-in-the-ash", "Lua bridge: 10 Cliff Racers killed within 5 minutes")
        elif ev_type == "cliff_racer_kill":
            ts = float(ev.get("ts", time.time()))
            ts_list: list[float] = bucket.setdefault("lua_cliff_racer_ts", [])
            ts_list.append(ts)
            ts_list = [t for t in ts_list if ts - float(t) <= 300.0]
            bucket["lua_cliff_racer_ts"] = ts_list[-32:]
            dirty = True
            if len(ts_list) >= 10:
                self._emit_once(unlocks, "feathers-in-the-ash", "Lua bridge: 10 Cliff Racers killed within 5 minutes")
        elif ev_type == "wizardfall":
            self._emit_once(unlocks, "wizardfall", "Lua bridge: survived Scroll of Icarian Flight landing")
        elif ev_type in ("blind_courier", "blind-courier"):
            self._emit_once(unlocks, "blind-courier", "Lua bridge: walked Caldera to Ald'ruhn in Boots of Blinding Speed")
        elif ev_type in ("caravan_circuit", "caravan-circuit"):
            self._emit_once(unlocks, "caravan-circuit", "Lua bridge: used a silt strider at all 9 ports")
        elif ev_type == "silt_strider_port":
            port = _match_silt_strider_port(str(ev.get("port", "")))
            if port:
                ports = set(bucket.get("silt_strider_ports", []))
                ports.add(port)
                bucket["silt_strider_ports"] = sorted(ports)
                dirty = True
                if len(ports) >= len(SILT_STRIDER_PORTS):
                    self._emit_once(unlocks, "caravan-circuit", "Lua bridge: used a silt strider at all 9 ports")
        elif ev_type == "snapshot":
            lst = self._lua_bucket(char_name)
            if "player_level" in ev:
                lst["player_level"] = int(ev["player_level"])
            if "max_skill" in ev:
                lst["max_skill"] = max(int(lst["max_skill"]), int(ev["max_skill"]))
            if isinstance(ev.get("factions"), dict):
                for k, v in ev["factions"].items():
                    if isinstance(v, dict):
                        lst["factions"][str(k).lower()] = {
                            "rank": int(v.get("rank", 0)),
                            "expelled": bool(v.get("expelled", False)),
                        }
            if isinstance(ev.get("globals"), dict):
                for k, v in ev["globals"].items():
                    lst["globals"][str(k).lower()] = float(v)
            if isinstance(ev.get("quests"), dict):
                for k, v in ev["quests"].items():
                    qk = str(k).lower()
                    lst["quests"][qk] = max(int(lst["quests"].get(qk, 0)), int(v))
            if isinstance(ev.get("inventory"), dict):
                lst["inventory"] = {str(k).lower(): int(v) for k, v in ev["inventory"].items()}
            if isinstance(ev.get("kills"), dict):
                for k, v in ev["kills"].items():
                    kk = str(k).lower()
                    lst["kills"][kk] = max(int(lst["kills"].get(kk, 0)), int(v))
            cell = str(ev.get("current_cell") or "").strip().lower()
            if cell:
                lst["visited_cells"].add(cell)
            if ev.get("is_exterior"):
                lst["visited_coords"].add((int(ev.get("grid_x", 0)), int(ev.get("grid_y", 0))))
            unlocks.extend(self._eval_all_milestone_rules(lst, prefix="Lua bridge: "))
        elif ev_type == "globals":
            lst = self._lua_bucket(char_name)
            if isinstance(ev.get("globals"), dict):
                for k, v in ev["globals"].items():
                    lst["globals"][str(k).lower()] = float(v)
                unlocks.extend(self._eval_all_milestone_rules(lst, prefix="Lua bridge: "))
        elif ev_type == "kill":
            actor = str(ev.get("actor") or "").strip().lower()
            if actor:
                lst = self._lua_bucket(char_name)
                lst["kills"][actor] = int(lst["kills"].get(actor, 0)) + 1
                unlocks.extend(self._eval_all_milestone_rules(lst, prefix="Lua bridge: "))
        elif ev_type == "unlock":
            slug = str(ev.get("slug") or "").strip().lower()
            if slug and any(a["slug"] == slug for a in ACHIEVEMENTS_SPEC):
                self._emit_once(unlocks, slug, str(ev.get("reason") or "Lua bridge unlock"))

        if dirty:
            self._save_state()
        return unlocks

    def poll_telemetry_files(self, log_paths: list[Path]) -> list[tuple[str, str]]:
        """Tail OpenMW openmw.log and MWSE morrowind_events.jsonl for [LA_EVENT] / JSON lines."""
        unlocks: list[tuple[str, str]] = []
        for path in log_paths:
            if not path.is_file():
                continue
            key = str(path)
            try:
                size = path.stat().st_size
                offset = self._log_offsets.get(key, 0)
                if size < offset:
                    offset = 0
                if size == offset:
                    continue
                with path.open("rb") as fh:
                    fh.seek(offset)
                    chunk = fh.read(size - offset)
                self._log_offsets[key] = size
            except OSError:
                continue

            for raw_line in chunk.decode("utf-8", errors="ignore").splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                json_str: str | None = None
                if "[LA_EVENT]" in line:
                    json_str = line.split("[LA_EVENT]", 1)[1].strip()
                elif line.startswith("{") and line.endswith("}"):
                    json_str = line
                if not json_str:
                    continue
                try:
                    ev = json.loads(json_str)
                except json.JSONDecodeError:
                    continue
                if isinstance(ev, dict):
                    unlocks.extend(self.process_telemetry_event(ev))
        return unlocks


# ---------------------------------------------------------------------------
# Steam library & OpenMW path discovery
# ---------------------------------------------------------------------------


def _steam_library_roots() -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        k = str(p).lower()
        if k not in seen and p.is_dir():
            seen.add(k)
            roots.append(p)

    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
            Path(r"C:\Steam"),
            Path(r"D:\SteamLibrary"),
            Path(r"E:\SteamLibrary"),
        ]
    else:
        home = Path.home()
        candidates = [
            home / ".local" / "share" / "Steam",
            home / ".steam" / "steam",
            home / ".steam" / "root",
        ]

    for base in candidates:
        _add(base)
        vdf = base / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                txt = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                    lib = Path(m.group(1).replace("\\\\", "\\"))
                    _add(lib)
            except OSError:
                pass
    return roots


class MorrowindAdapter(GameAdapter):
    """Dual-engine adapter for The Elder Scrolls III: Morrowind GOTY (22320)."""

    appid = APPID
    title = "The Elder Scrolls III: Morrowind"
    short_name = "Morrowind"
    process_names = ("morrowind.exe", "openmw.exe")
    default_test_slug = "on-caiuss-business"
    catalog = CATALOG
    detection_status = "verified"

    def __init__(
        self,
        state_path: Path | None = None,
        telemetry_paths: list[Path] | None = None,
        memory_backend: MorrowindMemoryBackend | None = None,
        auto_install_bridges: bool = True,
    ) -> None:
        self.live_tracker = MorrowindLiveTracker(state_path=state_path)
        self._custom_telemetry_paths = telemetry_paths
        self.memory_poller = MorrowindMemoryPoller(backend=memory_backend)
        self._bridges_checked = False
        if auto_install_bridges:
            self.ensure_bridges_installed()

    def ensure_bridges_installed(self) -> dict[str, Any]:
        """Idempotently auto-deploy OpenMW & MWSE read-only Lua bridges when installed."""
        self._bridges_checked = True
        return {
            "openmw": ensure_openmw_bridge(),
            "mwse": ensure_mwse_bridge(),
        }

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        seen = {str(p).lower() for p in out}

        def _add(p: Path) -> None:
            k = str(p).lower()
            if k not in seen:
                seen.add(k)
                out.append(p)

        # 1. Vanilla Steam Morrowind (.ess)
        for lib in _steam_library_roots():
            _add(lib / "steamapps" / "common" / "Morrowind" / "Saves")
        if sys.platform == "win32":
            local_appdata = os.environ.get("LOCALAPPDATA", "")
            if local_appdata:
                _add(
                    Path(local_appdata)
                    / "VirtualStore"
                    / "Program Files (x86)"
                    / "Steam"
                    / "steamapps"
                    / "common"
                    / "Morrowind"
                    / "Saves"
                )
            userprofile = Path(os.environ.get("USERPROFILE", str(Path.home())))
            # 2. OpenMW (.omwsave)
            _add(userprofile / "Documents" / "My Games" / "OpenMW" / "saves")
            _add(userprofile / "OneDrive" / "Documents" / "My Games" / "OpenMW" / "saves")
        else:
            home = Path.home()
            _add(home / ".local" / "share" / "openmw" / "saves")
            _add(home / "Documents" / "My Games" / "OpenMW" / "saves")

        return out

    def telemetry_paths(self) -> list[Path]:
        if self._custom_telemetry_paths is not None:
            return list(self._custom_telemetry_paths)
        paths: list[Path] = []
        if sys.platform == "win32":
            userprofile = Path(os.environ.get("USERPROFILE", str(Path.home())))
            local_appdata = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            paths.extend(
                [
                    userprofile / "Documents" / "My Games" / "OpenMW" / "openmw.log",
                    userprofile / "OneDrive" / "Documents" / "My Games" / "OpenMW" / "openmw.log",
                    local_appdata / "LegacyAchievements" / "morrowind_events.jsonl",
                ]
            )
        else:
            home = Path.home()
            paths.extend(
                [
                    home / ".config" / "openmw" / "openmw.log",
                    home / ".local" / "share" / "LegacyAchievements" / "morrowind_events.jsonl",
                ]
            )
        return paths

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        found: list[Path] = []
        seen: set[str] = set()
        for d in self.save_dirs(extra_dirs):
            if not d.is_dir():
                continue
            try:
                for p in d.rglob("*"):
                    if p.is_file() and p.suffix.lower() in (".ess", ".omwsave"):
                        k = str(p).lower()
                        if k not in seen:
                            seen.add(k)
                            found.append(p)
            except OSError:
                pass
        found.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
        return found

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        fmt = detect_save_format(data)
        if fmt is None:
            return None
        try:
            if fmt == "ess":
                return parse_ess(data)
            if fmt == "omwsave":
                return parse_omwsave(data)
        except (ValueError, struct.error):
            return None
        return None

    def evaluate_save_unlocks(
        self,
        parsed: dict[str, Any],
        *,
        timestamp: float | None = None,
        enable_live_diff: bool = True,
    ) -> list[tuple[str, str]]:
        unlocks: list[tuple[str, str]] = []
        for item in ACHIEVEMENTS_SPEC:
            if item.get("tracking_mode") != "save":
                continue
            ok, reason = _eval_rule(item["rule"], parsed)
            if ok:
                unlocks.append((item["slug"], reason))
        if enable_live_diff:
            unlocks.extend(self.live_tracker.observe_save(parsed, timestamp=timestamp))
        return unlocks

    def poll_telemetry(self, *, timestamp: float | None = None) -> list[tuple[str, str]]:
        unlocks: list[tuple[str, str]] = []
        # 1. Vanilla Steam Morrowind.exe (1.6.1820) read-only live memory
        try:
            snap = self.memory_poller.read_snapshot()
            if snap is not None:
                unlocks.extend(self.live_tracker.observe_live_snapshot(snap, timestamp=timestamp))
        except Exception:
            pass
        # 2. Auto-deployed OpenMW & MWSE Lua telemetry bridges
        unlocks.extend(self.live_tracker.poll_telemetry_files(self.telemetry_paths()))
        return unlocks

    def format_save(self, parsed: dict[str, Any]) -> str:
        fmt = parsed.get("format", "?")
        ver = parsed.get("format_version", 0)
        name = parsed.get("player_name") or "?"
        lvl = parsed.get("player_level", 0)
        cell = parsed.get("current_cell") or "?"
        max_sk = parsed.get("max_skill", 0)
        n_fac = len(parsed.get("factions", {}))
        n_q = len(parsed.get("quests", {}))
        return f"[{fmt} v{ver}] {name} Lv.{lvl} @ {cell} (maxSkill={max_sk}, factions={n_fac}, quests={n_q})"
