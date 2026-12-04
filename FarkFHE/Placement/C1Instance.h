#ifndef FARKFHE_PLACEMENT_C1INSTANCE_H_
#define FARKFHE_PLACEMENT_C1INSTANCE_H_
#include "C0Instance.h"
#include "BootstrapCostModel.h"

namespace farkfhe {
struct C1Instance {
  C0Instance base;
  BootstrapCostModel objective;
};
// FARKFHE_C1 1 / targetCount / (level cost)* / FARKFHE_C0 v1 graph.
C1Instance readC1Instance(std::istream &input);
} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_C1INSTANCE_H_
