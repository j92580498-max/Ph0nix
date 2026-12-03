"""Sweep the DSP completion interrupt route against a real K800i boot.

The K800i trace shows the main CPU waiting for the DSP, but not which INTC line
carries the completion. Instead of guessing it in the machine model, this script
runs the same guest image once per candidate route and reports how far the guest
got, so the real line can be read off the largest number.

Progress is measured on the translated-block stream (-d in_asm): a guest that
spins in a polling loop stops producing new blocks, a guest that is unblocked
keeps translating. -icount keeps every run at the same rate, so the number is
comparable between routes.

    python3 fa-irq-sweep.py ../qemu-system-arm --banks 1 --lines 0-31 \
        -- -bios k800i-main-handoff-test.rom -m 16M \
        -drive if=pflash,format=raw,readonly=off,snapshot=on,file=nor.bin

The baseline (no completion interrupt at all) is always the first row.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BLOCK = 'IN:'

def profile_text(path):
    return path.read_text().strip() if path else ''


def strip_route(profile):
    keep = [part for part in profile.split(',')
            if part.split('=')[0] not in ('probe-fa-irq', 'fa-irq-bank', 'fa-irq-line')]
    return ','.join(keep)


def parse_progress(text):
    """Return (block count, highest translated address, last address)."""
    blocks = 0
    highest = 0
    last = 0
    pending = False
    for line in text.splitlines():
        if line.strip() == BLOCK:
            pending = True
            continue
        if pending and line.startswith('0x'):
            address = int(line.split(',')[0].split(':')[0], 16)
            blocks += 1
            last = address
            if address > highest:
                highest = address
            pending = False
    return blocks, highest, last


def run_once(engine, machine, extra, seconds, icount, directory, tag):
    log = Path(directory) / f'{tag}.log'
    command = [engine, '-machine', machine, '-nodefaults', '-display', 'none',
               '-serial', 'null', '-monitor', 'none', '-d', 'unimp,in_asm',
               '-D', str(log)]
    if icount:
        command.extend(['-icount', 'shift=6,sleep=off'])
    command.extend(extra)
    with subprocess.Popen(command, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    text = log.read_text(errors='replace') if log.is_file() else ''
    blocks, highest, last = parse_progress(text)
    irqs = text.count('FA dsp irq ')
    return blocks, highest, last, irqs


def routes(banks, lines):
    yield None
    for bank in banks:
        for line in lines:
            yield bank, line


def parse_range(text):
    values = set()
    for part in text.split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            low, high = part.split('-', 1)
            values.update(range(int(low), int(high) + 1))
        else:
            values.add(int(part))
    return sorted(values)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('engine', help='qemu-system-arm built from the pinned tree')
    parser.add_argument('--profile', type=Path,
                        default=Path(__file__).with_name('diagnostic-profile.txt'),
                        help='machine string to extend (default: diagnostic-profile.txt)')
    parser.add_argument('--banks', default='1', help='INTC banks to sweep (default 1)')
    parser.add_argument('--lines', default='0-31', help='INTC lines to sweep (default 0-31)')
    parser.add_argument('--seconds', type=int, default=8, help='wall clock per route (default 8)')
    parser.add_argument('--no-icount', action='store_true', help='drop the deterministic clock')
    parser.add_argument('--markdown', type=Path, help='also write the table as markdown')
    # Everything after a bare -- is handed to QEMU untouched.
    argv = list(argv)
    if '--' in argv:
        split = argv.index('--')
        extra = argv[split + 1:]
        argv = argv[:split]
    else:
        extra = []
    arguments = parser.parse_args(argv)
    base = strip_route(profile_text(arguments.profile))
    banks = parse_range(arguments.banks)
    lines = parse_range(arguments.lines)

    rows = []
    with tempfile.TemporaryDirectory() as directory:
        for route in routes(banks, lines):
            if route is None:
                machine = f'{base},probe-fa=on' if base else 'db2020-k800i,probe-fa=on'
                tag = 'baseline'
                label = 'off'
            else:
                bank, line = route
                machine = (f'{base},probe-fa=on,probe-fa-irq=on,'
                           f'fa-irq-bank={bank},fa-irq-line={line}')
                tag = f'fa-irq-{bank}-{line}'
                label = f'{bank}/{line}'
            blocks, highest, last, irqs = run_once(
                arguments.engine, machine, extra, arguments.seconds,
                not arguments.no_icount, directory, tag)
            rows.append((label, blocks, highest, last, irqs))
            print(f'{label:>7}  blocks={blocks:<7} highest=0x{highest:08x} '
                  f'last=0x{last:08x} irqs={irqs}', flush=True)

    ranked = sorted(rows[1:], key=lambda row: row[1], reverse=True)
    baseline = rows[0]
    print()
    print(f'baseline (no completion irq): blocks={baseline[1]} '
          f'highest=0x{baseline[2]:08x} last=0x{baseline[3]:08x}')
    print('best routes:')
    for row in ranked[:8]:
        print(f'  fa-irq-bank={row[0].split("/")[0]} '
              f'fa-irq-line={row[0].split("/")[1]}  blocks={row[1]} '
              f'highest=0x{row[2]:08x} last=0x{row[3]:08x} irqs={row[4]}')

    if arguments.markdown:
        lines_out = ['| route | blocks | highest | last | irqs |',
                     '| --- | --- | --- | --- | --- |']
        for row in rows:
            lines_out.append(f'| {row[0]} | {row[1]} | 0x{row[2]:08x} | '
                             f'0x{row[3]:08x} | {row[4]} |')
        arguments.markdown.write_text('\n'.join(lines_out) + '\n')
        print(f'wrote {arguments.markdown}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
