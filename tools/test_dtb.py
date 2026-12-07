"""Host-side checks for the DTB result parser and reference payload."""
import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

import dtb


class DtbTests(unittest.TestCase):
    def test_parses_save_result(self):
        result = dtb.parse_result(
            "44956 bytes in 155 deciseconds. 2900 bytes per second. SAVE score: 8x",
            "save",
        )
        self.assertEqual(result, {
            "bytes": 44956, "seconds": 15.5, "bps": 2900, "score": 8, "ratio": 7.86,
        })

    def test_parses_load_result(self):
        result = dtb.parse_result(
            "44956 bytes in 64 deciseconds. 7024 bytes per second. LOAD score: 18x",
            "load",
        )
        self.assertEqual(result["bytes"], 44956)
        self.assertEqual(result["bps"], 7024)
        self.assertEqual(result["score"], 18)

    def test_keeps_save_and_load_result_blocks_separate(self):
        screen = (
            "44956 bytes in 1212 deciseconds. 371 bytes per second. SAVE score: 1x\n"
            "44956 bytes in 1112 deciseconds. 404 bytes per second. LOAD score: 1x"
        )
        save = dtb.parse_result(screen, "save")
        load = dtb.parse_result(screen, "load")
        self.assertEqual((save["seconds"], save["bps"]), (121.2, 371))
        self.assertEqual((load["seconds"], load["bps"]), (111.2, 404))

    def test_incomplete_or_wrong_operation_is_not_a_result(self):
        self.assertIsNone(dtb.parse_result("44956 bytes in 155 deciseconds", "save"))
        self.assertIsNone(dtb.parse_result(
            "44956 bytes in 155 deciseconds. 2900 bytes per second. LOAD score: 8x", "save"
        ))

    def test_optional_throughput_floors(self):
        result = {"load": {"bps": 7000}, "save": {"bps": 2900}}
        self.assertTrue(dtb.check_minimums(result, 7000, 2800))
        self.assertEqual(result["minimums"]["load"]["passed"], True)
        self.assertEqual(result["minimums"]["save"]["actual_bps"], 2900)

    def test_throughput_floor_fails_below_minimum(self):
        result = {"load": {"bps": 6999}, "save": {"bps": 2799}}
        self.assertFalse(dtb.check_minimums(result, 7000, 2800))
        self.assertFalse(result["minimums"]["load"]["passed"])
        self.assertFalse(result["minimums"]["save"]["passed"])

    def test_no_throughput_floor_is_report_only(self):
        result = {"load": {"bps": 1}, "save": {"bps": 1}}
        self.assertTrue(dtb.check_minimums(result))
        self.assertEqual(result["minimums"], {})

    def test_reports_default_roms(self):
        with patch.dict(os.environ, {"BREADBIN_VICE_ARGS": ""}):
            self.assertEqual(dtb.rom_configuration(), {
                "kernal_rom": "VICE default", "drive_rom": "VICE default",
                "drive_ii_rom": "VICE default",
            })

    def test_reports_custom_rom_basenames_without_paths(self):
        args = ("-kernal /jiffy/JiffyDOS-C64.bin "
                "-dos1541 /jiffy/JiffyDOS_1541-II.bin "
                "-dos1541II /jiffy/JiffyDOS_1541-II.bin")
        with patch.dict(os.environ, {"BREADBIN_VICE_ARGS": args}):
            self.assertEqual(dtb.rom_configuration(), {
                "kernal_rom": "JiffyDOS-C64.bin", "drive_rom": "JiffyDOS_1541-II.bin",
                "drive_ii_rom": "JiffyDOS_1541-II.bin",
            })

    def test_payload_shows_reordered_bytes(self):
        self.assertEqual(len(dtb.DATA), dtb.DATA_END - dtb.DATA_START)
        swapped = bytearray(dtb.DATA)
        swapped[0::2], swapped[1::2] = dtb.DATA[1::2], dtb.DATA[0::2]
        self.assertNotEqual(bytes(swapped), dtb.DATA)
        pages = {dtb.DATA[i:i + 256] for i in range(0, len(dtb.DATA) - 255, 256)}
        self.assertEqual(len(pages), len(dtb.DATA) // 256)

    def run_main(self, result, argv=()):
        out = io.StringIO()
        with patch.object(dtb, "run_one", return_value=dict(result)), contextlib.redirect_stdout(out):
            status = dtb.main(["run", "--std", "pal", *argv])
        return status, json.loads(out.getvalue())

    def test_exit_status_follows_verification_and_floors(self):
        good = {"load_verified": True, "save_verified": True,
                "load": {"bps": 400}, "save": {"bps": 370}}
        self.assertEqual(self.run_main(good)[0], 0)
        self.assertEqual(self.run_main(good, ["--min-load-bps", "7000"])[0], 1)
        for op in ("load", "save"):
            status, line = self.run_main({**good, f"{op}_verified": False},
                                         ["--min-load-bps", "1"])
            self.assertEqual((status, line["ok"]), (1, False))
            self.assertNotIn("minimums", line)

    def test_loader_flags_without_a_loader_are_refused(self):
        for argv in (["--install", "sys 49152"], ["--allow-stock-save"],
                     ["--loader", "x.prg", "--install", "x" * 40]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                dtb.main(["run", *argv])

    def saved_disk(self):
        """A D64 holding the benchmark's file as CBM DOS leaves it: 177 blocks on tracks 1-9."""
        image = bytearray(683 * 256)
        def at(t, s):
            return (sum(21 if i < 18 else 19 if i < 25 else 18 if i < 31 else 17
                        for i in range(1, t)) + s) * 256
        chain = [(t, s) for t in range(1, 10) for s in range(21)][:177]
        bam = at(18, 0)
        for t in range(1, 36):
            free = [s for s in range(21 if t < 18 else 19 if t < 25 else 18 if t < 31 else 17)
                    if (t, s) not in chain] if t != 18 else []
            image[bam + 4 * t] = len(free)
            for s in free:
                image[bam + 4 * t + 1 + s // 8] |= 1 << (s % 8)
        for here, nxt in zip(chain, chain[1:] + [(0, 255)]):
            image[at(*here):at(*here) + 2] = bytes(nxt)
        entry = at(18, 1)
        image[entry + 2:entry + 5] = bytes((0x82, 1, 0))
        image[entry + 5:entry + 21] = dtb.DATA_NAME.upper().encode().ljust(16, b"\xa0")
        image[entry + 30] = 177
        # 664 blocks on a blank disk, less the file
        assert sum(image[bam + 4 * t] for t in range(1, 36)) == 487
        return image, entry, bam

    def test_disk_check(self):
        image, entry, bam = self.saved_disk()
        self.assertEqual(dtb.d64_problems(bytes(image)), [])
        for offset, value in ((entry + 2, 0x02), (entry + 30, 176), (bam + 4 + 1, 0x01),
                              (bam + 4 * 35, 15), (entry + 5, 0)):
            broken = bytearray(image)
            broken[offset] = value
            self.assertTrue(dtb.d64_problems(bytes(broken)), offset)


if __name__ == "__main__":
    unittest.main()
