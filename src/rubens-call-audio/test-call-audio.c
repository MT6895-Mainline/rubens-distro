// SPDX-License-Identifier: GPL-2.0-or-later
// Native host test harness. The daemon uses the test buses and packet socket
// supplied by scripts/test-rubens-call-audio.py. No ALSA devices are opened.
#include <stdio.h>

#define main daemon_main
#include "rubens-call-audio.c"
#undef main

struct handset {
    bool open;
};

int handset_set_speaker(struct handset *route, bool enabled)
{
    g_assert_true(route->open);
    puts(enabled ? "profile stereo" : "profile handset");
    return 0;
}

int handset_open(struct handset **out)
{
    static struct handset mock;

    g_assert_false(mock.open);
    mock.open = true;
    *out = &mock;
    return handset_set_speaker(&mock, false);
}

void handset_close(struct handset *route)
{
    g_assert_true(route->open);
    route->open = false;
    puts("closed");
}

int main(void)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    return daemon_main();
}
