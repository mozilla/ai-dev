import json
import logging
import socket
import tempfile
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

import mozdownload

from . import android_emulator
from .android_emulator import device

logger = logging.getLogger(__name__)


class AndroidBrowser(ABC):
    name: str

    @property
    @abstractmethod
    def package(self) -> str: ...

    @property
    @abstractmethod
    def endpoint(self) -> str: ...

    @abstractmethod
    def start(self, *, fresh: bool = False) -> None: ...

    @abstractmethod
    def is_ready(self) -> bool: ...

    def __str__(self) -> str:
        return f"android:{self.name}"

    @staticmethod
    def parse(value: str) -> AndroidBrowser:
        _, name, *channel = value.split(":")
        return AndroidChrome() if name == "chrome" else AndroidFirefox(*channel)

    def is_alive(self) -> bool:
        return bool(device().pidof(self.package))

    def activate(self) -> None:
        """Bring a browser forward, restoring automation if it stopped working."""
        if not self.is_ready():
            # The other browser may have replaced Android's global debug-app
            # selection. Restore it before relaunching so automation flags load.
            self.start()
            return
        android_emulator.start_app(self.package)

    def stop(self) -> None:
        device().stop_application(self.package)


class AndroidFirefox(AndroidBrowser):
    name = "firefox"
    packages = {
        "nightly": "org.mozilla.fenix",
        "stable": "org.mozilla.firefox",
    }
    marionette_port = 2829
    bidi_port = 9223

    def __init__(self, channel: str = "stable") -> None:
        self.channel = channel

    def __str__(self) -> str:
        return f"{super().__str__()}:{self.channel}"

    @property
    def package(self) -> str:
        return self.packages[self.channel]

    @property
    def endpoint(self) -> str:
        return f"ws://127.0.0.1:{self.bidi_port}/session"

    def is_ready(self) -> bool:
        return self.is_alive()

    def install(self) -> None:
        if device().is_app_installed(self.package):
            return
        with tempfile.TemporaryDirectory(prefix="fenix-") as tmp:
            options = (
                {"branch": "mozilla-central"}
                if self.channel == "nightly"
                else {"version": "latest"}
            )
            scraper = mozdownload.FactoryScraper(
                "daily" if self.channel == "nightly" else "release",
                application="fenix",
                platform="android-x86_64",
                destination=tmp,
                **options,
            )
            apk = scraper.download()
            logger.info("installing %s", apk)
            device().install_app(apk, timeout=600)

    def wait_for_marionette(self, timeout: int = 120) -> None:
        """Wait for the Marionette greeting, without creating a session."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # adb forward accepts the connection even when nothing listens on the
            # device, then closes it, so only a greeting proves Firefox is ready.
            try:
                with socket.create_connection(
                    ("127.0.0.1", self.marionette_port), timeout=2
                ) as connection:
                    greeting = b""
                    while b'"applicationType":"gecko"' not in greeting:
                        chunk = connection.recv(256)
                        if not chunk or len(greeting) > 4096:
                            break
                        greeting += chunk
                    else:
                        logger.info("Firefox Marionette is ready for MCP attachment")
                        return
            except OSError:
                pass
            time.sleep(1)
        raise android_emulator.AndroidError(
            f"Firefox Marionette did not become ready within {timeout}s"
        )

    def start(self, *, fresh: bool = False) -> None:
        """Launch a browser with automation enabled.

        ``fresh`` wipes Firefox's app data first, giving it a clean profile.
        Relaunches within a task keep the profile.
        """
        self.install()
        # Nightly and release use the same device ports. Stopping only the
        # requested package lets a previous channel answer the new connection.
        channels = [AndroidFirefox(channel) for channel in self.packages]
        for firefox in channels:
            firefox.stop()
        # force-stop can return before the process exits; a survivor would
        # answer on the shared ports and the run would test the wrong channel.
        deadline = time.monotonic() + 10
        while running := [
            firefox.package for firefox in channels if firefox.is_alive()
        ]:
            if time.monotonic() > deadline:
                raise android_emulator.AndroidError(
                    f"Firefox packages did not stop: {running}"
                )
            time.sleep(0.2)
        if fresh:
            output = device().shell_output(f"pm clear {self.package}")
            if "Success" not in output:
                raise android_emulator.AndroidError(
                    f"pm clear {self.package} failed: {output.strip()}"
                )
        logger.info("Starting Firefox %s: package=%s", self.channel, self.package)
        config = {
            "env": {"MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"},
            "args": [
                "--marionette",
                "--remote-debugging-port",
                str(self.bidi_port),
                "--remote-allow-hosts",
                "localhost,127.0.0.1",
            ],
            "prefs": {"marionette.port": self.marionette_port},
        }

        destination = f"/data/local/tmp/{self.package}-geckoview-config.yaml"
        device().shell_output(f"echo '{json.dumps(config)}' > {destination}")
        device().chmod(destination, mask="644")
        device().shell_output(f"am set-debug-app --persistent {self.package}")
        for port in (self.marionette_port, self.bidi_port):
            device().forward(f"tcp:{port}", f"tcp:{port}")
        device().launch_application(
            self.package,
            "org.mozilla.fenix.IntentReceiverActivity",
            "android.intent.action.VIEW",
            url="about:blank",
            extras={"automationtest": True, "performancetest": True},
            fail_if_running=False,
            grant_runtime_permissions=False,
        )
        self.wait_for_marionette()


class AndroidChrome(AndroidBrowser):
    name = "chrome"
    devtools_port = 9222
    devtools_socket = "chrome_devtools_remote"

    @property
    def package(self) -> str:
        return "com.android.chrome"

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.devtools_port}"

    def is_ready(self) -> bool:
        try:
            with urlopen(f"{self.endpoint}/json/version", timeout=2) as response:
                version = json.load(response)
        except OSError, ValueError:
            return False
        if not version.get("webSocketDebuggerUrl"):
            return False
        logger.info(
            "%s DevTools ready on port %s", version.get("Browser"), self.devtools_port
        )
        return True

    def apply_flags(self) -> None:
        """Configure the mobile Chrome preinstalled in the system image."""
        # Select Chrome as the debug app so it reads our startup flags,
        # which skip welcome screens and configure its remote debugging socket
        destination = "/data/local/tmp/chrome-command-line"
        device().shell_output(
            "echo 'chrome --disable-fre --no-first-run --no-default-browser-check "
            f"--remote-debugging-socket-name={self.devtools_socket}' > {destination}"
        )
        device().chmod(destination, mask="644")
        device().shell_output(f"am set-debug-app --persistent {self.package}")

    def forward_devtools(self) -> None:
        """Expose Chrome's on-device DevTools socket on a host port."""
        device().forward(
            f"tcp:{self.devtools_port}", f"localabstract:{self.devtools_socket}"
        )
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.is_ready():
                return
            time.sleep(1)
        raise android_emulator.AndroidError(
            f"Chrome DevTools on port {self.devtools_port} did not become ready"
        )

    def start(self, *, fresh: bool = False) -> None:
        self.apply_flags()
        self.stop()
        android_emulator.start_app(self.package, "about:blank")
        self.forward_devtools()


class AndroidFirefoxBrowsers:
    nightly = AndroidFirefox("nightly")
    stable = AndroidFirefox("stable")


class AndroidChromeBrowsers:
    stable = AndroidChrome()


@contextmanager
def AndroidEnvironment(logcat: Path | None = None):
    with android_emulator.AndroidEmulator(logcat) as emulator:
        yield emulator, AndroidFirefoxBrowsers(), AndroidChromeBrowsers()
