# Measuring decode RPC overhead

`STRATA_RPC_WINDOW_TIMING=1` enables a small JSON timing record on engine stderr
for each VERIFY and COMMIT RPC. Set it in the **native engine environment on
both hosts**; the default is off. It is independent of `STRATA_RPC_PROFILE`.
No wire format, CUDA kernel, GPU synchronization or UI change is required, and
both TCP and native RDMA use the same instrumentation. Normal single-host
inference produces no records.

## What is measured

- Coordinator: the elapsed time from just before the RPC send to just after the
  reply is received and its envelope checked, matching the existing
  `roundtrip_ms` scope (apart from a few timing-instruction nanoseconds).
  Parsing/copying the application reply after receive is outside this span.
- Worker execution: timestamps immediately around `Verifier::run` for VERIFY,
  and around `commit` plus `wait_commit` for COMMIT. The prefix verifier waits
  for its CUDA streams before returning its handoff. This is **completed host
  elapsed execution**, including CPU expert work, synchronization, any internal
  copies and existing verifier profiling. It is not GPU-kernel-only time.
- Worker handler: time from after a complete request was received, before
  dispatch, through reply construction, immediately before sending. This
  includes execution, result serialization, tap gathering if used, and any
  maintenance/checkpoint work in that handler. Request receive and reply send
  are outside this span.

Records include epoch, sequence, window, operation, status and worker row count.
There are no prompt bodies, token IDs, model paths or credentials. These keys
join the exact same RPC on both hosts. Every span uses the local steady clock;
only durations are subtracted, so NTP/PTP clock synchronization is unnecessary.

The analyzer calculates:

```text
residual_after_execution = coordinator round trip - worker execution
residual_after_handler   = coordinator round trip - worker handler
```

The first is the email's proposed estimate: it includes wire/TLS, copies outside
`Verifier::run`, serialization, scheduling and unmeasured worker housekeeping.
The second removes more worker housekeeping, but still includes transport
processing and copies at both ends. Neither is pure wire latency. Worker
internal copies are already included in the execution interval that is removed.
The results are separated into VERIFY and COMMIT; their percentages refer to
**RPC wait time**, not total decode time including the coordinator's tail layers
and MTP drafting. Rows describe verified inputs or committed inputs, not a
reliable count of emitted output tokens. Do not divide these timings by a
historical output-token rate or mix different runs to derive a network fraction.

## Enable and collect

For a direct native launch, set `STRATA_RPC_WINDOW_TIMING=1` in each engine's
process environment before starting it. For a server run config, add
`"STRATA_RPC_WINDOW_TIMING": "1"` to its `env` object on **both** peers. Merely
exporting it in a client terminal does not change already-running engines.
Build a matched pair of binaries from this source and activate them using the
normal deployment workflow when a restart is authorized. Check each native
process environment after activation. Do not modify/restart a busy stack just
to analyze its existing logs.

Coordinator engine stderr is captured in the configured engine `log` file.
Collect worker stderr from its configured log or user service journal, for
example `journalctl --user -u "$WORKER_UNIT" --output=cat`. Export only the
`STRATA_RPC_TIMING ` lines if full engine logs contain private request data.
Copy the two exported logs into a private analysis directory, then run:

```sh
python3 tools/rpc/analyze_window_timing.py \
  --coordinator coordinator-timing.log \
  --worker worker-timing.log \
  --json-out timing-report.json \
  --csv-out timing-calls.csv
```

The tool prints mean round-trip, worker execution and residual times, plus
residual p95. JSON also includes median/p95, sums, the broader worker-handler
measurement and residual percentages weighted by summed RPC durations.
Repeat the input options to include rotated files. Exact duplicate records are
deduplicated. Conflicting duplicate keys, malformed records, failed or missing
pairs, and successful idempotent commits with no new execution are excluded
with diagnostics. No matched successful samples returns exit code 1. Negative
residuals are retained and counted rather than silently clamped; investigate
log pairing, clock-rate drift, extremely short intervals or instrumentation
problems before interpreting those samples.

Worker logging happens **after** its reply is sent. Coordinator logging happens
after the receive and reply parsing. This keeps record formatting out of the
current measured spans, but synchronous stderr logging can still delay the
next operation and affect aggregate throughput. Avoid enabling it on an
unrelated benchmark, keep logs on fast local storage, warm up, and compare
matched sampling/context/model settings. No performance claim is implied by
the presence of instrumentation.

## Validation

CPU tests exercise clock-offset-independent joining, duplicates/conflicts,
failed/unmatched records, negative residuals, opt-in C++ logging and a real TLS
client round trip. They do not prove native GPU execution or RDMA performance:
those require activating a matched build and collecting an actual inference run.

## Optional web Timings tab

A matched native build exposes its bounded timing history in the existing
`RPCMETRICS` snapshots. When **both** peers advertise window timing as enabled,
`GET /metrics` includes `rpc_timings.enabled: true` and the web app adds a
**Timings** tab between Monitor and About. A disabled or unsupported peer leaves
the tab hidden; normal local inference does not expose it.

The page shows VERIFY and COMMIT separately: mean round trip, worker execution,
residual overhead, median/p95, a proportional breakdown, a recent-call line
chart and the latest 12 calls. The engine retains only 64 records per peer;
statistics cover matched records in that rolling snapshot, not session totals.
Full-session analysis remains available from the stderr logs and CLI analyzer.
The server matches 64-bit epoch IDs before sending browser-safe strings.

Snapshots are taken at the existing startup/request-boundary checkpoints.
The browser polls the normal metrics endpoint; it never calls the stage socket,
reads remote files or starts extra per-token RPCs. The tab explicitly reports
snapshot time and this refresh policy. During a long request, it displays the
last available snapshot until the next normal boundary. An unchanged snapshot
does not replace chart/table DOM, preserving text selection while polling.
