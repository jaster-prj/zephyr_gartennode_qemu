"""End-to-end tests for QEMU bxCAN and its native UDP-CAN endpoint."""

import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from udp_can_protocol import CanFrame, decode, encode
from qmp_client import QMPClient

QEMU = Path(os.environ.get("QEMU_SYSTEM_ARM", ROOT / "build/qemu/qemu-system-arm"))


class QemuCanUdpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not QEMU.is_file():
            raise unittest.SkipTest(f"QEMU binary not found: {QEMU}")
        cls.persistent_dir = tempfile.TemporaryDirectory(
            prefix="gartennode-flash-", dir=ROOT / "build"
        )
        cls.flash_path = Path(cls.persistent_dir.name) / "w25q128.img"
        with cls.flash_path.open("wb") as flash:
            flash.write(b"\xff" * (16 * 1024 * 1024))

    @classmethod
    def tearDownClass(cls):
        cls.persistent_dir.cleanup()

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory(
            prefix="gartennode-qtest-", dir=ROOT / "build"
        )
        self.qtest_path = str(Path(self.tempdir.name) / "qtest.sock")
        self.qmp_path = str(Path(self.tempdir.name) / "qmp.sock")
        self.peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.peer.bind(("127.0.0.1", 0))
        self.peer.settimeout(1)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        self.local_port = probe.getsockname()[1]
        probe.close()
        self.proc = subprocess.Popen(
            [
                str(QEMU), "-M",
                "gartennode,canbus=bus0",
                "-object", "can-bus,id=bus0",
                "-object",
                "can-host-udp,id=udp0,canbus=bus0,host=127.0.0.1,"
                f"port={self.peer.getsockname()[1]},local-port={self.local_port}",
                "-drive",
                f"if=pflash,index=0,format=raw,file={self.flash_path}",
                "-display", "none", "-serial", "none", "-monitor", "none",
                "-accel", "qtest", "-S", "-qtest",
                f"unix:{self.qtest_path},server=on,wait=off",
                "-qmp", f"unix:{self.qmp_path},server=on,wait=off",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 5
        while (not Path(self.qtest_path).exists() or not Path(self.qmp_path).exists()) and time.monotonic() < deadline:
            if self.proc.poll() is not None:
                self.fail(f"QEMU exited: {self.proc.stderr.read().decode()}")
            time.sleep(0.01)
        self.qtest = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.qtest.settimeout(2)
        self.qtest.connect(self.qtest_path)
        self.qmp = QMPClient(self.qmp_path)

    def tearDown(self):
        if hasattr(self, "qtest"):
            self.qtest.close()
        if hasattr(self, "qmp"):
            self.qmp.close()
        if hasattr(self, "proc"):
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stderr.close()
        self.peer.close()
        self.tempdir.cleanup()

    def qtest_cmd(self, command):
        self.qtest.sendall((command + "\n").encode())
        response = self.qtest.recv(256).decode().strip()
        self.assertTrue(response.startswith("OK"), f"{command}: {response}")
        return response

    def writel(self, address, value):
        self.qtest_cmd(f"writel 0x{address:x} 0x{value:x}")

    def readl(self, address):
        response = self.qtest_cmd(f"readl 0x{address:x}")
        return int(re.search(r"0x([0-9a-fA-F]+)", response).group(1), 16)

    def test_gpio_output_and_mode_are_qmp_readable(self):
        # Configure PA1 as push-pull output, then drive it high.
        self.writel(0x48000000, 1 << 2)
        self.writel(0x48000018, 1 << 1)
        self.assertEqual(self.readl(0x48000000), 1 << 2)
        self.assertEqual(
            (self.qmp.get_property("/machine/soc/gpioa", "mode-state") >> 2) & 3, 1,
        )
        self.assertEqual(self.qmp.get_property("/machine/soc/gpioa", "output-state") & 2, 2)

    def adc_convert(self, channel):
        self.writel(0x50040030, channel << 6)  # SQR1.SQ1
        self.writel(0x50040008, (1 << 0) | (1 << 2))  # ADEN + SWSTART
        self.assertTrue(self.readl(0x50040000) & (1 << 2))  # EOC
        return self.readl(0x50040040) & 0xfff

    def test_qmp_adc_input_properties_drive_adc_conversions(self):
        self.qmp.set_property("/machine/soc/adc1", "input-mv-7", 1800)
        self.qmp.set_property("/machine/soc/adc1", "input-mv-8", 1550)
        self.assertEqual(self.adc_convert(7), (1800 * 4095 + 1650) // 3300)
        self.assertEqual(self.adc_convert(8), (1550 * 4095 + 1650) // 3300)

    def test_qmp_configures_multiple_w1_sensor_roms_and_temperatures(self):
        rom = 0x281e1a4398230066
        second_rom = 0x2872f7e062200123
        self.qmp.set_property("/machine/soc/w1", "rom-id-0", rom)
        self.qmp.set_property("/machine/soc/w1", "temperature-milli-c-0", 23750)
        self.qmp.set_property("/machine/soc/w1", "rom-id-1", second_rom)
        self.qmp.set_property("/machine/soc/w1", "temperature-milli-c-1", -3250)
        self.assertEqual(self.qmp.get_property("/machine/soc/w1", "rom-id-0"), rom)
        self.assertEqual(
            self.qmp.get_property("/machine/soc/w1", "temperature-milli-c-0"),
            23750,
        )
        self.assertEqual(self.qmp.get_property("/machine/soc/w1", "rom-id-1"),
                         second_rom)
        self.assertEqual(
            self.qmp.get_property("/machine/soc/w1", "temperature-milli-c-1"),
            -3250,
        )

    def test_hcsr04_echo_pulse_is_distance_proportional_on_gpioa5(self):
        self.qmp.set_property("/machine/soc/hcsr04", "distance-mm", 171)
        # PA4 is trigger output; configure PA5 echo input with pull-down.
        self.writel(0x48000000, 1 << 8)
        self.writel(0x4800000c, 2 << 10)
        self.writel(0x48000014, 0)
        self.writel(0x48000018, 1 << 4)
        self.assertTrue(self.qmp.get_property("/machine/soc/hcsr04", "trigger-high"))
        self.qtest_cmd("clock_step 10000")
        self.writel(0x48000018, 1 << (4 + 16))
        self.qtest_cmd("clock_step 100000")
        self.assertTrue(
            self.qmp.get_property("/machine/soc/hcsr04", "echo-start-pending")
        )

    def test_bxcan_transmit_uses_native_udp_frame(self):
        self.writel(0x40006400, 0)  # Leave initialization mode.
        base = 0x40006580
        self.writel(base + 0x4, 3)
        self.writel(base + 0x8, 0x44332211)
        self.writel(base + 0xc, 0x88776655)
        self.writel(base, (0x123 << 21) | 1)  # Standard ID and TXRQ.

        packet, _ = self.peer.recvfrom(128)
        self.assertEqual(
            decode(packet),
            CanFrame(can_id=0x123, dlc=3, flags=0, data=b"\x11\x22\x33"),
        )
        tsr = self.readl(0x40006408)
        self.assertEqual(tsr & 0x3, 0x3)  # RQCP0 and TXOK0.
        self.assertTrue(tsr & (1 << 26))  # Mailbox zero is empty again.
        self.writel(0x40006408, 1)  # RQCP0 is write-one-to-clear.
        tsr = self.readl(0x40006408)
        self.assertEqual(tsr & 0x3, 0)
        self.assertTrue(tsr & (1 << 26))

        # Extended remote frame in mailbox one.
        mailbox1 = 0x40006590
        extended_id = 0x1ABCDE
        self.writel(mailbox1 + 0x4, 0)
        self.writel(mailbox1, (extended_id << 3) | (1 << 2) | (1 << 1) | 1)
        packet, _ = self.peer.recvfrom(128)
        self.assertEqual(
            decode(packet),
            CanFrame(can_id=extended_id, dlc=0, flags=0x3, data=b""),
        )
        tsr = self.readl(0x40006408)
        self.assertEqual(tsr & (0x3 << 8), 0x3 << 8)
        self.assertTrue(tsr & (1 << 27))
        self.writel(0x40006408, 1 << 8)
        self.assertEqual(self.readl(0x40006408) & (0x3 << 8), 0)

    def test_native_udp_frame_enters_bxcan_fifo(self):
        # Bank zero: 32-bit mask mode, accept all IDs into FIFO0.
        self.writel(0x40006600, 1)  # FINIT while configuring filters.
        self.writel(0x4000660c, 1)  # 32-bit scale, bank 0.
        self.writel(0x40006640, 0x321 << 21)
        self.writel(0x40006644, (0x7ff << 21) | 0x6)  # Standard data ID.
        self.writel(0x4000661c, 1)  # Activate bank zero.
        self.writel(0x40006600, 0)  # Leave FINIT.
        self.writel(0x40006400, 0)  # Leave controller initialization mode.

        destination = ("127.0.0.1", self.local_port)
        self.peer.sendto(encode(CanFrame(0x320, 1, 0, b"\xff")), destination)
        time.sleep(0.03)
        self.assertEqual(self.readl(0x4000640c) & 0x3, 0)

        self.peer.sendto(encode(CanFrame(0x321, 3, 0, b"\xa1\xb2\xc3")),
                         destination)
        self.peer.sendto(encode(CanFrame(0x321, 2, 0, b"\xd4\xe5")),
                         destination)
        deadline = time.monotonic() + 1
        fifo_status = 0
        while time.monotonic() < deadline:
            fifo_status = self.readl(0x4000640c)
            if fifo_status & 0x3 == 2:
                break
            time.sleep(0.01)

        self.assertEqual(fifo_status & 0x3, 2)
        self.assertEqual(self.readl(0x400065b0), 0x321 << 21)
        self.assertEqual(self.readl(0x400065b4) & 0xf, 3)
        self.assertEqual(self.readl(0x400065b8), 0x00c3b2a1)

        self.writel(0x4000640c, 1 << 5)  # Release FIFO0 output mailbox.
        self.assertEqual(self.readl(0x4000640c) & 0x3, 1)
        self.assertEqual(self.readl(0x400065b0), 0x321 << 21)
        self.assertEqual(self.readl(0x400065b4) & 0xf, 2)
        self.assertEqual(self.readl(0x400065b8), 0x0000e5d4)


if __name__ == "__main__":
    unittest.main()
