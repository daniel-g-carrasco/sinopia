// SPDX-License-Identifier: GPL-3.0-or-later
#define MEASURE_NOISE
#include "android-camera-denoise.c"
#include <math.h>
#include <time.h>

static int64_t usec(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return (int64_t)t.tv_sec*1000000+t.tv_nsec/1000;
}

static uint32_t state = 17;

static int sample(int color)
{
	int v = 0;
	for (int i = 0; i < 3; ++i) {
		state = 1664525*state + 1013904223;
		v += (int)(state >> 24);
	}
	return (v-382)*(color ? 10 : 6)/128;
}

static void metrics(uint8_t *p, int w, int h)
{
	int64_t sum = 0, squares = 0, contrast = 0, detail = 0;
	for (int y = 0; y < h; ++y) {
		for (int x = 0; x < w/4; ++x) {
			int v = p[x];
			sum += v;
			squares += v*v;
		}
		contrast += p[w/2] - p[w/2-1];
		detail += p[3*w/4-1] - p[3*w/4];
		p += w;
	}
	double n = (double)(w/4)*h;
	printf(" sigma=%.3f edge=%.3f detail=%.3f",sqrt(squares/n-(sum/n)*(sum/n)),
	       (double)contrast/h, (double)detail/h);
}

int main(void)
{
	int width=4128, height=3096, pixels=width*height;
	uint8_t *src=malloc(pixels*3/2), *dst=malloc(pixels*3/2);
	if (!src || !dst) return 1;
	for (int c=0; c<3; ++c) {
		int w = c ? width/2 : width, h = c ? height/2 : height;
		int offset = c ? pixels+(c-1)*pixels/4 : 0;
		for (int y=0; y<h; ++y)
			for (int x=0; x<w; ++x)
				src[offset+y*w+x] = (x<w/2 ? 80 : x<3*w/4 ? 176 : 152) + sample(c);
	}
	memset(dst,0,pixels*3/2);
	for (int mode=-1; mode<=WIENER; ++mode) {
		int64_t start=usec();
		if (mode>=0) filter(dst,src,width,height,mode);
		int64_t elapsed=usec()-start;
		uint8_t *p=mode<0 ? src : dst;
		printf("mode=%d us=%lld Y",mode,(long long)elapsed);
		metrics(p,width,height);
		printf(" U");
		metrics(p+pixels,width/2,height/2);
		printf("\n");
	}
}
