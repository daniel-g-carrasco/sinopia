// SPDX-License-Identifier: GPL-3.0-or-later
/* Synthetic sensor with a six-period pipeline. Exercise the real slot
 * scheduler, packing, FIFO framing, cached buffers and shutdown. */
#include <assert.h>
#include <stdatomic.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include "camera-image.h"
#include "camera-slots.h"

#define require(ok,msg) assert(ok)
#define phase(name) ((void)0)
struct metadata_bytes { void *bytes; };
struct camera_size { struct image_size yuv; int pipeline_depth, fps_min, fps_max; };
#include "camera-video-profile.h"
static struct { int failed, managed, max_buffers; } shot;
static int sent, received, delay, closed, released, peak;
static int64_t next, available[256];
static bool leased[256];
static int64_t micros(void)
{
	struct timespec t;
	assert(!clock_gettime(CLOCK_MONOTONIC, &t));
	return (int64_t)t.tv_sec*1000000 + t.tv_nsec/1000;
}
static int64_t monotonic_ms(void) { return micros()/1000; }
static int64_t session_clock(void) { return monotonic_ms(); }
static int session_request(int i, int64_t limit)
{
	assert(!i && limit>session_clock());
	while (access("commands/shot-01", F_OK))
		usleep(500);
	return 1;
}
static bool session_active(int64_t until, int64_t idle)
{
	return until==idle && until>session_clock() && access("commands/stop", F_OK);
}
static void reset_result(void) { current->timestamp=-1; }
static void allocate_output(struct image_size size, uint64_t usage)
{
	assert(size.width==PREVIEW_WIDTH && usage==5);
	current->buffer=&leased[current->buffer_id];
}
static void submit(struct metadata_bytes s, bool cached)
{
	assert(streaming && cached == (sent>=depth) && !s.bytes);
	assert(!leased[current->buffer_id] && current->timestamp==-1 && current->frame==sent+1);
	assert(current == lookup_frame(sent+1) && current->fence==-2);
	leased[current->buffer_id]=true;
	int64_t due=micros()+6*delay;
	next=next+delay>due ? next+delay : due;
	available[current->buffer_id]=next;
	++sent;
	if (sent-received>peak) peak=sent-received;
	assert(peak<=depth);
}
static void wait_result(int64_t deadline)
{
	assert(current->frame==received+1 && leased[current->buffer_id]);
	int64_t due=available[current->buffer_id], wait=due-micros();
	if (wait>0) usleep(wait);
	current->timestamp=due*1000LL + sent;
	current->exposure=delay>40000 ? 50000000 : 10000000;
	current->iso=delay>40000 ? 800 : 100;
	current->noise=1; current->edge=1;
	current->fence=1;
	assert(monotonic_ms() < deadline);
}
static void wait_fence(int64_t t) { assert(!t && current->fence==1); current->fence=-1; }
static void release(void *buffer) { assert(!*(bool *)buffer && closed); ++released; }
static struct { void (*release)(void *); } window = {release};
static void stop_session(void) { assert(received==sent); ++closed; }
static uint8_t y[PREVIEW_WIDTH*PREVIEW_HEIGHT], uv[sizeof(y)/4];
static struct image read_yuv(struct image_size size, uint32_t *stride)
{
	assert(!current->frame && current->fence==-1 && leased[current->buffer_id]);
	leased[current->buffer_id]=false;
	y[0]=++received;
	*stride=size.width;
	struct planes p = {3, {{y,1,PREVIEW_WIDTH},{uv,1,PREVIEW_WIDTH/2},{uv,1,PREVIEW_WIDTH/2}}};
	struct image image=pack_image(size,&p);
	assert(image.bytes && image.variance>0);
	return image;
}
static void write_all(int fd, const uint8_t *bytes, size_t size)
{
	assert(write(fd,bytes,size)==(ssize_t)size);
}
#define open(path,flags) open("commands/video",flags)
#include "camera-video.h"
#undef open

int main(int argc, char **argv)
{
	(void)consider_yuv;
	assert(argc==5);
	delay=atoi(argv[1]);
	shot.max_buffers=atoi(argv[3]);
	struct camera_size camera={{PREVIEW_WIDTH,PREVIEW_HEIGHT},atoi(argv[2]),0,0};
	char *selection=argv[4];
	video_selection(&selection);
	consider_fps(&camera,15,30);
	consider_fps(&camera,8,30);
	consider_fps(&camera,30,30);
	assert(camera.fps_min && !*selection);
	for (size_t i=0;i<sizeof(y);++i) y[i]=(uint8_t)i;
	memset(uv,128,sizeof(uv));
	capture_stream(camera,(struct metadata_bytes){0},5);
	assert(peak==depth && released==depth && closed==1);
	printf("delay_us=%d peak=%d sent=%d\n",delay,peak,sent);
}
