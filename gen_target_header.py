#!/usr/bin/env python3
"""
gen_target_header.py - Generate a per-build IonStack target.h

IonStack preload builds are parameterized by a target header
(src/targets/<project>/target.h) that contains kernel-symbol offsets plus
kernel-struct layout constants. The symbol offsets vary between firmware
builds; the struct layout constants are stable across the 5.10 kernels used
by Quest 3 / Quest 3S (kernels of similar versions are likely to work
without re-adaptation, see README).

This script bakes the freshly resolved symbol offsets (from the ionstack.conf
emitted by gen_ionstack_config.py) into a copy of the template target.h and
writes the result to src/targets/{incremental}-{device}/target.h so the
preload is self-contained (no ionstack.conf needed at runtime).

Usage:
    python3 gen_target_header.py \
        --conf ionstack.conf \
        --template src/targets/52168470043600520-eureka/target.h \
        --device eureka \
        --incremental 52168470043600520 \
        --output src/targets/52168470043600520-eureka/target.h
"""

import argparse
import re
import sys
from pathlib import Path

# Mapping: ionstack.conf key -> target.h macro name
CONF_TO_MACRO = {
    "kimage_text_base": "KIMAGE_TEXT_BASE_DEFAULT",

    "random_misc_fops_off": "RANDOM_MISC_FOPS_OFF",
    "ashmem_misc_fops_off": "ASHMEM_MISC_FOPS_OFF",
    "ashmem_fops_off": "ASHMEM_FOPS_OFF",
    "ashmem_ioctl_off": "ASHMEM_IOCTL_OFF",
    "ashmem_compat_ioctl_off": "ASHMEM_COMPAT_IOCTL_OFF",
    "ashmem_mmap_off": "ASHMEM_MMAP_OFF",
    "ashmem_open_off": "ASHMEM_OPEN_OFF",
    "ashmem_release_off": "ASHMEM_RELEASE_OFF",
    "ashmem_show_fdinfo_off": "ASHMEM_SHOW_FDINFO_OFF",
    "ashmem_read_iter_off": "ASHMEM_READ_ITER_OFF",
    "configfs_read_file_off": "CONFIGFS_READ_FILE_OFF",
    "configfs_write_bin_file_off": "CONFIGFS_WRITE_BIN_FILE_OFF",
    "copy_splice_read_off": "COPY_SPLICE_READ_OFF",
    "noop_llseek_off": "NOOP_LLSEEK_OFF",

    "init_task_off": "INIT_TASK_OFF",
    "init_uts_ns_off": "INIT_UTS_NS_OFF",
    "empty_zero_page_off": "EMPTY_ZERO_PAGE_OFF",
    "root_task_group_off": "ROOT_TASK_GROUP_OFF",
    "selinux_blob_sizes_off": "SELINUX_BLOB_SIZES_OFF",
    "selinux_enforcing_off": "SELINUX_ENFORCING_OFF",
    "security_hook_heads_off": "SECURITY_HOOK_HEADS_OFF",
    "kmalloc_caches_off": "KMALLOC_CACHES_OFF",
    "anon_pipe_buf_ops_off": "ANON_PIPE_BUF_OPS_OFF",

    "slide_random_boot_id_data_off": "SLIDE_RANDOM_BOOT_ID_DATA_OFF",
    "slide_sysctl_bootid_off": "SLIDE_SYSCTL_BOOTID_OFF",
    "slide_loggers_0_1_off": "SLIDE_LOGGERS_0_1_OFF",
    "slide_nfulnl_logger_off": "SLIDE_NFULNL_LOGGER_OFF",
}

MACRO_LINE_RE = re.compile(
    r'^(?P<prefix>\s*#define\s+)(?P<name>[A-Za-z0-9_]+)(?P<rest>\s+.*)$'
)
COMMENT_TARGET_RE = re.compile(r'^\s*\*\s+.*target offsets\s*$')
COMMENT_AUTO_RE = re.compile(r'^\s*\*\s+Auto-generated.*$')
COMMENT_BASE_RE = re.compile(r'^\s*\*\s+KIMAGE_TEXT_BASE:.*$')
ENDIF_RE = re.compile(r'^\s*#endif\s*$')


def parse_conf(path: Path) -> dict:
    """Parse the simple key = value (hex/dec) ionstack.conf format."""
    conf = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, _, val = line.partition('=')
        key = key.strip()
        val = val.split('#', 1)[0].strip()
        if not key or not val:
            continue
        try:
            conf[key] = int(val, 0)
        except ValueError:
            print(f"[!] ignoring non-integer value for '{key}': {val}",
                  file=sys.stderr)
    return conf


def fmt_hex(value: int, suffix: str = 'ULL') -> str:
    return f"0x{value:x}{suffix}"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--conf', required=True,
                    help='ionstack.conf produced by gen_ionstack_config.py')
    ap.add_argument('--template', required=True,
                    help='template target.h carrying stable struct offsets')
    ap.add_argument('--device', required=True, choices=('eureka', 'panther'),
                    help='device codename: eureka = Quest 3, panther = Quest 3S')
    ap.add_argument('--incremental', required=True,
                    help='build incremental number')
    ap.add_argument('--output', required=True, help='output target.h path')
    args = ap.parse_args()

    conf = parse_conf(Path(args.conf))
    macro_to_conf = {v: k for k, v in CONF_TO_MACRO.items()}

    # eureka = Quest 3, panther = Quest 3S (informational only)
    variant_prefix = {'eureka': 'eureka_q3', 'panther': 'panther_q3s'}[args.device]
    variant_label = f"{variant_prefix}_{args.incremental}"
    fingerprint = (f"google/{args.device}/{args.device}:17/RELEASE/"
                   f"{args.incremental}:user/release-keys")

    template_lines = Path(args.template).read_text().splitlines()
    out_lines = []
    seen = set()
    replaced = set()

    for line in template_lines:
        m = MACRO_LINE_RE.match(line)
        if m:
            name = m.group('name')
            seen.add(name)
            if name == 'BUILD_VARIANT_LABEL':
                out_lines.append(f'{m.group("prefix")}{name} "{variant_label}"')
                replaced.add(name)
                continue
            if name == 'BUILD_FINGERPRINT':
                out_lines.append(f'{m.group("prefix")}{name} "{fingerprint}"')
                replaced.add(name)
                continue
            conf_key = macro_to_conf.get(name)
            if conf_key and conf_key in conf:
                out_lines.append(
                    f'{m.group("prefix")}{name} {fmt_hex(conf[conf_key])}')
                replaced.add(name)
                continue
            out_lines.append(line)
            continue
        if COMMENT_TARGET_RE.match(line):
            out_lines.append(f' * {args.incremental}-{args.device} target offsets')
            continue
        if COMMENT_AUTO_RE.match(line):
            out_lines.append(
                ' * Auto-generated by gen_target_header.py from ionstack.conf '
                '(GitHub Actions)')
            continue
        if COMMENT_BASE_RE.match(line) and 'kimage_text_base' in conf:
            out_lines.append(
                f' * KIMAGE_TEXT_BASE: {fmt_hex(conf["kimage_text_base"], "")}')
            continue
        out_lines.append(line)

    # Defensive: append any conf-backed macros the template lacks,
    # inserted just before the trailing #endif when present.
    missing = [macro for macro, conf_key in CONF_TO_MACRO.items()
               if macro not in seen and conf_key in conf]
    if missing:
        block = [f'#define {m} {fmt_hex(conf[CONF_TO_MACRO[m]])}' for m in missing]
        idx = next((i for i, l in enumerate(out_lines) if ENDIF_RE.match(l)),
                   None)
        if idx is not None:
            out_lines = out_lines[:idx] + block + out_lines[idx:]
        else:
            out_lines += block

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text('\n'.join(out_lines) + '\n')

    print(f"[*] Wrote {output_path}")
    print(f"[*] BUILD_VARIANT_LABEL = \"{variant_label}\"")
    print(f"[*] BUILD_FINGERPRINT  = \"{fingerprint}\"")
    print(f"[*] Overridden macros  : {len(replaced)}")
    for macro, conf_key in CONF_TO_MACRO.items():
        if macro in replaced:
            print(f"    {macro:32s} = {fmt_hex(conf[conf_key])}  ({conf_key})")
    if missing:
        print(f"[*] Appended missing macros: {', '.join(missing)}")

    missing_conf = [k for k in CONF_TO_MACRO if k not in conf]
    if missing_conf:
        print(f"[!] WARNING: conf keys not found (template values kept): "
              f"{', '.join(missing_conf)}", file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
