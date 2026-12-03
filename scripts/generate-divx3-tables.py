#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Regenerate DivX 3.11 VLC data from the pinned FFmpeg n7.0.2 sources."""
import argparse
import hashlib
from pathlib import Path
import re

SOURCE_HASHES = {
    'msmpeg4data.c': 'f88c4748339d17e0773c88fd334b1d067c66859d0af2176066375cb8e4fb20be',
    'msmpeg4_vc1_data.c': '2ebe0588b8f8c36f6f97bfed7e7a46791f45a2b7cb18ffc066750b1f8e96588a',
    'mpeg4data.h': '8aaddec4f13c3f1e90fd92b233a38c049b1072223809c90f51c5d5e8c60a33ad',
    'h263data.c': '0c763621cefd3fd5e7c9d8315df58bb8a58c5c17686282cca7332e71d410003d',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    sources = {}
    for name, expected in SOURCE_HASHES.items():
        data = (args.source / 'libavcodec' / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Unexpected FFmpeg source: ' + name)
        sources[name] = data.decode()

    def values(name):
        for text in sources.values():
            match = re.search(r'\b' + re.escape(name) + r'\s*\[[^;=]*=\s*\{', text)
            if not match:
                continue
            start = match.end() - 1
            depth = 0
            for end in range(start, len(text)):
                if text[end] == '{':
                    depth += 1
                elif text[end] == '}':
                    depth -= 1
                if not depth:
                    break
            body = re.sub(r'/\*.*?\*/', '', text[start:end + 1], flags=re.S)
            return [int(value, 0) for value in re.findall(r'0x[0-9a-fA-F]+|(?<![A-Za-z_])-?\d+', body)]
        raise ValueError('Missing source array: ' + name)

    def pairs(name):
        data = values(name)
        assert len(data) % 2 == 0
        return list(zip(data[::2], data[1::2]))

    lines = [
        '/* SPDX-License-Identifier: GPL-2.0+ */',
        '/* FFmpeg n7.0.2 tables, copyright Fabrice Bellard and Michael Niedermayer.',
        ' * LGPL-2.1+ data converted to GPL-2.0+ under LGPL section 3.',
        ' * Source hashes follow for regeneration and independent verification.',
    ]
    for name, digest in SOURCE_HASHES.items():
        lines.append(f' * {name} SHA256 {digest}')
    lines.extend([
        ' */', '#ifndef MESON8B_DIVX3_VLC_TABLES_H', '#define MESON8B_DIVX3_VLC_TABLES_H', '',
        'struct divx3_vlc { u32 code; u16 symbol; u8 bits; };',
        'struct divx3_rl { u8 run, level, last; };', '',
    ])

    def emit_vlc(name, data):
        assert all(0 < bits < 32 and 0 <= code < (1 << bits) for code, bits in data)
        entries = sorted((code << (32 - bits), index, bits)
                         for index, (code, bits) in enumerate(data))
        for index, (code, symbol, bits) in enumerate(entries[:-1]):
            assert code + (1 << (32 - bits)) <= entries[index + 1][0]
        lines.append('static const struct divx3_vlc ' + name + '[] = {')
        lines.extend(f'\t{{ 0x{code:08x}, {index}, {bits} }},' for code, index, bits in entries)
        lines.extend(['};', ''])

    emit_vlc('divx3_intra_cbp', pairs('ff_msmp4_mb_i_table'))
    emit_vlc('divx3_inter_cbp', pairs('ff_table_mb_non_intra'))
    dc = values('ff_msmp4_dc_tables')
    assert len(dc) == 4 * 120 * 2
    for index in range(4):
        start = index * 240
        emit_vlc(f'divx3_dc_{index}', list(zip(dc[start:start + 240:2], dc[start + 1:start + 240:2])))
    for index in range(2):
        codes = values(f'table{index}_mv_code')
        bits = values(f'table{index}_mv_bits')
        assert len(codes) == len(bits) == 1100
        emit_vlc(f'divx3_mv_{index}', list(zip(codes, bits)))

    run_level_tables = [('table0', 85), ('table2', 119), ('ff_mpeg4_intra', 67),
                        ('table1', 81), ('table4', 99), ('ff_inter', 58)]
    for index, (prefix, first_last) in enumerate(run_level_tables):
        emit_vlc(f'divx3_rl_vlc_{index}', pairs(prefix + '_vlc'))
        runs = values(prefix + '_run')
        levels = values(prefix + '_level')
        assert len(runs) == len(levels)
        lines.append(f'static const struct divx3_rl divx3_rl_{index}[] = {{')
        lines.extend(f'\t{{ {run}, {level}, {int(symbol >= first_last)} }},'
                     for symbol, (run, level) in enumerate(zip(runs, levels)))
        lines.extend(['};', ''])
        max_run = [[0] * 64 for _ in range(2)]
        max_level = [[0] * 64 for _ in range(2)]
        for symbol, (run, level) in enumerate(zip(runs, levels)):
            assert 0 <= run < 64 and 0 < level < 64
            last = int(symbol >= first_last)
            max_run[last][level] = max(max_run[last][level], run)
            max_level[last][run] = max(max_level[last][run], level)
        for label, table in [('max_run', max_run), ('max_level', max_level)]:
            lines.append(f'static const u8 divx3_{label}_{index}[2][64] = {{')
            for row in table:
                lines.append('\t{')
                for offset in range(0, 64, 16):
                    lines.append('\t\t' + ', '.join(map(str, row[offset:offset + 16])) + ',')
                lines.append('\t},')
            lines.extend(['};', ''])
    lines.extend([
        'struct divx3_rl_table {', '\tconst struct divx3_vlc *vlc;', '\tconst struct divx3_rl *rl;',
        '\tconst u8 (*max_run)[64], (*max_level)[64];', '\tu16 count;', '\tu32 escape_code;',
        '\tu8 escape_bits;', '};', '', 'static const struct divx3_rl_table divx3_rl_tables[] = {',
    ])
    for index, (prefix, first_last) in enumerate(run_level_tables):
        data = pairs(prefix + '_vlc')
        count = len(values(prefix + '_run'))
        assert len(data) == count + 1
        code, bits = data[-1]
        lines.append(f'\t{{ divx3_rl_vlc_{index}, divx3_rl_{index}, divx3_max_run_{index}, '
                     f'divx3_max_level_{index}, {count}, {code}, {bits} }},')
    lines.extend(['};', '', '#endif', ''])
    args.output.write_text('\n'.join(lines))
    print(args.output)


if __name__ == '__main__':
    main()
