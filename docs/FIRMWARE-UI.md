# 原生控件与页面生命周期依据

目标限定为 Band 10 Pro 3.101.043，AP SHA-256 为 519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec。以下属于静态镜像核对与 ARM 测试适配器证据，不代表完整固件或真机通过。

| 入口（Thumb） | ABI 与核对点 |
|---|---|
| 0x0c54ca3d | row_create(parent, primary, secondary, trailing)，沿用原生圆角列表 |
| 0x0c4c8905 | row_update(row, extra, primary, secondary, badge, selected:u8) |
| 0x0c4c8c61 | row_trailing(row)，读取 row+0x50 的控件指针 |

在 AP 的 0x0c4c8904 函数中，0x0c4c8912 从函数栈 +0x2c 读第六参数的低字节；+0x28 为第五参数。主、副标签分别来自寄存器 r2、r3。0x0c4c8c62 的 ldr r0,[r0,#0x50] 核对 trailing getter。两处入口的 16 字节样本已加入 targets/band10pro-3.101.043/fingerprints.json 与 signatures.rs，并在构建和运行前检查。

控件类型参考 THIRD_PARTY_NOTICES.md 中固定提交的 supervisor/src/fw_api.rs，并核对 AP 0x0c4c8208 的分发表。trailing=1 为开关，3 为箭头，6 为单选。事件挂载参考该提交的 page.rs 与 page/kit/checklist.rs：开关监听右侧控件 VALUE_CHANGED=30，单选的行本体和圆点监听 CLICKED=7。

Cube 在绑定自身事件前初始化选中态，程序设置初态不会触发模块业务回调。当前自动检查保留固件入口的静态核对；功能包控件的事件传播、命中区域、字体与资源显示需在目标真机单独验收。

## 页面生命周期槽位

该 AP 的实际加载指令为：0x0ca6b0ca 从 +0x58 加载 start，0x0ca6be5e 从 +0x5c 加载 pause，0x0ca6a8c6 从 +0x60 加载 stop，0x0ca6abde 从 +0x64 加载 UI destroy。分别为 word22/23/24/25。UI destroy 的回调之后，固件才读取 root 并递归删除。

targets/band10pro-3.101.043/tests/firmware.py 从固定 AP 解码加载偏移；ARM 适配器独立按真实槽位派发，检查主平台首页、关于页的进退与恢复，以及关于页缓存的对象和翻阅位置。暂停、停止与对象销毁分别处理，只作废匹配描述符和 root 的实例。

## 键盘使用的正式入口

- object_create：0x0c5881e1，thunk 目标 0x1c028bb5。
- clear/add flags：0x0c5891b1 / 0x0c588961，目标 0x1c028c85 / 0x1c028bd9。
- local_style：0x0cac0bb1，目标为启动后复制的 SRAM 执行地址 0x002bd925；不能把文件副本简单加 flash 基址。
- scroll_dir：0x0c5884c9，目标 0x1c02cbe9；3 为横向、12 为纵向。
- label_create / label_text：0x0c588f31 / 0x0c589491，字体样式采用系统 0x2010ce5c；样式入口为 0x0c4bf899。

键盘文字的 CENTER=9（不是 0 或 8），TOP_LEFT=1。参数和入口参考固定上游提交的 fw_api/gfx.rs、fw_api/align.rs、keyboard.rs 与 verify_keyboard_abi.py；thunk 槽值在本 AP 中独立复核，样本加入目标清单。以上仍为静态与模拟接口证据，不能代替真机的字体、触摸和动画验收。

## 缓存参数与栈顶归属

0x0ca6a92c 的 ldr r2,[r3,#0x54] 为 word21 foreground-data，0x0ca6a934～0x0ca6a938 将页面描述符与 activity data 放到 r0/r1 后调用；该路径位于 resume 之前。Cube 注册此回调，以每次请求唯一且非零的 token 查找固定 owner/逻辑页；中间父页恢复不会消耗目标数据，接收 token 前不显示过期缓存内容。

0x0ca6cf4c 为 activitymanager_get_top_page_root，使用管理器 0x2013ede4，取 idx1-1 对应描述符，再从 +0x30 读取 root。调用前检查页数/索引，避免无前台时触发固件日志。渲染前、恢复时和列表交互时核对栈顶，迟到的其它实例回调不能选错当前界面。

on_create 在 0x0ca6af62 从共享单元加载第三参数，其 literal 0x0ca6b028 指向 0x2013edfc；foreground-data 在 0x0ca6a936 加载第二参数，其 literal 0x0ca6a984 也指向 0x2013edfc。firmware_check 独立核对这两个指针。此参数只表示共享请求上下文；父页返回或 root 重建不能假设它保存着父页 token。

Cube 按原生栈层保留功能及逻辑页路由，匹配当前请求 token 后才更新该层；对象销毁只释放实例缓存。返回重建从已保留的层恢复，离开分支时清理下层。未绑定或过期实例不参与功能渲染，排队请求还需核对发起实例仍在原生栈顶。

当前 ARM 回归仅运行主平台首页与关于页，不加载功能模块。多级功能路由、跨功能返回及缓存参数交错需要随独立功能包单独验收。

## 原生输入框与文字布局

| Thumb 入口 | 原生目标 / 作用 |
|---|---|
| 0x0cac0a39 | 0x1c077991，textarea_create(parent) |
| 0x0cac0e79 | 0x1c0780ad，textarea_set_text(object,text) |
| 0x0cac1121 | 0x1c077a15，textarea_set_cursor_pos(object,character_index) |
| 0x1c078419 | get_cursor_pos(object)，读取 +0x54 |
| 0x0c588bf9 | label long mode，0 自动换行，3 循环跑马灯，4 裁剪 |
| 0x0c5880e9 | height(object,value)，厂商内容高度 0x200007d1 |
| 0x0c588091 | update_layout(object) |
| 0x0c588769 | get_coords(object,int32_t[4]) |
| 0x0c4c88f9 | 原生 row 重新协调文字盒与尾部控件 |

原生工厂 0x1c077990 将 class=0x2cce6d70 交给 class_create_obj，再初始化实例；class 的 constructor=0x1c077b85、destructor=0x1c0775c1、event=0x1c078569。constructor 清零 one_line，创建 +0x34 label，设置 100% 宽度及 cursor.click_pos，并调用 cursor setter。setter 在 +0x54 保存字符索引后，通过原生字形位置、布局和滚动使光标可见；getter 的 0x1c07841a 是 ldr r0,[r0,#0x54]。set_text 在 0x1c078176 调 label_set_text，然后将光标设到 LAST；不能误用 0x1c077c80 的 add_text。

这些 runtime 函数来自启动时从 flash 0x0c10d440 开始复制到 0x1c000000 执行别名的代码；getter 调用 runtime，不能直接调用其 flash 数据副本。正式 XIP thunks、函数源代码前缀与关键偏移都加入目标样本；firmware_check 独立检查 thunks 与 getter 指令。函数语义同时对照 LVGL v9.2.2 的 src/widgets/textarea/lv_textarea.c，未将该外部源码打入产物。

原生 row updater 在 0x0c4c894a 读取 +0x3c primary；+0x38 为原生文字盒。WRAP 调 long_mode=0 并使用内容高度；MARQUEE 调 mode=3，固定主标签高 48，再调用原生布局限制可用宽度。无卡片文字使用固定 304 宽的原生 wrap label，关闭可点击标志并设白色。版本号使用独立灰色 label，居于图标正下方，只显示 manifest.version。LV_STYLE_TEXT_ALIGN=94 的居中值为 2，1 为左对齐；图标与版本号共用自适应高度的透明头部容器，先执行 layout，再让首行选项对齐整个头部下方，避免内容高度未解析时发生遮挡。

输入框的 LV_PART_CURSOR=0x60000 使用透明背景（prop29=0）、白色 2 像素左边框（prop48=2、49=0xffffff、50=255、52=4），保留闪烁而不绘制选中块。属性与边框方向对照 LVGL v9.2.2 的 lv_style.h、lv_textarea.c；不新增固件入口。键盘不显示空闲说明，状态标签保持裁剪模式；数字键区使用 scroll_dir=3，三行按键均落在 156 像素视口高度内，附加列向右展开。

固件检查静态核对 cursor getter 的读取偏移；当前 ARM 回归不执行功能包键盘会话。原生字形、光标闪烁、点选命中、滚动边界和跑马灯动画必须在 .043 真机验收。

## 厂商内容高度与关于页

内容自适应使用经精确 AP 验证的 0x200007d1。0x20000001 在该固件中表示 1%，不能用作内容高度。厂商 LVGL 的编码需以实际镜像为准。

本 AP 的 label 工厂 thunk 0x0c588f30 指向 0x1c06e27d；runtime 0x1c06e294 的 literal 指向 class=0x2cce6880。映射回 AP 后，0x0cce6898 / 0x0cce689c 的默认宽高均为 0x200007d1，即厂商采用的 SPEC(2001)。固件检查独立验证该指针和两个默认值；运行前指纹覆盖默认值。设备代码统一使用 firmware::SIZE_CONTENT。

ARM 适配器从实际 AP 的 class 读取内容高度编码，按百分比解析 0x20000001，避免再次复制实现的错误假设。布局回归使用两组字体度量，覆盖关于页纯文字区块顺序、居中和内容容器增长；功能包的图标、长版本与列表布局由独立功能包验收。

关于页不调用 row_create，只创建图片和居中标签，顺序为图标、Cube、版本、developers 与许可。名称与区块集中在 about.rs 的 NAME、SECTIONS，按实际文字高度接续布局；版本跟随 Cargo 版本，许可跟随 Cargo license。

## 首帧准备时机

精确 AP 的 page_goto 路径在 0x0ca6c3f0 先调用 0x0ca6bf8c 准备目标活动，0x0ca6c408 才调用 0x0ca6b658 处理切换；foreground-data 的 +0x54 调用位于 0x0ca6a938，resume 的 +0x50 调用位于 0x0ca6a96a。Cube 在创建新 root 或已确认路由的缓存目标时准备内容，不再等待后续 100 ms 定时器补建目标页。内容和标题采用固件原本的 root 作为父对象。

on_create 路径在 0x0ca6af64 从描述符 +0x30 读取 root 到 r1，0x0ca6af66 加载 +0x4c 回调，0x0ca6af68 调用。因此回调中 root 已写入描述符，允许按 desc/root 检查并创建目标树；不需要等待后续 resume 才具备存活身份。

普通刷新及扫描避开恢复后的 20×16 ms 窗口。ARM 适配器记录创建/参数回调结束时的目标列表，并在模拟窗口内捕获控件修改和文件系统操作；它检查调用时机，不能证明真实绘制耗时、系统设置下的动画时长或物理显示帧率。

## Lua 注册表盘接口

精确 AP 的 Lua 方法表在文件偏移 0xd00d20 保存 `scroll_to` 的键指针 0x2ccba488 和函数 0x0caab2e9；0xd00d78 保存 `scroll_by_bounded` 的键指针 0x2ccba51c 和函数 0x0caab02d；0xd01098 保存 `set_src` 的键指针 0x2ccba7c4 和函数 0x0caa96a1。firmware_check 独立核对这些表项及原生滚动 thunk。

此固件的 `scroll_to` 表包装器将 x、y 分支均转入 0x0cac0948，即水平入口 0x1c02dfed，不能用 y 字段实现纵向跟随。日志使用 `scroll_by_bounded(0,-32767,false)`：包装器按位置读取 dx、dy 和 anim，经 0x0cac0460 调用 0x1c02d861。原生函数在 0x1c02d87e 先调用 update_layout，再按内容边界限制位移，保留用户的正常手势滚动。ARM 回归执行两个真实 Lua 包装器并捕获最终原生调用参数。

LVGL 基础容器默认可点击。注册表盘的根容器、版本装饰、图标和文字明确清除 CLICKABLE；只有两个按钮和日志视口响应局部触摸，并与根容器一同启用 EVENT_BUBBLE、GESTURE_BUBBLE，使长按和手势继续传递给系统表盘宿主。根容器没有触摸回调。

Image.set_src 接收随表盘打包的资源路径。模拟和 ARM 参数检查不能代替真机的字体、图片解码、日志滚动及系统长按换表盘验收。
