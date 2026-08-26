#!/bin/sh
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
bootstrap="$script_dir/bootstrap.py"

if command -v python3 >/dev/null 2>&1; then
    exec python3 "$bootstrap" "$@"
fi
if command -v python >/dev/null 2>&1; then
    exec python "$bootstrap" "$@"
fi
if command -v uv >/dev/null 2>&1; then
    exec uv run --no-project --python 3.11 "$bootstrap" "$@"
fi

system=$(uname -s)
machine=$(uname -m)
if [ -n "${AIPERF_SKILL_RUNTIME_DIR:-}" ]; then
    runtime_dir=$AIPERF_SKILL_RUNTIME_DIR
elif [ "$system" = 'Darwin' ]; then
    runtime_dir=$HOME/Library/Application\ Support/aiperf-cloud-benchmark
else
    runtime_dir=${XDG_DATA_HOME:-$HOME/.local/share}/aiperf-cloud-benchmark
fi
bin_dir=$runtime_dir/bin
if [ -x "$bin_dir/uv" ]; then
    exec "$bin_dir/uv" run --no-project --python 3.11 "$bootstrap" "$@"
fi

case "$system/$machine" in
    Linux/x86_64)
        asset='uv-x86_64-unknown-linux-gnu.tar.gz'
        expected='68a509da24b06b4223a1c0175fb5eb5bc79342b76cbeff0cfe51ac3f5b17b6b2'
        ;;
    Linux/aarch64|Linux/arm64)
        asset='uv-aarch64-unknown-linux-gnu.tar.gz'
        expected='9bf43b4d1a07665bf64d4c4e710930b382321a785e0eb10aac07f46471f86a31'
        ;;
    Darwin/x86_64)
        asset='uv-x86_64-apple-darwin.tar.gz'
        expected='b3b2137477cf96c9686ebfb71524614cec780c673fd73e59bce099aef02e70e8'
        ;;
    Darwin/arm64|Darwin/aarch64)
        asset='uv-aarch64-apple-darwin.tar.gz'
        expected='5bb0e5fe008a773c3dbcb97ff79cd89e1241464fe9d2f986d52ad8f1b037bd62'
        ;;
    *)
        echo "Automatic uv installation does not support $system/$machine" >&2
        exit 1
        ;;
esac

mkdir -p "$bin_dir"
temporary=$(mktemp -d "${TMPDIR:-/tmp}/aiperf-bootstrap.XXXXXX")
trap 'rm -rf -- "$temporary"' EXIT HUP INT TERM
archive=$temporary/$asset
url=https://github.com/astral-sh/uv/releases/download/0.12.5/$asset
echo "Downloading verified uv 0.12.5 from $url"
if command -v curl >/dev/null 2>&1; then
    curl --fail --location --silent --show-error "$url" --output "$archive"
elif command -v wget >/dev/null 2>&1; then
    wget -q "$url" -O "$archive"
else
    echo 'Neither curl nor wget is available to download uv.' >&2
    exit 1
fi
if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum "$archive" | awk '{print $1}')
elif command -v shasum >/dev/null 2>&1; then
    actual=$(shasum -a 256 "$archive" | awk '{print $1}')
else
    echo 'No SHA-256 utility is available to verify uv.' >&2
    exit 1
fi
if [ "$actual" != "$expected" ]; then
    echo "uv archive checksum mismatch: $actual" >&2
    exit 1
fi
tar -xzf "$archive" -C "$temporary"
uv_path=$(find "$temporary" -type f -name uv -print | head -n 1)
if [ -z "$uv_path" ]; then
    echo 'Downloaded uv archive did not contain uv.' >&2
    exit 1
fi
cp "$uv_path" "$bin_dir/uv"
chmod 755 "$bin_dir/uv"
rm -rf -- "$temporary"
trap - EXIT HUP INT TERM
exec "$bin_dir/uv" run --no-project --python 3.11 "$bootstrap" "$@"
