/* SPDX-License-Identifier: AGPL-3.0-only
 * Section layout adapted from the source recorded in THIRD_PARTY_NOTICES.md. */
SECTIONS {
  . = 0;
  .text : { *(.text .text.*) *(.glue_7 .glue_7t .vfp11_veneer) }
  . = ALIGN(8);
  .rodata : { *(.rodata .rodata.*) }
  . = ALIGN(4);
  .data : { *(.data .data.*) }
  . = ALIGN(4);
  .bss : { *(.bss .bss.*) *(COMMON) }
  . = ALIGN(4);
  .init_array : { KEEP(*(.init_array .init_array.*)) }
  .ARM.attributes : { *(.ARM.attributes) }
  /DISCARD/ : { *(.debug*) *(.llvmbc .llvmcmd .comment .eh_frame .ARM.exidx* .ARM.extab*) }
}
