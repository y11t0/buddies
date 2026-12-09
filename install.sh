#!/bin/sh
# Installs the buddies client: the build for this machine from the project's
# releases, checked against the checksums published with it.
#
#   curl -fsSL https://raw.githubusercontent.com/y11t0/buddies/main/install.sh | sh
#
# BUDDIES_VERSION names a release (v0.1.0) to install in place of the latest,
# and BUDDIES_INSTALL_DIR a folder to put it in, in place of ~/.local/bin.
set -eu

releases="https://github.com/y11t0/buddies/releases"
into="${BUDDIES_INSTALL_DIR:-$HOME/.local/bin}"

case "$(uname -s) $(uname -m)" in
    "Darwin arm64") target=aarch64-apple-darwin ;;
    "Darwin x86_64") target=x86_64-apple-darwin ;;
    "Linux x86_64") target=x86_64-unknown-linux-musl ;;
    "Linux aarch64" | "Linux arm64") target=aarch64-unknown-linux-musl ;;
    *)
        echo "There is no built buddies for $(uname -s) $(uname -m). With Rust installed:" >&2
        echo "  cargo install --git https://github.com/y11t0/buddies buddies" >&2
        exit 1
        ;;
esac

if [ -n "${BUDDIES_VERSION:-}" ]; then
    from="$releases/download/$BUDDIES_VERSION"
else
    from="$releases/latest/download"
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fetch() {
    curl -fsSL -o "$work/$1" "$from/$1" || {
        echo "Could not download $from/$1" >&2
        exit 1
    }
}

archive="buddies-$target.tar.gz"
fetch "$archive"
fetch sha256sums.txt

if command -v sha256sum >/dev/null 2>&1; then
    found="$(sha256sum "$work/$archive" | cut -d ' ' -f 1)"
else
    found="$(shasum -a 256 "$work/$archive" | cut -d ' ' -f 1)"
fi
published="$(grep " $archive\$" "$work/sha256sums.txt" | cut -d ' ' -f 1)"
if [ -z "$published" ] || [ "$found" != "$published" ]; then
    echo "The download does not match the checksum published with it. Nothing was installed." >&2
    exit 1
fi

tar -xzf "$work/$archive" -C "$work"
mkdir -p "$into"
mv "$work/buddies" "$into/buddies"

echo "$("$into/buddies" --version) is at $into/buddies"
case ":$PATH:" in
    *":$into:"*) ;;
    *) echo "$into is not on your PATH. Add it:  export PATH=\"$into:\$PATH\"" ;;
esac
echo "Next: buddies login"
