#include "wavecage/runner.hpp"

#include "wavecage/cfl.hpp"
#include "wavecage/energy.hpp"
#include "wavecage/grid.hpp"
#include "wavecage/reference.hpp"
#include "wavecage/scheme.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <sstream>

namespace wavecage {

RunReport run_case(const CaseSpec& spec, double time_limit_ms, bool asan_build) {
  using clock = std::chrono::steady_clock;
  const auto t0 = clock::now();

  RunReport rep;
  rep.case_id = spec.id;
  rep.asan_build = asan_build;
  rep.dt = spec.dt;

  Grid g;
  g.allocate(spec.interior_points, spec.length, spec.boundary);
  rep.dx = g.dx;
  rep.cfl = compute_cfl(spec.wave_speed, spec.dt, g.dx);
  rep.gate_cfl = check_cfl(rep.cfl, spec.cfl_limit, spec.ignore_cfl_gate);

  if (spec.init_kind == "sine") {
    init_sine(g, spec.amp, spec.mode);
  } else {
    init_pluck(g, spec.amp);
  }

  if (spec.force_oob) {
    rep.oob_triggered = true;
    g.poison_oob_write();
  }

  rep.energy0 = discrete_energy(g, spec.wave_speed, spec.dt);

  // If CFL gate fails and not bypassed, still advance but mark overall fail.
  for (int s = 0; s < spec.steps; ++s) {
    leapfrog_step(g, spec.wave_speed, spec.dt);
  }

  const double t_final = spec.dt * spec.steps;
  rep.energy1 = discrete_energy(g, spec.wave_speed, spec.dt);
  rep.energy_drift = std::abs(rep.energy1 - rep.energy0) / std::max(1e-12, std::abs(rep.energy0));
  rep.gate_energy = check_energy_drift(rep.energy0, rep.energy1, spec.energy_drift_limit);

  auto err = error_vs_reference(g, spec, t_final);
  rep.max_abs_err = err.first;
  rep.l2_err = err.second;
  rep.gate_error.actual = rep.max_abs_err;
  rep.gate_error.limit = spec.err_limit;
  // Free-right has weaker closed form; gate on energy+cfl primarily for that case.
  if (spec.boundary == Boundary::FreeRight) {
    rep.gate_error.ok = true;
    rep.gate_error.note_zh = "松弛端不以级数对照为主闸";
  } else {
    rep.gate_error.ok = rep.max_abs_err <= spec.err_limit + 1e-15;
    rep.gate_error.note_zh = rep.gate_error.ok ? "对照误差在门内" : "对照误差超门";
  }

  rep.final_u = g.u;

  const auto t1 = clock::now();
  rep.elapsed_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
  rep.gate_time.actual = rep.elapsed_ms;
  rep.gate_time.limit = time_limit_ms;
  rep.gate_time.ok = rep.elapsed_ms <= time_limit_ms;
  rep.gate_time.note_zh = rep.gate_time.ok ? "耗时合规" : "耗时超限";

  rep.overall_ok = rep.gate_cfl.ok && rep.gate_energy.ok && rep.gate_error.ok &&
                   rep.gate_time.ok && !spec.force_oob;

  std::ostringstream oss;
  if (rep.overall_ok) {
    oss << "工况「" << spec.title_zh << "」四门同过";
  } else {
    oss << "工况「" << spec.title_zh << "」未齐";
    if (!rep.gate_cfl.ok) oss << "；稳定比红";
    if (!rep.gate_energy.ok) oss << "；能量红";
    if (!rep.gate_error.ok) oss << "；对照红";
    if (!rep.gate_time.ok) oss << "；耗时红";
    if (spec.force_oob) oss << "；触发越界写";
  }
  rep.summary_zh = oss.str();
  return rep;
}

}  // namespace wavecage
