"""Clock-independent RPC timing subtraction, input integrity and opt-in C++ logging."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('window_timing', ROOT / 'tools/rpc/analyze_window_timing.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def record(side, start, end, *, sequence=1, op='verify', ok=True):
    return dict(schema=1, side=side, epoch=18446744073709551601, sequence=sequence,
                window=8, op=op, ok=ok, start_ns=start, end_ns=end, rows=3,
                execution_start_ns=start + 1_000_000 if side == 'worker' else 0,
                execution_end_ns=end - 1_000_000 if side == 'worker' else 0)


class WindowTimingTests(unittest.TestCase):
    def report(self, clients, workers):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, rows in [('client', clients), ('worker', workers)]:
                p = Path(tmp) / name
                p.write_text('noise\n' + ''.join('journal prefix ' + module.MARKER + json.dumps(r) + '\n' for r in rows))
                paths.append(p)
            return module.analyze([paths[0]], [paths[1]])

    def test_clock_offsets_do_not_affect_subtraction(self):
        r = self.report([record('client', 100_000_000, 110_000_000)],
                        [record('worker', 9_000_000_000, 9_008_000_000)])
        row = r['calls'][0]
        self.assertEqual(row['roundtrip_ms'], 10)
        self.assertEqual(row['worker_execution_ms'], 6)
        self.assertEqual(row['residual_after_execution_ms'], 4)
        self.assertEqual(row['residual_after_handler_ms'], 2)
        self.assertEqual(r['by_op']['verify']['residual_after_execution_pct_of_rpc'], 40)

    def test_duplicates_conflicts_failures_and_unmatched(self):
        a = record('client', 100, 20_000_100)
        b = record('worker', 500, 10_000_500)
        report = self.report([a, a, record('client', 100, 20_000_100, sequence=2, ok=False),
                              record('client', 100, 20_000_100, sequence=3)],
                             [b, record('worker', 500, 10_000_500, sequence=2)])
        self.assertEqual(len(report['calls']), 1)
        self.assertEqual(report['diagnostics']['client']['duplicate_records'], 1)
        self.assertEqual(report['diagnostics']['failed_pairs'], 1)
        self.assertEqual(report['diagnostics']['unmatched_client'], 1)
        conflict = self.report([a, dict(a, end_ns=a['end_ns']+1)], [b])
        self.assertFalse(conflict['calls'])
        self.assertEqual(conflict['diagnostics']['client']['conflicting_keys'], 1)

    def test_negative_residual_not_clamped_and_commit_separate(self):
        r = self.report([record('client', 100, 2_000_100, op='commit')],
                        [record('worker', 500, 10_000_500, op='commit')])
        self.assertEqual(r['calls'][0]['residual_after_execution_ms'], -6)
        self.assertEqual(r['by_op']['commit']['negative_execution_residuals'], 1)
        self.assertEqual(r['by_op']['verify']['calls'], 0)

    def test_invalid_worker_span_is_excluded(self):
        w = record('worker', 500, 10_000_500)
        w['execution_end_ns'] = w['end_ns'] + 1
        r = self.report([record('client', 100, 20_000_100)], [w])
        self.assertFalse(r['calls'])
        self.assertEqual(r['diagnostics']['worker']['malformed_records'], 1)

    def test_cpp_opt_in_and_record_identity(self):
        with tempfile.TemporaryDirectory(prefix='strata-window-timing-') as tmp:
            source = Path(tmp) / 'fixture.cpp'
            exe = Path(tmp) / 'fixture'
            source.write_text('''#include "strata/rpc/window_timing.hpp"
#include <iostream>
int main(int argc, char**) {
  if (argc > 1) {
    strata::rpc::WindowTimingHistory history;
    strata::rpc::Message m; m.op = strata::rpc::Op::verify;
    for (unsigned i = 0; i < 70; ++i) { m.sequence = i; history.record("worker",m,true,100,200,1,110,190); }
    std::cout << history.json(); return 0;
  }
  strata::rpc::Message m;
  m.op = strata::rpc::Op::verify; m.epoch = 123; m.sequence = 9; m.window = 4;
  { strata::rpc::ClientWindowTiming timing(m); timing.received(); timing.success(); }
  m.op = strata::rpc::Op::ping;
  { strata::rpc::ClientWindowTiming timing(m); timing.received(); timing.success(); }
}
''')
            subprocess.run(['g++', '-std=c++20', '-Wall', '-Wextra', '-Werror',
                            '-I'+str(ROOT / 'engine/include'), str(source), '-o', str(exe)], check=True)
            for enabled in ('0', '1'):
                result = subprocess.run([str(exe)], env={**os.environ, 'STRATA_RPC_WINDOW_TIMING': enabled},
                                        capture_output=True, text=True, check=True)
                if enabled == '0':
                    self.assertEqual(result.stderr, '')
                else:
                    lines = result.stderr.splitlines()
                    self.assertEqual(len(lines), 1)
                    r = json.loads(lines[0].split(module.MARKER)[1])
                    self.assertEqual((r['epoch'],r['sequence'],r['window'],r['op']), (123,9,4,'verify'))
                    self.assertTrue(r['ok'])
                    self.assertGreaterEqual(r['end_ns'],r['start_ns'])
            for enabled in ('0', '1'):
                history = subprocess.run([str(exe), 'history'],
                    env={**os.environ, 'STRATA_RPC_WINDOW_TIMING': enabled},
                    capture_output=True, text=True, check=True)
                view = json.loads(history.stdout)
                if enabled == '0':
                    self.assertFalse(view['enabled'])
                    self.assertEqual(history.stderr, '')
                else:
                    self.assertEqual(len(view['samples']), 64)
                    self.assertEqual(view['total_records'], 70)
                    self.assertEqual(view['samples'][0]['sequence'], 6)
                    self.assertLess(len(history.stdout), 30000)



if __name__ == '__main__':
    unittest.main()
