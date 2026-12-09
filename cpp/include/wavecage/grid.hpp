#pragma once
#include "wavecage/types.hpp"

namespace wavecage {

struct Grid {
  int n = 0;           // interior points
  int n_total = 0;     // including ghosts/boundaries
  double length = 1.0;
  double dx = 0.0;
  Boundary boundary = Boundary::FixedEnds;
  std::vector<double> u;      // current
  std::vector<double> u_prev; // previous
  std::vector<double> u_next; // next

  void allocate(int interior, double len, Boundary bc);
  void apply_boundary();
  // Intentional OOB for drill; only called when CaseSpec.force_oob.
  void poison_oob_write();
};

}  // namespace wavecage
