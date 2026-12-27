#pragma once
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
