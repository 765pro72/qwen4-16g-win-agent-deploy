# 单卡 16GB 显存 Windows 主力机跑 Qwen4-35B-A3B 重度 Agent 实战部署方案

> **拒绝“空载跑分 / 纸面 1M 上下文”的假大空套路**——这是一套专门针对 **Windows 11 + 单卡 16GB 显存 + 32GB 内存日常主力机** 打磨的实战部署套件，让 **Qwen4-35B-A3B (IQ4R-V4 + DFlash2)** 接入 **DSH NEXT / Cline / OpenCode** 等重度多轮 Coding Agent 后，在 50K–90K 真实工具上下文下长期稳跑 **100–193 tok/s**、不爆显存、不锯齿卡顿、不陷入 `<think>` 复读死循环。

---

## 一、为什么做这个仓库？

网上绝大多数 16GB 显存跑 Qwen4-35B 的教程都只看“首轮空载 / 鹈鹕骑自行车”峰值，一接入真实 Agent（47+ 工具定义、连续几十轮改代码+跑测试）就会立刻原形毕露：
1. **流式 KV 换页雪崩**：硬开 256K/512K 上下文导致每轮短工具调用触发数万次 KV Miss，解码速度从 180+ tok/s 暴跌到 **40–60 tok/s**；
2. **Agent 压缩公式撞墙**：本地 64K 窗口撞上内置压缩公式导致 56K 每次只压 ~2,500 token，走两步就花 20 秒压缩 + 10 秒 `cache 0` 冷重算；
3. **`<think>` 思考复读死循环**：长上下文 + `temperature=0` + 无重复惩罚时模型陷入原地打转，被 Agent 连续掐断返回空白；
4. **Windows 日常软件显存冲突**：远程桌面软件（如向日葵 AMD AMF 编码显存泄漏）与双开 CMD 抢占 16GB 显存导致 OOM 或专家掉进慢速内存。

本仓库提供经过真实高强度多轮项目验证的 **配置、智能路由脚本、DSH NEXT 接入模板、3 处上游 C++ Bug 修复补丁，以及可选的 NVMe 固态 KV 镜像扩展**。

---

## 二、实测环境与真实性能数据

### 测试平台
- **系统**：Windows 11 26H2
- **显卡**：AMD Radeon RX 9070 XT 16GB（`gfx1201`，PCIe 5.0 x16 实测 43.6 GB/s）
- **CPU / 内存**：Intel Core i5-12600KF / 31.79 GiB DDR4-4000 / NVMe SSD
- **模型**：`Qwen4-35B-A3B-Uncensored-Radiance-IQ4R-V4-DFlash2`（`39.85 GiB`，本体 `IQ4R` + 内置 `19.07 GiB` Q8 级 N-gram 查表放固态）
- **引擎**：[Brilliance v2026.12.14](https://github.com/adamczhang/Brilliance)（`61ef505`）+ 本仓库 C++ 补丁

### 真实重度 Agent 场景对比（非空载跑分）

| 档位 | 适用场景 | 物理 KV 上限 / 触发压缩 | KV 位置 | 实测真实表现（47 工具 + 开启 `xhigh` 思考） |
| :--- | :--- | :--- | :--- | :--- |
| **`96K` 主力档（默认推荐）** | 日常重度 Coding Agent | `98,304` (`96K`) / `72K` 压缩 | **100% 纯显存 `i8`（`1.14 GiB`）** | 一次压缩干净释放 **20,000+ token**，**0 复读、0 截断、0 报错**；全套桌面软件同开稳跑 **100–133 tok/s**（清出桌面显存可达 **150–180+ tok/s**） |
| **`80K` 极限满速档** | 追求 `RAM store 0 B` | `81,920` (`80K`) / `56K` 压缩 | **100% 纯显存 `i8`（`0.97 GiB`）** | 桌面显存 `< 3.2 GB` 时 **0 溢出到普通内存**；55K 上下文实测 **155–193 tok/s（峰值 209）**、冷预填充 **5,000–7,000 tok/s**、缓存命中 TTFT **0.26–0.8s** |
| **`256K` / `512K` 热切档** | 一次性吞整本大文档/整仓代码 | `262,144` / `524,288` | **NVMe 固态 KV 镜像**（`--kv-host-backing disk`，0 字节占固定内存） | 路由器 **~9 秒按需热切**，专供一次性超长只读问答，用完自动切回主力档 |

> **关键设计**：19.07 GiB 的 Q8 级 N-gram 查表通过 `ngram-placement: disk` 直接放在 NVMe 固态（**0 显存 / 0 固定内存**），词表嵌入（`970 MiB`）与视觉编码器（`852 MiB`）保留在主机固定内存池，把珍贵的 16GB 显存全部让给 MoE 专家与纯显存 KV。

---

## 三、仓库目录结构

```text
qwen4-16g-win-agent-deploy/
├── configs/
│   ├── radiance-96k.yaml           # 默认推荐：96K 纯显存零换页配置（对应 72K 压缩）
│   ├── radiance-80k.yaml           # 极限满速：80K 纯显存零换页配置（32G 内存最易达成 RAM store 0 B）
│   ├── radiance-256k.yaml          # 热切长文档档：256K + NVMe 固态 KV 镜像
│   ├── radiance-512k.yaml          # 热切超长档：512K + NVMe 固态 KV 镜像
│   └── expert_stats_full_off.json  # MoE 专家热度统计预设
├── router/
│   ├── brilliance_router.py        # 本地智能路由（18338->18339、9s热切、15m闲置卸载、防复读采样兜底）
│   ├── START-BRILLIANCE.bat        # 一键启动/重启脚本（自动清理残留进程，杜绝双开 OOM）
│   └── STOP-BRILLIANCE.bat         # 一键彻底停止路由与引擎、释放 100% 显存与内存
├── tools/
│   ├── dsh_web_mcp.py              # 本地联网搜索/抓取 MCP 服务源码
│   └── bench_real_ab.py            # 长上下文与大海捞针实测基准脚本（对照真实 Agent 负载）
├── dsh/
│   ├── cordis.patch.example.yml    # DSH NEXT 模型接入与 72K 精准压缩配置模板
│   └── AGENTS.example.md           # 长任务防遗忘 HANDOFF.md + 子代理分工规则模板
├── patches/
│   ├── 01-upstream-3-bugfixes.patch    # 面向 Brilliance v2026.12.14 的 3 处纯上游 C++ Bug 修复
│   ├── 02-nvme-disk-kv-mirror.patch    # 可选扩展：NVMe 固态 KV 镜像 (--kv-host-backing disk)
│   └── disk-kv/
│       ├── disk.h
│       └── disk.cpp
├── docs/
│   └── UPSTREAM_BUG_REPORT.md      # 提交给上游 Brilliance 的英文 Issue 与补丁说明
├── LICENSE                         # Apache-2.0
└── README.md
```

---

## 四、各组件核心特性

### 1. 智能路由 [`router/brilliance_router.py`](router/brilliance_router.py)
- **15 分钟闲置自动卸载（`IDLE_UNLOAD_SECONDS = 900`）**：平时挂在后台 **0 显存占用**，不影响打游戏或跑其他 GPU 任务；Agent 发请求时自动 ~10 秒拉起，Windows Job Object 确保关窗即释放 100% 显存。
- **双轨热切**：根据请求里的 `model` 字段在 `qwen4-64k-fast`（默认 96K）、`qwen4-256k-fast`、`qwen4-512k-long` 间 ~9 秒自动切换。
- **防 `<think>` 思考复读兜底**：当客户端未传采样参数或发送了极易引发思考死循环的 `temperature: 0` 时，自动兜底为 **`temperature >= 0.6`、`presence_penalty = 0.6`、`repetition_penalty = 1.05`**。

### 2. 一键防双开启动脚本 [`router/START-BRILLIANCE.bat`](router/START-BRILLIANCE.bat)
- Windows Python `HTTPServer` 默认允许端口复用，直接双击重开会与旧进程抢显存撞 OOM。本脚本在启动前自动精准清理旧的 `brilliance_router.py` 和 `radiance-patched.exe`，等待 2 秒释放显存后再拉起唯一实例。

### 3. 上游 C++ Bug 修复 [`patches/01-upstream-3-bugfixes.patch`](patches/01-upstream-3-bugfixes.patch)
针对 `Brilliance v2026.12.14`（`61ef505`）修复了 3 处真实踩出来的底层问题（已同步提交至上游 Issue：[#34](https://github.com/adamczhang/Brilliance/issues/34)）：
1. **`win/device/hipnative.cpp:2295`**：Windows AMD HIP（`gfx1201`）在 `copy_kernels()` 为 false 且遇到多段拷贝（`n > 1`）时漏走 `brl_hip_copy_ranges`。
2. **`core/kvstream/stage.cpp`**：`kvstream_enter` 从 staged 返回 ring 时无条件清空 KV 驻留映射表，导致多轮小工具调用产生大量误判 Miss；新增按 group 追踪的 `staged_dirty` 标记修复。
3. **`core/place/mover.cpp:2548`**：当显存 slab 与固定内存池同时占满（`to < 0 && g < 0`）时 `Mover::reclaim` 缺少回退路径；新增 Fallback A（淘汰已有固定内存副本的最冷显存单元）与 Fallback B（将冷单元退回 SSD 释放固定内存槽位）。

### 4. DSH NEXT 精准压缩公式 [`dsh/cordis.patch.example.yml`](dsh/cordis.patch.example.yml)
通过解析 DSH NEXT 内置 `compaction-basic` 逻辑可知，压缩触发线公式为：
```text
trigger = floor(min(contextWindow * 0.8, contextWindow - 65536))
```
- 如果直接填 `contextWindow: 65536`，会算出 `0` 并报错 `MODEL_SWITCH_COMPACTION_FAILED`；
- 配合物理 `96K`（`98,304`）上限时，将 DSH 的 `contextWindow` 设为 **`139264`**，即可精确在 **`73,728`（~72K）** 触发自动压缩，同时留下整整 **24K（72K → 96K）** 给当轮思考和回复，彻底避免“达到输出 token 上限”截断。

---

## 五、快速部署教程

### 1. 环境准备
- 获取 [Brilliance](https://github.com/adamczhang/Brilliance) `v2026.12.14` 源码或可执行文件；
- 建议从源码应用 [`patches/01-upstream-3-bugfixes.patch`](patches/01-upstream-3-bugfixes.patch)（如需 256K/512K 固态 KV 镜像，再应用 `02-nvme-disk-kv-mirror.patch` 并把 `patches/disk-kv/` 放入 `core/kvstream/`）重新编译得到 `radiance-patched.exe`；
- 下载模型：`Qwen4-35B-A3B-Uncensored-Radiance-IQ4R-V4-DFlash2`（`.rad` 格式）。

### 2. 修改路径并放置文件
默认路径为 `E:\Brilliance\`，如果你的存放位置不同，请统一修改：
- [`configs/radiance-96k.yaml`](configs/radiance-96k.yaml)（或 `80k` / `256k` / `512k`）中的 `disk-tier`、`model`、`kv-disk-path`、`expert-profile`、`expert-stats`；
- [`router/brilliance_router.py`](router/brilliance_router.py) 顶部的 `APP_DIR`、`RADIANCE_EXE`、`PROFILES` 路径（注意如果使用 `radiance-96k.yaml`，将 `PROFILES["qwen4-64k-fast"]["config"]` 指向它）。

### 3. 启动本地路由器
双击 [`router/START-BRILLIANCE.bat`](router/START-BRILLIANCE.bat)，看到监听 `http://127.0.0.1:18338/v1` 并预加载完成即可。

### 4. 接入 DSH NEXT（或其他 OpenAI 兼容 Agent）
- 将 [`dsh/cordis.patch.example.yml`](dsh/cordis.patch.example.yml) 合并到 `%USERPROFILE%\.dsh\profiles\desktop\cordis.patch.yml`；
- 将 [`dsh/AGENTS.example.md`](dsh/AGENTS.example.md) 放入 `%USERPROFILE%\.dsh\AGENTS.md`（DSH NEXT 会自动读取该全局指令文件）；
- 重启 DSH NEXT 即可使用。

---

## 六、核心避坑实录（必读）

1. **为什么 32GB 内存上 `host-pool-mib` 不能超过 `9472`？**
   - Windows 对 32GB 物理内存的 GPU 锁页上限（`proc-cap`）大约在 `12–13 GiB`；算上词表（`970 MiB`）和视觉编码器（`852 MiB`），`host-pool-mib: 9472` 已是硬上限（实测设 `9856` 会被系统 `proc-cap` 拒绝）。
   - 如果桌面软件（浏览器、远程软件等）抢走过多显存，多出来的少数专家会溢出到 `RAM store`（普通内存），此时解码会从 `160–190 tok/s` 降至 `100–130 tok/s`，冷预填充也会从 `5,000+` 降至 `~1,000 tok/s`。追求极致 `RAM store 0 B` 请用 `configs/radiance-80k.yaml`；若升级到 **64GB 物理内存**，锁页上限翻倍后即可全程无脑稳跑。
2. **远程控制软件选型避坑（向日葵 AMD AMF 显存泄漏）**
   - 实测向日葵在 AMD 显卡上开启硬件编码（`[AmfEnc] UpdateRCParams VBR`）会持续泄漏显存（约 **45–50 MiB/min**，一小时可漏到 `1.5–2.9 GiB`），直接把模型专家挤出显存。
   - **临时应对**：重连一次向日葵释放漏掉的显存，再双击 `START-BRILLIANCE.bat` 重载；**长期建议**换用 CPU 软编的 RustDesk 或 Sunshine + Moonlight。
3. **不要强行让英文微调底模用纯中文写 `<think>`**
   - `Qwen4-35B-A3B-Uncensored` 推理语料偏英文，强行在 system prompt 禁止英文思考会让模型在面对大量英文工具定义与报错时与自身概率分布对抗，显著增加 `<think>` 复读循环概率。**让模型用原生习惯思考、只在最后用中文回复**，速度最稳、逻辑最清晰。
4. **出现 `repetition loop` 或多次压缩后的正确做法**
   - 同一个会话里哪怕触发了 `loop-recover` 掐断，前面被污染的历史前缀依然留在上下文里；继续在原窗口追问极易再次掉回复读槽。配合 `HANDOFF.md` 或 DSH 的「移交会话」直接开启干净窗口接力，速度与智商立刻回满。

---

## 致谢与协议

- 本项目配置文件、脚本与补丁基于 **Apache-2.0** 协议开源。
- 致谢上游项目：[Brilliance](https://github.com/adamczhang/Brilliance)、Radiance、Qwen4、DFlash2 与 DSH NEXT。
