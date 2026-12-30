# SPDX-License-Identifier: GPL-3.0-or-later
# shellcheck shell=sh
# shellcheck disable=SC2034 # Sourced by the image builder and host tools.
# Fixed /24 for the point-to-point USB link. The tablet leases one address.
USB_PREFIX=172.16.42
USB_ADDRESS=$USB_PREFIX.1
USB_PEER=$USB_PREFIX.2
USB_NETMASK=255.255.255.0
