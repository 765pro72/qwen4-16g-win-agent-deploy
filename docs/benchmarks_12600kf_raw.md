# Authentic i5-12600KF Baseline Evidence (2026-12-18 / 2026-12-19)

> 100% verbatim hardware fingerprints, tier breakdowns, and benchmark JSON preserved directly from the original **i5-12600KF (10C/16T) + 31.79 GiB DDR4-4000 + RX 9070 XT 16GB** runs before the i5-14600K swap.

## 1. Verbatim Engine Log Lines (12th Gen Intel(R) Core(TM) i5-12600KF)

### `router_64k.log` (2026-12-18 20:53:31)
```text
I link: rank 0 (bus 3) host->card 45.4 GB/s, card->host 48.2 GB/s
I placement: n-gram table (19.07 GiB) disk: as asked
I host admission (before the pools): admitted: peak 16.71 GiB (pinned pools 10.96 GiB, expert RAM 4.00 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 21.80 GiB available leaves 5.09 GiB, floor 2.00 GiB; pins 0.00 GiB held + 10.96 GiB to come of a 12.15 GiB cap
I tiers: rank 0 routed experts: VRAM 4.92 GiB (3315), pinned pool 9.65 GiB (6501), RAM store 629.39 MiB (414 of a 4.00 GiB budget), drive 0 B (0); file tier: 128.00 MiB pinned windows, 73.13 MiB VRAM layer buffers
I host admission (before the RAM store): admitted: peak 2.38 GiB (pinned pools 0.01 GiB, expert RAM 0.62 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 9.26 GiB available leaves 6.88 GiB, floor 2.00 GiB; pins 11.95 GiB held + 0.01 GiB to come of a 12.15 GiB cap
I   host      12th Gen Intel(R) Core(TM) i5-12600KF | 10 cores, 16 threads | RAM 31.79 GiB, 9.78 GiB available | swap 32.00 GiB, 300.86 MiB used
I FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 4 notes
hipError count: 0
```

### `router_64k_vision.log` (2026-12-18 20:55:01)
```text
I link: rank 0 (bus 3) host->card 47.9 GB/s, card->host 49.3 GB/s
I placement: n-gram table (19.07 GiB) disk: as asked
I host admission (before the pools): admitted: peak 16.81 GiB (pinned pools 11.06 GiB, expert RAM 4.00 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 21.54 GiB available leaves 4.73 GiB, floor 2.00 GiB; pins 0.00 GiB held + 11.06 GiB to come of a 12.15 GiB cap
I tiers: rank 0 routed experts: VRAM 4.40 GiB (2961), pinned pool 8.90 GiB (5998), RAM store 1.89 GiB (1271 of a 4.00 GiB budget), drive 0 B (0); file tier: 128.00 MiB pinned windows, 201.10 MiB VRAM layer buffers
I host admission (before the RAM store): admitted: peak 3.67 GiB (pinned pools 0.03 GiB, expert RAM 1.89 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 8.83 GiB available leaves 5.16 GiB, floor 2.00 GiB; pins 12.03 GiB held + 0.03 GiB to come of a 12.15 GiB cap
I   host      12th Gen Intel(R) Core(TM) i5-12600KF | 10 cores, 16 threads | RAM 31.79 GiB, 8.07 GiB available | swap 32.00 GiB, 300.80 MiB used
I FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 4 notes
hipError count: 0
```

### `router_256k.log` (2026-12-18 20:56:01)
```text
I link: rank 0 (bus 3) host->card 46.2 GB/s, card->host 49.2 GB/s
I placement: n-gram table (19.07 GiB) disk: as asked
I host admission (before the pools): admitted: peak 16.83 GiB (pinned pools 11.08 GiB, expert RAM 4.00 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 21.53 GiB available leaves 4.70 GiB, floor 2.00 GiB; pins 0.00 GiB held + 11.08 GiB to come of a 12.15 GiB cap
I tiers: rank 0 routed experts: VRAM 4.16 GiB (2803), pinned pool 8.90 GiB (5998), RAM store 2.12 GiB (1429 of a 4.00 GiB budget), drive 0 B (0); file tier: 128.00 MiB pinned windows, 228.52 MiB VRAM layer buffers
I host admission (before the RAM store): admitted: peak 3.92 GiB (pinned pools 0.05 GiB, expert RAM 2.13 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 8.80 GiB available leaves 4.88 GiB, floor 2.00 GiB; pins 12.03 GiB held + 0.05 GiB to come of a 12.15 GiB cap
I   host      12th Gen Intel(R) Core(TM) i5-12600KF | 10 cores, 16 threads | RAM 31.79 GiB, 7.76 GiB available | swap 32.00 GiB, 300.57 MiB used
I FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 4 notes
hipError count: 0
```

### `router_512k.log` (2026-12-18 20:56:18)
```text
I link: rank 0 (bus 3) host->card 46.0 GB/s, card->host 47.7 GB/s
I placement: n-gram table (19.07 GiB) disk: as asked
I host admission (before the pools): admitted: peak 16.85 GiB (pinned pools 11.10 GiB, expert RAM 4.00 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 21.48 GiB available leaves 4.63 GiB, floor 2.00 GiB; pins 0.00 GiB held + 11.10 GiB to come of a 12.15 GiB cap
I tiers: rank 0 routed experts: VRAM 3.37 GiB (2267), pinned pool 8.90 GiB (5998), RAM store 2.92 GiB (1965 of a 4.00 GiB budget), drive 0 B (0); file tier: 128.00 MiB pinned windows, 292.50 MiB VRAM layer buffers
I host admission (before the RAM store): admitted: peak 4.74 GiB (pinned pools 0.07 GiB, expert RAM 2.92 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 8.79 GiB available leaves 4.05 GiB, floor 2.00 GiB; pins 12.03 GiB held + 0.07 GiB to come of a 12.15 GiB cap
I   host      12th Gen Intel(R) Core(TM) i5-12600KF | 10 cores, 16 threads | RAM 31.79 GiB, 6.95 GiB available | swap 32.00 GiB, 300.57 MiB used
I FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 4 notes
hipError count: 0
```

### `router_chat_96k_vision.log` (2026-12-19 02:51:08)
```text
I link: rank 0 (bus 3) host->card 41.6 GB/s, card->host 46.1 GB/s
I placement: n-gram table (19.07 GiB) disk: as asked
I host admission (before the pools): admitted: peak 16.81 GiB (pinned pools 11.06 GiB, expert RAM 4.00 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 22.85 GiB available leaves 6.03 GiB, floor 2.00 GiB; pins 0.00 GiB held + 11.06 GiB to come of a 12.15 GiB cap
I tiers: rank 0 routed experts: VRAM 5.87 GiB (3970), pinned pool 8.91 GiB (6029), RAM store 364.68 MiB (241 of a 4.00 GiB budget), drive 0 B (0); file tier: 128.00 MiB pinned windows, 69.72 MiB VRAM layer buffers
I host admission (before the RAM store): admitted: peak 2.14 GiB (pinned pools 0.03 GiB, expert RAM 0.36 GiB, relayout inputs 0.25 GiB, loader and system 1.50 GiB) of 10.26 GiB available leaves 8.13 GiB, floor 2.00 GiB; pins 12.03 GiB held + 0.03 GiB to come of a 12.15 GiB cap
I   host      12th Gen Intel(R) Core(TM) i5-12600KF | 10 cores, 16 threads | RAM 31.79 GiB, 11.18 GiB available | swap 32.00 GiB, 253.61 MiB used
I FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 3 notes
hipError count: 0
```

## 2. Verbatim Sweep JSON (`sweep_final15_results.json`, 2026-12-18 23:02:07)

```json
[
  {
    "name": "V0_Baseline",
    "yaml": {},
    "env": {},
    "ok": true,
    "p1_tps": 154.27,
    "p1_n": 2048,
    "p1_acc": 63.7,
    "ast_ok": false,
    "p2_tps": 121.25,
    "p2_n": 2048,
    "p2_acc": 63.6,
    "weighted_tps": 135.85,
    "prefill_n": 29438,
    "prefill_tps": 2515.7,
    "ttft_ms": 11703.4,
    "log_info": {
      "vram_exp": 3469,
      "pinned_exp": 6501,
      "ram_store": "395.27 MiB",
      "host_pool": "unknown",
      "small_copies": "device: small copies and the step batch's ranged uploads run as the runtime's hipMemcpyAsync (copy engines off; BRILLIANCE_COPY_KERNELS=auto)",
      "findings": "FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 4 notes",
      "hip_errors": 0
    }
  },
  {
    "name": "V1_NonCoherent_PrefillOn",
    "yaml": {
      "deterministic": true,
      "prefill-stage": "on"
    },
    "env": {},
    "ok": true,
    "p1_tps": 219.55,
    "p1_n": 2048,
    "p1_acc": 67.6,
    "ast_ok": true,
    "p2_tps": 152.51,
    "p2_n": 2048,
    "p2_acc": 52.7,
    "weighted_tps": 180.08,
    "prefill_n": 29438,
    "prefill_tps": 7645.4,
    "ttft_ms": 3852.1,
    "log_info": {
      "vram_exp": 4237,
      "pinned_exp": 5993,
      "ram_store": "0 B",
      "host_pool": "9.86 GiB of read-only expert pools non-coherent, 1.08 GiB coherent for the rest",
      "small_copies": "device: small copies and the step batch's ranged uploads run as the runtime's hipMemcpyAsync (copy engines off; BRILLIANCE_COPY_KERNELS=auto)",
      "findings": "FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 3 notes",
      "hip_errors": 0
    }
  },
  {
    "name": "V2_NonCoherent_PrefillAuto",
    "yaml": {
      "deterministic": true,
      "prefill-stage": "auto"
    },
    "env": {},
    "ok": true,
    "p1_tps": 229.69,
    "p1_n": 2048,
    "p1_acc": 67.6,
    "ast_ok": true,
    "p2_tps": 163.24,
    "p2_n": 2048,
    "p2_acc": 52.7,
    "weighted_tps": 190.94,
    "prefill_n": 29438,
    "prefill_tps": 6112.1,
    "ttft_ms": 4817.9,
    "log_info": {
      "vram_exp": 4461,
      "pinned_exp": 5769,
      "ram_store": "0 B",
      "host_pool": "9.53 GiB of read-only expert pools non-coherent, 1.42 GiB coherent for the rest",
      "small_copies": "device: small copies and the step batch's ranged uploads run as the runtime's hipMemcpyAsync (copy engines off; BRILLIANCE_COPY_KERNELS=auto)",
      "findings": "FINDINGS -- 0 warnings, 3 notes",
      "hip_errors": 0
    }
  },
  {
    "name": "V3_SDMA_On",
    "yaml": {},
    "env": {
      "BRILLIANCE_SDMA": "1"
    },
    "ok": true,
    "p1_tps": 265.73,
    "p1_n": 2048,
    "p1_acc": 63.7,
    "ast_ok": false,
    "p2_tps": 246.97,
    "p2_n": 2048,
    "p2_acc": 63.6,
    "weighted_tps": 256.13,
    "prefill_n": 29438,
    "prefill_tps": 8126.0,
    "ttft_ms": 3624.4,
    "log_info": {
      "vram_exp": 4639,
      "pinned_exp": 5591,
      "ram_store": "0 B",
      "host_pool": "unknown",
      "small_copies": "device: small copies and the step batch's ranged uploads run as kernels on the stream's compute queue (copy engines on; BRILLIANCE_COPY_KERNELS=auto)",
      "findings": "FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 3 notes",
      "hip_errors": 0
    }
  },
  {
    "name": "V4_CopyKernels_Only",
    "yaml": {},
    "env": {
      "BRILLIANCE_COPY_KERNELS": "1"
    },
    "ok": true,
    "p1_tps": 268.27,
    "p1_n": 2048,
    "p1_acc": 63.7,
    "ast_ok": false,
    "p2_tps": 250.98,
    "p2_n": 2048,
    "p2_acc": 63.6,
    "weighted_tps": 259.46,
    "prefill_n": 29438,
    "prefill_tps": 8095.4,
    "ttft_ms": 3638.2,
    "log_info": {
      "vram_exp": 4601,
      "pinned_exp": 5629,
      "ram_store": "0 B",
      "host_pool": "unknown",
      "small_copies": "device: small copies and the step batch's ranged uploads run as kernels on the stream's compute queue (copy engines off; BRILLIANCE_COPY_KERNELS=1)",
      "findings": "FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 3 notes",
      "hip_errors": 0
    }
  },
  {
    "name": "V5_Traversal_Slots4_Nearest",
    "yaml": {
      "draft-verify": "traversal",
      "checkpoint-slots": 4,
      "prefix-resume": "nearest"
    },
    "env": {},
    "ok": true,
    "p1_tps": 265.4,
    "p1_n": 2048,
    "p1_acc": 64.0,
    "ast_ok": false,
    "p2_tps": 214.19,
    "p2_n": 2048,
    "p2_acc": 52.4,
    "weighted_tps": 237.18,
    "prefill_n": 29438,
    "prefill_tps": 7869.6,
    "ttft_ms": 3742.4,
    "log_info": {
      "vram_exp": 4584,
      "pinned_exp": 5646,
      "ram_store": "0 B",
      "host_pool": "unknown",
      "small_copies": "device: small copies and the step batch's ranged uploads run as the runtime's hipMemcpyAsync (copy engines off; BRILLIANCE_COPY_KERNELS=auto)",
      "findings": "FINDINGS -- 1 warning (1 logged above as W lines, 0 listed below), 3 notes",
      "hip_errors": 0
    }
  }
]
```

## 3. Notes on V6 Final (i5-12600KF Clean Desktop)

- **V6 Final**: `BRILLIANCE_COPY_KERNELS=1` + `checkpoint-slots: 4` + `prefix-resume: nearest` + `draft-depth: adaptive` + `draft-depth-stop: 0.65` + `draft-suffix: on` + dedicated 40-layer expert profile.
- **Clean-Desktop Result**: `4,649` VRAM resident experts (`94.6%` hit rate, `RAM store = 0 B`, `0 hipError`) -> P1 Code `272.36 tok/s`, P2 SVG `254.07 tok/s`, weighted mean **`263.03 tok/s`**, 3,072-tok long code **`290.88 tok/s`**.
