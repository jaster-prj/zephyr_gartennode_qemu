#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QEMU_TAG="${QEMU_TAG:-v11.1.3}"
SOURCE_DIR="${QEMU_SOURCE_DIR:-$ROOT/qemu-src}"
BUILD_DIR="${QEMU_BUILD_DIR:-$ROOT/build/qemu}"
OUTPUT_DIR="$ROOT/build"

if ! git -C "$SOURCE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git clone --depth 1 --branch "$QEMU_TAG" \
        https://gitlab.com/qemu-project/qemu.git "$SOURCE_DIR"
fi

actual_tag="$(git -C "$SOURCE_DIR" describe --tags --exact-match 2>/dev/null || true)"
if [[ "$actual_tag" != "$QEMU_TAG" ]]; then
    echo "QEMU source at $SOURCE_DIR is '$actual_tag', expected '$QEMU_TAG'." >&2
    echo "Set QEMU_SOURCE_DIR to a checkout of $QEMU_TAG or remove the checkout." >&2
    exit 1
fi

patch_is_present() {
    case "${1##*/}" in
        0001-gartennode-stm32l431-qemu.patch)
            grep -q '^config GARTENNODE$' "$SOURCE_DIR/hw/arm/Kconfig" &&
                [[ -f "$SOURCE_DIR/hw/arm/gartennode.c" ]] &&
                [[ -f "$SOURCE_DIR/hw/net/can/stm32_bxcan.c" ]] &&
                [[ -f "$SOURCE_DIR/net/can/can_udp.c" ]]
            ;;
        0002-stm32l4x5-gpio-qmp-input-state.patch)
            grep -q 'object_property_add(obj, "input-state"' \
                "$SOURCE_DIR/hw/gpio/stm32l4x5_gpio.c" &&
                grep -q 'object_property_add_uint32_ptr(obj, "input-register"' \
                    "$SOURCE_DIR/hw/gpio/stm32l4x5_gpio.c"
            ;;
        0003-stm32l4-i2c-pcf8575.patch)
            [[ -f "$SOURCE_DIR/hw/arm/stm32l4_i2c.c" ]] &&
                [[ -f "$SOURCE_DIR/include/hw/arm/stm32l4_i2c.h" ]] &&
                grep -q "stm32l4_i2c.c" "$SOURCE_DIR/hw/arm/meson.build"
            ;;
        *)
            return 1
            ;;
    esac
}

shopt -s nullglob
patches=("$ROOT"/patches/*.patch)
for patch_file in "${patches[@]}"; do
    if git -C "$SOURCE_DIR" apply --check "$patch_file" >/dev/null 2>&1; then
        git -C "$SOURCE_DIR" apply "$patch_file"
    elif git -C "$SOURCE_DIR" apply --reverse --check "$patch_file" \
        >/dev/null 2>&1; then
        echo "Already applied: ${patch_file##*/}"
    elif patch_is_present "$patch_file"; then
        echo "Already applied with local changes: ${patch_file##*/}"
    else
        echo "Patch does not apply cleanly: $patch_file" >&2
        exit 1
    fi
done

if [[ -n "${GARTENNODE_QEMU_DEVICE_DIR:-}" ]]; then
    installer="$GARTENNODE_QEMU_DEVICE_DIR/install-qemu-device.sh"
    if [[ ! -x "$installer" ]]; then
        echo "Module QEMU device installer is missing or not executable: $installer" >&2
        exit 1
    fi
    "$installer" "$SOURCE_DIR"
fi

mkdir -p "$BUILD_DIR" "$OUTPUT_DIR"
if [[ ! -f "$BUILD_DIR/build.ninja" ]]; then
    mkdir -p "$BUILD_DIR"
    (cd "$BUILD_DIR" && "$SOURCE_DIR/configure" \
        --target-list=arm-softmmu \
        --disable-werror \
        --disable-docs \
        --disable-guest-agent \
        --disable-tools \
        --enable-system)
fi

ninja -C "$BUILD_DIR" qemu-system-arm
install -m 0755 "$BUILD_DIR/qemu-system-arm" "$OUTPUT_DIR/qemu-system-arm"
echo "Built $OUTPUT_DIR/qemu-system-arm"
