// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * Local property, Binder and logging compatibility for the AYH3 trial.
 * The root contains no selinuxfs. All requests outside this trial are denied.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>

#include "radio-trial.h"

/* Android 15 init/property_service.cpp, passed to CheckMacPerms(). */
struct property_audit {
	const struct ucred *credentials;
	const char *name;
};

/* Leading fields of Android 15 servicemanager Access.cpp's audit data. */
struct service_peer {
	pid_t pid;
	uid_t uid;
};

struct service_audit {
	const struct service_peer *peer;
};

struct android_log_message;
typedef void (*android_logger)(const struct android_log_message *);

static const char trial_context[] = "u:r:sinopia_trial:s0";
static const char init_context[] = "u:r:init:s0";

enum role { ROLE_NONE, ROLE_INIT, ROLE_BINDER };

static bool matches(const char *actual, const char *expected)
{
	return actual && strcmp(actual, expected) == 0;
}

#ifdef SINOPIA_EXTRA_SERVICE_POLICY
#include SINOPIA_EXTRA_SERVICE_POLICY
#endif

static enum role process_role(void)
{
	const char *role = getenv("SINOPIA_SELINUX_ROLE");

	if (matches(role, "init"))
		return ROLE_INIT;
	if (matches(role, "binder"))
		return ROLE_BINDER;
	return ROLE_NONE;
}

static bool radio_trial(void)
{
	return matches(getenv("SINOPIA_RADIO_TRIAL"), "1");
}

static bool property_client(uid_t uid)
{
	#ifdef TEE_INIT
	return uid == 0 || uid == SYSTEM_UID;
#else
	return uid == 0 || (radio_trial() && uid == RADIO_UID);
#endif
}

/* Android liblog normally sends text to logdw. Redirect the vendor workers'
 * logger to stderr, whose open descriptor already goes to a private logfile.
 */
__attribute__((constructor))
static void setup_trial_logger(void)
{
	if (!matches(getenv("SINOPIA_RADIO_STDERR"), "1"))
		return;
	void (*set_logger)(android_logger) = dlsym(RTLD_DEFAULT, "__android_log_set_logger");
	android_logger logger = dlsym(RTLD_DEFAULT, "__android_log_stderr_logger");
	if (set_logger && logger)
		set_logger(logger);
}

int selinux_status_open(int fallback)
{
	(void)fallback;
	return process_role() == ROLE_BINDER ? 0 : -1;
}

int selinux_status_updated(void)
{
	return 0;
}

static int copy_sid(char **context, const char *sid)
{
	if (!context)
		return -1;
	*context = strdup(sid);
	return *context ? 0 : -1;
}

int getcon(char **context)
{
	return process_role() == ROLE_BINDER ? copy_sid(context, trial_context) : -1;
}

int getpidcon(pid_t pid, char **context)
{
	return process_role() == ROLE_BINDER && pid > 0 ? copy_sid(context, trial_context) : -1;
}

int getpeercon(int socket, char **context)
{
	struct ucred peer;
	socklen_t length = sizeof(peer);

	if (process_role() != ROLE_INIT ||
	    getsockopt(socket, SOL_SOCKET, SO_PEERCRED, &peer, &length) != 0 ||
	    length != sizeof(peer) || !property_client(peer.uid) || peer.pid <= 0)
		return -1;
	return copy_sid(context, peer.pid == getpid() ? init_context : trial_context);
}

int selinux_check_access(const char *source, const char *target,
			 const char *class, const char *permission, void *data)
{
	enum role role = process_role();

	if (role == ROLE_INIT && target && matches(class, "property_service") &&
	    matches(permission, "set")) {
		const struct property_audit *audit = data;

		if (!audit || !audit->credentials || !property_client(audit->credentials->uid) ||
		    !audit->name)
			return -1;
#ifdef TEE_INIT
		if (audit->credentials->uid == SYSTEM_UID &&
		    !(matches(getenv("TEE_LEVEL"), "tee-vault") &&
		      matches(audit->name, "vendor.security.vaultkeeper.native")) &&
		    !matches(audit->name, "vendor.tzdaemon") &&
		    !matches(audit->name, "vendor.tzts_daemon") &&
		    !matches(audit->name, "vendor.secureos.tzdaemon.version") &&
		    !matches(audit->name, "vendor.secureos.nwd_libs.version") &&
		    !matches(audit->name, "vendor.secureos.kernel.version"))
			return -1;
#endif
		if (matches(audit->name, "sys.powerctl") ||
		    strncmp(audit->name, "ctl.", 4) == 0)
			return -1;
		if (matches(source, trial_context) && audit->credentials->pid > 0)
			return 0;

		/* InitPropertySet and LoadProperties use kInitContext and a
		 * synthetic PID 1. The private socket gives that context only
		 * to a connection from init's own process.
		 */
		if (matches(source, init_context) && audit->credentials->uid == 0 &&
		    (audit->credentials->pid == 1 || audit->credentials->pid == getpid()))
			return 0;
	}
	if (role == ROLE_BINDER && matches(class, "service_manager") &&
	    (matches(source, trial_context) || matches(source, "kernel"))) {
		/* AYH3 uses this label for the single entry "manager". */
		if (matches(target, "u:object_r:service_manager_service:s0") &&
		    (matches(permission, "add") || matches(permission, "find")))
			return 0;
		if (matches(target, trial_context) && matches(permission, "list"))
			return 0;
		const struct service_audit *audit = data;

#ifdef SINOPIA_EXTRA_SERVICE_POLICY
		if (extra_service_allowed(target, permission, audit))
			return 0;
#endif

		if (radio_trial() && matches(target, "u:object_r:hal_radio_service:s0") &&
		    (matches(permission, "find") ||
		     (matches(permission, "add") && audit && audit->peer && audit->peer->uid == RADIO_UID)))
			return 0;
	}
	return -1;
}

/* The guest is supervised by bwrap and has no delegated cgroups. */
bool CgroupsAvailable(void)
{
	return false;
}
