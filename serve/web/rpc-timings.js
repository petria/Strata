// Optional RPC timing view. Input is server-validated /metrics data; no extra RPC polling.
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const ms = n => Number.isFinite(n) ? `${n.toFixed(3)} ms` : "—";
  const escape = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const text = (id, value) => { const el = $(id); if (el && el.textContent !== String(value)) el.textContent = String(value); };
  let last = null, signature = "";
  function chart(rows) {
    if (!rows.length) return '<p>No matched calls in this snapshot.</p>';
    const width = 900, height = 230, left = 65, right = 20, top = 16, bottom = 36;
    const lo = Math.min(0, ...rows.map(r => r.residual_after_execution_ms));
    const hi = Math.max(.001, ...rows.map(r => r.roundtrip_ms), ...rows.map(r => r.worker_execution_ms));
    const x = i => left + i * (width-left-right)/Math.max(1,rows.length-1);
    const y = v => top + (hi-v)/(hi-lo)*(height-top-bottom);
    let svg = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="RPC round trip, worker execution and residual per call, in milliseconds">`;
    for (let i=0; i<=4; i++) {
      const v = lo+(hi-lo)*i/4, yy=y(v).toFixed(2);
      svg += `<line class="rt-grid" x1="${left}" x2="${width-right}" y1="${yy}" y2="${yy}"/><text x="${left-8}" y="${Number(yy)+4}" text-anchor="end">${v.toFixed(2)}</text>`;
    }
    for (const [key, cls] of [["roundtrip_ms","rt-total"],["worker_execution_ms","rt-worker"],["residual_after_execution_ms","rt-residual"]]) {
      svg += `<polyline class="${cls}" points="${rows.map((r,i)=>`${x(i).toFixed(2)},${y(r[key]).toFixed(2)}`).join(' ')}"/>`;
      if (rows.length === 1) svg += `<circle class="${cls}" cx="${x(0)}" cy="${y(rows[0][key])}" r="3"/>`;
    }
    svg += `<text x="${left}" y="${height-8}">Oldest call</text><text x="${width-right}" y="${height-8}" text-anchor="end">Newest call</text></svg>`;
    return svg;
  }
  function update(data) {
    last = data;
    if (!data?.enabled) { signature = ""; return; }
    const op = $("rt-operation").value, stats = data.by_op?.[op] || {calls:0};
    const rows = (data.calls || []).filter(r => r.op === op);
    text("rt-snapshot", data.reported_at ? `Snapshot: ${new Date(data.reported_at*1000).toLocaleString()} · ${data.phase || "request boundary"}` : "Waiting for the first engine snapshot.");
    text("rt-count",stats.calls || 0);
    text("rt-rtt",ms(stats.roundtrip_ms?.mean));
    text("rt-worker",ms(stats.worker_execution_ms?.mean));
    text("rt-residual",ms(stats.residual_after_execution_ms?.mean));
    text("rt-percent", Number.isFinite(stats.residual_after_execution_pct_of_rpc) ? `${stats.residual_after_execution_pct_of_rpc.toFixed(1)}% of measured RPC time` : "No matched measurements yet");
    text("rt-quantiles",stats.calls ? `Residual median ${ms(stats.residual_after_execution_ms.p50)} · p95 ${ms(stats.residual_after_execution_ms.p95)} · after full handler ${ms(stats.residual_after_handler_ms.mean)}` : "Run an inference request to collect matched measurements.");
    const diagnostics = data.diagnostics || {};
    const negative = (stats.negative_execution_residuals || 0) + (stats.negative_handler_residuals || 0);
    text("rt-diagnostics",`Unmatched: ${diagnostics.unmatched_client || 0} coordinator / ${diagnostics.unmatched_worker || 0} worker · Failed pairs: ${diagnostics.failed_pairs || 0} · Malformed: ${(diagnostics.malformed_client || 0)+(diagnostics.malformed_worker || 0)} · Negative residual flags: ${negative}`);
    const pct = stats.residual_after_execution_pct_of_rpc;
    $("rt-breakdown").hidden = !Number.isFinite(pct) || pct < 0 || pct > 100;
    if (Number.isFinite(pct) && pct >= 0 && pct <= 100) {
      $("rt-worker-bar").style.width = `${100-pct}%`;
      $("rt-residual-bar").style.width = `${pct}%`;
      $("rt-breakdown").setAttribute("aria-label",`Worker execution ${(100-pct).toFixed(1)} percent; residual ${pct.toFixed(1)} percent of measured RPC time`);
    }
    // Rebuild only on a changed snapshot/operation; stable polls preserve text selection.
    const next = JSON.stringify([op, rows]);
    if (next === signature) return;
    signature = next;
    $("rt-chart").innerHTML = chart(rows);
    $("rt-rows").innerHTML = rows.slice(-12).reverse().map(r => `<tr><td>${escape(r.window)} / ${escape(r.sequence)}</td><td>${escape(r.rows)}</td><td>${ms(r.roundtrip_ms)}</td><td>${ms(r.worker_execution_ms)}</td><td>${ms(r.residual_after_execution_ms)}</td><td>${ms(r.residual_after_handler_ms)}</td></tr>`).join('');
  }
  $("rt-operation")?.addEventListener("change",() => update(last));
  window.StrataTimings = {update, chart};
})();
