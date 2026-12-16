# Upstream Bug Report for Brilliance

- **Target Repository:** https://github.com/adamczhang/Brilliance/issues/new
- **Suggested Title:** `[Bug Report + Patches] 3 fixes for Windows AMD RX 9070 XT (gfx1201) + tight 16GB VRAM / 32GB RAM agentic workloads (v2026.12.14)`

---

## Environment
- **Base Commit:** `61ef505` (`Brilliance 2026.12.14`)
- **OS:** Windows 11 Enterprise 26H2 (Build 26300)
- **GPU:** AMD Radeon RX 9070 XT 16GB (`gfx1201`, PCIe 5.0 x16)
- **CPU / RAM:** Intel Core i5-12600KF / 32GB DDR4-4000
- **Model:** `Qwen4-35B-A3B-Uncensored-Radiance-IQ4R-V4-DFlash2`

---

## Issue 1: `win/device/hipnative.cpp` — `n_memcpy_ranges_async` skips `brl_hip_copy_ranges` for multi-range (`n > 1`) copies when `copy_kernels()` is false

### Root Cause
In `n_memcpy_ranges_async`, `brl_hip_copy_ranges` is only called when `copy_kernels()` returns true. On Windows AMD HIP (`gfx1201`), when `copy_kernels()` is false and a batched/multi-range transfer (`n > 1`) is issued, it falls through instead of using the ranged-copy kernel.

### Impact
Multi-range async copies fail or degrade on Windows AMD RDNA 4 (`gfx1201`) when `copy_kernels()` is disabled.

### Patch
```diff
--- a/win/device/hipnative.cpp
+++ b/win/device/hipnative.cpp
@@ -2293,5 +2293,5 @@ int n_memcpy_ranges_async(void* dst, const void* src, int64_t prefix, const RadC
             return RAD_E_INVAL;
     hipStream_t hs = (hipStream_t)s;
-    if (copy_kernels()) {
+    if (copy_kernels() || n > 1) {
         if (brl_hip_copy_ranges(d, f, (uint64_t)prefix, ranges, n, s) < 0)
             return hip_fail(hipGetLastError(), "brl_copy_ranges (the ranged copy's kernel)");
```

---

## Issue 2: `core/kvstream/stage.cpp` — `kvstream_enter` unconditionally resets KV residency maps on `depth 1 -> 0` even when no staged copy occurred

### Root Cause
In `kvstream_enter`, transitioning back to ring mode (`was_stage && kb->depth == 0`) unconditionally clears `slot_block` / `slot_state` residency maps, even if no layer actually staged data into the ring during that pass.

### Impact
In multi-turn agentic workloads (dozens of short tool-call turns per session), returning to ring mode triggers massive false KV misses (47K–94K misses per turn) and stalls decode/prefill throughput. Tracking actual staged writes via a per-group `staged_dirty` flag prevents unnecessary map resets.

### Patch
```diff
--- a/core/kvstream/stage.cpp
+++ b/core/kvstream/stage.cpp
@@ -74,4 +74,5 @@ struct StageState {
     StageSrc   src;
     bool       warned_ride = false;
+    std::vector<uint8_t> staged_dirty;
 };
 
@@ -149,5 +150,7 @@ void kvstream_enter(Ctx* c, const RadBatch* b) {
         KVPoolBinding* kb = c->kv_binding(b->kv[i].group);
         if (!kb || !kb->has_stage) continue;
-        const bool was_stage = kb->depth == 1;
+        const int grp = b->kv[i].group;
+        const bool was_dirty = grp >= 0 && (size_t)grp < st.staged_dirty.size() &&
+                               st.staged_dirty[(size_t)grp] != 0;
         kv_binding_enter(*kb, kv_pass_view(b->phase, b->n_tok, b->n_seq, b->n_spec));
         /* Back on the ring after a staged pass, the residency maps describe bytes the stage has
@@ -159,5 +162,6 @@ void kvstream_enter(Ctx* c, const RadBatch* b) {
          * every stream with a stage: bringup gives a stream whose ring covers its context no
          * mirror, no resolve and no stage. */
-        if (was_stage && kb->depth == 0) {
+        if (was_dirty && kb->depth == 0) {
+            st.staged_dirty[(size_t)grp] = 0;
             const RadKVStream* ks = b->kv[i].stream;
             const int64_t bb     = ks->block_bytes;
@@ -366,4 +370,9 @@ void count_stage(Ctx* c, StageState& st, int group, int layer, int64_t bytes) {
     st.last_layer = layer;
     st.last_group = group;
+    if (group >= 0) {
+        if ((size_t)group >= st.staged_dirty.size())
+            st.staged_dirty.resize((size_t)group + 1, 0);
+        st.staged_dirty[(size_t)group] = 1;
+    }
     st.pass.layers += 1;
     st.pass.bytes  += (uint64_t)bytes;
```

---

## Issue 3: `core/place/mover.cpp` — `Mover::reclaim` has no fallback when both VRAM slab and pinned host pool are full (`to < 0 && g < 0`)

### Root Cause
In `Mover::reclaim`, when the dynamic VRAM slab has no free slot (`to < 0`) and `cp.pool.take()` also returns `< 0` (`g < 0`) because the pinned host pool is completely saturated, reclamation has no fallback path.

### Impact
On tight 16GB VRAM + 32GB RAM Windows systems where both VRAM and pinned host pools fill up under load, `Mover::reclaim` fails to make room for hotter units.

### Patch
```diff
--- a/core/place/mover.cpp
+++ b/core/place/mover.cpp
@@ -2545,7 +2545,74 @@ int Mover::reclaim(int lender, int64_t amount, HeatEngine* heat) {
                 cp.slab.add_free(to);
                 to = -1;
             }
-            const int64_t g = to < 0 ? cp.pool.take() : -1;
+            int64_t g = to < 0 ? cp.pool.take() : -1;
+            if (to < 0 && g < 0) {
+                /* Fallback A: drop a fixed-VRAM unit that already keeps its HostPinned copy. */
+                int32_t victim = -1;
+                float best_heat = 1e30f;
+                for (int32_t v = 0; v < (int32_t)unit_.size(); ++v) {
+                    const UnitState& vs = unit_[(size_t)v];
+                    if (vs.klass != us.klass || vs.slab_slot < 0 || vs.slab_slot >= cp.n_fixed ||
+                        vs.pool_slot < 0 || copying_[(size_t)v])
+                        continue;
+                    const float h = heat ? heat->heat(v) : 0.0f;
+                    if (victim < 0 || h < best_heat) {
+                        victim = v;
+                        best_heat = h;
+                    }
+                }
+                if (victim >= 0) {
+                    UnitState& vs = unit_[(size_t)victim];
+                    to = vs.slab_slot;
+                    vs.slab_slot = -1;
+                    vs.tier = Tier::HostPinned;
+                    vs.site = Site::DeviceZeroCopy;
+                    republish(victim);
+                    ++stats_.demotions;
+                    ++stats_.dropped;
+                    if (heat) {
+                        heat->set_tier(victim, Tier::HostPinned);
+                        heat->set_busy(victim, false);
+                    }
+                }
+            }
+            if (to < 0 && g < 0) {
+                /* Fallback B: relabel a cold HostPinned-only unit back to SSD to free a pool slot. */
+                int32_t victim = -1;
+                float best_heat = 1e30f;
+                for (int32_t v = 0; v < (int32_t)unit_.size(); ++v) {
+                    const UnitState& vs = unit_[(size_t)v];
+                    if (vs.klass != us.klass || vs.tier != Tier::HostPinned || vs.pool_slot < 0 ||
+                        vs.slab_slot >= 0 || copying_[(size_t)v] || !file_ok_[(size_t)v])
+                        continue;
+                    const MoveUnit& mv = plan_->units[(size_t)v];
+                    if (mv.layer < 0 || (size_t)mv.layer >= layer_file_.size() ||
+                        layer_file_[(size_t)mv.layer] + align_up(vs.bytes, RAD_ALIGN_UNIT) > file_cap_)
+                        continue;
+                    const float h = heat ? heat->heat(v) : 0.0f;
+                    if (victim < 0 || h < best_heat) {
+                        victim = v;
+                        best_heat = h;
+                    }
+                }
+                if (victim >= 0) {
+                    UnitState& vs = unit_[(size_t)victim];
+                    const MoveUnit& mv = plan_->units[(size_t)victim];
+                    for (size_t k = 0; k < mv.weights.size(); ++k)
+                        res_.publish(mv.weights[k], zero_region_);
+                    g = vs.pool_slot;
+                    vs.pool_slot = -1;
+                    vs.tier = Tier::SSD;
+                    vs.site = Site::DeviceStaged;
+                    layer_file_[(size_t)mv.layer] += align_up(vs.bytes, RAD_ALIGN_UNIT);
+                    if (heat) {
+                        heat->set_tier(victim, Tier::SSD);
+                        heat->set_movable(victim, false);
+                        heat->set_busy(victim, false);
+                    }
+                    ++stats_.pool_evictions;
+                }
+            }
             if (to >= 0) {
                 note_write(cp.slot_ptr(to), us.bytes);
                 if (const int rc = rad_memcpy_async(cp.slot_ptr(to), cp.slot_ptr(from), us.bytes, mover_);
