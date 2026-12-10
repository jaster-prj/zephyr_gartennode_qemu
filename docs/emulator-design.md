# Emulator design and implementation plan

## Existing upstream QEMU support

The pinned QEMU `v11.1.3` source includes STM32L4x5 RCC, GPIO, EXTI, SYSCFG,
USART, and a generic CAN emulation bus. GartenNode specializes its L431KC
memory layout to 256 KiB flash and 64 KiB SRAM1 with no SRAM2, and adds bxCAN
at `0x40006400`.

The board DTS also enables SPI1 with external W25Q128JV storage, I2C1, RTC,
and IWDG in addition to USART1 and CAN. SPI1 and W25Q128JV now support the
production application's settings storage. I2C1 implements the STM32L4
controller and connects a PCF8575 model at address `0x27`; RTC and IWDG
remain unimplemented.

## Current model

- GartenNode QEMU machine uses Cortex-M4 and the STM32L431KC memory map.
- `boot-vector-offset` selects where the address-zero flash alias reads its
  vector table. A Zephyr 4.5 production ELF built for MCUboot slot 0 needs
  `0x10400` (slot offset `0x10000` plus its 1 KiB image header); older images
  with a 512-byte header need `0x10200`. An image linked at flash base uses
  zero. QEMU directly boots the application and does not emulate MCUboot.
- bxCAN covers the basic registers, TX mailboxes, RX FIFO/filter handling, and
  IRQ wiring. Bus timing and detailed error behavior remain simplified.
- `can-host-udp` transports the fixed 72-byte Zephyr native UDP-CAN format.
  Classic CAN DLC values 0–8 are supported; CAN FD is rejected.
- The firmware-repository testbed environment bridge subscribes to
  module-scoped MQTT sensor topics and injects ADC, DS18B20, and HC-SR04 inputs
  through QMP. It can publish configured GPIO actor state to MQTT. UDP is
  exclusively for CAN transport; module profiles and this bridge are not part
  of the shared QEMU model.
- SPI1 reuses QEMU's STM32F2xx SPI register model and connects a W25Q128JV
  model. SPI IRQ and hardware NSS behavior were added for this integration.
  A `-drive if=pflash,index=0` backend can persist its 16 MiB contents between
  runs.
- I2C1 models the STM32L4 v2 controller register interface used by Zephyr and
  supports interrupt-driven transfers, repeated starts, reloads, and STOP.
  The PCF8575 provides 16 quasi-bidirectional pins and QOM properties for
  external input state and output-latch observation.

## Verification and remaining work

- [x] Pin and build upstream QEMU v11.1.3 with project patches.
- [x] Add a tested native UDP-CAN codec.
- [x] Add L431KC machine/SoC specialization and bxCAN.
- [x] Add QTest coverage for bxCAN-to-UDP transmit, UDP-to-bxCAN receive, and
      filter matching, FIFO dequeue, extended/RTR frames, and TX mailbox status.
- [x] Boot the production Zephyr ELF, initialize settings storage, and start
      the CANopen stack; production behavior is covered in the firmware repo.
- [ ] Test CANopen behavior with the real UDP gateway and a container peer.
- [x] Add QMP ADC input properties and GPIO state observation.
- [x] Expose ADC input properties for STM32L4 conversions; module-specific
      sensor mappings are maintained with firmware.
- [x] Implement multi-device DS18B20 ROM search, addressing, and scratchpad
      reads on the PA6 GPIO 1-Wire bus.
- [x] Model HC-SR04 trigger PA4 and distance-scaled echo PA5 from QMP
      millimeter properties.
- [ ] Verify Relais and I/O module production electrical behavior against the
      PCF8575 model.

The STM32L4 sensor models support the required firmware access patterns.
Firmware-specific end-to-end coverage is maintained by each module source
repository and is intentionally not part of the QEMU-model test command.
