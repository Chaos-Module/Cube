<div align="center">

<img src="assets/cube.svg" width="112" height="112" alt="Cube 项目图标">

# Cube

**面向小米手环的原生功能平台**

独立功能包 · 原生交互 · 多目标适配

<p>
  <a href="Cargo.toml"><img src="https://img.shields.io/badge/Cube-1.0.0-AF60E4?style=flat-square" alt="Cube 1.0.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--only-9266E9?style=flat-square" alt="许可证 AGPL-3.0-only"></a>
  <a href="rust-toolchain.toml"><img src="https://img.shields.io/badge/Rust-1.85.1-E9784A?style=flat-square&amp;logo=rust&amp;logoColor=white" alt="Rust 1.85.1"></a>
  <a href="requirements-dev.txt"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.11 及以上"></a>
</p>

<p>
  <a href="#usage">🚀 安装使用</a> ·
  <a href="#structure">🧩 项目结构</a> ·
  <a href="#build">🛠️ 从源码构建</a> ·
  <a href="#ci">⚙️ CI</a> ·
  <a href="#docs">📚 文档</a>
</p>

</div>

Cube 将主平台与功能实现分开：主平台负责加载、校验、页面与功能管理；每个功能以独立的 `.cube` 包安装，通过公共 C / Rust SDK 接入。新增功能可以独立开发、编译和更新。

目前唯一登记的适配目标是 **小米手环 10 Pro / 固件 3.101.043**。工程已按公共平台、设备端口和精确固件分层，后续设备可以复用构建与测试流程。

## ✨ 提供什么

| 能力 | 说明 |
|---|---|
| 📦 独立功能包 | 校验并加载 `.cube` 包，按目标固件绑定身份，支持随包资源与持久设置 |
| 🎛️ 原生界面 | 使用固件原生列表、转场、开关、单选和文字控件，提供多级页面导航 |
| ⌨️ 公共键盘 | 提供离线中文拼音、英文、数字与符号输入，供功能包共用 |
| ♻️ 功能管理 | 统一提供启用、停用、删除与同 id 高版本热更新，保留功能设置 |
| 🔎 共用校验 | 设备与桌面工具复用 `cube-core`，检查包格式、目标身份、完整性与 ELF |
| 🧩 多目标组织 | 按设备与固件选择端口、构建后端、注入器和测试驱动，保持公共 SDK 不变 |

当前可导入 **64 个功能包**，功能页面栈深度为 **8 级**；单个 `.cube` 总大小不超过 **4 MiB**。启用和热更新按实际可用堆内存判断，至少保留 **3 MiB** 空闲量。

<a id="support"></a>

## 📱 设备与固件

| 设备 | 固件 | 目标 ID | 当前注入方式 |
|---|---|---|---|
| 小米手环 10 Pro | `3.101.043` | `band10pro-3.101.043` | Lua 注册表盘部署并请求原生注入 |

适配范围由精确固件身份决定。其他设备或固件版本需要单独提供绑定、指纹和适配实现；新增目标的步骤见[设备与固件适配](docs/PORTING.md)。固件来源、AP / OTA 哈希和地址配置保存在[目标配置](targets/band10pro-3.101.043/target.toml)中。

构建与自动检查的结果记录在报告中。ARM 检查使用模拟的固件接口，真机显示、触摸、转场和稳定性需要另行验收。

<a id="usage"></a>

## 🚀 安装与使用

### 1. 获取对应目标产物

在 [Cube CI](https://github.com/Chaos-Module/Cube/actions/workflows/ci.yml) 中选择包含目标产物的成功运行，下载 **Artifacts → `cube-band10pro-3.101.043`** 并解压。CI 按改动范围选择目标，仅运行共用检查的任务不会生成设备产物。

正式版本由维护者手动发布到 [GitHub Releases](https://github.com/Chaos-Module/Cube/releases)。需要自行编译时，按下方[源码构建](#build)操作。

### 2. 注册 Cube 应用

1. 确认设备和固件符合上表。
2. 使用外部表盘安装工具安装 `cube-installer-10pro-3.101.043-v1.0.0.bin`。
3. 打开注册表盘，点击「注册应用」，等待日志确认成功。
4. 从系统应用列表进入 Cube。

注册表盘负责部署主程序与图标并请求注入；功能页面由原生主程序提供。**设备重启后，需要从注册表盘重新注入。**

### 3. 导入功能包

将匹配目标的 `.cube` 文件复制到设备的 `/data/cube/plugin/`，再从系统应用列表重新进入 Cube。平台会扫描、校验并导入，首页在「关于」下方显示导入提示和功能入口。

| 设备路径 | 用途 |
|---|---|
| `/data/cube/plugin/` | 投递待导入的 `.cube` 文件 |
| `/data/cube/modules/<id>/` | 平台管理的已安装模块 |
| `/data/cube/archive/<id>/` | 成功消费的源包归档 |
| `/data/cube/<id>/resources/` | 随包资源 |
| `/data/cube/<id>/settings/` | 功能的持久设置，更新和删除时保留 |

同 id 且 `version_code` 更高的包可触发热更新；降级包和同序号不同内容的包会被拒绝。停用和删除不会热卸载原生代码，已删除 id 需重启后再安装。

Cube 当前提供本地功能加载与原生界面，文件传输需使用外部工具。功能包拥有完整设备权限，公共接口不提供权限隔离。

<a id="structure"></a>

## 🧩 项目结构与适配

```text
cube/
├── crates/
│   ├── core/                         # 共用包校验、内存判断与输入模型
│   └── device/                       # 公共主平台、功能生命周期与页面路由
├── ports/<family>/                   # 设备原生调用、注册和界面实现
├── targets/
│   ├── registry.toml                 # 默认目标
│   ├── _families/<family>.toml       # 家族构建、注入器与测试默认配置
│   └── <target-id>/                  # 精确固件配置、绑定、指纹与测试驱动
├── installer/<strategy>/             # 按注入方式组织的部署与打包实现
├── sdk/                              # 公共 C / Rust 接口
├── plugins/<id>/targets/<target-id>/  # 独立功能包的各固件工程
├── tools/                            # 构建、检查、打包与桌面工具
│   ├── buildlib/                     # 目标解析及共用构建步骤
│   └── cubectl/                      # 桌面包检查与管理工具
├── tests/                            # 公共测试场景、安装器测试和辅助工具
├── assets/                           # 项目图标等公共资源
├── docs/                             # 架构、构建、适配和功能包开发文档
└── .github/workflows/ci.yml           # 公共检查与受影响目标矩阵
```

**`ports/` 按设备组织实现，`targets/` 按精确固件组织差异。** 例如 `ports/band10pro/` 实现该设备的原生操作，`targets/band10pro-3.101.043/` 提供这个固件版本的地址、布局、身份与测试驱动。

构建和测试都使用同一份目标配置：先合并家族默认值与目标覆盖，再选择端口、构建后端、注入器和测试组。多个固件可以共用实现，每个固件保留独立身份与输出目录。公共 SDK 和包格式保持一致，功能包自行按目标适配。

新增设备、固件或注入方式时，参考[适配指南](docs/PORTING.md)。

<a id="build"></a>

## 🛠️ 从源码构建

需要 **Git、Python 3.11+、Rust 1.85.1** 和精确匹配的固件输入。Python 依赖固定在 `requirements-dev.txt`，其中包含可用于 ARM C 编译的 **Zig 0.13.0**。

以下命令在 Linux / macOS 终端执行；后续命令均以仓库根目录为工作目录。

```sh
git clone https://github.com/Chaos-Module/Cube.git
cd Cube

python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements-dev.txt

rustup toolchain install 1.85.1 --profile minimal --component rustfmt
rustup target add thumbv8m.main-none-eabi --toolchain 1.85.1

python3 tools/targets.py --list
```

准备固件 `3.101.043` 的完整 OTA 包或 AP 本体，将下方 `/path/to/firmware.bin` 替换为实际路径。构建器会验证精确哈希；固件输入说明见[构建与验证](docs/BUILD.md#工具链与固件)。固件不随源码分发。

```sh
python3 tools/build.py \
  --target band10pro-3.101.043 \
  --firmware /path/to/firmware.bin \
  --zig "$(python3 -c 'from pathlib import Path; import ziglang; print(Path(ziglang.__file__).parent / "zig")')"

python3 tools/verify.py \
  --target band10pro-3.101.043 \
  --firmware /path/to/firmware.bin
```

构建和验证完成后的主要输出：

```text
dist/band10pro-3.101.043/
├── platform.ko                                # 原生主程序
├── cube-installer-10pro-3.101.043-v1.0.0.bin   # 注册表盘
├── build-report.json                          # 目标配置、固件身份与构建信息
├── verification.json                          # 检查结果与验证范围
└── SHA256SUMS                                 # 产物校验值
```

中间文件位于 `work/<target-id>/`，桌面工具位于 `target/debug/cubectl`。存在对应目标的 C 功能包工程时，构建器还会输出 `dist/<target-id>/plugins/<id>.cube`。仓库中的 [launcher-layout](plugins/launcher-layout/targets/band10pro-3.101.043/README.md) 是独立 Rust 工程，使用自己的构建入口。

功能包的创建、SDK、接口和打包规范统一见[功能包开发指南](docs/DEVELOPMENT.md)。

<a id="tests"></a>

```sh
python3 tools/verify.py --common-only
```

目标构建完成后，如果公共检查已由另一任务执行，可以单独运行该目标检查：

```sh
python3 tools/verify.py \
  --target band10pro-3.101.043 \
  --skip-common \
  --firmware /path/to/firmware.bin
```

自动回归覆盖公共核心、安装器、资源和主平台 ARM 行为。功能包业务、设备键盘界面、启停、删除、热更新和多功能导航仍需独立验收；主平台 CI 不运行功能包业务测试。详细检查范围见[构建与验证](docs/BUILD.md#回归覆盖)。

<a id="ci"></a>

## 📚 文档导航

| 文档 | 适合查阅的内容 |
|---|---|
| [项目架构](docs/ARCHITECTURE.md) | 运行流程、模块生命周期、导航、存储与更新事务 |
| [构建与验证](docs/BUILD.md) | 工具链、固件输入、检查范围、CI 与发布 |
| [设备与固件适配](docs/PORTING.md) | `ports / targets` 分工、配置继承、构建后端与测试驱动 |
| [功能包开发指南](docs/DEVELOPMENT.md) | 环境、完整 SDK、页面、键盘、资源、设置与打包 |
| [原生控件与页面生命周期依据](docs/FIRMWARE-UI.md) | 精确固件中的控件行为和回调证据 |

## 🤝 参与贡献

欢迎通过 [Issues](https://github.com/Chaos-Module/Cube/issues) 反馈问题或讨论适配，通过 Pull Request 提交改进。设备问题请附设备型号、固件版本、源码提交或产物身份、复现步骤和日志。

提交前阅读 [工程协作约定](AGENTS.md)，执行适用的公共检查与目标检查。新增适配需要记录自己的固件证据和真机结果；不要提交固件镜像、临时文件或构建产物。

## 📄 许可与来源

Cube 采用 **[AGPL-3.0-only](LICENSE)**。第三方代码、固件资料参考与工具来源见[第三方声明](THIRD_PARTY_NOTICES.md)。分发修改后的二进制时，应同时提供对应完整源码、许可和构建安装脚本。
