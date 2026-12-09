#include "wavecage/grid.hpp"

namespace wavecage {

void Grid::allocate(int interior, double len, Boundary bc) {
  n = interior;
  length = len;
  boundary = bc;
  dx = length / static_cast<double>(n + 1);
  n_total = n + 2; // indices 0 and n+1 are boundaries
  u.assign(static_cast<size_t>(n_total), 0.0);
  u_prev.assign(static_cast<size_t>(n_total), 0.0);
  u_next.assign(static_cast<size_t>(n_total), 0.0);
}

void Grid::apply_boundary() {
  u[0] = 0.0;
  if (boundary == Boundary::FixedEnds) {
    u[static_cast<size_t>(n + 1)] = 0.0;
  } else {
    // Free right: mirror first interior into ghost
    u[static_cast<size_t>(n + 1)] = u[static_cast<size_t>(n)];
  }
  u_prev[0] = 0.0;
  if (boundary == Boundary::FixedEnds) {
    u_prev[static_cast<size_t>(n + 1)] = 0.0;
  } else {
    u_prev[static_cast<size_t>(n + 1)] = u_prev[static_cast<size_t>(n)];
  }
}

void Grid::poison_oob_write() {
  // Deliberate out-of-range write for memory-safety drills.
  volatile double* p = u.data();
  p[static_cast<size_t>(n_total + 8)] = 1.0;
}

}  // namespace wavecage
