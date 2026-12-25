// 10.INIX-773: a C++ dependency built by the cc crate (as openh264-sys2 is). It includes libc++ headers, so it compiles only when the
// wrapper's clang++ uses the SDK's libc++ (an LLVM install's own include/c++/v1 has no __config_site for Apple targets).
#include <algorithm>
#include <cstdint>
#include <map>
#include <sstream>
#include <string>
#include <vector>

extern "C" uint64_t probe_cxx_words(const char *s, uint64_t *distinct)
{
    std::istringstream in(s);
    std::vector<std::string> words;
    for (std::string w; in >> w;) words.push_back(w);
    std::map<std::string, int> seen;
    for (const auto &w : words) seen[w]++;
    *distinct = seen.size();
    return std::count_if(words.begin(), words.end(), [](const std::string &w) { return !w.empty(); });
}
