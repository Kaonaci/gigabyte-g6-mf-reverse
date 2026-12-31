# Keyboard Backlight (LEDs)

**Setters:** `_DSM` `0x67` (`0xF4`, `0xE0`, `0xF0..0xF2`), `0x79/0x18` (sleep timer), `0x79/0x1E` (boot override)

**Getters:** Confirmed absent for runtime state (driver must cache in memory)

**Hardware:** `kb_type = 0x06` (`0x0D[0x0F]`), 7-bit GRB, static single-color broadcast across 3 logical zones

**Local endianness:** `0x79/0x18` duration is `uint16_le` at `byte[1..2]`.

## 1. Conversion Helpers

### `level_to_brightness` (`_000F_2001._0006`)
Maps discrete UI steps (`0..4`) to 8-bit hardware brightness (`0 -> 0x00`, `1 -> 0x2F`, `2 -> 0x5F`, `3 -> 0x8F`, `4 -> 0xBF`):

```python
def level_to_brightness(level: uint8) -> uint8:
    assert 0 <= level <= 4
    return 0x00 if level == 0 else uint8(level * 0x30 - 1)
```

### `rgb8_to_hw7` (`_000F_2001._0003`)
Converts 8-bit RGB channels (`0..255`) to 7-bit hardware depth (`0x00..0x7F`, required for `kb_type == 6`):

```python
def rgb8_to_hw7(channel: uint8) -> uint8:
    return uint8(channel >> 1)
```

- `CC40.exe` quirk: for exact RGB `(0, 254, 129)` or `(0, 255, 127)`, `CC40.exe` substitutes `B = 70` before `>> 1` (OEM mint-green calibration).
- Verified `RGB -> GRB(7-bit)`: Red `(FF,00,06) -> (00,7F,03)`, Blue `(01,05,C9) -> (02,00,64)`, Green `(00,FF,00) -> (7F,00,00)`, Yellow `(FE,FF,01) -> (7F,7F,00)`.

### `hms_to_sec_le`
Packs `total = hours * 3600 + minutes * 60 + seconds` (`1..0xFFFF`) into `uint16_le`. Verified: `00:00:19 -> 13 00`, `00:00:30 -> 1E 00`, `00:17:19 -> 0F 04`, `01:17:19 -> 1F 12`.

## 2. Setters

### 2.1. Brightness (`0x67 / 0xF4`)

```text
IN BYTES (cmd = 0x67, inLen = 4, return = 103):
[brightness:1] [reserved-0x00:2] [subcmd-0xF4:1]
```

- `brightness`: UI steps `0x00, 0x2F, 0x5F, 0x8F, 0xBF` (raw byte may accept `0x00..0xFF`).
- Firmware backing (`dsdt.dsl:105763, `cmd 0x67` / `Local7 == 0x0F`, `Local4 == 0x04``): `ECMD([0x05, 0x00, 0xCA, 0x06, brightness, ...])`.

```text
[CC40.exe] [>] SetDCHU_Data(0x67) inLen=4  IN: 8f 00 00 f4  -> 103   # Level 3 (143)
```

### 2.2. Power / Commit (`0x67 / 0xE0`)

Toggles backlight power and commits pending color/brightness updates.

```text
IN BYTES (cmd = 0x67, inLen = 4, return = 103):
[state_flags:3] [subcmd-0xE0:1]
```

- `state_flags`: `01 B0 07` (ON / commit) or `07 00 00` (OFF).
- Firmware backing (`dsdt.dsl:105763, `cmd 0x67` / `Local7 == 0x0E``): packs flags into `ECMD([0x03, 0x00, 0xC4, 0x0C, flags, 0, 0, 0])`.
- Both `CC40.exe` and `FnKey.exe` emit `01 B0 07 E0` after brightness/color writes, and `00 00 00 F4` followed by `07 00 00 E0` when turning brightness to `0`.

```text
[CC40.exe] [>] SetDCHU_Data(0x67) inLen=4  IN: 07 00 00 e0  -> 103   # OFF
[CC40.exe] [>] SetDCHU_Data(0x67) inLen=4  IN: 01 b0 07 e0  -> 103   # ON / commit
```

### 2.3. Static RGB Color (`0x67 / 0xF0..0xF2`)

`CC40.exe` broadcasts the same 7-bit **G, R, B** color to zones `0xF0`, `0xF1`, and `0xF2`, followed by commit `0xE0`.

```text
IN BYTES (cmd = 0x67, inLen = 4, return = 103):
[rgb8_to_hw7(g):1] [rgb8_to_hw7(r):1] [rgb8_to_hw7(b):1] [zone:1]
```

| Offset | Size | Field | Allowed Values |
| :--- | :--- | :--- | :--- |
| `0x00` | 1 | `green` | `0x00..0x7F` (`g >> 1`) |
| `0x01` | 1 | `red` | `0x00..0x7F` (`r >> 1`) |
| `0x02` | 1 | `blue` | `0x00..0x7F` (`b >> 1`) |
| `0x03` | 1 | `zone` | `0xF0`, `0xF1`, `0xF2` |

- Firmware backing (`dsdt.dsl:105763, `cmd 0x67` / `Local7 == 0x0F`, `Local4 < 0x03``): sends `ECMD([0x05, 0x00, 0xCA, 0x03 + zone_idx, B, R, G, 0])`.
- Auxiliary `subcmd 0xF6` (`7f 00 00 f6`, zone 7 lightbar in `_000F_2001`): omitted by `FnKey.exe` on wake (`0xF4 -> 0xF0..0xF2 -> 0xE0` only), proving `0xF6` is unnecessary on G6 MF.

```text
# Blue: RGB(0x01, 0x05, 0xC9) -> 7-bit GRB(0x02, 0x00, 0x64)
[CC40.exe] [>] SetDCHU_Data(0x67) inLen=4  IN: 02 00 64 f0  -> 103
[CC40.exe] [>] SetDCHU_Data(0x67) inLen=4  IN: 02 00 64 f1  -> 103
[CC40.exe] [>] SetDCHU_Data(0x67) inLen=4  IN: 02 00 64 f2  -> 103
```

### 2.4. Idle Sleep Timer (`0x79 / 0x18`)

```text
IN BYTES (cmd = 0x79, inLen = 4, return = 121):
Enable:  [0xFF:1] [seconds_le:2]    [subcmd-0x18:1]   # seconds: 0x0001..0xFFFF
Disable: [0x00:1] [reserved-0x00:2] [subcmd-0x18:1]
```

- Firmware backing (`dsdt.dsl:106569`, `Case (0x18)`): sends `ECMD([0x04, 0x00, 0xD4, enable, sec_hi, sec_lo, 0, 0])`.
- `CC40.exe` sends 3 identical batches per UI edit (artifact; one call suffices). `FnKey.exe` re-applies on wake.

```text
[CC40.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 00 00 00 18  -> 121   # Disable
[CC40.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: ff 1f 12 18  -> 121   # 01:17:19 (4639s = 0x121F)
```

### 2.5. Boot Animation Override (`0x79 / 0x1E`)

```text
IN BYTES (cmd = 0x79, inLen = 4, return = 121):
[enabled:1] [reserved-0x00:2] [subcmd-0x1E:1]   # 0x00 disabled, 0x01 enabled
```

- Firmware backing (`dsdt.dsl:106835`, `Case (0x1E)`): sends `ECMD([0x03, 0x00, 0xB8, 0xC2 (on) / 0xC3 (off), 0xAC, 0, 0, 0])`.

```text
[CC40.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 01 00 00 1e  -> 121   # Enable
```

### 2.6. Dynamic Effect Mode (`0x04 / 0x3F`, Unsupported on G6 MF)

Found in `CC40.exe` (`_000F_2001._0002` / `_000F`): `SetDCHU_DataEx(0x04, [0x3F, effect_mode, ...], 256, out_buf)`. Direct testing on G6 MF (`effect_mode = 0x01, 0x02, 0x00`, 5 s hold each with backlight ON) produced no visible effect. Do not expose.

## 3. Hardware Getters (Confirmed Absent)

No runtime hardware getter exists for brightness, RGB color, power state, sleep timer, or boot override:
- Confirmed dynamically across all scanned `GCMD` and `CC30` commands ([../05_hardware_getters_discovery.md](../05_hardware_getters_discovery.md)).
- Confirmed statically in `dsdt.dsl`: `0x67`, `0x79/0x18`, and `0x79/0x1E` keep no ACPI state variables, and no `0x80` read `ECMD` counterparts exist for `0xCA` (`0x03..0x06`), `0xC4`, `0xD4`, or `0xB8/0xAC` (the sole `0x80, 0xCA, 0x01` read is `GCMD 0x3D`, which stayed static across all LED changes).
- Only factory defaults (`0x0D[0x02..0x0A]` = RGB `(0, 0, 200)` and `0x0D[0x0F]` = `kb_type 0x06`) are readable. The Linux driver must cache all LED state in memory and restore it in `.resume`.

## 4. Windows `AppSettings` Persistence (Reference Only)

| Page | Offset | Len | Layout / Purpose |
| :--- | :--- | :--- | :--- |
| `0x02` | `0x07` | `1` | Boot animation override (`0x00` / `0x01`) |
| `0x02` | `0x20` | `1` | Selected LED effect mode (default `0x08`) |
| `0x02` | `0x23` | `1` | Active brightness level (`0x01..0x04`; not written on `0`) |
| `0x02` | `0x24` | `1` | Sleep timer enabled (`0x00` / `0x01`) |
| `0x02` | `0x25` | `3` | Sleep timer `[hours, minutes, seconds]` |
| `0x02` | `0x50` | `1` | Backlight ON/OFF state (`0x00` / `0x01`) |
| `0x02` | `0x51` | `3` | Selected 8-bit static RGB `[R, G, B]` |
