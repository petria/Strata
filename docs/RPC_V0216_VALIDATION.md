# RPC integration on Strata v0.2.16

The integration branch replays the 43 custom commits after v0.2.13 onto upstream
v0.2.16 (`64524fb9fc82222ddce554c0643b64f056ec8366`). The engine is 0.1.62.
The original branch and a private recovery bundle were retained. Publication is
separate from this local validation.

## Adaptations

- Native RPC lives under `engine/src/rpc` and `engine/include/strata/rpc`.
  Build with `cmake -S engine`. Stage RPC remains off by default; RDMA is
  independently optional. The engine fingerprint covers the relocated sources.
- The Python server, upstream tools and web assets live under `terminal/`.
  Custom deployment helpers remain under `tools/rpc`.
- Matched CUDA builds use Strata's own CPU quantization and prompt kernels.
  The coordinator builds the CPU vision reader from `terminal/tools/vision`;
  legacy llama.cpp reader settings are ignored.
- Remote conversation handles keep their RPC ownership rules. The upstream
  single-host conversation pools and SSD spill path remain available locally;
  they do not serialize remote-owned state.
- Upstream's dummy startup windows are restricted to non-RPC sessions. A live
  check found that the second dummy window reused position zero without closing
  the first worker transaction. RPC now warms windows lazily during requests.
- The independent worker telemetry sampler imports from `terminal`, with a
  regression test that launches it from another directory without `PYTHONPATH`.
- The RPC Stack card, per-node telemetry, network card, selection-safe monitor,
  optional Timings tab, proxy markup filtering and tool normalization are retained.

## Validation performed

The reference pair is an SM86 RTX 3090 prefix worker and an SM120 RTX 5090
coordinator. Both binaries were built from runtime commit
`c5f7541008f9585366799f6e981d4d8cd45348cf` and report the same stage fingerprint:
`6bc6cd3c34787dd07919c300733f1e840873a45db63e660b40d03d2abf0c6035`.

The live profile uses the existing Unsloth UD-Q3_K_XL weights, 24/24 of 48 layers,
262144 context, INT8 KV, MTP draft 4, and four conversation-cache slots. Model
manifests match the previous profile. The worker keeps 12 pool workers and a
4096 MiB VRAM reserve; the coordinator keeps a 1000 MiB reserve. Diagnostics and
window timing remain enabled. Production was returned to mutually authenticated
TCP after testing native RDMA.

Passed checks:

- 465 server/API/tool-result tests.
- 38 custom server, monitor and Timings tests.
- 63 deployment, proxy and independent telemetry helper tests.
- 24 native RPC/protocol/fixture tests.
- Seven native conversation-cache, pool, spill and failure tests in a CPU build
  with stage RPC disabled.
- Matched CUDA SM86 and SM120 RPC/RDMA engine builds and a separate CUDA compile
  and link with RPC disabled. The latter's help does not expose RPC options.
- 32 two-host TCP/RDMA transport cases, including authentication, idle behavior,
  fragmented payloads and repeated close-after-final-reply cases. A fresh compile
  through the standalone test helper also passed TCP and RDMA exchanges.
- Live TCP and RDMA text generation, real CPU vision input (red square recognized
  as red), cancellation during partial prefill and subsequent recovery, and
  interleaved five-conversation park/restore/eviction. Worker retained handles
  stayed bounded and all session markers were returned correctly.
- Proxy structured function call with valid JSON arguments, tool-result follow-up,
  and Responses SSE terminating in `response.completed`, repeated after restoring
  TCP. Codex launcher model/context discovery succeeded.
- Live LAN and Tailscale browser checks for Chat, Monitor, About and Timings,
  mobile Timings layout, both GPU/CPU identities, network readings, independent
  idle telemetry ticks, and preserving selected text across refreshes.

## Limits

These are focused integration checks, not a full quality or sustained-load
benchmark. A long Hermes/Codex task and LiveCodeBench were not rerun. The ordinary
single-host CUDA engine was compiled and linked, but a complete single-host model
load was not part of this test. Optional approximately 512 MiB transport limit
cases were not run. Existing model-generated malformed tool calls remain a model
and client-recovery limitation; an upstream web-chat recovery change does not
prove that every external agent recovers.

One short 28-prompt-token, 128-output-token smoke showed 108.9 decode tokens/s
versus 96.1 before the update. This is a single sample with different warm-up/cache
state and is not evidence of a general performance improvement.

Private build logs, request reports and recovery data are stored outside Git.
Do not publish raw prompt logs, credentials, rendered units or host configuration.
