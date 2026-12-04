// An explicit C2 schedule uses integer log-scales and charges individual
// rescale/use sites. Legacy Mgmt canonicalizations can reorder those actions
// or merge rescales using a different scale interpretation. Preserve this
// bounded research model's transitions and provenance until backend lowering.
// C0/C1 and every unmarked upstream pipeline keep their original behavior.
static bool hasExplicitC2Schedule(Operation* op) {
  for (Operation* parent = op; parent; parent = parent->getParentOp()) {
    auto model = parent->getAttrOfType<StringAttr>("farkfhe.model");
    if (model && model.getValue() == "c2") return true;
  }
  return false;
}

