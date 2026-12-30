/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Extra registrations on the camera trial's private servicemanager. */

static bool extra_service_allowed(const char *target, const char *permission,
				  const struct service_audit *audit)
{
	if (!matches(getenv("SINOPIA_CAMERA_TRIAL"), "1"))
		return false;

	/* The stock provider and probe ask the AIDL manager about the declared
	 * stable-C passthrough before loading it. This grants no registration.
	 */
	if (matches(target, "u:object_r:hal_graphics_mapper_service:s0"))
		return matches(permission, "find") && audit && audit->peer &&
		       (audit->peer->uid == CAMERA_PROVIDER_UID || audit->peer->uid == CAMERA_LIST_UID);

	uid_t owner;
	if (matches(target, "u:object_r:hal_graphics_allocator_service:s0"))
		owner = CAMERA_ALLOCATOR_UID;
	else if (matches(target, "u:object_r:hal_camera_service:s0"))
		owner = CAMERA_PROVIDER_UID;
	else
		return false;

	return matches(permission, "find") ||
	       (matches(permission, "add") && audit && audit->peer && audit->peer->uid == owner);
}
