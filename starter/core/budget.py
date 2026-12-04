"""Pure rolling budget arithmetic; incomplete history never claims full coverage."""
from datetime import datetime, timezone
import math


def epoch(value):
    if isinstance(value, datetime):
        if value.tzinfo is None: raise ValueError('Budget timestamps require a timezone')
        return value.timestamp()
    if type(value) in (int, float):
        if not math.isfinite(value): raise ValueError('Invalid timestamp')
        return float(value)
    return epoch(datetime.fromisoformat(value.replace('Z', '+00:00')))


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def calculate(minutes, *, objective, window_days, asof, method='occurrences'):
    if not 0 < objective < 1 or not math.isfinite(window_days) or window_days <= 0:
        raise ValueError('Invalid objective or rolling window')
    if method not in ('occurrences', 'timeslices'): raise ValueError('Invalid budgeting method')
    end = epoch(asof)
    start = end - window_days * 86400
    covered, seen, eligible, errors, slices, bad_slices = [], set(), 0, 0, 0, 0
    for row in minutes:
        stamp = epoch(row['timestamp'])
        if stamp in seen: raise ValueError('Duplicate budget minute')
        seen.add(stamp)
        coverage = row.get('coverage_seconds', 60)
        if not 0 <= coverage <= 60: raise ValueError('Invalid minute coverage')
        total, failed = row.get('eligible'), row.get('errors')
        if total is None or failed is None or coverage == 0: continue
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (total, failed)) or failed > total:
            raise ValueError('Invalid eligible/error counts')
        left = epoch(row.get('coverage_start', stamp))
        right = left + coverage
        # Counts cannot be prorated across a boundary without request timestamps.
        if left < start or right > end: continue
        if right > left:
            covered.append((left, right))
            eligible += total
            errors += failed
            if total > 0 and coverage == 60:
                slices += 1
                bad_slices += failed / total > 1 - objective + 1e-12
    missing, cursor = [], start
    for left, right in sorted(covered):
        if left < cursor - 1e-6: raise ValueError('Overlapping budget intervals')
        if left > cursor: missing.append({'start': iso(cursor), 'end': iso(left), 'seconds': left - cursor})
        cursor = max(cursor, right)
    if cursor < end: missing.append({'start': iso(cursor), 'end': iso(end), 'seconds': end - cursor})
    missing_seconds = sum(gap['seconds'] for gap in missing)
    denominator, consumed = (eligible, errors) if method == 'occurrences' else (slices, bad_slices)
    permitted = denominator * (1 - objective)
    return {'objective': objective, 'window_days': window_days, 'method': method,
            'window_start': iso(start), 'window_end': iso(end), 'asof': iso(end),
            'observed_eligible': eligible, 'observed_errors': errors,
            'permitted': permitted, 'consumed': consumed, 'remaining': permitted - consumed,
            'error_rate': errors / eligible if eligible else None,
            'observed_coverage_seconds': end - start - missing_seconds,
            'complete_window': missing_seconds < 1e-6,
            'missing_coverage_seconds': missing_seconds, 'missing_coverage': missing,
            'no_data': not covered, 'scope': 'rolling window' if missing_seconds < 1e-6 else 'observed portion of rolling window'}
