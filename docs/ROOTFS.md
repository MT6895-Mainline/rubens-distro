# Debian 13 rootfs

## Host and inputs

Build on Linux with sudo or root, native F2FS mounting and loop device support. Use a pristine root-owned Debian trixie arm64 tree with a merged /usr, arm64 dpkg, systemd, Debian archive keyring and CA certificates. The rootfs builder copies this tree before changing it. The existing Sirius base is a suitable input. For a new base on a Debian host equipped with debootstrap and arm64 binfmt support:

```sh
sudo debootstrap --arch=arm64 --include=systemd-sysv,ca-certificates trixie \
  "$PWD/workspace/build/base" https://deb.debian.org/debian
```

Cross builds need working AArch64 binfmt registration and qemu-user (or qemu-user-static). An arm64 host runs the chroot natively. Host tools include Bash, GNU coreutils, tar, util-linux, binutils, f2fs-tools, Android libsparse (`img2simg`, `simg2img`), cpio and gzip. APT needs network access to the selected mirror. The GNOME power-key program builds inside the target root with Debian's GCC, glibc and Linux UAPI headers.

`RUBENS_BASE` defaults to `$SCRATCH/base`. Default `SCRATCH` and `OUT_DIR` are `workspace/build` and `build`. The filename suffix is the build date (`YYYYMMDD`). `--tmp` stages a flavor under /tmp and removes it after success. Use `--no-tmp` when /tmp has insufficient space or is mounted noexec. The completed trees then reside at `$SCRATCH/rootfs/debian-trixie-{server,gnome}`. Logs go to `$SCRATCH/logs` in either mode. Allow space for the extracted desktop, APT cache, raw F2FS image and final sparse output. Failed builds report their staging path.

The builder mounts proc, read-only sysfs, a private /run, and a small /dev with terminal and entropy devices within a private mount namespace. APT service startup is suppressed during assembly. At deployment each installation generates its own machine ID and SSH host keys. The lab account defaults to `rubens / 1234`, with passwordless sudo. Override `RUBENS_USER` and `RUBENS_PASS` for a different account. The SSH helper uses the same overrides.

## Network and hardware

The initrd releases the built-in serial gadget and binds one CDC NCM function (USB ID `1d6b:0104`) to the MTU3 controller. It serves DHCP on 172.16.42.1/16 until switch_root. On the handset, ConfigFS NCM uses the kernel's `u_ether` networking code. It reports `g_ether` to ethtool, sets `DEVTYPE=gadget`, and registers the first interface as `usb0`. The sysmod .link keeps the kernel interface name and MAC policy. After switch_root, systemd-networkd assigns 172.16.42.1/16 and serves a single lease of 172.16.42.2. The DHCP client and IPv4 link-local addressing are disabled on the gadget. USB clients keep their existing default route and DNS servers. NetworkManager manages Wi-Fi; Debian's NetworkManager udev rules mark gadget interfaces unmanaged.

Glue installs `01-rubens-usb.network` into `/run/systemd/network` before networkd starts. Debian trixie's systemd 257 uses the first matching .network filename in alphanumeric order across its configuration directories. This lets an updated cust take precedence over `/etc/systemd/network/05-rubens-usb.network` on existing userdata. The DHCP pool offset is counted from 172.16.0.0, so offset 10754 selects 172.16.42.2. `PersistLeases=no` lets the direct USB link serve that lease without waiting for persistent storage. Both flavors enable SSH, networkd, resolved, BlueZ, timesyncd and NetworkManager. The rootfs preset leaves the runtime unit wants to the sysmod generator.

Mesa backports are enabled by default, pinning the Mesa library/driver group together. Use `RUBENS_MESA_BACKPORTS=0` for the trixie versions. `RUBENS_MIRROR` is the mirror parent containing `debian/`, with `RUBENS_SECURITY_MIRROR` defaulting to its `debian-security/` archive. The firmware bind mount comes from cust. Both flavors keep ALSA UCM, PipeWire, WirePlumber, Bluetooth and Vulkan tools. APT installs the declared packages without recommendations to avoid pulling in unused firmware and cellular services.

| Control | Rubens implementation |
| --- | --- |
| Power and volume up | The kernel names the input device `mtk-spmi-keys`. Udev creates `/dev/input/rubens-power`. |
| Volume down | `mtk-kpd` supplies `/dev/input/rubens-keypad`. |
| Touch | `fts` supplies `/dev/input/rubens-touch`. Orbital resolves this link to the current event device's inhibit node. |
| Display and brightness | Orbital uses EGLFS/KMS, finds the card with a connected DSI connector, and discovers the backlight class device. The native L11A panel driver supplies `/sys/class/backlight/l11a`. |
| GNOME desktop | In graphical.target, GDM autologins the selected user into the graphical target. The user power-key service locks, blanks or wakes via GNOME and Mutter. It reads the DSI DPMS state. Idle blanking defaults to 120 seconds and automatic suspend is disabled. The reference installation used right rotation and 200% scaling on its 1440×3200 panel. Select those values in Settings → Displays if the orientation and scale reported by this kernel need adjustment. |
| Orbital server | On either flavor, rubens-server.target pulls in multi-user.target and starts the arm64 Orbital dashboard on DRM, at Qt scale 3 (480×1067 logical pixels on the 1440×3200 panel). Override `QT_SCALE_FACTOR` in the service environment to select a different size. It handles power, volume and touch. SSH remains available independently of the dashboard. |

## Targets and power key

Both images install the common and server packages, `/opt/orbital`, `orbital.service`, and `rubens-server.target`. Only `rubens-server.target` starts Orbital. The Server image defaults to that target. GNOME adds its packages, GDM and a user-session power-key helper, and defaults to `graphical.target`.

Both images install [rubens-modemmanager](../rootfs/modemmanager-pkg/DEBIAN/control) to satisfy the Debian ModemManager dependency. The package links `mmcli` and the local call and SMS policy to sysmod. The [package builder](../rootfs/build-modemmanager-deb.sh) runs independently for rootfs and sysmod builds. The rootfs builder gives APT a temporary copy in `/run`. Existing installations can use `/mnt/sysmod/glue/modem/rubens-modemmanager.deb`. Only the GNOME image includes Calls, Chatty, callaudiod and feedbackd. See [Mobile networking](MODEM.md).

On GNOME userdata, `sudo systemctl isolate rubens-server.target` stops the display manager and takes the dashboard live. `sudo systemctl isolate graphical.target` returns to GDM. Both targets retain the multi-user services. Isolation changes the running mode until reboot. To set the default for future boots, run `sudo systemctl set-default rubens-server.target` or, on GNOME userdata, `sudo systemctl set-default graphical.target`.

Orbital's root service takes a low-level logind `handle-power-key` block inhibitor before starting the dashboard. The lock lasts for the Orbital process lifetime, including on GNOME userdata where logind's fallback setting is `HandlePowerKey=lock`. The GNOME key helper belongs to the user's graphical session. Check the active lock with `systemd-inhibit --list` while Orbital is running.

The Orbital binary and MIT license come from Sirius' server package. Its documented source fork is 57UU/Orbital, branch `sirius/auto-screen-off`; the reference source checkout was at `0ddc65cfbe24bf3583edbb832a32195f8106b1a8`. To rebuild, use an arm64 trixie environment with cmake, g++, qt6-base-dev, qt6-declarative-dev, libgl-dev, libegl-dev and libdrm-dev. Build with `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build` and install the resulting ELF in `rootfs/orbital-pkg/Orbital`. [Orbital source](https://github.com/57UU/Orbital)

## Manual suspend

Run `sudo systemctl suspend` to enter `s2idle`. The GNOME idle timeout and power-key shortcut still control the display. Hibernation and hybrid sleep remain masked. The handset has no registered RTC wake alarm, so keep a physical wake source available.

For a regression test, record the boot ID and counters below, suspend for at least 40 seconds to cover the 31-second watchdog timeout, then change the USB power connection. Reconnect over SSH and repeat the checks.

```sh
cat /proc/sys/kernel/random/boot_id /sys/power/mem_sleep
sudo cat /sys/kernel/debug/suspend_stats /sys/kernel/debug/sleep_time
sudo journalctl -b -u systemd-suspend.service --no-pager -n 12
```

The boot ID should stay the same. Check that `success` increases, the sleep histogram records the elapsed interval, and all failure counters stay unchanged. Check `failed_resume_noirq` even when systemd reports success. Verify that the SoC temperature readings continue to update after resume.

## Verification

Run `scripts/verify-rootfs.sh` after building the initrd to stage both flavors, check target defaults, aliases and unit dependencies, and exercise the launcher arguments. The script also runs `systemd-analyze verify` where Unix credential sockets are available. On the build host, the packer checks the packed initrd's executable F2FS resizer, kernel config and root fstab, copies the tree with its Linux ownership and metadata, runs `fsck.f2fs -f`, verifies the label and publishes the sparse image after conversion succeeds.

To independently inspect a built sparse image, substitute its exact filename:

```sh
image=build/debian-trixie-rubens-server-local.simg
raw=$(mktemp)
simg2img "$image" "$raw" && blkid -p "$raw" && fsck.f2fs --dry-run "$raw"
rm -- "$raw"
```

Expect `TYPE="f2fs"` and `LABEL="rootfs"`. On first boot the initrd expands the filesystem while userdata is unmounted. The server has booted on Rubens and displayed Orbital on the panel. After a sysmod update, check for `1d6b:0104` and the `cdc_ncm` driver on the Linux host and test USB SSH at `172.16.42.1`. On an existing server installation, a systemd service override with `Environment=QT_SCALE_FACTOR=3` under `[Service]` applies the new scale on the next Orbital restart.
