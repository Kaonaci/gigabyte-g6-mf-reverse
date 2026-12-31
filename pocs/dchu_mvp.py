import ctypes
from ctypes import c_int, c_uint8, POINTER, byref
from pathlib import Path

DLL_PATH = Path(__file__).with_name("InsydeDCHU.dll")

# Use CDLL if the DLL uses cdecl on x86; on x64 Windows WinDLL and CDLL are equivalent
dll = ctypes.WinDLL(str(DLL_PATH))

dll.SetDCHU_Data.argtypes = [c_int, POINTER(c_uint8), c_int]
dll.SetDCHU_Data.restype = c_int

dll.SetDCHU_DataEx.argtypes = [c_int, POINTER(c_uint8), c_int, POINTER(c_uint8)]
dll.SetDCHU_DataEx.restype = c_int

dll.GetDCHU_Data_Integer.argtypes = [c_int, POINTER(c_int)]
dll.GetDCHU_Data_Integer.restype = c_int

dll.GetDCHU_Data_Buffer.argtypes = [c_int, POINTER(c_uint8)]
dll.GetDCHU_Data_Buffer.restype = c_int

dll.ReadAppSettings.argtypes = [c_int, c_int, c_int, POINTER(c_uint8)]
dll.ReadAppSettings.restype = c_int

dll.WriteAppSettings.argtypes = [c_int, c_int, c_int, POINTER(c_uint8)]
dll.WriteAppSettings.restype = c_int


LOGGING_STATE = True

def log(output: str) -> None:
    if LOGGING_STATE:
        print(output)

def set_dchu(cmd: int, payload: bytes) -> int:
    buf = (c_uint8 * len(payload))(*payload)
    log(f"SetDCHU_Data({cmd}, {buf}, {len(payload)})")
    ret = dll.SetDCHU_Data(cmd, buf, len(payload))
    return ret


def set_dchu_ex(
    cmd: int,
    payload: bytes,
    in_length: int | None = None,
    out_length: int = 256,
) -> tuple[int, bytes]:
    actual_in_len = len(payload) if in_length is None else in_length
    if actual_in_len < 0 or actual_in_len > 256:
        raise ValueError(f"in_length must be in 0..256, got {actual_in_len}")
    if out_length < 0:
        raise ValueError(f"out_length must be >= 0, got {out_length}")
    if len(payload) > actual_in_len:
        raise ValueError(
            f"payload length ({len(payload)}) exceeds in_length ({actual_in_len})"
        )
    # Zero-pad input buffer to actual_in_len so memmove never reads past allocation
    in_buf = (c_uint8 * actual_in_len)()
    for i, b in enumerate(payload):
        in_buf[i] = b
    # Over-allocate output buffer to absorb InsydeDCHU.dll's off-by-one trailing write
    alloc_out_len = max(out_length, 512)
    out_buf = (c_uint8 * alloc_out_len)()
    log(f"SetDCHU_DataEx({cmd}, {in_buf}, {actual_in_len}, {out_buf})")
    ret = dll.SetDCHU_DataEx(cmd, in_buf, actual_in_len, out_buf)
    return ret, bytes(out_buf[:out_length])


def get_dchu_int(cmd: int) -> tuple[int, int]:
    val = c_int(0)
    log(f"GetDCHU_Data_Integer({cmd}, {byref(val)}) // ref({val})")
    ret = dll.GetDCHU_Data_Integer(cmd, byref(val))
    return ret, val.value


def get_dchu_buffer(cmd: int, length: int = 512) -> tuple[int, bytes]:
    out_buf = (c_uint8 * length)()
    log(f"GetDCHU_Data_Buffer({cmd}, {out_buf})")
    ret = dll.GetDCHU_Data_Buffer(cmd, out_buf)
    return ret, bytes(out_buf)


def read_settings(page: int, offset: int, length: int) -> bytes:
    buf = (c_uint8 * length)()
    log(f"ReadAppSettings({page}, {offset}, {length}, {buf})")
    dll.ReadAppSettings(page, offset, length, buf)
    return bytes(buf)


def write_settings(page: int, offset: int, data: bytes) -> int:
    buf = (c_uint8 * len(data))(*data)
    log(f"WriteAppSettings({page}, {offset}, {len(data)}, {buf})")
    return dll.WriteAppSettings(page, offset, len(data), buf)


if __name__ == "__main__":
    pass
