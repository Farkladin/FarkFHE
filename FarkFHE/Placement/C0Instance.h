#ifndef FARKFHE_PLACEMENT_C0INSTANCE_H_
#define FARKFHE_PLACEMENT_C0INSTANCE_H_
#include "LevelEvaluator.h"
#include <iosfwd>

namespace farkfhe {

struct C0Instance {
  PlacementGraph graph;
  LevelParameters parameters;
};

// Versioned, whitespace-delimited transport for the JSON/Python adapter.
// FARKFHE_C0 1 / reset minimum sinkMinimum nodeCount /
// one row per node: consume eligible freshInput(-1 if absent) predCount preds...
// Rejects trailing tokens, invalid ranges and graphs. Throws invalid_argument.
C0Instance readC0Instance(std::istream &input);
void writeC0Instance(std::ostream &output, const C0Instance &instance);

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_C0INSTANCE_H_
