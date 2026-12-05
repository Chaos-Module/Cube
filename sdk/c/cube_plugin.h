/* SPDX-License-Identifier: AGPL-3.0-only */
#ifndef CUBE_NATIVE_PLUGIN_H
#define CUBE_NATIVE_PLUGIN_H
#include <stdint.h>
#include <stddef.h>
#define CUBE_ABI_V1 1u
#define CUBE_DATA_ROOT "/data/cube/"
#define CUBE_RESOURCES_DIR "resources"
#define CUBE_SETTINGS_DIR "settings"
#define CUBE_DESCRIPTOR_MAGIC UINT32_C(0x31414243) /* CBA1 */
#define CUBE_ROW_INFO 1u
#define CUBE_ROW_LINK 2u
#define CUBE_ROW_SWITCH 4u
#define CUBE_ROW_CHECKED 8u
#define CUBE_ROW_RADIO 16u
#define CUBE_ROW_TEXT 32u /* plain white wrapping text; no card/event/subtitle */
#define CUBE_ROW_WRAP 64u /* wrap primary title and grow card height */
#define CUBE_ROW_MARQUEE 128u /* one-line circular scrolling primary title */
#define CUBE_PLUGIN_DIRECTORY UINT32_C(0x80000000) /* flag on page_count */
#define CUBE_DIRECTORY_NAME_BYTES 97u
#define CUBE_DIRECTORY_PAGE_ROWS 9u
#define CUBE_DATA_RELATIVE_PATH_BYTES 249u
#define CUBE_FILE_PREVIEW_BYTES 2049u
#define CUBE_DIRECTORY_OTHER 0u
#define CUBE_DIRECTORY_FOLDER 1u
#define CUBE_DIRECTORY_FILE 2u

typedef struct cube_host_v1 {
    uint32_t size, abi, owner;
    int32_t (*open_page)(uint32_t owner, uint32_t page);
    void (*redraw)(uint32_t owner);
} cube_host_v1;
typedef struct cube_ui_v1 {
    uint32_t size, abi, owner, parent;
    uint32_t (*row)(uint32_t parent, const char *title, const char *subtitle,
                    uint32_t action, uint32_t flags);
} cube_ui_v1;
typedef struct cube_directory_entry_v1 {
    uint8_t kind;
    uint8_t name[CUBE_DIRECTORY_NAME_BYTES];
} cube_directory_entry_v1;
typedef struct cube_directory_ui_v1 {
    cube_ui_v1 ui;
    int32_t (*read_directory)(uint32_t owner, const uint8_t *path,
                              uint32_t path_length, uint32_t offset,
                              cube_directory_entry_v1 *rows, uint32_t capacity);
} cube_directory_ui_v1;
typedef struct cube_file_ui_v1 {
    cube_directory_ui_v1 directory;
    int32_t (*read_preview)(uint32_t owner, const uint8_t *path, uint32_t path_length,
                            uint8_t *output, uint32_t capacity);
} cube_file_ui_v1;
typedef struct cube_plugin_v1 {
    uint32_t size, magic, abi;
    const char *id;
    uint32_t page_count;
    int32_t (*activate)(const cube_host_v1 *host);
    int32_t (*deactivate)(void);
    const char *(*title)(uint32_t page);
    int32_t (*render)(uint32_t page, const cube_ui_v1 *ui);
    int32_t (*event)(uint32_t page, uint32_t action);
} cube_plugin_v1;
/* Define this descriptor in the module. Every callback is mandatory. The host
 * and descriptor remain alive until reboot; ui is borrowed during render only.
 * Callback execution is serialized on the platform's UI owner thread. */
extern const cube_plugin_v1 cube_plugin;
int32_t cube_register_plugin(const cube_plugin_v1 *descriptor);
#define CUBE_INPUT_STANDARD 0u
#define CUBE_INPUT_NUMBER 1u
#define CUBE_INPUT_DECIMAL 256u
#define CUBE_INPUT_SIGNED 512u
typedef int32_t (*cube_input_complete)(uint32_t owner,uint32_t user_data,uint32_t accepted,const char *text);
typedef struct cube_input_v1 {
    uint32_t size, abi, owner, mode;
    const char *title, *initial;
    uint32_t capacity; /* bytes INCLUDING final NUL; 1..4096 */
    cube_input_complete complete;
    uint32_t user_data;
} cube_input_v1;
/* Request is copied synchronously. Callback/user_data must survive until the
 * session ends; text is UTF-8 and borrowed only during complete(). Nonzero
 * on accepted input rejects the value and leaves the keyboard open. */
int32_t cube_keyboard_open_043(const cube_input_v1 *request);
#if defined(__arm__)
_Static_assert(sizeof(cube_host_v1)==20, "host ABI");
_Static_assert(sizeof(cube_ui_v1)==20, "UI ABI");
_Static_assert(sizeof(cube_plugin_v1)==40, "plugin ABI");
_Static_assert(sizeof(cube_directory_ui_v1)==24, "directory UI ABI");
_Static_assert(sizeof(cube_file_ui_v1)==28, "file UI ABI");
_Static_assert(sizeof(cube_directory_entry_v1)==98, "directory record ABI");
_Static_assert(sizeof(cube_input_v1)==36, "input ABI");
#endif
#endif
