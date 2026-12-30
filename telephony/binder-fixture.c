/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Synthetic Android 15 manager and radio service for a disposable binderfs. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/android/binder.h>
#include <linux/android/binderfs.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include "radio-aidl.h"
#include "binder-device.h"

#define PING_TRANSACTION 0x5f504e47u
#define SYST_HEADER 0x53595354u
#define QUERY_COUNT (sizeof(queries) / sizeof(queries[0]))
#define FIRST_RADIO_NODE 1u

struct parcel {
    unsigned char data[512];
    size_t size;
    binder_size_t object;
    bool has_object;
};

static int fd;
static bool radio, status_services, sim_absent, malformed;
static struct service_state {
    uint32_t response_handle;
    bool registered, read_sent, acknowledged;
} services[QUERY_COUNT];

static void require(bool ok, const char *what)
{
    if (!ok) {
        fprintf(stderr, "fixture: %s\n", what);
        exit(1);
    }
}

static void append(struct parcel *p, const void *value, size_t size)
{
    require(size <= sizeof(p->data) - p->size, "parcel overflow");
    memcpy(p->data + p->size, value, size);
    p->size += size;
}

static void u32(struct parcel *p, uint32_t value)
{
    append(p, &value, sizeof(value));
}

static void string16(struct parcel *p, const char *value)
{
    size_t length = strlen(value);
    u32(p, (uint32_t)length);
    for (size_t i = 0; i <= length; i++) {
        uint16_t ch = (unsigned char)value[i];
        append(p, &ch, sizeof(ch));
    }
    if (p->size % 4) {
        uint16_t padding = 0;
        append(p, &padding, sizeof(padding));
    }
}

static bool matches(const struct binder_transaction_data *tx, const struct parcel *request)
{
    return tx->data_size == request->size &&
        !memcmp((const void *)(uintptr_t)tx->data.ptr.buffer, request->data, request->size);
}

static void send_driver(uint32_t command, const void *payload)
{
    unsigned char buf[128];
    size_t bytes = _IOC_SIZE(command);
    require(bytes <= sizeof(buf) - sizeof(command), "driver write size");
    memcpy(buf, &command, sizeof(command));
    if (bytes) memcpy(buf + sizeof(command), payload, bytes);
    struct binder_write_read io = { .write_size = sizeof(command) + bytes,
                                   .write_buffer = (uintptr_t)buf };
    require(ioctl(fd, BINDER_WRITE_READ, &io) == 0 && io.write_consumed == io.write_size,
        "driver write failed");
}

static void transact(uint32_t command, uint32_t handle, uint32_t code, uint32_t flags,
                     const struct parcel *p)
{
    struct binder_transaction_data tx = {
        .target.handle = handle, .code = code, .flags = flags,
        .data_size = p->size, .offsets_size = p->has_object ? sizeof(p->object) : 0,
        .data.ptr.buffer = (uintptr_t)p->data, .data.ptr.offsets = (uintptr_t)&p->object
    };
    send_driver(command, &tx);
}

static void context_manager(const struct binder_transaction_data *tx)
{
    struct parcel reply = {0};
    if (tx->code == PING_TRANSACTION) {
        transact(BC_REPLY, 0, 0, 0, &reply);
        return;
    }
    struct parcel expected = {0};
    /* libbinder sets StrictMode bits separately. The following words are stable. */
    const void *payload = (const void *)(uintptr_t)tx->data.ptr.buffer;
    uint32_t strict;
    require(tx->data_size >= sizeof(strict), "missing StrictMode word");
    memcpy(&strict, payload, sizeof(strict));
    u32(&expected, strict);
    u32(&expected, UINT32_MAX);
    u32(&expected, SYST_HEADER);
    string16(&expected, MANAGER_DESCRIPTOR);
    require(!(tx->flags & TF_ONE_WAY), "manager transaction flags");
    u32(&reply, 0);
    if (tx->code == 4) {
        u32(&expected, 15);
        require(matches(tx, &expected), "listServices request payload");
        u32(&reply, malformed ? 3 : status_services ? 4 : radio ? 2 : 1);
        string16(&reply, "manager");
        for (size_t i = 0; i < QUERY_COUNT; i++) {
            if (i == MODEM ? radio : status_services) {
                char name[128];
                snprintf(name, sizeof(name), "%s/slot1", queries[i].descriptor);
                string16(&reply, name);
            }
        }
    } else {
        require(tx->code == 2, "unexpected manager transaction");
        size_t service;
        for (service = 0; service < QUERY_COUNT; service++) {
            if (!(service == MODEM ? radio : status_services)) continue;
            struct parcel request = expected;
            char name[128];
            snprintf(name, sizeof(name), "%s/slot1", queries[service].descriptor);
            string16(&request, name);
            if (matches(tx, &request)) break;
        }
        require(service < QUERY_COUNT, "checkService request payload");
        struct flat_binder_object object = {
            .hdr.type = BINDER_TYPE_BINDER,
            .binder = FIRST_RADIO_NODE + service, .cookie = FIRST_RADIO_NODE + service
        };
        reply.object = reply.size;
        reply.has_object = true;
        append(&reply, &object, sizeof(object));
        u32(&reply, 0x3f);
    }
    transact(BC_REPLY, 0, 0, 0, &reply);
}

static uint32_t register_callbacks(const struct binder_transaction_data *tx, size_t header_size)
{
    const size_t count = 2;
    const size_t object_size = sizeof(struct flat_binder_object) + sizeof(uint32_t);
    binder_size_t offsets[2];
    require(tx->offsets_size == sizeof(offsets) && tx->data_size == header_size + count * object_size,
        "callback parcel size");
    memcpy(offsets, (const void *)(uintptr_t)tx->data.ptr.offsets, sizeof(offsets));
    const unsigned char *data = (const void *)(uintptr_t)tx->data.ptr.buffer;
    uint32_t handles[2];
    for (size_t i = 0; i < count; i++) {
        struct flat_binder_object object;
        uint32_t stability;
        require(offsets[i] == header_size + i * object_size, "callback parcel offsets");
        memcpy(&object, data + offsets[i], sizeof(object));
        memcpy(&stability, data + offsets[i] + sizeof(object), sizeof(stability));
        require(object.hdr.type == BINDER_TYPE_HANDLE && stability == 0x3f, "callback Binder ABI");
        handles[i] = object.handle;
        send_driver(BC_ACQUIRE, &handles[i]);
    }
    require(handles[0] != handles[1], "two distinct callback objects expected");
    return handles[0];
}

static void radio_service(const struct binder_transaction_data *tx, size_t service)
{
    const struct query *query = &queries[service];
    struct service_state *state = &services[service];
    struct parcel reply = {0};
    if (tx->code == INTERFACE_TRANSACTION) {
        string16(&reply, query->descriptor);
        transact(BC_REPLY, 0, 0, 0, &reply);
        return;
    }
    const unsigned char *data = (const void *)(uintptr_t)tx->data.ptr.buffer;
    uint32_t strict;
    require(tx->data_size >= sizeof(strict), "missing radio request payload");
    memcpy(&strict, data, sizeof(strict));
    struct parcel header = {0};
    u32(&header, strict);
    u32(&header, UINT32_MAX);
    u32(&header, SYST_HEADER);
    string16(&header, query->descriptor);
    require(tx->data_size >= header.size && !memcmp(data, header.data, header.size),
        "radio token");
    if (tx->code == GET_INTERFACE_VERSION || tx->code == GET_INTERFACE_HASH) {
        require(!(tx->flags & TF_ONE_WAY) && matches(tx, &header), "metadata request");
        u32(&reply, 0);
        if (tx->code == GET_INTERFACE_VERSION) u32(&reply, RADIO_AIDL_VERSION);
        else string16(&reply, query->hash);
        transact(BC_REPLY, 0, 0, 0, &reply);
        return;
    }
    require(tx->flags & TF_ONE_WAY, "expected one-way radio request");
    if (tx->code == query->register_callbacks) {
        require(!state->registered, "callback registration repeated");
        state->response_handle = register_callbacks(tx, header.size);
        state->registered = true;
    } else if (tx->code == query->request) {
        require(state->registered && !state->read_sent &&
                tx->data_size == header.size + sizeof(uint32_t), "expected a single read");
        uint32_t serial;
        memcpy(&serial, data + header.size, sizeof(serial));
        u32(&reply, 0);
        u32(&reply, UINT32_MAX);
        u32(&reply, SYST_HEADER);
        char response[128];
        snprintf(response, sizeof(response), "%sResponse", query->descriptor);
        string16(&reply, response);
        u32(&reply, 1); /* present RadioResponseInfo */
        u32(&reply, 16); /* parcelable size includes the size word */
        u32(&reply, 2); /* SOLICITED_ACK_EXP */
        u32(&reply, serial);
        u32(&reply, 0);
        if (service == MODEM) {
            string16(&reply, "fixture-private-payload-synthetic-value");
        } else if (service == DATA) {
            u32(&reply, sim_absent ? 0 : 1);
            if (!sim_absent) {
                u32(&reply, 1);
                u32(&reply, 24);
                u32(&reply, 0); /* cause */
                u32(&reply, 0); /* suggested retry time, a 64-bit zero */
                u32(&reply, 0);
                u32(&reply, 817); /* synthetic CID, never printed */
                u32(&reply, 2); /* active */
            }
        } else {
            u32(&reply, 1);
            u32(&reply, 8);
            u32(&reply, sim_absent ? 0 : 1); /* absent/present or not-registered/home */
        }
        transact(BC_TRANSACTION, state->response_handle, query->response, TF_ONE_WAY, &reply);
        state->read_sent = true;
    } else {
        require(tx->code == query->ack && state->read_sent && !state->acknowledged &&
                matches(tx, &header), "unexpected acknowledgement or radio request");
        state->acknowledged = true;
        printf("%s read and acknowledgement verified\n", query->label);
        fflush(stdout);
    }
}

static void serve(void)
{
    unsigned char buffer[4096];
    struct binder_write_read io = { .read_size = sizeof(buffer), .read_buffer = (uintptr_t)buffer };
    send_driver(BC_ENTER_LOOPER, NULL);
    puts("ready");
    fflush(stdout);
    for (;;) {
        io.read_consumed = 0;
        if (ioctl(fd, BINDER_WRITE_READ, &io) < 0 && errno == EINTR) continue;
        require(io.read_consumed > 0, "driver read failed");
        for (size_t i = 0; i < io.read_consumed;) {
            uint32_t code;
            require(io.read_consumed - i >= sizeof(code), "truncated driver command");
            memcpy(&code, buffer + i, sizeof(code));
            i += sizeof(code);
            require(io.read_consumed - i >= _IOC_SIZE(code), "truncated driver payload");
            if (code == BR_TRANSACTION) {
                struct binder_transaction_data tx;
                memcpy(&tx, buffer + i, sizeof(tx));
                if (tx.cookie >= FIRST_RADIO_NODE && tx.cookie < FIRST_RADIO_NODE + QUERY_COUNT)
                    radio_service(&tx, tx.cookie - FIRST_RADIO_NODE);
                else
                    context_manager(&tx);
                send_driver(BC_FREE_BUFFER, &tx.data.ptr.buffer);
            } else if (code == BR_INCREFS || code == BR_ACQUIRE) {
                send_driver(code == BR_INCREFS ? BC_INCREFS_DONE : BC_ACQUIRE_DONE, buffer + i);
            } else {
                require(code == BR_NOOP || code == BR_TRANSACTION_COMPLETE ||
                        code == BR_RELEASE || code == BR_DECREFS, "unexpected driver reply");
            }
            i += _IOC_SIZE(code);
        }
    }
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "--allocate")) {
        struct binderfs_device device = { .name = "binder" };
        fd = open(argv[2], O_RDWR | O_CLOEXEC);
        require(fd >= 0 && ioctl(fd, BINDER_CTL_ADD, &device) == 0, "node allocation failed");
        return 0;
    }
    require(argc >= 2, "usage: binder-fixture BINDER [radio|status|absent|malformed] ...");
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "radio")) radio = true;
        else if (!strcmp(argv[i], "malformed")) malformed = true;
        else if (!strcmp(argv[i], "status")) status_services = true;
        else if (!strcmp(argv[i], "absent")) sim_absent = true;
        else require(false, "unknown fixture option");
    }
    fd = open(argv[1], O_RDWR | O_CLOEXEC);
    struct statfs fs;
    require(fd >= 0 && fstatfs(fd, &fs) == 0 && binderfs_magic(fs.f_type),
        "fixture needs private binderfs");
    require(mmap(NULL, 1024 * 1024, PROT_READ, MAP_PRIVATE, fd, 0) != MAP_FAILED,
        "binder mmap failed");
    int manager = 0;
    if (ioctl(fd, BINDER_SET_CONTEXT_MGR, &manager) < 0) {
        perror("fixture: BINDER_SET_CONTEXT_MGR");
        return 1;
    }
    serve();
}
