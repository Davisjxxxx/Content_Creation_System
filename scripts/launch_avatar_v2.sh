#!/usr/bin/env bash
# Avatar V2 desktop launcher — cwd-independent and rollback-safe.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The system Python is 3.14 and its GTK bindings (gi) exist only for 3.14, so .venv314 is the
# current environment. .venv (Python 3.12) is kept as a rollback for tests and the CLI:
#   AVATAR_V2_PYTHON="$APP_DIR/.venv/bin/python" scripts/launch_avatar_v2.sh
if [ -n "${AVATAR_V2_PYTHON:-}" ]; then
    PYTHON_BIN="$AVATAR_V2_PYTHON"
elif [ -x "$APP_DIR/.venv314/bin/python" ]; then
    PYTHON_BIN="$APP_DIR/.venv314/bin/python"
else
    PYTHON_BIN="$APP_DIR/.venv/bin/python"
fi

# Explicit rollback route: force the archived/preserved production V2 installation.
if [ "${AVATAR_V2_ROLLBACK_LEGACY:-0}" = "1" ]; then
    LEGACY_BUILD="${AVATAR_V2_LEGACY_DIR:-$APP_DIR/dist/AvatarV2}"
    if [ ! -x "$LEGACY_BUILD/AvatarV2" ]; then
        echo "Legacy production build not found at $LEGACY_BUILD/AvatarV2" >&2
        exit 1
    fi
    exec "$LEGACY_BUILD/AvatarV2" "$@"
fi

# Isolated release-candidate launch: run an explicit candidate dir or dist/AvatarV2.rc* without touching production dist/AvatarV2!
if [ -n "${AVATAR_V2_CANDIDATE_DIR:-}" ]; then
    if [ ! -x "$AVATAR_V2_CANDIDATE_DIR/AvatarV2" ]; then
        echo "Release candidate not found at $AVATAR_V2_CANDIDATE_DIR/AvatarV2" >&2
        exit 1
    fi
    exec "$AVATAR_V2_CANDIDATE_DIR/AvatarV2" "$@"
fi
if [ "${AVATAR_V2_RC7:-0}" = "1" ]; then
    RC7_BUILD="$APP_DIR/dist/AvatarV2.rc7"
    if [ ! -x "$RC7_BUILD/AvatarV2" ]; then
        echo "RC7 bundle not found at $RC7_BUILD/AvatarV2" >&2
        exit 1
    fi
    export AVATAR_V2_HOME="${AVATAR_V2_HOME:-$HOME/.avatar_v2_rc7}"
    exec "$RC7_BUILD/AvatarV2" "$@"
fi
if [ "${AVATAR_V2_RC6:-0}" = "1" ]; then
    RC6_BUILD="$APP_DIR/dist/AvatarV2.rc6"
    if [ ! -x "$RC6_BUILD/AvatarV2" ]; then
        echo "RC6 bundle not found at $RC6_BUILD/AvatarV2" >&2
        exit 1
    fi
    export AVATAR_V2_HOME="${AVATAR_V2_HOME:-$HOME/.avatar_v2_rc6}"
    exec "$RC6_BUILD/AvatarV2" "$@"
fi
if [ "${AVATAR_V2_RC5:-0}" = "1" ]; then
    RC5_BUILD="$APP_DIR/dist/AvatarV2.rc5"
    if [ ! -x "$RC5_BUILD/AvatarV2" ]; then
        echo "RC5 bundle not found at $RC5_BUILD/AvatarV2" >&2
        exit 1
    fi
    export AVATAR_V2_HOME="${AVATAR_V2_HOME:-$HOME/.avatar_v2_rc5}"
    exec "$RC5_BUILD/AvatarV2" "$@"
fi
if [ "${AVATAR_V2_RC4:-0}" = "1" ]; then
    RC4_BUILD="$APP_DIR/dist/AvatarV2.rc4"
    if [ ! -x "$RC4_BUILD/AvatarV2" ]; then
        echo "RC4 bundle not found at $RC4_BUILD/AvatarV2" >&2
        exit 1
    fi
    exec "$RC4_BUILD/AvatarV2" "$@"
fi
if [ "${AVATAR_V2_RC3:-0}" = "1" ]; then
    RC3_BUILD="$APP_DIR/dist/AvatarV2.rc3"
    if [ ! -x "$RC3_BUILD/AvatarV2" ]; then
        echo "RC3 bundle not found at $RC3_BUILD/AvatarV2" >&2
        exit 1
    fi
    exec "$RC3_BUILD/AvatarV2" "$@"
fi
if [ "${AVATAR_V2_RC2:-0}" = "1" ]; then
    RC2_BUILD="$APP_DIR/dist/AvatarV2.rc2"
    if [ ! -x "$RC2_BUILD/AvatarV2" ]; then
        echo "RC2 bundle not found at $RC2_BUILD/AvatarV2" >&2
        exit 1
    fi
    exec "$RC2_BUILD/AvatarV2" "$@"
fi
NEXT_BUILD="$APP_DIR/dist/AvatarV2.next"
if [ "${AVATAR_V2_CANDIDATE:-0}" = "1" ]; then
    if [ ! -x "$NEXT_BUILD/AvatarV2" ]; then
        echo "Release candidate not found at $NEXT_BUILD/AvatarV2" >&2
        exit 1
    fi
    exec "$NEXT_BUILD/AvatarV2" "$@"
fi

# Explicit promotion only: never silently replace production dist/AvatarV2 with an unapproved RC!
if [ "${AVATAR_V2_PROMOTE_NEXT:-0}" = "1" ] && [ -x "$NEXT_BUILD/AvatarV2" ] && ! pgrep -f "$APP_DIR/dist/AvatarV2/AvatarV2" >/dev/null 2>&1; then
    if [ -d "$APP_DIR/dist/AvatarV2" ]; then
        mv "$APP_DIR/dist/AvatarV2" "$APP_DIR/dist/AvatarV2-prev-$(date +%Y%m%d-%H%M%S)"
    fi
    mv "$NEXT_BUILD" "$APP_DIR/dist/AvatarV2"
fi

# Prefer the tested PyInstaller production build when it exists, unless AVATAR_V2_FROM_SOURCE=1.
# The previous build is preserved under dist/ for rollback (see docs/RECOVERY_AND_ROLLBACK.md).
if [ "${AVATAR_V2_FROM_SOURCE:-0}" != "1" ] && [ -x "$APP_DIR/dist/AvatarV2/AvatarV2" ]; then
    exec "$APP_DIR/dist/AvatarV2/AvatarV2" "$@"
fi

if [ ! -x "$PYTHON_BIN" ]; then
    echo "Avatar V2 environment not found at $PYTHON_BIN" >&2
    echo "Create it with: python3.14 -m venv --system-site-packages .venv314 && .venv314/bin/pip install -e '.[desktop,dev]'" >&2
    exit 1
fi

cd "$APP_DIR"
exec "$PYTHON_BIN" -m avatar_v2.desktop "$@"
