# GemmaHarnessBeta VM Test Plan

Host detected: `qemu-system-x86_64`, `qemu-img`, and `/dev/kvm` are available.
ISOs live in `~/Downloads/ISO`.

## Recommended Test Matrix

1. **Windows 10 Lightweight (`tiny10 x64 23h2.iso`)** — Primary target.
   - Install Python 3.12+ (add to PATH).
   - Copy/clone `GemmaHarnessBeta` into `C:\GemmaHarnessBeta`.
   - Launch `gharness.cmd` and verify banner, ANSI colors, `/help`, and `/demo`.
   - Run `python tools\verify_beta.py --fast`.
2. **Windows 11 Lightweight (`tiny11_2311_x64.iso`)** — Secondary target.
   - Repeat `gharness.cmd` + `python tools\verify_beta.py --full`.
3. **Clean Linux Fresh Clone (`alpine-standard-3.22.2-x86.iso` or `lubuntu-24.04.3-desktop-amd64.iso`)**
   - Verify zero reliance on `/home/tanay`, live SQLite DBs, or `backups/`.
   - Run `./gharness`, `/demo` twice, and `python3 tools/verify_beta.py --full`.

## Quick QEMU Disk Creation (Example)

```bash
mkdir -p ~/vm_lab
qemu-img create -f qcow2 ~/vm_lab/tiny10.qcow2 25G
qemu-system-x86_64 -enable-kvm -m 4096 -smp 4 -cpu host \
  -drive file=~/vm_lab/tiny10.qcow2,format=qcow2 \
  -cdrom ~/Downloads/ISO/"tiny10 x64 23h2.iso" -boot d
```

## Pass Criteria Before Public Release

- `tools/verify_beta.py --full` exits `0` on Linux AND Windows VM.
- `/demo` runs twice cleanly with `CALC42=True`, `REF_DIFF=True`, `DBG=False`.
- Zero tracebacks, zero leftover temp files, zero `.sqlite`/`.bak` in git.
