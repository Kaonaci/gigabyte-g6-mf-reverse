# Open Questions

Only unresolved questions remain here. Each item is framed as a single concrete verification step for future testing.

### 1. FlexiCharger Retention Across Full Cold Power-Off
- **Subsystem:** [battery.md](subsystems/battery.md)
- **Observed behavior:** Charge thresholds set via `0x04/0x1F` persist across sleep and warm reboot into Linux, but full cold power-off retention has not been isolated.
- **Verification check:** Write a non-default threshold (e.g., `70% / 80%`), shut the laptop down completely, disconnect AC briefly, cold-boot into Linux, and read `GCMD 0x77`.

### 2. Camera Disabled State Retention Across Cold Reboot
- **Subsystem:** [camera.md](subsystems/camera.md)
- **Observed behavior:** `FnKey.exe` re-applies `0x22` on wake from sleep, leaving cold-boot EC behavior unverified.
- **Verification check:** Disable the webcam via `0x22 = 0x00`, perform a full cold power cycle into Linux, and check both `GCMD 0x06` and USB device enumeration (`lsusb`).

### 3. Unmapped Telemetry Bytes `0x0C[0x0A..0x0C]`
- **Subsystem:** [telemetry.md](subsystems/telemetry.md)
- **Observed behavior:** `0x0C[0x0A]` fluctuates dynamically (`0x17..0x85`, non-temperature) and `0x0C[0x0B..0x0C]` remain constant `0x01, 0x01`; `CC40.exe` ignores all three bytes.
- **Verification check:** Inspect `Method (PK0C)` in `dsdt.dsl` to map `BUFF[0x0A..0x0C]` to their exact EC RAM field definitions.

### 4. Hardware Meaning of `GCMD 0x6E`
- **Subsystem:** [05_hardware_getters_discovery.md](05_hardware_getters_discovery.md)
- **Observed behavior:** `GCMD 0x6E` (`ECMD(0xC0, 0x01)`) stayed constant at `0x00002A00` (`byte[1] = 42`) during idle live polling.
- **Verification check:** Inspect `GCMD 0x6E` in `dsdt.dsl` and poll it during sustained CPU/GPU load and AC/battery unplugging to confirm whether `byte[1]` tracks a temperature or power metric.

### 5. Fn Hotkey ACPI Notifications (`Notify` on `\_SB.DCHU` & `GCMD 0x01`)
- **Subsystem:** [04_acpi_dsdt_analysis.md](04_acpi_dsdt_analysis.md), [linux_driver_guide.md](linux_driver_guide.md)
- **Observed behavior:** `\_SB.DCHU` defines event fields (`EVNT`, `EVID`, `HKDR`) and `GCMD 0x01` (excluded from the Windows read-only getter scan as a hotkey event command), but ACPI `Notify` delivery and event codes for hardware `Fn` combos (backlight brightness, fan max, power profile, camera) have not been mapped yet.
- **Verification check:** Inspect `Notify (\_SB.DCHU, ...)` call sites and `GCMD 0x01` in `dsdt.dsl`, then register an ACPI `.notify` callback in a Linux test module and press each `Fn` hotkey while logging the notification code and `GCMD 0x01` return value.