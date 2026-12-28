from pathlib import Path
import ctypes

root = Path(__file__).resolve().parent.parent.parent
dll = ctypes.CDLL(str(root / "bin" / "GetProcessName.dll"))

dll.GetProgramList.argtypes = [
    ctypes.POINTER(ctypes.c_int)
]

dll.GetProgramList.restype = ctypes.POINTER(
    ctypes.c_wchar_p

)

dll.FreeProgramList.argtypes = [
    ctypes.POINTER(ctypes.c_wchar_p),
    ctypes.c_int
]

dll.FreeProgramList.restype = None

def getProcesslist() -> list[str]:
    len_ptr = ctypes.c_int()
    program_list = dll.GetProgramList(ctypes.byref(len_ptr))
    len_value = len_ptr.value
    result = []
    for i in range(len_value):
        result.append(program_list[i])
    dll.FreeProgramList(program_list, len_value)
    return result

if __name__ == "__main__":
    process_list = getProcesslist(dll)
    for process in process_list:
        print(process)