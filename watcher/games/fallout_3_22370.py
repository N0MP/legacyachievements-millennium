r"""Fallout 3 (Steam AppID 22370) adapter.

Read-only .fos save, autosave and quicksave parser, plus read-only live memory
tracking for the verified Steam Fallout 3 1.7.0.4 executable.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path
from typing import Any

from .base import GameAdapter, find_steam_userdata_dirs
from .saints_row_2_9480 import _find_module_base

class FosError(ValueError):
    pass

MISC = [
 "Quests Completed","Locations Discovered","People Killed","Creatures Killed",
 "Locks Picked","Computers Hacked","Stimpaks Taken","Rad-X Taken","RadAway Taken",
 "Chems Taken","Times Addicted","Mines Disarmed","Speech Successes","Pockets Picked",
 "Pants Exploded","Books Read","Bobbleheads Found","Weapons Created","People Mezzed",
 "Captives Rescued","Sandman Kills","Paralyzing Punches","Robots Disabled",
 "Contracts Completed","Corpses Eaten","Mysterious Stranger Visits"
]
# Change-form type codes from xEdit wbDefinitionsFO3Saves.wbChangeTypes.
# These are save-file change types, not plugin record type numbers.
TYPES = {
    0: "REFR", 1: "ACHR", 2: "ACRE", 3: "PMIS", 4: "PGRE", 5: "PBEA", 6: "PFLA",
    7: "CELL", 8: "INFO", 9: "QUST", 10: "NPC_", 11: "CREA", 12: "ACTI", 13: "TACT",
    14: "TERM", 15: "ARMO", 16: "BOOK", 17: "CLOT", 18: "CONT", 19: "DOOR", 20: "INGR",
    21: "LIGH", 22: "MISC", 23: "STAT", 24: "MSTT", 25: "FURN", 26: "WEAP", 27: "AMMO",
    28: "KEYM", 29: "ALCH", 30: "IDLM", 31: "NOTE", 32: "ECZN", 33: "CLAS", 34: "FACT",
    35: "PACK", 36: "NAVM", 37: "FLST", 38: "LVLC", 39: "LVLN", 40: "LVLI", 41: "WATR",
}

class Reader:
 def __init__(self,data,pos=0,end=None):
  self.d=data; self.p=pos; self.end=len(data) if end is None else end
  if not 0<=pos<=self.end<=len(data): raise FosError("invalid reader bounds")
 def take(self,n):
  if n<0 or self.p+n>self.end: raise FosError(f"truncated data at {self.p}, need {n} bytes")
  b=self.d[self.p:self.p+n];self.p+=n;return b
 def num(self,fmt="I"):
  return struct.unpack("<"+fmt,self.take(struct.calcsize("<"+fmt)))[0]
 def sep(self):
  if self.take(1)!=b"|": raise FosError(f"missing delimiter at {self.p-1}")
 def field(self,fmt="I"):
  v=self.num(fmt);self.sep();return v
 def string(self):
  n=self.num("H");self.sep();b=self.take(n);self.sep()
  try:return b.decode("utf-8")
  except UnicodeDecodeError:return b.decode("cp1252",errors="replace")
 def vs(self):
  b=self.num("B");k=b&3
  if k==0:return b>>2
  if k==1:return (b|(self.num("B")<<8))>>2
  if k==2:return (b|(self.num("B")<<8)|(self.num("B")<<16)|(self.num("B")<<24))>>2
  raise FosError(f"invalid vsval at {self.p-1}")
 def count(self,limit=100000):
  n=self.vs();self.sep()
  if n>limit:raise FosError(f"count {n} exceeds limit")
  return n
 def ref(self):
  b=self.take(3);self.sep();return b
 def done(self):
  if self.p!=self.end:raise FosError(f"{self.end-self.p} unread bytes at {self.p}")

def resolve(raw,ids):
 if len(raw)!=3:raise FosError("invalid RefID")
 k=raw[0]>>6;v=int.from_bytes(raw,"big")&0x3fffff
 if k==0:
  if v==0:return 0
  if v>len(ids):raise FosError(f"FormID index {v} outside table of {len(ids)}")
  return ids[v-1]
 if k==1:return v
 if k==2:return 0xff000000|v
 raise FosError("unsupported RefID type 3")

def parse_bytes(data):
 try:return _parse(bytes(data))
 except FosError:raise
 except (struct.error,IndexError,OverflowError,ValueError,zlib.error) as e:
  raise FosError(str(e)) from e

def _parse(d):
 r=Reader(d)
 if r.take(11)!=b"FO3SAVEGAME":raise FosError("not a Fallout 3 save")
 hs=r.num()
 if hs>4096 or 15+hs>len(d):raise FosError("invalid header size")
 h=Reader(d,15,15+hs)
 version=h.field()
 if h.p+1<h.end and d[h.p:h.p+1].isalpha():
  raise FosError("Fallout: New Vegas save is not supported")
 width=h.field();height=h.field();number=h.field()
 name=h.string();title=h.string();level=h.field();location=h.string();playtime=h.string()
 h.done()
 if not (0<width<=8192 and 0<height<=8192):raise FosError("invalid screenshot dimensions")
 r.p=15+hs
 r.take(width*height*3)
 trailer=r.num("B")
 if trailer!=0x15:raise FosError("invalid post-screenshot marker")
 ps=r.num();pc=r.num("B");r.sep()
 start=r.p
 plugins=[r.string() for _ in range(pc)]
 if not plugins or plugins[0].lower()!="fallout3.esm":raise FosError("Fallout3.esm is not the first plugin")
 if r.p-start+2!=ps:raise FosError("plugin block size mismatch")
 names=["formids","unknown","global1","changes","global3","global1_count","global3_count","change_count"]
 vals=[r.num() for _ in names]
 flt=dict(zip(names,vals))
 g1,cf,g3,fi,unk=(flt[k] for k in ["global1","changes","global3","formids","unknown"])
 if not (r.p<=g1<=cf<=g3<=fi<unk<=len(d)):raise FosError("invalid file location table")
 fr=Reader(d,fi,unk)
 n=fr.num()
 if n>(unk-fi-4)//4:raise FosError("invalid FormID count")
 ids=list(struct.unpack("<"+"I"*n,fr.take(4*n)))

 def globals_(a,b,count):
  if count>256:raise FosError("too many global blocks")
  q=Reader(d,a,b);out={}
  for _ in range(count):
   t=q.num();ln=q.num()
   if t in out:raise FosError("duplicate global block")
   out[t]=q.take(ln)
  q.done();return out
 global1=globals_(g1,cf,flt["global1_count"])
 global3=globals_(g3,fi,flt["global3_count"])
 if flt["change_count"]>(g3-cf)//10:raise FosError("invalid change count")
 q=Reader(d,cf,g3);changes=[]
 for i in range(flt["change_count"]):
  raw=q.take(3);flags=q.num();tb=q.num("B");ver=q.num("B")
  sc=tb>>6
  if sc==3:raise FosError("invalid change length class")
  ln=q.num(["B","H","I"][sc])
  off=q.p;body=q.take(ln)
  changes.append(dict(id=resolve(raw,ids),flags=flags,type=tb&63,version=ver,data=body,offset=off))
 q.done()
 misc={}
 if 0 in global1:
  m=Reader(global1[0]);cnt=m.field()
  if cnt!=26:raise FosError(f"unexpected Fallout 3 misc stat count {cnt}")
  for k in MISC:misc[k]=m.field()
  m.done()
 else:raise FosError("missing misc stats")
 return dict(header=dict(version=version,width=width,height=height,save_number=number,
  player_name=name,player_title=title,level=level,location=location,playtime=playtime),
  plugins=plugins,flt=flt,global1=global1,global3=global3,changes=changes,formids=ids,
  misc=misc,byid={c["id"]:c for c in changes},size=len(d))

def parse(path):
 return parse_bytes(Path(path).read_bytes())

def hx(i):return f"{i:08X}"

def quest(c):
 f=c["flags"];r=Reader(c["data"])
 known=0x2|0x4|0x80000000|0x40000000|0x20000000
 if f&~known:raise FosError(f"unknown quest change flags {f:08X}")
 out=dict(flags=0,completed=False,stages=[],stage_entries={},variables={},objectives={})
 if f&2:
  out["flags"]=r.field("B");out["completed"]=bool(out["flags"]&2)
 if f&4:out["script_delay"]=r.field("f")
 if f&0x80000000:
  for _ in range(r.count()):
   idx=r.field("B");done=r.field("B");entries=[]
   for _ in range(r.count()):
    e=r.field("B");has=r.field("B")
    date=r.field() if has else None
    entries.append(dict(index=e,date=date))
   out["stage_entries"][idx]=entries
   if done:out["stages"].append(idx)
 if f&0x40000000:
  for _ in range(r.count()):
   idx=r.field()
   out["variables"][idx&0x7fffffff]=r.ref().hex() if idx&0x80000000 else r.field("d")
  out["script_tail"]=[r.count(),r.count()]
 if f&0x20000000:
  for _ in range(r.count()):
   idx=r.field();out["objectives"][idx]=r.field()
 r.done()
 return out

# ---------------------------------------------------------------- achievement rules

APPID = 22370
RULES = {'vault-101-citizenship-award': {'kind': 'quest',
                                 'plugin': 'Fallout3.esm',
                                 'local_form_id': '00014E84',
                                 'stage_done_any': [10]},
 'the-g-o-a-t-whisperer': {'kind': 'quest',
                           'plugin': 'Fallout3.esm',
                           'local_form_id': '00014E85',
                           'stage_done_any': [80]},
 'escape': {'kind': 'quest', 'plugin': 'Fallout3.esm', 'local_form_id': '00014E86', 'stage_done_any': [200]},
 'following-in-his-footsteps': {'kind': 'quest',
                                'plugin': 'Fallout3.esm',
                                'local_form_id': '00014E87',
                                'stage_done_any': [175, 200]},
 'galaxy-news-radio': {'kind': 'quest',
                       'plugin': 'Fallout3.esm',
                       'local_form_id': '00014E88',
                       'stage_done_any': [200]},
 'scientific-pursuits': {'kind': 'quest',
                         'plugin': 'Fallout3.esm',
                         'local_form_id': '00014E89',
                         'stage_done_any': [200]},
 'tranquility-lane': {'kind': 'quest',
                      'plugin': 'Fallout3.esm',
                      'local_form_id': '00014E8A',
                      'stage_done_any': [200]},
 'the-waters-of-life': {'kind': 'quest',
                        'plugin': 'Fallout3.esm',
                        'local_form_id': '00014E8B',
                        'stage_done_any': [200]},
 'picking-up-the-trail': {'kind': 'quest',
                          'plugin': 'Fallout3.esm',
                          'local_form_id': '00014E8C',
                          'stage_done_any': [200]},
 'rescue-from-paradise': {'kind': 'quest',
                          'plugin': 'Fallout3.esm',
                          'local_form_id': '00014E8D',
                          'stage_done_any': [200]},
 'finding-the-garden-of-eden': {'kind': 'quest',
                                'plugin': 'Fallout3.esm',
                                'local_form_id': '00014E8E',
                                'stage_done_any': [200]},
 'the-american-dream': {'kind': 'quest',
                        'plugin': 'Fallout3.esm',
                        'local_form_id': '00014E8F',
                        'stage_done_any': [200]},
 'take-it-back': {'kind': 'quest',
                  'plugin': 'Fallout3.esm',
                  'local_form_id': '00014E91',
                  'stage_done_any': [200]},
 'big-trouble-in-big-town': {'kind': 'quest',
                             'plugin': 'Fallout3.esm',
                             'local_form_id': '00014E94',
                             'stage_done_any': [50]},
 'the-superhuman-gambit': {'kind': 'quest',
                           'plugin': 'Fallout3.esm',
                           'local_form_id': '00014E95',
                           'stage_done_any': [200]},
 'the-wasteland-survival-guide': {'kind': 'quest',
                                  'plugin': 'Fallout3.esm',
                                  'local_form_id': '00014E96',
                                  'stage_done_any': [215, 225, 250]},
 'those': {'kind': 'quest', 'plugin': 'Fallout3.esm', 'local_form_id': '00014E97', 'stage_done_any': [100]},
 'the-nuka-cola-challenge': {'kind': 'quest',
                             'plugin': 'Fallout3.esm',
                             'local_form_id': '00014E98',
                             'stage_done_any': [100]},
 'head-of-state': {'kind': 'quest',
                   'plugin': 'Fallout3.esm',
                   'local_form_id': '00014E99',
                   'stage_done_any': [100, 110]},
 'the-replicated-man': {'kind': 'quest',
                        'plugin': 'Fallout3.esm',
                        'local_form_id': '00014E9B',
                        'quest_completed_flag': True},
 'blood-ties': {'kind': 'quest',
                'plugin': 'Fallout3.esm',
                'local_form_id': '00014E9C',
                'stage_done_any': [100]},
 'oasis': {'kind': 'quest', 'plugin': 'Fallout3.esm', 'local_form_id': '0002A274', 'stage_done_any': [100]},
 'the-power-of-the-atom': {'kind': 'quest',
                           'plugin': 'Fallout3.esm',
                           'local_form_id': '00014E9E',
                           'stage_done_any': [200, 210]},
 'tenpenny-tower': {'kind': 'quest',
                    'plugin': 'Fallout3.esm',
                    'local_form_id': '00014E9F',
                    'stage_done_any': [200]},
 'strictly-business': {'kind': 'quest',
                       'plugin': 'Fallout3.esm',
                       'local_form_id': '00014EA0',
                       'stage_done_any': [200]},
 'you-gotta-shoot-em-in-the-head': {'kind': 'quest',
                                    'plugin': 'Fallout3.esm',
                                    'local_form_id': '00014EA1',
                                    'stage_done_any': [100]},
 'stealing-independence': {'kind': 'quest',
                           'plugin': 'Fallout3.esm',
                           'local_form_id': '00014EA2',
                           'stage_done_any': [100]},
 'trouble-on-the-homefront': {'kind': 'quest',
                              'plugin': 'Fallout3.esm',
                              'local_form_id': '00014EA3',
                              'stage_done_any': [210, 230, 240]},
 'agathas-song': {'kind': 'quest',
                  'plugin': 'Fallout3.esm',
                  'local_form_id': '00014EA4',
                  'stage_done_any': [100, 150]},
 'reillys-rangers': {'kind': 'quest',
                     'plugin': 'Fallout3.esm',
                     'local_form_id': '00014EA5',
                     'stage_done_any': [100]},
 'reaver': {'kind': 'level_karma', 'min_level': 8, 'karma_band': 'evil', 'good_min': 250, 'evil_max': -250},
 'mercenary': {'kind': 'level_karma',
               'min_level': 8,
               'karma_band': 'neutral',
               'good_min': 250,
               'evil_max': -250},
 'protector': {'kind': 'level_karma',
               'min_level': 8,
               'karma_band': 'good',
               'good_min': 250,
               'evil_max': -250},
 'harbinger-of-war': {'kind': 'level_karma',
                      'min_level': 14,
                      'karma_band': 'evil',
                      'good_min': 250,
                      'evil_max': -250},
 'pinnacle-of-survival': {'kind': 'level_karma',
                          'min_level': 14,
                          'karma_band': 'neutral',
                          'good_min': 250,
                          'evil_max': -250},
 'ambassador-of-peace': {'kind': 'level_karma',
                         'min_level': 14,
                         'karma_band': 'good',
                         'good_min': 250,
                         'evil_max': -250},
 'scourge-of-humanity': {'kind': 'level_karma',
                         'min_level': 20,
                         'karma_band': 'evil',
                         'good_min': 250,
                         'evil_max': -250},
 'paradigm-of-humanity': {'kind': 'level_karma',
                          'min_level': 20,
                          'karma_band': 'neutral',
                          'good_min': 250,
                          'evil_max': -250},
 'last-best-hope-of-humanity': {'kind': 'level_karma',
                                'min_level': 20,
                                'karma_band': 'good',
                                'good_min': 250,
                                'evil_max': -250},
 'weaponsmith': {'kind': 'globals_all_at_least',
                 'threshold': 1,
                 'globals': {'countBottlecap': '000BAFEC',
                             'countDartgun': '000BAFED',
                             'countDeathclaw': '000BAFEE',
                             'countNuka': '000BAFEF',
                             'countRailway': '000BAFF0',
                             'countRockit': '000BAFF1',
                             'countShishkebab': '000BAFF2'},
                 'or_global': {'countWeapAchievement': '000A6AD3', 'at_least': 1}},
 'doesnt-play-well-with-others': {'kind': 'misc_stat', 'stat': 'People Killed', 'at_least': 300},
 'slayer-of-beasts': {'kind': 'misc_stat', 'stat': 'Creatures Killed', 'at_least': 300},
 'silver-tongued-devil': {'kind': 'misc_stat', 'stat': 'Speech Successes', 'at_least': 50},
 'data-miner': {'kind': 'misc_stat', 'stat': 'Computers Hacked', 'at_least': 50},
 'keys-are-for-cowards': {'kind': 'misc_stat', 'stat': 'Locks Picked', 'at_least': 50},
 'one-man-scouting-party': {'kind': 'misc_stat', 'stat': 'Locations Discovered', 'at_least': 100},
 'psychotic-prankster': {'kind': 'misc_stat', 'stat': 'Pants Exploded', 'at_least': 1},
 'the-bigger-they-are': {'kind': 'global',
                         'global': '000A3031',
                         'name': 'behemoth kill counter',
                         'at_least': 5},
 'yes-i-play-with-dolls': {'kind': 'misc_stat', 'stat': 'Bobbleheads Found', 'at_least': 10},
 'vault-tec-c-e-o': {'kind': 'misc_stat', 'stat': 'Bobbleheads Found', 'at_least': 20},
 'aiding-the-outcasts': {'kind': 'quest',
                         'plugin': 'Anchorage.esm',
                         'local_form_id': '000009BE',
                         'stage_done_any': [200]},
 'operation-anchorage': {'kind': 'quest',
                         'plugin': 'Anchorage.esm',
                         'local_form_id': '000014F6',
                         'stage_done_any': [200]},
 'the-guns-of-anchorage': {'kind': 'quest',
                           'plugin': 'Anchorage.esm',
                           'local_form_id': '000009BF',
                           'stage_done_any': [200]},
 'paving-the-way': {'kind': 'quest',
                    'plugin': 'Anchorage.esm',
                    'local_form_id': '000009C0',
                    'stage_done_any': [200]},
 'into-the-pitt': {'kind': 'quest',
                   'plugin': 'ThePitt.esm',
                   'local_form_id': '0000108C',
                   'stage_done_any': [200]},
 'unsafe-working-conditions': {'kind': 'quest',
                               'plugin': 'ThePitt.esm',
                               'local_form_id': '0000108B',
                               'stage_done_any': [200]},
 'free-labor': {'kind': 'quest',
                'plugin': 'ThePitt.esm',
                'local_form_id': '0000108D',
                'stage_done_any': [200, 205]},
 'mill-worker': {'kind': 'quest_variable',
                 'plugin': 'ThePitt.esm',
                 'local_form_id': '0000A686',
                 'quest': 'DLC01FFCollection',
                 'any_of': [{'variable_index': 1, 'name': 'ingotsTurnedIn', 'at_least': 100},
                            {'variable_index': 44, 'name': 'AchievementGo', 'at_least': 1}]},
 'death-from-above': {'kind': 'quest',
                      'plugin': 'BrokenSteel.esm',
                      'local_form_id': '00000802',
                      'stage_done_any': [200]},
 'shock-value': {'kind': 'quest',
                 'plugin': 'BrokenSteel.esm',
                 'local_form_id': '00000AFD',
                 'stage_done_any': [200]},
 'who-dares-wins': {'kind': 'quest',
                    'plugin': 'BrokenSteel.esm',
                    'local_form_id': '000011AD',
                    'stage_done_any': [200]},
 'devil': {'kind': 'level_karma', 'min_level': 30, 'karma_band': 'evil', 'good_min': 250, 'evil_max': -250},
 'true-mortal': {'kind': 'level_karma',
                 'min_level': 30,
                 'karma_band': 'neutral',
                 'good_min': 250,
                 'evil_max': -250},
 'messiah': {'kind': 'level_karma', 'min_level': 30, 'karma_band': 'good', 'good_min': 250, 'evil_max': -250},
 'the-local-flavor': {'kind': 'quest',
                      'plugin': 'PointLookout.esm',
                      'local_form_id': '00005846',
                      'stage_done_any': [200]},
 'walking-with-spirits': {'kind': 'quest',
                          'plugin': 'PointLookout.esm',
                          'local_form_id': '00005847',
                          'stage_done_any': [200]},
 'a-meeting-of-the-minds': {'kind': 'quest_any',
                            'plugin': 'PointLookout.esm',
                            'quests': [{'local_form_id': '0000584A', 'stage_done_any': [200, 201]},
                                       {'local_form_id': '0000584B', 'stage_done_any': [200, 201]}]},
 'bog-walker': {'kind': 'quest_variable',
                'plugin': 'PointLookout.esm',
                'local_form_id': '000103A1',
                'quest': 'DLC04AchievementQuest',
                'variable_index': 1,
                'name': 'MarkersFound',
                'at_least': 29},
 'not-of-this-world': {'kind': 'quest',
                       'plugin': 'Zeta.esm',
                       'local_form_id': '00000802',
                       'stage_done_any': [200]},
 'among-the-stars': {'kind': 'quest',
                     'plugin': 'Zeta.esm',
                     'local_form_id': '00000803',
                     'stage_done_any': [200]},
 'this-galaxy-aint-big-enough': {'kind': 'quest',
                                 'plugin': 'Zeta.esm',
                                 'local_form_id': '00000804',
                                 'stage_done_any': [200]},
 'alien-archivist': {'kind': 'quest_variable',
                     'plugin': 'Zeta.esm',
                     'local_form_id': '00003419',
                     'quest': 'DLC05Generic',
                     'variable_index': 1,
                     'name': 'DLC05HoloCount',
                     'at_least': 25,
                     'or_equals': -1}}
POINTS = {'vault-101-citizenship-award': 6,
 'the-g-o-a-t-whisperer': 6,
 'escape': 13,
 'following-in-his-footsteps': 13,
 'galaxy-news-radio': 13,
 'scientific-pursuits': 13,
 'tranquility-lane': 13,
 'the-waters-of-life': 13,
 'picking-up-the-trail': 13,
 'rescue-from-paradise': 13,
 'finding-the-garden-of-eden': 13,
 'the-american-dream': 13,
 'take-it-back': 26,
 'big-trouble-in-big-town': 13,
 'the-superhuman-gambit': 13,
 'the-wasteland-survival-guide': 13,
 'those': 13,
 'the-nuka-cola-challenge': 13,
 'head-of-state': 13,
 'the-replicated-man': 13,
 'blood-ties': 13,
 'oasis': 13,
 'the-power-of-the-atom': 13,
 'tenpenny-tower': 13,
 'strictly-business': 13,
 'you-gotta-shoot-em-in-the-head': 13,
 'stealing-independence': 13,
 'trouble-on-the-homefront': 13,
 'agathas-song': 13,
 'reillys-rangers': 13,
 'reaver': 6,
 'mercenary': 6,
 'protector': 6,
 'harbinger-of-war': 13,
 'pinnacle-of-survival': 13,
 'ambassador-of-peace': 13,
 'scourge-of-humanity': 19,
 'paradigm-of-humanity': 19,
 'last-best-hope-of-humanity': 19,
 'weaponsmith': 19,
 'doesnt-play-well-with-others': 13,
 'slayer-of-beasts': 13,
 'silver-tongued-devil': 13,
 'data-miner': 13,
 'keys-are-for-cowards': 13,
 'one-man-scouting-party': 13,
 'psychotic-prankster': 6,
 'the-bigger-they-are': 13,
 'yes-i-play-with-dolls': 6,
 'vault-tec-c-e-o': 19,
 'aiding-the-outcasts': 13,
 'operation-anchorage': 26,
 'the-guns-of-anchorage': 13,
 'paving-the-way': 13,
 'into-the-pitt': 13,
 'unsafe-working-conditions': 13,
 'free-labor': 26,
 'mill-worker': 13,
 'death-from-above': 19,
 'shock-value': 19,
 'who-dares-wins': 19,
 'devil': 13,
 'true-mortal': 13,
 'messiah': 13,
 'the-local-flavor': 13,
 'walking-with-spirits': 13,
 'a-meeting-of-the-minds': 13,
 'bog-walker': 26,
 'not-of-this-world': 13,
 'among-the-stars': 13,
 'this-galaxy-aint-big-enough': 26,
 'alien-archivist': 13}
ALL_SLUGS = list(RULES)
KARMA_SLUGS = [s for s, r in RULES.items() if r["kind"] == "level_karma"]
MAX_SAVE_SIZE = 128 * 1024 * 1024
SAVE_FOOTER = bytes.fromhex("05000000000000007c")


def globals_of(save):
    out = {}
    block = save["global1"].get(3)
    if not block:
        return out
    r = Reader(block)
    for _ in range(r.count()):
        fid = resolve(r.ref(), save["formids"])
        out[fid] = r.field("f")
    r.done()
    return out


def plugin_index(save, plugin):
    for i, name in enumerate(save["plugins"]):
        if name.lower() == plugin.lower():
            return i
    return None


def player_karma(save):
    change = save["byid"].get(0x14)
    if not change:
        raise FosError("player reference 00000014 missing")
    data = change["data"]
    values = []
    for k in range(219):
        off = 28 + k * 5
        if off + 5 > len(data) or data[off + 4] != 0x7C:
            raise FosError("player actor-value layout mismatch")
        values.append(struct.unpack_from("<f", data, off)[0])
    karma = values[96]
    if not math.isfinite(karma):
        raise FosError("invalid player karma")
    return karma


def karma_band(karma):
    if karma >= 250:
        return "good"
    if karma <= -250:
        return "evil"
    return "neutral"


def variable_number(state, index):
    if state is None:
        return None
    value = state["variables"].get(index)
    if value is None or isinstance(value, str):
        return None
    return value


def unlocked(state, rule):
    kind = rule["kind"]
    quests = state["quests"]
    if kind == "quest":
        q = quests.get((rule["plugin"].lower(), rule["local_form_id"]))
        if q is None:
            return False
        if rule.get("quest_completed_flag"):
            return bool(q["completed"])
        return any(stage in q["stages"] for stage in rule.get("stage_done_any", []))
    if kind == "quest_any":
        for item in rule["quests"]:
            q = quests.get((rule["plugin"].lower(), item["local_form_id"]))
            if q and any(stage in q["stages"] for stage in item["stage_done_any"]):
                return True
        return False
    if kind == "misc_stat":
        return state["misc"].get(rule["stat"], 0) >= rule["at_least"]
    if kind == "global":
        return state["globals"].get(int(rule["global"], 16), 0) >= rule["at_least"]
    if kind == "globals_all_at_least":
        g = state["globals"]
        if all(g.get(int(fid, 16), 0) >= rule["threshold"] for fid in rule["globals"].values()):
            return True
        extra = rule.get("or_global")
        if extra:
            fid = extra.get("global") or extra["countWeapAchievement"]
            return g.get(int(fid, 16), 0) >= extra["at_least"]
        return False
    if kind == "quest_variable":
        q = quests.get((rule["plugin"].lower(), rule["local_form_id"]))
        if "any_of" in rule:
            for item in rule["any_of"]:
                value = variable_number(q, item["variable_index"])
                if value is not None and value >= item["at_least"]:
                    return True
            return False
        value = variable_number(q, rule["variable_index"])
        if value is None:
            return False
        return value >= rule["at_least"] or ("or_equals" in rule and value == rule["or_equals"])
    if kind == "level_karma":
        karma = state["karma"]
        return (state["level"] >= rule["min_level"] and math.isfinite(karma)
                and karma_band(karma) == rule["karma_band"])
    raise FosError("unknown rule kind " + kind)


QUEST_KEYS = []
GLOBAL_IDS = []
for _rule in RULES.values():
    if "plugin" in _rule:
        for _item in _rule.get("quests", [_rule]):
            _key = (_rule["plugin"].lower(), _item["local_form_id"])
            if _key not in QUEST_KEYS:
                QUEST_KEYS.append(_key)
    if _rule["kind"] == "global":
        GLOBAL_IDS.append(int(_rule["global"], 16))
    elif _rule["kind"] == "globals_all_at_least":
        GLOBAL_IDS.extend(int(v, 16) for v in _rule["globals"].values())
        if "or_global" in _rule:
            _e = _rule["or_global"]
            GLOBAL_IDS.append(int(_e.get("global") or _e["countWeapAchievement"], 16))
GLOBAL_IDS = list(dict.fromkeys(GLOBAL_IDS))
VARIABLE_QUESTS = {
    (r["plugin"].lower(), r["local_form_id"])
    for r in RULES.values() if r["kind"] == "quest_variable"
}


def evaluate(parsed):
    return [slug for slug, rule in RULES.items() if unlocked(parsed, rule)]


def decode_save(data):
    if len(data) > MAX_SAVE_SIZE:
        raise FosError("save file is too large")
    save = parse_bytes(data)
    d = bytes(data) if not isinstance(data, bytes) else data
    tail = save["flt"]["unknown"]
    if save["header"]["version"] == 48 and (len(d) - tail != len(SAVE_FOOTER) or d[tail:] != SAVE_FOOTER):
        raise FosError("invalid or truncated save footer")
    quests = {}
    for plugin, local in QUEST_KEYS:
        idx = plugin_index(save, plugin)
        if idx is None:
            continue
        change = save["byid"].get((idx << 24) | int(local, 16))
        if change is not None and change["type"] == 9:
            quests[(plugin, local)] = quest(change)
    result = {
        "header": save["header"],
        "plugins": save["plugins"],
        "level": save["header"]["level"],
        "karma": player_karma(save),
        "misc": save["misc"],
        "globals": globals_of(save),
        "quests": quests,
        "checksum_ok": True,
    }
    result["unlocked"] = evaluate(result)
    return result


# ---------------------------------------------------------------- live memory

# Steam Fallout 3 1.7.0.4. Addresses are preferred-base virtual addresses;
# the executable supports ASLR, so runtime addresses are relocated.
PREFERRED_IMAGE_BASE = 0x00400000
EXE_TIMESTAMP = 0x60A80E56
EXE_SIZE = 0x0111F000
EXE_SHA256 = "c3f97c2255fa041a851c17cf372d69aaadd8694e2dc4230ba556001bbfbd2f3e"
EXE_VERSION = "1.7.0.4"
G_PLAYER = 0x0123C674
G_DATA_HANDLER = 0x012249E4
G_FORMS = 0x01224B84
G_MISC = 0x01223230
VT_PLAYER = 0x00F93958
VT_PLAYER_AV = 0x00F93EC8
VT_NPC = 0x00F72E54
VT_QUEST = 0x00F77C80
VT_GLOBAL = 0x00F7054C
VT_FORMS = 0x00F6EF14
VT_CELL = 0x00F74F00
VT_MISC_SETTING = 0x00F3C25C
KARMA_OFFSET = 0x324 + 23 * 4
READ_ONLY_ACCESS = 0x0010 | 0x0400  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION

# Instruction sequences without absolute addresses, unaffected by ASLR.
CODE_SIGNATURES = {
    0x006F3540: "558bec8b450c",
    0x00711EF0: "558bec535657",
    0x00774340: "558bec8d414485c0741d8a5508",
    0x0077436D: "8a40015dc20400",
    0x007DD280: "8b491c83c130",
    0x006E6770: "8b41040fb7510c",
    0x008C2CD1: "68240100008d8600020000",
    0x008C2CE4: "68240100008d8624030000",
    0x00788627: "8b790c85ff746e530f57c9568b3785f6",
    0x007739C8: "8bd9",
}


class MemoryReadError(ValueError):
    pass


def _valid_ptr(addr):
    return isinstance(addr, int) and 0x00010000 <= addr < 0xFFFE0000


def _find_pid():
    if sys.platform != "win32":
        return None
    from . import _running_process_ids
    pids = _running_process_ids("fallout3.exe")
    return pids[0] if pids else None


class WindowsFallout3MemoryBackend:
    """Strictly read-only Windows process access."""

    def __init__(self, pid):
        self.pid = int(pid)
        self.handle = None
        self._base = 0
        self.exe_path = None
        if sys.platform != "win32":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.ReadProcessMemory.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.ReadProcessMemory.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.GetExitCodeProcess.restype = ctypes.c_int
        k32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.QueryFullProcessImageNameW.restype = ctypes.c_int
        self._k32 = k32
        self.handle = k32.OpenProcess(READ_ONLY_ACCESS, 0, self.pid)
        if self.handle:
            buf = ctypes.create_unicode_buffer(32768)
            size = ctypes.c_uint32(len(buf))
            if k32.QueryFullProcessImageNameW(self.handle, 0, buf, ctypes.byref(size)):
                self.exe_path = buf.value
            self._base = _find_module_base(self.pid, "fallout3.exe") or 0

    @property
    def attached(self):
        if not self.handle:
            return False
        code = ctypes.c_uint32()
        return bool(self._k32.GetExitCodeProcess(self.handle, ctypes.byref(code))) and code.value == 259

    def module_base(self):
        if not self._base and self.handle:
            self._base = _find_module_base(self.pid, "fallout3.exe") or 0
        return self._base

    def read_bytes(self, addr, size):
        if not self.handle or size <= 0 or not _valid_ptr(addr) or addr + size > 0x100000000:
            return None
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = self._k32.ReadProcessMemory(self.handle, addr, buf, size, ctypes.byref(n))
        return buf.raw if ok and n.value == size else None

    def close(self):
        if self.handle and sys.platform == "win32":
            self._k32.CloseHandle(self.handle)
        self.handle = None


class Fallout3MemoryPoller:
    def __init__(self, backend=None):
        self.backend = backend
        self._injected = backend is not None
        self._last_scan = -10.0
        self._verified_backend = None
        self._rejected = False
        self._form_cache = {}
        self._mod_cache = None
        self._previous = set()
        self.status = "inactive"
        self.snapshot = None

    def close(self):
        if self.backend is not None and not self._injected:
            self.backend.close()
        if not self._injected:
            self.backend = None
        self._verified_backend = None
        self._rejected = False
        self._form_cache.clear()
        self._mod_cache = None
        self._previous = set()
        self.snapshot = None
        self.status = "inactive"

    def _ensure(self):
        if self.backend is not None:
            if self._injected or self.backend.attached:
                return True
            self.close()
        if sys.platform != "win32":
            return False
        now = time.monotonic()
        if now - self._last_scan < 2.0:
            return False
        self._last_scan = now
        pid = _find_pid()
        if pid is None:
            return False
        b = WindowsFallout3MemoryBackend(pid)
        if not b.attached:
            b.close()
            return False
        self.backend = b
        return True

    def _read(self, addr, size):
        if size <= 0 or size > 65536 or not _valid_ptr(addr) or addr + size > 0x100000000:
            raise MemoryReadError("invalid memory range")
        b = self.backend.read_bytes(addr, size)
        if b is None or len(b) != size:
            raise MemoryReadError("unreadable memory")
        return b

    def _u32(self, addr):
        return struct.unpack("<I", self._read(addr, 4))[0]

    def _check_module(self, base):
        if not base:
            raise MemoryReadError("module base unavailable")
        dos = self._read(base, 64)
        if dos[:2] != b"MZ":
            raise MemoryReadError("invalid module header")
        pe = struct.unpack_from("<I", dos, 0x3C)[0]
        if not 64 <= pe <= 4096:
            raise MemoryReadError("invalid PE offset")
        hdr = self._read(base + pe, 84)
        if (hdr[:4] != b"PE" + bytes(2)
                or struct.unpack_from("<H", hdr, 4)[0] != 0x14C
                or struct.unpack_from("<I", hdr, 8)[0] != EXE_TIMESTAMP
                or struct.unpack_from("<H", hdr, 24)[0] != 0x10B
                or struct.unpack_from("<I", hdr, 80)[0] != EXE_SIZE):
            raise MemoryReadError("unsupported Fallout 3 module")
        delta = base - PREFERRED_IMAGE_BASE
        for addr, signature in CODE_SIGNATURES.items():
            expected = bytes.fromhex(signature)
            if self._read(addr + delta, len(expected)) != expected:
                raise MemoryReadError("Fallout 3 code signature mismatch")
        if self._verified_backend is not self.backend:
            exe = getattr(self.backend, "exe_path", None)
            if exe:
                try:
                    h = hashlib.sha256()
                    with open(exe, "rb") as f:
                        for chunk in iter(lambda: f.read(1024 * 1024), b""):
                            h.update(chunk)
                except OSError as exc:
                    raise MemoryReadError("cannot verify Fallout 3 executable") from exc
                if h.hexdigest() != EXE_SHA256:
                    raise MemoryReadError("unsupported Fallout 3 executable hash")
            elif not self._injected:
                raise MemoryReadError("Fallout 3 executable path unavailable")
            self._verified_backend = self.backend

    def _form(self, table, fid, vtable, form_type):
        vt, count, buckets, _ = table
        if not vt:
            return 0
        cached = self._form_cache.get(fid)
        candidates = []
        if cached:
            candidates.append(cached)
        for attempt in range(2):
            if attempt == 1:
                candidates = []
                node = self._u32(buckets + (fid % count) * 4)
                seen = set()
                while node:
                    if node in seen or len(seen) >= 256:
                        raise MemoryReadError("invalid form hash chain")
                    seen.add(node)
                    nxt, key, value = struct.unpack("<III", self._read(node, 12))
                    if key == fid:
                        candidates.append(value)
                        break
                    node = nxt
            for ptr in candidates:
                if not ptr:
                    continue
                try:
                    raw = self._read(ptr, 24)
                except MemoryReadError:
                    if attempt == 0:
                        continue
                    raise
                actual_vt = struct.unpack_from("<I", raw, 0)[0]
                actual_id = struct.unpack_from("<I", raw, 12)[0]
                if actual_vt == vtable and raw[4] == form_type and actual_id == fid:
                    self._form_cache[fid] = ptr
                    return ptr
            self._form_cache.pop(fid, None)
        return 0

    def _mods(self, handler):
        count = self._u32(handler + 0x1A4)
        if not 1 <= count <= 255:
            raise MemoryReadError("plugins are not loaded")
        raw = self._read(handler + 0x1A8, count * 4)
        key = (handler, raw)
        if self._mod_cache and self._mod_cache[0] == key:
            return self._mod_cache[1]
        mods = {}
        for i, ptr in enumerate(struct.unpack("<" + "I" * count, raw)):
            name = self._read(ptr + 0x20, 0x104).split(bytes(1), 1)[0].decode("cp1252", errors="replace").lower()
            index = self._read(ptr + 0x40C, 1)[0]
            if index != i:
                raise MemoryReadError("plugin load order is changing")
            mods[name] = i
        if mods.get("fallout3.esm") != 0:
            raise MemoryReadError("Fallout3.esm is not loaded")
        self._mod_cache = (key, mods)
        self._form_cache.clear()
        return mods

    def _snapshot(self, base):
        delta = base - PREFERRED_IMAGE_BASE
        player = self._u32(G_PLAYER + delta)
        if not player:
            return None
        p = self._read(player, 0x40)
        if (struct.unpack_from("<I", p, 0)[0] != VT_PLAYER + delta
                or p[4] != 0x3B or struct.unpack_from("<I", p, 12)[0] != 0x14):
            raise MemoryReadError("invalid player object")
        cell = struct.unpack_from("<I", p, 0x3C)[0]
        if not cell:
            return None
        c = self._read(cell, 8)
        if struct.unpack_from("<I", c, 0)[0] != VT_CELL + delta or c[4] != 0x39:
            raise MemoryReadError("invalid player cell")
        npc = struct.unpack_from("<I", p, 0x1C)[0]
        n = self._read(npc, 0x40)
        if (struct.unpack_from("<I", n, 0)[0] != VT_NPC + delta
                or n[4] != 0x2A or struct.unpack_from("<I", n, 12)[0] != 7):
            raise MemoryReadError("invalid player base object")
        level = struct.unpack_from("<H", n, 0x3C)[0]
        if not 1 <= level <= 1000:
            raise MemoryReadError("invalid player level")
        if self._u32(player + 0x9C) != VT_PLAYER_AV + delta:
            raise MemoryReadError("invalid player actor values")
        karma = struct.unpack("<f", self._read(player + KARMA_OFFSET, 4))[0]
        if not math.isfinite(karma) or abs(karma) > 1000000:
            raise MemoryReadError("invalid player karma")

        handler = self._u32(G_DATA_HANDLER + delta)
        forms = self._u32(G_FORMS + delta)
        if not handler or not forms:
            return None
        mods = self._mods(handler)
        table = struct.unpack("<4I", self._read(forms, 16))
        if table[0] != VT_FORMS + delta or not 1 <= table[1] <= 0x100000 or not _valid_ptr(table[2]):
            raise MemoryReadError("invalid form table")

        misc = {}
        pointers = struct.unpack("<26I", self._read(G_MISC + delta, 26 * 4))
        for i, ptr in enumerate(pointers):
            setting, value = struct.unpack("<II", self._read(ptr, 8))
            svt, name = struct.unpack("<II", self._read(setting, 8))
            if svt != VT_MISC_SETTING + delta or name != self._misc_names[i] + delta:
                raise MemoryReadError("invalid miscellaneous statistics")
            misc[MISC[i]] = value

        quests = {}
        for plugin, local in QUEST_KEYS:
            idx = mods.get(plugin)
            if idx is None:
                continue
            ptr = self._form(table, (idx << 24) | int(local, 16), VT_QUEST + delta, 0x47)
            if not ptr:
                continue
            q = self._read(ptr, 0x60)
            flags = q[0x3C]
            stages = []
            node = ptr + 0x44
            seen = set()
            while node:
                if node in seen or len(seen) >= 512:
                    raise MemoryReadError("invalid quest stage list")
                seen.add(node)
                item, nxt = struct.unpack("<II", self._read(node, 8))
                if item:
                    stage, done = self._read(item, 2)
                    if done:
                        stages.append(stage)
                node = nxt
            variables = {}
            if (plugin, local) in VARIABLE_QUESTS:
                events = struct.unpack_from("<I", q, 0x5C)[0]
                if events:
                    entry = self._u32(events + 0x0C)
                    seen = set()
                    while entry:
                        if entry in seen or len(seen) >= 2048:
                            raise MemoryReadError("invalid quest variable list")
                        seen.add(entry)
                        var, nxt = struct.unpack("<II", self._read(entry, 8))
                        if var:
                            raw = self._read(var, 16)
                            index = struct.unpack_from("<I", raw, 0)[0]
                            variables[index] = struct.unpack_from("<d", raw, 8)[0]
                        entry = nxt
            quests[(plugin, local)] = {
                "flags": flags, "completed": bool(flags & 2),
                "stages": stages, "variables": variables,
            }

        globals_map = {}
        for fid in GLOBAL_IDS:
            ptr = self._form(table, fid, VT_GLOBAL + delta, 0x06)
            if ptr:
                value = struct.unpack("<f", self._read(ptr + 0x24, 4))[0]
                if not math.isfinite(value):
                    raise MemoryReadError("invalid global value")
                globals_map[fid] = value

        if (self._u32(G_PLAYER + delta) != player
                or self._u32(player + 0x3C) != cell
                or self._u32(G_FORMS + delta) != forms):
            return None
        return {"level": level, "karma": karma, "misc": misc,
                "quests": quests, "globals": globals_map}

    _misc_names = [16120996, 16121016, 16121040, 16121056, 16121076, 16121092, 16121112, 16121128, 16121140, 16121156, 16121168, 16121184, 16121200, 16121220, 16121236, 16121252, 16121264, 16121284, 16121300, 16121316, 16121336, 16121352, 16121372, 16121388, 16121408, 16121424]

    def poll(self):
        try:
            if not self._ensure():
                return set()
            if self._rejected:
                return set()
            base = self.backend.module_base()
            if not base:
                return set()
            try:
                self._check_module(base)
            except MemoryReadError as exc:
                self.status = "unsupported"
                self._previous = set()
                self.snapshot = None
                # Cache definite mismatches; retry transient read failures.
                if not self._injected and str(exc).startswith("unsupported"):
                    self._rejected = True
                return set()
            current = self._snapshot(base)
            if current is None:
                self.status = "waiting"
                self._previous = set()
                self.snapshot = None
                return set()
            found = set(evaluate(current))
            self.snapshot = current
            self.status = "live"
            # Require two consecutive observations to avoid transient states
            # while the game is loading or changing cells.
            stable = found & self._previous
            self._previous = found
            return stable
        except (MemoryReadError, OSError, ValueError, struct.error, TypeError, AttributeError):
            self._previous = set()
            self.snapshot = None
            self._form_cache.clear()
            self._mod_cache = None
            if self.status != "unsupported":
                self.status = "waiting"
            return set()


# ---------------------------------------------------------------- save discovery

def default_state_path():
    override = os.environ.get("LEGACYACHIEVEMENTS_DATA_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser() / "fallout_3_22370_state.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "LegacyAchievements" / "fallout_3_22370_state.json"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(xdg) / "LegacyAchievements" / "fallout_3_22370_state.json"


def _expand(value):
    def repl(match):
        return os.environ.get(match.group(1), match.group(0))
    return os.path.expandvars(re.sub(r"%([^%]+)%", repl, str(value)))


def _custom_save_paths(game_dir):
    out = []
    for ini in ("Fallout.ini", "FalloutCustom.ini"):
        try:
            text = (game_dir / ini).read_text(encoding="utf-8-sig", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            m = re.match(r"\s*SLocalSavePath\s*=\s*(.*?)\s*$", line, re.IGNORECASE)
            if m and m.group(1):
                value = _expand(m.group(1))
                if os.name != "nt":
                    value = value.replace(chr(92), "/")
                p = Path(value)
                out.append(p if p.is_absolute() else game_dir / p)
    return out


def discover_save_dirs():
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    docs = []
    if sys.platform == "win32":
        try:
            import winreg
            for sub in ("User Shell Folders", "Shell Folders"):
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Explorer\\" + sub,
                    ) as key:
                        for name in ("Personal", "{F42EE2D3-909F-4907-8871-4C22FC0BF756}"):
                            try:
                                value, _ = winreg.QueryValueEx(key, name)
                                if value:
                                    docs.append(Path(_expand(value)))
                            except OSError:
                                pass
                except OSError:
                    pass
        except ImportError:
            pass
    docs.extend([home / "Documents", home / "My Documents", home / "OneDrive" / "Documents"])
    onedrives = []
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key):
            onedrives.append(Path(os.environ[key]))
    try:
        onedrives.extend(p for p in home.iterdir() if p.name.lower().startswith("onedrive") and p.is_dir())
    except OSError:
        pass
    for od in onedrives:
        docs.extend([od / "Documents", od / "My Documents"])

    if sys.platform != "win32":
        for steam in (home / ".steam" / "steam", home / ".local" / "share" / "Steam"):
            for appid in (22370, 22300, 22380):
                users = steam / "steamapps" / "compatdata" / str(appid) / "pfx" / "drive_c" / "users"
                for user in ("steamuser", home.name):
                    docs.append(users / user / "Documents")

    names = [
        "Fallout3", "Fallout3 GOTY", "Fallout3GOTY", "Fallout 3",
        "Fallout 3 GOTY", "Fallout 3 Game of the Year Edition",
        "Fallout3 Game of the Year Edition",
    ]
    out = []
    for doc in dict.fromkeys(docs):
        mygames = doc / "My Games"
        game_dirs = [mygames / name for name in names]
        try:
            for p in mygames.iterdir():
                low = p.name.lower().replace(" ", "").replace("-", "")
                if low.startswith("fallout3") and p.is_dir():
                    game_dirs.append(p)
        except OSError:
            pass
        for g in dict.fromkeys(game_dirs):
            out.append(g / "Saves")
            out.extend(_custom_save_paths(g))
    out.extend(find_steam_userdata_dirs(APPID))
    out.extend(find_steam_userdata_dirs(22300))
    unique = []
    seen = set()
    for p in out:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _load_catalog():
    p = Path(__file__).resolve().parents[2] / "data" / "22370.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {a["slug"]: a for a in data.get("achievements", [])}
    except (OSError, ValueError, KeyError):
        return {}


class Fallout3Adapter(GameAdapter):
    appid = APPID
    title = "Fallout 3"
    short_name = "Fallout 3"
    process_names = ("fallout3.exe",)
    default_test_slug = "vault-101-citizenship-award"
    detection_status = "verified"

    def __init__(self, memory_backend=None, state_path=None):
        self._announced = set()
        self.catalog = _load_catalog()
        self.state_path = Path(state_path) if state_path is not None else default_state_path()
        self.progress = {"unlocked": []}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("unlocked"), list):
                saved = [s for s in data["unlocked"] if isinstance(s, str)]
                self.progress["unlocked"] = [s for s in ALL_SLUGS if s in saved]
        except (OSError, ValueError, TypeError):
            pass
        self._stored = json.dumps(self.progress, sort_keys=True)
        self.memory_poller = Fallout3MemoryPoller(memory_backend)
        self._discovery_cache = None
        self._discovery_time = -100.0
        self._snapshots = {}

    def save_dirs(self, extra_dirs=None):
        out = super().save_dirs(extra_dirs)
        now = time.monotonic()
        if self._discovery_cache is None or now - self._discovery_time > 30:
            self._discovery_cache = discover_save_dirs()
            self._discovery_time = now
        seen = {str(p).lower() for p in out}
        for p in self._discovery_cache:
            if str(p).lower() not in seen:
                seen.add(str(p).lower())
                out.append(p)
        return out

    def list_save_files(self, extra_dirs=None):
        found = []
        seen = set()

        def add(p):
            try:
                if p.suffix.lower() != ".fos" or not p.is_file():
                    return
                st = p.stat()
                key = str(p).lower()
                if st.st_size > MAX_SAVE_SIZE or key in seen:
                    return
                seen.add(key)
                found.append((st.st_mtime, p))
            except OSError:
                return

        def scan(d, depth):
            try:
                entries = list(d.iterdir())
            except OSError:
                return
            for p in entries:
                try:
                    if p.is_dir():
                        if depth > 0 and not p.is_symlink():
                            scan(p, depth - 1)
                    else:
                        add(p)
                except OSError:
                    continue

        for d in self.save_dirs(extra_dirs):
            try:
                if d.is_file():
                    add(d)
                elif d.is_dir():
                    scan(d, 1)
            except OSError:
                continue
        found.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in found]

    def file_snapshot(self, path):
        """Cache large Fallout saves until their filesystem metadata changes."""
        path = Path(path)
        try:
            before = path.stat()
            sig = (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            key = str(path)
            cached = self._snapshots.get(key)
            if cached and cached[0] == sig:
                return cached[1]
            if before.st_size > MAX_SAVE_SIZE:
                return None
            with path.open("rb") as f:
                data = f.read(MAX_SAVE_SIZE + 1)
            after = path.stat()
            if len(data) > MAX_SAVE_SIZE:
                return None
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_ino) != sig:
                return None
            snap = {"path": str(path), "size": len(data), "mtime": after.st_mtime,
                    "sha256": hashlib.sha256(data).hexdigest(), "data": data}
            if len(self._snapshots) >= 256 and key not in self._snapshots:
                self._snapshots.pop(next(iter(self._snapshots)))
            self._snapshots[key] = (sig, snap)
            return snap
        except OSError:
            return None

    def parse_save(self, data):
        try:
            return decode_save(data)
        except (ValueError, struct.error, IndexError, TypeError, OverflowError, KeyError):
            return None

    def _store(self):
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.progress), encoding="utf-8")
            os.replace(tmp, self.state_path)
            self._stored = json.dumps(self.progress, sort_keys=True)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _unlocks(self, slugs, source):
        selected = set(slugs) | set(self.progress["unlocked"])
        self.progress["unlocked"] = [s for s in ALL_SLUGS if s in selected]
        if json.dumps(self.progress, sort_keys=True) != self._stored:
            self._store()
        out = []
        for slug in ALL_SLUGS:
            if slug in selected and slug not in self._announced:
                self._announced.add(slug)
                title = (self.catalog.get(slug) or {}).get("title", slug)
                out.append((slug, f"{title} [{source}]"))
        return out

    def evaluate_save_unlocks(self, parsed):
        if not parsed or parsed.get("checksum_ok") is False:
            return []
        try:
            found = evaluate(parsed)
        except (ValueError, KeyError, TypeError):
            return []
        return self._unlocks(found, "save")

    def poll_telemetry(self):
        live = self.memory_poller.poll()
        if not live and not self.progress["unlocked"]:
            return []
        return self._unlocks(live, "live")

    def close(self):
        self.memory_poller.close()

    def format_save(self, parsed):
        return (f"[Fallout 3: level {parsed['level']}; karma {parsed['karma']:.0f} "
                f"({karma_band(parsed['karma'])}); {len(parsed['unlocked'])} achievements]")


Fallout3Adapter.catalog = _load_catalog()
