import argparse
import ctypes
import datetime
import os
import struct
import sys
import time
from pathlib import Path

# Verified safe read-only integer candidates from \_SB_.DCHU.GCMD (dsdt.dsl).
# Excluded: 0x41 (raw ECMD), 0x73 (MMIO read via INDX), 0x01 (hotkey EVNT),
# stubs (0x33, 0x34, 0x38, 0x3F, 0x43, 0x45, 0x51, 0x62),
# static masks/constants (0x10, 0x32, 0x52, 0x60, 0x7A).
# Note: 0x12 (PFBA mailbox) is scanned below as a 256B buffer.
SAFE_GCMD_CANDIDATES: list[tuple[int, str]] = [
    (0x05, "ECMD(0xB8,0xA1) bit1 + OEM3&0x08"),
    (0x06, "ECMD(0xB8,0xA1) bit0 + OEM3&0x04"),
    (0x08, "GHPI()"),
    (0x09, "ECMD(0xB8,0xA1) bit4"),
    (0x0A, "ECMD(0xB8,0xA1) bit3 + OEM3&0x20"),
    (0x39, "TMSS.GTMP()"),
    (0x3B, "ECMD(0xB1,0x06,0x01,0x02) 3 bytes"),
    (0x3C, "GFX0.PDDS(0x0300)"),
    (0x3D, "ECMD(0xCA,0x01) kbd/backlight?"),
    (0x3E, "ECMD(0xB8,0xA2) bits 1..6"),
    (0x42, "\\BKST"),
    (0x63, "ECMD(0xC0,0x02/0x03) legacy sensor"),
    (0x64, "ECMD(0xC0,0x00) legacy sensor"),
    (0x6E, "ECMD(0xC0,0x01) legacy sensor"),
    (0x6F, "ECMD(0xC0,0x02) legacy sensor"),
    (0x70, "ECMD(0xC0,0x03/0x04) legacy sensor"),
    (0x71, "ECMD(0xC0,0x05/0x02) legacy sensor"),
    (0x77, "(BAEE>>1)|(BSCP<<8)|(BTCP<<16) FlexiCharger?"),
]

# Read-only 256B buffer commands (GetDCHU_Data_Buffer) verified in dsdt.dsl.
SAFE_BUFFER_CANDIDATES: list[tuple[int, str]] = [
    (0x0C, "CC30 PK0C live telemetry (256B)"),
    (0x12, "GCMD PFBA ACPI-SMM mailbox (256B)"),
]

# Remaining CC30 buffer commands (verify PK07/PK0D/PK0E/PK11 in dsdt.dsl if unsure).
# 0x04 requires a subcommand payload (e.g. 0x04/0x08 via SetDCHU_DataEx), so it is
# queried separately via SUBCMD_BUFFER_CANDIDATES.
CC30_BUFFER_CANDIDATES: list[tuple[int, str]] = [
    (0x07, "CC30 PK07 (256B)"),
    (0x0D, "CC30 PK0D (256B)"),
    (0x0E, "CC30 PK0E fan/cooling slots (256B)"),
    (0x11, "CC30 PK11 (256B)"),
]

# Buffer commands that take a subcommand payload via SetDCHU_DataEx: (cmd, payload, desc).
SUBCMD_BUFFER_CANDIDATES: list[tuple[int, bytes, str]] = [
    (0x04, b"\x08", "CC30 PK04/0x08 capability table (256B)"),
]

DEFAULT_DLL_SEARCH_PATHS = [
    Path("InsydeDCHU.dll"),
    Path(r"C:\Program Files\ControlCenter4\FnKey\CC40\InsydeDCHU.dll"),
    Path(r"C:\Program Files\ControlCenter4\FnKey\InsydeDCHU.dll"),
    Path(r"C:\Program Files (x86)\ControlCenter4\FnKey\CC40\InsydeDCHU.dll"),
    Path(r"C:\Windows\System32\InsydeDCHU.dll"),
]


class DchuBridge:
    def __init__(self, dll_path: Path) -> None:
        self.dll_path = dll_path
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(str(dll_path.resolve().parent))
        self.dll = ctypes.WinDLL(str(dll_path))

        # int GetDCHU_Data_Integer(int command, uint32_t* out_value)
        self.dll.GetDCHU_Data_Integer.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        self.dll.GetDCHU_Data_Integer.restype = ctypes.c_uint32

        # int GetDCHU_Data_Buffer(int command, uint8_t* out_buffer)
        self.dll.GetDCHU_Data_Buffer.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint8),
        ]
        self.dll.GetDCHU_Data_Buffer.restype = ctypes.c_uint32

        # int SetDCHU_DataEx(int command, uint8_t* in_buffer, int in_len, uint8_t* out_buffer)
        self.dll.SetDCHU_DataEx.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_int32,
            ctypes.POINTER(ctypes.c_uint8),
        ]
        self.dll.SetDCHU_DataEx.restype = ctypes.c_uint32

    def get_integer(self, cmd: int) -> tuple[int, int]:
        out_val = ctypes.c_uint32(0)
        ret = self.dll.GetDCHU_Data_Integer(cmd, ctypes.byref(out_val))
        return int(out_val.value), int(ret)

    def get_buffer(self, cmd: int) -> tuple[bytes, int]:
        # Allocate 512 bytes (not 256) to absorb InsydeDCHU.dll's off-by-one bug
        buf = (ctypes.c_uint8 * 512)()
        ret = self.dll.GetDCHU_Data_Buffer(cmd, buf)
        return bytes(buf[:256]), int(ret)

    def get_buffer_ex(self, cmd: int, payload: bytes) -> tuple[bytes, int]:
        in_len = len(payload)
        in_buf = (ctypes.c_uint8 * in_len).from_buffer_copy(payload)
        # Allocate 512 bytes to absorb the same off-by-one trailing write bug
        out_buf = (ctypes.c_uint8 * 512)()
        ret = self.dll.SetDCHU_DataEx(cmd, in_buf, in_len, out_buf)
        return bytes(out_buf[:256]), int(ret)


class Snapshot:
    def __init__(
        self,
        integers: dict[int, int],
        buffers: dict[str, bytes],
        timestamp: str,
    ) -> None:
        self.integers = integers
        self.buffers = buffers
        self.timestamp = timestamp


def find_dll(explicit_path: str | None) -> Path:
    if explicit_path:
        p = Path(explicit_path)
        if not p.is_file():
            sys.exit(f"[ERROR] DLL not found: {p}")
        return p
    for p in DEFAULT_DLL_SEARCH_PATHS:
        if p.is_file():
            return p
    sys.exit(
        "[ERROR] InsydeDCHU.dll not found automatically.\n"
        "Pass its path explicitly: python gcmd_diff_scanner.py --dll \"C:\\path\\to\\InsydeDCHU.dll\""
    )


def check_environment() -> None:
    if sys.platform != "win32":
        sys.exit("[ERROR] This script must be run on Windows.")
    bits = struct.calcsize("P") * 8
    if bits != 64:
        print(f"[WARN] Running {bits}-bit Python; InsydeDCHU.dll is typically 64-bit.")
    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        is_admin = False
    if not is_admin:
        print("[WARN] Not running as Administrator. DeviceIoControl calls may fail or return 0.")


def buf_key(cmd: int, payload: bytes | None = None) -> str:
    if payload is None:
        return f"0x{cmd:02X}"
    return f"0x{cmd:02X}/{payload.hex().upper()}"


def take_snapshot(
    bridge: DchuBridge,
    int_cmds: list[tuple[int, str]],
    buf_cmds: list[tuple[int, str]],
    subcmd_bufs: list[tuple[int, bytes, str]],
) -> Snapshot:
    ints: dict[int, int] = {}
    bufs: dict[str, bytes] = {}
    for cmd, _ in int_cmds:
        val, _ = bridge.get_integer(cmd)
        ints[cmd] = val
    for cmd, _ in buf_cmds:
        data, _ = bridge.get_buffer(cmd)
        bufs[buf_key(cmd)] = data
    for cmd, payload, _ in subcmd_bufs:
        data, _ = bridge.get_buffer_ex(cmd, payload)
        bufs[buf_key(cmd, payload)] = data
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    return Snapshot(ints, bufs, ts)


def collect_baseline(
    bridge: DchuBridge,
    int_cmds: list[tuple[int, str]],
    buf_cmds: list[tuple[int, str]],
    subcmd_bufs: list[tuple[int, bytes, str]],
    samples: int,
    interval: float,
) -> tuple[Snapshot, set[int], dict[str, set[int]]]:
    print(f"\n[*] Capturing baseline ({samples} samples, {interval:.1f}s interval). Do not touch UI...")
    snaps: list[Snapshot] = []
    for i in range(samples):
        snaps.append(take_snapshot(bridge, int_cmds, buf_cmds, subcmd_bufs))
        print(f"    sample {i + 1}/{samples} @ {snaps[-1].timestamp}")
        if i + 1 < samples:
            time.sleep(interval)

    noisy_ints: set[int] = set()
    for cmd, _ in int_cmds:
        vals = {s.integers[cmd] for s in snaps}
        if len(vals) > 1:
            noisy_ints.add(cmd)

    noisy_buf_offsets: dict[str, set[int]] = {}
    all_buf_keys = [buf_key(cmd) for cmd, _ in buf_cmds] + [
        buf_key(cmd, payload) for cmd, payload, _ in subcmd_bufs
    ]
    for key in all_buf_keys:
        noisy_offsets: set[int] = set()
        for off in range(256):
            vals = {s.buffers[key][off] for s in snaps}
            if len(vals) > 1:
                noisy_offsets.add(off)
        noisy_buf_offsets[key] = noisy_offsets

    print(f"[*] Baseline locked @ {snaps[-1].timestamp}.")
    if noisy_ints:
        noisy_str = ", ".join(f"0x{c:02X}" for c in sorted(noisy_ints))
        print(f"[*] Auto-masked noisy GCMD getters: {noisy_str}")
    else:
        print("[*] No noisy GCMD getters detected.")

    for key, offsets in noisy_buf_offsets.items():
        if offsets:
            off_str = ", ".join(f"0x{o:02X}" for o in sorted(offsets))
            print(f"[*] Auto-masked noisy bytes in Buffer {key}: {off_str}")

    return snaps[-1], noisy_ints, noisy_buf_offsets


def format_bit_changes(old_val: int, new_val: int) -> str:
    set_bits = [b for b in range(32) if ((new_val >> b) & 1) and not ((old_val >> b) & 1)]
    clr_bits = [b for b in range(32) if ((old_val >> b) & 1) and not ((new_val >> b) & 1)]
    parts = []
    if set_bits:
        parts.append("+" + ",".join(f"b{b}" for b in set_bits))
    if clr_bits:
        parts.append("-" + ",".join(f"b{b}" for b in clr_bits))
    return " ".join(parts)


def compute_diff_lines(
    base: Snapshot,
    curr: Snapshot,
    int_cmds: list[tuple[int, str]],
    buf_cmds: list[tuple[int, str]],
    subcmd_bufs: list[tuple[int, bytes, str]],
    noisy_ints: set[int],
    noisy_buf_offsets: dict[str, set[int]],
    show_noisy: bool,
) -> list[str]:
    lines: list[str] = []
    desc_map = dict(int_cmds)

    for cmd, _ in int_cmds:
        old_v = base.integers[cmd]
        new_v = curr.integers[cmd]
        if old_v == new_v:
            continue
        is_noisy = cmd in noisy_ints
        if is_noisy and not show_noisy:
            continue
        xor_v = old_v ^ new_v
        tag = "[NOISY]" if is_noisy else "[CHANGED]"
        bits_str = format_bit_changes(old_v, new_v)
        lines.append(
            f"  {tag:9s} GCMD 0x{cmd:02X}: 0x{old_v:08X} -> 0x{new_v:08X} "
            f"(xor=0x{xor_v:08X} {bits_str})  # {desc_map[cmd]}"
        )

    buf_entries: list[tuple[str, str]] = [
        (buf_key(cmd), desc) for cmd, desc in buf_cmds
    ] + [
        (buf_key(cmd, payload), desc) for cmd, payload, desc in subcmd_bufs
    ]

    for key, desc in buf_entries:
        old_b = base.buffers[key]
        new_b = curr.buffers[key]
        noisy_offs = noisy_buf_offsets.get(key, set())
        for off in range(256):
            if old_b[off] == new_b[off]:
                continue
            is_noisy = off in noisy_offs
            if is_noisy and not show_noisy:
                continue
            tag = "[NOISY]" if is_noisy else "[CHANGED]"
            xor_b = old_b[off] ^ new_b[off]
            lines.append(
                f"  {tag:9s} BUF  {key}[0x{off:02X}]: "
                f"0x{old_b[off]:02X} -> 0x{new_b[off]:02X} (xor=0x{xor_b:02X})  # {desc}"
            )

    return lines


def print_full_state(
    snap: Snapshot,
    int_cmds: list[tuple[int, str]],
    buf_cmds: list[tuple[int, str]],
    subcmd_bufs: list[tuple[int, bytes, str]],
    noisy_ints: set[int],
    noisy_buf_offsets: dict[str, set[int]],
) -> None:
    print(f"\n--- Current GCMD State @ {snap.timestamp} ---")
    for cmd, desc in int_cmds:
        val = snap.integers[cmd]
        flag = " [NOISY]" if cmd in noisy_ints else ""
        print(f"  0x{cmd:02X}: 0x{val:08X} ({val:10d}){flag:8s}  # {desc}")

    buf_entries: list[tuple[str, str]] = [
        (buf_key(cmd), desc) for cmd, desc in buf_cmds
    ] + [
        (buf_key(cmd, payload), desc) for cmd, payload, desc in subcmd_bufs
    ]
    if buf_entries:
        print(f"\n--- Current Buffer State @ {snap.timestamp} ---")
        for key, desc in buf_entries:
            data = snap.buffers[key]
            nonzero = sum(1 for b in data if b != 0)
            head = " ".join(f"{b:02X}" for b in data[:8])
            noisy_cnt = len(noisy_buf_offsets.get(key, set()))
            noisy_note = f" [noisy={noisy_cnt}]" if noisy_cnt else ""
            print(f"  {key:8s}: nz={nonzero:3d}/256 head=[{head}]{noisy_note}  # {desc}")


def append_log(log_path: Path, header: str, lines: list[str]) -> None:
    with log_path.open("a", encoding="utf-8") as f:
        f.write(header + "\n")
        if lines:
            for line in lines:
                f.write(line + "\n")
        else:
            f.write("  (no changes)\n")
        f.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Interactive InsydeDCHU.dll getter diff scanner for Gigabyte G6 MF"
    )
    parser.add_argument("--dll", help="Path to InsydeDCHU.dll")
    parser.add_argument(
        "--samples",
        type=int,
        default=5,
        help="Number of baseline samples for noise detection (default: 5)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Seconds between baseline samples (default: 2.0)",
    )
    parser.add_argument(
        "--skip-cc30",
        action="store_true",
        help="Skip unverified CC30 buffer commands (0x07, 0x0D, 0x0E, 0x11)",
    )
    parser.add_argument(
        "--skip-buffers",
        action="store_true",
        help="Scan only integer GCMD getters (disable all buffer commands)",
    )
    parser.add_argument(
        "--log",
        default="getter_diff_log.txt",
        help="Output log file for diffs (default: getter_diff_log.txt)",
    )
    args = parser.parse_args()

    check_environment()
    dll_path = find_dll(args.dll)
    print(f"[*] Loading DLL: {dll_path}")
    bridge = DchuBridge(dll_path)

    int_cmds = SAFE_GCMD_CANDIDATES
    if args.skip_buffers:
        buf_cmds: list[tuple[int, str]] = []
        subcmd_bufs: list[tuple[int, bytes, str]] = []
    else:
        buf_cmds = list(SAFE_BUFFER_CANDIDATES)
        if not args.skip_cc30:
            buf_cmds.extend(CC30_BUFFER_CANDIDATES)
        subcmd_bufs = list(SUBCMD_BUFFER_CANDIDATES)

    log_path = Path(args.log)

    baseline, noisy_ints, noisy_buf_offsets = collect_baseline(
        bridge, int_cmds, buf_cmds, subcmd_bufs, args.samples, args.interval
    )
    show_noisy = False

    print(
        "\nCommands:\n"
        "  [Enter] or <label>  - Take snapshot & show diff against baseline (logs if label given)\n"
        "  u                   - Lock current snapshot as new baseline (no re-sampling)\n"
        "  b                   - Re-run full baseline + noise detection\n"
        "  s                   - Show all current GCMD & buffer values\n"
        "  n                   - Toggle showing noisy commands in diff\n"
        "  q                   - Quit\n"
    )

    last_snap = baseline
    while True:
        try:
            raw = input("dchu-diff> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[*] Exiting.")
            break

        cmd_lower = raw.lower()
        if cmd_lower == "q":
            break
        if cmd_lower == "s":
            last_snap = take_snapshot(bridge, int_cmds, buf_cmds, subcmd_bufs)
            print_full_state(
                last_snap, int_cmds, buf_cmds, subcmd_bufs, noisy_ints, noisy_buf_offsets
            )
            continue
        if cmd_lower == "n":
            show_noisy = not show_noisy
            print(f"[*] Show noisy entries: {'ON' if show_noisy else 'OFF'}")
            continue
        if cmd_lower == "b":
            baseline, noisy_ints, noisy_buf_offsets = collect_baseline(
                bridge, int_cmds, buf_cmds, subcmd_bufs, args.samples, args.interval
            )
            last_snap = baseline
            continue
        if cmd_lower == "u":
            baseline = take_snapshot(bridge, int_cmds, buf_cmds, subcmd_bufs)
            last_snap = baseline
            print(f"[*] Baseline updated @ {baseline.timestamp}.")
            continue

        label = raw if raw else "unlabeled"
        last_snap = take_snapshot(bridge, int_cmds, buf_cmds, subcmd_bufs)
        diff_lines = compute_diff_lines(
            baseline,
            last_snap,
            int_cmds,
            buf_cmds,
            subcmd_bufs,
            noisy_ints,
            noisy_buf_offsets,
            show_noisy,
        )

        header = f"=== Diff [{label}] ({baseline.timestamp} -> {last_snap.timestamp}) ==="
        print("\n" + header)
        if diff_lines:
            for line in diff_lines:
                print(line)
        else:
            print("  (no changes detected)")

        if raw:
            append_log(log_path, header, diff_lines)
            print(f"[*] Saved to {log_path}")

        print("[*] Tip: type 'u' to lock this state as the new baseline before the next test.\n")


if __name__ == "__main__":
    main()
