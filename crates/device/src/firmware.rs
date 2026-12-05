// SPDX-License-Identifier: AGPL-3.0-only
// Firmware ABI wrappers adapted from the projects recorded in THIRD_PARTY_NOTICES.md.
// Exact Band 10 Pro / 3.101.043 only; no new device validation is claimed.
use cube_core::{Error, ReadAt};
// Exact .043 label-class width/height defaults at AP 0x0cce6898/0x0cce689c.
// The vendor ABI uses SPEC(2001); SPEC(1) is 1%, not content sizing.
pub const SIZE_CONTENT: i32 = 0x200007d1;
include!("../../../targets/band10pro-3.101.043/signatures.rs");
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

pub unsafe fn memory_admit(needed: u32) -> Result<(), Error> {
    // Exact .043 mm_mallinfo returns seven 32-bit words through its first
    // argument: arena, free/used block counts, largest, used, free, peak used.
    // The wrapper selects the same heap cell (0x200f4c28) as heap_malloc.
    let mut info = [0u32; 7];
    if heap_mallinfo(info.as_mut_ptr()) != info.as_mut_ptr()
        || info[4].checked_add(info[5]) != Some(info[0])
    {
        return Err(Error::Memory);
    }
    cube_core::memory::admit(info[5], info[3], needed)
}

pub unsafe fn top_root() -> u32 {
    // Match exact activitymanager_get_top_page_root; avoid its log-on-empty
    // path while Cube's UI timer is resident outside the application.
    let manager = 0x2013ede4 as *const u16;
    if core::ptr::read_volatile(manager) == 0 || core::ptr::read_volatile(manager.add(1)) == 0 {
        return 0;
    }
    let f: unsafe extern "C" fn() -> u32 = core::mem::transmute(0x0ca6cf4dusize);
    f()
}

pub unsafe fn identity_matches() -> bool {
    SIGNATURES.iter().all(|(address, bytes)| {
        bytes
            .iter()
            .enumerate()
            .all(|(i, b)| core::ptr::read_volatile((*address as *const u8).add(i)) == *b)
    })
}

pub struct File {
    pub fd: i32,
    pub length: u32,
}
impl File {
    pub unsafe fn open(path: &[u8]) -> Result<Self, Error> {
        let fd = open(path.as_ptr(), 1, 0);
        if fd < 0 {
            return Err(Error::Io);
        }
        let size = seek(fd, 0, 2);
        if size < 0 || size > u32::MAX as i64 {
            close(fd);
            return Err(Error::Io);
        }
        Ok(Self {
            fd,
            length: size as u32,
        })
    }
}
impl ReadAt for File {
    fn len(&self) -> u32 {
        self.length
    }
    fn read_at(&mut self, offset: u32, output: &mut [u8]) -> Result<(), Error> {
        unsafe {
            cube_core::checked_range(offset, output.len() as u32, self.length)?;
            if seek(self.fd, offset as i64, 0) != offset as i64 {
                return Err(Error::Io);
            }
            let mut done = 0;
            while done < output.len() {
                let n = read(
                    self.fd,
                    output.as_mut_ptr().add(done),
                    (output.len() - done) as u32,
                );
                if n <= 0 {
                    return Err(Error::Io);
                }
                done += n as usize;
            }
            Ok(())
        }
    }
}
impl Drop for File {
    fn drop(&mut self) {
        unsafe {
            close(self.fd);
        }
    }
}

pub unsafe fn write_all(fd: i32, bytes: &[u8]) -> Result<(), Error> {
    let mut done = 0;
    while done < bytes.len() {
        let n = write(fd, bytes.as_ptr().add(done), (bytes.len() - done) as u32);
        if n <= 0 {
            return Err(Error::Io);
        }
        done += n as usize;
    }
    Ok(())
}
