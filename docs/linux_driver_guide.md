# Linux Kernel Driver Implementation Guide

Consolidated implementation contract for a native Linux platform/ACPI driver targeting the Gigabyte G6 MF (`CLV0001`). Every interface below is verified against disassembled firmware ASL (`dsdt.dsl` / `ssdt*.dsl`) and live Windows/Linux hardware tests.

## 1. ACPI Binding & Transport

- **ACPI Hardware ID:** `CLV0001` (`\_SB.DCHU`, `_UID = 1`).
- **`_STA` verification:** Returns `0x0F` (`15`) out of the box on Linux (`(PSF0 & 0x80) != 0` and `OSYS >= 0x07DC`, satisfied by default Linux ACPICA `_OSI` without boot parameters). Bind with `acpi_device_id = { {"CLV0001", 0}, {} }`.
- **Single `_DSM` transport:** All 4 hardware functions of Windows `InsydeDCHU.dll` collapse into `acpi_evaluate_dsm()` with:
  - `handle`: `ACPI_HANDLE(dev)`
  - `guid`: `GUID_INIT(0x93f224e4, 0xfbdc, 0x4bbf, 0xad, 0xd6, 0xdb, 0x71, 0xbd, 0xc0, 0xaf, 0xad)`
  - `rev`: `0`
  - `func`: command ID (`0x04`, `0x06`, `0x0C`, `0x0D`, `0x0E`, `0x22`, `0x67`, `0x77`, `0x79`)
  - `argv4`: `ACPI_TYPE_PACKAGE` (`count = 1`) wrapping a 256-byte zero-padded `ACPI_TYPE_BUFFER` (proven via `DerefOf (Arg2 [Zero])` in `PK04` and `SCMD`, verified live on Linux).
- **Firmware serialization:** `\_SB.DCHU._DSM` acquires `^^PC00.LPCB.EC.PATM` with a 100 ms timeout (`0x0064`) around every command. Serialize driver `_DSM` calls with an internal mutex as well.

### Verified Reference Helper

Validated live on Linux in `pocs/dchu_power_profile/dchu_profile_poc.c` and `pocs/dchu_fan/dchu_fan_poc.c`:

```c
#include <linux/acpi.h>
#include <linux/uuid.h>

static const guid_t insyde_dchu_guid =
	GUID_INIT(0x93f224e4, 0xfbdc, 0x4bbf,
		  0xad, 0xd6, 0xdb, 0x71, 0xbd, 0xc0, 0xaf, 0xad);

static union acpi_object *dchu_dsm_call(acpi_handle handle,
					u64 command,
					const u8 *in_buf,
					size_t in_len)
{
	u8 payload[256] = { 0 };
	union acpi_object buf_arg;
	union acpi_object pkg_arg;

	if (in_buf != NULL && in_len > 0) {
		if (in_len > sizeof(payload)) {
			in_len = sizeof(payload);
		}
		memcpy(payload, in_buf, in_len);
	}

	buf_arg.type = ACPI_TYPE_BUFFER;
	buf_arg.buffer.length = sizeof(payload);
	buf_arg.buffer.pointer = payload;

	pkg_arg.type = ACPI_TYPE_PACKAGE;
	pkg_arg.package.count = 1;
	pkg_arg.package.elements = &buf_arg;

	return acpi_evaluate_dsm(handle, &insyde_dchu_guid, 0, command, &pkg_arg);
}
```

## 2. Subsystem & State Synchronization Matrix

| Feature | Setter (`_DSM`) | Hardware Getter | Recommended Linux Subsystem | Probe / Resume Strategy |
| :--- | :--- | :--- | :--- | :--- |
| **Power Profile** (4 modes) | `0x79` / `0x19` (`ret=121`) | `\_SB.PC00.LPCB.EC.CPCM` (`0..3`) | `platform_profile` | Read `EC.CPCM` on probe; cache & re-apply on `.resume` |
| **Fan Mode** (Auto / Max / Custom) | `0x79` / `0x01` (`ret=121`) | `0x0D[0x0E]` (one-hot mask via `ECMD 0xD7`) | `hwmon` (`pwm1_enable` / sysfs) | Read `0x0D[0x0E]` on probe; cache & re-apply on `.resume` |
| **Automatic Fan Duty** (`0..100%`) | `0x79` / `0x0E` (`ret=121`) | `\_SB.PC00.LPCB.EC.GFOF` or `ec_read(0xE7)` | `hwmon` / platform sysfs | Read `EC.GFOF` on probe; cache & re-apply on `.resume` |
| **Custom Fan Curves** (CPU & GPU) | `0x0E` (`256B`, `ret=20`) | `0x0D[0x12..0x15]` (CPU), `0x0D[0x1A..0x1D]` (GPU) | `hwmon` / platform sysfs | Read `0x0D` on probe; cache & re-upload on `.resume` |
| **Live Telemetry** (RPM, PWM, Temps, Batt, dGPU) | - (read-only) | `0x0C` (`256B`, active `0x00..0x19`, `ret=12`) | `hwmon` (RPM, PWM, temps) | Poll on sysfs read (optional short cache TTL) |
| **Keyboard Backlight** (Brightness, RGB, Power) | `0x67` (`0xF4`, `0xF0..0xF2`, `0xE0`, `ret=103`) | **None** (confirmed static + dynamic) | `leds` (`led_classdev_mc`) | Initialize defaults / software cache; re-apply on `.resume` |
| **Keyboard Timers & Boot Override** | `0x79` / `0x18`, `0x79` / `0x1E` (`ret=121`) | **None** (confirmed static + dynamic) | LED class sysfs attributes | Cache in driver memory; re-apply on `.resume` |
| **Battery Charge Limits** (FlexiCharger) | `0x04` / `0x1F` (`ret=4`) | `GCMD 0x77` (`enabled \| start<<8 \| stop<<16`) | `battery_hook_register` | Read `GCMD 0x77` on probe; firmware retains across sleep/warm reboot |
| **Webcam Power Toggle** | `0x22` (`ret=34`) | `GCMD 0x06` (`0`=OFF, `1`=ON, `2`=locked) | Platform sysfs attribute | Read `GCMD 0x06` on probe; cache & re-apply on `.resume` |

## 3. Direct ACPI & EC RAM Access Notes

Two hardware getters live outside `_DSM` (`GCMD`/`CC30`) and were validated live on Linux:

- **Power Profile (`\_SB.PC00.LPCB.EC.CPCM`):** Read via `acpi_evaluate_integer()`. Returns `0..3` matching `enum PowerProfile` 1-to-1 without issuing an EC transaction or contending with `PATM` (prefer this over calling `\_SB.PC00.LPCB.EC.ECMD` `0xD8` directly).
- **Automatic Fan Duty (`\_SB.PC00.LPCB.EC.GFOF` / EC RAM `0xE7`):** Read via `acpi_evaluate_integer("\\_SB.PC00.LPCB.EC.GFOF", ...)` or `ec_read(0xE7, &val)`. Returns the raw `0x00..0xFF` duty byte and is not overwritten when switching to `Maximum` or `Custom` mode.

## 4. Mandatory Safety Invariants & Firmware Quirks

- **Division-by-zero guard on fan RPM (`0x0C`):** Fans remained spinning in all observed states, so a stopped-fan `raw` counter was never captured; driver code **must** return `0` when `raw == 0` before computing `2156220 / raw`.
- **Custom fan curve invariants (`0x0E`):** Enforce `45 < T1 < T2 < 100` and `28 <= P1 <= P2 <= 100` before computing Q12.4 slopes to avoid division-by-zero or negative/underflowing slopes. Firmware accepts values outside `CC40.exe`'s tighter GUI bounds verbatim without clamping.
- **`0x0E` does not activate `Custom` mode:** Uploading curves via `0x0E` writes `F1T2..F2D3` in EC RAM without changing `0x0D[0x0E]`. Explicitly send `0x79/0x01 = 0x06` to engage `Custom` mode.
- **Curve persistence asymmetry:** Switching fan mode `Custom -> Automatic` (`0x79/0x01 = 0x00`) leaves uploaded `F1T2..F2D3` bytes intact, whereas switching power profiles (`0x79/0x19`) restores firmware floor-rounded factory defaults (`0x7F`/`0x93`).
- **`0x0D[0x0E]` is strictly one-hot:** Fan overrides (`Maximum` `0x10`, `Custom` `0x04`, `AUX_BOOST` `0x40`) overwrite the power-profile bit (`Quiet` `0x80`, `Performance` `0x08`, `Automatic` `0x02`), and `Entertainment` / `Power Saving` share `0x02`. Always use `EC.CPCM` - never `0x0D[0x0E]` - to read the active power profile. Decode `0x40` defensively in `0x0D[0x0E]`, but do not expose `AUX_BOOST` as a user mode.
- **Power profile switch interacts with active fan mode:** `0x79/0x19` natively orchestrates EC `0xD8`, SMM, Intel DTT (`PPCC`/`PSVT`/`ODV0`), and NVIDIA `NPCF` TGP limits, and also alters active fan speeds (Windows `FnKey.exe` resets UI fan mode to `Automatic` immediately afterward). After a profile switch, either reset cached fan mode to `Automatic` or re-apply the user's fan override explicitly.
- **Keyboard commit & 7-bit GRB ordering (`0x67`):** `kb_type = 0x06` expects `[G >> 1, R >> 1, B >> 1, zone]` broadcast to zones `0xF0`, `0xF1`, `0xF2`, followed by power/commit `01 B0 07 E0` (`07 00 00 E0` for OFF). Do **not** emit `0x67/0xF6` (unused lightbar channel).
- **Return-value checking on Linux:** Check `obj->type == ACPI_TYPE_INTEGER` (or `ACPI_TYPE_BUFFER`) directly; unlike Windows `InsydeDCHU.dll`, Linux ACPICA cleanly distinguishes errors (`NULL` / wrong type) from valid `0` values (such as `GCMD 0x06` camera OFF).

## 5. Explicitly Out of Scope / Excluded Features

Do **not** implement or expose the following in a Linux driver:

- **`AppSettings` (`ReadAppSettings` / `WriteAppSettings`, IOCTL `0x32240C`):** Windows user-mode persistence and IPC cache only.
- **`InsydeDCHU.dll` off-by-one trailing write:** Windows DLL bug; not part of ACPI firmware.
- **Unsupported / anomalous commands on G6 MF:**
  - `QUIET_PLUS` (`0x79/0x19` = `0x04`): anomalous fan drop/ramp behavior.
  - `AUX_BOOST` (`0x79/0x01` = `0x08`) and `0x79/0x22`: no idle effect on 2-fan G6 MF.
  - Dynamic keyboard effects (`0x04/0x3F`): tested and produces no visible effect on `kb_type = 0x06`.
  - Features disabled in capability table (`0x04/0x08` bytes `0x10..0x19`, except `0x13 = 0x40`): GPU MUX (`0x04/0x15..0x16`), 10-point fan curves (`0x04/0x28..0x2B`), 4-zone RGB (`0x04/0x2C`), manual CPU PL1/PL2/PL4 (`0x04/0x44`), and performance sub-bits (`page7[16] bit 4 == 0`).
- **OS-handled controls:** Touchpad toggle (`Fn+F1`, HID/`libinput`), panel refresh rate toggle (display API), raw EDID (`0x04/0x0C`, DRM/KMS), and low-priority desktop/rfkill toggles (`0x04/0x18..0x19`, `0x13`, `0x79/0x1A`).
