"""A pending SDHC IRQ must not complete a newly published unsent request."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_sdhc_completion import BITFIELD_STUB, DRIVER_FUNCTIONS, extract

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/sdhc-5.15.79'
PATCH = ROOT / 'baseline/0002-onecloud-sdhc-completion.patch'
ACK_BEFORE_ENABLE = '''\tregmap_write(host->regmap, MESON_SDHC_ISTA, MESON_SDHC_ISTA_ALL_IRQS);
\tregmap_write(host->regmap, MESON_SDHC_ICTL, ictl);
'''
ENABLE_BEFORE_ACK = '''\tregmap_write(host->regmap, MESON_SDHC_ICTL, ictl);
\tregmap_write(host->regmap, MESON_SDHC_ISTA, MESON_SDHC_ISTA_ALL_IRQS);
'''


def driver_mocks():
    """Reuse only the driver mocks, without the MMC block scaffolding."""
    source = (ROOT / 'tests/sdhc-completion.c').read_text()
    preamble = source[:source.index('enum { BLK_STS_OK')]
    flags = source[source.index('enum { MMC_RSP_136'):source.index('struct scatterlist')]
    structures = source[source.index('struct scatterlist'):source.index('struct mmc_card')]
    mocks = source[source.index('static struct scatterlist mapped_sg;'):
                   source.index('static struct mmc_queue_req *req_to_mmc_queue_req')]
    prototypes = '''
static irqreturn_t meson_mx_sdhc_irq(int irq, void *data);
static irqreturn_t meson_mx_sdhc_irq_thread(int irq, void *data);
static void pending_after_enable(struct regmap *map, u32 value);
'''
    old = '''\tif (reg == MESON_SDHC_ICTL)
\t\tmap->mask = value;
\telse if (reg == MESON_SDHC_ISTA)'''
    new = '''\tif (reg == MESON_SDHC_ICTL) {
\t\tmap->mask = value;
\t\tpending_after_enable(map, value);
\t} else if (reg == MESON_SDHC_ISTA)'''
    if mocks.count(old) != 1:
        raise ValueError('SDHC ICTL write mock changed')
    mocks = mocks.replace(old, new)
    old = '''\tif (reg == MESON_SDHC_PDMA &&
\t    value == FIELD_PREP(MESON_SDHC_PDMA_RXFIFO_MANUAL_FLUSH, 2)) {'''
    new = '''\tif (reg == MESON_SDHC_ICTL)
\t\tmap->mask = (map->mask & ~mask) | (value & mask);
\telse if (reg == MESON_SDHC_ISTA)
\t\tmap->status &= ~(value & mask); /* W1C pending status. */
\tif (reg == MESON_SDHC_PDMA &&
\t    value == FIELD_PREP(MESON_SDHC_PDMA_RXFIFO_MANUAL_FLUSH, 2)) {'''
    if mocks.count(old) != 1:
        raise ValueError('SDHC masked-register mock changed')
    mocks = mocks.replace(old, new)
    # sg_dma_address() only reads the SG field in the kernel. Let the scenario
    # report a DMA ownership violation instead of aborting in this accessor.
    old = 'assert(mapped && sg == &mapped_sg);'
    if mocks.count(old) != 1:
        raise ValueError('SDHC SG address mock changed')
    mocks = mocks.replace(old, 'assert(sg == &mapped_sg);')
    return preamble + flags + structures + prototypes + mocks


class SdhcPendingIRQTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name, digest in {
            'meson-mx-sdhc-mmc.c':
                'ee63036de7f27031f19e97f31a72a834efd2a80062bf42d2a04183e24e6d6631',
            'meson-mx-sdhc.h':
                'fce3899b5ff7df0d9462c2e28b7dbee1f46bddc8e0fb883d97a634c5b529c594',
        }.items():
            if hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest() != digest:
                raise ValueError('pinned SDHC fixture changed: ' + name)
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        driver = cls.directory / 'drivers/mmc/host/meson-mx-sdhc-mmc.c'
        driver.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURE / driver.name, driver)
        subprocess.run(['patch', '-d', str(cls.directory), '-p1', '--batch', '--forward',
                        '--fuzz=0', '-i', str(PATCH)], check=True,
                       capture_output=True, text=True, timeout=15)
        final = driver.read_text()
        if final.count(ACK_BEFORE_ENABLE) != 1:
            raise ValueError('SDHC patch must clear pending status before enabling the request IRQs')
        cls.sources = {
            'original': (FIXTURE / driver.name).read_text(),
            'completion_only': final.replace(ACK_BEFORE_ENABLE, ENABLE_BEFORE_ACK),
            'final': final,
        }
        cls.mocks = driver_mocks()
        linux = cls.directory / 'linux'
        linux.mkdir()
        (linux / 'bitfield.h').write_text(BITFIELD_STUB)

    def replay(self, arch):
        compiler = ['cc', '-fsanitize=address,undefined', '-fno-pie', '-no-pie']
        launcher = []
        if arch == 'arm':
            compiler = ['arm-linux-gnueabihf-gcc-11', '-static', '-mcpu=cortex-a5']
            launcher = ['qemu-arm']
        environment = {**os.environ, 'ASAN_OPTIONS': 'detect_leaks=1:halt_on_error=1',
                       'UBSAN_OPTIONS': 'halt_on_error=1'}
        for variant, source in self.sources.items():
            with self.subTest(variant=variant, arch=arch):
                output = self.directory / f'{variant}-{arch}'
                output.mkdir()
                (output / 'driver-mocks.inc').write_text(self.mocks)
                (output / 'actual-functions.inc').write_text(extract(source, DRIVER_FUNCTIONS))
                binary = output / 'pending'
                subprocess.run([
                    *compiler, '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-Wno-missing-field-initializers', '-Wno-unused-parameter',
                    '-I', str(output), '-I', str(self.directory), '-I', str(FIXTURE),
                    str(ROOT / 'tests/sdhc-pending-irq.c'), '-o', str(binary),
                ], check=True, capture_output=True, text=True, timeout=30)
                result = subprocess.run([*launcher, str(binary)], env=environment,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.stderr, '', result.stdout + result.stderr)
                lines = [line.split() for line in result.stdout.splitlines()]
                self.assertEqual([line[0] for line in lines],
                                 ['pending_data_done', 'pending_response_timeout'])
                expected = 'PASS' if variant == 'final' else 'FAIL'
                self.assertEqual([line[1] for line in lines], [expected, expected], result.stdout)
                self.assertEqual(result.returncode, int(variant != 'final'), result.stdout)

    def test_native_pending_status_and_unique_dma_completion(self):
        self.replay('native')

    @unittest.skipUnless(shutil.which('arm-linux-gnueabihf-gcc-11') and shutil.which('qemu-arm'),
                         'ARM cross compiler and qemu-arm are optional host checks')
    def test_arm32_pending_status_and_unique_dma_completion(self):
        self.replay('arm')
