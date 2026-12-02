# DB2010 engine source

The `qemu` submodule pins the public QEMU `v11.1.2` commit
`4fc49f46dc95d4a27de2509e7fceb2931e91faeb`. All DB2010 board code and subsequent
emulation changes are included in `patches/`, in the order recorded in
`source-lock.json`. Patch 0000 contains the original DB2010 port, including its
decoder sources and licenses. Later patches extend that port.

The previous local fork revision is recorded as `original_fork_commit` for
provenance. Publication changes the source packaging; the resulting emulation
source bytes are identical. Every patch and its output files have SHA-256
identities. Build scripts apply and verify the series and preserve unrelated
local modifications.

Initialize the submodules with `git submodule update --init --recursive`.
`frontends/build_desktop.py` and the Android native build scripts apply the
authenticated patches automatically. The Python research runner can initialize
and check them with `python -m db2010.development.source init`.

## K800i DB2020 trace profile

### R8BF003 boot status

The Windows QEMU diagnostic run indexed all seven interleaved GDFS banks,
passed the idle keypad scan and auxiliary UART initialization, and reached
the FA/DSP interface. MAIN stopped at `0x4420f54c` on a 32-bit write of
`0x8021` to `0xfa040028`. The captured 240 × 320 framebuffer was entirely
white. The Sony Ericsson startup logo and menu have yet to render.

The run used a disposable NOR overlay with the C_ASIA filesystem and GDFS.
The NOR window was `0x44000000`–`0x47ffffff`, with `0x40000`-byte erase
blocks. The debugger substituted SHA-1 mode 3 for mode 4 twice in the
startup RNG wrapper and checked one digest against host SHA-1. DB2020 KGEN
mode 4 remains unverified. The branch contains emulator source and synthetic
test inputs. The handset firmware and flash images are kept locally.

The next boot check is the FA/DSP transfer address, followed by the GAM and
display transfer path. Key input, internal storage, and Memory Stick testing
follow the startup logo check.

### Running the trace

`db2020-k800i` is a separate QEMU machine. It uses an ARM926 and 16 MiB of RAM
at address zero as starting assumptions, not a verified K800i memory map.
Use `-m` and `-machine db2020-k800i,ram-base=ADDRESS` to adjust the probe RAM.
Load a local, little-endian ARM probe at an address within that RAM:

```sh
qemu/build/qemu-system-arm -machine db2020-k800i -nodefaults -display none \
  -device loader,file=probe.bin,addr=0,cpu-num=0,force-raw=on \
  -d unimp,guest_errors -D k800i.log
```

Unmapped accesses are logged and return a bus decode error. The machine has
an optional read-only NOR probe and can display a diagnostic RGB565
framebuffer at `0x20e80000`. It accepts extracted firmware records via the
QEMU loader. An Android firmware importer, NAND controller, and M2 controller
are pending.

For an extracted K800i R8BF003 RED52 MAIN image, the container records start
at `0x44140000`. A direct MAIN trace can be run with:

```sh
qemu/build/qemu-system-arm \
  -machine db2020-k800i,ram-base=0x44000000,early-stack-ram=on,early-tcm=on \
  -m 32M -nodefaults -display none \
  -device loader,file=k800i-main.raw,addr=0x44140000,cpu-num=0,force-raw=on \
  -d unimp,guest_errors,int,in_asm -D k800i-main.log
```

Use unpacked MAIN bytes at their original record addresses, not the `.mbn`
container, and stop the trace promptly to avoid an unbounded log. This starts
at MAIN rather than reproducing the handset's Boot ROM. The optional
`early-stack-ram` maps 16 KiB at `0xf3000000`. MAIN initially uses a stack at
`0xf3000100`, but the earlier NOR entry uses `0xf3003e00` and `0xf3003f00`.
The size also matches the [W580i BRAM model][senew-reset]; it is not a direct
measurement of K800i hardware. Overlap with the main probe RAM is rejected.

The optional `early-tcm` models the ARM926 CP15 region registers with 64 KiB
of ITCM and 16 KiB of DTCM, inferred from the R8BF003 MAIN writes. Both banks
are initially disabled and map as ordinary RAM overlays when enabled; this
does not model the ARM926 instruction-fetch restriction on DTCM. MAIN maps
ITCM at `0x00000000` and DTCM at `0x00010000`, then stops at an unmapped
32-bit read from `0x14000000` (PC `0x4423f19c`). The DB2020 register's reset
value and behavior are not verified.

To compare the two paths selected by bit 5, append `,probe-14000000=0` or
`,probe-14000000=0x20` to the machine options above. The override only handles
unmapped 32-bit reads at that exact address; writes and neighboring registers
are still unmodeled. Neither value is a verified hardware reset value.

| Probe value | First unmapped access in R8BF003 MAIN | PC |
| --- | --- | --- |
| Omitted | Read `0x14000000` | `0x4423f19c` |
| `0x00` | Write `0x8888` to `0x14000004` | `0x44140844` |
| `0x20` | Read `0x14000030` before masking bits 16–17 | `0x4423f1a6` |

With `,probe-14000000=0,probe-early-write=on`, QEMU acknowledges the exact
32-bit `0x8888` write at `0x14000004` without storing it or modeling hardware
side effects. MAIN initializes ITCM and DTCM contents and stops at a 16-bit
read from `0xf9090052` (PC `0x441407fa`). Keep the override off outside this
experiment; it does not establish what the hardware register does.

Adding `,probe-f9090052=0` enables a diagnostic read/write latch for exact
16-bit accesses at `0xf9090052`. The option supplies its initial value, which
is restored on reset; it is not a measured hardware reset value. The latch
has no other effects and is disabled when the option is omitted.
In R8BF003, MAIN sets bits 4–5: initial values `0x0000` and `0xa5a5`
produce writes of `0x0030` and `0xa5b5`, respectively. Both experiments
then execute code in ITCM and stop at an unmapped 32-bit read from
`0x14000004` (PC `0x0000f5a8`). The earlier write to that address was
acknowledged without storing a value; reads are still unmodeled.

For the next experiment, replace `probe-early-write=on` with
`probe-14000004-latch=on`. The latch accepts only a 32-bit `0x8888` write at
`0x14000004` to establish its contents; before that write and after reset,
reads fail. Subsequent 32-bit reads and writes use the stored value without
hardware side effects. R8BF003 changes bits 4–7 and 0–3 to `8`, preserving
`0x00008888`, then stops on a 32-bit write of `0` to `0x14000000`
(PC `0x0000f5ca`). Both latch options are off by default; this does not model
the memory controller or establish its power-on state.

Adding `,probe-14000000-latch=on` lets exact 32-bit writes change the value
returned by `probe-14000000`. This option requires an explicit initial
value and restores it on reset. Without it, the read override remains
read-only. From ITCM, R8BF003 keeps bit 6 and then sets bit 5: initial
values `0x00` and `0x40` yield writes of `0x00` then `0x20`, and `0x40`
then `0x60`, respectively. Both trials stop at a 32-bit write of
`0x123d00c0` to `0x14000030` (PC `0x0000f5e8`). No neighboring register
or hardware side effect is supplied by this option.

Adding `,probe-setup-latches=on` enables five diagnostic 32-bit latches at
`0x14000030`, `0x14000034`, `0x14000038`, `0x1400003c`, and `0x14000040`.
Each word becomes readable only after its first write; reset invalidates
all five. No hardware side effects or power-on values are assumed. The
option is off by default.

With bit 5 initially clear in `probe-14000000`, MAIN writes the five words
in first-access order `0x30`, `0x40`, `0x38`, `0x34`, `0x3c` (offsets from
`0x14000000`). It returns from the ITCM routine after writing `0x7f` to
`0x14000000`, then takes a data abort on a 16-bit read at `0x20000000`
(PC `0x441407ac`). The device or memory behind this address is unverified.
With bit 5 initially set, MAIN still faults on the early read of `0x14000030`
because that word has not been written yet.

With the same options and bit 5 clear, adding `,probe-work-ram=on` maps
16 KiB of diagnostic RAM at `0x20000000`. MAIN later contains copy and
initialization code targeting this range, but the hardware mapping, size,
and power-on contents are unverified. This RAM is not user storage. The
16-bit read now succeeds without a debugger override, and the trace stops
on a 32-bit write of `0x00211b00` to `0x14000008` (PC `0x441408aa`).

Adding `,probe-bank-latches=on` separately accepts eight aligned 32-bit
registers from `0x14000008` through `0x14000024`. They only remember writes;
reads before a write fault, reset invalidates the words, and writes do not
remap memory. MAIN writes offsets `0x08`, `0x18`, `0x0c`, `0x1c`, `0x10`,
`0x20`, `0x14`, `0x24` in order and then faults on a 32-bit read at
`0x14000028` (PC `0x4414058a`). MAIN uses this word in a read-modify-write
with fields derived from bank base addresses. This register remains unmapped
unless its separate probe is enabled. Both options default off.

In a separate GDB-only trial, substituting a shadow word for the three
read/write pairs at `0x14000028` produced final words `0x04018080` and
`0xfc018080` from seeds `0` and `0xffffffff`, respectively. Both trials
then faulted on a 16-bit read at `0xf9050058` (PC `0x441408ec`). This
shows which fields MAIN changes, not what the real register returns or
what banks are mapped.

`probe-14000028=<uint32>` and `probe-f9050058=<uint16>` independently enable
exact-width diagnostic latches, with explicit initial values restored on
reset. Neither changes address decoding or power state. DB2010 models
`0xf9050058` as power hold, and R8BF003 sets bit 0 during startup (and
accesses bits `0x8c` elsewhere); DB2020 hardware effects remain unverified.

With both latches enabled, MAIN reads back `0x14000028` and runs a reversible
write/read/restore memory probe. With 32 MiB mapped at `0x44000000`, it
faults on a 32-bit read just beyond that RAM at `0x46000000` (PC `0x44140136`),
using either seeds `0`/`0` or `0xffffffff`/`0xfffe`, without GDB. With
zero seeds and 64 or 128 MiB of synthetic RAM it instead reaches the
halfword read at `0x480000aa` or `0x4c0000aa`, respectively (PC `0x20000228`).
That code runs from the copied block in diagnostic RAM and includes a NOR
CFI `QRY` signature check. The larger allocations are comparison runs,
not measurements of the handset's RAM or flash geometry.

In five host scenarios with the same 64 MiB RAM and synthetic ROM, a debugger
substituted halfword accesses only during the first CFI probe of bank
`0x48000000`. It checked the instruction, effective address, and write
value before each substitution. Later calls used the unchanged board map.

| Bank response on the first call | Routine return | First data abort | PC |
| --- | --- | --- | --- |
| None (control) | No return | Read `0x480000aa` | `0x20000228` |
| `0xffff` on reads | `0` | Read `0x480000aa` (later call) | `0x20000228` |
| `QRY`, size exponent 24 | `0x01000000` | Read `0x490000aa` | `0x20000228` |
| `QRY`, size exponent 25 | `0x02000000` | Read `0x4a0000aa` | `0x20000228` |
| `QRY`, size exponent 26 | `0x04000000` | Write `0x20185bb8` | `0x441402e2` |

All `QRY` runs supplied `2` at byte offset `0x0e` and issued `0x00f0` at the
bank base. With 64 MiB reported by CFI, the code instead tried to store
`0x48000000` at `0x20185bb8`; the following instruction would store the
reported size at `0x20185bbc`. The first address comes from the literal at
`0x4414038c`. These are debugger results, not working flash emulation or
evidence of the physical bank addresses.

### Execute MAIN from probe NOR

For a host-only test, attach an exact 64 MiB raw NOR image with
`-drive if=pflash,format=raw,readonly=on,file=probe-nor.raw`. QEMU maps it at
`0x44000000`; keep the probe RAM outside this window. Fill the image with
`0xff` and put the extracted MAIN at offset `0x140000`. Use the synthetic
reset ROM that jumps to `0x44140000` with `-bios`; do not also load MAIN with
`-device loader`. Without the drive the original RAM-only mode is unchanged.

This uses QEMU's x16 CFI02 device with placeholder IDs (`0xffff`) and uniform
128 KiB sectors. The base and geometry are experimental, not verified on the
handset. The host smoke test checks `QRY`, command-set ID `2`, 64 MiB size,
return to array mode, and execution of a synthetic payload from the image.

In the R8BF003 RED52 comparisons with the existing early probes enabled,
both the RAM control and the NOR runs (16 or 64 MiB of separate probe RAM at
`0x60000000`) executed MAIN and stopped on the same first unmapped halfword
read: `0x480000aa` at PC `0x20000228`. No flash responses were substituted by
the debugger, and the image SHA-256 was unchanged. This confirms execution
from the flash image, not the real handset's bank layout or cold boot.

#### R8BF003 flash scan: `0x44000000` and `0x48000000`

MAIN programs `0x14000028` with `0x04018080`. Its bank-base helper
(`0x441405ac`) yields `0x44000000`, then decodes `0x48000000`, `0x4c000000`
and `0x50000000` from three 9-bit fields. These are scan windows, not
evidence for four chips. The CFI routine copied to `0x20000218` saves
halfwords at offsets `0xaa` and `0xaaa`, writes `0x9898` to both, then reads
`QRY` at `0x20`, `0x22` and `0x24`. If found, it returns `1 << read16(0x4e)`
and exits query mode with `0x00f0` if `read16(0x0e) == 2`, `0x00ff`
otherwise. Offsets are relative to the scanned base. Without `QRY`, the
routine restores the saved halfwords and returns zero.

| Host test | Observed result |
| --- | --- |
| Synthetic NOR probe: one write | `QRY`; offset `0x0e` reads zero; `0x00f0` restores array reads |
| Synthetic NOR probe: both writes | Second write resets CFI mode; the first signature read is `0xffff` |
| Unmodified MAIN and CFI02 | Same reset at `0x44000000`; MAIN later faults on `0x480000aa` |
| MAIN with the experimental CFI change below | Detects 64 MiB NOR at `0x44000000`; first abort is a write to `0x20185bb8` |
| Same change, 16 MiB of test RAM at `0x20000000` in place of the 16 KiB work-RAM probe | Stores base `0x44000000` and size `0x04000000` at `0x20185bb8` and `0x20185bbc`; then faults reading `0x480000aa` |

The temporary CFI02 change only ignored an x16 `0x9898` write at byte
offset `0xaaa` in normal CFI query mode, leaving the query active. It is
not part of the board patch series. MAIN read the model's `0x001a` size
exponent and zero at `0x0e`, and chose `0x00ff`, not `0x00f0`. For CFI02 the
`0x00ff` is an invalid query-mode write that falls back to array mode;
it does not establish how the handset exits CFI. The NOR image hash was
unchanged, and the debugger did not supply flash responses.

The second-window access persists even after the first NOR is recognized.
The unresolved question is what the real memory controller returns for
the next window, not whether MAIN expects an additional physical NOR.

#### Intel CFI and empty chip-select probes

`probe-nor-cfi01=on` uses QEMU's generic Intel CFI01 model instead of
CFI02 for the read-only pflash drive. It presents a 64 MiB x16 device with
256 KiB sectors and placeholder IDs, not an exact M18 implementation.
`probe-empty-cs=on` returns all ones for unmapped reads in
`0x48000000..0x57ffffff` and drops writes. Both options default to off.

With 16 MiB of probe RAM at `0x20000000` and a synthetic reset-to-MAIN
handoff, three runs of unmodified R8BF003 gave these results:

| NOR model | Empty CS | Observed result |
| --- | --- | --- |
| CFI01 | Off | Both `0x9898` writes leave `QRY` active. MAIN detects 64 MiB and aborts on the read at `0x480000aa`. |
| CFI02 | On | MAIN completes the scan but reports no NOR. |
| CFI01 | On | MAIN detects 64 MiB at `0x44000000` and reports no regions in CS1–CS3. |

The third run matches all four records at `0x20003280` and both NOR globals
at `0x20185bb8` in the live RAM capture. At the end of the scan, the third
word of the descriptor at `0x200032b0` is still zero, versus `0x200` in the
live capture; the compared snapshots are from different boot stages. Runs
that complete the scan next abort on a 16-bit write of `0x0003` to
`0xf9090054` at PC `0x4423e388`. No debugger values were substituted and
the test NOR image was unchanged. Neither the scan match nor the W580i
model proves that empty CS reads return all ones on hardware.

#### External DB2020 references

The [senew-w580 startup code][senew-startup] contains a 112-byte `EMIF`
block. The local K800i R8BF003 MAIN contains the same block at file offset
`0x40` except for two bytes (block offsets `0x0c` and `0x13`). Both specify
`0x48000000`, `0x4c000000` and `0x50000000` for CS1 through CS3. This is an
open replacement OS for W580i, not the original Sony Ericsson system SDK.
Its [QEMU model][senew-bus] returns all ones for the scan windows starting
at `0x48000000` and drops writes there; the authors explicitly describe
this behavior as provisional, not a hardware measurement.

The W580i [Memory Stick model][senew-ms] is another useful reference. Static
disassembly of K800i MAIN shows 32-bit command writes at `0xfc010000`
(`0x44233faa`), FIFO reads at `0xfc010004` (`0x44233d14`), and a poll of
`0x4000` in status at `0xfc010008` (`0x44233d48` onward), matching the W580i
register layout. The K750i model uses the same base but 16-bit commands,
control at `+0x08`, and separate FIFO ports at `+0x20`/`+0x24`. The raw card
image and card protocol are candidates for reuse; the K750i controller is
not interchangeable with the DB2020 controller. Neither the K800i slot
GPIO and IRQ nor successful card mounting have been verified here.

The [K800i capture notes][k800-capture] describe a live 16 MiB RAM capture
starting at `0x20000000`. Inspecting the published R8BF003 RAM bytes gives
`0x44000000` and `0x04000000` at `0x20185bb8` and `0x20185bbc`. The four
records at `0x20003280` report one type-2 region in the first window and
zero regions (type `0xeeeeeeee`) in all three later windows. This shows
the result of the firmware's scan, not the bus values during the scan.
The same archive has a 32 MiB NOR capture from `0x44000000` including
startup code at `0x44000000` and `0x44040000`. Its MAIN entry bytes match
the first 512 bytes of the local MAIN; this is not a dump of on-chip Boot ROM.
The tracked 32 MiB blob at the pinned commit has Git object ID
`d5d6309034aed73d6df37881e1bdb81b41467f16`. Its MD5 is
`07b16410dc5e94795ffff6051d8e5dfb`, not the MD5 listed in the capture notes.
The local read-only test image appends 32 MiB of erased bytes to that blob;
it is not a full 64 MiB hardware dump.

[senew-startup]: https://github.com/semakers/senew-w580/blob/97709d16d6f818c6f14df8c00ba8b13f95bde99f/hal/arranque.S#L21
[senew-bus]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580-perif.inc#L281
[senew-reset]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580.c#L172
[senew-ms]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580-ms.inc#L4
[k800-capture]: https://github.com/hxbn-proto/se-resurrected/blob/7ef40799aad6dface08c756a5626dd52cdbdd8ce/k800i/dumps/README.md

### SETool2 Lite service loader comparison

Static inspection of SETool2 Lite 1.11 found the DB2020 RED CID52 R2A005
FlashLoader in `setool2lib_lt.dll`. Its 54,453-byte container matches
`db2020_cid52red_flash_r2a005.bin` in seftool commit
`a60d869a5570f144248833b4d333f7f1fb4fbcdf` byte for byte. Its separate ARM
payload starts at file offset `0x20bc` within the container and loads at
`0x80000000`. This is a service loader, not a handset Boot ROM. The host
SETool executable and drivers were not run, and no phone was flashed.

A synthetic reset stub in QEMU enters the payload at `0x80000000`. It sets
its IRQ and SVC stack pointers to `0x00010208` and `0x000106b0`, respectively.
Without mapped TCM it stops at the initial SVC push (`0x000106a4`, PC
`0x80000194`). In three further scenarios the stub enables the diagnostic
DTCM at `0x00010000`, with optional ITCM at zero:

| RAM at `0x80000000` | ITCM | First unmapped write | PC |
| --- | --- | --- | --- |
| 1 MiB | Off | Zero-fill at `0x80a02c8d` | `0x800001cc` |
| 16 MiB | Off | Section copy at `0x0000ff5b` | `0x800001ac` |
| 16 MiB | On | 16-bit `0x00ff` at `0x44000000` | `0x80002bc6` |

The last run reaches a flash command routine at the same window where the
MAIN experiments put synthetic RAM. These traces do not establish the
power-on mapping or how the window is configured in either path. The block
diagram in the Sony Ericsson K800/K810 electrical repair manual (1202-3085
rev. 2, p. 10) gives 512 Mbit NOR, 128 Mbit SDRAM, and 512 Mbit NAND: 64 MiB,
16 MiB, and 64 MiB, respectively. These are diagram values, not measurements
of the connected handset.

#### Flash command window and bank address calculation

The first FlashLoader flash call (PC `0x80008188`) receives `0x44000000`
from the constant expression `0x88 << 23`, before any register-derived bank
calculation on this path. A control run stops on the initial halfword
write of `0x00ff`. In two debugger runs, the first routine's eight
halfword writes at that base were checked and skipped, and the byte read
at `0x44000004` (PC `0x80002bac`, following command `0x0090`) was replaced
with `0x00` or `0x01`. The routine returns 0 or 1, respectively; the caller
does not use that return, and both runs next stop on the halfword read at
`0xfb060020` (PC `0x80006996`). DB2010 models a data UART at `0xfb060000`,
but neither the meaning of DB2020's `+0x20` register nor its value is known.

In separate QEMU trials, the FlashLoader helper at `0x80000044` was called
directly with indices 0–3. Index 0 always returns `0x44000000`. Indices 1–3
read consecutive nine-bit fields from `0x14000028` at shifts 0, 9, and 18,
then calculate `0x40000000 | (field << 20)`. The existing register latch
supplied these inputs without remapping any memory:

| Value of `0x14000028` | Index 0 | Index 1 | Index 2 | Index 3 |
| --- | --- | --- | --- | --- |
| `0x00000000` | `0x44000000` | `0x40000000` | `0x40000000` | `0x40000000` |
| `0x04018080` | `0x44000000` | `0x48000000` | `0x4c000000` | `0x50000000` |
| `0xfc018080` | `0x44000000` | `0x48000000` | `0x4c000000` | `0x50000000` |

This independently corroborates how MAIN's probe values encode bank bases.
It does not identify the devices selected at those bases or determine the
reset value of the register. The tests neither emulate NOR writes nor boot
the handset firmware.

### Reset entry experiment

`-bios` maps an external raw image as read-only memory starting at address
zero. Its size must be a positive multiple of four, and the ROM must not
overlap probe RAM. This is an experimental reset mapping, not a verified
DB2020 Boot ROM layout. A separate MAIN image can be preloaded without
overriding the CPU's reset PC by leaving `cpu-num` off its loader:

```sh
qemu/build/qemu-system-arm \
  -machine db2020-k800i,ram-base=0x44000000,early-stack-ram=on,early-tcm=on \
  -m 32M -nodefaults -display none -bios reset.rom \
  -device loader,file=k800i-main.raw,addr=0x44140000,force-raw=on \
  -d unimp,guest_errors,int,in_asm -D k800i-reset.log
```

The host smoke test starts at `0x00000000`, checks that a guest store leaves
the built-in test ROM unchanged, and jumps to a test payload at `0x44140000`.
A synthetic ROM that jumps to preloaded MAIN checks only the reset entry
and handoff. It does not reproduce the handset's Boot ROM, boot media, or
power-on sequence. Do not use an EROM update package or a service loader as
a raw Boot ROM dump without independent verification.

A separate run used the first `0x800` bytes of the reference NOR as `-bios`,
with the full NOR mapped read-only at `0x44000000`. The CPU followed
`0x00000000 -> 0x000007e4 -> 0x44000944` without a synthetic jump to MAIN.
The 4 KiB BRAM mapping faulted on a stack write to `0xf3003df8` at
`0x44000828`. With 16 KiB BRAM and the early TCM option, the code passed
that write and stopped on a halfword store of zero to `0xf9090010` at
`0x44004dce`. The NOR hash was unchanged. This is execution of the flash
vector and early NOR code, not a dump or emulation of the on-chip Boot ROM.
It did not reach MAIN or display the handset logo. The W580i model treats
`0xf9090010` as a SYSCON peripheral gate register; its [PLL model][senew-pll]
also provides a separate comparison for the `0xf9090054` write seen when
starting directly at K800i MAIN. Neither establishes the K800i reset values.

In paired debugger-only experiments, halfword accesses to the SYSCON
registers in `0x44004dc8..0x44004e64` were intercepted with zero as the test
initial value and write values retained per register. With bit 0 of
`0xf9090080` clear, the firmware kept polling at `0x44004e42` after writing
`0x2810`. Returning `0x2811` on the third poll let the firmware request a
clock switch with `0xf909001c |= 1` and return from the routine. It then
stopped on a 32-bit read of EMC register `0x14000030` at `0x440071a6`.
This isolates the lock dependency; it does not implement SYSCON, measure
PLL timing or verify an EMC reset value. The reference image was unchanged.

Extending that debugger experiment to just the read and write of
`0x14000030` (initial test value zero) led to a halfword write of `0x0004`
to `0xf9040002` at `0x4400ae92`. The W580i [I2C model][senew-i2c] identifies
this as the I2C0 control register. This follow-up did not emulate the EMC
or verify K800i I2C behavior.

### Early SYSCON and PLL probe

`probe-syscon=on` models the 16-bit SYSCON registers observed during early
NOR and MAIN startup (listed in `db2020_syscon_probe_addresses`), plus
`0xf9090052` and `0xf9090080`. Other addresses and access widths still fault.
The configuration latches have no clock or peripheral side effects.
They reset to zero except for `0xf9090052`, which resets to the initial value
supplied by `probe-f9090052` when set. Without `probe-syscon`, the existing
standalone `0xf9090052` option is unchanged.

The PLL probe treats bit 4 of `0xf9090080` as enable and bit 0 as read-only
lock. It reports lock after 150 microseconds of QEMU virtual time on a
rising enable bit, and clears lock on disable or machine reset. The delay
is borrowed from the W580i comparison, not measured on K800i; the zero
initial values are also diagnostic assumptions. The smoke test checks the
disabled-by-default behavior, access widths, delayed lock, disable and
re-enable, and compatibility with the `0xf9090052` option.
A separate QMP check reads `0x0000` before execution, `0x0011` after lock,
and `0x0000` after `system_reset`. It checks PLL state, not guest reboot.

Before extending the MAIN probes, read-only R8BF003 runs on Windows QEMU
reproduced the earlier debugger result without substituting any guest
register values:

| Entry path | `probe-syscon` | First unmapped access | PC |
| --- | --- | --- | --- |
| Early NOR vector | Off | Halfword write `0` to `0xf9090010` | `0x44004dce` |
| Early NOR vector | On | Word read from `0x14000030` | `0x440071a6` |
| Synthetic MAIN handoff | Off | Halfword write `3` to `0xf9090054` | `0x4423e388` |
| Synthetic MAIN handoff | On | Halfword write `0` to `0xf9090038` | `0x4423e464` |

These comparisons keep the existing diagnostic RAM, NOR, and EMC latch
options fixed. The early NOR run reads `0x2810` then `0x2811` from the PLL
register, writes `0x0001` to `0xf909001c`, and returns from the clock setup
routine before the EMC fault. The two MAIN runs report identical NOR
scan tables and globals. Both NOR images have unchanged SHA-256 hashes.
The early path still does not reach MAIN, the logo, or the menu.

The separate, default-off `probe-watchdog-key=on` accepts only the observed
sequence of 32-bit writes: `0xaa` to `0xf9010010`, `0x5a` to `0xf9010024`,
then `0xa5` to `0xf901002c`. It tracks sequence order, clears partial state
at machine reset, and models neither a watchdog timer nor forced reset.
The same sequence appears in the [W580i watchdog model][senew-watchdog].

In Windows QEMU, the unmodified R8BF003 MAIN extracted from its MBN
starts at `0x44140c64` via the synthetic reset stub. With only the extended
SYSCON probe active, it stops at the first watchdog write (`0x441bbd54`).
With both probes active, two runs completed the SYSCON setup routine at
`0x4423e146` and stopped at a word write of `0xffffffff` to `0xfb020104`
(`PC=0x4424514e`) without skipping guest instructions. With the original
NOR vectors and the same stock MAIN, the erased-storage control still
returns `0x05` at `0x44004cd2` and does not reach MAIN. NOR and MBN inputs
were unchanged. Neither comparison demonstrates a working display or
keyboard.

With the separate, default-off `probe-intc=on`, three banks latch 32-bit
mask words at `0xfb020104`, `0xfb020204`, and `0xfb020304`. All mask bits
are set at reset. Each bank accepts `1` and `2` at `+0x18`, as observed in
MAIN and described by the [W580i interrupt controller model][senew-intc].
No interrupt sources, cascading, or IRQ/FIQ delivery are modeled.
Two isolated MAIN runs returned from the INTC setup at `0x44245184` and
then stopped at the first byte of a zero-fill loop (`PC=0x44140d1c`,
address `0xf6001d79`). Starting from the NOR vectors still returned
`0x05` before MAIN; enabling the probe does not affect that storage check.

The MAIN section table at `0x443c6204` names two zero-filled ranges inside
`0xf6000000..0xf6002fff`. The separate, default-off `probe-iram=on` maps
a 12 KiB bank as diagnostic RAM, matching the bank in the
[W580i board model][senew-iram]. The K800i silicon capacity is unverified.
In two isolated MAIN runs with this bank enabled, the section table
initialization finished at `0x44140d22`. Both runs then stopped on a word
write of zero to `0xfb02011c` at `0x44244e9a`. The firmware loop writes
32 consecutive words starting at `+0x1c` in each INTC bank; these offsets
match the W580i line configuration registers (ILR). The K800i line routing
remains unverified. The INTC probe now latches all 32 word-sized ILRs per
bank, independently, and clears them at reset. Two isolated MAIN runs
wrote all 96 ILRs, reached `0x44244eae`, and then faulted on the first
DMA write at `0x441b67fe` (`0xf2000008`).

The separate, default-off `probe-dma-init=on` accepts 32-bit writes to the
two DMA interrupt-clear offsets (`0xf2000008`, `0xf2000010`) for an idle
eight-channel controller. It latches bit 0 at `0xf2000030` and bits 0–15 at
`0xf2000034`; both latches read zero at reset. The offset layout matches
QEMU's PL080 model, but DB2020 synchronization behavior is unverified.
The probe does not start transfers, signal interrupts, or model channels.

With the DMA probe off, the isolated stock MAIN again faulted at
`0xf2000008`. With it on, two runs each executed all 16 clear writes,
wrote `1` to `0xf2000030`, read zero from and wrote `0xffff` to
`0xf2000034`, and reached the DMA setup epilogue at `0x441b6864`. Both
next faulted on a halfword write of `2` to `0xf905005e` at `0x441badbe`.
Neither reached the keypad status read at `0x441bbc6e`. The NOR-vector
control still returned `0x05` at `0x44004cd2`, before MAIN. The temporary
NOR images were read-only; the NOR and MBN inputs were unchanged.

The instruction pair at `0x440071a6` and `0x440071aa` reads and writes
`0x14000030`, preserving all bits except 16 and 17. A follow-up with modeled
PLL lock intercepted only that read/write pair in the debugger. Inputs
`0x00000000`, `0x123d00c0`, and `0xffffffff` produced `0x00000000`,
`0x123c00c0`, and `0xfffcffff`; all three runs then stopped on the same
I2C0 access at `0x4400ae92`. The experiment does not establish the EMC
reset value or the hardware effect of the write. Normal runs still fault
at `0x14000030` without an initialized latch.

### Early EMC latch and NOR storage check

`probe-14000030=<uint32>` enables and initializes the 32-bit latch at
`0x14000030` independently of `probe-setup-latches`. A machine reset restores
the supplied value. This does not model EMC timing or remap memory.

In read-only R8BF003 runs without debugger substitutions, omitting the
initial value stopped at `0x440071a6`. With `0`, `0x123d00c0`, or
`0xffffffff`, the early read-modify-write cleared bits 16 and 17, and the
firmware later wrote `0x123100cb` at `0x440071f0`. All three runs then
reached the first I2C0 write (`0x0004` at `0xf9040002`, PC `0x4400ae92`).

Passive debugger tracing showed that this I2C write is on an error path,
not the next normal boot stage. Before reaching I2C, the firmware reads
four-byte headers from eight consecutive 128 KiB NOR sectors starting at
`0x47e00000`. Every header begins with `0xff` because this range falls in
the erased padding beyond the 32 MiB capture. The scan returns `0x05` at
`0x440090d6`, which branches to the error handler at `0x44004cd6`.

In debugger-only comparisons, keeping START busy (bit 5) repeated the poll
at `0x4400aeb2`; withholding byte completion (bit 3) repeated the poll at
`0x4400aece`. Supplying completion let the handler make ten writes to I2C
address `0x4a`, starting with bytes `60 80`, and then enter the explicit
self-loop at `0x44004ce0`. These were diagnostic status substitutions, not
verified PMIC responses. The NOR hash stayed unchanged. Resolve the
missing upper NOR data before treating the I2C error path as a boot blocker;
MAIN, the handset logo, and the menu were not reached by this path.

An additional debugger-only run replaced the first storage check's return
value with zero at `0x44004cd2`, without modifying the image. The next check
returned zero at `0x44004d0a`, but the later record lookup returned `0x04`
at `0x44009c50`. The caller took another branch to the same I2C error
routine. Suppressing the first error does not supply the missing records.

[senew-pll]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580-estricto.inc#L246
[senew-watchdog]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580-estricto.inc
[senew-i2c]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580-i2c.inc#L1
[senew-intc]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580-perif.inc
[senew-iram]: https://github.com/semakers/senew-emu/blob/4520fe59887383297c582be829f669400b6a5595/qemu/hw/arm/w580.c

Run the synthetic trace checks with a host QEMU build:

```sh
python frontends/android/build-support/check_k800i_trace.py qemu/build/qemu-system-arm
```
