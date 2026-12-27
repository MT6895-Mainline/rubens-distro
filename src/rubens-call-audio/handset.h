// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once

#include <stdbool.h>

struct handset;

/* Open the handset route with the earpiece selected. On error all changed
 * controls are restored and *out remains NULL. Errors are negative errno.
 */
int handset_open(struct handset **out);
int handset_set_speaker(struct handset *route, bool enabled);
void handset_close(struct handset *route);
