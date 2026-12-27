r"""Syberia (Steam AppID 46500) adapter.

Save polling, persistent per-playthrough collections, play-time tracking and
read-only detection of the ending video.
"""

from __future__ import annotations

import copy
import ctypes
import datetime
import hashlib
import json
import math
import os
import re
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path, PureWindowsPath
from typing import Any

if __package__:
    from .base import GameAdapter
else:
    class GameAdapter:
        """Minimal standalone base; the installed adapter uses games.base."""

        def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
            out: list[Path] = []
            seen: set[str] = set()
            for raw in extra_dirs or []:
                p = Path(os.path.expandvars(str(raw)))
                if str(p).lower() not in seen:
                    seen.add(str(p).lower())
                    out.append(p)
            return out


APPID = 46500
TIME_LIMIT = 21600
PROCESS_NAMES = ("syberia.exe", "game.exe")
ENDING_RE = re.compile(r"(?:^|[\\/])c11_fin(?:\.(?:syb|bik|mpg|mpeg))$", re.I)
SAVE_RE = re.compile(r"save.*\.(?:sav|save)", re.I)
DIAGNOSTIC_VARIABLES = (
    "vStreetVisited", "vDiaNotaire", "bUnivCours", "c1stTimeCitSpace",
    "gCurrentWorld", "cHelena", "bLivreAmerzone",
)

CATALOG = {'welcome_to_valadilene': {'slug': 'welcome_to_valadilene',
                           'title': 'Welcome to Valadilene',
                           'description': 'Finish preparing for your arrival in Valadilene',
                           'points': 60,
                           'category': 'Story',
                           'order': 0,
                           'hidden': True,
                           'icon': 'icons/46500/welcome_to_valadilene.png',
                           'lockedIcon': 'icons/46500/locked/welcome_to_valadilene.png'},
 'legacy_of_kate': {'slug': 'legacy_of_kate',
                    'title': 'Legacy of Kate',
                    'description': 'Familiarize yourself with the Voralberg will',
                    'points': 60,
                    'category': 'Story',
                    'order': 1,
                    'hidden': True,
                    'icon': 'icons/46500/legacy_of_kate.png',
                    'lockedIcon': 'icons/46500/locked/legacy_of_kate.png'},
 'graduate': {'slug': 'graduate',
              'title': 'Graduate',
              'description': "Solve all the Barrockstadt University's problems",
              'points': 60,
              'category': 'Story',
              'order': 2,
              'hidden': True,
              'icon': 'icons/46500/graduate.png',
              'lockedIcon': 'icons/46500/locked/graduate.png'},
 'all_quiet_on_the_eastern_front': {'slug': 'all_quiet_on_the_eastern_front',
                                    'title': 'All quiet on the Eastern front',
                                    'description': 'Arrive at the space station',
                                    'points': 60,
                                    'category': 'Story',
                                    'order': 3,
                                    'hidden': True,
                                    'icon': 'icons/46500/all_quiet_on_the_eastern_front.png',
                                    'lockedIcon': 'icons/46500/locked/all_quiet_on_the_eastern_front.png'},
 'a_space_odyssey': {'slug': 'a_space_odyssey',
                     'title': 'A space odyssey',
                     'description': "Get the zeppelin off the ground with Boris' help",
                     'points': 60,
                     'category': 'Story',
                     'order': 4,
                     'hidden': True,
                     'icon': 'icons/46500/a_space_odyssey.png',
                     'lockedIcon': 'icons/46500/locked/a_space_odyssey.png'},
 'the_origin': {'slug': 'the_origin',
                'title': 'The origin',
                'description': 'Talk to Helena',
                'points': 60,
                'category': 'Story',
                'order': 5,
                'hidden': True,
                'icon': 'icons/46500/the_origin.png',
                'lockedIcon': 'icons/46500/locked/the_origin.png'},
 'the_great_escape': {'slug': 'the_great_escape',
                      'title': 'The great escape',
                      'description': 'Return to Aralbald and escape from the thief',
                      'points': 60,
                      'category': 'Story',
                      'order': 6,
                      'hidden': True,
                      'icon': 'icons/46500/the_great_escape.png',
                      'lockedIcon': 'icons/46500/locked/the_great_escape.png'},
 'memory_of_the_amerzone': {'slug': 'memory_of_the_amerzone',
                            'title': 'Memory of the Amerzone',
                            'description': 'Find an Amerzone speaking book',
                            'points': 60,
                            'category': 'Collectibles',
                            'order': 7,
                            'hidden': False,
                            'icon': 'icons/46500/memory_of_the_amerzone.png',
                            'lockedIcon': 'icons/46500/locked/memory_of_the_amerzone.png'},
 'music_box': {'slug': 'music_box',
               'title': 'Music Box',
               'description': 'Listen to all the cylinders in the train',
               'points': 60,
               'category': 'Collectibles',
               'order': 8,
               'hidden': False,
               'icon': 'icons/46500/music_box.png',
               'lockedIcon': 'icons/46500/locked/music_box.png'},
 'on_the_way_to_syberia': {'slug': 'on_the_way_to_syberia',
                           'title': 'On the way to Syberia',
                           'description': 'Finish the game',
                           'points': 100,
                           'category': 'Story',
                           'order': 9,
                           'hidden': False,
                           'icon': 'icons/46500/on_the_way_to_syberia.png',
                           'lockedIcon': 'icons/46500/locked/on_the_way_to_syberia.png'},
 'gossip': {'slug': 'gossip',
            'title': 'Gossip',
            'description': 'Talk with every character',
            'points': 100,
            'category': 'Collectibles',
            'order': 10,
            'hidden': False,
            'icon': 'icons/46500/gossip.png',
            'lockedIcon': 'icons/46500/locked/gossip.png'},
 'snoop': {'slug': 'snoop',
           'title': 'Snoop',
           'description': 'Find all the game items',
           'points': 100,
           'category': 'Collectibles',
           'order': 11,
           'hidden': False,
           'icon': 'icons/46500/snoop.png',
           'lockedIcon': 'icons/46500/locked/snoop.png'},
 'old_school': {'slug': 'old_school',
                'title': 'Old School',
                'description': 'Finish the game in difficult mode in less than 6 hours',
                'points': 160,
                'category': 'Challenge',
                'order': 12,
                'hidden': False,
                'icon': 'icons/46500/old_school.png',
                'lockedIcon': 'icons/46500/locked/old_school.png'}}

RULES = {'welcome_to_valadilene': {'op': 'any',
                           'conditions': [{'variable': 'vStreetVisited', 'min': 1},
                                          {'visited_scene_range': [11000, 18999]}]},
 'legacy_of_kate': {'op': 'any',
                    'conditions': [{'variable': 'vDiaNotaire', 'min': 1},
                                   {'variable': 'vLettreAnna1', 'min': 1},
                                   {'inventory': 'vLettreAnna'}]},
 'graduate': {'op': 'any',
              'conditions': [{'variable': 'bUnivCours', 'min': 2},
                             {'variable': 'c1stTimeKomkolz', 'min': 1},
                             {'visited_scene_range': [30000, 34999]}]},
 'all_quiet_on_the_eastern_front': {'op': 'any',
                                    'conditions': [{'variable': 'c1stTimeCitSpace', 'min': 1},
                                                   {'visited_scene_range': [34000, 34999]}]},
 'a_space_odyssey': {'op': 'any',
                     'conditions': [{'variable': 'gCurrentWorld', 'min': 3},
                                    {'visited_scene_range': [41000, 44999]}]},
 'the_origin': {'variable': 'cHelena', 'min': 1},
 'the_great_escape': {'variable': 'gCurrentWorld', 'min': 5},
 'memory_of_the_amerzone': {'op': 'any',
                            'conditions': [{'variable': 'bLivreAmerzone', 'min': 1},
                                           {'inventory': 'bLivreAmerzone'}]},
 'music_box': {'op': 'all',
               'conditions': [{'variable': 'vCylindreVal', 'min': 2},
                              {'variable': 'vCylindreMusique', 'min': 2},
                              {'variable': 'bCylindreBarr', 'min': 2},
                              {'variable': 'bCylBarListened', 'min': 1},
                              {'variable': 'cCylindreCiteN', 'min': 2}]},
 'on_the_way_to_syberia': {'event': 'ending_started'},
 'gossip': {'op': 'collection',
            'entries': {'Innkeeper': {'op': 'any', 'conditions': [{'variable': 'vAubergiste', 'min': 1}]},
                        'Momo': {'variable': 'vMomo', 'min': 1},
                        'Notary': {'variable': 'vDiaNotaire', 'min': 1},
                        'Gardener automaton': {'dialogue_id': 27},
                        'Oscar': {'variable': 'vOscar', 'min': 1},
                        'Old man on the Valadilene bench': {'dialogue_id': 18},
                        'Barrockstadt station master': {'dialogue_id': 44},
                        'Student outside the university': {'dialogue_id': 38},
                        'Rectors': {'variable': 'bDirVisited', 'min': 1},
                        'Professor Cornelius Pons': {'variable': 'bPaleantologue', 'min': 1},
                        'Couple on the barge': {'dialogue_id': 32},
                        'Man in the library': {'dialogue_id': 51},
                        'Man on the library ladder': {'dialogue_id': 60},
                        'Captain Malatesta': {'dialogue_id': 46},
                        'Serguei Borodine': {'variable': 'cDirecteur', 'min': 1},
                        'Boris': {'variable': 'cCosmonaute', 'min': 1},
                        'Felix Smetana': {'variable': 'aMaitreHotelier', 'min': 1},
                        'Helena Romanski': {'variable': 'cHelena', 'min': 1},
                        'James': {'variable': 'aCloche', 'min': 2},
                        'Chess players in the spa': {'dialogue_id': 53},
                        'Hans Voralberg': {'event': 'ending_started'}}},
 'snoop': {'op': 'collection',
           'entries': {'vDepliantVal': {'op': 'any',
                                        'conditions': [{'inventory': 'vDepliantVal'},
                                                       {'collected_item': 'vDepliantVal'},
                                                       {'variable': 'vDepliantVal', 'min': 1}]},
                       'vEngrenage2': {'op': 'any',
                                       'conditions': [{'inventory': 'vEngrenage2'},
                                                      {'collected_item': 'vEngrenage2'},
                                                      {'variable': 'vEngrenage2', 'min': 1}]},
                       'vEngrenage3': {'op': 'any',
                                       'conditions': [{'inventory': 'vEngrenage3'},
                                                      {'collected_item': 'vEngrenage3'},
                                                      {'variable': 'vEngrenage3', 'min': 1}]},
                       'vEngrenage4': {'op': 'any',
                                       'conditions': [{'inventory': 'vEngrenage4'},
                                                      {'collected_item': 'vEngrenage4'},
                                                      {'variable': 'vEngrenage4', 'min': 1}]},
                       'vEngrenage1': {'op': 'any',
                                       'conditions': [{'inventory': 'vEngrenage1'},
                                                      {'collected_item': 'vEngrenage1'},
                                                      {'variable': 'vEngrenage1', 'min': 1}]},
                       'vFax1': {'op': 'any',
                                 'conditions': [{'inventory': 'vFax1'},
                                                {'collected_item': 'vFax1'},
                                                {'variable': 'vFax1', 'min': 1}]},
                       'vFax2': {'op': 'any',
                                 'conditions': [{'inventory': 'vFax2'},
                                                {'collected_item': 'vFax2'},
                                                {'variable': 'vFax2', 'min': 1}]},
                       'vJournalVal': {'op': 'any',
                                       'conditions': [{'inventory': 'vJournalVal'},
                                                      {'collected_item': 'vJournalVal'},
                                                      {'variable': 'vJournalVal', 'min': 1}]},
                       'vLettreAnna': {'op': 'any',
                                       'conditions': [{'inventory': 'vLettreAnna'},
                                                      {'collected_item': 'vLettreAnna'},
                                                      {'variable': 'vLettreAnna1', 'min': 1}]},
                       'vCleTelescopique': {'op': 'any',
                                            'conditions': [{'inventory': 'vCleTelescopique'},
                                                           {'collected_item': 'vCleTelescopique'},
                                                           {'variable': 'vCleTelescopique', 'min': 1}]},
                       'vCartePerfNoel': {'op': 'any',
                                          'conditions': [{'inventory': 'vCartePerfNoel'},
                                                         {'collected_item': 'vCartePerfNoel'},
                                                         {'variable': 'vCartePerfNoel', 'min': 1}]},
                       'vCartePerfMar': {'op': 'any',
                                         'conditions': [{'inventory': 'vCartePerfMar'},
                                                        {'collected_item': 'vCartePerfMar'},
                                                        {'variable': 'vCartePerfMar', 'min': 1}]},
                       'vCartePerfEnt': {'op': 'any',
                                         'conditions': [{'inventory': 'vCartePerfEnt'},
                                                        {'collected_item': 'vCartePerfEnt'},
                                                        {'variable': 'vCartePerfEnt', 'min': 1}]},
                       'vCartePerfPaq': {'op': 'any',
                                         'conditions': [{'inventory': 'vCartePerfPaq'},
                                                        {'collected_item': 'vCartePerfPaq'},
                                                        {'variable': 'vCartePerfPaq', 'min': 1}]},
                       'vCleCaveau': {'op': 'any',
                                      'conditions': [{'inventory': 'vCleCaveau'},
                                                     {'collected_item': 'vCleCaveau'},
                                                     {'variable': 'vCleCaveau', 'min': 1}]},
                       'vConfessionCure': {'op': 'any',
                                           'conditions': [{'inventory': 'vConfessionCure'},
                                                          {'collected_item': 'vConfessionCure'},
                                                          {'variable': 'vConfessionCure', 'min': 1}]},
                       'vCylindreVal': {'op': 'any',
                                        'conditions': [{'inventory': 'vCylindreVal'},
                                                       {'collected_item': 'vCylindreVal'},
                                                       {'variable': 'vCylindreVal', 'min': 1}]},
                       'vCoupureJournal': {'op': 'any',
                                           'conditions': [{'inventory': 'vCoupureJournal'},
                                                          {'collected_item': 'vCoupureJournal'},
                                                          {'variable': 'vCoupureJournal', 'min': 1}]},
                       'vEncreTampon': {'op': 'any',
                                        'conditions': [{'inventory': 'vEncreTampon'},
                                                       {'collected_item': 'vEncreTampon'},
                                                       {'variable': 'vEncreTampon', 'min': 1}]},
                       'vPapierCrayon': {'op': 'any',
                                         'conditions': [{'inventory': 'vPapierCrayon'},
                                                        {'collected_item': 'vPapierCrayon'},
                                                        {'variable': 'vPapierCrayon', 'min': 1}]},
                       'vJournalAnna': {'op': 'any',
                                        'conditions': [{'inventory': 'vJournalAnna'},
                                                       {'collected_item': 'vJournalAnna'},
                                                       {'variable': 'vJournalAnna', 'min': 1}]},
                       'vCylindreMusique': {'op': 'any',
                                            'conditions': [{'inventory': 'vCylindreMusique'},
                                                           {'collected_item': 'vCylindreMusique'},
                                                           {'variable': 'vCylindreMusique', 'min': 1}]},
                       'vAutoHansAnna': {'op': 'any',
                                         'conditions': [{'inventory': 'vAutoHansAnna'},
                                                        {'collected_item': 'vAutoHansAnna'},
                                                        {'variable': 'vAutoHansAnna', 'min': 1}]},
                       'vPiedsOscar': {'op': 'any',
                                       'conditions': [{'inventory': 'vPiedsOscar'},
                                                      {'collected_item': 'vPiedsOscar'},
                                                      {'variable': 'vPiedsOscar', 'min': 1}]},
                       'vFrottiMammouth': {'op': 'any',
                                           'conditions': [{'inventory': 'vFrottiMammouth'},
                                                          {'collected_item': 'vFrottiMammouth'},
                                                          {'variable': 'vFrottiMammouth', 'min': 1}]},
                       'vLevierCasse': {'op': 'any',
                                        'conditions': [{'inventory': 'vLevierCasse'},
                                                       {'collected_item': 'vLevierCasse'},
                                                       {'variable': 'vRame', 'min': 1}]},
                       'vPoupeeMammouth': {'op': 'any',
                                           'conditions': [{'inventory': 'vPoupeeMammouth'},
                                                          {'collected_item': 'vPoupeeMammouth'},
                                                          {'variable': 'vPoupeeMammouth', 'min': 1}]},
                       'vTicketTrainVal': {'op': 'any',
                                           'conditions': [{'inventory': 'vTicketTrainVal'},
                                                          {'collected_item': 'vTicketTrainVal'},
                                                          {'variable': 'vTicketTrainVal', 'min': 1}]},
                       'bCrochet': {'op': 'any',
                                    'conditions': [{'inventory': 'bCrochet'},
                                                   {'collected_item': 'bCrochet'},
                                                   {'variable': 'bCrochet', 'min': 1}]},
                       'bCylindreBarr': {'op': 'any',
                                         'conditions': [{'inventory': 'bCylindreBarr'},
                                                        {'collected_item': 'bCylindreBarr'},
                                                        {'variable': 'bCylindreBarr', 'min': 1}]},
                       'bPinceEprouvette': {'op': 'any',
                                            'conditions': [{'inventory': 'bPinceEprouvette'},
                                                           {'collected_item': 'bPinceEprouvette'},
                                                           {'variable': 'bPinceEprouvette', 'min': 1}]},
                       'bPoudreMush': {'op': 'any',
                                       'conditions': [{'inventory': 'bPoudreMush'},
                                                      {'collected_item': 'bPoudreMush'},
                                                      {'variable': 'bPoudreMush', 'min': 1}]},
                       'bLivreAmerzone': {'op': 'any',
                                          'conditions': [{'inventory': 'bLivreAmerzone'},
                                                         {'collected_item': 'bLivreAmerzone'},
                                                         {'variable': 'bLivreAmerzone', 'min': 1}]},
                       'bLivreChampignon': {'op': 'any',
                                            'conditions': [{'inventory': 'bLivreChampignon'},
                                                           {'collected_item': 'bLivreChampignon'},
                                                           {'variable': 'bLivreChampignon', 'min': 1}]},
                       'bPetitFruit': {'op': 'any',
                                       'conditions': [{'inventory': 'bPetitFruit'},
                                                      {'collected_item': 'bPetitFruit'},
                                                      {'variable': 'bPetitFruit', 'min': 1}]},
                       'bBouteilleVin': {'op': 'any',
                                         'conditions': [{'inventory': 'bBouteilleVin'},
                                                        {'collected_item': 'bBouteilleVin'},
                                                        {'variable': 'bBouteilleVin', 'min': 1}]},
                       'bOeufCoucou': {'op': 'any',
                                       'conditions': [{'inventory': 'bOeufCoucou'},
                                                      {'collected_item': 'bOeufCoucou'},
                                                      {'variable': 'bOeufCoucou', 'min': 1}]},
                       'bClefEcluse': {'op': 'any',
                                       'conditions': [{'inventory': 'bClefEcluse'},
                                                      {'collected_item': 'bClefEcluse'},
                                                      {'variable': 'bClefEcluse', 'min': 1}]},
                       'bPlanYouks': {'op': 'any',
                                      'conditions': [{'inventory': 'bPlanYouks'},
                                                     {'collected_item': 'bPlanYouks'},
                                                     {'variable': 'bPlanYouks', 'min': 1}]},
                       'cCylindreCiteN': {'op': 'any',
                                          'conditions': [{'inventory': 'cCylindreCiteN'},
                                                         {'collected_item': 'cCylindreCiteN'},
                                                         {'variable': 'cCylindreCiteN', 'min': 1}]},
                       'cBluePrints': {'op': 'any',
                                       'conditions': [{'inventory': 'cBluePrints'},
                                                      {'collected_item': 'cBluePrints'},
                                                      {'variable': 'cBluePrints', 'min': 1}]},
                       'cCutter': {'op': 'any',
                                   'conditions': [{'inventory': 'cCutter'},
                                                  {'collected_item': 'cCutter'},
                                                  {'variable': 'cCutter', 'min': 1}]},
                       'cTournevis': {'op': 'any',
                                      'conditions': [{'inventory': 'cTournevis'},
                                                     {'collected_item': 'cTournevis'},
                                                     {'variable': 'cTournevis', 'min': 1}]},
                       'cLivreMusee': {'op': 'any',
                                       'conditions': [{'inventory': 'cLivreMusee'},
                                                      {'collected_item': 'cLivreMusee'},
                                                      {'variable': 'cLivreMusee', 'min': 1}]},
                       'cSansRetour': {'op': 'any',
                                       'conditions': [{'inventory': 'cSansRetour'},
                                                      {'collected_item': 'cSansRetour'},
                                                      {'variable': 'cSansRetour', 'min': 1}]},
                       'cSeringue': {'op': 'any',
                                     'conditions': [{'inventory': 'cSeringue'},
                                                    {'collected_item': 'cSeringue'},
                                                    {'variable': 'cSeringue', 'min': 1}]},
                       'cBouteilleVodka': {'op': 'any',
                                           'conditions': [{'inventory': 'cBouteilleVodka'},
                                                          {'collected_item': 'cBouteilleVodka'},
                                                          {'variable': 'cBouteilleVodka', 'min': 1}]},
                       'cCleZeppelin': {'op': 'any',
                                        'conditions': [{'inventory': 'cCleZeppelin'},
                                                       {'collected_item': 'cCleZeppelin'},
                                                       {'variable': 'cCleZeppelin', 'min': 1}]},
                       'cLettreAstro': {'op': 'any',
                                        'conditions': [{'inventory': 'cLettreAstro'},
                                                       {'collected_item': 'cLettreAstro'},
                                                       {'variable': 'cLettreAstro', 'min': 1}]},
                       'aGuideTouris': {'op': 'any',
                                        'conditions': [{'inventory': 'aGuideTouris'},
                                                       {'collected_item': 'aGuideTouris'},
                                                       {'variable': 'aGuideTouris', 'min': 1}]},
                       'aVerreCrystal': {'op': 'any',
                                         'conditions': [{'inventory': 'aVerreCrystal'},
                                                        {'collected_item': 'aVerreCrystal'},
                                                        {'variable': 'aVerreCrystal', 'min': 1}]},
                       'aCodeClientTemp': {'op': 'any',
                                           'conditions': [{'inventory': 'aCodeClientTemp'},
                                                          {'collected_item': 'aCodeClientTemp'},
                                                          {'variable': 'aCodeClientTemp', 'min': 1}]},
                       'aPartition': {'op': 'any',
                                      'conditions': [{'inventory': 'aPartition'},
                                                     {'collected_item': 'aPartition'},
                                                     {'variable': 'aPartition', 'min': 1}]},
                       'aColis': {'op': 'any',
                                  'conditions': [{'inventory': 'aColis'},
                                                 {'collected_item': 'aColis'},
                                                 {'variable': 'aColis', 'min': 2}]},
                       'vCleUniverselle': {'op': 'any',
                                           'conditions': [{'inventory': 'vCleUniverselle'},
                                                          {'collected_item': 'vCleUniverselle'},
                                                          {'variable': 'vCleUniverselle', 'min': 1}]},
                       'vCleMeuSacristie': {'op': 'any',
                                            'conditions': [{'inventory': 'vCleMeuSacristie'},
                                                           {'collected_item': 'vCleMeuSacristie'},
                                                           {'variable': 'vCleMeuSacristie', 'min': 1}]},
                       'vCleAutoJardin': {'op': 'any',
                                          'conditions': [{'inventory': 'vCleAutoJardin'},
                                                         {'collected_item': 'vCleAutoJardin'},
                                                         {'variable': 'vCleAutoJardin', 'min': 1}]},
                       'vCarteOscar': {'op': 'any',
                                       'conditions': [{'inventory': 'vCarteOscar'},
                                                      {'collected_item': 'vCarteOscar'},
                                                      {'variable': 'vCarteOscar', 'min': 1}]},
                       'vDocSortieTrain': {'op': 'any',
                                           'conditions': [{'inventory': 'vDocSortieTrain'},
                                                          {'collected_item': 'vDocSortieTrain'},
                                                          {'variable': 'vDocSortieTrain', 'min': 1}]},
                       'bBoursede100': {'op': 'any',
                                        'conditions': [{'inventory': 'bBoursede100'},
                                                       {'collected_item': 'bBoursede100'},
                                                       {'variable': 'bBoursede100', 'min': 1}]},
                       'bDocDouanier': {'op': 'any',
                                        'conditions': [{'inventory': 'bDocDouanier'},
                                                       {'collected_item': 'bDocDouanier'},
                                                       {'variable': 'bDocDouanier', 'min': 1}]},
                       'bTicketTrain': {'op': 'any',
                                        'conditions': [{'inventory': 'bTicketTrain'},
                                                       {'collected_item': 'bTicketTrain'},
                                                       {'variable': 'bTicketTrain', 'min': 1}]},
                       'cManetteRobot': {'op': 'any',
                                         'conditions': [{'inventory': 'cManetteRobot'},
                                                        {'collected_item': 'cManetteRobot'},
                                                        {'variable': 'cManetteRobot', 'min': 1}]},
                       'cBougie': {'op': 'any',
                                   'conditions': [{'inventory': 'cBougie'},
                                                  {'collected_item': 'cBougie'},
                                                  {'variable': 'cBougie', 'min': 1}]},
                       'cClefConsole': {'op': 'any',
                                        'conditions': [{'inventory': 'cClefConsole'},
                                                       {'collected_item': 'cClefConsole'},
                                                       {'variable': 'cClefConsole', 'min': 1}]},
                       'cManivelleSirene': {'op': 'any',
                                            'conditions': [{'inventory': 'cManivelleSirene'},
                                                           {'collected_item': 'cManivelleSirene'},
                                                           {'variable': 'cManivelleSirene', 'min': 1}]},
                       'cDynamite': {'op': 'any',
                                     'conditions': [{'inventory': 'cDynamite'},
                                                    {'collected_item': 'cDynamite'},
                                                    {'variable': 'cDynamite', 'min': 1}]},
                       'cMainsOscar': {'op': 'any',
                                       'conditions': [{'inventory': 'cMainsOscar'},
                                                      {'collected_item': 'cMainsOscar'},
                                                      {'variable': 'cMainsOscar', 'min': 1}]},
                       'aSavon': {'op': 'any',
                                  'conditions': [{'inventory': 'aSavon'},
                                                 {'collected_item': 'aSavon'},
                                                 {'variable': 'aSavon', 'min': 1}]},
                       'aCloche': {'op': 'any',
                                   'conditions': [{'inventory': 'aCloche'},
                                                  {'collected_item': 'aCloche'},
                                                  {'variable': 'aCloche', 'min': 1}]},
                       'aMiel': {'op': 'any',
                                 'conditions': [{'inventory': 'aMiel'},
                                                {'collected_item': 'aMiel'},
                                                {'variable': 'aMiel', 'min': 1}]},
                       'aCitron': {'op': 'any',
                                   'conditions': [{'inventory': 'aCitron'},
                                                  {'collected_item': 'aCitron'},
                                                  {'variable': 'aCitron', 'min': 1}]}}},
 'old_school': {'op': 'all', 'conditions': [{'event': 'ending_started'}, {'timer_under_seconds': 21600}]}}

def _load_catalog():
    p = Path(__file__).resolve().parents[2] / 'data' / '46500.json'
    try:
        entries = json.loads(p.read_text(encoding='utf-8')).get('achievements', [])
        for entry in entries:
            if entry.get('slug') in CATALOG:
                CATALOG[entry['slug']].update(entry)
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        pass

_load_catalog()


THUMBNAIL_SIZE = 128 * 128 * 4
HEADER_SIZE = 0x48

class SaveFormatError(ValueError):
    pass

def parse_bytes(data: bytes) -> dict:
    if len(data) < HEADER_SIZE + THUMBNAIL_SIZE or len(data) > 16 * 1024 * 1024:
        raise SaveFormatError("Invalid Syberia save size")
    end = len(data) - THUMBNAIL_SIZE
    counts = struct.unpack_from("<6i", data, 0)
    if any(c < 0 or c > 65536 for c in counts):
        raise SaveFormatError("Invalid section counts")
    expected = HEADER_SIZE + 24 * (sum(counts[:3]) + counts[5]) + 12 * counts[3] + 8 * counts[4]
    if expected != end:
        raise SaveFormatError(f"Section sizes do not match file size: {expected} != {end}")
    pos = HEADER_SIZE
    offsets = {}

    def take(n):
        nonlocal pos
        if pos + n > end:
            raise SaveFormatError("Truncated save")
        b = data[pos:pos+n]
        pos += n
        return b

    def named(section, count):
        offsets[section] = pos
        out = {}
        for _ in range(count):
            rec = take(24)
            raw = rec[:20]
            if b"\0" not in raw:
                raise SaveFormatError(f"Unterminated record name in {section}")
            try:
                name = raw.split(b"\0", 1)[0].decode("cp1252")
            except UnicodeDecodeError as e:
                raise SaveFormatError("Invalid record name") from e
            if not name or any(ord(c) < 32 for c in name):
                raise SaveFormatError(f"Invalid record name in {section}")
            value = struct.unpack_from("<i", rec, 20)[0]
            # The game restores the first matching named record.
            if name not in out or section == "phone_numbers":
                out[name] = value
        return out

    dialogue = named("dialogue_topics", counts[0])
    variables = named("variables", counts[1])
    inventory = named("inventory", counts[2])
    offsets["scenes"] = pos
    scenes = {}
    for _ in range(counts[3]):
        sid, a, b = struct.unpack("<iii", take(12))
        scenes.setdefault(str(sid), [a, b])
    offsets["dialogue_history"] = pos
    history = [list(struct.unpack("<ii", take(8))) for _ in range(counts[4])]
    phones = named("phone_numbers", counts[5])
    year, month, day, hour, minute = struct.unpack_from("<5I", data, 0x18)
    try:
        saved_at = datetime.datetime(year, month, day, hour, minute).isoformat()
    except ValueError as e:
        raise SaveFormatError("Invalid save timestamp") from e
    transform = list(struct.unpack_from("<6f", data, 0x2c))
    if not all(math.isfinite(x) for x in transform):
        raise SaveFormatError("Invalid player transform")
    current = struct.unpack_from("<i", data, 0x44)[0]
    if not 10000 <= current <= 99999:
        raise SaveFormatError(f"Invalid current scene: {current}")
    if not (dialogue or variables or inventory or scenes):
        raise SaveFormatError("Save contains no game state")
    return {
        "saved_at": saved_at,
        "current_scene": current,
        "player_transform": transform,
        "dialogue_topics": dialogue,
        "variables": variables,
        "inventory": inventory,
        "scenes": scenes,
        "dialogue_history": history,
        "phone_numbers": phones,
        "offsets": offsets,
        "thumbnail_offset": end,
    }




def parse_save_bytes(data: bytes) -> dict[str, Any]:
    parsed = parse_bytes(data)
    parsed["checksum_ok"] = True
    parsed["_digest"] = hashlib.sha256(data).hexdigest()
    return parsed


def check_rule(rule: dict[str, Any], save: dict[str, Any], context: dict[str, Any] | None = None) -> bool:
    context = context or {}
    op = rule.get("op")
    if op == "all":
        return all(check_rule(c, save, context) for c in rule["conditions"])
    if op == "any":
        return any(check_rule(c, save, context) for c in rule["conditions"])
    if op == "collection":
        return bool(rule["entries"]) and all(check_rule(c, save, context) for c in rule["entries"].values())
    if op is not None:
        raise ValueError(f"Unknown operator {op}")
    if "variable" in rule:
        return save.get("variables", {}).get(rule["variable"], 0) >= rule["min"]
    if "inventory" in rule:
        return bool(save.get("inventory", {}).get(rule["inventory"], 0))
    if "collected_item" in rule:
        return rule["collected_item"] in context.get("collected_items", ())
    if "visited_scene_range" in rule:
        lo, hi = rule["visited_scene_range"]
        return lo <= save.get("current_scene", 0) <= hi or any(
            lo <= int(k) <= hi and bool(v[0]) for k, v in save.get("scenes", {}).items()
        )
    if "dialogue_id" in rule:
        return any(p[0] == rule["dialogue_id"] for p in save.get("dialogue_history", []))
    if "event" in rule:
        return rule["event"] in context.get("events", ())
    if "timer_under_seconds" in rule:
        t = context.get("play_seconds")
        return (
            bool(context.get("timer_from_new_game"))
            and isinstance(t, (int, float))
            and not isinstance(t, bool)
            and math.isfinite(t)
            and 0 < t < rule["timer_under_seconds"]
        )
    raise ValueError(f"Unknown rule {rule}")


def evaluate_state(save: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, bool]:
    return {slug: check_rule(rule, save, context) for slug, rule in RULES.items()}


def is_ending_video(value: str | None) -> bool:
    return bool(value) and ENDING_RE.search(str(value).strip().strip("\x00")) is not None


def is_initial_save(save: dict[str, Any]) -> bool:
    v = save.get("variables", {})
    return (
        10000 <= int(save.get("current_scene", 0)) <= 10099
        and v.get("gCurrentWorld", 0) == 0
        and not v.get("vStreetVisited")
        and not v.get("vDiaNotaire")
    )


def default_state_path() -> Path:
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        base = Path(os.path.expandvars(override)).expanduser()
    elif os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "LegacyAchievements"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "share") / "LegacyAchievements"
    return base / "syberia1_46500_state.json"


def _basename(path: str) -> str:
    return str(path).replace("/", "\\").rsplit("\\", 1)[-1]


def identify_process(name: str, modules: dict[str, Any]) -> bool:
    mods = {k.lower(): v for k, v in modules.items()}
    if name.lower() not in PROCESS_NAMES or "syberia.dll" not in mods or "syberia2.dll" in mods:
        return False
    for info in mods.values():
        path = info.get("path", "") if isinstance(info, dict) else ""
        parts = [p.lower() for p in re.split(r"[\\/]", path)]
        if any(p in ("syberia 2", "syberia ii", "syberia2") for p in parts[:-1]):
            return False
    return True


# ---------------------------------------------------------------------------
# Read-only Windows process inspection
# ---------------------------------------------------------------------------

def decode_getter(code: bytes | None) -> tuple[str, int] | None:
    """Decode only simple x86 getters. Never execute code in the game."""
    if not code:
        return None
    i = 0
    framed = False
    if code[:3] in (b"\x55\x8b\xec", b"\x55\x89\xe5"):
        framed = True
        i = 3
    result = None

    def imm(off: int) -> int | None:
        if off + 4 > len(code):
            return None
        return struct.unpack_from("<I", code, off)[0]

    patterns = (
        (b"\xa1", "u32"),
        (b"\x8b\x05", "u32"),
        (b"\x0f\xb6\x05", "u8"),
        (b"\x0f\xb7\x05", "u16"),
        (b"\xb8", "address"),
    )
    for prefix, kind in patterns:
        if code[i:i + len(prefix)] == prefix:
            value = imm(i + len(prefix))
            if value is None:
                return None
            result = (kind, value)
            i += len(prefix) + 4
            break
    if result is None:
        return None
    if framed:
        if code[i:i + 1] != b"\x5d":
            return None
        i += 1
    if code[i:i + 1] != b"\xc3":
        return None
    return result


def read_exports(read, base: int, size: int) -> dict[str, int]:
    """Read the PE export table from a loaded module using read-only access."""
    def get(addr: int, n: int) -> bytes:
        if n < 0 or addr < base or addr + n > base + size:
            raise ValueError("Outside module")
        b = read(addr, n)
        if b is None or len(b) != n:
            raise ValueError("Unreadable module")
        return b

    try:
        if get(base, 2) != b"MZ":
            return {}
        pe = struct.unpack("<I", get(base + 0x3C, 4))[0]
        if get(base + pe, 4) != b"PE\0\0":
            return {}
        opt = base + pe + 24
        magic = struct.unpack("<H", get(opt, 2))[0]
        if magic != 0x10B:
            return {}
        exp_rva, exp_size = struct.unpack("<II", get(opt + 96, 8))
        if not exp_rva:
            return {}
        d = get(base + exp_rva, 40)
        nfunc, nnames, funcs, names, ordinals = struct.unpack_from("<IIIII", d, 20)
        if nfunc > 65536 or nnames > 65536:
            return {}
        wanted = {"BinkRequested", "GetBinkName", "GetSceneNumber", "PauseRequested"}
        out = {}
        name_table = get(base + names, nnames * 4)
        for i in range(nnames):
            nrva = struct.unpack_from("<I", name_table, i * 4)[0]
            raw = read(base + nrva, min(32, base + size - (base + nrva))) or b""
            name = raw.split(b"\0", 1)[0].decode("ascii", errors="ignore")
            if name not in wanted:
                continue
            idx = struct.unpack("<H", get(base + ordinals + 2 * i, 2))[0]
            if idx >= nfunc:
                continue
            rva = struct.unpack("<I", get(base + funcs + 4 * idx, 4))[0]
            if exp_rva <= rva < exp_rva + exp_size:
                continue
            out[name] = base + rva
        return out
    except (ValueError, struct.error):
        return {}


def read_exported_state(read, base: int, size: int, exports: dict[str, int] | None = None) -> dict[str, Any]:
    exports = read_exports(read, base, size) if exports is None else exports
    out: dict[str, Any] = {}
    values: dict[str, int] = {}
    for name, addr in exports.items():
        getter = decode_getter(read(addr, 16))
        if getter is None:
            continue
        kind, value = getter
        if not base <= value < base + size:
            continue
        if kind == "address":
            if name == "GetBinkName":
                values[name] = value
            continue
        n = {"u8": 1, "u16": 2, "u32": 4}[kind]
        raw = read(value, n)
        if raw is not None and len(raw) == n:
            values[name] = int.from_bytes(raw, "little", signed=(name == "GetSceneNumber"))
    if "GetSceneNumber" in values:
        out["scene"] = values["GetSceneNumber"]
    if "PauseRequested" in values:
        out["paused"] = bool(values["PauseRequested"])
    if values.get("BinkRequested") in (1,) and values.get("GetBinkName"):
        ptr = values["GetBinkName"]
        raw = read(ptr, 260)
        if raw is None:
            raw = read(ptr, 32)
        if raw and b"\0" in raw:
            out["video"] = raw.split(b"\0", 1)[0].decode("cp1252", errors="replace")
    return out


def scan_named_records(chunks) -> dict[str, Any]:
    """Diagnostic scan. Adjacent bytes are not assumed to be live variable values."""
    found: dict[str, list[dict[str, Any]]] = {k: [] for k in DIAGNOSTIC_VARIABLES}
    endings: list[dict[str, Any]] = []
    for base, data in chunks:
        for name in DIAGNOSTIC_VARIABLES:
            for enc in ("ascii", "utf-16le"):
                needle = name.encode(enc) + (b"\0" if enc == "ascii" else b"\0\0")
                start = 0
                while len(found[name]) < 32:
                    i = data.find(needle, start)
                    if i < 0:
                        break
                    start = i + 1
                    item: dict[str, Any] = {"address": base + i, "encoding": enc}
                    rec = data[i:i + 24]
                    if enc == "ascii" and len(rec) == 24 and not any(rec[len(name):20]):
                        item["serialized_layout_candidate"] = struct.unpack_from("<i", rec, 20)[0]
                    found[name].append(item)
        for m in re.finditer(rb"(?i)c11_fin\.(?:syb|bik|mpg|mpeg)\x00", data):
            if len(endings) < 32:
                endings.append({"address": base + m.start(), "text": m.group()[:-1].decode("ascii")})
        for ext in (".syb", ".bik", ".mpg", ".mpeg"):
            needle = ("C11_Fin" + ext).encode("utf-16le")
            i = data.find(needle)
            if i >= 0 and len(endings) < 32:
                endings.append({"address": base + i, "text": "C11_Fin" + ext, "encoding": "utf-16le"})
    return {"variables": found, "ending_strings": endings, "trusted_for_unlocks": False}


class WindowsSyberiaBackend:
    """Queries process modules, open disk files and memory without writing to the game."""

    def __init__(self) -> None:
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.nt = ctypes.WinDLL("ntdll")
        c = ctypes
        vp = c.c_void_p
        u32 = c.c_uint32

        def bind(lib, name, args, restype):
            f = getattr(lib, name)
            f.argtypes = args
            f.restype = restype
            return f

        self.snapshot = bind(self.k, "CreateToolhelp32Snapshot", [u32, u32], vp)
        self.close_handle = bind(self.k, "CloseHandle", [vp], c.c_int)
        self.open_process = bind(self.k, "OpenProcess", [u32, c.c_int, u32], vp)
        self.current_process = bind(self.k, "GetCurrentProcess", [], vp)
        self.read_mem = bind(self.k, "ReadProcessMemory", [vp, vp, vp, c.c_size_t, c.POINTER(c.c_size_t)], c.c_int)
        self.duplicate = bind(self.k, "DuplicateHandle", [vp, vp, vp, c.POINTER(vp), u32, c.c_int, u32], c.c_int)
        self.file_type = bind(self.k, "GetFileType", [vp], u32)
        self.final_path = bind(self.k, "GetFinalPathNameByHandleW", [vp, c.c_wchar_p, u32, u32], u32)
        self.query = bind(self.nt, "NtQuerySystemInformation", [u32, vp, u32, c.POINTER(u32)], c.c_long)

        class PE(c.Structure):
            _fields_ = [
                ("dwSize", u32), ("cntUsage", u32), ("pid", u32), ("heap", c.c_size_t),
                ("module", u32), ("threads", u32), ("parent", u32), ("priority", c.c_long),
                ("flags", u32), ("exe", c.c_wchar * 260),
            ]

        class ME(c.Structure):
            _fields_ = [
                ("dwSize", u32), ("module_id", u32), ("pid", u32), ("global_usage", u32),
                ("process_usage", u32), ("base", vp), ("size", u32), ("module", vp),
                ("name", c.c_wchar * 256), ("path", c.c_wchar * 260),
            ]

        class FT(c.Structure):
            _fields_ = [("low", u32), ("high", u32)]

        class MBI(c.Structure):
            _fields_ = [
                ("base", vp), ("allocation_base", vp), ("allocation_protect", u32),
                ("partition", c.c_uint16), ("size", c.c_size_t), ("state", u32),
                ("protect", u32), ("type", u32),
            ]

        self.PE, self.ME, self.FT, self.MBI = PE, ME, FT, MBI
        self.pfirst = bind(self.k, "Process32FirstW", [vp, c.POINTER(PE)], c.c_int)
        self.pnext = bind(self.k, "Process32NextW", [vp, c.POINTER(PE)], c.c_int)
        self.mfirst = bind(self.k, "Module32FirstW", [vp, c.POINTER(ME)], c.c_int)
        self.mnext = bind(self.k, "Module32NextW", [vp, c.POINTER(ME)], c.c_int)
        self.times = bind(self.k, "GetProcessTimes", [vp] + [c.POINTER(FT)] * 4, c.c_int)
        self.virtual = bind(self.k, "VirtualQueryEx", [vp, vp, c.POINTER(MBI), c.c_size_t], c.c_size_t)
        self._exports: dict[str, dict[str, int]] = {}

    def _modules(self, pid: int) -> dict[str, dict[str, Any]]:
        snap = self.snapshot(0x08 | 0x10, pid)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return {}
        out = {}
        try:
            e = self.ME()
            e.dwSize = ctypes.sizeof(e)
            ok = self.mfirst(snap, ctypes.byref(e))
            while ok:
                out[str(e.name).lower()] = {"base": int(e.base or 0), "size": int(e.size), "path": str(e.path)}
                ok = self.mnext(snap, ctypes.byref(e))
        finally:
            self.close_handle(snap)
        return out

    def find_process(self) -> dict[str, Any] | None:
        snap = self.snapshot(0x02, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None
        candidates = []
        try:
            e = self.PE()
            e.dwSize = ctypes.sizeof(e)
            ok = self.pfirst(snap, ctypes.byref(e))
            while ok:
                if str(e.exe).lower() in PROCESS_NAMES:
                    candidates.append((int(e.pid), str(e.exe)))
                ok = self.pnext(snap, ctypes.byref(e))
        finally:
            self.close_handle(snap)
        for pid, name in candidates:
            mods = self._modules(pid)
            if not identify_process(name, mods):
                continue
            created = 0
            h = self.open_process(0x1000, 0, pid)
            if h:
                try:
                    a, b, c, d = self.FT(), self.FT(), self.FT(), self.FT()
                    if self.times(h, ctypes.byref(a), ctypes.byref(b), ctypes.byref(c), ctypes.byref(d)):
                        created = (a.high << 32) | a.low
                finally:
                    self.close_handle(h)
            dll = mods["syberia.dll"]
            exe = mods.get(name.lower(), {})
            install = str(PureWindowsPath(exe.get("path") or dll["path"]).parent)
            return {
                "pid": pid, "name": name, "id": f"{pid}:{created}",
                "created": created / 10_000_000 - 11644473600 if created else None,
                "install_dir": install, "dll_base": dll["base"], "dll_size": dll["size"],
            }
        return None

    def _reader(self, h):
        def read(addr: int, size: int) -> bytes | None:
            if not h or size <= 0 or addr < 0x10000:
                return None
            buf = ctypes.create_string_buffer(size)
            n = ctypes.c_size_t()
            if not self.read_mem(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(n)) or n.value != size:
                return None
            return buf.raw
        return read

    def _handles(self):
        size = 1 << 20
        while size <= 128 << 20:
            buf = ctypes.create_string_buffer(size)
            needed = ctypes.c_uint32()
            status = self.query(64, buf, size, ctypes.byref(needed)) & 0xFFFFFFFF
            if status == 0:
                return buf.raw
            if status not in (0xC0000004, 0xC0000023, 0x80000005):
                return b""
            size = max(size * 2, needed.value + 65536)
        return b""

    def open_files(self, proc: dict[str, Any]) -> list[str]:
        # Open a private temporary file only to learn the Windows object-type
        # index for disk files. This avoids querying unrelated pipe handles.
        out: list[str] = []
        h = self.open_process(0x0040 | 0x1000, 0, int(proc["pid"]))
        if not h:
            return out
        try:
            import msvcrt
            with tempfile.TemporaryFile() as f:
                own = int(msvcrt.get_osfhandle(f.fileno()))
                raw = self._handles()
            if not raw:
                return out
            ps = ctypes.sizeof(ctypes.c_void_p)
            fmt = "<QQQIHHII" if ps == 8 else "<IIIIHHII"
            entry_size = struct.calcsize(fmt)
            count = int.from_bytes(raw[:ps], "little")
            offset = ps * 2
            count = min(count, max(0, (len(raw) - offset) // entry_size))
            own_pid = os.getpid()
            file_type = None
            target = []
            for i in range(count):
                _, pid, handle, _, _, typ, _, _ = struct.unpack_from(fmt, raw, offset + i * entry_size)
                if pid == own_pid and handle == own:
                    file_type = typ
                if pid == int(proc["pid"]):
                    target.append((handle, typ))
            if file_type is None:
                return out
            for handle, typ in target:
                if typ != file_type:
                    continue
                dup = ctypes.c_void_p()
                if not self.duplicate(h, ctypes.c_void_p(handle), self.current_process(), ctypes.byref(dup), 0, 0, 2):
                    continue
                try:
                    if self.file_type(dup) == 1:
                        buf = ctypes.create_unicode_buffer(32768)
                        n = self.final_path(dup, buf, len(buf), 0)
                        if 0 < n < len(buf):
                            out.append(buf.value)
                finally:
                    self.close_handle(dup)
        finally:
            self.close_handle(h)
        return out

    def live_state(self, proc: dict[str, Any]) -> dict[str, Any]:
        h = self.open_process(0x0010 | 0x1000, 0, int(proc["pid"]))
        if not h:
            return {}
        try:
            read = self._reader(h)
            key = proc["id"]
            if key not in self._exports:
                self._exports = {key: read_exports(read, proc["dll_base"], proc["dll_size"])}
            return read_exported_state(read, proc["dll_base"], proc["dll_size"], self._exports[key])
        finally:
            self.close_handle(h)

    def diagnostics(self, proc: dict[str, Any], max_bytes: int = 512 * 1024 * 1024) -> dict[str, Any]:
        h = self.open_process(0x0010 | 0x1000, 0, int(proc["pid"]))
        if not h:
            return scan_named_records([])
        try:
            read = self._reader(h)

            def chunks():
                addr = 0x10000
                total = 0
                while addr < 0x100000000 and total < max_bytes:
                    m = self.MBI()
                    if not self.virtual(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
                        break
                    base, size = int(m.base or 0), int(m.size)
                    if size <= 0:
                        break
                    if m.state == 0x1000 and not (m.protect & 0x100) and (m.protect & 0xFF) in (2, 4, 8, 0x20, 0x40, 0x80):
                        pos = base
                        while pos < base + size and total < max_bytes:
                            n = min(1024 * 1024, base + size - pos, max_bytes - total)
                            data = read(pos, n)
                            if data:
                                yield pos, data
                            total += n
                            pos += n
                    addr = base + size

            return scan_named_records(chunks())
        finally:
            self.close_handle(h)

    def close(self) -> None:
        self._exports.clear()


def _reg_value(root_name: str, key: str, name: str) -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        root = getattr(winreg, root_name)
        with winreg.OpenKey(root, key) as k:
            value = winreg.QueryValueEx(k, name)[0]
            return os.path.expandvars(str(value)) if value else None
    except (ImportError, OSError, AttributeError):
        return None


def _virtual_store(local: str, p: Path) -> Path | None:
    if not local:
        return None
    w = PureWindowsPath(str(p))
    if w.drive:
        parts = [x for x in w.parts[1:] if x not in ("\\", "/")]
    else:
        parts = list(p.parts[1:] if p.anchor else p.parts)
    return Path(local).joinpath("VirtualStore", *parts) if parts else None


def discover_save_dirs(install_dirs: list[Path] | None = None) -> list[Path]:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    local = os.environ.get("LOCALAPPDATA", "")
    docs = [home / "Documents", home / "My Documents"]
    personal = _reg_value("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", "Personal")
    if personal:
        docs.append(Path(personal))
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key):
            docs.append(Path(os.environ[key]) / "Documents")
    docs.append(home / "OneDrive" / "Documents")

    steam: list[Path] = []
    for root, key, name in (
        ("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath"),
        ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Valve\Steam", "InstallPath"),
    ):
        v = _reg_value(root, key, name)
        if v:
            steam.append(Path(v))
    if sys.platform == "win32":
        steam += [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
            Path(r"C:\Steam"), Path(r"D:\SteamLibrary"), Path(r"E:\SteamLibrary"),
        ]
    else:
        steam += [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root"]

    libraries = list(steam)
    for s in steam:
        try:
            txt = (s / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', txt):
            value = match.group(1).replace("\\\\", "\\")
            if ":" in value or value.startswith("/"):
                libraries.append(Path(value))

    installs = list(install_dirs or [])
    for lib in libraries:
        name = "Syberia"
        try:
            txt = (lib / "steamapps" / "appmanifest_46500.acf").read_text(encoding="utf-8", errors="ignore")
            match = re.search(r'"installdir"\s+"([^"]+)"', txt, re.I)
            if match and match.group(1) not in (".", "..") and not re.search(r"[\\/]", match.group(1)):
                name = match.group(1)
        except OSError:
            pass
        installs.append(lib / "steamapps" / "common" / name)
        if name != "Syberia":
            installs.append(lib / "steamapps" / "common" / "Syberia")
        prefix = lib / "steamapps" / "compatdata" / "46500" / "pfx" / "drive_c" / "users" / "steamuser"
        if prefix.is_dir():
            docs.append(prefix / "Documents")

    for root in ("HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"):
        for prefix in (r"SOFTWARE\GOG.com\Games", r"SOFTWARE\WOW6432Node\GOG.com\Games"):
            for gid in ("1207658848", "1454939961"):
                v = _reg_value(root, prefix + "\\" + gid, "path")
                if v:
                    installs.append(Path(v))

    out: list[Path] = []
    for d in docs:
        out += [d / "Syberia Saves", d / "Syberia" / "Saves"]
    saved = [home / "Saved Games"]
    saved_reg = _reg_value(
        "HKEY_CURRENT_USER",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        "{4C5C32FF-BB9D-43b0-B5B4-2D72E54EAAA4}",
    )
    if saved_reg:
        saved.append(Path(saved_reg))
    for d in saved:
        out += [d / "Syberia", d / "Syberia Saves", d / "Syberia" / "Saves"]
    for inst in installs:
        out += [inst / "Saves", inst / "Syberia Saves", inst]
    for base in (local, os.environ.get("APPDATA", "")):
        if base:
            out += [Path(base) / "Syberia Saves", Path(base) / "Syberia" / "Saves"]

    if local:
        mirrored = []
        for p in out:
            v = _virtual_store(local, p)
            if v is not None:
                mirrored.append(v)
        out += mirrored

    unique = []
    seen = set()
    for p in out:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _new_run(number: int, eligible: bool = False) -> dict[str, Any]:
    return {
        "id": number,
        "gossip": [],
        "snoop": [],
        "collected_items": [],
        "music": [],
        "world": 0,
        "initial_only": True,
        "save_count": 0,
        "play_seconds": 0.0,
        "timer_eligible": bool(eligible),
        "completed": False,
        "last_scene": None,
        "last_saved_at": None,
    }


def _default_progress() -> dict[str, Any]:
    return {"version": 1, "runs": [], "active": None, "seen": [], "unlocked": [], "clock": {}}


class SyberiaAdapter(GameAdapter):
    """Adapter for the original Windows release of Syberia (46500)."""

    appid = APPID
    title = "Syberia"
    short_name = "Syberia"
    process_names = PROCESS_NAMES
    required_module = "syberia.dll"
    default_test_slug = "welcome_to_valadilene"
    catalog = CATALOG
    detection_status = "partial"

    def __init__(
        self,
        memory_backend: Any = None,
        state_path: Path | str | None = None,
        save_directories: list[Path | str] | None = None,
        clock=None,
        wall_clock=None,
    ) -> None:
        self._lock = threading.RLock()
        self._injected = memory_backend is not None
        self.backend = memory_backend
        self.clock = clock or time.monotonic
        self.wall_clock = wall_clock or time.time
        if state_path is not None:
            self.state_path: Path | None = Path(state_path)
        elif self._injected:
            self.state_path = None
        else:
            self.state_path = default_state_path()
        self._fixed_dirs = [Path(p) for p in save_directories] if save_directories is not None else None
        self._extra_dirs: list[str] = []
        self._install_dirs: list[Path] = []
        self._dir_cache: tuple[float, list[Path]] | None = None
        self._cache: dict[str, tuple[tuple[int, int], dict[str, Any] | None]] = {}
        self._announced: set[str] = set()
        self._last_poll: float | None = None
        self._last_process: str | None = None
        self._last_save_scan: float | None = None
        self._last_persist = self.clock()
        self._dirty = False
        self._session_since_save = 0.0
        self._running = False
        self.last_error = ""
        self.progress = self._load_progress()

    def _load_progress(self) -> dict[str, Any]:
        if self.state_path is None or not self.state_path.exists():
            return _default_progress()
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("Unsupported tracker state")
            if not isinstance(data.get("runs"), list) or not isinstance(data.get("seen"), list):
                raise ValueError("Invalid tracker state")
            for run in data["runs"]:
                if not isinstance(run, dict) or any(k not in run for k in _new_run(1)):
                    raise ValueError("Invalid playthrough state")
                t = run["play_seconds"]
                if not isinstance(t, (int, float)) or not math.isfinite(t) or t < 0:
                    raise ValueError("Invalid play time")
            if data.get("active") is not None and not any(r["id"] == data["active"] for r in data["runs"]):
                raise ValueError("Invalid active playthrough")
            if not isinstance(data.get("unlocked"), list):
                raise ValueError("Invalid unlock state")
            data.setdefault("clock", {})
            return data
        except (OSError, ValueError, TypeError) as exc:
            self.last_error = f"Could not load tracker state: {exc}"
            try:
                os.replace(self.state_path, self.state_path.with_suffix(".corrupt"))
            except OSError:
                pass
            p = _default_progress()
            p["recovered"] = True
            return p

    def _persist(self, force: bool = False) -> None:
        if not self._dirty:
            return
        now = self.clock()
        if not force and now - self._last_persist < 10:
            return
        if self.state_path is None:
            self._dirty = False
            self._last_persist = now
            return
        tmp = None
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=self.state_path.name + ".", suffix=".tmp", dir=str(self.state_path.parent))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.progress, f, ensure_ascii=False)
            os.replace(tmp, self.state_path)
            self._dirty = False
            self._last_persist = now
        except OSError as exc:
            self.last_error = f"Could not save tracker state: {exc}"
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    @property
    def active_run(self) -> dict[str, Any] | None:
        return next((r for r in self.progress["runs"] if r["id"] == self.progress["active"]), None)

    def _create_run(self, eligible: bool = False) -> dict[str, Any]:
        number = max([r["id"] for r in self.progress["runs"]] or [0]) + 1
        run = _new_run(number, eligible and not self.progress.get("recovered", False))
        self.progress["runs"].append(run)
        self.progress["active"] = number
        self._dirty = True
        return run

    def start_new_playthrough(self) -> None:
        """Explicitly begin a timed playthrough when starting a new game in Syberia."""
        with self._lock:
            self.progress.pop("recovered", None)
            self._create_run(eligible=True)
            self._session_since_save = 0.0
            self._persist(force=True)

    def save_dirs(self, extra_dirs: list[str] | None = None) -> list[Path]:
        out = super().save_dirs(extra_dirs)
        if self._fixed_dirs is not None:
            candidates = list(self._fixed_dirs)
        else:
            now = self.clock()
            if self._dir_cache is None or now - self._dir_cache[0] >= 30:
                self._dir_cache = (now, discover_save_dirs(self._install_dirs))
            candidates = self._dir_cache[1]
        seen = {str(p).lower() for p in out}
        for p in candidates:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def _read_cached(self, p: Path) -> dict[str, Any] | None:
        st = p.stat()
        sig = (st.st_mtime_ns, st.st_size)
        cached = self._cache.get(str(p))
        if cached is not None and cached[0] == sig:
            return cached[1]
        parsed = None
        if HEADER_SIZE + THUMBNAIL_SIZE <= st.st_size <= 16 * 1024 * 1024:
            data = p.read_bytes()
            parsed = self.parse_save(data)
        # Do not permanently cache a partial write.
        if parsed is not None:
            self._cache[str(p)] = (sig, parsed)
        else:
            self._cache.pop(str(p), None)
        return parsed

    def list_save_files(self, extra_dirs: list[str] | None = None) -> list[Path]:
        with self._lock:
            if extra_dirs is not None:
                self._extra_dirs = list(extra_dirs)
            found: list[tuple[str, int, Path]] = []
            seen: set[str] = set()
            for d in self.save_dirs(self._extra_dirs):
                try:
                    entries = list(d.iterdir())
                except OSError:
                    continue
                for p in entries:
                    if not SAVE_RE.fullmatch(p.name):
                        continue
                    key = str(p).lower()
                    if key in seen:
                        continue
                    try:
                        if not p.is_file():
                            continue
                        parsed = self._read_cached(p)
                        if parsed is None:
                            continue
                        seen.add(key)
                        found.append((parsed["saved_at"], p.stat().st_mtime_ns, p))
                    except OSError:
                        continue
            found.sort(key=lambda x: (x[0], x[1], str(x[2])), reverse=True)
            return [p for _, _, p in found]

    def load_save_file(self, path: Path) -> dict[str, Any]:
        p = Path(path)
        if p.stat().st_size > 16 * 1024 * 1024:
            raise SaveFormatError("Invalid Syberia save size")
        return parse_save_bytes(p.read_bytes())

    def parse_save(self, data: bytes) -> dict[str, Any] | None:
        try:
            return parse_save_bytes(data)
        except (ValueError, TypeError, struct.error, OverflowError):
            return None

    def _unlock(self, slug: str) -> None:
        if slug not in self.progress["unlocked"]:
            self.progress["unlocked"].append(slug)
            self._dirty = True

    def _drain(self, source: str) -> list[tuple[str, str]]:
        out = []
        for slug in RULES:
            if slug in self.progress["unlocked"] and slug not in self._announced:
                self._announced.add(slug)
                out.append((slug, f"{self.catalog[slug]['title']} [{source}]"))
        return out

    def _record_save(self, save: dict[str, Any]) -> None:
        digest = save.get("_digest")
        if not digest:
            digest = hashlib.sha256(json.dumps(save, sort_keys=True, default=str).encode()).hexdigest()
        if digest in self.progress["seen"]:
            return

        initial = is_initial_save(save)
        run = self.active_run
        world = int(save["variables"].get("gCurrentWorld", 0))

        if run is None:
            run = self._create_run(eligible=False)
        elif initial and not run["initial_only"]:
            # A fresh save in the Valadilene hotel starts a separate playthrough.
            # Carry forward time since the previous save as a conservative estimate
            # of the time spent before the new game's first save.
            eligible = self._running
            run = self._create_run(eligible=eligible)
            if eligible:
                run["play_seconds"] = self._session_since_save
        elif not initial and run["completed"]:
            # Returning to an earlier save after completion continues the same run.
            pass
        elif not initial and run["save_count"] and world < run["world"]:
            # Prefer an existing playthrough that matches a different branch.
            # Otherwise retain the active run: reloading must not reset its timer.
            candidates = [
                r for r in reversed(self.progress["runs"])
                if r is not run and r["world"] == world and not r["completed"]
            ]
            if candidates:
                def overlap(r):
                    items = {k for k, v in save["inventory"].items() if v}
                    return len(items.intersection(r["collected_items"]))
                best = max(candidates, key=overlap)
                if overlap(best) > overlap(run):
                    run = best
                    self.progress["active"] = run["id"]

        collected = set(run["collected_items"])
        collected.update(k for k, v in save["inventory"].items() if v)
        run["collected_items"] = sorted(collected)
        context = {"collected_items": collected, "events": {"ending_started"} if run["completed"] else set()}

        for slug in ("gossip", "snoop"):
            have = set(run[slug])
            for name, condition in RULES[slug]["entries"].items():
                if check_rule(condition, save, context):
                    have.add(name)
            run[slug] = [name for name in RULES[slug]["entries"] if name in have]

        music = set(run["music"])
        for i, condition in enumerate(RULES["music_box"]["conditions"]):
            if check_rule(condition, save, context):
                music.add(i)
        run["music"] = sorted(music)

        for slug, rule in RULES.items():
            if slug in ("on_the_way_to_syberia", "old_school"):
                continue
            if slug in ("gossip", "snoop"):
                ok = len(run[slug]) == len(rule["entries"])
            elif slug == "music_box":
                ok = len(music) == len(rule["conditions"])
            else:
                ok = check_rule(rule, save, context)
            if ok:
                self._unlock(slug)

        run["world"] = world
        run["initial_only"] = bool(run["initial_only"] and initial)
        run["save_count"] += 1
        run["last_scene"] = save["current_scene"]
        run["last_saved_at"] = save["saved_at"]
        self.progress["seen"].append(digest)
        if len(self.progress["seen"]) > 10000:
            self.progress["seen"] = self.progress["seen"][-10000:]
        self._session_since_save = 0.0
        self._dirty = True

    def _sync_saves(self) -> None:
        files = self.list_save_files()
        for p in reversed(files):
            try:
                parsed = self._read_cached(p)
            except OSError:
                continue
            if parsed is not None:
                self._record_save(parsed)
        self._last_save_scan = self.clock()

    def evaluate_save_unlocks(self, parsed: dict[str, Any]) -> list[tuple[str, str]]:
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        required = ("variables", "inventory", "scenes", "dialogue_history", "current_scene", "saved_at")
        if any(k not in parsed for k in required):
            return []
        with self._lock:
            # The main watcher enumerates newest saves first. Import all available
            # saves chronologically before evaluating the individual snapshot.
            self._sync_saves()
            self._record_save(parsed)
            self._persist(force=True)
            return self._drain("save")

    def _tick(self, proc: dict[str, Any] | None, now: float) -> None:
        wall = self.wall_clock()
        run = self.active_run
        if proc is None:
            if self._last_process is not None:
                self._dirty = True
            self._last_process = None
            self._last_poll = now
            self._running = False
            self.progress["clock"] = {}
            return

        pid = str(proc["id"])
        fresh = run is None
        if run is None:
            created = proc.get("created")
            # A fresh installation with no saves can start a fully timed run.
            run = self._create_run(eligible=True)
            if created is not None and wall > created:
                run["play_seconds"] += wall - created
        delta = 0.0
        if fresh:
            pass
        elif self._last_process == pid and self._last_poll is not None:
            delta = max(0.0, now - self._last_poll)
        elif self._last_process is None:
            previous = self.progress.get("clock") or {}
            if previous.get("process") == pid:
                # The watcher restarted while the same game process kept running.
                delta = max(0.0, wall - float(previous.get("wall", wall)))
            elif previous or run["save_count"] or run["play_seconds"]:
                created = proc.get("created")
                if created is not None and 0 < wall - created:
                    # Account for time before the watcher attached to this process.
                    delta = wall - created
            if delta and run["completed"]:
                delta = 0.0

        # Long interruptions are counted conservatively; only time while the
        # verified game is closed is intentionally excluded.
        if delta > 0 and not run["completed"]:
            run["play_seconds"] += delta
            self._session_since_save += delta
            self._dirty = True
        self._last_process = pid
        self._last_poll = now
        self._running = True
        self.progress["clock"] = {"process": pid, "wall": wall}

    def _record_ending(self) -> None:
        run = self.active_run
        if run is None or run["completed"]:
            return
        run["completed"] = True
        if "Hans Voralberg" not in run["gossip"]:
            run["gossip"].append("Hans Voralberg")
        self._unlock("on_the_way_to_syberia")
        if len(run["gossip"]) == len(RULES["gossip"]["entries"]):
            self._unlock("gossip")
        if run["timer_eligible"] and 0 < run["play_seconds"] < TIME_LIMIT:
            self._unlock("old_school")
        self._dirty = True

    def poll_telemetry(self) -> list[tuple[str, str]]:
        with self._lock:
            now = self.clock()
            if self.backend is None and sys.platform == "win32":
                try:
                    self.backend = WindowsSyberiaBackend()
                except (OSError, AttributeError) as exc:
                    self.last_error = str(exc)

            proc = None
            if self.backend is not None:
                try:
                    proc = self.backend.find_process()
                except Exception as exc:
                    self.last_error = f"Process query failed: {exc}"

            if proc is not None and proc.get("install_dir"):
                inst = Path(proc["install_dir"])
                if inst not in self._install_dirs:
                    self._install_dirs.append(inst)
                    self._dir_cache = None

            # Import historical saves before deciding whether a new timer is eligible.
            if self._last_save_scan is None:
                self._sync_saves()

            was_running = self._running
            self._tick(proc, now)

            if self._last_save_scan is None or now - self._last_save_scan >= 1.0 or was_running != self._running:
                self._sync_saves()

            run = self.active_run
            if proc is not None and run is not None and not run["completed"] and run["world"] >= 4:
                live: dict[str, Any] = {}
                files: list[str] = []
                try:
                    live = self.backend.live_state(proc) or {}
                except Exception as exc:
                    self.last_error = f"Live state query failed: {exc}"
                try:
                    files = self.backend.open_files(proc) or []
                except Exception as exc:
                    self.last_error = f"Open-file query failed: {exc}"

                scene = live.get("scene")
                final_area = run["world"] >= 5 or (
                    run["world"] == 4 and isinstance(scene, int) and 44000 <= scene <= 44999
                )
                # If a reliable live scene says the player loaded an earlier area,
                # do not attribute an ending to that earlier state.
                if isinstance(scene, int) and 10000 <= scene < 40000 and not (19000 <= scene <= 19999):
                    final_area = False
                detected = any(is_ending_video(f) for f in files) or is_ending_video(live.get("video"))
                if final_area and detected:
                    self._record_ending()

            important = any(s not in self._announced for s in self.progress["unlocked"])
            self._persist(force=important or (was_running and not self._running))
            return self._drain("live")

    def collection_progress(self) -> dict[str, Any]:
        with self._lock:
            run = self.active_run
            if run is None:
                return {}
            return {
                "playthrough": run["id"],
                "gossip": [len(run["gossip"]), len(RULES["gossip"]["entries"])],
                "snoop": [len(run["snoop"]), len(RULES["snoop"]["entries"])],
                "play_seconds": run["play_seconds"],
                "timer_eligible": run["timer_eligible"],
                "completed": run["completed"],
            }

    def close(self) -> None:
        with self._lock:
            self._persist(force=True)
            if self.backend is not None and hasattr(self.backend, "close"):
                self.backend.close()

    def matches_modules(self, exe_name: str, modules: dict[str, Any]) -> bool:
        return identify_process(exe_name, modules)

    def matches_process(self, pid: int) -> bool:
        if sys.platform != "win32":
            return False
        from .syberia2_46510 import _modules
        modules = _modules(int(pid))
        name = "game.exe" if "game.exe" in modules else "syberia.exe"
        return identify_process(name, modules)

    def format_save(self, parsed: dict[str, Any]) -> str:
        return (
            f"[syberia save] scene {parsed.get('current_scene')}, "
            f"{len(parsed.get('inventory', {}))} inventory items, saved {parsed.get('saved_at')}"
        )


Syberia1Adapter = SyberiaAdapter
