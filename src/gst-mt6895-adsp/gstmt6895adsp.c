// SPDX-License-Identifier: LGPL-2.1-or-later
/* Decode on the Rubens HiFi3 core, leaving routing and mixing to PipeWire. */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <gst/audio/gstaudiodecoder.h>
#include <libavcodec/avcodec.h>
#include "mt6895-adsp.h"

#define DEVICE "/dev/mt6895-adsp"
#define BATCH 16
#define HISTORY 12
#define RATES "rate=(int){44100,48000}, channels=(int)2"

static GstStaticPadTemplate sink_template = GST_STATIC_PAD_TEMPLATE("sink",
    GST_PAD_SINK, GST_PAD_ALWAYS, GST_STATIC_CAPS(
        "audio/mpeg, mpegversion=(int)1, layer=(int)3, parsed=(boolean)true, " RATES "; "
        "audio/mpeg, mpegversion=(int)4, profile=(string)lc, framed=(boolean)true, "
        "stream-format=(string){raw,adts}, " RATES));
static GstStaticPadTemplate src_template = GST_STATIC_PAD_TEMPLATE("src",
    GST_PAD_SRC, GST_PAD_ALWAYS, GST_STATIC_CAPS(
        "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, " RATES));

typedef struct {
    GstAudioDecoder parent;
    int fd, rate;
    gboolean aac, adts;
    guint samples, pending, history;
    gboolean decode_only[BATCH];
    GBytes *frames[BATCH + HISTORY];
    AVCodecContext *software;
} RubensDecoder;

typedef GstAudioDecoderClass RubensDecoderClass;
G_DEFINE_TYPE(RubensDecoder, rubens_decoder, GST_TYPE_AUDIO_DECODER)

static void discard(RubensDecoder *d)
{
    for (guint i = 0; i < d->history + d->pending; i++)
        g_bytes_unref(d->frames[i]);
    d->pending = d->history = 0;
    avcodec_free_context(&d->software);
}

static void flush(GstAudioDecoder *dec, gboolean hard)
{
    (void)hard;
    discard((RubensDecoder *)dec);
}

static gboolean start(GstAudioDecoder *dec)
{
    RubensDecoder *d = (RubensDecoder *)dec;

    d->fd = open(DEVICE, O_RDWR | O_CLOEXEC);
    if (d->fd < 0)
        GST_INFO_OBJECT(d, "Cannot open %s, using libavcodec", DEVICE);
    return TRUE;
}

static gboolean stop(GstAudioDecoder *dec)
{
    RubensDecoder *d = (RubensDecoder *)dec;

    discard(d);
    if (d->fd >= 0)
        close(d->fd);
    d->fd = -1;
    return TRUE;
}

static gboolean set_format(GstAudioDecoder *dec, GstCaps *caps)
{
    RubensDecoder *d = (RubensDecoder *)dec;
    GstStructure *s = gst_caps_get_structure(caps, 0);
    GstAudioInfo info;
    int version, channels;

    discard(d);
    if (!gst_structure_get_int(s, "mpegversion", &version) ||
        !gst_structure_get_int(s, "rate", &d->rate) ||
        !gst_structure_get_int(s, "channels", &channels) || channels != 2 ||
        (d->rate != 44100 && d->rate != 48000))
        return FALSE;
    d->aac = version == 4;
    d->adts = d->aac && !g_strcmp0(gst_structure_get_string(s, "stream-format"), "adts");
    d->samples = d->aac ? 1024 : 1152;
    gst_audio_info_init(&info);
    gst_audio_info_set_format(&info, GST_AUDIO_FORMAT_S16LE, d->rate, 2, NULL);
    GstClockTime latency = gst_util_uint64_scale(BATCH - 1, d->samples * GST_SECOND, d->rate);
    gst_audio_decoder_set_latency(dec, latency, latency);
    return gst_audio_decoder_set_output_format(dec, &info);
}

/* On failure replay the outstanding frames, including the reservoir, once.
 * Stay in software until a seek or a format change resets the decoder. */
static gboolean software_decode(RubensDecoder *d, gint16 *dst)
{
    const AVCodec *codec = avcodec_find_decoder_by_name(d->aac ? "aac" : "mp3");
    AVFrame *frame = av_frame_alloc();
    AVPacket *pkt = av_packet_alloc();
    gboolean ok = FALSE;

    if (!frame || !pkt || !codec)
        goto out;
    if (!d->software) {
        d->software = avcodec_alloc_context3(codec);
        if (!d->software)
            goto out;
        if (d->aac) {
            /* AudioSpecificConfig for AAC-LC stereo, raw access units. */
            d->software->extradata = av_mallocz(2 + AV_INPUT_BUFFER_PADDING_SIZE);
            if (!d->software->extradata)
                goto out;
            d->software->extradata_size = 2;
            d->software->extradata[0] = d->rate == 48000 ? 0x11 : 0x12;
            d->software->extradata[1] = d->rate == 48000 ? 0x90 : 0x10;
        }
        if (avcodec_open2(d->software, codec, NULL) < 0)
            goto out;
    }
    for (guint i = 0; i < d->history + d->pending; i++) {
        gsize size;
        const guint8 *src = g_bytes_get_data(d->frames[i], &size);
        av_packet_unref(pkt);
        if (av_new_packet(pkt, size) < 0)
            goto out;
        memcpy(pkt->data, src, size);
        if (avcodec_send_packet(d->software, pkt) < 0 ||
            avcodec_receive_frame(d->software, frame) < 0 ||
            frame->nb_samples != (int)d->samples || frame->ch_layout.nb_channels != 2)
            goto out;
        for (guint n = 0; n < d->samples * 2; n++) {
            const void *plane = frame->data[n % 2];
            if (frame->format == AV_SAMPLE_FMT_FLTP) {
                float x = ((const float *)plane)[n / 2] * 32768.f;
                *dst++ = (gint16)CLAMP(x, -32768.f, 32767.f);
            } else if (frame->format == AV_SAMPLE_FMT_S16P) {
                *dst++ = ((const gint16 *)plane)[n / 2];
            } else {
                goto out;
            }
        }
    }
    ok = TRUE;
out:
    av_packet_free(&pkt);
    av_frame_free(&frame);
    return ok;
}

static GstFlowReturn decode_batch(RubensDecoder *d)
{
    GstAudioDecoder *dec = GST_AUDIO_DECODER(d);
    guint total = d->history + d->pending;
    guint stride = d->samples * 4;
    g_autofree guint8 *pcm = g_malloc(total * stride);
    gboolean done = FALSE;

    if (!d->pending)
        return GST_FLOW_OK;
    if (d->fd >= 0 && !d->software) {
        g_autoptr(GByteArray) bs = g_byte_array_new();
        for (guint i = 0; i < total; i++) {
            gsize size;
            const guint8 *src = g_bytes_get_data(d->frames[i], &size);
            g_byte_array_append(bs, src, size);
        }
        /* HiFi3 checks the following MP3 sync header even on drain.
         * Provide lookahead at EOF too. The extra frame is never emitted. */
        if (!d->aac) {
            gsize size;
            const guint8 *last = g_bytes_get_data(d->frames[total - 1], &size);
            g_byte_array_append(bs, last, size);
        }
        struct mt6895_adsp_decode req = {
            .input = (uintptr_t)bs->data, .output = (uintptr_t)pcm,
            .bytes = bs->len, .frames = total, .rate = d->rate,
            .codec = d->aac ? MT6895_ADSP_AAC_LC : MT6895_ADSP_MP3,
        };
        done = ioctl(d->fd, MT6895_ADSP_DECODE, &req) == 0;
        if (!done)
            GST_WARNING_OBJECT(d, "ADSP: %s, switching to libavcodec", g_strerror(errno));
    }
    if (!done && !software_decode(d, (gint16 *)pcm)) {
        GST_ELEMENT_ERROR(d, STREAM, DECODE, ("Cannot decode audio batch"), (NULL));
        return GST_FLOW_ERROR;
    }

    /* A new DSP job starts with empty synthesis filters. Replay two AAC
     * frames, or enough MP3 main data for a 511-byte bit reservoir plus
     * synthesis overlap, without emitting the same samples twice. */
    guint skip = d->history;
    guint keep = d->software ? 0 : MIN(total, d->aac ? 2u : HISTORY);
    for (guint i = 0; i < total - keep; i++)
        g_bytes_unref(d->frames[i]);
    memmove(d->frames, d->frames + total - keep, keep * sizeof(d->frames[0]));
    d->history = keep;
    d->pending = 0;
    for (guint i = skip; i < total; i++) {
        GstBuffer *out = NULL;
        /* A Xing header is a valid MP3 frame with zero presentation time. */
        if (!d->decode_only[i - skip]) {
            out = gst_audio_decoder_allocate_output_buffer(dec, stride);
            if (!out)
                return GST_FLOW_ERROR;
            gst_buffer_fill(out, 0, pcm + i * stride, stride);
        }
        GstFlowReturn flow = gst_audio_decoder_finish_frame(dec, out, 1);
        if (flow != GST_FLOW_OK)
            return flow;
    }
    return GST_FLOW_OK;
}

static GstFlowReturn handle_frame(GstAudioDecoder *dec, GstBuffer *buf)
{
    RubensDecoder *d = (RubensDecoder *)dec;
    GstMapInfo map;
    gsize offset = 0;

    if (!buf)
        return decode_batch(d);
    if (!gst_buffer_map(buf, &map, GST_MAP_READ))
        return GST_FLOW_ERROR;
    if (d->adts) {
        if (map.size < 7 || map.data[0] != 0xff || (map.data[1] & 0xf6) != 0xf0 ||
            (map.data[6] & 3))
            goto invalid;
        offset = (map.data[1] & 1) ? 7 : 9;
    }
    if (map.size <= offset || map.size - offset > 4096)
        goto invalid;
    d->decode_only[d->pending] = GST_BUFFER_FLAG_IS_SET(buf, GST_BUFFER_FLAG_DECODE_ONLY);
    d->frames[d->history + d->pending++] = g_bytes_new(map.data + offset, map.size - offset);
    gst_buffer_unmap(buf, &map);
    return d->pending == BATCH ? decode_batch(d) : GST_FLOW_OK;
invalid:
    gst_buffer_unmap(buf, &map);
    return GST_FLOW_ERROR;
}

static void rubens_decoder_class_init(RubensDecoderClass *klass)
{
    GstElementClass *element = GST_ELEMENT_CLASS(klass);

    gst_element_class_set_static_metadata(element, "MediaTek HiFi3 audio decoder",
        "Codec/Decoder/Audio/Hardware", "Decode stereo MP3 and AAC-LC on MT6895", "Rubens");
    gst_element_class_add_static_pad_template(element, &sink_template);
    gst_element_class_add_static_pad_template(element, &src_template);
    klass->start = start;
    klass->stop = stop;
    klass->set_format = set_format;
    klass->handle_frame = handle_frame;
    klass->flush = flush;
}

static void rubens_decoder_init(RubensDecoder *d)
{
    d->fd = -1;
    gst_audio_decoder_set_drainable(GST_AUDIO_DECODER(d), TRUE);
}

static gboolean plugin_init(GstPlugin *plugin)
{
    return gst_element_register(plugin, "mt6895adspdec", GST_RANK_PRIMARY + 10,
                                rubens_decoder_get_type());
}

#define PACKAGE "rubens-distro"
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, mt6895adsp,
                  "MT6895 ADSP audio decoding", plugin_init, "1.0", "LGPL",
                  PACKAGE, "https://github.com/MT6895-Mainline/rubens-distro")
