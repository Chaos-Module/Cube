# 第三方声明

Cube（魔方）的包格式、原生接口、生命周期、业务模块与本地控制协议为本项目实现。

## Chaos-Module

来源：https://github.com/WenHuaYiYang/Chaos-Module

参考提交：b2dcd6b9315552d5becce52a2181cc322f8f9a51。

许可：AGPL-3.0，完整许可文本随本仓库 LICENSE 保留。原作者与贡献者保留其版权。

crates/device/src/firmware.rs、ipc.rs、ui.rs 采用或改写该提交中 supervisor/src/ipc.rs、ui.rs、page.rs、fw_api.rs、fw_api/page.rs、gfx.rs、fs.rs、sys.rs 与相关状态定义中的固件 ABI、描述符和页面生命周期处理。

tools/module.ld、tools/elf.py 的布局处理及 installer/p67-watchface/container.py 的 p67 容器布局，参考并改写 tools/merge_sections.ld、fix_ko_layout.py、p67_pack.py。tools/assets.py 的预览编码遵循 gen_preview.py 记录的固件格式，图案与图标为本项目生成。

installer/p67-watchface/main.lua 的 Lua LVGL 对齐用法参考该提交的 installer/chaos_installer.lua；注册界面布局、日志和注册流程由本项目实现。

crates/core/src/pinyin_data.rs 保留该固定提交的离线拼音候选表；input.rs 与公共键盘参考其 keyboard.rs 的拼音分段、UTF-8 编辑及原生控件布局。表作为源码随仓库提供，原生成注释保留。

本项目没有包含该项目的商业素材、字体或固件，也没有复用其连接协议。

## Canopus

来源：https://github.com/AstralSightStudios/Canopus

参考提交：821e43a5b37d05477626cd84b44dc9f893b2e447。

许可：AGPL-3.0-only，其上游声明另有模块豁免。固件资料参考 targets/xiaomi-band-10-pro-3.101.043/ 中的目标身份、生成头及 modlib.insmod 记录，用于核对精确 AP、函数签名和入口。保留上游记录的验证边界，不据此宣称本项目真机通过。

## Rust 依赖

sha2 及其传递依赖由 Cargo.lock 固定，遵循各 crate 自身的 MIT、Apache-2.0 或相应双许可。构建产物的源码分发同时提供 Cargo.lock 和构建说明，以取得对应依赖版本。

## 开发工具

resvg_py（及其 resvg 渲染依赖）与 Pillow（HPND 等）用于把用户提供的 assets/cube.svg 渲染为资源，不进入设备代码；依赖各自保留原有许可证。使用 resvg 保留 SVG 的 evenodd 镂空、渐变和滤镜。Cube 应用图标由用户提供，与上游素材无关。

Zig、Unicorn 与 Lupa 仅用于编译或测试，不打包进设备模块。它们分别遵循自身的开源许可证。

分发本项目修改后的二进制时，应提供与之对应的完整源码、许可及构建/安装脚本。来源声明不替代对应源码。

结构迁移后，原 firmware.rs 的精确绑定位于 targets/band10pro-3.101.043/bindings.rs，设备绘制与原生注册位于 ports/band10pro/；以上许可和来源同样适用。sdk/ 及其公开接口保持原样。
