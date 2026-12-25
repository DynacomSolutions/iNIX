#ifndef INIX_SURFACE_ORDER_H
#define INIX_SURFACE_ORDER_H

#include <stdint.h>
#include <stdlib.h>

struct inix_surface_target {
    uint32_t id;
    void *surface;
};

static inline int inix_surface_id_compare(const void *a, const void *b)
{
    uint32_t left = ((const struct inix_surface_target *)a)->id;
    uint32_t right = ((const struct inix_surface_target *)b)->id;
    return (left > right) - (left < right);
}

// An IOSurface ID identifies the same mapping in every producer.
static inline size_t inix_order_metal_targets(struct inix_surface_target *targets, size_t count)
{
    if (!count) return 0;
    qsort(targets, count, sizeof *targets, inix_surface_id_compare);
    size_t unique = 1;
    for (size_t i = 1; i < count; i++)
        if (targets[i].id != targets[unique - 1].id) targets[unique++] = targets[i];
    return unique;
}

#endif
