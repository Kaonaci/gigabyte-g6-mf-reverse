# Protocol & Interface Reference

Consolidated index of all verified `_DSM` commands, direct ACPI/EC RAM interfaces, and Windows `AppSettings` offsets on the Gigabyte G6 MF. Sorted ascending by command/offset.

> For Linux driver usage, `_DSM` commands are invoked via `acpi_evaluate_dsm()` on `CLV0001` (see [linux_driver_guide.md](linux_driver_guide.md)); the `InsydeDCHU.dll` export names below reflect the Windows transport groupings.

## 1. `_DSM` Integer Getters (`GCMD` / `GetDCHU_Data_Integer`)

| Cmd | Role | Status on G6 MF | Reference |
| :--- | :--- | :--- | :--- |
| `0x06` | Camera power state (`0`=OFF, `1`=ON, `2`=locked) | **Active getter** (unused by `CC40.exe`) | [camera.md](subsystems/camera.md) |
| `0x10` | Legacy capability mask | Superseded by `0x04/0x08` | [02_hardware_profile.md](02_hardware_profile.md) |
| `0x3B` | Free-running EC tick counters (`byte[0..1]` ~10.4/s, `byte[2]` ~2/s) | Not telemetry / not a getter | [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md) |
| `0x3D` | `ECMD(0xCA, 0x01)` keyboard controller ID | Static across LED changes | [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md) |
| `0x60` | Legacy capability mask | Superseded by `0x04/0x08` | [02_hardware_profile.md](02_hardware_profile.md) |
| `0x63` | Legacy telemetry `[Temp1:8][Temp2:8][PWM:8]` | Superseded by `0x0C` | [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md) |
| `0x64` | Legacy telemetry `[TempA:8][TempB:8][CPU_PWM:8]` | Superseded by `0x0C` | [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md) |
| `0x6E` | Legacy `ECMD(0xC0, 0x01)` (observed constant `0x00002A00`) | Meaning open | [open_questions.md](open_questions.md) |
| `0x6F` | Legacy telemetry `[Temp:8][Temp:8][GPU_PWM:8]` | Superseded by `0x0C` | [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md) |
| `0x70` | Legacy telemetry `[Fan2_Period:16][Fan1_Period:16]` | Superseded by `0x0C` | [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md) |
| `0x77` | Battery FlexiCharger `[enabled:8][start:8][stop:8]` | **Active getter** (unused by `CC40.exe`) | [battery.md](subsystems/battery.md) |
| `0x7A` | Legacy capability mask | Superseded by `0x04/0x08` | [02_hardware_profile.md](02_hardware_profile.md) |

## 2. `_DSM` Buffer Getters (`CC30` / `GetDCHU_Data_Buffer`)

| Cmd | Return | Contents | Reference |
| :--- | :---: | :--- | :--- |
| `0x0C` | `12` | Live telemetry (`256B`, active `0x00..0x19`): fan RPM/PWM, CPU/GPU/board temps, battery mV/mA, dGPU state | [telemetry.md](subsystems/telemetry.md) |
| `0x0D` | `13` | `PK0D` (`256B`): factory RGB defaults (`0x02..0x0A`), fan count (`0x0C`), one-hot active mode bitmask (`0x0E`), `kb_type` (`0x0F`), active/default curves (`0x10..0x27`), `KPCR` (`0x2B`) | [02_hardware_profile.md](02_hardware_profile.md), [fan.md](subsystems/fan.md) |

## 3. `_DSM` Setters (`SCMD` & `CC30` / `SetDCHU_Data`)

For `0x67` and `0x79`, the subcommand is at `in_buffer[3]`. Commands `0x0E` and `0x22` take no subcommand.

```text
SetDCHU_Data
├── 0x0E (ret=20)  - custom CPU/GPU fan curves (256-byte buffer; Q12.4 BE slopes)
├── 0x22 (ret=34)  - camera power toggle (4-byte buffer: [enabled, 0, 0, 0])
├── 0x67 (ret=103) - keyboard backlight
│   ├── 0xE0       - backlight power / commit (01 B0 07 ON, 07 00 00 OFF)
│   ├── 0xF0       - RGB zone 0 (7-bit GRB)
│   ├── 0xF1       - RGB zone 1 (7-bit GRB)
│   ├── 0xF2       - RGB zone 2 (7-bit GRB)
│   └── 0xF4       - brightness level (0x00, 0x2F, 0x5F, 0x8F, 0xBF)
└── 0x79 (ret=121) - fan / power / keyboard controls
    ├── 0x01       - fan mode (0x00 Auto, 0x01 Max, 0x06 Custom; 0x08 AUX_BOOST idle no-op)
    ├── 0x0E       - automatic fan duty (0x00..0xFF -> EC RAM 0xE7 GFOF)
    ├── 0x18       - keyboard idle sleep timer (0xFF + uint16_le sec, or 0x00 disable)
    ├── 0x19       - power profile (0x00 Quiet, 0x01 Power Saving, 0x02 Performance, 0x03 Entertainment)
    ├── 0x1E       - keyboard boot animation override (0x00 / 0x01)
    └── 0x22       - auxiliary fan trigger (tested: ret=121, effective idle no-op)
```

- `0x0E`, `0x79/0x01`, `0x79/0x0E`, `0x79/0x22`: [subsystems/fan.md](subsystems/fan.md)
- `0x22`: [subsystems/camera.md](subsystems/camera.md)
- `0x67/*`, `0x79/0x18`, `0x79/0x1E`: [subsystems/leds.md](subsystems/leds.md)
- `0x79/0x19`: [subsystems/power_profiles.md](subsystems/power_profiles.md)

## 4. `_DSM` Extended Commands (`CC30` `PK04` / `SetDCHU_DataEx`)

Subcommand is placed at `in_buffer[0]`. Windows callers passing `SetDCHU_DataEx` must match `in_length` to `in_buffer` and over-allocate `out_buffer` (>256 bytes) to absorb the DLL's off-by-one trailing write bug ([03_insyde_dchu_ida.md](03_insyde_dchu_ida.md)).

```text
SetDCHU_DataEx (cmd = 0x04, ret = 4)
├── 0x08 - hardware capability table (256-byte output)           -> 02_hardware_profile.md
├── 0x0C - raw display EDID (handled by DRM/KMS on Linux)        -> out of scope
├── 0x1F - battery FlexiCharger thresholds [0x1F, en, start, stop] -> subsystems/battery.md
└── 0x3F - keyboard backlight effect mode (tested: unsupported)  -> subsystems/leds.md
```

## 5. Direct ACPI & EC RAM Interfaces (Outside `_DSM`)

Verified via static `dsdt.dsl` analysis and live Linux kernel modules (`pocs/dchu_power_profile/`, `pocs/dchu_fan/`):

| Interface | Access Method (Linux) | Values / Meaning | Reference |
| :--- | :--- | :--- | :--- |
| `\_SB.PC00.LPCB.EC.CPCM` | `acpi_evaluate_integer()` | Active power profile (`0`=Quiet, `1`=Power Saving, `2`=Performance, `3`=Entertainment) | [power_profiles.md](subsystems/power_profiles.md) |
| `\_SB.PC00.LPCB.EC.GFOF` / EC `0xE7` | `acpi_evaluate_integer()` or `ec_read(0xE7)` | Active `Automatic` fan duty (`0x00..0xFF`, preserved across `Max`/`Custom`) | [fan.md](subsystems/fan.md) |
| `\_SB.IETM.ODVP[0]` | `acpi_evaluate_object()` (Package[0]) | Intel DTT profile mirror (`~profile & 0x03`: `3`=Quiet .. `0`=Entertainment) | [power_profiles.md](subsystems/power_profiles.md) |
| `\_SB.PC00.LPCB.EC.ECMD` `0xD8` | `ECMD([0x02, 0x80, 0xD8, 0..])` `byte[2]` | EC-internal profile register (`0x02`, `0x03`, `0x01`, `0x00`; beware `PATM` locking) | [power_profiles.md](subsystems/power_profiles.md) |
| `\_SB.PC00.LPCB.EC.ECMD` `0xD7` | `ECMD([0x02, 0x80, 0xD7, 0..])` `byte[2]` | Underlying backing of `0x0D[0x0E]` one-hot mode bitmask (prefer `0x0D`) | [fan.md](subsystems/fan.md) |

## 6. Windows-Only `AppSettings` Store (IOCTL `0x32240C`)

Flat 4096-byte UI cache (`16 pages x 256 bytes`, excluded from Linux drivers). Documented here for interpreting Windows Frida captures:

```text
AppSettings (ReadAppSettings / WriteAppSettings)
├── Page 0x01
│   ├── 0x01 (1B) - active power profile (0x00..0x03)
│   ├── 0x06 (1B) - webcam power state (0x00 / 0x01)
│   ├── 0x10 (1B) - requested/target power profile (Write: FnKey.exe)
│   ├── 0x1C (1B) - panel refresh-rate checkbox state (0x00 / 0x01)
│   ├── 0x23 (1B) - power-profile transition/busy flag (0x00 / 0x01)
│   └── 0x2E (1B) - selected battery charge preset in UI (0x00..0x02)
├── Page 0x02
│   ├── 0x07 (1B) - keyboard boot animation override (0x00 / 0x01)
│   ├── 0x20 (1B) - selected LED effect mode (default 0x08)
│   ├── 0x23 (1B) - active brightness level (0x01..0x04; not written on 0)
│   ├── 0x24 (1B) - keyboard sleep timer enabled (0x00 / 0x01)
│   ├── 0x25 (3B) - keyboard sleep timer [H, M, S]
│   ├── 0x50 (1B) - keyboard backlight power state (0x00 / 0x01)
│   └── 0x51 (3B) - selected static 8-bit RGB color [R, G, B]
├── Page 0x04
│   ├── 0x00 (256B) - full fan settings block (header + 3x18B curve records at 16, 34, 52)
│   ├── 0x05 (1B)   - active fan mode (reset to 0x00 by FnKey.exe on profile switch)
│   ├── 0x07 (1B)   - automatic fan percentage (0..100)
│   └── 0x09 (1B)   - auxiliary fan mode toggle flag (0x00 / 0x01)
└── Page 0x07
    └── 0x00 (256B) - cached capability buffer from SetDCHU_DataEx(0x04, [0x08])
```

> Coverage boundary: this reference covers commands exercised or analyzed for the Gigabyte G6 MF; the full DSDT `_DSM` dispatch tables (`35 GCMD`, `39 SCMD`) are listed in [04_acpi_dsdt_analysis.md](04_acpi_dsdt_analysis.md).
