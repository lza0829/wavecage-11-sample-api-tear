#include "wavecage/casebook.hpp"
#include "wavecage/runner.hpp"

#include <cstdlib>
#include <iostream>
#include <string>

#ifdef WAVECAGE_ASAN_BUILD
static constexpr bool kAsanBuild = true;
#else
static constexpr bool kAsanBuild = false;
#endif

static void print_kv(const wavecage::RunReport& r, const wavecage::CaseSpec& c) {
  std::cout << "工况编号=" << r.case_id << "\n";
  std::cout << "工况标题=" << c.title_zh << "\n";
  std::cout << "总通过=" << (r.overall_ok ? "是" : "否") << "\n";
  std::cout << "空间步=" << r.dx << "\n";
  std::cout << "时间步=" << r.dt << "\n";
  std::cout << "稳定比=" << r.cfl << "\n";
  std::cout << "稳定比通过=" << (r.gate_cfl.ok ? "是" : "否") << "\n";
  std::cout << "初能量=" << r.energy0 << "\n";
  std::cout << "末能量=" << r.energy1 << "\n";
  std::cout << "能量漂移=" << r.energy_drift << "\n";
  std::cout << "能量通过=" << (r.gate_energy.ok ? "是" : "否") << "\n";
  std::cout << "最大对照误差=" << r.max_abs_err << "\n";
  std::cout << "二范对照误差=" << r.l2_err << "\n";
  std::cout << "对照通过=" << (r.gate_error.ok ? "是" : "否") << "\n";
  std::cout << "耗时毫秒=" << r.elapsed_ms << "\n";
  std::cout << "耗时通过=" << (r.gate_time.ok ? "是" : "否") << "\n";
  std::cout << "净化编译=" << (r.asan_build ? "是" : "否") << "\n";
  std::cout << "越界写=" << (r.oob_triggered ? "是" : "否") << "\n";
  std::cout << "格点数=" << r.final_u.size() << "\n";
  std::cout << "摘要=" << r.summary_zh << "\n";
  std::cout << "位移表=";
  for (size_t i = 0; i < r.final_u.size(); ++i) {
    if (i) std::cout << ",";
    std::cout << r.final_u[i];
  }
  std::cout << "\n";
}

int main(int argc, char** argv) {
  std::string case_id = "pluck_safe";
  std::string format = "kv";
  double time_limit = 15000.0;
  for (int i = 1; i < argc; ++i) {
    const std::string a = argv[i];
    if (a == "--case" && i + 1 < argc) case_id = argv[++i];
    else if (a == "--format" && i + 1 < argc) format = argv[++i];
    else if (a == "--time-limit-ms" && i + 1 < argc) time_limit = std::atof(argv[++i]);
    else if (a == "--list") {
      for (const auto& c : wavecage::all_cases()) {
        std::cout << c.id << "\t" << c.title_zh << "\n";
      }
      return 0;
    }
  }

  auto opt = wavecage::find_case(case_id);
  if (!opt) {
    std::cerr << "未知工况: " << case_id << "\n";
    return 2;
  }
  auto rep = wavecage::run_case(*opt, time_limit, kAsanBuild);
  if (format == "kv") print_kv(rep, *opt);
  return rep.overall_ok ? 0 : 1;
}
