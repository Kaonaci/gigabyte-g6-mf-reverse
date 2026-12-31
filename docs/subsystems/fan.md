# Fan Control

**Setters:** `_DSM` `0x79/0x01` (mode), `0x79/0x0E` (auto duty), `0x0E` (custom curves)

**Getters:** `0x0D` (`0x0E`, `0x12..0x1D`), `\_SB.PC00.LPCB.EC.GFOF` (`ec_read(0xE7)`)

**Local endianness:** `0x0E` slopes are `uint16_be`

**Status:** Verified on Windows, static ACPI (`dsdt.dsl`), and natively on Linux (`pocs/dchu_fan/`).

## 1. Conversion Helpers

### `pct_to_duty`
Converts UI percentage (`0..100`) to 8-bit PWM duty (`0..255`) using round-half-to-even (`Math.Round(..., 0)` in `CC40.exe` `_0003_2009._0006()` / `_0002()`):

```python
def pct_to_duty(percent: uint8) -> uint8:
    assert 0 <= percent <= 100
    return uint8(round(percent * 255 / 100))
```

Verified points: `0% -> 0x00`, `10% -> 0x1A`, `20% -> 0x33`, `29% -> 0x4A`, `50% -> 0x80`, `51% -> 0x82`, `52% -> 0x85`, `57% -> 0x91`, `58% -> 0x94`, `59% -> 0x96`, `65% -> 0xA6`, `66% -> 0xA8`, `73% -> 0xBA`, `97% -> 0xF7`, `98% -> 0xFA`, `100% -> 0xFF`.

### `calc_slope_be`
Computes Q12.4 slope (duty units per °C, scaled by `16`) packed as `uint16_be` (`Math.Round((p_b - p_a) / (t_b - t_a) * 2.55 * 16.0, 0)` in `_0003_2009._0005()`):

```python
def calc_slope_be(t_a: uint8, p_a: uint8, t_b: uint8, p_b: uint8) -> bytes[2]:
    assert t_b > t_a and p_b >= p_a
    raw: uint16 = uint16(round((p_b - p_a) * 255 * 16 / (100 * (t_b - t_a))))
    return pack_u16_be(raw)
```

## 2. Setters

### 2.1. Set Fan Mode (`0x79 / 0x01`)

```python
enum FanMode(uint8):
    AUTOMATIC = 0x00
    MAXIMUM   = 0x01
    CUSTOM    = 0x06
    AUX_BOOST = 0x08  # Accepted by EC (0x0D[0x0E]=0x40); no idle spin-up on 2-fan G6 MF

def set_fan_mode(mode: FanMode) -> int:
    return SetDCHU_Data(command=0x79, buffer=[uint8(mode), 0x00, 0x00, 0x01], length=4)
```

```text
IN BYTES (cmd = 0x79, inLen = 4, return = 121):
[mode:1] [reserved-0x00:2] [subcmd-0x01:1]
```

- **Firmware backing (`dsdt.dsl:106380`, `Case (One)`):** Writes one-hot mask via `ECMD([0x02, 0x00, 0xD7, mask])`: `0x00 -> 0x02` (Automatic), `0x01 -> 0x10` (Maximum), `0x02 -> 0x08`, `0x05 -> 0x01`, `0x06 -> 0x04` (Custom), `0x07 -> 0x20`, `0x08 -> 0x40` (`AUX_BOOST`); `0x03`/`0x04` are no-ops.
- **`AUX_BOOST` (`0x08`):** Returns `121` and sets `0x0D[0x0E] = 0x40` (cleanly returning to `0x02` on `0x00`), but produced no fan spin-up over 6 s at idle on the 2-fan G6 MF (load-curve behavior untested). Decode `0x40` defensively in `0x0D[0x0E]`, but do not expose as a user control.

```text
[CC40.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 01 00 00 01  -> 121   # Maximum
[CC40.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 06 00 00 01  -> 121   # Custom
```

### 2.2. Set Automatic Fan Duty (`0x79 / 0x0E`)

Sets the fan duty percentage/offset active in `AUTOMATIC` mode.

```python
def set_auto_fan_duty(percent: uint8) -> int:
    assert 0 <= percent <= 100
    return SetDCHU_Data(command=0x79, buffer=[pct_to_duty(percent), 0x00, 0x00, 0x0E], length=4)
```

```text
IN BYTES (cmd = 0x79, inLen = 4, return = 121):
[pct_to_duty(percent):1] [reserved-0x00:2] [subcmd-0x0E:1]
```

- **Firmware backing (`dsdt.dsl:106524`, `Case (0x0E)`):** Writes `byte[0]` directly to 8-bit EC RAM offset `0xE7` (`\_SB.PC00.LPCB.EC.GFOF`). Switching to `Maximum` or `Custom` does **not** overwrite `GFOF`.
- `CC40.exe` emits two identical calls per slider edit (UI artifact; one call suffices). `FnKey.exe` re-applies `0x79/0x0E` on wake from sleep.

```text
[CC40.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 80 00 00 0e  -> 121   # 50% (0x80)
```

### 2.3. Set Custom Fan Curves (`0x0E`)

Uploads 4-point (3-segment) piecewise-linear curves for CPU and GPU in one 256-byte buffer with fixed anchors `P0 = (45°C, 28%)` and `P3 = (100°C, 100%)`.

```text
IN BYTES (cmd = 0x0E, inLen = 256, return = 20):
[reserved-0x00:2]
[cpu_t1:1] [pct_to_duty(cpu_p1):1] [cpu_t2:1] [pct_to_duty(cpu_p2):1]
[gpu_t1:1] [pct_to_duty(gpu_p1):1] [gpu_t2:1] [pct_to_duty(gpu_p2):1]
[fan3_points:4]
[cpu_slope_1:2] [cpu_slope_2:2] [cpu_slope_3:2]
[gpu_slope_1:2] [gpu_slope_2:2] [gpu_slope_3:2]
[fan3_slopes:6]
[padding-0x00:224]
```

| Offset | Size | Field | Type | Default (Reset) | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x00` | 2 | `reserved` | `uint8[2]` | `00 00` | Zeros |
| `0x02` | 1 | `cpu_t1` | `uint8` | `0x3C` (60°C) | CPU `P1` temperature |
| `0x03` | 1 | `cpu_d1` | `uint8` | `0x80` (50%) | CPU `P1` duty |
| `0x04` | 1 | `cpu_t2` | `uint8` | `0x50` (80°C) | CPU `P2` temperature |
| `0x05` | 1 | `cpu_d2` | `uint8` | `0xA8` (66%) | CPU `P2` duty |
| `0x06` | 1 | `gpu_t1` | `uint8` | `0x3C` (60°C) | GPU `P1` temperature |
| `0x07` | 1 | `gpu_d1` | `uint8` | `0x94` (58%) | GPU `P1` duty |
| `0x08` | 1 | `gpu_t2` | `uint8` | `0x50` (80°C) | GPU `P2` temperature |
| `0x09` | 1 | `gpu_d2` | `uint8` | `0xA8` (66%) | GPU `P2` duty |
| `0x0A` | 4 | `fan3_points` | `uint8[4]` | `00 03 00 05` | 3rd fan channel from `0x0D[0x22..0x25]` (preserve verbatim; unused on G6 MF) |
| `0x0E` | 2 | `cpu_slope_1` | `uint16_be` | `00 3C` (60) | `P0 -> P1` (Q12.4) |
| `0x10` | 2 | `cpu_slope_2` | `uint16_be` | `00 21` (33) | `P1 -> P2` (Q12.4) |
| `0x12` | 2 | `cpu_slope_3` | `uint16_be` | `00 45` (69) | `P2 -> P3` (Q12.4) |
| `0x14` | 2 | `gpu_slope_1` | `uint16_be` | `00 52` (82) | `P0 -> P1` (Q12.4) |
| `0x16` | 2 | `gpu_slope_2` | `uint16_be` | `00 10` (16) | `P1 -> P2` (Q12.4) |
| `0x18` | 2 | `gpu_slope_3` | `uint16_be` | `00 45` (69) | `P2 -> P3` (Q12.4) |
| `0x1A` | 6 | `fan3_slopes` | `uint16_be[3]` | `00 00 00 00 00 28` | 3rd fan channel slopes (preserve verbatim; unused on G6 MF) |
| `0x20` | 224 | `padding` | `uint8[224]` | `00 ... 00` | Zero-filled tail |

#### Validation & Behavior Rules

- **Mandatory mathematical invariants:** `45 < T1 < T2 < 100` and `28 <= P1 <= P2 <= 100`.
- **UI bounds vs firmware acceptance:** `CC40.exe` restricts GUI sliders to `P1: 46..79°C, 29..65%` and `P2: 61..99°C, 51..98% (CPU) / 59..98% (GPU)`, but firmware accepts out-of-GUI values verbatim without clamping (verified by sending `P1=(46°C, 28%)` (`0x2E, 0x47`) and `P2=(80°C, 100%)` (`0x50, 0xFF`) for both CPU and GPU: returned `20` and persisted verbatim in `0x0D` after `+2.5s`).
- **Does not engage `Custom` mode:** `0x0E` writes EC RAM `F1T2..F2D3` (`PK0E`) without modifying `0x0D[0x0E]` (verified from `Maximum`: `0x0D[0x0E]` remained `0x10`). Call `set_fan_mode(CUSTOM)` explicitly to activate custom curves.
- **Resume:** `FnKey.exe` re-uploads `0x0E` on wake from sleep.

```text
# Default / Reset upload: CPU P1=(60C,50%), P2=(80C,66%) | GPU P1=(60C,58%), P2=(80C,66%)
[CC40.exe] [>] SetDCHU_Data(0xe) inLen=256
  00: 00 00 3c 80 50 a8 3c 94 50 a8 00 03 00 05 00 3c
  10: 00 21 00 45 00 52 00 10 00 45 00 00 00 00 00 28
  20..FF: 00 ... 00
[CC40.exe] [<] SetDCHU_Data -> 20
```

### 2.4. Auxiliary Fan Trigger (`0x79 / 0x22`, Idle No-Op)

Found in `CC40.exe` (`_0003_2009._0003_2002()`): `[0x01, 0x00, 0x00, 0x22]`. Direct testing returned `121`, left `0x0D[0x0E]` unchanged (`0x02`), and caused zero change in `0x0C[0x02..0x05]` over 6 s at idle. Not needed in a Linux driver.

## 3. Hardware Getters (`0x0D` & EC RAM `0xE7`)

- **Active fan/thermal mode (`0x0D[0x0E]`):** Live **strictly one-hot** bitmask backed by `ECMD([0x02, 0x80, 0xD7, 0..])` `byte[2]`:

  | `0x0D[0x0E]` | Bit | Mode | Notes |
  | :---: | :---: | :--- | :--- |
  | `0x02` | 1 | Automatic | Shared by `Entertainment` and `Power Saving` |
  | `0x04` | 2 | Custom | User-defined curves |
  | `0x08` | 3 | Performance | Thermal/fan table (distinct from setter `0x08` `AUX_BOOST`) |
  | `0x10` | 4 | Maximum | Full-speed fan override |
  | `0x40` | 6 | `AUX_BOOST` | Set via `0x79/0x01 = 0x08` |
  | `0x80` | 7 | Quiet | Quiet thermal/fan table |

- **`Automatic` fan duty (`\_SB.PC00.LPCB.EC.GFOF` / EC RAM `0xE7`):** Readable directly via `acpi_evaluate_integer()` or `ec_read(0xE7)`. Verified live on Linux (`pocs/dchu_fan/`) across `0% -> 10% -> 50% -> 0%` (`0x00 -> 0x1A -> 0x80 -> 0x00`), remaining intact across `Maximum` and `Custom` switches.
- **Active custom curves (`0x0D[0x12..0x15]` CPU, `0x0D[0x1A..0x1D]` GPU):** `PK0D` (`dsdt.dsl:102538`) reads EC RAM `F1T1..F1D4` (`0x10..0x17`) and `F2T1..F2D4` (`0x18..0x1F`), where `PK0E` (`cmd 0x0E`) writes `F1T2..F1D3` and `F2T2..F2D3`. Verified on Windows and Linux (`CPU=(58C,0x7A)->(78C,0xAD)`, `GPU=(62C,0x8F)->(82C,0xB2)`). Switching fan mode `Custom -> Automatic` (`0x79/0x01 = 0x00`) preserves uploaded values (`0x80`/`0x94`), whereas switching power profiles (`0x79/0x19`) restores floor-rounded factory defaults (`0x7F`/`0x93`, GPU max `99°C`; full table in [../02_hardware_profile.md](../02_hardware_profile.md)).
- **Live RPM / PWM telemetry (`0x0C`):** See [telemetry.md](telemetry.md).

## 4. Windows `AppSettings` Persistence (Reference Only)

| Page | Offset | Len | Layout / Purpose |
| :--- | :--- | :--- | :--- |
| `0x04` | `0x00` | `256` | Header `[0..7]` + 3 x 18-byte curve records at offsets `16` (CPU), `34` (GPU), `52` (Fan3) with LE slopes (repacked to BE for `0x0E` on wake) |
| `0x04` | `0x05` | `1` | Active `FanMode` (`0x00` / `0x01` / `0x06`) |
| `0x04` | `0x07` | `1` | Raw `AUTOMATIC` UI percentage (`0..100`) |
| `0x04` | `0x09` | `1` | `AUX_BOOST` (`0x08`) toggle flag (`0x00` / `0x01`) |
