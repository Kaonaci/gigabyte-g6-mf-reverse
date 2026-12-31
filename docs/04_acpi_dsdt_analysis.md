# 04. ACPI DSDT Analysis (`\_SB.DCHU` / `CLV0001`)

> Disassembly of firmware ACPI tables (`acpidump -b && iasl -d dsdt.dat ssdt*.dat`) proving the `_DSM` contract, `PATM` EC mutex locking, `Arg3` `Package{Buffer(256)}` unpacking, and live Linux kernel validation.

## 1. Device Discovery & `_STA` Verification

Searching `dsdt.dsl` for UUID `93f224e4-fbdc-4bbf-add6-db71bdc0afad` located `Method (_DSM, 4, Serialized)` inside `\_SB.DCHU` (`dsdt.dsl:101519`):

```asl
Scope (_SB)
{
    Device (DCHU)
    {
        Name (_HID, "CLV0001")
        Name (_UID, One)
        // Internal state fields: INDX, EVNT, EVID, HKDR, C601..C604, C701..C705, C801..C805, C007, C008

        Method (_INI, 0, NotSerialized) { HKDR = Zero }

        Method (_STA, 0, NotSerialized)
        {
            If ((((PSF0 & 0x80) == Zero) || (OSYS < 0x07DC)))
            {
                Return (Zero)
            }
            Return (0x0F)
        }
```

- `_STA` requires `(PSF0 & 0x80) != 0` (BIOS DCHU enabled) and `OSYS >= 0x07DC` (Windows 8+, automatically met by Linux ACPICA default `_OSI`).
- Live Linux verification:
  ```bash
  $ cat /sys/bus/acpi/devices/CLV0001:*/status
  15
  ```
  Status `15` (`0x0F`) confirms `CLV0001` is present, enabled, visible, and functioning without boot flags.

## 2. `_DSM` Synchronization & Dispatch Table

`Method (_DSM, 4, Serialized)` validates `Arg0`, acquires `^^PC00.LPCB.EC.PATM` with a 100 ms (`0x0064`) timeout, dispatches on `Arg2`, and releases `PATM`:

```asl
If ((Arg0 == ToUUID ("93f224e4-fbdc-4bbf-add6-db71bdc0afad")))
{
    Local1 = Acquire (^^PC00.LPCB.EC.PATM, 0x0064)
    If ((Local1 == Zero))
    {
        Switch (Arg2)
        {
            // Dispatches to CPKG / OCWR / CC30 / GCMD / SCMD
        }
        Release (^^PC00.LPCB.EC.PATM)
        Return (0x80000002)
    }
}
```

| Target Method | Command IDs (`Arg2`) | Role |
| :--- | :--- | :--- |
| `CPKG` | `0x02` | Auxiliary package command (unused in G6 MF traces) |
| `OCWR` | `0x03` | Overclocking write (unused on G6 MF) |
| `CC30` | `0x04, 0x07, 0x0C, 0x0D, 0x0E, 0x11` | Control Center 3.0+ buffer dispatcher (`PK04`, `PK07`, `PK0C`, `PK0D`, `PK0E`, `PK11`) |
| `GCMD` | 35 commands (`0x01, 0x05, 0x06, 0x08..0x0A, 0x10, 0x12, 0x32..0x34, 0x38..0x39, 0x3B..0x3F, 0x41..0x43, 0x45, 0x51..0x52, 0x60, 0x62..0x64, 0x6E..0x71, 0x73, 0x77, 0x7A`) | Integer getters & legacy commands (`0x06`, `0x77` active; `0x12`, `0x73` buffers) |
| `SCMD` | 39 commands (`0x13, 0x14, 0x1D, 0x1F..0x22, 0x26..0x27, 0x2A, 0x2C, 0x31, 0x46..0x4A, 0x4C, 0x4E..0x4F, 0x55..0x57, 0x5A..0x5B, 0x5E, 0x65..0x6D, 0x74..0x76, 0x79`) | Hardware setters (`0x22`, `0x67`, `0x79`, etc.) |

- Unrecognized `Arg2` values return `0x80000002` (`INVALID_PARAMETER`).
- Two additional UUIDs at the bottom of `_DSM` (`0b6d7934-1eb5-453e-5825-d945072a45aa` and `6076ef27-160e-4686-35e5-924a50b4deaa`) are stubs returning `0x80000002`.

## 3. `Arg3` Unpacking Proof (`Package{Buffer(256)}`)

`_DSM` and `CC30` forward `Arg3` unmodified (as `Arg2` in sub-methods). Both `PK04` and `\_SB_.DCHU.SCMD` unpack `Arg2 [Zero]` via `DerefOf`:

- **`PK04` (`dsdt.dsl:101740`, `CC30` branch):**
  ```asl
  Name (ARGP, Buffer (0x0100) { 0x00 })
  CreateByteField (ARGP, Zero, R000)
  ARGP = DerefOf (Arg2 [Zero])
  Switch (R000)
  ```
- **`\_SB_.DCHU.SCMD` (`dsdt.dsl:105292`, active setter branch - distinct from legacy WMI `SCMD` at line `95818` which reads `Arg2` as an integer):**
  ```asl
  Name (ARGP, Buffer (0x0100) { 0x00 })
  Name (ARGS, Zero)
  ARGP = DerefOf (Arg2 [Zero])
  CreateField (ARGP, Zero, 0x20, BINT)
  ARGS = BINT
  ```

Therefore, `Arg3` passed to `acpi_evaluate_dsm()` **must** be an `ACPI_TYPE_PACKAGE` of count `1` whose sole element is a 256-byte (`0x0100`) `ACPI_TYPE_BUFFER`.

## 4. Live Linux Kernel Verification

The reference C helper (`dchu_dsm_call()` in [linux_driver_guide.md](linux_driver_guide.md)) was verified directly on the Gigabyte G6 MF using two out-of-tree Linux kernel PoC modules:

- **`pocs/dchu_power_profile/dchu_profile_poc.c`:**
  - Executed `0x79/0x19` across all 4 power profiles (`0x00..0x03`); every call returned `ACPI_TYPE_INTEGER = 121` (`0x79`).
  - Verified synchronous state updates across `\_SB.PC00.LPCB.EC.CPCM` (`0..3`), `ECMD 0xD8` (`0x02, 0x03, 0x01, 0x00`), `\_SB.IETM.ODVP[0]` (`3..0`), and `0x0D[0x0E]`.
- **`pocs/dchu_fan/dchu_fan_poc.c`:**
  - Executed `0x79/0x01` (`Automatic`, `Maximum`, `Custom`) and `0x79/0x0E` (`0%`, `10%`, `50%`); every call returned `121`.
  - Executed `0x0E` (custom CPU/GPU curve upload); returned `ACPI_TYPE_INTEGER = 20` (`0x14`).
  - Verified `0x0D` (`ACPI_TYPE_BUFFER`) readback of mode mask `0x0E` and exact uploaded `P1`/`P2` bytes (`0x12..0x15`, `0x1A..0x1D`), plus `\_SB.PC00.LPCB.EC.GFOF` and `ec_read(0xE7)` readback (`0x00 -> 0x1A -> 0x80 -> 0x00`).
