"""Run pinned SDHC and MMC block functions against failed DMA completions.

MMIO, DMA and card status are stubbed. This checks error propagation and block
completion bookkeeping, not hardware timing, cache coherence or read contents.
The complete small SDHC source is retained to apply the real baseline patch;
no local kernel tree or reports are required.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/sdhc-5.15.79'
PATCH = ROOT / 'baseline/0002-onecloud-sdhc-completion.patch'
DRIVER_FUNCTIONS = (
    'meson_mx_sdhc_wait_cmd_ready', 'meson_mx_sdhc_start_cmd',
    'meson_mx_sdhc_map_dma', 'meson_mx_sdhc_request',
    'meson_mx_sdhc_request_done', 'meson_mx_sdhc_read_response',
    'meson_mx_sdhc_irq', 'meson_mx_sdhc_irq_thread',
)
BLOCK_FUNCTIONS = (
    'mmc_blk_mq_rw_recovery', 'mmc_blk_rq_error',
    'mmc_blk_mq_complete_rq', 'mmc_blk_mq_poll_completion',
)
BASELINE_FAILURES = {
    'rx_fifo_full', 'rx_full_and_done', 'rx_full_final_attempt',
    'rx_full_direct_retry', 'rx_full_readahead_retry', 'rx_full_retry_limit',
    'tx_fifo_empty', 'response_timeout', 'response_crc',
    'data_crc', 'data_timeout', 'data_crc_stale_count',
    'start_cmd_busy', 'start_esta_busy', 'before_flush_cmd_busy',
    'before_flush_esta_busy', 'after_flush_cmd_busy', 'after_flush_esta_busy',
    'write_completion_busy', 'retry_after_dma_map', 'invalid_ios',
}
SCENARIOS = BASELINE_FAILURES | {
    'read_sw_flush', 'read_hw_flush', 'write', 'command_only',
}
BITFIELD_STUB = '''/* SPDX-License-Identifier: GPL-2.0-or-later */
#define BIT(n) (1U << (n))
#define GENMASK(hi, lo) ((~0U >> (31 - (hi))) & (~0U << (lo)))
#define FIELD_PREP(mask, value) (((u32)(value) << __builtin_ctz(mask)) & (mask))
'''


def extract(source, names):
    """Keep real function bodies intact and reject ambiguous source matches."""
    parts = []
    for name in names:
        matches = re.findall(
            rf'^static [^\n]*(?<!\w){name}\([^;]*?\)\s*\n\{{\n.*?^\}}',
            source, re.MULTILINE | re.DOTALL,
        )
        if len(matches) != 1:
            raise ValueError(f'expected one definition of {name}, found {len(matches)}')
        parts.append(matches[0])
    return '\n\n'.join(parts) + '\n'


class SdhcCompletionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name, digest in {
            'meson-mx-sdhc-mmc.c':
                'ee63036de7f27031f19e97f31a72a834efd2a80062bf42d2a04183e24e6d6631',
            'meson-mx-sdhc.h':
                'fce3899b5ff7df0d9462c2e28b7dbee1f46bddc8e0fb883d97a634c5b529c594',
            'block-completion.c':
                'e177c250c4f0df23f34f936aef711b40b54a5f6f83d300e98034f96bff00a21e',
        }.items():
            if hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest() != digest:
                raise ValueError('pinned Linux fixture changed: ' + name)
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        driver = cls.directory / 'drivers/mmc/host/meson-mx-sdhc-mmc.c'
        driver.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURE / driver.name, driver)
        subprocess.run([
            'patch', '-d', str(cls.directory), '-p1', '--batch', '--forward',
            '--fuzz=0', '-i', str(PATCH),
        ], check=True, capture_output=True, text=True)
        cls.sources = {
            'baseline': (FIXTURE / driver.name).read_text(),
            'patched': driver.read_text(),
        }
        cls.block = extract((FIXTURE / 'block-completion.c').read_text(), BLOCK_FUNCTIONS)
        stubs = cls.directory / 'linux'
        stubs.mkdir()
        (stubs / 'bitfield.h').write_text(BITFIELD_STUB)

    def replay(self, arch):
        compiler = ['cc', '-fsanitize=address,undefined', '-fno-pie', '-no-pie']
        launcher = []
        if arch == 'arm':
            compiler = ['arm-linux-gnueabihf-gcc-11', '-static', '-mcpu=cortex-a5']
            launcher = ['qemu-arm']
        env = {**os.environ, 'UBSAN_OPTIONS': 'halt_on_error=1',
               'ASAN_OPTIONS': 'detect_leaks=1:halt_on_error=1'}
        for variant, source in self.sources.items():
            with self.subTest(variant=variant, arch=arch):
                output = self.directory / f'{variant}-{arch}'
                output.mkdir()
                (output / 'actual-functions.inc').write_text(
                    extract(source, DRIVER_FUNCTIONS) + '\n' + self.block)
                binary = output / 'check'
                subprocess.run([
                    *compiler, '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-Wno-missing-field-initializers', '-Wno-unused-parameter',
                    '-I', str(output), '-I', str(self.directory), '-I', str(FIXTURE),
                    str(ROOT / 'tests/sdhc-completion.c'), '-o', str(binary),
                ], check=True, capture_output=True, text=True)
                result = subprocess.run([*launcher, str(binary)], env=env, text=True,
                                        capture_output=True, timeout=15)
                self.assertEqual(result.stderr, '', result.stdout + result.stderr)
                lines = [line.split()[:2] for line in result.stdout.splitlines()]
                self.assertEqual(len(lines), len(SCENARIOS), result.stdout)
                states = dict(lines)
                self.assertEqual(set(states), SCENARIOS, result.stdout)
                self.assertTrue(set(states.values()) <= {'PASS', 'FAIL'}, result.stdout)
                failures = {name for name, state in states.items() if state == 'FAIL'}
                self.assertEqual(failures, BASELINE_FAILURES if variant == 'baseline' else set(),
                                 result.stdout)
                self.assertEqual(result.returncode, int(bool(failures)), result.stdout)

    def test_native_sanitizers_and_mmc_block_recovery(self):
        self.replay('native')

    @unittest.skipUnless(shutil.which('arm-linux-gnueabihf-gcc-11') and shutil.which('qemu-arm'),
                         'ARM cross compiler and qemu-arm are optional host checks')
    def test_arm32_mmc_block_recovery(self):
        self.replay('arm')
