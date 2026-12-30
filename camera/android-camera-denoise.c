// SPDX-License-Identifier: GPL-3.0-or-later
/* Single I420 frame in and out. Chroma receives more smoothing than luma. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum filter { BINOMIAL, BILATERAL, WIENER };

static void plane(uint8_t *dst, const uint8_t *src, int w, int h, int color, enum filter method)
{
	int mix = color ? 7 : 4;
	int noise = color ? 10 : 6;
	int scale = color ? 18 : 10;
	int weight[511];
	for (int d = -255; d <= 255; ++d)
		weight[d+255] = 256 * scale*scale / (scale*scale + d*d);
	memcpy(dst, src, (size_t)w*h);
	for (int y = 1; y < h-1; ++y) {
		for (int x = 1; x < w-1; ++x) {
			int i = y*w+x, center = src[i];
			int sum = 0, squares = 0, total = 0;
			for (int row = -1; row <= 1; ++row) {
				const uint8_t *p = src + i + row*w;
				for (int j = -1; j <= 1; ++j) {
					int v = p[j], a = (row ? 1 : 2) * (j ? 1 : 2);
					if (method == BILATERAL)
						a *= weight[v-center+255];
					sum += a*v;
					total += a;
					if (method == WIENER)
						squares += a*v*v;
				}
			}
			int mean = (sum + total/2) / total;
			int amount = mix;
			if (method == WIENER) {
				int var = (squares*16 - sum*sum) / 256;
				if (var > noise*noise)
					amount = mix*noise*noise / var;
			}
			dst[i] = (uint8_t)((mean*amount + center*(8-amount) + 4) >> 3);
		}
	}
}

static void filter(uint8_t *output, const uint8_t *input, int width, int height, enum filter method)
{
	int n = width*height;
	plane(output, input, width, height, 0, method);
	for (int offset = n; offset < n+n/2; offset += n/4)
		plane(output+offset, input+offset, width/2, height/2, 1, method);
}

#ifndef MEASURE_NOISE
int main(int argc, char **argv)
{
	if (argc != 3)
		return 2;
	int w = atoi(argv[1]), h = atoi(argv[2]);
	if (w < 4 || h < 4 || w > 8192 || h > 8192 || ((w | h) & 1) || w*h > 16*1024*1024)
		return 2;
	size_t n = (size_t)w*h*3/2;
	uint8_t *input = malloc(n), *output = malloc(n);
	if (!input || !output || fread(input, 1, n, stdin) != n || fgetc(stdin) != EOF)
		return 1;
	filter(output, input, w, h, WIENER);
	return fwrite(output, 1, n, stdout) == n && !fflush(stdout) ? 0 : 1;
}
#endif
