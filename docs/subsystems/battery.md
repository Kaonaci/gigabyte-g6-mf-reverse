# Battery Charging Control (FlexiCharger)

**Setter:** `_DSM` `0x04 / 0x1F` (`ret=4`, write-only)

**Getter:** `GCMD 0x77`

**Status:** Verified via Frida (`CC40.exe` `_0002_2009._0003()`), direct threshold tests, and `GCMD` diff scanning.

## 1. Setter: `set_battery_charge_limit` (`0x04 / 0x1F`)

All three UI modes (`Maximum` = disabled, `Recommended` `70%/80%`, `Custom`) map to this single command.

```python
def set_battery_charge_limit(enabled: bool, start_pct: uint8, stop_pct: uint8) -> int:
    # Constraints: start_pct < stop_pct, 0 < start_pct <= 95, stop_pct <= 100
    in_buf: bytes[4] = [0x1F, 0x01 if enabled else 0x00, start_pct, stop_pct]
    # On Windows, allocate >256 bytes for out_buf to absorb InsydeDCHU.dll's off-by-one write bug.
    return SetDCHU_DataEx(command=0x04, in_buffer=in_buf, in_length=len(in_buf), out_buffer=bytearray(512))
```

```text
IN BYTES (cmd = 0x04, in_length = 4 or 256 zero-padded, return = 4):
[subcmd-0x1F:1] [enabled:1] [start_pct:1] [stop_pct:1]
```

| Offset | Size | Field | Type | Allowed Values / Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 1 | `subcmd` | `uint8` | `0x1F` |
| `0x01` | 1 | `enabled` | `uint8` | `0x00` (disabled / charge to 100%), `0x01` (enabled) |
| `0x02` | 1 | `start_pct` | `uint8` | Arbitrary integer % accepted (e.g., `0x46` = 70%, `0x5F` = 95%) |
| `0x03` | 1 | `stop_pct` | `uint8` | Arbitrary integer % accepted (e.g., `0x50` = 80%, `0x64` = 100%) |

### Behavior & Constraints

- **Arbitrary percentages:** Firmware accepts arbitrary integer percentages, not just `CC40.exe`'s GUI presets (`start: {40,50,60,70,80,95}`, `stop: {60,70,80,90,100}`; default `Custom` = `95/100`, fixed `Recommended` = `70/80`).
- **Disabled state (`enabled = 0x00`):** `CC40.exe` still passes the previous `start_pct`/`stop_pct` bytes (`5f 64`), which hardware ignores.
- **Persistence:** Adjusting thresholds does not trigger `WriteAppSettings`, and `FnKey.exe` does not re-send `0x04/0x1F` on wake from sleep. Thresholds survive sleep and warm reboot into Linux (cold power-off retention tracked in [../open_questions.md](../open_questions.md)).
- **Windows DLL safety:** `CC40.exe` zero-pads `in_buf` to 256 bytes with `in_length = 256`; never pass `in_length = 256` with a 4-byte buffer (over-reads 252 bytes; see [../03_insyde_dchu_ida.md](../03_insyde_dchu_ida.md)). `out_buffer` remains all `0x00`.

### Captured Traffic Examples

```text
# Maximum (disabled; payload: 1f 00 5f 64)
[CC40.exe] [>] SetDCHU_DataEx(0x4) inLen=256  IN: 1f 00 5f 64 00 ...  -> 4

# Recommended (enabled, 70% / 80%; payload: 1f 01 46 50)
[CC40.exe] [>] SetDCHU_DataEx(0x4) inLen=256  IN: 1f 01 46 50 00 ...  -> 4

# Custom (enabled, 70% / 90%; payload: 1f 01 46 5a)
[CC40.exe] [>] SetDCHU_DataEx(0x4) inLen=256  IN: 1f 01 46 5a 00 ...  -> 4
```

## 2. Getter: `GCMD 0x77`

Unused by `CC40.exe`, but confirmed active in firmware (`(BAEE >> 1) | (BSCP << 8) | (BTCP << 16)` in `\_SB_.DCHU.GCMD`).

```text
OUT BYTES (cmd = 0x77, uint32_le):
[enabled:1] [start_pct:1] [stop_pct:1] [reserved-0x00:1]
```

| Offset | Bits | Field | Observed Values |
| :--- | :--- | :--- | :--- |
| `0x00` | `0..7` | `enabled` | `0x00` (disabled), `0x01` (enabled) |
| `0x01` | `8..15` | `start_pct` | Charge start % (`0x46`=70%, `0x5F`=95%, `0x61`=97%) |
| `0x02` | `16..23` | `stop_pct` | Charge stop % (`0x50`=80%, `0x64`=100%) |
| `0x03` | `24..31` | `reserved` | `0x00` |

See [../05_hardware_getters_discovery.md](../05_hardware_getters_discovery.md) for captured diff logs.

## 3. Windows `AppSettings` Persistence (Reference Only)

| Page | Offset | Len | Values | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `0x01` | `0x2E` | `1` | `0x00` Maximum, `0x01` Recommended, `0x02` Custom | Selected UI preset (`ChargePresetUI`) |
