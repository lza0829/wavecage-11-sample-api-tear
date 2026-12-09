#include "wavecage/scheme.hpp"

#include <cmath>

namespace wavecage {

void leapfrog_step(Grid& g, double c, double dt) {
  const double r = c * dt / g.dx;
  const double r2 = r * r;
  for (int i = 1; i <= g.n; ++i) {
    const size_t k = static_cast<size_t>(i);
    g.u_next[k] = 2.0 * g.u[k] - g.u_prev[k] +
                  r2 * (g.u[k + 1] - 2.0 * g.u[k] + g.u[k - 1]);
  }
  g.u_prev.swap(g.u);
  g.u.swap(g.u_next);
  g.apply_boundary();
}

void init_pluck(Grid& g, double amp) {
  const double mid = 0.5 * g.length;
  for (int i = 1; i <= g.n; ++i) {
    const double x = i * g.dx;
    double v = 0.0;
    if (x <= mid) {
      v = amp * (x / mid);
    } else {
      v = amp * ((g.length - x) / mid);
    }
    g.u[static_cast<size_t>(i)] = v;
    g.u_prev[static_cast<size_t>(i)] = v; // start from rest: u(-dt)=u(0)
  }
  g.apply_boundary();
}

void init_sine(Grid& g, double amp, double mode) {
  const double pi = 3.14159265358979323846;
  for (int i = 1; i <= g.n; ++i) {
    const double x = i * g.dx;
    const double v = amp * std::sin(mode * pi * x / g.length);
    g.u[static_cast<size_t>(i)] = v;
    g.u_prev[static_cast<size_t>(i)] = v;
  }
  g.apply_boundary();
}

}  // namespace wavecage
