"""Preserve the complete graph if an optional upstream compression stage fails."""
import copy


def guarded_desquash(graph, transform):
    # This heuristic stage is not needed for arithmetic correctness. Retain its
    # untouched input rather than using a partially rewritten graph on failure.
    before = copy.deepcopy(graph)
    try:
        transform(graph)
        return graph, {'status': 'completed', 'fallback': False}
    except KeyError as error:
        return before, {'status': 'upstream_keyerror_optional_stage_skipped',
                        'fallback': True, 'diagnostic': str(error),
                        'scope': 'addition_squash retained; only failing bypass desquash skipped; core optimizer unchanged'}
