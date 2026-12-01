"""Windows-user-bound storage for one-time workstation setup (DPAPI)."""
import ctypes
from ctypes import wintypes
import json
import os


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def crypt(content, decrypt=False):
    if os.name != "nt":
        raise OSError("Persistent credentials require Windows or environment variables.")
    buffer = ctypes.create_string_buffer(content)
    source = Blob(len(content), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    function = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError("Windows could not access the saved credentials.")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


def load_credentials(folder):
    try:
        stored = json.loads(crypt((folder / "credentials.bin").read_bytes(), decrypt=True))
        return {"key": str(stored.get("key", "")), "secret": str(stored.get("secret", ""))}
    except (OSError, ValueError):
        return {"key": "", "secret": ""}


def save_credentials(folder, credentials):
    if os.name == "nt":
        temporary = folder / "credentials.tmp"
        temporary.write_bytes(crypt(json.dumps(credentials).encode()))
        temporary.replace(folder / "credentials.bin")
