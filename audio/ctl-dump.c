// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * ctl-dump [control device]: print every control of a sound card, one per line, as
 * "name=value[,value...]". Enumerated controls print the name of the chosen item.
 *
 * One static program, so that the same output can be taken under Android and under Linux
 * and compared with diff. Default device: /dev/snd/controlC0.
 */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sound/asound.h>

int main(int argc, char **argv)
{
	const char *path = argc > 1 ? argv[1] : "/dev/snd/controlC0";
	struct snd_ctl_elem_list list;
	struct snd_ctl_elem_id *ids;
	unsigned int i, j;
	int fd = open(path, O_RDONLY);

	if (fd < 0) {
		perror(path);
		return 1;
	}
	memset(&list, 0, sizeof(list));
	if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0) {
		perror("list");
		return 1;
	}
	ids = calloc(list.count, sizeof(*ids));
	list.space = list.count;
	list.pids = ids;
	if (!ids || ioctl(fd, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0) {
		perror("list");
		return 1;
	}
	for (i = 0; i < list.used; i++) {
		struct snd_ctl_elem_info info;
		struct snd_ctl_elem_value value;

		memset(&info, 0, sizeof(info));
		info.id = ids[i];
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &info) < 0)
			continue;
		printf("%s", (char *)info.id.name);
		if (info.id.index)
			printf("#%u", info.id.index);
		printf("=");
		memset(&value, 0, sizeof(value));
		value.id = ids[i];
		if (!(info.access & SNDRV_CTL_ELEM_ACCESS_READ) ||
		    ioctl(fd, SNDRV_CTL_IOCTL_ELEM_READ, &value) < 0) {
			printf("?\n");
			continue;
		}
		for (j = 0; j < info.count; j++) {
			if (j)
				printf(",");
			switch (info.type) {
			case SNDRV_CTL_ELEM_TYPE_BOOLEAN:
			case SNDRV_CTL_ELEM_TYPE_INTEGER:
				printf("%ld", value.value.integer.value[j]);
				break;
			case SNDRV_CTL_ELEM_TYPE_INTEGER64:
				printf("%lld", value.value.integer64.value[j]);
				break;
			case SNDRV_CTL_ELEM_TYPE_ENUMERATED: {
				struct snd_ctl_elem_info item = info;

				item.value.enumerated.item = value.value.enumerated.item[j];
				if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &item) < 0)
					printf("%u", value.value.enumerated.item[j]);
				else
					printf("%s", item.value.enumerated.name);
				break;
			}
			case SNDRV_CTL_ELEM_TYPE_BYTES:
				if (j < 32)
					printf("%02x", value.value.bytes.data[j]);
				else {
					printf("...");
					j = info.count;
				}
				break;
			default:
				printf("?");
				j = info.count;
			}
		}
		printf("\n");
	}
	return 0;
}
