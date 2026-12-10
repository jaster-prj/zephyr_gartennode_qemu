# GartenNode QEMU

Out-of-tree project for running GartenNode STM32L431KC firmware under QEMU.
The target is a QEMU machine model for the STM32L431KC plus an emulated
bxCAN-compatible controller connected to a host UDP CAN gateway.

## Status

The GartenNode STM32L431KC machine, preliminary bxCAN device, and UDP-CAN
backend build and pass QTest-based CAN transmit/receive integration tests.
The production Zephyr application boots, initializes its SPI NOR settings
storage, and starts the CANopen stack. ADC-backed pH/ORP/pressure input is
available through QMP. The model also supports multiple DS18B20 devices over
1-Wire and distance-scaled HC-SR04 echo pulses.

QEMU already contains an STM32L4x5 SoC model and a B-L475E-IOT01A machine.
Those are useful reuse points, but they are not an STM32L431KC model. This
project specializes the L4x5 memory sizes for the L431KC and adds bxCAN.

## Design targets

- Build from a pinned upstream QEMU release using local patch series; do not
  require a permanent full QEMU fork.
- Emulate the Cortex-M4, STM32L4 memory map, clocks, GPIO, ADC, UART, flash,
  and other peripherals required to boot the GartenNode application.
- Model the STM32L431 bxCAN register interface sufficiently for Zephyr's
  STM32 bxCAN driver, including TX/RX mailboxes, acceptance filters, status,
  and interrupts.
- Bridge CAN frames to a UDP peer so the emulator can communicate with
  containers without host CAN interfaces or elevated privileges.
- Provide a reproducible build and smoke/integration tests.

## Pinned QEMU source

The initial baseline is QEMU `v11.1.3`. The upstream checkout is intentionally
kept out of this repository (`qemu-src/`); project-specific changes belong in
`patches/` and are applied by the build script. The baseline build was
successfully compiled in the development environment.

```sh
./scripts/build-qemu.sh
```

The build produces `build/qemu-system-arm`. Required host tools include Git,
Python 3, Meson, Ninja, a C compiler, and the development dependencies listed
by QEMU for Linux system emulation.

## UDP CAN gateway protocol

The initial interoperability target is the existing
`zephyr-native-linux-udp-can` wire format:

| Offset | Size | Meaning |
| --- | ---: | --- |
| 0 | 4 | CAN identifier, little-endian |
| 4 | 1 | DLC |
| 5 | 1 | flags |
| 6 | 2 | reserved |
| 8 | 64 | data bytes |

Datagrams are fixed at 72 bytes: the 8-byte header followed by a 64-byte
payload area. Only classic CAN frames (DLC 0–8) are supported. Configure the
UDP peer and QEMU's local bind port separately:

```sh
python3 -c "from pathlib import Path; Path('gartennode-w25q128.img').write_bytes(b'\xff' * (16 * 1024 * 1024))"

build/qemu-system-arm \
  -M gartennode,canbus=bus0,boot-vector-offset=0x10400 \
  -object can-bus,id=bus0 \
  -object can-host-udp,id=udp0,canbus=bus0,host=127.0.0.1,port=39001,local-port=39002 \
  -drive if=pflash,index=0,format=raw,file=gartennode-w25q128.img \
  -kernel /path/to/zephyr.elf -nographic
```

Use `boot-vector-offset=0` for images linked at the start of flash. The
`0x10400` value is for the Zephyr 4.5 production image, whose MCUboot slot
begins at flash offset `0x10000` and whose 1 KiB image header puts the vector
table at `0x10400`. Use `0x10200` for older images with a 512-byte header.
This directly boots the application and does not emulate MCUboot itself.
The optional `if=pflash,index=0` drive backs the 16 MiB W25Q128JV. Use an
erased (`0xff`) image for a fresh flash; keeping the same image file preserves
external settings storage between emulator runs.

## Firmware integration tests

The QEMU repository owns model tests: QEMU peripherals, UDP-CAN framing, and
the codec. Production firmware acceptance tests, module profiles, and the MQTT
environment bridge live in the corresponding firmware source repository under
`testbed/qemu_*`; this keeps module-specific behavior with its ECU component.
Run those tests there when validating a new firmware build. See
`zephyr_gartennode_zysternenmodul/docs/virtual-garden-qemu-tests.md` for the
current Zysternenmodule MQTT/CANopen/HA contract and production test command.

Run codec and QEMU model integration tests with:

```sh
python3 -m unittest discover -s tests -v
```

## Firmware compatibility

Hardware timing, interrupt corner cases, reset behavior, and interoperability
with the real container gateway still need validation.
