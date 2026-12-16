/* disk.h -- NVMe memory-mapped host mirror for streamed KV groups (0 bytes pinned RAM for the
 * mirror itself; uses a small 32 MiB pinned DMA bounce buffer + host-side residency maps). */
#pragma once

#include "rad_abi.h"
#include "mem/pools.h"

#include <cstdint>
#include <string>

namespace rad {

/* Fast lock-free check: true iff at least one disk-backed KV mirror is active. */
bool kvstream_disk_active();

/* True iff `ptr` points inside any registered disk-backed KV mirror [host_base, host_base + bytes). */
bool kvstream_is_disk(const void* ptr);

/* Create/map an NVMe-backed mirror file of `host_bytes` and allocate a small pinned bounce buffer.
 * Returns the mapped base pointer on success, or nullptr on failure. */
uint8_t* kvstream_disk_alloc(const std::string& path, int64_t host_bytes,
                             int64_t host_layer_stride, int64_t block_bytes,
                             int64_t blocks, int64_t slots, int64_t n_layers,
                             MemAllocator& host_alloc);

/* Unmap, close and delete the NVMe-backed mirror file and free its pinned bounce buffer. */
void kvstream_disk_free(uint8_t* host_base, MemAllocator& host_alloc);

/* Reset host-side residency maps (res=-1, slot_block=-1, slot_state=0; and ctl/written if reset_ctl). */
void kvstream_disk_reset_maps(const uint8_t* host_base, bool reset_ctl);

/* Chunked copy from a disk-backed mirror pointer to GPU memory via the pinned bounce buffer. */
int kvstream_disk_stage_copy(const void* src_mmap, void* dst_gpu, int64_t bytes, RadStream s);

/* Host-domain drop-in replacement for GPU `kv_resolve` when operand 6 (`host`) is disk-backed. */
int kvstream_disk_resolve_launch(const RadArgs* a, RadStream s);

/* Returns a static C function pointer thunk that wraps the real GPU `kv_store_streamed` or
 * `qk_norm_rope_gate_kv_store_streamed` kernel via the pinned bounce buffer. */
RadLaunchFn kvstream_disk_store_thunk(RadLaunchFn real_gpu_fn, bool is_fused);

}  /* namespace rad */
