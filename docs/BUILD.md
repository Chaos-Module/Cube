# 构建与验证

## 工具链与固件

Rust 版本由 `rust-toolchain.toml` 固定为 1.85.1，目标为 `thumbv8m.main-none-eabi`。Rust 使用目标默认软浮点基线；C 使用 Thumb Cortex-M33 和软浮点。固件加载器需要合并代码节与重定位节，`tools/elf.py` 负责节布局，共用的 `cube-core` 负责最终 ELF 校验。

Python 3.11+ 负责构建、资源转换和打包。依赖版本固定在 `requirements-dev.txt`，其中 Zig 0.13.0 可作为 ARM C 编译器，resvg_py/Pillow 用于保留 SVG 的白色圆底、evenodd 镂空、渐变与滤镜。

只接受以下固件输入之一：

- 完整 OTA：SHA-256 `a4ce8564778624f8287ea91015867dc1725b649fbc10f2c4fa4b6813af7bc4d9`。
- AP 本体：SHA-256 `519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec`。

构建核对哈希与目标样本；设备调用固件前再验证指纹。固件只作为外部输入，不进入仓库或分发包。

```sh
python3 -m pip install -r requirements-dev.txt
rustup target add thumbv8m.main-none-eabi --toolchain 1.85.1
python3 tools/build.py --target band10pro-3.101.043 --firmware /path/to/firmware.bin --zig /path/to/zig
```

当前主程序版本为 1.0.0，来自 `Cargo.toml`。`installer/p67-watchface/main.lua` 的 `BUILD_VERSION` 为 `0x00010000`，构建阶段检查两者一致。关于页直接显示 Cargo 版本；安装器文件名使用 `v1.0.0.bin`。

`plugins/` 及其中的示例工程均可不存在。默认构建始终生成主程序与注册表盘；后续放入单个 `plugins/<id>/targets/<target-id>/` 示例时，构建器会额外编译、打包并校验其 `.cube` 产物。功能包开发说明统一见 [DEVELOPMENT.md](DEVELOPMENT.md)。

## 目标选择和输出隔离

`python3 tools/targets.py --list` 列出真实登记的目标。家族默认值由精确目标覆盖，未知目标直接拒绝。当前只有 `band10pro-3.101.043`；省略 `--target` 时使用 `targets/registry.toml` 中的默认值。目标、固件哈希、编译和注入方式完整记录在构建报告中。

临时输出和目标 Cargo 产物位于 `work/<target-id>/`，最终输出位于 `dist/<target-id>/`；桌面 cubectl 仍位于 `target/debug/`。构建和验证通过报告中的 artifacts 清单定位文件。公共 SDK 不变，平台内部适配方式见 [PORTING.md](PORTING.md)。

## 自动检查

构建后运行主平台检查，并在产物目录生成 `verification.json` 与 `SHA256SUMS`：

```sh
python3 tools/verify.py --target band10pro-3.101.043 --firmware /path/to/firmware.bin
```

检查包括固件 ABI、Rust 格式、Python lint/格式、共用校验器与输入模型的 Rust 测试、安装器与资源测试、主平台 ARM 检查。不运行功能包测试，不需要示例源码或 `.cube` 产物。共用检查和目标检查也可以分开运行：

```sh
python3 tools/verify.py --common-only
python3 tools/verify.py --target band10pro-3.101.043 --skip-common --firmware /path/to/firmware.bin
```

独立检查入口：

```sh
cargo fmt --all -- --check
cargo test --locked
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 tools/platform_smoke.py --target band10pro-3.101.043 --firmware /path/to/firmware.bin
```

Python 的安装器产物检查与 ARM 检查依赖已构建的主程序和注册表盘。`verification.json` 显式记录 `feature_package_tests: "not run"`；可选功能包出现在校验值清单中仅用于确认文件身份，不代表其业务通过测试。

## 回归覆盖

- `firmware_check` 从精确 AP 独立解码生命周期槽位、正式 thunk、原生 cursor getter、label class 的内容高度默认值，以及堆统计/分配接口、同堆指针与 28 字节统计布局。
- Rust 测试覆盖元数据的目标与 ABI 绑定、路径 id 约束、CRC、3 MiB 内存保护线的边界与碎片判断，以及 UTF-8、拼音候选和数字输入模型。
- ARM 检查通过 Unicorn 加载实际主程序，执行重定位、构造函数、系统应用注册、32/36 字节状态读取，以及错误固件指纹拒绝；适配器拒绝加载功能模块。
- ARM 检查执行精确 AP 的堆统计/分配包装器与统计复制逻辑，模拟底层遍历和分配，核对参数位置、同堆选择、返回指针、空闲/峰值字段及 28 字节输出边界。
- 空功能目录下的页面回归覆盖 20 次首页、关于页、返回与应用重进，两种父子页退出顺序、息屏恢复和空 resume 参数；检查每次应用入口只扫描一次，子页返回不扫描，空闲脉冲不重建页面。
- 首页与关于页切换时检查离场内容保持可见，切换窗口内没有控件更新或目录扫描。
- 关于页布局使用两组字体度量，覆盖图标、Cube、版本、developers、@Lhy、License、AGPL-3.0-only 的顺序、居中、内容高度及缓存返回的对象与翻阅位置。关于页不得创建列表项，内容由 `about.rs` 的 NAME、SECTIONS 和 Cargo 元数据提供。
- Lua 测试覆盖注册幂等、重启后已有目录部署、替换失败恢复、构建版本不匹配、执行中重复点击、日志到底/手动翻阅/容量/清空、局部触摸与系统事件冒泡，以及失败后重试；固件检查独立核对 Lua 滚动与图片方法表。ARM 回归执行实际固件的 Lua 滚动包装器，仅模拟 VM 读参和末端滚动接口，核对最终传入的滚动轴、位移与动画标志。
- 图标测试检查白色圆底、镂空、彩色图形与圆外 alpha；注册表盘容器检查 12 位数字 ID、设备 Lua 资源目录及实际产物中的入口与载荷。

功能包业务、多功能导航、设备键盘界面、启停、删除和热更新不在当前自动回归范围内，开发者按 [DEVELOPMENT.md](DEVELOPMENT.md) 单独验收。ARM 检查的固件接口由适配器模拟，不等于完整固件或真机运行。真机验收需记录设备、固件、源码提交、产物 SHA、操作步骤与结果，确认安装、显示、触摸、动画与息屏恢复。

## GitHub 工作流

仓库只保留 `Cube CI`：推送到 `main`、创建或更新 PR，以及手动运行时触发。`common` 共用检查始终运行一次；`targets` 通过 `tools/ci_targets.py` 比较 Git 改动，结合当前注册表与合并后的目标配置生成矩阵。`verify` 只为入选目标构建主程序、运行安装器和 ARM 检查，并上传名为 `cube-<target-id>` 的 Actions artifact。没有目标受影响时跳过 `verify`，不下载固件、不生成设备产物。

| 改动路径 | 选择的设备固件 |
|---|---|
| `targets/<id>/` | 对应固件，以及显式复用该目录文件的目标 |
| `targets/_families/<family>.toml`、`ports/<family>/` | 该家族全部固件，以及配置引用该端口的其他目标 |
| `installer/<strategy>/`、`tests/installers/<strategy>/` | 配置中使用该注入器或测试组的目标 |
| `plugins/<feature>/targets/<id>/` | 对应固件 |
| `plugins/<feature>/` 下的共用文件 | 该功能包各目标目录声明的固件；旧目录格式按 `manifest.json` 的 `target` 识别 |
| `crates/`、`sdk/`、`tools/`、`assets/`、`tests/platform/`、`tests/support/`、`.github/` | 全部已登记目标 |
| 根构建配置、依赖锁定文件、`targets/registry.toml`、公共适配目录 | 全部已登记目标 |
| `docs/`、根 README 等说明文件、`tests/common/` | 只运行共用检查；被目标配置显式引用的文件仍选择其使用者 |

公共适配目录为 `ports/common/`、`ports/shared/`、`installer/common/`、`installer/shared/`、`targets/common/` 和 `targets/_shared/`。未识别的源码路径按全量处理；无目标使用的端口或注入器目录不产生设备任务。一次改动命中多个规则时合并去重。删除的目标不再构建；新增目标按当前注册表纳入选择。

PR 比较共同祖先与当前检出的代码；推送比较事件的 `before` 与当前代码，包含本次推送的全部提交。重命名同时按旧、新路径计算，旧格式功能包清单切换目标时也同时考虑修改前后的目标。手动运行、首次推送或无法取得比较基线时全量运行。每次运行的 Actions Summary 和 `targets` 日志会列出改动、入选目标与原因。发布前需要全部设备产物时，手动运行 `Cube CI`。

本地可以预览选择结果（比较已提交的 Git 版本）：

```sh
python3 tools/ci_targets.py --base <commit> --head HEAD
python3 tools/ci_targets.py --base origin/main --head HEAD --merge-base
python3 tools/ci_targets.py --all
```

`plugins/` 中存在 C 示例时随所选目标构建打包，不执行功能包测试；`plugins/launcher-layout/targets/band10pro-3.101.043/` 中的独立 Rust 示例仍单独构建。固件只在 runner 的临时目录下载。

版本由维护者手动发布，推送版本标签不会自动创建 Release 或上传发布附件。发布时：

1. 同步主程序的 Cargo 版本和安装器 `BUILD_VERSION`，选择已通过 CI 的对应提交，并手动创建版本标签。
2. 在该次 Actions 运行的 **Artifacts → cube-<target-id>** 下载并解压产物，准备源码 ZIP、注册表盘、主程序、构建与验证报告及 `SHA256SUMS`。需要发布独立示例包时，另外构建并准备其 `.cube` 文件。
3. 在 GitHub Releases 手动创建发布，选择该标签，填写版本说明并上传所需附件，检查后发布。

CI 不自动创建、修改或发布 Release，也不自动生成更新日志。

在标准 Git 仓库中可导出当前源码：

```sh
python3 tools/source_archive.py dist/cube-source.zip
```

源码归档以 Git 已跟踪文件为准，排除固件与构建输出。
