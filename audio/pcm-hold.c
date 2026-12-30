// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * pcm-hold: open a PCM device, configure it, start it and keep it open
 * without moving any audio, until a signal arrives.
 *
 * The ABOX audio DSP of the Exynos 1580 only powers a route while its PCM
 * front ends are open. Android's audio service opens two auxiliary streams
 * next to the one that carries the sound: the amplifier reference (a capture
 * that nobody reads) and a muted playback (written once, never again). Both
 * exist to keep parts of the route alive; arecord and aplay cannot do this,
 * because they insist on reading and writing and give up on the first error.
 *
 * Usage: pcm-hold <device node> <c|p> <rate> <s16|s24|s32> <channels>
 *                 <period frames> <periods>
 * Example: pcm-hold /dev/snd/pcmC0D128c c 48000 s16 2 240 4
 *
 * Talks to the kernel directly (no alsa-lib), so it builds as one static
 * binary.
 */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <sound/asound.h>

static void set_mask(struct snd_pcm_hw_params *p, int param, unsigned int bit)
{
	struct snd_mask *m = &p->masks[param - SNDRV_PCM_HW_PARAM_FIRST_MASK];

	memset(m, 0, sizeof(*m));
	m->bits[bit >> 5] = 1u << (bit & 31);
}

static void set_interval(struct snd_pcm_hw_params *p, int param, unsigned int value)
{
	struct snd_interval *i = &p->intervals[param - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL];

	i->min = i->max = value;
	i->integer = 1;
}

static void stop(int sig)
{
	(void)sig;
}

int main(int argc, char **argv)
{
	struct snd_pcm_hw_params hw;
	struct snd_pcm_sw_params sw;
	unsigned int rate, channels, period, periods, format, bits, n;
	int fd, capture;

	if (argc != 8) {
		fprintf(stderr, "usage: %s <device node> <c|p> <rate> <s16|s24|s32> "
			"<channels> <period frames> <periods>\n", argv[0]);
		return 2;
	}
	capture = argv[2][0] == 'c';
	rate = atoi(argv[3]);
	channels = atoi(argv[5]);
	period = atoi(argv[6]);
	periods = atoi(argv[7]);
	if (!strcmp(argv[4], "s16")) {
		format = SNDRV_PCM_FORMAT_S16_LE;
		bits = 16;
	} else if (!strcmp(argv[4], "s24")) {
		format = SNDRV_PCM_FORMAT_S24_LE;
		bits = 32;
	} else if (!strcmp(argv[4], "s32")) {
		format = SNDRV_PCM_FORMAT_S32_LE;
		bits = 32;
	} else {
		fprintf(stderr, "unknown format: %s\n", argv[4]);
		return 2;
	}

	fd = open(argv[1], O_RDWR | O_NONBLOCK);
	if (fd < 0) {
		perror(argv[1]);
		return 1;
	}

	/* Everything allowed, then the few values we want. */
	memset(&hw, 0, sizeof(hw));
	for (n = 0; n <= SNDRV_PCM_HW_PARAM_LAST_MASK - SNDRV_PCM_HW_PARAM_FIRST_MASK; n++)
		memset(&hw.masks[n], 0xff, sizeof(hw.masks[n]));
	for (n = 0; n <= SNDRV_PCM_HW_PARAM_LAST_INTERVAL - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL; n++)
		hw.intervals[n].max = UINT_MAX;
	hw.rmask = ~0u;
	hw.info = ~0u;
	set_mask(&hw, SNDRV_PCM_HW_PARAM_ACCESS, SNDRV_PCM_ACCESS_RW_INTERLEAVED);
	set_mask(&hw, SNDRV_PCM_HW_PARAM_FORMAT, format);
	set_mask(&hw, SNDRV_PCM_HW_PARAM_SUBFORMAT, SNDRV_PCM_SUBFORMAT_STD);
	set_interval(&hw, SNDRV_PCM_HW_PARAM_SAMPLE_BITS, bits);
	set_interval(&hw, SNDRV_PCM_HW_PARAM_FRAME_BITS, bits * channels);
	set_interval(&hw, SNDRV_PCM_HW_PARAM_CHANNELS, channels);
	set_interval(&hw, SNDRV_PCM_HW_PARAM_RATE, rate);
	set_interval(&hw, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, period);
	set_interval(&hw, SNDRV_PCM_HW_PARAM_PERIODS, periods);
	if (ioctl(fd, SNDRV_PCM_IOCTL_HW_PARAMS, &hw) < 0) {
		perror("hw_params");
		return 1;
	}

	/* Never stop on an overrun or underrun: nobody moves the data. */
	memset(&sw, 0, sizeof(sw));
	sw.tstamp_mode = SNDRV_PCM_TSTAMP_NONE;
	sw.period_step = 1;
	sw.avail_min = period;
	sw.start_threshold = capture ? 1 : period * periods;
	sw.stop_threshold = LONG_MAX;	/* beyond the boundary: never */
	sw.silence_threshold = 0;
	sw.silence_size = 0;
	if (ioctl(fd, SNDRV_PCM_IOCTL_SW_PARAMS, &sw) < 0) {
		perror("sw_params");
		return 1;
	}
	if (ioctl(fd, SNDRV_PCM_IOCTL_PREPARE) < 0) {
		perror("prepare");
		return 1;
	}

	if (capture) {
		if (ioctl(fd, SNDRV_PCM_IOCTL_START) < 0) {
			perror("start");
			return 1;
		}
	} else {
		/* One buffer of silence starts the stream. */
		size_t bytes = (size_t)period * periods * channels * (bits / 8);
		void *silence = calloc(1, bytes);

		if (!silence || write(fd, silence, bytes) < 0) {
			perror("write");
			return 1;
		}
		free(silence);
	}

	signal(SIGINT, stop);
	signal(SIGTERM, stop);
	pause();
	close(fd);
	return 0;
}
