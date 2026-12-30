// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * Private, empty NDK gyroscope queue for one preview. AYH3 IRTA
 * requires registration even for a still. Leave polling to the stock
 * looper. No sensor service, callbacks, generated samples or device IO.
 */
#include <stdatomic.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

enum { GYROSCOPE = 4 };
static char manager, gyro, queue;
static atomic_int state;
enum { CLOSED, CREATED, REGISTERED };

void *ASensorManager_getInstanceForPackage(const char *package)
{
	/* Other listeners retain the trial's unavailable-manager result. */
	return package && !strcmp(package, "ExynosSensorInterface") ? &manager : NULL;
}

const void *ASensorManager_getDefaultSensor(void *owner, int type)
{
	return owner == &manager && type == GYROSCOPE ? &gyro : NULL;
}

void *ASensorManager_createEventQueue(void *owner, void *looper, int id,
				     int (*callback)(int, int, void *), void *data)
{
	int expected = CLOSED;
	if (owner != &manager || !looper || id != GYROSCOPE || !callback || !data ||
	    !atomic_compare_exchange_strong(&state, &expected, CREATED))
		return NULL;
	return &queue;
}

int ASensorEventQueue_registerSensor(void *handle, const void *sensor,
				     int32_t period_us, int64_t latency_us)
{
	int expected = CREATED;
	if (handle != &queue || sensor != &gyro || period_us <= 0 || latency_us != 0 ||
	    !atomic_compare_exchange_strong(&state, &expected, REGISTERED))
		return -1;
	static const char note[] = "trial gyro: empty queue registered\n";
	write(STDERR_FILENO, note, sizeof(note) - 1);
	return 0;
}

ssize_t ASensorEventQueue_getEvents(void *handle, void *events, size_t count)
{
	if (handle != &queue || !events || !count || atomic_load(&state) != REGISTERED)
		return -1;
	return 0;
}

int ASensorManager_destroyEventQueue(void *owner, void *handle)
{
	if (owner != &manager || handle != &queue || atomic_exchange(&state, CLOSED) == CLOSED)
		return -1;
	static const char note[] = "trial gyro: empty queue released\n";
	write(STDERR_FILENO, note, sizeof(note) - 1);
	return 0;
}
