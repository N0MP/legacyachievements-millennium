#include "tru_live_core.h"
#include <cstdio>
#include <vector>

int main(int argc, char** argv) {
    if (argc > 1 && std::strcmp(argv[1], "--scan") == 0) {
        unsigned char data[] = {1, 2, 3, 4, 1, 2, 3};
        unsigned char pat[] = {1, 2, 3};
        size_t first = 99;
        if (tru::CountMatches(data, 4, pat, 3, &first) != 1 || first != 0) return 2;
        if (tru::CountMatches(data, sizeof(data), pat, 3) != 2) return 3;
        pat[0] = 9;
        if (tru::CountMatches(data, sizeof(data), pat, 3) != 0) return 4;
        return 0;
    }
    for (int i = 1; i < argc; ++i) {
        FILE* f = std::fopen(argv[i], "rb");
        if (!f) return 5;
        tru::Snapshot s{};
        bool ok = std::fread(&s, 1, sizeof(s), f) == sizeof(s);
        std::fclose(f);
        if (!ok) return 6;
        tru::State st{};
        if (!tru::DecodeSnapshot(s, st)) std::puts("invalid");
        else std::printf("%u %u %u %u\n", st.unlocked, st.treasures, st.relics, unsigned(st.hardest));
    }
    return 0;
}
