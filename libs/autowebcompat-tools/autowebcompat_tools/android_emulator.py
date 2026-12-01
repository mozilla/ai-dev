import logging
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


class AndroidError(Exception):
    """Raised when the emulator or a device operation fails."""


def device() -> mozdevice.ADBDevice:
    """Return the mozdevice object for running adb commands on the emulator.

    mozdevice creates it on the first call and returns the same object after
    that. Creating it waits until Android has finished booting.
    """
    return mozdevice.ADBDeviceFactory(
        device=DEVICE_SERIAL,
        device_ready_retry_wait=BOOT_POLL,
        device_ready_retry_attempts=BOOT_TIMEOUT // BOOT_POLL,
    )


@cache
def launcher_activity(package: str) -> str:
    """Return the activity that opens when the app's icon is tapped.

    Fenix can't be started by package name alone, so we need its activity.
    """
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
    """Wait until the emulator has booted and return its mozdevice object."""
    host = mozdevice.ADBHost()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # If the emulator process has exited, it will never boot, so stop
        # now instead of waiting for the timeout.
        if process.poll() is not None:
            raise AndroidError(
                f"emulator exited with {process.returncode} before booting"
            )
        states = {d["device_serial"]: d["state"] for d in host.devices()}
        if states.get(DEVICE_SERIAL) == "device":
            emulator_device = device()
            logger.info("emulator booted")
            return emulator_device
        time.sleep(BOOT_POLL)
    raise AndroidError(f"emulator was not listed by adb within {timeout}s")


@contextmanager
def emulator(logcat: Path | None = None) -> Iterator[mozdevice.ADBDevice]:
    """Start the emulator, wait for it to boot, and stop it when the block ends.

    If ``logcat`` is given, the Android log is saved there before stopping.
    """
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
