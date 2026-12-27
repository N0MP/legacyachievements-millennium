// LEGO Star Wars: The Complete Saga (Steam 32440) live achievement tracking core.
// All addresses are Steam VAs. The five corrected Archipelago data addresses are GOG - 0x20.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <string>
#include <vector>
#include <map>
#include <algorithm>
#include <initializer_list>
#include "lsw_hooks.h"

static bool ReadMem(uint32_t addr, void* out, size_t n);
static uint32_t ThreadId();
static uint32_t NowMs();

template <typename T> static T Rd(uint32_t a, T fallback = T{}) {
    T v{};
    return ReadMem(a, &v, sizeof(v)) ? v : fallback;
}
static uint32_t U32(uint32_t a) { return Rd<uint32_t>(a, 0); }
static uint8_t U8(uint32_t a) { return Rd<uint8_t>(a, 0); }

constexpr uint32_t SAVE_BASE = 0x008668C8, SAVE_SIZE = 0x7E4C;
constexpr uint32_t HUMAN_PLAYERS = 0x0093D830 - 0x20;
constexpr uint32_t PLAYABLE = 0x0093D810 - 0x20;
constexpr uint32_t GAME_MODE = 0x0087953C - 0x20;
constexpr uint32_t SWAP_ENABLED = 0x0093B2C4 - 0x20;
constexpr uint32_t LEVEL_ID = 0x00951BC0 - 0x20;

struct Regs {
    uint32_t edi, esi, ebp, esp_unused, ebx, edx, ecx, eax;
    uint32_t eflags, id;
    uint32_t stack[1];
};

enum Ach {
    A_EP1, A_EP2, A_EP3, A_EP4, A_EP5, A_EP6, A_COLLECTOR, A_SECRET, A_GOLD, A_MINI, A_100, A_GOPHER,
    A_COMBO, A_DEFLECT, A_DODGE, A_STORM, A_DROID, A_TIE, A_MOUNT, A_JARJAR, A_SLAM, A_HARMLESS,
    A_THERMAL, A_DISCO, A_TRENCH, A_BRAWL, A_BUILD, A_CLOUD, A_HAT,
    A_UNDECIDED, A_LOVE, A_UNFAITHFUL, A_MACE, A_KIT, A_DOOKU, A_QUIGON, A_OBIWAN, A_SHOOT,
    A_COUNT
};
struct AchDef { const char* slug; uint32_t target; };
static const AchDef kAch[A_COUNT] = {
    {"the-phantom-menace",1},{"attack-of-the-clones",1},{"revenge-of-the-sith",1},
    {"a-new-hope",1},{"the-empire-strikes-back",1},{"return-of-the-jedi",1},
    {"collector",149},{"secret-master",36},{"going-for-gold",160},{"mini-mayhem",36},
    {"100",816},{"gopher",4000000000u},
    {"lightsaber-master",20},{"lightsaber-defender",200},{"dodger",200},
    {"stormtrooper-slayer",300},{"droid-slayer",300},{"fighter-ace",50},
    {"yee-haw",8},{"crowd-pleaser",20},{"slam-dunk",5},{"harmless",5},
    {"fire-in-the-hole",10},{"disco-king",3},{"use-the-force-luke",1},
    {"bar-room-brawl",50},{"lego-build-master",100},{"cloud-cover",1},{"follower-of-fashion",6},
    {"undecided",1},{"love-is",1},{"unfaithful",1},{"did-i-break-your-concentration",1},
    {"nobody-expects",1},{"hands-off",1},{"who-needs-obi-wan",1},{"strike-me-down",1},{"shoot-first",1}
};

static const int kAreas[36] = {0,1,2,3,5,6,10,11,12,13,14,16,20,21,22,23,24,25,30,31,32,33,34,35,39,40,41,42,43,44,48,49,50,51,52,53};
static const int kCollectors[149] = {1,2,3,6,7,8,9,10,11,12,13,14,16,17,20,22,23,24,25,26,27,28,29,32,33,34,35,36,37,38,39,40,45,48,49,50,51,53,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87,88,89,90,91,92,93,94,95,96,97,98,99,100,101,102,103,104,107,128,129,131,141,142,143,156,157,158,161,162,168,169,171,172,182,185,186,190,192,193,194,195,196,197,198,199,201,204,205,206,207,209,211,212,213,221,223,225,226,227,254,259,261,268,269,272,276,277,280,281,285,291,292,293,295,304,314,315,316,317};
static const int kMounts[8] = {271,18,106,137,15,164,108,184};

static bool In(int v, std::initializer_list<int> l) { for (int x : l) if (x == v) return true; return false; }
static uint32_t Bits(uint32_t v) { uint32_t n=0; while(v){n += v&1; v >>= 1;} return n; }
static int MountIndex(int id) {
    if (id == 230) id = 164;
    for (int i=0;i<8;++i) if(kMounts[i]==id) return i;
    return -1;
}

struct Slot {
    uint32_t value[A_COUNT] = {};
    bool unlocked[A_COUNT] = {};
    uint32_t mounts=0, hats=0, discos=0;
    uint32_t mountEvents=0, hatEvents=0;
};
static Slot g_slots[6];
static bool g_dirty=true;
static bool g_installed[H_COUNT] = {};
static const char* g_hookStatus[H_COUNT] = {};

struct Attacker {
    bool valid=false, player=false, bolt=false;
    uint32_t ptr=0;
    int id=-1;
    uint32_t time=0;
};
struct VictimRecord {
    Attacker attacker;
    int victimId=-1;
};
static std::map<uint32_t,VictimRecord> g_last;
struct HitFrame {
    uint32_t tid=0, stack=0, ret=0, target=0;
    Attacker attacker;
};
static std::vector<HitFrame> g_hits;
struct Explosion {
    int type=0; // 1 slam, 2 thermal
    bool player=false;
    uint32_t source=0;
};
static Explosion g_explosions[8];
static std::map<uint32_t,bool> g_spread;

static int g_active=-1;
static uint32_t g_world=0, g_level=0;
static int g_area=-1;
static bool g_trench=false, g_trenchFired=false, g_trenchDone=false;
static bool g_fight=false;
static uint32_t g_brawl=0;
static bool g_pendingCommitted=false;
static uint32_t g_mountPrev[2] = {}, g_hatPrev[4] = {};

static int LoadedSlot() {
    uint8_t s=Rd<uint8_t>(0x00802014,0xFF);
    if(s>5 || U32(0x00921E60)!=SAVE_BASE) return -1;
    return s;
}
static bool Entity(uint32_t e) {
    if(e<0x10000) return false;
    uint32_t base=U32(0x0093D504), count=U32(0x0093D500);
    if(base && count && count<=4096 && e>=base) {
        uint32_t d=e-base;
        if(d%0x10D8==0 && d/0x10D8<count) {
            uint8_t x;
            return ReadMem(e+0x10D7,&x,1);
        }
    }
    // Accept a human-controlled object even if the game stores it outside the main array.
    if(e==U32(HUMAN_PLAYERS) || e==U32(HUMAN_PLAYERS+4)) {
        uint8_t x;
        return ReadMem(e+0x10D7,&x,1);
    }
    return false;
}
static int CharId(uint32_t e) { return Entity(e) ? Rd<int16_t>(e+0x1064,-1) : -1; }
static uint32_t Linked(uint32_t e) {
    if(!Entity(e)) return 0;
    uint32_t l=U32(e+0xCD0);
    return l!=e && Entity(l) ? l : 0;
}
static uint32_t ModelFlags(uint32_t e) {
    if(!Entity(e)) return 0;
    uint32_t m=U32(e+0x54);
    return m ? U32(m+4) : 0;
}
static bool Human(uint32_t e) {
    if(!Entity(e)) return false;
    return e==U32(HUMAN_PLAYERS) || e==U32(HUMAN_PLAYERS+4) || (U8(e+0x1FC)&0x80)!=0;
}
static uint32_t ResolveRider(uint32_t e) {
    if(!Entity(e)) return 0;
    uint32_t l=Linked(e);
    if(l && MountIndex(CharId(e))>=0 && MountIndex(CharId(l))<0 && U32(l+0xCD0)==e) return l;
    return e;
}
static bool Controlled(uint32_t e) {
    if(!Entity(e)) return false;
    if(Human(e)) return true;
    uint32_t l=Linked(e);
    return l && U32(l+0xCD0)==e && Human(l);
}
static bool IsLevel(uint32_t global) {
    uint32_t w=U32(0x00802C54), l=U32(global);
    return w && l && U32(w+0x128)==l;
}

static void Unlock(Slot& s,int a) {
    if(!s.unlocked[a]) { s.unlocked[a]=true; g_dirty=true; }
}
static void Normalize(Slot& s) {
    s.value[A_MOUNT]=Bits(s.mounts&0xFF);
    s.value[A_HAT]=Bits(s.hats&0x3F);
    s.value[A_DISCO]=Bits(s.discos&7);
    for(int a=0;a<A_COUNT;++a) if(s.value[a]>=kAch[a].target) Unlock(s,a);
}
static void Set(int a,uint32_t v) {
    if(g_active<0) return;
    Slot& s=g_slots[g_active];
    if(s.value[a]!=v){s.value[a]=v;g_dirty=true;}
    if(v>=kAch[a].target) Unlock(s,a);
}
static void Add(int a) {
    if(g_active<0) return;
    uint32_t v=g_slots[g_active].value[a];
    Set(a,v==UINT32_MAX?v:v+1);
}
static void Max(int a,uint32_t v) {
    if(g_active>=0 && v>g_slots[g_active].value[a]) Set(a,v);
}
static void ClearTransient() {
    g_last.clear();
    for(auto& e:g_explosions)e=Explosion{};
    g_fight=false;g_brawl=0;
    g_trench=false;g_trenchFired=false;g_trenchDone=false;
    for(auto& x:g_mountPrev)x=0;
    for(auto& x:g_hatPrev)x=0;
}
static bool Sync() {
    int slot=LoadedSlot();
    uint32_t w=U32(0x00802C54);
    uint32_t level=w?U32(w+0x128):0;
    int area=w?Rd<int32_t>(w+0x120,-1):-1;
    if(slot!=g_active) {
        ClearTransient();
        g_pendingCommitted=false;
        g_active=slot;g_dirty=true;
        g_world=w;g_level=level;g_area=area;
    } else if(w!=g_world || level!=g_level || area!=g_area) {
        g_last.clear();
        for(auto& e:g_explosions)e=Explosion{};
        if(!IsLevel(0x00951B94)){g_fight=false;g_brawl=0;}
        if(!IsLevel(0x0087B1D4)){g_trench=false;g_trenchFired=false;g_trenchDone=false;}
        if(area!=g_area) g_pendingCommitted=false;
        g_world=w;g_level=level;g_area=area;g_dirty=true;
    }
    if(slot>=0 && IsLevel(0x0087B1D4) && !g_trench && !g_trenchDone) {
        g_trench=true;g_trenchFired=false;
    }
    return slot>=0;
}

static Attacker Snapshot(uint32_t attacker,bool bolt=false) {
    Attacker a;
    if(!Entity(attacker))return a;
    a.valid=true;a.ptr=attacker;a.time=NowMs();a.bolt=bolt;
    uint32_t r=ResolveRider(attacker);
    a.id=CharId(r);
    a.player=Controlled(attacker);
    return a;
}
static HitFrame* CurrentHit(uint32_t victim) {
    uint32_t tid=ThreadId();
    for(size_t i=g_hits.size();i-->0;) {
        HitFrame& h=g_hits[i];
        if(h.tid!=tid)continue;
        if(h.target==victim || (Entity(h.target) && U32(h.target+0xCD0)==victim)) return &h;
        // Do not attribute a nested unrelated death to an outer hit.
        return nullptr;
    }
    return nullptr;
}
static void RecordAttacker(uint32_t victim,uint32_t attacker) {
    if(!Entity(victim))return;
    bool bolt=false;
    HitFrame* h=CurrentHit(victim);
    if(h) bolt=h->attacker.bolt;
    VictimRecord r;
    r.attacker=Snapshot(attacker,bolt);
    r.victimId=CharId(victim);
    g_last[victim]=r;
}

static void OnKill(uint32_t victim,uint32_t reason) {
    if(!Entity(victim))return;
    int id=CharId(victim);
    bool dead=U8(victim+0x28B)!=0;
    Attacker a;
    HitFrame* h=CurrentHit(victim);
    auto it=g_last.find(victim);
    if(it!=g_last.end() && it->second.victimId==id && it->second.attacker.valid &&
       U32(victim+0x10A8)==it->second.attacker.ptr) a=it->second.attacker;
    if(h && h->attacker.valid) {
        // Direct hit: use the attacker captured when this ObjHitObj began.
        if(!a.valid || a.ptr!=h->attacker.ptr || h->attacker.bolt) a=h->attacker;
    }
    if(it!=g_last.end())g_last.erase(it);
    if(dead)return;

    if(id==99 && reason!=4 && reason!=5) Add(A_JARJAR);
    if(reason!=2)return;

    if(IsLevel(0x00951B94) && !Human(victim)) {
        if(!g_fight && h && h->attacker.player) {g_fight=true;g_brawl=0;}
        if(g_fight) {
            ++g_brawl;
            Max(A_BRAWL,g_brawl);
        }
    }
    if(!a.valid || !a.player)return;
    if(id==20)Add(A_STORM);
    if(ModelFlags(victim)&0x10)Add(A_DROID);
    if(id==37)Add(A_TIE);

    int k=a.id;
    if(k==40 && In(id,{96,218}))Add(A_UNDECIDED);
    if(k==7 && id==59)Add(A_LOVE);
    if(k==61 && id==6)Add(A_UNFAITHFUL);
    if(In(k,{62,63}) && id==6)Add(A_MACE);
    if(k==83 && id==6)Add(A_KIT);
    if(k==103 && In(id,{96,218}))Add(A_DOOKU);
    if(k==104 && id==61)Add(A_QUIGON);
    if(In(k,{1,56,74,75}) && id==40)Add(A_OBIWAN);
    if(In(k,{33,34,141,142,143,206,317}) && id==171 && a.bolt)Add(A_SHOOT);
}

static void RecordHat(uint32_t e,uint32_t hat) {
    if(g_active<0 || !Entity(e) || hat<1 || hat>6)return;
    Slot& s=g_slots[g_active];
    uint32_t bit=1u<<(hat-1);
    if(!(s.hats&bit)){s.hats|=bit;g_dirty=true;}
    Normalize(s);
}
static void RecordMount(uint32_t m) {
    if(g_active<0 || !Entity(m))return;
    int i=MountIndex(CharId(m));
    if(i<0)return;
    Slot& s=g_slots[g_active];
    uint32_t bit=1u<<i;
    if(!(s.mounts&bit)){s.mounts|=bit;g_dirty=true;}
    Normalize(s);
}
static void PollPlayers() {
    if(g_active<0)return;
    Slot& s=g_slots[g_active];
    for(int i=0;i<2;++i) {
        uint32_t p=U32(HUMAN_PLAYERS+4*i);
        uint32_t mount=0;
        if(Entity(p)) {
            uint32_t l=Linked(p);
            if(l) {
                if(MountIndex(CharId(p))>=0)mount=p;
                else if(MountIndex(CharId(l))>=0)mount=l;
            }
            if(mount)RecordMount(mount);
            uint32_t es[2]={p,l};
            for(int j=0;j<2;++j) {
                uint32_t e=es[j];
                uint32_t hat=Entity(e)?U8(e+0x1082):0;
                uint32_t key=(hat>=1 && hat<=6)?(e^hat):0;
                if(key) {
                    RecordHat(e,hat);
                    if(g_hatPrev[i*2+j]!=key){++s.hatEvents;g_dirty=true;}
                }
                g_hatPrev[i*2+j]=key;
            }
        } else {
            g_hatPrev[i*2]=g_hatPrev[i*2+1]=0;
        }
        if(mount && mount!=g_mountPrev[i]){++s.mountEvents;g_dirty=true;}
        g_mountPrev[i]=mount;
    }
}

static uint32_t g_saveTelemetry[3]={};
static bool PollSave() {
    if(!Sync())return false;
    std::vector<uint8_t> a(SAVE_SIZE),b(SAVE_SIZE);
    bool ok=false;
    for(int tries=0;tries<3 && !ok;++tries) {
        int slot=LoadedSlot();
        if(slot<0 || slot!=g_active)return false;
        if(!ReadMem(SAVE_BASE,a.data(),SAVE_SIZE) || !ReadMem(SAVE_BASE,b.data(),SAVE_SIZE))return false;
        ok=a==b && LoadedSlot()==slot;
    }
    if(!ok)return false;
    auto at=[&](uint32_t va)->uint8_t{return a[va-SAVE_BASE];};
    const int finals[6]={6,16,25,35,44,53};
    for(int i=0;i<6;++i)Set(A_EP1+i,at(0x0086E0F4+finals[i]*12+1)>=1?1:0);

    uint32_t w=U32(0x00802C54);
    int area=w?Rd<int32_t>(w+0x120,-1):-1;
    uint32_t pendingRed=0,pendingMini=0;
    if(area>=0 && area<68) {
        pendingRed=U32(0x0095122C);
        pendingMini=U32(0x00951234);
        if(pendingMini>10)pendingMini=0;
    }
    uint32_t chars=0,red=0,mini=0;
    for(int c:kCollectors)if(at(0x0086E5C0+c)==3)++chars;
    for(int ar:kAreas) {
        uint32_t rec=0x0086E0F4+ar*12;
        uint8_t r=at(rec+6);
        uint32_t m=at(rec+5);
        if(ar==area && !g_pendingCommitted && g_installed[H_complete])m+=pendingMini;
        if(r==1 || (ar==area && pendingRed!=0))++red;
        if(m>=10)++mini;
    }
    Set(A_COLLECTOR,chars);Set(A_SECRET,red);Set(A_MINI,mini);
    uint32_t gold=at(0x0086E4E2);
    uint16_t completion=0;uint32_t studs=0;
    std::memcpy(&completion,a.data()+(0x0086E4E0-SAVE_BASE),2);
    std::memcpy(&studs,a.data()+(0x0086E4DC-SAVE_BASE),4);
    Set(A_GOLD,gold);Set(A_100,completion);Set(A_GOPHER,studs);
    g_saveTelemetry[0]=studs;g_saveTelemetry[1]=completion;g_saveTelemetry[2]=gold;
    PollPlayers();
    return true;
}

static void Zap(uint32_t attacker,uint32_t target) {
    if(CharId(attacker)==8 && Human(attacker) && CharId(target)==65)Add(A_HARMLESS);
}

// Called with the state lock held. retStub is the address used to observe ObjHitObj returns.
static void HandleHook(Regs& r,uint32_t retStub) {
    uint32_t sp=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(&r.stack[0]));
    auto arg=[&](int n)->uint32_t{return U32(sp+4+4*n);};
    int h=static_cast<int>(r.id);

    if(h==H_deflect_spread) {g_spread[ThreadId()]=true;return;}
    bool spread=false;
    if(h==H_deflect) {
        auto it=g_spread.find(ThreadId());
        if(it!=g_spread.end()){spread=it->second;g_spread.erase(it);}
    }

    if(h==H_area_reset) {
        Sync();
        ClearTransient();
        g_pendingCommitted=false;
        return;
    }
    if(h==H_reset_attacker_ai || h==H_reset_attacker_entity) {
        g_last.erase(r.esi);
        return;
    }

    bool loaded=Sync();

    if(h==H_hit) {
        uint32_t tid=ThreadId();
        // Remove frames abandoned by a non-local exit on this thread.
        g_hits.erase(std::remove_if(g_hits.begin(),g_hits.end(),[&](const HitFrame& f){
            return f.tid==tid && f.stack<=sp;
        }),g_hits.end());
        if(g_hits.size()<256) {
            HitFrame f;
            f.tid=tid;f.stack=sp;f.ret=U32(sp);f.target=arg(1);
            f.attacker=Snapshot(arg(0),f.ret==0x005815F2);
            if(f.ret && retStub) {
                g_hits.push_back(f);
                r.stack[0]=retStub;
            }
        }
        return;
    }
    if(h==H_explosion_add) {
        uint32_t idx=U32(0x00950F58);
        if(idx>=8)return;
        Explosion e;
        uint32_t ret=U32(sp),flags=arg(5),source=arg(3);
        if(ret==0x0042FA5B && (flags==0x17 || flags==0x37)) {
            e.type=1;e.source=source;e.player=Controlled(source);
        } else if(ret==0x00426F4D && (flags==0x267 || flags==0x1267)) {
            e.type=2;e.source=source;
        }
        g_explosions[idx]=e;
        return;
    }
    if(!loaded)return;

    switch(h) {
    case H_kill: OnKill(arg(0),arg(1));break;
    case H_last_attacker: RecordAttacker(r.esi,r.ecx);break;
    case H_script_attacker: RecordAttacker(r.eax,r.ebp);break;
    case H_combo:
        if(Entity(r.esi) && Human(r.esi) && (ModelFlags(r.esi)&8) && U8(r.esi+0x7B2)==2)Add(A_COMBO);
        break;
    case H_deflect: {
        uint32_t e=arg(0);
        int32_t blocking=Rd<int32_t>(0x0080281C,-1);
        if(!spread && g_installed[H_deflect_spread] && Entity(e) && Human(e) &&
           (ModelFlags(e)&8) && blocking!=-1 && Rd<int8_t>(e+0x7B5,-1)==blocking)Add(A_DEFLECT);
        break;
    }
    case H_dodge:
        if(Entity(r.esi) && Human(r.esi) && !(ModelFlags(r.esi)&8) &&
           In(Rd<uint16_t>(r.esi+0x7AA,0),{0x26,0x4F}))Add(A_DODGE);
        break;
    case H_explosion_kill: {
        uint32_t e=r.esi;
        if(e<0x00950D98 || e>=0x00950D98+8*0x38 || (e-0x00950D98)%0x38)break;
        Explosion& x=g_explosions[(e-0x00950D98)/0x38];
        int32_t count=static_cast<int32_t>(Rd<int16_t>(e+0x30,0))+1;
        if(count<0)break;
        uint32_t flags=U32(e+0x24);
        if(x.type==1 && x.player && (flags==0x17 || flags==0x37))Max(A_SLAM,static_cast<uint32_t>(count));
        if(x.type==2 && (flags==0x267 || flags==0x1267)) {
            uint8_t player=U8(e+0x33);
            if(player==0 || player==1)Max(A_THERMAL,static_cast<uint32_t>(count));
        }
        break;
    }
    case H_zap: if(r.eax!=0)Zap(r.esi,r.edi);break;
    case H_zap_cheat: if(r.eax==2)Zap(r.esi,r.edi);break;
    case H_disco_kamino:
        if((r.ebx&0xFF)==2){g_slots[g_active].discos|=1;g_dirty=true;Normalize(g_slots[g_active]);}
        break;
    case H_disco_sarlacc:
        if((r.ebx&0xFF)==2){g_slots[g_active].discos|=2;g_dirty=true;Normalize(g_slots[g_active]);}
        break;
    case H_disco_cantina:
        if(IsLevel(0x00951B94)){g_slots[g_active].discos|=4;g_dirty=true;Normalize(g_slots[g_active]);}
        break;
    case H_bolt: {
        uint32_t ret=U32(sp);
        if(ret==0x0057FE53 || ret==0x0058188B || ret==0x00581B0D)break;
        if(g_trench && IsLevel(0x0087B1D4)) {
            uint32_t owner=arg(0);
            for(int i=0;i<2;++i) {
                uint32_t p=U32(HUMAN_PLAYERS+4*i);
                if(Entity(p) && (owner==p || (Linked(p) && owner==Linked(p))))g_trenchFired=true;
            }
        }
        break;
    }
    case H_trench: break; // Sync() starts the attempt.
    case H_complete: {
        int area=static_cast<int32_t>(r.ebx);
        PollPlayers();
        if(area==43) {
            for(int i=0;i<2;++i) {
                uint32_t p=U32(HUMAN_PLAYERS+4*i);
                if(!Entity(p))continue;
                uint32_t l=Linked(p);
                if(U8(p+0x1082)==5 || (l && U8(l+0x1082)==5))Set(A_CLOUD,1);
            }
        }
        if(area==35 && g_trench) {
            if(!g_trenchFired && g_installed[H_bolt])Set(A_TRENCH,1);
            g_trench=false;g_trenchDone=true;
        }
        g_pendingCommitted=true;
        break;
    }
    case H_cantina:
        if(r.eax!=0 && IsLevel(0x00951B94) && !g_fight){g_fight=true;g_brawl=0;g_dirty=true;}
        break;
    case H_build: {
        uint8_t state=0;
        if(ReadMem(r.ebp+0x6D,&state,1) && state!=2)Add(A_BUILD);
        break;
    }
    case H_hat:
        if(Entity(r.esi) && Controlled(r.esi))RecordHat(r.esi,r.eax&0xFF);
        break;
    case H_mount:
        if(Entity(r.ebx) && Entity(r.esi)) {
            if(MountIndex(CharId(r.ebx))>=0 && Controlled(r.esi))RecordMount(r.ebx);
            else if(MountIndex(CharId(r.esi))>=0 && Controlled(r.ebx))RecordMount(r.esi);
        }
        break;
    default:break;
    }
}

// espAfter is the stack pointer after the original return address was popped.
static uint32_t PopHit(uint32_t espAfter) {
    uint32_t tid=ThreadId();
    for(size_t i=g_hits.size();i-->0;) {
        if(g_hits[i].tid==tid && g_hits[i].stack+4==espAfter) {
            uint32_t ret=g_hits[i].ret;
            g_hits.erase(g_hits.begin()+static_cast<std::ptrdiff_t>(i));
            return ret;
        }
    }
    return 0;
}

// Minimal JSON reader for persisted state.
struct Json {
    enum Type {Null,Bool,Number,String,Array,Object} type=Null;
    double num=0;
    bool boolean=false;
    std::string str;
    std::vector<Json> arr;
    std::map<std::string,Json> obj;
    const Json* get(const std::string& k) const {
        if(type!=Object)return nullptr;
        auto it=obj.find(k);return it==obj.end()?nullptr:&it->second;
    }
};
struct Parser {
    const std::string& s;size_t p=0;
    explicit Parser(const std::string& in):s(in){}
    void ws(){while(p<s.size() && (s[p]==' '||s[p]=='\n'||s[p]=='\r'||s[p]=='\t'))++p;}
    bool take(char c){ws();if(p<s.size()&&s[p]==c){++p;return true;}return false;}
    bool string(std::string& out) {
        if(!take('"'))return false;
        while(p<s.size()) {
            unsigned char c=static_cast<unsigned char>(s[p++]);
            if(c=='"')return true;
            if(c<0x20)return false;
            if(c!='\\'){out.push_back(static_cast<char>(c));continue;}
            if(p>=s.size())return false;
            char e=s[p++];
            switch(e) {
            case '"':case '\\':case '/':out.push_back(e);break;
            case 'b':out.push_back('\b');break;
            case 'f':out.push_back('\f');break;
            case 'n':out.push_back('\n');break;
            case 'r':out.push_back('\r');break;
            case 't':out.push_back('\t');break;
            case 'u': {
                if(p+4>s.size())return false;
                unsigned v=0;
                for(int i=0;i<4;++i) {
                    char x=s[p++];v<<=4;
                    if(x>='0'&&x<='9')v|=static_cast<unsigned>(x-'0');
                    else if(x>='a'&&x<='f')v|=static_cast<unsigned>(x-'a'+10);
                    else if(x>='A'&&x<='F')v|=static_cast<unsigned>(x-'A'+10);
                    else return false;
                }
                out.push_back(v<128?static_cast<char>(v):'?');break;
            }
            default:return false;
            }
        }
        return false;
    }
    bool value(Json& j,int depth=0) {
        if(depth>32)return false;
        ws();if(p>=s.size())return false;
        char c=s[p];
        if(c=='{') {
            ++p;j.type=Json::Object;
            if(take('}'))return true;
            do {
                std::string k;if(!string(k)||!take(':'))return false;
                Json v;if(!value(v,depth+1))return false;
                j.obj[k]=std::move(v);
                if(take('}'))return true;
            }while(take(','));
            return false;
        }
        if(c=='[') {
            ++p;j.type=Json::Array;
            if(take(']'))return true;
            do {
                Json v;if(!value(v,depth+1))return false;
                j.arr.push_back(std::move(v));
                if(take(']'))return true;
            }while(take(','));
            return false;
        }
        if(c=='"'){j.type=Json::String;return string(j.str);}
        if(s.compare(p,4,"true")==0){p+=4;j.type=Json::Bool;j.boolean=true;return true;}
        if(s.compare(p,5,"false")==0){p+=5;j.type=Json::Bool;return true;}
        if(s.compare(p,4,"null")==0){p+=4;return true;}
        size_t start=p;
        if(p<s.size()&&s[p]=='-')++p;
        if(p>=s.size())return false;
        if(s[p]=='0')++p;
        else {
            if(s[p]<'1'||s[p]>'9')return false;
            while(p<s.size()&&s[p]>='0'&&s[p]<='9')++p;
        }
        if(p<s.size()&&s[p]=='.') {
            ++p;size_t b=p;while(p<s.size()&&s[p]>='0'&&s[p]<='9')++p;if(b==p)return false;
        }
        if(p<s.size()&&(s[p]=='e'||s[p]=='E')) {
            ++p;if(p<s.size()&&(s[p]=='+'||s[p]=='-'))++p;
            size_t b=p;while(p<s.size()&&s[p]>='0'&&s[p]<='9')++p;if(b==p)return false;
        }
        j.type=Json::Number;j.num=std::strtod(s.substr(start,p-start).c_str(),nullptr);
        return true;
    }
};
static uint32_t Num(const Json* j) {
    if(!j || j->type!=Json::Number || !(j->num>=0))return 0;
    if(j->num>=4294967295.0)return UINT32_MAX;
    return static_cast<uint32_t>(j->num);
}
static void MergeSlot(Slot& s,const Json* j) {
    if(!j || j->type!=Json::Object)return;
    const Json* c=j->get("counters");
    const Json* u=j->get("unlocked");
    for(int a=0;a<A_COUNT;++a) {
        const Json* v=c?c->get(kAch[a].slug):nullptr;
        // Cumulative action counters merge by maximum. Save-derived values are
        // replaced by the next live snapshot, while unlocks remain latched.
        uint32_t n=Num(v);
        if(a>=A_COMBO)s.value[a]=std::max(s.value[a],n);
        const Json* f=u?u->get(kAch[a].slug):nullptr;
        if(f && f->type==Json::Bool && f->boolean)s.unlocked[a]=true;
    }
    s.mounts|=Num(j->get("mounts_mask"))&0xFF;
    s.hats|=Num(j->get("hats_mask"))&0x3F;
    s.discos|=Num(j->get("discos_mask"))&7;
    s.mountEvents=std::max(s.mountEvents,Num(j->get("mount_events")));
    s.hatEvents=std::max(s.hatEvents,Num(j->get("hat_events")));
    Normalize(s);
}
static bool MergeJson(const std::string& text) {
    Parser p(text);Json root;
    size_t bom=(text.size()>=3 && static_cast<unsigned char>(text[0])==0xEF &&
                static_cast<unsigned char>(text[1])==0xBB && static_cast<unsigned char>(text[2])==0xBF)?3:0;
    p.p=bom;
    if(!p.value(root))return false;
    p.ws();if(p.p!=text.size() || root.type!=Json::Object)return false;
    const Json* app=root.get("appid");
    if(app && Num(app)!=32440)return false;
    const Json* slots=root.get("slots");
    if(slots && slots->type==Json::Object) {
        for(int i=0;i<6;++i)MergeSlot(g_slots[i],slots->get(std::to_string(i)));
        return true;
    }
    // Accept a flat initial state containing counters at the top level.
    if(root.get("counters")) {
        MergeSlot(g_slots[0],&root);
        return true;
    }
    return false;
}
static std::string SlotJson(const Slot& s) {
    std::string o="{\"counters\":{";
    for(int a=A_COMBO;a<A_COUNT;++a) {
        if(a!=A_COMBO)o+=",";
        o+="\"";o+=kAch[a].slug;o+="\":";o+=std::to_string(s.value[a]);
    }
    o+="},\"progress\":{";
    for(int a=0;a<A_COUNT;++a) {
        if(a)o+=",";
        o+="\"";o+=kAch[a].slug;o+="\":";o+=std::to_string(s.value[a]);
    }
    o+="},\"unlocked\":{";
    for(int a=0;a<A_COUNT;++a) {
        if(a)o+=",";
        o+="\"";o+=kAch[a].slug;o+="\":";o+=s.unlocked[a]?"true":"false";
    }
    o+="},\"mounts_mask\":"+std::to_string(s.mounts);
    o+=",\"hats_mask\":"+std::to_string(s.hats);
    o+=",\"discos_mask\":"+std::to_string(s.discos);
    o+=",\"mount_events\":"+std::to_string(s.mountEvents);
    o+=",\"hat_events\":"+std::to_string(s.hatEvents);
    o+="}";return o;
}
static std::string Serialize(uint32_t pid,uint64_t updated,const char* status) {
    std::string o="{\"format\":\"legacyachievements-lsw-live-v1\",\"appid\":32440,\"bridge\":\"lsw_dinput8_bridge\",\"version\":1";
    o+=",\"pid\":"+std::to_string(pid);
    o+=",\"updated_at\":"+std::to_string(updated);
    o+=",\"status\":\"";o+=status;o+="\"";
    o+=",\"save_loaded\":";o+=g_active>=0?"true":"false";
    o+=",\"slot\":"+std::to_string(g_active);
    o+=",\"area\":"+std::to_string(g_area);
    o+=",\"unlocked\":[";
    bool first=true;
    for(int a=0;a<A_COUNT;++a) {
        bool yes=false;
        for(const auto& s:g_slots)yes=yes||s.unlocked[a];
        if(yes){if(!first)o+=",";o+="\"";o+=kAch[a].slug;o+="\"";first=false;}
    }
    o+="],\"slots\":{";
    for(int i=0;i<6;++i) {
        if(i)o+=",";
        o+="\""+std::to_string(i)+"\":"+SlotJson(g_slots[i]);
    }
    o+="},\"current\":";
    o+=g_active>=0?SlotJson(g_slots[g_active]):"null";
    o+=",\"transient\":{\"trench_active\":";o+=g_trench?"true":"false";
    o+=",\"trench_fired\":";o+=g_trenchFired?"true":"false";
    o+=",\"cantina_fight\":";o+=g_fight?"true":"false";
    o+=",\"cantina_casualties\":"+std::to_string(g_brawl)+"}";
    o+=",\"hooks\":{";
    for(int h=0;h<H_COUNT;++h) {
        if(h)o+=",";
        o+="\"";o+=kHookDefs[h].name;o+="\":\"";
        o+=g_hookStatus[h]?g_hookStatus[h]:"pending";o+="\"";
    }
    o+="}}\n";
    return o;
}
