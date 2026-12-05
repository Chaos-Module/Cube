# 设备与固件适配结构

目前只有 `band10pro-3.101.043` 一个真实适配目标。目录结构可以承载新目标；新增目录、编译成功或模拟检查通过均不自动代表完成真机适配。公共 `sdk/`、CBA1、CBR1、CBH1、CBK1 及 CBM1 包格式保持不变，功能包逐目标独立适配和编译。

## 三层职责

| 层次 | 路径 | 内容 |
|---|---|---|
| 公共平台 | `crates/core/`、`crates/device/` | 包校验、安装事务、功能生命周期、页面路由与缓存 |
| 设备实现 | `ports/<family>/` | 原生调用适配、应用与控制节点注册、控件表现、键盘和关于页渲染 |
| 精确固件 | `targets/<target-id>/` | 身份、函数绑定、对象布局、指纹、固件验证和测试驱动 |

当前 `ports/band10pro/mod.rs` 导出 `firmware`、`registration`、`ui`、`about`、`keyboard`。这些是主程序的内部源码约定，不增加插件接口。`firmware` 对公共代码提供文件、内存、定时器及控件操作；`registration` 将公共回调接到原生描述符；`ui` 负责读取原生页面身份与对象布局；`about` 和 `keyboard` 负责设备绘制。

地址和结构布局放在目标 `bindings.rs`。函数原型变化时可在这个文件中提供手写转换函数；需要另一套原生实现时，目标显式选择其他 `port`。当前实现和包校验使用 ARM ELF32 软浮点及 32 位插件 ABI；其他二进制架构仍须提供对应构建、校验与端口实现。

## 目标与家族配置

`targets/registry.toml` 指定兼容旧命令的默认目标。根工具从 `targets/*/target.toml` 发现目标，配置错误直接失败。构建、打包、桌面校验和 CI 都使用这份注册表。

`targets/_families/<family>.toml` 提供共用默认值。目标配置递归覆盖同名字段；列表整体替换。固件身份必须由每个目标自己声明，不能从家族继承。当前目标声明：

- `id`、`family`、`device`、`version`；
- `bindings`、`signatures`、`fingerprints` 的仓库内路径；
- `firmware`：AP/OTA 哈希、AP 大小及基址、OTA 成员名、输入下载地址；
- `tests.driver` 和 `tests.firmware_check`。

家族默认提供 `port`、`build`、`installer`、`memory` 和 `tests.suites`。同设备的新固件也可以覆盖构建后端、注入器及测试组。完整合并结果写入 `build-report.json`，验证时要求配置与构建报告一致。

```sh
python3 tools/targets.py --list
python3 tools/targets.py --target band10pro-3.101.043
python3 tools/build.py --target band10pro-3.101.043 --firmware firmware.bin --zig /path/to/zig
python3 tools/verify.py --target band10pro-3.101.043 --firmware firmware.bin
```

设备的 Cargo build script 调用同一个 Python 注册表生成内部配置，并编入选定的端口、固件绑定和目标身份。单独调用 Cargo 时可用 `CUBE_TARGET=<id>` 选择目标。`cubectl` 的构建脚本生成全部已登记身份，`cubectl inspect/import/verify-elf ... --target <id>` 显式选择预期目标；省略时使用默认目标。共用核心通过 `Target` 参数校验包，设备与桌面都不能仅因包名相同就加载其他固件的包。

## 构建与注入器

根 `tools/build.py` 固定负责目标解析、精确固件校验、调度及报告。构建后端实现 `build(context)`，当前 `tools/buildlib/rust_arm.py` 共用 Rust 编译、ARM 链接、节规范化、生产校验和可选 C 包构建。它返回主程序路径、统计和可选包信息。

注入器由 `installer.builder` 指向的模块实现 `build(context, platform)`。它返回 `installer` 路径及自己的报告字段，允许采用不同的资源组织和产物格式。当前 `installer/p67-watchface/` 自足包含 Lua、容器与打包实现；表盘 ID、Lua 资源目录和输出文件名由目标配置提供。相同机制的目标复用它；新机制可增加另一目录并由目标配置选择。

每个目标的 Cargo 输出、对象、缓存和验证日志位于 `work/<target-id>/`，最终产物位于 `dist/<target-id>/`。桌面工具位于原有 `target/debug/`。报告中的 `artifacts` 明确记录实际文件名，验证器不假设所有注入器都生成 `.bin`。

## 测试复用

- `tests/common/` 和核心 Rust 测试：输入模型、资源、注册表、包身份等，CI 共用任务只跑一次。
- `tests/platform/scenarios.py`：空功能目录下的首页、关于、返回、入口扫描和息屏恢复等共用行为。
- `tests/support/arm_elf.py`：可复用 ARM ELF 重定位和内存访问工具。
- `targets/<id>/tests/driver.py`：加载实际目标主程序，提供内存映射、固件 API、生命周期派发、行为观测，以及精确固件附加检查。
- `tests/installers/<strategy>/`：按所选注入方式运行安装器及容器检查。
- `targets/<id>/tests/test_*.py`：可选的目标专用单元测试，由验证入口发现。

平台驱动提供 `boot(firmware, platform)`、`titles(machine)` 和 `target_checks(firmware, platform)`。当前共用场景使用 machine 的状态读取、进退页面、点击、扫描计数、渲染计数、息屏恢复及转场观测。驱动负责按照真实 ABI 执行事件，公共场景负责行为断言。精确 ABI 的证据与检查独立维护，模拟器只给出主机验证结果。

```sh
python3 tools/verify.py --common-only
python3 tools/verify.py --target band10pro-3.101.043 --skip-common --firmware firmware.bin
```

`--skip-common` 在报告中记录共用检查委托给另一个任务；不会声称在本任务执行。功能包业务测试仍由功能包独立运行，不纳入主平台 CI。`tests/arm_smoke.py` 保留默认目标的旧导入入口，供已有独立工程使用。

CI 按改动目录选择目标：修改精确固件目录只选该固件，修改家族配置或端口选择该家族，修改注入器或测试组选择其使用者；公共平台改动选择全部目标。共用检查始终执行一次。选择器同时读取配置中的路径，跨家族复用同一端口、固件绑定或测试驱动时，所有声明的使用者都会入选。共用适配辅助代码应放在 `common/`、`shared/` 等约定目录，或通过目标配置显式引用；不能依靠未声明的跨目录引用让 CI 推断依赖。详细规则及本地预览命令见 [BUILD.md](BUILD.md#github-工作流)。

## 新增目标的实际步骤

1. 同设备新固件：创建独立目标，填写精确身份，恢复绑定与布局，提供指纹、验证依据和测试驱动；选择可复用端口与注入器。
2. 原生 ABI 有差异：在目标绑定或独立端口中实现转换，保留公共平台调用的行为语义。
3. 新设备或新注入机制：增加端口、注入器及适用测试，配置引用所需实现。根调度入口继续共用。
4. 运行共用检查、目标构建和目标回归，再记录该目标自己的真机验收结果。

插件目录为 `plugins/<id>/targets/<target-id>/`，可以共用插件自身业务源码；每个目标有自己的清单、入口与构建。C 包可提供自己的 `entry.c`，否则使用家族配置中的入口。独立 Rust 工程继续使用自身构建脚本。插件开发接口及全部包规范仍只在 `DEVELOPMENT.md` 维护。
