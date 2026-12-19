# -*- coding: utf-8 -*-
"""
Hy-MT3-1.8B Smart Auto-Yield Reverse Proxy (127.0.0.1:18301 -> 127.0.0.1:18302)

- Runs Hy-MT3-1.8B (Q8_0) on RX 9070 XT (Vulkan0) whenever Qwen4 is NOT loaded
  and no game yield is active.
- Automatically yields to 8 E-cores CPU (-ngl 0 -dev none, GGML_VK_VISIBLE_DEVICES="",
  affinity 0xFF000, 0 MiB RX 9070 XT VRAM) the instant Qwen4 starts or a game runs.
- Blocks incoming translation requests cleanly during the ~2s mode swap so browser
  extensions (e.g. WuPage) never see dropped requests.
"""

import collections
import ctypes
from ctypes import wintypes
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
LLAMA_SERVER_EXE = os.path.join(ROOT_DIR, "llama", "llama-server.exe")
MODEL_GPU_PATH = os.path.join(ROOT_DIR, "models", "Hy-MT3-1.8B-Q8_0.gguf")
MODEL_CPU_PATH = os.path.join(ROOT_DIR, "models", "Hy-MT3-1.8B-Q4_K_M.gguf")
MODEL_PATH = MODEL_GPU_PATH
MODEL_ALIAS = "Hy-MT3-1.8B"

LISTEN_HOST = os.environ.get("MT3_LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("MT3_LISTEN_PORT", "18301"))
INTERNAL_HOST = "127.0.0.1"
INTERNAL_PORT = int(os.environ.get("MT3_INTERNAL_PORT", "18302"))
QWEN4_STATUS_URL = os.environ.get("MT3_QWEN4_STATUS_URL", "http://127.0.0.1:18338/api/state")

ECORE_MASK = 0xFF000  # i5-14600K 8 E-cores (logical CPUs 12..19)
WATCHDOG_INTERVAL_S = 3.0
RECLAIM_CONSECUTIVE_CHECKS = 4  # 12 seconds idle & Qwen4 unloaded before reclaiming GPU
EXTRA_GAME_EXES = [x.strip().lower() for x in os.environ.get("MT3_GAME_EXES", "").split(",") if x.strip()]

NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# ---------------------------------------------------------------------------
# Windows Job Object & Affinity Helpers
# ---------------------------------------------------------------------------

class _JobObjectBasicLimitInfo(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JobObjectExtendedLimitInfo(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JobObjectBasicLimitInfo),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class KillOnCloseJob:
    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            h = k32.CreateJobObjectW(None, None)
            if not h:
                return
            info = _JobObjectExtendedLimitInfo()
            info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = k32.SetInformationJobObject(
                h, 9, ctypes.byref(info), ctypes.sizeof(info)
            )
            if ok:
                self.handle = h
            else:
                k32.CloseHandle(h)
        except Exception as e:
            print(f"[mt3-router] Job object init warning: {e}", flush=True)

    def assign(self, proc):
        if not self.handle or proc is None:
            return
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(proc._handle)))
        except Exception as e:
            print(f"[mt3-router] Job object assign warning: {e}", flush=True)


def _apply_ecore_affinity(proc):
    if os.name != "nt" or proc is None:
        return
    try:
        n_cpu = os.cpu_count() or 1
        mask = ECORE_MASK if n_cpu >= 20 else 0xF000
        all_mask = (1 << min(n_cpu, 62)) - 1
        mask = mask & all_mask
        if mask <= 0:
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.SetProcessAffinityMask.restype = wintypes.BOOL
        k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
        k32.SetProcessAffinityMask(wintypes.HANDLE(int(proc._handle)), ctypes.c_size_t(mask))
    except Exception as e:
        print(f"[mt3-router] Affinity warning: {e}", flush=True)


def _detect_dgpu_vulkan_device():
    """Detect RX 9070 XT / AMD Vulkan device name dynamically (immune to index reordering)."""
    try:
        env = os.environ.copy()
        env.pop("GGML_VK_VISIBLE_DEVICES", None)
        out = subprocess.check_output(
            [LLAMA_SERVER_EXE, "--list-devices"],
            env=env,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=10,
        ).decode("utf-8", errors="ignore")
        for line in out.splitlines():
            m = re.search(r"(Vulkan\d+):.*(?:9070|Radeon|AMD)", line, re.I)
            if m:
                dev = m.group(1)
                print(f"[mt3-router] Auto-detected AMD dGPU device: {dev} ({line.strip()})", flush=True)
                return dev
    except Exception as e:
        print(f"[mt3-router] dGPU detect warning: {e}", flush=True)
    return "Vulkan0"


def _is_process_running(image_name):
    if os.name != "nt":
        return False
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/NH"],
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=4,
        ).decode("utf-8", errors="ignore")
        return image_name.lower() in out.lower()
    except Exception:
        return False


def _is_extra_game_running():
    return any(_is_process_running(exe) for exe in EXTRA_GAME_EXES)


def _query_qwen4_state():
    """Returns (qwen4_busy: bool, game_active: bool, router_reachable: bool, detail: str)."""
    proc_running = _is_process_running("radiance-patched.exe")
    extra_game = _is_extra_game_running()
    try:
        with NO_PROXY_OPENER.open(QWEN4_STATUS_URL, timeout=1.5) as r:
            data = json.loads(r.read().decode("utf-8"))
        active = data.get("active")
        switching = bool(data.get("switching"))
        yield_reason = str(data.get("last_yield_reason") or "")
        game_active = yield_reason.startswith("game:") or extra_game
        busy = bool(active) or switching or proc_running
        return busy, game_active, True, f"active={active}, switching={switching}, proc={proc_running}, extra_game={extra_game}, yield={yield_reason}"
    except Exception as e:
        return proc_running, extra_game, False, f"unreachable ({e}), proc={proc_running}, extra_game={extra_game}"


# ---------------------------------------------------------------------------
# Backend Manager
# ---------------------------------------------------------------------------

class MT3BackendManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.job = KillOnCloseJob()
        self.proc = None
        self.mode = None          # "gpu" | "cpu" | None
        self.desired_mode = None  # "gpu" | "cpu"
        self.auto_mode = True
        self.switching = False
        self.ready = False
        self.in_flight = 0
        self.last_switch_reason = "init"
        self.last_switch_time = 0.0
        self.hold_cpu_until = 0.0
        self.current_model_file = None
        self.events = collections.deque(maxlen=40)
        self._shutdown = False
        self._reclaim_streak = 0

    def add_event(self, kind, msg):
        self.events.append({
            "ts": time.strftime("%H:%M:%S"),
            "kind": kind,
            "msg": msg,
        })

    def _select_model_path(self, mode):
        if mode == "cpu" and os.path.exists(MODEL_CPU_PATH):
            return MODEL_CPU_PATH
        return MODEL_GPU_PATH

    def _build_args(self, mode):
        model_path = self._select_model_path(mode)
        self.current_model_file = os.path.basename(model_path)
        args = [
            LLAMA_SERVER_EXE,
            "-m", model_path,
            "--alias", MODEL_ALIAS,
            "--host", INTERNAL_HOST,
            "--port", str(INTERNAL_PORT),
            "-c", "8192",
            "-fa", "on",
            "--jinja",
            "--temp", "0.7",
            "--top-p", "0.6",
            "--top-k", "20",
            "--repeat-penalty", "1.05",
            "--reasoning-budget", "0",
            "-np", "4",
            "-n", "1024",
        ]
        if mode == "gpu":
            dgpu_dev = _detect_dgpu_vulkan_device()
            args += ["-dev", dgpu_dev, "-ngl", "99", "-t", "4"]
        else:
            args += ["-ngl", "0", "-dev", "none", "-t", "8"]
        return args

    def _build_env(self, mode):
        env = os.environ.copy()
        if mode == "cpu":
            # Belt-and-suspenders: hide all Vulkan devices so 0 MiB RX 9070 XT VRAM is initialized.
            env["GGML_VK_VISIBLE_DEVICES"] = ""
        return env

    def _is_health_ok(self, timeout=1.0):
        try:
            with NO_PROXY_OPENER.open(f"http://{INTERNAL_HOST}:{INTERNAL_PORT}/health", timeout=timeout) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        return False

    def _stop_locked(self):
        proc = self.proc
        if proc is None:
            self.ready = False
            return False
        pid = proc.pid
        prev_mode = self.mode
        print(f"[mt3-router] Stopping backend ({prev_mode}, pid={pid})...", flush=True)
        try:
            proc.terminate()
            proc.wait(timeout=6)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=4)
            except Exception:
                pass
        # Double-check process is gone from Windows
        if os.name == "nt":
            for _ in range(15):
                if not _is_process_running("llama-server.exe"):
                    break
                time.sleep(0.1)
        self.proc = None
        self.ready = False
        self.mode = None
        return prev_mode == "gpu"

    def _start_backend_locked(self, mode, reason):
        args = self._build_args(mode)
        env = self._build_env(mode)
        self.desired_mode = mode
        self.last_switch_reason = reason
        self.last_switch_time = time.time()
        print(f"[mt3-router] Starting Hy-MT3-1.8B in {mode.upper()} mode (reason={reason})...", flush=True)
        self.add_event("start", f"Starting {mode.upper()} ({reason})")
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            args,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self.job.assign(proc)
        _apply_ecore_affinity(proc)
        self.proc = proc
        self.mode = mode
        self.ready = False

        # Wait outside lock? Keep switching=True while polling health.
        deadline = time.time() + 45.0
        while time.time() < deadline:
            if self._shutdown:
                self._stop_locked()
                return False
            if proc.poll() is not None:
                rc = proc.returncode
                err = f"llama-server ({mode}) exited early with rc={rc}"
                print(f"[mt3-router] ERROR: {err}", flush=True)
                self.add_event("error", err)
                self.proc = None
                self.mode = None
                self.ready = False
                return False
            if self._is_health_ok(timeout=0.8):
                elapsed = time.perf_counter() - t0
                self.ready = True
                ok_msg = f"Hy-MT3-1.8B READY in {mode.upper()} mode ({elapsed:.2f}s, pid={proc.pid})"
                print(f"[mt3-router] {ok_msg}", flush=True)
                self.add_event("ready", ok_msg)
                return True
            time.sleep(0.25)

        err = f"Timed out waiting for llama-server ({mode}) health"
        print(f"[mt3-router] ERROR: {err}", flush=True)
        self.add_event("error", err)
        self._stop_locked()
        return False

    def switch_mode(self, target_mode, reason="manual", wait_exit=True, wait_ready=True, force=False):
        """
        Switch backend mode.
        When wait_exit=True and wait_ready=False (used by Brilliance router when Qwen4 starts):
        - Stops GPU backend and waits until process completely exits + 0.5s VRAM settle
        - Spawns background thread to start CPU backend
        - Returns immediately so Qwen4 startup isn't delayed waiting for CPU reload!
        """
        if target_mode not in ("cpu", "gpu"):
            return {"ok": False, "error": f"invalid mode: {target_mode}"}

        with self.cond:
            if not force and self.mode == target_mode and self.ready and not self.switching:
                return {"ok": True, "yielded_from_gpu": False, "mode": self.mode, "ready": True, "noop": True}
            if self.switching and self.desired_mode == target_mode:
                if wait_ready:
                    deadline = time.time() + 45.0
                    while self.switching and time.time() < deadline:
                        self.cond.wait(timeout=0.5)
                    return {"ok": self.ready, "yielded_from_gpu": False, "mode": self.mode, "ready": self.ready}
                return {"ok": True, "yielded_from_gpu": False, "mode": target_mode, "ready": self.ready, "in_progress": True}

            while self.switching:
                self.cond.wait(timeout=0.5)

            if not force and self.mode == target_mode and self.ready:
                return {"ok": True, "yielded_from_gpu": False, "mode": self.mode, "ready": True, "noop": True}

            self.switching = True
            self.desired_mode = target_mode
            self.last_switch_reason = reason
            self._reclaim_streak = 0
            if target_mode == "cpu" and (reason.startswith("qwen4_start") or "game" in reason):
                self.hold_cpu_until = time.time() + 25.0

            # Let brief in-flight translations finish (up to 3s when yielding to Qwen4, else 8s)
            drain_deadline = time.time() + (3.0 if target_mode == "cpu" and not wait_ready else 8.0)
            while self.in_flight > 0 and time.time() < drain_deadline:
                self.cond.wait(timeout=0.2)

            yielded_from_gpu = self._stop_locked()
            if yielded_from_gpu:
                # Give Windows driver a brief moment to reclaim Vulkan0 VRAM cleanly
                time.sleep(0.5)

            if wait_ready:
                try:
                    ok = self._start_backend_locked(target_mode, reason)
                finally:
                    self.switching = False
                    self.cond.notify_all()
                return {"ok": ok, "yielded_from_gpu": yielded_from_gpu, "mode": self.mode, "ready": self.ready}
            else:
                # Start replacement backend in background while keeping switching=True
                def _bg_start():
                    try:
                        with self.cond:
                            self._start_backend_locked(target_mode, reason)
                    finally:
                        with self.cond:
                            self.switching = False
                            self.cond.notify_all()

                threading.Thread(target=_bg_start, daemon=True).start()
                return {"ok": True, "yielded_from_gpu": yielded_from_gpu, "mode": target_mode, "ready": False, "bg_starting": True}

    def acquire_for_request(self, timeout=35.0):
        deadline = time.time() + timeout
        with self.cond:
            while (self.switching or not self.ready) and time.time() < deadline:
                if self._shutdown:
                    return False
                self.cond.wait(timeout=0.25)
            if not self.ready:
                return False
            self.in_flight += 1
            return True

    def release_request(self):
        with self.cond:
            self.in_flight = max(0, self.in_flight - 1)
            if self.in_flight == 0:
                self.cond.notify_all()

    def get_status(self):
        with self.lock:
            return {
                "ok": True,
                "mode": self.mode,
                "desired_mode": self.desired_mode,
                "auto_mode": self.auto_mode,
                "ready": self.ready,
                "switching": self.switching,
                "in_flight": self.in_flight,
                "last_switch_reason": self.last_switch_reason,
                "model_file": self.current_model_file,
                "backend_pid": self.proc.pid if self.proc else None,
                "port": LISTEN_PORT,
                "internal_port": INTERNAL_PORT,
                "events": list(self.events)[-10:],
            }

    def watchdog_loop(self):
        while not self._shutdown:
            time.sleep(WATCHDOG_INTERVAL_S)
            if self._shutdown:
                break
            q_busy, game_active, reachable, detail = _query_qwen4_state()
            with self.lock:
                cur_mode = self.mode
                is_sw = self.switching
                auto = self.auto_mode
                inf = self.in_flight
                proc_dead = self.proc is not None and self.proc.poll() is not None

            if is_sw:
                continue

            if proc_dead:
                target = "cpu" if (q_busy or game_active) else "gpu"
                self.switch_mode(target, reason="watchdog_restart", wait_exit=True, wait_ready=True, force=True)
                continue

            if not auto:
                continue

            if cur_mode == "gpu" and (q_busy or game_active):
                self._reclaim_streak = 0
                reason = "watchdog_game_active" if game_active else "watchdog_qwen4_active"
                print(f"[mt3-router] Watchdog yielding GPU -> CPU ({reason}; {detail})", flush=True)
                self.switch_mode("cpu", reason=reason, wait_exit=True, wait_ready=True)
            elif cur_mode == "cpu" and not q_busy and not game_active and inf == 0:
                if time.time() < self.hold_cpu_until:
                    self._reclaim_streak = 0
                    continue
                if not reachable and (_is_process_running("radiance-patched.exe") or _is_extra_game_running()):
                    self._reclaim_streak = 0
                    continue
                self._reclaim_streak += 1
                if self._reclaim_streak >= RECLAIM_CONSECUTIVE_CHECKS:
                    self._reclaim_streak = 0
                    print(f"[mt3-router] Watchdog reclaiming GPU ({detail})", flush=True)
                    self.switch_mode("gpu", reason="watchdog_reclaim_gpu", wait_exit=True, wait_ready=True)
            else:
                self._reclaim_streak = 0

    def shutdown(self):
        self._shutdown = True
        with self.cond:
            self._stop_locked()
            self.cond.notify_all()


MANAGER = MT3BackendManager()

# ---------------------------------------------------------------------------
# HTTP Reverse Proxy + Control Endpoints
# ---------------------------------------------------------------------------

_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host",
}


class MT3ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Keep stdout quiet except errors / mode switches
        pass

    def _send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")

    def _send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path_only = self.path.split("?", 1)[0]
        if path_only == "/api/mt3-status":
            self._send_json(200, MANAGER.get_status())
            return
        self._proxy("GET")

    def do_POST(self):
        path_only = self.path.split("?", 1)[0]
        if path_only == "/internal/mode":
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                req = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception as e:
                self._send_json(400, {"ok": False, "error": f"bad json: {e}"})
                return
            target_mode = str(req.get("mode", "")).strip().lower()
            reason = str(req.get("reason", "api"))
            wait_exit = bool(req.get("wait_exit", True))
            wait_ready = bool(req.get("wait_ready", False))
            if "auto_mode" in req:
                with MANAGER.lock:
                    MANAGER.auto_mode = bool(req["auto_mode"])
            res = MANAGER.switch_mode(target_mode, reason=reason, wait_exit=wait_exit, wait_ready=wait_ready)
            self._send_json(200 if res.get("ok") else 500, res)
            return
        self._proxy("POST")

    def _proxy(self, method):
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length) if length > 0 else b""

        if not MANAGER.acquire_for_request(timeout=35.0):
            self._send_json(503, {"error": {"message": "Hy-MT3 backend unavailable during mode switch"}})
            return

        conn = None
        try:
            fwd_headers = {}
            for k, v in self.headers.items():
                kl = k.lower()
                if kl in _HOP_BY_HOP or kl == "content-length":
                    continue
                fwd_headers[k] = v
            if body:
                fwd_headers["Content-Length"] = str(len(body))
            fwd_headers["Connection"] = "close"

            conn = http.client.HTTPConnection(INTERNAL_HOST, INTERNAL_PORT, timeout=300)
            conn.request(method, self.path, body=body if body else None, headers=fwd_headers)
            resp = conn.getresponse()

            ctype = resp.getheader("Content-Type") or ""
            is_sse = "text/event-stream" in ctype.lower()

            self.send_response(resp.status, resp.reason)
            has_acao = False
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in _HOP_BY_HOP:
                    continue
                if kl == "content-length" and is_sse:
                    continue
                if kl == "access-control-allow-origin":
                    has_acao = True
                self.send_header(k, v)
            if not has_acao:
                self._send_cors_headers()

            if is_sse:
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                while True:
                    chunk = resp.read(1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            else:
                data = resp.read()
                self.send_header("Connection", "close")
                self.end_headers()
                if data:
                    self.wfile.write(data)
                    self.wfile.flush()
            self.close_connection = True
        except Exception as e:
            try:
                self._send_json(502, {"error": {"message": f"Hy-MT3 proxy error: {e}"}})
            except Exception:
                pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            MANAGER.release_request()


def main():
    if not os.path.exists(LLAMA_SERVER_EXE):
        raise SystemExit(f"Missing llama-server.exe: {LLAMA_SERVER_EXE}")
    if not os.path.exists(MODEL_PATH):
        raise SystemExit(f"Missing model file: {MODEL_PATH}")

    def _handle_sig(signum, frame):
        MANAGER.shutdown()
        os._exit(0)

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    q_busy, game_active, reachable, detail = _query_qwen4_state()
    initial_mode = "cpu" if (q_busy or game_active) else "gpu"
    print(f"[mt3-router] Initial check ({detail}) -> starting in {initial_mode.upper()} mode", flush=True)
    MANAGER.switch_mode(initial_mode, reason="startup", wait_exit=True, wait_ready=True, force=True)

    wd = threading.Thread(target=MANAGER.watchdog_loop, daemon=True)
    wd.start()

    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), MT3ProxyHandler)
    print(f"[mt3-router] Listening on http://{LISTEN_HOST}:{LISTEN_PORT} (internal {INTERNAL_PORT}, model={MODEL_ALIAS})", flush=True)
    try:
        srv.serve_forever()
    finally:
        MANAGER.shutdown()


if __name__ == "__main__":
    main()
