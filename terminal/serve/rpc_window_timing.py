"""Bounded RPC window timing snapshots. Pure duration math shared with the CLI."""
import math
from collections import Counter

def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def summarize(rows):
    if not rows:
        return {'calls': 0}
    result = {'calls': len(rows), 'rows': sum(r['rows'] for r in rows)}
    for key in ('roundtrip_ms', 'worker_execution_ms', 'worker_handler_ms',
                'residual_after_execution_ms', 'residual_after_handler_ms'):
        values = [r[key] for r in rows]
        result[key] = {'sum': sum(values), 'mean': sum(values) / len(values),
                       'p50': percentile(values, .5), 'p95': percentile(values, .95)}
    total = result['roundtrip_ms']['sum']
    result['residual_after_execution_pct_of_rpc'] = (
        100 * result['residual_after_execution_ms']['sum'] / total if total else None)
    result['residual_after_handler_pct_of_rpc'] = (
        100 * result['residual_after_handler_ms']['sum'] / total if total else None)
    result['negative_execution_residuals'] = sum(r['residual_after_execution_ms'] < 0 for r in rows)
    result['negative_handler_residuals'] = sum(r['residual_after_handler_ms'] < 0 for r in rows)
    return result



def pair_records(clients, workers):
    rows, excluded = [], Counter()
    for key in sorted(clients.keys() & workers.keys()):
        c, w = clients[key], workers[key]
        if not c['ok'] or not w['ok']:
            excluded['failed_pairs'] += 1
            continue
        if not w['execution_start_ns'] or not w['rows']:
            excluded['pairs_without_execution'] += 1
            continue
        rt = c['end_ns'] - c['start_ns']
        execution = w['execution_end_ns'] - w['execution_start_ns']
        handler = w['end_ns'] - w['start_ns']
        rows.append(dict(zip(('epoch', 'sequence', 'window', 'op'), key), rows=w['rows'],
                         roundtrip_ms=rt / 1e6, worker_execution_ms=execution / 1e6,
                         worker_handler_ms=handler / 1e6,
                         residual_after_execution_ms=(rt - execution) / 1e6,
                         residual_after_handler_ms=(rt - handler) / 1e6))
    return {'schema': 1,
            'scope': 'Matched verify/commit RPC calls only; not total decode time or network-only latency.',
            'clock_method': 'Subtract host-local durations, never absolute timestamps across hosts.',
            'diagnostics': {'client': {}, 'worker': {},
                            'unmatched_client': len(clients.keys() - workers.keys()),
                            'unmatched_worker': len(workers.keys() - clients.keys()), **excluded},
            'by_op': {op: summarize([r for r in rows if r['op'] == op]) for op in ('verify', 'commit')},
            'calls': rows}


def _index(samples, side):
    rows, invalid, conflicts = {}, 0, set()
    if not isinstance(samples, list):
        return rows, 1
    for record in samples[-64:]:
        try:
            if not isinstance(record, dict) or record.get('schema') != 1 or record.get('side') != side:
                raise ValueError()
            for k in ('epoch', 'sequence', 'window', 'rows', 'start_ns', 'end_ns',
                      'execution_start_ns', 'execution_end_ns'):
                if type(record.get(k)) is not int or record[k] < 0:
                    raise ValueError()
            if record.get('op') not in ('verify', 'commit') or type(record.get('ok')) is not bool:
                raise ValueError()
            if record['end_ns'] < record['start_ns']:
                raise ValueError()
            if side == 'worker' and (record['execution_start_ns'] or record['execution_end_ns']):
                if not record['start_ns'] <= record['execution_start_ns'] <= record['execution_end_ns'] <= record['end_ns']:
                    raise ValueError()
            key = (record['epoch'], record['sequence'], record['window'], record['op'])
            if key in rows and rows[key] != record:
                conflicts.add(key)
                raise ValueError()
            rows[key] = record
        except (ValueError, TypeError):
            invalid += 1
    for key in conflicts:
        rows.pop(key, None)
    return rows, invalid


def timing_view(info):
    """Only native engine snapshots enable this view; no file reads or network requests."""
    rpc = info.get('rpc_stage', {}) if isinstance(info, dict) else {}
    if not isinstance(rpc, dict):
        return {'enabled': False}
    client_info, worker_info = rpc.get('client', {}), rpc.get('worker', {})
    if not isinstance(client_info, dict) or not isinstance(worker_info, dict):
        return {'enabled': False}
    hardware = worker_info.get('hardware', {})
    if not isinstance(hardware, dict):
        return {'enabled': False}
    client = client_info.get('window_timing', {})
    worker = hardware.get('window_timing', {})
    if not isinstance(client, dict) or not isinstance(worker, dict):
        return {'enabled': False}
    if client.get('enabled') is not True or worker.get('enabled') is not True:
        return {'enabled': False}
    clients, cbad = _index(client.get('samples', []), 'client')
    workers, wbad = _index(worker.get('samples', []), 'worker')
    report = pair_records(clients, workers)
    report.update(enabled=True, reported_at=rpc.get('reported_at'), phase=rpc.get('phase'),
                  capacity_per_peer=64, refresh='request_boundaries',
                  total_records={'client': client.get('total_records', 0), 'worker': worker.get('total_records', 0)})
    report['diagnostics']['malformed_client'] = cbad
    report['diagnostics']['malformed_worker'] = wbad
    # Browsers cannot represent 64-bit epoch IDs precisely; matching already happened in Python.
    for row in report['calls']:
        row['epoch'] = str(row['epoch'])
    return report
