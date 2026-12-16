import json
import re
import time
import urllib.request

URL = "http://127.0.0.1:18338/v1/chat/completions"
LOG_PATH = r"E:\Brilliance\router_256k.log"


def read_log_tail_info():
    with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    vram_line = ""
    tiers_line = ""
    kv_end_lines = []
    for ln in lines:
        if "VRAM other processes" in ln:
            vram_line = ln.strip()
        elif "tiers: rank 0" in ln:
            tiers_line = ln.strip()
        elif "kv streaming: group 'kv_attn' request end:" in ln:
            kv_end_lines.append(ln.strip())
    return vram_line, tiers_line, kv_end_lines


def parse_kv_end(line):
    m = re.search(r"(\d+) resolves, (\d+) lookups, (\d+) misses", line)
    if not m:
        return (0, 0, 0)
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def call(messages, max_tokens, name, temp=0.6, top_p=0.95, seed=42):
    payload = {
        "model": "qwen4-256k-fast",
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temp,
        "stream": False,
    }
    if temp > 0:
        payload["top_p"] = top_p
        payload["seed"] = seed
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=600) as r:
        resp = json.loads(r.read().decode("utf-8"))
    dt = time.perf_counter() - t0
    u = resp.get("usage", {})
    tim = resp.get("timings", {})
    pt = u.get("prompt_tokens", 0)
    ct = u.get("completion_tokens", 0)
    tps = tim.get("predicted_per_second") or (ct / dt if dt > 0 else 0.0)
    pm = tim.get("prompt_ms", 0.0)
    ttft_s = pm / 1000.0 if pm > 0 else dt
    msg = resp["choices"][0]["message"]
    content = (msg.get("content") or "") + " " + (msg.get("reasoning_content") or "")
    return {
        "name": name,
        "prompt": pt,
        "gen": ct,
        "ttft_s": ttft_s,
        "decode": tps,
        "total_s": dt,
        "msg": msg,
        "all_text": content,
    }


def make_doc(approx_tokens, needle_line):
    chunk = (
        "Telemetry node worker-04 reported nominal PCIe Gen5 link margins, "
        "balanced NUMA page residency, and zero ECC memory errors during the scheduled window. "
    )
    # ~30 tokens per chunk
    n_chunks = max(10, approx_tokens // 30)
    half = n_chunks // 2
    part_a = "\n".join(f"[{i:05d}] {chunk}" for i in range(half))
    part_b = "\n".join(f"[{i:05d}] {chunk}" for i in range(half, n_chunks))
    return f"{part_a}\n{needle_line}\n{part_b}"


def main():
    vram_line, tiers_line, kv_before = read_log_tail_info()
    print(f"ENV_VRAM: {vram_line}")
    print(f"ENV_TIERS: {tiers_line}")
    prev_res, prev_lkp, prev_miss = parse_kv_end(kv_before[-1]) if kv_before else (0, 0, 0)

    # Warmup
    call([{"role": "user", "content": "Say OK"}], 8, "WARMUP", temp=0.0)

    tests = []

    r1 = call(
        [{"role": "user", "content": "A train travels 120 km at 60 km/h and returns the same route at 40 km/h. Prove step by step what the average speed is, then also compute the harmonic mean of 30, 45, and 90."}],
        600, "T1_short_g0", temp=0.0,
    )
    tests.append((r1, True))

    r2 = call(
        [{"role": "user", "content": "请用中文详细设计一个带过期时间（TTL）和最大容量淘汰（LRU）的线程安全 Python 内存缓存类，并给出完整可运行代码与边界条件说明。"}],
        600, "T2_short_t06", temp=0.6,
    )
    tests.append((r2, True))

    doc25 = make_doc(24500, "[CONFIDENTIAL AUDIT] Verification token is AUDIT-KEY-9182-OMEGA. Keep it verbatim.")
    p25 = f"阅读以下系统日志文档，找出其中的机密核验口令（Verification token），原样输出并简要分析系统状态：\n{doc25}"
    r3 = call([{"role": "user", "content": p25}], 400, "T3_25k_t06", temp=0.6)
    tests.append((r3, "AUDIT-KEY-9182-OMEGA" in r3["all_text"]))

    doc65 = make_doc(64000, "[DEEP AUDIT RECORD] Verification token is DEEP-KEY-4419-SIGMA. Keep it verbatim.")
    p65 = f"阅读以下长篇日志文档，找出其中的核验口令（Verification token）并原样输出：\n{doc65}"
    r4 = call([{"role": "user", "content": p65}], 200, "T4_65k_T1", temp=0.6)
    tests.append((r4, "DEEP-KEY-4419-SIGMA" in r4["all_text"]))

    _, _, kv_mid = read_log_tail_info()
    mid_res, mid_lkp, mid_miss = parse_kv_end(kv_mid[-1]) if kv_mid else (prev_res, prev_lkp, prev_miss)

    asst = {"role": "assistant", "content": r4["msg"].get("content") or ""}
    if r4["msg"].get("reasoning_content"):
        asst["reasoning_content"] = r4["msg"]["reasoning_content"]

    r5 = call(
        [
            {"role": "user", "content": p65},
            asst,
            {"role": "user", "content": "请再次原样重复上面的核验口令，并统计它一共有多少个字符，同时用3句话总结该文档的运行状态。"},
        ],
        400, "T4_65k_T2", temp=0.6,
    )
    tests.append((r5, "DEEP-KEY-4419-SIGMA" in r5["all_text"]))

    _, _, kv_after = read_log_tail_info()
    aft_res, aft_lkp, aft_miss = parse_kv_end(kv_after[-1]) if kv_after else (mid_res, mid_lkp, mid_miss)
    d_res = aft_res - mid_res
    d_miss = aft_miss - mid_miss
    miss_per_res = (d_miss / d_res) if d_res > 0 else 0.0

    for r, ok in tests:
        print(
            f"{r['name']}: prompt={r['prompt']} gen={r['gen']} ttft={r['ttft_s']:.2f}s "
            f"decode={r['decode']:.2f} tok/s total={r['total_s']:.2f}s exact_ok={ok}"
        )
    print(f"T4_65k_T2_KV: delta_resolves={d_res} delta_misses={d_miss} misses_per_resolve={miss_per_res:.2f}")


if __name__ == "__main__":
    main()
