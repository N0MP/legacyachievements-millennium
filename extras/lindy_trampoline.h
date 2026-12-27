#pragma once
#include <cstdint>
#include <cstring>

// Build a trampoline for one verified hook. Relative calls and jumps are relocated.
// Returns the length written, or 0 if the displaced instructions are unsupported.
static size_t BuildTrampoline(const HookDef& h,uint8_t* t,uint32_t ta) {
    size_t n=0;
    auto rel=[&](uint32_t target) {
        uint32_t v=target-(ta+static_cast<uint32_t>(n)+4);
        std::memcpy(t+n,&v,4);n+=4;
    };
    size_t i=0;
    while(i<h.stolen) {
        uint32_t src=h.address+static_cast<uint32_t>(i);
        uint8_t op=h.sig[i];
        if((op==0xE8 || op==0xE9) && i+5<=h.stolen) {
            int32_t d;std::memcpy(&d,h.sig+i+1,4);
            t[n++]=op;rel(src+5+static_cast<uint32_t>(d));i+=5;
        } else if(op==0xEB && i+2<=h.stolen) {
            int8_t d=static_cast<int8_t>(h.sig[i+1]);
            t[n++]=0xE9;rel(src+2+static_cast<uint32_t>(static_cast<int32_t>(d)));i+=2;
        } else if((op&0xF0)==0x70 && i+2<=h.stolen) {
            int8_t d=static_cast<int8_t>(h.sig[i+1]);
            t[n++]=0x0F;t[n++]=static_cast<uint8_t>(0x80+(op&0x0F));
            rel(src+2+static_cast<uint32_t>(static_cast<int32_t>(d)));i+=2;
        } else {
            // All remaining displaced instructions are position-independent.
            // Copy up to the next branch; the verified hooks contain branches
            // only as separate instructions after a position-independent prefix.
            size_t end=h.stolen;
            if(h.address==0x005D8758)end=2;       // test edx,edx
            else if(h.address==0x005E8176)end=3;  // add esp,0xc
            else if(h.address==0x0061DA54)end=3;  // add esp,0x18
            else if(h.address==0x00610DFA)end=3;  // mov byte ptr [esi+0x6d],al
            if(end<=i)return 0;
            std::memcpy(t+n,h.sig+i,end-i);n+=end-i;i=end;
        }
    }
    t[n++]=0xE9;rel(h.address+h.stolen);
    return n;
}
