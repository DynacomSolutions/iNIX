#ifndef INIX_RATE_MAP_H
#define INIX_RATE_MAP_H

#include "inixmtl.h"
#include <stdlib.h>
#include <string.h>

/* Parameter buffer ABI shared with air2spv.py. Four uint32 words precede the
 * horizontal and vertical arrays of cumulative physical offsets for each layer.
 * Each array has one float32 offset per screen pixel boundary, including zero. */
#define RATE_MAP_MAGIC 0x31524d49u
struct IMRateMap {
    uint32_t magic, layers, width, height;
    float edges[];
};
_Static_assert(sizeof(IMRateMap) == 16 && sizeof(float) == 4, "rate map buffer layout");

static size_t rate_map_stride(const IMRateMap *map) {
    return (size_t)map->width + map->height + 2;
}

static const float *rate_map_layer(const IMRateMap *map, uint32_t layer) {
    return map->edges + layer * rate_map_stride(map);
}

static double rate_at(const float *samples, uint32_t n, uint32_t pixel, uint32_t extent) {
    uint32_t scaled = pixel * (n - 1);
    uint32_t first = scaled / extent, remainder = scaled % extent;
    if (!remainder) return samples[first];
    return samples[first] + ((double)samples[first + 1] - samples[first]) * remainder / extent;
}

static void rate_map_axis(float *edges, uint32_t extent, const float *samples, uint32_t n) {
    uint32_t total = 0, next_sample = 1;
    edges[0] = 0;
    double left = samples[0];
    for (uint32_t pixel = 1; pixel <= extent; pixel++) {
        double right = rate_at(samples, n, pixel, extent);
        double peak = left > right ? left : right;
        /* Include sample peaks that fall inside this pixel. */
        while (next_sample < n && next_sample * extent <= pixel * (n - 1)) {
            if (samples[next_sample] > peak) peak = samples[next_sample];
            next_sample++;
        }
        /* Round the rate up to a positive multiple of 1/16. This keeps
         * both directions invertible and the cumulative offsets exact. */
        double scaled = peak * 16;
        uint32_t rate = (uint32_t)scaled;
        if (!rate || rate < scaled) rate++;
        total += rate;
        edges[pixel] = (float)total / 16;
        left = right;
    }
}

static inline IMRateMap *rate_map_create(uint32_t width, uint32_t height, uint32_t layers,
                              const uint32_t *counts, const float *samples, size_t sample_count) {
    if (!width || width > IM_RATE_MAP_MAX_EXTENT || !height || height > IM_RATE_MAP_MAX_EXTENT ||
        !layers || layers > IM_RATE_MAP_MAX_LAYERS || !counts || !samples) return NULL;

    size_t remaining = sample_count;
    for (uint32_t axis = 0; axis < layers * 2; axis++) {
        uint32_t n = counts[axis];
        if (!n || n > IM_RATE_MAP_MAX_EXTENT || n > remaining) return NULL;
        remaining -= n;
    }
    if (remaining) return NULL;
    for (size_t i = 0; i < sample_count; i++)
        if (!(samples[i] >= 0 && samples[i] <= 1)) return NULL;

    IMRateMap *map = malloc(sizeof(*map) + ((size_t)width + height + 2) * layers * sizeof(float));
    if (!map) return NULL;
    *map = (IMRateMap){ RATE_MAP_MAGIC, layers, width, height };
    float *edges = map->edges;
    for (uint32_t layer = 0; layer < layers; layer++) {
        rate_map_axis(edges, width, samples, counts[2 * layer]);
        samples += counts[2 * layer];
        edges += width + 1;
        rate_map_axis(edges, height, samples, counts[2 * layer + 1]);
        samples += counts[2 * layer + 1];
        edges += height + 1;
    }
    return map;
}

static inline void rate_map_release(IMRateMap *map) { free(map); }

static inline size_t rate_map_parameter_size(const IMRateMap *map) {
    return sizeof(*map) + rate_map_stride(map) * map->layers * sizeof(float);
}

static inline size_t rate_map_parameter_alignment(void) { return sizeof(uint32_t); }

static inline int rate_map_copy(const IMRateMap *map, void *bytes, size_t length, size_t offset) {
    if (!map || !bytes || offset % rate_map_parameter_alignment() || offset > length ||
        rate_map_parameter_size(map) > length - offset) return -1;
    memcpy((char *)bytes + offset, map, rate_map_parameter_size(map));
    return 0;
}

static inline int rate_map_physical_size(const IMRateMap *map, uint32_t layer, uint32_t *width, uint32_t *height) {
    if (!map || layer >= map->layers || !width || !height) return -1;
    const float *edges = rate_map_layer(map, layer);
    *width = (uint32_t)(edges[map->width] + 15.0f / 16);
    *height = (uint32_t)(edges[map->width + 1 + map->height] + 15.0f / 16);
    return 0;
}

static float rate_map_coordinate(const float *edges, uint32_t extent, int inverse, float xy) {
    if (!(xy > 0)) return 0;
    if (!inverse) {
        if (xy >= extent) return edges[extent];
        uint32_t lo = (uint32_t)xy;
        return edges[lo] + (xy - (float)lo) * (edges[lo + 1] - edges[lo]);
    }
    if (xy >= edges[extent]) return (float)extent;
    uint32_t lo = 0, hi = extent;
    while (hi - lo > 1) {
        uint32_t mid = (lo + hi) / 2;
        if (xy < edges[mid]) hi = mid;
        else lo = mid;
    }
    return (float)lo + (xy - edges[lo]) / (edges[lo + 1] - edges[lo]);
}

static inline int rate_map_coordinates(const IMRateMap *map, uint32_t layer, int inverse, float *x, float *y) {
    if (!map || layer >= map->layers || !x || !y) return -1;
    const float *edges = rate_map_layer(map, layer);
    float mapped_x = rate_map_coordinate(edges, map->width, inverse, *x);
    float mapped_y = rate_map_coordinate(edges + map->width + 1, map->height, inverse, *y);
    *x = mapped_x;
    *y = mapped_y;
    return 0;
}
#endif
