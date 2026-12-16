/* disk.cpp -- see disk.h. */
#include "kvstream/disk.h"

#include "device/device.h"
#include "rad_internal.h"

#include <algorithm>
#include <atomic>
#include <cstring>
#include <memory>
#include <mutex>
#include <unordered_map>
#include <vector>

#if defined(_WIN32)
#  ifndef NOMINMAX
#    define NOMINMAX
#  endif
#  include <windows.h>
#else
#  include <fcntl.h>
#  include <sys/mman.h>
#  include <unistd.h>
#endif

namespace rad {

namespace {

constexpr int64_t kBounceBytes      = 32LL << 20;  /* 32 MiB pinned DMA bounce buffer */
constexpr int64_t kMainBounceBytes  = 28LL << 20;  /* 28 MiB main staging/prefill/miss bounce */
constexpr int64_t kDeferredOff      = 28LL << 20;  /* 4 MiB deferred decode writeback area */
constexpr int64_t kDeferredBytes    = 4LL << 20;
constexpr int64_t kScratchI32Count  = 65536;       /* 256 KiB pinned i32 scratch */
constexpr int64_t kResolveScratchOff = 32768;      /* upper 128 KiB reserved for kv_resolve */
constexpr int64_t kMaxCopyRanges    = 8192;        /* pinned RadCopyRange list for GPU scatter */

struct PendingWB {
    bool                 active     = false;
    int64_t              li         = 0;
    uint8_t*             layer_host = nullptr;
    std::vector<int32_t> blks;
};

struct DiskMirror {
    std::string path;
    uint8_t*    host_base         = nullptr;
    int64_t     host_bytes        = 0;
    int64_t     host_layer_stride = 0;
    int64_t     block_bytes       = 0;
    int64_t     blocks            = 0;
    int64_t     slots             = 0;
    int64_t     n_layers          = 0;

#if defined(_WIN32)
    HANDLE      h_file            = INVALID_HANDLE_VALUE;
    HANDLE      h_map             = nullptr;
#else
    int         fd                = -1;
#endif

    /* Pinned GPU-mapped bounce buffers (32.25 MiB + range table). */
    uint8_t*      bounce            = nullptr;
    int32_t*      scratch_i32       = nullptr;
    RadCopyRange* ranges            = nullptr;

    /* Host-side residency maps (per-layer, ~640 KiB at 1M context, fits in L2 cache). */
    std::vector<int32_t> h_res;        /* [n_layers * blocks], init -1 */
    std::vector<int32_t> h_slot_block; /* [n_layers * slots], init -1 */
    std::vector<int32_t> h_slot_state; /* [n_layers * slots * 2], init 0 */
    std::vector<uint8_t> h_written;    /* [n_layers * blocks], 0 = never written yet */
    int32_t              h_ctl[16]{};
    PendingWB            wb;
    bool                 resolve_in_flight = false;
    bool                 store_in_flight   = false;
    const void*          last_slot_ptr     = nullptr;
    int64_t              last_slot_T       = 0;
    int64_t              last_slot_li      = -1;
    std::vector<int32_t> cached_slot;

    std::mutex mu;
};

int flush_pending_wb(DiskMirror* dm, RadStream s, bool already_synced) {
    if (!dm || !dm->wb.active) return RAD_OK;
    if (!already_synced && s) {
        const int rc = rad_stream_sync(s);
        if (rc < 0) return rc;
    }
    const int64_t bbytes = dm->block_bytes;
    const int64_t blocks = dm->blocks;
    uint8_t* const layer_wr = dm->h_written.data() + dm->wb.li * blocks;
    const uint8_t* const src = dm->bounce + kDeferredOff;
    for (size_t u = 0; u < dm->wb.blks.size(); ++u) {
        const int32_t b = dm->wb.blks[u];
        std::memcpy(dm->wb.layer_host + (int64_t)b * bbytes,
                    src + (int64_t)u * bbytes, (size_t)bbytes);
        layer_wr[b] = 1;
    }
    dm->wb.active = false;
    dm->wb.blks.clear();
    return RAD_OK;
}

std::atomic<int> g_disk_count{0};
std::mutex       g_reg_mu;
std::vector<std::unique_ptr<DiskMirror>> g_mirrors;

DiskMirror* find_mirror_locked(const void* ptr, int64_t* layer_out = nullptr) {
    if (!ptr) return nullptr;
    const uintptr_t addr = reinterpret_cast<uintptr_t>(ptr);
    for (auto& up : g_mirrors) {
        const uintptr_t lo = reinterpret_cast<uintptr_t>(up->host_base);
        const uintptr_t hi = lo + (uintptr_t)up->host_bytes;
        if (addr >= lo && addr < hi) {
            if (layer_out) {
                const int64_t off = (int64_t)(addr - lo);
                *layer_out = up->host_layer_stride > 0 ? off / up->host_layer_stride : 0;
            }
            return up.get();
        }
    }
    return nullptr;
}

DiskMirror* find_mirror(const void* ptr, int64_t* layer_out = nullptr) {
    if (g_disk_count.load(std::memory_order_acquire) <= 0 || !ptr) return nullptr;
    std::lock_guard<std::mutex> lk(g_reg_mu);
    return find_mirror_locked(ptr, layer_out);
}

int64_t param_int(const RadArgs* a, const char* name, int64_t def) {
    if (!a || !a->p) return def;
    for (int i = 0; i < a->n_p; ++i) {
        if (a->p[i].key && std::strcmp(a->p[i].key, name) == 0) {
            return (a->p[i].kind == RAD_P_INT || a->p[i].kind == RAD_P_RANGE) ? (int64_t)a->p[i].ival : def;
        }
    }
    return def;
}

inline int32_t heat_up(int32_t h)   { return h < 0 ? 1 : (h < 3 ? h + 1 : 3); }
inline int32_t heat_down(int32_t h) { return h > 0 ? (h >> 1) : 0; }

#if defined(_WIN32)
std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return {};
    const int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), (int)s.size(), nullptr, 0);
    std::wstring w((size_t)n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), (int)s.size(), w.data(), n);
    return w;
}
#endif

/* Thunk table for up to 8 distinct GPU streamed-store kernels. */
struct StoreThunkSlot {
    RadLaunchFn fn       = nullptr;
    bool        is_fused = false;
};

constexpr int kMaxStoreThunks = 8;
std::mutex     g_thunk_mu;
StoreThunkSlot g_thunks[kMaxStoreThunks];
int            g_n_thunks = 0;

int disk_store_exec(const RadArgs* a, RadStream s, RadLaunchFn real_fn, bool is_fused) {
    if (!a || !real_fn) return RAD_E_INVAL;
    const int idx_slot = is_fused ? 10 : 2;
    const int idx_kv   = is_fused ? 11 : 3;
    const int idx_res  = is_fused ? 12 : 4;
    const int idx_host = is_fused ? 13 : 5;
    if (a->n_t <= idx_host) return RAD_E_INVAL;

    const RadTensor& t_slot = a->t[idx_slot];
    const RadTensor& t_kv   = a->t[idx_kv];
    const RadTensor& t_host = a->t[idx_host];
    int64_t li = 0;
    DiskMirror* dm = find_mirror(t_host.data, &li);
    if (!dm || li < 0 || li >= dm->n_layers) {
        return real_fn(a, s);
    }

    const int64_t T = t_slot.shape[0];
    if (T <= 0) return real_fn(a, s);
    const int64_t bs = param_int(a, "block_size", 0);
    if (bs <= 0) return RAD_E_SHAPE;
    const int64_t bbytes = dm->block_bytes;
    const int64_t blocks = dm->blocks;
    const int64_t max_u  = kMainBounceBytes / bbytes;
    if (max_u <= 0) return RAD_E_NOMEM;

    std::lock_guard<std::mutex> lk(dm->mu);

    /* Layout inside lower half of pinned scratch_i32 (32768 ints = 128 KiB):
     *   [0 .. T-1]         : slot_in (copied from GPU)
     *   [T .. 2T-1]        : slot_remap (passed to GPU kernel)
     *   [2T .. 2T+max_u-1] : res_remap  (passed to GPU kernel) */
    if (2 * T + max_u > kResolveScratchOff) {
        RAD_ERR("kvstream disk store: T=%lld exceeds scratch capacity", (long long)T);
        return RAD_E_NOMEM;
    }
    int32_t* const slot_in    = dm->scratch_i32;
    int32_t* const slot_remap = dm->scratch_i32 + T;
    int32_t* const res_remap  = dm->scratch_i32 + 2 * T;

    /* 1. Copy slot[0..T-1] from GPU -> pinned host and sync only on layer 0 or when
     *    any prior store/WB is still in flight or slot metadata changed. On layers 1..N-1
     *    of a decode step, kv_resolve(li-1) already synced and drained real_fn(li-1) + wb,
     *    and slot_mapping is read-only across all layers of the step. */
    const bool reuse_slot =
        !dm->wb.active && !dm->store_in_flight &&
        li > 0 && dm->last_slot_li >= 0 && li > dm->last_slot_li &&
        t_slot.data == dm->last_slot_ptr && T == dm->last_slot_T &&
        (int64_t)dm->cached_slot.size() == T;
    int rc = RAD_OK;
    if (!reuse_slot) {
        rc = rad_memcpy_async(slot_in, t_slot.data, T * (int64_t)sizeof(int32_t), s);
        if (rc < 0) return rc;
        rc = rad_stream_sync(s);
        if (rc < 0) return rc;
        dm->resolve_in_flight = false;
        dm->store_in_flight   = false;
        rc = flush_pending_wb(dm, s, /*already_synced=*/true);
        if (rc < 0) return rc;
        dm->cached_slot.assign(slot_in, slot_in + T);
        dm->last_slot_ptr = t_slot.data;
        dm->last_slot_T   = T;
    }
    dm->last_slot_li = li;
    const int32_t* const slot_src = dm->cached_slot.data();

    /* 2. Collect unique valid block IDs touched by this batch. */
    thread_local std::vector<int32_t> uniq_blks;
    thread_local std::unordered_map<int32_t, int32_t> blk_to_u;
    uniq_blks.clear();
    blk_to_u.clear();

    for (int64_t t = 0; t < T; ++t) {
        const int32_t sl = slot_src[t];
        if (sl < 0) {
            slot_remap[t] = -1;
            continue;
        }
        const int32_t b   = (int32_t)((uint32_t)sl / (uint32_t)bs);
        const int32_t off = (int32_t)((uint32_t)sl % (uint32_t)bs);
        if (b < 0 || b >= blocks) {
            slot_remap[t] = -1;
            continue;
        }
        auto it = blk_to_u.find(b);
        int32_t u = -1;
        if (it == blk_to_u.end()) {
            u = (int32_t)uniq_blks.size();
            if (u >= max_u) {
                RAD_ERR("kvstream disk store: %lld unique blocks exceed %lld-block bounce buffer",
                        (long long)u + 1, (long long)max_u);
                return RAD_E_NOMEM;
            }
            uniq_blks.push_back(b);
            blk_to_u.emplace(b, u);
        } else {
            u = it->second;
        }
        slot_remap[t] = u * (int32_t)bs + off;
    }

    const int64_t U = (int64_t)uniq_blks.size();
    if (U == 0 && !is_fused) return RAD_OK;

    /* Detect whether kv_cache is the 1-layer Stage view (shape[0] == blocks > slots).
     * On Stage view, store_stage_identity writes the stage right after us, so res_remap must be -1
     * to avoid writing to an unrelated ring-slot index inside the stage buffer. */
    const bool is_stage_view = (t_kv.shape[0] == blocks && dm->slots < blocks);
    const uint8_t* const layer_host = static_cast<const uint8_t*>(t_host.data);
    const int32_t* const layer_res  = dm->h_res.data() + li * blocks;
    uint8_t*       const layer_wr   = dm->h_written.data() + li * blocks;

    const int64_t U_kernel = U > 0 ? U : 1;
    const bool defer_wb = (U > 0 && !is_stage_view && U * bbytes <= kDeferredBytes);
    uint8_t* const bounce_area = defer_wb ? (dm->bounce + kDeferredOff) : dm->bounce;
    if (!defer_wb && dm->resolve_in_flight) {
        rc = rad_stream_sync(s);
        if (rc < 0) return rc;
        dm->resolve_in_flight = false;
        dm->store_in_flight   = false;
    }
    if (U == 0) {
        res_remap[0] = -1;
    } else {
        for (int64_t u = 0; u < U; ++u) {
            const int32_t b = uniq_blks[(size_t)u];
            res_remap[u] = is_stage_view ? -1 : layer_res[b];
            uint8_t* dst = bounce_area + u * bbytes;
            if (layer_wr[b]) {
                std::memcpy(dst, layer_host + (int64_t)b * bbytes, (size_t)bbytes);
            } else {
                std::memset(dst, 0, (size_t)bbytes);
            }
        }
    }
    rad_dev_host_wrote();

    /* 3. Build modified RadArgs pointing slot/res/host to GPU-mapped pinned bounce memory. */
    RadTensor mod_t[MAX_OPERANDS];
    const int nt = std::min(a->n_t, (int)MAX_OPERANDS);
    for (int i = 0; i < nt; ++i) mod_t[i] = a->t[i];
    mod_t[idx_slot].data     = slot_remap;
    mod_t[idx_res].data      = res_remap;
    mod_t[idx_res].shape[0]  = U_kernel;
    mod_t[idx_host].data     = bounce_area;
    mod_t[idx_host].shape[0] = U_kernel;

    RadArgs mod_a = *a;
    mod_a.t = mod_t;

    /* 4. Launch unmodified GPU kernel at full speed (QK-norm, RoPE, quant/rot, ring write). */
    rc = real_fn(&mod_a, s);
    if (rc < 0) return rc;
    if (U == 0) {
        dm->store_in_flight = true;
        return RAD_OK;
    }

    /* 5. On decode (small U), defer writeback until kv_resolve's sync to avoid a pipeline stall! */
    if (defer_wb) {
        dm->store_in_flight = true;
        dm->wb.active     = true;
        dm->wb.li         = li;
        dm->wb.layer_host = static_cast<uint8_t*>(t_host.data);
        dm->wb.blks       = uniq_blks;
        return RAD_OK;
    }

    /* Prefill / large store: sync now and commit to NVMe MapViewOfFile. */
    rc = rad_stream_sync(s);
    if (rc < 0) return rc;
    dm->resolve_in_flight = false;
    dm->store_in_flight   = false;
    uint8_t* const layer_host_w = static_cast<uint8_t*>(t_host.data);
    for (int64_t u = 0; u < U; ++u) {
        const int32_t b = uniq_blks[(size_t)u];
        std::memcpy(layer_host_w + (int64_t)b * bbytes, bounce_area + u * bbytes, (size_t)bbytes);
        layer_wr[b] = 1;
    }
    return RAD_OK;
}

template <int Slot>
int store_thunk_fn(const RadArgs* a, RadStream s) {
    return disk_store_exec(a, s, g_thunks[Slot].fn, g_thunks[Slot].is_fused);
}

constexpr RadLaunchFn kThunkTable[kMaxStoreThunks] = {
    &store_thunk_fn<0>, &store_thunk_fn<1>, &store_thunk_fn<2>, &store_thunk_fn<3>,
    &store_thunk_fn<4>, &store_thunk_fn<5>, &store_thunk_fn<6>, &store_thunk_fn<7>,
};

}  /* namespace */

bool kvstream_disk_active() {
    return g_disk_count.load(std::memory_order_acquire) > 0;
}

bool kvstream_is_disk(const void* ptr) {
    return find_mirror(ptr) != nullptr;
}

uint8_t* kvstream_disk_alloc(const std::string& path, int64_t host_bytes,
                             int64_t host_layer_stride, int64_t block_bytes,
                             int64_t blocks, int64_t slots, int64_t n_layers,
                             MemAllocator& host_alloc) {
    if (host_bytes <= 0 || block_bytes <= 0 || blocks <= 0 || slots <= 0 || n_layers <= 0)
        return nullptr;

    auto dm = std::make_unique<DiskMirror>();
    dm->path              = path;
    dm->host_bytes        = host_bytes;
    dm->host_layer_stride = host_layer_stride;
    dm->block_bytes       = block_bytes;
    dm->blocks            = blocks;
    dm->slots             = slots;
    dm->n_layers          = n_layers;

#if defined(_WIN32)
    const std::wstring wpath = utf8_to_wide(path);
    /* Recreate cleanly so NTFS guarantees zero-filled pages with instant startup. */
    dm->h_file = CreateFileW(wpath.c_str(), GENERIC_READ | GENERIC_WRITE,
                             FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, CREATE_ALWAYS,
                             FILE_ATTRIBUTE_NORMAL | FILE_FLAG_RANDOM_ACCESS, nullptr);
    if (dm->h_file == INVALID_HANDLE_VALUE) {
        RAD_ERR("kvstream disk: CreateFileW('%s') failed (err=%lu)",
                path.c_str(), (unsigned long)GetLastError());
        return nullptr;
    }
    LARGE_INTEGER sz{};
    sz.QuadPart = host_bytes;
    if (!SetFilePointerEx(dm->h_file, sz, nullptr, FILE_BEGIN) || !SetEndOfFile(dm->h_file)) {
        RAD_ERR("kvstream disk: SetEndOfFile('%s', %lld) failed (err=%lu)",
                path.c_str(), (long long)host_bytes, (unsigned long)GetLastError());
        CloseHandle(dm->h_file);
        return nullptr;
    }
    dm->h_map = CreateFileMappingW(dm->h_file, nullptr, PAGE_READWRITE,
                                   (DWORD)(host_bytes >> 32), (DWORD)(host_bytes & 0xFFFFFFFFULL),
                                   nullptr);
    if (!dm->h_map) {
        RAD_ERR("kvstream disk: CreateFileMappingW('%s') failed (err=%lu)",
                path.c_str(), (unsigned long)GetLastError());
        CloseHandle(dm->h_file);
        return nullptr;
    }
    dm->host_base = static_cast<uint8_t*>(
        MapViewOfFile(dm->h_map, FILE_MAP_ALL_ACCESS, 0, 0, (SIZE_T)host_bytes));
    if (!dm->host_base) {
        RAD_ERR("kvstream disk: MapViewOfFile('%s', %lld) failed (err=%lu)",
                path.c_str(), (long long)host_bytes, (unsigned long)GetLastError());
        CloseHandle(dm->h_map);
        CloseHandle(dm->h_file);
        return nullptr;
    }
#else
    dm->fd = ::open(path.c_str(), O_RDWR | O_CREAT | O_TRUNC, 0600);
    if (dm->fd < 0 || ::ftruncate(dm->fd, (off_t)host_bytes) != 0) {
        if (dm->fd >= 0) ::close(dm->fd);
        return nullptr;
    }
    void* p = ::mmap(nullptr, (size_t)host_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, dm->fd, 0);
    if (p == MAP_FAILED) {
        ::close(dm->fd);
        return nullptr;
    }
    dm->host_base = static_cast<uint8_t*>(p);
#endif

    dm->bounce = static_cast<uint8_t*>(host_alloc.alloc(kBounceBytes, RAD_MEM_HOST_MAPPED));
    dm->scratch_i32 = static_cast<int32_t*>(
        host_alloc.alloc(kScratchI32Count * (int64_t)sizeof(int32_t), RAD_MEM_HOST_MAPPED));
    dm->ranges = static_cast<RadCopyRange*>(
        host_alloc.alloc(kMaxCopyRanges * (int64_t)sizeof(RadCopyRange), RAD_MEM_HOST_MAPPED));
    if (!dm->bounce || !dm->scratch_i32 || !dm->ranges) {
        RAD_ERR("kvstream disk: failed to allocate %lld MiB pinned bounce buffer",
                (long long)(kBounceBytes >> 20));
        if (dm->bounce) host_alloc.free(dm->bounce, RAD_MEM_HOST_MAPPED);
        if (dm->scratch_i32) host_alloc.free(dm->scratch_i32, RAD_MEM_HOST_MAPPED);
        if (dm->ranges) host_alloc.free(dm->ranges, RAD_MEM_HOST_MAPPED);
#if defined(_WIN32)
        UnmapViewOfFile(dm->host_base);
        CloseHandle(dm->h_map);
        CloseHandle(dm->h_file);
#else
        ::munmap(dm->host_base, (size_t)dm->host_bytes);
        ::close(dm->fd);
#endif
        return nullptr;
    }

    dm->h_res.assign((size_t)(n_layers * blocks), -1);
    dm->h_slot_block.assign((size_t)(n_layers * slots), -1);
    dm->h_slot_state.assign((size_t)(n_layers * slots * 2), 0);
    dm->h_written.assign((size_t)(n_layers * blocks), 0);
    std::memset(dm->h_ctl, 0, sizeof(dm->h_ctl));

    uint8_t* base = dm->host_base;
    {
        std::lock_guard<std::mutex> lk(g_reg_mu);
        g_mirrors.push_back(std::move(dm));
        g_disk_count.fetch_add(1, std::memory_order_release);
    }
    RAD_INFO("kvstream disk: mapped %s on NVMe '%s' (%lld layers x %lld blocks x %lld B; "
             "0 B mirror pinned, 32 MiB bounce pinned)",
             humanb(host_bytes).c_str(), path.c_str(),
             (long long)n_layers, (long long)blocks, (long long)block_bytes);
    return base;
}

void kvstream_disk_free(uint8_t* host_base, MemAllocator& host_alloc) {
    if (!host_base) return;
    std::unique_ptr<DiskMirror> owned;
    {
        std::lock_guard<std::mutex> lk(g_reg_mu);
        for (auto it = g_mirrors.begin(); it != g_mirrors.end(); ++it) {
            if ((*it)->host_base == host_base) {
                owned = std::move(*it);
                g_mirrors.erase(it);
                g_disk_count.fetch_sub(1, std::memory_order_release);
                break;
            }
        }
    }
    if (!owned) return;
    if (owned->bounce) host_alloc.free(owned->bounce, RAD_MEM_HOST_MAPPED);
    if (owned->scratch_i32) host_alloc.free(owned->scratch_i32, RAD_MEM_HOST_MAPPED);
    if (owned->ranges) host_alloc.free(owned->ranges, RAD_MEM_HOST_MAPPED);
#if defined(_WIN32)
    if (owned->host_base) UnmapViewOfFile(owned->host_base);
    if (owned->h_map) CloseHandle(owned->h_map);
    if (owned->h_file != INVALID_HANDLE_VALUE) CloseHandle(owned->h_file);
    if (!owned->path.empty()) DeleteFileW(utf8_to_wide(owned->path).c_str());
#else
    if (owned->host_base) ::munmap(owned->host_base, (size_t)owned->host_bytes);
    if (owned->fd >= 0) ::close(owned->fd);
    if (!owned->path.empty()) ::unlink(owned->path.c_str());
#endif
}

void kvstream_disk_reset_maps(const uint8_t* host_base, bool reset_ctl) {
    DiskMirror* dm = find_mirror(host_base);
    if (!dm) return;
    std::lock_guard<std::mutex> lk(dm->mu);
    if (!reset_ctl && dm->wb.active) {
        (void)flush_pending_wb(dm, nullptr, /*already_synced=*/true);
    }
    dm->wb.active = false;
    dm->wb.blks.clear();
    dm->resolve_in_flight = false;
    dm->store_in_flight   = false;
    dm->last_slot_li      = -1;
    dm->last_slot_ptr     = nullptr;
    std::fill(dm->h_res.begin(), dm->h_res.end(), -1);
    std::fill(dm->h_slot_block.begin(), dm->h_slot_block.end(), -1);
    std::fill(dm->h_slot_state.begin(), dm->h_slot_state.end(), 0);
    if (reset_ctl) {
        std::fill(dm->h_written.begin(), dm->h_written.end(), 0);
        std::memset(dm->h_ctl, 0, sizeof(dm->h_ctl));
    }
}

int kvstream_disk_stage_copy(const void* src_mmap, void* dst_gpu, int64_t bytes, RadStream s) {
    if (bytes <= 0) return RAD_OK;
    DiskMirror* dm = find_mirror(src_mmap);
    if (!dm) return rad_memcpy_async(dst_gpu, src_mmap, bytes, s);

    std::lock_guard<std::mutex> lk(dm->mu);
    dm->last_slot_li  = -1;
    dm->last_slot_ptr = nullptr;
    if (const int rc = flush_pending_wb(dm, s, /*already_synced=*/false); rc < 0) return rc;
    if (dm->resolve_in_flight || dm->store_in_flight) {
        const int rc = rad_stream_sync(s);
        if (rc < 0) return rc;
        dm->resolve_in_flight = false;
        dm->store_in_flight   = false;
    }
    const uint8_t* src = static_cast<const uint8_t*>(src_mmap);
    uint8_t*       dst = static_cast<uint8_t*>(dst_gpu);
    int64_t off = 0;
    while (off < bytes) {
        const int64_t chunk = std::min(bytes - off, kMainBounceBytes);
        std::memcpy(dm->bounce, src + off, (size_t)chunk);
        rad_dev_host_wrote();
        int rc = rad_memcpy_async(dst + off, dm->bounce, chunk, s);
        if (rc < 0) return rc;
        rc = rad_stream_sync(s);
        if (rc < 0) return rc;
        off += chunk;
    }
    return RAD_OK;
}

int kvstream_disk_resolve_launch(const RadArgs* a, RadStream s) {
    if (!a || a->n_t < 8) return RAD_E_INVAL;
    const RadTensor* sel  = &a->t[0];
    const RadTensor* nsel = &a->t[1];
    const RadTensor* ctl  = &a->t[5];
    const RadTensor* host = &a->t[6];
    const RadTensor* pool = &a->t[7];

    const int64_t M      = sel->shape[0];
    const int64_t blocks = param_int(a, "blocks", 0);
    const int64_t pitch  = param_int(a, "sel_pitch", 0);
    const int64_t bbytes = param_int(a, "block_bytes", 0);
    if (M <= 0 || blocks <= 0 || pitch <= 0 || bbytes <= 0) return RAD_E_SHAPE;

    int64_t li = 0;
    DiskMirror* dm = find_mirror(host->data, &li);
    if (!dm || li < 0 || li >= dm->n_layers) return RAD_E_STATE;
    const int64_t slots = dm->slots;
    if (blocks != dm->blocks || bbytes != dm->block_bytes) return RAD_E_SHAPE;

    std::lock_guard<std::mutex> lk(dm->mu);

    const int64_t sel_n = M * pitch;
    if (kResolveScratchOff + M + sel_n + 16 > kScratchI32Count) return RAD_E_NOMEM;
    int32_t* const h_nsel = dm->scratch_i32 + kResolveScratchOff;
    int32_t* const h_sel  = dm->scratch_i32 + kResolveScratchOff + M;
    int32_t* const h_ctlp = dm->scratch_i32 + kResolveScratchOff + M + sel_n;

    /* 1. Copy nsel & sel from GPU -> pinned scratch and sync (drains prior deferred store WB!). */
    int rc = rad_memcpy_async(h_nsel, nsel->data, M * (int64_t)sizeof(int32_t), s);
    if (rc < 0) return rc;
    rc = rad_memcpy_async(h_sel, sel->data, sel_n * (int64_t)sizeof(int32_t), s);
    if (rc < 0) return rc;
    rc = rad_stream_sync(s);
    if (rc < 0) return rc;
    dm->resolve_in_flight = false;
    dm->store_in_flight   = false;
    rc = flush_pending_wb(dm, s, /*already_synced=*/true);
    if (rc < 0) return rc;

    /* 2. Exact ref_kv_resolve CLOCK algorithm on host-cached maps (CPU L2, ~2 us). */
    int32_t* const R  = dm->h_res.data()        + li * blocks;
    int32_t* const SB = dm->h_slot_block.data() + li * slots;
    int32_t* const ST = dm->h_slot_state.data() + li * slots * 2;
    uint8_t* const WR = dm->h_written.data()    + li * blocks;
    int32_t* const C  = dm->h_ctl;

    thread_local std::vector<int64_t> off_v;
    thread_local std::vector<int32_t> ent_v;
    thread_local std::vector<int32_t> miss;
    off_v.clear();
    ent_v.clear();
    miss.clear();

    for (int64_t q = 0; q < M; ++q) {
        const int64_t n = h_nsel[q];
        if (n < 0 || n > pitch) return RAD_E_SHAPE;
        for (int64_t i = 0; i < n; ++i) {
            const int32_t b = h_sel[q * pitch + i];
            if (b < 0 || b >= blocks) return RAD_E_INVAL;
            off_v.push_back(q * pitch + i);
            ent_v.push_back(b);
        }
    }

    const int32_t epoch = (int32_t)((uint32_t)C[0] + 1u);
    int64_t used = 0;
    for (size_t e = 0; e < ent_v.size(); ++e) {
        const int32_t b  = ent_v[e];
        const int32_t sl = R[b];
        if (sl >= 0) {
            if (ST[sl * 2] != epoch) {
                ST[sl * 2]     = epoch;
                ST[sl * 2 + 1] = heat_up(ST[sl * 2 + 1]);
                ++used;
            }
        } else if (sl == -1) {
            R[b] = -2;
            miss.push_back(b);
        }
    }
    const int64_t lookups = (int64_t)ent_v.size();
    int64_t hand   = C[1];
    int64_t placed = 0;
    bool overflow  = false;
    if (!miss.empty()) {
        std::sort(miss.begin(), miss.end());

        int64_t free_left = 0;
        for (int64_t sl = 0; sl < slots; ++sl)
            if (SB[sl] < 0 && ST[sl * 2] != epoch) ++free_left;

        for (size_t k = 0; k < miss.size(); ++k) {
            const int32_t b = miss[k];
            int64_t victim = -1;
            if ((int64_t)b < slots && ST[(int64_t)b * 2] != epoch && (SB[b] < 0 || SB[b] == b))
                victim = b;
            if (victim < 0 && free_left > 0) {
                int64_t h = hand;
                for (int64_t scanned = 0; scanned < slots; ++scanned) {
                    const int64_t sl = h;
                    h = h + 1 == slots ? 0 : h + 1;
                    if (ST[sl * 2] == epoch) continue;
                    if (SB[sl] >= 0) continue;
                    victim = sl;
                    hand   = h;
                    break;
                }
                if (victim < 0) free_left = 0;
            }
            if (victim < 0) {
                for (int64_t scanned = 0; scanned < 3 * slots; ++scanned) {
                    const int64_t sl = hand;
                    hand = hand + 1 == slots ? 0 : hand + 1;
                    if (ST[sl * 2] == epoch) continue;
                    if (SB[sl] >= 0 && ST[sl * 2 + 1] > 0) {
                        ST[sl * 2 + 1] = heat_down(ST[sl * 2 + 1]);
                        continue;
                    }
                    victim = sl;
                    break;
                }
            }
            if (victim < 0) { overflow = true; break; }
            if (SB[victim] < 0 && free_left > 0) --free_left;
            if (SB[victim] >= 0) R[SB[victim]] = -1;
            SB[victim]         = b;
            ST[victim * 2]     = epoch;
            ST[victim * 2 + 1] = heat_up(ST[victim * 2 + 1]);
            R[b]               = (int32_t)victim;
            ++placed;
            ++used;
        }
        for (size_t k = (size_t)placed; k < miss.size(); ++k) R[miss[k]] = -1;
    }

    /* 3. Copy ONLY missed blocks from MapViewOfFile -> pinned bounce -> GPU pool. */
    const uint8_t* const hb = static_cast<const uint8_t*>(host->data);
    uint8_t*       const pb = static_cast<uint8_t*>(pool->data);
    const int64_t max_batch = std::min<int64_t>(
        kMaxCopyRanges, std::max<int64_t>(1, kMainBounceBytes / bbytes));
    int64_t idx = 0;
    while (idx < placed) {
        const int64_t n = std::min(placed - idx, max_batch);
        for (int64_t j = 0; j < n; ) {
            const int32_t b = miss[(size_t)(idx + j)];
            uint8_t* dst = dm->bounce + j * bbytes;
            int64_t run = 1;
            if (WR[b]) {
                while (j + run < n) {
                    const int32_t nb = miss[(size_t)(idx + j + run)];
                    if (nb != b + run || !WR[nb]) break;
                    ++run;
                }
                std::memcpy(dst, hb + (int64_t)b * bbytes, (size_t)(run * bbytes));
            } else {
                while (j + run < n && !WR[miss[(size_t)(idx + j + run)]]) {
                    ++run;
                }
                std::memset(dst, 0, (size_t)(run * bbytes));
            }
            j += run;
        }
        int n_ranges = 0;
        for (int64_t j = 0; j < n; ) {
            const int32_t start_sl = R[miss[(size_t)(idx + j)]];
            int64_t run = 1;
            while (j + run < n && R[miss[(size_t)(idx + j + run)]] == start_sl + run) {
                ++run;
            }
            dm->ranges[n_ranges++] = RadCopyRange{
                j * bbytes,
                (int64_t)start_sl * bbytes,
                run * bbytes
            };
            j += run;
        }
        rad_dev_host_wrote();
        if (n_ranges == 1) {
            rc = rad_memcpy_async(pb + dm->ranges[0].dst, dm->bounce + dm->ranges[0].src,
                                  dm->ranges[0].bytes, s);
        } else if (n_ranges > 1) {
            rc = rad_memcpy_ranges_async(pb, dm->bounce, 0, dm->ranges, n_ranges, s);
        }
        if (rc < 0) return rc;
        if (idx + n < placed) {
            rc = rad_stream_sync(s);
            if (rc < 0) return rc;
            dm->resolve_in_flight = false;
            dm->store_in_flight   = false;
        }
        idx += n;
    }

    /* 4. Rewrite sel entries and copy back to GPU only if any entry changed. */
    bool sel_changed = false;
    for (size_t e = 0; e < ent_v.size(); ++e) {
        const int32_t sl = R[ent_v[e]];
        const int32_t nv = sl >= 0 ? sl : 0;
        if (h_sel[off_v[e]] != nv) {
            h_sel[off_v[e]] = nv;
            sel_changed = true;
        }
    }

    const int64_t uni = used + (int64_t)miss.size() - placed;
    C[0] = epoch;
    C[1] = (int32_t)hand;
    C[2] = (int32_t)placed;
    if (overflow) C[3] = 1;
    if (uni > C[10]) C[10] = (int32_t)uni;
    if (placed > C[11]) C[11] = (int32_t)placed;
    if ((int64_t)miss.size() > C[12]) C[12] = (int32_t)miss.size();
    uint64_t* const ctr = reinterpret_cast<uint64_t*>(C + 4);
    ctr[0] += (uint64_t)placed;
    ctr[1] += (uint64_t)lookups;
    ctr[2] += 1u;

    const bool sync_ctl = placed > 0 || overflow || (ctr[2] & 15u) == 0u;
    if (sel_changed || sync_ctl) {
        if (sync_ctl) std::memcpy(h_ctlp, C, 16 * sizeof(int32_t));
        rad_dev_host_wrote();
        if (sel_changed) {
            rc = rad_memcpy_async(sel->data, h_sel, sel_n * (int64_t)sizeof(int32_t), s);
            if (rc < 0) return rc;
        }
        if (sync_ctl) {
            rc = rad_memcpy_async(ctl->data, h_ctlp, 16 * (int64_t)sizeof(int32_t), s);
            if (rc < 0) return rc;
        }
    }
    if (placed > 0 || sel_changed || sync_ctl)
        dm->resolve_in_flight = true;
    return RAD_OK;
}

RadLaunchFn kvstream_disk_store_thunk(RadLaunchFn real_gpu_fn, bool is_fused) {
    std::lock_guard<std::mutex> lk(g_thunk_mu);
    for (int i = 0; i < g_n_thunks; ++i) {
        if (g_thunks[i].fn == real_gpu_fn && g_thunks[i].is_fused == is_fused)
            return kThunkTable[i];
    }
    if (g_n_thunks >= kMaxStoreThunks) {
        RAD_ERR("kvstream disk: exceeded %d store thunk slots", kMaxStoreThunks);
        return nullptr;
    }
    const int slot = g_n_thunks++;
    g_thunks[slot] = StoreThunkSlot{ real_gpu_fn, is_fused };
    return kThunkTable[slot];
}

}  /* namespace rad */
