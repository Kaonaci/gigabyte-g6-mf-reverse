# 03. `InsydeDCHU.dll` Static Disassembly (IDA Pro)

> Hex-Rays x86-64 decompilation of all 6 exports in the `InsydeDCHU.dll` build loaded by `CC40.exe` and `FnKey.exe`, proving it is a pure `DeviceIoControl` wrapper over `AcpiBridge.sys` with zero hardware logic.

## 1. Transport Architecture & IOCTLs

Every exported function follows the same 4-step pattern:
1. Open `hObject` via `OpenAcpiDevice()` (`sub_1800023C0` + `CreateFileW` on `\\?\ACPI#CLV0001#1#{86994c74-ad43-4812-b7e7-0c420b5c5fd7}`).
2. Pack caller arguments into a fixed stack or heap buffer.
3. Dispatch a single `DeviceIoControl()` call to `AcpiBridge.sys`.
4. Unpack output (if applicable), free heap memory, and close `hObject`.

Only two IOCTL codes exist in the binary (`CTL_CODE(DeviceType, Function, Method, Access)`):

| IOCTL | DeviceType | Function | Method / Access | Purpose | Exports |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0x322400` | `0x32` (`FILE_DEVICE_ACPI`) | `0x900` | `METHOD_BUFFERED` / `FILE_ANY_ACCESS` | Evaluate ACPI `_DSM` | `SetDCHU_Data`, `SetDCHU_DataEx`, `GetDCHU_Data_Buffer`, `GetDCHU_Data_Integer` |
| `0x32240C` | `0x32` (`FILE_DEVICE_ACPI`) | `0x903` | `METHOD_BUFFERED` / `FILE_ANY_ACCESS` | Access 4096-byte UI cache | `ReadAppSettings`, `WriteAppSettings` |

## 2. Extracted `_DSM` UUID & IOCTL `0x322400` Structures

### `_DSM` UUID (`xmmword_180208658`)

```text
Raw 128-bit constant: 0ADAFC0BD71DBD6AD4BBFFBDC93F224E4h
Mixed-endian UUID:    93f224e4-fbdc-4bbf-add6-db71bdc0afad
```

### Input Buffer (`InsydeDsmInBuffer`, `0x420` = 1056 bytes)

Constructed identically on the stack by all four hardware exports:

```c
#pragma pack(push, 2)
struct InsydeDsmInBuffer {
    uint8_t  Guid[16];          // +0x00: 93f224e4-fbdc-4bbf-add6-db71bdc0afad (Arg0)
    uint32_t RevisionId;        // +0x10: always 0                              (Arg1)
    char     MethodName[4];     // +0x14: "_DSM" (0x4D53445F)
    uint32_t FunctionIndex;     // +0x18: command ID (0x04, 0x0C, 0x67, ...)    (Arg2)
    uint16_t ArgBufferSize;     // +0x1C: 260 (0x0104) = 4B header + 256B data
    // Embedded Windows ACPI_METHOD_ARGUMENT (Arg3):
    uint16_t ArgType;           // +0x1E: 0x0002 (ACPI_METHOD_ARGUMENT_BUFFER)
    uint16_t ArgDataLength;     // +0x20: 0x0100 (256 bytes)
    uint8_t  ArgData[256];      // +0x22: input payload zero-padded to 256 bytes
    uint8_t  Padding[766];      // +0x122..0x41F: zeroed tail
}; // sizeof == 0x420
#pragma pack(pop)
```

> Decompiler note: in Hex-Rays output, the 2-iteration `do { ... } while (v9 != 0)` loop over `_OWORD` (`__int128`) is an MSVC-inlined 256-byte SIMD `memcpy` copying the zero-initialized staging buffer into `ArgData`.

### Output Buffer (`lpOutBuffer`, `0x40C` = 1036 bytes)

Heap-allocated (`HeapAlloc(..., 8, 0x40C)`) and filled by `AcpiBridge.sys` with a standard Windows WDK `ACPI_EVAL_OUTPUT_BUFFER` (variable-length `Argument` entries packed back-to-back, minimum 4-byte `Data` reservation):

```c
struct AcpiMethodArgument {
    uint16_t Type;       // +0x00: 0 = INTEGER, 2 = BUFFER
    uint16_t DataLength; // +0x02: byte length of Data[]
    uint8_t  Data[];     // +0x04: payload (min 4 bytes reserved)
};

struct AcpiEvalOutputBuffer {
    uint32_t Signature;           // +0x00
    uint32_t Length;              // +0x04: total byte size
    uint32_t Count;               // +0x08: number of Argument entries
    AcpiMethodArgument Argument;  // +0x0C: first entry
};

// Advancing across entries:
// cur += 4 + ((arg->DataLength < 4) ? 4 : arg->DataLength);
```

## 3. Export Summary & OEM Bugs

| Export | IOCTL | `ArgData[256]` Input | Output Handling | Return Value | OEM Bugs / Caveats |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `SetDCHU_Data` | `0x322400` | `in_buffer[0..in_len-1]` + zeros | `Type == 0`: read `uint32`; `Type == 2`: discard | `uint32` (`Type == 0`), `cmd` (`Type == 2`), or `0` on error | Frees heap buffer on error |
| `SetDCHU_DataEx` | `0x322400` | `in_buffer[0..in_len-1]` + zeros | `Type == 2`: copy `DataLength` bytes to `out_buffer` | `cmd` (even if `DeviceIoControl` fails); `0` only if `OpenAcpiDevice()` fails | **Off-by-one trailing write** past `out_buffer`; `in_len` passed directly to `memmove` |
| `GetDCHU_Data_Buffer` | `0x322400` | 256 zero bytes | `Type == 2`: copy `DataLength` bytes to `out_buffer` | `cmd`, or `0` on error | **Off-by-one trailing write**; leaks heap buffer & handle on `DeviceIoControl` failure |
| `GetDCHU_Data_Integer` | `0x322400` | 256 zero bytes | `Type == 0`: store `uint32` in `*out_value` | `*out_value`, or `0` on error (ambiguous with valid `0`) | Leaks heap buffer & handle on `DeviceIoControl` failure |
| `ReadAppSettings` | `0x32240C` | Header `(op=0, addr=0, len=0x1000)` | Copy `OutBuffer[256*page + offset]` (`length` bytes) | `4096`, or `0` on error | Non-ACPI UI cache |
| `WriteAppSettings` | `0x32240C` | Header `(op=1, addr, len)` + data | None (`lpOutBuffer = NULL`) | `1`, or `0` on error | Non-ACPI UI cache; returns `1` on `HeapAlloc` failure |

## 4. Notable Implementation Details

- **`OpenAcpiDevice()`:** Resolves the symbolic link via `sub_1800023C0(&FileName)` and calls `CreateFileW(FileName, 0xC0000000, 3, NULL, 3, 0x40000080, NULL)`, setting `dword_1802433B0 = 1` so callers close `hObject` before returning.
- **`SetDCHU_Data` return echo:** Returns `v22[1]` when `Type == 0` (INTEGER) or `cmd` when `Type == 2` (BUFFER), explaining why `0x67` returns `103` and `0x79` returns `121`.
- **`SetDCHU_DataEx` off-by-one bug:**
  - Output length comes solely from `ACPI_METHOD_ARGUMENT.DataLength`. Passing `in_len = 256` with a 4-byte `in_buffer` over-reads 252 bytes.
  - Both `SetDCHU_DataEx` and `GetDCHU_Data_Buffer` execute an extra write after copying `DataLength` bytes:
    ```c
    if ( *(_WORD *)v23 == 2 ) {
        for ( j = 0; j < *((unsigned __int16 *)v23 + 1); *out_buffer++ = *((_BYTE *)v23 + v26 + 4) )
            v26 = j++;
        *out_buffer = *((_BYTE *)v23 + 4); // off-by-one: writes Data[0] at out_buffer[DataLength]
    }
    ```
  - Windows callers (such as `pocs/gcmd_diff_scanner.py`) should allocate >256 bytes (e.g., 512 bytes) for `out_buffer`.
- **`ReadAppSettings` / `WriteAppSettings` (IOCTL `0x32240C`):** Address a flat 4096-byte store via `(page << 8) + offset`. `ReadAppSettings` sends a 12-byte header (`InBuffer[0] = 0`, `InBuffer[1] = 0x10000000` -> `addr=0, len=0x1000`) and slices the 4096-byte response. `WriteAppSettings` stages `in_buffer` on the stack before checking `offset + length + (page << 8) <= 4096`, then sends a `0x1008`-byte request (`uint32_t op=1; uint16_t addr; uint16_t len; uint8_t data[4096]`). Neither touches ACPI or the EC.

**Linux takeaway:** All 4 hardware exports execute the exact same `_DSM` transaction (`RevisionId = 0`) and collapse into a single `acpi_evaluate_dsm()` helper (see [04_acpi_dsdt_analysis.md](04_acpi_dsdt_analysis.md)).
