// LEGO Batman: The Videogame (Steam 21000) live achievement tracking core.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <cmath>
#include <cctype>
#include <string>
#include <vector>
#include <map>
#include <set>
#include <algorithm>
#include <initializer_list>
#include "lb1_hooks.h"
#include "lb1_data.h"

static bool ReadMem(uint32_t addr, void* out, size_t n);
static uint32_t ThreadId();

template <typename T> static T Rd(uint32_t a, T fallback = T{}) {
    T v{};
    return ReadMem(a, &v, sizeof(v)) ? v : fallback;
}
static uint32_t U32(uint32_t a) { return Rd<uint32_t>(a, 0); }
static uint8_t U8(uint32_t a) { return Rd<uint8_t>(a, 0); }

constexpr uint32_t SAVE_PTR=0x009C59CC, SAVE_SIZE=0x7E18;
constexpr uint32_t PLAYERS=0x00AB3960;
constexpr uint32_t EXPLOSIONS=0x00ACA018, EXPLOSION_STRIDE=0x38;
constexpr uint32_t BATARANGS=0x009BE678, BATARANG_STRIDE=0x190;
constexpr int UNSAVED=6;

struct Regs {
    uint32_t edi, esi, ebp, esp_unused, ebx, edx, ecx, eax;
    uint32_t eflags, id;
    uint32_t stack[1];
};

static uint32_t Bits(uint32_t v){uint32_t n=0;while(v){n+=v&1;v>>=1;}return n;}
static uint64_t Bits64(uint64_t v){uint64_t n=0;while(v){n+=v&1;v>>=1;}return n;}

struct Slot {
    uint32_t value[A_COUNT]={};
    bool unlocked[A_COUNT]={};
    uint32_t bosses=0;
};
static Slot g_slots[7];
static bool g_dirty=true;
static bool g_installed[H_COUNT]={};
static const char* g_hookStatus[H_COUNT]={};

static int g_active=-1;
static bool g_unsavedMode=false;
static uint32_t g_world=0,g_areaPtr=0,g_level=0;
static int g_area=-1;
static int g_bonus[2]={-1,-1};
static double g_time=0;

struct Flip { uint32_t obj=0; int ch=-1; uint32_t count=0; double landed=0; bool landing=false; };
struct Glide { uint32_t obj=0; int ch=-1; double time=0; };
static Flip g_flip[2];
static Glide g_glide[2];
static uint32_t g_twoGoon=0,g_twoPolice=0;
static std::vector<double> g_goonTimes;
static std::map<uint32_t,std::set<uint32_t>> g_flat;
struct Backbreak { uint32_t attacker=0; int slot=-1; };
static std::map<uint32_t,Backbreak> g_backbreak;
struct ExplosionTag { bool tagged=false; uint32_t generation=0; std::set<uint32_t> destroyed; };
static ExplosionTag g_explosions[8];
struct Batarang { std::set<uint32_t> destroyed; int lastIndex=-1; bool active=false; };
static Batarang g_batarangs[8];

static int g_attempt=-1;
static bool g_coop=false,g_died=false,g_deathRead=false;
static int g_prevStatus=-1;
static uint32_t g_prevReset=0;

struct Actor { bool valid=false,human=false,controlled=false; uint32_t ptr=0; int id=-1; };

struct Frame {
    int hook=0;
    uint32_t tid=0,stack=0,ret=0;
    int slot=-1;
    uint32_t a=0,b=0,c=0;
    int before=0,id=-1;
    bool valid=false,ranged=false;
    Actor actor;
    uint32_t generation=0;
    int index=-1;
};
static std::vector<Frame> g_frames;

static std::string Str(uint32_t a,size_t max=64) {
    std::string s;
    if(a<0x10000)return s;
    for(size_t i=0;i<max;++i) {
        char c=0;
        if(!ReadMem(a+static_cast<uint32_t>(i),&c,1) || !c)break;
        s.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
    }
    return s;
}
static bool Entity(uint32_t e) {
    if(e<0x10000)return false;
    uint32_t base=U32(0x00AB364C),count=U32(0x00AB3648);
    bool known=e==U32(PLAYERS)||e==U32(PLAYERS+4);
    if(base && count && count<=4096 && e>=base) {
        uint32_t d=e-base;
        if(d%0x1648==0 && d/0x1648<count)known=true;
    }
    uint8_t x=0;
    return known && ReadMem(e+0x1647,&x,1);
}
static int CharId(uint32_t e){return Entity(e)?Rd<int16_t>(e+0x15B0,-1):-1;}
static bool Is(uint32_t e,uint32_t global) {
    int id=CharId(e),want=Rd<int16_t>(global,-1);
    return id>=0 && want>=0 && id==want;
}
static bool IsAny(uint32_t e,std::initializer_list<uint32_t> globals) {
    int id=CharId(e);
    if(id<0)return false;
    for(uint32_t g:globals)if(Rd<int16_t>(g,-1)==id)return true;
    return false;
}
static std::string CharName(uint32_t e) {
    if(!Entity(e))return {};
    uint32_t data=U32(e+0x54);
    return data?Str(U32(data+0x0C)):std::string();
}
static bool Contains(const std::string& s,const char* part){return s.find(part)!=std::string::npos;}
static bool Joker(uint32_t e) {
    if(Is(e,0x00936498))return true;
    std::string n=CharName(e);
    return n=="joker" || n=="joker2" || n=="joker_tropical" || n=="jokertropical" ||
           n=="tropicaljoker" || n=="joker_tropical2" ||
           (n.compare(0,5,"joker")==0 && Contains(n,"trop"));
}
static bool Catwoman(uint32_t e){return IsAny(e,{0x009363E8,0x009363EC});}
static bool Goon(uint32_t e){return IsAny(e,{0x009363CC,0x0093640C,0x00936410,0x00936414,0x00936418,0x0093641C,0x00936420,0x00936568,0x0093656C});}
static bool Police(uint32_t e){return IsAny(e,{0x00936460,0x00936464,0x0093651C,0x00936520,0x00936524,0x00936528});}
static bool Human(uint32_t e){return Entity(e)&&(U32(e+0x1FC)&0x80)!=0;}
static bool PlayerChar(uint32_t e) {
    if(!Entity(e))return false;
    int s=Rd<int8_t>(e+0x24C,-1);
    return Human(e)||s==0||s==1;
}
static uint32_t Rider(uint32_t e) {
    if(!Entity(e))return 0;
    uint32_t r=U32(e+0x1158);
    return r!=e && Entity(r)?r:0;
}
static bool Controlled(uint32_t e) {
    if(!Entity(e))return false;
    if(Human(e))return true;
    uint32_t r=Rider(e);
    return r && Human(r) && U32(r+0x1158)==e;
}
static Actor Snap(uint32_t e) {
    Actor a;
    if(!Entity(e))return a;
    a.valid=true;a.ptr=e;a.id=CharId(e);a.human=Human(e);a.controlled=Controlled(e);
    return a;
}
static bool ActorIs(const Actor& a,uint32_t global) {
    int want=Rd<int16_t>(global,-1);
    return a.valid && a.id>=0 && want>=0 && a.id==want;
}
static int PlayerIndex(uint32_t e) {
    if(!Entity(e))return -1;
    for(int i=0;i<2;++i)if(U32(PLAYERS+4*static_cast<uint32_t>(i))==e)return i;
    int s=Rd<int8_t>(e+0x24C,-1);
    return Human(e)&&(s==0||s==1)?s:-1;
}
static int ExplosionIndex(uint32_t e) {
    if(e<EXPLOSIONS || e>=EXPLOSIONS+8*EXPLOSION_STRIDE || (e-EXPLOSIONS)%EXPLOSION_STRIDE)return -1;
    return static_cast<int>((e-EXPLOSIONS)/EXPLOSION_STRIDE);
}
static int BatarangIndex(uint32_t e) {
    if(e<BATARANGS || e>=BATARANGS+8*BATARANG_STRIDE || (e-BATARANGS)%BATARANG_STRIDE)return -1;
    return static_cast<int>((e-BATARANGS)/BATARANG_STRIDE);
}
static double FrameTime() {
    float f=Rd<float>(0x00A95FE0,0);
    return std::isfinite(f)&&f>0&&f<1.0f?static_cast<double>(f):0.0;
}
static bool Story(){return U32(0x00AB0894)==0 && U32(0x00AD1178)==0;}

static void Unlock(Slot& s,int a){if(!s.unlocked[a]){s.unlocked[a]=true;g_dirty=true;}}
static void Normalize(Slot& s) {
    s.bosses&=15;
    s.value[A_DANGEROUS]=Bits(s.bosses);
    for(int a=A_WAYNE;a<A_COUNT;++a)if(s.value[a]>=kAch[a].target)Unlock(s,a);
}
static void SetIn(int slot,int a,uint32_t v) {
    if(slot<0||slot>UNSAVED)return;
    Slot& s=g_slots[slot];
    if(s.value[a]!=v){s.value[a]=v;g_dirty=true;}
    if(v>=kAch[a].target)Unlock(s,a);
}
static void Set(int a,uint32_t v){SetIn(g_active,a,v);}
static void AddIn(int slot,int a) {
    if(slot<0||slot>UNSAVED)return;
    uint32_t v=g_slots[slot].value[a];
    SetIn(slot,a,v==UINT32_MAX?v:v+1);
}
static void Add(int a){AddIn(g_active,a);}
static void MaxIn(int slot,int a,uint32_t v) {
    if(slot>=0&&slot<=UNSAVED&&v>g_slots[slot].value[a])SetIn(slot,a,v);
}
static void WinIn(int slot,int a){if(slot>=0&&slot<=UNSAVED)SetIn(slot,a,kAch[a].target);}

static void MergeSlots(Slot& dst,const Slot& src) {
    for(int a=0;a<A_COUNT;++a) {
        if(a>=A_WAYNE)dst.value[a]=std::max(dst.value[a],src.value[a]);
        dst.unlocked[a]=dst.unlocked[a]||src.unlocked[a];
    }
    dst.bosses|=src.bosses;
    Normalize(dst);
}

static void ClearLevel() {
    for(auto& f:g_flip)f=Flip{};
    for(auto& g:g_glide)g=Glide{};
    g_twoGoon=g_twoPolice=0;
    g_goonTimes.clear();g_flat.clear();g_backbreak.clear();
    for(auto& b:g_batarangs)b=Batarang{};
    for(auto& e:g_explosions){e.tagged=false;e.destroyed.clear();++e.generation;}
}
static int AreaIndex(uint32_t area) {
    uint32_t base=U32(0x00ACA554);
    int count=Rd<int32_t>(0x00ACA560,0);
    if(!base||!area||count<=0||count>72||area<base)return -1;
    uint32_t d=area-base;
    return d%0xBC==0 && d/0xBC<static_cast<uint32_t>(count)?static_cast<int>(d/0xBC):-1;
}
static bool AreaName(uint32_t area,const char* name) {
    char b[0x20]={};
    if(!area||!ReadMem(area+0x40,b,sizeof(b)))return false;
    size_t n=std::strlen(name);
    if(n>=sizeof(b))return false;
    for(size_t i=0;i<n;++i)
        if(std::tolower(static_cast<unsigned char>(b[i]))!=std::tolower(static_cast<unsigned char>(name[i])))return false;
    return b[n]==0;
}
static int BonusOf(uint32_t area) {
    if(AreaName(area,"WayneManor"))return 0;
    if(AreaName(area,"ArkhamAsylum"))return 1;
    return -1;
}

static bool SaveLoading() {
    return U32(0x00AD7374)!=0 || U32(0x00AD7378)!=0;
}
static bool Loading() {
    return SaveLoading() || U8(0x009CA99C) || U8(0x00ACB7B0) || U8(0x00AB39D0) ||
           U8(0x00ACAFD0) || U8(0x009C5A10);
}

static bool Sync() {
    int slot=-1;
    uint32_t save=U32(SAVE_PTR);
    int raw=Rd<int32_t>(0x0096901C,-1);
    if(save>=0x10000) {
        if(g_unsavedMode)slot=UNSAVED;
        else if(raw>=0&&raw<6)slot=raw;
    }
    uint32_t w=U32(0x00960894);
    uint32_t area=w?U32(w+0x130):0;
    uint32_t level=w?U32(w+0x12C):0;
    if(slot!=g_active) {
        ClearLevel();
        g_attempt=-1;g_coop=g_died=g_deathRead=false;
        g_active=slot;g_dirty=true;
    } else if(area!=g_areaPtr) {
        ClearLevel();
    } else if(w!=g_world||level!=g_level) {
        for(auto& f:g_flip)f=Flip{};
        for(auto& g:g_glide)g=Glide{};
        g_flat.clear();g_backbreak.clear();
        for(auto& b:g_batarangs)b=Batarang{};
        for(auto& e:g_explosions){e.tagged=false;e.destroyed.clear();++e.generation;}
    }
    g_world=w;g_areaPtr=area;g_level=level;g_area=AreaIndex(area);
    return g_active>=0;
}

static Frame* Current(int hook) {
    uint32_t tid=ThreadId();
    for(size_t i=g_frames.size();i-->0;)
        if(g_frames[i].tid==tid && g_frames[i].hook==hook)return &g_frames[i];
    return nullptr;
}
static Frame* CurrentHit() {
    uint32_t tid=ThreadId();
    for(size_t i=g_frames.size();i-->0;)
        if(g_frames[i].tid==tid && g_frames[i].hook==H_hit)return &g_frames[i];
    return nullptr;
}

static void ResetFlip(int i){if(i>=0&&i<2)g_flip[i]=Flip{};}
static void CheckFlip(int i) {
    Flip& f=g_flip[i];
    if(!f.count)return;
    uint32_t e=f.obj;
    if(!Entity(e)||!Human(e)||!Is(e,0x009363C0)||U8(e+0x257)||CharId(e)!=f.ch){ResetFlip(i);return;}
    uint8_t c=U8(e+0x9DB);
    if(c==0x20){f.landing=false;return;}
    if(c!=0xFF){ResetFlip(i);return;}
    if(!f.landing){f.landing=true;f.landed=g_time;}
    else if(g_time-f.landed>1.0)ResetFlip(i);
}

static void RecordBoss(int slot,uint32_t victim,const Actor& attacker) {
    if(slot<0||!attacker.human||!ActorIs(attacker,0x009363BC)||!Story()||!Entity(victim))return;
    uint32_t bit=0;
    if(Joker(victim))bit=1;
    else if(Is(victim,0x009363E0))bit=2;
    else if(Is(victim,0x009363F4))bit=4;
    else if(Catwoman(victim))bit=8;
    if(bit && !(g_slots[slot].bosses&bit)) {
        g_slots[slot].bosses|=bit;g_dirty=true;Normalize(g_slots[slot]);
    }
}

static void OnKill(uint32_t victim,uint32_t reason,uint32_t ret) {
    if(!Entity(victim)||U32(0x0093AE64)==0)return;
    bool dead=U8(victim+0x257)!=0;
    uint8_t context=U8(victim+0x9DB);
    uint32_t flags=U32(victim+0x1418);
    for(int i=0;i<2;++i) {
        if(g_flip[i].obj==victim)ResetFlip(i);
        if(g_glide[i].obj==victim)g_glide[i]=Glide{};
    }
    if(dead||reason==4||reason==5)return;

    if((flags&0x800)&&(context==0x2B)&&(reason==2||reason==3))Add(A_RABBIT);

    Actor attacker;
    Frame* shock=Current(H_shock_kill);
    Frame* hit=CurrentHit();
    bool shockKill=shock&&shock->b==victim&&ret==0x00430325;
    if(shockKill)attacker=shock->actor;
    else if(hit&&hit->b==victim&&!hit->valid)attacker=hit->actor;

    if(!attacker.valid)return;
    if(attacker.controlled) {
        if(Catwoman(victim)&&attacker.ptr!=victim)Add(A_CURIOSITY);
        if(Goon(victim)) {
            g_goonTimes.erase(std::remove_if(g_goonTimes.begin(),g_goonTimes.end(),
                [](double t){return g_time-t>8.0;}),g_goonTimes.end());
            g_goonTimes.push_back(g_time);
            MaxIn(g_active,A_SHOT,static_cast<uint32_t>(g_goonTimes.size()));
        }
    }
    if(attacker.human&&ActorIs(attacker,0x009363E0)) {
        if(Goon(victim))++g_twoGoon;
        else if(Police(victim))++g_twoPolice;
        MaxIn(g_active,A_HEADS,std::min(g_twoGoon,10u)+std::min(g_twoPolice,10u));
    }
    // Shock kills of NPCs do not pass through ObjHitObj.
    if(shockKill)RecordBoss(g_active,victim,attacker);
}

static void CountFlat(int slot,uint32_t vehicle) {
    auto it=g_flat.find(vehicle);
    if(it==g_flat.end())return;
    for(auto v=it->second.begin();v!=it->second.end();) {
        if(!Entity(*v)||U8(*v+0x9DB)!=0x3D)v=it->second.erase(v);
        else ++v;
    }
    MaxIn(slot,A_SCREAMING,static_cast<uint32_t>(it->second.size()));
}

static bool Venus(uint32_t e) {
    if(!Entity(e))return false;
    uint32_t data=U32(e+0x54);
    if(!data)return false;
    std::string n=Str(U32(data+0x0C))+" "+Str(U32(data+0x08));
    return Contains(n,"venus")||Contains(n,"flytrap")||Contains(n,"fly_trap")||
           Contains(n,"fly-trap")||Contains(n,"plant");
}

static bool PushFrame(Regs& r,Frame f,uint32_t retStub) {
    uint32_t sp=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(&r.stack[0]));
    uint32_t tid=ThreadId();
    g_frames.erase(std::remove_if(g_frames.begin(),g_frames.end(),[&](const Frame& x){
        return x.tid==tid&&x.stack<=sp;
    }),g_frames.end());
    f.tid=tid;f.stack=sp;f.ret=U32(sp);f.hook=static_cast<int>(r.id);
    if(!f.ret||!retStub||g_frames.size()>=256)return false;
    g_frames.push_back(f);
    r.stack[0]=retStub;
    return true;
}

static void HandleHook(Regs& r,uint32_t retStub) {
    uint32_t sp=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(&r.stack[0]));
    auto arg=[&](int n)->uint32_t{return U32(sp+4+4*static_cast<uint32_t>(n));};
    int h=static_cast<int>(r.id);

    if(h==H_frame) {
        Sync();
        if(!U32(0x00AB093C)&&!Loading())g_time+=FrameTime();
        for(int i=0;i<2;++i)CheckFlip(i);
        return;
    }
    if(h==H_new_game) {
        uint32_t ret=U32(sp);
        if(ret==0x004B31F3||ret==0x004B3B8D) {
            // A new game has no save slot until the player saves it.
            g_unsavedMode=true;
            ClearLevel();g_attempt=-1;
        } else {
            g_unsavedMode=false;
            g_active=-1;g_dirty=true;
        }
        Sync();
        return;
    }
    if(h==H_load_slot) {
        g_unsavedMode=false;
        ClearLevel();g_attempt=-1;
        return;
    }
    if(h==H_save_slot) {
        int slot=static_cast<int32_t>(arg(0));
        if(g_unsavedMode&&slot>=0&&slot<6) {
            MergeSlots(g_slots[slot],g_slots[UNSAVED]);
            g_slots[UNSAVED]=Slot{};
            g_unsavedMode=false;
            g_active=slot;g_dirty=true;
        }
        return;
    }
    if(h==H_explosion_add) {
        uint32_t idx=U32(0x00ACA1D8);
        if(idx<8){ExplosionTag& e=g_explosions[idx];e.tagged=false;e.destroyed.clear();++e.generation;}
        return;
    }

    bool loaded=Sync();
    Frame f;f.slot=g_active;

    switch(h) {
    case H_kill:
        if(loaded&&!SaveLoading())OnKill(arg(0),arg(1),U32(sp));
        return;
    case H_hit: {
        f.a=arg(0);f.b=arg(1);
        f.actor=Snap(f.a);
        f.valid=arg(4)!=0; // probe
        if(Entity(f.b)){f.before=Rd<int8_t>(f.b+0x15C7,0);f.id=CharId(f.b);}
        uint32_t ret=U32(sp),flags=arg(3);
        f.ranged=U32(0x00AC744C)!=0 || (flags&0x200)!=0 || Current(H_explosion_update)!=nullptr ||
                 ret==0x00411433||ret==0x00411446||ret==0x00411463||ret==0x004302F6||
                 (ret>=0x00411000&&ret<0x00411500);
        PushFrame(r,f,retStub);
        return;
    }
    case H_explosion_update:
        f.a=arg(0);f.index=ExplosionIndex(f.a);
        if(f.index>=0)f.generation=g_explosions[f.index].generation;
        PushFrame(r,f,retStub);
        return;
    case H_batbomb:case H_batbomb_followup:
        f.c=r.esi;
        f.valid=r.esi>=0x10000 && Rd<uint8_t>(r.esi+0x28,0xFF)==0;
        PushFrame(r,f,retStub);
        return;
    default:break;
    }
    if(!loaded||SaveLoading())return;

    switch(h) {
    case H_build: {
        uint8_t state=0;
        if(arg(0)&&ReadMem(arg(0)+0x71,&state,1)&&state!=2)Add(A_BUILDER);
        break;
    }
    case H_special_start:
        f.a=arg(0);f.b=arg(1);
        if(Human(f.a)&&Is(f.a,0x0093652C)&&Is(f.b,0x009363BC))PushFrame(r,f,retStub);
        break;
    case H_special_finish: {
        uint32_t v=arg(0);
        if(!Entity(v))break;
        uint32_t a=U32(v+0x9A8);
        auto it=g_backbreak.find(v);
        if(it!=g_backbreak.end()) {
            if(it->second.attacker==a&&it->second.slot==g_active&&Human(a)&&
               Is(a,0x0093652C)&&Is(v,0x009363BC)&&U8(a+0x9DB)==0x74)WinIn(g_active,A_BACKBREAKER);
            g_backbreak.erase(it);
        }
        if(Human(a)&&Is(a,0x009363BC)&&Goon(v))Add(A_FLOOR);
        break;
    }
    case H_shock:
        if(Human(r.esi)&&Joker(r.esi)&&Entity(r.edi)) {
            Add(A_LIVE_ONE);
            if(Joker(r.edi))WinIn(g_active,A_WONDERFUL);
        }
        break;
    case H_shock_kill:
        f.a=r.esi;f.b=arg(0);f.actor=Snap(r.esi);
        PushFrame(r,f,retStub);
        break;
    case H_backflip:
        f.a=arg(0);
        if(Human(f.a)&&Is(f.a,0x009363C0))PushFrame(r,f,retStub);
        break;
    case H_backflip_update: {
        int i=PlayerIndex(arg(0));
        if(i>=0)CheckFlip(i);
        break;
    }
    case H_glide_start:
        f.a=arg(0);
        if(Human(f.a))PushFrame(r,f,retStub);
        break;
    case H_glide_update: {
        uint32_t e=arg(0);int i=PlayerIndex(e);
        if(i<0)break;
        Glide& g=g_glide[i];
        if(!Human(e)||U8(e+0x9DB)!=0x4F||U8(e+0x257)){g=Glide{};break;}
        if(g.obj!=e||g.ch!=CharId(e)){g=Glide{};g.obj=e;g.ch=CharId(e);}
        if(!U32(0x00AB093C))g.time+=FrameTime();
        MaxIn(g_active,A_BIRD,static_cast<uint32_t>(g.time+0.0001));
        break;
    }
    case H_flatten:
        f.a=arg(0);f.b=arg(1);
        if(Controlled(f.a)&&Entity(f.b))PushFrame(r,f,retStub);
        break;
    case H_explosion_destroy: {
        Frame* ex=Current(H_explosion_update);
        if(!ex||ex->index<0)break;
        f.index=ex->index;f.generation=ex->generation;f.a=arg(0);
        if(g_installed[H_explosion_add]&&g_explosions[f.index].tagged&&
           g_explosions[f.index].generation==f.generation)PushFrame(r,f,retStub);
        break;
    }
    case H_batarang_start: {
        int i=BatarangIndex(r.edx);
        if(i>=0){g_batarangs[i]=Batarang{};g_batarangs[i].active=true;}
        break;
    }
    case H_batarang_destroy: {
        uint32_t rec=r.esi-0x164;
        int i=BatarangIndex(rec);
        if(i<0)break;
        Batarang& b=g_batarangs[i];
        int idx=U8(rec+0x18A);
        if(!g_installed[H_batarang_start]&&(idx<b.lastIndex||(idx==0&&b.lastIndex>=0)))b=Batarang{};
        b.lastIndex=idx;
        f.index=i;f.a=arg(0);
        uint32_t owner=U32(rec+0x164);
        if(Controlled(owner))PushFrame(r,f,retStub);
        break;
    }
    case H_eat:
        f.a=r.esi;f.b=arg(0);
        if(Entity(f.b)&&!U8(f.b+0x257)&&U32(0x0093AE64)&&Venus(f.a)&&Controlled(f.a)&&!PlayerChar(f.b))
            PushFrame(r,f,retStub);
        break;
    case H_freeze:
        f.a=arg(2);f.b=arg(0);
        if(Entity(f.b)&&Human(f.a)&&Is(f.a,0x00936454)&&!PlayerChar(f.b)&&!(U32(f.b+0x1418)&0x4000))
            PushFrame(r,f,retStub);
        break;
    case H_penguin_kill:
        f.a=r.esi;f.b=r.edi;
        if(ExplosionIndex(f.a)>=0&&U8(f.a+0x34)==1&&Police(f.b)&&!U8(f.b+0x257))
            PushFrame(r,f,retStub);
        break;
    case H_complete: {
        uint32_t w=arg(0),area=w?U32(w+0x130):0;
        int b=BonusOf(area);
        if(b>=0) {
            uint32_t flags=U32(area+0x7C);
            // Ordinary bonus areas record only a best time in the save.
            if((flags&0x04)&&!(flags&0x100))WinIn(g_active,b==0?A_WAYNE:A_ARKHAM);
        }
        break;
    }
    default:break;
    }
}

static void FinishFrame(const Frame& f,uint32_t result) {
    if(f.hook==H_batbomb||f.hook==H_batbomb_followup) {
        int i=ExplosionIndex(result);
        if(i>=0&&f.valid) {
            ExplosionTag& e=g_explosions[i];
            e.tagged=true;e.destroyed.clear();
        }
        return;
    }
    if(f.slot<0||f.slot!=g_active)return;
    switch(f.hook) {
    case H_hit: {
        if(f.valid||!Entity(f.b)||CharId(f.b)!=f.id)break;
        int hp=Rd<int8_t>(f.b+0x15C7,1);
        if(f.before>0&&hp<=0) {
            RecordBoss(f.slot,f.b,f.actor);
            if(!f.ranged&&f.actor.human&&ActorIs(f.actor,0x009363E4)&&Is(f.b,0x00936530))
                WinIn(f.slot,A_GORDON);
        }
        break;
    }
    case H_special_start:
        if(Entity(f.a)&&Entity(f.b)&&U8(f.a+0x9DB)==0x74&&U32(f.b+0x9A8)==f.a)
            g_backbreak[f.b]=Backbreak{f.a,f.slot};
        break;
    case H_backflip:
        if(result==1&&Entity(f.a)&&U8(f.a+0x9DB)==0x20) {
            int i=PlayerIndex(f.a);
            if(i<0)break;
            Flip& fl=g_flip[i];
            if(fl.count&&fl.landing&&g_time-fl.landed>1.0)fl=Flip{};
            if(fl.obj!=f.a||fl.ch!=CharId(f.a))fl=Flip{};
            fl.obj=f.a;fl.ch=CharId(f.a);fl.landing=false;++fl.count;
            MaxIn(f.slot,A_BOY,fl.count);
        }
        break;
    case H_glide_start:
        if(result==1&&Entity(f.a)) {
            int i=PlayerIndex(f.a);
            if(i>=0){g_glide[i]=Glide{};g_glide[i].obj=f.a;g_glide[i].ch=CharId(f.a);}
        }
        break;
    case H_flatten:
        if(result==1&&Entity(f.b)&&U8(f.b+0x9DB)==0x3D) {
            g_flat[f.a].insert(f.b);
            CountFlat(f.slot,f.a);
        }
        break;
    case H_explosion_destroy:
        if(result&&f.index>=0) {
            ExplosionTag& e=g_explosions[f.index];
            if(e.tagged&&e.generation==f.generation&&f.a) {
                e.destroyed.insert(f.a);
                MaxIn(f.slot,A_DESTROYER,static_cast<uint32_t>(e.destroyed.size()));
            }
        }
        break;
    case H_batarang_destroy:
        if(result&&f.index>=0&&f.a) {
            Batarang& b=g_batarangs[f.index];
            b.destroyed.insert(f.a);
            MaxIn(f.slot,A_BATARANG,static_cast<uint32_t>(b.destroyed.size()));
        }
        break;
    case H_eat:
        if(Entity(f.b)&&U8(f.b+0x257))AddIn(f.slot,A_ROSE);
        break;
    case H_freeze:
        if(Entity(f.b)&&(U32(f.b+0x1418)&0x4000))AddIn(f.slot,A_ICE);
        break;
    case H_penguin_kill:
        if(result==2)AddIn(f.slot,A_PENGUIN);
        break;
    default:break;
    }
}

static uint32_t PopFrame(uint32_t espAfter,uint32_t result) {
    uint32_t tid=ThreadId();
    for(size_t i=g_frames.size();i-->0;) {
        if(g_frames[i].tid==tid&&g_frames[i].stack+4==espAfter) {
            Frame f=g_frames[i];
            // Discard abandoned inner frames on the same thread.
            g_frames.erase(std::remove_if(g_frames.begin()+static_cast<std::ptrdiff_t>(i),g_frames.end(),
                [&](const Frame& x){return x.tid==tid;}),g_frames.end());
            try {FinishFrame(f,result);}catch(...){}
            return f.ret;
        }
    }
    return 0;
}

template<size_t N> static int FindRoom(const RoomMap (&m)[N],int room) {
    for(const auto& x:m)if(x.room==room)return x.level;
    return -1;
}

static void PollAttempt() {
    int room=Rd<int32_t>(0x00ACA8C4,-1);
    int status=U8(0x00A97BA8);
    uint32_t reset=U8(0x009A18C8);
    if(reset&&!g_prevReset&&g_attempt>=0) {
        // Restarting a level starts a new attempt only if the game clears deaths.
        if(U32(0x00ACA418)==0){g_died=false;g_deathRead=false;g_coop=false;}
    }
    g_prevReset=reset;
    int level=FindRoom(kRooms,room);
    int done=FindRoom(kStatusRooms,room);
    if(level>=0&&level!=g_attempt&&done<0) {
        g_attempt=level;g_coop=false;g_died=false;g_deathRead=false;
    }
    if(level>=0&&level==g_attempt) {
        uint32_t p2=U32(PLAYERS+4);
        if(Entity(p2)&&(U32(p2+0x1FC)&0x80))g_coop=true;
        uint32_t deaths=0;
        if(ReadMem(0x00ACA418,&deaths,4)){g_deathRead=true;if(deaths>0)g_died=true;}
    }
    if(g_prevStatus==0&&status==1) {
        if(done>=0&&done==g_attempt) {
            if(g_coop)WinIn(g_active,A_SIDEKICK);
            if(g_deathRead&&!g_died)WinIn(g_active,A_UNBREAKABLE);
            g_attempt=-1;
        }
    }
    g_prevStatus=status;
}

static void PollSave() {
    if(!Sync())return;
    for(int i=0;i<2;++i) {
        CheckFlip(i);
        Glide& g=g_glide[i];
        if(g.obj&&(!Entity(g.obj)||U8(g.obj+0x9DB)!=0x4F||CharId(g.obj)!=g.ch||U8(g.obj+0x257)))g=Glide{};
    }
    for(auto it=g_flat.begin();it!=g_flat.end();) {
        CountFlat(g_active,it->first);
        if(it->second.empty())it=g_flat.erase(it);else ++it;
    }
    PollAttempt();
    if(Loading())return;

    uint32_t save=U32(SAVE_PTR),areas=U32(0x00ACA554);
    int count=Rd<int32_t>(0x00ACA560,0);
    if(save<0x10000)return;
    std::vector<uint8_t> s(SAVE_SIZE),again(SAVE_SIZE);
    if(!ReadMem(save,s.data(),s.size()))return;
    std::vector<uint8_t> ar;
    if(areas>=0x10000&&count>0&&count<=72) {
        ar.resize(static_cast<size_t>(count)*0xBC);
        if(!ReadMem(areas,ar.data(),ar.size()))ar.clear();
    }
    if(!ReadMem(save,again.data(),again.size())||s!=again)return;
    if(U32(SAVE_PTR)!=save||U32(0x00ACA554)!=areas||Rd<int32_t>(0x00ACA560,0)!=count||Loading())return;
    int active=g_active;
    if(!Sync()||active!=g_active)return;

    auto rd32=[&](size_t o){uint32_t v;std::memcpy(&v,s.data()+o,4);return v;};
    auto area=[&](int i,int off)->uint8_t{return s[0x77D8+static_cast<size_t>(i)*12+static_cast<size_t>(off)];};
    const int finals[6]={7,14,21,27,32,37};
    for(int i=0;i<6;++i)Set(A_HERO+i,area(finals[i],3)==1?1:0);
    Set(A_MOTH,area(20,3)==1?1:0);

    uint32_t mini=0,hero=0;
    for(int i:kLevelAreas) {
        if(area(i,5)>=10)++mini;
        if(area(i,0)||area(i,1))++hero;
    }
    Set(A_MEMORABILIA,mini);Set(A_BE_HERO,hero);
    auto collected=[&](int c)->bool{return c>=0&&0x7CC4+static_cast<size_t>(c)<s.size()&&(s[0x7CC4+static_cast<size_t>(c)]&1);};
    uint32_t n=0;
    for(int c:kHeroes)n+=collected(c)?1:0;
    Set(A_JUSTICE,n);n=0;
    for(int c:kVillains)n+=collected(c)?1:0;
    Set(A_ASSASSINS,n);n=0;
    for(int c:kVehicles)n+=collected(c)?1:0;
    Set(A_CAR,n);
    Set(A_CITY,(s[0x7BD7]&1)?1:0);
    Set(A_VIGILANTE,Bits(rd32(0x7E10)&0x1FFFFFFu));
    Set(A_OUTFIT,Bits(rd32(0x7BB4)&0x3FF));
    uint64_t extras=0;std::memcpy(&extras,s.data()+0x7BB8,8);
    Set(A_DRESSED,static_cast<uint32_t>(Bits64((extras>>21)&0x7FFF)));
    Set(A_RICHEST,rd32(0x7BD0));

    if(!ar.empty()) {
        for(int i=0;i<count;++i) {
            uint32_t p=areas+static_cast<uint32_t>(i)*0xBC;
            int b=BonusOf(p);
            if(b<0)continue;
            if(g_bonus[b]!=i){g_bonus[b]=i;g_dirty=true;}
            if(area(i,3)==1)WinIn(g_active,b==0?A_WAYNE:A_ARKHAM);
        }
    }
}

#include "lb1_json.h"

static void MergeSlot(Slot& s,const Json* j) {
    if(!j||j->type!=Json::Object)return;
    const Json* c=j->get("counters");
    const Json* u=j->get("unlocked");
    for(int a=0;a<A_COUNT;++a) {
        const Json* v=c?c->get(kAch[a].slug):nullptr;
        if(a>=A_WAYNE)s.value[a]=std::max(s.value[a],Num(v));
        const Json* f=u?u->get(kAch[a].slug):nullptr;
        if(f&&f->type==Json::Bool&&f->boolean)s.unlocked[a]=true;
    }
    s.bosses|=Num(j->get("bosses_mask"))&15;
    Normalize(s);
}
static bool g_initialLoad=true;
static bool MergeJson(const std::string& text) {
    Parser p(text);Json root;
    p.p=(text.size()>=3&&static_cast<unsigned char>(text[0])==0xEF&&
         static_cast<unsigned char>(text[1])==0xBB&&static_cast<unsigned char>(text[2])==0xBF)?3:0;
    if(!p.value(root))return false;
    p.ws();if(p.p!=text.size()||root.type!=Json::Object)return false;
    const Json* app=root.get("appid");
    if(app&&Num(app)!=21000)return false;
    const Json* slots=root.get("slots");
    if(!slots||slots->type!=Json::Object)return false;
    for(int i=0;i<6;++i)MergeSlot(g_slots[i],slots->get(std::to_string(i)));
    if(g_initialLoad)MergeSlot(g_slots[UNSAVED],root.get("unsaved"));
    g_initialLoad=false;
    const Json* bonus=root.get("bonus_areas");
    if(bonus) {
        const char* names[2]={"WayneManor","ArkhamAsylum"};
        for(int i=0;i<2;++i) {
            const Json* v=bonus->get(names[i]);
            if(g_bonus[i]<0&&v&&v->type==Json::Number&&v->num>=0&&v->num<72)g_bonus[i]=static_cast<int>(v->num);
        }
    }
    return true;
}
static std::string SlotJson(const Slot& s) {
    std::string o="{\"counters\":{";
    for(int a=A_WAYNE;a<A_COUNT;++a) {
        if(a!=A_WAYNE)o+=",";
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
    o+="},\"bosses_mask\":"+std::to_string(s.bosses)+"}";
    return o;
}
static std::string Serialize(uint32_t pid,uint64_t updated,const char* status) {
    std::string o="{\"format\":\"legacyachievements-lb1-live-v1\",\"appid\":21000,\"bridge\":\"lb1_dinput8_bridge\",\"version\":1";
    o+=",\"pid\":"+std::to_string(pid);
    o+=",\"updated_at\":"+std::to_string(updated);
    o+=",\"status\":\"";o+=status;o+="\"";
    o+=",\"save_loaded\":";o+=(g_active>=0&&g_active<6)?"true":"false";
    o+=",\"slot\":"+std::to_string(g_active<6?g_active:-1);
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
    o+="},\"unsaved\":"+SlotJson(g_slots[UNSAVED]);
    o+=",\"current\":";
    o+=g_active>=0?SlotJson(g_slots[g_active]):"null";
    o+=",\"bonus_areas\":{\"WayneManor\":"+std::to_string(g_bonus[0])+",\"ArkhamAsylum\":"+std::to_string(g_bonus[1])+"}";
    o+=",\"transient\":{\"twoface_goons\":"+std::to_string(g_twoGoon)+",\"twoface_police\":"+std::to_string(g_twoPolice)+"}";
    o+=",\"hooks\":{";
    for(int h=0;h<H_COUNT;++h) {
        if(h)o+=",";
        o+="\"";o+=kHookDefs[h].name;o+="\":\"";
        o+=g_hookStatus[h]?g_hookStatus[h]:"pending";o+="\"";
    }
    o+="}}\n";
    return o;
}
