// SPDX-License-Identifier: GPL-2.0
/*
 * Minimal freestanding LD_PRELOAD shim for running MT6895 mnld under
 * rubens-bionic-run without Android property_service or logd.
 */

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

static int str_eq(const char *a, const char *b)
{
	while (*a && *b && *a == *b) {
		a++;
		b++;
	}
	return *a == *b;
}

static size_t str_len(const char *s)
{
	size_t n = 0;

	while (s && s[n])
		n++;
	return n;
}

static size_t str_copy(char *dst, const char *src, size_t max)
{
	size_t i = 0;

	if (!max)
		return 0;
	while (src && src[i] && i + 1 < max) {
		dst[i] = src[i];
		i++;
	}
	dst[i] = '\0';
	return i;
}

static long sys_write(int fd, const void *buf, size_t count)
{
	register long x0 __asm__("x0") = fd;
	register long x1 __asm__("x1") = (long)buf;
	register long x2 __asm__("x2") = (long)count;
	register long x8 __asm__("x8") = 64; /* __NR_write on aarch64 */

	__asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory");
	return x0;
}

static const char *lookup_prop(const char *key)
{
	if (!key)
		return NULL;
	if (str_eq(key, "vendor.connsys.driver.ready"))
		return "yes";
	if (str_eq(key, "persist.vendor.connsys.chipid"))
		return "0x6895";
	if (str_eq(key, "vendor.connsys.adie.chipid"))
		return "0x6637";
	if (str_eq(key, "ro.vendor.gps.chrdev"))
		return "gps_drv_dl_v050";
	if (str_eq(key, "ro.vendor.mtk_gps_support"))
		return "1";
	if (str_eq(key, "ro.vendor.mtk_agps_app"))
		return "0";
	if (str_eq(key, "ro.vendor.mtk_log_hide_gps"))
		return "0";
	if (str_eq(key, "persist.sys.gps.support_gnss_config"))
		return "true";
	if (str_eq(key, "ro.vendor.connsysfw.enable"))
		return "true";
	if (str_eq(key, "vendor.gps.gps.version"))
		return "0x6895";
	if (str_eq(key, "vendor.gps.clock.type"))
		return "0x32";
	return NULL;
}

int property_get(const char *key, char *value, const char *default_value)
{
	const char *v = lookup_prop(key);

	if (v)
		return (int)str_copy(value, v, 92);
	if (default_value)
		return (int)str_copy(value, default_value, 92);
	if (value)
		value[0] = '\0';
	return 0;
}

int __system_property_get(const char *name, char *value)
{
	const char *v = lookup_prop(name);

	if (v)
		return (int)str_copy(value, v, 92);
	if (value)
		value[0] = '\0';
	return 0;
}

int property_set(const char *key, const char *value)
{
	(void)key;
	(void)value;
	return 0;
}

static void write_str(const char *s)
{
	if (s)
		sys_write(2, s, str_len(s));
}

int __android_log_write(int prio, const char *tag, const char *text)
{
	(void)prio;
	write_str("[mnld/");
	write_str(tag ? tag : "?");
	write_str("] ");
	write_str(text ? text : "");
	write_str("\n");
	return 0;
}

int __android_log_print(int prio, const char *tag, const char *fmt, ...)
{
	/* Print the raw format template for quick bring-up diagnostics. */
	return __android_log_write(prio, tag, fmt);
}
