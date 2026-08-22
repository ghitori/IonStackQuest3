# IonStack Quest3 (52168470052900520) Bug 修复清单

> 状态：工作区未提交（测试阶段）。所有修复经真机验证：设备不再崩溃重启，CFI 阶段可从任意
> KASLR 泄漏值自动校准到成功，pipe 阶段可稳定完成物理读写并安装 root。

---

## A. 崩溃 / 设备重启类（内核 panic）

### A1. `PIPE_SLAB_SIZE` 越界读写（设备重启的根因之一）

**问题**：`common.h` 中 `PIPE_SLAB_SIZE = PIPE_OBJECT_SIZE(0x1000=4KB) × 16 = 64KB`。
但该内核的 kmalloc-1k slab 是 **order-2（16KB）**（16 对象 × 1KB）。后果：
- `read_pipe_slab()` 从 16KB 回收页读 64KB → 越过页边界读相邻页 → **内核 fault → 设备重启**
- `forge_pipe_buffers_on_page()` 写 64KB → 破坏相邻 48KB 内核内存
- `pipe_reclaim_cache_gate()` 扫描 16 页（应为 4 页）

真机证据：`read_pipe_slab` 打印停在 `off=0x4c00` 附近（16KB 页边界区域）后设备重启。

**修复**（`src/common.h`）：
```c
#define PIPE_SLAB_SIZE (KMALLOC_PIPE_OBJ_SIZE * PIPE_OBJS_PER_SLAB)  // 0x400×16 = 16KB
```
forge 循环步长同步改为 `KMALLOC_PIPE_OBJ_SIZE`（`src/pipe.c`）。读/写/扫描全部收敛到 16KB 页内。

### A2. KernelSnitch 扫描区间覆盖内存空洞（假阳性泄漏 → 读垃圾地址 panic）

**问题**：`KERNELSNITCH_IDENTITY` 扫描区间
`[0xffffff8000000000, 0xffffff9000000000)`（**64GB**），但设备真实内存仅 **8GB**
（经 `/proc/zoneinfo` 验证：DMA zone 物理 [2GB,4GB) + Normal zone [4GB,10GB)，共 ~7.88GB）。
futex-hash 相关性在 56GB 空洞里产生**假阳性**，泄漏地址跨 0.9GB~38GB 全在垃圾区；
pipe 阶段直接读取这些地址 → fault → panic。

真机证据：失败日志泄漏地址 `0xffffff87xx/0xffffff88xx`（phys 28-38GB）远超 8GB。

**修复**（两个 target.h，含生成模板）：
```c
#define KERNELSNITCH_IDENTITY_START 0xffffff8800000000ULL  /* phys 32GB */
#define KERNELSNITCH_IDENTITY_END   0xffffff8900000000ULL  /* phys 36GB */
```
收敛到**经成功日志验证的真实 mm slab 带**（泄漏全落 0xffffff88180c8000~0xffffff88c6661c00，
phys 34.5-35.9GB）。扫描量减少 8 倍，假阳性消除。

> 注：第一版曾按 zoneinfo 收敛到 phys [2GB,10GB)，但真机 slab 实际在 32-36GB（zoneinfo
> 的 present 与 SoC 实际 DRAM 映射不一致）——以成功日志为准修正。

---

## B. 进程崩溃类（SYSCHK → pr_error → exit）

### B1. `sk_buff_release` 对未初始化 fd 的 close（EBADF）

**问题**：`reclaim_svs`/`buddy_drain_sv` 是 **static 数组，零初始化（全 0）**。
`prepare_kernel_page()` 在 KernelSnitch 泄漏失败时**提前返回**（创建 reclaim_svs 之前），
但 `retry_count > 0` 时开头**无条件** `sk_buff_release(reclaim_svs[i])`
→ `close(0)`/`close(1)` → 关闭 stdin/stdout 或 **EBADF → 崩溃**。

真机证据：`SYSCHK(close(sv[0])): Bad file descriptor` 出现在 `retry 1/72` 之后。

**修复**（`src/util.c`）：
```c
void sk_buff_release(int *sv) {
    if (sv[0] > 2) { close(sv[0]); sv[0] = -1; }
    if (sv[1] > 2) { close(sv[1]); sv[1] = -1; }
}
```
同时 static 数组显式初始化为 `{{-1}}`（util.c + pipe.c）。泄漏失败后的 72 次重试可正常跑完。

### B2. `open_ashmem_device` SYSCHK（ENXIO 崩溃）

**问题**：`open_ashmem_device()` 用 `SYSCHK(open(...))`。当残留 fake_fops 存在时，
`misc_open` 会调用 fake_fops 表里的 open 指针（kaslr 不准时该指针错）→ 返回 **ENXIO** →
SYSCHK → **崩溃**。

**修复**（`src/util.c`）：去掉 SYSCHK，返回 `-1`；由 `try_cfi_stage` 处理失败
（恢复 fops + 重试一次，见 C2）。

---

## C. 逻辑错误类

### C1. exp32 写目标依赖 KASLR（写错地址 → 内核内存损坏）

**问题**：`build_exp_buffer_fops()` 用 `kaslr_image_addr(ASHMEM_MISC_FOPS)` 作为 32 位写原语
的目标。perf 泄漏的 kaslr 不准时，目标地址落到错误内核内存 → **写坏内核 → panic**，
且 ASHMEM_MISC_FOPS 未被改写（CFI 持续 EINVAL）。

**修复**（`src/main.c`）：改用 `data_addr(ASHMEM_MISC_FOPS)`（**P0 线性别名**）——
编译期已知、**不依赖 kaslr**、与规范地址指向同一物理页（cache-coherent）。
kaslr 有误差时最多"没改到"，绝不会写坏别处。

### C2. fake_fops 残留导致下一轮 `open(/dev/ashmem)` 失败（ENXIO 死锁）

**问题**：`try_cfi_stage` 的 fail 路径只在 `dirty=1`（configfs 写成功）时恢复
`ASHMEM_MISC_FOPS`。但 `dirty` 在 configfs 写**成功之后**才置位——若 32 位阶段已装好
fake_fops（栈破坏成功）而 CFI 写失败（EINVAL），`dirty=0` → **不恢复** → 残留 fake_fops
→ 下一轮 `open(/dev/ashmem)` 走 `misc_open` 调（错误的）fops->open → **ENXIO**。

**修复**（`src/fops.c` + `src/main.c`）：
1. fail 路径**无条件**恢复：先用 `configfs_write_once` 写回
   `p0_data_alias(ASHMEM_FOPS)`（别名，不依赖 kaslr）；失败则降级到 exp32 恢复。
2. open 失败：`request_fops_restore()`（主线程执行 exp32 恢复，避免与主循环竞争
   fake_* 全局）→ 重试 open 一次 → 仍失败返回 0（CFI 循环重试，不崩溃）。
3. 新增主线程服务 `fops_restore_request` 的分支 + `restore_ashmem_fops_via_exp32()`
   （exp32 写原语目标=ASHMEM_MISC_FOPS 别名、值=ashmem_fops 别名——**全程不依赖 kaslr**）。

### C3. KASLR 泄漏不准（perf 启发式偏高 → fake 表函数指针错）

**问题**：`q3slide.c` 的 perf 调用链启发式把"最低密集 2MB 桶"当 `_text`，但采样到的最低
函数在 entry/vectors 区（**高于 _text**）→ `kaslr_base` 系统性偏高 δ → fake_fops 表里的
`text_addr()` 函数指针（configfs_read_file / configfs_write_bin_file / ashmem_ioctl 等）
全部偏移 δ → CFI 写 EINVAL（`try_set_ashmem_name_blob` 的 ioctl 指针错）。

**修复**（`src/main.c` cfi_thread）：
```c
if (++consecutive_fail % 2 == 0) {
  kaslr_base -= (1ULL << 21);   /* 每 2 次连续失败下调 2MB */
  kaslr_slide = kaslr_base - KIMAGE_TEXT_BASE;
}
```
自动校准直到 fake 表指针对齐、CFI 写成功；成功后 `leak_kernel_base()` 用真实 fops 指针
**重算精确 kaslr**（自校正）。配合 C2 的恢复机制，每个候选值都是安全尝试（不崩溃）。

### C4. boot_id 精确泄漏未使用

**问题**：`main.c` 已有 `slide_read_stext()`（boot_id → nfulnl_logger，P0 别名偏移，
**不依赖 kaslr，绝对精确**），但 `slide.c` 只用 perf 近似值。

**修复**（`src/slide.c`）：boot_id 优先 + perf 兜底，并同时打印两者对比
（`slide stext boot_id=... perf=...`）。真机验证 boot_id 返回普通 UUID 非指针
（`bad leaked pointer`）→ 实际走 perf，但对比输出保留作诊断。

---

## D. 健壮性增强类（移植自上游 CyberMeowfia）

### D1. pipe 回收子进程化（原版设计）

**问题**：`prepare_pipe_buffer_page()` 在进程内做 mm 泄漏 + 回收；一旦卡死，
整个 exploit 永久挂起（设备看起来冻结）。

**修复**（`src/pipe.c`，按原版移植 + 增强）：
- 拆分为父进程包装器 + `prepare_pipe_buffer_page_child()`（子进程执行回收，报 base 后
  **存活 `sleep(60)` 保持回收页被引用**）
- 父进程 `poll()` 带超时（`PIPE_PREPARE_TIMEOUT_MS`，默认 30s，env 可调）等子进程报告；
  超时**杀子进程** → 变成可恢复失败 → 重试循环继续
- `reset_pipe_attempt()` 先杀子进程再关 fd（子进程持有 fd 副本，否则页面被钉住泄漏）

### D2. CFI worker 停止语义（原版模式）

`cfi_worker_stop` 标志 + `pthread_join`（`src/main.c`）：CFI 完成后主循环通知 worker
退出并 join，线程干净回收。

### D3. env 调参工具（原版）

`env_flag()` / `env_int_range()`（`src/util.c` + 声明 `common.h`），应用于：
- `PIPE_PREPARE_TIMEOUT_MS`（pipe 子进程超时）
- `FOPS_PAGE_SETUP_ATTEMPTS`（fops 页回收重试次数）
真机可调参，无需重编译。

### D4. pipe 阶段逐步诊断打印（DEBUG 构建）

- `phys step markers written`
- `read_pipe_slab off=0x.. got=..`（每 1KB 读一块）
- `phys step pipe probe found=..` / `probed read/write/read64 done ok=..`

---

## 修复效果（真机验证）

| 项目 | 修复前 | 修复后 |
|------|--------|--------|
| 设备崩溃重启 | 频繁（pipe 越界读/写坏内核） | **无** |
| EBADF/ENXIO 进程崩溃 | 泄漏重试、open 失败时 | **无**（防御化 + 自动恢复） |
| CFI 成功率 | 依赖 perf kaslr 恰好准确 | **任意 boot 自动校准到成功** |
| pipe 物理读写 | 时好时坏 | 稳定（probe → physrw → root） |
| 挂死 | 回收卡死永久冻结 | 子进程超时杀 + 重试 |
