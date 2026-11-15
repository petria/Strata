"""Feature gating and bounded RPC timing snapshots exposed by the server."""
import copy
import unittest
from serve.rpc_window_timing import timing_view


def snapshot():
    def record(side, start, end):
        return dict(schema=1, side=side, epoch=18446744073709551601, sequence=1,
                    window=1, op='verify', ok=True, start_ns=start, end_ns=end, rows=3,
                    execution_start_ns=start+1_000_000 if side=='worker' else 0,
                    execution_end_ns=end-1_000_000 if side=='worker' else 0)
    return {'rpc_stage': {'phase':'end','reported_at':1000,
        'client': {'window_timing': {'enabled':True,'samples':[record('client',100,10_000_100)]}},
        'worker': {'hardware': {'window_timing': {'enabled':True,'samples':[record('worker',9_000_000_000,9_008_000_000)]}}}}}


class TimingViewTests(unittest.TestCase):
    def test_disabled_and_partially_enabled_do_not_expose_tab(self):
        self.assertFalse(timing_view({})['enabled'])
        s=snapshot();s['rpc_stage']['worker']['hardware']['window_timing']['enabled']=False
        self.assertFalse(timing_view(s)['enabled'])
        self.assertFalse(timing_view({'rpc_stage':{'client':None,'worker':[]}})['enabled'])

    def test_matches_uint64_before_serializing_browser_safe_ids(self):
        result=timing_view(snapshot())
        self.assertTrue(result['enabled'])
        self.assertEqual(result['calls'][0]['epoch'],'18446744073709551601')
        self.assertEqual(result['calls'][0]['residual_after_execution_ms'],4)
        self.assertEqual(result['refresh'],'request_boundaries')
        self.assertEqual(result['by_op']['verify']['calls'],1)

    def test_enabled_but_no_samples_is_a_valid_empty_state(self):
        s=snapshot()
        s['rpc_stage']['client']['window_timing']['samples']=[]
        result=timing_view(s)
        self.assertTrue(result['enabled'])
        self.assertEqual(result['by_op']['verify']['calls'],0)
        self.assertEqual(result['diagnostics']['unmatched_worker'],1)

    def test_server_api_projects_samples_from_engine_snapshot(self):
        from pathlib import Path
        from serve.frontend import ChatTemplate
        from serve.server import ByteTokenizer,MockEngine,Service
        tok=ByteTokenizer();engine=MockEngine(tok,'Hello.',max_context=4096)
        engine.info=snapshot()
        svc=Service(engine,tok,ChatTemplate(Path(__file__).parent/'chat_template.jinja'))
        m=svc.metrics()
        self.assertTrue(m['rpc_timings']['enabled'])
        self.assertEqual(m['rpc_timings']['by_op']['verify']['worker_execution_ms']['mean'],6)
        engine.info={}
        self.assertEqual(svc.metrics()['rpc_timings'],{'enabled':False})

    def test_snapshot_is_bounded_and_does_not_modify_native_records(self):
        s=snapshot();original=copy.deepcopy(s)
        c=s['rpc_stage']['client']['window_timing']['samples'][0]
        s['rpc_stage']['client']['window_timing']['samples']=[dict(c,sequence=i) for i in range(1000)]
        result=timing_view(s)
        self.assertEqual(result['diagnostics']['unmatched_client'],64)
        self.assertEqual(original['rpc_stage']['client']['window_timing']['samples'][0]['epoch'], c['epoch'])


if __name__=='__main__':unittest.main()
