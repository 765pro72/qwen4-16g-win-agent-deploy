import json
import time
import urllib.request

URL = "http://127.0.0.1:18338/v1/chat/completions"

PROMPTS = [
    "用Python写一个支持异步并发、断点续传、SHA256校验和速率限制的HTTP文件下载器，包含完整代码与单元测试思路。",
    "Explain how to optimize PowerShell 5.1 scripts on Windows 11 for process management, WMI/CIM queries, and non-blocking HTTP polling, with concrete code examples.",
    "Design a complete standalone HTML+SVG+CSS interactive dashboard mockup showing GPU VRAM allocation, thermal telemetry, and animated gauges.",
    "给出一个多步骤 Coding Agent 排错指南：当本地 LLM 出现显存 OOM、WDDM 抢占或前缀缓存失效时，如何按优先级定位并自动恢复。",
    "用中文详细解释 MoE 大模型在 16GB 显存显卡上使用三级存储（VRAM + Pinned RAM + NVMe）与投机采样 DFlash2 时的性能瓶颈和优化原理。",
    "写一篇深入的技术分析：对比 Windows 11 WDDM 显存调度与 Linux ROCm 在个人桌面端运行本地大模型时的差异与实操避坑。",
    "Write a PostgreSQL + Python ETL pipeline design with idempotent upserts, batching, dead-letter queue handling, and SQL schema.",
    "Write an asyncio TCP/HTTP proxy server in Python with connection pooling, graceful shutdown, and structured logging.",
]


def main():
    t0 = time.perf_counter()
    total_pred = 0
    for idx, p in enumerate(PROMPTS, 1):
        payload = {
            "model": "qwen4-96k-fast",
            "messages": [{"role": "user", "content": p}],
            "max_tokens": 3072,
            "temperature": 0.7,
            "top_p": 0.95,
            "top_k": 20,
        }
        req = urllib.request.Request(
            URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.loads(r.read().decode("utf-8"))
        t = res.get("timings", {})
        pn = int(t.get("predicted_n", 0))
        tps = float(t.get("predicted_per_second", 0.0))
        total_pred += pn
        print(f"[{idx}/{len(PROMPTS)}] pred_n={pn} tok/s={tps:.1f} cum_pred={total_pred} elapsed={time.perf_counter()-t0:.1f}s", flush=True)
    print(f"DONE total_pred={total_pred} total_elapsed={time.perf_counter()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
