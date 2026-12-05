import struct
import tomllib
import unittest
import os
import sys
from pathlib import Path
from lupa import LuaRuntime

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from buildlib.targets import load_target  # noqa: E402

TARGET = load_target(os.environ.get("CUBE_TEST_TARGET"))
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]["version"]
MAJOR, MINOR, PATCH = map(int, VERSION.split("."))
BUILD_VERSION = (MAJOR << 16) | (MINOR << 8) | PATCH
MOCK = r"""
SCRIPT_PATH="/assets/"
local clicked
local last_timer
local loaded=false
local registered=false
local module_loads=0
local last_frame
local conflicting_module_running=false
local missing_build_version=false
local dirs={["/data"]=true}
local fail_commit=false
local status_label
local log_label
local log_box
local main_button
local button_label
local clear_button
ui_objects={}
local files={["/assets/platform.bin"]="native-code",["/assets/icon.bin"]="native-icon"}
local function object(kind,parent,properties)
  local result=properties or {}
  result.kind=kind;result.parent=parent;result.id=#ui_objects+1
  result.cleared={};result.added={}
  -- Native base objects start clickable and scrollable, including full roots.
  result.flags={[2]=kind=="Object",[16]=kind=="Object"}
  result.scroll_y=0;result.scroll_x=0;ui_objects[#ui_objects+1]=result
  function result:clear_flag(flag)self.cleared[flag]=true;self.flags[flag]=false end
  function result:add_flag(flag)self.added[flag]=true;self.flags[flag]=true end
  function result:set(properties) for k,v in pairs(properties)do self[k]=v end end
  function result:onClicked(f)self.clicked=f end
  function result:set_src(src)self.src=src end
  function result:scroll_limit()
    local height=0
    for _,child in ipairs(ui_objects)do
      if child.parent==self and child.kind=="Label"then
        local line_height=child.text_font.size+(child.text_line_space or 0)+3
        local count=0
        for line in (child.text.."\n"):gmatch("(.-)\n")do
          local width=0
          for _,code in utf8.codes(line)do width=width+child.text_font.size*(code<128 and 0.6 or 1)end
          count=count+math.max(1,math.ceil(width/child.w))
        end
        height=math.max(height,count*line_height)
      end
    end
    return math.max(0,height+2*(self.pad_all or 0)-(self.h or 0))
  end
  function result:scroll_to(position)
    assert(type(position)=="table" and type(position.y)=="number" and position.anim==false)
    -- .043 routes both x and y fields through its horizontal native entry.
    -- Do not turn a requested Y value into a successful Y movement in the mock.
    self.scroll_calls=(self.scroll_calls or 0)+1
    self.scroll={x=self.scroll_x,y=self.scroll_y,anim=false}
  end
  function result:scroll_by_bounded(dx,dy,anim)
    assert(type(dx)=="number" and type(dy)=="number" and type(anim)=="boolean")
    self.scroll_y=math.max(0,math.min(self:scroll_limit(),self.scroll_y-dy))
    self.scroll_calls=(self.scroll_calls or 0)+1
    self.scroll={x=self.scroll_x,y=self.scroll_y,anim=anim}
  end
  return result
end
local lvgl={FLAG={SCROLLABLE=16,CLICKABLE=2,EVENT_BUBBLE=16384,GESTURE_BUBBLE=32768},ALIGN={CENTER=1,TOP_LEFT=2}}
function lvgl.OPA(x)return x end
function lvgl.Font(name,size)return {name=name,size=size} end
function lvgl.Object(parent,props)return object("Object",parent,props)end
function lvgl.Image(parent,props)return object("Image",parent,props)end
function lvgl.Label(parent,props)
  local obj=object("Label",parent,props)
  if props.text=="点击按钮开始注册"then status_label=obj end
  if props.text==""then log_label=obj;log_box=parent end
  if props.text=="注册应用"then main_button=parent;button_label=obj end
  if props.text=="清空"then clear_button=parent end
  return obj
end
clicked=function()main_button.clicked()end
function lvgl.Timer(props)
  local t=props;function t:pause()self.paused=true end;function t:resume()self.paused=false end
  last_timer=t;return t
end
package.preload.lvgl=function()return lvgl end
os.execute=function(command)
  if command:match("^mkdir ")then
    local path=command:sub(7)
    if path:sub(1,1)=="-"or dirs[path]then return 1 end
    dirs[path]=true;return 0
  end
  if command:match("^insmod ")then loaded=true;module_loads=module_loads+1 end
  return 0
end
os.rename=function(a,b)if fail_commit and a=="/data/cube/platform.ko.part"then return nil end;if not files[a]or files[b]then return nil end;files[b]=files[a];files[a]=nil;return true end
os.remove=function(a)if files[a]then files[a]=nil;return true end;return nil end
local function status()
  local bytes="CBS1"..string.char(1,0,0,0)..string.char(registered and 1 or 0,0,0,0)..string.rep("\0",20)
  if missing_build_version then return bytes end
  return bytes..mock_build_version
end
io.open=function(path,mode)
  if path=="/dev/native_platform"then
    if conflicting_module_running then return {close=function()return true end}end
    return nil
  end
  if path=="/dev/cube"and not loaded then return nil end
  if mode=="rb"and path~="/dev/cube"and not files[path]then return nil end
  local position=1
  if mode=="wb"then
    if not dirs[path:match("^(.*)/[^/]+$")]and path~="/dev/cube"then return nil end
    files[path]=""
  end
  local f={}
  function f:read(n)
    local source=path=="/dev/cube"and status()or files[path]
    if position>#source then return nil end
    local result=source:sub(position,position+n-1);position=position+#result;return result
  end
  function f:write(data)
    if path=="/dev/cube"then last_frame=data;registered=true
    else files[path]=(files[path]or "")..data end
    return self
  end
  function f:flush()return true end
  function f:close()return true end
  return f
end
function drive_installer()
  assert(module_loads==0,"installer must wait for a button")
  clicked()
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(registered and module_loads==1)
  assert(status_label.text=="从应用列表打开 Cube","first injection must report success")
  assert(log_label.text:find("注册成功",1,true))
  assert(last_timer.paused,"successful injection must stop polling")
  assert(last_frame=="CBH1"..string.char(1,0,0,0)..string.rep("\0",8))
  assert(files["/data/cube/platform.ko"]=="native-code")
  assert(files["/data/cube/icon.bin"]=="native-icon")
  assert(not files["/data/cube/platform.ko.part"])
  clicked()
  for i=1,4 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(module_loads==1,"repeat injection must not load another module")
  assert(status_label.text=="从应用列表打开 Cube","repeat injection must report success")
  assert(log_label.text:find("Cube 已在应用列表",1,true))
  assert(last_timer.paused,"repeat injection must stop polling")
end
function drive_after_reboot()
  drive_installer()
  files["/data/cube/config.keep"]="user-config"
  loaded=false;registered=false
  clicked()
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(registered and module_loads==2,"existing directory/files must allow reboot injection")
  assert(files["/data/cube/config.keep"]=="user-config")
  assert(files["/data/cube/platform.ko"]=="native-code")
  assert(not files["/data/cube/platform.ko.bak"])
  assert(status_label.text=="从应用列表打开 Cube","reboot injection must report success")
  assert(last_timer.paused,"reboot injection must stop polling")
end
function drive_loaded_cube_registration()
  loaded=true
  clicked()
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(registered,"an already loaded compatible module must be registered")
  assert(module_loads==0,"an already loaded module must not be loaded again")
  assert(last_frame=="CBH1"..string.char(1,0,0,0)..string.rep("\0",8))
  assert(not files["/data/cube/platform.ko"],"do not redeploy a running module")
  assert(status_label.text=="从应用列表打开 Cube","registration must report success")
  assert(last_timer.paused,"successful registration must stop polling")
end
function drive_failed_commit()
  dirs["/data/cube"]=true
  files["/data/cube/platform.ko"]="old-platform"
  fail_commit=true
  clicked()
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(module_loads==0)
  assert(files["/data/cube/platform.ko"]=="old-platform","restore the previous file after commit failure")
end
function drive_conflicting_module()
  conflicting_module_running=true
  clicked()
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(module_loads==0,"conflicting callbacks must not coexist with Cube")
  assert(not files["/data/cube/platform.ko"],"do not replace a conflicting running module")
  assert(log_label.text:find("请重启后再注入 Cube",1,true))
end
function drive_mismatched_build(missing_version)
  loaded=true;registered=true;missing_build_version=missing_version
  clicked()
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(module_loads==0)
  assert(not files["/data/cube/platform.ko"])
  assert(last_frame==nil,"do not send an injection request to an incompatible module")
  assert(log_label.text:find("请重启后重新注入",1,true))
  assert(last_timer.paused,"incompatible modules must stop polling")
end
function drive_busy_and_log_view()
  local idle_color=main_button.bg_color
  clicked()
  assert(main_button.bg_color~=idle_color and button_label.text=="正在注册…")
  local first=log_label.text
  clicked()
  assert(log_label.text==first and module_loads==0,"busy taps must not restart registration")
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(registered and button_label.text=="检查状态")
  assert(log_label.text:find("主程序文件已就绪",1,true))
  assert(log_label.text:find("图标资源已就绪",1,true))
  assert(log_label.text:find("注册成功",1,true))
  assert(log_box.scroll_calls>=6 and log_box:scroll_limit()>0)
  assert(log_box.scroll_y==log_box:scroll_limit(),"the last log line must actually be visible")
  log_box:scroll_by_bounded(0,40,false)
  assert(log_box.scroll_y<log_box:scroll_limit(),"the user must still be able to read earlier lines")
  clicked();last_timer.cb(last_timer)
  assert(log_box.scroll_y==log_box:scroll_limit(),"new messages must follow the bottom again")
  assert(not log_box.cleared[lvgl.FLAG.SCROLLABLE],"the log viewport must allow finger scrolling")
  assert(log_label.w<=log_box.w-2*log_box.pad_all,"wrapped logs must stay inside the viewport")
end
function drive_touch_regions()
  local root=ui_objects[1]
  assert(not root.flags[lvgl.FLAG.CLICKABLE] and not root.clicked,"the full root must not capture touches")
  local allowed={[main_button]=true,[clear_button]=true,[log_box]=true}
  local count=0
  for _,obj in ipairs(ui_objects)do
    if obj.flags[lvgl.FLAG.CLICKABLE]then
      assert(allowed[obj],"decorations must not become touch targets")
      assert(obj.w<336 and obj.h<480,"touch targets must remain local")
      assert(obj.flags[lvgl.FLAG.EVENT_BUBBLE] and obj.flags[lvgl.FLAG.GESTURE_BUBBLE],"long presses and gestures must propagate to the host")
      count=count+1
    end
  end
  assert(count==3 and log_box.flags[lvgl.FLAG.SCROLLABLE])
  assert(root.flags[lvgl.FLAG.EVENT_BUBBLE] and root.flags[lvgl.FLAG.GESTURE_BUBBLE])
end
function drive_bounded_logs_and_clear()
  drive_installer()
  for i=1,40 do
    clicked()
    last_timer.cb(last_timer)
  end
  local count=1
  for _ in log_label.text:gmatch("\n")do count=count+1 end
  assert(count==32 and log_label.text:find("Cube 已在应用列表",1,true))
  local loads=module_loads
  clear_button.clicked()
  assert(log_label.text=="01  日志已清空")
  assert(registered and module_loads==loads and button_label.text=="检查状态")
end
function drive_retry_after_failure()
  drive_failed_commit()
  assert(button_label.text=="重试注册")
  assert(log_label.text:find("部署失败，原文件已保留",1,true))
  assert(not log_label.text:find("[string",1,true),"logs must show user errors without Lua source prefixes")
  local failed_color=main_button.bg_color
  fail_commit=false
  clicked()
  assert(main_button.bg_color~=failed_color and button_label.text=="正在注册…")
  for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  assert(registered and button_label.text=="检查状态")
end
function preview_state(name)
  if name=="running"then clicked();last_timer.cb(last_timer);last_timer.cb(last_timer)
  elseif name=="success"then
    clicked()
    for i=1,8 do if not last_timer.paused then last_timer.cb(last_timer)end end
  elseif name=="error"then drive_failed_commit()end
end
"""


class Installer(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime()
        # Model the Rust module's Cargo version independently of the Lua installer.
        self.lua.globals().mock_build_version = struct.pack("<I", BUILD_VERSION)
        self.lua.execute(MOCK)
        self.lua.execute(TARGET.path(TARGET.data["installer"]["script"]).read_text())

    def test_button_deploys_and_repeat_injection_reports_success(self):
        self.lua.globals().drive_installer()

    def test_reboot_reinjection_with_existing_directory_and_files(self):
        self.lua.globals().drive_after_reboot()

    def test_loaded_compatible_module_is_registered_without_redeployment(self):
        self.lua.globals().drive_loaded_cube_registration()

    def test_failed_commit_restores_the_existing_module(self):
        self.lua.globals().drive_failed_commit()

    def test_conflicting_module_requires_restart_before_deploy(self):
        self.lua.globals().drive_conflicting_module()

    def test_missing_build_version_requires_restart_before_deploy(self):
        self.lua.globals().drive_mismatched_build(True)

    def test_running_different_build_requires_restart_before_deploy(self):
        # Keep the full 36-byte status frame valid; only the build version differs.
        self.lua.globals().mock_build_version = struct.pack("<I", BUILD_VERSION - 1)
        self.lua.globals().drive_mismatched_build(False)

    def test_busy_taps_and_scrollable_registration_log(self):
        self.lua.globals().drive_busy_and_log_view()

    def test_only_controls_and_log_capture_touches_and_bubble_to_the_host(self):
        self.lua.globals().drive_touch_regions()

    def test_log_history_is_bounded_and_clear_preserves_registration(self):
        self.lua.globals().drive_bounded_logs_and_clear()

    def test_failed_registration_can_retry_and_reports_clean_errors(self):
        self.lua.globals().drive_retry_after_failure()


if __name__ == "__main__":
    unittest.main()
