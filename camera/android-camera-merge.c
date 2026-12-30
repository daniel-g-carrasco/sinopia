// SPDX-License-Identifier: GPL-3.0-or-later
/* Merge packed I420 frames passed as read-only file descriptors. Alignment
 * is a bounded translation into frame 1. All decisions use that same frame
 * so moving objects keep their original position and colour. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

enum { RADIUS = 16, BLOCK = 8, MAX_INPUTS = 8 };
struct frame {
	const uint8_t *data;
	int dx, dy;
};

/* Capping outliers limits the influence of foreground motion. Use roughly
 * 64 x 48 samples per candidate even on the full rear image. */
static int cost(const uint8_t *ref, const uint8_t *other, int w, int h, int dx, int dy)
{
	int score = 0;
	for (int y = RADIUS; y < h - RADIUS; y += h / 48)
		for (int x = RADIUS; x < w - RADIUS; x += w / 64) {
			int d = abs(ref[y*w+x] - other[(y+dy)*w+x+dx]);
			score += d < 40 ? d : 40;
		}
	return score;
}

static void align(const uint8_t *ref, struct frame *f, int w, int h)
{
	int base = cost(ref, f->data, w, h, 0, 0), best = base;
	for (int dy = -RADIUS; dy <= RADIUS; ++dy)
		for (int dx = -RADIUS; dx <= RADIUS; ++dx) {
			int score = cost(ref, f->data, w, h, dx, dy);
			if (score < best) {
				best = score;
				f->dx = dx;
				f->dy = dy;
			}
		}
	/* Prefer no shift when noise alone could explain the improvement. */
	if (best * 100 >= base * 95)
		f->dx = f->dy = 0;
}

/* Half a chroma sample for an odd translation in luma coordinates. */
static int chroma(const uint8_t *plane, int stride, int x, int y)
{
	const uint8_t *p = plane + (y/2)*stride + x/2;
	int row = (y & 1)*stride, col = x & 1;
	return (p[0] + p[row] + p[col] + p[row+col] + 2)/4;
}

/* Reject a block on a large local mean difference. Within accepted blocks
 * test every 2x2 cell too, including both chroma channels. */
static void merge(struct frame *frames, int n, int w, int h, uint8_t *out)
{
	int pixels = w*h;
	for (int y = 0; y < h; y += BLOCK)
		for (int x = 0; x < w; x += BLOCK) {
			int bw = w-x < BLOCK ? w-x : BLOCK;
			int bh = h-y < BLOCK ? h-y : BLOCK;
			struct frame *use[MAX_INPUTS];
			int count = 0;
			for (int i = 1; i < n; ++i) {
				struct frame *f = &frames[i];
				int sx = x+f->dx, sy = y+f->dy;
				if (sx < 0 || sx+bw > w || sy < 0 || sy+bh > h)
					continue;
				int difference = 0;
				for (int j = 0; j < bh; ++j)
					for (int k = 0; k < bw; ++k)
						difference += abs(frames[0].data[(y+j)*w+x+k] -
								  f->data[(sy+j)*w+sx+k]);
				if (difference <= 18*bw*bh)
					use[count++] = f;
			}
			for (int j = y; j < y+bh; j += 2)
				for (int k = x; k < x+bw; k += 2) {
					int a = j*w+k, b = pixels + (j/2)*(w/2) + k/2;
					int at[] = {a, a+1, a+w, a+w+1, b, b+pixels/4};
					int sum[6], accepted = 1;
					for (int t = 0; t < 6; ++t)
						sum[t] = frames[0].data[at[t]];
					for (int i = 0; i < count; ++i) {
						struct frame *f = use[i];
						int u = k+f->dx, v = j+f->dy;
						const uint8_t *p = f->data + v*w + u;
						const uint8_t *c = f->data + pixels;
						int value[] = {p[0], p[1], p[w], p[w+1],
							       chroma(c, w/2, u, v),
							       chroma(c+pixels/4, w/2, u, v)};
						int t = 0;
						while (t < 6 && abs(value[t]-frames[0].data[at[t]]) <= 40)
							++t;
						if (t != 6)
							continue;
						for (t = 0; t < 6; ++t)
							sum[t] += value[t];
						++accepted;
					}
					for (int t = 0; t < 6; ++t)
						out[at[t]] = (sum[t] + accepted/2)/accepted;
				}
		}
}

int main(int argc, char **argv)
{
	int n = argc-3;
	if (n != 2 && n != 4 && n != MAX_INPUTS)
		return 2;
	int w = atoi(argv[1]), h = atoi(argv[2]);
	if (w < 64 || h < 64 || w > 8192 || h > 8192 || ((w|h)&1) || w*h > 16*1024*1024)
		return 2;
	size_t bytes = w*h*3/2;
	struct frame frames[MAX_INPUTS] = {0};
	for (int i = 0; i < n; ++i) {
		int fd = atoi(argv[i+3]);
		struct stat st;
		if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != (off_t)bytes)
			return 1;
		frames[i].data = mmap(NULL, bytes, PROT_READ, MAP_PRIVATE, fd, 0);
		if (frames[i].data == MAP_FAILED)
			return 1;
		if (i)
			align(frames[0].data, &frames[i], w, h);
	}
	uint8_t *out = malloc(bytes);
	if (!out)
		return 1;
	merge(frames, n, w, h, out);
	return fwrite(out, 1, bytes, stdout) == bytes && !fflush(stdout) ? 0 : 1;
}
