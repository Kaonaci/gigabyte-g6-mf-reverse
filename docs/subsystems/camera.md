# Camera Power Control

**Setter:** `_DSM` `0x22` (`ret=34`) 

**Getter:** `GCMD 0x06` 

**Status:** Verified via Frida (`CC40.exe` `_0002_2009._0003(int)`), direct hardware USB disconnect test, and `GCMD` diff scanning.

## 1. Setter: `set_camera_enabled` (`0x22`)

Toggles hardware power / USB bus connection of the built-in webcam via the EC.

```python
def set_camera_enabled(enabled: bool) -> int:
    return SetDCHU_Data(command=0x22, buffer=[0x01 if enabled else 0x00, 0x00, 0x00, 0x00], length=4)
```

```text
IN BYTES (cmd = 0x22, inLen = 4, return = 34):
[enabled:1] [reserved-0x00:3]
```

| Offset | Size | Field | Type | Allowed Values |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 1 | `enabled` | `uint8` | `0x00` (OFF), `0x01` (ON) |
| `0x01` | 3 | `reserved` | `uint8[3]` | `00 00 00` |

### Behavior Notes

- **Direct hardware proof:** Calling `SetDCHU_Data(0x22, [0x00], 1)` without `WriteAppSettings` physically disconnected the webcam from the Windows Camera app (trailing bytes are zero-padded to 256 bytes in `_DSM`).
- **Windows duplicate dispatch:** Both `CC40.exe` and `FnKey.exe` send `0x22` on a single UI toggle (one call suffices).
- **Sleep / Resume:** `FnKey.exe` re-applies `0x22` on wake from sleep using `AppSettings(page=1, offset=6)`. Cold-reboot retention is tracked in [../open_questions.md](../open_questions.md).

```text
[CC40.exe] [>] SetDCHU_Data(0x22) inLen=4  IN: 00 00 00 00  -> 34   # Disable
[CC40.exe] [>] SetDCHU_Data(0x22) inLen=4  IN: 01 00 00 00  -> 34   # Enable
```

## 2. Getter: `GCMD 0x06`

Unused by `CC40.exe`, but confirmed active in firmware via `ECMD(0xB8, 0xA1)` bit 0 (gated by `OEM3 & 0x04` and `PDO2 & 0x80`).

| Byte | Field | Values |
| :--- | :--- | :--- |
| `byte[0]` | `state` | `0x00` (OFF), `0x01` (ON), `0x02` (unsupported/locked) |
| `byte[1..3]` | `reserved` | `0x00` |

> On Linux, check `obj->type == ACPI_TYPE_INTEGER` to avoid the Windows `InsydeDCHU.dll` return-`0` error ambiguity. See [../05_hardware_getters_discovery.md](../05_hardware_getters_discovery.md) for captured diffs.

## 3. Windows `AppSettings` Persistence (Reference Only)

| Page | Offset | Len | Values | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `0x01` | `0x06` | `1` | `0x00` / `0x01` | Webcam power state (`CC40.exe`, `FnKey.exe`) |
