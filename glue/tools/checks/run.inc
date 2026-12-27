# Shared shell for one section. Active checks require an explicit full run.
set -eu
check_mode=${2:-default}
checks_dir=${1%/*}
failed=0
count=0

check() {
    label=$1
    shift
    count=$((count + 1))
    if "$@"; then
        printf 'OK    %s\n' "$label"
    else
        printf 'FAIL  %s\n' "$label"
        failed=1
    fi
}

remoteproc() {
    for dev in /sys/class/remoteproc/remoteproc*; do
        [ -r "$dev/name" ] || continue
        IFS= read -r name < "$dev/name" || continue
        [ "$name" = "$1" ] || continue
        IFS= read -r state < "$dev/state" && [ -n "$state" ] && [ "$state" != crashed ]
        return
    done
    return 1
}

# Probe order varies between boots. Resolve the node through its driver name.
video_node() {
    for node in /sys/class/video4linux/"$1"[0-9]*; do
        [ -c "/dev/${node##*/}" ] && [ -r "$node/name" ] || continue
        IFS= read -r name < "$node/name" || continue
        case "$name" in
            $2) printf '%s\n' "${node##*/}"; return 0 ;;
        esac
    done
    return 1
}

. "$1"
if [ "$count" -eq 0 ]; then
    echo 'FAIL  empty section'
    exit 1
fi
exit "$failed"
