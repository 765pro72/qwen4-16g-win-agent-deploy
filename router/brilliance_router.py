import ctypes
import http.client
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = r"E:\Brilliance\app"
RADIANCE_EXE = os.path.join(APP_DIR, "bin", "radiance-patched.exe")
INTERNAL_HOST = "127.0.0.1"
INTERNAL_PORT = 18339
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 18338
INTERNAL_MODEL_ID = "qwen4-35b-a3b"

PROFILES = {
    "qwen4-64k-fast": {
        "config": r"E:\Brilliance\radiance-64k.yaml",
        "log": r"E:\Brilliance\router_64k.log",
        "max_model_len": 139264,
    },
    "qwen4-256k-fast": {
        "config": r"E:\Brilliance\radiance-256k.yaml",
        "log": r"E:\Brilliance\router_256k.log",
        "max_model_len": 262144,
    },
    "qwen4-512k-long": {
        "config": r"E:\Brilliance\radiance-512k.yaml",
        "log": r"E:\Brilliance\router_512k.log",
        "max_model_len": 524288,
    },
}
PROFILE_ALIASES = {}
DEFAULT_PROFILE = "qwen4-64k-fast"
IDLE_UNLOAD_SECONDS = int(os.environ.get("BRILLIANCE_IDLE_UNLOAD_S", "900"))
DEFAULT_PRESENCE_PENALTY = float(os.environ.get("BRILLIANCE_PRESENCE_PENALTY", "0.6"))
DEFAULT_TEMPERATURE = float(os.environ.get("BRILLIANCE_TEMPERATURE", "0.6"))
DEFAULT_REPETITION_PENALTY = float(os.environ.get("BRILLIANCE_REPETITION_PENALTY", "1.05"))


class _WindowsKillOnCloseJob:
    """Windows Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE so closing CMD [X] kills backend."""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        from ctypes import wintypes

        class LARGE_INTEGER(ctypes.Union):
            _fields_ = [("QuadPart", ctypes.c_longlong)]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", LARGE_INTEGER),
                ("PerJobUserTimeLimit", LARGE_INTEGER),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._k32 = k32

        hjob = k32.CreateJobObjectW(None, None)
        if not hjob:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(hjob, 9, ctypes.byref(info), ctypes.sizeof(info))
        if not ok:
            err = ctypes.get_last_error()
            k32.CloseHandle(hjob)
            raise OSError(err, "SetInformationJobObject failed")
        self.handle = hjob

    def assign(self, proc):
        if not self.handle or proc is None:
            return
        ok = self._k32.AssignProcessToJobObject(self.handle, ctypes.c_void_p(int(proc._handle)))
        if not ok:
            err = ctypes.get_last_error()
            print(f"[router] Warning: AssignProcessToJobObject failed (err={err})", flush=True)


class BackendManager:
    def __init__(self):
        self.cond = threading.Condition()
        self.active_profile = None
        self.last_profile = DEFAULT_PROFILE
        self.proc = None
        self.log_fp = None
        self.in_flight = 0
        self.switching = False
        self.last_activity = time.monotonic()
        self.job = _WindowsKillOnCloseJob()
        if IDLE_UNLOAD_SECONDS > 0:
            t = threading.Thread(target=self._idle_watchdog, daemon=True)
            t.start()

    def _idle_watchdog(self):
        while True:
            time.sleep(15)
            with self.cond:
                if (
                    self.proc is not None
                    and not self.switching
                    and self.in_flight == 0
                    and (time.monotonic() - self.last_activity) >= IDLE_UNLOAD_SECONDS
                ):
                    prof = self.active_profile
                    print(
                        f"[router] Idle for {IDLE_UNLOAD_SECONDS}s — unloading {prof} "
                        "to free 100% VRAM & RAM (auto-reloads on next request)",
                        flush=True,
                    )
                    self.stop_locked()

    def _is_healthy(self):
        if self.proc is None or self.proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"http://{INTERNAL_HOST}:{INTERNAL_PORT}/v1/models", timeout=2) as r:
                return r.status == 200
        except Exception:
            return False

    def stop_locked(self):
        if self.proc is not None:
            print(f"[router] Stopping {self.active_profile} (pid={self.proc.pid})...", flush=True)
            try:
                self.proc.terminate()
                self.proc.wait(timeout=8)
            except Exception:
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
                except Exception:
                    pass
            self.proc = None
        if self.log_fp is not None:
            try:
                self.log_fp.close()
            except Exception:
                pass
            self.log_fp = None
        self.active_profile = None
        # Give Windows WDDM a brief moment to reclaim VRAM & pinned memory cleanly
        time.sleep(1.5)

    def acquire_profile(self, profile_name):
        if profile_name not in PROFILES:
            profile_name = DEFAULT_PROFILE
        with self.cond:
            while self.switching:
                self.cond.wait()
            if self.active_profile == profile_name and self._is_healthy():
                self.in_flight += 1
                self.last_activity = time.monotonic()
                return profile_name
            # Need to start or switch profile: wait for in-flight requests to drain first
            self.switching = True
            while self.in_flight > 0:
                self.cond.wait()
            try:
                self.stop_locked()
                meta = PROFILES[profile_name]
                env = os.environ.copy()
                env["PATH"] = f"{APP_DIR}\\bin;{APP_DIR}\\runtime;" + env.get("PATH", "")
                env["RADIANCE_HOME"] = f"{APP_DIR}\\share\\radiance"
                env["BRILLIANCE_HOST_MISC_MIB"] = "1536"
                env["BRILLIANCE_HOST_FLOOR_MIB"] = "2048"
                print(f"[router] Starting {profile_name} ({meta['config']})...", flush=True)
                t0 = time.perf_counter()
                self.log_fp = open(meta["log"], "w", encoding="utf-8", errors="replace")
                self.proc = subprocess.Popen(
                    [RADIANCE_EXE, "--config", meta["config"]],
                    env=env,
                    stdout=self.log_fp,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self.job.assign(self.proc)
                self.active_profile = profile_name
                self.last_profile = profile_name
                deadline = time.time() + 180
                while time.time() < deadline:
                    if self.proc.poll() is not None:
                        rc = self.proc.returncode
                        self.stop_locked()
                        raise RuntimeError(f"Brilliance {profile_name} exited early with code {rc}; check {meta['log']}")
                    if self._is_healthy():
                        print(f"[router] {profile_name} READY in {time.perf_counter() - t0:.1f}s", flush=True)
                        self.in_flight += 1
                        self.last_activity = time.monotonic()
                        return profile_name
                    time.sleep(0.5)
                self.stop_locked()
                raise RuntimeError(f"Timed out waiting for {profile_name} to become ready")
            finally:
                self.switching = False
                self.cond.notify_all()

    def release_profile(self):
        with self.cond:
            self.in_flight = max(0, self.in_flight - 1)
            self.last_activity = time.monotonic()
            if self.in_flight == 0:
                self.cond.notify_all()

    def preload(self, profile_name):
        self.acquire_profile(profile_name)
        self.release_profile()


MANAGER = BackendManager()


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[router] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") == "/v1/models":
            now = int(time.time())
            data = []
            for pid, meta in PROFILES.items():
                data.append({
                    "id": pid,
                    "object": "model",
                    "created": now,
                    "owned_by": "brilliance-router",
                    "max_model_len": meta["max_model_len"],
                    "state": "resident" if MANAGER.active_profile == pid else "on-demand",
                    "capabilities": {
                        "chat": True,
                        "tools": True,
                        "reasoning": True,
                        "image": True,
                        "reasoning_efforts": ["none", "minimal", "low", "high", "xhigh"],
                    },
                })
            for alias_id, (target_pid, adv_ctx) in PROFILE_ALIASES.items():
                data.append({
                    "id": alias_id,
                    "object": "model",
                    "created": now,
                    "owned_by": "brilliance-router",
                    "max_model_len": adv_ctx,
                    "state": "resident" if MANAGER.active_profile == target_pid else "on-demand",
                    "capabilities": {
                        "chat": True,
                        "tools": True,
                        "reasoning": True,
                        "image": True,
                        "reasoning_efforts": ["none", "minimal", "low", "high", "xhigh"],
                    },
                })
            self._send_json(200, {"object": "list", "data": data})
            return
        if self.path.rstrip("/") == "/health":
            self._send_json(200, {
                "status": "ok",
                "active": MANAGER.active_profile,
                "idle_unload_s": IDLE_UNLOAD_SECONDS,
            })
            return
        self._proxy_request(b"")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b""
        req_model = MANAGER.active_profile or MANAGER.last_profile or DEFAULT_PROFILE
        if body:
            try:
                obj = json.loads(body.decode("utf-8"))
                msgs = obj.get("messages")
                if isinstance(msgs, list):
                    asst = [m for m in msgs if isinstance(m, dict) and m.get("role") == "assistant"]
                    if asst:
                        n_rc = sum(1 for m in asst if (m.get("reasoning_content") or m.get("reasoning")))
                        print(f"[router] multi-turn check: assistant_msgs={len(asst)} with_reasoning={n_rc}", flush=True)
                m = obj.get("model")
                if m in PROFILE_ALIASES:
                    req_model = PROFILE_ALIASES[m][0]
                elif m in PROFILES:
                    req_model = m
                # Normalize reasoning_effort aliases if client sends medium/max
                re_val = obj.get("reasoning_effort")
                if re_val == "medium":
                    obj["reasoning_effort"] = "high"
                elif re_val == "max":
                    obj["reasoning_effort"] = "xhigh"
                # Ensure streaming requests always receive final usage + timings for client tok/s display
                if obj.get("stream") is True:
                    so = obj.get("stream_options")
                    if not isinstance(so, dict):
                        obj["stream_options"] = {"include_usage": True}
                    elif "include_usage" not in so:
                        so["include_usage"] = True
                # Guard against <think> reasoning repetition loops on long contexts
                raw_temp = obj.get("temperature")
                if raw_temp is None or (isinstance(raw_temp, (int, float)) and raw_temp < 0.5):
                    obj["temperature"] = DEFAULT_TEMPERATURE
                if DEFAULT_PRESENCE_PENALTY != 0.0 and obj.get("presence_penalty") in (None, 0, 0.0):
                    obj["presence_penalty"] = DEFAULT_PRESENCE_PENALTY
                raw_rep = obj.get("repetition_penalty")
                if DEFAULT_REPETITION_PENALTY > 1.0 and (raw_rep is None or (isinstance(raw_rep, (int, float)) and raw_rep <= 1.0)):
                    obj["repetition_penalty"] = DEFAULT_REPETITION_PENALTY
                # Rewrite external profile name -> internal radiance model name
                if "model" in obj:
                    obj["model"] = INTERNAL_MODEL_ID
                    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            except Exception:
                pass
        try:
            MANAGER.acquire_profile(req_model)
        except Exception as e:
            self._send_json(503, {"error": {"message": str(e), "type": "router_error"}})
            return
        try:
            self._proxy_request(body)
        finally:
            MANAGER.release_profile()

    def _proxy_request(self, body):
        conn = http.client.HTTPConnection(INTERNAL_HOST, INTERNAL_PORT, timeout=1800)
        try:
            fwd_headers = {}
            for k, v in self.headers.items():
                lk = k.lower()
                if lk in ("host", "content-length", "connection", "transfer-encoding", "accept-encoding"):
                    continue
                fwd_headers[k] = v
            if body:
                fwd_headers["Content-Length"] = str(len(body))
            conn.request(self.command, self.path, body=body if body else None, headers=fwd_headers)
            resp = conn.getresponse()
            self.send_response(resp.status, resp.reason)
            ct = resp.getheader("Content-Type", "application/json")
            is_stream = "text/event-stream" in ct.lower()
            cl = resp.getheader("Content-Length")
            for k, v in resp.getheaders():
                lk = k.lower()
                if lk in ("transfer-encoding", "connection", "keep-alive"):
                    continue
                self.send_header(k, v)
            if is_stream or cl is None:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            if is_stream:
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    self.wfile.write(line)
                    self.wfile.flush()
            else:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                self.wfile.flush()
        except Exception as e:
            try:
                self._send_json(502, {"error": {"message": f"Backend proxy error: {e}", "type": "proxy_error"}})
            except Exception:
                pass
        finally:
            conn.close()


def main():
    def handle_sig(signum, frame):
        with MANAGER.cond:
            MANAGER.stop_locked()
        os._exit(0)

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    if os.name == "nt":
        k32 = ctypes.windll.kernel32
        CTRL_HANDLER = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        def _win_ctrl(event):
            if event in (0, 1, 2, 5, 6):
                with MANAGER.cond:
                    MANAGER.stop_locked()
                os._exit(0)
            return False

        _ctrl_ref = CTRL_HANDLER(_win_ctrl)
        k32.SetConsoleCtrlHandler(_ctrl_ref, True)

    print(f"[router] Preloading default profile: {DEFAULT_PROFILE}...", flush=True)
    MANAGER.preload(DEFAULT_PROFILE)

    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), ProxyHandler)
    print(f"[router] Listening on http://{LISTEN_HOST}:{LISTEN_PORT}/v1 (models: {list(PROFILES.keys())})", flush=True)
    try:
        srv.serve_forever()
    finally:
        with MANAGER.cond:
            MANAGER.stop_locked()


if __name__ == "__main__":
    main()
