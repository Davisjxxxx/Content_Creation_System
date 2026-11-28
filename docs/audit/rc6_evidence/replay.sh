#!/usr/bin/env bash
# Run a single receipt-producing probe in a disposable Linux desktop environment.
set -euo pipefail
mode=${1:?Choose original, source, or candidate}
probe=${2:?Choose a probe}
shift 2
here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$here/../../.." && pwd)
venv=$(realpath "${RC6_TEST_VENV:?Set RC6_TEST_VENV to the Python 3.14.4 build venv}")
version=candidate
env_args=(--setenv PYTHONPATH /checks)
case "$mode" in
  original)
    src=$(realpath "${RC5_SOURCE_DIR:-$repo/../avatar_rc5}")
    bundle=$(realpath "${RC5_BUNDLE:-$src/dist/AvatarV2.rc5}")
    version=original
    ;;
  source|candidate)
    src=$repo
    bundle=$(realpath "${RC6_BUNDLE:-$repo/dist/AvatarV2.rc6}")
    if [[ $mode == source ]]; then
      env_args=(--setenv PYTHONPATH /src:/checks --setenv RC6_SOURCE 1)
    fi
    ;;
  *) printf >&2 'Unrecognized replay mode %s\n' "$mode"; exit 2 ;;
esac
case "$probe" in
  binary_probe|boundary_probe|corrective_probe|ui_probe) ;;
  *) printf >&2 'Unrecognized probe %s\n' "$probe"; exit 2 ;;
esac
test -f "$here/$version/$probe.py"
test -x "$bundle/AvatarV2"
state=$(mktemp -d)
mkdir -m 700 "$state"/{home,tmp,runtime}
printf 'Fixture receipts in %s\n' "$state"

bwrap --die-with-parent --unshare-all --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --symlink usr/sbin /sbin --ro-bind /etc /etc --dev /dev --proc /proc --ro-bind /sys /sys \
  --tmpfs /run --bind "$state/tmp" /tmp --bind "$state/home" /home/test --bind "$state/runtime" /runtime \
  --ro-bind "$src" /src --ro-bind "$bundle" /rc --ro-bind "$venv" /venv --ro-bind "$here" /checks \
  --chdir /tmp --setenv PATH "/checks/$version/bin:/venv/bin:/usr/bin:/bin" --setenv HOME /home/test \
  --setenv XDG_RUNTIME_DIR /runtime --setenv AVATAR_V2_HOME /home/test/app \
  --setenv LANG C.UTF-8 --setenv PYTHONDONTWRITEBYTECODE 1 "${env_args[@]}" \
  /venv/bin/python "/checks/$version/$probe.py" "$@"
