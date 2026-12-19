# Reddit `r/LocalLLaMA` Post Draft

## Suggested Title
**I pushed Qwen4-35B-A3B (IQ4R-V4 + i8 KV, zero downgrade) to 263 tok/s mean / 291 tok/s long code on a single 16GB RX 9070 XT on native Win11 — plus dual-model hot-swap & 3-way GPU auto-yield with a local translator**

*(Flair: `Resource` or `Discussion`)*

---

## Post Body (Copy-Paste Ready)

Most single-16GB Qwen4 posts only show empty-context peak demos. This is a full daily-driver **native Windows 11 + single RX 9070 XT 16GB + 32GB DDR4-4000** deployment kit built for heavy multi-turn coding agents (47 tools, 50K–90K active context) — with **zero `hipError`**, **zero quantization downgrade** (`IQ4R-V4` + `i8` KV cache), and **honest separation of what came from software tuning vs. freeing VRAM**.

**Repo (Apache-2.0, EN + CN docs, configs, patches, routers, raw logs):**
https://github.com/765pro72/qwen4-16g-win-agent-deploy

---

### Hardware
- **GPU:** AMD Radeon RX 9070 XT 16GB (`gfx1201`, PCIe 5.0 x16 measured `48.8 / 53.0 GB/s`, WattMan `2720 MHz / -20 mV / +10%`)
- **CPU:** Intel i5-14600K (`6P+8E`, UHD 770 iGPU offload) — *earlier baseline was i5-12600KF (`10C/16T`, no iGPU); verbatim original logs & JSON are archived in the repo*
- **RAM / SSD:** 31.72 GiB DDR4-4000 Gear 1 / NVMe SSD (48GB upgrade planned)
- **Engine:** Brilliance `v2026.12.14` + 3 small C++ bugfixes (submitted upstream as Issue #34)

---

### Honest Performance Breakdown (no cherry-picking)

| Stage / Scenario | VRAM Experts | `RAM / SSD` Spill | Measured Speed | What Actually Did It |
| :--- | :---: | :---: | :--- | :--- |
| Heavy desktop (no iGPU) | ~3,400–4,068 | Spilling | `100–150 tok/s` | Baseline |
| V6 tuning + stable OC (same desktop) | ~4,068 | `0 B` | **`~215 tok/s`** | `COPY_KERNELS=1`, `checkpoint-slots: 4`, `prefix-resume: nearest`, `draft-depth: adaptive`, `draft-depth-stop: 0.65`, 40-layer profile, OC |
| Clean desktop (i5-12600KF V6) | `4,649` | `0 B / 0 B` | Mean **`263.03`** / 3K code **`290.88 tok/s`** | Freeing VRAM hogs (+~600 experts, `94.6%` hit rate) |
| i5-14600K + UHD 770 (clean, 1 cable) | `5,503–5,917` | `0 B / 0 B` | Warmed mean **`255–262`** / Long **`263–277 tok/s`** | Already ~95%+ of RX 9070 XT physical ceiling |
| Static web browsing (iGPU offload) | ~4,500–5,500 | `0 B / 0 B` | **`210–250 tok/s`** | Chrome RX 9070 XT VRAM down **80%** (`1,130 → 227 MiB`) |
| Active video playback (iGPU offload) | ~4,500–4,743 | `0 B / 0 B` | **`155–190 tok/s`** | Decode on iGPU; cross-adapter frame blit costs ~70–100 tok/s |
| Hot-swap prefill (`qwen4-chat`, ~6K tok) | `4,589` | `0 B / 0 B` | **`5,589.7 tok/s`** (`TTFT 1.07s`) | Fixed RAM probe order (`472 → 5,589.7 tok/s`, **11.8×**) |

---

### What's Actually Cool About This Setup
1. **Dual-Model ~9s Hot-Swap (single 16GB card):**
   - `qwen4-worker` (`Unbound v1.4`, 40-layer profile) for coding, tools, debugging, and acting as a fast cloud-LLM subagent.
   - `qwen4-chat` (`OpenUncensored`, 40-layer profile, zero penalties `0.0/1.0`, `Default → xhigh`) for creative writing & HTML/SVG drawing.
   - `qwen4-voice` (`enable_thinking: false`, `TTFT ~111ms`) for instant voice replies.
2. **3-Way Automatic GPU Yield (`Qwen4 ↔ Hy-MT3-1.8B Translator ↔ Games`):**
   - Idle (no Qwen4, no game): `Hy-MT3-1.8B (Q8_0)` runs on **RX 9070 XT** at **`184.65 tok/s` (`0.28s` instant webpage translation)**.
   - Qwen4 request or PC game launch: Hy-MT3 yields in `<1s` and reloads as **`Q4_K_M` on 8 E-cores CPU (`20–24 tok/s`, `0 MiB` dGPU VRAM, 0 P-core contention)** without dropping browser extension requests.
   - *(Note: Intel UHD 770 only hit `5.14 tok/s` on Hy-MT3 — 8 E-cores CPU is 4.7× faster, and RX 9070 XT is 36× faster!)*
3. **Production Hardening:** `0.75 ms` `/api/state` polling, dynamic VRAM headroom, dynamic Host RAM admission budgeter (`GlobalMemoryStatusEx` + `retry_ram_oom`), 15-min idle auto-unload, and a local control dashboard.

---

### Top 5 Real Pitfalls We Hit (So You Don't Have To)
1. **Stay on Brilliance `v2026.12.14` for now.** Upstream Issue `#39` (RX 9070 XT Windows `0xD1 amdkmdag.sys` BSOD loading Qwen4) is still `OPEN` in `12.17/18/18-r2`.
2. **Do NOT enable `ngram-placement: ram`.** Qwen4's N-gram table is **`19.07 GiB`** (`48.5%` of the `.rad` file) — it overflows even 48GB RAM once you add host pool + OS + browser. Keep it on NVMe (`disk`).
3. **Check `IA CEP` & `SCHEDPOLICY` on B760 + 14600K.** Default B760 BIOS triggered `IA CEP` clock-stretching (CPU-Z multi dropped to `3,700` while reporting `5.29 GHz`), and Windows `Ultimate Performance` (`SCHEDPOLICY=1`) locked E-cores to `2.6%`.
4. **Windows `UserGpuPreferences` silently flips `Vulkan0 ↔ Vulkan1`.** If your iGPU guard locks `llama-server.exe` to `GpuPreference=1`, `-dev Vulkan0` silently lands on UHD 770 (`184.65 → 5.14 tok/s`). Whitelist it and match GPU by name.
5. **Kill the old backend BEFORE probing free RAM/VRAM on hot-swap.** Otherwise `GlobalMemoryStatusEx` under-reads free RAM by ~11 GiB and spills 1,846 experts to SSD (`5,589.7 → 472 tok/s` prefill).

Happy to answer questions about the configs, patches, or Windows dual-GPU quirks!

---

## Suggested Gallery Images & Captions
1. **`docs/screenshots/01-router-dashboard.png`** — *"Custom router dashboard (`/control`): `4,703` VRAM experts + `5,537` pinned experts, `RAM Store: 0 B`, and Chrome pushed down to `66 MiB` on RX 9070 XT via UHD 770 offload."*
2. **`docs/screenshots/02-radiance-monitor.png`** — *"Live Radiance engine monitor under active `qwen4-chat` generation: `11.8 GiB` VRAM, `100%` busy, `362 W`, `65 °C`, `8.3 s` load time."*
3. **`docs/screenshots/03-12600kf-speed-curve.png`** — *"Original i5-12600KF baseline speed curve (raw logs & sweep JSON archived in `docs/benchmarks_12600kf_raw.md`)."*
