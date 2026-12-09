#pragma once
#include "wavecage/types.hpp"
#include <optional>
#include <vector>

namespace wavecage {

const std::vector<CaseSpec>& all_cases();
std::optional<CaseSpec> find_case(const std::string& id);

}  // namespace wavecage
