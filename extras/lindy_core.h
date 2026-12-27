// LEGO Indiana Jones: The Original Adventures (Steam 32330) live achievement tracking core.
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <cctype>
#include <string>
#include <vector>
#include <map>
#include <set>
#include <algorithm>
#include <initializer_list>
#include "lindy_hooks.h"
#include "lindy_catalog.h"

static bool ReadMem(uint32_t addr, void* out, size_t n);
static uint32_t ThreadId();

template <typename T> static T Rd(uint32_t a, T fallback = T{}) {
    T v{};
    return ReadMem(a, &v, sizeof(v)) ? v : fallback;
}
static uint32_t U32(uint32_t a) { return Rd<uint32_t>(a, 0); }
static uint8_t U8(uint32_t a) { return Rd<uint8_t>(a, 0); }

constexpr uint32_t SAVE_BASE=0x009A5688, SAVE_SIZE=0x7F80;
constexpr uint32_t SLOT_ADDR=0x0093B1BC, AREA_ADDR=0x00935F14;
constexpr uint32_t EXPLOSION_BASE=0x00ACC0D0;
constexpr int SLOT_COUNT=6;

struct Regs {
    uint32_t edi, esi, ebp, esp_unused, ebx, edx, ecx, eax;
    uint32_t eflags, id;
    uint32_t stack[1];
};

static bool In(int v,std::initializer_list<int> l){for(int x:l)if(x==v)return true;return false;}
static bool IsIndy(int id){return In(id,{0,76,77,79,80,81,82,83});}
static uint32_t Bits(uint32_t v){uint32_t n=0;while(v){n+=v&1;v>>=1;}return n;}

struct Slot {
    uint32_t value[A_COUNT]={};
    bool unlocked[A_COUNT]={};
    uint32_t kisses=0;
};
static Slot g_slots[SLOT_COUNT];
static bool g_dirty=true;
static bool g_installed[H_COUNT]={};
static const char* g_hookStatus[H_COUNT]={};

struct Attacker {
    bool valid=false, player=false;
    uint32_t ptr=0;
    int id=-1;
};
struct VictimRecord {
    Attacker attacker;
    int victimId=-1;
    uint32_t hitSerial=0;
};
struct Frame {
    uint32_t tid=0, stack=0, ret=0;
    int kind=0;
    uint32_t attackerPtr=0, target=0;
    Attacker attacker;
    bool targetEnemy=false;
    uint32_t serial=0;
};
struct Bash {
    bool valid=false, enemy=false;
    uint32_t attacker=0, target=0;
};
struct Run {
    bool active=false, eligible=false, died=false, invincible=false;
    int area=-1;
};
static std::map<uint32_t,VictimRecord> g_last;
static std::vector<Frame> g_frames;
static std::map<uint32_t,Bash> g_bash;
static std::set<uint32_t> g_explosions[8];
static uint32_t g_serial=0;
static int g_active=-1;
static int g_area=-1;
static bool g_initialized=false;
static uint32_t g_level=0;
static Run g_run;
static std::vector<Run> g_previousRuns;

static bool SaveRegistered() {
    return U32(0x00AD835C)==SAVE_BASE && U32(0x00ACC7AC)==0x009ACEB4;
}
static int LoadedSlot() {
    uint32_t s=U32(SLOT_ADDR);
    uint32_t v=0;
    if(!ReadMem(SLOT_ADDR,&v,sizeof(v)))return -1;
    s=v;
    if(s>=SLOT_COUNT || !SaveRegistered())return -1;
    return static_cast<int>(s);
}
static bool Entity(uint32_t e) {
    if(e<0x10000)return false;
    uint32_t base=U32(0x00AADEE4),count=U32(0x00AADEE0);
    bool found=false;
    if(base && count && count<=4096 && e>=base) {
        uint32_t d=e-base;
        found=d%0x15B0==0 && d/0x15B0<count;
    }
    if(!found)found=e==U32(0x00AAE1F0) || e==U32(0x00AAE1F4);
    uint8_t x=0;
    return found && ReadMem(e+0x15AF,&x,1);
}
static int CharId(uint32_t e){return Entity(e)?Rd<int16_t>(e+0x150C,-1):-1;}
static bool Player(uint32_t e){return Entity(e) && (U32(e+0x1FC)&0x80)!=0;}
static bool Enemy(uint32_t e) {
    return Entity(e) && (U32(e+0x1FC)&0x1001)==0x1001 && (U32(e+0x1F8)&1)!=0;
}
static Attacker Snapshot(uint32_t e) {
    Attacker a;
    if(!Entity(e))return a;
    a.valid=true;a.ptr=e;a.id=CharId(e);a.player=Player(e);
    return a;
}

static void Normalize(Slot& s) {
    s.kisses&=7;
    s.value[A49]=Bits(s.kisses);
    for(int a=0;a<A_COUNT;++a) {
        if(kAch[a].cumulative && s.value[a]>=kAch[a].target && !s.unlocked[a]) {
            s.unlocked[a]=true;g_dirty=true;
        }
    }
}
static void Set(int a,uint32_t v) {
    if(g_active<0)return;
    Slot& s=g_slots[g_active];
    if(s.value[a]!=v){s.value[a]=v;g_dirty=true;}
    if(v>=kAch[a].target && !s.unlocked[a]){s.unlocked[a]=true;g_dirty=true;}
}
static void Add(int a) {
    if(g_active<0)return;
    uint32_t v=g_slots[g_active].value[a];
    Set(a,v==UINT32_MAX?v:v+1);
}
static void Max(int a,uint32_t v) {
    if(g_active>=0 && v>g_slots[g_active].value[a])Set(a,v);
}

static uint32_t AreaPtr(int area) {
    if(area<0 || area>127)return 0;
    uint32_t base=U32(0x00ACC794);
    return base?base+static_cast<uint32_t>(area)*0xAC:0;
}
static bool Invincible() {
    uint8_t b=0;
    if(!ReadMem(0x0090A4FC,&b,1) || b)return true;
    uint32_t extras=U32(0x009353F4);
    if(extras) {
        uint32_t list=U32(extras);
        int32_t count=Rd<int32_t>(extras+4,0);
        if(list && count>0 && count<=256) {
            uint32_t inv=U32(0x0090A4E8);
            for(int32_t i=0;i<count;++i) {
                uint32_t e=list+static_cast<uint32_t>(i)*0x18;
                if(U32(e)==inv) {
                    if(U8(e+0x14))return true;
                    break;
                }
            }
        }
    }
    return false;
}
static void CheckInvincibility(Run& r) {
    if(r.active && !r.invincible && Invincible())r.invincible=true;
}
static void ClearCombat() {
    g_last.clear();
    g_bash.clear();
    for(auto& e:g_explosions)e.clear();
}
static Run NewRun(int area,bool eligible) {
    Run r;
    r.area=area;
    r.active=area>=0 && g_active>=0;
    r.eligible=r.active && eligible && g_installed[H1];
    CheckInvincibility(r);
    return r;
}
static void ChangeArea(int area) {
    if(g_run.active) {
        g_previousRuns.push_back(g_run);
        if(g_previousRuns.size()>4)g_previousRuns.erase(g_previousRuns.begin());
    }
    ClearCombat();
    g_area=area;
    g_run=NewRun(area,true);
    g_dirty=true;
}

static bool Sync() {
    int slot=LoadedSlot();
    int area=Rd<int32_t>(AREA_ADDR,-1);
    uint32_t world=U32(0x00933E94);
    uint32_t level=world?U32(world+0x12C):0;
    if(!g_initialized) {
        g_initialized=true;
        g_active=slot;g_area=area;g_level=level;
        g_run=NewRun(area,false);
        g_dirty=true;
    } else if(slot!=g_active) {
        ClearCombat();
        g_previousRuns.clear();
        int oldArea=g_area;
        g_active=slot;g_area=area;g_level=level;
        // A slot selected before entering a level starts a fresh run on entry.
        g_run=NewRun(area,area!=oldArea && oldArea<0);
        g_dirty=true;
    } else {
        if(area!=g_area)ChangeArea(area);
        else if(level && g_level && level!=g_level)ClearCombat();
        if(level)g_level=level;
    }
    CheckInvincibility(g_run);
    return g_active>=0;
}

static Frame* TopFrame(int kind) {
    uint32_t tid=ThreadId();
    for(size_t i=g_frames.size();i-->0;)
        if(g_frames[i].tid==tid && g_frames[i].kind==kind)return &g_frames[i];
    return nullptr;
}

static void OnKill(uint32_t victim,uint32_t reason) {
    if(U32(0x0090D3D4)==0 || !Entity(victim))return;
    int id=CharId(victim);
    uint32_t flags=U32(victim+0x1FC);
    uint8_t death=U8(victim+0x257);
    uint32_t last=U32(victim+0x154C);
    bool enemy=Enemy(victim);

    Attacker delayed;
    auto it=g_last.find(victim);
    if(it!=g_last.end()) {
        const VictimRecord& rec=it->second;
        if(rec.victimId==id && rec.attacker.valid && rec.attacker.ptr==last &&
           Entity(last) && CharId(last)==rec.attacker.id)delayed=rec.attacker;
    }
    Attacker a;
    Frame* hit=TopFrame(H2);
    if(hit && hit->target==victim) {
        a=hit->attacker;
        // Use a resolved attacker recorded by this same hit if the direct argument was absent.
        if(!a.valid && it!=g_last.end() && it->second.hitSerial==hit->serial)a=delayed;
    } else a=delayed;

    if(death!=0)return;
    if((flags&0x80) && reason!=4 && reason!=5 && g_run.active)g_run.died=true;
    if(it!=g_last.end())g_last.erase(it);
    if(reason!=2 || !a.valid || !a.player)return;

    if(enemy)Add(A35);
    if(id==86)Add(A33);
    if(id==87)Add(A34);
    if(a.id==142 && IsIndy(id))Set(A43,1);
    if(IsIndy(a.id) && id==13)Set(A44,1);
    if(a.id==13 && IsIndy(id))Set(A45,1);
}

static std::string CStr(uint32_t a,size_t max=64) {
    std::string s;
    if(a<0x10000)return s;
    for(size_t i=0;i<max;++i) {
        char c=0;
        if(!ReadMem(a+static_cast<uint32_t>(i),&c,1))return {};
        if(!c)break;
        s.push_back(c);
    }
    return s;
}
static std::string Lower(std::string s) {
    for(char& c:s)c=static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

static bool AncientCity() {
    if(Rd<int32_t>(AREA_ADDR,-1)!=23)return false;
    uint32_t city=U32(0x009C3BF8);
    if(city && U8(city+0x80)!=23)return false;
    uint32_t world=U32(0x00933E94);
    uint32_t current=world?U32(world+0x130):0;
    if(current) {
        if(city)return current==city;
        return U8(current+0x80)==23;
    }
    return true;
}
static void CheckStuds() {
    if(g_active<0 || !AncientCity())return;
    uint32_t a=U32(0x009956DC),b=U32(0x009956EC);
    Max(A48,std::min<uint32_t>(std::max(a,b),1000000));
}

static void Complete(const Regs& r) {
    int area=Rd<int16_t>(0x00AD251A,-1);
    if(area<0 || static_cast<int32_t>(r.ebp)==-1)return;
    uint32_t p=AreaPtr(area);
    uint32_t flags=0;
    if(!p || !ReadMem(p+0x7C,&flags,sizeof(flags)))return;
    if(flags&0x40)return;

    // The game may switch to the next area before calling the results function.
    Run* run=nullptr;
    if(g_run.active && g_run.area==area)run=&g_run;
    else {
        for(size_t i=g_previousRuns.size();i-->0;) {
            if(g_previousRuns[i].active && g_previousRuns[i].area==area) {
                run=&g_previousRuns[i];break;
            }
        }
    }
    if(run) {
        CheckInvincibility(*run);
        if(run->eligible && !run->died && !run->invincible && g_installed[H1])Set(A41,1);
        *run=Run{};
    }
    g_previousRuns.clear();
    g_dirty=true;
}

static void HeadSmash(uint32_t attacker) {
    auto it=g_bash.find(ThreadId());
    bool enemy=false;
    if(it!=g_bash.end() && it->second.valid && it->second.attacker==attacker) {
        enemy=it->second.enemy;
        g_bash.erase(it);
    } else if(Entity(attacker)) {
        enemy=Enemy(U32(attacker+0x994));
    }
    if(Player(attacker) && enemy)Add(A50);
}

static std::string CustomName(const uint8_t* rec) {
    std::string s;
    for(int i=0x14;i<0x14+15 && rec[i];++i)s.push_back(static_cast<char>(rec[i]));
    return s;
}
static void Customizer() {
    uint32_t cur=U32(0x00909C80),prev=U32(0x00909C84);
    uint8_t a[0x70]={},b[0x70]={};
    if(!ReadMem(cur,a,sizeof(a)) || !ReadMem(prev,b,sizeof(b)))return;
    for(int i=0;i<2;++i) {
        const uint8_t* x=a+i*0x38;
        const uint8_t* y=b+i*0x38;
        if(std::memcmp(x,y,0x14)==0)continue;
        std::string name=CustomName(x),old=CustomName(y);
        if(name.find_first_not_of(" \t\r\n")==std::string::npos)continue;
        const char* def=i==0?"Stranger 1":"Stranger 2";
        if(name!=old || name!=def){Set(A47,1);return;}
    }
}

static void PushFrame(Regs& r,uint32_t sp,Frame f,uint32_t retStub) {
    uint32_t tid=ThreadId();
    g_frames.erase(std::remove_if(g_frames.begin(),g_frames.end(),[&](const Frame& x){
        return x.tid==tid && x.stack<=sp;
    }),g_frames.end());
    f.tid=tid;f.stack=sp;f.ret=U32(sp);f.serial=++g_serial;
    if(f.ret && retStub && g_frames.size()<256) {
        g_frames.push_back(f);
        r.stack[0]=retStub;
    }
}

// sp is the game's stack pointer at the hooked instruction.
static void HandleHook(Regs& r,uint32_t retStub,uint32_t sp) {
    auto arg=[&](int n)->uint32_t{return U32(sp+4+4*static_cast<uint32_t>(n));};
    int h=static_cast<int>(r.id);
    bool loaded=Sync();

    if(h==H2) {
        Frame f;f.kind=H2;f.attackerPtr=arg(0);f.target=arg(1);
        f.attacker=Snapshot(f.attackerPtr);
        f.targetEnemy=Enemy(f.target);
        uint32_t ret=U32(sp);
        if(ret==0x005D9EB8 || ret==0x0061DA54) {
            Bash b;b.valid=true;b.attacker=f.attackerPtr;b.target=f.target;b.enemy=f.targetEnemy;
            g_bash[ThreadId()]=b;
        }
        PushFrame(r,sp,f,retStub);
        return;
    }
    if(h==H23) {
        Frame f;f.kind=H23;f.attackerPtr=arg(0);
        if(U32(sp)==0x005DB627)f.attacker=Snapshot(f.attackerPtr);
        PushFrame(r,sp,f,retStub);
        return;
    }
    if(h==H24) {
        Frame f;f.kind=H24;
        PushFrame(r,sp,f,retStub);
        return;
    }
    if(h==H12) {
        uint32_t idx=U32(0x00ACC290);
        if(idx<8)g_explosions[idx].clear();
        return;
    }
    if(h==H15) {
        int area=static_cast<int32_t>(r.eax);
        if(area!=g_area)ChangeArea(area);
        else if(!g_run.active && area>=0 && loaded && Rd<int32_t>(0x00ACC650,-1)!=area) {
            // Re-entering the same area after its completed run was cleared.
            g_run=NewRun(area,true);
        }
        return;
    }
    if(h==H3) {
        if(!Entity(r.esi))return;
        VictimRecord rec;rec.attacker=Snapshot(r.eax);rec.victimId=CharId(r.esi);
        Frame* hit=TopFrame(H2);
        if(hit && hit->target==r.esi)rec.hitSerial=hit->serial;
        g_last[r.esi]=rec;
        return;
    }
    if(!loaded)return;

    switch(h) {
    case H1:OnKill(arg(0),arg(1));break;
    case H4:if(Player(r.esi))Add(A36);break;
    case H5:case H6:case H7:if(Player(r.edi))Add(A37);break;
    case H8:
        if(r.edx && Player(r.esi) && Enemy(r.edi) && U32(sp+0x20)==0x005E5C31)Add(A38);
        break;
    case H9:
        if(Player(r.edi) && IsIndy(CharId(r.edi)) && Entity(r.ebx)) {
            int index=Rd<int8_t>(r.edi+0x9C7,-1);
            uint32_t table=U32(0x00AD08D4);
            if(index<0 || !table)break;
            if(Rd<int16_t>(table+static_cast<uint32_t>(index)*0xC0,-1)!=0xEF)break;
            int target=CharId(r.ebx);
            uint32_t bit=0;
            if(In(target,{3,108,111,112,113}))bit=1;
            else if(In(target,{4,117,118,119,120}))bit=2;
            else if(In(target,{5,36,37}))bit=4;
            if(bit) {
                Slot& s=g_slots[g_active];
                if(!(s.kisses&bit)){s.kisses|=bit;g_dirty=true;Normalize(s);}
            }
        }
        break;
    case H10:case H11:HeadSmash(r.edi);break;
    case H13: {
        uint32_t e=r.esi;
        if(!g_installed[H12] || e<EXPLOSION_BASE || e>=EXPLOSION_BASE+8*0x38 || (e-EXPLOSION_BASE)%0x38)break;
        if(Enemy(r.edi) && Player(r.ebx)) {
            auto& set=g_explosions[(e-EXPLOSION_BASE)/0x38];
            set.insert(r.edi);
            Max(A42,static_cast<uint32_t>(set.size()));
        }
        break;
    }
    case H14:Complete(r);break;
    case H16:Add(A26);break;
    case H17:
        if(Player(r.edi)) {
            uint16_t type=0;
            if(ReadMem(r.edx+0x72,&type,sizeof(type))) {
                if(type==0)Add(A29);
                else if(type==1)Add(A31);
            }
        }
        break;
    case H18: {
        uint8_t state=0;
        if(ReadMem(r.esi+0x6D,&state,1) && state!=2 && (r.eax&0xFF)==2)Add(A40);
        break;
    }
    case H19:
        if(Player(r.esi)) {
            std::string type=Lower(CStr(U32(r.edi)));
            if(type=="thuggee")Add(A25);
            else if(type=="enemy" || type=="german" || type=="arab" || type=="desert")Add(A32);
        }
        break;
    case H20:
        if(r.esi>=0x10000) {
            Add(A39);
            Frame* f=TopFrame(H23);
            if(f && f->ret==0x005DB627 && f->attacker.valid && f->attacker.player)Add(A27);
        }
        break;
    case H21:if(Player(r.edi))Add(A28);break;
    case H22:Customizer();break;
    default:break;
    }
}

static uint32_t PopFrame(uint32_t espAfter) {
    uint32_t tid=ThreadId();
    for(size_t i=g_frames.size();i-->0;) {
        if(g_frames[i].tid==tid && g_frames[i].stack+4==espAfter) {
            Frame f=g_frames[i];
            g_frames.erase(g_frames.begin()+static_cast<std::ptrdiff_t>(i));
            if(f.kind==H24) {
                try {if(Sync())CheckStuds();} catch(...) {}
            }
            return f.ret;
        }
    }
    return 0;
}

static bool PollSave() {
    if(!Sync())return false;
    CheckStuds();
    // The game records the slot before copying the loaded file into live memory.
    if(U32(0x00AD82CC)!=0)return false;
    std::vector<uint8_t> a(SAVE_SIZE),b(SAVE_SIZE);
    bool ok=false;
    for(int tries=0;tries<3 && !ok;++tries) {
        int slot=LoadedSlot();
        if(slot<0 || slot!=g_active)return false;
        if(!ReadMem(SAVE_BASE,a.data(),SAVE_SIZE) || !ReadMem(SAVE_BASE,b.data(),SAVE_SIZE))return false;
        ok=a==b && LoadedSlot()==slot && SaveRegistered();
    }
    if(!ok)return false;
    auto at=[&](uint32_t va)->uint8_t{return a[va-SAVE_BASE];};
    uint32_t artefacts=0,parcels=0,chars=0,extras=0;
    for(const auto& l:kLevels) {
        Set(l.achievement,at(l.address)==1?1:0);
        if(l.area!=22) {
            if(at(l.address+2)>=10)++artefacts;
            if(at(l.address+4)==1)++parcels;
        }
    }
    for(int c:kCharacters)if(at(0x009AD4AC+static_cast<uint32_t>(c))&0x02)++chars;
    for(uint32_t p=0x009AD398;p<=0x009AD39A;++p)if(at(p)==0xFF)++extras;
    Set(A20,artefacts);Set(A21,parcels);
    Set(A22,static_cast<uint32_t>(at(0x009AD3C4)|(at(0x009AD3C5)<<8)));
    Set(A23,chars);Set(A24,extras);
    if(at(0x009AD3CC) || at(0x009AD3CD))Set(A46,1);
    return true;
}

#include "lindy_json.h"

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
        if(kAch[a].cumulative)s.value[a]=std::max(s.value[a],Num(v));
        const Json* f=u?u->get(kAch[a].slug):nullptr;
        if(f && f->type==Json::Bool && f->boolean)s.unlocked[a]=true;
    }
    s.kisses|=Num(j->get("kisses_mask"))&7;
    Normalize(s);
}
static bool MergeJson(const std::string& text) {
    Parser p(text);Json root;
    p.p=(text.size()>=3 && static_cast<unsigned char>(text[0])==0xEF &&
         static_cast<unsigned char>(text[1])==0xBB && static_cast<unsigned char>(text[2])==0xBF)?3:0;
    if(!p.value(root))return false;
    p.ws();if(p.p!=text.size() || root.type!=Json::Object)return false;
    const Json* app=root.get("appid");
    if(!app || Num(app)!=32330)return false;
    const Json* slots=root.get("slots");
    if(!slots || slots->type!=Json::Object)return false;
    for(int i=0;i<SLOT_COUNT;++i)MergeSlot(g_slots[i],slots->get(std::to_string(i)));
    return true;
}
static std::string SlotJson(const Slot& s) {
    std::string o="{\"counters\":{";
    bool first=true;
    for(int a=0;a<A_COUNT;++a)if(kAch[a].cumulative) {
        if(!first)o+=",";
        first=false;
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
    o+="},\"kisses_mask\":"+std::to_string(s.kisses)+"}";
    return o;
}
static std::string Serialize(uint32_t pid,uint64_t updated,const char* status) {
    std::string o="{\"format\":\"legacyachievements-lindy-live-v1\",\"appid\":32330,\"bridge\":\"lindy_dinput8_bridge\",\"version\":1";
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
        if(yes){if(!first)o+=",";o+="\"";o+=kAch[a].slug;o+="\"";}
        if(yes)first=false;
    }
    o+="],\"slots\":{";
    for(int i=0;i<SLOT_COUNT;++i) {
        if(i)o+=",";
        o+="\""+std::to_string(i)+"\":"+SlotJson(g_slots[i]);
    }
    o+="},\"current\":";
    o+=g_active>=0?SlotJson(g_slots[g_active]):"null";
    auto b=[](bool v){return v?"true":"false";};
    o+=",\"transient\":{\"run_active\":";o+=b(g_run.active);
    o+=",\"run_eligible\":";o+=b(g_run.eligible);
    o+=",\"died\":";o+=b(g_run.died);
    o+=",\"invincible\":";o+=b(g_run.invincible);
    o+="},\"hooks\":{";
    for(int h=0;h<H_COUNT;++h) {
        if(h)o+=",";
        o+="\"";o+=kHookDefs[h].name;o+="\":\"";
        o+=g_hookStatus[h]?g_hookStatus[h]:"pending";o+="\"";
    }
    o+="}}\n";
    return o;
}
