"""Optional AT-SPI qualification of the installed app, not an in-app test hook."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import os
import subprocess
import sys
import time


FIELDS = {
    "Decision title": "Offline decision",
    "Case name": "Earlier invite",
    "When": "Guest already invited",
    "Expected outcome": "Paid editor keeps access",
}


class Unsupported(RuntimeError):
    pass


class Failed(RuntimeError):
    pass


class Desktop:
    def __init__(self, api, bus_error):
        self.api = api
        self.bus_error = bus_error

    @staticmethod
    def nodes(root):
        # Do not search unrelated apps or allow an unexpectedly huge tree.
        todo = [root]
        for _ in range(1400):
            if not todo:
                return
            node = todo.pop()
            yield node
            count = min(max(node.getChildCount(), 0), 180)
            children = (node.getChildAtIndex(index) for index in range(count - 1, -1, -1))
            todo.extend(child for child in children if child is not None)

    @staticmethod
    def label(node):
        return " ".join((node.name or "").split())

    def has(self, node, state):
        return node.getState().contains(state)

    def wait(self, process, predicate, reason, *, unsupported=False, seconds=11):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if process.poll() is not None:
                raise Failed(f"Installed app exited at {reason}: {process.returncode}")
            try:
                found = predicate()
                if found is not None:
                    return found
            except (LookupError, RuntimeError, self.bus_error):
                # WebKit swaps accessibility objects across navigation/renders.
                pass
            time.sleep(0.15)
        raise (Unsupported if unsupported else Failed)(reason)

    def window(self, process):
        for app in self.api.Registry.getDesktop(0):
            if app.get_process_id() != process.pid:
                continue
            for node in app:
                if node.getRoleName() == "frame" and self.label(node) == "ProductBrain":
                    return node
        return None

    def document(self, window):
        return next((node for node in self.nodes(window)
                     if node.getRoleName() in {"document web", "document frame"}), None)

    def find(self, root, label, roles, *, prefix=False):
        for node in self.nodes(root):
            caption = self.label(node)
            if (node.getRoleName() in roles and self.has(node, self.api.STATE_VISIBLE)
                    and (caption == label or (prefix and caption.startswith(label + " ")))):
                return node
        return None

    def button(self, window, label, *, prefix=False, enabled=False):
        document = self.document(window)
        if document is None:
            return None
        node = self.find(document, label, {"push button"}, prefix=prefix)
        return node if node is not None and (not enabled or self.has(node, self.api.STATE_SENSITIVE)) else None

    @staticmethod
    def click(node):
        try:
            action = node.queryAction()
        except NotImplementedError as error:
            raise Unsupported("Accessible button action is not exposed.") from error
        for index in range(action.nActions):
            if action.getName(index).lower() in {"click", "press", "activate"}:
                if not action.doAction(index):
                    raise Failed("Accessible button activation was rejected.")
                return
        raise Unsupported("No semantic click/press/activate action on accessible button.")

    def field(self, window, label):
        document = self.document(window)
        return None if document is None else self.find(document, label, {"entry", "text"})

    @staticmethod
    def value(field):
        try:
            text = field.queryText()
        except NotImplementedError as error:
            raise Unsupported("Accessible field text cannot be read.") from error
        return text.getText(0, text.characterCount)

    def fill(self, process, window, label, content):
        field = self.wait(process, lambda: self.field(window, label),
                          f"Accessible editor field missing: {label}", unsupported=True)
        if self.value(field):
            raise Failed(f"Fresh editor unexpectedly had a value: {label}")
        try:
            reached = field.queryComponent().grabFocus()
        except (NotImplementedError, self.bus_error) as error:
            raise Unsupported(f"No accessible focus action: {label}") from error
        if not reached:
            raise Unsupported(f"Accessible editor field could not take focus: {label}")
        self.wait(process, lambda: True if self.has(field, self.api.STATE_FOCUSED) else None,
                  f"Editor field did not expose keyboard focus: {label}", unsupported=True)
        live_window = self.window(process)
        if process.poll() is not None or live_window is None or live_window != window:
            raise Failed("Accessible action refused: installed ProductBrain window changed.")
        live = self.field(live_window, label)
        if live is None or not self.has(live, self.api.STATE_FOCUSED) or self.value(live) != "":
            raise Failed(f"Accessible action refused: exact empty, focused field changed: {label}")
        if FIELDS.get(label) != content:
            raise Failed("Accessible action may only enter fixed test values.")
        try:
            editor = live.queryEditableText()
        except (NotImplementedError, self.bus_error) as error:
            if self.value(live) != "":
                raise Failed(f"EditableText query left unexpected field content: {label}") from error
            raise Unsupported(f"AT-SPI EditableText is not exposed: {label}") from error
        try:
            acted = editor.setTextContents(content)
        except (NotImplementedError, self.bus_error) as error:
            live.clearCache()
            if self.value(live) != "":
                raise Failed(f"EditableText action left unexpected field content: {label}") from error
            raise Unsupported(f"AT-SPI EditableText action is unavailable: {label}") from error
        if not acted:
            live.clearCache()
            if self.value(live) != "":
                raise Failed(f"EditableText action changed content but reported rejection: {label}")
            raise Unsupported(f"AT-SPI EditableText action was rejected: {label}")

        def complete():
            current = self.field(live_window, label)
            if current is not None:
                current.clearCache()
                if self.value(current) == content:
                    return True
            return None

        try:
            self.wait(process, complete, f"AT-SPI action did not establish exact field content: {label}", seconds=5)
        except Failed:
            current = self.field(live_window, label)
            count = len(self.value(current)) if current is not None else None
            print(f"EditableText diagnostic for {label}: length={count}; expected length={len(content)}.", flush=True)
            raise

    def has_status(self, window, expected):
        document = self.document(window)
        if document is None:
            return None
        for node in self.nodes(document):
            if node.getRoleName() not in {"status bar", "paragraph", "static", "text", "label"}:
                continue
            if self.label(node) == expected:
                return True
            try:
                if self.value(node).strip() == expected:
                    return True
            except Unsupported:
                continue
        return None



@contextmanager
def launched(binary, cwd):
    process = subprocess.Popen([binary], cwd=cwd, stdin=subprocess.DEVNULL)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)


def enter(ui, process):
    window = ui.wait(process, lambda: ui.window(process),
                     "Installed window is not exposed to AT-SPI", unsupported=True)
    ui.wait(process, lambda: ui.document(window),
            "GTK window is exposed, but the installed WebKit document is not", unsupported=True)
    ui.wait(process, lambda: ui.button(window, "Open my product", prefix=True),
            "WebKit has no accessible Open my product button", unsupported=True)
    start = ui.wait(process, lambda: ui.button(window, "Open my product", prefix=True, enabled=True),
                    "Installed local workspace did not become ready")
    ui.click(start)
    ui.wait(process, lambda: ui.button(window, "Save draft"),
            "Normal workspace launch did not expose the draft editor")
    return window


def qualify(api, bus_error, binary, cwd):
    ui = Desktop(api, bus_error)
    with launched(binary, cwd) as first:
        window = enter(ui, first)
        print("Installed ProductBrain GTK window and normal WebKit controls exposed.", flush=True)
        for label, value in FIELDS.items():
            ui.fill(first, window, label, value)
        ui.wait(first, lambda: ui.has_status(window, "Unsaved changes"),
                "Native accessibility action changed field text but did not expose the app's Unsaved changes status")
        ui.click(ui.wait(first, lambda: ui.button(window, "Save draft", enabled=True),
                         "Save did not become available after editing"))
        ui.wait(first, lambda: ui.button(window, "Review saved case", enabled=True),
                "Saved draft did not expose review of a committed revision")
        ui.click(ui.wait(first, lambda: ui.button(window, "Quit", enabled=True),
                         "Normal Quit control unavailable"))
        if first.wait(timeout=9) != 0:
            raise Failed("Normal Quit returned an error.")
    with launched(binary, cwd) as second:
        window = enter(ui, second)
        for label, value in FIELDS.items():
            field = ui.wait(second, lambda: ui.field(window, label), f"Reopened editor field missing: {label}")
            if ui.value(field) != value:
                raise Failed(f"Reopened saved field differs: {label}")
        ui.wait(second, lambda: ui.button(window, "Review saved case", enabled=True),
                "Reopened clean draft did not expose saved review")
        ui.click(ui.wait(second, lambda: ui.button(window, "Quit", enabled=True),
                         "Reopened app's Quit control unavailable"))
        if second.wait(timeout=9) != 0:
            raise Failed("Normal Quit after reopen returned an error.")
    print("PASS: native accessibility action, ordinary Save, and clean reopen preserved the draft; review entry remained available. Physical keyboard unverified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    if (os.environ.get("PB_ORDINARY_GUI_SMOKE") != "1" or not os.environ.get("DISPLAY")
            or not os.environ.get("DBUS_SESSION_BUS_ADDRESS")):
        parser.error("Use the disposable CI Xvfb/DBus profile wrapper.")
    try:
        import pyatspi
        from gi.repository import GLib
    except ImportError:
        print("UNVERIFIED: the CI Python interpreter cannot import pyatspi.", file=sys.stderr)
        return 77
    try:
        print("Mode: native accessibility action only. Physical keyboard unverified.", flush=True)
        pyatspi.setTimeout(1200, 4000)
        qualify(pyatspi, GLib.Error, args.binary.resolve(strict=True), Path.cwd())
    except Unsupported as error:
        print(f"UNVERIFIED: {error}", file=sys.stderr)
        return 77
    except (Failed, GLib.Error, OSError, subprocess.TimeoutExpired) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
