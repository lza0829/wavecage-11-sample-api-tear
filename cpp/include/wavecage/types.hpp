#pragma once
#include <cstddef>
#include <string>
#include <vector>

namespace wavecage {

enum class Boundary : int { FixedEnds = 0, FreeRight = 1 };

struct CaseSpec {
  std::string id;
  std::string title_zh;
  double length = 1.0;
  double wave_speed = 1.0;
  int interior_points = 64;
  double dt = 0.005;
  int steps = 80;
  Boundary boundary = Boundary::FixedEnds;
  std::string init_kind; // pluck | sine
  double amp = 0.1;
  double mode = 1.0;
  bool force_oob = false;       // deliberate out-of-range write for drills
  bool ignore_cfl_gate = false; // skip stability veto (bad path)
  double err_limit = 5e-3;
  double energy_drift_limit = 5e-2;
  double cfl_limit = 1.0;
};

struct GateResult {
  bool ok = false;
  double actual = 0.0;
  double limit = 0.0;
  std::string note_zh;
};

struct RunReport {
  std::string case_id;
  bool overall_ok = false;
  double dx = 0.0;
  double dt = 0.0;
  double cfl = 0.0;
  double energy0 = 0.0;
  double energy1 = 0.0;
  double energy_drift = 0.0;
  double max_abs_err = 0.0;
  double l2_err = 0.0;
  double elapsed_ms = 0.0;
  bool asan_build = false;
  bool oob_triggered = false;
  std::vector<double> final_u;
  GateResult gate_cfl;
  GateResult gate_energy;
  GateResult gate_error;
  GateResult gate_time;
  std::string summary_zh;
};

}  // namespace wavecage
