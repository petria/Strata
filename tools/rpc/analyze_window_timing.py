#!/usr/bin/env python3
"""Join opt-in decode RPC timing logs; durations never subtract clocks across hosts."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "terminal"))
from serve.rpc_window_timing import pair_records  # noqa: E402

MARKER = 'STRATA_RPC_TIMING '


def load_records(paths, side):
    records, conflicts, counts = {}, set(), Counter()
    for path in paths:
        with Path(path).open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                if MARKER not in line:
                    continue
                try:
                    r = json.loads(line.split(MARKER, 1)[1])
                    if r.get('schema') != 1 or r.get('side') != side or r.get('op') not in ('verify', 'commit'):
                        raise ValueError('unsupported record')
                    for name in ('epoch', 'sequence', 'window', 'start_ns', 'end_ns', 'rows',
                                 'execution_start_ns', 'execution_end_ns'):
                        if type(r.get(name)) is not int or r[name] < 0:
                            raise ValueError('invalid integer field')
                    if type(r.get('ok')) is not bool or r['end_ns'] < r['start_ns']:
                        raise ValueError('invalid duration or status')
                    if side == 'worker':
                        a, b = r['execution_start_ns'], r['execution_end_ns']
                        if (a or b) and not r['start_ns'] <= a <= b <= r['end_ns']:
                            raise ValueError('execution span outside handler')
                    key = (r['epoch'], r['sequence'], r['window'], r['op'])
                except (ValueError, TypeError, AttributeError):
                    counts['malformed_records'] += 1
                    continue
                if key in records:
                    if records[key] == r:
                        counts['duplicate_records'] += 1
                    else:
                        conflicts.add(key)
                else:
                    records[key] = r
    counts['conflicting_keys'] = len(conflicts)
    for key in conflicts:
        del records[key]
    return records, dict(counts)



def analyze(coordinator, worker):
    clients, cdiag = load_records(coordinator, 'client')
    workers, wdiag = load_records(worker, 'worker')
    report = pair_records(clients, workers)
    report['diagnostics'].update(client=cdiag, worker=wdiag)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--coordinator', type=Path, action='append', required=True, help='Coordinator stderr/engine log; repeat for rotations')
    parser.add_argument('--worker', type=Path, action='append', required=True, help='Worker stderr/engine log; repeat for rotations')
    parser.add_argument('--json-out', type=Path)
    parser.add_argument('--csv-out', type=Path)
    args = parser.parse_args()
    report = analyze(args.coordinator, args.worker)
    if args.json_out:
        args.json_out.write_text(json.dumps(report, indent=2) + '\n')
    if args.csv_out:
        fields = ['epoch', 'sequence', 'window', 'op', 'rows', 'roundtrip_ms', 'worker_execution_ms',
                  'worker_handler_ms', 'residual_after_execution_ms', 'residual_after_handler_ms']
        with args.csv_out.open('w', newline='') as out:
            writer = csv.DictWriter(out, fieldnames=fields)
            writer.writeheader()
            writer.writerows(report['calls'])
    print(report['scope'])
    print('Operation   Calls    RTT mean ms    Worker exec ms    Residual ms    Residual p95 ms')
    for op, data in report['by_op'].items():
        if not data['calls']:
            print(f'{op:<10}      0')
            continue
        print(f"{op:<10} {data['calls']:6d} {data['roundtrip_ms']['mean']:14.4f} "
              f"{data['worker_execution_ms']['mean']:17.4f} "
              f"{data['residual_after_execution_ms']['mean']:14.4f} "
              f"{data['residual_after_execution_ms']['p95']:18.4f}")
    print('Diagnostics:', json.dumps(report['diagnostics'], sort_keys=True))
    print('Residual includes wire/TLS, copies, serialization, scheduling and unmeasured worker overhead. '
          'Worker execution already includes internal GPU/CPU synchronization and copies. '
          'Negative residuals are retained and flagged; investigate them before interpreting percentages.')
    return 0 if report['calls'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
