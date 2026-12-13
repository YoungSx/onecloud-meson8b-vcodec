# SPDX-License-Identifier: GPL-2.0+
"""Self-generated 32x32 CAVLC I_PCM fields, without external media.

H.264 (08/2024), 7.3.3/7.3.5 and 8.3.4 define the slice and I_PCM syntax.
Each field contains two macroblocks; sample values differ in every plane
and parity, so the software reference checks field weaving independently
of the driver's metadata. The returned units also permit exact NAL cuts.
"""


class Bits:
    def __init__(self):
        self.bits = ''

    def put(self, value, width=1):
        self.bits += f'{value:0{width}b}'

    def ue(self, value):
        code = f'{value + 1:b}'
        self.bits += '0' * (len(code) - 1) + code

    def align(self):
        self.bits += '0' * (-len(self.bits) % 8)

    def nal(self, header):
        self.put(1)
        self.align()
        payload = bytes(int(self.bits[i:i + 8], 2)
                        for i in range(0, len(self.bits), 8))
        encoded = bytearray([header])
        zeros = 0
        for byte in payload:
            if zeros >= 2 and byte <= 3:
                encoded.append(3)
                zeros = 0
            encoded.append(byte)
            zeros = zeros + 1 if byte == 0 else 0
        return b'\0\0\0\1' + encoded


def parameters():
    s = Bits()
    for value in (77, 0, 30):
        s.put(value, 8)
    for value in (0, 0, 0, 0, 1):
        s.ue(value)  # id, frame_num bits, POC type/bits, reference frames
    s.put(0)  # gaps_in_frame_num_value_allowed_flag
    s.ue(1)  # two macroblocks wide
    s.ue(0)  # one map unit high: two field macroblock rows
    for value in (0, 0, 1, 0, 0):
        s.put(value)  # frame_only, mbaff, direct8x8, crop, VUI
    p = Bits()
    p.ue(0)
    p.ue(0)
    p.put(0)
    p.put(0)
    for _ in range(3):
        p.ue(0)  # groups, default list0/list1 references
    p.put(0)
    p.put(0, 2)
    for _ in range(3):
        p.ue(0)  # signed zero for QP/QS/chroma offset
    p.put(1)  # deblocking_filter_control_present_flag
    p.put(0)
    p.put(0)
    return s.nal(0x67), p.nal(0x68)


def samples(bottom, plane, macroblock):
    # A constant block is sufficient to distinguish both parities and blocks.
    return 24 + 96 * bottom + 16 * plane + 7 * macroblock


def field(bottom, *, frame_num=0, idr=False, idr_id=0, pps=0):
    b = Bits()
    b.ue(0)  # first_mb_in_slice
    b.ue(2)  # I slice
    b.ue(pps)
    b.put(frame_num, 4)
    b.put(1)  # field_pic_flag
    b.put(int(bottom))
    if idr:
        b.ue(idr_id)
    b.put((frame_num * 2 + bottom) & 15, 4)
    if idr:
        b.put(0)
        b.put(0)
    else:
        b.put(0)  # adaptive_ref_pic_marking_mode_flag
    b.ue(0)  # slice_qp_delta = 0
    b.ue(1)  # disable_deblocking_filter_idc = 1
    for mb in range(2):
        b.ue(25)  # I_PCM in an I slice
        b.align()
        for plane, count in enumerate((256, 64, 64)):
            for _ in range(count):
                b.put(samples(bottom, plane, mb), 8)
    return b.nal(0x65 if idr else 0x61)


def units(bottom_first=False):
    first = int(bottom_first)
    return (*parameters(), field(first, idr=True), field(1 - first))


def aud():
    b = Bits()
    b.put(0, 3)  # primary_pic_type: I slices
    return b.nal(0x09)


def reference_frame():
    data = bytearray()
    for plane, width, height in ((0, 32, 32), (1, 16, 16), (2, 16, 16)):
        for row in range(height):
            for col in range(width):
                data.append(samples(row & 1, plane, col // (width // 2)))
    return bytes(data)
