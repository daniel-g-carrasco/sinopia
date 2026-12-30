// SPDX-License-Identifier: GPL-3.0-or-later
/* Select one flexible YUV output and pack its visible samples in I420 order. */
#ifndef SINOPIA_CAMERA_IMAGE_H
#define SINOPIA_CAMERA_IMAGE_H

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum {
	YUV_420_888 = 35, PREVIEW_WIDTH = 1280, PREVIEW_HEIGHT = 720,
	MAX_WIDTH = 1920, MAX_HEIGHT = 1080, FULL_WIDTH = 4128, FULL_HEIGHT = 3096,
};

struct image_size {
	int32_t width, height;
};

static bool preview_size(int32_t w, int32_t h)
{
	return w > 0 && h > 0 && w <= MAX_WIDTH && h <= MAX_HEIGHT && !((w | h) & 1);
}

static void consider_yuv(struct image_size *best, int32_t w, int32_t h)
{
	if (!preview_size(w, h))
		return;
	if ((w == PREVIEW_WIDTH && h == PREVIEW_HEIGHT) ||
	    ((best->width != PREVIEW_WIDTH || best->height != PREVIEW_HEIGHT) &&
	     (!best->width || w * h < best->width * best->height)))
		*best = (struct image_size){w, h};
}

/* Public AHardwareBuffer_Planes ABI, used through libnativewindow. */
struct plane {
	void *data;
	uint32_t pixel, row;
};

struct planes {
	uint32_t count;
	struct plane plane[4];
};

struct image {
	uint8_t *bytes;
	size_t size;
	double mean, variance;
};

/* The three public AYH3 camera IDs, in local numeric order. */
static const struct image_size native_sizes[] = {
	{FULL_WIDTH, FULL_HEIGHT}, {2368, 1776}, {4000, 3000},
};

static bool full_size(int32_t w, int32_t h)
{
	for (size_t i = 0; i < sizeof(native_sizes) / sizeof(*native_sizes); ++i)
		if (native_sizes[i].width == w && native_sizes[i].height == h)
			return true;
	return false;
}

static struct image pack_image(struct image_size size, const struct planes *source)
{
	struct image image = {0};
	if (source->count != 3 ||
	    !(preview_size(size.width, size.height) || full_size(size.width, size.height)))
		return image;
	size_t samples = (size_t)size.width * size.height;
	image.size = samples * 3 / 2;
	for (unsigned i = 0; i < 3; ++i) {
		const struct plane *p = &source->plane[i];
		uint32_t w = size.width >> (i != 0);
		if (!p->data || !p->pixel || p->pixel > (i ? 2U : 1U) ||
		    p->row < (w - 1) * p->pixel + 1 || p->row > 16384)
			return image;
	}
	image.bytes = malloc(image.size);
	if (!image.bytes)
		return image;
	uint8_t *out = image.bytes;
	uint64_t sum = 0, squares = 0;
	for (unsigned i = 0; i < 3; ++i) {
		const struct plane *p = &source->plane[i];
		for (int y = 0; y < (size.height >> (i != 0)); ++y) {
			const uint8_t *row = (uint8_t *)p->data + y * p->row;
			for (int x = 0; x < (size.width >> (i != 0)); ++x) {
				uint8_t value = row[x * p->pixel];
				*out++ = value;
				if (!i) {
					sum += value;
					squares += value * value;
				}
			}
		}
	}
	image.mean = (double)sum / samples;
	image.variance = (double)(squares * samples - sum * sum) / samples / samples;
	return image;
}

#endif
