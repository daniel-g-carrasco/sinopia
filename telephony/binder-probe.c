/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Inspect a private Android 15 radio Binder. See docs/telephony-bridge.md. */
#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#include <gbinder.h>
#include <gutil_log.h>

#include "radio-aidl.h"
#include "binder-device.h"

#define SERVICE_SLOT1 "/slot1"
#define SERVICE_SLOT2 "/slot2"
#define HASH_LENGTH 40
#define SOLICITED_ACK_EXP 2

static const char *const other_radio[] = {
    RADIO_PREFIX "config.IRadioConfig",
    RADIO_PREFIX "ims.IRadioIms",
    RADIO_PREFIX "ims.media.IImsMedia",
    RADIO_PREFIX "messaging.IRadioMessaging",
    RADIO_PREFIX "sap.ISap",
    RADIO_PREFIX "voice.IRadioVoice",
};

struct callback {
    const struct query *query;
    const char *response_iface;
    const char *indication_iface;
    GMainLoop *loop;
    gint32 serial;
    gint32 error;
    gint32 value;
    gint32 active;
    gint32 dormant;
    bool received;
    bool valid;
    bool ack;
};

static void deadline(int sig)
{
    static const char message[] = "Binder operation timed out\n";
    (void)sig;
    ssize_t ignored = write(STDERR_FILENO, message, sizeof(message) - 1);
    (void)ignored;
    _exit(124);
}

static bool service_is(const char *name, const char *descriptor, const char *slot)
{
    return g_str_has_prefix(name, descriptor) &&
        !strcmp(name + strlen(descriptor), slot);
}

static const char *radio_descriptor(const char *name)
{
    const char *slot = strchr(name, '/');
    if (!slot || (strcmp(slot, SERVICE_SLOT1) && strcmp(slot, SERVICE_SLOT2) &&
                  strcmp(slot, "/default")))
        return NULL;
    for (size_t i = 0; i < G_N_ELEMENTS(queries); i++)
        if (service_is(name, queries[i].descriptor, slot))
            return queries[i].descriptor;
    for (size_t i = 0; i < G_N_ELEMENTS(other_radio); i++)
        if (service_is(name, other_radio[i], slot))
            return other_radio[i];
    return NULL;
}

static bool read_status(GBinderReader *reader, GBinderRemoteReply *reply)
{
    gint32 exception;
    gbinder_remote_reply_init_reader(reply, reader);
    return reply && gbinder_reader_read_int32(reader, &exception) && exception == 0;
}

static bool inspect(GBinderClient *client, const char *descriptor, gint32 *version,
                    char hash[HASH_LENGTH + 1])
{
    int status;
    GBinderRemoteReply *reply = gbinder_client_transact_sync_reply(client,
        INTERFACE_TRANSACTION, NULL, &status);
    char *remote = gbinder_remote_reply_read_string16(reply);
    bool match = status == 0 && remote && !strcmp(descriptor, remote);
    g_free(remote);
    gbinder_remote_reply_unref(reply);
    if (!match) {
        puts("  descriptor unavailable or mismatched");
        return false;
    }
    printf("  descriptor=%s\n", descriptor);

    GBinderReader reader;
    reply = gbinder_client_transact_sync_reply(client, GET_INTERFACE_VERSION, NULL, &status);
    bool version_ok = status == 0 && read_status(&reader, reply) &&
        gbinder_reader_read_int32(&reader, version) && *version > 0 &&
        gbinder_reader_at_end(&reader);
    gbinder_remote_reply_unref(reply);
    if (version_ok)
        printf("  version=%d\n", *version);
    else
        puts("  version unavailable");

    reply = gbinder_client_transact_sync_reply(client, GET_INTERFACE_HASH, NULL, &status);
    gsize length = 0;
    const gunichar2 *text = status == 0 && read_status(&reader, reply) ?
        gbinder_reader_read_string16_utf16(&reader, &length) : NULL;
    bool hash_ok = text && length == HASH_LENGTH && gbinder_reader_at_end(&reader);
    for (size_t i = 0; hash_ok && i < HASH_LENGTH; i++) {
        hash_ok = text[i] < 128 && g_ascii_isxdigit((char)text[i]);
        hash[i] = (char)text[i];
    }
    gbinder_remote_reply_unref(reply);
    if (hash_ok)
        printf("  hash=%s\n", hash);
    else
        puts("  hash unavailable");
    return version_ok && hash_ok;
}

static bool parcel_int(GBinderReader *reader, gint32 *value)
{
    GBinderReader parcel;
    if (!gbinder_reader_start_parcelable(reader, &parcel, NULL))
        return false;
    bool valid = gbinder_reader_read_int32(&parcel, value);
    gbinder_reader_finish_parcelable(&parcel);
    return valid;
}

static bool response_value(struct callback *call, GBinderReader *reader)
{
    if (call->query == &queries[MODEM]) {
        const gunichar2 *value;
        gsize length;
        if (!gbinder_reader_read_nullable_string16_utf16(reader, &value, &length))
            return false;
        call->value = value && length > 0;
        return true;
    }
    if (call->query != &queries[DATA])
        return parcel_int(reader, &call->value);
    if (!gbinder_reader_read_int32(reader, &call->value) ||
        call->value < 0 || call->value > 256)
        return false;
    for (gint32 i = 0; i < call->value; i++) {
        GBinderReader entry;
        gint32 state;
        if (!gbinder_reader_start_parcelable(reader, &entry, NULL))
            return false;
        bool valid = gbinder_reader_read_int32(&entry, NULL) && /* cause */
            gbinder_reader_read_int64(&entry, NULL) && /* suggested retry time */
            gbinder_reader_read_int32(&entry, NULL) && /* context ID */
            gbinder_reader_read_int32(&entry, &state) && state >= 0 && state <= 2;
        gbinder_reader_finish_parcelable(&entry);
        if (!valid)
            return false;
        call->active += state == 2;
        call->dormant += state == 1;
    }
    return true;
}

static void print_result(const struct callback *call, const char *slot)
{
    static const char *const card[] = { "absent", "present", "error", "restricted" };
    static const char *const registration[] = {
        "not-registered", "home", "searching", "denied", "unknown", "roaming"
    };
    guint32 value = (guint32)call->value;
    const char *result = "unknown";
    if (call->query == &queries[DATA]) {
        printf("%s data-calls: total=%u active=%d dormant=%d\n", slot, value,
            call->active, call->dormant);
        return;
    }
    if (call->query == &queries[MODEM])
        result = value ? "present" : "empty";
    else if (call->query == &queries[SIM] && value < G_N_ELEMENTS(card))
        result = card[value];
    else if (call->query == &queries[NETWORK] && value < G_N_ELEMENTS(registration))
        result = registration[value];
    printf("%s %s: %s\n", slot, call->query->label, result);
}

static GBinderLocalReply *on_callback(GBinderLocalObject *obj, GBinderRemoteRequest *req,
                                     guint code, guint flags, int *status, void *data)
{
    struct callback *call = data;
    const char *iface = gbinder_remote_request_interface(req);
    bool response = !g_strcmp0(iface, call->response_iface);
    *status = 0;
    if (!response && g_strcmp0(iface, call->indication_iface)) {
        *status = -ENOSYS;
        return NULL;
    }
    if (!(flags & GBINDER_TX_FLAG_ONEWAY)) {
        if (code != GET_INTERFACE_HASH && code != GET_INTERFACE_VERSION) {
            *status = -ENOSYS;
            return NULL;
        }
        GBinderLocalReply *reply = gbinder_local_object_new_reply(obj);
        gbinder_local_reply_append_int32(reply, 0);
        if (code == GET_INTERFACE_VERSION)
            gbinder_local_reply_append_int32(reply, RADIO_AIDL_VERSION);
        else
            gbinder_local_reply_append_string16(reply, call->query->hash);
        return reply;
    }
    /* Indications can contain subscriber or network data. Do not decode them. */
    if (!response || code != call->query->response || call->received)
        return NULL;
    GBinderReader reader, info;
    gint32 type, serial;
    gbinder_remote_request_init_reader(req, &reader);
    if (!gbinder_reader_start_parcelable(&reader, &info, NULL))
        return NULL;
    bool ours = gbinder_reader_read_int32(&info, &type) &&
        gbinder_reader_read_int32(&info, &serial) && serial == call->serial;
    bool header_ok = ours && gbinder_reader_read_int32(&info, &call->error);
    gbinder_reader_finish_parcelable(&info);
    if (ours) {
        call->ack = type == SOLICITED_ACK_EXP;
        call->received = true;
        call->valid = header_ok && (type == 0 || type == SOLICITED_ACK_EXP) &&
            (call->error || (response_value(call, &reader) && gbinder_reader_at_end(&reader)));
        g_main_loop_quit(call->loop);
    }
    return NULL;
}

static bool read_radio(GBinderServiceManager *manager, GBinderClient *client,
                       const struct query *query, const char *slot, gint32 serial)
{
    g_autofree char *response = g_strconcat(query->descriptor, "Response", NULL);
    g_autofree char *indication = g_strconcat(query->descriptor, "Indication", NULL);
    struct callback call = { .query = query, .response_iface = response,
        .indication_iface = indication, .loop = g_main_loop_new(NULL, FALSE), .serial = serial };
    GBinderLocalObject *rs = gbinder_servicemanager_new_local_object(manager,
        response, on_callback, &call);
    GBinderLocalObject *ind = gbinder_servicemanager_new_local_object(manager,
        indication, on_callback, &call);
    bool sent = false;
    if (rs && ind) {
        gbinder_local_object_set_stability(rs, GBINDER_STABILITY_VINTF);
        gbinder_local_object_set_stability(ind, GBINDER_STABILITY_VINTF);
        GBinderLocalRequest *req = gbinder_client_new_request(client);
        gbinder_local_request_append_local_object(req, rs);
        gbinder_local_request_append_local_object(req, ind);
        int status = gbinder_client_transact_sync_oneway(client, query->register_callbacks, req);
        gbinder_local_request_unref(req);
        if (!status) {
            req = gbinder_client_new_request(client);
            gbinder_local_request_append_int32(req, serial);
            sent = gbinder_client_transact_sync_oneway(client, query->request, req) == 0;
            gbinder_local_request_unref(req);
        }
    }
    if (sent && !call.received)
        g_main_loop_run(call.loop);
    bool ack_ok = !call.ack || gbinder_client_transact_sync_oneway(client, query->ack, NULL) == 0;
    gbinder_local_object_drop(rs);
    gbinder_local_object_drop(ind);
    g_main_loop_unref(call.loop);
    if (!call.valid || !ack_ok) {
        printf("%s %s: callback failed\n", slot, query->label);
        return false;
    }
    if (call.error) {
        printf("%s %s: radio returned an error\n", slot, query->label);
        return false;
    }
    print_result(&call, slot);
    return true;
}

int main(int argc, char **argv)
{
    const char *slot = NULL;
    bool list_only = false;
    int arg = 1;
    if (arg < argc && !strcmp(argv[arg], "--list")) {
        list_only = true;
        arg++;
    } else if (arg + 1 < argc && !strcmp(argv[arg], "--status")) {
        if (!strcmp(argv[arg + 1], "slot1")) slot = SERVICE_SLOT1;
        if (!strcmp(argv[arg + 1], "slot2")) slot = SERVICE_SLOT2;
        if (!slot) goto usage;
        arg += 2;
    }
    if (arg != argc - 1) goto usage;
    if (setrlimit(RLIMIT_CORE, &(struct rlimit){0, 0}) < 0) {
        fputs("Could not disable core dumps\n", stderr);
        return 1;
    }
    gutil_log_func2 = NULL;
    setvbuf(stdout, NULL, _IOLBF, 0);
    struct stat st;
    struct statfs fs;
    if (stat(argv[arg], &st) || !S_ISCHR(st.st_mode) || statfs(argv[arg], &fs) ||
        !binderfs_magic(fs.f_type)) {
        fputs("Expected a binderfs character device\n", stderr);
        return 2;
    }
    struct sigaction action = { .sa_handler = deadline };
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGALRM, &action, NULL) < 0)
        return 1;
    alarm(20);
    GBinderServiceManager *manager = gbinder_servicemanager_new2(argv[arg], "aidl3", "aidl3");
    char **names = gbinder_servicemanager_wait(manager, 1500) ?
        gbinder_servicemanager_list_sync(manager) : NULL;
    bool ok = names != NULL;
    if (!ok) {
        fputs("Could not list services on the selected Android 15 protocol\n", stderr);
    } else {
        printf("Services: %u\n", g_strv_length(names));
        unsigned unknown = 0, radio = 0;
        GBinderClient *selected[G_N_ELEMENTS(queries)] = { NULL };
        const char *selected_slot = slot;
        for (char **name = names; *name; name++) {
            const char *descriptor = radio_descriptor(*name);
            if (!strcmp(*name, "manager")) {
                puts("manager");
                continue;
            }
            if (!descriptor) {
                if (g_str_has_prefix(*name, RADIO_PREFIX)) {
                    puts("Radio service: unrecognized name withheld");
                    radio++;
                    ok = false;
                } else {
                    unknown++;
                }
                continue;
            }
            radio++;
            puts(*name);
            int status;
            GBinderRemoteObject *object = gbinder_servicemanager_get_service_sync(manager, *name, &status);
            if (!object || status) {
                puts("  lookup failed");
                ok = false;
                continue;
            }
            GBinderClient *client = gbinder_client_new(object, descriptor);
            gint32 version = 0;
            char hash[HASH_LENGTH + 1] = "";
            bool inspected = inspect(client, descriptor, &version, hash);
            ok &= inspected;
            for (size_t i = 0; !list_only && inspected && i < G_N_ELEMENTS(queries); i++) {
                if (queries[i].descriptor != descriptor || (slot && !service_is(*name, descriptor, slot)) ||
                    (slot ? i == MODEM : i != MODEM))
                    continue;
                const char *instance = strchr(*name, '/');
                if (strcmp(instance, SERVICE_SLOT1) && strcmp(instance, SERVICE_SLOT2))
                    continue;
                if (version != RADIO_AIDL_VERSION || strcmp(hash, queries[i].hash)) {
                    printf("  no callback installed for unrecognized V3 %s ABI\n", queries[i].label);
                    continue;
                }
                if (!selected[i] || (!slot && !strcmp(instance, SERVICE_SLOT1))) {
                    gbinder_client_unref(selected[i]);
                    selected[i] = gbinder_client_ref(client);
                    selected_slot = instance;
                }
            }
            gbinder_client_unref(client);
        }
        printf("Other service names withheld: %u\n", unknown);
        if (!radio) puts("No radio services");
        for (size_t i = 0; i < G_N_ELEMENTS(queries); i++) {
            if (selected[i]) {
                ok &= read_radio(manager, selected[i], &queries[i], selected_slot + 1, g_random_int_range(1, G_MAXINT32));
                gbinder_client_unref(selected[i]);
            } else if ((slot && i != MODEM) || (!list_only && !slot && i == MODEM && radio)) {
                printf("%s: matching V3 service unavailable\n", queries[i].label);
                ok = false;
            }
        }
    }
    g_strfreev(names);
    gbinder_servicemanager_unref(manager);
    return ok ? 0 : 1;
usage:
    fputs("Usage: binder-probe [--list | --status slot1|slot2] BINDER\n", stderr);
    return 2;
}
