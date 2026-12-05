# Cube（魔方）

Cube 1.0.0 是面向小米手环 10 Pro、固件 3.101.043 的原生功能包平台，采用 AGPL-3.0-only 许可。

注册表盘负责部署主程序并注册系统应用。Cube 提供功能包加载、原生多级列表、开关、单选、文字控件、公共键盘，以及功能启停、删除和热更新。功能实现放在独立的 `.cube` 包中。

关于页按图标、Cube、版本号、developers（@Lhy）、许可的顺序居中排列，使用独立图片与文字；内容在 `crates/device/src/about.rs` 集中配置。

注册表盘采用纯黑背景，居中显示图标、名称、版本和适配固件。白字日志框支持上下滚动、自动跟随最新日志和清空，保留最多 32 条记录；主按钮以紫、琥珀、绿、珊瑚红区分待注册、执行、成功和失败。执行中忽略重复点击，失败后可重试。背景、图标和文字不响应点击，触摸目标仅限两个按钮与日志框，事件和手势继续向系统传递。

## 项目结构

```text
cube/
├── crates/
│   ├── core/              # 设备与桌面共用的包、元数据和 ELF 校验
│   └── device/src/        # 原生主程序、固件接口、页面、键盘和功能包生命周期
├── sdk/
│   ├── c/                 # C 接口与模块注册入口
│   └── rust/              # Rust 接口
├── plugins/              # 可选的独立功能包示例目录，按需创建
├── installer/main.lua     # 注册表盘与日志界面
├── tools/                 # 构建、打包、校验、脚手架和 cubectl
├── targets/               # 精确固件身份与接口指纹
├── tests/                 # 主平台、安装器、资源与 ARM 检查
├── assets/cube.svg        # 应用与表盘使用的图标
├── docs/                  # 当前架构、构建与开发说明
└── .github/               # CI 工作流与协作模板
```

## 运行流程

1. 安装注册表盘并点击「注册应用」。Lua 将主模块和图标部署到 `/data/cube/`，加载 `platform.ko`。
2. 主模块核对固件指纹，建立 `/dev/cube` 控制节点；收到注入请求后注册 Cube 系统应用。
3. 从系统应用列表进入 Cube，平台自动扫描 `/data/cube/plugin/*.cube`。
4. 共用校验器核对容器、元数据、目标固件、CRC、SHA-256 和 ELF，再安装到 `/data/cube/modules/<id>/`。
5. 原生模块通过 SDK 注册描述符；Cube 调用它的 `activate`、`title`、`render`、`event` 和 `deactivate`，提供页面、导航与交互。

首页显示「关于」和已装功能。功能一级页由 Cube 统一追加「启用功能」和二次确认删除；每个模块只绘制业务内容。页面使用固件原生列表和转场，缓存重进保留控件与翻阅位置。标准键盘支持中文拼音、英文与符号；数字键区左右滑动。

主程序每次重启后需从表盘重新注入。投递功能包后，重新从系统应用列表进入 Cube 即可导入。同 id、较高 `version_code` 的包执行热更新，失败恢复已安装代次，启停状态保留。源包成功消费后归档到 `/data/cube/archive/<id>/<version_code>.cube`。

主程序、图标及配置可以部署到已存在的目录；文件替换失败保留已有文件。模块原生代码驻留到重启，已删除 id 需重启后重新安装。当前支持导入 64 个功能包、8 级页面；启用和热更新按实际空闲堆内存控制，至少预留 3 MiB，不再固定限制为 32 个驻留映像。导入提示位于首页“关于”下方、所有功能上方。整个 `.cube`（含模块、资源及容器）不超过 4 MiB，模块无独立的 1 MiB 限制。随包资源统一放在 `resources/`，安装到 `/data/cube/<id>/resources/`；长久设置放在 `/data/cube/<id>/settings/`，更新时保留。具体规范见开发文档。

## 构建

依赖 Python 3.11+、Rust 1.85.1 和 ARM C 编译器。可使用 Clang、arm-none-eabi-gcc 或依赖中固定的 Zig 0.13.0。

```sh
python3 -m pip install -r requirements-dev.txt
rustup target add thumbv8m.main-none-eabi --toolchain 1.85.1
python3 tools/build.py --firmware /path/to/firmware.bin --zig /path/to/zig
python3 tools/verify.py --firmware /path/to/firmware.bin
```

构建仅接受精确固件镜像，输出位于 `dist/band10pro-3.101.043/`：

- `cube-installer-10pro-3.101.043-v1.0.0.bin`：注册表盘。
- `platform.ko`：原生主程序。
- `build-report.json`、`verification.json`、`SHA256SUMS`：构建信息、验证结果与校验值。

`plugins/` 可暂不创建；后续放入单个示例工程后，构建器会额外生成 `plugins/<id>.cube`。示例包独立安装，注册表盘只部署主程序。功能包开发与打包方式见[功能包开发指南（单文件）](docs/DEVELOPMENT.md)。固件镜像与构建产物不进入源码仓库。

版本由维护者在 GitHub Releases 手动发布。CI 自动构建、检查并上传产物，可从对应 Actions 运行的 **Artifacts → cube** 下载；发布步骤见[构建与验证](docs/BUILD.md#github-工作流)。

## 验证范围

CI 检查主平台、共用校验器与输入模型、Lua 安装器、资源和主平台 ARM 产物，不运行功能包测试，也不依赖预置示例。ARM 检查覆盖空功能目录下的首页、关于页、页面生命周期和固件身份拒绝，使用模拟的固件 API；目标真机的显示、触摸、动画与稳定性仍需验收，状态记录在构建和验证报告中。

| 设备 | 固件 | AP SHA-256 |
|---|---|---|
| 小米手环 10 Pro | 3.101.043 | 519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec |

## 文档

- [项目架构](docs/ARCHITECTURE.md)
- [构建与验证](docs/BUILD.md)
- [功能包开发指南：环境、SDK、资源、存储与打包（单文件）](docs/DEVELOPMENT.md)
- [原生控件与页面生命周期依据](docs/FIRMWARE-UI.md)
- [贡献方式](CONTRIBUTING.md)
- [第三方声明](THIRD_PARTY_NOTICES.md)

插件开发文档只维护 `docs/DEVELOPMENT.md`。核心使用 Rust no_std，示例和模块入口使用 C，注册表盘使用 Lua。功能包拥有完整设备权限；当前范围为本地功能加载与原生界面，不包含连接或传输组件。
