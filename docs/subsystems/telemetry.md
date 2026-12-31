# Fan, Thermal & Power Telemetry

**Getter:** `_DSM` `0x0C` (`256B` buffer, active `0x00..0x19`, `ret=12`)

**Local endianness:** tachometers (`0x02..0x07`, `0x24..0x25`) are `uint16_be`; battery voltage (`0x08..0x09`) is `uint16_le` and current (`0x0E..0x0F`) is `int16_le`

**Exclusions:** RAM/storage usage and CPU/GPU clocks/utilization are not in `0x0C` (sourced by `CC40.exe` via Windows API / NVAPI).

## 1. Conversion Helpers

### `duty_to_pct`
Converts 8-bit PWM duty (`0..255`) to UI percentage (`0..100`, round-half-to-even):

```python
def duty_to_pct(duty: uint8) -> uint8:
    return uint8(round(duty * 100 / 255))
```

Verified: `0x4B -> 29%`, `0x57 -> 34%`, `0x59 -> 35%`, `0x5B -> 36%`, `0x61 -> 38%`, `0xFF -> 100%`.

### `raw_to_rpm`
Converts 16-bit big-endian tachometer pulse period (`raw`) to RPM (lower period = faster fan):

```python
const CLEVO_RPM_CONST: uint32 = 2156220  # Matches CC40.exe UI averages to the exact RPM

def raw_to_rpm(raw: uint16) -> uint32:
    # Stopped-fan (0 RPM) raw value was not observed; zero check is mandatory in driver code.
    if raw == 0:
        return 0
    return uint32(floor(CLEVO_RPM_CONST / raw + 0.5))
```

Verified correlation:
- `0x0303 (771)` / `0x0305 (773)` -> `2797 / 2789 RPM` (UI average `2797 RPM`)
- `0x0327 (807)` / `0x032D (813)` -> `2672 / 2652 RPM` (UI average `2672 RPM`)
- `0x0189 (393)` / `0x018A (394)` -> `5487 / 5473 RPM` (CPU at `MAXIMUM`)
- `0x019E (414)` / `0x019F (415)` -> `5208 / 5196 RPM` (GPU at `MAXIMUM`)

## 2. Telemetry Buffer Layout (`0x0C`)

```text
OUT BYTES (cmd = 0x0C, length = 256, return = 12):
[reserved-0x00:2]
[cpu_fan_raw:2] [gpu_fan_raw:2] [fan3_raw-0x0000:2]
[battery_voltage_mv:2] [unk_0a:1] [unk_0b:1] [unk_0c:1] [cpu_temp_alt:1] [battery_current_ma:2]
[cpu_fan_duty:1] [cpu_local_temp:1] [cpu_remote_temp:1]
[gpu_fan_duty:1] [gpu_local_temp:1] [gpu_remote_temp:1]
[fan3_duty-0x00:1] [chassis_temp:1] [fan3_remote_temp-0x00:1]
[dgpu_active:1]
[padding-0x00:10]
[fan4_raw-0x0000:2] [fan4_duty-0x00:1] [reserved-0x00:1] [fan4_remote_temp-0x00:1]
[padding-0x00:215]
```

| Offset | Size | Field | Type | Observed Values | Verification & Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x00` | 2 | `reserved` | `uint8[2]` | `00 00` | Fixed zeros |
| `0x02` | 2 | `cpu_fan_raw` | `uint16_be` | `03 05` (Auto), `01 89` (Max) | Code + Live - CPU fan tachometer period |
| `0x04` | 2 | `gpu_fan_raw` | `uint16_be` | `03 78..03 27` (Auto), `01 9E` (Max) | Code + Live - GPU fan tachometer period |
| `0x06` | 2 | `fan3_raw` | `uint16_be` | `00 00` | Code - 3rd fan slot (unpopulated on G6 MF) |
| `0x08` | 2 | `battery_voltage_mv` | `uint16_le` | `0x3ED8` (16088 mV AC), `0x3AA3` (15011 mV batt) | Live - battery pack voltage in mV (unused by `CC40.exe`) |
| `0x0A` | 1 | `unk_0a` | `uint8` | `0x17..0x85` (23..133) | Dynamic EC byte (non-temp); open ([../open_questions.md](../open_questions.md)) |
| `0x0B` | 1 | `unk_0b` | `uint8` | `0x01` | Constant EC byte; open |
| `0x0C` | 1 | `unk_0c` | `uint8` | `0x01` | Constant EC byte; open |
| `0x0D` | 1 | `cpu_temp_alt` | `uint8` | `0x2C..0x38` (44..56°C) | Live - secondary CPU temp tracking `0x12` (unused by `CC40.exe`) |
| `0x0E` | 2 | `battery_current_ma` | `int16_le` | `+2287 mA` (`0x08EF`), `0 mA`, `-965 mA` (`0xFC3B`) | Live - signed current (`+` charging, `0` full/AC, `-` discharging; `V * I / 1e6 = W`) |
| `0x10` | 1 | `cpu_fan_duty` | `uint8` | `0x4B` (29%), `0x61` (38%), `0xFF` (100%) | Code + Live - Fan 1 (CPU) PWM duty (`0..255`) |
| `0x11` | 1 | `cpu_local_temp` | `uint8` | `0x24..0x2A` (36..42°C) | Live - Fan 1 local board sensor (°C) |
| `0x12` | 1 | `cpu_remote_temp` | `uint8` | `0x2C..0x38` (44..56°C) | Code + Live - primary CPU temp (`CC40.exe` `array[18]`) |
| `0x13` | 1 | `gpu_fan_duty` | `uint8` | `0x4B` (29%), `0x57..0x61` (34..38%), `0xFF` (100%) | Code + Live - Fan 2 (GPU) PWM duty (`0..255`) |
| `0x14` | 1 | `gpu_local_temp` | `uint8` | `0x22..0x29` (34..41°C) | Live - Fan 2 local board sensor (°C) |
| `0x15` | 1 | `gpu_remote_temp` | `uint8` | `0x14..0x2A` (20..42°C) | Code + Live - primary GPU temp (`CC40.exe` `array[21]`) |
| `0x16` | 1 | `fan3_duty` | `uint8` | `0x00` | Code - Fan 3 PWM duty (unpopulated) |
| `0x17` | 1 | `chassis_temp` | `uint8` | `0x23..0x29` (35..41°C) | Live - Fan 3 block local chassis/VRM temp (°C) |
| `0x18` | 1 | `fan3_remote_temp` | `uint8` | `0x00` | Code - Fan 3 remote temp (`array[24]`, unpopulated) |
| `0x19` | 1 | `dgpu_active` | `uint8` | `0x00` (OFF), `0x01` (ON) | Live - `0x00` during `Power Saving` or runtime dGPU suspend |
| `0x24` | 2 | `fan4_raw` | `uint16_be` | `00 00` | Code - Fan 4 tachometer (`array[36..37]`, unpopulated) |
| `0x26` | 1 | `fan4_duty` | `uint8` | `0x00` | Code - Fan 4 PWM duty (`array[38]`, unpopulated) |
| `0x27` | 1 | `reserved` | `uint8` | `0x00` | Padding |
| `0x28` | 1 | `fan4_remote_temp` | `uint8` | `0x00` | Code - Fan 4 remote temp (`array[40]`, unpopulated) |

### Behavior Notes

- Offsets `0x10..0x18` form three uniform 3-byte records: `[duty:1] [local_temp:1] [remote_temp:1]`.
- Static verification of `CC40.exe` (`_0003_2009._0006()`, `_0006_2009._0006()`) confirmed `CC40.exe` polls `0x0C` at 1 Hz only while the monitoring UI is open and reads only the 4 fan channels (`raw`, `duty`, `remote_temp`).
- `dgpu_active` (`0x19`) drops to `0x00` in `Power Saving` and also dynamically in `Performance` during dGPU runtime suspend.

### Captured Traffic Examples

```text
# AC plugged in, Automatic (10%), dGPU ON: CPU 38% (~2808 RPM), GPU 34% (~2428 RPM), 16.093 V / 0 mA
[CC40.exe] [<] GetDCHU_Data_Buffer(0x0C) -> 12
  00: 00 00 03 00 03 78 00 00 dd 3e 4d 01 01 34 00 00
  10: 61 2a 35 57 29 2a 00 29 00 01 00 00 00 00 00 00

# AC plugged in, Maximum fan mode, dGPU ON: CPU 100% (~5487 RPM), GPU 100% (~5208 RPM), 16.093 V / 0 mA
[CC40.exe] [<] GetDCHU_Data_Buffer(0x0C) -> 12
  00: 00 00 01 89 01 9e 00 00 dd 3e 41 01 01 33 00 00
  10: ff 28 33 ff 27 27 00 27 00 01 00 00 00 00 00 00

# On battery, dGPU OFF (decoded via pocs/hook_telemetry.js):
#   0x02..0x03 = 0x0305 (2789 RPM), 0x04..0x05 = 0x032D (2652 RPM)
#   0x08..0x09 = 0x3AA3 (15011 mV), 0x0E..0x0F = 0xFC3B (-965 mA / -14.49 W)
#   0x0D = 0x31 (49C), 0x10..0x12 = 61 27 31, 0x13..0x15 = 61 25 29, 0x17 = 0x25, 0x19 = 0x00
# Actively charging on AC:
#   0x0E..0x0F = 0x08EF (+2287 mA / +37.26 W)
```
