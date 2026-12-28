"""Use the same execution mode for simulator processes and their Darwin children."""
import os
import shutil


def dxrun_command(inner, env):
    # As in run.sh, only an explicit DXTRAP requests the unpatched QEMU
    # mode. INIX_DXTRAP tells the caller where the plugin lives.
    plugin = os.environ.get("DXTRAP")
    system = os.uname()
    env.pop("DXRUN_QEMU_PLUGIN", None)
    if not plugin and system.sysname == "Linux" and system.machine in ("aarch64", "arm64"):
        env.pop("DXRUN_QEMU", None)
        return inner

    name = os.environ.get("QEMU") or "qemu-aarch64"
    # The guest has a separate PATH. Resolve the host command before
    # replacing the environment, including for exec and posix_spawn.
    qemu = shutil.which(name)
    qemu = os.path.abspath(qemu) if qemu else name
    cpu = os.environ.get("DXRUN_QEMU_CPU") or "neoverse-n2,pauth-impdef=on"
    env.update(DXRUN_QEMU=qemu, DXRUN_QEMU_CPU=cpu, QEMU_LD_PREFIX="/")
    prefix = [qemu, "-cpu", cpu]
    tb_size = env.get("DXRUN_QEMU_TB_SIZE") or os.environ.get("QEMU_TB_SIZE")
    if tb_size:
        env["DXRUN_QEMU_TB_SIZE"] = tb_size
        prefix += ["-tb-size", tb_size]
    if plugin:
        plugin = os.path.abspath(plugin)
        env.update(DXRUN_QEMU_PLUGIN=plugin, DXRUN_NOPATCH="1")
        prefix += ["-plugin", plugin]
    return prefix + inner
