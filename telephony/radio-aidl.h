/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef SINOPIA_RADIO_AIDL_H
#define SINOPIA_RADIO_AIDL_H

/* Android 15's Binder metadata and frozen radio V3 transaction numbers. */
#define INTERFACE_TRANSACTION 0x5f4e5446u
#define GET_INTERFACE_HASH 0x00fffffeu
#define GET_INTERFACE_VERSION 0x00ffffffu
#define MANAGER_DESCRIPTOR "android.os.IServiceManager"
#define RADIO_PREFIX "android.hardware.radio."
#define MODEM_DESCRIPTOR RADIO_PREFIX "modem.IRadioModem"
#define MODEM_HASH "8586a5528f0085c15cff4b6628f1b8153aca29ad"
#define RADIO_AIDL_VERSION 3
#define MODEM_GET_BASEBAND 2
#define MODEM_BASEBAND_RESPONSE 3
#define MODEM_ACK 13
#define MODEM_SET_CALLBACKS 17

enum radio_family { MODEM, SIM, NETWORK, DATA };

/* An explicit table keeps the wire allowlist and the printable names together. */
static const struct query {
    const char *descriptor;
    const char *label;
    const char *hash;
    unsigned int register_callbacks, request, response, ack;
} queries[] = {
    [MODEM] = {MODEM_DESCRIPTOR, "baseband", MODEM_HASH, MODEM_SET_CALLBACKS,
     MODEM_GET_BASEBAND, MODEM_BASEBAND_RESPONSE, MODEM_ACK},
    [SIM] = {RADIO_PREFIX "sim.IRadioSim", "sim", "ea7be3035be8d4869237a6478d2e0bb0efcc1e87",
     28, 9, 10, 20},
    [NETWORK] = {RADIO_PREFIX "network.IRadioNetwork", "registration", "c45c122528c07c449ea08f6eacaace17bb7abc38",
     28, 7, 8, 16},
    [DATA] = {RADIO_PREFIX "data.IRadioData", "data-calls", "cd8913a3f9d39f1cc0a5fcf9e90257be94ec38df",
     12, 4, 5, 7},
};

#endif
