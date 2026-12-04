/* SPDX-License-Identifier: AGPL-3.0-only */
#include "cube_plugin.h"
static int registered;
int32_t cube_keyboard_open_043(const cube_input_v1 *request) {
    int (*open_file)(const char *,uint32_t,uint32_t)=(void *)(uintptr_t)0x0c1d0a29u;
    int (*write_file)(int,const void *,uint32_t)=(void *)(uintptr_t)0x0c1d2641u;
    int (*close_file)(int)=(void *)(uintptr_t)0x0c1b9e49u;
    uint32_t frame[4]={UINT32_C(0x314b4243),1u,(uint32_t)(uintptr_t)request,0};
    int fd=open_file("/dev/cube",2u,0u);if(fd<0)return -1;
    int result=write_file(fd,frame,sizeof(frame));close_file(fd);
    return result==(int)sizeof(frame)?0:result;
}
int32_t cube_register_plugin(const cube_plugin_v1 *descriptor) {
    int (*open_file)(const char *,uint32_t,uint32_t)=(void *)(uintptr_t)0x0c1d0a29u;
    int (*write_file)(int,const void *,uint32_t)=(void *)(uintptr_t)0x0c1d2641u;
    int (*close_file)(int)=(void *)(uintptr_t)0x0c1b9e49u;
    uint32_t frame[4]={UINT32_C(0x31524243),(uint32_t)(uintptr_t)descriptor,0,0};
    int fd=open_file("/dev/cube",2u,0u);
    if(fd<0)return -1;
    int result=write_file(fd,frame,sizeof(frame));close_file(fd);
    return result==sizeof(frame)?0:-1;
}
void cube_module_ctor(void) {
    if(!registered && cube_register_plugin(&cube_plugin)==0)registered=1;
}
__attribute__((used,section(".init_array")))
static void (*const constructor)(void)=cube_module_ctor;
int module_main(void) {cube_module_ctor();return registered?0:-1;}
