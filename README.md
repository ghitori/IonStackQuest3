> **由 AI 改造**：本仓库在原始 IonStack Quest3 exploit 基础上，由 AI 辅助完成可靠性修复与工程化改造（详见 [`FIXES.md`](FIXES.md)）。

# IonStack exploit for Meta Quest 3

Root exploit for Meta Quest 3, adapted from IonStack (CVE-2026-43499) in [CyberMeowfia](https://github.com/NebuSec/CyberMeowfia).

# Use at your own risk!!!


## Device Info

| Item | Value |
|------|-------|
| Device | Meta Quest 3 |
| Architecture | aarch64 |
| Kernel | `Linux localhost 5.10.240-g69827d40d782 #1 SMP PREEMPT Mon Jun 1 13:01:51 PDT 2026 aarch64 Toybox` |
| Incremental | `52168470043600520` |
| mm_struct | order-2 |

Kernels of similar versions are likely to work without re-adaptation.

## Update
Meta has fixed CVE-2026-43499 in Quest 3 incremental build [`52345320040100520`](https://github.com/facebookincubator/oculus-linux-kernel/commit/ab1c46013e3f279a9d033a1c3cf0542c1d32d46c) and Quest 3s incremental build [`3697600032300610`](https://github.com/facebookincubator/oculus-linux-kernel/commit/6d15b6aa864d26f742466c66ad3c2929b15ba786). Devices running these builds or later are no longer vulnerable to this exploit.

## Usage

### 1. Obtain ionstack.conf

#### Pre-adapted version

If your kernel version matches the device info above, skip ionstack.conf.

#### Unadapted version (auto build via GitHub Actions)

If your firmware version differs, run the `Build IonStack Preload & Release` workflow — it downloads the matching firmware, auto-generates the kernel symbol offsets, builds the `preload` binary, and publishes it as a GitHub Release.

1. **Fork this repository.**
2. **Get your device's incremental number** via adb:
   ```sh
   adb shell getprop ro.build.version.incremental
   ```
3. **Run the Action** in your fork with:
   - `device`: `eureka` (Quest 3) or `panther` (Quest 3S)
   - `incremental`: the number from step 2

   The Action resolves the firmware URL automatically (no manual download needed):

   | Device | Codename | Firmware URL |
   |--------|----------|--------------|
   | Quest 3 | `eureka` | `https://files.cocaine.trade/firmware/meta/Quest%203/q3_{incremental}.zip` |
   | Quest 3S | `panther` | `https://files.cocaine.trade/firmware/meta/Quest%203S/q3s_{incremental}.zip` |

   (Advanced: `rom_url` can override the firmware URL, `base_address` overrides the kernel base.)

4. **Download the Release:** when the run finishes, a GitHub Release named `{incremental}-{device}` (e.g. `52168470043600520-eureka`) is created automatically, containing the `preload` binary, `ionstack.conf`, and the generated `target.h`.

### 2. Obtain preload

#### Option A: Download from Releases

Download the precompiled `preload` binary from the [Releases](../../releases) page — look for the release named `{incremental}-{device}` (e.g. `52168470043600520-eureka`) and download the `preload-{incremental}-{device}` asset.

#### Option B: Build from source

Requires Android NDK. The recommended version is:
```
https://dl.google.com/android/repository/android-ndk-r29-linux.zip
```

After installing the NDK, build from the project directory:
```sh
make
```

### 3. Deploy and run

Push files to the device and execute:

```sh
# Create the working directory and push preload
adb shell mkdir -p /data/local/tmp/quest3su
adb push preload /data/local/tmp/quest3su/

# Push ionstack.conf only if the preload was built for a different build
# (a release from the Action is self-contained for its {incremental}-{device};
# skip this step otherwise)
adb push ionstack.conf /data/local/tmp/quest3su/

# Make executable and run
adb shell chmod +x /data/local/tmp/quest3su/preload
adb shell /data/local/tmp/quest3su/preload

# Run one or more commands as root, in order (same semantics as `su -c`):
adb shell /data/local/tmp/quest3su/preload -c "id"
adb shell "/data/local/tmp/quest3su/preload -c 'id' -c 'pm list packages -3'"
adb shell "/data/local/tmp/quest3su/preload -c 'getprop ro.build.version.incremental' -c 'id' -c 'whoami'"

# Optional. If you want to run commands like pm directly in root shell without root manager.
runcon u:r:shell:s0 /system/bin/sh
```

If everything works, you should get a root shell.

## Notes

- Do NOT modify any system partition, especially do not run any manager install commands. This can brick your device.
- Running the exploit may cause the Quest to hang. If this happens, long-press the power button to force reboot.
- The exploit has the highest success rate right after boot. A fresh reboot is recommended before running.



## Credits

- [CyberMeowfia](https://github.com/NebuSec/CyberMeowfia) — original IonStack (CVE-2026-43499) exploit
- [@zhuowei/cheese](https://github.com/zhuowei/cheese) — key adaptation info
- [kernelsnitch](https://github.com/lukasmaar/kernelsnitch) — kernel module
- [@ptrpaws/cocaine.trade](https://github.com/ptrpaws/cocaine.trade) — firmware links
