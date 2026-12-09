#include "wavecage/casebook.hpp"

namespace wavecage {

const std::vector<CaseSpec>& all_cases() {
  static const std::vector<CaseSpec> kCases = {
      {"pluck_safe", "轻拨安全弦", 1.0, 1.0, 64, 0.005, 80, Boundary::FixedEnds, "pluck", 0.1, 1.0, false, false, 8e-3, 8e-2, 1.0},
      {"sine_safe", "正弦安全弦", 1.0, 1.0, 80, 0.004, 100, Boundary::FixedEnds, "sine", 0.08, 1.0, false, false, 3e-3, 5e-2, 1.0},
      {"sine_mode2", "二阶正弦弦", 1.0, 1.0, 96, 0.003, 120, Boundary::FixedEnds, "sine", 0.06, 2.0, false, false, 4e-3, 6e-2, 1.0},
      {"long_slow", "长弦慢波", 2.0, 0.8, 120, 0.006, 100, Boundary::FixedEnds, "pluck", 0.12, 1.0, false, false, 1.2e-2, 1e-1, 1.0},
      {"free_right", "右端松弛弦", 1.0, 1.0, 64, 0.005, 60, Boundary::FreeRight, "pluck", 0.08, 1.0, false, false, 2e-2, 1.5e-1, 1.0},
      {"cfl_hot", "稳定比烫手", 1.0, 1.0, 40, 0.04, 40, Boundary::FixedEnds, "sine", 0.05, 1.0, false, false, 5e-3, 5e-2, 1.0},
      {"cfl_bypass", "稳定比旁路演练", 1.0, 1.0, 40, 0.04, 20, Boundary::FixedEnds, "sine", 0.05, 1.0, false, true, 5e-3, 5e-2, 1.0},
      {"oob_drill", "越界写演练", 1.0, 1.0, 32, 0.005, 10, Boundary::FixedEnds, "pluck", 0.05, 1.0, true, false, 5e-2, 2e-1, 1.0},
      {"fine_mesh", "细网格弦", 1.0, 1.0, 160, 0.002, 150, Boundary::FixedEnds, "sine", 0.05, 1.0, false, false, 2e-3, 4e-2, 1.0},
      {"short_burst", "短促拨弦", 0.8, 1.2, 48, 0.004, 50, Boundary::FixedEnds, "pluck", 0.09, 1.0, false, false, 1e-2, 9e-2, 1.0},
  };
  return kCases;
}

std::optional<CaseSpec> find_case(const std::string& id) {
  for (const auto& c : all_cases()) {
    if (c.id == id) return c;
  }
  return std::nullopt;
}

}  // namespace wavecage
