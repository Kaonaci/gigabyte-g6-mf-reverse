# Power & Performance Profiles

**Setter:** `_DSM` `0x79 / 0x19` (`ret=121`)

**Getters:** `\_SB.PC00.LPCB.EC.CPCM` (recommended), `ECMD 0xD8`, `\_SB.IETM.ODVP[0]`

**Status:** Verified on Windows, static ACPI (`dsdt.dsl`, `ssdt1.dsl`, `ssdt11.dsl`), and natively on Linux (`pocs/dchu_power_profile/`).

## 1. Data Types

```python
enum PowerProfile(uint8):
    QUIET         = 0x00
    POWER_SAVING  = 0x01
    PERFORMANCE   = 0x02
    ENTERTAINMENT = 0x03
    QUIET_PLUS    = 0x04  # Present in CC40.exe (_0002_0003); unsupported / anomalous on G6 MF
```

## 2. Setter: `set_power_profile` (`0x79 / 0x19`)

```python
def set_power_profile(profile: PowerProfile) -> int:
    buf: bytes[4] = [uint8(profile), 0x00, 0x00, 0x19]
    return SetDCHU_Data(command=0x79, buffer=buf, length=4)
```

```text
IN BYTES (cmd = 0x79, inLen = 4, return = 121):
[profile:1] [reserved-0x00:2] [subcmd-0x19:1]
```

| Offset | Size | Field | Type | Values / Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 1 | `profile` | `uint8` | `0x00` Quiet, `0x01` Power Saving, `0x02` Performance, `0x03` Entertainment |
| `0x01` | 2 | `reserved` | `uint8[2]` | `00 00` |
| `0x03` | 1 | `subcmd` | `uint8` | `0x19` |

### Firmware-Side Orchestration (`dsdt.dsl`, `ssdt1.dsl`, `ssdt11.dsl`)

`\_SB_.DCHU.SCMD` `cmd 0x79` `Case (0x19)` (`dsdt.dsl:106584`, guarded by `PSF4 & 0x04` and `Local2 < 0x04`; identical copy in legacy WMI `SCMD` at `dsdt.dsl:96995`) coordinates EC, SMM, CPU power limits, and GPU TGP directly - no separate userspace Intel DTT switch is needed:

- **EC (`0xD8`) & `EC.CPCM`:** Sets `EC.APRD = 1`, sends `ECMD([0x03, 0x00, 0xD8, 0x01, val])` using `APPM = {0x02, 0x03, 0x01, 0x00}` (`Quiet=0x02`, `Power Saving=0x03`, `Performance=0x01`, `Entertainment=0x00`; or `0x04` if `ARGS & 0x40`), and updates `\_SB.PC00.LPCB.EC.CPCM = profile`.
- **SMM:** Triggers `SSMP = 0xC0` (`PRM0 = 0x11`, `PRM1 = profile`, with optional `0x80` from `EC.B15C` and `0x40` from `ARGS & 0x80 && DPTF`, updating `EC.DTTF`).
- **CPU PL1/PL2 & Intel DTT:** Updates `CFGD` (`PPMF & PMPF` for `Performance`, else `PPMF`), `GTFQ` (`PSGT` for `Power Saving`, else `DFGT`), and when `DPTF` is active updates `ODV0` (`~profile & 0x03` when `ARGS & 0xC0 == 0`, exposed via `\_SB.IETM.ODVP`) and emits `Notify (IETM, 0x88)` + `Notify (^^PC00.TCPU, 0x83)`. In `ssdt1.dsl`, `\_SB.PC00.TCPU.PPCC` (`ssdt1.dsl:1170`) swaps `NPCC` CPU power limits (`TFQ1..4`, `TFS1..4`, `TFP1..4`, `TFE1..4` from `dsdt.dsl:6289`) and `\_SB.IETM.PSVT` (`ssdt1.dsl:894`) swaps passive thermal trip points by `EC.CPCM`.
- **GPU TGP / Dynamic Boost (`\_SB.NPCF`):** Copies profile-specific fields (`AMA*`, `AMI*`, `ACB*`, `DCB*`, `ATP*`, `DTP*`) into active `^^PC00.PEG1.PEGP.*` fields (`AMAT`, `AMIT`, `ACBT`, `DCBT`, `ATPP`, `DTPP`), updates `NPCF.CTGP`/`DTGP`/`DBAC`/`DBDC` from `NTCF`, and emits `Notify (NPCF, 0xC0)`, exposed to the NVIDIA driver via `NVDA0820` `_DSM` sub-func#2 (`ssdt11.dsl:1719`).

### Observed Side Effects & Quirks

- **dGPU suspension (`page7[19] = 0x40`):** Selecting `POWER_SAVING` (`0x01`) powers down / suspends the discrete GPU (`0x0C[0x19]` transitions `0x01 -> 0x00`).
- **Fan interaction:** Switching `QUIET -> PERFORMANCE` while `MAXIMUM` fan mode was active lowered speed from ~5600 RPM to ~4200 RPM instead of holding full speed or dropping to idle (exact mechanism tracked in [../open_questions.md](../open_questions.md)). On Windows, `FnKey.exe` writes `0x00` (`AUTOMATIC`) to `AppSettings(page=4, offset=5)` immediately after `0x79/0x19`. Profile switches also restore `0x0D` custom curve slots (`F1T2..F2D3`) to floor-rounded factory defaults (`0x7F`/`0x93`). A Linux driver should reset cached fan mode to `AUTOMATIC` or explicitly re-apply the active fan override after a profile switch.
- **Unsupported `QUIET_PLUS` (`0x04`):** Not exposed in G6 MF UI. Direct testing from `MAXIMUM` caused fans to briefly drop nearly to a stop and ramp back up; do not expose.
- **Disabled performance sub-bits:** `CC40.exe` (`_0003_0003._0006(bool)`) packs `2 | (a << 6) | (b << 7)` behind `page7[16] bit 4`, which is `0` on G6 MF.
- **Windows IPC & resume:** `CC40.exe` (`_0002_0003`) signals `FnKey.exe` via Windows EventLog (`_0002_2002`), and `FnKey.exe` re-applies `0x79/0x19` on wake from sleep. The "Exchanging Panel Refresh Rate" checkbox only writes `AppSettings(page=1, offset=28)` (OS-level display API; out of scope).

### Captured Traffic Examples

```text
# Quiet (0x00) / Power Saving (0x01) / Performance (0x02) / Entertainment (0x03)
[FnKey.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 00 00 00 19  -> 121
[FnKey.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 01 00 00 19  -> 121
[FnKey.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 02 00 00 19  -> 121
[FnKey.exe] [>] SetDCHU_Data(0x79) inLen=4  IN: 03 00 00 19  -> 121
```

## 3. Hardware Getters (ACPI)

No `GCMD` getter exists, and `0x0D[0x0E]` is a strictly one-hot fan/thermal override mask that conflates `Power Saving` and `Entertainment` (`0x02`). Instead, three ACPI getters uniquely distinguish all 4 profiles (verified live on Linux via `pocs/dchu_power_profile/`):

| Profile (`0x79/0x19`) | `\_SB.PC00.LPCB.EC.CPCM` | `ECMD([02, 80, D8, 00..])` `byte[2]` | `\_SB.IETM.ODVP[0]` (`ODV0`) | `0x0D[0x0E]` (one-hot) |
| :--- | :---: | :---: | :---: | :---: |
| `QUIET` (`0x00`) | `0` | `0x02` | `3` | `0x80` |
| `POWER_SAVING` (`0x01`) | `1` | `0x03` | `2` | `0x02` |
| `PERFORMANCE` (`0x02`) | `2` | `0x01` | `1` | `0x08` |
| `ENTERTAINMENT` (`0x03`) | `3` | `0x00` | `0` | `0x02` |

**Linux recommendation:** Read `\_SB.PC00.LPCB.EC.CPCM` via `acpi_evaluate_integer()`. It maps 1-to-1 to `enum PowerProfile` (`0..3`) without extra EC transactions or `PATM` contention.

## 4. Windows `AppSettings` Persistence (Reference Only)

| Page | Offset | Len | Layout | Operations | Purpose |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x01` | `0x01` | `1` | `[profile:1]` (`0x00..0x03`) | Read / Write | Active `PowerProfile` |
| `0x01` | `0x10` | `1` | `[profile:1]` (`0x00..0x03`) | Write (`FnKey.exe`) | Requested target profile |
| `0x01` | `0x1C` | `1` | `[enabled:1]` (`0x00`/`0x01`) | Write (`CC40`) / Read (`FnKey`) | Panel refresh rate checkbox |
| `0x01` | `0x23` | `1` | `[busy:1]` (`0x00`/`0x01`) | Write (`FnKey`) / Read (`CC40`) | Transition busy flag during `Power Saving` |
| `0x04` | `0x05` | `1` | `[mode:1]` (`0x00`) | Write (`FnKey`) / Read (`CC40`) | Cross-subsystem fan mode reset |
