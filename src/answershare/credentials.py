"""Find API keys without ever printing or storing them.

Order: an environment variable (for example from a local .env you never commit), then the
operating system's credential store. On Windows that is Credential Manager, read with
the built-in CredRead call, so no extra package is needed. Save a key there yourself with:

    cmdkey /generic:AnswerShare/gemini /user:gemini /pass
"""

from __future__ import annotations

import os
import sys


def _windows_generic_credential(target: str) -> str | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    cred_read = advapi32.CredReadW
    cred_read.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(CREDENTIAL)),
    ]
    cred_read.restype = wintypes.BOOL
    cred_free = advapi32.CredFree
    cred_free.argtypes = [ctypes.c_void_p]

    CRED_TYPE_GENERIC = 1
    pcred = ctypes.POINTER(CREDENTIAL)()
    if not cred_read(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
        return None
    try:
        size = pcred.contents.CredentialBlobSize
        blob = ctypes.string_at(pcred.contents.CredentialBlob, size)
    finally:
        cred_free(pcred)
    # cmdkey stores the secret as UTF-16; other tools may store UTF-8.
    for enc in ("utf-16-le", "utf-8"):
        try:
            value = blob.decode(enc).strip("\x00").strip()
        except UnicodeDecodeError:
            continue
        if value and value.isprintable():
            return value
    return None


def get_key(env_names: tuple[str, ...], store_target: str) -> str | None:
    for name in env_names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return _windows_generic_credential(store_target)


def gemini_key() -> str | None:
    return get_key(("GEMINI_API_KEY", "GOOGLE_API_KEY"), "AnswerShare/gemini")


def has_gemini_key() -> bool:
    return bool(gemini_key())
