#pragma once
// Opt-in host elapsed timing. No protocol fields, GPU events or cross-host clock subtraction.
#include "strata/rpc/transport.hpp"
#include <chrono>
#include <deque>
#include <sstream>
#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace strata::rpc {
inline bool window_timing_enabled() {
    static const bool enabled = [] {
        const char* value = std::getenv("STRATA_RPC_WINDOW_TIMING");
        return value && std::string_view(value) == "1";
    }();
    return enabled;
}
inline bool timed_window_op(Op op) { return op == Op::verify || op == Op::commit; }
inline uint64_t window_clock_ns() {
    return uint64_t(std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count());
}
inline void log_window_timing(const char* side, const Message& m, bool ok,
                              uint64_t start, uint64_t end, uint64_t rows = 0,
                              uint64_t exec_start = 0, uint64_t exec_end = 0) {
    // A single stdio call keeps the JSON record together. No prompt/token payloads.
    std::fprintf(stderr, "STRATA_RPC_TIMING {\"schema\":1,\"side\":\"%s\",\"epoch\":%llu,"
        "\"sequence\":%llu,\"window\":%llu,\"op\":\"%s\",\"ok\":%s,"
        "\"start_ns\":%llu,\"end_ns\":%llu,\"rows\":%llu,"
        "\"execution_start_ns\":%llu,\"execution_end_ns\":%llu}\n",
        side, (unsigned long long)m.epoch, (unsigned long long)m.sequence,
        (unsigned long long)m.window, m.op == Op::verify ? "verify" : "commit", ok ? "true" : "false",
        (unsigned long long)start, (unsigned long long)end, (unsigned long long)rows,
        (unsigned long long)exec_start, (unsigned long long)exec_end);
}
// Inference-thread owned; snapshots use the existing stats RPC, never UI-driven RPCs.
class WindowTimingHistory {
    std::deque<std::string> samples_;
    uint64_t total_ = 0;
public:
    void record(const char* side, const Message& m, bool ok, uint64_t start, uint64_t end,
                uint64_t rows = 0, uint64_t exec_start = 0, uint64_t exec_end = 0) {
        if (!window_timing_enabled()) return;
        log_window_timing(side, m, ok, start, end, rows, exec_start, exec_end);
        std::ostringstream out;
        out << "{\"schema\":1,\"side\":\"" << side << "\",\"epoch\":" << m.epoch
            << ",\"sequence\":" << m.sequence << ",\"window\":" << m.window
            << ",\"op\":\"" << (m.op == Op::verify ? "verify" : "commit")
            << "\",\"ok\":" << (ok ? "true" : "false") << ",\"start_ns\":" << start
            << ",\"end_ns\":" << end << ",\"rows\":" << rows
            << ",\"execution_start_ns\":" << exec_start << ",\"execution_end_ns\":" << exec_end << '}';
        samples_.push_back(out.str()); ++total_;
        if (samples_.size() > 64) samples_.pop_front();
    }
    std::string json() const {
        if (!window_timing_enabled()) return "{\"enabled\":false}";
        std::ostringstream out;
        out << "{\"enabled\":true,\"capacity\":64,\"total_records\":" << total_ << ",\"samples\":[";
        bool first = true;
        for (const auto& sample : samples_) { if (!first) out << ','; first = false; out << sample; }
        return out.str() + "]}";
    }
};
class ClientWindowTiming {
    const Message& m_;
    bool enabled_, ok_ = false;
    WindowTimingHistory* history_;
    uint64_t start_ = 0, end_ = 0;
public:
    explicit ClientWindowTiming(const Message& m, WindowTimingHistory* history = nullptr) :
        m_(m), enabled_(window_timing_enabled() && timed_window_op(m.op)), history_(history) {
        if (enabled_) start_ = window_clock_ns();
    }
    void received() { if (enabled_) end_ = window_clock_ns(); }
    void success() { ok_ = true; }
    ~ClientWindowTiming() {
        if (enabled_) {
            const auto end = end_ ? end_ : window_clock_ns();
            if (history_) history_->record("client", m_, ok_, start_, end);
            else log_window_timing("client", m_, ok_, start_, end);
        }
    }
};
}
