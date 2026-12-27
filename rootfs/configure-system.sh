#!/bin/bash
# Invoked by rubens_build inside the temporary arm64 chroot.
set -euo pipefail
flavor=${1:?expected gnome or server}
packages=( $RUBENS_BASE_PKGS $RUBENS_SERVER_PKGS /run/rubens-modemmanager.deb )
units=( $RUBENS_BASE_UNITS )
case $flavor in
    gnome) packages+=( $RUBENS_GNOME_PKGS ) ;;
    server) ;;
    *) exit 2 ;;
esac
apt-get update
apt-get install -y --no-install-recommends "${packages[@]}"
# alsa-utils 1.2.14-1 repeats alsa_restore_go after the HDA branch.
alsa_rule=/usr/lib/udev/rules.d/90-alsa-restore.rules
if [[ -f $alsa_rule ]] && grep -qx 'GOTO="alsa_restore_std"' "$alsa_rule" &&
    ! grep -qx 'LABEL="alsa_restore_std"' "$alsa_rule"; then
    sed -i '/^LABEL="alsa_hda_analog"$/,$ s/^LABEL="alsa_restore_go"$/LABEL="alsa_restore_std"/' "$alsa_rule"
fi
if ! id "$RUBENS_USER" >/dev/null 2>&1; then
    useradd -m -u 1000 -U -s /bin/bash "$RUBENS_USER"
fi
[[ $(id -u "$RUBENS_USER") == 1000 ]]
usermod -aG "sudo,$RUBENS_GROUPS" "$RUBENS_USER"
printf '%s:%s\n' "$RUBENS_USER" "$RUBENS_PASS" | chpasswd
unset RUBENS_PASS
printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$RUBENS_USER" > "/etc/sudoers.d/$RUBENS_USER"
chmod 0440 "/etc/sudoers.d/$RUBENS_USER"
visudo -cf "/etc/sudoers.d/$RUBENS_USER"
account_home=$(getent passwd "$RUBENS_USER" | cut -d: -f6)
group=$(id -gn "$RUBENS_USER")
install -d -m700 -o "$RUBENS_USER" -g "$group" "$account_home/.ssh"
install -m600 -o "$RUBENS_USER" -g "$group" /dev/null "$account_home/.ssh/authorized_keys"
ln -sfn /usr/share/zoneinfo/Asia/Shanghai /etc/localtime
echo Asia/Shanghai > /etc/timezone

systemctl enable "${units[@]}"
# USB is a local link; boot can proceed with the cable disconnected.
systemctl mask systemd-networkd-wait-online.service
if [[ $flavor == gnome ]]; then
    install -d -o "$RUBENS_USER" -g "$group" "$account_home/.config/systemd/user/graphical-session.target.wants"
    ln -sfn /etc/systemd/user/rubens-powerkey.service "$account_home/.config/systemd/user/graphical-session.target.wants/"
    chown -hR "$RUBENS_USER:$group" "$account_home/.config"
    cat > /etc/gdm3/daemon.conf <<GDM
[daemon]
AutomaticLoginEnable=True
AutomaticLogin=$RUBENS_USER
GDM
    display_unit=gdm.service
    [[ -f /usr/lib/systemd/system/$display_unit ]] || display_unit=gdm3.service
    test -f "/usr/lib/systemd/system/$display_unit"
    ln -sfn "/usr/lib/systemd/system/$display_unit" /etc/systemd/system/display-manager.service
    cat > /usr/share/glib-2.0/schemas/90-rubens-power.gschema.override <<'POLICY'
[org.gnome.settings-daemon.plugins.power]
power-button-action='nothing'
sleep-inactive-ac-type='nothing'
sleep-inactive-battery-type='nothing'
idle-dim=false
[org.gnome.desktop.session]
idle-delay=uint32 120
[org.gnome.desktop.screensaver]
lock-enabled=true
idle-activation-enabled=true
[org.gnome.desktop.a11y.applications]
screen-keyboard-enabled=true
POLICY
    glib-compile-schemas --strict /usr/share/glib-2.0/schemas
fi
# A larger base may already contain redundant firmware. Preserve packages
# required by another installed component (including the UCM configuration).
mapfile -t shadowed < <(dpkg-query -W -f='${db:Status-Abbrev} ${binary:Package}\n' |
    awk '$1=="ii" && $2~/^(firmware-(mediatek|misc-nonfree|linux-free)|wireless-regdb)(:.*)?$/ {print $2}')
if ((${#shadowed[@]})); then
    plan=$(apt-get -s purge "${shadowed[@]}")
    if [[ $(awk '/^(Remv|Purg) / {n++} END {print n+0}' <<< "$plan") == "${#shadowed[@]}" ]]; then
        apt-get purge -y "${shadowed[@]}"
    fi
fi
apt-get clean
rm -rf -- /var/lib/apt/lists/*
