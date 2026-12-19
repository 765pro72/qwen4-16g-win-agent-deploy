import ast
import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

APP_DIR = r"E:\Brilliance\app"
RADIANCE_EXE = rf"{APP_DIR}\bin\radiance-patched.exe"
BASE_YAML = r"E:\Brilliance\radiance-96k.yaml"
RESULTS_PATH = r"E:\Brilliance\sweep_final15_results.json"
HOST = "127.0.0.1"
PORT = 18339
URL = f"http://{HOST}:{PORT}/v1/chat/completions"
MODELS_URL = f"http://{HOST}:{PORT}/v1/models"

P1_CODE = (
    "Write a complete, production-ready thread-safe Python LRU cache class with per-entry TTL, "
    "hit/miss/eviction metrics, and a thorough pytest test suite covering expiration, concurrency, and capacity limits."
)
P2_SVG = (
    "Write a complete, standalone HTML+SVG+CSS animated mechanical clock page featuring interlocking "
    "rotating gears, minute/hour/second hands, 60 tick marks, and clean metallic styling."
)
_PREFILL_CHUNK = (
    "def merge_sorted_intervals(intervals):\n"
    "    if not intervals:\n"
    "        return []\n"
    "    intervals.sort(key=lambda x: (x[0], x[1]))\n"
    "    merged = [list(intervals[0])]\n"
    "    for s, e in intervals[1:]:\n"
    "        if s <= merged[-1][1]:\n"
    "            merged[-1][1] = max(merged[-1][1], e)\n"
    "        else:\n"
    "            merged.append([s, e])\n"
    "    return merged\n\n"
)
P3_PREFILL = (_PREFILL_CHUNK * 280) + "\nSummarize the time and space complexity of merge_sorted_intervals in one sentence."


def apply_affinity_priority(proc):
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.SetProcessAffinityMask.restype = wintypes.BOOL
        k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
        k32.SetPriorityClass.restype = wintypes.BOOL
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        h = ctypes.c_void_p(int(proc._handle))
        k32.SetProcessAffinityMask(h, ctypes.c_size_t(0x555))
        k32.SetPriorityClass(h, 0x00000080)
    except Exception:
        pass


def build_yaml(base_txt, overrides):
    txt = base_txt
    txt = re.sub(r"(^\s*gpu-headroom-mib:\s*)\d+", r"\g<1>768", txt, count=1, flags=re.MULTILINE)
    for k, v in overrides.items():
        val_str = "true" if v is True else ("false" if v is False else str(v))
        pat = re.compile(rf"(^\s*{re.escape(k)}:\s*).*$", re.MULTILINE)
        if pat.search(txt):
            txt = pat.sub(rf"\g<1>{val_str}", txt, count=1)
        else:
            if not txt.endswith("\n"):
                txt += "\n"
            txt += f"    {k}: {val_str}\n"
    return txt


def parse_log(log_path):
    info = {}
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except Exception:
        return info
    m_exp = re.search(
        r"routed experts:\s+VRAM\s+([\d.]+\s+\w+)\s+\((\d+)\),\s+pinned pool\s+([\d.]+\s+\w+)\s+\((\d+)\),\s+RAM store\s+([\d.]+\s+\w+)\s+\((\d+)",
        txt,
    )
    if m_exp:
        info["vram_exp"] = int(m_exp.group(2))
        info["pinned_exp"] = int(m_exp.group(4))
        info["ram_store"] = m_exp.group(5)
    m_hp = re.search(r"host pool:\s*([^\r\n]+)", txt)
    info["host_pool"] = m_hp.group(1).strip() if m_hp else "unknown"
    m_sc = re.search(r"device:\s+small copies[^\r\n]+", txt)
    info["small_copies"] = m_sc.group(0).strip() if m_sc else ""
    m_fn = re.search(r"FINDINGS[^\r\n]+", txt)
    info["findings"] = m_fn.group(0).strip() if m_fn else ""
    info["hip_errors"] = txt.count("hipError")
    return info


def check_python_ast(text):
    blocks = re.findall(r"```python\s*(.*?)```", text, re.S | re.I)
    if not blocks:
        return False
    for b in blocks:
        try:
            ast.parse(b)
            return True
        except SyntaxError:
            continue
    return False


def call_chat(prompt, max_tokens):
    payload = {
        "model": "qwen4-35b-a3b",
        "messages": [{"role": "user", "content": prompt}],
        "seed": 42,
        "max_tokens": max_tokens,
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
    with urllib.request.urlopen(req, timeout=240) as r:
        return json.loads(r.read().decode("utf-8"))


def run_variant(name, yaml_overrides, env_overrides, base_txt):
    cfg_path = rf"E:\Brilliance\.sweep_{name}.yaml"
    log_path = rf"E:\Brilliance\.sweep_{name}.log"
    with open(cfg_path, "w", encoding="utf-8") as f:
        f.write(build_yaml(base_txt, yaml_overrides))

    env = os.environ.copy()
    env["PATH"] = f"{APP_DIR}\\bin;{APP_DIR}\\runtime;" + env.get("PATH", "")
    env["RADIANCE_HOME"] = f"{APP_DIR}\\share\\radiance"
    env["BRILLIANCE_HOST_MISC_MIB"] = "1536"
    env["BRILLIANCE_HOST_FLOOR_MIB"] = "2048"
    for k, v in env_overrides.items():
        env[k] = str(v)

    log_fp = open(log_path, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [RADIANCE_EXE, "--config", cfg_path],
        env=env,
        stdout=log_fp,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    apply_affinity_priority(proc)

    res = {"name": name, "yaml": yaml_overrides, "env": env_overrides, "ok": False}
    try:
        ready = False
        deadline = time.time() + 60
        while time.time() < deadline:
            if proc.poll() is not None:
                res["error"] = f"early exit rc={proc.returncode}"
                break
            try:
                with urllib.request.urlopen(MODELS_URL, timeout=2) as r:
                    if r.status == 200:
                        ready = True
                        break
            except Exception:
                pass
            time.sleep(0.5)

        if not ready:
            res.setdefault("error", "startup timeout")
            return res

        # P1 Code
        r1 = call_chat(P1_CODE, 2048)
        t1 = r1.get("timings", {})
        c1 = r1["choices"][0]["message"].get("content") or ""
        p1_n = int(t1.get("predicted_n", 0))
        p1_ms = float(t1.get("predicted_ms", 0.0))
        p1_tps = float(t1.get("predicted_per_second", 0.0))
        p1_acc = (t1.get("draft_n_accepted", 0) / max(1, t1.get("draft_n", 1))) * 100.0
        ast_ok = check_python_ast(c1)

        # P2 SVG
        r2 = call_chat(P2_SVG, 2048)
        t2 = r2.get("timings", {})
        p2_n = int(t2.get("predicted_n", 0))
        p2_ms = float(t2.get("predicted_ms", 0.0))
        p2_tps = float(t2.get("predicted_per_second", 0.0))
        p2_acc = (t2.get("draft_n_accepted", 0) / max(1, t2.get("draft_n", 1))) * 100.0

        # P3 Prefill 24K
        r3 = call_chat(P3_PREFILL, 32)
        t3 = r3.get("timings", {})
        prefill_n = int(t3.get("prompt_n", 0))
        prefill_tps = float(t3.get("prompt_per_second", 0.0))
        ttft_ms = float(t3.get("ttft_ms", 0.0))

        tot_n = p1_n + p2_n
        tot_ms = p1_ms + p2_ms
        w_tps = (tot_n / (tot_ms / 1000.0)) if tot_ms > 0 else 0.0

        res.update({
            "ok": True,
            "p1_tps": round(p1_tps, 2),
            "p1_n": p1_n,
            "p1_acc": round(p1_acc, 1),
            "ast_ok": ast_ok,
            "p2_tps": round(p2_tps, 2),
            "p2_n": p2_n,
            "p2_acc": round(p2_acc, 1),
            "weighted_tps": round(w_tps, 2),
            "prefill_n": prefill_n,
            "prefill_tps": round(prefill_tps, 1),
            "ttft_ms": round(ttft_ms, 1),
        })
    except Exception as e:
        res["error"] = str(e)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
        log_fp.close()
        res["log_info"] = parse_log(log_path)
        time.sleep(2.5)
    return res


VARIANTS = [
    ("V0_Baseline", {}, {}),
    ("V1_NonCoherent_PrefillOn", {"deterministic": True, "prefill-stage": "on"}, {}),
    ("V2_NonCoherent_PrefillAuto", {"deterministic": True, "prefill-stage": "auto"}, {}),
    ("V3_SDMA_On", {}, {"BRILLIANCE_SDMA": "1"}),
    ("V4_CopyKernels_Only", {}, {"BRILLIANCE_COPY_KERNELS": "1"}),
    ("V5_Traversal_Slots4_Nearest", {"draft-verify": "traversal", "checkpoint-slots": 4, "prefix-resume": "nearest"}, {}),
]


def main():
    with open(BASE_YAML, "r", encoding="utf-8") as f:
        base_txt = f.read()

    if len(sys.argv) >= 2 and sys.argv[1] == "--combined":
        extra_yaml = json.loads(sys.argv[2])
        extra_env = json.loads(sys.argv[3])
        r = run_variant("V6_Combined", extra_yaml, extra_env, base_txt)
        print(json.dumps(r, ensure_ascii=False, indent=2), flush=True)
        return

    all_res = []
    for name, y_ov, e_ov in VARIANTS:
        print(f"Running {name}...", flush=True)
        r = run_variant(name, y_ov, e_ov, base_txt)
        all_res.append(r)
        li = r.get("log_info", {})
        if r.get("ok"):
            print(
                f"  -> vram_exp={li.get('vram_exp')} ram={li.get('ram_store')} | "
                f"P1={r['p1_tps']} P2={r['p2_tps']} W_AVG={r['weighted_tps']} tok/s | "
                f"Prefill({r['prefill_n']})={r['prefill_tps']} tok/s | ast={r['ast_ok']} | "
                f"pool={li.get('host_pool')}",
                flush=True,
            )
        else:
            print(f"  -> FAILED: {r.get('error')} | hip_err={li.get('hip_errors')}", flush=True)

    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(all_res, f, ensure_ascii=False, indent=2)
    print(f"SAVED {RESULTS_PATH}", flush=True)


if __name__ == "__main__":
    main()
