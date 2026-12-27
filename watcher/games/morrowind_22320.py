r"""The Elder Scrolls III: Morrowind GOTY Edition (Steam AppID 22320) dual-engine adapter.

Supports BOTH:
  1. Vanilla Steam Morrowind.exe / MGE XE / MWSE (.ess saves)
  2. OpenMW (.omwsave saves, format versions 0.39 - 0.50+)

Tracking architecture:
  - 46 of 50 achievements: 100% pure read-only binary save-file parsing (.ess & .omwsave),
    retroactively unlocking milestones on existing playthroughs with zero mods.
  - 4 of 50 live-action achievements (Caravan Circuit, Feathers in the Ash, Wizardfall,
    Blind Courier):
      * Layer 1 (zero-mod default): built-in save-diff tracking across consecutive saves,
        persisted cleanly in local watcher state.
      * Layer 2 (optional read-only Lua telemetry bridge): auto-tails OpenMW openmw.log
        ('[LA_EVENT] {...}') and MWSE '%LOCALAPPDATA%\LegacyAchievements\morrowind_events.jsonl'
        for instant mid-gameplay triggers without pressing quicksave.
"""

from __future__ import annotations

import json
import os
import re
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
    """Tracks the 4 live-action Morrowind achievements via Layer 1 save-diff + Layer 2 Lua telemetry."""

    def __init__(self, state_path: Path | None = None) -> None:
        self.state_path = state_path or _default_state_path()
        self.state: dict[str, Any] = self._load_state()
        self._log_offsets: dict[str, int] = {}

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
        boots_id = "boots of blinding speed[unique]"
        has_boots = (boots_id in parsed.get("equipped_items", set())) or (int(inv.get(boots_id, 0)) > 0)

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
                    # Reject fast-travel time jumps (> 4 in-game hours between consecutive saves)
                    if delta_hours < 0 or delta_hours > 4.0:
                        bucket["blind_courier_active"] = False
                        bucket["blind_courier_steps"] = 0
                    elif cur_cell.startswith("ald'ruhn"):
                        # Require at least 1 intermediate step or short walk time (< 4h) and no gold fare drop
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
        """Layer 2: Process a structured JSON event from the optional OpenMW or MWSE Lua bridge."""
        unlocks: list[tuple[str, str]] = []
        ev_type = str(ev.get("event", "")).strip().lower()
        char_name = str(ev.get("character", "") or "default")
        bucket = self._char_bucket(char_name)

        if ev_type in ("feathers_in_the_ash", "feathers-in-the-ash"):
            unlocks.append(("feathers-in-the-ash", "Lua bridge: 10 Cliff Racers killed within 5 minutes"))
        elif ev_type == "cliff_racer_kill":
            ts = float(ev.get("ts", time.time()))
            ts_list: list[float] = bucket.setdefault("lua_cliff_racer_ts", [])
            ts_list.append(ts)
            ts_list = [t for t in ts_list if ts - float(t) <= 300.0]
            bucket["lua_cliff_racer_ts"] = ts_list[-32:]
            if len(ts_list) >= 10:
                unlocks.append(("feathers-in-the-ash", "Lua bridge: 10 Cliff Racers killed within 5 minutes"))
        elif ev_type == "wizardfall":
            unlocks.append(("wizardfall", "Lua bridge: survived Scroll of Icarian Flight landing"))
        elif ev_type in ("blind_courier", "blind-courier"):
            unlocks.append(("blind-courier", "Lua bridge: walked Caldera to Ald'ruhn in Boots of Blinding Speed"))
        elif ev_type in ("caravan_circuit", "caravan-circuit"):
            unlocks.append(("caravan-circuit", "Lua bridge: used a silt strider at all 9 ports"))
        elif ev_type == "silt_strider_port":
            port = _match_silt_strider_port(str(ev.get("port", "")))
            if port:
                ports = set(bucket.get("silt_strider_ports", []))
                ports.add(port)
                bucket["silt_strider_ports"] = sorted(ports)
                if len(ports) >= len(SILT_STRIDER_PORTS):
                    unlocks.append(("caravan-circuit", "Lua bridge: used a silt strider at all 9 ports"))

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

    def __init__(self, state_path: Path | None = None, telemetry_paths: list[Path] | None = None) -> None:
        self.live_tracker = MorrowindLiveTracker(state_path=state_path)
        self._custom_telemetry_paths = telemetry_paths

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

    def poll_telemetry(self) -> list[tuple[str, str]]:
        return self.live_tracker.poll_telemetry_files(self.telemetry_paths())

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
