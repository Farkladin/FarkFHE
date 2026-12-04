#include "C0Instance.h"

#include <istream>
#include <limits>
#include <ostream>
#include <stdexcept>
#include <string>

namespace farkfhe {
namespace {
std::int64_t readInteger(std::istream &input, std::int64_t lower, std::int64_t upper) {
  std::int64_t value;
  if (!(input >> value) || value < lower || value > upper)
    throw std::invalid_argument("invalid or missing C0 integer");
  return value;
}
} // namespace

C0Instance readC0Instance(std::istream &input) {
  std::string magic;
  if (!(input >> magic) || magic != "FARKFHE_C0")
    throw std::invalid_argument("expected FARKFHE_C0 transport header");
  readInteger(input, 1, 1);
  constexpr auto max = std::numeric_limits<std::int32_t>::max();
  LevelParameters parameters;
  parameters.resetLevel = static_cast<std::int32_t>(readInteger(input, 0, max));
  parameters.bootstrapInputMin = static_cast<std::int32_t>(readInteger(input, 0, max));
  parameters.sinkOutputMin = static_cast<std::int32_t>(readInteger(input, 0, max));
  const auto count = static_cast<std::size_t>(readInteger(input, 0, noNode - 1));
  std::vector<NodeSpec> specs;
  specs.reserve(count);
  for (std::size_t id = 0; id < count; ++id) {
    NodeSpec node;
    node.consume = static_cast<std::int32_t>(readInteger(input, 0, max));
    node.bootstrapEligible = readInteger(input, 0, 1) != 0;
    const auto fresh = readInteger(input, -1, max);
    if (fresh != -1)
      node.freshInputLevel = static_cast<std::int32_t>(fresh);
    const auto predCount =
        static_cast<std::size_t>(readInteger(input, 0, static_cast<std::int64_t>(count)));
    for (std::size_t pred = 0; pred < predCount; ++pred)
      node.predecessors.push_back(
          static_cast<NodeId>(readInteger(input, 0, static_cast<std::int64_t>(count - 1))));
    specs.push_back(std::move(node));
  }
  std::string trailing;
  if (input >> trailing)
    throw std::invalid_argument("unexpected trailing C0 transport tokens");
  return {PlacementGraph(std::move(specs)), parameters};
}

void writeC0Instance(std::ostream &output, const C0Instance &instance) {
  instance.parameters.validate();
  output << "FARKFHE_C0 1\n"
         << instance.parameters.resetLevel << ' ' << instance.parameters.bootstrapInputMin << ' '
         << instance.parameters.sinkOutputMin << ' ' << instance.graph.size() << '\n';
  for (NodeId id = 0; id < instance.graph.size(); ++id) {
    const auto &node = instance.graph.node(id);
    output << node.consume << ' ' << (node.bootstrapEligible ? 1 : 0) << ' '
           << node.freshInputLevel.value_or(-1) << ' ' << node.predecessors.size();
    for (NodeId pred : node.predecessors)
      output << ' ' << pred;
    output << '\n';
  }
}

} // namespace farkfhe
