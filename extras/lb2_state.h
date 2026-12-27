#pragma once
#include "lb2_json.h"

static uint32_t Num(const Json* j) {
 if(!j||j->type!=Json::Number||!(j->num>=0))return 0;
 if(j->num>=4294967295.0)return UINT32_MAX;
 return static_cast<uint32_t>(j->num);
}
static bool MergeJson(const std::string& text) {
 Parser p(text);Json root;
 p.p=(text.size()>=3&&static_cast<unsigned char>(text[0])==0xEF&&
      static_cast<unsigned char>(text[1])==0xBB&&static_cast<unsigned char>(text[2])==0xBF)?3:0;
 if(!p.value(root))return false;
 p.ws();
 if(p.p!=text.size()||root.type!=Json::Object)return false;
 const Json* app=root.get("appid");
 if(!app||Num(app)!=213330)return false;
 const Json* slots=root.get("slots");
 if(!slots||slots->type!=Json::Object)return false;
 for(int i=0;i<SLOT_COUNT;++i) {
  const Json* j=slots->get(std::to_string(i));
  if(!j||j->type!=Json::Object)continue;
  Slot& s=g_slots[i];
  const Json* progress=j->get("progress");
  const Json* unlocked=j->get("unlocked");
  for(int a=0;a<A_COUNT;++a) {
   uint32_t v=Num(progress?progress->get(kAch[a].slug):nullptr);
   if(a>=A_TEST)s.value[a]=std::max(s.value[a],v);
   else if(g_active!=i)s.value[a]=v;
   const Json* f=unlocked?unlocked->get(kAch[a].slug):nullptr;
   if(f&&f->type==Json::Bool&&f->boolean)s.unlocked[a]=true;
  }
  const Json* studs=j->get("studs");
  if(!s.studs&&studs&&studs->type==Json::String) {
   char* end=nullptr;
   unsigned long long v=std::strtoull(studs->str.c_str(),&end,10);
   if(end&&!*end)s.studs=static_cast<uint64_t>(v);
  }
 }
 return true;
}
static std::string SlotJson(const Slot& s) {
 std::string o="{\"progress\":{";
 for(int a=0;a<A_COUNT;++a) {
  if(a)o+=",";
  o+=Quote(kAch[a].slug)+":"+std::to_string(s.value[a]);
 }
 o+="},\"unlocked\":{";
 for(int a=0;a<A_COUNT;++a) {
  if(a)o+=",";
  o+=Quote(kAch[a].slug)+":"+(s.unlocked[a]?"true":"false");
 }
 o+="},\"studs\":"+Quote(std::to_string(s.studs))+"}";
 return o;
}
static std::string Serialize(uint32_t pid,uint64_t updated,const char* status) {
 std::string o="{\"format\":\"legacyachievements-lb2-live-v1\",\"appid\":213330,\"bridge\":\"lb2_dinput8_bridge\",\"version\":1";
 o+=",\"pid\":"+std::to_string(pid)+",\"updated_at\":"+std::to_string(updated);
 o+=",\"status\":"+Quote(status);
 o+=",\"save_loaded\":";o+=g_active>=0?"true":"false";
 o+=",\"slot\":"+std::to_string(g_active)+",\"area\":"+std::to_string(g_area);
 o+=",\"unlocked\":[";
 bool first=true;
 for(int a=0;a<A_COUNT;++a) {
  bool yes=false;
  for(const auto& s:g_slots)yes=yes||s.unlocked[a];
  if(yes){if(!first)o+=",";o+=Quote(kAch[a].slug);first=false;}
 }
 o+="],\"slots\":{";
 for(int i=0;i<SLOT_COUNT;++i) {
  if(i)o+=",";
  o+=Quote(std::to_string(i))+":"+SlotJson(g_slots[i]);
 }
 o+="},\"current\":";
 o+=g_active>=0?SlotJson(g_slots[g_active]):"null";
 o+=",\"hooks\":{";
 for(int h=0;h<H_COUNT;++h) {
  if(h)o+=",";
  o+=Quote(kHookDefs[h].name)+":"+Quote(g_hookStatus[h]?g_hookStatus[h]:"pending");
 }
 o+="},\"signatures\":{";
 for(int i=0;i<S_COUNT;++i) {
  if(i)o+=",";
  o+=Quote(kSigs[i].name)+":"+(g_sig[i]?"true":"false");
 }
 o+="}}\n";
 return o;
}
