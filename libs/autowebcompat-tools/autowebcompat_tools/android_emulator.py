import logging
import os
import shutil
import subprocess
import time
from functools import cache
from pathlib import Path
from typing import Self

import mozdevice
from mozdevice.adb import ADBDEVICES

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


class AndroidEmulator:
    """The emulator process, which the agent restarts when Android breaks.

    Use it as a context manager: the emulator boots on entry and stops on exit.
    """

    def __init__(self, logcat: Path | None = None) -> None:
        self.logcat = logcat
        self.process: subprocess.Popen | None = None
        self.device: mozdevice.ADBDevice | None = None

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(self, *args) -> None:
        self.stop()

    def start(self) -> None:
        """Boot the AVD created in the Docker image."""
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
        with EMULATOR_LOG.open("a") as log:
            self.process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        try:
            self.device = wait_for_boot(self.process)
        except Exception:
            logger.error(
                "Emulator log tail:\n%s",
                EMULATOR_LOG.read_text(errors="replace")[-4000:],
            )
            self.stop()
            raise

    def stop(self) -> None:
        """Save logcat, then shut the emulator down."""
        if self.process is None:
            return
        if (
            self.logcat is not None
            and self.device is not None
            and self.process.poll() is None
        ):
            try:
                # Append, so a restart keeps the log of the session that broke.
                with self.logcat.open("a") as f:
                    f.write("\n".join(self.device.get_logcat()) + "\n")
            except (mozdevice.ADBError, mozdevice.ADBTimeoutError, OSError) as e:
                logger.warning("Could not save logcat: %s", e)
        self.process.terminate()
        try:
            self.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process = None
        self.device = None
        # Forget the cached handle so device() connects to the next emulator.
        ADBDEVICES.pop(DEVICE_SERIAL, None)

    def healthy(self) -> bool:
        """Whether the emulator is running and Android can start apps."""
        if self.process is None or self.process.poll() is not None:
            return False
        assert self.device is not None
        try:
            # These services go missing when system_server crashes and doesn't
            # recover, and then no browser can be installed or launched.
            output = self.device.shell_output(
                "service check activity; service check package", timeout=30
            )
        except (mozdevice.ADBError, mozdevice.ADBTimeoutError) as e:
            logger.warning("Emulator health check failed: %s", e)
            return False
        if "not found" in output:
            logger.warning("Emulator is missing system services: %s", output)
            return False
        return True

    def restart(self) -> None:
        logger.warning("Restarting the Android emulator")
        self.stop()
        self.start()

    def ensure_healthy(self) -> None:
        """Restart the emulator if it crashed or Android stopped working."""
        if not self.healthy():
            self.restart()
