import logging
import os
import shutil
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path

import mozdevice

logger = logging.getLogger(__name__)
AVD_NAME = "webcompat"
EMULATOR_LOG = Path("/tmp/android-emulator.log")
DEVICE_SERIAL = "emulator-5554"
BOOT_TIMEOUT = 300
BOOT_POLL = 5


def available() -> bool:
    return (
        shutil.which("emulator") is not None
        and shutil.which("adb") is not None
        and os.access("/dev/kvm", os.R_OK | os.W_OK)
    )


class AndroidError(Exception):
    """Raised when the emulator or a browser on it doesn't reach the expected state."""


def device() -> mozdevice.ADBDevice:
    """Return this process's handle to the emulator.

    ADBDeviceFactory keeps one ADBDevice per serial, so repeated calls are
    cheap. The first call in a process waits for ``sys.boot_completed``.
    """
    return mozdevice.ADBDeviceFactory(
        device=DEVICE_SERIAL,
        device_ready_retry_wait=BOOT_POLL,
        device_ready_retry_attempts=BOOT_TIMEOUT // BOOT_POLL,
    )


@cache
def launcher_activity(package: str) -> str:
    """Resolve a package's launcher activity; ``am start -p`` can't resolve Fenix's."""
    output = device().shell_output(
        "cmd package query-activities --components "
        "-a android.intent.action.MAIN -c android.intent.category.LAUNCHER "
        f"-p {package}"
    )
    for line in output.split():
        if line.startswith(f"{package}/"):
            return line.removeprefix(f"{package}/")
    raise AndroidError(f"No launcher activity found for {package}: {output.strip()}")


def start_app(package: str, url: str | None = None) -> None:
    """Launch an app or bring it to the foreground, optionally at a URL."""
    device().launch_application(
        package,
        launcher_activity(package),
        "android.intent.action.VIEW"
        if url is not None
        else "android.intent.action.MAIN",
        url=url,
        fail_if_running=False,
        grant_runtime_permissions=False,
    )


def wait_for_boot(
    process: subprocess.Popen, timeout: int = BOOT_TIMEOUT
) -> mozdevice.ADBDevice:
    """Block until adb lists the emulator, then until it finishes booting."""
    host = mozdevice.ADBHost()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # Fail fast if the emulator crashed. mozdevice would otherwise
        # wait the full timeout for a device that will never appear.
        if process.poll() is not None:
            raise AndroidError(
                f"emulator exited with {process.returncode} before booting"
            )
        if any(
            d["device_serial"] == DEVICE_SERIAL and d["state"] == "device"
            for d in host.devices()
        ):
            # Create the device now so mozdevice switches adb to root
            # before any port forwards exist; that switch would drop them.
            emulator_device = device()
            logger.info("emulator booted")
            return emulator_device
        time.sleep(BOOT_POLL)
    raise AndroidError(f"emulator was not listed by adb within {timeout}s")


@contextmanager
def emulator(logcat: Path | None = None) -> Iterator[mozdevice.ADBDevice]:
    """Run the emulator from the AVD created in the Docker image, and stop it on exit."""
    # Start adb before the emulator. adb creates its key on first start, and
    # the emulator only accepts adb connections from keys present at boot.
    mozdevice.ADBHost().start_server()
    cmd = [
        "emulator",
        "-avd",
        AVD_NAME,
        "-no-boot-anim",
        "-no-snapshot",
        "-accel",
        "on",
        "-gpu",
        "swiftshader",
        "-camera-back",
        "emulated",
        "-camera-front",
        "emulated",
    ]
    logger.info("starting emulator %s", AVD_NAME)
    with EMULATOR_LOG.open("w") as log:
        process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
    emulator_device = None
    try:
        try:
            emulator_device = wait_for_boot(process)
        except Exception:
            logger.error(
                "Emulator log tail:\n%s",
                EMULATOR_LOG.read_text(errors="replace")[-4000:],
            )
            raise
        yield emulator_device
    finally:
        if (
            logcat is not None
            and emulator_device is not None
            and process.poll() is None
        ):
            try:
                logcat.write_text("\n".join(emulator_device.get_logcat()))
            except (mozdevice.ADBError, mozdevice.ADBTimeoutError, OSError) as e:
                logger.warning("Could not save logcat: %s", e)
        process.terminate()
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
