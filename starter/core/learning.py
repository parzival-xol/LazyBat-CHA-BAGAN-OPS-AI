"""Pure review/calibration functions; operator feedback never authorizes a side effect."""
from copy import deepcopy


def calibration(predictions, truth=None):
    """Truth is explicitly supplied by an evaluator, never inferred from fixtures."""
    result = dict(status='unmeasured', attribution_precision=None, correct_abstention_rate=None,
                  evidence_path_validity=None, labeled_predictions=0, predictions=len(predictions),
                  attribution_count=0, abstention_count=0, evidence_path_count=0,
                  provenance='Caller-supplied labels; not an organizer accuracy benchmark')
    if not truth:
        return result
    correct = abstentions = correct_abstentions = attributed = valid = paths = labeled = 0
    for prediction in predictions:
        label = truth.get(prediction.get('id'))
        if label is None:
            continue
        labeled += 1
        abstained = prediction.get('abstained', prediction.get('attribution') is None)
        if label.get('should_abstain'):
            abstentions += 1
            correct_abstentions += bool(abstained)
        if not abstained and ('attribution' in label or label.get('should_abstain')):
            claimed=prediction['attribution']
            expected=label.get('attribution',[])
            claims=set(claimed if isinstance(claimed,list) else [claimed])
            causes=set(expected if isinstance(expected,list) else [expected])
            attributed += len(claims)
            correct += len(claims & causes)
        if 'valid_evidence_paths' in label:
            for path in prediction.get('evidence_paths', []):
                paths += 1
                valid += path in label['valid_evidence_paths']
    result.update(status='measured' if labeled else 'unmeasured', labeled_predictions=labeled,
                  attribution_precision=correct / attributed if attributed else None,
                  correct_abstention_rate=correct_abstentions / abstentions if abstentions else None,
                  evidence_path_validity=valid / paths if paths else None,
                  attribution_count=attributed, abstention_count=abstentions, evidence_path_count=paths,
                  correct_claims=correct, correct_abstentions=correct_abstentions, valid_paths=valid)
    return result


def apply_corrections(report, corrections):
    result = deepcopy(report)
    if not corrections:
        return result
    if any(not isinstance(c, dict) or not isinstance(c.get('correction'), str) or not c['correction'].strip()
           for c in corrections):
        raise ValueError('Corrections must contain nonempty operator correction text.')
    if report.get('executed') or report.get('state') in ('RESOLVED', 'CLOSED'):
        raise ValueError('Apply prior corrections only before a remediation is executed.')
    result.update(operator_corrections=deepcopy(corrections), state='NEEDS_REVIEW', approval_required=True,
                  learning=dict(changed_decision=True, prior_state=report.get('state'),
                                next_decision='operator_review', correction_count=len(corrections),
                                reason='A prior operator correction requires evidence review before any remediation.'))
    result.pop('approval', None)
    return result


def correction_suggestion(report, correction):
    """Review suggestion only; no invented cause or replacement configuration."""
    reviewed = apply_corrections(report, [correction])
    return dict(mechanism=report.get('mechanism', 'unknown'), correction=correction['correction'],
                requires_review=True, next_decision=reviewed['learning']['next_decision'])


def post_incident_review(report, history=None):
    timeline = [dict(kind=e.get('kind', e.get('event', 'unknown')), at=e.get('at'),
                     details=deepcopy(e.get('details', {})))
                for e in (history if history is not None else report.get('audit_trail', report.get('history', [])))]
    recovery = report.get('recovery', {})
    verification = report.get('git_verification') or report.get('verification', {})
    verified = bool(report.get('recovery_verified') or recovery.get('verified') or verification.get('verified')
                    or verification.get('passed') or (report.get('git_saga',{}).get('status')=='VERIFIED'
                    and all(verification.get(k) for k in ('cause_removed','symptom_resolved','hold_satisfied'))))
    if report.get('verification_invalidated'):verified=False
    return dict(report_id=report.get('report_id'), state=report.get('state'), timeline=timeline,
                cause=deepcopy(report.get('attribution')), mechanism=report.get('mechanism'),
                actions=deepcopy(report.get('actions', [])), executed=bool(report.get('executed')),
                verified_recovery=verified, recovery=deepcopy(verification or recovery),
                corrections=deepcopy(report.get('operator_corrections', [])),
                limitations=([] if verified else ['Recovery has not been verified.']) +
                            ([] if timeline else ['No recorded event timeline was supplied.']))
