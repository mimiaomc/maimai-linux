#!/usr/bin/env python3
"""
Download and extract the official Unity 2018.4.7f1 (b9a993fd1334) Linux Playback Support
(linux64_withgfx_nondevelopment_mono) directly from Unity's official CDN.

Only extracts the required linux64_withgfx_nondevelopment_mono runtime files from the
official macOS TargetSupportInstaller .pkg (standard xar + gzip + POSIX odc cpio),
requiring only Python 3's standard library (no 7z/xar/cpio needed).

Note: Unity runtime files are proprietary to Unity Technologies and subject to
Unity's license terms. This repository does not host or redistribute Unity binaries.
"""
import argparse
import gzip
import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zlib

UNITY_VERSION = "2018.4.7f1"
UNITY_CHANGESET = "b9a993fd1334"
PKG_FILENAME = f"UnitySetup-Linux-Support-for-Editor-{UNITY_VERSION}.pkg"
PKG_URL = (
    f"https://download.unity3d.com/download_unity/{UNITY_CHANGESET}/"
    f"MacEditorTargetInstaller/{PKG_FILENAME}"
)
PKG_MD5 = "a936a7bdc463b424ec8042fd8a24fadf"
PKG_SIZE = 276715549

TARGET_SUBDIR = "Variations/linux64_withgfx_nondevelopment_mono/"


def file_md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(url: str, dst: str) -> None:
    tmp = dst + ".part"
    curl = shutil.which("curl")
    if curl:
        cmd = [curl, "-fL", "--retry", "3", "-C", "-", "--progress-bar", "-o", tmp, url]
        res = subprocess.run(cmd)
        if res.returncode != 0:
            raise RuntimeError(f"curl failed with exit code {res.returncode}")
        os.replace(tmp, dst)
        return

    print(f"[*] Downloading via Python urllib: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "maimai-linux-installer/1.0"})
    with urllib.request.urlopen(req) as resp, open(tmp, "wb") as out:
        total = int(resp.headers.get("Content-Length", "0") or "0")
        done = 0
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total > 0:
                pct = done * 100.0 / total
                print(f"\r    {done / (1024*1024):.1f} / {total / (1024*1024):.1f} MiB ({pct:.1f}%)", end="", flush=True)
    if total > 0:
        print()
    os.replace(tmp, dst)


def find_payload_range(pkg_path: str):
    with open(pkg_path, "rb") as f:
        hdr = f.read(28)
        if len(hdr) < 28:
            raise ValueError("Invalid .pkg: truncated xar header")
        magic, hdr_sz, _ver, toc_comp_len, _toc_uncomp_len, _csum = struct.unpack(">4sHHQQI", hdr)
        if magic != b"xar!":
            raise ValueError(f"Invalid .pkg: expected xar! magic, got {magic!r}")
        f.seek(hdr_sz)
        toc_xml = zlib.decompress(f.read(toc_comp_len))
        heap_off = hdr_sz + toc_comp_len

    root = ET.fromstring(toc_xml)
    for elem in root.iter("file"):
        if elem.findtext("name") == "Payload":
            data = elem.find("data")
            if data is not None:
                off = int(data.findtext("offset"))
                ln = int(data.findtext("length"))
                return heap_off + off, ln
    raise ValueError("Payload entry not found in .pkg xar TOC")


class BoundedReader(io.RawIOBase):
    def __init__(self, f, start: int, length: int):
        self._f = f
        self._f.seek(start)
        self._rem = length

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if self._rem <= 0:
            return b""
        if size < 0 or size > self._rem:
            size = self._rem
        data = self._f.read(size)
        self._rem -= len(data)
        return data

    def readinto(self, b) -> int:
        data = self.read(len(b))
        n = len(data)
        b[:n] = data
        return n


def read_exact(stream, n: int) -> bytes:
    chunks = []
    rem = n
    while rem > 0:
        c = stream.read(rem)
        if not c:
            raise EOFError("Unexpected EOF while reading cpio Payload")
        chunks.append(c)
        rem -= len(c)
    return b"".join(chunks)


def skip_exact(stream, n: int) -> None:
    rem = n
    while rem > 0:
        c = stream.read(min(rem, 1024 * 1024))
        if not c:
            raise EOFError("Unexpected EOF while skipping cpio entry")
        rem -= len(c)


def extract_linux_mono_from_pkg(pkg_path: str, out_dir: str) -> str:
    payload_off, payload_len = find_payload_range(pkg_path)
    target_root = os.path.join(out_dir, "Variations", "linux64_withgfx_nondevelopment_mono")
    os.makedirs(target_root, exist_ok=True)

    extracted = 0
    with open(pkg_path, "rb") as raw_f:
        bounded = BoundedReader(raw_f, payload_off, payload_len)
        with gzip.GzipFile(fileobj=bounded, mode="rb") as gz:
            while True:
                hdr = read_exact(gz, 76)
                if hdr[:6] != b"070707":
                    raise ValueError(f"Unsupported cpio header magic: {hdr[:6]!r} (expected b'070707')")
                mode = int(hdr[18:24], 8)
                namesize = int(hdr[59:65], 8)
                filesize = int(hdr[65:76], 8)

                name_raw = read_exact(gz, namesize)
                name = name_raw.rstrip(b"\x00").decode("utf-8", "replace")
                if name == "TRAILER!!!":
                    break

                idx = name.find(TARGET_SUBDIR)
                if idx == -1:
                    if filesize > 0:
                        skip_exact(gz, filesize)
                    continue

                rel = name[idx + len(TARGET_SUBDIR):].lstrip("/")
                if not rel or ".." in rel.split("/"):
                    if filesize > 0:
                        skip_exact(gz, filesize)
                    continue

                dst = os.path.join(target_root, rel)
                ftype = mode & 0o170000
                if ftype == 0o040000:  # directory
                    os.makedirs(dst, exist_ok=True)
                    if filesize > 0:
                        skip_exact(gz, filesize)
                elif ftype == 0o120000:  # symlink
                    link_target = read_exact(gz, filesize).decode("utf-8", "replace")
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    if os.path.lexists(dst):
                        os.unlink(dst)
                    os.symlink(link_target, dst)
                    extracted += 1
                else:  # regular file
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    rem = filesize
                    with open(dst, "wb") as out_f:
                        while rem > 0:
                            chunk = gz.read(min(rem, 1024 * 1024))
                            if not chunk:
                                raise EOFError(f"Unexpected EOF extracting {rel}")
                            out_f.write(chunk)
                            rem -= len(chunk)
                    os.chmod(dst, mode & 0o777)
                    extracted += 1

    player = os.path.join(target_root, "LinuxPlayer")
    if not os.path.isfile(player):
        raise RuntimeError(f"Extraction finished ({extracted} items) but LinuxPlayer was not found in {target_root}")
    print(f"[+] Extracted {extracted} items to {target_root}")
    return target_root


def main() -> int:
    parser = argparse.ArgumentParser(
        description=f"Fetch & extract Unity {UNITY_VERSION} Linux Playback Support from Unity CDN."
    )
    parser.add_argument(
        "-o", "--out-dir",
        default=os.path.join(os.path.expanduser("~"), ".cache", "maimai-linux", f"unity-{UNITY_VERSION}-linux"),
        help="Output directory for extracted Variations/linux64_withgfx_nondevelopment_mono",
    )
    parser.add_argument(
        "--cache-dir",
        default=os.path.join(os.path.expanduser("~"), ".cache", "maimai-linux"),
        help="Cache directory for the downloaded Unity .pkg archive",
    )
    parser.add_argument(
        "--pkg",
        default="",
        help="Use an already-downloaded local .pkg file instead of downloading",
    )
    parser.add_argument(
        "--keep-pkg",
        action="store_true",
        help="Keep the downloaded .pkg in cache-dir after extraction (default: keep in cache-dir)",
    )
    args = parser.parse_args()

    target_root = os.path.join(args.out_dir, "Variations", "linux64_withgfx_nondevelopment_mono")
    if os.path.isfile(os.path.join(target_root, "LinuxPlayer")) and \
       os.path.isfile(os.path.join(target_root, "Data", "MonoBleedingEdge", "x86_64", "libmonobdwgc-2.0.so")):
        print(f"[=] Unity {UNITY_VERSION} Linux Playback Support already extracted at: {target_root}")
        return 0

    if args.pkg:
        pkg_path = os.path.abspath(args.pkg)
        if not os.path.isfile(pkg_path):
            print(f"[!] Error: specified .pkg not found: {pkg_path}", file=sys.stderr)
            return 1
    else:
        os.makedirs(args.cache_dir, exist_ok=True)
        pkg_path = os.path.join(args.cache_dir, PKG_FILENAME)
        need_dl = True
        if os.path.isfile(pkg_path) and os.path.getsize(pkg_path) == PKG_SIZE:
            print(f"[*] Verifying cached {pkg_path}...")
            if file_md5(pkg_path) == PKG_MD5:
                print("[+] Cached Unity package MD5 verified.")
                need_dl = False
            else:
                print("[!] Cached package MD5 mismatch, re-downloading...")
                os.remove(pkg_path)

        if need_dl:
            print(f"[*] Downloading Unity {UNITY_VERSION} Linux Build Support (~264 MiB) from official Unity CDN...")
            print(f"    URL: {PKG_URL}")
            print("    Note: Unity runtime binaries are proprietary to Unity Technologies (subject to Unity license).")
            download_file(PKG_URL, pkg_path)
            print("[*] Verifying MD5 checksum...")
            actual = file_md5(pkg_path)
            if actual != PKG_MD5:
                print(f"[!] MD5 mismatch! expected={PKG_MD5} actual={actual}", file=sys.stderr)
                return 1
            print(f"[+] MD5 verified: {actual}")

    print(f"[*] Extracting {TARGET_SUBDIR} from {pkg_path}...")
    extract_linux_mono_from_pkg(pkg_path, args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
