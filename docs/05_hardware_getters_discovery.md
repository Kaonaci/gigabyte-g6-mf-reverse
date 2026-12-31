# 05. Hardware Getters Discovery (`GCMD`, `CC30`, ACPI & EC)

> Investigation of firmware-maintained hardware getters unused by `CC40.exe`, combining interactive Windows `GCMD`/`CC30` diff scanning (`pocs/gcmd_diff_scanner.py`), nibble-masked noise filtering, static `dsdt.dsl` audits, and live Linux kernel verification.

## 1. Consolidated Getter Map

| Subsystem | Setter | Hardware Getter | Layer | Verification |
| :--- | :--- | :--- | :--- | :--- |
| Camera Power | `0x22` | `GCMD 0x06` (`ECMD(0xB8, 0xA1)` bit 0) | `_DSM` Integer | Windows diff + DSDT |
| Battery FlexiCharger | `0x04/0x1F` | `GCMD 0x77` (`BAEE/BSCP/BTCP`) | `_DSM` Integer | Windows diff + DSDT |
| Fan / Thermal Mode | `0x79/0x01` | `CC30 0x0D[0x0E]` (`ECMD 0xD7`, strictly one-hot) | `_DSM` Buffer | Windows 5 s poll + DSDT + Linux `.ko` |
| Custom Fan Curves (`P1`/`P2`) | `0x0E` | `CC30 0x0D[0x12..0x15]`, `0x1A..0x1D` (`F1T2..F2D3`) | `_DSM` Buffer | Windows 5 s poll + DSDT + Linux `.ko` |
| `Automatic` Fan Duty Slider | `0x79/0x0E` | `\_SB.PC00.LPCB.EC.GFOF` / `ec_read(0xE7)` | Direct ACPI / EC RAM | DSDT + Linux `.ko` |
| Power Profile (all 4 modes) | `0x79/0x19` | `\_SB.PC00.LPCB.EC.CPCM` (`0..3`), `ECMD 0xD8`, `IETM.ODVP[0]` | Direct ACPI / EC | DSDT + Linux `.ko` |
| Keyboard Backlight (all settings) | `0x67`, `0x79/0x18`, `0x79/0x1E` | **None** | - | Confirmed absent (scan + DSDT `0x80` audit) |

## 2. `_DSM` Integer Getters (`GCMD`)

### `GCMD 0x06` - Camera Power State

Reads `ECMD(0xB8, 0xA1)` bit 0 (gated by `OEM3 & 0x04` and `PDO2 & 0x80`). Returns `0x00` (OFF), `0x01` (ON), or `0x02` (unsupported/locked) in `byte[0]`.

```text
# Toggle camera OFF -> ON -> OFF
[CHANGED] GCMD 0x06: 0x00000000 -> 0x00000001 (xor=0x00000001 +b0)
[CHANGED] GCMD 0x06: 0x00000001 -> 0x00000000 (xor=0x00000001 -b0)
```

> Windows caveat: `GetDCHU_Data_Integer` returns `0` on `DeviceIoControl` error, colliding with valid state `0x00` (OFF). On Linux, check `obj->type == ACPI_TYPE_INTEGER`.

### `GCMD 0x77` - Battery FlexiCharger Thresholds

Returns `(BAEE >> 1) | (BSCP << 8) | (BTCP << 16)` as little-endian `uint32`: `[enabled:1] [start_pct:1] [stop_pct:1] [0x00:1]`.

```text
# Enabled (97%/100%) -> Disabled (95%/100%)
[CHANGED] GCMD 0x77: 0x00646101 -> 0x00645F00 (xor=0x00003E01 +b9,b10,b11,b12 -b0,b13)

# Enabled (97%/100%) -> Enabled (70%/80%)
[CHANGED] GCMD 0x77: 0x00646101 -> 0x00504601 (xor=0x00342700 +b9,b10,b20 -b8,b13,b18,b21)
```

## 3. `_DSM` Buffer Getter (`CC30 0x0D` / `PK0D`)

`Method (PK0D)` (`dsdt.dsl:102538`) populates a 256-byte status buffer (full field map in [02_hardware_profile.md](02_hardware_profile.md)):
- **`0x0D[0x0E]`:** Reads `ECMD([0x02, 0x80, 0xD7, 0x00..])` `byte[2]` - a **strictly one-hot** bitmask (`0x02` Automatic, `0x04` Custom, `0x08` Performance, `0x10` Maximum, `0x40` `AUX_BOOST`, `0x80` Quiet). Fan overrides overwrite the power profile bit (`0x08 -> 0x10`, not `0x18`), and `Entertainment`/`Power Saving` share `0x02`.
- **`0x0D[0x12..0x15]` & `0x1A..0x1D`:** Read EC RAM `F1T2..F1D3` (CPU `P1`/`P2`) and `F2T2..F2D3` (GPU `P1`/`P2`), the exact fields written by `Method (PK0E)` (`cmd 0x0E`).
- **`0x0D[0x2B]`:** Maps to 1-bit EC RAM field `EC.KPCR` (offset `0xE9`, constant `0x01`). Tail bytes `0x40..0xFF` remained `0x00` throughout all tests.

## 3. Direct ACPI & EC RAM Getters Outside `GCMD`/`CC30`

Static `dsdt.dsl` inspection of `\_SB_.DCHU.SCMD` uncovered two getters missed by the `GCMD`/`CC30` scan, both confirmed live on Linux:
- **Power profile (`0x79/0x19`):** `Case (0x19)` writes `\_SB.PC00.LPCB.EC.CPCM` (`0..3`), `ECMD 0xD8` (`0x02, 0x03, 0x01, 0x00`), and `ODV0` (`\_SB.IETM.ODVP[0]`, `3..0`), uniquely distinguishing all 4 profiles (see [subsystems/power_profiles.md](subsystems/power_profiles.md)).
- **`Automatic` fan duty slider (`0x79/0x0E`):** `Case (0x0E)` writes directly to 8-bit EC RAM offset `0xE7` (`\_SB.PC00.LPCB.EC.GFOF`, `dsdt.dsl:99752`), readable via ACPI or `ec_read(0xE7)` (see [subsystems/fan.md](subsystems/fan.md)).

## 4. Negative Results & Keyboard Backlight Proof

Across all scanned `GCMD` integers (`0x05, 0x08, 0x09, 0x0A, 0x39, 0x3C, 0x3D, 0x3E, 0x42, 0x71`) and buffer commands (`GCMD 0x12`, `CC30 0x04/0x08, 0x07, 0x0E, 0x11`), **keyboard backlight** controls (brightness, RGB color, power, sleep timer, boot override) produced zero diffs.

Static audit of `dsdt.dsl` confirmed this absence definitively:
- Setters `cmd 0x67` (`ECMD 0xCA` / `0xC4`), `0x79/0x18` (`ECMD 0xD4`), and `0x79/0x1E` (`ECMD 0xB8, 0xC2/0xC3, 0xAC`) keep **no** ACPI state variables.
- Enumerating every `0x80` read `ECMD` command in `dsdt.dsl` showed **no** read counterparts for `0xC4`, `0xD4`, `0xB8/0xAC`, or `0xCA` color/brightness (`0x03..0x06`). The sole `0xCA` read (`0x80, 0xCA, 0x01`) backs `GCMD 0x3D`, which stayed static across all backlight changes; `0x80, 0xB8, 0xA2` backs `GCMD 0x3E`, also static.

Excluded non-candidate `GCMD` commands (filtered prior to scanning): `0x41` (raw `ECMD`), `0x73` (MMIO via `INDX`), `0x01` (hotkey `EVNT`), stubs (`0x33, 0x34, 0x38, 0x3F, 0x43, 0x45, 0x51, 0x62`), and static masks (`0x10, 0x32, 0x52, 0x60, 0x7A`).

## 5. Noisy `GCMD` Candidates (`0x3B, 0x63, 0x64, 0x6E, 0x6F, 0x70`)

Six `GCMD` commands fluctuated autonomously during 5-sample baseline capture (2.0 s interval). Nibble-masked diffing across repeated power profile transitions ruled out any mode/profile flags. Follow-up 1.0 s polling resolved `0x3B`:

- **`GCMD 0x3B` (resolved - free-running EC tick counters):** `byte[0]` and `byte[1]` increment monotonically at ~10.4 counts/s; `byte[2]` increments at ~2 counts/s wrapping `0xFF -> 0x00`. Not a telemetry sensor.
  ```text
  GCMD 0x3B: 0x00CE0505 (bytes=  5,  5,206,  0) | GCMD 0x6E: 0x00002A00
  GCMD 0x3B: 0x00D0100F (bytes= 15, 16,208,  0) | GCMD 0x6E: 0x00002A00
  GCMD 0x3B: 0x00FEF3F3 (bytes=243,243,254,  0) | GCMD 0x6E: 0x00002A00
  GCMD 0x3B: 0x0000FDFD (bytes=253,253,  0,  0) | GCMD 0x6E: 0x00002A00
  ```
- **`GCMD 0x63, 0x64, 0x6F, 0x70`:** Legacy thermal/fan telemetry superseded by `0x0C`.
- **`GCMD 0x6E` (open):** Constant `0x00002A00` (`byte[1] = 42`) at idle; tracked in [open_questions.md](open_questions.md).
