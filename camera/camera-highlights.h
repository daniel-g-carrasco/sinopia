// SPDX-License-Identifier: GPL-3.0-or-later
/* AYH3: use the same near-white Y code as the photo comparison.
 * Quantize to half stops. Sample one point per 4x4 cell, no pixel export. */
static int clipped_ppm(struct image_size size, struct plane p)
{
	if (!p.data || p.pixel != 1 || p.row < (uint32_t)size.width || p.row > 16384 ||
	    size.width < 4 || size.height < 4)
		return -1;
	int clipped = 0, count = 0;
	for (int y = 2; y < size.height; y += 4) {
		const uint8_t *row = (uint8_t *)p.data + (size_t)y * p.row;
		for (int x = 2; x < size.width; x += 4) {
			clipped += row[x] >= SESSION_CLIP_LEVEL;
			++count;
		}
	}
	return (int)((int64_t)clipped * 1000000 / count);
}

static int protect_highlights(int ppm)
{
	return ppm >= 30000 ? -20 : ppm >= 12000 ? -15 : ppm >= 5000 ? -10 : ppm >= 2000 ? -5 : 0;
}
