// LEGO Batman 2: DC Super Heroes (Steam 213330) live achievement tracking core.
// All addresses are Steam VAs.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <cmath>
#include <string>
#include <vector>
#include <map>
#include <set>
#include <algorithm>
#include "lb2_hooks.h"

static bool ReadMem(uint32_t addr,void* out,size_t n);
static uint32_t ThreadId();

template<typename T> static T Rd(uint32_t a,T fallback=T{}) {
 T v{};return ReadMem(a,&v,sizeof(v))?v:fallback;
}
static uint32_t U32(uint32_t a){return Rd<uint32_t>(a,0);}
static uint8_t U8(uint32_t a){return Rd<uint8_t>(a,0);}

constexpr uint32_t SAVE_PTR=0x01394764, SAVE_SIZE=0xD1F8;
constexpr uint32_t CHAR_MANAGER=0x011BDEF0, CHAR_UNLOCK=0x0139945C;
constexpr uint32_t COLLECTION=0x0139951C, COLLECTION_COUNT=0x01399520;
constexpr uint32_t COMPLETION_MAX=0x01399628, PARTY=0x0138F4E0;
constexpr uint32_t SAVE_CORE=0x011C3878, SAVE_CORE_VTABLE=0x00D1983C;
constexpr int SLOT_COUNT=4;

struct Regs {
 uint32_t edi,esi,ebp,esp_unused,ebx,edx,ecx,eax;
 uint32_t eflags,id;
 uint32_t stack[1];
};

enum Ach {
 A_L1,A_L2,A_L3,A_L4,A_L5,A_L6,A_L7,A_L8,A_L9,A_L10,A_L11,A_L12,A_L13,A_L14,A_L15,
 A_GOLD,A_HALF,A_END,A_RED,A_TEAM,A_SUPER,A_CITIZENS,A_JUSTICE,A_TOY,A_VILLAINS,
 A_STUDS,A_GIRLS,A_TEST,A_COMBO,A_MACHINES,A_FLIGHT,A_LANTERN,A_KRYPTON,A_COUNT
};
struct AchDef {const char* slug;uint32_t target;};
static const AchDef kAch[A_COUNT]={
 {"theatrical-pursuits",1},{"harboring-a-criminal",1},{"arkham-asylum-antics",1},
 {"asylum-assignment",1},{"chemical-crisis",1},{"chemical-signature",1},
 {"unwelcome-guests",1},{"destination-metropolis",1},{"research-and-development",1},
 {"down-to-earth",1},{"underground-retreat",1},{"the-next-president",1},
 {"core-instability",1},{"tower-defiance",1},{"heroes-unite",1},
 {"city-slicker",250},{"halfway-through",50},{"the-end",100},{"extra-extra",2},
 {"team-building",1},{"super-hero",15},{"my-hero",50},{"justice-league",10},
 {"toy-gotham",1},{"super-villain",22},{"the-house-of-luthor",1},{"girl-power",9},
 {"test-hero",1},{"combo-hero",1},{"inferior-machines",1},
 {"its-a-bird-its-a-plane",1},{"green-lanterns-light",1},{"kal-el-last-son-of-krypton",1}
};

static const std::vector<std::string> kJustice={"batman","robin","superman","greenlantern","cyborg","flash","wonderwoman","aquaman","hawkman","martianmanhunter"};
static const std::vector<std::string> kGirls={"harleyquinn","poisonivy","catwoman","wonderwoman","hawkgirl","supergirl","batgirl","blackcanary","huntress"};
static const std::vector<std::string> kBosses={"captainboomerang","poisonivy","harleyquinn","scarecrow","madhatter","lexluthor","rasalghul","killercroc","joker","bane","sinestro","brainiac","killermoth","penguin","twoface","hush","catwoman","riddler","manbat","clayface","generalzod","mrfreeze"};
static const std::set<std::string> kDlc={"bizarro","blackadam","blackmanta","captaincold","captainmarvel","gorillagrodd","katana","nightwing","robin_damian","zatanna"};

struct Slot {
 uint32_t value[A_COUNT]={};
 bool unlocked[A_COUNT]={};
 uint64_t studs=0;
};
static Slot g_slots[SLOT_COUNT];
static bool g_dirty=true;
static bool g_sig[S_COUNT]={};
static bool g_slotSig=false;
static bool g_installed[H_COUNT]={};
static const char* g_hookStatus[H_COUNT]={};
static int g_active=-1;
static int g_area=-1;
static std::string g_collectionDump;

static std::string Lower(std::string s) {
 for(char& c:s)if(c>='A'&&c<='Z')c=static_cast<char>(c-'A'+'a');
 return s;
}
static std::string Str(uint32_t a) {
 std::string s;
 if(a<0x10000)return s;
 while(s.size()<128) {
  char b[32];
  uint32_t at=a+static_cast<uint32_t>(s.size());
  size_t n=std::min<size_t>(sizeof(b),4096-(at&4095));
  n=std::min<size_t>(n,128-s.size());
  if(!ReadMem(at,b,n))return {};
  for(size_t i=0;i<n;++i) {
   if(!b[i])return s;
   s.push_back(b[i]);
  }
 }
 return {};
}
static std::string Quote(const std::string& s) {
 std::string o="\"";
 for(unsigned char c:s) {
  if(c=='"'||c=='\\'){o.push_back('\\');o.push_back(static_cast<char>(c));}
  else if(c<0x20){char b[8];std::snprintf(b,sizeof(b),"\\u%04x",c);o+=b;}
  else o.push_back(static_cast<char>(c));
 }
 o.push_back('"');return o;
}
static void Unlock(int slot,int a) {
 if(slot<0||slot>=SLOT_COUNT)return;
 Slot& s=g_slots[slot];
 if(!s.unlocked[a]){s.unlocked[a]=true;g_dirty=true;}
}
static void Action(int slot,int a) {
 if(slot<0||slot>=SLOT_COUNT)return;
 Slot& s=g_slots[slot];
 if(s.value[a]!=UINT32_MAX)++s.value[a];
 s.unlocked[a]=true;g_dirty=true;
}
static void Set(int slot,int a,uint32_t v,bool done) {
 Slot& s=g_slots[slot];
 if(s.value[a]!=v){s.value[a]=v;g_dirty=true;}
 if(done)Unlock(slot,a);
}

// Track save loading, resetting, and slot changes so partial or previous-slot
// data is never attributed to the newly selected slot.
struct Frame {uint32_t tid,after,ret;int hook;};
static std::vector<Frame> g_frames;
static bool g_waitingForSlot=false;
static uint32_t g_generation=0;
static int g_seenSlot=-2;
static uint32_t g_transitionParty[2]={};
static bool g_transitionHadPlayer=false;

static int CurrentSlot() {
 if(!g_slotSig)return -1;
 uint32_t core=U32(SAVE_CORE);
 if(!core||U32(core)!=SAVE_CORE_VTABLE)return -1;
 int32_t slot=Rd<int32_t>(core+0x13C,-1);
 return slot>=0&&slot<SLOT_COUNT?slot:-1;
}
static bool Human(uint32_t c) {
 if(c<0x10000)return false;
 if(!U8(c+0x176A))return false;
 int8_t slot=Rd<int8_t>(c+0x1769,-1);
 if(slot<0||slot>1)return false;
 return U32(PARTY+static_cast<uint32_t>(slot)*4)==c && U32(c+0x7C8)!=0;
}
static bool AnyHuman(){return Human(U32(PARTY))||Human(U32(PARTY+4));}
static std::string CharName(uint32_t c) {
 if(c<0x10000)return {};
 uint32_t r=U32(c+0x1008);
 return r?Lower(Str(U32(r+0x1C))):std::string();
}

static void BeginTransition() {
 g_waitingForSlot=true;++g_generation;
 for(int i=0;i<2;++i)g_transitionParty[i]=U32(PARTY+static_cast<uint32_t>(i)*4);
 g_transitionHadPlayer=AnyHuman();
}
static bool Sync() {
 int slot=CurrentSlot();
 if(slot!=g_seenSlot) {
  bool initial=g_seenSlot==-2;
  // A slot-selection hook may already have started this transition.
  if(!g_waitingForSlot)BeginTransition();
  if(initial&&slot>=0&&AnyHuman())g_waitingForSlot=false;
  g_seenSlot=slot;
 }
 if(slot<0) {
  if(g_active!=-1){g_active=-1;g_dirty=true;}
  return false;
 }
 if(!g_frames.empty())return false;
 if(g_waitingForSlot) {
  // New games and some menu paths may enter gameplay without another
  // serialization. Accept a newly created human player as a fallback.
  bool fresh=false;
  for(int i=0;i<2;++i) {
   uint32_t c=U32(PARTY+static_cast<uint32_t>(i)*4);
   if(Human(c) && (!g_transitionHadPlayer || c!=g_transitionParty[i]))fresh=true;
  }
  if(!fresh) {
   if(!AnyHuman())g_transitionHadPlayer=false;
   if(g_active!=-1){g_active=-1;g_dirty=true;}
   return false;
  }
  g_waitingForSlot=false;
 }
 if(g_active!=slot){g_active=slot;g_dirty=true;}
 return true;
}
static int ActionSlot() {
 if(!g_sig[S_save]||!g_sig[S_party])return -1;
 if(!Sync())return -1;
 uint32_t s=U32(SAVE_PTR);
 if(!s||U32(0x013998CC)!=s+0x1C||U32(0x01399398)!=s+0xA29C)return -1;
 return g_active;
}

struct CharEntry {int index=-1;uint32_t ptr=0;uint32_t flags=0;std::string name;};
static std::map<std::string,CharEntry> g_byName;
static std::map<int,CharEntry> g_byIndex;
static uint32_t g_mapManager=0,g_mapArray=0;
static int32_t g_mapCount=0;
static uint32_t g_mapPolls=0;

static bool BuildCharacters() {
 uint32_t m=U32(CHAR_MANAGER);
 if(!m){g_byName.clear();g_byIndex.clear();g_mapManager=0;return false;}
 int32_t count=Rd<int32_t>(m+0x68,0);
 uint32_t arr=U32(m+0x9C);
 if(count<=0||count>900||!arr){g_byName.clear();g_byIndex.clear();g_mapManager=0;return false;}
 if(m==g_mapManager&&arr==g_mapArray&&count==g_mapCount&&++g_mapPolls<20)return true;
 g_mapPolls=0;
 std::vector<uint32_t> ptrs(static_cast<size_t>(count));
 if(!ReadMem(arr,ptrs.data(),ptrs.size()*4))return false;
 std::map<std::string,CharEntry> names;
 std::map<int,CharEntry> indices;
 for(uint32_t e:ptrs) {
  if(!e)continue;
  int idx=Rd<int16_t>(e+4,-1);
  if(idx<0||idx>=900)continue;
  std::string name=Str(U32(e+0x1C));
  if(name.empty())continue;
  CharEntry c;c.index=idx;c.ptr=e;c.flags=U32(e+0x14);c.name=name;
  names.emplace(Lower(name),c);
  indices.emplace(idx,c);
 }
 g_byName.swap(names);g_byIndex.swap(indices);
 g_mapManager=m;g_mapArray=arr;g_mapCount=count;
 return !g_byName.empty();
}
static bool DefaultChar(const std::string& n){return n=="batman"||n=="robin";}
static bool CustomChar(const std::string& n) {
 if(n.size()!=9||n.compare(0,7,"custom_")!=0)return false;
 int v=(n[7]-'0')*10+(n[8]-'0');
 return n[7]>='0'&&n[7]<='9'&&n[8]>='0'&&n[8]<='9'&&v>=1&&v<=10;
}
static bool CharUnlocked(const std::vector<uint8_t>& unlocks,int idx,const std::string& name) {
 return DefaultChar(name)||(idx>=0&&idx<900&&unlocks[static_cast<size_t>(idx)]!=0);
}
static void Group(int slot,int a,const std::vector<std::string>& group,const std::vector<uint8_t>& unlocks) {
 uint32_t n=0;bool missing=false;
 for(const auto& name:group) {
  auto it=g_byName.find(name);
  if(it==g_byName.end()){missing=true;continue;}
  if(CharUnlocked(unlocks,it->second.index,name))++n;
 }
 Set(slot,a,n,!missing&&n==group.size());
}
template<typename T> static T At(const std::vector<uint8_t>& b,size_t off) {
 T v{};std::memcpy(&v,b.data()+off,sizeof(v));return v;
}

static void TestCharacter(int slot,uint32_t c,bool incoming,uint32_t incomingValue) {
 if(slot<0||!c)return;
 int32_t state=incoming?static_cast<int32_t>(incomingValue):Rd<int32_t>(c+4,0);
 if(state!=2)return;
 bool human=false;
 for(int i=0;i<2;++i) {
  uint32_t p=U32(PARTY+static_cast<uint32_t>(i)*4);
  if(Human(p)&&U32(p+0x160C)==c)human=true;
 }
 uint32_t owner=U32(c+0x14);
 if(owner&&U32(owner+0x160C)==c&&Human(owner))human=true;
 if(human&&!g_slots[slot].unlocked[A_TEST])Action(slot,A_TEST);
}

static void PollSave() {
 if(!Sync())return;
 int slot=g_active;
 uint32_t s=U32(SAVE_PTR),m=U32(CHAR_MANAGER);
 uint32_t coll=U32(COLLECTION);
 int32_t collCount=Rd<int32_t>(COLLECTION_COUNT,0);
 if(!g_sig[S_save]||!s||!m||!coll||collCount<=0||collCount>900)return;
 if(U32(0x013998CC)!=s+0x1C||U32(0x01399398)!=s+0xA29C||U32(CHAR_UNLOCK)!=s+0xCCB4)return;

 uint32_t generation=g_generation;
 std::vector<uint8_t> b(SAVE_SIZE);
 if(!ReadMem(s,b.data(),b.size()))return;
 int32_t maximum=g_sig[S_completion]?Rd<int32_t>(COMPLETION_MAX,0):0;

 bool charsOk=g_sig[S_chars]&&g_sig[S_lookup]&&g_sig[S_unlock]&&g_sig[S_collection]&&
              g_sig[S_collection_ptr]&&BuildCharacters();
 std::vector<uint8_t> unlocks(900),entries;
 if(charsOk) {
  std::memcpy(unlocks.data(),b.data()+0xCCB4+0x74,900);
  entries.resize(static_cast<size_t>(collCount)*32);
  charsOk=ReadMem(coll,entries.data(),entries.size());
 }
 // Discard the snapshot if the game changed slots or started loading meanwhile.
 if(generation!=g_generation||!g_frames.empty()||CurrentSlot()!=slot||U32(SAVE_PTR)!=s||
    U32(CHAR_MANAGER)!=m||U32(COLLECTION)!=coll)return;

 int area=Rd<int16_t>(0x0139C836,-1);
 if(area!=g_area){g_area=area;g_dirty=true;}

 for(int i=0;i<15;++i) {
  bool done=(At<uint16_t>(b,0xA2CD+static_cast<size_t>(i)*20)&0x3040)==0x3040;
  Set(slot,A_L1+i,done?1:0,done);
 }
 uint8_t gold=b[0xA952];
 Set(slot,A_GOLD,gold,gold>=250);
 if(maximum>0) {
  uint32_t pct=static_cast<uint32_t>(At<uint16_t>(b,0xA950))*100u/static_cast<uint32_t>(maximum);
  Set(slot,A_HALF,pct,pct>=50);
  Set(slot,A_END,pct,pct>=100);
 }
 uint32_t red=((At<uint32_t>(b,0xA920)&0x001FFFFE)==0x001FFFFE?1u:0u)+
              ((At<uint32_t>(b,0xA92C)&0x001FFFFE)==0x001FFFFE?1u:0u);
 Set(slot,A_RED,red,red==2);
 uint32_t super=0,citizens=0;
 for(int i=2;i<=16;++i) {
  size_t a=0xA29C+static_cast<size_t>(i)*20;
  if(b[a+4])++super;
  if(b[a+0xA]&0x80)++citizens;
 }
 for(int i=126;i<=160;++i)
  if(b[0x1C+static_cast<size_t>(i)*0x34+0x2A]&0x40)++citizens;
 Set(slot,A_SUPER,super,super==15);
 Set(slot,A_CITIZENS,citizens,citizens==50);
 float toy=At<float>(b,0xA400);
 bool toyDone=(At<uint16_t>(b,0xA3F9)&0x3040)==0x3040&&std::isfinite(toy)&&toy>=1.0f;
 Set(slot,A_TOY,toyDone?1:0,toyDone);
 uint64_t studs=At<uint64_t>(b,0xA948);
 if(g_slots[slot].studs!=studs){g_slots[slot].studs=studs;g_dirty=true;}
 Set(slot,A_STUDS,studs>10100000000ULL?1:0,studs>10100000000ULL);

 if(charsOk) {
  Group(slot,A_JUSTICE,kJustice,unlocks);
  Group(slot,A_VILLAINS,kBosses,unlocks);
  Group(slot,A_GIRLS,kGirls,unlocks);
  uint32_t total=0,got=0;bool unresolved=false;
  std::set<int> seen;
  std::string dump="[";
  for(int i=0;i<collCount;++i) {
   size_t o=static_cast<size_t>(i)*32;
   int idx=At<int16_t>(entries,o);
   uint8_t f8=entries[o+8],f9=entries[o+9];
   auto it=g_byIndex.find(idx);
   std::string name=it!=g_byIndex.end()?Lower(it->second.name):std::string();
   const char* skip=nullptr;
   if(idx<0||idx>=900)skip="invalid";
   else if(f9&0x04)skip="duplicate";
   else if((f8&0x20)||(it!=g_byIndex.end()&&(it->second.flags&0x2000)))skip="vehicle";
   else if(f8&0x08)skip="no_progress";
   else if(it==g_byIndex.end()){skip="unresolved";unresolved=true;}
   else if(kDlc.count(name))skip="dlc";
   else if(CustomChar(name))skip="custom";
   else if(!seen.insert(idx).second)skip="duplicate";
   bool unlocked=idx>=0&&idx<900&&CharUnlocked(unlocks,idx,name);
   if(!skip){++total;if(unlocked)++got;}
   if(g_collectionDump.empty()) {
    if(i)dump+=",";
    dump+="{\"index\":"+std::to_string(idx)+",\"name\":"+Quote(it!=g_byIndex.end()?it->second.name:"")+
          ",\"unlock_type\":"+std::to_string(entries[o+2])+",\"flags8\":"+std::to_string(f8)+
          ",\"flags9\":"+std::to_string(f9)+",\"category\":"+std::to_string(entries[o+0xA])+
          ",\"unlocked\":"+(unlocked?"true":"false")+",\"excluded\":"+(skip?Quote(skip):"null")+"}";
   }
  }
  if(g_collectionDump.empty()){g_collectionDump=dump+"]";g_dirty=true;}
  Set(slot,A_TEAM,got,!unresolved&&total>0&&got==total);
 }

 if(g_sig[S_party]&&g_sig[S_test_state]) {
  for(int i=0;i<2;++i) {
   uint32_t p=U32(PARTY+static_cast<uint32_t>(i)*4);
   if(Human(p)) {
    uint32_t c=U32(p+0x160C);
    if(c)TestCharacter(slot,c,false,0);
   }
  }
 }
}

static void OnKill(uint32_t victim,uint32_t killer) {
 if(!victim||!killer||!Human(killer))return;
 int slot=ActionSlot();if(slot<0)return;
 std::string k=CharName(killer),v=CharName(victim);
 if(k=="brainiac"&&v=="lexbot")Action(slot,A_MACHINES);
 else if(k=="greenlantern"&&v=="sinestro")Action(slot,A_LANTERN);
 else if(k=="superman"&&v=="generalzod")Action(slot,A_KRYPTON);
}
static void OnCombo(uint32_t attacker,uint32_t result,uint32_t caller) {
 if(!result||(caller!=0x004F1842&&caller!=0x004F1ADA)||!Human(attacker))return;
 int slot=ActionSlot();
 if(slot>=0)Action(slot,A_COMBO);
}

static void HandleHook(Regs& r,uint32_t returnStub) {
 int h=static_cast<int>(r.id);
 uint32_t esp=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(&r.stack[0]));
 if(h==H_serialize||h==H_reset) {
  Frame f{ThreadId(),esp+4+(h==H_serialize?8u:0u),r.stack[0],h};
  g_frames.push_back(f);
  r.stack[0]=returnStub;
  ++g_generation;
  return;
 }
 if(h==H_select_slot||h==H_clear_slot) {
  if(r.ecx==U32(SAVE_CORE)) {
   BeginTransition();
   if(g_active!=-1){g_active=-1;g_dirty=true;}
  }
  return;
 }
 if(h==H_flight) {
  uint32_t c=r.ebx;
  if(Human(c)&&CharName(c)=="superman"&&(U32(c+0x2F4)&0x88000)) {
   int slot=ActionSlot();
   if(slot>=0&&!g_slots[slot].unlocked[A_FLIGHT])Action(slot,A_FLIGHT);
  }
 } else if(h==H_test) {
  TestCharacter(ActionSlot(),r.esi,true,2);
 } else if(h==H_test2) {
  if(r.ebx==2)TestCharacter(ActionSlot(),r.esi,true,r.ebx);
 }
}
static uint32_t PopFrame(uint32_t after) {
 uint32_t tid=ThreadId();
 for(size_t i=g_frames.size();i-->0;) {
  if(g_frames[i].tid==tid&&g_frames[i].after==after) {
   Frame f=g_frames[i];
   g_frames.erase(g_frames.begin()+static_cast<std::ptrdiff_t>(i));
   ++g_generation;
   // A completed load or reset makes the selected slot's data usable.
   if(CurrentSlot()>=0) {
    g_seenSlot=CurrentSlot();
    g_waitingForSlot=false;
   }
   return f.ret;
  }
 }
 // Unreachable unless the game unwinds the stack unexpectedly.
 std::abort();
}
