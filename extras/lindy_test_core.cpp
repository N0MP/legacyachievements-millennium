#include <cassert>
#include <vector>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
static std::vector<uint8_t> mem(0x02000000);
static bool ReadMem(uint32_t a,void* out,size_t n) {
 if(a<0x10000 || static_cast<uint64_t>(a)+n>mem.size())return false;
 std::memcpy(out,mem.data()+a,n);return true;
}
static uint32_t ThreadId(){return 1;}
#include "lindy_core.h"
#include "lindy_trampoline.h"

template<class T> static void W(uint32_t a,T v){std::memcpy(mem.data()+a,&v,sizeof(v));}
constexpr uint32_t OBJ=0x01000000, SP=0x01100000, AREAS=0x01200000, WORLD=0x01300000, RET=0x12345678;
static uint32_t O(int i){return OBJ+static_cast<uint32_t>(i)*0x15B0;}
static void Ch(int i,int id,bool player=false,bool enemy=false) {
 std::memset(mem.data()+O(i),0,0x15B0);
 W<int16_t>(O(i)+0x150C,static_cast<int16_t>(id));
 W<uint32_t>(O(i)+0x1FC,(player?0x80:0)|(enemy?0x1001:0));
 W<uint32_t>(O(i)+0x1F8,enemy?1:0);
}
static Regs R(int h,uint32_t ret=0x00401000,uint32_t sp=SP) {
 Regs r{};r.id=static_cast<uint32_t>(h);W<uint32_t>(sp,ret);return r;
}
static void Fire(Regs r,uint32_t sp=SP){HandleHook(r,RET,sp);}
static uint32_t V(int a,int slot=0){return g_slots[slot].value[a];}
static bool Un(int a,int slot=0){return g_slots[slot].unlocked[a];}
static void Kill(int victim,uint32_t reason=2) {
 W<uint32_t>(SP-0x100+4,O(victim));W<uint32_t>(SP-0x100+8,reason);
 Fire(R(H1,0x401000,SP-0x100),SP-0x100);
}
static void Hit(int attacker,int target,uint32_t ret=0x401000) {
 W<uint32_t>(SP+4,O(attacker));W<uint32_t>(SP+8,O(target));
 Regs r=R(H2,ret);HandleHook(r,RET,SP);assert(r.stack[0]==RET);
}
static void EndHit(uint32_t ret=0x401000){assert(PopFrame(SP+4)==ret);}
static void Area(int a){W<int32_t>(AREA_ADDR,a);Regs r=R(H15);r.eax=static_cast<uint32_t>(a);Fire(r);}
static void Finish(int a){W<int16_t>(0x00AD251A,static_cast<int16_t>(a));Regs r=R(H14);r.ebp=static_cast<uint32_t>(a);Fire(r);}

int main(int argc,char** argv) {
 for(int i=0;i<H_COUNT;++i)g_installed[i]=true;
 W<uint32_t>(0x00AD835C,SAVE_BASE);W<uint32_t>(0x00ACC7AC,0x009ACEB4);
 W<uint32_t>(SLOT_ADDR,0);
 W<uint32_t>(0x00AADEE4,OBJ);W<uint32_t>(0x00AADEE0,16);
 W<uint32_t>(0x00AAE1F0,O(0));
 W<uint32_t>(0x0090D3D4,1);
 W<uint32_t>(0x00ACC794,AREAS);
 W<uint32_t>(0x00933E94,WORLD);
 W<uint32_t>(AREAS+7*0xAC+0x7C,0x40);
 Ch(0,0,true);Ch(1,86,false,true);Ch(2,87,false,true);Ch(3,20,false,true);
 Ch(4,142,true);Ch(5,13,true);

 // Starting mid-level makes the current run ineligible.
 W<int32_t>(AREA_ADDR,1);Sync();Finish(1);assert(!Un(A41));

 // Removal reasons and already-dead victims do not count.
 Hit(0,1);Kill(1,4);Kill(1,5);Kill(1,3);assert(V(A33)==0);
 Kill(1,2);assert(V(A33)==1 && V(A35)==1);
 W<uint8_t>(O(1)+0x257,2);Kill(1,2);assert(V(A33)==1);W<uint8_t>(O(1)+0x257,0);
 EndHit();
 // Delayed attribution.
 Regs r=R(H3);r.esi=O(2);r.eax=O(0);Fire(r);W<uint32_t>(O(2)+0x154C,O(0));
 Kill(2);assert(V(A34)==1);
 // A reused attacker object with a different character is not attributed.
 r=R(H3);r.esi=O(2);r.eax=O(0);Fire(r);
 W<int16_t>(O(0)+0x150C,3);Kill(2);assert(V(A34)==1);W<int16_t>(O(0)+0x150C,0);
 // Character-specific kills.
 Hit(4,0);Kill(0);EndHit();assert(Un(A43));
 Hit(0,5);Kill(5);EndHit();assert(Un(A44));
 Hit(5,0);Kill(0);EndHit();assert(Un(A45));
 W<uint32_t>(0x0090D3D4,0);Hit(0,3);Kill(3);EndHit();assert(V(A35)==2);W<uint32_t>(0x0090D3D4,1);

 // No-death run, including completion after the game has changed areas.
 Area(2);Kill(0,4);Kill(0,5);assert(!g_run.died);
 Area(2);assert(g_run.eligible);
 Area(3);Finish(2);assert(Un(A41));
 assert(g_run.active && g_run.area==3);
 g_slots[0].unlocked[A41]=false;g_slots[0].value[A41]=0;
 Kill(0,3);Finish(3);assert(!Un(A41));
 Area(4);W<uint8_t>(0x0090A4FC,1);PollSave();W<uint8_t>(0x0090A4FC,0);Finish(4);assert(!Un(A41));
 Area(7);Finish(7);assert(!Un(A41));
 Area(5);Finish(5);assert(Un(A41));

 // Whip, disarm, and kisses.
 r=R(H4);r.esi=O(0);Fire(r);assert(V(A36)==1);
 for(int h:{H5,H6,H7}){r=R(h);r.edi=O(0);Fire(r);}assert(V(A37)==3);
 r=R(H8);r.edx=1;r.esi=O(0);r.edi=O(3);
 W<uint32_t>(SP+0x20,0x0060C300);Fire(r);assert(V(A38)==0);
 W<uint32_t>(SP+0x20,0x005E5C31);Fire(r);assert(V(A38)==1);
 W<uint32_t>(0x00AD08D4,0x01400000);W<int16_t>(0x01400000,0xEF);
 for(int id:{3,4,5}){Ch(6,id);r=R(H9);r.edi=O(0);r.ebx=O(6);Fire(r);}
 assert(Un(A49));

 // Head smash captures the target before the hit clears it.
 Hit(0,3,0x005D9EB8);EndHit(0x005D9EB8);
 W<uint32_t>(O(0)+0x994,0);r=R(H10);r.edi=O(0);Fire(r);assert(V(A50)==1);
 W<uint32_t>(O(0)+0x994,O(3));r=R(H11);r.edi=O(0);Fire(r);assert(V(A50)==2);

 // Explosions.
 W<uint32_t>(0x00ACC290,0);Fire(R(H12));
 for(int i=0;i<4;++i){Ch(8+i,20,false,true);}
 for(int i=0;i<4;++i){r=R(H13);r.esi=EXPLOSION_BASE;r.edi=O(8+i);r.ebx=O(0);Fire(r);Fire(r);}
 assert(V(A42)==4 && !Un(A42));
 r=R(H13);r.esi=EXPLOSION_BASE;r.edi=O(3);r.ebx=O(0);Fire(r);assert(Un(A42));
 W<uint32_t>(SP+4,O(0));r=R(H23,0x005DB627);HandleHook(r,RET,SP);
 r=R(H20,0x401000,SP-0x100);r.esi=0x01500000;Fire(r,SP-0x100);
 EndHit(0x005DB627);
 r=R(H20);r.esi=0x01500000;Fire(r);
 assert(V(A27)==1 && V(A39)==2);

 // Other actions.
 Fire(R(H16));assert(V(A26)==1);
 r=R(H17);r.edi=O(0);r.edx=0x01500000;
 W<uint16_t>(0x01500072,0);Fire(r);W<uint16_t>(0x01500072,1);Fire(r);
 assert(V(A29)==1 && V(A31)==1);
 r=R(H18);r.esi=0x01500000;r.eax=2;
 W<uint8_t>(0x0150006D,0);Fire(r);W<uint8_t>(0x0150006D,2);Fire(r);assert(V(A40)==1);
 W<uint32_t>(0x01500100,0x01500200);
 r=R(H19);r.esi=O(0);r.edi=0x01500100;
 std::strcpy(reinterpret_cast<char*>(mem.data()+0x01500200),"Thuggee");Fire(r);
 std::strcpy(reinterpret_cast<char*>(mem.data()+0x01500200),"German");Fire(r);
 assert(V(A25)==1 && V(A32)==1);
 r=R(H21);r.edi=O(0);Fire(r);assert(V(A28)==1);

 // Customizer.
 W<uint32_t>(0x00909C80,0x01600000);W<uint32_t>(0x00909C84,0x01600100);
 std::strcpy(reinterpret_cast<char*>(mem.data()+0x01600014),"Stranger 1");
 std::strcpy(reinterpret_cast<char*>(mem.data()+0x01600114),"Stranger 1");
 W<uint8_t>(0x01600000,1);Fire(R(H22));assert(!Un(A47));
 std::strcpy(reinterpret_cast<char*>(mem.data()+0x01600014),"Henry");Fire(R(H22));assert(Un(A47));

 // Ancient City.
 W<uint32_t>(0x009C3BF8,AREAS+23*0xAC);W<uint8_t>(AREAS+23*0xAC+0x80,23);
 W<uint32_t>(0x009956DC,1000000);PollSave();assert(!Un(A48));
 Area(23);W<uint32_t>(WORLD+0x130,AREAS+23*0xAC);
 r=R(H24,0x0048A20E);HandleHook(r,RET,SP);assert(r.stack[0]==RET);
 assert(PopFrame(SP+4)==0x0048A20E);assert(Un(A48));
 W<uint32_t>(WORLD+0x130,0);

 // Museum and separate save slots.
 W<uint16_t>(0x009AD3CC,1);PollSave();assert(Un(A46));
 W<uint16_t>(0x009AD3CC,0);
 W<uint32_t>(SLOT_ADDR,1);Fire(R(H16));assert(V(A26,1)==1 && V(A26,0)==1);
 std::string saved=Serialize(1,2,"ready");
 for(auto& s:g_slots)s=Slot{};
 assert(MergeJson(saved));assert(V(A26,0)==1 && V(A26,1)==1 && Un(A49) && Un(A46));

 // Reference saves supplied as raw live payloads.
 for(int i=1;i<argc;++i) {
   std::ifstream f(argv[i],std::ios::binary);
   f.read(reinterpret_cast<char*>(mem.data()+SAVE_BASE),SAVE_SIZE);
   W<uint32_t>(SLOT_ADDR,2);g_slots[2]=Slot{};
   assert(PollSave());
   int n=0;for(int a=0;a<24;++a)n+=g_slots[2].unlocked[a]?1:0;
   std::cout<<argv[i]<<": "<<n<<"/24\n";
 }

 // Emit trampolines for disassembly.
 std::ofstream out("/tmp/lindy_trampolines.txt");
 for(int i=0;i<H_COUNT;++i) {
   uint8_t t[64]={};uint32_t ta=0x10000000+static_cast<uint32_t>(i)*64;
   size_t n=BuildTrampoline(kHookDefs[i],t,ta);assert(n>0 && n<=64);
   out<<kHookDefs[i].name<<" "<<ta<<" ";
   for(size_t j=0;j<n;++j){const char* hex="0123456789abcdef";out<<hex[t[j]>>4]<<hex[t[j]&15];}
   out<<"\n";
 }
 std::cout<<"core tests passed\n";
}
