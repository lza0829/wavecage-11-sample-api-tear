#include "wavecage/cfl.hpp"

#include <cmath>

namespace wavecage {

double compute_cfl(double c, double dt, double dx) {
  if (dx <= 0.0) return 1e9;
  return std::abs(c * dt / dx);
}

GateResult check_cfl(double cfl, double limit, bool ignore_gate) {
  GateResult g;
  g.actual = cfl;
  g.limit = limit;
  if (ignore_gate) {
    g.ok = true;
    g.note_zh = "稳定比门被旁路（演练坏路径）";
    return g;
  }
  g.ok = cfl <= limit + 1e-12;
  g.note_zh = g.ok ? "稳定比未超门" : "稳定比超门，推进不可信";
  return g;
}

}  // namespace wavecage
