# 02. Hardware Capabilities & Factory Defaults Profile

> Decoded chassis feature masks (`SetDCHU_DataEx(0x04, [0x08])` -> `AppSettings` Page `0x07`) and `GetDCHU_Data_Buffer(0x0D)` (`PK0D`) defaults isolating the exact feature set active on the Gigabyte G6 MF (`kb_type = 0x06`, 2 physical fans).

## 1. Capabilities Table (`0x04 / 0x08` -> Page `0x07`)

On boot and resume, `FnKey.exe` calls `SetDCHU_DataEx(0x04, [0x08], in_length, out_buffer)` (zero-padded 256-byte input; see [03_insyde_dchu_ida.md](03_insyde_dchu_ida.md) for the Windows off-by-one `out_buffer` caveat) and caches the 256-byte result to `AppSettings(page=7, offset=0)`. `CC40.exe` reads Page 7 at startup to gate UI panels and hardware commands.

### Captured Header (`0x00..0x1F`)

```text
01 00 25 00 69 04 53 00 02 70 1c 02 00 93 08 02
00 00 00 40 00 00 00 00 00 00 00 00 00 00 00 00
```

| Offset | Size | Field | Type | Captured Value | Meaning on Gigabyte G6 MF |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x00` | 2 | `format_version` | `uint16_be` | `0x0100` (`256`) | Table format version (embeds legacy `0x10`, `0x60`, `0x7A` masks) |
| `0x06` | 4 | `mask_cmd_7A` | `uint32_le` | `0x70020053` | Legacy `0x7A` mask (`bit 6 = 1`: WLAN check for Airplane Mode; `bit 23 = 0`: disabled) |
| `0x0A` | 2 | `mask_cmd_60` | `uint16_le` | `0x021C` | Legacy `0x60` mask (`bits 8, 12, 13 = 0`: extended features disabled) |
| `0x0D` | 2 | `mask_cmd_10` | `uint16_le` | `0x0893` | Legacy `0x10` mask (`bit 0 = 1`: 4 standard power profiles enabled; `bit 1 = 1`: unmapped) |
| `0x10..0x12` | 3 | `feature_flags_lo` | `uint8[3]` | `00 00 00` | Disabled (`page7[16] bit 4 == 0`: performance sub-bits disabled) |
| `0x13` | 1 | `feature_flag_19` | `uint8` | `0x40` (`bit 6 = 1`) | Enables dGPU suspension when `Power Saving` profile is selected |
| `0x14..0x19` | 6 | `feature_flags_hi` | `uint8[6]` | `00 00 00 00 00 00` | Disabled |

### Features Confirmed Absent on G6 MF

Because bytes `0x10..0x19` are zero except `0x13 = 0x40`, the following commands present in `CC40.exe` for other Clevo models are inactive:
- GPU MUX switch (`0x04/0x15..0x16`)
- 10-point extended fan curves (`0x04/0x28..0x2B`)
- 4-zone RGB keyboard (`0x04/0x2C`)
- Manual CPU PL1/PL2/PL4 limits (`0x04/0x44`) and overclocking controls

## 2. Status & Factory Defaults Buffer (`GetDCHU_Data_Buffer(0x0D)` / `PK0D`)

Returns a 256-byte buffer assembled by `\_SB.DCHU.PK0D` (`dsdt.dsl:102538`) directly from EC RAM fields and `ECMD 0xD7`.

### Captured Header (`0x00..0x2F`)

```text
00 00 00 00 c8 00 00 c8 00 00 c8 00 02 00 02 06
2d 47 3c 7f 50 a8 64 ff 2d 47 3c 93 50 a8 63 ff
00 00 00 03 00 05 00 00 00 00 00 01 00 00 00 00
```

| Offset | Size | Field | EC Backing (`PK0D`) | Captured Default | Decoded Meaning |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x02..0x0A` | 9 | `default_rgb_zones` | `KLCR..KRCB` | `00 00 c8` x 3 | Factory default RGB `(0, 0, 200)` for zones 0..2 |
| `0x0B` | 1 | `kb_bh` | `EC.KBBH` | `0x00` | Keyboard hardware field |
| `0x0C` | 1 | `fan_count` | `EC.FANQ` | `0x02` | 2 physical fans (CPU and GPU) |
| `0x0E` | 1 | `active_mode_mask` | `ECMD 0xD7` `byte[2]` | `0x02` | **Live** strictly one-hot fan/thermal mode bitmask (`0x02` = Automatic) |
| `0x0F` | 1 | `kb_type` | `EC.KBTP` | `0x06` | 7-bit GRB keyboard controlled via `cmd 0x67` (`CC40.exe` `_000F_2001`) |
| `0x10..0x17` | 8 | `cpu_curve` | `F1T1..F1D4` | `2d 47 3c 7f 50 a8 64 ff` | `(45°C, 28%) -> (60°C, 50%) -> (80°C, 66%) -> (100°C, 100%)` |
| `0x18..0x1F` | 8 | `gpu_curve` | `F2T1..F2D4` | `2d 47 3c 93 50 a8 63 ff` | `(45°C, 28%) -> (60°C, 58%) -> (80°C, 66%) -> (99°C, 100%)` |
| `0x20..0x27` | 8 | `fan3_curve` | `F3T1..F3D4` | `00 00 00 03 00 05 00 00` | 3rd fan channel (`0x22..0x25` = `00 03 00 05` copied into `0x0E`; unused on G6 MF) |
| `0x2B` | 1 | `kpcr` | `EC.KPCR` (`0xE9`) | `0x01` | 1-bit EC status flag |

### Dynamic & Rounding Notes

- **Live fields:** `0x0E` always reports the live one-hot EC mode bitmask, and `0x12..0x15` (`F1T2..F1D3`) / `0x1A..0x1D` (`F2T2..F2D3`) persist user-uploaded custom `P1`/`P2` curve points from `cmd 0x0E`. Switching fan mode `Custom -> Automatic` (`0x79/0x01 = 0x00`) preserves uploaded bytes, whereas switching power profiles (`0x79/0x19`) restores the factory defaults above (see [subsystems/fan.md](subsystems/fan.md)).
- **Duty rounding difference (`0x0D` vs `0x0E`):** Factory defaults in `0x0D` use floor rounding (`0x7F` = `floor(50 * 255 / 100)`, `0x93` = `floor(58 * 255 / 100)`) and GPU max temp `0x63` (`99°C`), whereas `CC40.exe`'s `0x0E` curve builder uses round-half-to-even (`0x80`, `0x94`) and endpoint `(100°C, 100%)`.

## 3. Windows `AppSettings` Cache

| Page | Offset | Length | Operations | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `0x07` | `0x00` | `256` | Write (`FnKey.exe`), Read (`CC40.exe`) | Cached copy of `SetDCHU_DataEx(0x04, [0x08])` |
