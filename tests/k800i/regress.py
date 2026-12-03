"""Verify that the host engine can trace a probe on the DB2020 board."""

import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def check_trace(engine, machine, code, expected, forbidden=(), *, boot_rom=(), address=0,
                nor=False, icount=False):
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / 'probe.bin'
        log = Path(directory) / 'trace.log'
        payload = struct.pack(f'<{len(code)}I', *code)
        command = [engine, '-machine', machine, '-nodefaults', '-display', 'none',
                   '-d', 'unimp,int' if boot_rom else 'unimp', '-D', str(log)]
        if icount:
            command.extend(['-icount', 'shift=5,sleep=off'])
        if nor:
            with probe.open('wb') as image:
                erased = b'\xff' * (1 << 20)
                for _ in range(64):
                    image.write(erased)
                image.seek(address - 0x44000000)
                image.write(payload)
            command.extend(['-drive', f'if=pflash,format=raw,readonly=on,file={probe}'])
        else:
            probe.write_bytes(payload)
            cpu_option = '' if boot_rom else ',cpu-num=0'
            command.extend(['-device',
                            f'loader,file={probe},addr={address:#x}{cpu_option},force-raw=on'])
        if boot_rom:
            rom = Path(directory) / 'reset.rom'
            rom.write_bytes(struct.pack(f'<{len(boot_rom)}I', *boot_rom))
            command.extend(['-bios', str(rom)])
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              text=True) as process:
            try:
                _, stderr = process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                _, stderr = process.communicate(timeout=10)
            else:
                raise SystemExit(f'QEMU exited early ({process.returncode}): {stderr}')

        trace = log.read_text() if log.is_file() else ''
        if not all(entry in trace for entry in expected) or any(entry in trace for entry in forbidden):
            raise SystemExit(f'Unexpected {machine} trace:\n{trace}\n{stderr}')


def check_intc(engine, marker):
    probe = []
    for bank in range(3):
        mask = 0x104 + bank * 0x100
        probe.extend((0xE5902000 | mask, 0xE3720001, 0x1AFFFFFE,
                      0xE3A01000 | (bank + 1), 0xE5801000 | mask))
        for line in (0, 1, 31):
            register = 0x11C + bank * 0x100 + 4 * line
            value = bank * 32 + line + 1
            probe.extend((0xE5902000 | register, 0xE3520000, 0x1AFFFFFE,
                          0xE3A01000 | value, 0xE5801000 | register))
    for bank in range(3):
        mask = 0x104 + bank * 0x100
        control = mask + 0x14
        auxiliary = 0x19C + bank * 0x100
        probe.extend((0xE5902000 | mask, 0xE3520000 | (bank + 1), 0x1AFFFFFE,
                      0xE3A01001, 0xE5801000 | control,
                      0xE3A01002, 0xE5801000 | control,
                      0xE5902000 | auxiliary, 0xE3520000, 0x1AFFFFFE))
        for line in (0, 1, 31):
            register = 0x11C + bank * 0x100 + 4 * line
            value = bank * 32 + line + 1
            probe.extend((0xE5902000 | register, 0xE3520000 | value, 0x1AFFFFFE))
    probe.extend((0xE3A00102, 0xE3A0105A, 0xE5801004, 0xEAFFFFFE))
    intc_base = 0xFB020000
    payload = (0xE59F0000 | (4 * (len(probe) - 1)), *probe, intc_base)
    machine = 'db2020-k800i,probe-intc=on'
    check_trace(engine, 'db2020-k800i', payload,
                ('unmapped read addr=0xfb020104 size=4',), ('INTC read', marker))
    check_trace(engine, machine, payload,
                (marker, 'INTC write addr=0xfb020318 size=4 value=0x00000002',
                 'INTC read addr=0xfb02019c size=4 value=0x00000000',
                 'INTC read addr=0xfb020398 size=4 value=0x00000060'),
                ('unmapped read', 'unmapped write addr=0xfb02'))
    for instruction, fault in (
        (0xE5D02104, 'unmapped read addr=0xfb020104 size=1'),
        (0xE5C0111C, 'unmapped write addr=0xfb02011c size=1 value=0x3'),
        (0xE5902118, 'unmapped read addr=0xfb020118 size=4'),
        (0xE59021A0, 'unmapped read addr=0xfb0201a0 size=4'),
        (0xE5902404, 'unmapped read addr=0xfb020404 size=4'),
        (0xE5801118, 'unmapped write addr=0xfb020118 size=4 value=0x3'),
    ):
        check_trace(engine, machine,
                    (0xE59F0008, 0xE3A01003, instruction, 0xEAFFFFFE, intc_base),
                    (fault,), ('INTC read', 'INTC write'))


def check_dma_init(engine):
    dma_base = 0xF2000000
    payload = (
        0xE59F0050, 0xE3A01001, 0xE5801008, 0xE5801010,
        0xE5902030, 0xE3520000, 0x1AFFFFFE,
        0xE5902034, 0xE3520000, 0x1AFFFFFE,
        0xE5801030, 0xE3A010A5, 0xE5801034,
        0xE5902030, 0xE3520001, 0x1AFFFFFE,
        0xE5902034, 0xE35200A5, 0x1AFFFFFE,
        0xE3A01000, 0xE5801030, 0xEAFFFFFE, dma_base,
    )
    machine = 'db2020-k800i,probe-dma-init=on'
    check_trace(engine, 'db2020-k800i', payload,
                ('unmapped write addr=0xf2000008 size=4 value=0x1',), ('DMA init',))
    check_trace(engine, machine, payload,
                ('DMA init write addr=0xf2000030 size=4 value=0x00000000',
                 'DMA init write addr=0xf2000008 size=4 value=0x00000001',
                 'DMA init write addr=0xf2000010 size=4 value=0x00000001',
                 'DMA init read addr=0xf2000034 size=4 value=0x000000a5'),
                ('unmapped read', 'unmapped write'))
    for value, instruction, fault in (
        (1, 0xE5C01008, 'unmapped write addr=0xf2000008 size=1 value=0x1'),
        (1, 0xE5902008, 'unmapped read addr=0xf2000008 size=4'),
        (1, 0xE5902010, 'unmapped read addr=0xf2000010 size=4'),
        (0xC01, 0xE5801008, 'unmapped write addr=0xf2000008 size=4 value=0x100'),
        (2, 0xE5801030, 'unmapped write addr=0xf2000030 size=4 value=0x2'),
        (0x801, 0xE5801034, 'unmapped write addr=0xf2000034 size=4 value=0x10000'),
        (1, 0xE5902038, 'unmapped read addr=0xf2000038 size=4'),
        (1, 0xE5801100, 'unmapped write addr=0xf2000100 size=4 value=0x1'),
    ):
        check_trace(engine, machine,
                    (0xE59F0008, 0xE3A01000 | value, instruction, 0xEAFFFFFE, dma_base),
                    (fault,), ('DMA init',))


def main(engine):
    machines = subprocess.check_output([engine, '-machine', 'help'], text=True, timeout=10)
    for machine in ('db2010', 'db2020-k800i'):
        if not re.search(rf'^{machine}\s', machines, re.MULTILINE):
            raise SystemExit(f'Missing QEMU machine: {machine}')

    read_abort_probe = (
        0xE3A00102, 0xE3A0105A, 0xE5902000, 0xEAFFFFFE,
        0xE3100004, 0x1AFFFFFE, 0xE2800004, 0xE5801000, 0xEAFFFFFE,
    )
    marker = 'unmapped write addr=0x80000004 size=4 value=0x5a'
    check_trace(engine, 'db2020-k800i', read_abort_probe,
                ('unmapped read addr=0x80000000 size=4', marker))

    handoff_address = 0x44140000
    reset_rom = (
        0xEA000006, 0, 0, 0, 0xE25EF004, 0, 0, 0,
        0xE3A00000, 0xE3A01000, 0xE5801000, 0xE5902000, 0xE59F300C,
        0xE1520003, 0x1AFFFFFE, 0xE3A0105A, 0xE59FF000, 0xEA000006, handoff_address,
    )
    handoff_probe = (0xE3A00102, 0xE5801004, 0xEAFFFFFE)
    check_trace(engine, 'db2020-k800i,ram-base=0x44000000', handoff_probe,
                ('DFAR 0x0\n', marker), ('addr=0x00000000',),
                boot_rom=reset_rom, address=handoff_address)

    def nor_query(double_write, command_set, exit_command):
        rom = [0xE3A00444, 0xE3A01C98, 0xE3811098, 0xE1C01ABA]
        if double_write:
            rom.extend((0xE2802C0A, 0xE1C21ABA))
        for offset, value in ((0x20, ord('Q')), (0x22, ord('R')), (0x24, ord('Y')),
                              (0x26, command_set), (0x4E, 26)):
            rom.extend((0xE1D020B0 | ((offset & 0xF0) << 4) | (offset & 0xF),
                        0xE3520000 | value, 0x1AFFFFFE))
        rom.extend((0xE3A01000 | exit_command, 0xE1C010B0, 0xE51FF004, handoff_address))
        return rom

    nor_payload = (0xE3A00102, 0xE3A0105A, 0xE5801004, 0xEAFFFFFE)
    nor_machine = 'db2020-k800i,ram-base=0x60000000'
    check_trace(engine, nor_machine, nor_payload,
                (marker,), ('addr=0x440000',),
                boot_rom=nor_query(False, 2, 0xF0), address=handoff_address, nor=True)
    check_trace(engine, f'{nor_machine},probe-nor-cfi01=on', nor_payload,
                (marker,), ('addr=0x440000',),
                boot_rom=nor_query(True, 1, 0xFF), address=handoff_address, nor=True)

    empty_cs_probe = (
        0xE3A00312, 0xE3A01000, 0xE5801000, 0xE5902000, 0xE3720001, 0x1AFFFFFE,
        0xE3A00316, 0xE2400002, 0xE1C010B0, 0xE1D020B0, 0xE2822001, 0xE3520801,
        0x1AFFFFFE, 0xE2800002, 0xE5902000, 0xEAFFFFFE,
    )
    empty_cs_first = 'unmapped write addr=0x48000000 size=4'
    empty_cs_last = 'unmapped read addr=0x58000000 size=4'
    check_trace(engine, 'db2020-k800i', empty_cs_probe, (empty_cs_first,), (empty_cs_last,))
    check_trace(engine, 'db2020-k800i,probe-empty-cs=on', empty_cs_probe,
                ('empty CS write addr=0x48000000 size=4 value=0x0 (ignored)',
                 'empty CS read addr=0x48000000 size=4 value=0xffffffff',
                 'empty CS write addr=0x57fffffe size=2 value=0x0 (ignored)',
                 'empty CS read addr=0x57fffffe size=2 value=0xffff',
                 empty_cs_last), (empty_cs_first,))

    stack_probe = (
        0xE3A004F3, 0xE2800C3D, 0xE3A0105A, 0xE58010F8, 0xE59020F8, 0xE1520001,
        0x1AFFFFFE, 0xE3A00102, 0xE5802004, 0xEAFFFFFE,
    )
    stack_fault = 'unmapped write addr=0xf3003df8 size=4 value=0x5a'
    check_trace(engine, 'db2020-k800i', stack_probe, (stack_fault,), (marker,))
    check_trace(engine, 'db2020-k800i,early-stack-ram=on', stack_probe,
                (marker,), ('addr=0xf3003df8',))

    tcm_probe = (
        0xEE190F31, 0xE350001C, 0x1AFFFFFE,
        0xE3A00802, 0xE3800001, 0xEE090F31,
        0xE3A00802, 0xE3A020A5, 0xE5802000, 0xE5903000, 0xE1530002, 0x1AFFFFFE,
        0xE3A00801, 0xE3801001, 0xEE091F11, 0xEE191F11,
        0xE0413000, 0xE3530015, 0x1AFFFFFE,
        0xE3A0205A, 0xE5802000, 0xE5903000, 0xE1530002, 0x1AFFFFFE,
        0xE3C11001, 0xEE091F11, 0xE5903000, 0xE3530000, 0x1AFFFFFE,
        0xE3811001, 0xEE091F11, 0xE5903000, 0xE1530002, 0x1AFFFFFE,
        0xE3A00102, 0xE5803004, 0xEAFFFFFE,
    )
    check_trace(engine, 'db2020-k800i,early-tcm=on', tcm_probe,
                ('ITCM base=0x00020000 size=0x10000 enabled=1',
                 'DTCM base=0x00010000 size=0x4000 enabled=1',
                 'DTCM base=0x00010000 size=0x4000 enabled=0', marker),
                ('unsupported AArch32 system register',))

    register_probe = (
        0xE3A00305, 0xE5901000, 0xE3A02102, 0xE5821004, 0xEAFFFFFE,
    )
    register_read = 'unmapped read addr=0x14000000 size=4'
    probe_marker = 'unmapped write addr=0x80000004 size=4 value=0x'
    check_trace(engine, 'db2020-k800i', register_probe,
                (register_read,), ('probe read addr=', probe_marker))
    for value in (0, 0x20):
        check_trace(engine, f'db2020-k800i,probe-14000000={value:#x}', register_probe,
                    (f'probe read addr=0x14000000 size=4 value=0x{value:08x}',
                     f'{probe_marker}{value:x}'), (register_read,))

    control_probe = (
        0xE3A00305, 0xE5901000, 0xE2011040, 0xE5801000,
        0xE5902000, 0xE1520001, 0x1AFFFFFE, 0xE3822020,
        0xE5802000, 0xE5903000, 0xE1530002, 0x1AFFFFFE,
        0xE1C030B0, 0xEAFFFFFE,
    )
    control = 'db2020-k800i,probe-14000000=0x41'
    check_trace(engine, control, control_probe,
                ('unmapped write addr=0x14000000 size=4 value=0x40',),
                ('probe write addr=0x14000000',))
    check_trace(engine, f'{control},probe-14000000-latch=on', control_probe,
                ('probe read addr=0x14000000 size=4 value=0x00000041',
                 'probe write addr=0x14000000 size=4 value=0x00000040',
                 'probe read addr=0x14000000 size=4 value=0x00000040',
                 'probe write addr=0x14000000 size=4 value=0x00000060',
                 'probe read addr=0x14000000 size=4 value=0x00000060',
                 'unmapped write addr=0x14000000 size=2 value=0x60'),
                (register_read,))
    missing_initial = subprocess.run(
        [engine, '-machine', 'db2020-k800i,probe-14000000-latch=on',
         '-nodefaults', '-display', 'none'],
        capture_output=True, text=True, timeout=10,
    )
    if (missing_initial.returncode == 0 or
            'probe-14000000-latch requires probe-14000000' not in missing_initial.stderr):
        raise SystemExit(f'Missing control register value was not rejected:\n{missing_initial.stderr}')

    setup = 'db2020-k800i,probe-setup-latches=on'
    setup_read = 'unmapped read addr=0x14000030 size=4'
    check_trace(engine, setup, (0xE3A00305, 0xE5901030, 0xEAFFFFFE),
                (setup_read,), ('probe read addr=0x14000030',))
    setup_probe = (
        0xE3A00305, 0xE3A01011, 0xE5801030, 0xE3A01022, 0xE5801034,
        0xE3A01033, 0xE5801038, 0xE3A01044, 0xE580103C, 0xE3A01055, 0xE5801040,
        0xE5901030, 0xE5901034, 0xE5901038, 0xE590103C, 0xE5901040, 0xE5901044,
        0xEAFFFFFE,
    )
    check_trace(engine, 'db2020-k800i', setup_probe,
                ('unmapped write addr=0x14000030 size=4 value=0x11',),
                ('probe write addr=0x14000030',))
    check_trace(engine, setup, setup_probe,
                ('probe read addr=0x14000030 size=4 value=0x00000011',
                 'probe read addr=0x14000034 size=4 value=0x00000022',
                 'probe read addr=0x14000038 size=4 value=0x00000033',
                 'probe read addr=0x1400003c size=4 value=0x00000044',
                 'probe read addr=0x14000040 size=4 value=0x00000055',
                 'unmapped read addr=0x14000044 size=4'), (setup_read,))
    check_trace(engine, setup, (*setup_probe[:3], 0xE1D013B0, 0xEAFFFFFE),
                ('unmapped read addr=0x14000030 size=2',),
                ('probe read addr=0x14000030',))

    emc = 'db2020-k800i,probe-14000030=0x123d00c0'
    emc_probe = (
        0xE3A00305, 0xE5901030, 0xE3C11803, 0xE5801030, 0xE5902030,
        0xE5902034, 0xEAFFFFFE,
    )
    emc_accesses = (
        'probe read addr=0x14000030 size=4 value=0x123d00c0',
        'probe write addr=0x14000030 size=4 value=0x123c00c0 (latch only)',
        'probe read addr=0x14000030 size=4 value=0x123c00c0',
        'unmapped read addr=0x14000034 size=4',
    )
    for machine in (emc, f'{setup},probe-14000030=0x123d00c0'):
        check_trace(engine, machine, emc_probe, emc_accesses, (setup_read,))
    check_trace(engine, emc, (emc_probe[0], 0xE1D013B0, 0xEAFFFFFE),
                ('unmapped read addr=0x14000030 size=2',),
                ('probe read addr=0x14000030',))

    banks = 'db2020-k800i,probe-bank-latches=on'
    bank_read = 'unmapped read addr=0x14000008 size=4'
    check_trace(engine, banks, (0xE3A00305, 0xE5901008),
                (bank_read,), ('probe read addr=0x14000008',))
    bank_probe = (
        0xE3A00305, 0xE3A01011, 0xE5801008, 0xE3A01022, 0xE5801024,
        0xE5902008, 0xE5902024, 0xE5902028,
    )
    check_trace(engine, setup, bank_probe,
                ('unmapped write addr=0x14000008 size=4 value=0x11',),
                ('probe write addr=0x14000008',))
    check_trace(engine, banks, bank_probe,
                ('probe read addr=0x14000008 size=4 value=0x00000011',
                 'probe read addr=0x14000024 size=4 value=0x00000022',
                 'unmapped read addr=0x14000028 size=4'), (bank_read,))
    check_trace(engine, banks, (*bank_probe[:3], 0xE1D020B8),
                ('unmapped read addr=0x14000008 size=2',),
                ('probe read addr=0x14000008',))

    bank_map_probe = (
        0xE3A00305, 0xE5901028, 0xE3811080, 0xE5801028, 0xE5901028, 0xE1D012B8,
    )
    check_trace(engine, f'{banks},probe-14000028=0x80000000', bank_map_probe,
                ('probe read addr=0x14000028 size=4 value=0x80000000',
                 'probe write addr=0x14000028 size=4 value=0x80000080',
                 'probe read addr=0x14000028 size=4 value=0x80000080',
                 'unmapped read addr=0x14000028 size=2'),
                ('unmapped read addr=0x14000028 size=4',))

    work_ram = (
        0xE3A00202, 0xE1D010B0, 0xE3A0105A, 0xE1C010B0, 0xE1D020B0,
        0xE1520001, 0x1AFFFFFE, 0xE2800901, 0xE2403002, 0xE1C310B0,
        0xE1D320B0, 0xE1520001, 0x1AFFFFFE, 0xE1D020B0,
    )
    work_read = 'unmapped read addr=0x20000000 size=2'
    check_trace(engine, 'db2020-k800i', work_ram, (work_read,))
    check_trace(engine, 'db2020-k800i,probe-work-ram=on', work_ram,
                ('unmapped read addr=0x20004000 size=2',),
                (work_read, 'unmapped write addr=0x20003ffe'))

    early_write_probe = (
        0xE3A00305, 0xE59F100C, 0xE5801004, 0xE1C010B4, 0xEAFFFFFE,
        0, 0x00008888,
    )
    accepted = 'probe write addr=0x14000004 size=4 value=0x8888 (no side effects)'
    word_fault = 'unmapped write addr=0x14000004 size=4 value=0x8888'
    halfword_fault = 'unmapped write addr=0x14000004 size=2 value=0x8888'
    check_trace(engine, 'db2020-k800i', early_write_probe,
                (word_fault,), (accepted, halfword_fault))
    check_trace(engine, 'db2020-k800i,probe-early-write=on', early_write_probe,
                (accepted, halfword_fault), (word_fault,))
    check_trace(engine, 'db2020-k800i,probe-early-write=on',
                (*early_write_probe[:-1], 0x8889),
                ('unmapped write addr=0x14000004 size=4 value=0x8889',),
                ('probe write addr=0x14000004',))

    word_latch = 'db2020-k800i,probe-14000004-latch=on'
    word_read_fault = 'unmapped read addr=0x14000004 size=4'
    check_trace(engine, word_latch, (0xE3A00305, 0xE5901004, 0xEAFFFFFE),
                (word_read_fault,), ('probe read addr=0x14000004',))
    check_trace(engine, word_latch, (*early_write_probe[:-1], 0x8889),
                ('unmapped write addr=0x14000004 size=4 value=0x8889',),
                ('probe write addr=0x14000004',))
    word_latch_probe = (
        0xE3A00305, 0xE59F102C, 0xE5801004, 0xE5902004, 0xE1520001,
        0x1AFFFFFE, 0xE3C110F0, 0xE5801004, 0xE5902004, 0xE1520001,
        0x1AFFFFFE, 0xE1C010B4, 0xEAFFFFFE, 0, 0x00008888,
    )
    check_trace(engine, word_latch, word_latch_probe,
                ('probe write addr=0x14000004 size=4 value=0x00008888 (latch only)',
                 'probe read addr=0x14000004 size=4 value=0x00008888',
                 'probe write addr=0x14000004 size=4 value=0x00008808 (latch only)',
                 'probe read addr=0x14000004 size=4 value=0x00008808',
                 'unmapped write addr=0x14000004 size=2 value=0x8808'),
                (word_read_fault,))

    halfword_probe = (
        0xE59F0024, 0xE1D010B0, 0xE59F2020, 0xE1510002, 0x1AFFFFFE,
        0xE3A0205A, 0xE1C020B0, 0xE1D030B0, 0xE1530002, 0x1AFFFFFE,
        0xE1D030B2, 0xF9090052, 0x0000A5A5,
    )
    halfword_read_fault = 'unmapped read addr=0xf9090052 size=2'
    halfword_latch = 'db2020-k800i,probe-f9090052=0xa5a5'
    check_trace(engine, 'db2020-k800i', halfword_probe,
                (halfword_read_fault,), ('probe read addr=0xf9090052',))
    check_trace(engine, halfword_latch, halfword_probe,
                ('probe read addr=0xf9090052 size=2 value=0xa5a5',
                 'probe write addr=0xf9090052 size=2 value=0x005a (latch only)',
                 'probe read addr=0xf9090052 size=2 value=0x005a',
                 'unmapped read addr=0xf9090054 size=2'), (halfword_read_fault,))
    wrong_width_probe = (0xE59F0000, 0xE5D01000, 0xF9090052)
    check_trace(engine, halfword_latch, wrong_width_probe,
                ('unmapped read addr=0xf9090052 size=1',), ('probe read addr=0xf9090052',))

    syscon_machine = 'db2020-k800i,probe-syscon=on'
    pll_address = 0xF9090080
    pll_fault = 'unmapped read addr=0xf9090080 size=2'

    def pll_check(value):
        return (0xE1D020B0, 0xE3520000 | value, 0x1AFFFFFE)

    pll_disable = (0xE3A01001, 0xE1C010B0, *pll_check(0))
    pll_enable = (0xE3A01011, 0xE1C010B0, *pll_check(0x10))
    pll_wait = (0xE3A03A01, 0xE2533001, 0x1AFFFFFD, *pll_check(0x11))
    pll_steps = (
        *pll_check(0), *pll_disable,
        *pll_enable, *pll_wait,
        *pll_disable,
        *pll_enable, *pll_wait,
        0xE1D020B2, 0xEAFFFFFE,
    )
    pll_probe = (0xE59F0000 | (4 * (len(pll_steps) - 1)), *pll_steps, pll_address)
    check_trace(engine, 'db2020-k800i', pll_probe, (pll_fault,), ('SYSCON read',))
    check_trace(engine, syscon_machine, pll_probe,
                ('SYSCON read addr=0xf9090080 size=2 value=0x0000',
                 'SYSCON read addr=0xf9090080 size=2 value=0x0010',
                 'SYSCON read addr=0xf9090080 size=2 value=0x0011',
                 'unmapped read addr=0xf9090082 size=2'), (pll_fault,), icount=True)
    check_trace(engine, syscon_machine, (*wrong_width_probe[:-1], pll_address),
                ('unmapped read addr=0xf9090080 size=1',), ('SYSCON read',))
    check_trace(engine, f'{halfword_latch},probe-syscon=on', halfword_probe,
                ('SYSCON read addr=0xf9090052 size=2 value=0xa5a5',
                 'SYSCON write addr=0xf9090052 size=2 value=0x005a',
                 'SYSCON read addr=0xf9090052 size=2 value=0x005a',
                 'SYSCON read addr=0xf9090054 size=2 value=0x0000'), (halfword_read_fault,))

    syscon_latch_steps = (
        *pll_check(0), 0xE3A0105A, 0xE1C010B0, *pll_check(0x5A),
        0xE1D020B2, 0xE3520000, 0x1AFFFFFE, 0xEAFFFFFE,
    )
    syscon_latch_probe = (0xE59F0000 | (4 * (len(syscon_latch_steps) - 1)),
                          *syscon_latch_steps, 0xF9090038)
    check_trace(engine, syscon_machine, syscon_latch_probe,
                ('SYSCON write addr=0xf9090038 size=2 value=0x005a',
                 'SYSCON read addr=0xf9090038 size=2 value=0x005a',
                 'SYSCON read addr=0xf909003a size=2 value=0x0000'),
                ('unmapped read', 'unmapped write'))

    watchdog_machine = 'db2020-k800i,probe-watchdog-key=on'
    watchdog_probe = (
        0xE59F0018, 0xE3A010AA, 0xE5801010, 0xE3A0105A,
        0xE5801024, 0xE3A010A5, 0xE580102C, 0xEAFFFFFE, 0xF9010000,
    )
    watchdog_first_fault = 'unmapped write addr=0xf9010010 size=4 value=0xaa'
    check_trace(engine, 'db2020-k800i', watchdog_probe,
                (watchdog_first_fault,), ('watchdog probe key',))
    check_trace(engine, watchdog_machine, watchdog_probe,
                ('watchdog probe key 1 addr=0xf9010010 size=4 value=0xaa',
                 'watchdog probe key 2 addr=0xf9010024 size=4 value=0x5a',
                 'watchdog probe key 3 addr=0xf901002c size=4 value=0xa5'),
                ('unmapped write',))
    check_trace(engine, watchdog_machine, (watchdog_probe[0], 0xE3A010A5, 0xE580102C, *watchdog_probe[3:]),
                ('unmapped write addr=0xf901002c size=4 value=0xa5',), ('watchdog probe key',))
    check_trace(engine, watchdog_machine, (*watchdog_probe[:2], 0xE5C01010, *watchdog_probe[3:]),
                ('unmapped write addr=0xf9010010 size=1 value=0xaa',), ('watchdog probe key',))

    check_intc(engine, marker)
    check_dma_init(engine)

    iram_probe = (
        0xE59F0034, 0xE2803A03, 0xE2433001, 0xE3A0105A, 0xE3A020A5,
        0xE5C01000, 0xE5C32000, 0xE5D04000, 0xE1540001, 0x1AFFFFFE,
        0xE5D34000, 0xE1540002, 0x1AFFFFFE, 0xE5D34001, 0xEAFFFFFE,
        0xF6000000,
    )
    iram_first_fault = 'unmapped write addr=0xf6000000 size=1 value=0x5a'
    iram_end_fault = 'unmapped read addr=0xf6003000 size=1'
    check_trace(engine, 'db2020-k800i', iram_probe,
                (iram_first_fault,), (iram_end_fault,))
    check_trace(engine, 'db2020-k800i,probe-iram=on', iram_probe,
                (iram_end_fault,), ('unmapped write addr=0xf600',))

    power_probe = (*halfword_probe[:-2], 0xF9050058, 0x0000A5A5)
    power_fault = 'unmapped read addr=0xf9050058 size=2'
    check_trace(engine, halfword_latch, power_probe, (power_fault,),
                ('probe read addr=0xf9050058',))
    power_latch = f'{halfword_latch},probe-f9050058=0xa5a5'
    check_trace(engine, power_latch, power_probe,
                ('probe read addr=0xf9050058 size=2 value=0xa5a5',
                 'probe write addr=0xf9050058 size=2 value=0x005a',
                 'probe read addr=0xf9050058 size=2 value=0x005a',
                 'unmapped read addr=0xf905005a size=2'), (power_fault,))
    check_trace(engine, power_latch, (*wrong_width_probe[:-1], 0xF9050058),
                ('unmapped read addr=0xf9050058 size=1',), ('probe read addr=0xf9050058',))

    overlap = subprocess.run(
        [engine, '-machine', 'db2020-k800i,ram-base=0xf3000000,early-stack-ram=on',
         '-nodefaults', '-display', 'none'],
        capture_output=True, text=True, timeout=10,
    )
    if overlap.returncode == 0 or 'probe RAM overlaps early stack RAM' not in overlap.stderr:
        raise SystemExit(f'Overlapping DB2020 RAM was not rejected:\n{overlap.stderr}')
    overlap = subprocess.run(
        [engine, '-machine', 'db2020-k800i,ram-base=0x20000000,probe-work-ram=on',
         '-nodefaults', '-display', 'none'],
        capture_output=True, text=True, timeout=10,
    )
    if overlap.returncode == 0 or 'probe RAM overlaps probe work RAM' not in overlap.stderr:
        raise SystemExit(f'Overlapping DB2020 work RAM was not rejected:\n{overlap.stderr}')
    overlap = subprocess.run(
        [engine, '-machine', 'db2020-k800i,ram-base=0xf6000000,probe-iram=on',
         '-nodefaults', '-display', 'none'],
        capture_output=True, text=True, timeout=10,
    )
    if overlap.returncode == 0 or 'probe RAM overlaps probe IRAM' not in overlap.stderr:
        raise SystemExit(f'Overlapping DB2020 IRAM was not rejected:\n{overlap.stderr}')
    print('DB2020 reset ROM, NOR, diagnostic RAM, TCM, EMC, SYSCON, watchdog, INTC and DMA probes passed.')


def check_payload(engine, machine, payload, expected, forbidden=()):
    """Run a raw payload on the machine and require the expected trace lines."""
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / 'probe.bin'
        binary.write_bytes(struct.pack(f'<{len(payload)}I', *payload))
        log = Path(directory) / 'trace.log'
        command = [engine, '-machine', machine, '-nodefaults', '-display', 'none',
                   '-d', 'unimp', '-D', str(log), '-device',
                   f'loader,file={binary},addr=0x0,cpu-num=0,force-raw=on']
        with subprocess.Popen(command, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True) as process:
            try:
                _, stderr = process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                _, stderr = process.communicate(timeout=10)
        trace = log.read_text() if log.is_file() else ''
        missing = [entry for entry in expected if entry not in trace]
        bad = [entry for entry in forbidden if entry in trace]
        if missing or bad:
            raise SystemExit(f'missing={missing} forbidden={bad}\n{trace}\n{stderr}')


def pdi_payload():
    """A PDICON transfer of an 8x4 rectangle from the graphics memory."""
    code = []
    literals = []

    def emit(word):
        code.append(word)

    def ldr_literal(reg, value):
        literals.append((len(code), reg, value))
        code.append(0xE59F0000 | (reg << 12))

    scratch = 0x200000B4          # 0x20000000 + (20 * 4 + 10) * 2
    ldr_literal(0, scratch)
    ldr_literal(1, 0x12341234)
    for _ in range(16):                 # 8 rows of 4 pixels, pitch 4
        emit(0xE4801004)                # str r1, [r0], #4

    ldr_literal(12, 0xF7001000)
    ldr_literal(3, 0x0014000A)          # pos: x = 10, y = 20
    emit(0xE58C3448)
    ldr_literal(3, 0x00080004)          # size: w = 4, h = 8
    emit(0xE58C344C)
    ldr_literal(3, 0x00000000)          # origin inside the graphics memory
    emit(0xE58C3450)
    emit(0xE3A03004)                    # pitch = 4
    emit(0xE58C3454)
    emit(0xE3A03010)                    # 16 bpp source and panel
    emit(0xE58C3458)

    ldr_literal(3, 0x33010700)          # index 0x0007, value 0x0133
    emit(0xE58C30FC)
    ldr_literal(3, 0xC0000000)          # both index bytes are order bytes
    emit(0xE58C311C)
    emit(0xE3A03001)                    # launch a register write
    emit(0xE58C31DC)

    ldr_literal(3, 0x07000000)          # read back panel register 0x0007
    emit(0xE58C30FC)
    emit(0xE3A03003)                    # launch a register read
    emit(0xE58C31DC)

    ldr_literal(3, 0x251)               # MMIACC: copy 4 words
    emit(0xE58C3804)
    ldr_literal(3, 0x00001000)
    emit(0xE58C3804)
    ldr_literal(3, 0x000010B4)
    emit(0xE58C3804)
    emit(0xE3A03004)
    emit(0xE58C3804)

    emit(0xE3A03002)                    # PDICON: transfer the rectangle
    emit(0xE58C3404)
    emit(0xEAFFFFFE)                    # b .

    for index, reg, value in literals:
        literal = len(code)
        offset = literal * 4 - (index * 4 + 8)
        code[index] |= offset
        code.append(value)
    return code


PDI_EXPECTED = (
    'PDICON order=2 x=10 y=20 w=4 h=8 origin=0x00000000 pitch=4 bpp=16',
    'PDICON copied 4x8 at (10,20), first=0x1234',
    'PDI panel reg=0x07 <- 0x0133',
    'PDI read index=0x07 value=0x0133',
    'MMIACC copy dst=0x00001000 src=0x000010b4 words=0x00000004 done',
)
PDI_FORBIDDEN = (
    'unmapped write addr=0xf7001',
    'unmapped read addr=0xf7001',
    'not modelled',
    'no effect in the model',
)

FA_PAYLOAD = (
    0xE59F0038,  # 0x00 ldr r0, [pc, #0x38]  -> 0xfa040028
    0xE59F1038,  # 0x04 ldr r1, [pc, #0x38]  -> 0x00008021
    0xE5801000,  # 0x08 str r1, [r0]
    0xE59F2034,  # 0x0c ldr r2, [pc, #0x34]  -> 0xdead0001
    0xE5802004,  # 0x10 str r2, [r0, #4]
    0xE59F3030,  # 0x14 ldr r3, [pc, #0x30]  -> 1
    0xE5003004,  # 0x18 str r3, [r0, #-4]    command: store
    0xE5904000,  # 0x1c ldr r4, [r0]         read the address back
    0xE5905004,  # 0x20 ldr r5, [r0, #4]     read the data back
    0xE5106004,  # 0x24 ldr r6, [r0, #-4]    command self-cleared?
    0xEAFFFFFE,  # 0x28 b .
    0xE1A00000,  # 0x2c
    0xE1A00000,  # 0x30
    0xE1A00000,  # 0x34
    0xE1A00000,  # 0x38
    0xE1A00000,  # 0x3c
    0xFA040028,  # 0x40
    0x00008021,  # 0x44
    0xDEAD0001,  # 0x48
    0x00000001,  # 0x4c
)

FA_EXPECTED = (
    'FA latch addr=0xfa040028 size=4 value=0x00008021',
    'FA dsp store index=0x004010 data=0xdead0001',
    'FA read addr=0xfa04002c size=4 value=0xdead0001',
    'FA read addr=0xfa040024 size=4 value=0x00000000',
)
FA_FORBIDDEN = ('unmapped write addr=0xfa040', 'unmapped read addr=0xfa040',
                'FA dsp irq')


def check_pdi(engine):
    check_payload(engine, 'db2020-k800i,probe-pdi=on,probe-work-ram=on',
                  pdi_payload(), PDI_EXPECTED, PDI_FORBIDDEN)


def check_fa(engine):
    check_payload(engine, 'db2020-k800i,probe-fa=on', FA_PAYLOAD,
                  FA_EXPECTED, FA_FORBIDDEN)


def fa_irq_payload():
    """Unmask INTC banks 0 and 1, then complete one DSP store command.

    Bank 1 keeps every line masked after reset, so the raised line only reaches
    the CPU IRQ pin once the payload clears MIR first.
    """
    instructions = []
    literals = []

    def ldr(register, value):
        literals.append(value)
        instructions.append([0xE59F0000 | (register << 12), len(literals) - 1])

    def emit(word):
        instructions.append([word, None])

    for mir in (0xFB020104, 0xFB020204):
        ldr(0, mir)
        emit(0xE3A01000)            # mov r1, #0
        emit(0xE5801000)            # str r1, [r0]
    ldr(0, 0xFA040028)
    ldr(1, 0x00008021)
    emit(0xE5801000)                # str r1, [r0]
    ldr(2, 0xDEAD0001)
    emit(0xE5802004)                # str r2, [r0, #4]
    emit(0xE3A03001)                # mov r3, #1
    emit(0xE5003004)                # str r3, [r0, #-4]  command: store
    emit(0xEAFFFFFE)                # b .
    emit(0xE1A00000)                # padding keeps every literal offset positive
    emit(0xE1A00000)
    count = len(instructions)
    payload = []
    for index, (word, literal) in enumerate(instructions):
        if literal is None:
            payload.append(word)
        else:
            target = count + literal
            payload.append(word | ((target * 4 - (index * 4 + 8)) & 0xFFF))
    payload.extend(literals)
    return tuple(payload)


FA_IRQ_EXPECTED = (
    'INTC write addr=0xfb020204 size=4 value=0x00000000',
    'FA dsp store index=0x004010 data=0xdead0001',
    'FA dsp irq bank=1 line=5 (n=1)',
    'IRQ pending=00000000/00000020/00000000 mask=00000000/00000000/ffffffff '
    'status=10000000/00000020/00000000 level=1',
)


def check_fa_irq(engine):
    """probe-fa-irq must carry a DSP completion from the mailbox to the CPU pin."""
    check_payload(engine, 'db2020-k800i,probe-fa=on,probe-intc=on,'
                  'probe-fa-irq=on,fa-irq-bank=1,fa-irq-line=5',
                  fa_irq_payload(), FA_IRQ_EXPECTED,
                  ('unmapped write addr=0xfa040', 'unmapped read addr=0xfa040'))
    # Out-of-range routes stay silent instead of aborting the machine.
    check_payload(engine, 'db2020-k800i,probe-fa=on,probe-intc=on,'
                  'probe-fa-irq=on,fa-irq-line=32',
                  fa_irq_payload(), ('FA dsp store index=0x004010',),
                  ('FA dsp irq', 'level=1'))


def check_diagnostic_profile(engine):
    """The full K800i diagnostic boot profile must be accepted by the machine."""
    profile = Path(__file__).with_name('diagnostic-profile.txt').read_text().strip()
    command = [engine, '-machine', profile, '-m', '16M', '-nodefaults',
               '-display', 'none', '-S']
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, text=True)
    try:
        _, stderr = process.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        process.terminate()
        _, stderr = process.communicate(timeout=10)
    else:
        raise SystemExit(f'diagnostic profile stopped early ({process.returncode}):\n{stderr}')
    for marker in ('not found', 'invalid', 'unrecognized', 'unsupported'):
        if marker in stderr:
            raise SystemExit(f'diagnostic profile rejected: {marker}\n{stderr}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: regress.py <qemu-system-arm>')
    engine = sys.argv[1]
    main(engine)
    check_pdi(engine)
    check_fa(engine)
    check_fa_irq(engine)
    check_diagnostic_profile(engine)
    print('DB2020 K800i probe regression passed.')
