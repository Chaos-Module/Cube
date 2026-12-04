#!/usr/bin/env python3
"""Create a small C native plugin with two pages and the standard manifest."""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id")
    parser.add_argument("--name", required=True)
    parser.add_argument("--host", choices=("cube", "chaos"), default="cube")
    parser.add_argument("--output", type=Path, help="directory to create instead of plugins/ID")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", args.id):
        parser.error("id must be 1-31 lowercase ASCII letters, digits, _ or -")
    if not args.name or len(args.name.encode()) >= 64 or any(ord(c) < 32 for c in args.name):
        parser.error("name must fit a 64-byte UTF-8 field")
    directory = args.output or ROOT / "plugins" / args.id
    if directory.exists():
        parser.error("plugin directory already exists")
    if args.host == "chaos":
        if "-" in args.id:
            parser.error("Chaos module IDs use underscores instead of hyphens")
        from chaos_authoring import new_source
        new_source(directory, args.id, args.name)
        print(directory)
        return
    manifest = {
        "schema": 1,
        "id": args.id,
        "name": args.name,
        "version": "1.0.0",
        "version_code": 1,
        "abi": 1,
        "target": "band10pro-3.101.043",
        "permissions": "full",
        "icon": "icon.bin",
        "module": "module.ko",
    }
    title = json.dumps(args.name, ensure_ascii=False)
    identifier = json.dumps(args.id)
    source = r"""/* SPDX-License-Identifier: AGPL-3.0-only */
#include "cube_plugin.h"
static const cube_host_v1 *host;
static int32_t activate(const cube_host_v1 *api){host=api;return api&&api->abi==1?0:-1;}
static int32_t deactivate(void){host=NULL;return 0;}
static const char *title(uint32_t page){return page==0?@TITLE@:"设置";}
static int32_t render(uint32_t page,const cube_ui_v1 *ui){
    if(!host||page>1)return -1;
    if(page==0)ui->row(ui->parent,"设置",NULL,1,CUBE_ROW_LINK);
    else ui->row(ui->parent,"功能说明","在独立模块中实现功能",0,CUBE_ROW_INFO);
    return 0;
}
static int32_t event(uint32_t page,uint32_t action){
    if(host&&page==0&&action==1)return host->open_page(host->owner,1);
    return -1;
}
const cube_plugin_v1 cube_plugin={sizeof(cube_plugin_v1),CUBE_DESCRIPTOR_MAGIC,1,@ID@,2,activate,deactivate,title,render,event};
"""
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (directory / "main.c").write_text(
        source.replace("@TITLE@", title).replace("@ID@", identifier), encoding="utf-8"
    )
    print(directory)


if __name__ == "__main__":
    main()
