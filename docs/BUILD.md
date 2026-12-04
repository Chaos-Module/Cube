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
python3 tools/build.py --firmware /path/to/firmware.bin --zig /path/to/zig
```

当前主程序版本为 1.0.0，来自 `Cargo.toml`。`installer/main.lua` 的 `BUILD_VERSION` 为 `0x00010000`，构建阶段检查两者一致。关于页直接显示 Cargo 版本；安装器文件名使用 `v1.0.0.bin`。

## 自动检查

构建后运行全部检查，并在产物目录生成 `verification.json` 与 `SHA256SUMS`：

```sh
python3 tools/verify.py --firmware /path/to/firmware.bin
```

检查包括固件 ABI、Rust 格式、Python lint/格式、Rust 测试、C 示例编译与业务测试、包与 Lua 测试、ARM 集成测试。各项也可以单独运行：

```sh
cargo fmt --all -- --check
cargo test --locked
cc -std=c11 -Wall -Wextra -Werror -DCUBE_HOST_TEST -Isdk/c tests/brightness_host.c plugins/brightness/main.c -o /tmp/cube-brightness-host
/tmp/cube-brightness-host
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 tests/arm_smoke.py --firmware /path/to/firmware.bin
```

包测试依赖已构建产物。`CUBECTL` 环境变量可指定桌面校验器路径。

## 回归覆盖

- `firmware_check` 从精确 AP 独立解码生命周期槽位、正式 thunk、原生 cursor getter 和 label class 的内容高度默认值。
- ARM 测试通过 Unicorn 加载实际主程序与功能模块，执行重定位、构造函数、注册、导入、亮度操作、启停、删除和热更新；更新测试实际修改模块数据，检查执行结果。
- 页面回归覆盖多次退出重开、逐级返回、缓存逻辑页切换、父子页不同回调顺序、迟到事件、息屏恢复、对象身份和翻阅位置。
- 多功能回归加载具有独立描述符、静态状态和预设行为的实际 ARM 模块，覆盖 36 次父页重建返回、两种退出顺序、三类回调上下文、缓存复用与描述符重建，核对图标来源及执行模块。另检查八级导航、键盘完成/取消后恢复调用功能、未绑定页面、后台模块调用、迟到回调，以及返回先于待发送跳转时取消请求。
- 首帧检查在 on_start/resume 前读取目标列表，记录切换窗口内的控件修改、目录扫描和模块加载，要求窗口内没有这些操作，也没有额外全屏容器。
- 布局检查使用两组字体度量，覆盖短长版本号、图标与首行避让、内容高度编码，以及关于页图标、Cube、版本、developers、@Lhy、License、AGPL-3.0-only 的顺序和居中。关于页不得创建列表项，内容由 `about.rs` 的 NAME、SECTIONS 和 Cargo 元数据提供。
- 键盘检查覆盖中文、英文、符号、数字、点选光标、多字节编辑、长度限制、完成/取消/重开、息屏草稿、滚动状态和数字键区横向展开。设备输入请求原地重置静态存储，避免多个 4 KiB 临时对象进入 UI 任务栈。
- Lua 测试覆盖注册幂等、重启后已有目录部署、替换失败恢复、构建版本不匹配、执行中重复点击、日志到底/手动翻阅/容量/清空、局部触摸与系统事件冒泡，以及失败后重试；固件检查独立核对 Lua 滚动与图片方法表。ARM 回归执行实际固件的 Lua 滚动包装器，仅模拟 VM 读参和末端滚动接口，核对最终传入的滚动轴、位移与动画标志。
- 图标测试检查白色圆底、镂空、彩色图形与圆外 alpha；包测试检查容器、CRC、SHA、路径、目标与 ELF 约束。

ARM 测试的固件接口由适配器模拟，不等于完整固件或真机运行。真机验收需记录设备、固件、源码提交、产物 SHA、操作步骤与结果，确认安装、显示、触摸、动画、物理亮度、息屏恢复和模块清理。

## GitHub 工作流

CI 执行相同构建与验证，归档对应源码和产物。`v*` 标签触发发布工作流，创建使用标签版本号的草稿 Release，不自动生成发布说明。固件只在 runner 的临时目录下载。

在标准 Git 仓库中可导出当前源码：

```sh
python3 tools/source_archive.py dist/cube-source.zip
```

源码归档以 Git 已跟踪文件为准，排除固件与构建输出。
