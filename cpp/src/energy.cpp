#include "wavecage/energy.hpp"

#include <cmath>

namespace wavecage {

double discrete_energy(const Grid& g, double c, double dt) {
  // Simple discrete energy: kinetic ~ ((u-u_prev)/dt)^2 + potential ~ (c/dx * Δu)^2
  double ke = 0.0;
  double pe = 0.0;
  for (int i = 1; i <= g.n; ++i) {
    const size_t k = static_cast<size_t>(i);
    const double vel = (g.u[k] - g.u_prev[k]) / dt;
    ke += 0.5 * vel * vel * g.dx;
  }
  for (int i = 0; i <= g.n; ++i) {
    const size_t k = static_cast<size_t>(i);
    const double du = (g.u[k + 1] - g.u[k]) / g.dx;
    pe += 0.5 * c * c * du * du * g.dx;
  }
  return ke + pe;
}

GateResult check_energy_drift(double e0, double e1, double limit) {
  GateResult g;
  const double denom = std::max(1e-12, std::abs(e0));
  g.actual = std::abs(e1 - e0) / denom;
  g.limit = limit;
  g.ok = g.actual <= limit + 1e-15;
  g.note_zh = g.ok ? "能量漂移在门内" : "能量漂移超门";
  return g;
}

}  // namespace wavecage
