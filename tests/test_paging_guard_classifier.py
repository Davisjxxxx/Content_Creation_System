"""Regression tests for Avatar V2's evidence-based memory and paging pressure classifier.

Covers negative controls (historical idle swap, modest swap-in with abundant RAM, brief paging
spikes, exact 74-page/s Wan A14B recovery replay trace, healthy Wan A14B loading) and positive
controls (sustained swap-out with declining RAM, significant PSI stalls, cgroup OOM, process
VmSwap growth, inadequate physical RAM, inadequate GPU VRAM, stale or missing telemetry).
"""
from __future__ import annotations

import json
from pathlib import Path

from avatar_v2.resource_monitor import (
    GPUTelemetry,
    HostMemoryStats,
    ResourceGuard,
    StorageCheck,
    StorageStatus,
    parse_proc_psi_memory,
)
from avatar_v2.resource_planner import ResourcePlanner, WorkloadRequest


_OK_GPU = [GPUTelemetry(0, "NVIDIA GeForce RTX 4070 Laptop GPU", 1200, 8188, 6988, temp_c=60, util_pct=20)]
_OK_STORAGE = StorageStatus("/home/jd", 915.0, 35.0, "normal")
_OK_STORAGE_CHECK = StorageCheck(True, "normal", 35.0, 168.0, 34.83, 15.0)
_WAN_REQ = WorkloadRequest(
    model_id="wan22_a14b",
    workflow="workflows/wan22_i2v_14b_gguf_api.json",
    width=832,
    height=480,
    frames=81,
    local_only=True,
)


def test_replayed_74_pages_per_s_wan_trace_does_not_false_emergency():
    """Exact 11-sample trace from docs/audit/wan_q4_baseline_recovery.json must not trip emergency."""
    evidence_path = Path(__file__).resolve().parents[1] / "docs" / "audit" / "wan_q4_baseline_recovery.json"
    data = json.loads(evidence_path.read_text(encoding="utf-8"))
    guard = ResourceGuard(storage_path="/home/jd")
    planner = ResourcePlanner(guard=guard)

    last_snap = None
    for sample in data["samples"]:
        psi_some, psi_full = parse_proc_psi_memory(sample["psi"])
        ram_tot = sample["ram_total_kib"] // 1024
        ram_avail = sample["ram_available_kib"] // 1024
        ram_pct = round((sample["ram_available_kib"] / sample["ram_total_kib"]) * 100.0, 2)
        sw_tot = sample["swap_total_kib"] // 1024
        sw_used = (sample["swap_total_kib"] - sample["swap_free_kib"]) // 1024
        sw_pct = round(((sample["swap_total_kib"] - sample["swap_free_kib"]) / sample["swap_total_kib"]) * 100.0, 2)
        dev = sample["device"]
        host = HostMemoryStats(
            ram_total_mb=ram_tot,
            ram_available_mb=ram_avail,
            ram_available_pct=ram_pct,
            swap_total_mb=sw_tot,
            swap_used_mb=sw_used,
            swap_used_pct=sw_pct,
            pswpin=sample["pswpin"],
            pswpout=sample["pswpout"],
            psi_some_avg10=psi_some,
            psi_full_avg10=psi_full,
            process_pid=99999,
            process_rss_mb=sample["renderer_kib"]["VmRSS"] // 1024,
            process_pss_mb=sample["pss_kib"] // 1024,
            process_vm_swap_mb=sample["renderer_kib"]["VmSwap"] // 1024,
        )
        gpu = [GPUTelemetry(dev["index"], dev["name"], dev["used_mb"], dev["total_mb"], dev["free_mb"], dev["temp_c"], dev["util_pct"])]
        snap = guard.evaluate(host=host, gpus=gpu, storage=_OK_STORAGE, now=1000.0 + float(sample["elapsed"]))
        assert snap.swap_severity != "emergency", f"False emergency at t={sample['elapsed']}s: {snap.reasons}"
        assert snap.overall_severity != "emergency"
        last_snap = snap

    assert last_snap is not None
    assert last_snap.swap_out_pages_per_s > 64.0  # Confirmed 74 pg/s single-sample burst was measured
    assert last_snap.swap_in_pages_per_s < 1.0
    assert last_snap.active_memory_pressure is False
    assert last_snap.swap_severity == "warning"
    assert last_snap.pressure_evidence["ram_abundant"] is True
    assert last_snap.pressure_evidence["ram_declining"] is False
    plan = planner.plan_execution(_WAN_REQ, snapshot=last_snap, storage_check=_OK_STORAGE_CHECK)
    assert plan.admitted is True


def test_nearly_full_idle_swap_and_modest_swap_in_with_abundant_ram_stay_non_emergency():
    """Negative controls: nearly full idle swap (99.8%) and modest swap-in (150 pg/s, 0 out) with 47 GiB RAM & 0% PSI."""
    guard = ResourceGuard(storage_path="/home/jd")
    planner = ResourcePlanner(guard=guard)

    # 1. Nearly full idle swap (7.9/8.0 GiB = 98.8% used, 0 paging, 47 GiB RAM, 0.00% PSI)
    idle_snap = guard.evaluate(
        host=HostMemoryStats(63911, 48128, 75.3, 8191, 8090, 98.8, pswpin=100_000, pswpout=200_000, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=100.0,
    )
    assert idle_snap.active_memory_pressure is False
    assert idle_snap.swap_severity == "warning"
    assert idle_snap.overall_severity == "warning"
    assert planner.plan_execution(_WAN_REQ, snapshot=idle_snap, storage_check=_OK_STORAGE_CHECK).admitted is True

    # 2. Modest sustained swap-in (150 pg/s in, 0 pg/s out) over 10 seconds with abundant RAM & 0.00% PSI
    for step in range(1, 7):
        t = 100.0 + step * 1.5
        snap = guard.evaluate(
            host=HostMemoryStats(
                63911, 47900, 74.9, 8191, 8080, 98.6,
                pswpin=100_000 + int(step * 1.5 * 150),
                pswpout=200_000,
                psi_some_avg10=0.0,
                psi_full_avg10=0.0,
            ),
            gpus=_OK_GPU,
            storage=_OK_STORAGE,
            now=t,
        )
        assert snap.swap_in_pages_per_s > 120.0
        assert snap.swap_out_pages_per_s == 0.0
        assert snap.active_memory_pressure is False
        assert snap.swap_severity == "warning"
        assert snap.overall_severity == "warning"
        assert planner.plan_execution(_WAN_REQ, snapshot=snap, storage_check=_OK_STORAGE_CHECK).admitted is True


def test_brief_paging_spike_does_not_escalate_to_emergency():
    """Negative control: a brief 1-2 sample swap-out spike (even 400 pg/s) that subsides must not false-trip emergency."""
    guard = ResourceGuard(storage_path="/home/jd")
    # Baseline
    guard.evaluate(
        host=HostMemoryStats(63911, 47000, 73.5, 8191, 8100, 98.9, pswpin=1000, pswpout=2000, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=100.0,
    )
    # Single spike sample (+800 pages out in 2s = 400 pg/s, slight RAM dip -300 MiB)
    s_spike = guard.evaluate(
        host=HostMemoryStats(63911, 46700, 73.1, 8191, 8191, 100.0, pswpin=1000, pswpout=2800, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=102.0,
    )
    assert s_spike.swap_out_pages_per_s >= 350.0
    assert s_spike.sustained_swap_out_pressure is False
    assert s_spike.active_memory_pressure is False
    assert s_spike.swap_severity == "warning"

    # Second sample within 1.5s (< 3.0s sustained window and < 3 samples)
    s_spike2 = guard.evaluate(
        host=HostMemoryStats(63911, 46400, 72.6, 8191, 8191, 100.0, pswpin=1000, pswpout=3400, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=103.5,
    )
    assert s_spike2.sustained_swap_out_pressure is False
    assert s_spike2.swap_severity == "warning"

    # Paging subsides on next sample (RAM recovers, 0 new swap-out) -> streak resets cleanly
    s_calm = guard.evaluate(
        host=HostMemoryStats(63911, 47000, 73.5, 8191, 8100, 98.9, pswpin=1000, pswpout=3400, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=114.0,
    )
    assert s_calm.sustained_pressure_samples == 0
    assert s_calm.active_memory_pressure is False


def test_sustained_swap_out_with_declining_ram_triggers_protective_emergency():
    """Positive control: sustained swap-out (>=3 samples over >=3s) with declining RAM triggers emergency."""
    guard = ResourceGuard(storage_path="/home/jd")
    planner = ResourcePlanner(guard=guard)

    # Start at t=200.0
    guard.evaluate(
        host=HostMemoryStats(63911, 20000, 31.3, 8191, 7600, 92.8, pswpin=1000, pswpout=5000, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=200.0,
    )
    snaps = []
    # Sustained heavy swap-out (~400 pg/s) while available RAM steadily declines (-400 MiB/s) across 6s
    for idx, dt in enumerate((1.5, 3.0, 4.5, 6.0), start=1):
        snap = guard.evaluate(
            host=HostMemoryStats(
                63911,
                20000 - int(dt * 400),
                round((20000 - int(dt * 400)) / 63911 * 100.0, 2),
                8191,
                7900,
                96.4,
                pswpin=1000,
                pswpout=5000 + int(dt * 400),
                psi_some_avg10=0.0,
                psi_full_avg10=0.0,
            ),
            gpus=_OK_GPU,
            storage=_OK_STORAGE,
            now=200.0 + dt,
        )
        snaps.append(snap)

    # First sample does not immediately trip; sustained 3rd/4th sample (>=3s) MUST trip emergency!
    assert snaps[0].sustained_swap_out_pressure is False
    assert snaps[-1].sustained_swap_out_pressure is True
    assert snaps[-1].active_memory_pressure is True
    assert snaps[-1].swap_severity == "emergency"
    assert snaps[-1].overall_severity == "emergency"
    plan = planner.plan_execution(_WAN_REQ, snapshot=snaps[-1], storage_check=_OK_STORAGE_CHECK)
    assert plan.admitted is False
    assert "swap-out" in plan.admission_reason.lower()


def test_significant_psi_stalls_and_cgroup_oom_trigger_immediate_emergency():
    """Positive controls: Linux PSI memory stalls and cgroup OOM events trigger immediate protective stop."""
    guard = ResourceGuard(storage_path="/home/jd")
    planner = ResourcePlanner(guard=guard)

    # 1. Moderate PSI stall (some=14%, full=3%) with high swap -> immediate emergency
    psi_snap = guard.evaluate(
        host=HostMemoryStats(63911, 24000, 37.5, 8191, 7800, 95.2, pswpin=100, pswpout=100, psi_some_avg10=14.0, psi_full_avg10=3.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=300.0,
    )
    assert psi_snap.psi_pressure is True
    assert psi_snap.active_memory_pressure is True
    assert psi_snap.swap_severity == "emergency"
    assert planner.plan_execution(_WAN_REQ, snapshot=psi_snap, storage_check=_OK_STORAGE_CHECK).admitted is False

    # 2. Severe PSI stall (full=12%) even with LOW swap (10%) -> immediate emergency!
    g_sev = ResourceGuard(storage_path="/home/jd")
    sev_snap = g_sev.evaluate(
        host=HostMemoryStats(63911, 24000, 37.5, 8191, 800, 9.8, pswpin=100, pswpout=100, psi_some_avg10=25.0, psi_full_avg10=12.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=300.0,
    )
    assert sev_snap.swap_severity == "emergency"
    assert sev_snap.overall_severity == "emergency"
    assert planner.plan_execution(_WAN_REQ, snapshot=sev_snap, storage_check=_OK_STORAGE_CHECK).admitted is False

    # 3. Cgroup OOM event increment -> immediate emergency!
    g_oom = ResourceGuard(storage_path="/home/jd")
    g_oom.evaluate(
        host=HostMemoryStats(63911, 30000, 46.9, 8191, 1000, 12.2, cgroup_oom_events=0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=400.0,
    )
    oom_snap = g_oom.evaluate(
        host=HostMemoryStats(63911, 30000, 46.9, 8191, 1000, 12.2, cgroup_oom_events=1),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=401.0,
    )
    assert oom_snap.pressure_evidence["cgroup_oom"] is True
    assert oom_snap.swap_severity == "emergency"
    assert planner.plan_execution(_WAN_REQ, snapshot=oom_snap, storage_check=_OK_STORAGE_CHECK).admitted is False


def test_inadequate_ram_gpu_and_stale_or_missing_telemetry_fail_closed():
    """Positive controls: inadequate physical RAM, inadequate GPU VRAM, and stale/missing telemetry all fail closed."""
    planner = ResourcePlanner()

    # 1. Inadequate physical RAM (< 5% emergency AND < 12,288 MiB Wan A14B workload floor)
    low_ram_emerg = ResourceGuard().evaluate(
        host=HostMemoryStats(63911, 2500, 3.9, 8191, 1000, 12.2, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=500.0,
    )
    assert low_ram_emerg.ram_severity == "emergency"
    assert planner.plan_execution(_WAN_REQ, snapshot=low_ram_emerg, storage_check=_OK_STORAGE_CHECK).admitted is False

    # 8,000 MiB available on 62 GiB host (12.5% > 5%, but < 12,288 MiB required for Wan A14B!)
    low_ram_wan = ResourceGuard().evaluate(
        host=HostMemoryStats(63911, 8000, 12.5, 8191, 1000, 12.2, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=500.0,
    )
    p_ram = planner.plan_execution(_WAN_REQ, snapshot=low_ram_wan, storage_check=_OK_STORAGE_CHECK)
    assert p_ram.admitted is False
    assert "physical ram" in p_ram.admission_reason.lower()

    # 2. Inadequate GPU memory for cold Wan A14B (4,000 MiB < 5,632 MiB required at dispatch, and 1 MiB always)
    low_gpu = ResourceGuard().evaluate(
        host=HostMemoryStats(63911, 48000, 75.1, 8191, 1000, 12.2, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=[GPUTelemetry(0, "RTX 4070", 4188, 8188, 4000, temp_c=60, util_pct=10)],
        storage=_OK_STORAGE,
        now=500.0,
    )
    p_gpu = planner.plan_execution(_WAN_REQ, snapshot=low_gpu, storage_check=_OK_STORAGE_CHECK, require_gpu_telemetry=True)
    assert p_gpu.admitted is False
    assert "gpu memory" in p_gpu.admission_reason.lower()

    tiny_gpu = ResourceGuard().evaluate(
        host=HostMemoryStats(63911, 48000, 75.1, 8191, 1000, 12.2, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=[GPUTelemetry(0, "RTX 4070", 8187, 8188, 1, temp_c=60, util_pct=10)],
        storage=_OK_STORAGE,
        now=500.0,
    )
    assert planner.plan_execution(_WAN_REQ, snapshot=tiny_gpu, storage_check=_OK_STORAGE_CHECK).admitted is False

    # 3. Missing host memory telemetry (ram_total_mb=0) -> fails closed!
    missing_host = ResourceGuard().evaluate(
        host=HostMemoryStats(),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=500.0,
    )
    assert missing_host.telemetry_complete is False
    assert missing_host.overall_severity == "emergency"
    assert planner.plan_execution(_WAN_REQ, snapshot=missing_host, storage_check=_OK_STORAGE_CHECK).admitted is False

    # 4. Missing GPU telemetry when require_gpu_telemetry=True -> fails closed!
    no_gpu = ResourceGuard().evaluate(
        host=HostMemoryStats(63911, 48000, 75.1, 8191, 1000, 12.2, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=[],
        storage=_OK_STORAGE,
        now=500.0,
    )
    assert planner.plan_execution(_WAN_REQ, snapshot=no_gpu, storage_check=_OK_STORAGE_CHECK, require_gpu_telemetry=True).admitted is False

    # 5. Stale telemetry snapshot (age 45s > max_snapshot_age_s=30s) -> fails closed!
    healthy = ResourceGuard().evaluate(
        host=HostMemoryStats(63911, 48000, 75.1, 8191, 1000, 12.2, psi_some_avg10=0.0, psi_full_avg10=0.0),
        gpus=_OK_GPU,
        storage=_OK_STORAGE,
        now=500.0,
    )
    p_stale = planner.plan_execution(
        _WAN_REQ, snapshot=healthy, storage_check=_OK_STORAGE_CHECK, now=545.0, max_snapshot_age_s=30.0
    )
    assert p_stale.admitted is False
    assert "stale" in p_stale.admission_reason.lower()


def test_healthy_wan_a14b_loading_admitted_and_sustained_without_false_stops():
    """Negative control: healthy Wan A14B model loading on 62 GiB host with 98% historical swap stays healthy."""
    guard = ResourceGuard(storage_path="/home/jd")
    planner = ResourcePlanner(guard=guard)

    # Simulate realistic Wan A14B loading: 48 GiB -> 41 GiB available RAM, 98.5% static swap,
    # renderer RSS climbing 1 GiB -> 8 GiB with VmSwap=0, modest host swap-in (25 pg/s), 0% PSI.
    for i in range(8):
        t = 1000.0 + i * 2.0
        ram_avail = 48000 - i * 800
        host = HostMemoryStats(
            ram_total_mb=63911,
            ram_available_mb=ram_avail,
            ram_available_pct=round(ram_avail / 63911 * 100.0, 2),
            swap_total_mb=8191,
            swap_used_mb=8070,
            swap_used_pct=98.5,
            pswpin=50_000 + i * 50,
            pswpout=80_000,
            psi_some_avg10=0.0,
            psi_full_avg10=0.0,
            process_pid=4242,
            process_rss_mb=1024 + i * 950,
            process_pss_mb=1000 + i * 940,
            process_vm_swap_mb=0,
        )
        snap = guard.evaluate(host=host, gpus=_OK_GPU, storage=_OK_STORAGE, now=t)
        assert snap.active_memory_pressure is False
        assert snap.swap_severity == "warning"
        assert snap.overall_severity == "warning"
        if i == 0:
            plan = planner.plan_execution(_WAN_REQ, snapshot=snap, storage_check=_OK_STORAGE_CHECK, require_gpu_telemetry=True)
            assert plan.admitted is True


def test_proactive_kswapd_aging_with_abundant_ram_vs_bidirectional_thrashing_and_process_vmswap():
    """Negative control: proactive kswapd aging under vm.swappiness=60 with 32+ GiB free RAM, 0.26% PSI,
    negligible swap-in, and renderer VmSwap=0 does NOT false-emergency.
    Positive controls: bidirectional thrashing (in & out >= 256 pg/s) and renderer VmSwap growth DO trip emergency."""
    # 1. Proactive kswapd aging (exact pattern observed during Wan A14B loading at 32.6 GiB / 51% free RAM)
    g_age = ResourceGuard(storage_path="/home/jd")
    for idx, (dt, ram_mb, sw_in, sw_out, psi) in enumerate(
        [
            (0.0, 34400, 1000, 5000, 0.0),
            (2.2, 33800, 1005, 6500, 0.0),
            (4.4, 33000, 1015, 11000, 0.18),
            (6.6, 32600, 1035, 19000, 0.26),
        ]
    ):
        snap = g_age.evaluate(
            host=HostMemoryStats(
                63911, ram_mb, round(ram_mb / 63911 * 100.0, 2),
                8191, 8076, 98.6,
                pswpin=sw_in, pswpout=sw_out,
                psi_some_avg10=psi, psi_full_avg10=psi,
                process_pid=4242, process_rss_mb=19700, process_pss_mb=19650, process_vm_swap_mb=0,
            ),
            gpus=_OK_GPU,
            storage=_OK_STORAGE,
            now=2000.0 + dt,
        )
        assert snap.swap_severity == "warning", f"False emergency on kswapd aging sample {idx}: {snap.reasons}"
        assert snap.active_memory_pressure is False

    # 2. Positive control: bidirectional thrashing (both swap-in and swap-out >= 256 pg/s with declining RAM)
    g_thrash = ResourceGuard(storage_path="/home/jd")
    for dt in (0.0, 1.5, 3.0, 4.5, 6.0):
        ram_mb = 34000 - int(dt * 300)
        snap_t = g_thrash.evaluate(
            host=HostMemoryStats(
                63911, ram_mb, round(ram_mb / 63911 * 100.0, 2),
                8191, 8000, 97.7,
                pswpin=1000 + int(dt * 400),
                pswpout=5000 + int(dt * 400),
                psi_some_avg10=0.0, psi_full_avg10=0.0,
            ),
            gpus=_OK_GPU,
            storage=_OK_STORAGE,
            now=3000.0 + dt,
        )
    assert snap_t.pressure_evidence["bidirectional_thrashing"] is True
    assert snap_t.sustained_swap_out_pressure is True
    assert snap_t.swap_severity == "emergency"

    # 3. Positive control: monitored renderer process itself actively swapping out (VmSwap growth >= 16 MiB)
    g_proc = ResourceGuard(storage_path="/home/jd")
    for dt in (0.0, 1.5, 3.0, 4.5, 6.0):
        snap_p = g_proc.evaluate(
            host=HostMemoryStats(
                63911, 34000, 53.2,
                8191, 8050, 98.3,
                pswpin=1000,
                pswpout=5000 + int(dt * 200),
                psi_some_avg10=0.0, psi_full_avg10=0.0,
                process_pid=4242, process_rss_mb=19000, process_pss_mb=18900,
                process_vm_swap_mb=int(dt * 20),
            ),
            gpus=_OK_GPU,
            storage=_OK_STORAGE,
            now=4000.0 + dt,
        )
    assert snap_p.sustained_swap_out_pressure is True
    assert snap_p.swap_severity == "emergency"

