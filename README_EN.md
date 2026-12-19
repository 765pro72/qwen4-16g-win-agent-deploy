[中文](README.md) | **English**

# Qwen4-35B-A3B on a Single 16GB AMD GPU (Windows 11) — Full Agent Deployment Kit (v2.0)

> **No cherry-picked empty-context demos or fake 1M claims** — this is a battle-tested deployment kit for running **Qwen4-35B-A3B (`IQ4R-V4 + DFlash2`, zero quantization downgrade, `i8` KV cache)** on a daily-driver **Windows 11 + single 16GB RX 9070 XT + i5-14600K (UHD 770 iGPU offload) + 32GB DDR4-4000 (48GB ready)** workstation with **0 `hipError`**.
>
> **v2.0 Highlights**: **`263 tok/s` weighted mean / `290.88 tok/s` long code**, **dual-model ~9s hot-swap (`qwen4-worker` + `qwen4-chat`)**, **`Hy-MT3-1.8B` instant translation (`184.65 tok/s` / `0.28s` on RX 9070 XT)**, and **3-way automatic GPU yield (`Qwen4` ↔ `Hy-MT3` ↔ `Games`)**.

---

## Live Screenshots

| Router Dashboard (`/control`) | Radiance Live Monitor (`/`) |
| :---: | :---: |
| ![Router Dashboard](docs/screenshots/01-router-dashboard.png) | ![Radiance Monitor](docs/screenshots/02-radiance-monitor.png) |

![i5-12600KF Speed Curve](docs/screenshots/03-12600kf-speed-curve.png)
*Authentic speed curve captured on the earlier i5-12600KF + RX 9070 XT baseline (raw logs archived in [`docs/benchmarks_12600kf_raw.md`](docs/benchmarks_12600kf_raw.md)).*

---

## 1. Test Hardware & Transparent Performance Breakdown

### Hardware & Engine
- **OS**: Windows 11 26H2 (`AMD Software: Adrenalin Edition 26.12.1`)
- **GPU**: AMD Radeon RX 9070 XT 16GB (`gfx1201`, PCIe 5.0 x16 measured **`48.8 / 53.0 GB/s`**)
  - Stable WattMan OC: VRAM `2720 MHz` / Voltage `-20 mV` / Power `+10%`
- **CPU / iGPU**:
  - Current: Intel Core **i5-14600K** (`6P+8E`, P-cores `0x555` dedicated to Qwen4, E-cores `0xFF000` dedicated to Hy-MT3) + **Intel UHD Graphics 770** (handles 46+ daily desktop apps)
  - Earlier baseline: Intel Core **i5-12600KF** (`10C/16T`, no iGPU) — full verbatim logs & JSON in [`docs/benchmarks_12600kf_raw.md`](docs/benchmarks_12600kf_raw.md)
- **RAM / Storage**: 31.72 GiB DDR4-4000 Gear 1 / NVMe SSD (48GB upgrade planned)
- **Engine**: [Brilliance v2026.12.14](https://github.com/adamczhang/Brilliance) (`61ef505`) + [`patches/01-upstream-3-bugfixes.patch`](patches/01-upstream-3-bugfixes.patch)

### Honest Breakdown (Software/OC vs. VRAM Cleanup Separated)

| Stage / Workload | Resident VRAM Experts | `RAM / SSD` Spill | Measured Speed | What Actually Moved the Needle |
| :--- | :--- | :--- | :--- | :--- |
| **v1.0 Heavy Desktop** (no iGPU, apps eating VRAM) | `~3,400–4,068` | Spilling | `100–150 tok/s` | Starting baseline |
| **V6 Software Final + Stable OC** (same desktop) | `~4,068` | `0 B` | **`~215 tok/s`** | `BRILLIANCE_COPY_KERNELS=1`, `checkpoint-slots: 4`, `prefix-resume: nearest`, `draft-depth: adaptive`, `draft-depth-stop: 0.65`, 40-layer profile, OC |
| **Clean Desktop / Freed VRAM** (i5-12600KF V6) | `4,649` | **`0 B / 0 B`** | Mean **`263.03`** / Long code **`290.88 tok/s`** | +~600 VRAM experts (`94.6%` hit rate) |
| **i5-14600K + UHD 770** (single cable, clean desktop) | **`5,503–5,917`** | **`0 B / 0 B`** | Warmed mean **`255–262`** / Long **`263–277 tok/s`** | PCIe 5.0 hit `48.8/53.0 GB/s`; **95%+ of physical RX 9070 XT ceiling** |
| **i5-14600K + UHD 770** (static web browsing) | `~4,500–5,500` | **`0 B / 0 B`** | **`210–250 tok/s`** | Chrome RX 9070 XT VRAM **`-80%`** (`1,130 → 227 MiB`), vs `130–160` without iGPU |
| **i5-14600K + UHD 770** (active video playback) | `~4,500–4,743` | **`0 B / 0 B`** | **`155–190 tok/s`** | Decoding on iGPU (no OOM); drop comes from cross-adapter frame blit |
| **Hot-swap Prefill (`qwen4-chat`, ~6K tokens)** | `4,589` | **`0 B / 0 B`** | **`5,589.7 tok/s`** (`TTFT 1.07s`) | Fixed `acquire_profile()` probe ordering (`472 → 5,589.7 tok/s`, **11.8× faster**) |

> **Display Cable Reality Check**:
> - **Single cable (display plugged into RX 9070 XT)**: Keeps native 4K 165Hz + VRR/FreeSync with zero fuss. For static desktop coding/browsing, you are already at **95%+** of the hardware ceiling — no cable swap needed.
> - **Optional dual-cable setup**: Only worth ¥60–80 (~$10) if you frequently **play 4K/video while running Qwen4**. Use an active unidirectional **`DP 1.4 → HDMI 2.1` (4K 120Hz)** adapter from motherboard DP to display HDMI 2 to eliminate cross-adapter frame blit (`260–280+ tok/s` during video). **Never plug a 4K high-refresh TV into an HDMI 1.4 motherboard port (4K 30Hz max).**

---

## 2. Three Core v2.0 Architectures

### A. Dual-Model Hot-Swap (`qwen4-worker` + `qwen4-chat` + `qwen4-voice`)
Both models share a single 16GB GPU with **~8.5–9.1s safe hot-swap** (the router waits for the old backend process to fully exit and release pinned host memory before launching the next one, preventing transient double-pin OOM on 32GB RAM):

| Model ID | Weight & Profile | Sampling / Thinking | Best For |
| :--- | :--- | :--- | :--- |
| **`qwen4-worker`** / `qwen4-96k-fast` | `Unbound v1.4` (40 layers, `44,160`-tok profile) | `0.7 / 0.95 / 20 / 0.0 / 1.0` | Coding agents, tool calling, debugging, cloud-LLM subagent |
| **`qwen4-chat`** | `OpenUncensored` (40 layers, `24,576`-tok profile) | **Zero penalties `0.0 / 1.0`**, `Default → xhigh` | Creative writing, HTML/SVG illustration, open-ended brainstorming |
| **`qwen4-voice`** | Alias to `Unbound v1.4` | `enable_thinking: false` (`TTFT ~111ms`) | Fast-response voice assistant endpoints |

### B. 3-Way Automatic Yield (`Qwen4` ↔ `Hy-MT3-1.8B` ↔ `Games`)
[`router/brilliance_router.py`](router/brilliance_router.py) (`18338`) and [`hy-mt3/hy_mt3_router.py`](hy-mt3/hy_mt3_router.py) (`18301 → 18302`) coordinate automatically with **zero manual switching and zero dropped browser translation requests**:

| System State | **Qwen4 (`18338`)** | **Hy-MT3 Translator (`18301`)** | Verified Speed & VRAM |
| :--- | :--- | :--- | :--- |
| **Idle (no Qwen4, no game)** | Unloaded | **Auto `GPU` (`Q8_0` on RX 9070 XT `Vulkan0`)** | **`184.65 tok/s` (`0.28s` instant translation)** |
| **Qwen4 receives request** | Notifies MT3 (`wait_exit=True`) first | **Yields in `<1s` → 8 E-cores CPU `Q4_K_M` (`~2s` reload)** | **`20.35–24.06 tok/s`, `0 MiB` dGPU VRAM** |
| **Qwen4 unloads (15m idle / manual)** | Frees 100% VRAM | **Auto-reclaims RX 9070 XT `Q8_0` in `~5s`** | Back to **`184.65 tok/s`** |
| **PC Game running** | Skips preload / auto-yields | **Auto-yields to 8 E-cores CPU `Q4_K_M`**; reclaims `~12s` after exit | **`0 MiB` dGPU VRAM, 0 P-core contention** |

> Benchmark proof: Running `Hy-MT3 Q8_0` on **Intel UHD 770** only achieved **`5.14 tok/s`** (and still leaked `72.7 MiB` init VRAM on RX 9070 XT). Pure **8 E-core CPU `Q4_K_M`** hits **`24.06 tok/s` (4.7× faster, `0 MiB` VRAM)**, and idle **RX 9070 XT `Q8_0`** hits **`184.65 tok/s` (36× faster!)**.

### C. Router Engineering Hardening
- **`0.75 ms` `/api/state` endpoint**: Eliminates 2–3s PowerShell polling delays and `ConnectionAbortedError` tracebacks.
- **Dynamic VRAM headroom + dynamic Host RAM budgeter**: Reads live free RAM via Windows `GlobalMemoryStatusEx` and automatically trims `expert-ram-mib` / `host-pool-mib` on tight 32GB multi-app desktops (with `retry_ram_oom` recovery).
- **Fixed hot-swap probe order**: `acquire_profile()` stops the previous backend **before** reading free RAM/VRAM, preventing false low-RAM throttling that previously spilled 1,846 experts to SSD.
- **Chinese control dashboard (`/control`)** + responsive idle wake page with live red error feedback.

---

## 3. Repository Structure

```text
qwen4-16g-win-agent-deploy/
├── configs/                               # V6 YAML profiles & 40-layer expert stats JSONs
├── router/                                # brilliance_router.py + START/STOP scripts
├── hy-mt3/                                # Dual-precision auto-yield proxy (Q8_0 GPU / Q4_K_M CPU)
├── igpu/                                  # IGPU-GUARD.ps1 (whitelists llama-server, Brilliance & games)
├── tools/                                 # sweep_final15.py, collect_expert_profile.py, bench_real_ab.py, dsh_web_mcp.py
├── dsh/                                   # cordis.patch.example.yml & AGENTS.example.md
├── patches/                               # 3 upstream C++ bugfixes + optional NVMe disk KV mirror
├── docs/
│   ├── screenshots/                       # Real UI screenshots & 12600KF speed curve
│   ├── benchmarks_12600kf_raw.md          # Verbatim 12600KF logs & sweep_final15 JSON
│   ├── REDDIT_POST_DRAFT.md               # Ready-to-post r/LocalLLaMA writeup
│   └── UPSTREAM_BUG_REPORT.md             # Upstream Issue #34 report
├── README.md                              # Chinese documentation
├── README_EN.md                           # English documentation (this file)
└── LICENSE                                # Apache-2.0
```

---

## 4. Quick Start

1. **Build Engine**: Clone [Brilliance](https://github.com/adamczhang/Brilliance) at **`v2026.12.14`** (`61ef505`), apply [`patches/01-upstream-3-bugfixes.patch`](patches/01-upstream-3-bugfixes.patch) (plus `02-nvme-disk-kv-mirror.patch` for 256K/512K), and compile `radiance-patched.exe`.
2. **Place Configs & Router**: Copy `configs/*` and `router/*` into `E:\Brilliance\` (adjust paths if installing elsewhere).
3. **Optional iGPU Guard**: Copy `igpu/*` into `E:\Brilliance\` and register `IGPU-GUARD.ps1` via Task Scheduler `AtLogon`.
4. **Optional Hy-MT3 Auto-Yield Proxy**: Copy `hy-mt3/*` into `E:\Hy-MT3\`, place `Hy-MT3-1.8B-Q8_0.gguf` and `Hy-MT3-1.8B-Q4_K_M.gguf` (can be created locally in ~10s via `llama-quantize --allow-requantize`) in `E:\Hy-MT3\models\`, and run `START-HY-MT3-1.8B.bat`.
5. **Launch & Connect Agent**: Run `router/START-BRILLIANCE.bat` (`http://127.0.0.1:18338/v1`, dashboard at `/control`). Merge `dsh/cordis.patch.example.yml` into `%USERPROFILE%\.dsh\profiles\desktop\cordis.patch.yml` and `dsh/AGENTS.example.md` into `%USERPROFILE%\.dsh\AGENTS.md`.

> **DSH NEXT Compaction Formula**: `trigger = floor(min(contextWindow * 0.8, contextWindow - 65536))` — set `contextWindow: 139264` for physical `96K` (`98,304`) to trigger clean compaction right at **`72K`**, reserving **24K** for thinking + output.

---

## 5. Six Hard-Won Pitfalls (All Measured Live)

1. **Stay on `Brilliance v2026.12.14` (skip `v2026.12.17/18/18-r2`)**: Upstream Issue **`#39`** (Windows RX 9070 XT `0xD1 amdkmdag.sys` BSOD loading Qwen4) is still `OPEN`, and the `v2026.12.18-r2` release notes explicitly advise RX 9070 XT owners to avoid it.
2. **Never enable `ngram-placement: ram`**: Qwen4's N-gram table is **`19.07 GiB`** (`48.5%` of the `.rad` file). Even on 48GB RAM it risks pagefile thrashing; keep `ngram-placement: disk` on NVMe.
3. **Intel B760 + i5-14600K hidden throttles**:
   - **`IA CEP` clock-stretching**: Reports `5.29 GHz` while real 20T throughput collapses to `7.7×` (`CPU-Z` ~3,700 vs ~10,000). Fix in BIOS: load defaults, disable `IA CEP`, unlock `PL1/PL2/IccMax`, re-enable `XMP` + `Gear 1` + `ReBAR` + `Above 4G` + `IGD Multi-Monitor`.
   - **Windows `Ultimate Performance` E-core lockout**: Default `SCHEDPOLICY=1` pins all 20 threads onto 6 P-cores (E-cores stuck at `2.6%`). Fix with `SCHEDPOLICY=2`, `SHORTSCHEDPOLICY=2`, `HETEROPOLICY=0`, `CPMINCORES=100%`.
4. **`UserGpuPreferences` silently flips `Vulkan0 ↔ Vulkan1`**: Locking `llama-server.exe` to `GpuPreference=1` makes Windows route `-dev Vulkan0` to UHD 770 (`184.65 → 5.14 tok/s`). Fixed by whitelisting `llama-server` in `IGPU-GUARD.ps1` and auto-detecting the AMD GPU by name in `hy_mt3_router.py`.
5. **Always `stop_locked()` before probing RAM/VRAM**: Probing free RAM while the old Qwen4 backend is still alive under-reads free memory by ~11 GiB and spills `1,846` experts to SSD (`prefill: 5,589.7 → 472 tok/s`).
6. **Sunlogin (`AweSun`) AMD AMF VRAM leak**: Leaks `45–50 MiB/min` when hardware encoding is active. Consider RustDesk or Sunshine + Moonlight for long unattended sessions.

---

## License & Credits

- Configs, scripts, and patches are licensed under **Apache-2.0**.
- Credits: [Brilliance](https://github.com/adamczhang/Brilliance) (Issue [#34](https://github.com/adamczhang/Brilliance/issues/34)), Radiance, Qwen4, DFlash2, `llama.cpp` (`Hy-MT3-1.8B`), and DSH NEXT.
