# 许可与来源

本功能包代码采用 **AGPL-3.0-only**，许可证全文见 `LICENSE`。分发二进制时应同时提供对应源码及构建方法。

## Chaos-Module

仓库：<https://github.com/WenHuaYiYang/Chaos-Module>

精确提交：`b2dcd6b9315552d5becce52a2181cc322f8f9a51`。

以下代码由该提交移植，保留原有算法和固件依据：

| 本包文件 | 上游来源 | 集成改动 |
|---|---|---|
| `src/honeycomb_layout.rs` | `supervisor/src/honeycomb_layout.rs` | 保留整数蜂窝几何、相机、手势和编辑归位模型 |
| `src/honeycomb.rs` | `supervisor/src/honeycomb.rs` | 移除 Chaos 配置和单独开关；加入 Cube 启停、故障状态和完整定时器清理 |
| `src/desktop_scale.rs` | `supervisor/src/desktop_scale.rs` | 保留 RW 插值参数与表布局；三效果统一开关；恢复曾写入的普通/编辑两组表 |
| `src/fw_api/honeycomb.rs` | `supervisor/src/fw_api/honeycomb.rs` | 移除 S541/Corona 联动；补充启停时的观察器清理、RW 样式按钮交接 |
| `src/fw_api/fwaddr.rs` | `supervisor/src/fw_api/fwaddr.rs` | 仅保留本功能使用的精确 p67/.043 常量 |
| `tests/geometry.rs` | `supervisor/tests/honeycomb_layout_cases.rs` | 独立手动回归，测试生产几何与手势模型 |

VFS、定时器、屏幕状态、事件及对象封装来自同一提交的 `supervisor/src/fw_api/{event,gfx,sys,capture}.rs`。指针门来自 `supervisor/src/mem.rs`。

`lv_timer_del = 0x0C588129` 同时记录于该提交的 `symbol/10p-3.101.043/reviewed.json`（`xiaomi-band-10-pro-3.101.043.lv_timer_del`）和 `supervisor/bridge/bridge.c`。它与 RW6 的定时器删除地址分别处理，没有将 RW6 固件地址用于 10 Pro。

原生网格类、坐标提交、输入向量、点击描述符和转场依据沿用上游 `docs/HONEYCOMB.md` 与 `tools/verify_honeycomb_abi.py`；在精确 AP 上重新执行了后者的静态校验。继承的证据不提升为本功能包的真机通过结论。

## Cube

仓库：<https://github.com/Chaos-Module/Cube>

精确提交：`f5751596f7c5fef6d0b051faefdfba2b68dfb292`。

- `vendor/cube-sdk/src/lib.rs` 逐字节保留该提交的 `sdk/rust/src/lib.rs`；本地 `Cargo.toml` 仅将 workspace 元数据展开，使其可独立构建。
- ABI、元数据、设备图标和 Rust 链接方式来自该提交的 `docs/DEVELOPMENT.md`。
- 构建使用该提交的 `tools/module.ld`、`tools/elf.py`、`tools/package.py` 及生产校验器 `cubectl`，不复制实现一套宽松校验器。
- 独立 ARM 检查复用该提交 `tests/arm_smoke.py` 的 ELF 重定位加载器及 CPU 外壳；本包直接加载功能 ELF，自行模拟需要的固件接口，不修改或扩大 Cube 的主平台 CI。

## 图标

依据当前对话中用户提供的黑灰圆点图像处理，按用户后续要求放大中心圆点组并居中。实际设备图像已转换为 90×90 BGRA，圆外 alpha 为 0。此前生成的彩色图标未用于最终产物。

## 固件

精确外部 AP：13,795,728 字节，SHA-256：

`519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec`

构建核验和运行时检查使用的 45 组样本分别记录在 `tools/firmware-samples.json` 和 `src/fw_api/signatures.rs`。源码包不包含固件、商业字体、系统图标或额外二进制库。
