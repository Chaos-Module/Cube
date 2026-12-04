# 应用列表 · Cube 功能包

面向 **Cube 1.0.0 / 小米手环 10 Pro / 固件 3.101.043**。包 ID 为 `launcher-layout`，版本为 `1.0.0`，采用 AGPL-3.0-only。

功能首页的业务内容只有三个单选项，顺序固定：

1. **蜂窝列表**：Chaos 的蜂窝布局，保留双向拖动、惯性、边缘间距/缩放、边界返回及原生长按编辑。
2. **RW列表**：同时开启原 RW 的缩放、排距和外列内缩；三项始终一起启停，没有子开关。
3. **原版列表**：释放效果，恢复原生布局及启用效果前的系统布局偏好。

三个模式互斥，点击已选项不会取消选中。首次安装默认“原版列表”。选择会保存到本包的 `settings/`，停用、重启和热更新后仍保留选择。停用或删除前会恢复原版并删除本包的两个定时器，交还布局、类、应用点击及转场回调。再次启用时恢复所选效果。

Cube 会统一显示功能图标、版本、启停和删除控件；这些是平台提供的管理内容。本包没有添加额外信息行、设置页或四个独立开关。

## 安装

1. 在对应固件上安装并注入 Cube 主程序。
2. 如果仍使用 Chaos，请先在 Chaos 中关闭蜂窝与 RW 三项效果，避免两个模块同时控制原生列表。
3. 将 `launcher-layout-1.0.0.cube` 复制到手环的 `/data/cube/plugin/`。
4. 退出 Cube，再从系统应用列表进入，等待导入“应用列表”。
5. 打开功能并选择所需模式。

蜂窝和 RW 模式会临时选择系统网格布局；切回原版或停用时恢复先前的系统偏好。显示效果期间原生样式按钮隐藏，避免与三个单选项争用布局。蜂窝沿用上游的 128 个应用上限，超过上限不会显示截断的应用清单。

图标依据用户提供的黑灰圆点图像处理，并按后续要求放大、居中圆点组。`assets/icon-master.png` 为主图，`assets/icon-90.png` 为实际尺寸预览，`icon.bin` 为设备资源：90×90、stride=360、BGRA，圆外 alpha 为 0。

## 构建

使用 Rust 1.85.1、Python 3.11+、当前 Cube 完整源码及精确固件输入。源码中已包含当前公共 Rust SDK；构建工具会核对它与指定 Cube 源码中的 SDK 完全一致。

```sh
rustup toolchain install 1.85.1 --profile minimal --component rustfmt
rustup target add thumbv8m.main-none-eabi --toolchain 1.85.1
python3 -m pip install -r /path/to/Cube/requirements-dev.txt
python3 tools/build.py --cube-root /path/to/Cube --firmware /path/to/vela_ap.bin --check
```

也接受开发指南指定的完整 OTA。构建前核对 AP/OTA SHA-256，并核对 45 组运行时指纹。输出 `dist/launcher-layout-1.0.0.cube` 和 `dist/build-report.json`。固件作为外部输入，不包含在源码包或功能包中。

可复现的 Cube 参考提交为 `f5751596f7c5fef6d0b051faefdfba2b68dfb292`。修改最终图稿后运行 `python3 tools/icon.py` 重新转换设备资源，再执行构建。

这是独立 Rust 工程，按 Cube 开发指南的 Rust 流程链接与打包；无需修改 Cube 主平台，也不要将本项目当成只编译 `.c` 的自动示例。

## 配置与验证

配置仅使用 `/data/cube/launcher-layout/settings/`，不读写 Chaos 的配置。两个带代次和 CRC32 的设置槽交替提交：先写临时文件、处理短写、fsync、close，再替换较旧的槽。无需 rename 覆盖现有文件，失败保留当前有效代次；损坏或中断时读取最近的有效槽。两槽都无效时使用原版模式。

`--check` 是本包独立、手动运行的验收，不接入 Cube 主平台 CI。覆盖实际生产蜂窝几何和手势、三项互斥单选、RW 全部 63 对系数及编辑态第二组表、模式切换、配置故障、启停、重启、原生对象重建和新旧模块代次交接。ARM 检查执行真实功能包 ELF，固件的 UI、VFS 和调度接口由适配器模拟。

**尚未完成目标手环真机验收。** 自动通过不代表真机的显示、触摸、转场、编辑、息屏唤醒或长期稳定性已经验证。真机需重点确认这几项，以及关闭/删除和更新后原版列表能完整恢复。

源码、接口与地址来源见 `PROVENANCE.md`，验证范围和产物身份见 `dist/build-report.json`。
