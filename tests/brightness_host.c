#include <assert.h>
#include <string.h>
#include "cube_plugin.h"
static uint32_t automatic=1,value,power,opened=99,redrawn,rows;
static uint32_t row_flags[32];
void cube_test_auto(uint32_t on){automatic=on;}
void cube_test_brightness(uint32_t n){value=n;}
void cube_test_full_power(uint32_t on){power=on;}
uint32_t cube_test_get_auto(void){return automatic;}
static int32_t open_page(uint32_t owner,uint32_t page){assert(owner==7);opened=page;return 0;}
static void redraw(uint32_t owner){assert(owner==7);redrawn++;}
static uint32_t row(uint32_t parent,const char *title,const char *subtitle,uint32_t action,uint32_t flags){
    (void)subtitle;(void)action;assert(parent==1);assert(title&&strlen(title));
    assert(rows<32);row_flags[rows]=flags;return ++rows;
}
int main(void){
    const cube_host_v1 host={sizeof(host),1,7,open_page,redraw};
    const cube_ui_v1 ui={sizeof(ui),1,7,1,row};
    assert(cube_plugin.magic==CUBE_DESCRIPTOR_MAGIC&&cube_plugin.page_count==3);
    assert(!strcmp(cube_plugin.id,"display-brightness"));
    assert(cube_plugin.activate(&host)==0);
    assert(cube_plugin.render(0,&ui)==0&&rows==3);
    assert(row_flags[0]==(CUBE_ROW_SWITCH|CUBE_ROW_CHECKED));
    assert(cube_plugin.event(0,2)==0&&opened==1);
    assert(cube_plugin.event(1,11)==0&&automatic==0&&value==128);
    rows=0;assert(cube_plugin.render(1,&ui)==0);
    assert(row_flags[0]==CUBE_ROW_RADIO&&row_flags[1]==(CUBE_ROW_RADIO|CUBE_ROW_CHECKED));
    assert(cube_plugin.event(0,1)==0&&automatic==1);
    assert(cube_plugin.event(0,3)==0&&opened==2);
    assert(cube_plugin.event(2,30)==0&&power==1);
    assert(cube_plugin.event(2,31)==0&&power==0);
    assert(cube_plugin.event(1,99)==-1);
    assert(redrawn==4);
    assert(cube_plugin.deactivate()==0);
    assert(cube_plugin.event(1,12)==-1&&value==128);
    assert(cube_plugin.render(0,&ui)==-1);
    assert(cube_plugin.activate(&host)==0);
    assert(cube_plugin.render(2,&ui)==0);
    return 0;
}
