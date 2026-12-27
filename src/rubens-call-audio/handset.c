// SPDX-License-Identifier: GPL-2.0-or-later
// Rubens MD1 speech uses PCM 2 for the modem, I2S3 for the smart amps and
// ADDA for the microphone. No samples are copied through the host process.
#include "handset.h"

#include <alsa/asoundlib.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CARD "hw:mt6895mt6368"
#define SPEECH_DEVICE 3

static const char *const controls[] = {
    "Right TFA Profile",
    "I2S3_CH1 PCM_2_CAP_CH1",
    "I2S3_CH2 PCM_2_CAP_CH1",
    "PCM_2_PB_CH1 ADDA_UL_CH1",
};
#define N_CONTROLS (sizeof(controls) / sizeof(controls[0]))

struct handset {
    snd_ctl_t *ctl;
    snd_pcm_t *capture;
    snd_pcm_t *playback;
    snd_ctl_elem_value_t *saved[N_CONTROLS];
    unsigned int profile[2]; /* earpiece, speaker */
    size_t applied;
};

static int save_control(struct handset *h, size_t index)
{
    snd_ctl_elem_info_t *info;
    snd_ctl_elem_value_t *value;
    int rc;

    snd_ctl_elem_info_alloca(&info);
    snd_ctl_elem_info_set_interface(info, SND_CTL_ELEM_IFACE_MIXER);
    snd_ctl_elem_info_set_name(info, controls[index]);
    rc = snd_ctl_elem_info(h->ctl, info);
    if (rc < 0)
        return rc;
    if (snd_ctl_elem_info_get_count(info) != 1 ||
        snd_ctl_elem_info_get_type(info) != (index ? SND_CTL_ELEM_TYPE_BOOLEAN :
                                                      SND_CTL_ELEM_TYPE_ENUMERATED))
        return -EINVAL;
    if (!index) {
        bool found[2] = { false, false };
        for (unsigned int i = 0; i < snd_ctl_elem_info_get_items(info); i++) {
            snd_ctl_elem_info_set_item(info, i);
            rc = snd_ctl_elem_info(h->ctl, info);
            if (rc < 0)
                return rc;
            const char *name = snd_ctl_elem_info_get_item_name(info);
            if (!strcmp(name, "handset")) {
                h->profile[0] = i;
                found[0] = true;
            } else if (!strcmp(name, "stereo")) {
                h->profile[1] = i;
                found[1] = true;
            }
        }
        if (!found[0] || !found[1])
            return -ENOENT;
    }
    rc = snd_ctl_elem_value_malloc(&value);
    if (rc < 0)
        return rc;
    h->saved[index] = value;
    snd_ctl_elem_value_set_numid(value, snd_ctl_elem_info_get_numid(info));
    return snd_ctl_elem_read(h->ctl, value);
}

static int set_control(struct handset *h, size_t index, bool enabled)
{
    snd_ctl_elem_value_t *value;

    snd_ctl_elem_value_alloca(&value);
    snd_ctl_elem_value_copy(value, h->saved[index]);
    if (index)
        snd_ctl_elem_value_set_boolean(value, 0, enabled);
    else
        snd_ctl_elem_value_set_enumerated(value, 0, h->profile[enabled]);
    return snd_ctl_elem_write(h->ctl, value);
}

int handset_set_speaker(struct handset *h, bool enabled)
{
    return set_control(h, 0, enabled);
}

void handset_close(struct handset *h)
{
    if (h->playback)
        snd_pcm_close(h->playback);
    if (h->capture)
        snd_pcm_close(h->capture);
    while (h->applied) {
        size_t i = --h->applied;
        int rc = snd_ctl_elem_write(h->ctl, h->saved[i]);
        if (rc < 0)
            fprintf(stderr, "Cannot restore %s: %s\n", controls[i], snd_strerror(rc));
    }
    for (size_t i = 0; i < N_CONTROLS; i++)
        if (h->saved[i])
            snd_ctl_elem_value_free(h->saved[i]);
    if (h->ctl)
        snd_ctl_close(h->ctl);
    free(h);
}

static int open_pcm(snd_pcm_t **pcm, snd_pcm_stream_t direction)
{
    char device[64];
    int rc;

    snprintf(device, sizeof(device), CARD ",%d", SPEECH_DEVICE);
    rc = snd_pcm_open(pcm, device, direction, SND_PCM_NONBLOCK);
    if (rc < 0)
        return rc;
    /* The final prepare in snd_pcm_set_params powers the DPCM links. */
    return snd_pcm_set_params(*pcm, SND_PCM_FORMAT_S16_LE, SND_PCM_ACCESS_RW_INTERLEAVED,
                              2, 48000, 0, 50000);
}

int handset_open(struct handset **out)
{
    struct handset *h = calloc(1, sizeof(*h));
    snd_pcm_info_t *info;
    int rc;

    if (!h)
        return -ENOMEM;
    rc = snd_ctl_open(&h->ctl, CARD, 0);
    if (rc < 0)
        goto fail;

    /* Device numbers can change with the kernel. Check the card's actual
     * speech endpoint before changing any mixer settings. */
    snd_pcm_info_alloca(&info);
    snd_pcm_info_set_device(info, SPEECH_DEVICE);
    snd_pcm_info_set_stream(info, SND_PCM_STREAM_CAPTURE);
    rc = snd_ctl_pcm_info(h->ctl, info);
    if (rc < 0)
        goto fail;
    const char *id = snd_pcm_info_get_id(info);
    if (strcmp(id, "Hostless_Speech") && strcmp(id, "Hostless_Speech (*)")) {
        rc = -ENODEV;
        goto fail;
    }

    for (size_t i = 0; i < N_CONTROLS; i++) {
        rc = save_control(h, i);
        if (rc < 0)
            goto fail;
    }
    for (size_t i = 0; i < N_CONTROLS; i++) {
        rc = set_control(h, i, i != 0);
        if (rc < 0)
            goto fail;
        h->applied++;
    }
    rc = open_pcm(&h->capture, SND_PCM_STREAM_CAPTURE);
    if (rc < 0)
        goto fail;
    rc = open_pcm(&h->playback, SND_PCM_STREAM_PLAYBACK);
    if (rc < 0)
        goto fail;
    *out = h;
    return 0;

fail:
    handset_close(h);
    return rc;
}
