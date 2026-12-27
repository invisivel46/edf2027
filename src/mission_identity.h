// Identify the retail mission folder from an opened game file path.
#pragma once

#include <string>
#include <string_view>

namespace edf {

inline bool MissionSeparator(char c) { return c == '/' || c == '\\'; }
inline char MissionUpper(char c) { return c >= 'a' && c <= 'z' ? char(c - 'a' + 'A') : c; }

inline int ParseMissionLabel(std::string_view label) {
  if (label.size() != 4 || MissionUpper(label[0]) != 'M') return 0;
  int id = 0;
  for (size_t i = 1; i < 4; ++i) {
    if (label[i] < '0' || label[i] > '9') return 0;
    id = id * 10 + (label[i] - '0');
  }
  return id;
}

inline int MissionFromPath(std::string_view path) {
  for (size_t i = 0; i + 13 <= path.size(); ++i) {
    if (i && !MissionSeparator(path[i - 1])) continue;
    constexpr std::string_view segment = "MISSION";
    bool match = true;
    for (size_t n = 0; n < segment.size(); ++n) {
      if (MissionUpper(path[i + n]) != segment[n]) { match = false; break; }
    }
    if (!match || !MissionSeparator(path[i + segment.size()])) continue;
    const size_t label = i + segment.size() + 1;
    if (label + 4 >= path.size() || !MissionSeparator(path[label + 4])) continue;
    if (const int id = ParseMissionLabel(path.substr(label, 4)); id) return id;
  }
  return 0;
}

inline std::string MissionLabel(int id) {
  if (id < 1 || id > 999) return "unknown";
  return std::string{'M', char('0' + id / 100), char('0' + (id / 10) % 10), char('0' + id % 10)};
}

}  // namespace edf
