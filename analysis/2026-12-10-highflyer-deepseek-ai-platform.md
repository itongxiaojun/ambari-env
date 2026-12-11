# 幻方 / DeepSeek 算力平台拆解：HaiPlatform + 3FS + DeepSeek 可组合的参考栈

> 分析日期：2026-12-10　｜　来源：high-flyer.cn（官网 / 博客）、github.com/deepseek-ai、github.com/HFAiLab、SC24 论文 arXiv 2408.14158
> 口径说明：所有性能数字均标注出处。官网为 2022 年生产统计，论文为 2021–2024 自建集群实测，GitHub 为 2025-02 开源时压测。**三者不可混用**（见附录 A）。

---

## 0. 一页结论

**三个来源不是三件事，是同一条链上的三段。**

| 段 | 谁在做 | 代表物 | 开源状态 |
|---|---|---|---|
| 调度（把卡变成可分时分配的资源） | 幻方 AI | HAI Platform `hai-platform` | ✅ LGPL-3.0，**2023-10 后停更** |
| 存储（把 IO 从瓶颈上挪开） | 幻方 → DeepSeek | 3FS、smallpond、ffrecord | ✅ MIT |
| 消费侧（把卡跑满） | DeepSeek | FlashMLA / DeepGEMM / DeepEP / DualPipe / EPLB / DeepInfer | ✅ MIT / Apache-2.0，高频更新 |

**这套组合真正的价值不在"开源了什么"，而在"它证明了一条反共识路线能赢"**：用 10,000 张 **PCIe** A100（而非 NVLink SXM）建集群，性能做到 DGX-A100 的 80%，成本降到 60%，能耗降 40%。SC24 论文把这条路线拆成了三块可复制的补偿设计：HFReduce 绕过 PCIe 归约瓶颈、NVLink Bridge 补张量并行、存储计算融合网络 + 流量隔离。

**拼不起来的是什么**（本报告最重要部分）：

1. **`hfai.nn`、`hfreduce`、`HaiScale`、`HAI-LLM` 全部闭源**。官网首页主推三大件，只开源了 3FS。开源组合拿到的是"骨架"，不是幻方内部的"肌肉"。
2. **`hai-platform` 最后提交 2023-10-24**，三年无更新、15 个 issue 无人应答。当参考实现读可以，当底座直接用要自己接管维护。
3. **3FS 的门槛不在软件，在网络**：全链路 RDMA + FoundationDB + 每存储节点 16×15.36 TB NVMe。没有 RDMA 的机房，性能叙事不成立。
4. **分时调度对业务代码有侵入性要求**：任务必须实现挂起/断点续跑（5 秒窗口），否则被强杀。提高利用率的代价，不免费。

**一句话**：这套组合的正确用法是「**买它的设计，不买它的代码**」——用 3FS 的分离式架构、HAI Platform 的分时调度模型、DeepSeek 的 kernel 分层，去校准自建平台的架构决策；直接部署只适合有 k8s + RDMA 底的团队做验证环境。

---

## 1. 来源 A：high-flyer.cn 官网

### 1.1 站点结构

导航只有六个栏目：首页 / 技术博客 / 量化基金 / 幻方历程 / 加入我们 / 社会责任。技术内容集中在**首页（产品）**与**历程（时间线）**；博客是 2023 年的研究笔记，不含 3FS / DeepSeek 实现细节。

值得注意的是：**站点上找不到 "DeepSeek" 字样**。幻方（量化基金 + AI 基础研究）与 DeepSeek（模型公司）在公开叙事上已分离，桥接点是"萤火集群"这个算力母体。而 SC24 论文的署名单位正是 **DeepSeek-AI, Beijing**——这篇论文本身就是两个品牌之间唯一的公开技术接缝。

### 1.2 两代萤火集群（按官网 DOM 逐年校对）

| | 萤火一号（2020 投用） | 萤火二号（2021 一期 → 2022 扩容） |
|---|---|---|
| 投资 | 近 2 亿元 | **10 亿元** |
| 规模 | 1,100 加速卡（2019 年注册时先用 500 卡起步） | 一期建成后经 800 口交换机扩容翻倍 → 10,000 张 PCIe A100（论文口径） |
| 互联 | 节点间 200 Gbps | 200 Gbps + 800 口交换机互联 + 核心扩展子树 |
| 关键革新 | 自研软硬件起步 | **任务级分时调度**、3FS、hfreduce、hfai.nn |
| 运行数据 | 约一年半后谢幕（2021 年） | 2022 年：平均占用率 96%+，全年 135 万任务 / 5,674 万 GPU 时 |
| 公益算力 | — | 1,533 万 GPU 时（占全年 27%） |

> ⚠️ 常见误记：把"萤火二号立项"记在 2020 年。官网 DOM 逐年核对后，**十亿建设属于 2021 年**，2020 年是"萤火一号投入使用"。

### 1.3 官网主推的四个自研件

| 组件 | 官网说法 | 量化指标 | 是否开源 |
|---|---|---|---|
| **调度系统** | "任务级分时共享"，秒级响应 | 集群使用率 96%、GPU 使用率 85%（2022-02） | ✅ `hai-platform`（2023-10 停更） |
| **hfai.nn** | 针对萤火定制硬件优化的算子库 | LSTM 快 20%–6 倍；Attention 快 30% | ❌ 无公开仓库 |
| **hfreduce** | 定制硬件的 allreduce 方案，"无需专用硬件也有良好通讯能力" | BERT-Large 100 节点训练提速 20% | ❌ 无公开仓库 |
| **3FS** | 自研分布式并行文件系统，"压榨物理高速网络带宽" | IO 响应 18 亿次/秒；读写 7.0 TB/s（读 8.0 / 写 500 GB/s） | ✅ `deepseek-ai/3FS`（MIT） |

这张表就是整份报告的核心矛盾：**官网讲"三大件协同"，开源只放出了其中一件。**

### 1.4 历程时间线（逐年校对版）

| 年份 | 事件 |
|---|---|
| 2016 | 10-21，第一个深度学习模型生成仓位上线实盘（GPU 计算） |
| 2017 | 策略全面 AI 化；单机训练遇算力瓶颈，开始寻求大规模算力方案 |
| 2018 | 确立 AI 为主要方向；获金牛奖；启动自研集群 |
| 2019 | 幻方 AI 注册；自研萤火一号（**500 卡**，200 Gbps）；香港九号牌；跻身百亿私募 |
| 2020 | **萤火一号正式投用**（1,100 卡，近 2 亿）；获批 QFII |
| 2021 | **投入十亿建设萤火二号一期**：任务级分时调度 + 200 Gbps + 3FS + hfreduce + hfai.nn；萤火一号谢幕；公益工作小组成立 |
| 2022 | **800 口交换机架构革新，算力翻倍**；hfai 框架让模型加速 50–100%；全年满载 96%；135 万任务 / 5,674 万 GPU 时；捐赠 2.2138 亿（员工"一只平凡的小猪"另捐 1.38 亿） |

---

## 2. 来源 B：技术博客（7 篇）

站点未标注发布日期。按内容判断集中在 **2023 年前后**（LLaMA-2 于 2023-07、StreamingLLM 于 2023-09 发布）。

| 篇目 | 主题 | 对"算力平台"的用处 |
|---|---|---|
| `hai-llm` | HAI-LLM：ZeRO 数据并行 / 流水 / 张量 / 序列四种并行 | ⭐ **平台一手材料**：训练框架并行策略 |
| `cc_cleaner` | PB 级数据清洗流水线，适配萤火集群 | ⭐ **平台一手材料**：可中断任务 + 3FS 吞吐实证 |
| `flash_attn` | FlashAttention 原理（论文解读） | 间接：HAI-LLM 全系采用 FA，IO 感知是主线 |
| `gpt-4` | GPT-4 架构与并行策略推算 | 间接：3D 并行规模换算方法论 |
| `continuous-batching` | 连续批处理（AnyScale 译文） | 间接：推理侧优化取向 |
| `streamingllm` | attention sinks + 滑动 KV 缓存（MIT 论文解读） | 间接：长上下文与 KV 管理 |
| `llama2-1` | LLaMA-2 数据打标流程 | 弱相关：数据工程 |

### 2.1 两篇真正有用的事实

**`hai-llm`**：万亿参数模型用 Adam 混合精度，仅模型状态量就要约 **12 TB 显存**（≈400 张 40 GB A100）；激活值另需 400+ GiB。HAI-LLM 的解法是四种并行正交组合，并提供 `hai_llm.optim.ZeroOptimizer` 自动切分优化器状态 + 梯度同步。→ **这是"PCIe A100 + 分时调度"能跑万亿模型的软件前提**。

**`cc_cleaner`**：两个细节直接印证平台设计——

- 基于 3FS（**高达 7 TB/s 读、500 GB/s 写**）大幅提升文件处理效率；
- **"适配了萤火集群，任务被打断重启之后，不会重复处理数据，无需额外异常处理"** + 自动水平扩容。

第二点是分时调度的隐藏成本：平台要求所有离线任务**天然幂等 + 可断点**。幻方把这套语义下沉到框架层（cc_cleaner 内置），而非要求每个用户实现。

---

## 3. 来源 C：GitHub `deepseek-ai`（47 个仓库）

按"在算力平台里的位置"重排，而非按 star：

### 3.1 分层全景

| 层 | 仓库 | ★ | 一句话 |
|---|---|---|---|
| **存储 / 数据** | `3FS` | 10.5k | 分离式并行文件系统，CRAQ 强一致，RDMA |
| | `smallpond` | 5.0k | DuckDB + 3FS 的轻量数据处理，PB 级，无常驻服务 |
| **通信 / 并行** | `DeepEP` | 10.5k | 首个开源 MoE EP 通信库，NVLink + RDMA，原生 FP8 dispatch |
| | `DualPipe` | 3.0k | 双向流水并行，计算-通信重叠 |
| | `EPLB` | 1.5k | 专家并行负载均衡器 |
| | `profile-data` | 1.2k | V3/R1 计算-通信重叠的可复现分析数据 |
| **Kernel** | `FlashMLA` | 13.4k | Hopper MLA 解码核；3000 GB/s 带宽受限 / 580 TFLOPS |
| | `DeepGEMM` | 9.3k | FP8 GEMM，Hopper 上 1350+ TFLOPS，JIT，核心 300 行 |
| | `DeepSelect` / `TileKernels` / `DeepJIT` | 0.5–2.1k | TopK、tilelang kernel 库、xPU JIT |
| **训练框架** | `DeepSpec` / `ESFT` | 7.4k / 0.8k | 投机解码训练、专家特化微调 |
| **推理** | `DeepInfer` | 28.0k | 生产推理框架（**offline 版**），SM100 + Ascend 950 |
| | `DeepSeek-V3 / R1 / V3.2-Exp` | 92k–105k | 模型与权重 |
| **索引 / 叙事** | `open-infra-index` | 8.1k | 开源周总目录 + SC24/ISCA25 论文入口 |

### 3.2 与"平台"直接相关的六个

**`3FS`** — 四组件：cluster manager（多活、主备选举、配置存 ZooKeeper/etcd）、metadata service（**无状态**，元数据落 FoundationDB）、storage service（本地 NVMe，CRAQ 链式复制）、client（FUSE + 原生异步零拷贝 USRBIO）。公开压测：180 存储节点 → **6.6 TiB/s 聚合读**；GraySort 110.5 TiB / 30 分 14 秒 = **3.66 TiB/min**；KVCache 单客户端峰值 **40 GiB/s**。

**`smallpond`** — `pip install smallpond`，DuckDB 做执行引擎、3FS 做存储，**无常驻服务**。数据准备环节最轻的入口，也是唯一能在单机先跑起来的组件。

**`DeepInfer`** — 明确标注 "offline inference"，**且不包含**：KV cache 系统、PD 分离、DP 副本间负载均衡。开源版是"引擎"，不是"服务"。硬件：SM100 与昇腾 950（aarch64）。

**`open-infra-index`** — 2025-02 开源周总目录：Day1 FlashMLA → Day2 DeepEP → Day3 DeepGEMM → Day4 DualPipe/EPLB/profile-data → Day5 3FS + smallpond → Day6 推理系统概览。**理解 DeepSeek 基建全貌的唯一提纲**。

**Day 6 生产数字**（可直接引用）：prefill 用 EP32（4 节点，每卡 9 routed + 1 shared），decode 用 EP144（18 节点，每卡 2 routed + 1 shared）；单 H800 节点 **73.7k 输入 token/s、14.8k 输出 token/s**；成本利润率 **545%**。

### 3.3 HFAiLab 侧（幻方 AI 官方组织）

| 仓库 | ★ | 说明 | 最后提交 |
|---|---|---|---|
| `hai-platform` | 771 | 任务级 GPU 分时调度平台，LGPL-3.0 | **2023-10-24** |
| `hai-platform-studio` | 56 | 配套 Web UI（TypeScript） | **2023-05-11** |
| `ffrecord` | 253 | FireFlyer Record 格式，训练样本读写库 | — |
| `hfai-models` | 174 | 幻方模型库 | — |
| `pytorch_distributed` | 27 | 萤火集群分布式训练方法对比 | — |

**活跃度对比最刺眼**：`hai-platform` 三年未更新、15 个 issue 挂着；而 `deepseek-ai` 侧 47 个仓库几乎全部在 2026-12 有提交，`DeepInfer` 2026-10 才创建、已有 324 个 open issue。**一边是冻结的参考实现，一边是活的工程前线。**

---

## 4. 来源 D：SC24 论文《Fire-Flyer AI-HPC》的一手参数

这是整份材料里**唯一系统交代"软硬协同怎么设计"的文档**（arXiv 2408.14158，2024-08，署名 DeepSeek-AI）。以下均为论文原文数字。

### 4.1 节点架构：8 卡 PCIe，不用 PCIe Switch

| 项 | 幻方 PCIe 架构 | 对照 DGX-A100 |
|---|---|---|
| GPU | 8 × PCIe A100-40GB | 8 × SXM-A100-40GB |
| 节点内互联 | **600 GB/s**（后期加装 NVLink Bridge，两两成对） | 600 GB/s 全卡互联（NVSwitch） |
| 网卡 | **1 × CX6 200 Gbps IB** | 9 × CX6 200 Gbps |
| 拓扑 | 8 GPU + 1 IB NIC 直连 CPU，**不用 PCIe Switch** | — |
| 代价 | GPU5/GPU6 共享同一 PCIe root port；IB 独占一个 root complex 以避免干扰 | — |

论文的设计取舍很明确：**单张 200 Gbps 网卡就够喂 8 张 PCIe A100 的存储 IO 与计算通信**——这是"少网卡"路线的物理前提。

### 4.2 网络：两层 Fat-Tree + 存储计算融合

| 项 | 数值 |
|---|---|
| 拓扑 | 两层 Fat-Tree，**两个 zone**，每 zone 800 口，各接约 600 个计算节点 |
| 规模 | ≈1,250 个计算节点 + ≈200 个存储服务器（10,000 GPU） |
| 交换机 | Mellanox QM8700（40 口 ×200 Gbps）；**全集群仅 122 台** |
| 对照 | 同规模 DGX-A100 三层 Fat-Tree 需 1,320 台交换机 |
| 存储接入 | 每台存储服务器 2 张 IB 网卡，分别接两个 zone → **所有计算节点共享同一套存储** |
| 跨 zone | 仅少量链路互联；**调度器保证跨 zone 任务最多一个**，避免拥塞 |

来源：论文 §III-B、Table II。"122 vs 1,320 台交换机"和"网络成本降 40%"是这套架构最容易被低估的省钱点。

### 4.3 三块补偿设计（PCIe 路线为什么能赢）

| 补偿件 | 解决什么 | 关键数字 |
|---|---|---|
| **HFReduce** | PCIe 卡无 NVLink、NCCL 在 PCIe 上归约效率低 | 用 CPU 做归约 + Copy Engine 异步传输，数据只需 1 次 D2H + 1 次 H2D（NCCL 需 2 倍 PCIe 带宽）；节点间带宽 **6.3–8.1 GB/s**（NCCL 仅 1.6–4.8 GB/s）；插 NVLink Bridge 后 **>10 GB/s**；比 Torch DDP 的 NCCL 后端**快约一倍** |
| **HaiScale** | 并行策略要贴合 PCIe 拓扑 | DDP 用 HFReduce 做后端，32→512 卡**近 88% 并行扩展性**；MoE 模型 40→640 卡并行效率 **76.14%**（320 卡时 **92.92%**）；FSDP 16→128 卡 **95% 扩展性**，训练时间比 PyTorch FSDP 少一半 |
| **存储计算融合网络** | 3FS 流量与 allreduce 抢带宽 | IB SL→VL 映射做**四类流量隔离**（HFReduce / NCCL / 3FS / 其他）；存储节点均匀分散到 leaf；3FS 侧做 request-to-send 流控 |

论文还点出一个反直觉根因：AMD EPYC Rome **不支持 chained write**，GPU↔IB NIC 实测上限约 9 GiB/s，所以 NCCL 在 PCIe 上只有 4 GB/s——**HFReduce 用 CPU 归约正是绕开这个硬件缺陷**。

### 4.4 成本与能耗

| 指标 | 结果 |
|---|---|
| TF32 / FP16 GEMM 性能 | DGX-A100 的 **83%** |
| GPU 成本 | **60%** |
| 能耗 | **60%（降 40%）** |
| 综合结论 | **"80% 性能、60% 成本"** |

### 4.5 3FS 在生产集群里的实际参数

| 项 | 数值 |
|---|---|
| 存储节点 | **180 台** |
| 单节点 | 16 × 15.36 TB PCIe 4.0 NVMe + 2 × CX6 200 Gbps IB |
| 理论出口带宽 | 360 × 200 Gbps = **9 TB/s** |
| **实测聚合读** | **8 TB/s** |
| 容量 | 2,880 块 NVMe，**双副本下 20+ PiB** |

> 这与 GitHub README 的 6.6 TiB/s（180 节点、2025 年压测）不冲突：**同一拓扑，不同测试条件**。论文的 8 TB/s 是含生产负载的自建集群值，README 的 6.6 TiB/s 是可复现压测值（含训练背景流量）。

### 4.6 稳定性工程（论文最实用的一节）

| 机制 | 做法 | 效果 |
|---|---|---|
| **Checkpoint Manager** | 借 3FS 高写带宽，**异步秒级**落盘 | 硬件故障最多丢 **5 分钟**进度；千节点集群下灾备开销可忽略 |
| **Validator** | 每周跑验证程序（如满显存 GEMM 检查计算逻辑错） | 自动隔离坏节点，保证被调度的节点都是好的 |
| **故障画像** | 统计全年 Xid 错误 | **Xid74（NVLink）占 42.57%**、Xid43（非法访存）占 33.48%；IB 链路故障占硬件故障 **30%**（不含 Xid74） |

**Xid74 占比最高这条极具实操价值**：PCIe A100 后期加装的 NVLink Bridge 连接器是整集群最脆弱的部件——省钱的架构选择，把故障集中到了一个可预测的点上。

### 4.7 论文的自我否定：下一代要换架构

论文 §IX 明确：面向 MoE 训练，**PCIe 单网卡路线到顶了**，下一代要上 **multi-NIC + Multi-Plane 网络**。这与 DeepSeek 后续 EP144 跨 18 节点的做法完全吻合（EP 通信量远超 allreduce）。**也就是说：幻方 2021 年的架构，在 2025 年的 MoE 时代已经不再是最优解。**

---

## 5. 组合视图：五层参考架构

```mermaid
flowchart TB
    subgraph L4["L4 模型与应用"]
        M1["DeepSeek-V3 / R1 / V3.2-Exp / V4.1-Flash"]
        M2["业务：对话 / 代码 / 文档 / Agent"]
    end
    subgraph L3["L3 训练与推理框架"]
        T1["训练：HAI-LLM + HaiScale + HFReduce（均闭源）+ DeepSpec/ESFT"]
        T2["推理：DeepInfer（offline）+ PD 分离 / KV 系统 / DP 负载均衡（需自建）"]
        K1["Kernel：FlashMLA · DeepGEMM · DeepSelect · TileKernels"]
        C1["通信：DeepEP · DualPipe · EPLB · HFReduce（闭源）"]
    end
    subgraph L2["L2 调度"]
        S1["HAI Platform：server / scheduler / launcher / k8swatcher"]
        S2["hub · haproxy · manager · dbs · monitor · checkpoint manager"]
        S3["hai-cli · haienv · studio · jupyter"]
    end
    subgraph L1["L1 存储"]
        F1["3FS：cluster mgr · meta svc · storage svc · client(FUSE/USRBIO)"]
        F2["FoundationDB（元数据） · ZooKeeper/etcd（配置）"]
        F3["smallpond（DuckDB） · ffrecord（样本格式）"]
    end
    subgraph L0["L0 硬件与网络"]
        H1["PCIe A100 集群（1,250 计算 + 200 存储节点）"]
        H2["两层 Fat-Tree · 2 zone × 800 口 · 122 台交换机"]
        H3["200 Gbps IB · 2,880 块 NVMe · 流量隔离 SL/VL"]
    end
    L4 --> L3 --> L2 --> L1 --> L0
    L3 -.->|checkpoint 秒级异步 / KVCache| L1
    L2 -.->|任务读写 · 5 秒挂起窗口| L1
```

### 5.1 逐层职责与可得性

| 层 | 幻方怎么做 | 开源可得 | 自建要补的 |
|---|---|---|---|
| **L0 硬件** | PCIe A100 + 200 Gb IB + 800 口交换 | — | 交换机选型、RoCE 无损（PFC/ECN）、NUMA 绑定 |
| **L1 存储** | 3FS（实测 8 TB/s）+ ffrecord | ✅ 3FS / smallpond / ffrecord | FDB 运维、USRBIO 适配、容量与副本规划 |
| **L2 调度** | 任务级分时、优先级配额、5 秒优雅挂起、checkpoint manager | ✅ hai-platform（停更） | 调度器维护、配额模型、k8s 版本对齐 |
| **L3 框架** | HAI-LLM 四并行 + HaiScale + HFReduce + hfai.nn | ⚠️ 仅 kernel/通信层 | **训练框架本身、算子库、allreduce 全要自研** |
| **L4 模型** | 自研 V3/R1/V3.2/V4.1 | ✅ 权重 + 推理引擎 | KV 系统、PD 分离、网关、计量 |

### 5.2 L2 的模块结构（`hai-platform` 实测）

文档自述 8 个模块，分三组：

- **交互与接口**：`hub`、`haproxy`、`server`（API 响应 → 写库）
- **调度与管理**：`scheduler`（轮询未完成任务 → 按规则选任务）、`launcher`（创建 k8s 对象：manager pod + 执行 pod）、`manager`、`k8swatcher`（服务请求缓存）
- **监控与固化**：`dbs`、`monitor`

代码目录还能看到 `marsv2`、`roman_parliament`（配额/优先级治理）、`experiment_manager`、`cloud_storage`、`exporter`。

调度规则（文档原文要点）：优先级从高到低；同级先到先服务；**同一用户同优先级不互相打断**；`ABOVE_NORMAL` 任务跑满 30 分钟自动降为 `NORMAL`；被打断任务恢复时**从头执行**，靠用户代码里的 checkpoint 续跑。

> 论文口径：HAI Platform "鼓励用户一次用满多卡"，节点级利用率可达 **99%**；官网口径 96%；`hai-platform` 文档口径 95%+。三个数字分别对应"某类任务/某年生产/超 1,500 节点"三种场景。

---

## 6. 组件矩阵：用不用、怎么替、坑在哪

| 组件 | 定位 | 许可证 | 部署前置 | 真实门槛 | 替代方案 |
|---|---|---|---|---|---|
| `hai-platform` | 分时调度平台 | LGPL-3.0 | k8s + 集中存储 + 可选 RDMA | 停更 3 年；需自维护 | Volcano / Run:ai / Slurm + 自研配额 |
| `3FS` | 并行文件系统 | MIT | RDMA + FDB 7.1+ + libfuse 3.16.1 + Rust 1.75+ | 全链路 RDMA；编译需 `-DSHUFFLE_METHOD` 锁版本 | WekaFS / Lustre / CephFS / JuiceFS |
| `smallpond` | 数据处理 | MIT | Python 3.8–3.12 + 3FS | 与 3FS 强耦合 | Spark / DuckDB 直连 / Ray Data |
| `ffrecord` | 样本格式 | 见仓库 | 无 | 生态小 | WebDataset / Mosaic MDS |
| `DeepEP` | MoE EP 通信 | MIT | Hopper + NVLink/RDMA | 需配 EPLB 才有意义 | NCCL / 自研 all2all |
| `DeepGEMM` | FP8 GEMM | MIT | Hopper（SM90） | FP8 需模型侧配合 | cuBLAS / Triton / CUTLASS |
| `FlashMLA` | MLA 解码核 | MIT | Hopper | 只服务 MLA 结构 | FlashAttention / FlashInfer |
| `DualPipe` | 流水并行 | MIT | 多机 | 与 V3 结构绑定 | 1F1B / ZeroBubble |
| `EPLB` | 专家负载均衡 | MIT | — | 需专家热度数据 | 自研 rebalance |
| `DeepInfer` | 推理引擎 | Apache-2.0 | SM100 / Ascend 950 | **offline**，缺 KV 系统 / PD 分离 / DP LB | vLLM / SGLang |

**选型建议（按投入产出排序）**：
1. **优先抄架构，不抄代码**：3FS 的"分离式 + 无状态元数据 + CRAQ"、HAI Platform 的"任务级分时"、HF2 的"两层 Fat-Tree + 存储计算融合"，是三个可直接迁移的设计决策。
2. **kernel 层按模型结构取用**：只跑非 MLA 模型时 FlashMLA 无用；不做 MoE 时 DeepEP/EPLB 无用。DeepGEMM 通用性最好。
3. **`hai-platform` 只做参考**：读它 `scheduler` 与 `launcher` 解耦的设计（调度决策 vs k8s 对象创建分离），比部署它更有价值。

---

## 7. 三条端到端链路

### 7.1 数据 → 训练样本

| 步 | 动作 | 组件 | 3FS 的作用 |
|---|---|---|---|
| 1 | 原始语料（Common Crawl，PB 级）落盘 | 3FS | 单集群承载 PB 级，避免多套存储拼接 |
| 2 | 清洗：URL 过滤（4.6M 域名黑名单）→ WET → meta 索引 + minhash | `cc_cleaner` 模式 | 高带宽让"全量重跑"可行 |
| 3 | 全局去重：128 位 hash 分块，按资源二次分片（10 节点 ×256 核 → 模 2560） | smallpond / DuckDB | 高吞吐随机读写 |
| 4 | 样本序列化 | `ffrecord` | 顺序大块读 |
| 5 | 训练时 DataLoader 随机采样 | 3FS FUSE / USRBIO | **免预取、免 shuffle**（3FS 设计目标之一） |

> 关键设计：把"任务被打断不重复处理"下沉到框架层，靠 meta 文件做幂等。这是分时调度能用在**离线批处理**上的前提。

### 7.2 任务 → 训练 → checkpoint

| 步 | 动作 | 组件 |
|---|---|---|
| 1 | `hai-cli python train.py -- -n 8` 提交（`-n` 为节点数） | hai-cli |
| 2 | server 写库 → scheduler 轮询 → 选任务交 launcher | scheduler |
| 3 | launcher 创建 k8s 对象（manager pod + 执行 pod） | launcher / k8s |
| 4 | 容器内 `hfai.multiprocessing.spawn` 启动，注入节点/rank/NUMA 绑定 | hfai SDK |
| 5 | HaiScale 四并行 + HFReduce allreduce（走 CPU 归约 + CE 异步） | HaiScale（闭源） |
| 6 | **每 5 分钟异步 checkpoint 直写 3FS，秒级完成** | checkpoint manager |
| 7 | 收到挂起信号 → `receive_suspend_command()` → 存 ckpt → `go_suspend()`（5 秒窗口） | hfai.client |
| 8 | 重新排队 → 拉起 → 从 ckpt 恢复（故障场景最多丢 5 分钟） | scheduler |

> 3FS 在这里的价值被低估：**大规模 checkpoint 是"突发高带宽 + 并行多文件"负载**，本地盘或 NFS 会成为隐性瓶颈。论文明确：正是 3FS 的高写带宽让"秒级异步保存"成立，从而让"千节点集群灾备开销可忽略"。

### 7.3 模型 → 推理 → KVCache

| 步 | 动作 | 组件 | 备注 |
|---|---|---|---|
| 1 | 权重加载 | 3FS / 本地 | 3FS 亦用于 embedding 向量检索 |
| 2 | Prefill：EP32，4 节点，每卡 9 routed + 1 shared | DeepEP + DeepGEMM + FlashMLA | 双 micro-batch 重叠通信 |
| 3 | Decode：EP144，18 节点，每卡 2 routed + 1 shared | DeepEP 低延迟核 | 5 段流水重叠 |
| 4 | KVCache 命中查询 | **3FS（KVCache 场景）** | 单客户端峰值 40 GiB/s，容量远大于 DRAM |
| 5 | 负载均衡 | Prefill / Decode / Expert 三级均衡器 | 开源版 `DeepInfer` 不含此部分 |
| 6 | 对外服务 | 网关 + 计量 | 73.7k 入 / 14.8k 出 token/s per H800 节点 |

> **这是商业化价值最高的一段**：3FS 从"训练存储"扩展到"推理 KVCache 层"，把 KV 从 DRAM 挪到 SSD 池，容量提升一个量级而成本下降。这也是"把 KV Cache 变成资产"叙事的直接依据。

---

## 8. 落地规模与容量规划

### 8.1 三档形态

| 档位 | 规模 | 存储 | 网络 | 适用 |
|---|---|---|---|---|
| **验证档** | 8–32 卡（1–4 节点） | 单机 NVMe / 3–5 节点小 3FS | 100–200 Gb | POC、跑通链路、测分时调度 |
| **部门档** | 128–256 卡 | 10–20 存储节点 | 200 Gb RoCE | 单团队训练 + 推理混布 |
| **生产档** | 1,000+ 卡 | 按 §8.2 配比 | 200–400 Gb IB | 对标幻方 1,250 节点 / 96% 占用 |

### 8.2 存储配比（用论文生产配置反推）

幻方生产配置：**180 个存储节点 : 1,250 个计算节点 ≈ 1 : 7**。单存储节点 16×15.36 TB NVMe + 2×200 Gbps，实测聚合读 8 TB/s ÷ 180 ≈ **44 GB/s 每存储节点**。

- 裸容量：2,880 × 15.36 TB ≈ **44 PB**；双副本后可用 **20+ PiB**（论文口径）
- 对照：3FS README 压测是 180 存储节点对 500+ 客户端节点（≈1:2.8），客户负载更重

**容量估算公式**（需 POC 校准，别直接照抄）：

```
所需读带宽 ≈ 卡数 × 每卡样本吞吐 × (1 + 冗余系数)
存储节点数 ≈ 所需读带宽 ÷ 44 GB/s          # 按论文实测值
```

示例：1,000 卡 × 200 MB/s × 1.5 ≈ 300 GB/s → 约 7 个满配存储节点。**但生产上决定性因素是 checkpoint 突发带宽与 KVCache，不是稳态 DataLoader**——所以实际应按 **1:7** 而不是算出来的 1:140 配比。

### 8.3 网络：真正的分水岭

- 3FS 四个组件**全部**跑在 RDMA 上（IB 或 RoCE）。
- 没有 RDMA → 3FS 退化为普通分布式 FS，8 TB/s 叙事不成立 → 整套组合的性价比优势消失。
- RoCE 需无损配置（PFC + ECN），运维难点，比 IB 便宜但更折腾。
- 论文还给了两个必做项：**IB SL→VL 四类流量隔离**（HFReduce / NCCL / 3FS / 其他）+ **调度器限制跨 zone 任务数**。这两条不做，融合网络就会互相踩踏。

---

## 9. 风险与边界

| # | 风险 | 具体表现 | 缓解 |
|---|---|---|---|
| 1 | **`hai-platform` 停更** | 最后提交 2023-10，15 issue 无响应；k8s 版本、Python 依赖已过时 | 当设计参考；或 fork 后自维护 |
| 2 | **核心件闭源** | `hfai.nn` / `hfreduce` / `HaiScale` / `HAI-LLM` 均无公开仓库 | 用 DeepGEMM/DeepEP 替代通信与 GEMM；算子库自研 |
| 3 | **3FS 的 RDMA 前置** | 无 RDMA 则性能崩塌；RoCE 无损配置复杂 | 先验证网络，再谈存储 |
| 4 | **FUSE 小 IO 瓶颈** | FUSE 仅约 400K 次/s 4 KiB 读，锁竞争导致不随并发扩展；Linux 5.x FUSE 不支持同文件并发写 | 关键路径改 USRBIO 原生 API（要改代码） |
| 5 | **FoundationDB 运维复杂度** | 元数据全押 FDB，需独立运维能力 | 小规模可用单机 FDB 验证；生产需专人 |
| 6 | **编译版本锁定** | `std::shuffle` 历史问题，必须显式 `-DSHUFFLE_METHOD=g++10/g++11`，部署后不可改 | 首次部署即固定工具链 |
| 7 | **分时调度侵入业务** | 任务必须 5 秒内保存 ckpt；恢复时从头执行 | 框架层封装幂等 + checkpoint |
| 8 | **任务粒度粗** | 最小 1 节点 / 8 卡；小任务与推理服务混布效率低 | 另设推理资源池，或做碎片拼整 |
| 9 | **`DeepInfer` 非完整服务** | 明确不含 KV 系统、PD 分离、DP 负载均衡；仅 offline | 自建服务层，或选 vLLM/SGLang |
| 10 | **架构代际过时** | 论文 §IX 承认 PCIe 单网卡路线到顶，MoE 需 multi-NIC + Multi-Plane | 新集群按 EP 通信量设计，别抄 2021 的网卡配比 |
| 11 | **NVLink Bridge 是脆弱点** | Xid74 占 GPU 故障 42.57% | 备件 + 压力测试剔除 + 每周 validator |
| 12 | **指标口径易混用** | 官网 7.0 TB/s（2022）vs 论文 8 TB/s（自建实测）vs GitHub 6.6 TiB/s（2025 压测） | 引用必须带口径与日期（附录 A） |

---

## 10. 结论

1. **稀缺性在于"全栈都被验证过"**：从 10,000 卡集群的软硬协同（SC24）到推理侧 545% 成本利润率（Day 6），每一层都有公开数字。业界多数方案只能提供其中一层。
2. **可复制性被两件事限制**：闭源三大件（`hfai.nn`/`hfreduce`/`HaiScale`）决定"性能上限拿不到"；RDMA 网络这个硬门槛决定"架构本身能不能落地"。
3. **最有迁移价值的是四个设计决策**，不是代码：
   - **任务级分时调度** ——把利用率从独占制的 40–50% 推到 96%，代价是业务必须可中断；
   - **存储与计算分离 + 元数据无状态** ——存储集群独立扩容，且一套 3FS 同时服务训练、checkpoint、KVCache；
   - **两层 Fat-Tree + 存储计算融合** ——1,320 台交换机降到 122 台，网络成本降 40%；
   - **用软件补硬件**（HFReduce/HaiScale）——80% 性能、60% 成本，这是整条路线的商业合理性来源。
4. **对 Redoop Compute 可直接用的证据点**：现有 deck 第 6 页（存储）与第 7 页（训练平台）的事实基础成立，可补三个更强证据——`1:7` 存储/计算配比、`99% / 96% / 85%` 三级利用率口径、`545%` 推理成本利润率。**但要注意**：deck 已把 6 TiB/s 标注为"设计目标"；论文的 8 TB/s 与 GitHub 的 6.6 TiB/s 分别是"自建实测"与"公开压测"，对外引用必须区分，不能合并成一个数。

---

## 附录 A：指标口径对照（关键——引用前必看）

| 指标 | 值 | 出处 | 口径 |
|---|---|---|---|
| **3FS 实测聚合读** | **8 TB/s** | SC24 论文 §VI | 180 存储节点，10,000 卡生产集群，含生产负载 |
| 3FS 理论出口带宽 | 9 TB/s | 同上 | 360 × 200 Gbps |
| 3FS 容量 | 20+ PiB 可用 | 同上 | 2,880 × 15.36 TB，双副本 |
| 聚合读 | 7.0 TB/s（读 8.0 / 写 500 GB/s） | high-flyer.cn 首页 | 萤火二号，2022-02 统计 |
| IO 响应 | 18 亿次/秒 | high-flyer.cn 首页 | 同上 |
| 集群 / GPU 使用率 | 96% / 85% | high-flyer.cn 首页 | 2022-02 |
| 聚合读 | 约 6.6 TiB/s | 3FS README | 180 节点压测，含训练背景流量 |
| GraySort | 110.5 TiB / 30 分 14 秒 = 3.66 TiB/min | 3FS README | 25 存储 + 50 计算节点 |
| KVCache 峰值 | 40 GiB/s 单客户端 | 3FS README | 1×400 Gbps NIC |
| 集群规模 | 1,500+ 计算节点，占用 95%+，GPU 75%+ | `hai-platform` docs | 幻方自建集群 |
| 节点级利用率 | 99% | SC24 论文 §VI | HAI Platform 鼓励满卡任务 |
| 硬件规模 | 10,000 张 PCIe A100 | SC24 论文 | 1,250 计算 + 200 存储节点 |
| 性价比 | 80% 性能 / 60% 成本 / 能耗 −40% | SC24 论文 | 对 DGX-A100 |
| HFReduce 带宽 | 6.3–8.1 GB/s（NVLink 后 >10） | SC24 论文 | 186 MiB allreduce，节点间 |
| 推理吞吐 | 73.7k 入 / 14.8k 出 token/s | open-infra-index Day 6 | 单 H800 节点，生产在线服务 |
| 成本利润率 | 545% | 同上 | 理论收入 / 成本 |

> ⚠️ **三组不可互换的数字**：`8 TB/s`（自建集群实测，TB 十进制）、`6.6 TiB/s`（开源压测，TiB 二进制）、`7.0 TB/s`（2022 宣传口径）。规模、负载、测试方法全不同。对客户讲性能时，务必说明是"论文实测"还是"开源压测"。

## 附录 B：来源清单

**官网 / 博客**
- <https://www.high-flyer.cn/> — 首页（萤火二号、三大件、运营指标）
- <https://www.high-flyer.cn/history/> — 历程（逐年 DOM 校对）
- <https://www.high-flyer.cn/blog/> — 博客索引（7 篇）
- <https://www.high-flyer.cn/blog/hai-llm/> — HAI-LLM 训练工具
- <https://www.high-flyer.cn/blog/cc_cleaner/> — 数据清洗 + 3FS 吞吐实证

**GitHub / 论文**
- <https://arxiv.org/abs/2408.14158> — *Fire-Flyer AI-HPC*（SC24），本报告 §4 全部数字来源
- <https://github.com/deepseek-ai/3FS> — 及 `docs/design_notes.md`
- <https://github.com/deepseek-ai/smallpond>
- <https://github.com/deepseek-ai/open-infra-index> — 2025-02 开源周总目录
- <https://github.com/deepseek-ai/DeepInfer>
- <https://github.com/HFAiLab/hai-platform> — 及 `docs/start/hai_intro.html`、`docs/guide/schedule.html`
- <https://arxiv.org/abs/2505.09343> — *Insights into DeepSeek-V3*（ISCA25）
