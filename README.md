# Gigabyte G6 MF Control Center - Reverse Engineering & Linux Driver Specification

Byte-level hardware protocol specification for the **Gigabyte G6 MF** laptop (Clevo OEM platform, ACPI device `CLV0001`, 2 physical fans, `kb_type = 0x06`), derived from Windows Control Center 4.0 reverse engineering, ACPI DSDT/SSDT analysis, and live Linux kernel module verification.

**Core finding:** Live Control Center operations on the Gigabyte G6 MF do **not** use `DCHUService.exe` or legacy WMI (`\_SB.WMI.WMBB`). Instead, `CC40.exe` and `FnKey.exe` call `InsydeDCHU.dll`, a thin `DeviceIoControl` wrapper over `AcpiBridge.sys` that evaluates `\_SB.DCHU._DSM` (ACPI `_HID = "CLV0001"`, UUID `93f224e4-fbdc-4bbf-add6-db71bdc0afad`). `ReadAppSettings` / `WriteAppSettings` access a separate Windows-only 4096-byte UI cache (IOCTL `0x32240C`) without touching ACPI or the EC.

---

## Execution Architecture

```text
Active hardware path (Windows -> ACPI/EC):
  CC40.exe / FnKey.exe
      -> InsydeDCHU.dll (SetDCHU_Data, SetDCHU_DataEx,
                         GetDCHU_Data_Buffer, GetDCHU_Data_Integer)
      -> DeviceIoControl(IOCTL 0x322400) -> AcpiBridge.sys
      -> \\.\ACPI#CLV0001#1#{86994c74-ad43-4812-b7e7-0c420b5c5fd7}
      -> \_SB.DCHU._DSM(UUID=93f224e4-fbdc-4bbf-add6-db71bdc0afad,
                        rev=0, func=cmd, arg3=Package{Buffer(256)})
      -> Acquire(^^PC00.LPCB.EC.PATM, 100 ms)
      -> CPKG / OCWR / CC30 / GCMD / SCMD -> Embedded Controller

Windows-only UI cache (never touches ACPI or EC):
  CC40.exe / FnKey.exe
      -> InsydeDCHU.dll (ReadAppSettings, WriteAppSettings)
      -> DeviceIoControl(IOCTL 0x32240C) -> AcpiBridge.sys
      -> flat 4096-byte store (16 pages x 256 bytes)

Inactive legacy path on G6 MF:
  DCHUService.exe (idle during UI and wake operations)
      -> Talk2Wmi.cs -> \_SB.WMI.WMBB
```

Native Linux execution replaces `InsydeDCHU.dll` and `AcpiBridge.sys` directly with `acpi_evaluate_dsm()` on ACPI device `CLV0001`, supplemented by direct ACPI/EC RAM reads for getters not exposed via `GCMD`/`CC30` (`\_SB.PC00.LPCB.EC.CPCM` and `\_SB.PC00.LPCB.EC.GFOF`). See [docs/linux_driver_guide.md](docs/linux_driver_guide.md) for the complete driver blueprint.

---

## Documentation Index

### Driver Implementation & Quick Reference

| Document | Contents |
| :--- | :--- |
| [docs/linux_driver_guide.md](docs/linux_driver_guide.md) | Linux driver blueprint: `CLV0001` binding, `_DSM` C helper, full setter/getter matrix, subsystem mapping, suspend/resume strategy, safety invariants, and quirks |
| [docs/command_reference.md](docs/command_reference.md) | Consolidated lookup for `_DSM` commands, direct ACPI/EC RAM getters, and Windows `AppSettings` offsets |
| [docs/open_questions.md](docs/open_questions.md) | Remaining unresolved items formatted as concrete verification tests |

### Subsystem Specifications

| Subsystem | Document | Hardware Interface Summary |
| :--- | :--- | :--- |
| Power Profiles | [docs/subsystems/power_profiles.md](docs/subsystems/power_profiles.md) | Setter `0x79/0x19` (EC + SMM + Intel DTT + NVIDIA `NPCF`); Getters `EC.CPCM`, `ECMD 0xD8`, `IETM.ODVP[0]` |
| Fan Control | [docs/subsystems/fan.md](docs/subsystems/fan.md) | Setters `0x79/0x01`, `0x79/0x0E`, `0x0E` (Q12.4 curves); Getters `0x0D` (`0x0E`, `0x12..0x1D`), `EC.GFOF` (`0xE7`) |
| Telemetry | [docs/subsystems/telemetry.md](docs/subsystems/telemetry.md) | Getter `0x0C`: fan RPM/PWM, CPU/GPU/board temps, battery mV/mA, dGPU power state |
| Keyboard LEDs | [docs/subsystems/leds.md](docs/subsystems/leds.md) | Setters `0x67` (brightness, power/commit, 7-bit GRB), `0x79/0x18` (sleep timer), `0x79/0x1E` (boot override); no runtime getters |
| Battery (FlexiCharger) | [docs/subsystems/battery.md](docs/subsystems/battery.md) | Setter `0x04/0x1F` (arbitrary start/stop %); Getter `GCMD 0x77` |
| Camera | [docs/subsystems/camera.md](docs/subsystems/camera.md) | Setter `0x22` (USB power disconnect); Getter `GCMD 0x06` |

### Reverse-Engineering Trail

| Stage | Document | Key Proven Artifacts |
| :--- | :--- | :--- |
| 1. Initial Recon | [docs/01_initial_recon.md](docs/01_initial_recon.md) | OEM `.cab` unpacking, `DCHUService.exe` idle proof (`Procmon`), `CLV0001` GUID, `KBLED.dll` & WMI evaluation |
| 2. Hardware Profile | [docs/02_hardware_profile.md](docs/02_hardware_profile.md) | Capability table (`0x04/0x08` / Page `0x07`) and `0x0D` (`PK0D`) factory defaults & topology |
| 3. DLL Disassembly | [docs/03_insyde_dchu_ida.md](docs/03_insyde_dchu_ida.md) | IDA Pro decompilation of all 6 exports, IOCTLs `0x322400`/`0x32240C`, `_DSM` UUID, OEM off-by-one bug |
| 4. ACPI Analysis | [docs/04_acpi_dsdt_analysis.md](docs/04_acpi_dsdt_analysis.md) | `\_SB.DCHU` (`_STA = 0x0F`), `PATM` mutex, dispatch tables, `Arg3` `Package{Buffer(256)}` proof, Linux kernel tests |
| 5. Getter Discovery | [docs/05_hardware_getters_discovery.md](docs/05_hardware_getters_discovery.md) | `GCMD`/`CC30` diff scans (`0x06`, `0x77`, `0x0D`), ACPI/EC getters (`EC.CPCM`, `EC.GFOF`), LED negative proof, noisy `GCMD` audit |

---

## Shared Conventions & Notation

All documents in `docs/` follow these conventions without repeating them per file.

- **Target platform:** Gigabyte G6 MF (Clevo OEM, `_HID = "CLV0001"`, 2 physical fans, `kb_type = 0x06`).
- **Byte sequence diagrams** (left-to-right, offset `0x00` to `len - 1`):
  - `[name:N]` - variable field `name` occupying `N` bytes.
  - `[name-0xVV:N]` - fixed constant value `0xVV` occupying `N` bytes.
  - `[func(arg):N]` - computed value returned by helper `func(arg)` occupying `N` bytes.
- **General endianness rules:**
  - 4-byte `SetDCHU_Data` commands with subcommand (`0x67`, `0x79`): little-endian `uint32` layout where `byte[3]` is the subcommand and `byte[0..2]` hold payload data.
  - 4-byte `SetDCHU_Data` commands without subcommand (`0x22`): little-endian `uint32` layout where `byte[0]` is the value and `byte[1..3]` are `0x00`.
  - `SetDCHU_DataEx` (`0x04`): subcommand is placed at `byte[0]` (`in_buffer[0]`).
  - Multi-byte fields are marked explicitly as `uint16_be`, `uint16_le`, or `int16_le`.
- **Verified `InsydeDCHU.dll` native exports** (6-export build loaded by `CC40.exe` and `FnKey.exe`):

```c
int GetDCHU_Data_Integer(int command, int32_t *out_value);
int GetDCHU_Data_Buffer(int command, uint8_t *out_buffer);
int SetDCHU_Data(int command, const uint8_t *in_buffer, int in_length);
int SetDCHU_DataEx(int command, const uint8_t *in_buffer, int in_length, uint8_t *out_buffer);
int ReadAppSettings(int page, int offset, int length, uint8_t *out_buffer);
int WriteAppSettings(int page, int offset, int length, const uint8_t *in_buffer);
```

---

## Proof-of-Concept Tools (`pocs/`)

### Linux Kernel PoC Modules

| Path | Purpose | Usage |
| :--- | :--- | :--- |
| `pocs/dchu_power_profile/` | Out-of-tree kernel module (`dchu_profile_poc.c`) cycling all 4 power profiles via `\_SB.DCHU._DSM` (`0x79/0x19`) and verifying `EC.CPCM`, `ECMD 0xD8`, `IETM.ODVP[0]`, and `0x0D[0x0E]`. | `make && sudo insmod dchu_profile_poc.ko` (see folder `README.md`). |
| `pocs/dchu_fan/` | Out-of-tree kernel module (`dchu_fan_poc.c`) exercising `0x79/0x01`, `0x79/0x0E` (`0%`/`10%`/`50%`), and `0x0E` custom curves while verifying `0x0D`, `\_SB.PC00.LPCB.EC.GFOF`, and `ec_read(0xE7)`. | `make && sudo insmod dchu_fan_poc.ko` (see folder `README.md`). |

### Windows Capture & Probing Scripts

| Script | Purpose | Usage Notes |
| :--- | :--- | :--- |
| `pocs/hook.py` | Multi-process Frida injector attaching to `CC40.exe`, `DCHUService.exe`, and `FnKey.exe`. | Run on Windows as Administrator with `frida` installed. Loads `hook.js` by default (edit `JS_SCRIPT_PATH` for `hook_telemetry.js`). |
| `pocs/hook.js` | Frida hook logging all `DCHU` and `App` exports of `InsydeDCHU.dll` with hex dumps. | Set `SKIP_LOGGING_0X0C = true` to silence 1 Hz `0x0C` polling while capturing UI actions. |
| `pocs/hook_telemetry.js` | Dedicated Frida decoder for `GetDCHU_Data_Buffer(0x0C)` printing RPM, PWM, temps, battery mV/mA/W, dGPU state, and live diffs. | Point `JS_SCRIPT_PATH` in `pocs/hook.py` to `hook_telemetry.js` while the monitoring view in `CC40.exe` is open. |
| `pocs/gcmd_diff_scanner.py` | Interactive read-only scanner for safe `\_SB_.DCHU.GCMD` candidates plus `0x0C`, `0x12`, `0x04/0x08`, and `CC30` buffers with baseline noise masking and bit diffs. | Run on 64-bit Windows as Administrator (`python pocs/gcmd_diff_scanner.py --dll <path>`). Over-allocates a 512-byte output buffer to absorb the DLL off-by-one bug. |
| `pocs/dchu_mvp.py` | Minimal `ctypes` wrapper around all 6 exports of `InsydeDCHU.dll` for direct manual command testing. | Place `InsydeDCHU.dll` next to the script and run as Administrator. |

> Note: standalone throwaway utilities used during intermediate investigation (such as a nibble-masked diff script for noisy `GCMD` values and raw wake-from-sleep text logs) are not bundled in `pocs/`.

---

## Inspiration & Credits

This research builds on insights from open-source Clevo Linux projects:
- https://github.com/wessel-novacustom/clevo-keyboard
- https://github.com/agramian/clevo-fan-control
- https://github.com/hajilok/clevo-axioo-dual-fan-linux

**Disclosure:** Gemini Neon assisted with analyzing captured dumps as well as structuring and editing these reports. All reports, dumps, and documented hardware behaviors underwent direct testing and visual verification on the target machine.
