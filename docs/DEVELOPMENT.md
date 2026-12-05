# Cube 功能包开发指南

本文件完整说明功能包的环境准备、工程结构、公共接口、页面与键盘、资源与持久设置、包格式、构建、安装及验收。开发所需的接口声明和约束均直接列在本文，无需额外查阅其它文档或源码。后续只更新这一份指南，不按主程序版本拆分。所有命令均以完整源码仓库根目录为工作目录。

适用基线：Cube 1.0.0，小米手环 10 Pro，固件 3.101.043。

开发和构建统一使用本文定义的 SDK 与功能包规范，优先使用 C；完整公共 C 接口和 Rust 对接方式均在本文内列出。项目许可证为 **AGPL-3.0-only**。

## 1. 准备开发环境

从当前完整源码目录开始操作。安装 Python 3.11+、Rust 1.85.1，并准备精确匹配的固件输入。Rust 的安装使用官方 rustup；本项目的 Python 依赖含 Zig 0.13.0，可用作 ARM C 编译器。

以下为 Linux/macOS 终端示例；所有命令在源码根目录执行：

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install unicorn==2.1.3 lupa==2.6 ziglang==0.13.0 ruff==0.11.13 resvg_py==0.5.0 Pillow==11.3.0
rustup toolchain install 1.85.1 --profile minimal --component rustfmt
rustup target add thumbv8m.main-none-eabi --toolchain 1.85.1
```

构建器接受以下两种精确固件输入，并核对 SHA-256：

| 输入 | SHA-256 |
|---|---|
| 3.101.043 完整 OTA 包，其中包含 vela_ap.bin | `a4ce8564778624f8287ea91015867dc1725b649fbc10f2c4fa4b6813af7bc4d9` |
| 3.101.043 AP 本体，13,795,728 字节 | `519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec` |

固件作为开发者提供的外部构建输入，不随源码分发，不能用其它机型或版本替代。原生目标为 ARMv8-M Mainline、Thumb Cortex-M33、软浮点；Rust 目标名为 `thumbv8m.main-none-eabi`。

## 2. 创建功能包

示例作为独立工程按需添加，仓库无需预置 `plugins/`。后续可将单个示例放入 `plugins/<id>/`；也可用脚手架创建该目录及文件：

```sh
python3 tools/new_plugin.py my-feature --name 我的功能
```

生成：

```text
plugins/my-feature/
  manifest.json
  main.c
```

可在功能包工程根目录（如 `plugins/my-feature/`）添加统一命名的 `resources/`，其中的普通文件和子目录会自动装入 `.cube`；空文件和空目录也会保留。不需要在 JSON 中声明资源清单。`settings/` 是设备运行时目录，不随包分发。

目录根层的所有 `.c` 文件都会参与构建。构建器自动加入模块入口：构造函数通过本地控制节点注册静态 `cube_plugin` 描述符，并避免重复注册。功能代码只需提供本文示例中的描述符与五个回调，无需再实现 `module_main` 或构造函数。

`id` 必须匹配 `[a-z][a-z0-9_-]{0,30}`，与 C 描述符中的 `id` 完全一致；`modules`、`plugin`、`archive` 是平台保留名，不能作为包 id。设备路径中的“包名”始终指这个 id，不使用可含中文的显示名称。显示名称使用 UTF-8，最多 63 字节。插件 id 不要使用显示名称、中文或文件路径。

### 当前元数据

工程中的 `manifest.json` 使用以下固定字段，字段名必须与示例一致，不省略也不增加自定义键：

```json
{
  "schema": 1,
  "id": "my-feature",
  "name": "我的功能",
  "version": "1.0.0",
  "version_code": 1,
  "abi": 1,
  "target": "band10pro-3.101.043",
  "permissions": "full",
  "icon": "icon.bin",
  "module": "module.ko"
}
```

`version_code` 为 1～4,294,967,295 的整数；`version` 最多 15 个 ASCII 字节，格式为 `数字.数字.数字`，可追加由字母、数字、点和连字符组成的 `-预发布标记`。`name` 为 1～63 个 UTF-8 字节，不能包含 ASCII 控制字符。`schema=1`、`abi=1`、`permissions="full"` 和目标字符串固定，图标与模块文件名分别为 `icon.bin`、`module.ko`。

当前规范只有这一套。`schema` 与 `abi` 是格式/接口标识；`version` 是该功能自己的显示版本，`version_code` 是该功能自己的更新序号，二者并非两套功能包规范，也不需要与 Cube 主程序版本相同。

修改包内容后重新发布时，同时更新显示版本并增大 `version_code`。同 id 较高序号可热更新；同序号不同内容、降级包都会被拒绝。源包成功导入后按 `<id>/<version_code>.cube` 归档。不要为了重装反复删除功能，删除的 id 在本次启动中会保留槽位，需重启后再安装。

## 3. 可直接编译的完整示例

把生成的 `main.c` 替换为以下内容。逻辑页 0 是功能首页，逻辑页 1 是设置页；名称只保存在内存中，示例不实现持久化，也不注册后台任务。

```c
/* SPDX-License-Identifier: AGPL-3.0-only */
#include "cube_plugin.h"

static const cube_host_v1 *host;
static uint32_t checked;
static uint32_t mode;
static char name[64] = "我的功能";

static int32_t activate(const cube_host_v1 *api) {
    if (!api || api->size != sizeof(*api) || api->abi != CUBE_ABI_V1)
        return -1;
    host = api;
    return 0;
}

static int32_t deactivate(void) {
    /* This example owns no timers, tasks, hooks, or subscriptions. */
    host = NULL;
    return 0;
}

static const char *title(uint32_t page) {
    return page == 0 ? "我的功能" : "设置";
}

static int32_t render(uint32_t page, const cube_ui_v1 *ui) {
    if (!host || !ui || ui->size != sizeof(*ui) || ui->abi != CUBE_ABI_V1)
        return -1;
    if (page == 0) {
        ui->row(ui->parent, "示例选项", NULL, 1,
                CUBE_ROW_SWITCH | (checked ? CUBE_ROW_CHECKED : 0));
        ui->row(ui->parent, "设置", NULL, 2, CUBE_ROW_LINK);
    } else if (page == 1) {
        ui->row(ui->parent, "名称", name, 10, CUBE_ROW_LINK);
        ui->row(ui->parent, "模式一", NULL, 11,
                CUBE_ROW_RADIO | (mode == 0 ? CUBE_ROW_CHECKED : 0));
        ui->row(ui->parent, "模式二", NULL, 12,
                CUBE_ROW_RADIO | (mode == 1 ? CUBE_ROW_CHECKED : 0));
    } else {
        return -1;
    }
    return 0;
}

static int32_t completed(uint32_t owner, uint32_t user_data,
                         uint32_t accepted, const char *text) {
    (void)user_data;
    if (!accepted)
        return 0;
    if (!host || owner != host->owner || !text || !text[0])
        return -1;
    uint32_t i = 0;
    while (i + 1 < sizeof(name) && text[i]) {
        name[i] = text[i];
        i++;
    }
    name[i] = 0;
    host->redraw(host->owner);
    return 0;
}

static int32_t event(uint32_t page, uint32_t action) {
    if (!host)
        return -1;
    if (page == 0 && action == 1) {
        checked = !checked;
    } else if (page == 0 && action == 2) {
        return host->open_page(host->owner, 1);
    } else if (page == 1 && action == 10) {
        const cube_input_v1 request = {
            .size = sizeof(cube_input_v1),
            .abi = CUBE_ABI_V1,
            .owner = host->owner,
            .mode = CUBE_INPUT_STANDARD,
            .title = "名称",
            .initial = name,
            .capacity = sizeof(name),
            .complete = completed,
            .user_data = 0,
        };
        return cube_keyboard_open_043(&request);
    } else if (page == 1 && (action == 11 || action == 12)) {
        mode = action - 11;
    } else {
        return -1;
    }
    host->redraw(host->owner);
    return 0;
}

const cube_plugin_v1 cube_plugin = {
    .size = sizeof(cube_plugin_v1),
    .magic = CUBE_DESCRIPTOR_MAGIC,
    .abi = CUBE_ABI_V1,
    .id = "my-feature",
    .page_count = 2,
    .activate = activate,
    .deactivate = deactivate,
    .title = title,
    .render = render,
    .event = event,
};

```

### 五个必需回调

| 回调 | 职责 | 返回约定 |
|---|---|---|
| `activate(host)` | 检查 ABI，保存稳定的 host，启动自有业务 | 0 成功；失败前清理部分初始化资源 |
| `deactivate()` | 停止自有定时器、任务、订阅、Hook 和异步回调 | 清理完成才返回 0；无法停用则返回非零并保持可用 |
| `title(page)` | 返回该逻辑页的标题 | 静态、以 NUL 结束的字符串 |
| `render(page, ui)` | 按当前状态声明列表内容 | 0 成功；不可执行文件扫描、等待或耗时硬件操作 |
| `event(page, action)` | 根据页面和 action 更新状态或提交导航 | 0 成功；未知操作或失败返回非零 |

`HostV1` 可保存至停用；`UiV1` 只在本次 `render` 内有效，不能保存到全局变量或异步回调。`owner` 是平台分配的不透明句柄，必须原样传回，不能写死、截断或持久化。

`render` 可能在原生页面创建、缓存页面重新绑定路由以及状态刷新时调用。它不是只执行一次的初始化函数；不要在其中重复开启定时器、订阅或 Hook。

## 4. 页面、action 与刷新

- `page`：功能包自己的逻辑页号，范围 `0..page_count-1`，不是系统固件页号。
- `action`：传给行控件的业务操作编号，范围 `0..65535`。使用稳定编号，按 `(page, action)` 分发。
- `host->open_page(host->owner, page)`：压入新一层逻辑页面。它不是“返回上一级”。返回使用平台提供的原生标题栏。
- `host->redraw(host->owner)`：请求按当前业务状态刷新。不要直接删除、重建平台对象树。

功能包只绘制自己的业务内容。Cube 自动提供标题、返回、图标、版本号，以及一级页面底部的“启用功能”和“删除功能”，不要重复添加这些平台管理项。

最多 8 层页面导航；`page_count` 是逻辑页面数量，范围 1～256，可以大于 8，但同时压栈的深度不能超过 8。原生页面动画和生命周期由平台管理。

公共列表按行位置、action、类型和来源复用控件。每次 `render` 应按稳定顺序声明所有当前行；状态变化后修改数据，再请求 redraw。

## 5. 公共列表控件

基本调用：

```c
ui->row(ui->parent, title, subtitle, action, flags);
```

| flags | 用途 |
|---|---|
| `0` | 普通可点击动作行 |
| `CUBE_ROW_INFO` | 不触发业务 action 的信息卡 |
| `CUBE_ROW_LINK` | 带箭头的导航/编辑行 |
| `CUBE_ROW_SWITCH` | 开关 |
| `CUBE_ROW_RADIO` | 单选项 |
| `CUBE_ROW_CHECKED` | 与开关或单选组合，表示当前选中 |
| `CUBE_ROW_TEXT` | 无卡片、无动作的白色自动换行文字 |
| `CUBE_ROW_WRAP` | 标题换行，卡片随内容增高 |
| `CUBE_ROW_MARQUEE` | 按钮范围内的单行循环滚动标题 |

`LINK`、`SWITCH`、`RADIO` 不能同时使用；`WRAP` 与 `MARQUEE` 不能同时使用。`TEXT` 的 subtitle 必须为 NULL，不搭配交互外观或 `MARQUEE`。字符串为 UTF-8，并以 NUL 结束；`\n` 可用于显式换行。

每次 `render` 最多声明 32 个公共行；平台管理行使用独立预算。公共 `ui->row` 只能对本次 `ui->parent` 调用，返回 0 表示该行未创建成功。

公共控件的文字由原生接口在调用中复制。动态文字缓冲区至少活到 `row` 返回；页面标题则使用静态字符串。

## 6. 公共键盘

完整示例中的 `cube_keyboard_open_043` 使用标准键盘。请求结构和 title/initial 会同步复制，因此请求结构可以放在栈上；完成回调和 user_data 指向的对象必须一直存活到会话结束。

数字键盘将 mode 改为：

```c
CUBE_INPUT_NUMBER | CUBE_INPUT_DECIMAL | CUBE_INPUT_SIGNED
```

不需要小数或负数时去掉对应标志。数字键区采用左右滑动布局，输入框使用可点选光标的原生多行编辑器。

`capacity` 是包含最后一个 NUL 的字节容量，范围 1～4096；中文按 UTF-8 字节计数。例如容量 64 最多存储 63 字节内容。

完成回调中的 `accepted=1` 表示提交，`accepted=0` 表示取消/返回。接受提交返回 0；校验不通过返回非零，键盘保持打开。取消时不修改业务状态。`text` 是只在该次回调有效的借用字符串，需要保存就立即复制，不能保存其指针。

键盘请求需由当前前台、已启用的功能发起；同一时间只有一个会话。不要在 `render` 中自动弹出键盘，应由用户操作对应的 event 发起。

标准键盘支持英文大小写、离线拼音候选、数字、ASCII 符号和中文常用标点，不提供联网词组预测。数字键区只左右滑动，编辑器的多行草稿可上下滚动。完成时先提交拼音再回调；取消、标题返回或真正退出会话时通知一次取消。息屏保留草稿，切换布局保留编辑器和翻阅位置。完成回调拒绝输入时，键盘保持打开。

## 7. 编译与校验

设置精确固件路径，并使用已安装的 Zig 0.13.0：

```sh
FIRMWARE=/absolute/path/to/firmware.bin
ZIG=$(python3 -c 'import pathlib,ziglang; print(pathlib.Path(ziglang.__file__).parent / "zig")')
python3 tools/build.py --firmware "$FIRMWARE" --zig "$ZIG" --plugin plugins/my-feature
target/debug/cubectl inspect dist/band10pro-3.101.043/plugins/my-feature.cube
```

也可使用 `arm-none-eabi-gcc`，或支持 ARM 目标的 Clang，此时省略 `--zig`。Windows 使用相应的 `.exe` 路径与终端激活方式。

最终安装到设备的是 `my-feature.cube`。`.ko` 是包内原生模块，不要直接当作功能包投递；手动把普通 ZIP 改后缀也不等于合法 `.cube`。

未传 `--plugin` 时会构建找到的 `plugins/*/manifest.json`；目录不存在或没有示例时只生成主平台产物。可重复传入 `--plugin` 来选择工程。构建脚本同时重新生成主平台安装器，但开发功能包时通常只需投递对应 `.cube`。

主平台验证只需要主程序和注册表盘产物，不依赖示例源码或功能包，也不执行功能包测试：

```sh
python3 tools/build.py --firmware "$FIRMWARE" --zig "$ZIG"
python3 tools/verify.py --firmware "$FIRMWARE"
```

构建时的包格式和 ELF 校验只确认产物满足加载约束；功能业务、页面交互、键盘调用与启停更新需按下文在目标设备单独验收。

## 8. 自定义图标和包内文件

目录内放置 `icon.bin` 可覆盖默认功能图标。图标必须为 90×90、stride=360 的设备 BGRA 图标，圆外透明；不能直接把 PNG/SVG 改名为 `icon.bin`。

`.cube` 根目录保留 `manifest.cbm`、`icon.bin`、`module.ko` 和可选 `manifest.json`；其它随包文件统一放在 `resources/` 及其子目录。其它顶层目录、符号链接和特殊文件会被拒绝，不能把 `settings/` 装进包内。资源必须使用相对 UTF-8 路径，不得包含空段、`.`、`..`、反斜杠、冒号、空白或控制字符；名称（含 `resources/`）最多 128 字节，其后最多 8 个路径段。

整个 `.cube` 文件最多 4 MiB（4,194,304 字节，包含 ZIP 头、文件名、元数据、图标、模块和资源）。模块不再单独限制为 1 MiB，可使用总包上限内的剩余空间；它不能独占完整 4 MiB，因为其它文件和容器也占空间。模块为软浮点 ARM ELF32 ET_REL，不能留下未解析外部符号。包容器、CRC、SHA-256、固件目标和 ELF 均由构建/校验工具检查。

## 9. 安装、运行与调试

1. 设备必须是小米手环 10 Pro，固件必须是 3.101.043。
2. 安装当前 Cube 主平台。主程序更新需要重启手环后通过表盘重新注入。
3. 用现有文件工具把 `.cube` 复制到 `/data/cube/plugin/`。
4. 退出 Cube，从系统应用列表重新打开；入口扫描在页面稳定后执行，内部逐级返回不重新扫描。
5. 检查首页入口、一级页面、子页面、标题返回、开关、键盘、息屏恢复和重复进入。
6. 验证平台的停用、再次启用、删除，以及重启后状态。

导入成功的源包移至 `/data/cube/archive/<id>/`；安装文件位于 `/data/cube/modules/<id>/`。文档和源码 ZIP 不参与自动扫描。

典型问题：

| 现象 | 优先检查 |
|---|---|
| 没有入口 | 是否放入 plugin 目录、是否为 `.cube`、是否从系统列表重进 |
| Registration/Abi | manifest 与描述符的 id/ABI、结构体大小和五个回调是否完整 |
| UndefinedSymbol/Relocation | 是否链接了未提供的 C 库、浮点/链接参数或重定位类型不匹配 |
| Icon/Checksum | 图标格式、圆外 alpha、是否在打包后修改了文件 |
| Busy | 是否仍在导航/键盘会话中，或模块拒绝停用 |
| 状态变化但界面不更新 | 更新业务数据后是否调用 `host->redraw` |
| 返回后对象异常 | 是否保存了 UiV1、复用了已销毁 root 的句柄、或重复追加自建对象 |

## 10. 生命周期、存储和设备接口

构造函数仅注册描述符。后台业务在 activate 中建立，并在 deactivate 返回 0 前全部停止；停用失败时返回非零，不能假装已清理。

存储位置统一按 `manifest.id` 划分，平台安装和启用时会确保业务根目录及 `settings/` 存在：

```text
/data/cube/my-feature/
  resources/       # 包内 resources/ 原样部署；没有随包资源时可不存在
    images/...
  settings/        # 长久设置，由模块自行读写，如 settings/config.json
```

C 中的 `CUBE_DATA_ROOT` 为 `"/data/cube/"`，`CUBE_RESOURCES_DIR` 为 `"resources"`，`CUBE_SETTINGS_DIR` 为 `"settings"`；Rust 的 `DATA_ROOT`、`RESOURCES_DIR`、`SETTINGS_DIR` 值相同。例如 C 可使用 `CUBE_DATA_ROOT "my-feature/" CUBE_SETTINGS_DIR "/config.json"`。平台只创建目录，配置文件的格式、默认值、加载和保存由功能自行实现。

热更新会整目录替换 `resources/`，新版不再携带的旧资源随之移除；加载或激活失败时恢复原模块和原资源。中断后的恢复也按模块的 trial 提交标记处理。资源名称和内容的 SHA-256 参与版本身份比较，同一 `version_code` 修改资源也会被拒绝。

`settings/` 不参与解包、资源替换和回滚。更新、停用和删除功能都保留独立业务目录；重新安装时资源由新包替换，设置继续保留。模块应将随包资源视为只读，将需要长久保存的配置写到自己的 `settings/`，采用临时文件、fsync、rename 保存；失败激活期间自己的设置修改也由模块负责。不要把业务设置放进 `modules/<id>/` 或 `resources/`。

公共 SDK 没有通用文件读写 API，模块仍自行维护业务文件，路径约定不会构成原生权限沙箱。桌面离线导入 `cubectl import PACKAGE DIRECTORY` 中的 DIRECTORY 为 Cube 数据根目录：代码写入 `DIRECTORY/modules/<id>/`，资源写入 `DIRECTORY/<id>/resources/`，已有 `DIRECTORY/<id>/settings/` 保留。

### 读取资源与保存配置

以下文件接口仅用于本文指定的 3.101.043 AP，地址已经包含 Thumb 位。字符串均以 NUL 结束，长度与读写返回值均按字节计数，使用 C ABI：

| 操作 | 函数指针地址 | 签名 |
|---|---|---|
| 打开 | `0x0c1d0a29` | `int32_t open(const char *path, uint32_t flags, uint32_t mode)` |
| 关闭 | `0x0c1b9e49` | `int32_t close(int32_t fd)` |
| 读取 | `0x0c1d129d` | `int32_t read(int32_t fd, void *buffer, uint32_t bytes)` |
| 写入 | `0x0c1d2641` | `int32_t write(int32_t fd, const void *buffer, uint32_t bytes)` |
| 定位 | `0x0c1d0525` | `int64_t seek(int32_t fd, int64_t offset, uint32_t whence)` |
| 同步 | `0x0c1d2a7d` | `int32_t fsync(int32_t fd)` |
| 建目录 | `0x0c1d05e9` | `int32_t mkdir(const char *path, uint32_t mode)` |
| 重命名 | `0x0c1d12e9` | `int32_t rename(const char *from, const char *to)` |
| 删除 | `0x0c1eabe1` | `int32_t remove(const char *path)` |

例如绑定打开接口：

```c
int32_t (*open_file)(const char *, uint32_t, uint32_t) =
    (void *)(uintptr_t)0x0c1d0a29u;
```

读取资源使用 flags=1；写入并允许创建使用 flags=6，文件 mode 可用 `0600`。打开成功返回非负 fd，失败返回负值。read/write 返回实际完成字节数，必须处理短读、短写；read 返回 0 表示到达末尾。seek 的 whence 为 0（文件头）、1（当前位置）、2（文件尾），返回新位置或负错误。close、fsync、mkdir、rename、remove 成功返回 0，失败返回非零。

资源从 `/data/cube/<id>/resources/` 读取。长久设置可保存为 `/data/cube/<id>/settings/config.json` 或自定二进制格式。写配置前移除自己的遗留临时文件，再写入新的临时文件；完整写入且 fsync、close 成功后提交 rename。rename 失败时保留旧配置并报告错误。flags=6 本身不保证截断已有文件，不能依赖它直接覆盖长短不同的配置内容。

文件操作应安排在初始化或受控后台任务中；避免在 render 或交互回调中执行长时间 I/O。模块拥有完整原生权限，路径约定用于组织数据，不构成权限沙箱；其它硬件功能需要开发者针对同一精确 AP 单独确认接口和调用 ABI。

平台回调在 UI owner 上执行。不要在 render/event 中阻塞等待、扫描目录或做大量计算；自有后台任务不能直接修改 UI，需要按平台串行上下文提交状态更新。自建控件应幂等创建，不能在事件派发期间销毁正在处理事件的对象树。

主平台最多导入 64 个功能包；数量上限与启用数量分开计算。新包可以先写入存储，随后按内存余量尝试启用；内存不足时包仍已导入，保持未运行状态，可在停用其它功能并重启后启用。已删除 id 的槽位本次启动不复用，需重启后再安装。

启用、加载新原生映像和热更新统一保留至少 **3 MiB（3,145,728 字节）空闲堆内存**，使用固定保护线，约为 29.3 MiB 的 10%。平台从固件实际模块分配堆读取空闲字节数和最大连续空闲块；加载前预算包含 ELF 的代码、数据、BSS、节对齐、模块文件大小作为加载临时区，以及 64 KiB 的加载器与 Host 余量。随包磁盘资源不直接计入常驻 RAM。预算扣除后不足 3 MiB 或连续空闲块不足时拒绝加载；启用前后也检查空闲保护线。模块自己在回调或后台任务中的动态分配仍须控制，原生接口不提供逐模块堆配额。

热更新在停用旧功能、切换目录与资源前先检查预算；内存不足则保留旧版本运行，并保留待导入源包。候选加载或初始化后的检查失败时走更新回滚。平台不随停用、删除或更新而热卸载代码；旧映像、失败代次与独立 Host 均可驻留到重启，因此停用后通常还需要重启来释放代码内存。驻留映像不再使用固定 32 个上限，由实际内存余量限制。

首页提示紧跟“关于”，排列在所有功能上方。内存不足显示标题“内存不足”、内容“请停用部分功能并重启”；包校验失败显示标题“格式错误”、内容“功能包格式错误或不完整”。一次扫描同时遇到两类问题时，两条提示均显示，内存提示在前。64 个功能与两条提示可以同时完整列出。

## 11. 完整公共 C 接口

以下直接列出当前公共接口。前面的 C 示例通过构建器提供的头声明使用这些类型；本节完整给出它们的常量、字段与函数签名，阅读指南无需再打开接口源码。

```c
/* SPDX-License-Identifier: AGPL-3.0-only */
#include <stdint.h>
#include <stddef.h>
#define CUBE_ABI_V1 1u
#define CUBE_DATA_ROOT "/data/cube/"
#define CUBE_RESOURCES_DIR "resources"
#define CUBE_SETTINGS_DIR "settings"
#define CUBE_DESCRIPTOR_MAGIC UINT32_C(0x31414243) /* CBA1 */
#define CUBE_ROW_INFO 1u
#define CUBE_ROW_LINK 2u
#define CUBE_ROW_SWITCH 4u
#define CUBE_ROW_CHECKED 8u
#define CUBE_ROW_RADIO 16u
#define CUBE_ROW_TEXT 32u /* plain white wrapping text; no card/event/subtitle */
#define CUBE_ROW_WRAP 64u /* wrap primary title and grow card height */
#define CUBE_ROW_MARQUEE 128u /* one-line circular scrolling primary title */

typedef struct cube_host_v1 {
    uint32_t size, abi, owner;
    int32_t (*open_page)(uint32_t owner, uint32_t page);
    void (*redraw)(uint32_t owner);
} cube_host_v1;
typedef struct cube_ui_v1 {
    uint32_t size, abi, owner, parent;
    uint32_t (*row)(uint32_t parent, const char *title, const char *subtitle,
                    uint32_t action, uint32_t flags);
} cube_ui_v1;
typedef struct cube_plugin_v1 {
    uint32_t size, magic, abi;
    const char *id;
    uint32_t page_count;
    int32_t (*activate)(const cube_host_v1 *host);
    int32_t (*deactivate)(void);
    const char *(*title)(uint32_t page);
    int32_t (*render)(uint32_t page, const cube_ui_v1 *ui);
    int32_t (*event)(uint32_t page, uint32_t action);
} cube_plugin_v1;
/* Define this descriptor in the module. Every callback is mandatory. The host
 * and descriptor remain alive until reboot; ui is borrowed during render only.
 * Callback execution is serialized on the platform's UI owner thread. */
extern const cube_plugin_v1 cube_plugin;
int32_t cube_register_plugin(const cube_plugin_v1 *descriptor);
#define CUBE_INPUT_STANDARD 0u
#define CUBE_INPUT_NUMBER 1u
#define CUBE_INPUT_DECIMAL 256u
#define CUBE_INPUT_SIGNED 512u
typedef int32_t (*cube_input_complete)(uint32_t owner,uint32_t user_data,uint32_t accepted,const char *text);
typedef struct cube_input_v1 {
    uint32_t size, abi, owner, mode;
    const char *title, *initial;
    uint32_t capacity; /* bytes INCLUDING final NUL; 1..4096 */
    cube_input_complete complete;
    uint32_t user_data;
} cube_input_v1;
/* Request is copied synchronously. Callback/user_data must survive until the
 * session ends; text is UTF-8 and borrowed only during complete(). Nonzero
 * on accepted input rejects the value and leaves the keyboard open. */
int32_t cube_keyboard_open_043(const cube_input_v1 *request);
#if defined(__arm__)
_Static_assert(sizeof(cube_host_v1)==20, "host ABI");
_Static_assert(sizeof(cube_ui_v1)==20, "UI ABI");
_Static_assert(sizeof(cube_plugin_v1)==40, "plugin ABI");
_Static_assert(sizeof(cube_input_v1)==36, "input ABI");
#endif
```

目标为 32 位小端，普通字段和指针按 4 字节对齐，不使用额外 packed 布局：

| 结构 | 字节数 | 用途 |
|---|---|---|
| cube_host_v1 | 20 | 激活期间可保存的 host 及导航/刷新回调 |
| cube_ui_v1 | 20 | 仅当前 render 有效的 UI 借用接口 |
| cube_plugin_v1 | 40 | 直到重启均保持有效的不可变模块描述符 |
| cube_input_v1 | 36 | 同步复制的键盘请求 |

每次传入 size 均填对应结构的 sizeof，abi 均为 1。所有回调、描述符、id 和页面标题必须具有要求的存活期；跨语言函数使用 C ABI。标准 C 构建器负责注册入口，`cube_register_plugin` 用于自定义入口，`cube_keyboard_open_043` 用于前台事件请求键盘。函数成功返回 0，失败返回非零；键盘错误通常为负值。

文档示例由开发者按需建立为独立工程。主平台 CI 不创建示例目录，不编译执行文档中的功能代码，也不运行功能包业务测试；示例的目标设备结果由开发者单独记录。

<a id="package-format"></a>

## 12. 包格式与原生 ABI 参考

### .cube 容器

功能包扩展名为 .cube，设备只扫描 /data/cube/plugin/ 下的 .cube 文件。底层使用 ZIP_STORED，单磁盘，无加密、数据描述符、ZIP64、extra 或注释。根目录接受三个必需文件及一个可选的可读元数据文件，额外资源仅接受统一的 `resources/` 树。拒绝重复项、文件/目录冲突、越界路径和符号链接。

本文只定义当前 SDK 的 CBM1 / CBA1 / CBR1 / CBH1 / CBS1 / CBK1 规范。开发与发布统一使用当前 SDK 构建。制作文档和源码仍使用 .zip。

| 文件 | 作用 |
|---|---|
| manifest.cbm | 无资源时 256 字节；含资源时 288 字节 CBM1，设备的权威元数据 |
| icon.bin | 90×90 圆形 ARGB8888 图标 |
| module.ko | 软浮点 ARM ELF32 ET_REL 原生代码 |
| manifest.json | 可选，最多 4096 字节，可读开发资料；设备不以它覆盖二进制元数据 |
| resources/ | 可选，普通资源文件及目录，安装到 /data/cube/<id>/resources/ |

打包工具生成固定顺序和时间戳。根文件在前，资源条目在后；资源名去掉末尾目录斜杠后按 `/` 分段，以各段 UTF-8 字节逐段排序，目录和后代连续排列。ZIP CRC 检查每项数据；CBM1 另持有模块、图标和资源树的 SHA-256。旧的 256 字节无资源包仍可导入。功能包不要求数字签名。

### CBM1 布局

所有整数使用小端。字符串 UTF-8，以零结束并在定长字段内补零。

| 偏移 | 长度 | 字段 |
|---|---|---|
| 0 | 4 | CBM1 |
| 4 | 2 | schema = 1 |
| 6 | 2 | 原生 ABI = 1 |
| 8 | 4 | 正整数 version_code |
| 12 | 4 | flags = 1，完整权限 |
| 16 | 32 | 目标 AP SHA-256 原始字节 |
| 48 | 32 | id，正则 [a-z][a-z0-9_-]{0,30} |
| 80 | 64 | 显示名称 |
| 144 | 16 | 版本文本 |
| 160 | 32 | 精确目标 band10pro-3.101.043 |
| 192 | 32 | module.ko SHA-256 |
| 224 | 32 | icon.bin SHA-256 |
| 256 | 32 | 含资源包追加 resources SHA-256；无资源包不含此字段 |

资源摘要按 ZIP 中的资源顺序，对每项连续输入 `u16 名称字节数 + UTF-8 名称（目录保留末尾 /）+ u32 内容字节数 + 内容`，再计算 SHA-256，整数均为小端。空目录和空文件也参与摘要；至少一个资源条目时必须有该扩展字段。该字段扩展 CBM1 元数据，不改变 CBA1 原生回调布局。

图标头为 19 10 00 00、u16 width=90、u16 height=90、u32 stride=360，再跟逐像素 BGRA。圆心为 (44.5,44.5)，圆外像素透明。设备同时核对尺寸、格式、长度、SHA 和圆外 alpha。

### ELF 加载约束

- ELF32、小端、版本 1，类型 ET_REL=1，机器 ARM=40，EABI5，禁止硬浮点 ABI 标志。
- ELF 头为 52 字节，节头为 40 字节，节数 1～256，所有节数据范围必须落在模块内；NOBITS 节不要求占文件数据。
- 至少有一个非空、可分配且可执行的代码节，以及至少包含一个 4 字节项的 INIT_ARRAY 构造数组。
- 必须含 SYMTAB，符号项为 16 字节并链接到有效 STRTAB。除首个空符号外不得有未定义符号，符号引用的名称和节编号须有效。
- 只接受 8 字节项的 REL 重定位，不接受 RELA。重定位所关联的符号表、目标可分配节及符号编号须有效；非 NONE 项的 4 字节目标范围不能越过所属节。

| 重定位编号 | 名称 |
|---|---|
| 0 | R_ARM_NONE |
| 2 | R_ARM_ABS32 |
| 10 | R_ARM_THM_CALL |
| 30 | R_ARM_THM_JUMP24 |
| 38 | R_ARM_TARGET1 |
| 42 | R_ARM_PREL31 |
| 47 | R_ARM_THM_MOVW_ABS_NC |
| 48 | R_ARM_THM_MOVT_ABS |

构建器合并代码/数据节并保留构造数组，将 `.text`、`.rodata`、`.data`、`.bss` 排成连续地址；只读数据至少按 8 字节对齐，其余至少按 4 字节对齐，构造数组带可写标志。手动构建也必须完成这一规范化，保留校验所需的符号与重定位信息。

### CBA1

完整结构及函数声明已在本文第 11 节直接列出。32 位 ABI 中，HostV1 和 UiV1 各为 20 字节，PluginV1 为 40 字节。

PluginV1 包含 size、magic=CBA1、abi、id、page_count，以及 activate、deactivate、title、render、event 五个函数指针，五者均不可缺省。

- activate(host)：保存稳定 HostV1，返回 0 表示成功。
- deactivate()：停止所有自有活动，返回 0 才允许停用。
- title(page)：返回静态、以零结束的页面标题。
- render(page, ui)：通过 ui.row 添加列表行；UiV1 只在本次调用中有效。
- event(page, action)：处理当前逻辑页的行事件。

HostV1 提供 owner、open_page(owner,page) 与 redraw(owner)。owner 是本次启动中该映像代次的不透明句柄，不能持久化、截断、解码或假设它小于 16。始终原样传回；热更新后旧句柄失效。page 必须落在包声明的 page_count 内，导航最多八级。

UiV1 提供 parent 与 row(parent,title,subtitle,action,flags)。subtitle 可传 NULL；action 为 16 位。CUBE_ROW_INFO=1 是信息行，CUBE_ROW_LINK=2 是导航箭头，CUBE_ROW_SWITCH=4 是原生开关，CUBE_ROW_CHECKED=8 是选中态，CUBE_ROW_RADIO=16 是单选圆点；普通动作传 0。LINK、SWITCH、RADIO 互斥，CHECKED 与开关或单选组合。CUBE_ROW_TEXT=32 为无卡片、无动作的白色自动换行文字，subtitle 必须 NULL；CUBE_ROW_WRAP=64 为按钮标题自动换行并自适应卡片高度；CUBE_ROW_MARQUEE=128 为单行循环滚动标题。WRAP 与 MARQUEE 互斥；TEXT 不可搭配交互外观或 MARQUEE。显式 \n 也会换行。文本在 row 调用中由原生标签复制，动态字符串至少活到该调用返回。公共 row 只能在本次 render 中对 ui.parent 使用，每次最多 32 行。Cube 为一级页面追加的启停、删除使用独立回调，不占用模块 action 编号，子级不显示这两项。

需要浏览 `/data` 的模块可在描述符的 `page_count` 中置位
`CUBE_PLUGIN_DIRECTORY`（`0x80000000`）。包 ABI 仍为 1，启用该标记的包要求
宿主支持扩展。渲染时先核对 `ui->size >= sizeof(cube_directory_ui_v1)`，
再读取以下表尾。普通模块继续接收原长度的 UI 表。

```c
typedef struct cube_directory_entry_v1 {
    uint8_t kind;      /* 0 其他、1 子目录、2 普通文件 */
    uint8_t name[97];  /* 以 NUL 结尾，保留原始字节 */
} cube_directory_entry_v1;
typedef struct cube_directory_ui_v1 {
    cube_ui_v1 ui;
    int32_t (*read_directory)(uint32_t owner, const uint8_t *path,
                              uint32_t path_length, uint32_t offset,
                              cube_directory_entry_v1 *rows, uint32_t capacity);
} cube_directory_ui_v1;
```

传入本次 render 的 `ui->owner`。路径为空时列出 `/data`，其他路径相对 `/data`，
最长 249 字节。每次最多读取 9 条，按文件系统顺序返回并跳过点目录，偏移以条目计。
函数返回实际条数或负错误。路径和输出都由调用方借出，函数返回后即可复用。
选择文件名时应保留原始字节，展示时再将非 UTF-8 或不可见字符替换为提示。

宿主还可提供只读文件预览。先核对 `ui->size >= sizeof(cube_file_ui_v1)`，再读取表尾。
路径为 `/data` 下的相对文件路径，最长 249 字节，父目录和最终条目会先核对类型。
每次从文件开头读取不超过 2049 字节，返回有效字节数或负错误。多出的一个字节可让
调用方判断 2048 字节的文本预览是否截断。输出为原始字节，无 NUL 终止承诺。

```c
typedef struct cube_file_ui_v1 {
    cube_directory_ui_v1 directory;
    int32_t (*read_preview)(uint32_t owner, const uint8_t *path, uint32_t path_length,
                            uint8_t *output, uint32_t capacity);
} cube_file_ui_v1;
```

功能模块可直接调用精确固件入口；完整权限不会因使用公共 UI 组件而受限。

### CBR1 注册与 CBH1 注入

设备节点为 /dev/cube。写操作恰好 16 字节，四个 u32：

- CBR1：magic、PluginV1 指针、0、0。只有平台正在加载对应 id 时接受注册，重复或不匹配 id 被拒绝。
- CBH1：magic、操作 1（请求注入）、0、0。注入幂等，成功写入返回 16。

当前工具读取 36 字节状态：CBS1、schema=1、应用已注册标记、app_id、功能包数量、注入错误码、功能包错误码、平台 ABI 版本和 u32 构建版本。构建版本编码为 major<<16 | minor<<8 | patch，当前 1.0.0 为 0x00010000。安装器要求构建版本匹配。

这些仅用于本地原生模块注册与注入，当前不包含连接或传输后端。

<a id="keyboard-protocol"></a>

## 13. 公共键盘底层协议

普通功能优先使用上文的 SDK 函数；下面的帧布局用于 SDK 实现与底层调试。

往 /dev/cube 写 16 字节：CBK1、小端操作 1、InputV1 请求指针、0。驱动同步复制请求及字符串，接受时返回 16；SDK 转换为 0，错误为负数。请求为 36 字节：size、abi=1、owner、mode、title 指针、initial 指针、capacity、complete 回调、user_data，均为 32 位字段。

模式 0 为标准中英符号，1 为数字；数字可附加 0x100 小数与 0x200 正负号。容量是包含最终 NUL 的字节数，范围 1～4096。标题与初值要求合法 UTF-8、NUL 结尾；标题最多 63 字节，初值不得超过容量。

回调 int32_t complete(owner,user_data,accepted,text) 在 UI owner 上执行。accepted=1 为完成，0 为取消/返回；text 是只在本次回调有效的 UTF-8 借用串。完成时返回非零拒绝输入并保留键盘，取消时返回值忽略。回调地址和 user_data 所指对象必须活到会话结束。只有当前前台功能 owner 能发起请求，同一时刻一个会话。

请求与描述符统一使用当前 SDK 的结构定义，不手工适配历史布局。

## 14. Rust 功能包

Rust 使用与第 11 节相同的 C ABI：结构采用 `repr(C)`；C 的 uint32_t/int32_t 对应 u32/i32，字符串对应 `*const u8`，回调对应 `unsafe extern "C" fn`。PluginV1 内的五个回调及 InputV1.complete 使用 `Option<unsafe extern "C" fn(...)>`，必需回调均填写 Some；HostV1 和 UiV1 提供的回调使用直接函数指针。32 位结构大小、字段顺序、常量值、所有权和存活期要求与 C 完全相同。

公共 Rust 类型为 `HostV1`、`UiV1`、`PluginV1`、`InputV1`，字段名与 C 对应；ABI 常量为 `ABI_V1=1`、`DESCRIPTOR_MAGIC=0x31414243`。控件常量去掉 C 名称的 `CUBE_` 前缀，如 `ROW_SWITCH=4`；键盘常量为 `INPUT_STANDARD=0`、`INPUT_NUMBER=1`、`INPUT_DECIMAL=256`、`INPUT_SIGNED=512`。路径常量及值已在第 10 节列出。

ARM 构建中提供两个函数：

```rust
pub unsafe fn register_043(descriptor: &'static PluginV1) -> i32;
pub unsafe fn keyboard_open_043(request: &InputV1) -> i32;
```

二者成功返回 0。前者在构造阶段发布不可变描述符，后者从当前前台功能的交互回调请求键盘。Rust 必须提供 panic_handler、静态描述符、module_main 和 `.init_array` 构造函数。C 自动目录流程只编译 C 文件，Rust 工程使用下面的手动流程。

以 `plugins/my-feature/` 为例，工程根目录放第 2 节定义的 manifest.json 以及可选资源目录；Rust 项目配置如下：

```toml
[package]
name = "my-feature"
version = "1.0.0"
edition = "2021"
license = "AGPL-3.0-only"

[lib]
crate-type = ["staticlib"]

[dependencies]
cube-sdk = { path = "../../sdk/rust" }

[profile.release]
panic = "abort"
opt-level = "z"
lto = true
codegen-units = 1

[workspace]
```

功能代码使用 `#![no_std]`，定义 `static DESCRIPTOR: cube_sdk::PluginV1`，提供第 3 节说明的五个回调；回调语义、页面与键盘用法均按本文执行。描述符、函数及字符串保持静态有效。入口可采用以下形式，REGISTERED 仅在串行构造阶段访问：

```rust
static mut REGISTERED: bool = false;

#[no_mangle]
pub unsafe extern "C" fn cube_module_ctor() {
    if !REGISTERED && cube_sdk::register_043(&DESCRIPTOR) == 0 {
        REGISTERED = true;
    }
}

#[used]
#[link_section = ".init_array"]
static CTOR: unsafe extern "C" fn() = cube_module_ctor;

#[no_mangle]
pub unsafe extern "C" fn module_main() -> i32 {
    cube_module_ctor();
    if REGISTERED { 0 } else { -1 }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop { core::hint::spin_loop(); }
}
```

完成业务回调后，在仓库根目录编译、链接和打包。下列命令指定临时输出目录，并调用构建工具完成节规范化、图标生成和资源打包：

```sh
mkdir -p work/rust-feature
RUSTFLAGS="-C target-cpu=generic" cargo build \
  --manifest-path plugins/my-feature/Cargo.toml --release \
  --target thumbv8m.main-none-eabi --target-dir work/rust-feature/target
cargo build -p cubectl --locked
RUST_SYSROOT=$(rustc --print sysroot)
RUST_HOST=$(rustc -vV | sed -n 's/^host: //p')
RUST_LLD="$RUST_SYSROOT/lib/rustlib/$RUST_HOST/bin/rust-lld"
"$RUST_LLD" -flavor gnu -r --gc-sections \
  -u module_main -u cube_module_ctor -T tools/module.ld \
  -o work/rust-feature/module.ko \
  work/rust-feature/target/thumbv8m.main-none-eabi/release/libmy_feature.a
python3 - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, "tools")
import assets, elf, package
module = Path("work/rust-feature/module.ko")
elf.normalize(module)
project = Path("plugins/my-feature")
icon = (project / "icon.bin").read_bytes() if (project / "icon.bin").is_file() else assets.icon(90)
package.build(project / "manifest.json", module, icon, Path("work/rust-feature/my-feature.cube"))
PY
target/debug/cubectl verify-elf work/rust-feature/module.ko
target/debug/cubectl inspect work/rust-feature/my-feature.cube
```

成功生成的 `work/rust-feature/my-feature.cube` 按第 9 节投递与安装。Rust 包与 C 包使用同一容器、目标、资源目录、持久设置路径、版本递增规则及设备验收步骤。
