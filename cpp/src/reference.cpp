#include "wavecage/reference.hpp"

#include <algorithm>
#include <cmath>

namespace wavecage {

namespace {
constexpr double kPi = 3.14159265358979323846;

double ref_at(const CaseSpec& spec, double x, double t) {
  if (spec.init_kind == "sine") {
    const double k = spec.mode * kPi / spec.length;
    const double omega = spec.wave_speed * k;
    return spec.amp * std::sin(k * x) * std::cos(omega * t);
  }
  // Pluck tent at mid: classic sine series
  double sum = 0.0;
  const int terms = 60;
  const double L = spec.length;
  const double c = spec.wave_speed;
  const double h = spec.amp;
  for (int n = 1; n <= terms; ++n) {
    const double kn = n * kPi / L;
    const double omega = c * kn;
    const double bn = (8.0 * h) / (n * n * kPi * kPi) * std::sin(0.5 * n * kPi);
    sum += bn * std::sin(kn * x) * std::cos(omega * t);
  }
  return sum;
}
}  // namespace

void fill_reference(const CaseSpec& spec, double t, std::vector<double>& out) {
  const int n = spec.interior_points;
  const double dx = spec.length / static_cast<double>(n + 1);
  out.assign(static_cast<size_t>(n + 2), 0.0);
  for (int i = 1; i <= n; ++i) {
    out[static_cast<size_t>(i)] = ref_at(spec, i * dx, t);
  }
}

std::pair<double, double> error_vs_reference(const Grid& g, const CaseSpec& spec, double t) {
  double max_abs = 0.0;
  double l2 = 0.0;
  for (int i = 1; i <= g.n; ++i) {
    const double x = i * g.dx;
    const double ref = ref_at(spec, x, t);
    const double e = g.u[static_cast<size_t>(i)] - ref;
    max_abs = std::max(max_abs, std::abs(e));
    l2 += e * e * g.dx;
  }
  return {max_abs, std::sqrt(l2)};
}

}  // namespace wavecage
