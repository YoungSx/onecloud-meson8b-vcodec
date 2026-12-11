"""Motion search follows the source, and residuals follow reconstruction."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SWMixTests(unittest.TestCase):
    def test_previous_luma_drives_motion_without_replacing_reconstruction(self):
        code = r'''
#include <assert.h>
#include <errno.h>
#include <string.h>
#include "sw-mix.h"

int main(void)
{
	u8 previous[32 * 32], current[32 * 32], reconstructed[32 * 32];
	u8 chroma[32 * 16], ring[8192];
	struct venc_sw_layout layout;
	struct venc_sw_plane history = { previous, 32, sizeof(previous) };
	struct venc_sw_frame input = {
		{ current, 32, sizeof(current) }, { chroma, 32, sizeof(chroma) }, false
	};
	struct venc_sw_frame ref = {
		{ reconstructed, 32, sizeof(reconstructed) },
		{ chroma, 32, sizeof(chroma) }, false
	};

	memset(reconstructed, 100, sizeof(reconstructed));
	memset(chroma, 128, sizeof(chroma));
	for (unsigned y = 0; y < 32; y++)
		for (unsigned x = 0; x < 32; x++)
			previous[y * 32 + x] = x * 37 + y * 13 + x * y * 3 + (x ^ y) * 19;
	for (unsigned y = 0; y < 32; y++)
		for (unsigned x = 0; x < 32; x++)
			current[y * 32 + x] = previous[(y < 30 ? y + 2 : 31) * 32 +
						       (x < 30 ? x + 2 : 31)];

	assert(!venc_sw_layout_init(&layout, 32, 32, 32));
	assert(!venc_sw_pack(&layout, ring, sizeof(ring), &input, &ref, &history));
	for (unsigned i = 32; i < VENC_SW_HEADER_BYTES; i += 2)
		assert(ring[i] == 8 && ring[i + 1] == 0);
	assert((u16)(ring[96] | ring[97] << 8) == (u16)(current[0] - 100));

	history.size--;
	ring[0] = 0x81;
	assert(venc_sw_pack(&layout, ring, sizeof(ring), &input, &ref, &history) == -EINVAL);
	assert(ring[0] == 0x81);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source, binary = Path(tmp) / "test.c", Path(tmp) / "test"
            source.write_text(code)
            subprocess.run([
                "cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                "-I", str(ROOT / "venc"), str(source), str(ROOT / "venc/sw-mix.c"),
                "-o", str(binary)
            ], check=True)
            subprocess.run([str(binary)], check=True)
