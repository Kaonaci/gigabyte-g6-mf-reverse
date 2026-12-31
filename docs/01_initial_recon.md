# 01. Pre-Dynamic Reconnaissance

> Static and runtime triage of the OEM `.cab` package, `DCHUService.exe`, `CC40.exe`, `KBLED.dll`, and legacy WMI (`\_SB.WMI.WMBB`) that established `InsydeDCHU.dll` as the live capture boundary. Tools: `diec`, `ilspycmd`, `dnSpy`, `Procmon`, `iasl`.

## 1. OEM Driver Package & `DCHUService.exe`

Unpacking the OEM `.cab` driver archives revealed `DefaultComponent/DCHUService.exe` (DCHU = Declarative, Componentized, Hardware Universal Support Apps), identified by `diec` as a signed 64-bit `.NET` CLR 4.0 executable:

```text
$ diec driver_disas/DefaultComponent/DCHUService.exe
PE64
    Linker: Microsoft Linker
    Library: .NET Framework(CLR 4.0.30319)
    Sign tool: Windows Authenticode(2.0)[PKCS #7]
```

Decompilation (`ilspycmd -p -o dchu_src DCHUService.exe`) exposed three namespaces:

```text
dchu_src/
├── DCHUService/   (DCHU.cs, DebugLog.cs, Program.cs, Service1.cs)
├── HotkeyService/ (Talk2Wmi.cs)
└── Toolkit/       (ApplicationLoader.cs)
```

Key artifacts extracted:
1. **Legacy WMI wrapper (`HotkeyService/Talk2Wmi.cs`):** Calls WMI methods (`SetKBLED`, `BIOS_special_feature_list`, `GetWhiteLedKB`, `GetChargingStatus`) and logs `^`-delimited IPC strings to Windows EventLog (e.g., `"s^w_arg" + arg2 + "^" + data`).
2. **`InsydeDCHU.dll` P/Invoke imports (`DCHUService/DCHU.cs`):** Confirmed native imports for `GetDCHU_Data_Integer`, `SetDCHU_Data`, `ReadAppSettings`, and `WriteAppSettings`.
3. **Kernel bridge device interface (`DCHUService/DCHU.cs`, `DoEventWork`):** Exposed the ACPI Hardware ID (`CLV0001`) and Windows device interface GUID:
   ```csharp
   private static Guid DEVINTERFACE_ACPI_BRIDGE = new Guid("86994c74-ad43-4812-b7e7-0c420b5c5fd7");
   IntPtr intPtr = CreateFile("\\\\?\\ACPI#CLV0001#1#{86994c74-ad43-4812-b7e7-0c420b5c5fd7}", ...);
   ```

## 2. Live Process Verification (`Procmon` & `dnSpy`)

Monitoring Windows 11 with `Procmon` during Control Center UI operations isolated the active execution path:

| Process | Activity During UI Operations | Loaded `InsydeDCHU.dll` | Role on G6 MF |
| :--- | :--- | :--- | :--- |
| `DCHUService.exe` | Idle (no UI-triggered traffic) | 5-export build (`DriverStore`) | Inactive legacy path (`Talk2Wmi.cs` unused) |
| `CC40.exe` | Active; queries `CLV0001` device class GUID | 6-export build (`FnKey\CC40\`) | Primary UI controller (fans, LEDs, battery, camera, telemetry) |
| `FnKey.exe` | Active on profile switches, camera, hotkeys, resume | 6-export build (`FnKey\`) | Dispatches power profiles via EventLog IPC and restores state on wake |

`Procmon` captured `CC40.exe` querying the exact `CLV0001` device class GUID found in `DCHU.cs`:

```text
HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\DeviceClasses\{86994c74-ad43-4812-b7e7-0c420b5c5fd7}
```

## 3. Evaluation of `KBLED.dll` & Legacy WMI (`\_SB.WMI.WMBB`)

- **`KBLED.dll` (`ilspycmd`):** Searching for `acpi` yielded only an unused flag (`CC/Support_BIT.cs:219: public bool ACPIBridge_Load_Default = false;`). `CC/InsydeDriver.cs` showed general OEM structures, but the broader codebase was heavily obfuscated and mixed support for numerous unrelated Clevo chassis.
- **ACPI WMI (`\_SB.WMI.WMBB`):** Cross-referencing `Talk2Wmi.cs` with `dsdt.dsl` and community Clevo projects showed `WMBB` dispatches commands (`0x0D`, `0x67`, `0x79`) into legacy `SCMD`/`GCMD` handlers with similar 32-bit packing (e.g., `0x[zone:2][blue:2][red:2][green:2]` for `0x67`), but mixes branches for other Clevo models and is bypassed by Control Center 4.0.

**Result:** Protocol capture targeted the live `InsydeDCHU.dll` export boundary across `CC40.exe`, `FnKey.exe`, and `DCHUService.exe` via multi-process Frida instrumentation (`pocs/hook.py` + `pocs/hook.js`), followed by IDA Pro disassembly ([03_insyde_dchu_ida.md](03_insyde_dchu_ida.md)) and DSDT verification ([04_acpi_dsdt_analysis.md](04_acpi_dsdt_analysis.md)).
