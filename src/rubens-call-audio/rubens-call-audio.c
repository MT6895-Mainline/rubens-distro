// SPDX-License-Identifier: GPL-2.0-or-later
// Connect MD1 to the handset only while a cellular call is active.
#include "handset.h"

#include <errno.h>
#include <fcntl.h>
#include <gio/gio.h>
#include <glib-unix.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MM "org.freedesktop.ModemManager1"
#define CALL MM ".Call"
#define VOICE MM ".Modem.Voice"
#define CALL_ROOT "/org/freedesktop/ModemManager1/Call"
#define CA "org.mobian_project.CallAudio"
#define CA_PATH "/org/mobian_project/CallAudio"
#define ACTIVE 4 /* MM_CALL_STATE_ACTIVE */
#define SPEECH_FD 3 /* systemd OpenFile=/dev/ccci_aud:speech */

enum command {
    MIC_MUTE = 0x2f02,
    SPEECH_ON = 0x2f20,
    SPEECH_OFF = 0x2f21,
};

struct audio {
    GMainLoop *loop;
    GHashTable *active;
    GDBusProxy *controls;
    bool connecting;
    struct handset *route;
    bool muted;
    bool speaker;
};

/* MT6895 SpeechMessengerNormal. The 16-byte CCCI header carries either
 * a mailbox command or a length followed by a tagged speech payload.
 */
static int speech(enum command cmd, bool value)
{
    uint8_t packet[150] = { 0 };
    uint32_t header[] = {
        GUINT32_TO_LE(UINT32_MAX),
        GUINT32_TO_LE(((uint32_t)cmd << 16) | value),
        GUINT32_TO_LE(5),
        0,
    };
    size_t size = sizeof(header);
    ssize_t n;

    if (cmd == SPEECH_ON) {
        uint16_t tag[] = { GUINT16_TO_LE(0xa2a2), GUINT16_TO_LE(25), GUINT16_TO_LE(128) };
        uint8_t *info = packet + sizeof(header) + sizeof(tag);

        size = sizeof(packet);
        header[0] = 0;
        header[1] = GUINT32_TO_LE(size);
        header[3] = GUINT32_TO_LE(((uint32_t)cmd << 16) | (size - sizeof(header)));
        memcpy(packet + sizeof(header), tag, sizeof(tag));
        info[2] = 3;  /* 48 kHz */
        info[17] = 1; /* start with uplink muted */
        info[84] = 2; /* dual smart PA */
    }
    memcpy(packet, header, sizeof(header));
    /* CCCI has no TX wakeup for poll(). Retry only unsent packets, sharing
     * one deadline with the ACK and any intervening indications. */
    gint64 deadline = g_get_monotonic_time() + 500 * G_TIME_SPAN_MILLISECOND;
    for (;;) {
        gint64 left = deadline - g_get_monotonic_time();
        if (left <= 0)
            return -ETIMEDOUT;
        n = write(SPEECH_FD, packet, size);
        if (n >= 0)
            break;
        if (errno == EINTR)
            continue;
        if (errno != EAGAIN && errno != EBUSY)
            return -errno;
        g_usleep(MIN(left, 5 * G_TIME_SPAN_MILLISECOND));
    }
    if (n != (ssize_t)size)
        return -EIO;

    for (;;) {
        struct pollfd fd = { .fd = SPEECH_FD, .events = POLLIN };
        gint64 left = deadline - g_get_monotonic_time();
        uint32_t reply[1024];
        int rc;

        if (left <= 0)
            return -ETIMEDOUT;
        rc = poll(&fd, 1, (left + 999) / 1000);
        if (rc < 0 && errno == EINTR)
            continue;
        if (rc <= 0)
            return rc < 0 ? -errno : -ETIMEDOUT;
        if (!(fd.revents & POLLIN))
            return -EIO;
        n = read(SPEECH_FD, reply, sizeof(reply));
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0)
            return n < 0 ? -errno : -EIO;
        if (n == 16 && reply[0] == UINT32_MAX &&
            (GUINT32_FROM_LE(reply[2]) & 0xffff) == 4 &&
            (GUINT32_FROM_LE(reply[1]) >> 16) == (cmd | 0x8000))
            return (GUINT32_FROM_LE(reply[1]) & 0xffff) ? -EIO : 0;
    }
}

static void stop_route(struct audio *a)
{
    if (!a->route)
        return;
    if (speech(MIC_MUTE, true) < 0)
        g_warning("Could not mute MD1 before closing");
    if (speech(SPEECH_OFF, false) < 0)
        g_warning("MD1 did not acknowledge speech shutdown");
    handset_close(a->route);
    a->route = NULL;
}

static bool enabled(GDBusProxy *proxy, const char *name)
{
    g_autoptr(GVariant) v = g_dbus_proxy_get_cached_property(proxy, name);
    return v && g_variant_is_of_type(v, G_VARIANT_TYPE_UINT32) && g_variant_get_uint32(v) == 1;
}

static void update_controls(struct audio *a)
{
    g_autofree char *owner = NULL;
    bool muted, speaker;
    int rc;

    if (!a->route)
        return;
    if (a->controls)
        owner = g_dbus_proxy_get_name_owner(a->controls);
    muted = !owner || !enabled(a->controls, "MicState");
    speaker = owner && enabled(a->controls, "SpeakerState");
    if (muted != a->muted) {
        rc = speech(MIC_MUTE, muted);
        if (rc < 0)
            goto fail;
        a->muted = muted;
    }
    if (speaker != a->speaker) {
        rc = handset_set_speaker(a->route, speaker);
        if (rc < 0)
            goto fail;
        a->speaker = speaker;
    }
    return;

fail:
    g_warning("Cannot update call audio: %s", g_strerror(-rc));
    stop_route(a);
}

static void session_closed(struct audio *a)
{
    /* A desktop logout must not leave a live microphone or a stale proxy. */
    g_clear_object(&a->controls);
    update_controls(a);
}

static void controls_ready(GObject *source, GAsyncResult *res, gpointer data)
{
    struct audio *a = data;
    g_autoptr(GError) error = NULL;
    GDBusConnection *session;

    (void)source;
    a->connecting = false;
    a->controls = g_dbus_proxy_new_for_bus_finish(res, &error);
    if (!a->controls) {
        g_warning("CallAudio unavailable, keeping microphone muted: %s", error->message);
        return;
    }
    session = g_dbus_proxy_get_connection(a->controls);
    g_dbus_connection_set_exit_on_close(session, FALSE);
    g_signal_connect_swapped(session, "closed", G_CALLBACK(session_closed), a);
    g_signal_connect_swapped(a->controls, "g-properties-changed", G_CALLBACK(update_controls), a);
    g_signal_connect_swapped(a->controls, "notify::g-name-owner", G_CALLBACK(update_controls), a);
    update_controls(a);
}

static void set_call(struct audio *a, const char *path, bool active)
{
    int rc;

    if (!g_str_has_prefix(path, CALL_ROOT "/"))
        return;
    if (!active) {
        g_hash_table_remove(a->active, path);
        if (!g_hash_table_size(a->active))
            stop_route(a);
        return;
    }
    /* StateChanged can overlap CallAdded or the initial scan. */
    if (!g_hash_table_add(a->active, g_strdup(path)) || a->route)
        return;

    rc = handset_open(&a->route);
    if (rc < 0)
        goto fail;
    rc = speech(SPEECH_ON, false);
    if (rc < 0) {
        speech(SPEECH_OFF, false);
        handset_close(a->route);
        a->route = NULL;
        goto fail;
    }
    rc = speech(MIC_MUTE, true);
    if (rc < 0) {
        stop_route(a);
        goto fail;
    }
    a->muted = true;
    a->speaker = false;
    if (a->controls)
        update_controls(a);
    else if (!a->connecting) {
        /* Don't wait for a desktop session on boot, or block a hangup
         * behind D-Bus activation of the per-user callaudiod. */
        a->connecting = true;
        g_dbus_proxy_new_for_bus(G_BUS_TYPE_SESSION, G_DBUS_PROXY_FLAGS_NONE,
                                 NULL, CA, CA_PATH, CA, NULL, controls_ready, a);
    }
    return;
fail:
    g_warning("Cannot start call audio: %s", g_strerror(-rc));
}

static void read_call(struct audio *a, GDBusConnection *bus, const char *path)
{
    g_autoptr(GVariant) reply = g_dbus_connection_call_sync(
        bus, MM, path, "org.freedesktop.DBus.Properties", "Get",
        g_variant_new("(ss)", CALL, "State"), G_VARIANT_TYPE("(v)"),
        G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, NULL);
    g_autoptr(GVariant) state = NULL;

    if (!reply)
        return; /* already gone */
    g_variant_get(reply, "(v)", &state);
    if (g_variant_is_of_type(state, G_VARIANT_TYPE_INT32))
        set_call(a, path, g_variant_get_int32(state) == ACTIVE);
}

static void call_event(GDBusConnection *bus, const char *sender, const char *path,
                       const char *interface, const char *member, GVariant *args, gpointer data)
{
    struct audio *a = data;

    (void)sender;
    if (!strcmp(interface, CALL) && g_variant_is_of_type(args, G_VARIANT_TYPE("(iiu)"))) {
        gint32 state;
        g_variant_get_child(args, 1, "i", &state);
        set_call(a, path, state == ACTIVE);
    } else if (!strcmp(interface, VOICE) && g_variant_is_of_type(args, G_VARIANT_TYPE("(o)"))) {
        g_variant_get(args, "(&o)", &path);
        if (!strcmp(member, "CallAdded"))
            read_call(a, bus, path);
        else if (!strcmp(member, "CallDeleted"))
            set_call(a, path, false);
    }
}

/* On a service restart, recover existing calls without fetching unrelated
 * modem properties, SMS bodies or phone numbers. */
static void find_calls(GDBusConnection *bus, const char *name, const char *owner, gpointer data)
{
    g_autoptr(GVariant) reply = NULL;
    g_autoptr(GDBusNodeInfo) node = NULL;
    const char *xml;

    (void)name;
    reply = g_dbus_connection_call_sync(bus, owner, CALL_ROOT,
        "org.freedesktop.DBus.Introspectable", "Introspect", NULL,
        G_VARIANT_TYPE("(s)"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000, NULL, NULL);
    if (!reply)
        return;
    g_variant_get(reply, "(&s)", &xml);
    node = g_dbus_node_info_new_for_xml(xml, NULL);
    if (!node)
        return;
    for (size_t i = 0; node->nodes && node->nodes[i]; i++) {
        g_autofree char *path = g_strconcat(CALL_ROOT "/", node->nodes[i]->path, NULL);
        if (g_variant_is_object_path(path))
            read_call(data, bus, path);
    }
}

static void modem_gone(GDBusConnection *bus, const char *name, gpointer data)
{
    struct audio *a = data;
    (void)bus;
    (void)name;
    g_main_loop_quit(a->loop);
}

static gboolean quit(gpointer data)
{
    g_main_loop_quit(data);
    return G_SOURCE_REMOVE;
}

/* Drain unsolicited indications on the same main loop that owns speech(). */
static gboolean drain(gint fd, GIOCondition condition, gpointer data)
{
    uint8_t buf[4096];
    ssize_t n = read(fd, buf, sizeof(buf));

    if (!(condition & (G_IO_HUP | G_IO_ERR | G_IO_NVAL)) &&
        (n > 0 || (n < 0 && (errno == EINTR || errno == EAGAIN))))
        return G_SOURCE_CONTINUE;
    return quit(data);
}

int main(void)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(GDBusConnection) bus = NULL;
    g_autofree char *pid = g_strdup_printf("%d", getpid());
    struct audio a = { 0 };
    guint voice, state, watcher;
    int flags;

    if (g_strcmp0(g_getenv("LISTEN_PID"), pid) || g_strcmp0(g_getenv("LISTEN_FDS"), "1") ||
        g_strcmp0(g_getenv("LISTEN_FDNAMES"), "speech")) {
        g_printerr("Start using rubens-call-audio.service\n");
        return EXIT_FAILURE;
    }
    flags = fcntl(SPEECH_FD, F_GETFL);
    if (flags < 0 || fcntl(SPEECH_FD, F_SETFL, flags | O_NONBLOCK) < 0 ||
        fcntl(SPEECH_FD, F_SETFD, FD_CLOEXEC) < 0) {
        g_printerr("Cannot use speech descriptor: %s\n", g_strerror(errno));
        return EXIT_FAILURE;
    }
    bus = g_bus_get_sync(G_BUS_TYPE_SYSTEM, NULL, &error);
    if (!bus) {
        g_printerr("Cannot connect to system bus: %s\n", error->message);
        return EXIT_FAILURE;
    }
    g_dbus_connection_set_exit_on_close(bus, FALSE);
    a.loop = g_main_loop_new(NULL, FALSE);
    a.active = g_hash_table_new_full(g_str_hash, g_str_equal, g_free, NULL);
    state = g_dbus_connection_signal_subscribe(bus, MM, CALL, "StateChanged", NULL,
        NULL, G_DBUS_SIGNAL_FLAGS_NONE, call_event, &a, NULL);
    voice = g_dbus_connection_signal_subscribe(bus, MM, VOICE, NULL, NULL,
        NULL, G_DBUS_SIGNAL_FLAGS_NONE, call_event, &a, NULL);
    watcher = g_bus_watch_name_on_connection(bus, MM, G_BUS_NAME_WATCHER_FLAGS_NONE,
                                            find_calls, modem_gone, &a, NULL);
    g_unix_fd_add(SPEECH_FD, G_IO_IN | G_IO_HUP | G_IO_ERR, drain, a.loop);
    g_unix_signal_add(SIGTERM, quit, a.loop);
    g_unix_signal_add(SIGINT, quit, a.loop);
    g_main_loop_run(a.loop);

    stop_route(&a);
    g_bus_unwatch_name(watcher);
    g_dbus_connection_signal_unsubscribe(bus, state);
    g_dbus_connection_signal_unsubscribe(bus, voice);
    g_clear_object(&a.controls);
    g_hash_table_unref(a.active);
    g_main_loop_unref(a.loop);
    close(SPEECH_FD);
    return EXIT_SUCCESS;
}
