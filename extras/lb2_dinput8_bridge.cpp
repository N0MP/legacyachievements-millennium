// LegacyAchievements 32-bit dinput8.dll proxy for LEGO Batman 2: DC Super Heroes (Steam 213330).
// Install as dinput8.dll beside LEGOBatman2.exe.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <unknwn.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <cstddef>
#include <string>
#include <vector>

static bool ReadMem(uint32_t addr,void* out,size_t n) {
 if(addr<0x10000||!out||n==0||addr>0xFFFFFFFFu-(n-1))return false;
 SIZE_T got=0;
 return ReadProcessMemory(GetCurrentProcess(),reinterpret_cast<const void*>(static_cast<uintptr_t>(addr)),out,n,&got)&&got==n;
}
static uint32_t ThreadId(){return GetCurrentThreadId();}
#include "lb2_core.h"
#include "lb2_state.h"

extern "C" {
__attribute__((used)) const char LegacyAchievementsMarker[]="LegacyAchievements:lb2_dinput8_bridge:v1";
void* Lb2Destinations[H_COUNT]={};
void Lb2Return();
}

static CRITICAL_SECTION g_stateLock,g_writeLock;
struct Lock {
 CRITICAL_SECTION* cs;
 explicit Lock(CRITICAL_SECTION* c):cs(c){EnterCriticalSection(cs);}
 ~Lock(){LeaveCriticalSection(cs);}
};
static std::wstring g_path,g_backup;
static bool g_canWrite=false;
static const char* g_status="starting";
static HANDLE g_namedMutex=nullptr;

extern "C" __attribute__((used,noinline)) void __cdecl Lb2Dispatch(Regs* r) {
 DWORD err=GetLastError();
 try {
  Lock lock(&g_stateLock);
  HandleHook(*r,static_cast<uint32_t>(reinterpret_cast<uintptr_t>(&Lb2Return)));
 } catch(...) {}
 r->id=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(Lb2Destinations[r->id]));
 SetLastError(err);
}
extern "C" __attribute__((used,noinline)) uint32_t __cdecl Lb2Pop(uint32_t after) {
 DWORD err=GetLastError();
 uint32_t ret=0;
 {
  Lock lock(&g_stateLock);
  ret=PopFrame(after);
 }
 SetLastError(err);
 return ret;
}

#define STUB(n) ".globl _Lb2Stub" #n "\n_Lb2Stub" #n ":\n pushl $" #n "\n jmp _Lb2Common\n"
asm(
 ".text\n"
 STUB(0) STUB(1) STUB(2) STUB(3) STUB(4) STUB(5) STUB(6) STUB(7) STUB(8) STUB(9)
 ".globl _Lb2Common\n_Lb2Common:\n"
 " pushfl\n pushal\n cld\n"
 " movl %esp,%ebx\n"
 " subl $528,%esp\n"
 " andl $-16,%esp\n"
 " fxsave (%esp)\n"
 " movl %esp,%esi\n"
 " subl $12,%esp\n"
 " pushl %ebx\n"
 " call _Lb2Dispatch\n"
 " movl %esi,%esp\n"
 " fxrstor (%esp)\n"
 " movl %ebx,%esp\n"
 " popal\n popfl\n"
 " ret\n"
 ".globl _Lb2Return\n_Lb2Return:\n"
 " leal -4(%esp),%esp\n"
 " pushfl\n pushal\n cld\n"
 " movl %esp,%ebx\n"
 " subl $528,%esp\n"
 " andl $-16,%esp\n"
 " fxsave (%esp)\n"
 " movl %esp,%esi\n"
 " leal 40(%ebx),%eax\n"
 " subl $12,%esp\n"
 " pushl %eax\n"
 " call _Lb2Pop\n"
 " movl %eax,36(%ebx)\n"
 " movl %esi,%esp\n"
 " fxrstor (%esp)\n"
 " movl %ebx,%esp\n"
 " popal\n popfl\n"
 " ret\n"
);
static_assert(H_COUNT==10,"Update assembly stubs");
static_assert(offsetof(Regs,id)==36,"Unexpected register layout");

extern "C" {
#define DECL(n) void Lb2Stub##n();
DECL(0) DECL(1) DECL(2) DECL(3) DECL(4) DECL(5) DECL(6) DECL(7) DECL(8) DECL(9)
}

// 0x00A88C04 -> thiscall 0x0087D400(victim, killer), callee cleans 8 bytes.
static uint32_t __attribute__((fastcall)) KillWrapper(void* self,void*,uint32_t victim,uint32_t killer) {
 DWORD err=GetLastError();
 try {Lock lock(&g_stateLock);OnKill(victim,killer);}catch(...){}
 SetLastError(err);
 typedef uint32_t (__attribute__((fastcall)) *Fn)(void*,void*,uint32_t,uint32_t);
 return reinterpret_cast<Fn>(Lb2Destinations[H_kill])(self,nullptr,victim,killer);
}
// Both finishing-move calls -> cdecl 0x00AD9360(attacker, victim, move, 1).
static __attribute__((noinline)) uint32_t __cdecl ComboWrapper(uint32_t attacker,uint32_t victim,uint32_t move,uint32_t flag) {
 uint32_t caller=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(__builtin_return_address(0)));
 typedef uint32_t (__cdecl *Fn)(uint32_t,uint32_t,uint32_t,uint32_t);
 uint32_t result=reinterpret_cast<Fn>(Lb2Destinations[H_combo1])(attacker,victim,move,flag);
 DWORD err=GetLastError();
 try {Lock lock(&g_stateLock);OnCombo(attacker,result,caller);}catch(...){}
 SetLastError(err);
 return result;
}
static void* Stub(int i) {
 static void* const stubs[H_COUNT]={
  reinterpret_cast<void*>(&Lb2Stub0),reinterpret_cast<void*>(&Lb2Stub1),
  reinterpret_cast<void*>(&Lb2Stub2),reinterpret_cast<void*>(&Lb2Stub3),
  reinterpret_cast<void*>(&Lb2Stub4),reinterpret_cast<void*>(&Lb2Stub5),
  reinterpret_cast<void*>(&Lb2Stub6),reinterpret_cast<void*>(&Lb2Stub7),
  reinterpret_cast<void*>(&Lb2Stub8),reinterpret_cast<void*>(&Lb2Stub9)
 };
 if(i==H_kill)return reinterpret_cast<void*>(&KillWrapper);
 if(i==H_combo1||i==H_combo2)return reinterpret_cast<void*>(&ComboWrapper);
 return stubs[i];
}

enum class ReadResult {Ok,Missing,Error};
static ReadResult ReadFileText(const std::wstring& path,std::string& out) {
    HANDLE f=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,
                         nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(f==INVALID_HANDLE_VALUE) {
        DWORD e=GetLastError();
        return e==ERROR_FILE_NOT_FOUND || e==ERROR_PATH_NOT_FOUND ? ReadResult::Missing:ReadResult::Error;
    }
    LARGE_INTEGER size={};
    bool ok=GetFileSizeEx(f,&size) && size.QuadPart>=0 && size.QuadPart<=4*1024*1024;
    if(ok) {
        out.resize(static_cast<size_t>(size.QuadPart));
        DWORD got=0;
        if(!out.empty())ok=ReadFile(f,&out[0],static_cast<DWORD>(out.size()),&got,nullptr) && got==out.size();
    }
    CloseHandle(f);
    return ok?ReadResult::Ok:ReadResult::Error;
}
static bool AtomicWrite(const std::wstring& path,const std::string& data) {
    std::wstring tmp=path+L"."+std::to_wstring(GetCurrentProcessId())+L".tmp";
    HANDLE f=CreateFileW(tmp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    if(f==INVALID_HANDLE_VALUE)return false;
    DWORD written=0;
    bool ok=WriteFile(f,data.data(),static_cast<DWORD>(data.size()),&written,nullptr) && written==data.size();
    if(ok)ok=FlushFileBuffers(f)!=0;
    CloseHandle(f);
    if(ok)ok=MoveFileExW(tmp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)!=0;
    if(!ok)DeleteFileW(tmp.c_str());
    return ok;
}
struct NamedLock {
    bool held=false;
    NamedLock() {
        if(g_namedMutex) {
            DWORD w=WaitForSingleObject(g_namedMutex,1000);
            held=w==WAIT_OBJECT_0 || w==WAIT_ABANDONED;
        }
    }
    ~NamedLock(){if(held)ReleaseMutex(g_namedMutex);}
};

static void LoadState() {
    wchar_t dir[MAX_PATH]={};
    DWORD n=GetEnvironmentVariableW(L"LOCALAPPDATA",dir,MAX_PATH);
    if(!n || n>=MAX_PATH-80)return;
    std::wstring folder=std::wstring(dir)+L"\\LegacyAchievements";
    CreateDirectoryW(folder.c_str(),nullptr);
    g_path=folder+L"\\lb2_live_state.json";
    g_backup=g_path+L".bak";
    g_namedMutex=CreateMutexW(nullptr,FALSE,L"Local\\LegacyAchievements_LB2_213330");

    for(int attempt=0;attempt<20;++attempt) {
        NamedLock nl;
        if(g_namedMutex && !nl.held){Sleep(50);continue;}
        std::string text;
        ReadResult rr=ReadFileText(g_path,text);
        if(rr==ReadResult::Error)continue;
        Lock lock(&g_stateLock);
        if(rr==ReadResult::Ok && MergeJson(text)) {
            AtomicWrite(g_backup,text);
            g_canWrite=true;return;
        }
        if(rr==ReadResult::Ok) {
            std::wstring corrupt=g_path+L".corrupt."+std::to_wstring(GetTickCount());
            if(!CopyFileW(g_path.c_str(),corrupt.c_str(),TRUE))return;
        }
        std::string backup;
        ReadResult br=ReadFileText(g_backup,backup);
        if(br==ReadResult::Error)continue;
        if(br==ReadResult::Ok)MergeJson(backup);
        g_canWrite=true;return;
    }
}

static uint64_t UnixMs() {
    FILETIME ft;GetSystemTimeAsFileTime(&ft);
    ULARGE_INTEGER u;u.LowPart=ft.dwLowDateTime;u.HighPart=ft.dwHighDateTime;
    return (u.QuadPart-116444736000000000ULL)/10000ULL;
}
static bool SaveState(bool force=false) {
    if(!g_canWrite)return false;
    Lock writer(&g_writeLock);
    {
        Lock lock(&g_stateLock);
        if(!force && !g_dirty)return true;
    }
    NamedLock nl;
    if(g_namedMutex && !nl.held)return false;
    std::string disk;
    ReadResult rr=ReadFileText(g_path,disk);
    if(rr==ReadResult::Error)return false;
    std::string out;
    {
        Lock lock(&g_stateLock);
        if(rr==ReadResult::Ok && !MergeJson(disk)) {
            // Preserve an externally corrupted file rather than silently destroying it.
            std::wstring corrupt=g_path+L".corrupt."+std::to_wstring(GetTickCount());
            if(!CopyFileW(g_path.c_str(),corrupt.c_str(),TRUE))return false;
        }
        out=Serialize(GetCurrentProcessId(),UnixMs(),g_status);
        g_dirty=false;
    }
    if(AtomicWrite(g_path,out))return true;
    Lock lock(&g_stateLock);
    g_dirty=true;
    return false;
}

static bool SupportedHeader() {
 if(reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr))!=0x00400000)return false;
 wchar_t path[MAX_PATH]={};
 DWORD n=GetModuleFileNameW(nullptr,path,MAX_PATH);
 if(!n||n>=MAX_PATH)return false;
 const wchar_t* name=std::wcsrchr(path,L'\\');
 name=name?name+1:path;
 if(_wcsicmp(name,L"LEGOBatman2.exe")!=0)return false;
 IMAGE_DOS_HEADER dos={};IMAGE_NT_HEADERS32 nt={};
 if(!ReadMem(0x00400000,&dos,sizeof(dos))||dos.e_magic!=IMAGE_DOS_SIGNATURE)return false;
 if(dos.e_lfanew<=0||dos.e_lfanew>0x1000)return false;
 if(!ReadMem(0x00400000+static_cast<uint32_t>(dos.e_lfanew),&nt,sizeof(nt)))return false;
 return nt.Signature==IMAGE_NT_SIGNATURE&&nt.FileHeader.Machine==IMAGE_FILE_MACHINE_I386&&
  nt.FileHeader.TimeDateStamp==0x4FBF8FC0&&nt.OptionalHeader.Magic==IMAGE_NT_OPTIONAL_HDR32_MAGIC&&
  nt.OptionalHeader.ImageBase==0x00400000&&nt.OptionalHeader.SizeOfImage==0x013C7000;
}
struct Pattern {std::vector<uint8_t> bytes,mask;};
static Pattern Parse(const char* s) {
 Pattern p;
 while(*s) {
  while(*s==' ')++s;
  if(!*s)break;
  if(s[0]=='?'){p.bytes.push_back(0);p.mask.push_back(0);}
  else {char b[3]={s[0],s[1],0};p.bytes.push_back(static_cast<uint8_t>(std::strtoul(b,nullptr,16)));p.mask.push_back(1);}
  s+=2;
 }
 return p;
}
static bool MatchAt(const uint8_t* b,const Pattern& p) {
 for(size_t i=0;i<p.bytes.size();++i)if(p.mask[i]&&b[i]!=p.bytes[i])return false;
 return true;
}
static bool MatchAddress(uint32_t a,const char* pattern) {
 Pattern p=Parse(pattern);
 std::vector<uint8_t> b(p.bytes.size());
 return !b.empty()&&ReadMem(a,b.data(),b.size())&&MatchAt(b.data(),p);
}
static bool HookMatches(int i) {
 const HookDef& h=kHookDefs[i];
 for(int d=0;d<h.ndeps;++d) {
  int s=h.deps[d];
  if(!g_sig[s]||!MatchAddress(kSigs[s].address,kSigs[s].pattern))return false;
 }
 uint8_t b[16]={};
 return h.stolen<=sizeof(b)&&ReadMem(h.address,b,h.stolen)&&std::memcmp(b,h.sig,h.stolen)==0;
}
static void Branch(uint8_t* at,uint8_t op,uint32_t from,uint32_t to) {
 at[0]=op;uint32_t rel=to-(from+5);std::memcpy(at+1,&rel,4);
}
static BOOL CALLBACK FindWindowProc(HWND w,LPARAM p) {
 DWORD pid=0;GetWindowThreadProcessId(w,&pid);
 if(pid==GetCurrentProcessId()&&IsWindowVisible(w)){*reinterpret_cast<bool*>(p)=true;return FALSE;}
 return TRUE;
}
static void ScanSignatures() {
 constexpr uint32_t start=0x00401000,size=0x0085389C;
 std::vector<uint8_t> text(size),readable(size,0);
 // Read page by page so an unreadable page does not hide the rest of the section.
 for(uint32_t o=0;o<size;) {
  uint32_t n=std::min<uint32_t>(4096,size-o);
  if(ReadMem(start+o,text.data()+o,n))std::memset(readable.data()+o,1,n);
  o+=n;
 }
 bool found[S_COUNT]={};
 for(int i=0;i<S_COUNT;++i) {
  const SigDef& s=kSigs[i];
  Pattern p=Parse(s.pattern);
  size_t n=p.bytes.size();
  int count=0;uint32_t where=0;
  for(size_t o=0;o+n<=size;++o) {
   if(text[o]!=p.bytes[0])continue;
   if(MatchAt(text.data()+o,p)&&readable[o]&&readable[o+n-1]) {
    ++count;where=start+static_cast<uint32_t>(o);
    if(count>1)break;
   }
  }
  found[i]=count==1&&where==s.address;
  if(found[i]&&s.global)found[i]=U32(where+static_cast<uint32_t>(s.offset))==s.global;
 }
 bool slots=true;
 for(const auto& s:kSlotSigs)slots=slots&&MatchAddress(s.address,s.pattern);
 Lock lock(&g_stateLock);
 for(int i=0;i<S_COUNT;++i)g_sig[i]=found[i];
 g_slotSig=slots;
}

static void InstallHooks() {
    uint8_t* tramp=static_cast<uint8_t*>(VirtualAlloc(nullptr,4096,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE));
    if(!tramp) {
        Lock l(&g_stateLock);
        for(int i=0;i<H_COUNT;++i)g_hookStatus[i]="allocation_failed";
        return;
    }
    bool candidate[H_COUNT]={};
    for(int i=0;i<H_COUNT;++i) {
        const HookDef& h=kHookDefs[i];
        candidate[i]=HookMatches(i);
        uint8_t* t=tramp+i*64;
        uint32_t ta=static_cast<uint32_t>(reinterpret_cast<uintptr_t>(t));
        if(h.call) {
            Lb2Destinations[i]=reinterpret_cast<void*>(static_cast<uintptr_t>(h.target));
        } else {
            std::memcpy(t,h.sig,h.stolen);
            if(h.call_offset>=0) {
                int o=h.call_offset;
                int32_t rel=0;std::memcpy(&rel,h.sig+o+1,4);
                uint32_t target=h.address+static_cast<uint32_t>(o)+5+static_cast<uint32_t>(rel);
                Branch(t+o,0xE8,ta+static_cast<uint32_t>(o),target);
            }
            Branch(t+h.stolen,0xE9,ta+h.stolen,h.address+h.stolen);
            Lb2Destinations[i]=t;
        }
    }
    DWORD old=0;
    if(!VirtualProtect(tramp,4096,PAGE_EXECUTE_READ,&old)) {
        VirtualFree(tramp,0,MEM_RELEASE);
        Lock l(&g_stateLock);
        for(int i=0;i<H_COUNT;++i)g_hookStatus[i]="protection_failed";
        return;
    }
    FlushInstructionCache(GetCurrentProcess(),tramp,4096);

    bool done[H_COUNT]={};
    const char* status[H_COUNT]={};
    for(int i=0;i<H_COUNT;++i)status[i]=candidate[i]?"install_failed":"signature_mismatch";

    for(int attempt=0;attempt<20;++attempt) {
        HANDLE threads[512]={};size_t count=0;bool safe=true;
        HANDLE snap=CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD,0);
        if(snap==INVALID_HANDLE_VALUE){Sleep(50);continue;}
        THREADENTRY32 te={};te.dwSize=sizeof(te);
        if(Thread32First(snap,&te)) {
            do {
                if(te.th32OwnerProcessID!=GetCurrentProcessId() || te.th32ThreadID==GetCurrentThreadId())continue;
                HANDLE th=OpenThread(THREAD_SUSPEND_RESUME|THREAD_GET_CONTEXT|THREAD_QUERY_INFORMATION,FALSE,te.th32ThreadID);
                if(!th){if(GetLastError()!=ERROR_INVALID_PARAMETER)safe=false;continue;}
                if(count==512){CloseHandle(th);safe=false;break;}
                if(SuspendThread(th)==static_cast<DWORD>(-1)) {
                    DWORD code=0;
                    if(!GetExitCodeThread(th,&code)||code==STILL_ACTIVE)safe=false;
                    CloseHandle(th);continue;
                }
                threads[count++]=th;
                CONTEXT ctx={};ctx.ContextFlags=CONTEXT_CONTROL;
                if(!GetThreadContext(th,&ctx))safe=false;
                else for(int i=0;i<H_COUNT;++i) {
                    const HookDef& h=kHookDefs[i];
                    if(candidate[i] && !done[i] && ctx.Eip>=h.address && ctx.Eip<h.address+h.stolen)safe=false;
                }
            }while(Thread32Next(snap,&te));
        } else safe=false;
        CloseHandle(snap);

        if(safe) {
            for(int i=0;i<H_COUNT;++i) {
                if(!candidate[i] || done[i])continue;
                const HookDef& h=kHookDefs[i];
                if(!HookMatches(i)){status[i]="signature_mismatch";done[i]=true;continue;}
                void* addr=reinterpret_cast<void*>(static_cast<uintptr_t>(h.address));
                DWORD protect=0;
                if(!VirtualProtect(addr,h.stolen,PAGE_EXECUTE_READWRITE,&protect)) {
                    status[i]="protection_failed";continue;
                }
                uint8_t patch[32];std::memset(patch,0x90,sizeof(patch));
                Branch(patch,h.call?0xE8:0xE9,h.address,static_cast<uint32_t>(reinterpret_cast<uintptr_t>(Stub(i))));
                std::memcpy(addr,patch,h.stolen);
                DWORD ignored=0;VirtualProtect(addr,h.stolen,protect,&ignored);
                FlushInstructionCache(GetCurrentProcess(),addr,h.stolen);
                status[i]="installed";done[i]=true;
            }
        }
        for(size_t i=0;i<count;++i){ResumeThread(threads[i]);CloseHandle(threads[i]);}
        bool remaining=false;
        for(int i=0;i<H_COUNT;++i)if(candidate[i]&&!done[i])remaining=true;
        if(!remaining)break;
        Sleep(50);
    }
    Lock l(&g_stateLock);
    int installed=0;
    for(int i=0;i<H_COUNT;++i) {
        g_hookStatus[i]=status[i];
        g_installed[i]=std::strcmp(status[i],"installed")==0;
        if(g_installed[i])++installed;
    }
    g_status=installed==H_COUNT?"ready":"partial";
    g_dirty=true;
    // Keep trampolines allocated for the lifetime of the pinned DLL.
}

// ---- dinput8 forwarding ----
static INIT_ONCE g_realOnce=INIT_ONCE_STATIC_INIT;
static HMODULE g_real=nullptr;
static BOOL CALLBACK LoadReal(PINIT_ONCE,PVOID,PVOID*) {
 // A 32-bit process is redirected by WOW64 from System32 to the 32-bit SysWOW64 DLL.
 g_real=LoadLibraryW(L"C:\\Windows\\System32\\dinput8.dll");
 return TRUE;
}
static FARPROC Real(const char* name) {
 InitOnceExecuteOnce(&g_realOnce,LoadReal,nullptr,nullptr);
 return g_real?GetProcAddress(g_real,name):nullptr;
}
template<typename T> static T Resolve(const char* name) {
 FARPROC p=Real(name);T f=nullptr;
 static_assert(sizeof(f)==sizeof(p),"Unexpected function pointer size");
 std::memcpy(&f,&p,sizeof(f));return f;
}
extern "C" HRESULT WINAPI Proxy_DirectInput8Create(HINSTANCE h,DWORD v,REFIID iid,LPVOID* out,LPUNKNOWN outer) {
 typedef HRESULT(WINAPI* Fn)(HINSTANCE,DWORD,REFIID,LPVOID*,LPUNKNOWN);
 Fn f=Resolve<Fn>("DirectInput8Create");
 return f?f(h,v,iid,out,outer):E_FAIL;
}
extern "C" HRESULT WINAPI Proxy_DllCanUnloadNow(){return S_FALSE;}
extern "C" HRESULT WINAPI Proxy_DllGetClassObject(REFCLSID c,REFIID i,LPVOID* out) {
 typedef HRESULT(WINAPI* Fn)(REFCLSID,REFIID,LPVOID*);
 Fn f=Resolve<Fn>("DllGetClassObject");
 return f?f(c,i,out):E_FAIL;
}
extern "C" HRESULT WINAPI Proxy_DllRegisterServer() {
 typedef HRESULT(WINAPI* Fn)();
 Fn f=Resolve<Fn>("DllRegisterServer");return f?f():E_FAIL;
}
extern "C" HRESULT WINAPI Proxy_DllUnregisterServer() {
 typedef HRESULT(WINAPI* Fn)();
 Fn f=Resolve<Fn>("DllUnregisterServer");return f?f():E_FAIL;
}
extern "C" const void* WINAPI Proxy_GetdfDIJoystick() {
 typedef const void*(WINAPI* Fn)();
 Fn f=Resolve<Fn>("GetdfDIJoystick");return f?f():nullptr;
}

static DWORD WINAPI Worker(void*) {
 InitOnceExecuteOnce(&g_realOnce,LoadReal,nullptr,nullptr);
 if(!SupportedHeader())return 0;
 try {
  LoadState();
  bool ready=false;
  // SteamStub decrypts the game code after the proxy DLL is loaded.
  for(int i=0;i<600;++i) {
   bool window=false;
   EnumWindows(FindWindowProc,reinterpret_cast<LPARAM>(&window));
   if(window&&MatchAddress(kSigs[S_save].address,kSigs[S_save].pattern)){ready=true;break;}
   Sleep(100);
  }
  if(!ready) {
   {Lock l(&g_stateLock);g_status="unsupported_or_not_ready";g_dirty=true;}
   SaveState(true);
   return 0;
  }
  HMODULE pinned=nullptr;
  if(!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS|GET_MODULE_HANDLE_EX_FLAG_PIN,
                        reinterpret_cast<LPCWSTR>(&Worker),&pinned))return 0;
  ScanSignatures();
  InstallHooks();
  DWORD lastWrite=GetTickCount();
  bool dumped=false;
  for(;;) {
   std::string dump;
   {
    Lock l(&g_stateLock);
    PollSave();
    if(!dumped&&!g_collectionDump.empty())dump=g_collectionDump;
   }
   if(!dump.empty()&&!g_path.empty()) {
    std::wstring path=g_path.substr(0,g_path.find_last_of(L'\\')+1)+L"lb2_collection_dump.json";
    dumped=AtomicWrite(path,"{\"appid\":213330,\"collection\":"+dump+"}\n");
   }
   DWORD now=GetTickCount();
   bool heartbeat=now-lastWrite>=5000;
   if(SaveState(heartbeat)&&heartbeat)lastWrite=now;
   Sleep(100);
  }
 } catch(...) {
  // Leave the game running; installed observational hooks remain valid.
 }
 return 0;
}

BOOL APIENTRY DllMain(HMODULE module,DWORD reason,LPVOID) {
 if(reason==DLL_PROCESS_ATTACH) {
  DisableThreadLibraryCalls(module);
  InitializeCriticalSection(&g_stateLock);
  InitializeCriticalSection(&g_writeLock);
  HANDLE t=CreateThread(nullptr,0,Worker,nullptr,0,nullptr);
  if(t)CloseHandle(t);
 }
 return TRUE;
}
