/* Test runtime for bridge717.py. Link with the ownership wrappers in hostbuild.sh. */
#include "runtime/inixmtl.c"
#include <assert.h>

static struct { IMFunction *function; IMLibrary *library; } tracked[5];
static size_t count;
static struct { IMFunction *function; IMLibrary *library; } visible_stages[15];
static size_t visible_stage_count;
static IMBuffer *visible_payloads[32];
static size_t visible_payload_count;

static void check_stage_cleanup(void)
{
    assert(count == sizeof tracked / sizeof *tracked);
    for (size_t i = 0; i < count; i++)
        assert(!tracked[i].function && !tracked[i].library);
    puts("mtlhost releases all stitched stage functions and their libraries.");
}

IMFunction *__wrap_im_stitch_stage(IMFunction *stage, IMFunction *const *functions, uint32_t nfunctions,
                                  char *err, size_t errlen)
{
    IMFunction *f = im_stitch_stage(stage, functions, nfunctions, err, errlen);
    if (!f) return NULL;
    assert(count < sizeof tracked / sizeof *tracked);
    if (count == 0) assert(atexit(check_stage_cleanup) == 0);
    if (count == 1) assert(!tracked[0].function && !tracked[0].library);
    tracked[count].function = f;
    tracked[count++].library = f->lib;
    return f;
}

static void check_visible_cleanup(void)
{
    assert(visible_stage_count == sizeof visible_stages / sizeof *visible_stages);
    for (size_t i = 0; i < visible_stage_count; i++)
        assert(!visible_stages[i].function && !visible_stages[i].library);
    assert(visible_payload_count > 0);
    for (size_t i = 0; i < visible_payload_count; i++)
        assert(!visible_payloads[i]);
    puts("mtlhost releases visible stages, libraries and all table payloads.");
}

IMFunction *__wrap_im_link_visible_stage(IMFunction *stage, IMFunction *const *functions, uint32_t count,
                                        char *err, size_t errlen)
{
    IMFunction *f = im_link_visible_stage(stage, functions, count, err, errlen);
    if (!f) return NULL;
    assert(visible_stage_count < sizeof visible_stages / sizeof *visible_stages);
    if (!visible_stage_count) assert(atexit(check_visible_cleanup) == 0);
    visible_stages[visible_stage_count].function = f;
    visible_stages[visible_stage_count++].library = f->lib;
    return f;
}

int __wrap_im_cmd_set_visible_table(IMCmd *cmd, int stage, int slot, const IMFunction *owner,
                                   const uint32_t *ordinals, uint32_t count)
{
    int result = im_cmd_set_visible_table(cmd, stage, slot, owner, ordinals, count);
    if (!result && count) {
        assert(visible_payload_count < sizeof visible_payloads / sizeof *visible_payloads);
        visible_payloads[visible_payload_count++] = cmd->visible_allocations->payload;
    }
    return result;
}

VKAPI_ATTR VkResult VKAPI_CALL __real_vkCreateDevice(VkPhysicalDevice, const VkDeviceCreateInfo *,
                                                    const VkAllocationCallbacks *, VkDevice *);
VKAPI_ATTR VkResult VKAPI_CALL __wrap_vkCreateDevice(VkPhysicalDevice phys, const VkDeviceCreateInfo *info,
                                                    const VkAllocationCallbacks *alloc, VkDevice *device)
{
    VkPhysicalDeviceVulkan12Features supported = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
    VkPhysicalDeviceFeatures2 features = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &supported};
    vkGetPhysicalDeviceFeatures2(phys, &features);
    const VkBaseInStructure *next = info->pNext;
    while (next && next->sType != VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES)
        next = next->pNext;
    assert(next);
    const VkPhysicalDeviceVulkan12Features *enabled = (const VkPhysicalDeviceVulkan12Features *)next;
    assert(enabled->shaderSubgroupExtendedTypes == supported.shaderSubgroupExtendedTypes);

    IMDevice caps = {.subgroup = 32, .compute_subgroup_ops = VK_SUBGROUP_FEATURE_BASIC_BIT |
                                                          VK_SUBGROUP_FEATURE_SHUFFLE_BIT};
    assert(!im_device_has_simd_shuffle(&caps));
    caps.subgroup_float16_shuffle = 1;
    assert(im_device_has_simd_shuffle(&caps));

    return __real_vkCreateDevice(phys, info, alloc, device);
}

void __real_free(void *ptr);
void __wrap_free(void *ptr)
{
    for (size_t i = 0; i < count; i++) {
        if (ptr == tracked[i].function) tracked[i].function = NULL;
        if (ptr == tracked[i].library) tracked[i].library = NULL;
    }
    for (size_t i = 0; i < visible_stage_count; i++) {
        if (ptr == visible_stages[i].function) visible_stages[i].function = NULL;
        if (ptr == visible_stages[i].library) visible_stages[i].library = NULL;
    }
    for (size_t i = 0; i < visible_payload_count; i++)
        if (ptr == visible_payloads[i]) visible_payloads[i] = NULL;
    __real_free(ptr);
}
