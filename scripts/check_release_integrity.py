"""Read the effective Windows file label; never infer it from icacls' exit code."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path


def inspect_label(path: Path) -> dict:
    if os.name != "nt":
        raise OSError("Windows integrity labels require Windows")
    path = Path(path).resolve(strict=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    advapi.GetNamedSecurityInfoW.argtypes = [W.LPWSTR, ctypes.c_int, W.DWORD,
                                            pointer, pointer, pointer,
                                            ctypes.POINTER(pointer), ctypes.POINTER(pointer)]
    advapi.GetNamedSecurityInfoW.restype = W.DWORD
    advapi.GetAce.argtypes = [pointer, W.DWORD, ctypes.POINTER(pointer)]
    advapi.GetAce.restype = W.BOOL
    advapi.GetSidSubAuthorityCount.argtypes = [pointer]
    advapi.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    advapi.GetSidSubAuthority.argtypes = [pointer, W.DWORD]
    advapi.GetSidSubAuthority.restype = ctypes.POINTER(W.DWORD)
    kernel.LocalFree.argtypes = [pointer]
    kernel.LocalFree.restype = pointer

    class ACL(ctypes.Structure):
        _fields_ = [("revision", ctypes.c_ubyte), ("reserved", ctypes.c_ubyte),
                    ("size", W.WORD), ("count", W.WORD), ("reserved2", W.WORD)]

    sacl, descriptor = pointer(), pointer()
    status = advapi.GetNamedSecurityInfoW(str(path), 1, 0x10, None, None, None,
                                         ctypes.byref(sacl), ctypes.byref(descriptor))
    if status:
        raise ctypes.WinError(status)
    try:
        labels = []
        if sacl:
            count = ctypes.cast(sacl, ctypes.POINTER(ACL)).contents.count
            for index in range(count):
                ace = pointer()
                if not advapi.GetAce(sacl, index, ctypes.byref(ace)):
                    raise ctypes.WinError(ctypes.get_last_error())
                header = ctypes.cast(ace, ctypes.POINTER(ctypes.c_ubyte))
                if header[0] != 0x11:  # SYSTEM_MANDATORY_LABEL_ACE_TYPE
                    continue
                sid = pointer(ace.value + 8)
                sub_count = advapi.GetSidSubAuthorityCount(sid)[0]
                if not sub_count:
                    raise ValueError("Invalid integrity label")
                labels.append((advapi.GetSidSubAuthority(sid, sub_count - 1)[0], bool(header[1] & 0x10)))
        if len(labels) > 1:
            raise ValueError("Ambiguous integrity labels")
        # Windows treats an object without an explicit mandatory label as Medium.
        rid, inherited = labels[0] if labels else (8192, False)
        return {"file": path.name, "integrity_rid": rid, "inherited": inherited,
                "direct_launch_supported": rid >= 8192}
    finally:
        if descriptor:
            kernel.LocalFree(descriptor)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--delivery", choices=("direct", "archive", "isolated-test"), default="direct")
    args = parser.parse_args()
    result = inspect_label(args.file)
    result["delivery"] = args.delivery
    result["ok"] = result["direct_launch_supported"] or args.delivery != "direct"
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
