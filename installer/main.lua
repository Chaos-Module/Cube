-- SPDX-License-Identifier: AGPL-3.0-only
-- The watchface deploys the platform and requests native app registration.
local lvgl=require("lvgl")
local BASE="/data/cube"
local DEVICE="/dev/cube"
local BUILD_VERSION=0x00010000
local VERSION=string.format("v%d.%d.%d",math.floor(BUILD_VERSION/65536),math.floor(BUILD_VERSION/256)%256,BUILD_VERSION%256)
local THEME={black=0x000000,white=0xffffff,muted=0xa0a0a0,border=0x282828,purple=0x9050e9,amber=0xf6c453,mint=0x50d6a4,coral=0xf16b7e}
local STATES={
  idle={bg=THEME.purple,fg=THEME.white,text="注册应用",hint="点击按钮开始注册"},
  running={bg=THEME.amber,fg=THEME.black,text="正在注册…",hint="请稍候，正在连接系统"},
  success={bg=THEME.mint,fg=0x071e15,text="检查状态",hint="从应用列表打开 Cube"},
  error={bg=THEME.coral,fg=0x260910,text="重试注册",hint="注册失败，请查看日志"},
}
local function le32(n)
  return string.char(n%256,math.floor(n/256)%256,math.floor(n/65536)%256,math.floor(n/16777216)%256)
end
local function bubble_gestures(object)
  object:add_flag(lvgl.FLAG.EVENT_BUBBLE)
  object:add_flag(lvgl.FLAG.GESTURE_BUBBLE)
end
local root=lvgl.Object(nil,{w=336,h=480,bg_color=THEME.black,bg_opa=lvgl.OPA(100),border_width=0,pad_all=0})
root:clear_flag(lvgl.FLAG.SCROLLABLE)
root:clear_flag(lvgl.FLAG.CLICKABLE)
bubble_gestures(root)
local function label(parent,text,size,x,y,color)
  local object=lvgl.Label(parent,{text=text,text_color=color or THEME.white,text_font=lvgl.Font("MiSans-Regular",size),align={type=lvgl.ALIGN.CENTER,x_ofs=x,y_ofs=y}})
  object:clear_flag(lvgl.FLAG.CLICKABLE)
  object:clear_flag(lvgl.FLAG.SCROLLABLE)
  return object
end
local logo=lvgl.Image(root,{align={type=lvgl.ALIGN.CENTER,x_ofs=0,y_ofs=-180}})
logo:clear_flag(lvgl.FLAG.CLICKABLE)
logo:clear_flag(lvgl.FLAG.SCROLLABLE)
logo:set_src(SCRIPT_PATH.."logo.bin")
label(root,"Cube",28,0,-126)
local badge=lvgl.Object(root,{w=88,h=26,bg_color=THEME.black,bg_opa=lvgl.OPA(100),border_width=1,border_color=THEME.border,radius=13,pad_all=0,align={type=lvgl.ALIGN.CENTER,x_ofs=0,y_ofs=-91}})
badge:clear_flag(lvgl.FLAG.SCROLLABLE)
badge:clear_flag(lvgl.FLAG.CLICKABLE)
label(badge,VERSION,16,0,0,0xd4d4d4)
label(root,"10 Pro · 固件 3.101.043",16,0,-56,THEME.muted)
label(root,"注册日志",16,-96,-22,THEME.muted)
local clear_button=lvgl.Object(root,{w=64,h=40,bg_color=THEME.black,bg_opa=lvgl.OPA(100),border_width=1,border_color=THEME.border,radius=12,pad_all=0,align={type=lvgl.ALIGN.CENTER,x_ofs=112,y_ofs=-22}})
clear_button:clear_flag(lvgl.FLAG.SCROLLABLE)
clear_button:add_flag(lvgl.FLAG.CLICKABLE)
bubble_gestures(clear_button)
label(clear_button,"清空",14,0,0,0xc4c4c4)
local log_box=lvgl.Object(root,{w=288,h=120,bg_color=THEME.black,bg_opa=lvgl.OPA(100),border_width=1,border_color=THEME.border,radius=16,pad_all=12,align={type=lvgl.ALIGN.CENTER,x_ofs=0,y_ofs=62}})
log_box:add_flag(lvgl.FLAG.CLICKABLE)
log_box:add_flag(lvgl.FLAG.SCROLLABLE)
bubble_gestures(log_box)
local log_label=lvgl.Label(log_box,{w=260,text="",text_color=THEME.white,text_font=lvgl.Font("MiSans-Regular",16),text_line_space=5,align={type=lvgl.ALIGN.TOP_LEFT,x_ofs=0,y_ofs=0}})
log_label:clear_flag(lvgl.FLAG.CLICKABLE)
log_label:clear_flag(lvgl.FLAG.SCROLLABLE)
local button=lvgl.Object(root,{w=264,h=56,bg_color=THEME.purple,bg_opa=lvgl.OPA(100),border_width=0,radius=20,pad_all=0,align={type=lvgl.ALIGN.CENTER,x_ofs=0,y_ofs=164}})
button:clear_flag(lvgl.FLAG.SCROLLABLE)
button:add_flag(lvgl.FLAG.CLICKABLE)
bubble_gestures(button)
local button_label=label(button,"注册应用",22,0,0)
local status=label(root,STATES.idle.hint,14,0,210,THEME.muted)
local lines={}
local sequence=0
local function log(message)
  sequence=sequence+1
  lines[#lines+1]=string.format("%02d  %s",sequence,message)
  if #lines>32 then table.remove(lines,1) end
  log_label:set{text=table.concat(lines,"\n")}
  -- The bounded dx/dy binding updates layout and clamps to the real bottom.
  -- .043 scroll_to misroutes its y field to the horizontal native entry.
  log_box:scroll_by_bounded(0,-32767,false)
end
local function state(name)
  local style=STATES[name]
  button:set{bg_color=style.bg}
  button_label:set{text=style.text,text_color=style.fg}
  status:set{text=style.hint}
end
local running=false
local timer
local stage=0
clear_button:onClicked(function()
  lines={};sequence=0
  log(running and "正在注册，请稍候" or "日志已清空")
end)
local function exists(path)local f=io.open(path,"rb");if not f then return false end;f:close();return true end
local function exec(command)local ok,a=pcall(os.execute,command);return ok and (a==true or a==0) end
local function copy(src,dst)
  local part,bak=dst..".part",dst..".bak"
  if not exists(dst) and exists(bak) then assert(os.rename(bak,dst),"无法恢复已有文件") end
  local input=assert(io.open(src,"rb"),"资源无法读取")
  local output=io.open(part,"wb")
  if not output then input:close();error("目标目录不可写",0) end
  local ok,err=pcall(function()
    while true do
      local bytes,readerr=input:read(4096)
      if not bytes then assert(not readerr,"资源读取失败");break end
      if #bytes==0 then break end
      assert(output:write(bytes),"写入失败")
    end
    if output.flush then assert(output:flush(),"刷新文件失败") end
  end)
  input:close();local closed=output:close()
  if not ok or not closed then os.remove(part);error(err or "关闭文件失败",0) end
  local previous=exists(dst)
  if previous then
    if exists(bak) then assert(os.remove(bak),"无法清理备份") end
    assert(os.rename(dst,bak),"无法备份已有文件")
  end
  if not os.rename(part,dst) then
    if previous then os.rename(bak,dst) end
    error("部署失败，原文件已保留",0)
  end
  if previous then os.remove(bak) end
end
local function read_status()
  local f=io.open(DEVICE,"rb");if not f then return nil end
  local bytes=f:read(36);f:close();return bytes
end
local function check_status(bytes)
  assert(bytes and #bytes>=32 and bytes:sub(1,4)=="CBS1","固件不匹配或模块未就绪")
  assert(#bytes==36 and bytes:sub(33,36)==le32(BUILD_VERSION),"Cube 构建版本不匹配，请重启后重新注入")
  return bytes:byte(9)==1
end
local function complete(message)
  log(message)
  state("success")
  running=false
  timer:pause()
end
local function tick(t)
  local ok,err=pcall(function()
    stage=stage+1
    if stage==1 then
      local existing=read_status()
      if existing then
        if check_status(existing) then complete("Cube 已在应用列表");return end
        log("主程序已就绪")
        stage=4
      else
        assert(not exists("/dev/native_platform"),"检测到冲突的驻留模块，请重启后再注入 Cube")
        exec("mkdir "..BASE)
        log("开始部署主程序")
      end
    elseif stage==2 then
      copy(SCRIPT_PATH.."platform.bin",BASE.."/platform.ko")
      log("主程序文件已就绪")
    elseif stage==3 then
      copy(SCRIPT_PATH.."icon.bin",BASE.."/icon.bin")
      log("图标资源已就绪")
    elseif stage==4 then
      assert(exec("insmod "..BASE.."/platform.ko cube"),"模块加载失败")
      log("主程序加载完成")
    elseif stage==5 then
      if check_status(read_status()) then complete("Cube 已在应用列表");return end
      local f=assert(io.open(DEVICE,"wb"),"无法连接注册服务")
      local written=f:write("CBH1"..le32(1)..le32(0)..le32(0));f:close()
      assert(written,"注册请求失败")
      log("已提交注册请求")
    elseif stage>=6 then
      if check_status(read_status()) then complete("注册成功");return end
      if stage==6 then log("等待系统完成注册") end
      if stage>=28 then error("注册超时，请重启后重试",0) end
    end
  end)
  if not ok then
    local message=tostring(err):gsub("^.-:%d+:%s*","")
    log("失败："..message)
    state("error")
    running=false
    t:pause()
  end
end
button:onClicked(function()
  if running then return end
  running=true;stage=0
  state("running")
  log("开始检查状态")
  if not timer then timer=lvgl.Timer{period=200,repeat_count=-1,paused=true,cb=tick} end
  timer:resume()
end)
state("idle")
log("等待开始注册")
