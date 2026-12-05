// SPDX-License-Identifier: AGPL-3.0-only
// Exact Band 10 Pro 3.101.043 bindings, retained from the original firmware port.
pub const SIZE_CONTENT: i32 = 0x200007d1;
pub const FONT_STYLE: u32 = 0x2010ce5c;
pub const SCREEN_WIDTH: i32 = 336;
pub const CONTENT_HEIGHT: i32 = 424;
pub const TEXT_WIDTH: i32 = 304;
pub const PAGE_MANAGER: u32 = 0x2013ede4;
pub const PAGE_KEY_OFFSET: u32 = 0x14;
pub const PAGE_ROOT_OFFSET: u32 = 0x30;
pub const ROW_PRIMARY_OFFSET: u32 = 0x3c;
pub const ROW_TEXT_OFFSET: u32 = 0x38;
pub const APP_ID: u32 = 205;
macro_rules! call {
    ($name:ident,$addr:expr,($($arg:ident:$ty:ty),*)->$ret:ty)=>{
        pub unsafe fn $name($($arg:$ty),*)->$ret {
            let f:unsafe extern "C" fn($($ty),*)->$ret=core::mem::transmute($addr as usize);
            f($($arg),*)
        }
    }
}
call!(register_driver,0x0c1aff61,(path:*const u8,ops:*const u32,mode:u32,priv_:u32)->i32);
call!(app_lookup,0x0ca69935,(id:u32)->u32);
call!(app_install,0x0ca6a30d,(meta:*const u32,pages:*const u32,count:u32)->i32);
call!(launcher_add,0x0c513a45,(id:u32)->u32);
call!(timer_create,0x0c587ed1,(cb:u32,period:u32,data:u32)->u32);
call!(page_goto,0x0ca6c359,(key:u32,data:u32,extra:u32,cb:u32)->i32);
call!(page_back,0x0ca76fb5,()->i32);
call!(content_create,0x0ca67245,(root:u32)->u32);
call!(content_pad,0x0c5893c1,(content:u32,pad:u32,flags:u32)->u32);
call!(title_create,0x0c4ca6c5,(root:u32,title:*const u8,mode:u32,cb:u32,data:u32)->u32);
call!(row_create,0x0c54ca3d,(parent:u32,title:*const u8,subtitle:*const u8,trailing:u32)->u32);
call!(row_update,0x0c4c8905,(row:u32,extra:*const u8,title:*const u8,subtitle:*const u8,badge:u32,selected:u8)->i32);
call!(row_trailing,0x0c4c8c61,(row:u32)->u32);
call!(align,0x0c589189,(obj:u32,alignment:u32,x:i32,y:i32)->u32);
call!(align_to,0x0c588ef1,(obj:u32,base:u32,alignment:u32,x:i32,y:i32)->u32);
call!(size,0x0c588629,(obj:u32,width:i32,height:i32)->u32);
call!(add_event,0x0c5883f1,(obj:u32,cb:u32,event:u32,data:u32)->u32);
call!(event_code,0x0c588211,(event:u32)->u32);
call!(event_data,0x0c588311,(event:u32)->u32);
call!(delete,0x0c588de9,(obj:u32)->());
call!(image_create,0x0c588d59,(parent:u32,options:u32)->u32);
call!(image_source,0x0c587fa1,(image:u32,path:*const u8)->());
call!(object_create,0x0c5881e1,(parent:u32,options:u32)->u32);
call!(label_create,0x0c588f31,(parent:u32)->u32);
call!(label_text,0x0c589491,(label:u32,text:*const u8)->u32);
call!(style_apply,0x0c4bf899,(object:u32,style:u32,part:u32,state:u32)->i32);
call!(local_style,0x0cac0bb1,(object:u32,prop:u32,value:u32,selector:u32)->());
call!(scroll_dir,0x0c5884c9,(object:u32,direction:u32)->());
call!(clear_flag,0x0c5891b1,(object:u32,flag:u32)->u32);
call!(add_flag,0x0c588961,(object:u32,flag:u32)->u32);
call!(background,0x0c588cb9,(object:u32,rgb:u32,selector:u32)->u32);
// Native LVGL text area, exact .043 class/cursor ABI; see FIRMWARE-UI.md.
call!(textarea_create,0x0cac0a39,(parent:u32)->u32);
call!(textarea_text,0x0cac0e79,(object:u32,text:*const u8)->());
call!(textarea_cursor,0x0cac1121,(object:u32,position:i32)->());
call!(textarea_position,0x1c078419,(object:u32)->u32);
call!(label_long,0x0c588bf9,(object:u32,mode:u32)->());
call!(height,0x0c5880e9,(object:u32,value:i32)->());
call!(layout,0x0c588091,(object:u32)->());
call!(coords,0x0c588769,(object:u32,area:*mut i32)->());
call!(row_layout,0x0c4c88f9,(object:u32)->());
call!(open,0x0c1d0a29,(path:*const u8,flags:u32,mode:u32)->i32);
call!(close,0x0c1b9e49,(fd:i32)->i32);
call!(read,0x0c1d129d,(fd:i32,buffer:*mut u8,len:u32)->i32);
call!(write,0x0c1d2641,(fd:i32,buffer:*const u8,len:u32)->i32);
call!(seek,0x0c1d0525,(fd:i32,offset:i64,whence:u32)->i64);
call!(fsync,0x0c1d2a7d,(fd:i32)->i32);
call!(mkdir,0x0c1d05e9,(path:*const u8,mode:u32)->i32);
call!(rename,0x0c1d12e9,(from:*const u8,to:*const u8)->i32);
call!(remove,0x0c1eabe1,(path:*const u8)->i32);
call!(opendir,0x0c1e4529,(path:*const u8)->u32);
call!(readdir,0x0c1e4591,(dir:u32)->u32);
call!(closedir,0x0c1e4565,(dir:u32)->i32);
call!(insmod,0x0c203a51,(path:*const u8,name:*const u8)->u32);
call!(heap_malloc,0x0c1f903d,(bytes:u32)->*mut u8);
call!(heap_mallinfo,0x0c1f900d,(output:*mut u32)->*mut u32);

call!(native_top_root,0x0ca6cf4d,()->u32);

// Native registration layout, independently checked by this target's tests.
pub const CONTROL_WORDS: usize = 12;
pub const APP_WORDS: usize = 16;
pub const PAGE_WORDS: usize = 29;
pub const PAGE_NAME_SLOT: usize = 4;
pub const PAGE_KEY_SLOT: usize = 5;
pub const PAGE_SIGNAL_SLOT: usize = 13;
pub const PAGE_CREATE_SLOT: usize = 19;
pub const PAGE_RESUME_SLOT: usize = 20;
pub const PAGE_DATA_SLOT: usize = 21;
pub const PAGE_START_SLOT: usize = 22;
pub const PAGE_PAUSE_SLOT: usize = 23;
pub const PAGE_STOP_SLOT: usize = 24;
pub const PAGE_DESTROY_SLOT: usize = 25;
pub const APP_PACKAGE_SLOT: usize = 2;
pub const APP_ICON_SLOT: usize = 3;
pub const APP_ID_SLOT: usize = 4;
pub const APP_NAME_SLOT: usize = 7;
