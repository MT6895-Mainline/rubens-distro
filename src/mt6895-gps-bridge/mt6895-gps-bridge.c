// SPDX-License-Identifier: GPL-2.0
/*
 * Minimal host-side bridge between MediaTek's closed mnld daemon (running under
 * rubens-bionic-run) and standard Linux GNSS consumers (gpsd / GeoClue2).
 *
 * Protocol (MTK hal2mnl / mnl2hal over abstract AF_UNIX SOCK_DGRAM):
 *   - Client -> mnld ("\0mtk_hal2mnl"):
 *       int32 version (1), int32 cmd, [payload]
 *       HAL2MNL_GPS_INIT    = 101
 *       HAL2MNL_GPS_START   = 102, float32 min_accuracy_m (0.0)
 *       HAL2MNL_GPS_STOP    = 103
 *       HAL2MNL_GPS_CLEANUP = 104
 *   - mnld -> Client ("\0mtk_mnl2hal"):
 *       int32 version (1), int32 cmd, [payload]
 *       MNL2HAL_NMEA        = 104, int64 timestamp_ms,
 *                             uint8 has_str, int32 len_with_nul, char str[],
 *                             int32 reported_len
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pty.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#define HAL2MNL_SOCK_NAME "mtk_hal2mnl"
#define MNL2HAL_SOCK_NAME "mtk_mnl2hal"

#define MTK_MSG_VERSION       1
#define HAL2MNL_GPS_INIT      101
#define HAL2MNL_GPS_START     102
#define HAL2MNL_GPS_STOP      103
#define HAL2MNL_GPS_CLEANUP   104
#define MNL2HAL_NMEA          104

#define MAX_MSG_SIZE 32768

static volatile sig_atomic_t g_stop = 0;

static void on_signal(int sig)
{
	(void)sig;
	g_stop = 1;
}

static size_t put_i32(uint8_t *buf, size_t off, int32_t v)
{
	memcpy(buf + off, &v, sizeof(v));
	return off + sizeof(v);
}

static size_t put_f32(uint8_t *buf, size_t off, float v)
{
	memcpy(buf + off, &v, sizeof(v));
	return off + sizeof(v);
}

static bool get_i32(const uint8_t *buf, size_t len, size_t *off, int32_t *out)
{
	if (*off + 4 > len)
		return false;
	memcpy(out, buf + *off, 4);
	*off += 4;
	return true;
}

static bool get_i64(const uint8_t *buf, size_t len, size_t *off, int64_t *out)
{
	if (*off + 8 > len)
		return false;
	memcpy(out, buf + *off, 8);
	*off += 8;
	return true;
}

static bool get_str(const uint8_t *buf, size_t len, size_t *off, const char **out, size_t *out_len)
{
	uint8_t has = 0;
	int32_t slen = 0;

	if (*off + 1 > len)
		return false;
	has = buf[(*off)++];
	if (!has) {
		*out = "";
		*out_len = 0;
		return true;
	}
	if (!get_i32(buf, len, off, &slen) || slen < 0 || *off + (size_t)slen > len)
		return false;
	*out = (const char *)(buf + *off);
	*out_len = (slen > 0 && (*out)[slen - 1] == '\0') ? (size_t)(slen - 1) : (size_t)slen;
	*off += (size_t)slen;
	return true;
}

static socklen_t fill_abstract_addr(struct sockaddr_un *addr, const char *name)
{
	size_t n = strlen(name);

	memset(addr, 0, sizeof(*addr));
	addr->sun_family = AF_UNIX;
	addr->sun_path[0] = '\0';
	memcpy(addr->sun_path + 1, name, n);
	/* MTK mnld passes the full sockaddr_un size (zero-padded abstract name). */
	return (socklen_t)sizeof(*addr);
}

static int bind_mnl2hal(void)
{
	struct sockaddr_un addr;
	socklen_t addrlen = fill_abstract_addr(&addr, MNL2HAL_SOCK_NAME);
	int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);

	if (fd < 0)
		return -1;
	if (bind(fd, (struct sockaddr *)&addr, addrlen) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

static int send_hal2mnl(int fd, int32_t cmd, bool with_accuracy)
{
	struct sockaddr_un addr;
	socklen_t addrlen = fill_abstract_addr(&addr, HAL2MNL_SOCK_NAME);
	uint8_t buf[16];
	size_t off = 0;

	off = put_i32(buf, off, MTK_MSG_VERSION);
	off = put_i32(buf, off, cmd);
	if (with_accuracy)
		off = put_f32(buf, off, 0.0f);
	return sendto(fd, buf, off, 0, (struct sockaddr *)&addr, addrlen) < 0 ? -1 : 0;
}

static int ensure_dir(const char *path)
{
	struct stat st;

	if (stat(path, &st) == 0 && S_ISDIR(st.st_mode))
		return 0;
	if (mkdir(path, 0755) < 0 && errno != EEXIST)
		return -1;
	return 0;
}

static int copy_mnld_exec(const char *dst)
{
	const char *src = "/run/rubens-vendor/bin/mnld";
	int in_fd, out_fd;
	uint8_t buf[16384];
	ssize_t n;

	if (access(dst, X_OK) == 0)
		return 0;
	in_fd = open(src, O_RDONLY);
	if (in_fd < 0)
		return -1;
	out_fd = open(dst, O_WRONLY | O_CREAT | O_TRUNC, 0755);
	if (out_fd < 0) {
		close(in_fd);
		return -1;
	}
	while ((n = read(in_fd, buf, sizeof(buf))) > 0) {
		if (write(out_fd, buf, (size_t)n) != n) {
			close(in_fd);
			close(out_fd);
			return -1;
		}
	}
	close(in_fd);
	close(out_fd);
	return n < 0 ? -1 : 0;
}

static pid_t spawn_mnld(const char *state_dir, const char *mnld_copy, const char *shim_copy)
{
	char gps_dir[256], log_dir[256], bind_gps[320], bind_log[320], bind_shim[320];
	pid_t pid;

	snprintf(gps_dir, sizeof(gps_dir), "%s/gps", state_dir);
	snprintf(log_dir, sizeof(log_dir), "%s/log", state_dir);
	ensure_dir(state_dir);
	ensure_dir(gps_dir);
	ensure_dir(log_dir);
	snprintf(bind_gps, sizeof(bind_gps), "%s:/data/vendor/gps", gps_dir);
	snprintf(bind_log, sizeof(bind_log), "%s:/data/vendor/log/gps", log_dir);
	snprintf(bind_shim, sizeof(bind_shim), "%s:/vendor/lib64/libmnld_shim.so:ro", shim_copy);

	pid = fork();
	if (pid < 0)
		return -1;
	if (pid == 0) {
		char *argv[] = {
			"/mnt/sysmod/glue/scripts/rubens-bionic-run",
			"--vendor-lib", "mt6895/libmnl.so",
			"--vendor-lib", "mt6895/libDR.so",
			"--vendor-lib", "libnvram.so",
			"--vendor-lib", "libnvram_sec.so",
			"--vendor-lib", "libladder.so",
			"--vendor-lib", "libhidltransport.so",
			"--vendor-lib", "android.frameworks.sensorservice@1.0.so",
			"--vendor-lib", "android.hardware.sensors@1.0.so",
			"--vendor-lib", "libsensorndkbridge.so",
			"--vendor-dir", "etc",
			"--bind", bind_gps,
			"--bind", bind_log,
			"--bind", bind_shim,
			"--env", "LD_PRELOAD=/vendor/lib64/libmnld_shim.so",
			"--dev", "gpsdl0",
			"--dev", "gpsdl1",
			"--dev", "gps_emi",
			"--dev", "gps_pwr",
			"--",
			(char *)mnld_copy,
			NULL
		};
		execv(argv[0], argv);
		_exit(127);
	}
	return pid;
}

static void write_all(int fd, const char *data, size_t len)
{
	while (len > 0) {
		ssize_t n = write(fd, data, len);

		if (n <= 0) {
			if (n < 0 && errno == EINTR)
				continue;
			break;
		}
		data += n;
		len -= (size_t)n;
	}
}

static void usage(const char *prog)
{
	fprintf(stderr,
		"Usage: %s [--pty-link PATH] [--state-dir DIR] [--shim PATH] [--stdout] [--verbose]\n",
		prog);
}

int main(int argc, char **argv)
{
	const char *pty_link = "/run/rubens-gps/nmea";
	const char *state_dir = "/run/rubens-gps/state";
	const char *shim_path = "/mnt/sysmod/glue/lib/libmnld_shim.so";
	char mnld_copy[256];
	char slave_name[128];
	bool use_stdout = false;
	bool verbose = false;
	int master_fd = -1, slave_fd = -1;
	int rx_fd = -1, tx_fd = -1;
	pid_t child = -1;
	uint8_t buf[MAX_MSG_SIZE];
	bool started = false;
	int wait_tries = 0;

	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "--pty-link") == 0 && i + 1 < argc) {
			pty_link = argv[++i];
		} else if (strcmp(argv[i], "--state-dir") == 0 && i + 1 < argc) {
			state_dir = argv[++i];
		} else if (strcmp(argv[i], "--shim") == 0 && i + 1 < argc) {
			shim_path = argv[++i];
		} else if (strcmp(argv[i], "--stdout") == 0) {
			use_stdout = true;
		} else if (strcmp(argv[i], "--verbose") == 0) {
			verbose = true;
		} else if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
			usage(argv[0]);
			return 0;
		} else {
			usage(argv[0]);
			return 2;
		}
	}

	signal(SIGINT, on_signal);
	signal(SIGTERM, on_signal);
	signal(SIGPIPE, on_signal);

	ensure_dir("/run/rubens-gps");
	snprintf(mnld_copy, sizeof(mnld_copy), "%s/mnld", state_dir);
	ensure_dir(state_dir);
	if (copy_mnld_exec(mnld_copy) < 0) {
		perror("copy mnld");
		return 1;
	}

	rx_fd = bind_mnl2hal();
	if (rx_fd < 0) {
		perror("bind mtk_mnl2hal");
		return 1;
	}
	tx_fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (tx_fd < 0) {
		perror("socket hal2mnl");
		return 1;
	}

	if (!use_stdout) {
		if (openpty(&master_fd, &slave_fd, slave_name, NULL, NULL) < 0) {
			perror("openpty");
			return 1;
		}
		chmod(slave_name, 0644);
		unlink(pty_link);
		if (symlink(slave_name, pty_link) < 0) {
			perror("symlink pty");
			return 1;
		}
		fprintf(stderr, "mt6895-gps-bridge: NMEA PTY %s -> %s\n", pty_link, slave_name);
	}

	child = spawn_mnld(state_dir, mnld_copy, shim_path);
	if (child < 0) {
		perror("spawn mnld");
		return 1;
	}
	if (verbose)
		fprintf(stderr, "mt6895-gps-bridge: spawned mnld wrapper pid=%d\n", child);

	while (!g_stop) {
		struct pollfd pfd = { .fd = rx_fd, .events = POLLIN };
		int status;
		pid_t done = waitpid(child, &status, WNOHANG);

		if (done == child) {
			fprintf(stderr, "mt6895-gps-bridge: mnld exited\n");
			child = -1;
			break;
		}

		if (!started) {
			if (send_hal2mnl(tx_fd, HAL2MNL_GPS_INIT, false) == 0 &&
			    send_hal2mnl(tx_fd, HAL2MNL_GPS_START, true) == 0) {
				started = true;
				fprintf(stderr, "mt6895-gps-bridge: sent GPS_INIT + GPS_START\n");
			} else if (++wait_tries > 100) {
				fprintf(stderr, "mt6895-gps-bridge: timeout waiting for mtk_hal2mnl: %s\n",
					strerror(errno));
				break;
			}
		}

		if (poll(&pfd, 1, 200) > 0 && (pfd.revents & POLLIN)) {
			ssize_t n = recv(rx_fd, buf, sizeof(buf), 0);

			if (n <= 0)
				continue;
			size_t off = 0;
			int32_t ver = 0, cmd = 0;

			if (!get_i32(buf, (size_t)n, &off, &ver) ||
			    !get_i32(buf, (size_t)n, &off, &cmd))
				continue;
			if (verbose && cmd != MNL2HAL_NMEA)
				fprintf(stderr, "mt6895-gps-bridge: rx ver=%d cmd=%d len=%zd\n",
					ver, cmd, n);
			if (cmd == MNL2HAL_NMEA) {
				int64_t ts = 0;
				const char *nmea = NULL;
				size_t nmea_len = 0;

				if (get_i64(buf, (size_t)n, &off, &ts) &&
				    get_str(buf, (size_t)n, &off, &nmea, &nmea_len) &&
				    nmea_len > 0) {
					if (use_stdout) {
						write_all(STDOUT_FILENO, nmea, nmea_len);
						if (nmea[nmea_len - 1] != '\n')
							write_all(STDOUT_FILENO, "\n", 1);
					} else if (master_fd >= 0) {
						write_all(master_fd, nmea, nmea_len);
						if (nmea[nmea_len - 1] != '\n')
							write_all(master_fd, "\r\n", 2);
					}
				}
			}
		}
	}

	if (started && child > 0) {
		send_hal2mnl(tx_fd, HAL2MNL_GPS_STOP, false);
		send_hal2mnl(tx_fd, HAL2MNL_GPS_CLEANUP, false);
		usleep(200000);
	}
	if (child > 0) {
		kill(child, SIGTERM);
		waitpid(child, NULL, 0);
	}
	if (!use_stdout)
		unlink(pty_link);
	if (master_fd >= 0)
		close(master_fd);
	if (slave_fd >= 0)
		close(slave_fd);
	if (rx_fd >= 0)
		close(rx_fd);
	if (tx_fd >= 0)
		close(tx_fd);
	return 0;
}
